"""Turn the records a tool printed during a turn into lines a person can read.

``launch`` reads a finished turn for its session, reply and outcome. This
module reads the same output for what happened on the way: what the agent
said, which tools it called and what failed. It reads from a byte offset, so
a turn that is still running can be followed without reading its output again
from the start.

Every record becomes at least one event. A record this module has no words
for becomes an event of kind ``other`` that names its type, so nothing is
hidden.
"""

import json
import os
from pathlib import Path

from .launch import grok_unfinished

# The kinds of event, in the words the operator sees.
SAYS, TOOL, OK, ERROR, NOTE, DONE, FAILED, OTHER = "says", "tool", "ok", "error", "note", "done", "failed", "other"
TEXT_LIMIT = 4000
SUMMARY_LIMIT = 240
CHUNK_BYTES = 1 << 20
RECORD_LIMIT_BYTES = 32 << 20
# The argument that best says what a tool call does, tried in this order.
_TELLING = ("command", "cmd", "path", "file_path", "filePath", "target_file", "pattern", "query", "url", "skill", "description", "prompt")


def _event(kind, text, time=None, piece=False):
    # A piece of a message keeps its own spaces: they are the spaces between its words once the pieces are joined.
    text = str(text) if piece else str(text).strip()
    if len(text) > TEXT_LIMIT:
        text = text[:TEXT_LIMIT] + " ..."
    return {"kind": kind, "text": text, "time": time if isinstance(time, str) else None}


def _one_line(value, limit=SUMMARY_LIMIT):
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[:limit] + " ..."


def _part(record, key):
    value = record.get(key)
    return value if isinstance(value, dict) else {}


def _call(name, arguments):
    """Describe a tool call in one line: its name and its most telling argument."""
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            return _one_line(f"{name} {arguments}")
    if isinstance(arguments, dict) and arguments:
        for key in _TELLING:
            if isinstance(arguments.get(key), (str, int, float)):
                return _one_line(f"{name} {arguments[key]}")
        return _one_line(f"{name} {json.dumps(arguments, ensure_ascii=False)}")
    return _one_line(name)


def _last_line(text):
    lines = [line for line in str(text or "").splitlines() if line.strip()]
    return _one_line(lines[-1]) if lines else ""


def _copilot(record):
    kind, data, time = record.get("type"), _part(record, "data"), record.get("timestamp")
    who = "[subagent] " if "agentId" in record else ""
    if kind == "assistant.message":
        return [_event(SAYS, who + data["content"], time)] if isinstance(data.get("content"), str) and data["content"].strip() else []
    if kind == "tool.execution_start":
        return [_event(TOOL, who + _call(data.get("toolName") or "tool", data.get("arguments")), time)]
    if kind == "tool.execution_complete":
        if data.get("success") is False:
            return [_event(ERROR, who + "the tool call failed: " + _one_line(_part(data, "result").get("content") or _part(data, "error").get("message") or "no reason given"), time)]
        return []
    if kind == "session.error":
        return [_event(ERROR, data.get("message") or "session error", time)]
    if kind in ("session.warning", "session.info") and data.get("message"):
        return [_event(NOTE, data["message"], time)]
    if kind == "session.compaction_complete":
        return [_event(NOTE, "the tool shortened the session's context (a compaction)", time)]
    if kind == "session.start":
        return [_event(NOTE, f"session {data.get('sessionId')} on Copilot {data.get('copilotVersion') or 'of unknown version'}", time)]
    if kind == "result":
        code = record.get("exitCode")
        return [_event(DONE if code == 0 and type(code) is int else FAILED, f"the tool reported status {code}", time)]
    if kind in ("user.message", "assistant.turn_start", "assistant.turn_end"):
        return []
    return [_event(OTHER, kind or "a record with no type", time)]


def _claude(record):
    kind, subtype = record.get("type"), record.get("subtype")
    who = "[subagent] " if record.get("parent_tool_use_id") else ""
    blocks = _part(record, "message").get("content")
    blocks = [block for block in blocks if isinstance(block, dict)] if isinstance(blocks, list) else []
    if kind == "assistant":
        events = []
        for block in blocks:
            if block.get("type") == "text" and isinstance(block.get("text"), str) and block["text"].strip():
                events.append(_event(SAYS, who + block["text"]))
            elif block.get("type") == "tool_use":
                events.append(_event(TOOL, who + _call(block.get("name") or "tool", block.get("input"))))
        return events
    if kind == "user":
        failed = [block for block in blocks if block.get("type") == "tool_result" and block.get("is_error") is True]
        return [_event(ERROR, who + "the tool call failed: " + _one_line(block.get("content"))) for block in failed]
    if kind == "system" and subtype == "init":
        return [_event(NOTE, f"session {record.get('session_id')} on Claude Code {record.get('claude_code_version') or 'of unknown version'}, model {record.get('model')}")]
    if kind == "system" and subtype == "compact_boundary":
        return [_event(NOTE, "the tool shortened the session's context (a compaction)")]
    if kind == "result":
        if record.get("is_error") is False:
            return [_event(DONE, "the tool reported that the turn finished")]
        return [_event(FAILED, _one_line(record.get("result") or subtype or "the tool did not say that the turn finished"))]
    return [_event(OTHER, "/".join(str(part) for part in (kind, subtype) if part) or "a record with no type")]


def _codex(record):
    kind, item = record.get("type"), _part(record, "item")
    what = item.get("type")
    if kind == "item.completed" and what == "agent_message":
        return [_event(SAYS, item["text"])] if isinstance(item.get("text"), str) and item["text"].strip() else []
    if what == "command_execution":
        if kind == "item.started":
            return [_event(TOOL, _call("shell", {"command": item.get("command")}))]
        if kind == "item.completed":
            code = item.get("exit_code")
            return [_event(OK if code == 0 else ERROR, " · ".join(part for part in (f"exit {code}", _last_line(item.get("aggregated_output"))) if part))]
        return []
    if what == "mcp_tool_call":
        if kind == "item.started":
            return [_event(TOOL, _call(f"{item.get('server')}.{item.get('tool')}", item.get("arguments")))]
        if kind == "item.completed" and item.get("error"):
            return [_event(ERROR, "the tool call failed: " + _one_line(item["error"]))]
        return []
    if what == "file_change" and kind == "item.completed":
        changes = item.get("changes") if isinstance(item.get("changes"), list) else []
        paths = [str(change.get("path")) for change in changes if isinstance(change, dict)]
        return [_event(TOOL, _one_line("edit " + ", ".join(paths)))]
    if kind == "thread.started":
        return [_event(NOTE, f"session {record.get('thread_id')}")]
    if kind == "turn.completed":
        return [_event(DONE, "the tool reported that the turn finished")]
    if kind in ("turn.failed", "error"):
        return [_event(FAILED, _one_line(_part(record, "error").get("message") or record.get("message") or "the turn failed"))]
    if kind == "turn.started" or what == "tool_call":
        return []
    return [_event(OTHER, "/".join(str(part) for part in (kind, what) if part) or "a record with no type")]


def _antigravity(record):
    kind = record.get("event")
    if kind == "init":
        return [_event(NOTE, f"session {record.get('conversation_id')}")]
    if kind == "result":
        result = _part(record, "result")
        events = [_event(SAYS, result["response"])] if isinstance(result.get("response"), str) and result["response"].strip() else []
        if result.get("status") == "SUCCESS":
            return [*events, _event(DONE, "the tool reported that the turn finished")]
        return [*events, _event(FAILED, _one_line(result.get("error") or result.get("status") or "the turn failed"))]
    if kind == "step_update":
        step = _part(record, "step_update")
        return [_event(OTHER, f"step {step.get('step_index')}: {step.get('step_type')} {step.get('state')}")]
    return [_event(OTHER, kind or "a record with no type")]


def _grok(record):
    kind = record.get("type")
    if kind == "text" and isinstance(record.get("data"), str):
        # Grok sends what it says a few characters at a time: read() joins the pieces.
        return [_event(SAYS, record["data"], piece=True)] if record["data"] else []
    if kind == "tool_call":
        # Grok 1.0.122 carries a call's arguments as rawInput; its guide shows them as arguments.
        return [_event(TOOL, _call(record.get("toolName") or "tool", record.get("rawInput") or record.get("arguments")))]
    if kind == "tool_call_update":
        # One update names the files and carries no status; the next carries the outcome.
        status = record.get("status")
        if status == "completed":
            return [_event(OK, status)]
        if status == "failed":
            # A failed call says why in its content, as "User cancelled the execution" for one that needed approval.
            blocks = record.get("content") if isinstance(record.get("content"), list) else []
            said = [_part(block, "content").get("text") for block in blocks if isinstance(block, dict)]
            why = next((text for text in said if isinstance(text, str) and text.strip()), None)
            return [_event(ERROR, _one_line(f"the tool call failed: {why}") if why else "the tool call failed")]
        return []
    if kind == "end":
        unfinished = grok_unfinished(record)
        return [_event(FAILED, _one_line(unfinished))] if unfinished else [_event(DONE, "the tool reported that the turn finished")]
    if kind == "error":
        return [_event(ERROR, record.get("message") or "the turn failed")]
    return [_event(OTHER, kind or "a record with no type")]


_RENDERERS = {"copilot": _copilot, "claude": _claude, "codex": _codex, "antigravity": _antigravity, "grok": _grok}


def _named(record):
    """Say which record this is, in the tool's own words for it."""
    parts = (record.get("type") or record.get("event"), record.get("subtype"), _part(record, "item").get("type"))
    return "/".join(str(part) for part in parts if part) or "a record with no type"


def render(provider_key, record):
    """Return the events one output record stands for: always at least one.

    A record that has no line of its own, such as the start of a turn,
    becomes an event of kind ``other`` naming its type. So does a record
    whose content is not what its type promises: one bad record never hides
    the records after it.
    """
    renderer = _RENDERERS.get(provider_key)
    if renderer is None or not isinstance(record, dict):
        return [_event(OTHER, "a record hammer cannot read for this tool")]
    try:
        events = renderer(record)
    except Exception as exc:  # The record is in the output file whatever is wrong with it.
        return [_event(OTHER, f"{_named(record)}: a record hammer could not put into words ({type(exc).__name__}); it is in the output file")]
    return events or [_event(OTHER, _named(record))]


def read(provider_key, path, offset=0, final=False):
    """Return (events, next offset, whether more is waiting) for the complete records at and after a byte offset.

    A last line that the tool has not finished writing is left for the next
    call, unless ``final`` says the turn is over: then nothing more will be
    written and the line is read as it stands. More is waiting when the file
    goes on beyond what this call read. A missing file has no events.
    """
    try:
        with open(Path(path), "rb") as file:
            size = os.fstat(file.fileno()).st_size
            file.seek(offset)
            data = file.read(CHUNK_BYTES)
            # A record longer than one chunk is read whole, up to a limit.
            while b"\n" not in data and len(data) < RECORD_LIMIT_BYTES:
                more = file.read(CHUNK_BYTES)
                if not more:
                    break
                data += more
    except OSError:
        return [], offset, False
    reached = offset + len(data) >= size
    end = data.rfind(b"\n") + 1
    if final and reached and data[end:].strip():
        end = len(data)
    if not end:
        if len(data) >= RECORD_LIMIT_BYTES:
            return [_event(OTHER, "a record too long to show; it is in the output file")], offset + len(data), not reached
        return [], offset, False
    made, position = [], 0  # For each record: where its line starts, and the events it became.
    for raw in data[:end].split(b"\n"):
        start, position = position, position + len(raw) + 1
        line = raw.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        try:
            record = json.loads(line) if line.startswith("{") else None
        except ValueError:
            record = None
        if isinstance(record, dict):
            made.append((start, render(provider_key, record)))
        else:
            made.append((start, [_event(OTHER, "a line that is not a record: " + _one_line(line, 120))]))
    waits = False
    if provider_key == "grok" and not final and reached:
        # Grok prints a message a few letters at a record. One it is still printing is left for the next call,
        # which reads it from its first piece, so that it is one line however many calls it took to arrive.
        kept = len(made)
        while kept and all(event["kind"] == SAYS for event in made[kept - 1][1]):
            kept -= 1
        if kept < len(made):
            end, made, waits = made[kept][0], made[:kept], True
    events = [event for _, found in made for event in found]
    if provider_key == "grok":
        events = _joined(events)
    return events, offset + end, offset + end < size and not waits


def _joined(events):
    """Join what a tool said in consecutive pieces into one event, and leave out a joined event that says nothing.

    The pieces are joined as they were printed, and the whole is then trimmed.
    """
    joined = []
    for event in events:
        if event["kind"] == SAYS and joined and joined[-1]["kind"] == SAYS:
            joined[-1] = {**joined[-1], "text": joined[-1]["text"] + event["text"]}
        else:
            joined.append(dict(event))
    joined = [{**event, "text": event["text"].strip()} if event["kind"] == SAYS else event for event in joined]
    return [event for event in joined if event["kind"] != SAYS or event["text"]]
