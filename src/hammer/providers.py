"""Discovery and capability probing of locally installed AI command-line tools.

Support is established by probing the installed executable, not by assuming
what a version number implies: a capability is present when the tool's own
help text documents it. A provider's baseline is the oldest version with
recorded evidence, used to tell the operator where they stand; it never gates
a run by itself.
"""

import json
import os
import re
import shutil
import subprocess
import threading
from dataclasses import dataclass, field

PROBE_TIMEOUT_SECONDS = 30
# Listing models is asked for while the operator waits at a question.
MODELS_TIMEOUT_SECONDS = 15
# No list a tool prints is offered beyond this many names.
MODELS_LIMIT = 60
_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")
_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}")


def flag(name):
    """Pattern for a long option documented at the start of a help line."""
    return r"(?m)^\s+(?:-\w, )?" + re.escape(name) + r"(?![\w-])"


def subcommand(name):
    """Pattern for a subcommand documented at the start of a help line."""
    return r"(?m)^\s+" + re.escape(name) + r"\s"


@dataclass(frozen=True)
class Provider:
    """One AI command-line tool hammer can look for."""

    key: str
    name: str
    executables: tuple[str, ...]
    help_args: tuple[str, ...] = ("--help",)
    # Further help texts by name, for a subcommand that documents its own
    # options. A capability named "<name>/<capability>" is looked for there.
    more_help: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # Capability name -> pattern its help text must match.
    capabilities: dict[str, str] = field(default_factory=dict)
    # Capabilities a headless turn cannot do without.
    required: tuple[str, ...] = ()
    # Oldest version with recorded evidence, or None when none is established.
    baseline: str | None = None
    # Environment applied to every invocation, probes included, so that the
    # version probed is the version that later runs turns.
    environment: dict[str, str] = field(default_factory=dict)
    # What has not been observed working for this provider, shown wherever
    # hammer calls it ready.
    unverified: str | None = None
    # Arguments that make the tool print the models it offers, or None when
    # it has no such command.
    models_args: tuple[str, ...] | None = None
    # Model names to suggest when the tool does not list its own, with the
    # version they were read from. They are suggestions and nothing more: a
    # turn asks for the model the operator set, whatever this holds.
    known_models: tuple[str, ...] = ()
    known_models_from: str | None = None
    # A command needing approval can end the whole headless turn before the agent can answer.
    approval_ends_turn: bool = False

    @property
    def executable(self):
        return self.executables[0]


# Claude Code's models by their full names: the current one of each kind, then
# the one before it. Each ran two turns through hammer on Claude Code 2.1.358
# and was reported back under the same name.
CLAUDE_MODELS = (
    "claude-fable-5-2",
    "claude-opus-5-6",
    "claude-sonnet-5-6",
    "claude-haiku-5-5",
    "claude-fable-5-1",
    "claude-opus-5-5",
    "claude-sonnet-5-5",
    "claude-haiku-4-5",
)

PROVIDERS = (
    Provider(
        "codex",
        "Codex",
        ("codex",),
        help_args=("exec", "--help"),
        # Resuming is a subcommand with a narrower option list of its own.
        more_help={"resume": ("exec", "resume", "--help")},
        capabilities={
            "json-output": flag("--json"),
            "model": flag("--model"),
            "effort": flag("--effort"),
            "working-directory": flag("--cd"),
            "approve-all": flag("--dangerously-bypass-approvals-and-sandbox"),
            "mcp": flag("--config"),
            "resume/mcp": flag("--config"),
            "add-directory": flag("--add-dir"),
            "skip-repository-check": flag("--skip-git-repo-check"),
            "resume": subcommand("resume"),
            "resume/json-output": flag("--json"),
            "resume/model": flag("--model"),
            "resume/effort": flag("--effort"),
            "resume/approve-all": flag("--dangerously-bypass-approvals-and-sandbox"),
            "resume/add-directory": flag("--add-dir"),
            "resume/skip-repository-check": flag("--skip-git-repo-check"),
        },
        required=("json-output", "resume", "resume/json-output"),
        baseline="0.180.0",
        models_args=("debug", "models"),
        known_models=("gpt-6.3-astra", "gpt-6.2-astra", "gpt-6.2-sol"),
        known_models_from="Codex 0.180.0",
    ),
    Provider(
        "copilot",
        "Copilot",
        ("copilot",),
        capabilities={
            "prompt": flag("--prompt"),
            "json-output": flag("--output-format"),
            "model": flag("--model"),
            "effort": flag("--reasoning-effort"),
            "session-id": flag("--session-id"),
            "resume": flag("--resume"),
            "allow-all-tools": flag("--allow-all-tools"),
            "allow-tool": flag("--allow-tool"),
            "mcp": flag("--additional-mcp-config"),
            "mcp-allow": flag("--allow-tool"),
            "no-ask-user": flag("--no-ask-user"),
            "add-directory": flag("--add-dir"),
        },
        required=("prompt", "json-output", "resume"),
        baseline="1.0.125",
        # Copilot may otherwise run a newer downloaded build than the one
        # installed. Older builds ignore the variable.
        environment={"COPILOT_AUTO_UPDATE": "false"},
        # Copilot has no command for its models; its help on configuration
        # lists the names the model setting takes.
        models_args=("help", "config"),
        known_models=(
            "claude-sonnet-5.5",
            "claude-sonnet-5",
            "claude-fable-5.2",
            "claude-fable-5.1",
            "claude-opus-5.5",
            "claude-opus-4.8",
            "claude-haiku-5.5",
            "claude-haiku-4.5",
            "gpt-6.2-sol",
            "gpt-6.2-astra",
            "gpt-6.1-sol",
            "gpt-6.1-terra",
            "mai-code-2",
            "mai-code-2-flash",
            "mai-code-1.1-flash",
            "gemini-4-neon",
            "gemini-4-hydrogen",
            "gemini-4-carbon",
            "grok-4.7",
            "grok-4.6",
        ),
        known_models_from="Copilot 1.0.125",
    ),
    Provider(
        "claude",
        "Claude",
        ("claude",),
        capabilities={
            "prompt": flag("--print"),
            "json-output": flag("--output-format"),
            "verbose": flag("--verbose"),
            "model": flag("--model"),
            "effort": flag("--effort"),
            "session-id": flag("--session-id"),
            "resume": flag("--resume"),
            "permission-mode": flag("--permission-mode"),
            "mcp": flag("--mcp-config"),
            "mcp-allow": flag("--allowedTools"),
            "add-directory": flag("--add-dir"),
        },
        required=("prompt", "json-output", "verbose", "resume"),
        baseline="2.1.358",
        # Claude Code prints no list of models. It also takes short names
        # such as "opus", but reports the full name, and a turn whose
        # reported model differs from the one asked for is blocked: so only
        # full names are suggested.
        known_models=CLAUDE_MODELS,
        known_models_from="Claude Code 2.1.358",
    ),
    Provider(
        "antigravity",
        "Antigravity",
        ("agy", "antigravity"),
        capabilities={
            "prompt": flag("--print"),
            "json-output": flag("--output-format"),
            "model": flag("--model"),
            "effort": flag("--effort"),
            "resume": flag("--conversation"),
            "mcp": flag("--settings"),
            "approve-all": flag("--dangerously-skip-permissions"),
            "add-directory": flag("--add-dir"),
        },
        required=("prompt", "json-output", "resume"),
        baseline="1.6.5",
        models_args=("models",),
        known_models=(
            "gemini-4-neon-high",
            "gemini-4-neon-medium",
            "gemini-4-neon-low",
            "gemini-4-carbon-high",
            "gemini-4-carbon-medium",
            "gemini-4-carbon-low",
            "claude-opus-5-5-high",
            "claude-sonnet-5-5-high",
        ),
        known_models_from="Antigravity 1.6.7",
    ),
    Provider(
        "grok",
        "Grok",
        ("grok",),
        capabilities={
            "prompt": flag("--single"),
            "json-output": flag("--output-format"),
            "model": flag("--model"),
            "effort": flag("--reasoning-effort"),
            "session-id": flag("--session-id"),
            "resume": flag("--resume"),
            "approve-all": flag("--always-approve"),
            "mcp": flag("--agent"),
            "mcp-allow": flag("--allow"),
            # No "add-directory": Grok's help documents --add-dir, but a
            # headless turn given it is refused before it starts. Observed on
            # 1.0.122: "additionalDirectories is not supported: a session
            # works only in its cwd". A turn reads its brief without it.
            "working-directory": flag("--cwd"),
        },
        required=("prompt", "json-output", "resume"),
        baseline="1.0.122",
        models_args=("models",),
        known_models=("grok-4.7", "grok-4.7-build-fast", "grok-4.6"),
        known_models_from="Grok 1.0.122",
        # On 1.0.122 even a directory listing that needed approval ended the turn with stopReason "cancelled".
        approval_ends_turn=True,
    ),
)


def provider(key):
    """Return the provider with this key, or raise ValueError naming the known ones."""
    for candidate in PROVIDERS:
        if candidate.key == key:
            return candidate
    known = ", ".join(item.key for item in PROVIDERS)
    raise ValueError(f"unknown provider {key!r}; known providers: {known}")


def locate(item):
    """Return the path of the provider's executable on PATH, or None."""
    for executable in item.executables:
        path = shutil.which(executable)
        if path:
            return path
    return None


def discover():
    return [(item, locate(item)) for item in PROVIDERS]


def parse_version(text):
    """Return the first ``major.minor.patch`` in the text as a tuple, or None."""
    match = _VERSION.search(text or "")
    return tuple(int(part) for part in match.groups()) if match else None


@dataclass(frozen=True)
class Probe:
    """What one installed executable reported about itself."""

    provider: Provider
    path: str | None = None
    version_text: str | None = None
    version: tuple[int, ...] | None = None
    capabilities: dict[str, bool] = field(default_factory=dict)
    problems: tuple[str, ...] = ()

    @property
    def missing(self):
        """Required capabilities the help text does not document."""
        return tuple(name for name in self.provider.required if not self.capabilities.get(name))

    @property
    def ready(self):
        """True when the executable answered and documents every required capability."""
        return bool(self.path) and not self.problems and not self.missing

    @property
    def standing(self):
        """Where the installed version stands against the provider's baseline."""
        if not self.path:
            return "not found"
        if self.version is None:
            return "version unknown"
        if not self.provider.baseline:
            return "no baseline recorded"
        if self.version < parse_version(self.provider.baseline):
            return f"older than baseline {self.provider.baseline}"
        return f"at or above baseline {self.provider.baseline}"


def _run(argv, environment, timeout=PROBE_TIMEOUT_SECONDS):
    """Run a probe command; return (output, problem)."""
    try:
        done = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            env={**os.environ, **environment},
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired:
        return "", f"{' '.join(argv[1:])} did not finish within {timeout} seconds"
    except OSError as exc:
        return "", f"{' '.join(argv[1:])} could not run: {exc}"
    if done.returncode != 0:
        return done.stdout + done.stderr, f"{' '.join(argv[1:])} exited with status {done.returncode}"
    # Some tools answer on stderr. Otherwise it may contain unrelated warnings.
    return (done.stdout if done.stdout.strip() else done.stderr), None


def probe(item, run=_run):
    """Ask the installed executable for its version and documented capabilities."""
    path = locate(item)
    if not path:
        return Probe(item)
    problems = []
    version_output, problem = run([path, "--version"], item.environment)
    if problem:
        problems.append(problem)
    helps = {}
    for name, arguments in (("", item.help_args), *item.more_help.items()):
        helps[name], problem = run([path, *arguments], item.environment)
        if problem:
            problems.append(problem)
    lines = version_output.strip().splitlines()
    version_text = next((line for line in lines if _VERSION.search(line)), lines[0] if lines else None)
    return Probe(
        item,
        path=path,
        version_text=version_text,
        version=parse_version(version_text),
        capabilities={
            name: bool(re.search(pattern, helps.get(name.rpartition("/")[0], "")))
            for name, pattern in item.capabilities.items()
        },
        problems=tuple(problems),
    )


@dataclass(frozen=True)
class Models:
    """Model names to offer for one tool.

    They are suggestions: the operator may name any model the tool accepts,
    and hammer asks for none the operator did not choose.
    """

    provider: Provider
    names: tuple[str, ...] = ()
    # The one the tool itself calls its default, when it says.
    default: str | None = None
    # True when the installed tool printed these names itself, just now.
    listed: bool = False
    # Why the tool's own list is not what is offered.
    why: str | None = None

    @property
    def source(self):
        """Where the names come from, as a sentence without its full stop."""
        key = self.provider.key
        if self.listed:
            return f"{key} lists these itself"
        if not self.names:
            return f"{self.why}, and hammer has no names to suggest for it"
        return f"{self.why}, so these are hammer's own suggestions, read from {self.provider.known_models_from}; they may be out of date"


def _codex_models(text):
    """Codex prints its catalog as JSON; the models it shows in its own list, in its order."""
    try:
        catalog = json.loads(text[text.find("{") : text.rfind("}") + 1])
    except ValueError:
        return [], None
    entries = catalog.get("models") if isinstance(catalog, dict) else None
    if not isinstance(entries, list):
        return [], None
    shown = [entry for entry in entries if isinstance(entry, dict) and entry.get("visibility") == "list" and isinstance(entry.get("slug"), str)]
    shown.sort(key=lambda entry: entry["priority"] if isinstance(entry.get("priority"), (int, float)) else float("inf"))
    return [entry["slug"] for entry in shown], None


def _copilot_models(text):
    """Copilot's help on configuration: the quoted names listed under its ``model`` setting."""
    names, inside = [], False
    for line in text.splitlines():
        if re.match(r"\s*`model`:", line):
            inside = True
        elif inside:
            match = re.fullmatch(r'\s*-\s+"([^"]+)"\s*', line)
            if match:
                names.append(match[1])
            elif names or line.strip():
                break
    return names, None


def _antigravity_models(text):
    """Antigravity prints one model to a line: its name, a tab, its title."""
    return [line.split("\t", 1)[0].strip() for line in text.splitlines() if "\t" in line], None


def _grok_models(text):
    """Grok prints its models as a bulleted list and marks its default."""
    names, default = [], None
    for line in text.splitlines():
        match = re.fullmatch(r"\s*[*-]\s+(\S+)(\s+\(default\))?\s*", line)
        if match:
            names.append(match[1])
            default = match[1] if match[2] else default
    return names, default


_MODEL_READERS = {"codex": _codex_models, "copilot": _copilot_models, "antigravity": _antigravity_models, "grok": _grok_models}


def _run_briefly(argv, environment):
    return _run(argv, environment, MODELS_TIMEOUT_SECONDS)


def models(item, run=_run_briefly):
    """Return the model names to offer for a tool: its own list where it prints one, else hammer's suggestions."""

    def suggested(why):
        return Models(item, item.known_models, why=why)

    if not item.models_args or item.key not in _MODEL_READERS:
        return suggested(f"{item.key} has no command that lists its models")
    path = locate(item)
    if not path:
        return suggested(f"{item.key} is not installed here")
    asked = f"{item.executable} {' '.join(item.models_args)}"
    output, problem = run([path, *item.models_args], item.environment)
    if problem:
        return suggested(f"{item.key} did not list its models ({problem})")
    found, default = _MODEL_READERS[item.key](output)
    names = tuple(dict.fromkeys(name for name in found if _MODEL_NAME.fullmatch(name)))[:MODELS_LIMIT]
    if not names:
        return suggested(f"{asked} printed no model names hammer could read")
    return Models(item, names, default=default if default in names else None, listed=True)


class Once:
    """Keeps what was asked of each tool, so a tool is asked once however many ask at the same moment."""

    def __init__(self):
        self.found = {}
        self._locks = {}
        self._guard = threading.Lock()

    def get(self, key, ask):
        with self._guard:
            lock = self._locks.setdefault(key, threading.Lock())
        # Whoever comes second for a tool waits for the first and is given its answer.
        with lock:
            if key not in self.found:
                self.found[key] = ask()
            return self.found[key]


_OFFERED = Once()


def offered(item):
    """The same as ``models``, asked of the tool once for as long as this program runs."""
    return _OFFERED.get(item.key, lambda: models(item))
