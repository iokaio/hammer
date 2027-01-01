"""A page in the operator's browser for watching a campaign and steering it.

``hammer view`` serves one page from this machine to this machine. The page
asks for small JSON answers built from the campaign's files, and its buttons
call the same ``store`` functions the ``hammer agent`` and ``hammer config``
commands call. So the engine sees a button exactly as it sees a command: as
a changed file. The viewer keeps no state, the engine never knows whether one
is running, and no agent ever talks to it.

What protects it: it listens on the loopback address only; every request
for data or for a change must carry a token made when it starts; a request
must name this server as its host, and a change must come from its own page;
no path is ever taken from a request.
"""

import hmac
import html
import http.server
import json
import os
import secrets
import string
import socket
import sys
import threading
import urllib.parse
import webbrowser
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path

from . import VERSION_LINE, copies, engine, launch, providers, records, requests, store

ADDRESS = "127.0.0.1"
TOKEN_HEADER = "X-Hammer-Token"
BODY_LIMIT_BYTES = 1_000_000
# How much of a refused request's body is read and thrown away so that the
# refusal reaches a sender that is still sending.
DRAIN_LIMIT_BYTES = 16_000_000
EXCERPT_CHARACTERS = 600
# The most folders of one directory the chooser lists.
PLACES_LIMIT = 2000
# Actions that address an assignment or another request by number, or reset the campaign count.
REQUEST_ACTIONS = ("approve", "decline", "answer", "apply", "keep", "carry-on", "withdraw-task", "accept-limit", "notice-seen")
ACTIONS = ("send", "note", "retry", "retry-fresh", "release", "renew", "stop", "add", "withdraw", *REQUEST_ACTIONS, "allow-tools", "agent-tools", "copy-enable", "copy-disable", "copy-join", "copy-remove")
# Where a change to the configuration is written: the file for every campaign
# in the hammer home, or the file of this campaign alone.
SCOPES = ("home", "campaign")
ROLE_TITLES = {
    "coordinator": "Coordinator",
    "coordinator-reviewer": "Coordinator reviewer",
    "troubleshooter": "Troubleshooter",
    "peer-writer": "Peer writer",
    "peer-reviewer": "Peer reviewer",
    store.SYS: f"{store.SYSQ}, hammer's own agent",
}


class Refused(Exception):
    """A request the viewer will not serve, with the HTTP status to answer."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def page():
    """Return the page's HTML, which carries its own styles and script."""
    return resources.files("hammer").joinpath("pages", "view.html").read_text(encoding="utf-8")


def tutorial():
    """Return the tutorial's HTML: reading matter with its own styles, no script, and the version as --version prints it."""
    return resources.files("hammer").joinpath("pages", "tutorial.html").read_text(encoding="utf-8").replace("__VERSION__", html.escape(VERSION_LINE))


def picture():
    """Return the bytes of the one picture the page can show."""
    return resources.files("hammer").joinpath("pages", "hal.png").read_bytes()


def _excerpt(text):
    text = text or ""
    return text if len(text) <= EXCERPT_CHARACTERS else text[:EXCERPT_CHARACTERS].rstrip() + " ..."


def _when(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="seconds")


def state(campaign):
    """Return the campaign as the page's first column and header show it."""
    current = store.open_campaign(campaign.home, campaign.name)
    held = engine.holder(campaign)
    agents = []
    for agent in store.agents(campaign):
        name = agent["name"]
        copy = copies.for_agent(campaign, agent)
        workspace = str(store.agent_directory(campaign, name)) if store.is_system(agent) else campaign.workspace
        if copy:
            workspace = copy["directory"]
        try:
            profile = store.assignment(campaign, agent)
            tool, model, problem = profile.provider, profile.model, None
        except store.StoreError as exc:
            tool, model, problem = None, None, str(exc)
        status = store.status(campaign, agent)
        running = agent["running"] if isinstance(agent["running"], dict) else None
        last_output = None
        calls_bytes = 0
        if running:
            directory = store.turn_directory(campaign, name, running.get("turn") or 0)
            try:
                last_output = _when((directory / "output.jsonl").stat().st_mtime)
            except OSError:
                pass
            try:
                calls_bytes = (directory / "calls.json").stat().st_size
            except OSError:
                pass
        ledger = store.ledger(campaign, name)
        agents.append(
            {
                "name": name,
                "directory": workspace,
                "status": status,
                "assigned": store.assigned(agent),
                # hammer's own agent, which takes its input from hammer alone.
                "system": store.is_system(agent),
                "provider": tool,
                "model": model,
                "problem": problem,
                "turns": agent["turns"],
                "queued": len(store.inbox(campaign, name)),
                # Which inputs they are: one taken back and another sent leave the count as it was.
                "inbox": store.inbox(campaign, name),
                "blocked": agent["blocked"],
                "running": running,
                # When the running turn's tool last wrote anything: a long silence is the sign of a stall.
                "last_output": last_output,
                "calls_bytes": calls_bytes,
                # What the running turn has started, as its engine last measured it; None when it cannot be trusted.
                "load": engine.read_load(campaign, name, running.get("turn") or 0, held) if running and status == "running" else None,
                "has_session": bool(agent.get("session")),
                "sessions": len(agent.get("sessions") or []),
                "session_turns": agent.get("session_turns", 0),
                "session_compactions": agent.get("session_compactions", 0),
                "renewal_due": engine.due_for_renewal(campaign, agent, tool, workspace),
                "stop_requested": bool(running) and store.stop_requested(campaign, name, running.get("turn")),
                # Changes whenever a note is added, so the page knows to read the ledger again.
                "ledger_bytes": ledger.stat().st_size if ledger.exists() else 0,
            }
        )
    return {
        "campaign": campaign.name,
        "workspace": campaign.workspace,
        "copies": copies.summary(campaign),
        "engine": held,
        "load_total": engine.total_load([agent["load"] for agent in agents if agent["status"] == "running"]),
        "limits": {
            "renew_after_turns": campaign.renew_after_turns,
            "renew_after_compactions": campaign.renew_after_compactions,
            "turn_time_limit_seconds": campaign.time_limit_seconds,
        },
        "agents": agents,
        # What agents asked for that waits for the operator, the messages held at the limit, and the work they gave each other.
        "requests": requests.summary(campaign),
        "task_limits": requests.limits(campaign),
        "outside_notices": [notice for notice in requests.outside_notices(campaign) if not notice["seen"]],
        # A command or another page may have changed access since this viewer opened.
        "allow_all_tools": current.allow_all_tools,
        "agent_tools": current.agent_tools,
        # What the page offers when an agent is added.
        "roles": [{"role": role, "title": ROLE_TITLES[role], "pair": role in store.PAIR_ROLES} for role in store.AGENT_ROLES],
        # hammer's own agent, which no other agent may be named after.
        "system": store.SYS,
        # What the page calls it.
        "system_title": store.SYSQ,
        # The tools hammer knows; whether each is installed is asked for when the page needs it.
        "tools": [{"key": item.key, "name": item.name} for item in providers.PROVIDERS],
        "version": VERSION_LINE,
        # Where everything hammer keeps is: the page says so, as hammer doctor does.
        "data": str(campaign.home),
        "time": store.now(),
    }


def projects(home, here=None):
    """Return the campaigns of the hammer home as the chooser lists them, the one for ``here`` first."""
    found = []
    wanted = store.place(here) if here else None
    for name in store.campaigns(home):
        try:
            campaign = store.open_campaign(home, name)
            holder = engine.holder(campaign)
            found.append(
                {
                    "name": name,
                    "workspace": campaign.workspace,
                    "allow_all_tools": campaign.allow_all_tools,
                    "agent_tools": campaign.agent_tools,
                    "agents": [agent["name"] for agent in store.agents(campaign)],
                    "engine": bool(holder and holder["running"]),
                    "here": store.place(campaign.workspace) == wanted,
                    "problem": None,
                }
            )
        except store.StoreError as exc:
            found.append({"name": name, "workspace": None, "agents": [], "engine": False, "here": False, "problem": str(exc)})
    return sorted(found, key=lambda item: (not item["here"], item["name"]))


def whole_path(path):
    """Return a directory path that was given whole, or refuse it.

    A path is whole when it would name the same place wherever hammer was
    started. On Windows that takes a drive: ``\\work`` is not whole, though
    Python 3.12 calls it absolute and Python 3.13 does not.
    """
    # A character below a space is in no path a person chooses, and a NUL makes the system's calls raise.
    given = Path(os.path.expanduser(path)) if isinstance(path, str) and path and not any(ord(character) < 32 for character in path) else None
    if given is None or not given.is_absolute():
        raise store.StoreError("give the whole path of a directory, for example the one shown when this page opened")
    return Path(os.path.abspath(given))


def places(home, path):
    """Return the folders inside one directory, by name, for choosing where a new campaign's agents work.

    Only folder names are given. No file is named and nothing is read.
    """
    directory = whole_path(path)
    names = []
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                try:
                    if entry.is_dir():
                        names.append(entry.name)
                except OSError:
                    continue
    except OSError as exc:
        raise store.StoreError(f"{directory} cannot be opened as a directory: {exc.strerror or exc}") from None
    names.sort(key=str.lower)
    if sys.platform == "win32":
        roots = [f"{letter}:\\" for letter in string.ascii_uppercase if os.path.isdir(f"{letter}:\\")]
    else:
        roots = ["/"]
    return {
        "path": str(directory),
        "parent": None if directory.parent == directory else str(directory.parent),
        "directories": names[:PLACES_LIMIT],
        "more": max(0, len(names) - PLACES_LIMIT),
        "shortcuts": [str(Path.home()), *roots],
        "suggested": store.suggest_name(directory, store.campaigns(home)),
        "campaigns": store.campaign_for(home, directory),
    }


def _ending(campaign, record, number):
    """Return (result, outcome, reason) of one turn as its files say.

    Only the turn the agent's record names as running is running. A turn
    with no result otherwise, or with one that cannot be read, says so and
    is never shown as still running.
    """
    path = store.turn_directory(campaign, record["name"], number) / "result.json"
    if path.exists():
        try:
            result = engine.read_result(campaign, record["name"], number)
            if isinstance(result.get("outcome"), str):
                return result, result["outcome"], result.get("reason")
            return None, "unreadable", f"{path} names no outcome"
        except store.StoreError as exc:
            return None, "unreadable", str(exc)
    running = record["running"] if isinstance(record["running"], dict) else {}
    if running.get("turn") == number:
        return None, "running", None
    if number > record["turns"]:
        # A turn newer than any the agent's record counts is one an engine
        # is starting right now: its directory is made a moment before the
        # record says so. With no engine, it is one an engine left behind.
        holder = engine.holder(campaign)
        if holder and holder["running"]:
            return None, "running", None
        return None, "unrecorded", f"an engine stopped while it was starting this turn, which has no result in {path.parent}. The next hammer run records it as interrupted"
    return None, "unrecorded", f"this turn has no result on record in {path.parent}, and it is not running"


def _command_line(argv):
    """Return a command's arguments on one line, with quotes round one that is empty or holds a space or a quote."""
    parts = []
    for argument in argv:
        argument = str(argument)
        plain = argument and not any(character.isspace() or character == '"' for character in argument)
        parts.append(argument if plain else '"' + argument.replace('"', '\\"') + '"')
    return " ".join(parts)


def _sent(directory, command):
    """Return everything hammer gave a turn's tool: the command, where it ran, what was added to its environment and the brief.

    A part that is not on record is None: a refused turn ran no command.
    """
    brief = directory / "brief.md"
    try:
        text = brief.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = None
    argv = command.get("argv") if isinstance(command.get("argv"), list) else []
    added = command.get("environment") if isinstance(command.get("environment"), dict) else {}
    # The brief may point to files hammer wrote beside the agent's turns: how to ask hammer for
    # something, and how an agent of its role works. hammer writes them again at each turn.
    files = []
    for name, title in (
        ("guide.md", "How to ask hammer for something"),
        ("method.md", "How an agent of its role works"),
        ("blocks.md", "Request blocks if hammer's tools do not answer"),
    ):
        path = directory.parent.parent / name
        if text and str(path) in text:
            try:
                files.append({"name": name, "title": title, "file": str(path), "text": path.read_text(encoding="utf-8", errors="replace")})
            except OSError:
                files.append({"name": name, "title": title, "file": str(path), "text": None})
    return {
        "command": _command_line(argv) if argv else None,
        "argv": [str(argument) for argument in argv],
        "folder": command.get("cwd") if argv else None,
        "environment": {str(key): str(value) for key, value in added.items()} if argv else {},
        "brief": text,
        "brief_file": str(brief),
        "files": files,
    }


def _tools(command, result):
    """Return in words whether the agent had hammer's tools in a turn, or None for a turn recorded before hammer had any."""
    if "agent_tools" not in command:
        return None
    if not command["agent_tools"]:
        return f"Not given: {command.get('tools_reason') or 'no reason was recorded'}"
    if result and not result.get("mcp_started"):
        return "Given, but the AI tool never started hammer's server, so the agent had request blocks only"
    return "Given"


def _plain(subject):
    """Return a subject without what an agent changes to make a name acceptable."""
    return "".join(character for character in str(subject or "").lower() if character.isalnum())


def _correction(log, number, entry):
    """Find the later successful call that corrects a refused one, or None.

    It is for the same subject, whose spelling may be what was wrong, or it
    changes one argument only. A repeat of an earlier success corrects nothing.
    """
    if not entry["isError"]:
        return None
    tool = entry["tool"]
    key = {"add_agent": "name", "assign_task": "task", "report_task": "task", "answer_question": "question",
           "ask_question": "text", "add_note": "text", "record_limit": "text"}.get(tool)
    asked = entry["arguments"]
    subject = _plain(asked.get(key))
    for index, later in enumerate(log[number:], number + 1):
        if later["tool"] != tool or later["isError"] or later.get("repeat"):
            continue
        made = later["arguments"]
        if not subject or _plain(made.get(key)) == subject or sum(asked.get(name) != made.get(name) for name in {*asked, *made}) == 1:
            return index
    return None


def _calls(log, made):
    """Return what the agent asked hammer's tools in a turn and what it was told, each with the request that came of it."""
    shown = []
    for position, entry in enumerate(log, 1):
        first = log[entry["repeat"] - 1] if entry.get("repeat") else entry
        index = first.get("index")
        call = {key: entry.get(key) for key in ("tool", "arguments", "isError", "answer", "repeat")}
        call["request"] = made[index] if index is not None and index < len(made) else None
        call["corrected_by"] = _correction(log, position, entry)
        shown.append(call)
    return shown


def _turn(campaign, record, number, whole):
    """Return one turn as the page shows it: excerpts for the list, everything when opened."""
    name = record["name"]
    directory = store.turn_directory(campaign, name, number)
    given = "\n\n".join(path.read_text(encoding="utf-8", errors="replace").rstrip() for path in store.turn_inputs(campaign, name, number))
    result, outcome, reason = _ending(campaign, record, number)
    result = result or {}
    try:
        command = store.read_state(directory / "command.json", engine.COMMAND_FORMAT)
    except store.StoreError:
        command = {}
    asked = command.get("requested") if isinstance(command.get("requested"), dict) else {}
    reply = result.get("reply") or ""
    try:
        found = requests.turn_record(campaign, name, number)
        made = (found or {}).get("requests") or []
        # After the requests of the reply's blocks come those hammer made for reports the turn owed and did not make.
        looked_for = (found or {}).get("looked_for") or []
        cards = [requests.card(campaign, requests.read(campaign, item)) for item in made + looked_for]
    except store.StoreError:
        found, made, cards = None, [], []
    if cards:
        # Each request block is shown as one line in the reply and as a card under it.
        reply = requests.shown(reply, requests.of_turn(campaign, name, number, blocks_only=True) or [])
    for card in cards:
        card["characters"] = len(card["text"] or "")
        if not whole:
            card["text"] = _excerpt(card["text"])
    try:
        called = requests.calls(directory)
    except store.StoreError:
        called = []
    return {
        "number": number,
        "outcome": outcome,
        "reason": reason,
        "started": result.get("started"),
        "finished": result.get("finished"),
        "provider": asked.get("provider"),
        # What was asked for and what the tool said it used are kept apart:
        # some tools report no model, and a failed start reports no session.
        "model_requested": asked.get("model"),
        "model_reported": result.get("model"),
        "session_requested": asked.get("session"),
        "session_reported": result.get("session"),
        "resumed": asked.get("resume"),
        "renewed_because": command.get("renewed_because"),
        "containment": result.get("containment"),
        # The most the turn's processes were seen to run; None for a turn recorded before hammer measured it.
        "load_peak": engine.clean_load(result["load_peak"]) if isinstance(result.get("load_peak"), dict) else None,
        "has_output": (directory / "output.jsonl").exists(),
        "directory": str(directory),
        "input": given if whole else _excerpt(given),
        "reply": reply if whole else _excerpt(reply),
        "input_truncated": not whole and len(given) > EXCERPT_CHARACTERS,
        "reply_truncated": not whole and len(reply) > EXCERPT_CHARACTERS,
        "input_characters": len(given),
        "reply_characters": len(reply),
        "requests": cards,
        "request_status": requests.request_status(found) if outcome == "completed" and not reason and not store.is_system(record) else None,
        "tools": _tools(command, result),
        # The list of turns shows how many calls were made; an opened turn shows each.
        "call_count": len(called),
        "calls": _calls(called, made) if whole else None,
        # What hammer gave the tool is read only when one turn is asked for in full.
        "sent": _sent(directory, command) if whole else None,
    }


def agent(campaign, name):
    """Return one agent's turns, oldest first, with what is queued for it and its ledger."""
    record = store.read_agent(campaign, name)
    box = store.agent_directory(campaign, name) / "inbox"
    ledger = store.ledger(campaign, name)
    turns = [_turn(campaign, record, number, whole=False) for number in store.turn_numbers(campaign, name)]
    if record["running"] and turns and turns[-1]["outcome"] == "running":
        turns[-1]["started"] = record["running"].get("started")
    queued = []
    for number in store.inbox(campaign, name):
        try:
            text = (box / f"{store.ordinal(number)}.md").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue  # The engine took it into a turn between the listing and this read.
        queued.append({"number": number, "text": _excerpt(text), "truncated": len(text) > EXCERPT_CHARACTERS, "characters": len(text)})
    return {
        "name": name,
        "turns": turns,
        "queued": queued,
        "ledger": ledger.read_text(encoding="utf-8", errors="replace") if ledger.exists() else "",
    }


def turn(campaign, name, number):
    """Return one turn with its whole input and reply, and what hammer gave the tool for it."""
    record = store.read_agent(campaign, name)
    if number not in store.turn_numbers(campaign, name):
        raise store.StoreError(f"agent {name} has no turn {number}")
    return _turn(campaign, record, number, whole=True)


def queued(campaign, name, number):
    """Return the whole text of one queued input."""
    store.read_agent(campaign, name)
    if number not in store.inbox(campaign, name):
        raise store.StoreError(f"input {store.ordinal(number)} is no longer queued for {name}; it was taken into a turn")
    try:
        text = (store.agent_directory(campaign, name) / "inbox" / f"{store.ordinal(number)}.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        raise store.StoreError(f"input {store.ordinal(number)} is no longer queued for {name}; it was taken into a turn") from None
    return {"number": number, "text": text}


def output(campaign, name, number, offset):
    """Return the readable events of a turn's output from a byte offset on, where to ask next and whether more is waiting.

    This is asked for again and again while a turn runs, so it reads the
    turn's small records and the new part of its output, and nothing else.
    """
    record = store.read_agent(campaign, name)
    directory = store.turn_directory(campaign, name, number)
    if not directory.is_dir():
        raise store.StoreError(f"agent {name} has no turn {number}")
    try:
        asked = store.read_state(directory / "command.json", engine.COMMAND_FORMAT).get("requested")
    except store.StoreError:
        asked = None
    provider = asked.get("provider") if isinstance(asked, dict) else None
    _result, outcome, reason = _ending(campaign, record, number)
    events, after, more = records.read(provider, directory / "output.jsonl", offset, final=outcome != "running") if provider else ([], offset, False)
    return {"events": events, "offset": after, "more": more, "outcome": outcome, "reason": reason}


def needs(campaign, role, pair_set=None):
    """Return what a role's turns would ask for, so the form that adds an agent asks only for what is missing.

    ``tool`` is the role's own tool, else the default one, and ``model`` the
    model its turns would ask that tool for; each is None where none is
    set. ``own_model`` is the model the role itself names, which goes with
    whichever tool is chosen, and ``models`` the model set for each tool.
    """
    store.check_role(role, pair_set or None)
    found = store.configuration(store.configuration_files(campaign.home, campaign))
    if role in store.PAIR_ROLES:
        name = pair_set or store.DEFAULT_SET
        if name != store.DEFAULT_SET and name not in found.pairs:
            raise store.StoreError(f"no pair set named {name}; pair sets defined: {', '.join(sorted({store.DEFAULT_SET, *found.pairs}))}")
        chosen = found.pairs.get(name, {}).get(store.PAIR_ROLES[role], {})
    else:
        chosen = found.roles.get(role, {})
    tool = chosen.get("provider") or found.default_provider or None
    own = chosen.get("model") or None
    return {"tool": tool, "model": own or (found.models.get(tool) if tool else None) or None, "own_model": own, "models": dict(found.models)}


def add(campaign, name, role, pair_set=None, tool=None, model=None):
    """Add an agent with a role, as ``hammer agent add`` does; return what to tell the operator.

    ``tool`` is the tool the form showed for the role, whether the role had
    it or the operator chose it there, and ``model`` the model the operator
    chose there. What the role lacked is saved for every campaign first, as
    ``hammer config set`` saves it. Nothing that is already set is ever
    replaced, and nothing is saved unless the agent can then be added.
    """
    if not role:
        raise store.StoreError(f"choose a role for the agent: one of {', '.join(store.AGENT_ROLES)}")
    saved = ""
    if tool or model:
        stale = "nothing was saved. Look at the form again and add the agent"
        store.check_agent_name(name)
        if store.has_agent(campaign, name):
            raise store.StoreError(f"an agent named {name} already exists in campaign {campaign.name}")
        now = needs(campaign, role, pair_set or None)
        if tool and now["tool"] and tool != now["tool"]:
            raise store.StoreError(f"this role's tool is now {now['tool']}, and the form showed {tool}; {stale}")
        using = now["tool"] or tool
        if not using:
            raise store.StoreError("choose the AI tool this agent's turns run on; nothing was saved")
        # The model that goes with the tool in use, which may be set for a tool that was not the default.
        held = now["own_model"] or now["models"].get(using)
        if not held and not model:
            raise store.StoreError(f"choose the model to ask {using} for; nothing was saved")
        if model and held and model != held:
            raise store.StoreError(f"the model for {using} is already set, to {held}, and the form asked for {model}; {stale}")
        changes = {} if now["tool"] or not tool else {"defaults.provider": tool}
        if not held:
            changes[f"models.{using}"] = model
        # What is saved leaves the role with a tool and a model, and every other reason to refuse the agent was looked for above.
        if changes:
            path = store.configuration_files(campaign.home)[0]
            for key, value in changes.items():
                store.check_setting(key, value)
            if not path.exists():
                try:
                    store.create_configuration(campaign.home)
                except store.StoreError:
                    pass  # Someone else made the file this moment; what it holds is checked next.
            # None of these was set when the form was answered; one that is set by now was set by someone else.
            store.set_values(path, changes, {key: None for key in changes})
            saved = f"Saved for every campaign: {', '.join(f'{key} {value}' for key, value in changes.items())}. You can change them under Roles and models. "
    try:
        agent = store.add_agent(campaign, name, None, role, pair_set or None)
    except store.StoreError as exc:
        # A role with no tool or model is put right from this same page.
        raise store.StoreError(f"{exc}. Choose them in this form, or under Roles and models at the top of this page" if exc.hint else str(exc)) from None
    profile = store.assignment(campaign, agent)
    return f"{saved}Added agent {name} as {store.assigned(agent)}: {profile.provider}, model {profile.model}. Type what it should do and press Send."


def withdraw(campaign, name, number=None):
    """Take a queued input back, as ``hammer agent withdraw`` does; return what to tell the operator and the text."""
    number, text = requests.withdraw_input(campaign, name, number)
    return {"message": f"Took back input {store.ordinal(number)} from {name}; no turn will be given it.", "text": text}


def act(campaign, action, name, text="", turn=None):
    """Do what a button asks by calling what the matching command calls; return what to tell the operator.

    ``turn`` is the turn the operator was looking at when they pressed the
    button. A stop, a retry or a release is refused when the agent has moved
    on to another turn since. Adding an agent and taking input back carry
    more than this and have functions of their own.
    """
    if action == "send":
        return f"Queued input {store.ordinal(store.queue(campaign, name, text))} for {name}. It is delivered when the agent's next turn starts."
    if action == "note":
        store.note(campaign, name, text)
        return f"Recorded in the ledger of {name}."
    if action in ("retry", "retry-fresh"):
        requests.retry(campaign, name, new_session=action == "retry-fresh", turn=turn)
        return f"{name} will receive its unfinished input again in a new turn{' of a fresh session' if action == 'retry-fresh' else ''}."
    if action == "release":
        requests.release(campaign, name, turn=turn)
        return f"{name} is no longer blocked; its unfinished input was not queued again."
    if action == "renew":
        store.renew(campaign, name)
        return f"{name} will start its next turn in a fresh session built from its records."
    if action == "stop":
        return f"Asked the engine to stop turn {store.request_stop(campaign, name, turn)} of {name}."
    raise store.StoreError(f"unknown action {action!r}; the actions are: {', '.join(ACTIONS)}")


def decide(campaign, action, number=None, text="", tool="", model=""):
    """Decide what an agent asked for, as the hammer request command of the same name does; return what to tell the operator."""
    if action == "carry-on":
        return requests.carry_on(campaign)
    if action == "accept-limit":
        if number is None:
            raise store.StoreError("name the limit to accept, by its number")
        return requests.accept_limit(campaign, number)
    if action == "notice-seen":
        if number is None:
            raise store.StoreError("name the notice to mark seen, by its number")
        return requests.mark_notice_seen(campaign, number)
    if number is None:
        raise store.StoreError(f"name the request to {action}, by its number")
    if action == "withdraw-task":
        return requests.withdraw_task(campaign, number)
    if action == "approve":
        if tool and tool not in [item.key for item in providers.PROVIDERS]:
            raise store.StoreError(f"the tool {tool!r} is not one hammer knows; the tools are: {', '.join(item.key for item in providers.PROVIDERS)}")
        return requests.approve(campaign, number, tool or None, model.strip() or None)
    if action == "decline":
        return requests.decline(campaign, number, text)
    if action == "answer":
        return requests.answer(campaign, number, text)
    if action == "apply":
        return requests.apply(campaign, number)
    if action == "keep":
        return requests.keep(campaign, number)
    raise store.StoreError(f"unknown action {action!r}; the actions are: {', '.join(ACTIONS)}")


def settings(campaign):
    """Return the configuration as the Roles and models panel shows it.

    Each setting is given as each of the two files writes it, with what is in
    use once both are read, so the page can show what a blank field falls
    back on. A role that cannot be used carries the reason.
    """
    files = dict(zip(SCOPES, store.configuration_files(campaign.home, campaign)))
    written = {scope: store.configuration([path]) for scope, path in files.items()}
    paths = list(files.values())
    merged = store.configuration(paths)
    agents = store.agents(campaign)
    roles = []
    for role, set_name in store.role_slots(merged):
        if role in store.PAIR_ROLES:
            chosen = {scope: found.pairs.get(set_name, {}).get(store.PAIR_ROLES[role], {}) for scope, found in written.items()}
        else:
            chosen = {scope: found.roles.get(role, {}) for scope, found in written.items()}
        try:
            found = store.settle_role(paths, role, set_name)
            in_use, problem = {"provider": found.provider, "model": found.model, "effort": found.effort}, None
        except store.StoreError as exc:
            in_use, problem = None, str(exc)
        roles.append(
            {
                "role": role,
                "set": set_name,
                "title": ROLE_TITLES[role],
                "table": store.role_table(role, set_name),
                **chosen,
                "in_use": in_use,
                "problem": problem,
                "agents": [agent["name"] for agent in agents if agent.get("role") == role and (agent.get("set") or None) == set_name],
            }
        )
    return {
        "files": {scope: str(path) for scope, path in files.items()},
        "campaign": campaign.name,
        "keys": list(store.PROFILE_KEYS),
        # A tool no successful turn has been seen on says so wherever it is offered.
        "tools": [{"key": item.key, "name": item.name, "unverified": item.unverified or None} for item in providers.PROVIDERS],
        "default_tool": {**{scope: found.default_provider for scope, found in written.items()}, "in_use": merged.default_provider},
        "models": [
            {"tool": item.key, **{scope: found.models.get(item.key) for scope, found in written.items()}, "in_use": merged.models.get(item.key)}
            for item in providers.PROVIDERS
        ],
        "roles": roles,
        "profile_agents": [agent["name"] for agent in agents if not agent.get("role")],
    }


_STANDING = providers.Once()


def standing(item):
    """Return why the tool cannot run turns here, or None when it can. The tool is asked once while this program runs."""

    def ask():
        result = providers.probe(item)
        if not result.path:
            return "not found on this machine"
        if not launch.implemented(item.key):
            return "hammer cannot run turns on it yet"
        if not result.ready:
            return "found, but it cannot run turns; hammer doctor says why"
        return None

    return _STANDING.get(item.key, ask)


def tool(key):
    """Return what the page shows of one tool: the models it offers and whether it can run turns here."""
    answer = models(key)
    problem = standing(providers.provider(key))
    return {**answer, "ready": problem is None, "standing": problem}


def models(tool):
    """Return the model names to offer for one tool, and where they come from, as a model field's list shows them."""
    try:
        item = providers.provider(tool)
    except ValueError as exc:
        raise store.StoreError(str(exc)) from None
    found = providers.offered(item)
    return {
        "tool": item.key,
        "name": item.name,
        "models": list(found.names),
        "default": found.default,
        # True when the installed tool printed the names itself; otherwise they are hammer's own suggestions.
        "listed": found.listed,
        "source": f"{found.source[0].upper()}{found.source[1:]}.",
    }


def configure(campaign, scope, changes, seen=None):
    """Write the panel's changes to one configuration file; a setting given as an empty string is removed.

    ``seen`` gives, for each changed setting, the value the panel showed
    before the change, empty for one that was not set. A setting that has
    another value by now was changed by someone else and nothing is saved.
    """
    if scope not in SCOPES:
        raise store.StoreError(f"unknown place {scope!r}; a change is saved for {' or '.join(SCOPES)}")
    if not changes:
        raise store.StoreError("there is nothing to save")
    path = dict(zip(SCOPES, store.configuration_files(campaign.home, campaign)))[scope]
    store.set_values(path, {key: (value or None) for key, value in changes.items()}, None if seen is None else {key: (value or None) for key, value in seen.items()})
    count = len(changes)
    return f"Saved {count} setting{'' if count == 1 else 's'} in {path}. Each agent uses them from its next turn."


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    # On Windows the usual "reuse address" setting would let another program
    # listen on the same port and answer in this server's place.
    allow_reuse_address = sys.platform != "win32"

    def server_bind(self):
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class Viewer:
    """Serves one campaign's page until closed.

    Started with no campaign and a hammer home, the page first asks which
    campaign to open or where to start a new one. ``chosen`` is set once
    that is decided; from then on the viewer is bound to that campaign.
    """

    def __init__(self, campaign, port=0, home=None, here=None):
        self.campaign = campaign
        self.home = Path(home) if home else (campaign.home if campaign else None)
        self.here = str(here) if here else None
        self.choosing = campaign is None
        self.chosen = threading.Event()
        self._choice = threading.Lock()
        if campaign is not None:
            self.chosen.set()
        self.token = secrets.token_urlsafe(24)
        try:
            self._server = _Server((ADDRESS, port), self._handler())
        except OSError as exc:
            raise store.StoreError(f"hammer could not listen on {ADDRESS}{f' port {port}' if port else ''}: {exc}") from exc
        self.port = self._server.server_address[1]
        self._thread = None

    @property
    def url(self):
        # The token rides in the fragment, which a browser never sends to a
        # server or puts in a referrer. The page reads it from there.
        return f"http://{ADDRESS}:{self.port}/#{self.token}"

    def serve(self):
        """Serve until ``close`` is called from another thread, or the process is interrupted."""
        self._server.serve_forever(poll_interval=0.2)

    def start(self):
        """Serve from a thread of its own and return at once."""
        self._thread = threading.Thread(target=self.serve, daemon=True)
        self._thread.start()
        return self

    def close(self):
        if self._thread is not None:
            self._server.shutdown()
            self._thread.join()
            self._thread = None
        self._server.server_close()

    def choose(self, name, workspace=None, allow_all_tools=None, agent_tools=None):
        """Bind this viewer to a campaign: an existing one, or a new one for ``workspace``. Done once."""
        with self._choice:
            if self.campaign is not None:
                raise store.StoreError(f"this page already shows campaign {self.campaign.name}; run hammer again to open another")
            if workspace:
                allowed = store.DEFAULT_ALLOW_ALL_TOOLS if allow_all_tools is None else allow_all_tools
                campaign = store.create_campaign(self.home, name, whole_path(workspace), allow_all_tools=allowed, agent_tools=agent_tools or "on")
                message = f"Created campaign {name}. Its agents work in {campaign.workspace}."
            else:
                campaign = store.open_campaign(self.home, name)
                settings = {"allow_all_tools": allow_all_tools, "agent_tools": agent_tools}
                if any(value is not None for value in settings.values()):
                    campaign = store.change_campaign(campaign, **{key: value for key, value in settings.items() if value is not None})
                message = f"Opened campaign {name}."
            self.campaign = campaign
            self.chosen.set()
        return message

    def open_browser(self):
        """Open the page in the operator's default browser; return whether a browser took it."""
        try:
            return bool(webbrowser.open(self.url))
        except webbrowser.Error:
            return False

    def _handler(self):
        viewer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            server_version = "hammer"
            sys_version = ""

            def log_message(self, *_arguments):
                pass  # The engine's own lines are what the terminal is for.

            def do_GET(self):
                self._answer(viewer._get)

            def do_POST(self):
                self._answer(viewer._post)

            def _drain(self):
                """Read what is left of a request's body. A sender cut off while still sending never sees the answer."""
                try:
                    left = int(self.headers.get("Content-Length") or 0) - self.taken
                except ValueError:
                    left = 0
                if left > DRAIN_LIMIT_BYTES:
                    self.close_connection = True
                    return
                while left > 0:
                    read = self.rfile.read(min(left, 65536))
                    if not read:
                        break
                    left -= len(read)

            def _answer(self, respond):
                self.taken = 0
                try:
                    status, content_type, body, headers = respond(self)
                except Refused as exc:
                    status, content_type, body, headers = exc.status, "application/json", json.dumps({"error": str(exc)}).encode("utf-8"), {}
                except store.StoreError as exc:
                    status, content_type, body, headers = 400, "application/json", json.dumps({"error": str(exc)}).encode("utf-8"), {}
                except Exception as exc:  # One bad request must not end the page for the operator.
                    message = f"hammer could not answer: {type(exc).__name__}: {exc}"
                    status, content_type, body, headers = 500, "application/json", json.dumps({"error": message}).encode("utf-8"), {}
                self._drain()
                self.send_response(status)
                self.send_header("Content-Type", content_type if content_type.startswith("image/") else f"{content_type}; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "no-referrer")
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)

        return Handler

    def _origins(self):
        return {f"http://{host}:{self.port}" for host in (ADDRESS, "localhost")}

    def _check_host(self, request):
        # A page elsewhere can be given a name that resolves to this machine;
        # it would still have to name this server to be answered.
        if f"http://{request.headers.get('Host', '')}" not in self._origins():
            raise Refused(403, "this request does not name this hammer view as its host")

    def _check_token(self, request):
        if not hmac.compare_digest(request.headers.get(TOKEN_HEADER, "").encode("utf-8"), self.token.encode("utf-8")):
            raise Refused(403, "this request does not carry the token of this hammer view; open the address hammer printed")

    def _get(self, request):
        self._check_host(request)
        parsed = urllib.parse.urlsplit(request.path)
        if parsed.path == "/":
            nonce = secrets.token_urlsafe(16)
            policy = f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; connect-src 'self'; img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
            return 200, "text/html", page().replace("__NONCE__", nonce).encode("utf-8"), {"Content-Security-Policy": policy}
        if parsed.path == "/tutorial":
            # Reading matter that says nothing of any campaign: it runs no script and asks the server for nothing.
            nonce = secrets.token_urlsafe(16)
            policy = f"default-src 'none'; style-src 'nonce-{nonce}'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
            return 200, "text/html", tutorial().replace("__NONCE__", nonce).encode("utf-8"), {"Content-Security-Policy": policy}
        if parsed.path == "/hal.png":
            # An img element cannot send the token. This is always the same bundled file and says nothing of any campaign.
            return 200, "image/png", picture(), {}
        if not parsed.path.startswith("/api/"):
            raise Refused(404, "there is nothing at this address")
        self._check_token(request)
        query = {key: values[-1] for key, values in urllib.parse.parse_qs(parsed.query).items()}

        def number(key):
            try:
                value = int(query.get(key, ""))
            except ValueError:
                value = -1
            if value < 0:
                raise Refused(400, f"{key} must be a whole number")
            return value

        if parsed.path == "/api/state":
            answer = state(self.campaign) if self.campaign else {"campaign": None, "projects": projects(self.home, self.here), "here": self.here, "version": VERSION_LINE, "data": str(self.home), "time": store.now()}
        elif parsed.path == "/api/places" and self.choosing and self.campaign is None:
            answer = places(self.home, query.get("path") or self.here)
        elif parsed.path == "/api/models":
            answer = tool(query.get("tool", ""))
        elif self.campaign is None:
            raise Refused(409, "no campaign is chosen yet; choose one on this page first")
        elif parsed.path == "/api/agent":
            answer = agent(self.campaign, query.get("name", ""))
        elif parsed.path == "/api/turn":
            answer = turn(self.campaign, query.get("name", ""), number("turn"))
        elif parsed.path == "/api/output":
            answer = output(self.campaign, query.get("name", ""), number("turn"), number("offset"))
        elif parsed.path == "/api/queued":
            answer = queued(self.campaign, query.get("name", ""), number("number"))
        elif parsed.path == "/api/settings":
            answer = settings(self.campaign)
        elif parsed.path == "/api/needs":
            answer = needs(self.campaign, query.get("role", ""), query.get("set", ""))
        else:
            raise Refused(404, "there is nothing at this address")
        return 200, "application/json", json.dumps(answer).encode("utf-8"), {}

    def _post(self, request):
        self._check_host(request)
        if request.headers.get("Origin") not in self._origins():
            raise Refused(403, "a change must come from this hammer view's own page")
        self._check_token(request)
        path = urllib.parse.urlsplit(request.path).path
        if path not in ("/api/action", "/api/settings", "/api/campaign") or (path == "/api/campaign" and not self.choosing):
            raise Refused(404, "there is nothing at this address")
        if request.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
            raise Refused(415, "a change must be sent as JSON")
        try:
            length = int(request.headers.get("Content-Length", ""))
        except ValueError:
            raise Refused(411, "a change must say how long it is") from None
        if not 0 <= length <= BODY_LIMIT_BYTES:
            raise Refused(413, f"a change may be at most {BODY_LIMIT_BYTES} bytes; put longer input in a file and use hammer agent send --file")
        try:
            body = request.rfile.read(length)
            request.taken = len(body)
            asked = json.loads(body.decode("utf-8"))
        except ValueError:
            raise Refused(400, "the change is not readable JSON") from None
        if not isinstance(asked, dict):
            raise Refused(400, "a change is a JSON object")
        if "allow_all_tools" in asked and type(asked["allow_all_tools"]) is not bool:
            raise Refused(400, "allow_all_tools must be true or false")
        if "agent_tools" in asked and asked["agent_tools"] not in ("on", "off"):
            raise Refused(400, "agent_tools must be on or off")
        if path == "/api/campaign":
            if not isinstance(asked.get("name"), str) or not isinstance(asked.get("workspace", ""), str):
                raise Refused(400, "choosing a campaign names it, and a new one also names its directory")
            message = self.choose(asked["name"], asked.get("workspace") or None, asked.get("allow_all_tools"), asked.get("agent_tools"))
            return 200, "application/json", json.dumps({"message": message}).encode("utf-8"), {}
        if self.campaign is None:
            raise Refused(409, "no campaign is chosen yet; choose one on this page first")
        if path == "/api/settings":
            changes, seen = asked.get("changes"), asked.get("seen")
            texts = lambda values: isinstance(values, dict) and all(isinstance(value, str) for value in values.values())  # noqa: E731
            if not isinstance(asked.get("scope"), str) or not texts(changes) or not (seen is None or texts(seen)):
                raise Refused(400, "a change to the settings names where to save it and gives each setting as text")
            message = configure(self.campaign, asked["scope"], changes, seen)
        else:
            turn_seen, queued_input, request_number = asked.get("turn"), asked.get("input"), asked.get("request")
            counts = all(value is None or (type(value) is int and value > 0) for value in (turn_seen, queued_input, request_number))
            if not all(isinstance(asked.get(key, ""), str) for key in ("action", "agent", "text", "role", "set", "tool", "model")) or not counts:
                raise Refused(400, "a change names an action and an agent, and may carry text, a role, a pair set, a tool, a model, the number of a request and the number of the turn or queued input it is about")
            action, name = asked.get("action", ""), asked.get("agent", "")
            if action == "allow-tools":
                allowed = asked.get("allow_all_tools")
                if allowed is None:
                    raise Refused(400, "choose full or restricted access")
                store.change_campaign(self.campaign, allow_all_tools=allowed)
                message = "Full access" if allowed else "Restricted access"
                message += " from each agent's next turn."
            elif action == "agent-tools":
                if "agent_tools" not in asked:
                    raise Refused(400, "choose on or off for agent tools")
                store.change_campaign(self.campaign, agent_tools=asked["agent_tools"])
                message = f"Agent tools {asked['agent_tools']} from each agent's next turn."
            elif action == "copy-enable":
                if type(asked.get("acknowledge_git", False)) is not bool:
                    raise Refused(400, "acknowledge_git must be true or false")
                made = copies.enable(self.campaign, asked.get("set") or None, asked.get("acknowledge_git", False))
                message = "; ".join(f"pair set {item['set']} works in {item['directory']} on branch {item['branch']}" for item in made)
            elif action in ("copy-disable", "copy-remove"):
                if action == "copy-remove":
                    if not asked.get("set"):
                        raise Refused(400, "name the pair set")
                    item = copies.remove(self.campaign, asked["set"])
                    message = f"Removed the pair worktree at {item['directory']}. The branch {item['branch']} is kept."
                else:
                    message = " ".join(
                        f"Pair set {item['set']} works in the original project again. Its copy at {item['directory']} and the work in it are kept."
                        for item in copies.disable(self.campaign, asked.get("set") or None)
                    )
            elif action == "copy-join":
                item = copies.join(self.campaign)
                message = f"Test the joined result in this integration copy: {item['directory']}. When the check passes, merge branch {item['branch']} into your project yourself."
            elif action == "add":
                message = add(self.campaign, name, asked.get("role", ""), asked.get("set", ""), asked.get("tool", ""), asked.get("model", ""))
            elif action == "withdraw":
                return 200, "application/json", json.dumps(withdraw(self.campaign, name, queued_input)).encode("utf-8"), {}
            elif action in REQUEST_ACTIONS:
                message = decide(self.campaign, action, request_number, asked.get("text", ""), asked.get("tool", ""), asked.get("model", ""))
            else:
                message = act(self.campaign, action, name, asked.get("text", ""), turn_seen)
        return 200, "application/json", json.dumps({"message": message}).encode("utf-8"), {}
