"""Campaigns on disk: the hammer home, state files, agents, inboxes and profiles.

Everything a campaign knows is in its directory, so an engine can stop at any
point and another can continue from the files. State files are JSON that names
its own format and version and is replaced whole; a file hammer does not
recognize is refused and left as it is.
"""

import contextlib
import json
import math
import os
import re
import sys
import time
import tomllib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import providers

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

HOME_VARIABLE = "HAMMER_HOME"
NAME_LIMIT = 64
VERSION = 1
CAMPAIGN_FORMAT = "hammer campaign"
AGENT_FORMAT = "hammer agent"
DEFAULT_TIME_LIMIT_MINUTES = 120.0
DEFAULT_CONCURRENCY = 4
DEFAULT_RENEW_AFTER_TURNS = 40
DEFAULT_RENEW_AFTER_COMPACTIONS = 3
PROFILE_KEYS = ("provider", "model", "effort")
STATUSES = ("idle", "running", "blocked")

_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_ORDINAL = re.compile(r"\d{3,}")
_REPLACE_ATTEMPTS = 40
_REPLACE_PAUSE_SECONDS = 0.05
_GUARD_SECONDS = 30.0
_GUARD_PAUSE_SECONDS = 0.02


class StoreError(ValueError):
    """A campaign, agent, profile or state file cannot be used as asked."""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def home(environ=None):
    """Return the hammer home: ``HAMMER_HOME`` when set, else ``~/.hammer``."""
    environ = os.environ if environ is None else environ
    # Absolute, because an agent reads its brief from another working directory.
    return Path(os.path.abspath(environ[HOME_VARIABLE])) if environ.get(HOME_VARIABLE) else Path.home() / ".hammer"


def check_name(kind, name):
    if not _NAME.fullmatch(name) or len(name) > NAME_LIMIT:
        raise StoreError(f"{kind} name {name!r} must be lower-case words joined by single hyphens, at most {NAME_LIMIT} characters")


def _retrying(action):
    """Run a file action, waiting out the moment another process has the file open on Windows."""
    for attempt in range(_REPLACE_ATTEMPTS):
        try:
            return action()
        except PermissionError:
            if attempt == _REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(_REPLACE_PAUSE_SECONDS)


def read_state(path, kind):
    """Return a state file's content, refusing one that is not this kind and version."""
    path = Path(path)
    try:
        data = json.loads(_retrying(lambda: path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        raise StoreError(f"{path} does not exist") from None
    except (OSError, ValueError) as exc:
        raise StoreError(f"{path} cannot be read as JSON; it was left unchanged") from exc
    if not isinstance(data, dict) or data.get("format") != kind or data.get("version") != VERSION:
        raise StoreError(f"{path} is not a {kind!r} file of version {VERSION}; it was left unchanged")
    return data


def write_state(path, kind, data):
    """Replace a state file whole, so a reader never sees half of it."""
    path = Path(path)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps({"format": kind, "version": VERSION, **data}, indent=2) + "\n", encoding="utf-8")
    _retrying(lambda: os.replace(temporary, path))


def take_guard(path):
    """Return an open file holding the operating system's exclusive lock, or None when another holder has it.

    The lock ends when the file is closed or the process that took it ends,
    so a holder that dies never leaves it behind.
    """
    handle = open(path, "a+b")
    try:
        if sys.platform == "win32":
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def drop_guard(handle):
    handle.close()


@contextlib.contextmanager
def agent_lock(campaign, name):
    """Hold one agent's files, so that two hammer processes never change them at once.

    Every change to an agent's state file or inbox happens inside this. It is
    not re-entrant: code that holds it calls nothing that takes it.
    """
    read_agent(campaign, name)
    path = agent_directory(campaign, name) / "agent.guard"
    deadline = time.monotonic() + _GUARD_SECONDS
    while True:
        handle = take_guard(path)
        if handle is not None:
            break
        if time.monotonic() >= deadline:
            raise StoreError(f"agent {name} is being changed by another hammer process; nothing was changed, try again")
        time.sleep(_GUARD_PAUSE_SECONDS)
    try:
        yield
    finally:
        drop_guard(handle)


def _publish(path, data):
    """Put a finished file in place under its final name; a reader never sees part of it."""
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_bytes(data)
    _retrying(lambda: os.replace(temporary, path))


def ordinal(number):
    return f"{number:03d}"


def _ordinals(directory, suffix=""):
    """Return the numbers of the ordinal-named entries of a directory, ascending."""
    directory = Path(directory)
    if not directory.is_dir():
        return []
    names = (entry.name.removesuffix(suffix) for entry in directory.iterdir() if entry.name.endswith(suffix))
    return sorted(int(name) for name in names if _ORDINAL.fullmatch(name))


@dataclass(frozen=True)
class Campaign:
    home: Path
    name: str
    workspace: str
    time_limit_seconds: float
    concurrency: int
    allow_all_tools: bool
    # A session is replaced by a fresh one after this many turns or compactions.
    renew_after_turns: int = DEFAULT_RENEW_AFTER_TURNS
    renew_after_compactions: int = DEFAULT_RENEW_AFTER_COMPACTIONS

    @property
    def directory(self):
        return self.home / "campaigns" / self.name


@dataclass(frozen=True)
class Profile:
    """An operator's choice of tool for a role, with an optional model and effort of its own.

    A profile that names no model uses the one set for its tool under
    ``[models]``.
    """

    name: str
    provider: str
    model: str | None = None
    effort: str | None = None


def create_campaign(
    home_directory,
    name,
    workspace,
    time_limit_minutes=DEFAULT_TIME_LIMIT_MINUTES,
    concurrency=DEFAULT_CONCURRENCY,
    allow_all_tools=False,
    renew_after_turns=DEFAULT_RENEW_AFTER_TURNS,
    renew_after_compactions=DEFAULT_RENEW_AFTER_COMPACTIONS,
):
    check_name("campaign", name)
    workspace = Path(workspace).resolve()
    if not workspace.is_dir():
        raise StoreError(f"the workspace {workspace} is not a directory")
    if not time_limit_minutes > 0:
        raise StoreError("the time limit must be more than zero minutes")
    if concurrency < 1:
        raise StoreError("the concurrency limit must be at least 1")
    if renew_after_turns < 1 or renew_after_compactions < 1:
        raise StoreError("a session must be renewed after at least 1 turn or compaction")
    campaign = Campaign(
        Path(os.path.abspath(home_directory)),
        name,
        str(workspace),
        time_limit_minutes * 60,
        concurrency,
        allow_all_tools,
        renew_after_turns,
        renew_after_compactions,
    )
    if campaign.directory.exists():
        raise StoreError(f"a campaign named {name} already exists in {campaign.home}")
    (campaign.directory / "agents").mkdir(parents=True)
    write_state(
        campaign.directory / "campaign.json",
        CAMPAIGN_FORMAT,
        {
            "name": name,
            "workspace": campaign.workspace,
            "created": now(),
            "settings": {
                "turn_time_limit_seconds": campaign.time_limit_seconds,
                "concurrency": concurrency,
                "allow_all_tools": allow_all_tools,
                "renew_after_turns": renew_after_turns,
                "renew_after_compactions": renew_after_compactions,
            },
        },
    )
    return campaign


_ABSENT = object()


def _whole(value):
    return type(value) is int and value >= 1


def _setting(path, settings, key, accepts, expected, default=_ABSENT):
    """Return one stored setting, refusing a value of the wrong kind instead of converting it."""
    value = settings.get(key, default)
    if value is _ABSENT:
        raise StoreError(f"{path}: settings.{key} is missing; the file was left unchanged")
    if not accepts(value):
        raise StoreError(f"{path}: settings.{key} is {value!r} but must be {expected}; the file was left unchanged")
    return value


def open_campaign(home_directory, name):
    check_name("campaign", name)
    home_directory = Path(os.path.abspath(home_directory))
    path = home_directory / "campaigns" / name / "campaign.json"
    if not path.exists():
        known = ", ".join(campaigns(home_directory)) or "none"
        raise StoreError(f"no campaign named {name} in {home_directory}; campaigns there: {known}")
    data = read_state(path, CAMPAIGN_FORMAT)
    if data.get("name") != name:
        raise StoreError(f"{path} names campaign {data.get('name')!r} but is in the directory of {name}; it was left unchanged")
    workspace, settings = data.get("workspace"), data.get("settings")
    if not isinstance(workspace, str) or not workspace.strip():
        raise StoreError(f"{path}: workspace must be a directory path; the file was left unchanged")
    if not isinstance(settings, dict):
        raise StoreError(f"{path}: settings is missing; the file was left unchanged")
    return Campaign(
        home_directory,
        name,
        workspace,
        float(
            _setting(
                path,
                settings,
                "turn_time_limit_seconds",
                lambda value: type(value) in (int, float) and math.isfinite(value) and value > 0,
                "a number of seconds above zero",
            )
        ),
        _setting(path, settings, "concurrency", _whole, "a whole number of at least 1"),
        _setting(path, settings, "allow_all_tools", lambda value: type(value) is bool, "true or false"),
        # A campaign made before sessions were renewed has neither of these.
        _setting(path, settings, "renew_after_turns", _whole, "a whole number of at least 1", DEFAULT_RENEW_AFTER_TURNS),
        _setting(path, settings, "renew_after_compactions", _whole, "a whole number of at least 1", DEFAULT_RENEW_AFTER_COMPACTIONS),
    )


def campaigns(home_directory):
    """Return the names of the campaigns in a hammer home, sorted."""
    root = Path(home_directory) / "campaigns"
    return sorted(entry.name for entry in root.iterdir() if (entry / "campaign.json").exists()) if root.is_dir() else []


def _text(path, key, value):
    if not isinstance(value, str) or not value.strip():
        raise StoreError(f"{path}: {key} must be a non-empty string")
    return value


def _known_provider(path, key, value):
    known = [item.key for item in providers.PROVIDERS]
    if value not in known:
        raise StoreError(f"{path}: {key} is {value!r}; known providers: {', '.join(known)}")


def _configuration(path):
    """Return (models, profiles) from one configuration file, or raise naming the file and key."""
    path = Path(path)
    if not path.exists():
        return {}, {}
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise StoreError(f"{path} cannot be read as TOML: {exc}") from exc
    for key in data:
        if key not in ("models", "profiles"):
            raise StoreError(f"{path}: unknown key {key}")
    for key in ("models", "profiles"):
        if not isinstance(data.get(key, {}), dict):
            raise StoreError(f"{path}: {key} must be a table")
    models = {}
    for key, value in data.get("models", {}).items():
        _known_provider(path, f"models.{key}", key)
        models[key] = _text(path, f"models.{key}", value)
    found = {}
    for name, table in data.get("profiles", {}).items():
        if not isinstance(table, dict):
            raise StoreError(f"{path}: profiles.{name} must be a table")
        for key, value in table.items():
            if key not in PROFILE_KEYS:
                raise StoreError(f"{path}: unknown key profiles.{name}.{key}")
            _text(path, f"profiles.{name}.{key}", value)
        if "provider" not in table:
            raise StoreError(f"{path}: profiles.{name}.provider is missing")
        _known_provider(path, f"profiles.{name}.provider", table["provider"])
        found[name] = Profile(name, table["provider"], table.get("model"), table.get("effort"))
    return models, found


def configuration_files(home_directory, campaign=None):
    """Return the configuration files that apply, the later one winning."""
    files = [Path(home_directory) / "config.toml"]
    if campaign is not None:
        files.append(campaign.directory / "config.toml")
    return files


def read_configuration(files):
    """Return (models, profiles) from these files. A later file's model for a tool, or profile of a name, replaces an earlier one whole."""
    models, found = {}, {}
    for path in files:
        file_models, file_profiles = _configuration(path)
        models.update(file_models)
        found.update(file_profiles)
    return models, found


def settle(files, name):
    """Return the named profile with its model settled: its own, else the one set for its tool."""
    models, available = read_configuration(files)
    if name not in available:
        raise StoreError(f"no profile named {name}; profiles defined: {', '.join(sorted(available)) or 'none'}")
    found = available[name]
    if found.model:
        return found
    if not models.get(found.provider):
        places = " or ".join(str(path) for path in files)
        raise StoreError(f"no model is set for {found.provider}: set models.{found.provider} in {places}, or a model in profile {name}")
    return Profile(found.name, found.provider, models[found.provider], found.effort)


def profiles(campaign):
    """Return a campaign's profiles as written."""
    return read_configuration(configuration_files(campaign.home, campaign))[1]


def profile(campaign, name):
    return settle(configuration_files(campaign.home, campaign), name)


def configuration_template():
    """Return the text of a new configuration file, with every tool listed and nothing chosen."""
    lines = [
        "# hammer configuration. A line that starts with # is a comment.",
        "#",
        "# [models] names the model hammer asks each AI tool for on every turn it",
        "# runs with that tool. Remove the # in front of a tool and put the model's",
        "# name between the quotes, written the way that tool's own model option",
        "# accepts it. hammer ships no model names: they change, and each machine",
        "# has its own.",
        "",
        "[models]",
        *(f'# {item.key} = ""' for item in providers.PROVIDERS),
        "",
        "# A profile is a named choice of tool for an agent. It uses the tool's model",
        "# from [models] unless it names a model of its own, and it may set a",
        "# reasoning effort.",
        "#",
        "# [profiles.main]",
        '# provider = "copilot"',
        "#",
        "# [profiles.second]",
        '# provider = "copilot"',
        '# model = ""',
        '# effort = "high"',
        "",
    ]
    return "\n".join(lines)


def create_configuration(home_directory):
    """Write a new configuration file in the hammer home; an existing one is never replaced."""
    path = Path(home_directory) / "config.toml"
    if path.exists():
        raise StoreError(f"{path} already exists; it was left unchanged")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(configuration_template(), encoding="utf-8", newline="\n")
    return path


def agent_directory(campaign, name):
    return campaign.directory / "agents" / name


def add_agent(campaign, name, profile_name):
    check_name("agent", name)
    profile(campaign, profile_name)
    directory = agent_directory(campaign, name)
    if directory.exists():
        raise StoreError(f"an agent named {name} already exists in campaign {campaign.name}")
    (directory / "inbox").mkdir(parents=True)
    (directory / "turns").mkdir()
    agent = {
        "name": name,
        "profile": profile_name,
        "session": None,
        "status": "idle",
        "turns": 0,
        "blocked": None,
        "running": None,
        # The number of the last input queued for the agent. It only rises,
        # so an input's number is never given to another.
        "inputs": 0,
        # Every session the agent has had, oldest first; the last is current.
        "sessions": [],
        "session_turns": 0,
        "session_compactions": 0,
        "renew": False,
    }
    write_agent(campaign, agent)
    return agent


def _read_agent_file(path, name):
    """Return an agent's state, refusing a file whose content does not describe that agent."""
    data = read_state(path, AGENT_FORMAT)
    blocked, running = data.get("blocked"), data.get("running")
    problems = [
        problem
        for wrong, problem in (
            (data.get("name") != name, f"name is {data.get('name')!r} where the directory is {name}"),
            (data.get("status") not in STATUSES, f"status is {data.get('status')!r}, not one of {', '.join(STATUSES)}"),
            (not isinstance(data.get("profile"), str) or not data.get("profile"), "profile is not a name"),
            (type(data.get("turns")) is not int or data.get("turns", 0) < 0, "turns is not a count"),
            (data.get("session") is not None and (not isinstance(data.get("session"), str) or not data.get("session")), "session is not an identity"),
            (blocked is not None and not (isinstance(blocked, dict) and type(blocked.get("turn")) is int), "blocked does not name a turn"),
            ((data.get("status") == "blocked") != (blocked is not None), "status and blocked disagree"),
            (running is not None and not isinstance(running, dict), "running is not a record"),
        )
        if wrong
    ]
    if problems:
        raise StoreError(f"{path} is not a usable agent record ({'; '.join(problems)}); it was left unchanged")
    return data


def read_agent(campaign, name):
    check_name("agent", name)
    path = agent_directory(campaign, name) / "agent.json"
    if not path.exists():
        root = campaign.directory / "agents"
        known = ", ".join(sorted(entry.name for entry in root.iterdir() if (entry / "agent.json").exists())) if root.is_dir() else ""
        raise StoreError(f"no agent named {name} in campaign {campaign.name}; agents there: {known or 'none'}")
    return _read_agent_file(path, name)


def write_agent(campaign, agent):
    data = {key: value for key, value in agent.items() if key not in ("format", "version")}
    write_state(agent_directory(campaign, agent["name"]) / "agent.json", AGENT_FORMAT, data)


def agents(campaign):
    """Return every agent of a campaign, sorted by name."""
    root = campaign.directory / "agents"
    names = sorted(entry.name for entry in root.iterdir() if (entry / "agent.json").exists()) if root.is_dir() else []
    return [_read_agent_file(root / name / "agent.json", name) for name in names]


def turn_directory(campaign, name, number):
    return agent_directory(campaign, name) / "turns" / ordinal(number)


def turn_numbers(campaign, name):
    return _ordinals(agent_directory(campaign, name) / "turns")


def inbox(campaign, name):
    """Return the numbers of an agent's queued inputs, oldest first."""
    return _ordinals(agent_directory(campaign, name) / "inbox", ".md")


def _inputs_used(campaign, agent):
    """Return the highest input number the agent has been given."""
    known = agent.get("inputs")
    if type(known) is not int:
        # An agent made before the count was kept: find it once from the records.
        directory = agent_directory(campaign, agent["name"])
        known = max((number for turn in turn_numbers(campaign, agent["name"]) for number in _ordinals(directory / "turns" / ordinal(turn) / "input", ".md")), default=0)
    return max([known, *inbox(campaign, agent["name"])])


def queue(campaign, name, text):
    """Add one input to an agent's inbox and return its number."""
    if not text.strip():
        raise StoreError("the input is empty")
    with agent_lock(campaign, name):
        agent = read_agent(campaign, name)
        number = _inputs_used(campaign, agent) + 1
        # The number is spent before the input appears: a sender that stops
        # between the two leaves a gap, never a number that is used twice.
        agent["inputs"] = number
        write_agent(campaign, agent)
        _publish(agent_directory(campaign, name) / "inbox" / f"{ordinal(number)}.md", (text if text.endswith("\n") else text + "\n").encode("utf-8"))
    return number


def take_inbox(campaign, name, destination):
    """Move an agent's queued inputs into a turn's input directory; return [(number, text)].

    The caller holds the agent's lock.
    """
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    taken = []
    for number in inbox(campaign, name):
        source = agent_directory(campaign, name) / "inbox" / f"{ordinal(number)}.md"
        target = destination / source.name
        _retrying(lambda source=source, target=target: os.replace(source, target))
        taken.append((number, target.read_text(encoding="utf-8")))
    return taken


def status(campaign, agent):
    """Return an agent's status as the operator sees it: an idle agent with input is queued."""
    if agent["status"] == "idle" and inbox(campaign, agent["name"]):
        return "queued"
    return agent["status"]


def _blocked(campaign, name):
    agent = read_agent(campaign, name)
    if agent["status"] != "blocked":
        raise StoreError(f"agent {name} is {status(campaign, agent)}, not blocked")
    return agent


def _unfinished(campaign, agent):
    """Return [(inbox path, content)] for the input of the turn that blocked an agent."""
    source = turn_directory(campaign, agent["name"], agent["blocked"]["turn"]) / "input"
    box = agent_directory(campaign, agent["name"]) / "inbox"
    return [(box / f"{ordinal(number)}.md", (source / f"{ordinal(number)}.md").read_bytes()) for number in _ordinals(source, ".md")]


def retry(campaign, name, new_session=False):
    """Queue a blocked agent's unfinished input again, to be delivered in a new turn."""
    with agent_lock(campaign, name):
        agent = _blocked(campaign, name)
        copies = _unfinished(campaign, agent)
        # An input's number is its own, so a file already there is this input
        # from a retry that was cut short. Anything else is refused whole.
        for target, data in copies:
            if target.exists() and target.read_bytes() != data:
                raise StoreError(f"{target} already holds a different input; nothing was changed")
        for target, data in copies:
            # A copy: a finished turn's directory is never changed.
            if not target.exists():
                _publish(target, data)
        if new_session:
            agent["renew"] = True
        agent.update(status="idle", blocked=None)
        write_agent(campaign, agent)
        return agent


def renew(campaign, name):
    """Ask that the agent's next turn start a fresh session built from its records."""
    with agent_lock(campaign, name):
        agent = read_agent(campaign, name)
        if not agent["session"]:
            raise StoreError(f"agent {name} has no session to renew")
        agent["renew"] = True
        write_agent(campaign, agent)
        return agent


def ledger(campaign, name):
    return agent_directory(campaign, name) / "ledger.md"


def note(campaign, name, text):
    """Add a dated entry to an agent's ledger: what was decided and why, kept across sessions."""
    if not text.strip():
        raise StoreError("the note is empty")
    with agent_lock(campaign, name):
        with open(ledger(campaign, name), "a", encoding="utf-8", newline="\n") as file:
            file.write(f"## {now()}\n\n{text.strip()}\n\n")


def release(campaign, name):
    """Clear a blocked agent without delivering its unfinished input again.

    Input queued since the turn began stays queued.
    """
    with agent_lock(campaign, name):
        agent = _blocked(campaign, name)
        # A retry that was cut short may already have queued some of it.
        for target, _data in _unfinished(campaign, agent):
            target.unlink(missing_ok=True)
        agent.update(status="idle", blocked=None)
        write_agent(campaign, agent)
        return agent
