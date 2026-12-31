"""Check hammer against the AI tools installed on this machine, alone and together.

Development tool. It runs small real turns, so it uses each tool's account
and is not part of the test suite. Everything it does goes through the
commands an operator or a script would type, in a hammer home of its own.

    python tools/live_check.py --model copilot=MODEL --model codex=MODEL ...

Give each tool to check with the model to ask it for, named as the tool
itself accepts it. Three kinds of check run:

alone     One campaign for each tool. ``hammer ask`` twice: the second turn
          must recall a word from the first, which shows the session was
          resumed.
together  One campaign whose agents are each on a different tool, all given
          input and run by one engine at once, twice.
relay     For each tool and the next one in the list, a writer on the first
          and a reviewer on the second: the writer's reply, as hammer
          recorded it, becomes the reviewer's input.

Record what this prints, with each tool's version, in docs/compatibility.rst.
"""

import argparse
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], epilog="Example: python tools/live_check.py --model copilot=claude-sonnet-5.5 --model codex=gpt-6.3-astra")
    parser.add_argument("--model", action="append", default=[], metavar="TOOL=MODEL", help="A tool to check and the model to ask it for. Repeat for each tool.")
    parser.add_argument("--only", choices=("alone", "together", "relay"), action="append", help="Run only this kind of check. Repeat for more than one (default: all three).")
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
    kinds = arguments.only or ["alone", "together", "relay"]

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
    words = iter(WORDS * 4)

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
