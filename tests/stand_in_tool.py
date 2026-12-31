"""A stand-in AI tool: a real child process that behaves as its brief directs.

It prints the same JSON lines as a headless Copilot turn. A line in the brief
of the form ``stand-in: <directive>`` makes it fail, print nothing, hang,
pause, wait until other turns have started, report compactions, report
another model, report another session or report no session. A line of the
form ``run: <command>`` makes it report a tool call with that command.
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


def emit(record):
    print(json.dumps(record), flush=True)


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
    parser.add_argument("prompt")
    args = parser.parse_args()
    state = Path(args.state)

    brief = Path(re.fullmatch(r"Read the file (.+) and follow the instructions in it\.", args.prompt).group(1)).read_text(encoding="utf-8")
    # A fresh session's brief also quotes earlier turns; only this turn's input directs the stand-in.
    current = brief.split("## What to do in this turn", 1)[-1].splitlines()
    directives = dict((line.removeprefix("stand-in:").split(None, 1) + [""])[:2] for line in current if line.startswith("stand-in:"))
    inputs = [line for line in current if line.startswith("say:")]
    agent = re.match(r"# Turn \d+ for agent (\S+) ", brief).group(1)

    session = args.session or str(uuid.uuid4())
    record = state / f"session-{session}.json"
    if args.resume and not record.exists():
        print(f"no session {session} to resume", file=sys.stderr)
        return 3
    turns = json.loads(record.read_text(encoding="utf-8"))["turns"] + 1 if record.exists() else 1
    record.write_text(json.dumps({"turns": turns}), encoding="utf-8")

    note(state, agent, session, "start")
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
        emit({"type": "session.start", "data": {"sessionId": session, "copilotVersion": "stand-in"}})
    for _ in range(int(directives.get("compact") or 0)):
        emit({"type": "session.compaction_complete", "data": {}})
    for line in current:
        if line.startswith("run:"):
            emit({"type": "tool.execution_start", "data": {"toolName": "shell", "arguments": {"command": line.removeprefix("run:").strip()}}})
            emit({"type": "tool.execution_complete", "data": {"success": True, "result": {"content": "done"}}})
    if "hang" in directives:
        helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
        # Written whole, then renamed: a test reads it as soon as it exists.
        (state / "hanging.tmp").write_text(json.dumps([helper.pid, os.getpid()]), encoding="utf-8")
        os.replace(state / "hanging.tmp", state / "hanging.json")
        time.sleep(600)
    if "pause" in directives:
        time.sleep(float(directives["pause"]))
    if "fail" in directives:
        emit({"type": "session.error", "data": {"message": "the stand-in was told to fail"}})
        emit({"type": "result", "sessionId": session, "exitCode": 1})
        return 1

    reply = f"turn {turns}: {' | '.join(inputs)}"
    emit({"type": "assistant.message", "data": {"content": reply, "model": directives.get("model") or args.model}})
    note(state, agent, session, "end")
    result = {"type": "result", "exitCode": 0}
    if "no-session" not in directives:
        result["sessionId"] = session
    emit(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
