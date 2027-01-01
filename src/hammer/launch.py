"""Build the command for one headless agent turn and read what it printed.

A turn is one invocation of a provider's command-line tool that runs a prompt
to completion and exits. The first turn starts a session; later turns resume
it by the session identity the provider reported.

The prompt is a short pointer to a brief file, never the brief itself: a long
or freely punctuated argument is unsafe on Windows, where the command line is
length-limited and a ``.cmd`` shim re-parses it.
"""

import json
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import store

PROMPT_LIMIT = 2000
_SHIM_SUFFIXES = (".cmd", ".bat")
_SHIM_UNSAFE = set('"%^&|<>!')


class LaunchError(ValueError):
    """The requested turn cannot be expressed for this installed provider."""


@dataclass(frozen=True)
class ServerCommand:
    directory: Path
    argv: tuple[str, ...]


def server_command(campaign, name, number):
    """Start this copy of hammer even if the client changes cwd and discards the environment."""
    root = Path(__file__).resolve().parent.parent
    if root.is_file():
        run = (str(root),)
    else:
        run = ("-c", "import sys;sys.path.insert(0,sys.argv.pop(1));from hammer.entry import run;run()", str(root))
    argv = (sys.executable, "-I", "-B", *run, "mcp", campaign.name, name, "--turn", str(number), "--home", str(campaign.home))
    return ServerCommand(store.turn_directory(campaign, name, number), argv)


@dataclass(frozen=True)
class TurnRequest:
    """What one turn should run."""

    prompt: str
    cwd: str
    model: str | None = None
    effort: str | None = None
    # With resume false, the identity to give a new session where the provider
    # accepts one. With resume true, the session to continue.
    session: str | None = None
    resume: bool = False
    # Let the agent use every tool without asking. Without it a headless turn
    # keeps the provider's own defaults, which usually refuse what would have
    # needed confirmation.
    allow_all_tools: bool = False
    add_directories: tuple[str, ...] = ()
    server: ServerCommand | None = None


@dataclass(frozen=True)
class TurnCommand:
    argv: tuple[str, ...]
    cwd: str
    environment: dict[str, str] = field(default_factory=dict)
    agent_tools: bool = False
    tools_reason: str | None = None


@dataclass(frozen=True)
class TurnResult:
    """What a finished turn reported.

    ``exit_code`` is 0 when the tool reported that the turn finished, nonzero
    when it reported a failure, and None when it reported neither. ``model``
    is None when the tool's output does not attest the model that answered.
    ``compactions`` counts the times the tool reported shortening the
    session's context during the turn; a tool that reports none counts as 0.
    """

    session: str | None = None
    reply: str | None = None
    model: str | None = None
    provider_version: str | None = None
    exit_code: int | None = None
    errors: tuple[str, ...] = ()
    compactions: int = 0


def _check_prompt(prompt):
    if not prompt.strip():
        raise LaunchError("the prompt is empty")
    if len(prompt) > PROMPT_LIMIT:
        raise LaunchError(f"the prompt is longer than {PROMPT_LIMIT} characters; put the brief in a file and point to it")
    if any(not char.isprintable() for char in prompt):
        raise LaunchError("the prompt contains a line break or control character; put the brief in a file and point to it")
    if prompt.lstrip().startswith("-"):
        raise LaunchError("the prompt starts with a hyphen, which a tool would read as an option")


def _check_arguments(arguments, executable):
    """Refuse a command the tool would not receive as written.

    Every argument is checked, not only the prompt: a model name, a session
    or a directory reaches a Windows command shim the same way.
    """
    shim = executable.lower().endswith(_SHIM_SUFFIXES)
    for argument in arguments:
        if not isinstance(argument, str) or any(not char.isprintable() for char in argument):
            raise LaunchError(f"the argument {argument!r} contains a line break or control character and cannot be passed to a command")
        unsafe = _SHIM_UNSAFE.intersection(argument) if shim else ()
        if unsafe:
            raise LaunchError(f"the argument {argument!r} contains characters a Windows command shim re-parses: {' '.join(sorted(unsafe))}")


class _Options:
    """Collects a command's options, refusing any the installed tool does not document."""

    def __init__(self, probe, prefix=""):
        self.probe = probe
        self.prefix = prefix
        self.argv = []

    def has(self, capability):
        return bool(self.probe.capabilities.get(self.prefix + capability))

    def add(self, capability, reason, *arguments):
        if not self.has(capability):
            item = self.probe.provider
            raise LaunchError(f"{item.name} at {self.probe.path} does not document {self.prefix}{capability}, needed {reason}")
        self.argv += arguments

    def settings(self, request, model, effort, approve, approve_arguments, directory="--add-dir"):
        """Add the model, effort, permission and extra-directory options a request asks for."""
        if request.model:
            self.add("model", "to select a model", model, request.model)
        if request.effort:
            self.add("effort", "to select a reasoning effort", effort, request.effort)
        if request.allow_all_tools:
            self.add(approve, "to run tools without confirmation", *approve_arguments)
        for extra in request.add_directories:
            self.add("add-directory", "to grant access to another directory", directory, extra)


def _copilot(probe, request):
    options = _Options(probe)
    if request.resume:
        options.argv += ["--resume", request.session]
    options.argv += ["--prompt", request.prompt, "--output-format", "json"]
    if not request.resume and request.session and options.has("session-id"):
        options.argv += ["--session-id", request.session]
    options.settings(request, "--model", "--reasoning-effort", "allow-all-tools", ["--allow-all-tools"])
    # A headless turn has nobody to answer a question form.
    if options.has("no-ask-user"):
        options.argv.append("--no-ask-user")
    return options.argv


def _claude(probe, request):
    options = _Options(probe)
    # The prompt follows --print directly: --add-dir takes any number of
    # values and would otherwise take the prompt as one of them.
    options.argv += ["--print", request.prompt, "--output-format", "stream-json", "--verbose"]
    if request.resume:
        options.argv += ["--resume", request.session]
    elif request.session and options.has("session-id"):
        options.argv += ["--session-id", request.session]
    options.settings(request, "--model", "--effort", "permission-mode", ["--permission-mode", "bypassPermissions"])
    return options.argv


def _codex(probe, request):
    # Resuming is a subcommand that documents its own, narrower options.
    options = _Options(probe, "resume/" if request.resume else "")
    options.argv += ["exec", "resume"] if request.resume else ["exec"]
    options.argv.append("--json")
    if options.has("skip-repository-check"):
        options.argv.append("--skip-git-repo-check")
    if not request.resume and options.has("working-directory"):
        options.argv += ["--cd", request.cwd]
    options.settings(request, "--model", "--effort", "approve-all", ["--dangerously-bypass-approvals-and-sandbox"])
    if request.resume:
        options.argv.append(request.session)
    options.argv.append(request.prompt)
    return options.argv


def _antigravity(probe, request):
    options = _Options(probe)
    if request.resume:
        options.argv += ["--conversation", request.session]
    options.argv += ["--print", request.prompt, "--output-format", "stream-json"]
    options.settings(request, "--model", "--effort", "approve-all", ["--dangerously-skip-permissions"])
    return options.argv


def _grok(probe, request):
    options = _Options(probe)
    options.argv += ["--single", request.prompt, "--output-format", "streaming-json"]
    if request.resume:
        # --resume takes an optional value; the joined form cannot be misread.
        options.argv.append(f"--resume={request.session}")
    elif request.session and options.has("session-id"):
        options.argv += ["--session-id", request.session]
    options.settings(request, "--model", "--reasoning-effort", "approve-all", ["--always-approve"])
    return options.argv


_BUILDERS = {"copilot": _copilot, "claude": _claude, "codex": _codex, "antigravity": _antigravity, "grok": _grok}


def implemented(provider_key):
    """True when hammer can build and read turns for this provider."""
    return provider_key in _BUILDERS and provider_key in _READERS


def documented(probe, capability, resume=False):
    """True when the installed tool documents a capability for a new or a resumed turn.

    A tool that resumes through a subcommand with options of its own is
    judged by that subcommand's help for a resumed turn.
    """
    prefix = "resume/" if resume and "resume" in probe.provider.more_help else ""
    return bool(probe.capabilities.get(prefix + capability))


def _plugin(agent):
    return agent / ".agents" / "plugins" / "hammer"


def retire_plugin(campaign, name, number):
    """Antigravity also sees the agent directory on later turns with tools off.

    Retire only the exact server entry this turn would have put there. A
    process that still holds an old entry cannot call for a finished turn.
    """
    path = _plugin(store.agent_directory(campaign, name)) / "mcp_config.json"
    if not path.exists():
        return
    command, *args = server_command(campaign, name, number).argv
    expected = {"mcpServers": {"hammer": {"command": command, "args": args}}}
    try:
        if path.read_bytes() == json.dumps(expected).encode("utf-8"):
            store.try_remove(path)
    except OSError:
        pass


def missing_agent_option(probe, resume):
    """The first option needed for hammer's tools that this turn's help omits."""
    item = probe.provider
    needs = ["mcp"]
    if item.key in ("claude", "copilot", "grok"):
        needs.append("mcp-allow")
    if item.key == "antigravity":
        needs.append("add-directory")
    return next((name for name in needs if not documented(probe, name, resume)), None)


def _mcp_options(probe, request):
    """Write definitions only in hammer's records. Check the required flags first."""
    item = probe.provider
    missing = missing_agent_option(probe, request.resume)
    if missing:
        raise LaunchError(f"{item.name} does not document {missing} for this turn")
    directory, argv = request.server.directory, request.server.argv
    command, *args = argv
    if item.key == "codex":
        # TOML literal strings preserve backslashes and pass through a Windows command shim.
        if any("'" in value for value in argv):
            raise LaunchError("The Codex MCP command contains a single quote")
        values = ", ".join(f"'{arg}'" for arg in args)
        return ["--config", f"mcp_servers.hammer={{command='{command}',args=[{values}],default_tools_approval_mode='approve'}}"]
    path = directory / "mcp.json"
    entry = {"command": command, "args": args}
    definition = {"mcpServers": {"hammer": entry}}
    if item.key == "copilot":
        entry.update(type="stdio", disableToolCache=True)
        options = ["--additional-mcp-config", f"@{path}", "--allow-tool=hammer"]
    elif item.key == "claude":
        options = ["--mcp-config", str(path), "--allowedTools", "mcp__hammer"]
    elif item.key == "antigravity":
        agent = directory.parent.parent
        if str(agent) not in request.add_directories:
            raise LaunchError("Antigravity needs access to the agent directory to read the MCP plugin")
        options = ["--settings", str(path)]
        _check_arguments(options, probe.path)
        plugin = _plugin(agent)
        plugin.mkdir(parents=True, exist_ok=True)
        store.publish(path, b'{"permissions":{"allow":["mcp(hammer_hammer/*)"]}}')
        store.publish(plugin / "plugin.json", b'{"name":"hammer"}')
        path = plugin / "mcp_config.json"
    elif item.key == "grok":
        path = directory / "mcp.md"
        text = (
            "---\nname: hammer-turn\ndescription: An agent hammer runs.\nmcpServers:\n  - hammer:\n      type: stdio\n"
            f"      command: {json.dumps(command)}\n      args: {json.dumps(args)}\n---\n"
        )
        store.publish(path, text.encode("utf-8"))
        return ["--agent", str(path), "--allow", "MCPTool(hammer__*)"]
    else:
        raise LaunchError(f"No MCP definition for {item.name}")
    store.publish(path, json.dumps(definition).encode("utf-8"))
    return options


def turn_command(probe, request):
    """Return the command that runs this turn on the probed provider.

    Raises LaunchError when the provider is not ready, turn launch is not
    implemented for it, or the request needs a capability the installed
    version does not document. Nothing requested is silently dropped.
    """
    item = probe.provider
    if not probe.path:
        raise LaunchError(f"{item.name} is not installed")
    if probe.problems:
        # The same test as doctor: a tool that did not answer is not ready.
        raise LaunchError(f"{item.name} at {probe.path} did not answer when asked about itself: {'; '.join(probe.problems)}")
    if probe.missing:
        raise LaunchError(f"{item.name} at {probe.path} does not document: {', '.join(probe.missing)}")
    builder = _BUILDERS.get(item.key)
    if builder is None:
        raise LaunchError(f"turn launch is not implemented for {item.name} yet")
    if request.resume and not request.session:
        raise LaunchError("resuming a turn needs the session to resume")
    _check_prompt(request.prompt)
    arguments = builder(probe, request)
    _check_arguments(arguments, probe.path)
    command = TurnCommand((probe.path, *arguments), request.cwd, dict(item.environment))
    if request.server is None:
        return command
    try:
        options = _mcp_options(probe, request)
        _check_arguments(options, probe.path)
    except (LaunchError, OSError) as exc:
        return replace(command, tools_reason=str(exc))
    if item.key == "codex":
        # Session and prompt are positional and must stay last.
        index = -2 if request.resume else -1
        arguments[index:index] = options
    else:
        arguments += options
    return replace(command, argv=(probe.path, *arguments), agent_tools=True)


def _records(output):
    # Only a line feed ends a record. A reply may hold other characters that
    # str.splitlines would break a line at.
    for line in output.split("\n"):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            yield record


def _part(record, key):
    """Return a nested object of a record, or an empty one when it is absent or malformed."""
    value = record.get(key)
    return value if isinstance(value, dict) else {}


def _text(value):
    """Return a reply's text without surrounding space, or None when there is none."""
    return value.strip() or None if isinstance(value, str) else None


def _read_copilot(output):
    session = reply = model = version = exit_code = None
    errors = []
    compactions = 0
    for record in _records(output):
        kind = record.get("type")
        data = _part(record, "data")
        if kind == "session.compaction_complete":
            compactions += 1
        elif kind == "session.start":
            session = data.get("sessionId") or session
            version = data.get("copilotVersion") or version
        elif kind == "assistant.message":
            # A subagent's message carries its agent identity; only the
            # session's own messages are the turn's reply. Copilot echoes a
            # requested model at session start even when it is unavailable,
            # so only a message attests the model.
            if "agentId" not in record and _text(data.get("content")):
                reply = _text(data["content"])
                model = data.get("model") or model
        elif kind == "session.error":
            errors.append(str(data.get("message") or "session error"))
        elif kind == "result":
            session = record.get("sessionId") or session
            if type(record.get("exitCode")) is int:
                exit_code = record["exitCode"]
    return TurnResult(session, reply, model, version, exit_code, tuple(errors), compactions)


def _read_claude(output):
    session = reply = model = version = exit_code = None
    errors = []
    compactions = 0
    for record in _records(output):
        kind = record.get("type")
        session = record.get("session_id") or session
        if kind == "system" and record.get("subtype") == "init":
            model = record.get("model") or model
            version = record.get("claude_code_version") or version
        elif kind == "system" and record.get("subtype") == "compact_boundary":
            compactions += 1
        elif kind == "assistant" and not record.get("parent_tool_use_id"):
            blocks = _part(record, "message").get("content")
            texts = [block.get("text") for block in blocks if isinstance(block, dict) and block.get("type") == "text"] if isinstance(blocks, list) else []
            reply = _text("".join(text for text in texts if isinstance(text, str))) or reply
        elif kind == "result":
            # A result that does not say whether it failed is not a success.
            failed = record.get("is_error")
            if failed is True:
                exit_code = 1
                errors.append(str(record.get("result") or record.get("subtype") or "the turn failed"))
            elif failed is False:
                exit_code = 0
                reply = _text(record.get("result")) or reply
            else:
                errors.append("the result record does not say whether the turn failed")
    return TurnResult(session, reply, model, version, exit_code, tuple(errors), compactions)


def _read_codex(output):
    session = reply = exit_code = None
    errors = []
    for record in _records(output):
        kind = record.get("type")
        if kind == "thread.started":
            session = record.get("thread_id") or session
        elif kind == "item.completed" and _part(record, "item").get("type") == "agent_message":
            reply = _text(record["item"].get("text")) or reply
        elif kind == "turn.completed":
            exit_code = 0
        elif kind in ("turn.failed", "error"):
            exit_code = 1
            message = str(_part(record, "error").get("message") or record.get("message") or "the turn failed")
            if message not in errors:
                errors.append(message)
    # Codex's events do not name the model that answered.
    return TurnResult(session, reply, None, None, exit_code, tuple(errors))


def _read_antigravity(output):
    session = reply = exit_code = None
    errors = []
    for record in _records(output):
        kind = record.get("event")
        if kind == "init":
            session = record.get("conversation_id") or session
        elif kind == "result":
            result = _part(record, "result")
            session = result.get("conversation_id") or session
            exit_code = 0 if result.get("status") == "SUCCESS" else 1
            reply = _text(result.get("response")) or reply
            if exit_code:
                errors.append(str(result.get("error") or result.get("status") or "the turn failed"))
    # Antigravity's events do not name the model that answered.
    return TurnResult(session, reply, None, None, exit_code, tuple(errors))


def grok_unfinished(record):
    """Say why an ``end`` record of Grok does not stand for a finished turn, or return None.

    A hook can stop a run, which still ends with "end" but carries the
    reason. A turn Grok gives up, as when a tool call needs an approval that
    a headless run cannot ask for, also ends with "end" and the process exits
    with status 0: only the stop reason tells it from a finished turn, which
    ends with "end_turn". Observed on 1.0.122.
    """
    if record.get("error"):
        return str(record["error"])
    reason = record.get("stopReason")
    # An end that names no stop reason is read as finished, as it was before
    # stop reasons were read: no such end has been observed to judge it by.
    if reason is None or reason == "end_turn":
        return None
    if not isinstance(reason, str) or not reason.strip():
        return "the tool ended the turn before it was finished and gave no stop reason that can be read"
    return f"the tool ended the turn before it was finished, with the stop reason {reason.strip()}"


def _read_grok(output):
    # Grok names no model that can be compared with the one asked for. Its
    # usage record names what the turn was billed under: on 1.0.122 a turn
    # asked for "grok-4.7" is billed as "grok-4.7-build", a name --model
    # itself refuses. So no model is reported, as for Codex and Antigravity.
    # Grok prints a message a few characters at a time and prints other
    # records between one message and the next: on 1.0.122 a word of intent,
    # the tool calls, then the answer. The pieces of one message are joined
    # as they stand, and the messages are set apart by a blank line.
    session = exit_code = None
    messages, chunks, errors = [], [], []
    for record in _records(output):
        kind = record.get("type")
        if kind == "text" and isinstance(record.get("data"), str):
            chunks.append(record["data"])
            continue
        messages.append("".join(chunks).strip())
        chunks = []
        if kind == "end":
            session = record.get("sessionId") or session
            unfinished = grok_unfinished(record)
            exit_code = 1 if unfinished else 0
            if unfinished:
                errors.append(unfinished)
        elif kind == "error":
            exit_code = 1
            errors.append(str(record.get("message") or "the turn failed"))
    messages.append("".join(chunks).strip())
    return TurnResult(session, _text("\n\n".join(message for message in messages if message)), None, None, exit_code, tuple(errors))


_READERS = {
    "copilot": _read_copilot,
    "claude": _read_claude,
    "codex": _read_codex,
    "antigravity": _read_antigravity,
    "grok": _read_grok,
}


def read_turn(provider_key, output):
    """Read the JSON lines a finished turn printed.

    The session identity and the model come from what the provider reported,
    never from what was requested.
    """
    reader = _READERS.get(provider_key)
    if reader is None:
        raise LaunchError(f"turn output reading is not implemented for {provider_key} yet")
    found = reader(output)
    # A tool's record may hold anything. A session, model or version that is not text is not one:
    # the turn then reports none, which the engine names, and no number or list reaches an agent's record.
    return replace(found, session=_text(found.session), model=_text(found.model), provider_version=_text(found.provider_version))
