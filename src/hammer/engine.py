"""Run a campaign's agents through their turns and record every one.

The engine is the only thing that waits. An agent with queued input and no
turn running gets a turn: its input becomes a brief file, the tool runs with
a one-line prompt naming that file, and what the tool printed decides the
outcome. Each turn ends with exactly one outcome, and anything other than a
clean completion leaves the agent blocked with the reason until the operator
acts. The engine never retries by itself and never changes a model, effort or
permission to make a turn succeed.
"""

import concurrent.futures
import contextlib
import json
import os
import queue
import socket
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from . import copies, launch, process, providers, requests, skills, store

LOCK_FORMAT = "hammer engine lock"
COMMAND_FORMAT = "hammer turn command"
RESULT_FORMAT = "hammer turn result"
LOAD_FILE = "load.json"
LOAD_SAMPLE_CHARACTERS = 1024
LOAD_FIGURES = ("processes", "cpu_seconds", "cpu_percent", "memory_bytes")
# How old a live sample may be and still be shown, several sampling intervals.
LOAD_FRESH_SECONDS = 10
OUTCOMES = ("completed", "failed", "timed-out", "interrupted", "refused")
ERROR_EXCERPT_CHARACTERS = 400
# How many of the latest turns a fresh session is given in full, and how much
# of each earlier turn's input and reply it is shown beside the file to read.
RECENT_TURNS = 5
EXCERPT_CHARACTERS = 300
# How much of a reply the engine prints when its turn ends.
REPLY_LINES = 20
REPLY_CHARACTERS = 2000


class EngineError(RuntimeError):
    """The engine cannot run this campaign now."""


class Lock:
    """One engine per campaign.

    ``engine.guard`` carries an operating-system lock for as long as the
    engine lives, so two engines can never both hold a campaign and a dead
    engine holds nothing. ``engine.lock`` says who the holder is.
    """

    def __init__(self, campaign, pid=None, host=None):
        self.path = campaign.directory / "engine.lock"
        self.guard = campaign.directory / "engine.guard"
        self.pid = os.getpid() if pid is None else pid
        self.host = socket.gethostname() if host is None else host
        self.instance = None
        self._handle = None

    def __enter__(self):
        handle = store.take_guard(self.guard)
        for _ in range(10):
            if handle is not None:
                break
            # holder() tries the guard for an instant to learn whether an engine lives; that is not an engine.
            time.sleep(0.05)
            handle = store.take_guard(self.guard)
        if handle is None:
            try:
                holder = store.read_state(self.path, LOCK_FORMAT)
                who = f": process {holder.get('pid')} on host {holder.get('host')} since {holder.get('started')}"
            except store.StoreError:
                who = ""
            raise EngineError(f"an engine is already running this campaign{who}")
        try:
            self._check_record()
            self.instance = uuid.uuid4().hex
            store.write_state(self.path, LOCK_FORMAT, {"pid": self.pid, "host": self.host, "started": store.now(), "instance": self.instance})
        except BaseException:
            store.drop_guard(handle)
            raise
        self._handle = handle
        return self

    def _check_record(self):
        """Refuse a record this engine cannot know to be stale; one from this host is, because the guard was free."""
        if not self.path.exists():
            return
        try:
            holder = store.read_state(self.path, LOCK_FORMAT)
            pid, host, started = int(holder["pid"]), str(holder["host"]), holder.get("started")
        except (store.StoreError, KeyError, TypeError, ValueError):
            raise EngineError(f"{self.path} exists and cannot be read; remove it if no engine is running this campaign") from None
        if host != self.host:
            # A lock taken on one machine is not always seen from another.
            raise EngineError(f"this campaign is held by process {pid} on host {host} since {started}; {self.path} was left in place")

    def __exit__(self, *_exception):
        if self._handle is not None:
            try:
                # A reader can keep the record open on Windows. Once the guard
                # is free, a record from this host is known to be stale.
                store.try_remove(self.path)
            finally:
                store.drop_guard(self._handle)
                self._handle = None


@dataclass(frozen=True)
class _Running:
    """What the engine asked of a turn that is running."""

    number: int
    provider: str
    model: str | None
    session: str | None
    resume: bool
    started: str | None
    agent_tools: bool = False
    # Set to end this turn's tool: by the operator for one turn, or by the
    # engine for every turn when it stops.
    stop: threading.Event = field(default_factory=threading.Event)


class _TurnLoad:
    """Keep the peak in memory and publish small, disposable live samples."""

    def __init__(self, directory, instance):
        self.path = directory / LOAD_FILE
        self.temporary = directory / f"{LOAD_FILE}.tmp"
        self.instance = instance
        self.peak = process.Peak()
        self.previous = None
        self.peak_rate = None

    def observe(self, figures, *, final):
        self.peak.add(figures)
        if final:
            return
        sampled = time.monotonic()
        cpu = figures["cpu_seconds"]
        rate = None
        if self.previous is not None and cpu is not None:
            earlier, used = self.previous
            if earlier < sampled and used <= cpu:
                rate = 100 * (cpu - used) / (sampled - earlier)
                self.peak_rate = rate if self.peak_rate is None else max(self.peak_rate, rate)
        self.previous = (sampled, cpu) if cpu is not None else None
        if not process.WINDOWS:
            return
        live = {key: figures[key] for key in ("processes", "cpu_seconds", "memory_bytes")}
        live.update(instance=self.instance, sampled=sampled, cpu_percent=rate)
        # A reader may keep the old file open on Windows. Skip the sample on
        # failure, with no retries and no writes to campaign or agent state.
        self.temporary.write_text(json.dumps(live), encoding="utf-8")
        os.replace(self.temporary, self.path)

    def record(self):
        peak = self.peak.record()
        if peak is not None:
            peak["cpu_percent"] = self.peak_rate
        return peak

    def close(self):
        for path in (self.path, self.temporary):
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)


def _say(line):
    """Print one line at once, so it can be read while the engine runs even when its output goes to a file."""
    print(line, flush=True)


def reply_lines(campaign, name, number, reply):
    """Return a turn's reply as the engine prints it: its first lines, and where the rest is."""
    lines = reply.strip().splitlines()
    shown = lines[:REPLY_LINES]
    text = "\n".join(shown)
    cut = len(lines) > len(shown) or len(text) > REPLY_CHARACTERS
    text = text[:REPLY_CHARACTERS].rstrip()
    printed = [f"{name} replied in turn {number}:", *(f"  | {line}" for line in text.splitlines())]
    if cut:
        printed.append(f"  | ... the whole reply: hammer agent show {campaign.name} {name} --turn {number}")
    return "\n".join(printed)


def _default_probe(key):
    return providers.probe(providers.provider(key))


def _default_models(key):
    item = providers.provider(key)
    return providers.offered(item) if providers.locate(item) else None


def _excerpt(text):
    text = " ".join((text or "").split())
    return text if len(text) <= EXCERPT_CHARACTERS else text[:EXCERPT_CHARACTERS] + " ..."


def _turn_record(campaign, name, number):
    """Return (input text, outcome, reply) of a recorded turn."""
    text = "\n".join(path.read_text(encoding="utf-8").rstrip() for path in store.turn_inputs(campaign, name, number))
    try:
        result = read_result(campaign, name, number)
    except store.StoreError:
        return text, "unrecorded", None
    return text, result.get("outcome"), result.get("reply")


def renewal_context(campaign, name, before):
    """Return what a fresh session needs to continue an agent's work, taken from its records.

    Nothing here is summarized by a model: the original instructions, the
    ledger and the latest turns are given whole, and every earlier turn is
    given by its opening words and the files that hold all of it.
    """
    numbers = [number for number in store.turn_numbers(campaign, name) if number < before]
    if not numbers:
        return ""
    turns = store.agent_directory(campaign, name) / "turns"
    records = {number: _turn_record(campaign, name, number) for number in numbers}
    lines = [
        "## You are continuing earlier work in a fresh session",
        "",
        "Your earlier session was closed to keep your context small. Nothing was lost. This section holds what you need to carry on, "
        f"and every turn you have taken is on record under {turns}: in each turn's directory, the files in `input` are what you were given, "
        "`result.json` holds your reply and `output.jsonl` holds everything you did. Read those files when you need detail that is not here.",
        "",
        "### Your original instructions",
        "",
        records[numbers[0]][0] or "(none recorded)",
    ]
    ledger = store.ledger(campaign, name)
    if ledger.exists():
        lines += ["", "### Decisions and reasons recorded so far", "", ledger.read_text(encoding="utf-8").rstrip()]
    lines += ["", "### Every earlier turn", ""]
    for number in numbers:
        text, outcome, reply = records[number]
        lines.append(f"- Turn {number} ({outcome}), in {turns / store.ordinal(number)}. Input: {_excerpt(text)} Reply: {_excerpt(reply) or '(none)'}")
    lines += ["", f"### The latest {min(RECENT_TURNS, len(numbers))} turns in full"]
    for number in numbers[-RECENT_TURNS:]:
        text, outcome, reply = records[number]
        lines += ["", f"#### Turn {number} ({outcome})", "", "You were given:", "", text or "(nothing)", "", "You replied:", "", reply or "(no reply was recorded)"]
    return "\n".join(lines)


SHELL_WARNING = (
    "Run no shell command in this turn. Nobody can approve one here. A command that needs approval ends the turn "
    "before you can send a reply or make a request."
)


def _brief(campaign, name, number, items, context="", guide="", standing="", warning="", scratch=None, copy=None):
    """Return a turn's brief: who the agent is, how it asks hammer for things, what it should know, and its input.

    ``guide`` is how the agent asks hammer for something: whole at the
    start of a session, and a reminder of where it is after that.
    ``standing`` is what it should know of the campaign at this turn.
    """
    lines = [
        f"# Turn {number} for agent {name} in campaign {campaign.name}",
        "",
        f"You are the agent named {name}. hammer runs you one turn at a time. Do what the input below asks, then end your turn; your final reply is recorded as this turn's result.",
        "",
        f'Work in {copy["directory"] if copy else campaign.workspace}, which is what "this directory" and "the project" mean in the input. '
        "The folder containing this brief holds hammer's records, so change nothing there"
        + (", except in the scratch folder below." if scratch else "."),
    ]
    if copy:
        lines += [
            "",
            f"Your pair shares this copy on branch {copy['branch']}. Keep project work here and commit the intended changes on this branch for the operator to join.",
            "The original workspace and other pairs' copies are outside your project.",
        ]
    if scratch:
        lines += [
            "",
            f"Scratch folder for this turn: {scratch}",
            "Keep temporary files here. hammer retains this folder with the turn.",
            "Never delete or overwrite anything outside the project that you did not create. Disclose changes outside the project "
            "and your turn's scratch folder in a report, question or standalone outside-change request.",
        ]
    if warning:
        lines += [
            "",
            warning + " Use your file tools to read, search and edit as the task allows. "
            "If you cannot finish without a command, say which command you need in your reply or report.",
        ]
    for part in (guide, context, standing):
        if part:
            lines += ["", part]
    if guide or context or standing:
        lines += ["", "## What to do in this turn"]
    for ordinal, text in items:
        lines += ["", f"## Input {store.ordinal(ordinal)}", "", text.rstrip()]
    return "\n".join(lines) + "\n"


def due_for_renewal(campaign, agent, provider=None, directory=None):
    """Return why an agent's next turn should start a fresh session, or None.

    ``provider`` is the tool the turn will ask: a session made by one tool
    cannot be continued by another. ``directory`` is where the turn will run:
    a tool may tie a session to the directory it began in.
    """
    if not agent.get("session"):
        return None
    if agent.get("renew"):
        return "a fresh session was asked for"
    if provider:
        made_by = session_provider(campaign, agent)
        if made_by is None:
            return "the tool that made the agent's session is not on record"
        if made_by != provider:
            return f"the agent's tool was changed from {made_by} to {provider}"
    if directory:
        began_in = session_directory(campaign, agent)
        if os.path.normcase(os.path.abspath(began_in)) != os.path.normcase(os.path.abspath(directory)):
            return f"the agent's directory was changed from {began_in} to {directory}"
    if agent.get("session_turns", 0) >= campaign.renew_after_turns:
        return f"the session has run {agent['session_turns']} turns"
    if agent.get("session_compactions", 0) >= campaign.renew_after_compactions:
        return f"the session's context was compacted {agent['session_compactions']} times"
    return None


def session_directory(campaign, agent):
    """Return the directory the turn that began an agent's session ran in; the workspace for a session made before copies."""
    sessions = agent.get("sessions") or []
    first = sessions[-1].get("first_turn") if sessions and isinstance(sessions[-1], dict) else None
    if type(first) is int:
        try:
            cwd = store.read_state(store.turn_directory(campaign, agent["name"], first) / "command.json", COMMAND_FORMAT).get("cwd")
        except store.StoreError:
            cwd = None
        if isinstance(cwd, str) and cwd:
            return cwd
    return campaign.workspace


def session_provider(campaign, agent):
    """Return the tool that made an agent's session: from its record, or else from the turn that began the session.

    An agent made before the tool was recorded has it only in its turns'
    command records.
    """
    if agent.get("session_provider"):
        return agent["session_provider"]
    sessions = agent.get("sessions") or []
    first = sessions[-1].get("first_turn") if sessions and isinstance(sessions[-1], dict) else None
    numbers = [first] if type(first) is int else reversed(store.turn_numbers(campaign, agent["name"]))
    for number in numbers:
        try:
            asked = store.read_state(store.turn_directory(campaign, agent["name"], number) / "command.json", COMMAND_FORMAT).get("requested")
        except store.StoreError:
            continue
        if isinstance(asked, dict) and isinstance(asked.get("provider"), str):
            return asked["provider"]
    return None


def _signature(path):
    """Return what tells one installed executable file from a replaced one."""
    try:
        found = os.stat(path)
    except (OSError, TypeError):
        return None
    return found.st_mtime_ns, found.st_size


def _error_excerpt(path):
    """Return the end of what a tool printed to standard error, on one line."""
    try:
        text = " ".join(path.read_text(encoding="utf-8", errors="replace").split())
    except OSError:
        return ""
    return text if len(text) <= ERROR_EXCERPT_CHARACTERS else "... " + text[-ERROR_EXCERPT_CHARACTERS:]


def _adds(excerpt, errors):
    """True when the end of a tool's error output says something its recorded errors do not.

    The excerpt is left out only when one recorded error already holds all
    of it. An error output that merely repeats a recorded error among other
    words is kept, because the other words can be the cause.
    """
    if not excerpt:
        return False
    whole = excerpt.removeprefix("... ")
    return not any(whole in " ".join(str(error).split()) for error in errors)


def _said(exit_code):
    """Say in words what the tool's records reported about the turn.

    Only Copilot prints a status of its own. For the other tools the reader
    gives 0 or 1 for what their records say, so no number is claimed for
    them.
    """
    if exit_code is None:
        return "printed no result"
    if exit_code == 0:
        return "reported that the turn finished"
    return "reported that the turn did not finish" + ("" if exit_code == 1 else f", with status {exit_code}")


class Engine:
    """Runs one campaign. ``probe``, ``models``, ``command`` and ``read`` are replaceable for a stand-in tool."""

    def __init__(self, campaign, probe=_default_probe, command=launch.turn_command, read=launch.read_turn, report=_say, poll_seconds=0.2, only=None, models=_default_models):
        self.campaign = campaign
        # The agents whose turns this engine starts; None is every agent.
        self._only = None if only is None else frozenset(only)
        self._probe = probe
        self._models = models
        self._command = command
        self._read = read
        self._report = report
        self._poll = poll_seconds
        self._probes = {}
        self._running = {}
        self._done = queue.Queue()
        self._stop = threading.Event()
        self._threads = {}
        self._stopped_by_operator = set()
        self._unread = {}
        self._waiting = None
        self._busy = self._said_busy = False

    def run(self, watch=False, until=None):
        """Run turns until no agent has input left; with ``watch``, keep waiting for more.

        With ``until``, also end as soon as no turn is running and
        ``until()`` is true, before another turn is started. Returns the
        names of the agents that are blocked when the engine ends.
        """
        with Lock(self.campaign) as lock:
            self._instance = lock.instance
            self._stop.clear()
            self._offers = None
            self._waiting = None
            with store.requests_lock(self.campaign):
                requests.recover_shared(self.campaign)
            self._recover()
            try:
                while True:
                    self._collect(wait=False)
                    self._heed_stop_requests()
                    if until is not None and not self._running and until():
                        break
                    started = self._schedule()
                    if not self._running and not started and not watch and not self._busy:
                        break
                    self._collect(wait=True)
            except KeyboardInterrupt:
                self._report("Stopping: ending the turns that are running.")
            finally:
                self._stop.set()
                for running in self._running.values():
                    running.stop.set()
                for thread in list(self._threads.values()):
                    thread.join()
                self._collect(wait=False)
                # Whatever is still marked running, such as a turn that was
                # stopped before its tool started, gets its outcome now.
                self._running.clear()
                self._recover()
            self._shared(stopping=True)
            return [agent["name"] for agent in store.agents(self.campaign) if agent["status"] == "blocked"]

    def _recover(self):
        """Give every unfinished turn its outcome, and finish applying a result that was recorded but not applied."""
        for agent in store.agents(self.campaign):
            name = agent["name"]
            numbers = store.turn_numbers(self.campaign, name)
            if not numbers:
                if agent["status"] == "running":
                    self._settle(name, None, None)
                continue
            number = numbers[-1]
            directory = store.turn_directory(self.campaign, name, number)
            if (directory / "result.json").exists():
                # The engine stopped between recording the result and the
                # agent's state. The result decides: _settle does nothing
                # when it was already applied.
                result = read_result(self.campaign, name, number)
                self._settle(name, number, result)
                if self._only is None or name in self._only:
                    # An engine for some agents leaves the replies of the others unread, for an engine that can
                    # ask hammer's own agent about them.
                    self._requests(name, number, result)
            elif (directory / "command.json").exists():
                asked = store.read_state(directory / "command.json", COMMAND_FORMAT).get("requested")
                if not isinstance(asked, dict) or not launch.implemented(asked.get("provider")):
                    raise store.StoreError(f"{directory / 'command.json'} does not say which tool the turn asked for; it was left unchanged")
                started = (agent.get("running") or {}).get("started")
                running = _Running(number, asked.get("provider"), asked.get("model"), asked.get("session"), bool(asked.get("resume")), started)
                self._conclude(name, running, None, "abandoned", None)
            else:
                self._record(name, number, "interrupted", "the engine stopped before this turn's tool was started", started=(agent.get("running") or {}).get("started"))

    def _heed_stop_requests(self):
        """End the turns the operator asked to stop."""
        for name, running in self._running.items():
            if not running.stop.is_set() and store.stop_requested(self.campaign, name, running.number):
                self._stopped_by_operator.add(name)
                running.stop.set()
                self._report(f"{name}: stopping turn {running.number} at the operator's request")

    def _schedule(self):
        """Start a turn for each agent that has input and none running, within the concurrency limit."""
        started, self._busy = 0, False
        for agent in store.agents(self.campaign):
            name = agent["name"]
            if self._busy or len(self._running) >= self.campaign.concurrency:
                break
            if self._only is not None and name not in self._only:
                continue
            if name in self._running or agent["status"] != "idle" or not store.inbox(self.campaign, name):
                continue
            # Recovery reads the latest result. Keep it latest until its
            # requests have been recorded, even if more input has arrived.
            if name in self._unread:
                self._requests(name, *self._unread[name])
                if name in self._unread:
                    continue
            # Only a coordinator can ask for an agent. Ask the tools together, once per run,
            # before taking the agent lock so the operator can still withdraw input.
            if agent.get("role") == "coordinator" and self._offers is None:
                keys = [item.key for item in providers.PROVIDERS]
                with concurrent.futures.ThreadPoolExecutor(len(keys)) as pool:
                    self._offers = dict(zip(keys, pool.map(self._models, keys)))
            started += self._start(name)
        # Earlier input takes priority. Assign only as many shared tasks as can start now.
        while not self._busy and len(self._running) < self.campaign.concurrency:
            name = self._shared()
            if not name:
                break
            started += self._start(name)
        self._said_busy = self._busy
        return started

    def _postpone(self, exc):
        """Leave new turns to the next scan: a lock held for long by another hammer process ends no running turn."""
        self._busy = True
        if not self._said_busy:
            self._report(f"No new turn starts yet. hammer waits for another hammer process: {exc}")
            self._said_busy = True
        return False

    def _shared(self, stopping=False):
        try:
            name, reason = requests.dispatch(self.campaign, limited=self._only is not None, stopping=stopping)
        except store.Busy as exc:
            return self._postpone(exc)
        if reason and reason != self._waiting:
            self._report(reason)
        self._waiting = reason
        return name

    def _instructions(self, agent, resume, provider):
        """Name one request method for this turn, after the launch options are known."""
        home = store.agent_directory(self.campaign, agent["name"])
        guide_file = home / "guide.md"
        method, method_file = requests.METHODS.get(agent.get("role")), home / "method.md"
        if method:
            store.publish(method_file, skills.text(method).encode("utf-8"))

        blocks = requests.guide(self.campaign, agent, self._offers)
        if provider:
            fallback = home / "blocks.md"
            store.publish(fallback, (blocks + "\n").encode("utf-8"))
            guide = requests.tool_guide(agent, provider)
            guide += f"\n\nOnly if the tools are missing or do not answer, read {fallback} and use its blocks for outstanding requests."
        else:
            guide = blocks
        store.publish(guide_file, (guide + "\n").encode("utf-8"))
        if resume and not provider:
            guide = f"How to ask hammer for something, with a request block in your final reply, is in {guide_file}" + (
                f", and how you work in your role in {method_file}. Read them again if you are not sure." if method else ". Read it again if you are not sure of the form."
            )
            if agent.get("role") == "coordinator":
                guide += " " + requests.ADD_AGENT_REMINDER
        elif method:
            guide += f"\n\n## How you work in your role\n\nYour role is {store.assigned(agent)}. How an agent of that role works under hammer is in {method_file}, the skill {method}. Read that file before you act in this turn, and follow it."
        if agent.get("role") == "peer-reviewer":
            guide += (
                "\n\nQuestion the task as well as the work. Is the task safe and complete? "
                "Check what happens when a callback, a dependency or cleanup fails, what untrusted input can do, "
                "and which missing test matters. If the task needs revision, ask whoever gave it."
            )
        return guide

    def _start(self, name):
        """Start the agent's next turn; return whether a turn was begun."""
        with contextlib.ExitStack() as held:
            try:
                held.enter_context(requests.turn_lock(self.campaign, name))
            except store.Busy as exc:
                return self._postpone(exc)
            # Read again under the lock: a command may have changed the agent.
            agent = store.read_agent(self.campaign, name)
            if agent["status"] != "idle" or not store.inbox(self.campaign, name):
                return False
            number = max(store.turn_numbers(self.campaign, name), default=0) + 1
            directory = store.turn_directory(self.campaign, name, number)
            scratch = directory / "scratch"
            scratch.mkdir(parents=True, exist_ok=True)
            items = store.take_inbox(self.campaign, name, directory / "input")
            # Read both settings once for the brief and the command. The operator can change them between turns.
            own = store.is_system(agent)
            copy = None
            try:
                profile, unusable = store.assignment(self.campaign, agent), None
                current = store.open_campaign(self.campaign.home, self.campaign.name)
                allow_all_tools = not own and current.allow_all_tools
                copy = copies.for_agent(self.campaign, agent)
            except store.StoreError as exc:
                profile, unusable, allow_all_tools = None, str(exc), False
            warning = SHELL_WARNING if profile and not allow_all_tools and providers.provider(profile.provider).approval_ends_turn else ""
            # hammer's own agent reads one thing at a time and remembers nothing: every turn of it is a
            # fresh session, in its own directory and never with leave to use every tool.
            renewing = None if own else due_for_renewal(self.campaign, agent, profile.provider if profile else None, copy["directory"] if copy else self.campaign.workspace)
            resume = bool(agent.get("session")) and not renewing and not own
            brief = directory / "brief.md"
            context = renewal_context(self.campaign, name, number) if renewing else ""

            started = store.now()
            agent.update(status="running", turns=number, blocked=None, running={"turn": number, "started": started})
            store.write_agent(self.campaign, agent)
        try:
            if unusable:
                raise store.StoreError(unusable)
            home = store.agent_directory(self.campaign, name)
            cwd = self.campaign.workspace
            if own:
                cwd = str(home)
            elif copy:
                cwd = copies.turn_directory(self.campaign, copy)
            probe = self._probe_once(profile.provider)
            session = agent["session"] if resume else (str(uuid.uuid4()) if launch.documented(probe, "session-id") else None)
            # The brief is outside the workspace. A tool that documents no way
            # to be granted another directory runs without the grant, and the
            # record says so.
            granted = not own and launch.documented(probe, "add-directory", resume)
            disabled = None
            if own:
                disabled = f"{store.SYSQ} gets no tools"
            elif current.agent_tools == "off":
                disabled = "Agent tools are off for this campaign"
            request = launch.TurnRequest(
                prompt=f"Read the file {brief} and follow the instructions in it.",
                # The brief of hammer's own agent is inside the directory it runs in, and it has no business in the workspace.
                cwd=cwd,
                model=profile.model,
                effort=profile.effort,
                session=session,
                resume=resume,
                allow_all_tools=allow_all_tools,
                add_directories=(str(home),) if granted else (),
                server=None if disabled else launch.server_command(self.campaign, name, number),
            )
            command = self._command(probe, request)
        except (launch.LaunchError, store.StoreError, ValueError) as exc:
            command, unusable = None, str(exc)
        if own:
            text = requests.decision_brief(self.campaign, number, items, warning, scratch)
        else:
            using = profile.provider if command and command.agent_tools else None
            guide = self._instructions(agent, resume, using)
            text = _brief(self.campaign, name, number, items, context, guide, requests.standing(self.campaign, agent), warning, scratch, copy)
        brief.write_text(text, encoding="utf-8", newline="\n")
        if command is None:
            self._record(name, number, "refused", unusable, started=started)
            return True
        if store.stop_requested(self.campaign, name, number):
            # Asked for while the tool was being probed: the tool never starts.
            self._record(name, number, "interrupted", "the operator stopped this turn before its tool was started", started=started)
            return True
        store.write_state(
            directory / "command.json",
            COMMAND_FORMAT,
            {
                "argv": list(command.argv),
                "cwd": command.cwd,
                "environment": command.environment,
                "requested": {"provider": profile.provider, "model": profile.model, "effort": profile.effort, "session": session, "resume": resume, "allow_all_tools": request.allow_all_tools},
                "chosen_by": store.assigned(agent),
                "agent_directory_granted": granted,
                "agent_tools": command.agent_tools,
                "tools_reason": disabled or command.tools_reason,
                "model_offers": {
                    key: {"names": offer.names, "source": offer.source} if offer else None
                    for key, offer in (self._offers or {}).items() if command.agent_tools
                },
                "renewed_because": renewing,
                "probed": {"path": probe.path, "version": probe.version_text},
            },
        )
        running = _Running(number, profile.provider, profile.model, session, resume, started, command.agent_tools)
        self._running[name] = running
        thread = threading.Thread(target=self._work, args=(name, command, directory, running.stop), daemon=True)
        self._threads[name] = thread
        thread.start()
        self._report(f"{name}: turn {number} started on {profile.provider} with model {profile.model}{f' in a fresh session: {renewing}' if renewing else ''}")
        if not disabled and command.tools_reason:
            self._report(f"{name}: turn {number} without agent tools. {command.tools_reason}")
        return True

    def _probe_once(self, key):
        """Return what the tool reports about itself, asking again when it has not answered or its file has changed.

        A probe that did not succeed is never kept, so a tool installed or
        repaired while the engine watches is found on the next turn.
        """
        kept = self._probes.get(key)
        if kept and kept[1] == _signature(kept[0].path):
            return kept[0]
        found = self._probe(key)
        if found.ready:
            self._probes[key] = (found, _signature(found.path))
        else:
            self._probes.pop(key, None)
        return found

    def _work(self, name, command, directory, stop):
        """Run the tool. This is the only part of a turn that happens off the engine's own thread."""
        load = _TurnLoad(directory, self._instance)
        try:
            status, how, containment = process.run(
                command.argv,
                command.cwd,
                {**os.environ, **command.environment},
                directory / "output.jsonl",
                directory / "stderr.txt",
                self.campaign.time_limit_seconds,
                stop,
                observe=load.observe,
            )
            problem = None
        except Exception as exc:  # Whatever went wrong, the engine must hear that this turn is over.
            status, how, containment = None, "exited", None
            problem = f"{type(exc).__name__}: {exc}"
        finally:
            load.close()
        self._done.put((name, status, how, problem, containment, load.record()))

    def _collect(self, wait):
        """Finish the turns whose tools have ended, waiting a moment for one when asked."""
        try:
            item = self._done.get(timeout=self._poll) if wait and self._running else self._done.get_nowait()
        except queue.Empty:
            if wait and not self._running:
                self._stop.wait(self._poll)
            return
        while True:
            name = item[0]
            thread = self._threads.pop(name, None)
            if thread is not None:
                thread.join()
            self._conclude(name, self._running.pop(name), *item[1:])
            try:
                item = self._done.get_nowait()
            except queue.Empty:
                return

    def _conclude(self, name, running, status, how, problem, containment=None, load_peak=None):
        """Decide a turn's outcome from how its tool ended and what it printed, and record it."""
        directory = store.turn_directory(self.campaign, name, running.number)
        if running.agent_tools and not (directory / "mcp.started").exists():
            self._report(f"{name}: turn {running.number} had request blocks only. {running.provider} never started hammer's server for agent tools.")
        output = directory / "output.jsonl"
        turn = self._read(running.provider, output.read_text(encoding="utf-8", errors="replace") if output.exists() else "")
        if how == "stopped" and name in self._stopped_by_operator:
            outcome, reason = "interrupted", "the operator stopped this turn"
        elif how == "stopped":
            outcome, reason = "interrupted", "the engine was stopped while this turn was running"
        elif how == "abandoned":
            outcome, reason = "interrupted", "the engine stopped while this turn was running"
        elif how == "timed-out":
            outcome, reason = "timed-out", f"the turn ran longer than the limit of {self.campaign.time_limit_seconds / 60:g} minutes and was ended"
        elif problem:
            outcome, reason = "failed", f"the tool could not be started: {problem}"
        elif status == 0 and turn.exit_code == 0:
            outcome, reason = "completed", None
        else:
            parts = [f"the tool exited with status {status} and {_said(turn.exit_code)}", *turn.errors]
            # What the tool printed to standard error can hold the cause that its
            # records leave out, such as a tool call that needed an approval.
            excerpt = _error_excerpt(directory / "stderr.txt")
            if _adds(excerpt, turn.errors):
                parts.append(f"its error output, kept whole in {directory / 'stderr.txt'}, ends: {excerpt}")
            outcome, reason = "failed", "; ".join(parts)

        # What the tool reported is what is recorded; a difference from what
        # was asked blocks the agent without changing the turn's outcome.
        differences = []
        if turn.session:
            if running.session and turn.session != running.session:
                differences.append(f"the tool reported session {turn.session} where {running.session} was requested")
        elif outcome == "completed":
            differences.append("the tool reported no session, so a later turn could not continue this one")
        if turn.model and running.model and turn.model != running.model:
            differences.append(f"the tool reported model {turn.model} where {running.model} was requested")
        self._record(
            name,
            running.number,
            outcome,
            "; ".join(part for part in (reason, *differences) if part) or None,
            started=running.started,
            details={
                "exit_status": status,
                "provider": running.provider,
                "reported_status": turn.exit_code,
                "session": turn.session,
                "reply": turn.reply,
                "model": turn.model,
                "provider_version": turn.provider_version,
                "errors": list(turn.errors),
                "compactions": turn.compactions,
                "containment": containment,
                "load_peak": load_peak,
            },
        )

    def _record(self, name, number, outcome, reason, started=None, details=None):
        """Write a turn's result, which closes its directory, then bring the agent's state in line with it."""
        directory = store.turn_directory(self.campaign, name, number)
        result = {"outcome": outcome, "reason": reason, "started": started, "finished": store.now(), **(details or {})}
        # A late call must either finish staging before the result or see that the turn is over.
        with store.agent_lock(self.campaign, name):
            result["mcp_started"] = (directory / "mcp.started").exists()
            store.write_state(directory / "result.json", RESULT_FORMAT, result)
        self._settle(name, number, result)
        # A request to stop this turn has been met or has no turn left to stop.
        self._stopped_by_operator.discard(name)
        store.clear_stop(self.campaign, name)
        self._report(f"{name}: turn {number} {outcome}{f' ({reason})' if reason else ''}")
        if isinstance(result.get("reply"), str) and result["reply"].strip():
            self._report(reply_lines(self.campaign, name, number, result["reply"]))
        self._requests(name, number, result)

    def _requests(self, name, number, result):
        """Act on what the turn's reply asked hammer for, and on what the turn owed. Doing it twice changes nothing."""
        try:
            # hammer's own agent is asked only by an engine that can give it a turn.
            decide = self._only is None or store.SYS in self._only
            for line in requests.take(self.campaign, name, number, result, decide):
                self._report(line)
            self._unread.pop(name, None)
        except store.StoreError as exc:
            # A lasting problem is met at every scan; say it once.
            if name not in self._unread:
                self._report(f"{name}: the requests of turn {number} could not be read, and {name} gets no other turn until they are: {exc}")
            self._unread[name] = number, result

    def _settle(self, name, number, result):
        """Make an agent's state what its latest recorded result says it is.

        The result is the authority, and applying it twice changes nothing,
        so an engine that stopped after recording a result and before this
        loses neither a block nor a session. With no result, an agent wrongly
        marked running becomes idle.
        """
        launch.retire_plugin(self.campaign, name, number)
        with store.agent_lock(self.campaign, name):
            agent = store.read_agent(self.campaign, name)
            if result is None:
                agent.update(status="idle", running=None)
                store.write_agent(self.campaign, agent)
                return
            if agent["turns"] == number and agent["status"] != "running":
                return
            session = result.get("session")
            if session and session != agent.get("session"):
                # A new session: the counts that decide renewal start again.
                agent.setdefault("sessions", []).append({"session": session, "first_turn": number})
                agent.update(session=session, session_provider=result.get("provider"), session_turns=0, session_compactions=0, renew=False)
            elif session and not agent.get("session_provider") and result.get("provider"):
                agent["session_provider"] = result["provider"]
            if "reported_status" in result:
                # The turn reached the tool, so it counts against the session.
                agent["session_turns"] = agent.get("session_turns", 0) + 1
                agent["session_compactions"] = agent.get("session_compactions", 0) + (result.get("compactions") or 0)
            outcome, reason = result["outcome"], result.get("reason")
            blocked = outcome != "completed" or bool(reason)
            agent.update(status="blocked" if blocked else "idle", turns=number, running=None, blocked={"turn": number, "outcome": outcome, "reason": reason} if blocked else None)
            store.write_agent(self.campaign, agent)


def holder(campaign):
    """Return who the campaign's engine record names and whether that process is running here, or None."""
    try:
        record = store.read_state(campaign.directory / "engine.lock", LOCK_FORMAT)
        pid, host = int(record["pid"]), str(record["host"])
    except (store.StoreError, KeyError, TypeError, ValueError):
        return None
    here = host == socket.gethostname()
    running = here and process.alive(pid)
    guard = campaign.directory / "engine.guard"
    if running and guard.exists():
        # The record outlives an engine that was killed, and its number may since belong to another program.
        # The guard does not: it is held exactly as long as the engine lives.
        handle = store.take_guard(guard)
        if handle is not None:
            store.drop_guard(handle)
            running = False
    return {"pid": pid, "host": host, "started": record.get("started"), "instance": record.get("instance"), "here": here, "running": running}


_LOAD_LARGEST = 2**63


def _figure(value):
    """A recorded figure as a finite, non-negative number, or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    # Compared directly: a huge integer cannot be converted to a float.
    if not 0 <= value <= _LOAD_LARGEST:
        return None
    return value


def clean_load(figures):
    """Return the four load figures of a record read from disk, each a finite number or None."""
    figures = figures if isinstance(figures, dict) else {}
    return {figure: _figure(figures.get(figure)) for figure in LOAD_FIGURES}


def read_load(campaign, name, number, held):
    """Return a running turn's live figures, or None when they cannot be trusted.

    They are trusted only from the engine that now holds the campaign, on
    this machine, and only while fresh. A missing, unreadable or malformed
    file, and a stamp that lies in the future, give None.
    """
    if not held or not held.get("running") or not held.get("instance"):
        return None
    try:
        path = store.turn_directory(campaign, name, number) / LOAD_FILE
        with path.open(encoding="utf-8") as snapshot:
            text = snapshot.read(LOAD_SAMPLE_CHARACTERS + 1)
        if len(text) > LOAD_SAMPLE_CHARACTERS:
            return None
        data = json.loads(text)
        sampled = _figure(data["sampled"])
        if sampled is None:
            return None
        age = time.monotonic() - sampled
        if data["instance"] != held["instance"] or not 0 <= age <= LOAD_FRESH_SECONDS:
            return None
        return clean_load(data)
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None


def total_load(loads):
    """Return the sum of each figure over running turns, or None when none run. A figure is None when any turn lacks it."""
    if not loads:
        return None
    total = {}
    for figure in LOAD_FIGURES:
        values = [load[figure] if load is not None else None for load in loads]
        total[figure] = sum(values) if None not in values else None
    return total


def read_result(campaign, name, number):
    """Return the recorded result of one turn."""
    return store.read_state(Path(store.turn_directory(campaign, name, number)) / "result.json", RESULT_FORMAT)
