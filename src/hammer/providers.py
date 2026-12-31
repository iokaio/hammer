"""Discovery and capability probing of locally installed AI command-line tools.

Support is established by probing the installed executable, not by assuming
what a version number implies: a capability is present when the tool's own
help text documents it. A provider's baseline is the oldest version with
recorded evidence, used to tell the operator where they stand; it never gates
a run by itself.
"""

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field

PROBE_TIMEOUT_SECONDS = 30
_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")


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
    # Capability name -> pattern its help text must match.
    capabilities: dict[str, str] = field(default_factory=dict)
    # Capabilities a headless turn cannot do without.
    required: tuple[str, ...] = ()
    # Oldest version with recorded evidence, or None when none is established.
    baseline: str | None = None
    # Environment applied to every invocation, probes included, so that the
    # version probed is the version that later runs turns.
    environment: dict[str, str] = field(default_factory=dict)

    @property
    def executable(self):
        return self.executables[0]


PROVIDERS = (
    Provider(
        "codex",
        "Codex",
        ("codex",),
        help_args=("exec", "--help"),
        capabilities={
            "json-output": flag("--json"),
            "model": flag("--model"),
            "working-directory": flag("--cd"),
            "sandbox": flag("--sandbox"),
            "final-message-file": flag("--output-last-message"),
            "resume": subcommand("resume"),
        },
        required=("json-output", "model", "resume"),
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
            "no-ask-user": flag("--no-ask-user"),
            "add-directory": flag("--add-dir"),
        },
        required=("prompt", "json-output", "resume"),
        baseline="1.0.125",
        # Copilot may otherwise run a newer downloaded build than the one
        # installed. Older builds ignore the variable.
        environment={"COPILOT_AUTO_UPDATE": "false"},
    ),
    Provider(
        "claude",
        "Claude",
        ("claude",),
        capabilities={
            "prompt": flag("--print"),
            "json-output": flag("--output-format"),
            "model": flag("--model"),
            "effort": flag("--effort"),
            "session-id": flag("--session-id"),
            "resume": flag("--resume"),
            "permission-mode": flag("--permission-mode"),
            "add-directory": flag("--add-dir"),
        },
        required=("prompt", "json-output", "resume"),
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
            "add-directory": flag("--add-dir"),
        },
        required=("prompt", "json-output"),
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
            "resume": flag("--resume"),
            "approve-all": flag("--always-approve"),
            "working-directory": flag("--cwd"),
        },
        required=("prompt", "json-output", "resume"),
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


def _run(argv, environment):
    """Run a probe command; return (output, problem)."""
    try:
        done = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env={**os.environ, **environment},
            timeout=PROBE_TIMEOUT_SECONDS,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired:
        return "", f"{' '.join(argv[1:])} did not finish within {PROBE_TIMEOUT_SECONDS} seconds"
    except OSError as exc:
        return "", f"{' '.join(argv[1:])} could not run: {exc}"
    if done.returncode != 0:
        return done.stdout, f"{' '.join(argv[1:])} exited with status {done.returncode}"
    return done.stdout, None


def probe(item, run=_run):
    """Ask the installed executable for its version and documented capabilities."""
    path = locate(item)
    if not path:
        return Probe(item)
    problems = []
    version_output, problem = run([path, "--version"], item.environment)
    if problem:
        problems.append(problem)
    help_output, problem = run([path, *item.help_args], item.environment)
    if problem:
        problems.append(problem)
    version_text = (version_output.strip().splitlines() or [None])[0]
    return Probe(
        item,
        path=path,
        version_text=version_text,
        version=parse_version(version_output),
        capabilities={name: bool(re.search(pattern, help_output)) for name, pattern in item.capabilities.items()},
        problems=tuple(problems),
    )
