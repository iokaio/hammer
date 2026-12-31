"""Run a campaign's agents through their turns and record every one.

The engine is the only thing that waits. An agent with queued input and no
turn running gets a turn: its input becomes a brief file, the tool runs with
a one-line prompt naming that file, and what the tool printed decides the
outcome. Each turn ends with exactly one outcome, and anything other than a
clean completion leaves the agent blocked with the reason until the operator
acts. The engine never retries by itself and never changes a model, effort or
permission to make a turn succeed.
"""

import os
import queue
import socket
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

from . import launch, process, providers, store

LOCK_FORMAT = "hammer engine lock"
COMMAND_FORMAT = "hammer turn command"
RESULT_FORMAT = "hammer turn result"
OUTCOMES = ("completed", "failed", "timed-out", "interrupted", "refused")


class EngineError(RuntimeError):
    """The engine cannot run this campaign now."""


class Lock:
    """One engine per campaign: a file naming the process and host that hold it."""

    def __init__(self, campaign, pid=None, host=None):
        self.path = campaign.directory / "engine.lock"
        self.pid = os.getpid() if pid is None else pid
        self.host = socket.gethostname() if host is None else host
        self.held = False

    def __enter__(self):
        for _attempt in range(2):
            try:
                handle = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                self._clear_stale()
                continue
            os.close(handle)
            store.write_state(self.path, LOCK_FORMAT, {"pid": self.pid, "host": self.host, "started": store.now()})
            self.held = True
            return self
        raise EngineError(f"{self.path} could not be taken")

    def _clear_stale(self):
        """Remove a lock whose engine is gone from this host; refuse any other."""
        try:
            holder = store.read_state(self.path, LOCK_FORMAT)
            pid, host, started = int(holder["pid"]), str(holder["host"]), holder.get("started")
        except (store.StoreError, KeyError, TypeError, ValueError):
            raise EngineError(f"{self.path} exists and cannot be read; remove it if no engine is running this campaign") from None
        if host != self.host:
            raise EngineError(f"this campaign is held by process {pid} on host {host} since {started}; {self.path} was left in place")
        if process.alive(pid):
            raise EngineError(f"an engine is already running this campaign: process {pid} on host {host} since {started}")
        self.path.unlink(missing_ok=True)

    def __exit__(self, *_exception):
        if self.held:
            self.path.unlink(missing_ok=True)
            self.held = False


@dataclass(frozen=True)
class _Running:
    """What the engine asked of a turn that is running."""

    number: int
    provider: str
    model: str | None
    session: str | None
    resume: bool
    started: str


def _default_probe(key):
    return providers.probe(providers.provider(key))


def _brief(campaign, name, number, items):
    lines = [
        f"# Turn {number} for agent {name} in campaign {campaign.name}",
        "",
        f"You are the agent named {name}. hammer runs you one turn at a time. Do what the input below asks, then end your turn; your final reply is recorded as this turn's result.",
    ]
    for ordinal, text in items:
        lines += ["", f"## Input {store.ordinal(ordinal)}", "", text.rstrip()]
    return "\n".join(lines) + "\n"


class Engine:
    """Runs one campaign. ``probe``, ``command`` and ``read`` are replaceable for a stand-in tool."""

    def __init__(self, campaign, probe=_default_probe, command=launch.turn_command, read=launch.read_turn, report=print, poll_seconds=0.2):
        self.campaign = campaign
        self._probe = probe
        self._command = command
        self._read = read
        self._report = report
        self._poll = poll_seconds
        self._probes = {}
        self._running = {}
        self._done = queue.Queue()
        self._stop = threading.Event()
        self._threads = []

    def run(self, watch=False):
        """Run turns until no agent has input left; with ``watch``, keep waiting for more.

        Returns the names of the agents that are blocked when the engine ends.
        """
        with Lock(self.campaign):
            self._recover()
            try:
                while True:
                    self._collect(wait=False)
                    started = self._schedule()
                    if not self._running and not started and not watch:
                        break
                    self._collect(wait=True)
            except KeyboardInterrupt:
                self._report("Stopping: ending the turns that are running.")
            finally:
                self._stop.set()
                for thread in self._threads:
                    thread.join()
                self._collect(wait=False)
            return [agent["name"] for agent in store.agents(self.campaign) if agent["status"] == "blocked"]

    def _recover(self):
        """Give every turn a stopped engine left unfinished its outcome."""
        for agent in store.agents(self.campaign):
            numbers = store.turn_numbers(self.campaign, agent["name"])
            unfinished = numbers and not (store.turn_directory(self.campaign, agent["name"], numbers[-1]) / "result.json").exists()
            if unfinished:
                self._record(agent, numbers[-1], "interrupted", "the engine stopped while this turn was running", started=(agent.get("running") or {}).get("started"))
            elif agent["status"] == "running":
                agent.update(status="idle", running=None)
                store.write_agent(self.campaign, agent)

    def _schedule(self):
        """Start a turn for each agent that has input and none running, within the concurrency limit."""
        started = 0
        for agent in store.agents(self.campaign):
            name = agent["name"]
            if len(self._running) >= self.campaign.concurrency:
                break
            if name in self._running or agent["status"] != "idle" or not store.inbox(self.campaign, name):
                continue
            self._start(agent)
            started += 1
        return started

    def _start(self, agent):
        name = agent["name"]
        number = max(store.turn_numbers(self.campaign, name), default=0) + 1
        directory = store.turn_directory(self.campaign, name, number)
        items = store.take_inbox(self.campaign, name, directory / "input")
        brief = directory / "brief.md"
        brief.write_text(_brief(self.campaign, name, number, items), encoding="utf-8", newline="\n")
        started = store.now()
        agent.update(status="running", turns=number, blocked=None, running={"turn": number, "started": started})
        store.write_agent(self.campaign, agent)
        try:
            profile = store.profile(self.campaign, agent["profile"])
            probe = self._probe_once(profile.provider)
            resume = bool(agent.get("session"))
            session = agent["session"] if resume else (str(uuid.uuid4()) if launch.documented(probe, "session-id") else None)
            home = store.agent_directory(self.campaign, name)
            # The brief is outside the workspace. A tool that documents no way
            # to be granted another directory runs without the grant, and the
            # record says so.
            granted = launch.documented(probe, "add-directory", resume)
            request = launch.TurnRequest(
                prompt=f"Read the file {brief} and follow the instructions in it.",
                cwd=self.campaign.workspace,
                model=profile.model,
                effort=profile.effort,
                session=session,
                resume=resume,
                allow_all_tools=self.campaign.allow_all_tools,
                add_directories=(str(home),) if granted else (),
            )
            command = self._command(probe, request)
        except (launch.LaunchError, store.StoreError, ValueError) as exc:
            self._record(agent, number, "refused", str(exc), started=started)
            return
        store.write_state(
            directory / "command.json",
            COMMAND_FORMAT,
            {
                "argv": list(command.argv),
                "cwd": command.cwd,
                "environment": command.environment,
                "requested": {"provider": profile.provider, "model": profile.model, "effort": profile.effort, "session": session, "resume": resume},
                "agent_directory_granted": granted,
            },
        )
        self._running[name] = _Running(number, profile.provider, profile.model, session, resume, started)
        thread = threading.Thread(target=self._work, args=(name, command, directory), daemon=True)
        self._threads.append(thread)
        thread.start()
        self._report(f"{name}: turn {number} started on {profile.provider} with model {profile.model}")

    def _probe_once(self, key):
        if key not in self._probes:
            self._probes[key] = self._probe(key)
        return self._probes[key]

    def _work(self, name, command, directory):
        """Run the tool. This is the only part of a turn that happens off the engine's own thread."""
        try:
            status, how = process.run(
                command.argv,
                command.cwd,
                {**os.environ, **command.environment},
                directory / "output.jsonl",
                directory / "stderr.txt",
                self.campaign.time_limit_seconds,
                self._stop,
            )
            self._done.put((name, status, how, None))
        except OSError as exc:
            self._done.put((name, None, "exited", str(exc)))

    def _collect(self, wait):
        """Finish the turns whose tools have ended, waiting a moment for one when asked."""
        try:
            item = self._done.get(timeout=self._poll) if wait and self._running else self._done.get_nowait()
        except queue.Empty:
            if wait and not self._running:
                self._stop.wait(self._poll)
            return
        while True:
            self._finish(*item)
            try:
                item = self._done.get_nowait()
            except queue.Empty:
                return

    def _finish(self, name, status, how, problem):
        running = self._running.pop(name)
        agent = store.read_agent(self.campaign, name)
        directory = store.turn_directory(self.campaign, name, running.number)
        output = directory / "output.jsonl"
        turn = self._read(running.provider, output.read_text(encoding="utf-8", errors="replace") if output.exists() else "")
        if how == "stopped":
            outcome, reason = "interrupted", "the engine was stopped while this turn was running"
        elif how == "timed-out":
            outcome, reason = "timed-out", f"the turn ran longer than the limit of {self.campaign.time_limit_seconds / 60:g} minutes and was ended"
        elif problem:
            outcome, reason = "failed", f"the tool could not be started: {problem}"
        elif status == 0 and turn.exit_code == 0:
            outcome, reason = "completed", None
        else:
            said = "printed no result" if turn.exit_code is None else f"reported status {turn.exit_code}"
            outcome, reason = "failed", "; ".join((f"the tool exited with status {status} and {said}", *turn.errors))

        # What the tool reported is what is recorded; a difference from what
        # was asked blocks the agent without changing the turn's outcome.
        differences = []
        if turn.session:
            if running.session and turn.session != running.session:
                differences.append(f"the tool reported session {turn.session} where {running.session} was requested")
            agent["session"] = turn.session
        elif outcome == "completed":
            differences.append("the tool reported no session, so a later turn could not continue this one")
        if turn.model and running.model and turn.model != running.model:
            differences.append(f"the tool reported model {turn.model} where {running.model} was requested")
        self._record(
            agent,
            running.number,
            outcome,
            "; ".join(part for part in (reason, *differences) if part) or None,
            started=running.started,
            details={
                "exit_status": status,
                "reported_status": turn.exit_code,
                "session": turn.session,
                "reply": turn.reply,
                "model": turn.model,
                "provider_version": turn.provider_version,
                "errors": list(turn.errors),
            },
        )

    def _record(self, agent, number, outcome, reason, started=None, details=None):
        """Write a turn's result, which closes its directory, and the agent's state after it."""
        directory = store.turn_directory(self.campaign, agent["name"], number)
        store.write_state(directory / "result.json", RESULT_FORMAT, {"outcome": outcome, "reason": reason, "started": started, "finished": store.now(), **(details or {})})
        blocked = outcome != "completed" or bool(reason)
        agent.update(status="blocked" if blocked else "idle", turns=number, running=None, blocked={"turn": number, "outcome": outcome, "reason": reason} if blocked else None)
        store.write_agent(self.campaign, agent)
        self._report(f"{agent['name']}: turn {number} {outcome}{f' ({reason})' if reason else ''}")


def read_result(campaign, name, number):
    """Return the recorded result of one turn."""
    return store.read_state(Path(store.turn_directory(campaign, name, number)) / "result.json", RESULT_FORMAT)
