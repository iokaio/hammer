"""What agents ask hammer to do, and the work they pass to each other.

An agent cannot run hammer: a headless turn has nobody to approve a command.
So an agent asks in its reply, in a fenced block tagged ``hammer-request``.
When the turn ends the engine hands the reply to ``take``, which records
each block as a request, refuses one that is malformed or not the sender's
to make, holds for the operator one that adds an agent or asks the operator
a question, and carries out the rest: it queues the text as input for the
agent the request names, exactly as ``hammer agent send`` would.

Work given to an agent is a task, and a task owes a report. A turn that
ends without one is reminded once; after that the task is marked silent and
whoever gave it is told. A pair shares a task: the writer's report goes to
the reviewer, whose verdict ends the task or returns it to the writer.

Every input hammer queues because an agent asked counts against the
campaign's limit. At the limit such inputs wait until the operator lets the
agents carry on, so agents never spend turns on each other without end.
"""

import re

from . import providers, store

REQUEST_FORMAT = "hammer request"
TASK_FORMAT = "hammer task"
STATE_FORMAT = "hammer requests state"
TURN_FORMAT = "hammer turn requests"
TAG = "hammer-request"
OPERATOR = "operator"
KINDS = ("add-agent", "assign", "report", "ask", "answer", "note")
# What any agent may ask; a coordinator may ask everything.
ANYONE = ("report", "ask", "answer", "note")
# For each kind: the headers it must have, and the ones it may have.
HEADERS = {
    "add-agent": (("name", "role"), ("set", "tool", "model")),
    "assign": (("task",), ("to", "pair")),
    "report": (("task", "outcome"), ()),
    "ask": ((), ("to",)),
    "answer": (("question",), ()),
    "note": ((), ()),
}
# The kinds that say nothing without text under their headers.
NEEDS_TEXT = ("assign", "report", "ask", "answer", "note")
TITLES = {
    "add-agent": "add an agent",
    "assign": "work for an agent",
    "report": "a report on a task",
    "ask": "a question",
    "answer": "an answer",
    "note": "a note for its ledger",
}
WAITING, DONE, DECLINED, REFUSED = "waiting", "done", "declined", "refused"
OPEN, SILENT, DISAGREED = "open", "silent", "disagreed"
OUTCOMES = ("done", "failed", "blocked")
VERDICTS = ("agree", "changes", "failed", "blocked")
# How often a reviewer may send a pair's task back before the two positions go to whoever gave the task.
ROUNDS = 3
REQUESTS_PER_REPLY = 20
# The bundled skill that says how an agent of a role works under hammer. Other roles need only the guide.
METHODS = {"coordinator": "hammer-coordinator", "peer-writer": "hammer-pair", "peer-reviewer": "hammer-pair"}
EXCERPT_CHARACTERS = 600

_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
_HEADER = re.compile(r"([a-z][a-z-]*)[ \t]*:[ \t]*(.*)")
_NUMBER = re.compile(r"\d{3,}")


# Reading a reply


def blocks(reply):
    """Return the request blocks of a reply, in order.

    Each is a dict: the first and last line it covers, its headers, its
    text, and ``problem`` when it cannot be read. A block quoted inside
    another fenced block is an example, not a request, and is left alone.
    """
    lines = (reply or "").splitlines()
    found, index = [], 0
    while index < len(lines):
        opened = _FENCE.fullmatch(lines[index])
        if not opened:
            index += 1
            continue
        fence, info = opened.group(1), opened.group(2).strip()
        end = index + 1
        while end < len(lines) and not _closes(lines[end], fence):
            end += 1
        if info == TAG:
            block = _read(lines[index + 1 : end])
            if end == len(lines):
                block["problem"] = f"the block is never closed: end it with a line of its own that holds only {fence}"
            found.append({"first": index, "last": min(end, len(lines) - 1), **block})
        index = end + 1
    return found


def _closes(line, fence):
    text = line.strip()
    return len(text) >= len(fence) and set(text) == {fence[0]} and len(line) - len(line.lstrip(" ")) <= 3


def _read(lines):
    """Return the headers and text of a block's lines: headers, an empty line, then text."""
    headers, problem, position = {}, None, 0
    while position < len(lines) and lines[position].strip():
        line = lines[position].strip()
        header = _HEADER.fullmatch(line)
        if not header:
            problem = problem or f"the line {line[:80]!r} is not a header of the form key: value; put an empty line between the headers and the text"
        elif header.group(1) in headers:
            problem = problem or f"the header {header.group(1)} is given twice"
        else:
            headers[header.group(1)] = header.group(2).strip()
        position += 1
    return {"headers": headers, "text": "\n".join(lines[position:]).strip(), "problem": problem}


def shown(reply, numbers):
    """Return a reply with each request block replaced by one line naming its request.

    ``numbers`` gives the request made from each block, in order. A reply
    whose blocks are not those that were recorded is returned as it is.
    """
    found = blocks(reply)
    if not found or len(found) != len(numbers):
        return reply
    lines = (reply or "").splitlines()
    for block, number in reversed(list(zip(found, numbers))):
        lines[block["first"] : block["last"] + 1] = [f"[Request {number}: {TITLES.get(block['headers'].get('kind'), 'a request hammer refused')}]"]
    return "\n".join(lines)


# Records


def _directory(campaign, part):
    return campaign.directory / part


def numbers(campaign):
    """Return the numbers of the campaign's requests, oldest first."""
    directory = _directory(campaign, "requests")
    if not directory.is_dir():
        return []
    return sorted(int(entry.stem) for entry in directory.iterdir() if entry.suffix == ".json" and _NUMBER.fullmatch(entry.stem))


def read(campaign, number):
    path = _directory(campaign, "requests") / f"{store.ordinal(number)}.json"
    if not path.exists():
        known = numbers(campaign)
        raise store.StoreError(f"campaign {campaign.name} has no request {number}; its requests are {f'{known[0]} to {known[-1]}' if known else 'none yet'}")
    return store.read_state(path, REQUEST_FORMAT)


def _write(campaign, request):
    directory = _directory(campaign, "requests")
    directory.mkdir(exist_ok=True)
    data = {key: value for key, value in request.items() if key not in ("format", "version")}
    store.write_state(directory / f"{store.ordinal(request['number'])}.json", REQUEST_FORMAT, data)


def listing(campaign):
    """Return every request of the campaign, oldest first."""
    return [read(campaign, number) for number in numbers(campaign)]


def tasks(campaign):
    """Return every task of the campaign, oldest first."""
    directory = _directory(campaign, "tasks")
    if not directory.is_dir():
        return []
    found = [store.read_state(path, TASK_FORMAT) for path in directory.iterdir() if path.suffix == ".json"]
    return sorted(found, key=lambda task: (task.get("request") or 0, task["name"]))


def _task(campaign, name):
    path = _directory(campaign, "tasks") / f"{name}.json"
    return store.read_state(path, TASK_FORMAT) if path.exists() else None


def _write_task(campaign, task):
    directory = _directory(campaign, "tasks")
    directory.mkdir(exist_ok=True)
    data = {key: value for key, value in task.items() if key not in ("format", "version")}
    store.write_state(directory / f"{task['name']}.json", TASK_FORMAT, data)


def _state(campaign):
    path = _directory(campaign, "requests") / "state.json"
    if not path.exists():
        return {"passed": 0, "held": []}
    data = store.read_state(path, STATE_FORMAT)
    return {"passed": int(data.get("passed") or 0), "held": list(data.get("held") or [])}


def _write_state(campaign, state):
    directory = _directory(campaign, "requests")
    directory.mkdir(exist_ok=True)
    store.write_state(directory / "state.json", STATE_FORMAT, state)


def of_turn(campaign, name, number):
    """Return the numbers of the requests made from one turn's reply, or None when the reply was not read yet."""
    path = store.turn_directory(campaign, name, number) / "requests.json"
    if not path.exists():
        return None
    return list(store.read_state(path, TURN_FORMAT).get("requests") or [])


# Delivering


def _seen(campaign, name, tag, turn=None):
    """True when an input carrying this tag is queued for the agent or was given to it: in one turn, or in any of its latest."""
    marked = f"[{tag}]"
    paths = []
    if turn is None:
        box = store.agent_directory(campaign, name) / "inbox"
        paths += [box / f"{store.ordinal(number)}.md" for number in store.inbox(campaign, name)]
        turns = store.turn_numbers(campaign, name)[-5:]
    else:
        turns = [turn]
    for number in turns:
        paths += store.turn_inputs(campaign, name, number)
    for path in paths:
        try:
            if path.read_text(encoding="utf-8", errors="replace").startswith(marked):
                return True
        except OSError:
            continue  # Taken into a turn this moment.
    return False


def _deliver(campaign, to, tag, text, counted=True, request=None):
    """Queue text as input for an agent, once; return whether it is there or waits at the limit.

    The tag opens the input and says what it answers. An input that counts
    against the campaign's limit waits, once the limit is reached, until the
    operator lets the agents carry on.
    """
    if _seen(campaign, to, tag):
        return True
    state = _state(campaign)
    if any(item["tag"] == tag and item["to"] == to for item in state["held"]):
        return False
    limit = store.open_campaign(campaign.home, campaign.name).agent_message_limit
    if counted and state["passed"] >= limit:
        state["held"].append({"to": to, "tag": tag, "text": text, "request": request})
        _write_state(campaign, state)
        return False
    store.queue(campaign, to, f"[{tag}] {text}")
    if counted:
        state["passed"] += 1
        _write_state(campaign, state)
    return True


def carry_on(campaign):
    """Start the count of passed messages again and deliver what waited; return what to tell the operator."""
    limit = store.open_campaign(campaign.home, campaign.name).agent_message_limit
    with store.requests_lock(campaign):
        state = _state(campaign)
        state["passed"] = 0
        _write_state(campaign, state)
        passed = 0
        for item in list(state["held"]):
            if state["passed"] >= limit:
                break
            # Queued before it is struck off the list, so that a stop between the two loses nothing; its tag keeps it from being queued twice.
            if not _seen(campaign, item["to"], item["tag"]):
                store.queue(campaign, item["to"], f"[{item['tag']}] {item['text']}")
            state["held"].remove(item)
            state["passed"] += 1
            _write_state(campaign, state)
            passed += 1
        left = len(state["held"])
    return (
        f"The agents carry on: {passed} message{'' if passed == 1 else 's'} that waited {'was' if passed == 1 else 'were'} delivered, and the count starts again at {passed} of {limit}."
        + (f" {left} still wait{'s' if left == 1 else ''}, because the limit is reached again." if left else "")
    )


# Checking a request


def _coordinators(campaign):
    return [agent["name"] for agent in store.agents(campaign) if agent.get("role") == "coordinator"]


def _pair(campaign, set_name):
    """Return (writer, reviewer) of a pair set, refusing a set that does not have exactly one of each."""
    members = {}
    for role, member in store.PAIR_ROLES.items():
        names = [agent["name"] for agent in store.agents(campaign) if agent.get("role") == role and agent.get("set") == set_name]
        if len(names) != 1:
            raise store.StoreError(f"pair set {set_name} has {len(names) or 'no'} {member}{'s' if len(names) > 1 else ''}{': ' + ', '.join(names) if names else ''}; a pair needs exactly one writer and one reviewer. Ask for the missing agent with a request of kind add-agent")
        members[member] = names[0]
    return members["writer"], members["reviewer"]


def _agent_named(campaign, name, sender, what):
    known = [agent["name"] for agent in store.agents(campaign)]
    if name not in known:
        raise store.StoreError(f"no agent is named {name!r}; the agents of this campaign are: {', '.join(known)}")
    if name == sender:
        raise store.StoreError(f"{what} cannot be addressed to yourself")
    return name


def _check(campaign, sender, block):
    """Return (kind, fields) of a block the sender may make, or raise why hammer refuses it."""
    if block["problem"]:
        raise store.StoreError(block["problem"])
    headers, text = dict(block["headers"]), block["text"]
    kind = headers.pop("kind", None)
    if kind not in KINDS:
        raise store.StoreError(f"the header kind is {kind!r}; it must be one of: {', '.join(KINDS)}" if kind else f"the block has no header kind; it must be one of: {', '.join(KINDS)}")
    if kind not in ANYONE and sender.get("role") != "coordinator":
        raise store.StoreError(f"only a coordinator may make a request of kind {kind}; you may use: {', '.join(ANYONE)}. Ask the coordinator or the operator with kind ask")
    required, optional = HEADERS[kind]
    unknown = sorted(set(headers) - set(required) - set(optional))
    if unknown:
        raise store.StoreError(
            f"a request of kind {kind} has no header{'s' if len(unknown) > 1 else ''} {', '.join(unknown)}; its headers are: {', '.join(('kind', *required, *optional))}. "
            "Put everything else in the text, after an empty line"
        )
    missing = [name for name in required if not headers.get(name)]
    if missing:
        raise store.StoreError(f"a request of kind {kind} needs the header {', '.join(missing)}")
    if kind in NEEDS_TEXT and not text:
        raise store.StoreError(f"a request of kind {kind} needs text under its headers, after an empty line")
    fields = {name: value for name, value in headers.items() if value}
    name = sender["name"]
    if kind == "add-agent":
        store.check_name("agent", fields["name"])
        if store.agent_directory(campaign, fields["name"]).exists():
            raise store.StoreError(f"an agent named {fields['name']} already exists in this campaign")
        store.check_role(fields["role"], fields.get("set"))
        if fields.get("tool") and fields["tool"] not in [item.key for item in providers.PROVIDERS]:
            raise store.StoreError(f"the tool {fields['tool']!r} is not one hammer knows; the tools are: {', '.join(item.key for item in providers.PROVIDERS)}")
    elif kind == "assign":
        store.check_name("task", fields["task"])
        if bool(fields.get("to")) == bool(fields.get("pair")):
            raise store.StoreError("a request of kind assign needs one of the headers to, naming an agent, and pair, naming a pair set")
        if fields.get("to"):
            _agent_named(campaign, fields["to"], name, "work")
        else:
            store.check_name("pair set", fields["pair"])
            _pair(campaign, fields["pair"])
        task = _task(campaign, fields["task"])
        if task and task["state"] == OPEN:
            raise store.StoreError(f"task {fields['task']} is open and {task['with']} has it; wait for its report, or give this work another task name")
    elif kind == "report":
        task = _task(campaign, fields["task"])
        if not task:
            raise store.StoreError(f"there is no task named {fields['task']!r}; the tasks you have: {', '.join(item['name'] for item in tasks(campaign) if item['with'] == name and item['state'] in (OPEN, SILENT)) or 'none'}")
        if task["state"] not in (OPEN, SILENT) or task["with"] != name:
            raise store.StoreError(f"task {task['name']} is not yours to report on now: it is {task['state']}" + (f" and {task['with']} has it" if task["state"] in (OPEN, SILENT) else ""))
        allowed = VERDICTS if task.get("pair") and task["pair"]["reviewer"] == name else OUTCOMES
        if fields["outcome"] not in allowed:
            raise store.StoreError(f"the outcome is {fields['outcome']!r}; for this task yours must be one of: {', '.join(allowed)}")
    elif kind == "ask":
        to = fields.get("to")
        if not to:
            others = [known for known in _coordinators(campaign) if known != name]
            to = others[0] if len(others) == 1 and sender.get("role") != "coordinator" else OPERATOR
        elif to != OPERATOR:
            _agent_named(campaign, to, name, "a question")
        fields["to"] = to
    elif kind == "answer":
        if not fields["question"].isdigit():
            raise store.StoreError(f"the header question is {fields['question']!r}; it must be the number of the request that asked you")
        fields["question"] = int(fields["question"])
        try:
            question = read(campaign, fields["question"])
        except store.StoreError:
            question = None
        if not question or question["kind"] != "ask" or question["fields"].get("to") != name:
            raise store.StoreError(f"request {fields['question']} is not a question that was put to you")
        if question.get("answered"):
            raise store.StoreError(f"question {fields['question']} was already answered, by request {question['answered']}")
    return kind, fields


# Carrying out


def _said(text):
    text = (text or "").strip()
    return text if len(text) <= EXCERPT_CHARACTERS else text[:EXCERPT_CHARACTERS].rstrip() + " ..."


REPORT_FORM = """```hammer-request
kind: report
task: {task}
outcome: {outcome}

{words}
```"""


def _work(campaign, request, task, to, opening, closing=""):
    """Give a task's present holder its work, with the form of the report the work owes."""
    reviewer = bool(task.get("pair")) and task["pair"]["reviewer"] == to
    form = REPORT_FORM.format(task=task["name"], outcome="agree" if reviewer else "done", words="What you found and how you checked it." if reviewer else "What you did and how you checked it.")
    others = "Use outcome changes, with what must change, to send it back to the writer" if reviewer else "Use outcome failed or blocked when that is the case"
    text = (
        f"{opening}\n\nThis task owes a report. When you have finished, end your final reply with this block, then end your turn:\n\n{form}\n\n"
        f"{others}, and a request of kind ask when you need an answer first.{closing}"
    )
    task.update({"with": to, "tag": f"hammer request {request['number']}", "seen": None, "reminded": None})
    _write_task(campaign, task)
    return _deliver(campaign, to, task["tag"], text, True, request["number"])


def _carry_out(campaign, request):
    """Do what an accepted request asks, and return in words what was done."""
    kind, fields, text, sender, number = request["kind"], request["fields"], request["text"], request["from"], request["number"]
    tag = f"hammer request {number}"
    if kind == "note":
        ledger = store.ledger(campaign, sender)
        marked = f"(request {number}, noted by {sender} itself in turn {request['turn']})"
        if not ledger.exists() or marked not in ledger.read_text(encoding="utf-8", errors="replace"):
            store.note(campaign, sender, f"{text}\n\n{marked}")
        return f"added to the ledger of {sender}"
    if kind == "assign":
        previous = _task(campaign, fields["task"])
        if previous and previous.get("request") == number:
            task = previous  # Read again after an interruption: the task was already made.
        else:
            pair = None
            if fields.get("pair"):
                writer, reviewer = _pair(campaign, fields["pair"])
                pair = {"set": fields["pair"], "writer": writer, "reviewer": reviewer}
            task = {
                "name": fields["task"], "by": sender, "agent": pair["writer"] if pair else fields["to"], "pair": pair, "state": OPEN,
                "brief": text, "created": store.now(), "request": number, "rounds": 0, "reports": [], "positions": {},
            }
        to = task["agent"]
        if task["pair"]:
            there = _work(campaign, request, task, to, f"{sender} gives the pair {task['pair']['set']} the task {task['name']}. You write; {task['pair']['reviewer']} reviews what you report.", f"\n\nThe task:\n\n{text}")
            done = f"given to the pair {task['pair']['set']}: {to} writes and {task['pair']['reviewer']} reviews"
        else:
            there = _work(campaign, request, task, to, f"{sender} gives you the task {task['name']}.", f"\n\nThe task:\n\n{text}")
            done = f"given to {to} as task {task['name']}"
        return done + ("" if there else "; its message waits, because the limit on messages between agents is reached")
    if kind == "report":
        task = _task(campaign, fields["task"])
        outcome, pair, by = fields["outcome"], task.get("pair"), task["by"]
        # Carried out a second time, after a stop before the request was marked done, a report opens no second round.
        first = number not in task["reports"]
        if first:
            task["reports"].append(number)
        task["positions"][sender] = text
        if pair and sender == pair["writer"] and outcome == "done":
            task["rounds"] += 1 if first else 0
            task["state"] = OPEN
            there = _work(
                campaign, request, task, pair["reviewer"],
                f"Review the task {task['name']}, round {task['rounds']} of {ROUNDS}. {by} gave it to {sender}, who reports it done.",
                f"\n\nThe task was:\n\n{task['brief']}\n\n{sender} reports:\n\n{text}",
            )
            return f"sent to {pair['reviewer']} for review, round {task['rounds']} of {ROUNDS}" + ("" if there else "; its message waits at the limit")
        if pair and sender == pair["reviewer"] and outcome == "changes" and task["rounds"] < ROUNDS:
            task["state"] = OPEN
            there = _work(
                campaign, request, task, pair["writer"],
                f"{sender} reviewed the task {task['name']} and asks for changes, in round {task['rounds']} of {ROUNDS}.",
                f"\n\n{sender} says:\n\n{text}",
            )
            return f"sent back to {pair['writer']} for changes" + ("" if there else "; its message waits at the limit")
        if pair and sender == pair["reviewer"] and outcome == "changes":
            state, words = DISAGREED, f"The pair {pair['set']} did not agree on the task {task['name']} in {ROUNDS} rounds. Decide between them, or ask the operator."
        elif pair and sender == pair["reviewer"] and outcome == "agree":
            state, words = "done", f"The pair {pair['set']} finished the task {task['name']}: {pair['writer']} wrote and {sender} agrees."
        else:
            state, words = outcome, f"{sender} reports the task {task['name']} as {outcome}."
        task.update({"state": state, "with": None, "reminded": None})
        _write_task(campaign, task)
        if pair:
            others = "\n\n".join(f"{name} last said:\n\n{said}" for name, said in task["positions"].items() if name != sender)
            words += f"\n\n{sender} says:\n\n{text}" + (f"\n\n{others}" if others else "")
        else:
            words += f"\n\n{text}"
        there = _deliver(campaign, by, tag, words, True, number) if by != OPERATOR else True
        return f"task {task['name']} is {state}, and {by} was told" + ("" if there else "; its message waits at the limit")
    if kind == "ask":
        there = _deliver(
            campaign, fields["to"], tag,
            f"{sender} asks you a question and waits for the answer:\n\n{text}\n\nAnswer in your final reply with this block:\n\n```hammer-request\nkind: answer\nquestion: {number}\n\nYour answer.\n```",
            True, number,
        )
        return f"put to {fields['to']}" + ("" if there else "; its message waits at the limit")
    if kind == "answer":
        question = read(campaign, fields["question"])
        question["answered"] = number
        _write(campaign, question)
        there = _deliver(campaign, question["from"], tag, f"{sender} answers your question, request {question['number']}:\n\n{text}", True, number)
        return f"given to {question['from']}" + ("" if there else "; its message waits at the limit")
    raise store.StoreError(f"hammer cannot carry out a request of kind {kind}")


def _slot(found, role, set_name):
    if role in store.PAIR_ROLES:
        return found.pairs.get(set_name or store.DEFAULT_SET, {}).get(store.PAIR_ROLES[role], {})
    return found.roles.get(role, {})


def choice(campaign, role, set_name=None, tool=None, model=None):
    """Return the tool and model an agent of this role would use, given what a request or the operator names.

    What is named wins; else the role's own; else the default tool and the
    model set for the tool. Either is None where nothing says.
    """
    found = store.configuration(store.configuration_files(campaign.home, campaign))
    slot = _slot(found, role, set_name)
    tool = tool or slot.get("provider") or found.default_provider or None
    held = slot.get("model") if (slot.get("provider") or found.default_provider) == tool else None
    return tool, model or held or (found.models.get(tool) if tool else None) or None


def _add_agent(campaign, fields, tool, model):
    """Add the agent a request names, on the tool and model the operator approved; return what was done.

    The tool and model of a role belong to the role, so every agent of one
    role or pair set shares them. A choice that differs from what the role
    uses is saved for this campaign, unless another agent already uses that
    role: then it is refused, because it would change that agent's tool.
    """
    name, role = fields["name"], fields["role"]
    set_name = (fields.get("set") or store.DEFAULT_SET) if role in store.PAIR_ROLES else None
    store.check_name("agent", name)
    if store.agent_directory(campaign, name).exists():
        raise store.StoreError(f"an agent named {name} already exists in campaign {campaign.name}")
    files = store.configuration_files(campaign.home, campaign)
    found = store.configuration(files)
    slot, table, label = _slot(found, role, set_name), store.role_table(role, set_name), store.role_label(role, set_name)
    suggested = fields.get("model")
    if tool and tool != choice(campaign, role, set_name, fields.get("tool"))[0]:
        # The model a request suggests goes with the tool it would have used, not with another the operator chose.
        suggested = None
    tool, model = choice(campaign, role, set_name, tool or fields.get("tool"), model or suggested)
    if not tool:
        raise store.StoreError(f"choose the AI tool for {name}: the role {label} has none, and neither has the request")
    if tool not in [item.key for item in providers.PROVIDERS]:
        raise store.StoreError(f"the tool {tool!r} is not one hammer knows; the tools are: {', '.join(item.key for item in providers.PROVIDERS)}")
    if not model:
        raise store.StoreError(f"choose the model to ask {tool} for: the role {label} has none for it, and neither has the request. hammer models {tool} lists names")
    now_tool = slot.get("provider") or found.default_provider
    now_model = (slot.get("model") or found.models.get(now_tool)) if now_tool else None
    changes = {}
    if tool != now_tool or (set_name and set_name != store.DEFAULT_SET and set_name not in found.pairs):
        changes[f"{table}.provider"] = tool
    if model != now_model or tool != now_tool:
        changes[f"{table}.model"] = model
    if changes and (tool != now_tool or model != now_model):
        sharing = [agent["name"] for agent in store.agents(campaign) if agent.get("role") == role and agent.get("set") == set_name]
        if sharing and now_tool and now_model:
            raise store.StoreError(
                f"{label} already runs on {now_tool} with model {now_model}, and {', '.join(sharing)} uses it. Approve with that tool and model, "
                f"or change it for all of them under Roles and models" + (", or have the request name another pair set" if set_name else "")
            )
    if changes:
        store.set_values(files[-1], changes)
    agent = store.add_agent(campaign, name, None, role, set_name)
    profile = store.assignment(campaign, agent)
    return f"{name} was added as {store.assigned(agent)}, on {profile.provider} with model {profile.model}"


# What the engine calls when a turn ends


def take(campaign, name, number, result):
    """Read the requests of a turn that has ended and act on them; return lines for the engine to print.

    Doing this twice changes nothing: the engine may have stopped between
    recording the turn and this.
    """
    with store.requests_lock(campaign):
        if of_turn(campaign, name, number) is not None:
            return []
        sender = store.read_agent(campaign, name)
        said, made = [], []
        completed = result.get("outcome") == "completed" and sender["status"] != "blocked"
        existing = {request["index"]: request for request in listing(campaign) if request["from"] == name and request["turn"] == number}
        found = blocks(result.get("reply")) if completed else []
        for index, block in enumerate(found):
            request = existing.get(index)
            if request is None:
                request = {
                    "number": max(numbers(campaign), default=0) + 1, "from": name, "turn": number, "index": index, "created": store.now(),
                    "kind": block["headers"].get("kind"), "fields": {key: value for key, value in block["headers"].items() if key != "kind"},
                    "text": block["text"], "state": None, "reason": None, "result": None, "decided": None, "told": False,
                }
                try:
                    if index >= REQUESTS_PER_REPLY:
                        raise store.StoreError(f"a reply may hold {REQUESTS_PER_REPLY} requests, and this is one more")
                    request["kind"], request["fields"] = _check(campaign, sender, block)
                except store.StoreError as exc:
                    request.update(state=REFUSED, reason=str(exc))
                else:
                    held = request["kind"] == "add-agent" or (request["kind"] == "ask" and request["fields"]["to"] == OPERATOR)
                    request["state"] = WAITING if held else "accepted"
                _write(campaign, request)
            if request["state"] == "accepted":
                try:
                    request.update(state=DONE, result=_carry_out(campaign, request), decided={"by": "hammer", "at": store.now()})
                except store.StoreError as exc:
                    request.update(state=REFUSED, reason=str(exc))
                _write(campaign, request)
            made.append(request["number"])
            what = TITLES.get(request["kind"], "a request")
            said.append(f"{name}: request {request['number']}, {what}: " + {WAITING: "waits for you", DONE: request["result"] or "done", REFUSED: f"refused ({request['reason']})"}.get(request["state"], request["state"]))
        kinds = {read(campaign, item)["kind"] for item in made if read(campaign, item)["state"] != REFUSED}
        said += _owed(campaign, name, number, completed, result, kinds)
        _tell(campaign, name, number)
        store.write_state(store.turn_directory(campaign, name, number) / "requests.json", TURN_FORMAT, {"requests": made})
        if any(read(campaign, item)["state"] == WAITING for item in made):
            said.append(f"{name} waits for you: hammer request list {campaign.name}")
        return said


def _owed(campaign, name, number, completed, result, kinds):
    """Check what the turn owed for the tasks its agent has, and return lines for the engine to print."""
    said = []
    for task in tasks(campaign):
        if task["state"] != OPEN or task["with"] != name:
            continue
        if task["seen"] is None:
            if not _seen(campaign, name, task["tag"], number):
                continue  # The agent has not been given this task yet.
            task["seen"] = number
        by = task["by"]
        if not completed:
            # A turn that did not complete leaves its agent blocked: whoever gave the task should know.
            if by != OPERATOR and by != name:
                _deliver(
                    campaign, by, f"hammer notice, {name} turn {number}",
                    f"Turn {number} of {name} ended as {result.get('outcome')} while it had the task {task['name']}: {result.get('reason') or 'no reason was recorded'}. "
                    f"{name} is blocked until the operator retries or releases it. You need not act, unless you want to give the task to another agent under a new task name.",
                )
            said.append(f"{name}: its turn did not complete while it had the task {task['name']}; {by} was told")
        elif "ask" in kinds:
            task["reminded"] = None  # It waits for an answer, which is not silence.
        elif task["reminded"] is None:
            task["reminded"] = number
            _deliver(
                campaign, name, f"hammer reminder, turn {number}",
                f"Your turn {number} ended without a report on the task {task['name']}, which {by} gave you. A task owes a report. "
                f"If it is finished, or cannot be, end your reply with a request of kind report for the task {task['name']}; if you need an answer first, use kind ask. "
                "hammer reminds you once: after another turn without either, whoever gave you the task is told that you went silent.",
            )
            said.append(f"{name}: turn {number} ended without a report on the task {task['name']}; it was reminded")
        else:
            task.update({"state": SILENT, "silent_turn": number})
            if by != OPERATOR and by != name:
                _deliver(
                    campaign, by, f"hammer notice, {name} turn {number}",
                    f"{name} ended turn {number} without a report on the task {task['name']}, after one reminder. Its last reply began:\n\n{_said(result.get('reply')) or '(no reply)'}\n\n"
                    f"The task is marked silent. {name} may still report on it. You can give the work again under a new task name, or ask the operator.",
                )
            said.append(f"{name}: silent on the task {task['name']} after a reminder; {by} was told")
        _write_task(campaign, task)
    return said


def _tell(campaign, name, turn, by_operator=False):
    """Tell an agent what became of the requests of one of its turns, in one input, once all of them are decided."""
    mine = [request for request in listing(campaign) if request["from"] == name and request["turn"] == turn]
    if any(request["state"] in (WAITING, "accepted", None) for request in mine):
        return
    due = [
        request
        for request in mine
        if not request["told"] and (request["state"] in (REFUSED, DECLINED) or (request["state"] == DONE and (request["kind"] == "add-agent" or request.get("answer") is not None)))
    ]
    if not due:
        return
    lines = [f"hammer's answers to the requests in your turn {turn}:", ""]
    for request in due:
        what = f"Request {request['number']}, {TITLES.get(request['kind'], 'a request')}"
        if request["state"] == REFUSED:
            lines.append(f"- {what}: refused. {request['reason']}. Nothing was done for it; correct it and ask again if it is still needed.")
        elif request["state"] == DECLINED:
            lines.append(f"- {what}: the operator declined it" + (f", and says: {request['reason']}" if request["reason"] else "."))
        elif request["kind"] == "add-agent":
            lines.append(f"- {what}: done. {request['result']}. You can give it work now.")
        else:
            lines += [f"- {what}: the operator answers:", "", request["answer"], ""]
    counted = not by_operator and all(request["state"] == REFUSED for request in due)
    _deliver(campaign, name, f"hammer reply to your turn {turn}", "\n".join(lines).rstrip(), counted)
    for request in due:
        request["told"] = True
        _write(campaign, request)


# What the operator does


def _waiting(campaign, number, kinds, verb):
    request = read(campaign, number)
    if request["state"] != WAITING:
        raise store.StoreError(f"request {number} does not wait for you: it is {request['state']}")
    if request["kind"] not in kinds:
        raise store.StoreError(
            f"request {number} is {TITLES[request['kind']]}, which is not something to {verb}; "
            + (f"answer it: hammer request answer {campaign.name} {number} \"...\"" if request["kind"] == "ask" else f"approve or decline it: hammer request approve {campaign.name} {number}")
        )
    return request


def approve(campaign, number, tool=None, model=None):
    """Carry out a request that waited for the operator; return what to tell them."""
    with store.requests_lock(campaign):
        request = _waiting(campaign, number, ("add-agent",), "approve")
        done = _add_agent(campaign, request["fields"], tool or None, model or None)
        request.update(state=DONE, result=done, decided={"by": OPERATOR, "at": store.now()})
        _write(campaign, request)
        _tell(campaign, request["from"], request["turn"], by_operator=True)
    return f"Approved request {number}: {done}. {request['from']} is told in its next turn."


def decline(campaign, number, reason=""):
    """Turn down a request that waited for the operator; return what to tell them."""
    with store.requests_lock(campaign):
        request = _waiting(campaign, number, ("add-agent", "ask"), "decline")
        request.update(state=DECLINED, reason=reason.strip() or None, decided={"by": OPERATOR, "at": store.now()})
        _write(campaign, request)
        _tell(campaign, request["from"], request["turn"], by_operator=True)
    return f"Declined request {number}. {request['from']} is told in its next turn" + (", with your reason." if reason.strip() else ".")


def answer(campaign, number, text):
    """Answer a question an agent put to the operator; return what to tell them."""
    if not text.strip():
        raise store.StoreError("the answer is empty")
    with store.requests_lock(campaign):
        request = _waiting(campaign, number, ("ask",), "answer")
        request.update(state=DONE, answer=text.strip(), result="answered by the operator", decided={"by": OPERATOR, "at": store.now()})
        _write(campaign, request)
        _tell(campaign, request["from"], request["turn"], by_operator=True)
    return f"Answered request {number}. {request['from']} is given your answer in its next turn."


def summary(campaign):
    """Return what the page and the commands show of requests and tasks: what waits, what is held back, and the work."""
    found = listing(campaign)
    state = _state(campaign)
    return {
        "waiting": [card(campaign, request) for request in found if request["state"] == WAITING],
        "held": len(state["held"]),
        # Whom each held message is for, and the request it came from.
        "holding": [{"to": item["to"], "request": item.get("request")} for item in state["held"]],
        "passed": state["passed"],
        "limit": store.open_campaign(campaign.home, campaign.name).agent_message_limit,
        "tasks": [
            {key: task.get(key) for key in ("name", "by", "agent", "pair", "with", "state", "rounds", "reminded", "request")}
            for task in tasks(campaign)
        ],
        "questions": [request["number"] for request in found if request["kind"] == "ask" and request["state"] == DONE and not request.get("answered") and request["fields"].get("to") != OPERATOR],
        # Changes whenever a request is made or decided, so the page knows to read the turns again.
        "stamp": "/".join(str(sum(1 for request in found if request["state"] == state)) for state in (WAITING, DONE, DECLINED, REFUSED)),
    }


def line(request):
    """Return one line that says what a request asks."""
    kind, fields = request["kind"], request["fields"] if isinstance(request["fields"], dict) else {}
    first = next((part.strip() for part in (request.get("text") or "").splitlines() if part.strip()), "")
    first = first if len(first) <= 100 else first[:100].rstrip() + " ..."
    if request["state"] == REFUSED:
        # What it asked may be malformed: show it as it was written.
        return ", ".join(f"{key} {value}" for key, value in fields.items()) or first
    if kind == "add-agent":
        return f"add {fields['name']} as {fields['role']}" + (f" of pair set {fields['set']}" if fields.get("set") else "")
    if kind == "assign":
        return f"task {fields['task']} for " + (f"the pair {fields['pair']}" if fields.get("pair") else fields["to"])
    if kind == "report":
        return f"task {fields['task']}: {fields['outcome']}"
    if kind == "ask":
        return f"to {'you' if fields['to'] == OPERATOR else fields['to']}: {first}"
    if kind == "answer":
        return f"to question {fields['question']}: {first}"
    return first


def card(campaign, request):
    """Return one request as the page and ``--json`` show it, with the tool and model an approval would use."""
    shown_request = {key: request.get(key) for key in ("number", "from", "turn", "kind", "fields", "text", "state", "reason", "result", "answer", "answered", "decided", "created")}
    shown_request["title"] = TITLES.get(request["kind"], "a request hammer refused")
    shown_request["line"] = line(request)
    if request["kind"] == "add-agent" and request["state"] == WAITING:
        fields = request["fields"]
        try:
            tool, model = choice(campaign, fields["role"], fields.get("set"), fields.get("tool"), fields.get("model"))
        except store.StoreError:
            tool, model = fields.get("tool"), fields.get("model")
        shown_request["would_use"] = {"tool": tool, "model": model}
    return shown_request


# What a brief tells an agent


FORM = """```hammer-request
kind: KIND
header: value

Free text.
```"""

GUIDE = {
    "add-agent": "kind: add-agent. Headers: name and role, and set for a peer role; tool and model may be added as suggestions, which the operator may change. Text: what the agent is for. It waits for the operator's approval.",
    "assign": "kind: assign. Headers: task, a short name of lower-case words joined by hyphens, and either to, naming an agent, or pair, naming a pair set. Text: the whole brief, because the agent sees nothing else of yours.",
    "report": "kind: report. Headers: task and outcome (done, failed or blocked; a pair's reviewer uses agree or changes). Text: what you did and how you checked it.",
    "ask": "kind: ask. Headers: none, or to, naming an agent or operator; without it the question goes to {asked}. Text: the question. You are given the answer in a later turn.",
    "answer": "kind: answer. Headers: question, the number of the request that asked you. Text: the answer.",
    "note": "kind: note. Headers: none. Text: a decision and its reason. It is kept in your ledger, which every fresh session of yours is given.",
}


def guide(campaign, agent):
    """Return how this agent asks hammer for things: the form, and the kinds it may use."""
    coordinator = agent.get("role") == "coordinator"
    others = [name for name in _coordinators(campaign) if name != agent["name"]]
    asked = f"the coordinator, {others[0]}" if len(others) == 1 and not coordinator else "the operator"
    kinds = KINDS if coordinator else ANYONE
    lines = [
        "## How to ask hammer for something",
        "",
        "You cannot run hammer, and you reach nobody by running a command. To ask for something, put a request block in your final reply: "
        f"a line of three backticks followed by {TAG}, header lines of the form key: value, an empty line, free text, and a closing line of three backticks. "
        "A kind has only the headers listed for it: everything else is text, after the empty line.",
        "",
        FORM,
        "",
        "A reply may hold several blocks. hammer reads them when your turn ends, and tells you in a later turn what it refused and what the operator decided. "
        "After asking, end your turn: never wait, and never look for an answer yourself. hammer starts your next turn when there is something for you. "
        "If your text holds a line of three backticks, open and close the block with four.",
        "",
        "The kinds you may use:",
        "",
        *(f"- {GUIDE[kind].format(asked=asked)}" for kind in kinds),
    ]
    if coordinator:
        lines += [
            "",
            "You coordinate: give work to other agents as tasks and read their reports. Every task owes a report, and hammer tells you when an agent goes silent or its turn fails. "
            f"A pair is a writer and a reviewer in one pair set: give a pair a task and hammer passes the writer's report to the reviewer, and back, for up to {ROUNDS} rounds. "
            "Give writers work on different files, because all agents share one directory.",
        ]
    return "\n".join(lines)


def standing(campaign, agent):
    """Return what this agent should know of the campaign now: for a coordinator the agents and the work, for another its own tasks."""
    name, lines = agent["name"], []
    every = tasks(campaign)
    if agent.get("role") == "coordinator":
        lines += ["## The campaign now", "", "Agents:"]
        for other in store.agents(campaign):
            lines.append(f"- {other['name']}: {store.assigned(other)}" + (" (you)" if other["name"] == name else f", {store.status(campaign, other)}"))
        mine = [task for task in every if task["by"] == name]
        if mine:
            lines += ["", "Tasks you gave:"]
            lines += [f"- {task['name']}: {task['state']}" + (f", with {task['with']}" if task["with"] else "") + (f", pair {task['pair']['set']}, round {task['rounds']} of {ROUNDS}" if task["pair"] else "") for task in mine]
        waiting = [request for request in listing(campaign) if request["state"] == WAITING and request["from"] == name]
        if waiting:
            lines += ["", "Waiting for the operator: " + ", ".join(f"request {request['number']} ({TITLES[request['kind']]})" for request in waiting) + ". You are told when they are decided."]
    held = [task for task in every if task["with"] == name and task["state"] in (OPEN, SILENT)]
    if held:
        lines += ["" if lines else "## Your tasks", *([] if lines else [""]), "Tasks you have, each of which owes a report: " + ", ".join(f"{task['name']} (from {task['by']})" for task in held) + "."]
    asked = [request for request in listing(campaign) if request["kind"] == "ask" and request["state"] == DONE and not request.get("answered") and request["fields"].get("to") == name]
    if asked:
        lines += ["", "Questions put to you and not answered: " + ", ".join(f"request {request['number']} from {request['from']}" for request in asked) + "."]
    return "\n".join(lines).strip()
