"""Build the command for one headless agent turn and read what it printed.

A turn is one invocation of a provider's command-line tool that runs a prompt
to completion and exits. The first turn starts a session; later turns resume
it by the session identity the provider reported.

The prompt is a short pointer to a brief file, never the brief itself: a long
or freely punctuated argument is unsafe on Windows, where the command line is
length-limited and a ``.cmd`` shim re-parses it.
"""

import json
from dataclasses import dataclass, field

PROMPT_LIMIT = 2000
_SHIM_SUFFIXES = (".cmd", ".bat")
_SHIM_UNSAFE = set('"%^&|<>!')


class LaunchError(ValueError):
    """The requested turn cannot be expressed for this installed provider."""


@dataclass(frozen=True)
class TurnRequest:
    """What one turn should run."""

    prompt: str
    cwd: str
    model: str | None = None
    effort: str | None = None
    # With resume false, the identity to give a new session where the provider
    # accepts one. With resume true, the session to continue.
    session: str | None = None
    resume: bool = False
    allow_all_tools: bool = False
    add_directories: tuple[str, ...] = ()


@dataclass(frozen=True)
class TurnCommand:
    argv: tuple[str, ...]
    cwd: str
    environment: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class TurnResult:
    """What a finished turn reported. ``exit_code`` is None when no result was printed."""

    session: str | None = None
    reply: str | None = None
    model: str | None = None
    provider_version: str | None = None
    exit_code: int | None = None
    errors: tuple[str, ...] = ()


def _check_prompt(prompt, executable):
    if not prompt.strip():
        raise LaunchError("the prompt is empty")
    if len(prompt) > PROMPT_LIMIT:
        raise LaunchError(f"the prompt is longer than {PROMPT_LIMIT} characters; put the brief in a file and point to it")
    if any(not char.isprintable() for char in prompt):
        raise LaunchError("the prompt contains a line break or control character; put the brief in a file and point to it")
    if executable.lower().endswith(_SHIM_SUFFIXES) and _SHIM_UNSAFE.intersection(prompt):
        unsafe = " ".join(sorted(_SHIM_UNSAFE.intersection(prompt)))
        raise LaunchError(f"the prompt contains characters a Windows command shim re-parses: {unsafe}")


def _need(probe, capability, reason):
    if not probe.capabilities.get(capability):
        raise LaunchError(f"{probe.provider.name} at {probe.path} does not document {capability}, needed {reason}")


def _copilot(probe, request):
    argv = [probe.path]
    if request.resume:
        argv += ["--resume", request.session]
    argv += ["--prompt", request.prompt, "--output-format", "json"]
    if not request.resume and request.session and probe.capabilities.get("session-id"):
        argv += ["--session-id", request.session]
    if request.model:
        _need(probe, "model", "to select a model")
        argv += ["--model", request.model]
    if request.effort:
        _need(probe, "effort", "to select a reasoning effort")
        argv += ["--reasoning-effort", request.effort]
    if request.allow_all_tools:
        _need(probe, "allow-all-tools", "to run tools without confirmation")
        argv.append("--allow-all-tools")
    if request.add_directories:
        _need(probe, "add-directory", "to grant access to another directory")
        for directory in request.add_directories:
            argv += ["--add-dir", directory]
    # A headless turn has nobody to answer a question form.
    if probe.capabilities.get("no-ask-user"):
        argv.append("--no-ask-user")
    return argv


_BUILDERS = {"copilot": _copilot}


def implemented(provider_key):
    """True when hammer can build and read turns for this provider."""
    return provider_key in _BUILDERS and provider_key in _READERS


def turn_command(probe, request):
    """Return the command that runs this turn on the probed provider.

    Raises LaunchError when the provider is not ready, turn launch is not
    implemented for it, or the request needs a capability the installed
    version does not document. Nothing requested is silently dropped.
    """
    item = probe.provider
    if not probe.path:
        raise LaunchError(f"{item.name} is not installed")
    if probe.missing:
        raise LaunchError(f"{item.name} at {probe.path} does not document: {', '.join(probe.missing)}")
    builder = _BUILDERS.get(item.key)
    if builder is None:
        raise LaunchError(f"turn launch is not implemented for {item.name} yet")
    if request.resume and not request.session:
        raise LaunchError("resuming a turn needs the session to resume")
    _check_prompt(request.prompt, probe.path)
    return TurnCommand(tuple(builder(probe, request)), request.cwd, dict(item.environment))


def _records(output):
    for line in output.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            yield record


def _read_copilot(output):
    session = reply = model = version = exit_code = None
    errors = []
    for record in _records(output):
        kind = record.get("type")
        data = record.get("data") if isinstance(record.get("data"), dict) else {}
        if kind == "session.start":
            session = data.get("sessionId") or session
            version = data.get("copilotVersion") or version
        elif kind == "assistant.message":
            # A subagent's message carries its agent identity; only the
            # session's own messages are the turn's reply.
            if "agentId" not in record and isinstance(data.get("content"), str) and data["content"].strip():
                reply = data["content"]
                model = data.get("model") or model
        elif kind == "session.error":
            errors.append(str(data.get("message") or "session error"))
        elif kind == "result":
            session = record.get("sessionId") or session
            if isinstance(record.get("exitCode"), int):
                exit_code = record["exitCode"]
    return TurnResult(session, reply, model, version, exit_code, tuple(errors))


_READERS = {"copilot": _read_copilot}


def read_turn(provider_key, output):
    """Read the JSON lines a finished turn printed.

    The session identity and the model come from what the provider reported,
    not from what was requested: Copilot echoes a requested model at session
    start even when it is unavailable, so only an assistant message attests it.
    """
    reader = _READERS.get(provider_key)
    if reader is None:
        raise LaunchError(f"turn output reading is not implemented for {provider_key} yet")
    return reader(output)
