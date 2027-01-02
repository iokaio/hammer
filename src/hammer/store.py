"""Campaigns on disk: the hammer home, state files, agents, inboxes, roles and profiles.

Everything a campaign knows is in its directory, so an engine can stop at any
point and another can continue from the files. State files are JSON that names
its own format and version and is replaced whole; a file hammer does not
recognize is refused and left as it is.
"""

import contextlib
import copy
import json
import math
import os
import re
import stat
import sys
import threading
import time
import tomllib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import providers

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

HOME_VARIABLE = "HAMMER_HOME"
NAME_LIMIT = 64
# The folder that holds everything hammer keeps: configuration, campaigns and their records.
DATA_FOLDER = ".hammer"
VERSION = 1
CAMPAIGN_FORMAT = "hammer campaign"
AGENT_FORMAT = "hammer agent"
STOP_FORMAT = "hammer stop request"
DEFAULT_TIME_LIMIT_MINUTES = 120.0
DEFAULT_CONCURRENCY = 4
DEFAULT_ALLOW_ALL_TOOLS = True
DEFAULT_RENEW_AFTER_TURNS = 40
DEFAULT_RENEW_AFTER_COMPACTIONS = 3
DEFAULT_AGENT_MESSAGE_LIMIT = 30
PROFILE_KEYS = ("provider", "model", "effort")
STATUSES = ("idle", "running", "blocked")
# The roles of the working method. Each of the first three is set once; a
# peer writer and a peer reviewer are set together as a named pair set.
# hammer's own agent, which it asks how to read a request that does not fit its rules: the q is for
# question. Its name and its role are both this word, and no other agent may have either.
SYS = "sys-q"
# What the page, the messages and the documents call it. Commands and files use its name.
SYSQ = "SysQ"
ROLES = ("coordinator", "coordinator-reviewer", "troubleshooter", SYS)
PAIR_ROLES = {"peer-writer": "writer", "peer-reviewer": "reviewer"}
ALL_ROLES = (*ROLES, *PAIR_ROLES)
# The roles an agent the operator adds may have.
AGENT_ROLES = tuple(role for role in ALL_ROLES if role != SYS)
# What hammer does with a request it cannot read by its rules: refuse it, ask sys-q and
# wait for the operator to apply its reading, or ask sys-q and apply what passes the rules.
DECISIONS = ("off", "suggest", "apply")
DEFAULT_DECISIONS = "apply"
DEFAULT_SET = "default"
VALUE_LIMIT = 200

_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_ORDINAL = re.compile(r"\d{3,}")
_REPLACE_ATTEMPTS = 40
_REPLACE_PAUSE_SECONDS = 0.05
_GUARD_SECONDS = 30.0
_GUARD_PAUSE_SECONDS = 0.02
_TABLE_HEADER = re.compile(r"\s*\[([^\[\]]+)\]\s*(?:#.*)?")
_PROFILE_NAME = re.compile(r"[A-Za-z0-9_-]+")


class StoreError(ValueError):
    """A campaign, agent, profile or state file cannot be used as asked.

    ``hint`` is the command that puts it right, where one command does.
    """

    def __init__(self, message, hint=None):
        super().__init__(message)
        self.hint = hint


class Busy(StoreError):
    """Another hammer process held a lock for longer than this one waits. Nothing was changed."""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def program_directory(module_file=None):
    """Return the folder the program was copied to.

    That is the folder that holds ``hammer.pyz``, or the folder that holds
    the ``hammer`` package; for a copy of the source tree, the folder that
    holds ``src``.
    """
    package = Path(os.path.abspath(module_file or __file__)).parent
    for candidate in (package, *package.parents):
        if candidate.is_file():
            return candidate.parent  # The single-file build: its modules are inside the file.
    folder = package.parent
    if folder.name == "src" and (folder.parent / "pyproject.toml").is_file():
        return folder.parent
    return folder


def home(environ=None, module_file=None):
    """Return the hammer home: ``HAMMER_HOME`` when set, else ``.hammer`` in the folder the program was copied to.

    Kept beside the program, the data moves when the folder is copied to
    another machine and goes when the folder is removed. Only a hammer
    installed into Python's own package folder keeps it in ``~/.hammer``.
    """
    environ = os.environ if environ is None else environ
    # Absolute, because an agent reads its brief from another working directory.
    if environ.get(HOME_VARIABLE):
        return Path(os.path.abspath(environ[HOME_VARIABLE]))
    folder = program_directory(module_file)
    if any(part in ("site-packages", "dist-packages") for part in folder.parts):
        return Path.home() / DATA_FOLDER
    return folder / DATA_FOLDER


def check_name(kind, name):
    if not _NAME.fullmatch(name) or len(name) > NAME_LIMIT:
        raise StoreError(f"{kind} name {name!r} must be lower-case words joined by single hyphens, at most {NAME_LIMIT} characters")


def is_system(agent):
    """True for hammer's own agent. An agent named sys-q in a campaign made before the name was kept is the operator's."""
    return agent["name"] == SYS and agent.get("role") == SYS


def check_agent_name(name):
    """Refuse a name no agent of the operator's may have."""
    check_name("agent", name)
    if name == SYS:
        raise StoreError(f"the name {SYS} is kept for hammer's own agent, {SYSQ}, which reads the requests hammer cannot read by its rules; choose another name")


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
    temporary = _temporary(path)
    temporary.write_text(json.dumps({"format": kind, "version": VERSION, **data}, indent=2) + "\n", encoding="utf-8")
    _retrying(lambda: os.replace(temporary, path))


def try_remove(path):
    """Remove a file that may safely be left behind. Return whether it is gone."""
    try:
        _retrying(lambda: path.unlink(missing_ok=True))
    except OSError:
        return False
    return True


def _temporary(path):
    """Return where a file is written before it takes its name: a name no other process or thread of hammer uses."""
    return path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")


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
def _held(path, what):
    """Hold a guard file's lock, waiting a while for another hammer process to let go of it."""
    deadline = time.monotonic() + _GUARD_SECONDS
    while True:
        handle = take_guard(path)
        if handle is not None:
            break
        if time.monotonic() >= deadline:
            raise Busy(f"{what} is being changed by another hammer process; nothing was changed, try again")
        time.sleep(_GUARD_PAUSE_SECONDS)
    try:
        yield
    finally:
        drop_guard(handle)


@contextlib.contextmanager
def agent_lock(campaign, name):
    """Hold one agent's files, so that two hammer processes never change them at once.

    Every change to an agent's state file or inbox happens inside this. It is
    not re-entrant: code that holds it calls nothing that takes it.
    """
    read_agent(campaign, name)
    with _held(agent_directory(campaign, name) / "agent.guard", f"agent {name}"):
        yield


def _publish(path, data):
    """Put a finished file in place under its final name; a reader never sees part of it."""
    temporary = _temporary(path)
    temporary.write_bytes(data)
    _retrying(lambda: os.replace(temporary, path))


publish = _publish


def _claim(directory, state, taken):
    """Refuse to make something whose directory is in use. Call it while holding the guard of everything of its kind.

    A directory with no state file and no file of any kind inside it was
    left by a creation that was stopped before it wrote one. It is used, so
    that its name is not lost for good.
    """
    if (directory / state).exists() or (directory.exists() and any(entry.is_file() for entry in directory.rglob("*"))):
        raise StoreError(taken)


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
    # How many inputs hammer queues because an agent asked, before the rest wait for the operator.
    agent_message_limit: int = DEFAULT_AGENT_MESSAGE_LIMIT
    # What hammer does with a request it cannot read by its rules: one of DECISIONS.
    decisions: str = DEFAULT_DECISIONS
    # Whether agents get hammer's tools, where their AI tool supports them, or request blocks only.
    agent_tools: str = "on"

    @property
    def directory(self):
        return self.home / "campaigns" / self.name


@dataclass(frozen=True)
class Profile:
    """A choice of tool, with an optional model and effort of its own.

    It is what a turn asks for, whether it came from a role or from a named
    profile. One that names no model uses the one set for its tool under
    ``[models]``.
    """

    name: str
    provider: str
    model: str | None = None
    effort: str | None = None


@dataclass
class Configuration:
    """What one configuration file says, or what several say together."""

    default_provider: str | None = None
    models: dict = field(default_factory=dict)
    profiles: dict = field(default_factory=dict)
    # role -> the keys it sets; pair set -> {"writer": keys, "reviewer": keys}.
    roles: dict = field(default_factory=dict)
    pairs: dict = field(default_factory=dict)


def create_campaign(
    home_directory,
    name,
    workspace,
    time_limit_minutes=DEFAULT_TIME_LIMIT_MINUTES,
    concurrency=DEFAULT_CONCURRENCY,
    allow_all_tools=DEFAULT_ALLOW_ALL_TOOLS,
    renew_after_turns=DEFAULT_RENEW_AFTER_TURNS,
    renew_after_compactions=DEFAULT_RENEW_AFTER_COMPACTIONS,
    agent_message_limit=DEFAULT_AGENT_MESSAGE_LIMIT,
    decisions=DEFAULT_DECISIONS,
    agent_tools="on",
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
    if agent_message_limit < 0:
        raise StoreError("the limit on messages between agents cannot be less than 0")
    if decisions not in DECISIONS:
        raise StoreError(f"what {SYSQ} does with an unclear request must be one of: {', '.join(DECISIONS)}")
    if agent_tools not in ("on", "off"):
        raise StoreError("agent tools must be on or off")
    campaign = Campaign(
        Path(os.path.abspath(home_directory)),
        name,
        str(workspace),
        time_limit_minutes * 60,
        concurrency,
        allow_all_tools,
        renew_after_turns,
        renew_after_compactions,
        agent_message_limit,
        decisions,
        agent_tools,
    )
    campaign.home.mkdir(parents=True, exist_ok=True)
    with _held(campaign.home / "campaigns.guard", f"the campaigns of {campaign.home}"):
        _claim(campaign.directory, "campaign.json", f"a campaign named {name} already exists in {campaign.home}")
        (campaign.directory / "agents").mkdir(parents=True, exist_ok=True)
        _write_campaign(campaign, name, concurrency, allow_all_tools, renew_after_turns, renew_after_compactions, agent_message_limit, decisions)
    return campaign


def _write_campaign(campaign, name, concurrency, allow_all_tools, renew_after_turns, renew_after_compactions, agent_message_limit, decisions):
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
                "agent_message_limit": agent_message_limit,
                "decisions": decisions,
                "agent_tools": campaign.agent_tools,
            },
        },
    )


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


def suggest_name(directory, taken=()):
    """Return a campaign name made from a directory's name that no campaign has yet."""
    base = re.sub(r"[^a-z0-9]+", "-", Path(directory).name.lower()).strip("-") or "work"
    name, count = base[:NAME_LIMIT].strip("-"), 1
    while name in taken:
        count += 1
        suffix = f"-{count}"
        name = base[: NAME_LIMIT - len(suffix)].strip("-") + suffix
    return name


def place(directory):
    """Return a directory as campaigns are matched by it: links followed, and case as the system compares it.

    A campaign records its workspace with links followed, so a directory
    reached through a link or a junction is the same place as its target.
    """
    return os.path.normcase(os.path.realpath(directory))


def campaign_for(home_directory, directory):
    """Return the names of the campaigns whose workspace is this directory."""
    wanted = place(directory)
    found = []
    for name in campaigns(home_directory):
        try:
            if place(open_campaign(home_directory, name).workspace) == wanted:
                found.append(name)
        except StoreError:
            continue
    return found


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
        # Only a new campaign defaults to full access. Never grant it to an older record by omission.
        _setting(path, settings, "allow_all_tools", lambda value: type(value) is bool, "true or false", default=False),
        # A campaign made before sessions were renewed has neither of these.
        _setting(path, settings, "renew_after_turns", _whole, "a whole number of at least 1", DEFAULT_RENEW_AFTER_TURNS),
        _setting(path, settings, "renew_after_compactions", _whole, "a whole number of at least 1", DEFAULT_RENEW_AFTER_COMPACTIONS),
        # A campaign made before agents could ask hammer for things has no limit of its own.
        _setting(path, settings, "agent_message_limit", lambda value: type(value) is int and value >= 0, "a whole number of at least 0", DEFAULT_AGENT_MESSAGE_LIMIT),
        # A campaign made before hammer had an agent of its own has no setting for it.
        _setting(path, settings, "decisions", lambda value: value in DECISIONS, f"one of {', '.join(DECISIONS)}", DEFAULT_DECISIONS),
        _setting(path, settings, "agent_tools", lambda value: value in ("on", "off"), "on or off", "on"),
    )


def change_campaign(campaign, **settings):
    """Change settings of a campaign that exists, and return the campaign as it now is.

    An engine that is running reads them again at each turn.
    """
    accepted = {
        "allow_all_tools": lambda value: type(value) is bool,
        "agent_message_limit": lambda value: type(value) is int and value >= 0,
        "decisions": lambda value: value in DECISIONS,
        "agent_tools": lambda value: value in ("on", "off"),
    }
    for key, value in settings.items():
        if key not in accepted or not accepted[key](value):
            raise StoreError(f"{key} cannot be set to {value!r} for a campaign")
    path = campaign.directory / "campaign.json"
    with _held(campaign.directory / "campaign.guard", f"campaign {campaign.name}"):
        data = read_state(path, CAMPAIGN_FORMAT)
        data["settings"] = {**data.get("settings", {}), **settings}
        write_state(path, CAMPAIGN_FORMAT, {key: value for key, value in data.items() if key not in ("format", "version")})
    return open_campaign(campaign.home, campaign.name)


@contextlib.contextmanager
def requests_lock(campaign):
    """Hold the campaign's requests and tasks, so that an engine and a command never change them at once.

    Not re-entrant. What holds it may take an agent's lock; nothing that
    holds an agent's lock takes this.
    """
    with _held(campaign.directory / "requests.guard", f"the requests of campaign {campaign.name}"):
        yield


def campaigns(home_directory):
    """Return the names of the campaigns in a hammer home, sorted."""
    root = Path(home_directory) / "campaigns"
    return sorted(entry.name for entry in root.iterdir() if (entry / "campaign.json").exists()) if root.is_dir() else []


def _value_problem(value):
    """Return what is wrong with a configuration value, or None. The same rule applies to a value read and a value to write."""
    if not isinstance(value, str) or not value.strip():
        return "must be a non-empty string"
    if value != value.strip():
        return "must have no space before or after it"
    if len(value) > VALUE_LIMIT or any(ord(character) < 32 or ord(character) == 127 for character in value):
        return f"must be at most {VALUE_LIMIT} characters on one line"
    return None


def _text(path, key, value):
    problem = _value_problem(value)
    if problem:
        raise StoreError(f"{path}: {key} {problem}")
    return value


def _known_provider(path, key, value):
    known = [item.key for item in providers.PROVIDERS]
    if value not in known:
        raise StoreError(f"{path}: {key} is {value!r}; known providers: {', '.join(known)}")


def _read_toml(path):
    """Return a configuration file's tables as written; a file that is not there holds nothing."""
    path = Path(path)
    if not path.exists():
        return {}
    try:
        return tomllib.loads(path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise StoreError(f"{path} cannot be read as TOML: {exc}") from exc


def _choice(path, where, table):
    """Return the keys one role or profile sets, refusing any that is not a tool, a model or an effort."""
    if not isinstance(table, dict):
        raise StoreError(f"{path}: {where} must be a table")
    for key, value in table.items():
        if key not in PROFILE_KEYS:
            raise StoreError(f"{path}: unknown key {where}.{key}")
        _text(path, f"{where}.{key}", value)
    if "provider" in table:
        _known_provider(path, f"{where}.provider", table["provider"])
    return dict(table)


def _checked(path, data):
    """Return the Configuration these tables describe, or raise naming the file and key."""
    for key in data:
        if key not in ("defaults", "models", "profiles", "roles", "pairs"):
            raise StoreError(f"{path}: unknown key {key}")
    for key in ("defaults", "models", "profiles", "roles", "pairs"):
        if not isinstance(data.get(key, {}), dict):
            raise StoreError(f"{path}: {key} must be a table")
    found = Configuration()
    for key, value in data.get("defaults", {}).items():
        if key != "provider":
            raise StoreError(f"{path}: unknown key defaults.{key}")
        _known_provider(path, "defaults.provider", value)
        found.default_provider = value
    for key, value in data.get("models", {}).items():
        _known_provider(path, f"models.{key}", key)
        found.models[key] = _text(path, f"models.{key}", value)
    for name, table in data.get("profiles", {}).items():
        chosen = _choice(path, f"profiles.{name}", table)
        if "provider" not in chosen:
            raise StoreError(f"{path}: profiles.{name}.provider is missing")
        found.profiles[name] = Profile(name, chosen["provider"], chosen.get("model"), chosen.get("effort"))
    for role, table in data.get("roles", {}).items():
        if role in PAIR_ROLES:
            raise StoreError(f"{path}: {role} is set for a pair set, under [pairs.NAME.{PAIR_ROLES[role]}], not under roles")
        if role not in ROLES:
            raise StoreError(f"{path}: roles.{role} is not a role; the roles set here are: {', '.join(ROLES)}")
        found.roles[role] = _choice(path, f"roles.{role}", table)
    for name, members in data.get("pairs", {}).items():
        if not _NAME.fullmatch(name) or len(name) > NAME_LIMIT:
            raise StoreError(f"{path}: pair set name {name!r} must be lower-case words joined by single hyphens")
        if not isinstance(members, dict):
            raise StoreError(f"{path}: pairs.{name} must be a table")
        found.pairs[name] = {member: {} for member in PAIR_ROLES.values()}
        for member, table in members.items():
            if member not in PAIR_ROLES.values():
                raise StoreError(f"{path}: pairs.{name}.{member} is not a member of a pair; the members are: {', '.join(PAIR_ROLES.values())}")
            found.pairs[name][member] = _choice(path, f"pairs.{name}.{member}", table)
    return found


def configuration_files(home_directory, campaign=None):
    """Return the configuration files that apply, the later one winning."""
    files = [Path(home_directory) / "config.toml"]
    if campaign is not None:
        files.append(campaign.directory / "config.toml")
    return files


def configuration(files):
    """Return what these files say together.

    A later file's default tool, model for a tool, or profile of a name
    replaces an earlier one. For a role or a member of a pair set, a later
    file replaces only the keys it sets itself.
    """
    merged = Configuration()
    for path in files:
        found = _checked(path, _read_toml(path))
        merged.default_provider = found.default_provider or merged.default_provider
        merged.models.update(found.models)
        merged.profiles.update(found.profiles)
        for role, chosen in found.roles.items():
            merged.roles.setdefault(role, {}).update(chosen)
        for name, members in found.pairs.items():
            for member, chosen in members.items():
                merged.pairs.setdefault(name, {member: {} for member in PAIR_ROLES.values()})[member].update(chosen)
    return merged


def read_configuration(files):
    """Return (models, profiles) from these files."""
    found = configuration(files)
    return found.models, found.profiles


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


def role_label(role, set_name=None):
    return f"{role} of pair set {set_name or DEFAULT_SET}" if role in PAIR_ROLES else role


def role_table(role, set_name=None):
    """Return the name of the configuration table that sets a role."""
    return f"pairs.{set_name or DEFAULT_SET}.{PAIR_ROLES[role]}" if role in PAIR_ROLES else f"roles.{role}"


def check_role(role, set_name=None, system=False):
    """Refuse a role that does not exist, and hammer's own role for anything but hammer's own agent."""
    if role == SYS and not system:
        raise StoreError(f"the role {SYS} is for hammer's own agent, {SYSQ}, which hammer adds itself; the roles are: {', '.join(AGENT_ROLES)}")
    if role not in ALL_ROLES:
        raise StoreError(f"unknown role {role!r}; the roles are: {', '.join(AGENT_ROLES)}")
    if role in PAIR_ROLES:
        check_name("pair set", set_name or DEFAULT_SET)
    elif set_name:
        raise StoreError(f"role {role} belongs to no pair set; only {' and '.join(PAIR_ROLES)} do")


def role_slots(found):
    """Return every (role, pair set) a configuration can settle: the single roles, then each pair set's two."""
    sets = [DEFAULT_SET, *sorted(name for name in found.pairs if name != DEFAULT_SET)]
    return [(role, None) for role in ROLES] + [(role, name) for name in sets for role in PAIR_ROLES]


def settle_role(files, role, set_name=None):
    """Return what a role's turns ask for.

    The tool is the role's own, else the default tool. The model is the
    role's own, else the one set for that tool. Where neither is set the role
    is refused: hammer never picks a tool or a model itself.
    """
    check_role(role, set_name, system=True)
    found = configuration(files)
    places = " or ".join(str(path) for path in files)
    label, where = role_label(role, set_name), role_table(role, set_name)
    if role in PAIR_ROLES:
        set_name = set_name or DEFAULT_SET
        if set_name != DEFAULT_SET and set_name not in found.pairs:
            raise StoreError(f"no pair set named {set_name}; pair sets defined: {', '.join(sorted({DEFAULT_SET, *found.pairs}))}")
        chosen = found.pairs.get(set_name, {}).get(PAIR_ROLES[role], {})
    else:
        chosen = found.roles.get(role, {})
    provider = chosen.get("provider") or found.default_provider
    if not provider:
        raise StoreError(
            f"no tool is set for {label}: set {where}.provider or defaults.provider in {places}",
            hint=f"hammer config set defaults.provider TOOL   (TOOL is one of: {', '.join(item.key for item in providers.PROVIDERS)})",
        )
    model = chosen.get("model") or found.models.get(provider)
    if not model:
        raise StoreError(
            f"no model is set for {label}: set {where}.model or models.{provider} in {places}",
            hint=f"hammer config set models.{provider} MODEL   (hammer models {provider} lists names to choose from)",
        )
    return Profile(label, provider, model, chosen.get("effort"))


def profiles(campaign):
    """Return a campaign's profiles as written."""
    return read_configuration(configuration_files(campaign.home, campaign))[1]


def profile(campaign, name):
    return settle(configuration_files(campaign.home, campaign), name)


def assigned(agent):
    """Return how an agent's tool and model are chosen, in words: its role, or its profile."""
    if agent.get("role"):
        return role_label(agent["role"], agent.get("set"))
    return f"profile {agent['profile']}"


def assignment(campaign, agent):
    """Return what an agent's next turn asks for, from its role or else its profile, as the files say now."""
    files = configuration_files(campaign.home, campaign)
    if agent.get("role"):
        return settle_role(files, agent["role"], agent.get("set"))
    return settle(files, agent["profile"])


def configuration_template():
    """Return the text of a new configuration file, with every tool and role listed and nothing chosen."""
    tools = [item.key for item in providers.PROVIDERS]
    lines = [
        "# hammer configuration. A line that starts with # is a comment.",
        "#",
        "# To set something, remove the # in front of its line and put the value",
        "# between the quotes. The same can be done with `hammer config set` and",
        "# from the Roles and models panel of `hammer view`; both keep the comments.",
        "# `hammer models TOOL` lists names to choose from; any other the tool accepts works.",
        "# Write a model's name the way the tool's own model option accepts it.",
        "",
        "# The tool a role uses when it names none: " + ", ".join(tools) + ".",
        "[defaults]",
        '# provider = ""',
        "",
        "# The model hammer asks each tool for when a role or profile names none.",
        "[models]",
        *(f'# {key} = ""' for key in tools),
        "",
        "# Each role may name its own tool, model and reasoning effort. What a role",
        "# leaves out comes from [defaults] and [models], so with one tool installed",
        "# the roles differ only in the model each one sets.",
    ]
    for role in ROLES:
        if role == SYS:
            lines += ["", f"# {SYS} is {SYSQ}, hammer's own agent. hammer asks it how to read a request that does not", "# fit its rules. A small, fast model is enough for it."]
        lines += [*([] if role == SYS else [""]), f"[roles.{role}]", *(f'# {key} = ""' for key in PROFILE_KEYS)]
    lines += [
        "",
        "# A peer writer and a peer reviewer are set together as a pair set. The set",
        "# named default is used when an agent names no set. Add more sets under",
        "# other names, for example [pairs.planning.writer].",
    ]
    for member in PAIR_ROLES.values():
        lines += ["", f"[pairs.{DEFAULT_SET}.{member}]", *(f'# {key} = ""' for key in PROFILE_KEYS)]
    lines += [
        "",
        "# A profile is a named choice for an agent that has none of the roles above.",
        "#",
        "# [profiles.extra]",
        '# provider = "copilot"',
        '# model = ""',
        '# effort = "high"',
        "",
    ]
    return "\n".join(lines)


def create_configuration(home_directory):
    """Write a new configuration file in the hammer home; an existing one is never replaced."""
    path = Path(home_directory) / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    # The guard that a change to the file takes, so a file made by
    # `hammer config set` at the same moment is never replaced.
    with _held(_configuration_guard(path), str(path)):
        if path.exists():
            raise StoreError(f"{path} already exists; it was left unchanged")
        _publish(path, configuration_template().encode("utf-8"))
    return path


def _configuration_guard(path):
    return path.with_name(path.name + ".guard")


def check_setting(key, value):
    """Refuse a key that is not a setting of the configuration, or a value it cannot hold. ``None`` removes the key."""
    parts = key.split(".")
    tools = [item.key for item in providers.PROVIDERS]
    known = (
        parts == ["defaults", "provider"]
        or (len(parts) == 2 and parts[0] == "models" and parts[1] in tools)
        or (len(parts) == 3 and parts[0] == "roles" and parts[1] in ROLES and parts[2] in PROFILE_KEYS)
        or (len(parts) == 3 and parts[0] == "profiles" and _PROFILE_NAME.fullmatch(parts[1]) and parts[2] in PROFILE_KEYS)
        or (
            len(parts) == 4
            and parts[0] == "pairs"
            and _NAME.fullmatch(parts[1])
            and len(parts[1]) <= NAME_LIMIT
            and parts[2] in PAIR_ROLES.values()
            and parts[3] in PROFILE_KEYS
        )
    )
    if not known:
        raise StoreError(
            f"{key} is not a setting; the settings are defaults.provider, models.TOOL, roles.ROLE.KEY, pairs.SET.writer.KEY, "
            f"pairs.SET.reviewer.KEY and profiles.NAME.KEY, where TOOL is one of {', '.join(tools)}, ROLE is one of {', '.join(ROLES)} "
            f"and KEY is one of {', '.join(PROFILE_KEYS)}"
        )
    if value is None:
        return
    problem = _value_problem(value)
    if problem:
        raise StoreError(f"{key} {problem}; remove the setting to leave it unset")
    if parts[-1] == "provider" and value not in tools:
        raise StoreError(f"{key} is {value!r}; known providers: {', '.join(tools)}")


def _table_named(line):
    """Return the table a line opens, or None when it opens none."""
    found = _TABLE_HEADER.fullmatch(line)
    return ".".join(part.strip() for part in found.group(1).split(".")) if found else None


class _CannotEdit(Exception):
    """A line is written in a form hammer does not rewrite."""


def _value_end(text):
    """Return where the one-line string that starts ``text`` ends, or None when it is not one."""
    if text.startswith(('"' * 3, "'" * 3)):
        return None
    if text.startswith('"'):
        index = 1
        while index < len(text):
            if text[index] == "\\":
                index += 2
            elif text[index] == '"':
                return index + 1
            else:
                index += 1
        return None
    if text.startswith("'"):
        end = text.find("'", 1)
        return end + 1 if end > 0 else None
    return None


def _edit(lines, table, name, value):
    """Set or remove one key of one table in a configuration file's lines, leaving every other line as it is.

    ``lines`` is the file split at each line feed, so a line of a file with
    Windows line endings still ends in a carriage return and keeps it. A key
    that is there has its value rewritten in place, and a comment after the
    value stays. A key that is not there takes the place of the line
    ``# key = ""`` that the template has for it, or goes after the table's
    last key. A table that is not there is added at the end. Raises
    ``_CannotEdit`` for a value written in a form this does not rewrite.
    """
    quoted = None if value is None else json.dumps(value, ensure_ascii=False)
    start = next((index for index, line in enumerate(lines) if _table_named(line) == table), None)
    if start is None:
        if quoted is None:
            return
        end_of_line = "\r" if any(line.endswith("\r") for line in lines) else ""
        if lines and lines[-1] == "":
            lines.pop()  # The empty piece after the file's last line feed.
        if lines and lines[-1].strip():
            lines.append(end_of_line)
        lines += [f"[{table}]{end_of_line}", f"{name} = {quoted}{end_of_line}", ""]
        return
    end = next((index for index in range(start + 1, len(lines)) if lines[index].lstrip().startswith("[")), len(lines))
    live = re.compile(rf"(\s*{re.escape(name)}[ \t]*=[ \t]*)(.*?)(\r?)")
    at = next((index for index in range(start + 1, end) if live.fullmatch(lines[index])), None)
    if at is not None:
        if quoted is None:
            del lines[at]
            return
        before, written, end_of_line = live.fullmatch(lines[at]).groups()
        stop = _value_end(written)
        if stop is None or not re.fullmatch(r"[ \t]*(#.*)?", written[stop:]):
            raise _CannotEdit
        lines[at] = before + quoted + written[stop:] + end_of_line
        return
    if quoted is None:
        return
    # A commented-out table further down has commented-out keys of its own.
    own = next((index for index in range(start + 1, end) if re.match(r"\s*#\s*\[", lines[index])), end)
    spare = re.compile(rf'([ \t]*)#[ \t]*{re.escape(name)}[ \t]*=[ \t]*""[ \t]*(\r?)')
    at = next((index for index in range(start + 1, own) if spare.fullmatch(lines[index])), None)
    if at is not None:
        indent, end_of_line = spare.fullmatch(lines[at]).groups()
        lines[at] = f"{indent}{name} = {quoted}{end_of_line}"
        return
    last = max(index for index in range(start, own) if lines[index].strip() and not lines[index].lstrip().startswith("#"))
    lines.insert(last + 1, f"{name} = {quoted}{chr(13) if lines[start].endswith(chr(13)) else ''}")
    if last + 2 == len(lines):
        # The key went after a last line that had no line feed of its own.
        lines.append("")


def _written(data, key):
    """Return the value a parsed configuration file gives a dotted key, or None."""
    for part in key.split("."):
        data = data.get(part) if isinstance(data, dict) else None
    return data if isinstance(data, str) else None


def set_values(path, changes, seen=None):
    """Set keys in one configuration file, or remove those given as None, and keep the rest of the file as written.

    The file is edited as text so the operator's comments, spacing and line
    endings survive. The edited text is then read back: unless it says
    exactly what the file said before plus these changes, and is a
    configuration hammer accepts, nothing is written. A change that changes
    nothing writes nothing.

    ``seen`` maps keys to the values the caller last read. When the file no
    longer holds one of them, someone else changed it meanwhile and nothing
    is written.
    """
    path = Path(path)
    for key, value in changes.items():
        check_setting(key, value)
    if not path.exists() and all(value is None for value in changes.values()):
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    with _held(_configuration_guard(path), str(path)):
        try:
            original = path.read_bytes() if path.exists() else b""
            raw = original.decode("utf-8")
            before = tomllib.loads(raw)
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            raise StoreError(f"{path} cannot be read as TOML: {exc}") from exc
        _checked(path, before)
        for key, value in (seen or {}).items():
            now_there = _written(before, key)
            if now_there != value:
                raise StoreError(
                    f"{key} in {path} is now {'not set' if now_there is None else repr(now_there)}, changed since it was read here; "
                    "nothing was saved. Look at the values as they are now and make the change again"
                )
        expected = copy.deepcopy(before)
        lines = raw.split("\n")
        try:
            for key, value in changes.items():
                *tables, name = key.split(".")
                node = expected
                for part in tables:
                    node = node.setdefault(part, {}) if value is not None else node.get(part, {})
                if value is None:
                    node.pop(name, None)
                else:
                    node[name] = value
                _edit(lines, ".".join(tables), name, value)
            text = "\n".join(lines)
            after = tomllib.loads(text)
        except (_CannotEdit, tomllib.TOMLDecodeError):
            after = None
        if after != expected:
            raise StoreError(
                f"{path} is written in a way hammer cannot change safely; change {', '.join(changes)} there in a text editor. The file was left unchanged"
            )
        if after == before:
            return path
        _checked(path, after)
        if (path.read_bytes() if path.exists() else b"") != original:
            raise StoreError(f"{path} was changed by another program while hammer was changing it; nothing was written, try again")
        _publish(path, text.encode("utf-8"))
    return path


def agent_directory(campaign, name):
    return campaign.directory / "agents" / name


def add_agent(campaign, name, profile_name=None, role=None, set_name=None, system=False):
    """Add an agent that takes its tool and model from a role, or from a named profile.

    The role or profile must be usable now, so that a mistake is found here
    and not at the agent's first turn. ``system`` is for hammer's own agent,
    which alone has the name and the role ``sys-q``.
    """
    if system:
        if (name, role, profile_name) != (SYS, SYS, None):
            raise StoreError(f"hammer's own agent is named {SYS} and has the role {SYS}")
    else:
        check_agent_name(name)
    if bool(profile_name) == bool(role):
        raise StoreError("give the agent a role or a profile, not both")
    if role:
        check_role(role, set_name, system)
        set_name = (set_name or DEFAULT_SET) if role in PAIR_ROLES else None
        settle_role(configuration_files(campaign.home, campaign), role, set_name)
    else:
        if set_name:
            raise StoreError("a pair set goes with a peer role, not with a profile")
        profile(campaign, profile_name)
    directory = agent_directory(campaign, name)
    agent = {
        "name": name,
        # Exactly one of these two says where the agent's tool and model come from.
        "profile": profile_name or None,
        "role": role or None,
        "set": set_name,
        "session": None,
        # The tool that made the session, which no other tool can continue.
        "session_provider": None,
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
    # Two commands, or two requests of the page, may add an agent of one name at once: one of them is refused.
    with _held(campaign.directory / "agents.guard", f"the agents of campaign {campaign.name}"):
        _claim(directory, "agent.json", f"an agent named {name} already exists in campaign {campaign.name}")
        (directory / "inbox").mkdir(parents=True, exist_ok=True)
        (directory / "turns").mkdir(exist_ok=True)
        write_agent(campaign, agent)
    return agent


def _read_agent_file(path, name):
    """Return an agent's state, refusing a file whose content does not describe that agent."""
    data = read_state(path, AGENT_FORMAT)
    blocked, running, role = data.get("blocked"), data.get("running"), data.get("role")
    problems = [
        problem
        for wrong, problem in (
            (data.get("name") != name, f"name is {data.get('name')!r} where the directory is {name}"),
            (data.get("status") not in STATUSES, f"status is {data.get('status')!r}, not one of {', '.join(STATUSES)}"),
            (role is None and (not isinstance(data.get("profile"), str) or not data.get("profile")), "profile is not a name"),
            (role is not None and role not in ALL_ROLES, f"role is {role!r}, not one of {', '.join(ALL_ROLES)}"),
            (role is not None and data.get("profile") is not None, "it has both a role and a profile"),
            (data.get("set") is not None and (role not in PAIR_ROLES or not isinstance(data.get("set"), str) or not _NAME.fullmatch(data.get("set"))), "set does not name a pair set of a peer role"),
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


def has_agent(campaign, name):
    """True when the campaign has an agent of this name: a directory with no record in it is not one."""
    return (agent_directory(campaign, name) / "agent.json").exists()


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


def _measure(directory):
    """Return the bytes of the ordinary files under a folder and what could not be measured; never follow a link out."""
    total, problems = 0, []

    def failed(error):
        problems.append(str(error.filename or directory))

    for folder, names, files in os.walk(directory, onerror=failed, followlinks=False):
        for name in list(names):
            if os.path.islink(os.path.join(folder, name)) or os.path.isjunction(os.path.join(folder, name)):
                names.remove(name)
                problems.append(os.path.join(folder, name))
        for name in files:
            path = os.path.join(folder, name)
            try:
                status = os.lstat(path)
            except OSError:
                problems.append(path)
                continue
            if stat.S_ISREG(status.st_mode):
                total += status.st_size
            else:
                problems.append(path)
    return total, problems


def scratch_sizes(campaign):
    """Return the bytes kept in every turn's scratch folder. Turns made before scratch folders have none and are left out."""
    turns, total = [], 0
    for agent in agents(campaign):
        for number in turn_numbers(campaign, agent["name"]):
            path = turn_directory(campaign, agent["name"], number) / "scratch"
            if not path.is_dir():
                continue
            if path.is_symlink() or os.path.isjunction(path):
                size, problems = 0, [str(path)]
            else:
                size, problems = _measure(path)
            total += size
            turns.append({"agent": agent["name"], "turn": number, "path": str(path), "bytes": size, "unmeasured": problems})
    return {"bytes": total, "turns": turns}


def inbox(campaign, name):
    """Return the numbers of an agent's queued inputs, oldest first."""
    return _ordinals(agent_directory(campaign, name) / "inbox", ".md")


def turn_inputs(campaign, name, number):
    """Return the files of the input a turn took, in the order it was given them."""
    directory = turn_directory(campaign, name, number) / "input"
    return [directory / f"{ordinal(item)}.md" for item in _ordinals(directory, ".md")]


def _inputs_used(campaign, agent):
    """Return the highest input number the agent has been given."""
    known = agent.get("inputs")
    if type(known) is not int:
        # An agent made before the count was kept: find it once from the records.
        directory = agent_directory(campaign, agent["name"])
        known = max((number for turn in turn_numbers(campaign, agent["name"]) for number in _ordinals(directory / "turns" / ordinal(turn) / "input", ".md")), default=0)
    return max([known, *inbox(campaign, agent["name"])])


def queue(campaign, name, text, system=False):
    """Add one input to an agent's inbox and return its number. Only hammer itself gives its own agent input."""
    if not text.strip():
        raise StoreError("the input is empty")
    if name == SYS and not system and is_system(read_agent(campaign, name)):
        raise StoreError(
            f"{SYSQ} is hammer's own agent and takes its input from hammer alone",
            hint=f'hammer agent note {campaign.name} {SYS} "..."   (a note tells {SYSQ} how you want unclear requests read)',
        )
    with agent_lock(campaign, name):
        agent = read_agent(campaign, name)
        number = reserve_input(campaign, agent)
        put_input(campaign, name, number, text)
    return number


def reserve_input(campaign, agent, alone=False):
    """Spend a number before publication, under the agent lock. A stop can leave a gap but never reuse a number."""
    number = _inputs_used(campaign, agent) + 1
    agent["inputs"] = number
    if alone:
        agent["single_input"] = number
    write_agent(campaign, agent)
    return number


def put_input(campaign, name, number, text):
    """Publish a reserved input under the agent lock. Recovery can repeat this before the engine takes it."""
    path = agent_directory(campaign, name) / "inbox" / f"{ordinal(number)}.md"
    data = (text if text.endswith("\n") else text + "\n").encode("utf-8")
    if not path.exists():
        _publish(path, data)
    elif path.read_bytes() != data:
        raise StoreError(f"{path} already holds a different input")


def withdraw(campaign, name, number=None, *, before=None):
    """Take one queued input back before a turn is given it; return (number, text).

    Without a number, the input queued last is taken back. An input a turn
    has already taken is refused: the turn has it.
    """
    with agent_lock(campaign, name):
        read_agent(campaign, name)
        waiting = inbox(campaign, name)
        if not waiting:
            raise StoreError(f"nothing is queued for {name}; there is no input to take back")
        number = waiting[-1] if number is None else number
        if number not in waiting:
            raise StoreError(
                f"input {ordinal(number)} is not queued for {name}; queued now: {', '.join(ordinal(item) for item in waiting)}. "
                "An input a turn has taken cannot be taken back"
            )
        path = agent_directory(campaign, name) / "inbox" / f"{ordinal(number)}.md"
        text = path.read_text(encoding="utf-8", errors="replace")
        if before:
            before(number)
        _retrying(path.unlink)
    return number, text


def take_inbox(campaign, name, destination):
    """Move an agent's queued inputs into a turn's input directory; return [(number, text)].

    The caller holds the agent's lock.
    """
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    taken = []
    waiting = inbox(campaign, name)
    # A shared assignment went into an empty inbox. Its number also survives a retry.
    single = read_agent(campaign, name).get("single_input")
    if single in waiting:
        waiting = waiting[:waiting.index(single)] or [single]
    for number in waiting:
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


def _blocked(campaign, name, turn=None):
    """Return a blocked agent. ``turn`` is the turn the operator saw it blocked on; another turn by now is refused."""
    agent = read_agent(campaign, name)
    if agent["status"] != "blocked":
        raise StoreError(f"agent {name} is {status(campaign, agent)}, not blocked")
    if turn is not None and agent["blocked"]["turn"] != turn:
        raise StoreError(f"agent {name} is now blocked on turn {agent['blocked']['turn']}, not turn {turn}; nothing was changed")
    return agent


def _unfinished(campaign, agent):
    """Return [(inbox path, content)] for the input of the turn that blocked an agent."""
    source = turn_directory(campaign, agent["name"], agent["blocked"]["turn"]) / "input"
    box = agent_directory(campaign, agent["name"]) / "inbox"
    return [(box / f"{ordinal(number)}.md", (source / f"{ordinal(number)}.md").read_bytes()) for number in _ordinals(source, ".md")]


def retry(campaign, name, new_session=False, turn=None):
    """Queue a blocked agent's unfinished input again, to be delivered in a new turn."""
    with agent_lock(campaign, name):
        agent = _blocked(campaign, name, turn)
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


def stop_request(campaign, name):
    return agent_directory(campaign, name) / "stop.json"


def request_stop(campaign, name, turn=None):
    """Ask the engine to end the agent's running turn; return the turn's number.

    The request is a file the engine looks for on each pass. The turn ends as
    interrupted and the agent is blocked like any other interrupted agent.
    ``turn`` is the turn the operator meant: when another turn is running by
    now, nothing is stopped.
    """
    with agent_lock(campaign, name):
        agent = read_agent(campaign, name)
        if agent["status"] != "running" or not agent.get("running"):
            raise StoreError(f"agent {name} is {status(campaign, agent)}, not running; there is no turn to stop")
        number = agent["running"].get("turn")
        if turn is not None and turn != number:
            raise StoreError(f"turn {turn} of {name} has ended and turn {number} is running now; nothing was stopped")
        write_state(stop_request(campaign, name), STOP_FORMAT, {"turn": number, "requested": now()})
        return number


def stop_requested(campaign, name, number):
    """True when the operator asked for this turn of the agent to be stopped."""
    path = stop_request(campaign, name)
    if not path.exists():
        return False
    try:
        return read_state(path, STOP_FORMAT).get("turn") == number
    except StoreError:
        return False


def clear_stop(campaign, name):
    """Remove an agent's stop request once it is met; return whether it is gone.

    A request that cannot be removed now, because another program has the
    file open, does no harm: it names a turn that is over.
    """
    return try_remove(stop_request(campaign, name))


def ledger(campaign, name):
    return agent_directory(campaign, name) / "ledger.md"


def note(campaign, name, text):
    """Add a dated entry to an agent's ledger: what was decided and why, kept across sessions."""
    if not text.strip():
        raise StoreError("the note is empty")
    with agent_lock(campaign, name):
        with open(ledger(campaign, name), "a", encoding="utf-8", newline="\n") as file:
            file.write(f"## {now()}\n\n{text.strip()}\n\n")


def release(campaign, name, turn=None, *, before=None):
    """Clear a blocked agent without delivering its unfinished input again.

    Input queued since the turn began stays queued.
    """
    with agent_lock(campaign, name):
        agent = _blocked(campaign, name, turn)
        if before:
            before(agent["blocked"]["turn"])
        # A retry that was cut short may already have queued some of it.
        for target, _data in _unfinished(campaign, agent):
            target.unlink(missing_ok=True)
        agent.update(status="idle", blocked=None)
        write_agent(campaign, agent)
        return agent
