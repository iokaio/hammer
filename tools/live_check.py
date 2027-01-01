"""Check hammer against the AI tools installed on this machine, alone and together.

Development tool. It runs small real turns, so it uses each tool's account
and is not part of the test suite. Everything it does goes through the
commands an operator or a script would type, in a hammer home of its own.

    python tools/live_check.py --model copilot=MODEL --model codex=MODEL ...

Give each tool to check with the model to ask it for, named as the tool
itself accepts it. Five kinds of check run:

alone     One campaign for each tool. ``hammer ask`` twice: the second turn
          must recall a word from the first, which shows the session was
          resumed.
together  One campaign whose agents are each on a different tool, all given
          input and run by one engine at once, twice.
relay     For each tool and the next one in the list, a writer on the first
          and a reviewer on the second: the writer's reply, as hammer
          recorded it, becomes the reviewer's input.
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
WORDS = ("walnut", "copper", "meadow", "lantern", "harbor", "pebble", "violet", "thistle", "ember", "quartz")


class Check:
    """Runs hammer commands in one home and collects what was checked."""

    def __init__(self, home, minutes):
        self.home, self.minutes = Path(home), minutes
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

    def campaign(self, name):
        """Start a campaign in a new empty directory; return that directory."""
        workspace = self.home.parent / "work" / name
        workspace.mkdir(parents=True)
        self.hammer("campaign", "new", name, "--workspace", str(workspace), "--time-limit", str(self.minutes))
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
    "Ask the agent lead this question, then end your turn: which word did the operator answer your question with? "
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
        print(f"          refused, and the agent was told: request {item['number']} from {item['from']}: {item['reason']}", flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], epilog="Example: python tools/live_check.py --model copilot=claude-sonnet-5.5 --model codex=gpt-6.3-astra")
    parser.add_argument("--model", action="append", default=[], metavar="TOOL=MODEL", help="A tool to check and the model to ask it for. Repeat for each tool.")
    parser.add_argument("--only", choices=("alone", "together", "relay", "requests", "mixed"), action="append", help="Run only this kind of check. Repeat for more than one (default: all five).")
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
    kinds = arguments.only or ["alone", "together", "relay", "requests", "mixed"]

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
    check = Check(root / "home", arguments.minutes)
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

    if "requests" in kinds:
        print("What agents ask hammer for, each tool alone")
        for tool in working:
            requests(check, f"requests-{tool}", dict.fromkeys(REQUEST_SEATS, tool), models, [next(words) for _word in range(6)], f"{tool} ({models[tool]})")
    if "mixed" in kinds and len(working) > 1:
        print("What agents ask hammer for, each agent on a different tool")
        seats = {agent: working[index % len(working)] for index, agent in enumerate(REQUEST_SEATS)}
        print("  " + ", ".join(f"{agent} on {tool}" for agent, tool in seats.items()))
        requests(check, "requests-mixed", seats, models, [next(words) for _word in range(6)], "mixed")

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
