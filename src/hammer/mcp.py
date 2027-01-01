"""The stdio MCP server for one hammer turn.

Discovery uses only the definitions below. Clients may ask for them before
starting a turn and may share a copy across agents with different roles.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from . import __version__, engine, providers, requests, store


# The protocol versions whose messages this server speaks, oldest first: what it uses is the same in all of them.
VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")


def _tool(name, description, /, required=(), **properties):
    schema = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        schema["required"] = list(required)
    # A request is staged for hammer to check and carry out after the turn.
    annotations = {"readOnlyHint": name in ("list_models", "show_campaign"), "openWorldHint": False}
    if not annotations["readOnlyHint"]:
        annotations["destructiveHint"] = False
    return {"name": name, "description": description, "inputSchema": schema, "annotations": annotations}


def _string(description):
    return {"type": "string", "description": description}


_OUTSIDE_CHANGES = {
    "type": "array", "items": {"type": "string", "maxLength": requests.LIMIT_CHARACTERS}, "maxItems": requests.LIMITS_PER_REPORT,
    "description": "Changes you made outside the project and your turn's scratch folder. The operator sees each as a notice.",
}


TOOLS = [
    _tool(
        "list_models",
        "List the AI tools hammer accepts. Name one to see the models it offers. Other model names may also work.",
        tool=_string("The tool's short name."),
    ),
    _tool("show_campaign", "See the agents and pairs, your tasks, questions awaiting your answer and your requests waiting for the operator."),
    _tool(
        "add_agent",
        "Coordinator only. Ask the operator to add an agent after this turn. Wait for approval before assigning work to it.",
        ("name", "role"),
        name=_string("A new agent name in lower-case words joined by hyphens."),
        role={"type": "string", "enum": list(store.AGENT_ROLES)},
        set=_string("Pair set for a peer role. Omit for other roles."),
        tool=_string("Suggested AI tool."),
        model=_string("Suggested model name."),
        text=_string("What the agent is for."),
    ),
    _tool(
        "assign_task",
        "Coordinator only. Supply exactly one of to, pair or role. A shared task waits for a free peer writer.",
        ("task", "text"),
        task=_string("A task name in lower-case words joined by hyphens."),
        to=_string("The agent to do the work."),
        pair=_string("The set of a writer and reviewer."),
        role={"type": "string", "enum": ["peer-writer"]},
        parallel={"type": "string", "enum": ["yes", "no"], "description": "Only with role. Use yes only for independent work that may overlap other marked tasks in the same workspace. Default no."},
        text=_string("The complete brief for the task."),
    ),
    _tool(
        "report_task",
        "Report on a task you hold. A reviewer uses agree or changes in place of done.",
        ("task", "outcome", "text"),
        task=_string("The task name."),
        outcome={"type": "string", "enum": list(dict.fromkeys(requests.OUTCOMES + requests.VERDICTS))},
        text=_string("What you did or found and how you checked it."),
        open_limits={
            "type": "array", "items": {"type": "string", "maxLength": requests.LIMIT_CHARACTERS},
            "maxItems": requests.LIMITS_PER_REPORT,
            "description": "Known gaps, risks, missing checks or deferred work. Each entry is recorded as a separate open limit.",
        },
        closed_limits={
            "type": "array", "items": {"type": "integer", "minimum": 1}, "maxItems": requests.LIMITS_PER_REPORT,
            "description": "Numbers of earlier open limits this report closes. Only a done report on a task without a pair, or an agree from a pair's reviewer, may close limits. A limit reported by the same or a later task stays open.",
        },
        outside_changes=_OUTSIDE_CHANGES,
    ),
    _tool(
        "ask_question",
        "Ask an agent or the operator a question. End the turn to receive the answer in a later turn.",
        ("text",),
        to=_string("An agent name or operator. By default the operator, except a non-coordinator with one coordinator asks that coordinator."),
        text=_string("The question."),
        outside_changes=_OUTSIDE_CHANGES,
    ),
    _tool(
        "answer_question",
        "Answer a question put to you.",
        ("question", "text"),
        question={"type": "integer", "minimum": 1, "description": "The request number of the question."},
        text=_string("Your answer."),
    ),
    _tool("add_note", "Save a note in your own ledger when the turn completes.", ("text",), text=_string("The decision and its reason.")),
    _tool(
        "record_limit",
        "Coordinator only. Record one open limit: something known to be missing, unsafe, untested or deferred. It stays open until a later task closes it or the operator accepts it.",
        ("text",),
        task=_string("A task you gave, when the limit belongs to it. Omit for a limit of the whole campaign."),
        text=_string("The limit, in one or two sentences."),
    ),
    _tool(
        "disclose_outside_change",
        "Tell the operator of one change you made outside the project and your turn's scratch folder. It is shown as a notice until the operator marks it seen.",
        ("text",),
        text=_string("The change: what it was, where, and whether it can be undone."),
    ),
]


CALL_LIMIT = 100


def _validate(name, arguments):
    # A client need not enforce the schema. Check names and types here, leaving
    # the meaning of each field and all role checks to requests._check.
    schema = next((tool["inputSchema"] for tool in TOOLS if tool["name"] == name), None)
    if schema is None:
        raise store.StoreError(f"Unknown tool {name!r}. Use tools/list to see the available tools.")
    fields = schema["properties"]
    for key, value in arguments.items():
        if key not in fields:
            raise store.StoreError(f"{name} has no argument {key!r}. Its arguments are: {', '.join(fields) or 'none'}")
        if fields[key]["type"] == "integer":
            if type(value) is not int or value < 1:
                raise store.StoreError(f"{key} must be a positive request number")
        elif fields[key]["type"] == "array":
            kind = fields[key]["items"]["type"]
            if not isinstance(value, list) or not all(type(item) is (int if kind == "integer" else str) for item in value):
                raise store.StoreError(f"{key} must be an array of {'numbers' if kind == 'integer' else 'strings'}")
        elif not isinstance(value, str) or (key != "text" and len(value.splitlines()) > 1):
            raise store.StoreError(f"{key} must be text" + (" on one line" if key != "text" else ""))


def _record(directory, log, entry, text, failed=False):
    if len(log) >= CALL_LIMIT:
        raise store.StoreError(f"This turn has reached its limit of {CALL_LIMIT} tool calls")
    entry.update(answer=text, isError=failed)
    store.write_state(directory / "calls.json", requests.CALLS_FORMAT, {"calls": [*log, entry]})
    return text


def _error(number, code, message):
    return {"jsonrpc": "2.0", "id": number, "error": {"code": code, "message": message}}


def model_names(key, names, source):
    shown = ", ".join(names) or "no names to suggest"
    return f"{key}: {shown}. {source}. You can suggest any name the tool accepts."


@dataclass(frozen=True)
class Server:
    home: Path
    campaign: str
    agent: str
    turn: int

    def call(self, name, arguments):
        """Return the tool's answer as text or raise StoreError with the reason for refusal."""
        campaign = store.open_campaign(self.home, self.campaign)
        directory = store.turn_directory(campaign, self.agent, self.turn)
        # The agent lock also closes the turn. Take it last so a busy campaign
        # cannot keep the engine from writing this agent's result.
        with store.requests_lock(campaign), store.agent_lock(campaign, self.agent):
            agent, command = self._check_turn(campaign)
            log = requests.calls(directory)
            if len(log) >= CALL_LIMIT:
                raise store.StoreError(f"This turn has reached its limit of {CALL_LIMIT} tool calls")
            entry = {"tool": name, "arguments": arguments}
            try:
                _validate(name, arguments)
                if name == "list_models" and "tool" in arguments:
                    item = providers.provider(arguments["tool"])
                    offers = command.get("model_offers", {})
                    if item.key in offers:
                        offer = offers[item.key]
                        text = model_names(item.key, **offer) if offer else f"{item.key} is not installed here."
                        return _record(directory, log, entry, text)
                else:
                    text = self._answer_now(campaign, agent, entry, log)
                    return _record(directory, log, entry, text)
            except (store.StoreError, ValueError) as exc:
                _record(directory, log, entry, str(exc), failed=True)
                raise store.StoreError(str(exc)) from None
        # A model listing can take seconds. Other agents must still be able to finish.
        offer = providers.models(item)
        answer = model_names(item.key, offer.names, offer.source)
        with store.requests_lock(campaign), store.agent_lock(campaign, self.agent):
            self._check_turn(campaign)
            return _record(directory, requests.calls(directory), entry, answer)

    def _answer_now(self, campaign, agent, entry, log):
        name, arguments = entry["tool"], entry["arguments"]
        if name == "show_campaign":
            return requests.standing(campaign, agent, lookup=True)
        if name == "list_models":
            keys = ", ".join(item.key for item in providers.PROVIDERS)
            config = store.configuration(store.configuration_files(campaign.home, campaign))
            chosen = config.default_provider or "none"
            return f"Accepted tools: {keys}. Campaign default: {chosen}. Model: {config.models.get(chosen) or 'none'}. Pass tool to see its model names."
        earlier = []
        for number, previous in enumerate(log, 1):
            if "block" in previous:
                if previous["tool"] == name and previous["arguments"] == arguments:
                    entry["repeat"] = number
                    return previous["answer"]
                earlier.append(previous["block"])
        headers = {
            key.replace("_", "-"): json.dumps(value) if isinstance(value, list) else str(value).strip()
            for key, value in arguments.items() if key != "text"
        }
        block = {"tool": name, "headers": {"kind": requests.TOOL_KINDS[name], **headers}, "text": arguments.get("text", "").strip(), "problem": None}
        answer = requests.stage(campaign, agent, block, earlier)
        entry.update(block=block, index=len(earlier))
        return answer

    def _check_turn(self, campaign):
        """Refuse a call unless its turn is running now. Checked at every call: the server may outlive the turn it was started for."""
        agent = store.read_agent(campaign, self.agent)
        if store.is_system(agent):
            raise store.StoreError(f"{store.SYSQ} is hammer's own agent and is given no tools")
        over = f"Turn {self.turn} of {self.agent} is not running, so hammer takes no call for it"
        if agent["status"] != "running" or (agent.get("running") or {}).get("turn") != self.turn:
            raise store.StoreError(over)
        if (store.turn_directory(campaign, self.agent, self.turn) / "result.json").exists():
            raise store.StoreError(over)
        if store.stop_requested(campaign, self.agent, self.turn):
            raise store.StoreError(f"The operator stopped turn {self.turn} of {self.agent}, so hammer takes no call for it")
        holder = engine.holder(campaign)
        if not holder or not holder["running"]:
            raise store.StoreError(f"{over}: no engine runs the campaign {campaign.name}")
        directory = store.turn_directory(campaign, self.agent, self.turn)
        command = store.read_state(directory / "command.json", engine.COMMAND_FORMAT)
        if not command.get("agent_tools"):
            raise store.StoreError("Hammer did not offer tools for this turn")
        return agent, command

    def _started(self):
        """Record startup even for a client using cached tool descriptions."""
        try:
            campaign = store.open_campaign(self.home, self.campaign)
            with store.agent_lock(campaign, self.agent):
                self._check_turn(campaign)
                (store.turn_directory(campaign, self.agent, self.turn) / "mcp.started").touch()
        except (store.StoreError, OSError):
            pass  # Discovery itself is independent of campaign state.

    def answer(self, message):
        """Answer a request. Notifications, including cancellation, have no reply."""
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return _error(None, -32600, "Invalid request")
        if "id" not in message:
            return None
        number = message["id"]
        if type(number) not in (str, int):
            return _error(None, -32600, "Invalid request id")
        method, params = message["method"], message.get("params", {})
        if not isinstance(params, dict):
            return _error(number, -32602, "Expected an object for params")
        if method == "initialize":
            version = params.get("protocolVersion")
            result = {
                "protocolVersion": version if version in VERSIONS else VERSIONS[-1],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "hammer", "version": __version__},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            name, arguments = params.get("name"), params.get("arguments", {})
            if not isinstance(name, str) or not isinstance(arguments, dict):
                return _error(number, -32602, "Expected a tool name and an object for arguments")
            try:
                text, failed = self.call(name, arguments), False
            except store.StoreError as exc:
                text, failed = str(exc), True
            except Exception as exc:  # The session goes on, and the agent hears that this call did nothing it can count on.
                text, failed = f"hammer could not do this: {type(exc).__name__}: {exc}", True
            result = {"content": [{"type": "text", "text": text}], "isError": failed}
        else:
            return _error(number, -32601, "Method not found")
        return {"jsonrpc": "2.0", "id": number, "result": result}

    def serve(self, source, destination):
        """Use binary streams so a Windows pipe also carries UTF-8 with one LF per message."""
        for line in source:
            try:
                message = json.loads(line.decode("utf-8"))
            except (ValueError, RecursionError):
                reply = _error(None, -32700, "Parse error")
            else:
                reply = self.answer(message)
            if reply is not None:
                destination.write(json.dumps(reply, ensure_ascii=False).encode("utf-8", "backslashreplace") + b"\n")
                destination.flush()
                if "result" in reply and message.get("method") == "initialize":
                    self._started()
