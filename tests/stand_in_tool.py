"""A stand-in AI tool: a real child process that behaves as its brief directs.

It prints JSON lines for a headless Copilot, Codex or Grok turn, chosen
with ``--format``. A line in the brief
of the form ``stand-in: <directive>`` makes it fail, give the turn up while
exiting cleanly, print nothing, hang,
pause, wait until other turns have started, report compactions, report
another model, report another session or report no session. A line of the
form ``run: <command>`` makes it report a tool call with that command. A line
``reply:`` makes what follows it the reply, word for word.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path


def emit(*records):
    for record in records:
        print(json.dumps(record), flush=True)


# The records each tool prints for the same events of a turn.
FORMATS = {
    "copilot": {
        "start": lambda session: [{"type": "session.start", "data": {"sessionId": session, "copilotVersion": "stand-in"}}],
        "call": lambda command: [
            {"type": "tool.execution_start", "data": {"toolName": "shell", "arguments": {"command": command}}},
            {"type": "tool.execution_complete", "data": {"success": True, "result": {"content": "done"}}},
        ],
        "fail": lambda session, message: [{"type": "session.error", "data": {"message": message}}, {"type": "result", "sessionId": session, "exitCode": 1}],
        "reply": lambda reply, model: [{"type": "assistant.message", "data": {"content": reply, "model": model}}],
        "end": lambda session: [{"type": "result", "exitCode": 0, **({"sessionId": session} if session else {})}],
    },
    # Codex names its session itself and never names the model that answered.
    "codex": {
        "start": lambda session: [{"type": "thread.started", "thread_id": session}],
        "call": lambda command: [
            {"type": "item.started", "item": {"type": "command_execution", "command": command, "status": "in_progress"}},
            {"type": "item.completed", "item": {"type": "command_execution", "command": command, "aggregated_output": "done\n", "exit_code": 0}},
        ],
        "fail": lambda session, message: [{"type": "turn.failed", "error": {"message": message}}],
        "reply": lambda reply, model: [{"type": "item.completed", "item": {"type": "agent_message", "text": reply}}],
        "end": lambda session: [{"type": "turn.completed"}],
    },
    # Grok reports the session only at the end of the turn.
    "grok": {
        "start": lambda session: [{"type": "available_commands", "tools": ["read_file", "run_terminal_command"]}],
        "call": lambda command: [
            {"type": "tool_call", "toolCallId": "call-1", "toolName": "run_terminal_command", "rawInput": {"command": command}},
            {"type": "tool_call_update", "toolCallId": "call-1", "status": "completed"},
        ],
        "fail": lambda session, message: [{"type": "error", "message": message}],
        "reply": lambda reply, model: [{"type": "text", "data": reply}],
        "end": lambda session: [{"type": "end", "stopReason": "end_turn", **({"sessionId": session} if session else {})}],
    },
}


def note(state, agent, session, event):
    """Record a start or an end in a file of its own: turns that run at once cannot share one.

    The time is from the high-resolution counter, which processes on one
    machine share; the wall clock is too coarse on Windows to order a turn's
    end and the next turn's start.
    """
    events = state / "events"
    events.mkdir(exist_ok=True)
    (events / f"{uuid.uuid4()}.json").write_text(json.dumps({"agent": agent, "session": session, "event": event, "time": time.perf_counter_ns()}), encoding="utf-8")


def starts(state):
    count = 0
    for path in (state / "events").iterdir():
        try:
            count += json.loads(path.read_text(encoding="utf-8"))["event"] == "start"
        except ValueError:
            pass
    return count


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("state")
    parser.add_argument("--session")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--model")
    parser.add_argument("--mcp")
    parser.add_argument("--format", choices=sorted(FORMATS), default="copilot")
    parser.add_argument("prompt")
    args = parser.parse_args()
    state = Path(args.state)
    records = FORMATS[args.format]

    brief = Path(re.fullmatch(r"Read the file (.+) and follow the instructions in it\.", args.prompt).group(1)).read_text(encoding="utf-8")
    # A fresh session's brief also quotes earlier turns; only this turn's input directs the stand-in.
    current = brief.split("## What to do in this turn", 1)[-1].splitlines()
    agent = re.match(r"# Turn \d+ for agent (\S+) ", brief).group(1)
    # What follows a line "reply:" is the reply, word for word, up to the next input. "reply from NAME:" is
    # for that agent alone and "reply from NAME in turn N:" for that turn of its own, each up to a line
    # "end of reply from NAME"; the most particular line that fits is the one followed. Nothing under such
    # a line directs this turn: it may hold what another agent is to be told.
    number = int(re.match(r"# Turn (\d+) for agent", brief).group(1))
    scripted = None
    for marker in (f"reply from {agent} in turn {number}:", f"reply from {agent}:", "reply:"):
        if marker in current:
            rest = current[current.index(marker) + 1 :]
            ends = (lambda line: line.startswith("## Input ")) if marker == "reply:" else (lambda line: line == f"end of reply from {agent}" or line.startswith("## Input "))
            end = next((index for index, line in enumerate(rest) if ends(line)), len(rest))
            scripted = "\n".join(rest[:end]).strip()
            current = current[: current.index(marker)]
            break
    # A test may also lay down what an agent replies in each of its turns, in a file of its own.
    script = state / f"script-{agent}.json"
    if script.exists():
        scripted = json.loads(script.read_text(encoding="utf-8")).get(str(number), scripted)
    if agent == "sys-q":
        # hammer's own agent is given other agents' replies to read. Nothing in them directs the stand-in:
        # only its script does, which is its reply, or lines that start with "stand-in:".
        current = [line for line in (scripted or "").splitlines() if line.startswith("stand-in:")]
        scripted = None if current else scripted
    directives = dict((line.removeprefix("stand-in:").split(None, 1) + [""])[:2] for line in current if line.startswith("stand-in:"))
    inputs = [line for line in current if line.startswith("say:")]

    if "write-scratch" in directives:
        heading = brief.split("## What to do in this turn", 1)[0]
        named = re.search(r"^Scratch folder for this turn: (.+)$", heading, re.MULTILINE)
        if not named or not Path(named[1]).is_dir():
            print("the brief does not name an existing turn scratch folder", file=sys.stderr)
            return 4
        (Path(named[1]) / "probe.txt").write_text(directives["write-scratch"], encoding="utf-8")

    session = args.session or str(uuid.uuid4())
    record = state / f"session-{session}.json"
    if args.resume and not record.exists():
        print(f"no session {session} to resume", file=sys.stderr)
        return 3
    turns = json.loads(record.read_text(encoding="utf-8"))["turns"] + 1 if record.exists() else 1
    record.write_text(json.dumps({"turns": turns}), encoding="utf-8")

    note(state, agent, session, "start")
    if args.mcp and "use-tools" in directives:
        server = json.loads(Path(args.mcp).read_text(encoding="utf-8"))["mcpServers"]["hammer"]
        messages = [
            ("initialize", {"protocolVersion": "2025-11-25"}),
            ("tools/list", {}),
            ("tools/call", {"name": "list_models", "arguments": {"tool": "copilot"}}),
            ("tools/call", {"name": "add_agent", "arguments": {"name": "second"}}),
            ("tools/call", {"name": "add_agent", "arguments": {"name": "second", "role": "peer-writer"}}),
        ]
        data = "".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n" for i, (method, params) in enumerate(messages))
        env = {**os.environ, "PATH": str(Path(sys.executable).parent), "PYTHONPATH": ""}
        child = subprocess.run([server["command"], *server["args"]], input=data, capture_output=True, timeout=30, encoding="utf-8", env=env)
        if child.returncode:
            print(child.stderr, file=sys.stderr)
            return child.returncode
        scripted = "\n".join(json.loads(line)["result"]["content"][0]["text"] for line in child.stdout.splitlines()[2:])
    if "other-session" in directives:
        session = "another-" + session
    if "await-starts" in directives:
        deadline = time.monotonic() + 15
        while starts(state) < int(directives["await-starts"]):
            if time.monotonic() > deadline:
                print("the other turns never started", file=sys.stderr)
                return 4
            time.sleep(0.02)

    if "silent" in directives:
        return 0
    if "no-session" not in directives:
        emit(*records["start"](session))
    for _ in range(int(directives.get("compact") or 0)):
        emit({"type": "session.compaction_complete", "data": {}})
    for line in current:
        if line.startswith("run:"):
            emit(*records["call"](line.removeprefix("run:").strip()))
    if "hang" in directives:
        helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
        # Written whole, then renamed: a test reads it as soon as it exists.
        (state / "hanging.tmp").write_text(json.dumps([helper.pid, os.getpid()]), encoding="utf-8")
        os.replace(state / "hanging.tmp", state / "hanging.json")
        time.sleep(600)
    if "pause" in directives:
        time.sleep(float(directives["pause"]))
    if "fail" in directives:
        emit(*records["fail"](session, "the stand-in was told to fail"))
        return 1
    if "give-up" in directives:
        # As a tool does that cannot ask for an approval: the cause is on standard error and the exit is clean.
        print("permission required: a tool was not run, as a headless run cannot ask for approval", file=sys.stderr)
        emit(*records["fail"](session, "the stand-in gave the turn up"))
        return 0

    reply = f"turn {turns}: {' | '.join(inputs)}"
    if scripted is not None:
        reply = scripted
    emit(*records["reply"](reply, directives.get("model") or args.model))
    note(state, agent, session, "end")
    emit(*records["end"](None if "no-session" in directives else session))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
