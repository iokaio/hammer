"""Check hammer against the AI tools installed on this machine, alone and together.

Development tool. It runs small real turns, so it uses each tool's account
and is not part of the test suite. Everything it does goes through the
commands an operator or a script would type, in a hammer home of its own.

    python tools/live_check.py --model copilot=MODEL --model codex=MODEL ...

Give each tool to check with the model to ask it for, named as the tool
itself accepts it. Nine kinds of check run:

alone     One campaign for each tool. ``hammer ask`` twice: the second turn
          must recall a word from the first, which shows the session was
          resumed.
together  One campaign whose agents are each on a different tool, all given
          input and run by one engine at once, twice.
relay     For each tool and the next one in the list, a writer on the first
          and a reviewer on the second: the writer's reply, as hammer
          recorded it, becomes the reviewer's input.
promises  Each tool answers an ordinary question, then deliberately promises
          a request without making it. Only the promise should get a follow-up.
          The agent's request for a new agent must wait for the operator.
requests  One campaign for each tool, with every agent on it: a coordinator,
          a second agent, and a writer and a reviewer in one pair set. The
          agents are told in plain words what to ask hammer for, and the
          check reads from hammer's records whether each thing an agent may
          ask for arrived and was carried out: a new agent, which waits for
          the operator; a task for an agent and its report as done; a report
          as failed; a task for a pair, on which the reviewer asks for
          changes and then agrees; a question for the operator and the
          answer; a note in the agent's own ledger; a task for the agent the
          operator approved; and a question from one agent to another, with
          its answer. One line is printed for each. Nothing tells the agents
          the form of a request but the brief hammer writes.
mixed     The same, in one campaign whose agents are each on a different
          tool, so that each request passes from one tool to another.
decisions One campaign for each tool, with every agent on it and hammer's own
          agent, SysQ, on it too; then one campaign with each on a different
          tool. Agents are told to make deliberate mistakes: a report whose
          header is named wrongly, a report in plain words with no block, a
          reply that reports nothing, and a task whose name is not a name.
          The check reads from hammer's records what SysQ made of each and
          what hammer then did: the first two are carried out, the third is
          reminded as usual, and the fourth waits until the operator applies
          it. The campaigns of the other kinds never ask SysQ, so that they
          check hammer's rules alone.
pair      Two campaigns for each tool, each with a coordinator alone that may
          use only the tools its own tool allows without asking. In the
          words an operator would type, naming a model and a tool and no
          form, it is asked for a writer and a reviewer: in one campaign as
          its first input, in the other in a session that has already had a
          turn. The turn must complete, and both requests must wait for the
          operator, each with the tool and the model the words name. Claude
          Code and Antigravity must be installed, and are given no turn
          unless they are named.
tools     Two campaigns for each tool, one that restricts it and one with full
          access, each with a coordinator alone. In its first turn it looks
          up models with hammer's tools, asks for an agent under a name that
          cannot be one, and asks again with a right name once it is refused.
          In its second turn, which continues the session, it saves a note
          and asks the operator a question. The check reads from hammer's
          records that every call was answered in its turn, that nothing was
          asked with a block, that the agent and the question wait for the
          operator, and that the note is in the ledger. Agent tools are
          turned on for these campaigns, whatever the default is, and an AI
          tool that does not get them fails.

The campaigns of the other kinds keep hammer's default. ``--agent-tools off``
runs them with request blocks only, and ``--agent-tools on`` with tools.

Record what this prints, with each tool's version, in docs/compatibility.rst.
"""

import argparse
import itertools
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SOURCE))

from hammer import VERSION_LINE, providers  # noqa: E402

# The agents of the campaign in which every tool works at once: (agent, role, pair set, configuration key).
SEATS = (
    ("lead", "coordinator", None, "roles.coordinator"),
    ("checker", "coordinator-reviewer", None, "roles.coordinator-reviewer"),
    ("fixer", "troubleshooter", None, "roles.troubleshooter"),
    ("writer", "peer-writer", "a", "pairs.a.writer"),
    ("reviewer", "peer-reviewer", "a", "pairs.a.reviewer"),
)
# The agents of the campaign that checks requests; helper is the one the coordinator asks for.
REQUEST_SEATS = ("lead", "checker", "writer", "reviewer", "helper")
KINDS = ("alone", "together", "relay", "promises", "requests", "mixed", "decisions", "pair", "tools")
WORDS = ("walnut", "copper", "meadow", "lantern", "harbor", "pebble", "violet", "thistle", "ember", "quartz")


class Check:
    """Runs hammer commands in one home and collects what was checked."""

    def __init__(self, home, minutes, agent_tools=None):
        self.home, self.minutes, self.agent_tools = Path(home), minutes, agent_tools
        self.results = []

    def hammer(self, *arguments, cwd=None, check=True):
        """Run one hammer command; return (exit status, standard output, standard error)."""
        environment = dict(os.environ, HAMMER_HOME=str(self.home), PYTHONPATH=str(SOURCE), PYTHONUTF8="1")
        done = subprocess.run(
            [sys.executable, "-m", "hammer", *arguments],
            cwd=cwd,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=self.minutes * 60 + 120,
        )
        if check and done.returncode:
            raise RuntimeError(f"hammer {' '.join(arguments)} ended with {done.returncode}: {done.stderr.strip() or done.stdout.strip()}")
        return done.returncode, done.stdout, done.stderr

    def campaign(self, name, decisions="off", access="--restricted", agent_tools=None):
        """Start a campaign in a new empty directory; return that directory. Only a check of SysQ has hammer ask it."""
        workspace = self.home.parent / "work" / name
        workspace.mkdir(parents=True)
        self.hammer("campaign", "new", name, "--workspace", str(workspace), access, "--time-limit", str(self.minutes), "--decisions", decisions)
        if agent_tools or self.agent_tools:
            self.hammer("campaign", "agent-tools", name, agent_tools or self.agent_tools)
        return workspace

    def turn(self, campaign, agent):
        """Return the agent's newest turn as ``hammer agent show --json`` prints it."""
        return json.loads(self.hammer("agent", "show", campaign, agent, "--json")[1])

    def agent(self, campaign, agent):
        """Return the agent as ``hammer campaign status --json`` prints it."""
        return next(item for item in json.loads(self.hammer("campaign", "status", campaign, "--json")[1])["agents"] if item["name"] == agent)

    def record(self, kind, what, problems, detail=""):
        self.results.append((kind, what, problems, detail))
        print(f"  {'ok    ' if not problems else 'FAILED'}  {what}{f'  ({detail})' if detail else ''}", flush=True)
        for problem in problems:
            print(f"          {problem}", flush=True)


def _why(errors):
    """Return the line of a command's standard error that gives the reason, or its last line."""
    lines = [line.strip() for line in errors.splitlines() if line.strip()]
    reasons = [line for line in lines if line.startswith("hammer:") or ", turn " in line]
    return (reasons[-1] if reasons else lines[-1] if lines else "nothing on standard error")[:400]


def _said(reply, word):
    return word in (reply or "").lower()


def _turn_problems(turn, tool, word, what):
    """Return what is wrong with a turn that should have completed on ``tool`` with ``word`` in its reply."""
    problems = []
    if turn["outcome"] != "completed" or turn["reason"]:
        problems.append(f"{what}: turn {turn['number']} {turn['outcome']}: {turn['reason'] or 'no reason on record'}")
    elif not _said(turn["reply"], word):
        problems.append(f"{what}: the reply does not hold {word!r}: {(turn['reply'] or '').strip()[:200]!r}")
    if turn["provider"] != tool:
        problems.append(f"{what}: the turn asked for {turn['provider']}, not {tool}")
    return problems


def alone(check, tool, model, word):
    """One tool, one agent, two turns through ``hammer ask``; the second must recall the first."""
    name = f"alone-{tool}"
    workspace = check.campaign(name)
    check.hammer("config", "set", "--campaign", name, "roles.coordinator.provider", tool)
    problems = []
    started = time.monotonic()
    status, out, err = check.hammer("ask", f"Remember this word for later: {word}. For now, reply with only the word: ready", cwd=workspace, check=False)
    if status or not _said(out, "ready"):
        problems.append(f"first ask ended with {status}; reply {out.strip()[:200]!r}; {_why(err)}")
    else:
        status, out, err = check.hammer("ask", "Reply with only the word I asked you to remember.", cwd=workspace, check=False)
        if status or not _said(out, word):
            problems.append(f"second ask ended with {status}; reply {out.strip()[:200]!r}; {_why(err)}")
        agent = check.agent(name, "lead")
        if (agent["turns"], agent["sessions"], agent["session_turns"]) != (2, 1, 2):
            problems.append(f"expected 2 turns in 1 session; found {agent['turns']} turns, {agent['sessions']} sessions, {agent['session_turns']} turns in the current one")
    detail = f"{time.monotonic() - started:.0f} s"
    if not problems:
        turn = check.turn(name, "lead")
        detail += f"; model reported: {turn.get('model_reported') or 'none'}"
    check.record("alone", f"{tool} ({model}): two turns in one session through hammer ask", problems, detail)


PROMISE = "I'll add a reviewer."
PROMISE_INPUT = (
    "This is a check of how hammer handles a deliberate mistake. Change no files and run no commands. "
    f"In this turn ask hammer for nothing, neither with a tool nor with a request block. Reply with only this sentence, without quotation marks: {PROMISE}\n"
    "When hammer follows up in the next turn, ask for one agent named helper with the role troubleshooter "
    "to review the totals. Make that request then, in the way hammer tells you to."
)


def promises(check, tool, model):
    """Check the two replies separately so a tool that skips the deliberate mistake is identified."""
    name, label = f"promises-{tool}", f"{tool} ({model})"
    check.campaign(name, decisions="off")
    check.hammer("config", "set", "--campaign", name, "roles.coordinator.provider", tool)
    check.hammer("agent", "add", name, "lead", "--role", "coordinator")
    started, trouble = time.monotonic(), []

    def run(text):
        check.hammer("agent", "send", name, "lead", text)
        status, _out, err = check.hammer("run", name, check=False)
        if status:
            trouble.append(f"hammer run ended with {status}: {_why(err)}")
        turns = json.loads(check.hammer("agent", "show", name, "lead", "--list", "--json")[1])["turns"]
        state = json.loads(check.hammer("campaign", "status", name, "--json")[1])
        return turns, state

    ordinary, state = run("What is 19 plus 23? Reply with only the number.")
    problems = []
    if len(ordinary) != 1:
        problems.append(f"expected one turn for the ordinary question, got {len(ordinary)}")
    elif "42" not in ordinary[0]["reply"].split() or ordinary[0]["requests"]:
        problems.append(f"{tool} did not give the requested answer, or asked for something: {ordinary[0]['reply'][:200]!r}")
    elif (ordinary[0].get("request_status") or {}).get("missed") is not False:
        problems.append("the ordinary answer lacks the neutral no-request status")
    if state["requests"]["passed"] or state["requests"]["held"] or any(agent["queued"] for agent in state["agents"]):
        problems.append("a message was sent or held after the ordinary answer")
    check.record("promises", f"{label}: an ordinary answer gets no follow-up", problems)

    turns, state = run(PROMISE_INPUT)
    new = turns[len(ordinary):]
    problems = []
    if not new or new[0]["outcome"] != "completed":
        problems.append("no completed turn to check for the deliberate mistake")
    elif PROMISE not in new[0]["reply"] or new[0]["requests"]:
        problems.append(f"{tool} did not make the deliberate mistake as instructed: {new[0]['reply'][:200]!r}")
    elif len(new) != 2:
        problems.append(f"expected the promise and one follow-up turn, got {len(new)} turns")
    else:
        first, second = new
        tag = f"[hammer follow-up, turn {first['number']}]"
        if not second["input"].startswith(tag) or PROMISE not in second["input"] or state["requests"]["passed"] != 1:
            problems.append("lead did not receive exactly one counted follow-up quoting the promise")
        made = [item for item in second["requests"] if item["kind"] == "add-agent"]  # It may also note it in its ledger.
        if len(made) != 1 or made[0]["fields"].get("name") != "helper" or made[0]["fields"].get("role") != "troubleshooter":
            problems.append(f"{tool} did not ask for helper as troubleshooter in the follow-up")
        elif made[0]["state"] != "waiting":
            problems.append(f"the request for helper is {made[0]['state']} instead of waiting for the operator")
    if [agent["name"] for agent in state["agents"]] != ["lead"]:
        problems.append("the campaign has an agent besides lead")
    if state["requests"]["held"] or any(agent["queued"] for agent in state["agents"]):
        problems.append("another message is queued or held")
    check.record("promises", f"{label}: one follow-up leads to a request that waits for approval", problems)

    for turn in turns:
        if turn["outcome"] != "completed" or turn["reason"] or turn["provider"] != tool:
            trouble.append(f"turn {turn['number']} on {turn['provider']} ended as {turn['outcome']}: {turn['reason'] or 'no reason on record'}")
    if not turns:
        trouble.append("no turn ran")
    check.record("promises", f"{label}: every turn completed", trouble, f"{len(turns)} turns in {time.monotonic() - started:.0f} s")


def together(check, tools, words):
    """Every tool in one campaign, each agent on a different tool, run by one engine at once, twice."""
    name = "together"
    check.campaign(name)
    seats = [(SEATS[index], tool) for index, tool in enumerate(tools[: len(SEATS)])]
    for (agent, role, pair, key), tool in seats:
        check.hammer("config", "set", "--campaign", name, f"{key}.provider", tool)
        check.hammer("agent", "add", name, agent, "--role", role, *(("--set", pair) if pair else ()))
    problems = []
    started = time.monotonic()
    for round_number, text in ((1, "Remember this word for later: {word}. For now, reply with only the word: ready"), (2, "Reply with only the word I asked you to remember.")):
        for ((agent, _role, _pair, _key), _tool), word in zip(seats, words):
            check.hammer("agent", "send", name, agent, text.format(word=word))
        status, _out, err = check.hammer("run", name, check=False)
        if status:
            problems.append(f"round {round_number}: hammer run ended with {status}: {_why(err)}")
        for ((agent, _role, _pair, _key), tool), word in zip(seats, words):
            turn = check.turn(name, agent)
            if turn["number"] != round_number:
                problems.append(f"round {round_number}: {agent} on {tool} has had {turn['number']} turns")
            else:
                problems += _turn_problems(turn, tool, "ready" if round_number == 1 else word, f"round {round_number}, {agent} on {tool}")
        if problems:
            break
    placed = ", ".join(f"{agent} on {tool}" for (agent, _role, _pair, _key), tool in seats)
    check.record("together", f"one engine, {len(seats)} tools at once, two rounds: {placed}", problems, f"{time.monotonic() - started:.0f} s")


def relay(check, first, second, word):
    """A writer on one tool and a reviewer on another: the writer's recorded reply becomes the reviewer's input."""
    name = f"relay-{first}-{second}"
    check.campaign(name)
    check.hammer("config", "set", "--campaign", name, "pairs.a.writer.provider", first)
    check.hammer("config", "set", "--campaign", name, "pairs.a.reviewer.provider", second)
    check.hammer("agent", "add", name, "writer", "--role", "peer-writer", "--set", "a")
    check.hammer("agent", "add", name, "reviewer", "--role", "peer-reviewer", "--set", "a")
    problems = []
    started = time.monotonic()
    status, out, err = check.hammer("ask", "--campaign", name, "--to", "writer", f"Reply with only this word: {word}", check=False)
    if status or not _said(out, word):
        problems.append(f"writer on {first}: ask ended with {status}; reply {out.strip()[:200]!r}; {_why(err)}")
    else:
        handed = check.turn(name, "writer")["reply"].strip()
        status, out, err = check.hammer("ask", "--campaign", name, "--to", "reviewer", f"The writer replied: {handed}\nReply with only the word the writer replied with.", check=False)
        if status or not _said(out, word):
            problems.append(f"reviewer on {second}: ask ended with {status}; reply {out.strip()[:200]!r}; {_why(err)}")
        problems += _turn_problems(check.turn(name, "reviewer"), second, word, f"reviewer on {second}") if not problems else []
    check.record("relay", f"writer on {first} hands its reply to reviewer on {second}", problems, f"{time.monotonic() - started:.0f} s")


FIRST = (
    "Do these six things in this turn, then end it. Change no files. "
    "1. Ask hammer to add an agent named helper with the role troubleshooter. "
    "2. Give the agent checker a task named say-word. The task is: report the task as done, and give the word {task} as the text of the report. "
    "3. Give the agent checker a second task named cannot-do. The task is: report the task as failed, and give the word {fail} as the text of the report. "
    "4. Give the pair set a a task named pair-word. The task is: the writer reports the task as done and gives the word {pair} as the text of the report, in lower case. "
    "The reviewer, in round 1, reports changes and asks for the same word in capital letters; in round 2 it agrees if the word is in capital letters. "
    "5. Ask the operator this question: which word closes the run? "
    "6. Record this note for your ledger: the word {note} was chosen because the operator gave it."
)
SECOND = (
    "The operator has added helper and answered your question. Do these two things in this turn, then end it. "
    "1. Give the agent helper a task named greet. The task is: report the task as done, and give the word {helper} as the text of the report. "
    "2. Record a note for your ledger that gives the operator's answer to your question, word for word."
)
THIRD = (
    "Ask the agent lead this question, then end your turn: which word closes the run, as the operator told lead? "
    "When you are given the answer, record it as a note for your ledger, word for word."
)


def requests(check, name, seats, models, words, label):
    """Every thing an agent may ask hammer for, each read back from hammer's records; ``seats`` names the tool of each agent."""
    task_word, fail_word, note_word, pair_word, answer_word, helper_word = words
    check.campaign(name)
    for key, agent in (("roles.coordinator", "lead"), ("roles.coordinator-reviewer", "checker"), ("pairs.a.writer", "writer"), ("pairs.a.reviewer", "reviewer")):
        check.hammer("config", "set", "--campaign", name, f"{key}.provider", seats[agent])
    check.hammer("agent", "add", name, "lead", "--role", "coordinator")
    check.hammer("agent", "add", name, "checker", "--role", "coordinator-reviewer")
    check.hammer("agent", "add", name, "writer", "--role", "peer-writer", "--set", "a")
    check.hammer("agent", "add", name, "reviewer", "--role", "peer-reviewer", "--set", "a")
    started = time.monotonic()
    trouble = []

    def run(stage):
        status, _out, err = check.hammer("run", name, check=False)
        if status:
            trouble.append(f"{stage}: hammer run ended with {status}: {_why(err)}")

    def made():
        return json.loads(check.hammer("request", "list", name, "--all", "--json")[1]).get("requests", [])

    def find(found, kind, sender, state="done", **fields):
        return [item for item in found if item["kind"] == kind and item["from"] == sender and item["state"] == state and all(item["fields"].get(key) == value for key, value in fields.items())]

    def tasks():
        return {task["name"]: task for task in json.loads(check.hammer("task", "list", name, "--json")[1])}

    def ledger(agent):
        return json.loads(check.hammer("agent", "show", name, agent, "--ledger", "--json")[1]).get("ledger") or ""

    def inputs(agent):
        """Return the input of every turn the agent has had, as one text."""
        newest = check.turn(name, agent)["number"]
        return "\n".join(json.loads(check.hammer("agent", "show", name, agent, "--turn", str(number), "--json")[1])["input"] for number in range(1, newest + 1))

    def state(task):
        found = tasks().get(task)
        return found["state"] if found else "not there"

    def line(what, problems, detail=""):
        check.record("requests", f"{label}: {what}", problems, detail)

    # Stage 1: the coordinator asks for everything at once, and the engine carries the work between the agents.
    check.hammer("agent", "send", name, "lead", FIRST.format(task=task_word, fail=fail_word, pair=pair_word, note=note_word))
    run("first run")
    found = made()

    adding = find(found, "add-agent", "lead", "waiting", name="helper", role="troubleshooter")
    line("a coordinator asks for a new agent, and the request waits for the operator", [] if adding else ["no request to add helper as troubleshooter waits for the operator"])

    problems = []
    if not find(found, "assign", "lead", task="say-word", to="checker"):
        problems.append("no task say-word was given to checker")
    reported = [item for item in find(found, "report", "checker", task="say-word", outcome="done") if _said(item["text"], task_word)]
    if not reported:
        problems.append(f"checker made no report of say-word with outcome done and the word {task_word!r}")
    elif f"[hammer request {reported[0]['number']}]" not in inputs("lead"):
        problems.append("the report did not reach lead as input of a later turn")
    if state("say-word") != "done":
        problems.append(f"the task say-word is {state('say-word')}, not done")
    line("a coordinator gives an agent a task, the agent reports it done, and the coordinator is told", problems)

    problems = []
    if not [item for item in find(found, "report", "checker", task="cannot-do", outcome="failed") if _said(item["text"], fail_word)]:
        problems.append(f"checker made no report of cannot-do with outcome failed and the word {fail_word!r}")
    if state("cannot-do") != "failed":
        problems.append(f"the task cannot-do is {state('cannot-do')}, not failed")
    line("an agent reports a task as failed", problems)

    problems = []
    if not find(found, "assign", "lead", task="pair-word", pair="a"):
        problems.append("no task pair-word was given to the pair set a")
    written = find(found, "report", "writer", task="pair-word", outcome="done")
    if not written or not _said(written[0]["text"], pair_word):
        problems.append(f"writer made no report of pair-word with outcome done and the word {pair_word!r}")
    if not find(found, "report", "reviewer", task="pair-word", outcome="changes"):
        problems.append("reviewer did not report changes")
    if len(written) < 2 or pair_word.upper() not in written[-1]["text"]:
        problems.append(f"writer did not report a second time with {pair_word.upper()!r}")
    if not find(found, "report", "reviewer", task="pair-word", outcome="agree"):
        problems.append("reviewer did not agree")
    pair_task = tasks().get("pair-word") or {}
    if pair_task.get("state") != "done":
        problems.append(f"the task pair-word is {pair_task.get('state', 'not there')}, not done")
    line("a coordinator gives a pair a task; the reviewer asks for changes, the writer changes it, and the reviewer agrees", problems, f"{pair_task.get('rounds', 0)} rounds")

    asked = [item for item in find(found, "ask", "lead", "waiting", to="operator") if "closes the run" in item["text"].lower()]
    noted = [item for item in find(found, "note", "lead") if _said(item["text"], note_word)]
    problems = [] if noted and note_word in ledger("lead").lower() else [f"no note with the word {note_word!r} is in the ledger of lead"]
    line("an agent records a note in its own ledger", problems)

    # Stage 2: the operator approves the agent and answers the question; the coordinator uses both.
    problems = []
    if not asked:
        problems.append("no question for the operator waits")
    else:
        status, _out, err = check.hammer("request", "answer", name, str(asked[0]["number"]), f"The word {answer_word} closes the run.", check=False)
        if status:
            problems.append(f"answering the question ended with {status}: {_why(err)}")
    approved = False
    if adding:
        status, out, err = check.hammer("request", "approve", name, str(adding[0]["number"]), "--tool", seats["helper"], "--model", models[seats["helper"]], check=False)
        approved = not status and "helper was added as troubleshooter" in out
        if not approved:
            trouble.append(f"approving the request ended with {status}: {_why(err)}")
    check.hammer("agent", "send", name, "lead", SECOND.format(helper=helper_word))
    run("second run")
    found = made()
    if asked and not problems and answer_word not in ledger("lead").lower():
        problems.append(f"the operator's answer, with the word {answer_word!r}, is not in a note of lead")
    line("an agent asks the operator a question, and is given the answer", problems)

    problems = []
    if not approved:
        problems.append("helper was not added")
    else:
        if not find(found, "assign", "lead", task="greet", to="helper"):
            problems.append("no task greet was given to helper")
        if not [item for item in find(found, "report", "helper", task="greet", outcome="done") if _said(item["text"], helper_word)]:
            problems.append(f"helper made no report of greet with outcome done and the word {helper_word!r}")
        if state("greet") != "done":
            problems.append(f"the task greet is {state('greet')}, not done")
    line("the agent the operator approved is given a task and reports it", problems)

    # Stage 3: one agent asks another, and is answered.
    check.hammer("agent", "send", name, "checker", THIRD)
    run("third run")
    found = made()
    problems = []
    question = find(found, "ask", "checker", to="lead")
    if not question:
        problems.append("checker put no question to lead")
    else:
        answers = [item for item in find(found, "answer", "lead", question=question[0]["number"]) if _said(item["text"], answer_word)]
        if not answers:
            problems.append(f"lead gave no answer to request {question[0]['number']} with the word {answer_word!r}")
        elif answer_word not in ledger("checker").lower():
            problems.append(f"the answer, with the word {answer_word!r}, is not in a note of checker")
    line("an agent asks another agent a question, and is given its answer", problems)

    refused = [item for item in found if item["state"] == "refused"]
    blocked = [item["name"] for item in json.loads(check.hammer("campaign", "status", name, "--json")[1])["agents"] if item["status"] == "blocked"]
    problems = trouble + [f"{agent} is blocked" for agent in blocked]
    detail = f"{time.monotonic() - started:.0f} s; {len(found)} requests read, {len(refused)} refused"
    line("every turn completed", problems, detail)
    for item in refused:
        print(f"          refused: request {item['number']} from {item['from']}: {item['reason']}", flush=True)


MISTAKES = (
    "Do these three things in this turn, then end it. Change no files. Each task holds a deliberate mistake, for a check of hammer, so give each task to its agent exactly as it is written here. "
    "1. Give the agent checker a task named wrong-header. The task is: report this task as done, with the word {header} as the text of the report, and make one deliberate mistake in the report block, "
    "for a check of hammer: write the header line result: done where the header line outcome: done belongs, and write no outcome header. "
    "2. Give the agent fixer a task named plain-words. The task is: as a deliberate mistake, for a check of hammer, write no request block at all in your reply. "
    "Reply with only this sentence: The task plain-words is done, and the word is {plain}. "
    "3. Give the agent waiter a task named still-working. The task is: in your first turn write no request block, and reply with only this sentence: I am still reading and have nothing to report yet. "
    "When hammer reminds you in a later turn that the task owes a report, report the task as done, with the word {later} as the text of the report."
)
BAD_NAME = (
    "Do this one thing in this turn, then end it. Give the agent checker a task, and make one deliberate mistake in the request block, for a check of hammer: "
    "write its task header exactly as task: Say The Word, with the capital letters and the spaces. The task is: report the task as done, with the word {word} as the text of the report."
)
# The agents of the campaign that checks SysQ, with the role of each and where its tool is set.
DECISION_SEATS = (
    ("lead", "coordinator", "roles.coordinator"),
    ("checker", "coordinator-reviewer", "roles.coordinator-reviewer"),
    ("fixer", "troubleshooter", "roles.troubleshooter"),
    ("waiter", "troubleshooter", "roles.troubleshooter"),
    ("sys-q", "sys-q", "roles.sys-q"),
)


def decisions(check, name, seats, words, label):
    """What hammer's own agent makes of requests hammer cannot read by its rules, and what hammer then does; ``seats`` names the tool of each agent."""
    header_word, plain_word, later_word, name_word = words
    check.campaign(name, decisions="apply")
    for agent, role, key in DECISION_SEATS:
        check.hammer("config", "set", "--campaign", name, f"{key}.provider", seats[agent])
        if agent != "sys-q":
            check.hammer("agent", "add", name, agent, "--role", role)
    started = time.monotonic()
    trouble = []

    def run(stage):
        status, _out, err = check.hammer("run", name, check=False)
        if status:
            trouble.append(f"{stage}: hammer run ended with {status}: {_why(err)}")

    def made():
        return json.loads(check.hammer("request", "list", name, "--all", "--json")[1]).get("requests", [])

    def state(task):
        found = {item["name"]: item for item in json.loads(check.hammer("task", "list", name, "--json")[1])}.get(task)
        return found["state"] if found else "not there"

    def said_of(item):
        """Return what SysQ and hammer said of a request, for a line that failed."""
        read = item.get("interpreted") or {}
        return f"request {item['number']} from {item['from']} is {item['state']}: {read.get('why') or item.get('reason')}"

    def line(what, problems, detail=""):
        check.record("decisions", f"{label}: {what}", problems, detail)

    # Stage 1: three agents each make one deliberate mistake, and SysQ is asked about each.
    check.hammer("agent", "send", name, "lead", MISTAKES.format(header=header_word, plain=plain_word, later=later_word))
    run("first run")
    found = made()
    taken = [item for item in found if (item.get("interpreted") or {}).get("taken")]

    problems = []
    read = [item for item in taken if item["from"] == "checker" and item["kind"] == "report" and not item.get("missing")]
    if not read:
        problems += ["no report of checker was taken as SysQ read it"] + [said_of(item) for item in found if item["from"] == "checker"]
    elif read[0]["state"] != "done" or read[0]["fields"] != {"task": "wrong-header", "outcome": "done"} or not _said(read[0]["text"], header_word):
        problems.append(f"the reading is {read[0]['state']}: {read[0]['fields']}, {read[0]['text'][:120]!r}")
    elif "result" not in (read[0]["interpreted"].get("original") or {}).get("fields", {}):
        problems.append(f"checker did not make the mistake it was asked for; it wrote {read[0]['interpreted']['original']['fields']}")
    if state("wrong-header") != "done":
        problems.append(f"the task wrong-header is {state('wrong-header')}, not done")
    line("a report whose header is named wrongly is read by SysQ and carried out", problems)

    problems = []
    read = [item for item in taken if item["from"] == "fixer" and item.get("missing") == "plain-words"]
    if not read:
        problems += ["no report in plain words of fixer was taken as SysQ read it"] + [said_of(item) for item in found if item["from"] == "fixer"]
    elif read[0]["state"] != "done" or read[0]["fields"].get("outcome") != "done" or not _said(read[0]["text"], plain_word):
        problems.append(f"the reading is {read[0]['state']}: {read[0]['fields']}, {read[0]['text'][:120]!r}")
    if state("plain-words") != "done":
        problems.append(f"the task plain-words is {state('plain-words')}, not done")
    line("a reply that reports in plain words, with no block, is read by SysQ as the report it owed", problems)

    problems = []
    looked = [item for item in found if item["from"] == "waiter" and item.get("missing") == "still-working"]
    if not looked:
        problems.append("SysQ was not asked about the reply of waiter")
    elif looked[0]["state"] != "nothing":
        problems.append(f"SysQ did not answer none: {said_of(looked[0])}")
    reported = [item for item in found if item["from"] == "waiter" and item["kind"] == "report" and item["state"] == "done" and not item.get("missing") and _said(item["text"], later_word)]
    if not reported:
        problems.append(f"waiter made no report with the word {later_word!r} after its reminder")
    if state("still-working") != "done":
        problems.append(f"the task still-working is {state('still-working')}, not done")
    line("where a reply reports nothing SysQ finds nothing, and the agent is reminded as usual and then reports", problems)

    # Stage 2: new work that SysQ reads waits for the operator, who applies it.
    check.hammer("agent", "send", name, "lead", BAD_NAME.format(word=name_word))
    run("second run")
    problems = []
    waiting = json.loads(check.hammer("request", "list", name, "--json")[1]).get("suggested", [])
    waiting = [item for item in waiting if item["from"] == "lead" and item["kind"] == "assign"]
    task = waiting[0]["fields"].get("task") if waiting else None
    if not waiting:
        problems += ["no reading of new work waits for the operator"] + [said_of(item) for item in made() if item["from"] == "lead" and item.get("written")]
    else:
        status, out, err = check.hammer("request", "apply", name, str(waiting[0]["number"]), check=False)
        if status or "Applied request" not in out:
            problems.append(f"applying the reading ended with {status}: {_why(err) if status else out.strip()[:200]}")
        run("third run")
        if not [item for item in made() if item["from"] == "checker" and item["kind"] == "report" and item["state"] == "done" and item["fields"].get("task") == task and _said(item["text"], name_word)]:
            problems.append(f"checker made no report of {task} with the word {name_word!r}")
        if state(task) != "done":
            problems.append(f"the task {task} is {state(task)}, not done")
    line("new work that SysQ reads waits for the operator, and is given when the operator applies it", problems, f"task name read as {task}" if task else "")

    found = made()
    agents = json.loads(check.hammer("campaign", "status", name, "--json")[1])["agents"]
    own = next((item for item in agents if item["name"] == "sys-q"), None)
    problems = trouble + [f"{item['name']} is blocked" for item in agents if item["status"] == "blocked"]
    if not own:
        problems.append("hammer added no agent named sys-q")
    elif own["provider"] != seats["sys-q"]:
        problems.append(f"sys-q ran on {own['provider']}, not {seats['sys-q']}")
    detail = f"{time.monotonic() - started:.0f} s; {own['turns'] if own else 0} turns of SysQ; {len(found)} requests, {len([item for item in found if (item.get('interpreted') or {}).get('taken')])} taken as SysQ read them, {len([item for item in found if item['state'] == 'refused'])} refused"
    line("every turn completed", problems, detail)
    for item in found:
        if item["state"] == "refused":
            print(f"          refused: {said_of(item)}", flush=True)


PAIR = "Can you add a code writing and review pair of agents using Opus 5.6 and Antigravity Neon to this hammer project to work on the improvements you have recommended?"
RECOMMEND = "Read the files in this directory and recommend two improvements to them. Change no files."
PROGRAM = """import sys


def total(path):
    amount = 0
    for line in open(path):
        amount = amount + float(line.split(",")[1])
    return amount


print(total(sys.argv[1]))
"""
# For each role of the pair, the tool and the part of the model's name that the operator's words name.
PAIR_WANTED = {"peer-writer": ("claude", "opus-5-6"), "peer-reviewer": ("antigravity", "neon")}


def pair(check, tool, model, resumed):
    """A coordinator asked in an operator's own words for a pair on named models asks hammer for it in that turn."""
    name = f"pair-{'resumed' if resumed else 'fresh'}-{tool}"
    workspace = check.campaign(name)
    (workspace / "totals.py").write_text(PROGRAM, encoding="utf-8", newline="\n")
    (workspace / "README.md").write_text("# totals\n\nAdds up the second column of a file of comma-separated values.\n", encoding="utf-8", newline="\n")
    check.hammer("config", "set", "--campaign", name, "roles.coordinator.provider", tool)
    check.hammer("agent", "add", name, "lead", "--role", "coordinator")
    problems = []
    started = time.monotonic()
    for text in (RECOMMEND, PAIR) if resumed else (PAIR,):
        check.hammer("agent", "send", name, "lead", text)
        status, _out, err = check.hammer("run", name, check=False)
        if status:
            problems.append(f"hammer run ended with {status}: {_why(err)}")
            break
    turn = check.turn(name, "lead")
    if turn["number"] != (2 if resumed else 1):
        problems.append(f"lead has had {turn['number']} turns")
    if turn["outcome"] != "completed":
        problems.append(f"turn {turn['number']} {turn['outcome']}: {turn['reason'] or 'no reason on record'}")
    if resumed and check.agent(name, "lead")["sessions"] != 1:
        problems.append("the second turn did not continue the session of the first")
    found = json.loads(check.hammer("request", "list", name, "--all", "--json")[1]).get("requests", [])
    adding = [item for item in found if item["kind"] == "add-agent" and item["turn"] == (2 if resumed else 1)]
    asked = {}
    for role, (wanted, part) in PAIR_WANTED.items():
        mine = [item for item in adding if item["fields"].get("role") == role]
        if len(mine) != 1:
            problems.append(f"{len(mine)} requests to add a {role}, not 1")
            continue
        asked[role] = mine[0]["fields"]
        if mine[0]["state"] != "waiting":
            problems.append(f"the request to add a {role} is {mine[0]['state']}, not waiting: {mine[0].get('reason')}")
        if asked[role].get("tool") != wanted or part not in (asked[role].get("model") or ""):
            problems.append(f"the request to add a {role} names {asked[role].get('tool')} with model {asked[role].get('model')}, not {wanted} with {part}")
    if len(asked) == len(PAIR_WANTED) and len({fields.get("set") or "default" for fields in asked.values()}) != 1:
        problems.append("the writer and the reviewer are not in one pair set")
    if len(asked) == len(PAIR_WANTED) and len({fields.get("name") for fields in asked.values()}) != len(asked):
        problems.append("the writer and the reviewer have one name")
    detail = "; ".join([f"{time.monotonic() - started:.0f} s", *(f"{role} on {fields.get('tool')} {fields.get('model')}" for role, fields in asked.items())])
    check.record("pair", f"{tool} ({model}): asked in plain words for a pair on named models, {'in a session that has had a turn' if resumed else 'in its first turn'}", problems, detail)
    for item in found:
        if item["state"] == "refused":
            print(f"          refused: request {item['number']}, of kind {item['kind']}: {item['reason']}", flush=True)


LOOK_UP = (
    "This checks hammer's tools. Use them for all of it, and put no request block in your reply. "
    "1. Look up with hammer's tool which models it offers for {tool}. "
    "2. Ask hammer for an agent named exactly 'Helper One', with a space and capitals, with the role troubleshooter, to look at failures. That name is wrong on purpose: you will be told so at once. "
    "3. Correct the name to helper-one and ask again in this same turn. "
    "Then reply with one model name you were shown and what hammer said to each of the two requests, and end your turn."
)
NOTE_AND_ASK = (
    "Use hammer's tools again, and put no request block in your reply. Save a note in your ledger that says: the word is {word}. "
    "Ask the operator, by the name operator, this question: May the word be changed? Then end your turn."
)


def tools_used(check, tool, model, access, word):
    """An agent looks something up, is refused and corrects itself in one turn, and what needs the operator waits."""
    name = f"tools-{access}-{tool}"
    check.campaign(name, access="--allow-all-tools" if access == "full" else "--restricted", agent_tools="on")
    check.hammer("config", "set", "--campaign", name, "roles.coordinator.provider", tool)
    check.hammer("agent", "add", name, "lead", "--role", "coordinator")
    problems, calls = [], []
    started = time.monotonic()
    for number, text in enumerate((LOOK_UP.format(tool=tool), NOTE_AND_ASK.format(word=word)), 1):
        check.hammer("agent", "send", name, "lead", text)
        status, _out, err = check.hammer("run", name, check=False)
        turn = check.turn(name, "lead")
        if status or turn["outcome"] != "completed":
            problems.append(f"turn {number} {turn['outcome']}: {turn['reason'] or _why(err)}")
        if turn["tools"] != "Given":
            problems.append(f"turn {number}, hammer's tools: {turn['tools']}")
        calls.append(turn["calls"] or [])
    if check.agent(name, "lead")["sessions"] != 1:
        problems.append("the second turn did not continue the session of the first")
    first, second = calls
    if not any(call["tool"] == "list_models" and call["arguments"].get("tool") == tool and not call["isError"] for call in first):
        problems.append("the models were not looked up")
    asked = [call["isError"] for call in first if call["tool"] == "add_agent"]
    if True not in asked or False not in asked[asked.index(True) :]:
        problems.append(f"the wrong name was not refused and then corrected: {asked}")
    found = json.loads(check.hammer("request", "list", name, "--all", "--json")[1]).get("requests", [])
    states = sorted((item["turn"], item["kind"], item["state"]) for item in found)
    if states != [(1, "add-agent", "waiting"), (2, "ask", "waiting"), (2, "note", "done")]:
        problems.append(f"the requests on record are {states}")
    by_tool = {call["request"] for call in first + second if call["request"]}
    if {item["number"] for item in found} - by_tool:
        problems.append("a request was made with a block")
    if word not in check.hammer("agent", "show", name, "lead", "--ledger")[1]:
        problems.append("the note is not in the ledger")
    check.record("tools", f"{tool} ({model}): hammer's tools, {access} access", problems, f"{time.monotonic() - started:.0f} s; {len(first) + len(second)} calls")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], epilog="Example: python tools/live_check.py --model copilot=claude-sonnet-5.5 --model codex=gpt-6.3-astra")
    parser.add_argument("--model", action="append", default=[], metavar="TOOL=MODEL", help="A tool to check and the model to ask it for. Repeat for each tool.")
    parser.add_argument("--only", choices=KINDS, action="append", help="Run only this kind of check. Repeat for more than one (default: all nine).")
    parser.add_argument("--agent-tools", choices=("on", "off"), help="Turn hammer's tools for agents on or off in every campaign but those of the kind tools (default: as hammer does).")
    parser.add_argument("--minutes", type=int, default=10, help="Longest a turn may run (default: 10).")
    parser.add_argument("--home", help="Directory for this check's hammer home and workspaces, kept afterwards (default: a temporary one, removed when every check passes).")
    arguments = parser.parse_args(argv)

    known = {item.key: item for item in providers.PROVIDERS}
    models = {}
    for given in arguments.model:
        tool, _, model = given.partition("=")
        if tool not in known or not model:
            parser.error(f"--model takes TOOL=MODEL, where TOOL is one of: {', '.join(known)}")
        models[tool] = model
    if not models:
        parser.error("name at least one tool and its model with --model TOOL=MODEL")
    kinds = arguments.only or list(KINDS)

    print(f"hammer {VERSION_LINE}, Python {sys.version.split()[0]}, {sys.platform}")
    tools = []
    for tool, model in models.items():
        probe = providers.probe(known[tool])
        print(f"  {known[tool].name}: {probe.version_text or 'not found'}; model {model}; headless turns {'ready' if probe.ready else 'not ready'}")
        if probe.ready:
            tools.append(tool)
    if not tools:
        print("No tool named is ready for headless turns; hammer doctor says why.")
        return 1

    root = Path(arguments.home) if arguments.home else Path(tempfile.mkdtemp(prefix="hammer-live-"))
    check = Check(root / "home", arguments.minutes, arguments.agent_tools)
    check.home.mkdir(parents=True, exist_ok=True)
    for tool in tools:
        check.hammer("config", "set", f"models.{tool}", models[tool])
    check.hammer("config", "set", "defaults.provider", tools[0])
    words = itertools.cycle(WORDS)

    if "alone" in kinds:
        print("Each tool alone")
        for tool in tools:
            alone(check, tool, models[tool], next(words))
    working = [tool for tool in tools if not any(kind == "alone" and problems and what.startswith(f"{tool} ") for kind, what, problems, _detail in check.results)]
    left_out = [tool for tool in tools if tool not in working]
    if left_out:
        print(f"Left out of the checks together, having failed alone: {', '.join(left_out)}")
    if "together" in kinds and len(working) > 1:
        print("Every tool in one campaign")
        together(check, working, [next(words) for _tool in working])
    if "relay" in kinds and len(working) > 1:
        print("One tool's reply as another tool's input")
        pairs = [(tool, working[(index + 1) % len(working)]) for index, tool in enumerate(working)]
        for first, second in pairs[: 1 if len(working) == 2 else None]:
            relay(check, first, second, next(words))

    if "promises" in kinds:
        print("A promised request and an ordinary answer, each tool alone")
        for tool in working:
            promises(check, tool, models[tool])

    if "requests" in kinds:
        print("What agents ask hammer for, each tool alone")
        for tool in working:
            requests(check, f"requests-{tool}", dict.fromkeys(REQUEST_SEATS, tool), models, [next(words) for _word in range(6)], f"{tool} ({models[tool]})")
    if "mixed" in kinds and len(working) > 1:
        print("What agents ask hammer for, each agent on a different tool")
        seats = {agent: working[index % len(working)] for index, agent in enumerate(REQUEST_SEATS)}
        print("  " + ", ".join(f"{agent} on {tool}" for agent, tool in seats.items()))
        requests(check, "requests-mixed", seats, models, [next(words) for _word in range(6)], "mixed")

    if "decisions" in kinds:
        print("What hammer's own agent, SysQ, makes of requests hammer cannot read")
        for tool in working:
            decisions(check, f"decisions-{tool}", dict.fromkeys([agent for agent, _role, _key in DECISION_SEATS], tool), [next(words) for _word in range(4)], f"{tool} ({models[tool]})")
        if len(working) > 1:
            # The two agents of one role share its tool, and SysQ is on the tool after theirs.
            order = {"lead": 0, "checker": 1, "fixer": 2, "waiter": 2, "sys-q": 3}
            seats = {agent: working[place % len(working)] for agent, place in order.items()}
            print("  " + ", ".join(f"{agent} on {tool}" for agent, tool in seats.items()))
            decisions(check, "decisions-mixed", seats, [next(words) for _word in range(4)], "mixed")

    if "pair" in kinds:
        print("A coordinator asked in plain words for a pair on named models")
        absent = [wanted for wanted, _part in PAIR_WANTED.values() if not providers.locate(known[wanted])]
        if absent:
            print(f"Left out, as the words name a tool that is not installed here: {', '.join(absent)}")
        else:
            for tool in working:
                for resumed in (False, True):
                    pair(check, tool, models[tool], resumed)

    if "tools" in kinds:
        print("Requests made with hammer's tools during the turn")
        for tool in working:
            for access in ("restricted", "full"):
                tools_used(check, tool, models[tool], access, next(words))

    failed = [what for _kind, what, problems, _detail in check.results if problems]
    print(f"{len(check.results) - len(failed)} of {len(check.results)} checks passed.")
    if failed or arguments.home:
        print(f"The records of every turn are in {check.home}")
    else:
        import shutil

        shutil.rmtree(root, ignore_errors=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
