"""The skills hammer carries, and installing them where a provider loads skills.

Skills travel inside the package as plain files, so copying hammer to another
machine copies them too. Installation copies files and never links: a locked
down machine may forbid links, and a copy keeps working when the source moves.
A manifest in the destination records what hammer installed, so that it only
ever replaces or removes its own unmodified files.
"""

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from . import __version__

SKILL_FILE = "SKILL.md"
MANIFEST_NAME = ".hammer-skills.json"
MANIFEST_FORMAT = "hammer skill installation"
MANIFEST_VERSION = 1

# Limits every supported provider accepts. Copilot redacts a skill whose
# SKILL.md exceeds its 15,000-character prompt budget, so longer material
# belongs in a skill's reference files.
NAME_LIMIT = 64
DESCRIPTION_LIMIT = 1024
SKILL_TEXT_LIMIT = 15000
FRONTMATTER_KEYS = {"name", "description", "license", "metadata", "allowed-tools"}
_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")

# Where each provider loads personal and project skills from.
_PROJECT = {"copilot": ".github/skills", "claude": ".claude/skills", "codex": ".agents/skills", "grok": ".grok/skills"}


class SkillError(ValueError):
    """A skill, destination or manifest cannot be used as asked."""


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    origin: str
    files: dict[str, bytes]  # path relative to the skill directory, with "/" separators


@dataclass(frozen=True)
class Outcome:
    name: str
    status: str
    detail: str = ""


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def frontmatter(text):
    """Return the leading ``key: value`` block of a SKILL.md as a dict."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise SkillError("SKILL.md must start with a frontmatter block")
    fields = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return fields
        key, separator, value = line.partition(":")
        if not separator or key != key.strip() or not key or not value.strip():
            raise SkillError(f"unsupported frontmatter line: {line!r}")
        if key in fields:
            raise SkillError(f"frontmatter repeats {key!r}")
        fields[key] = value.strip()
    raise SkillError("the frontmatter block is not closed")


def skill_problems(directory_name, files):
    """Return why this skill would not load on every supported provider."""
    if SKILL_FILE not in files:
        return [f"{SKILL_FILE} is missing"]
    try:
        text = files[SKILL_FILE].decode("utf-8")
        fields = frontmatter(text)
    except (UnicodeDecodeError, SkillError) as exc:
        return [str(exc)]
    problems = [f"frontmatter key {key!r} is not accepted by every provider" for key in sorted(set(fields) - FRONTMATTER_KEYS)]
    name = fields.get("name", "")
    description = fields.get("description", "")
    if name != directory_name:
        problems.append(f"frontmatter name {name!r} differs from the directory name {directory_name!r}")
    if not _NAME.fullmatch(directory_name) or len(directory_name) > NAME_LIMIT:
        problems.append(f"the name must be lower-case words joined by single hyphens, at most {NAME_LIMIT} characters")
    if not description:
        problems.append("the description is missing")
    if len(description) > DESCRIPTION_LIMIT:
        problems.append(f"the description is longer than {DESCRIPTION_LIMIT} characters")
    if "<" in description or ">" in description:
        problems.append("the description contains an angle bracket")
    if len(text) > SKILL_TEXT_LIMIT:
        problems.append(f"{SKILL_FILE} is longer than {SKILL_TEXT_LIMIT} characters; move detail into reference files")
    return problems


def _tree(node, prefix=""):
    for child in sorted(node.iterdir(), key=lambda item: item.name):
        if child.is_dir():
            yield from _tree(child, f"{prefix}{child.name}/")
        else:
            yield f"{prefix}{child.name}", child.read_bytes()


def bundle_root():
    return resources.files("hammer") / "bundle"


def provenance():
    """Return the bundle's record of where each skill came from."""
    return json.loads((bundle_root() / "provenance.json").read_text(encoding="utf-8"))


def bundled():
    """Return the skills carried in the package, sorted by name."""
    record = provenance()
    licenses = {}
    skills = []
    for directory in sorted((bundle_root() / "skills").iterdir(), key=lambda item: item.name):
        if not directory.is_dir():
            continue
        files = dict(_tree(directory))
        problems = skill_problems(directory.name, files)
        if problems:
            raise SkillError(f"bundled skill {directory.name} is invalid: {'; '.join(problems)}")
        source = record["skills"].get(directory.name, {})
        # A skill copied from another project carries that project's license
        # wherever it is installed.
        license_file = record.get("sources", {}).get(source.get("source"), {}).get("license_file")
        if license_file and "LICENSE" not in files:
            if license_file not in licenses:
                licenses[license_file] = (bundle_root() / license_file).read_bytes()
            files["LICENSE"] = licenses[license_file]
        fields = frontmatter(files[SKILL_FILE].decode("utf-8"))
        skills.append(Skill(directory.name, fields["description"], source.get("origin", "hammer"), files))
    return skills


def text(name):
    """Return the SKILL.md of one bundled skill, without the frontmatter that only a tool's loader reads."""
    whole = (bundle_root() / "skills" / name / SKILL_FILE).read_text(encoding="utf-8")
    parts = whole.split("---\n", 2)
    return parts[2].lstrip("\n") if whole.startswith("---\n") and len(parts) == 3 else whole


def select(names):
    """Return the bundled skills with these names, or all of them when none are named."""
    available = {skill.name: skill for skill in bundled()}
    unknown = sorted(set(names) - set(available))
    if unknown:
        raise SkillError(f"not in the bundle: {', '.join(unknown)}; available: {', '.join(available)}")
    return [available[name] for name in (names or available)]


def destination(provider_key, scope, project=None, environ=None, home=None):
    """Return the directory where this provider loads skills for this scope."""
    environ = os.environ if environ is None else environ
    home = Path.home() if home is None else Path(home)
    if scope == "project":
        if provider_key not in _PROJECT:
            raise SkillError(f"no project skill directory is established for {provider_key}; pass --dest")
        return Path(project or Path.cwd()) / _PROJECT[provider_key]
    if provider_key == "copilot":
        return (Path(environ["COPILOT_HOME"]) if environ.get("COPILOT_HOME") else home / ".copilot") / "skills"
    if provider_key == "claude":
        return (Path(environ["CLAUDE_CONFIG_DIR"]) if environ.get("CLAUDE_CONFIG_DIR") else home / ".claude") / "skills"
    if provider_key in ("codex", "antigravity"):
        return home / ".agents" / "skills"
    if provider_key == "grok":
        return home / ".grok" / "skills"
    raise SkillError(f"no personal skill directory is established for {provider_key}; pass --dest")


def _read_manifest(directory):
    path = Path(directory) / MANIFEST_NAME
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["format"] != MANIFEST_FORMAT or data["version"] != MANIFEST_VERSION:
            raise KeyError("format")
        owned = data["skills"]
        if not all(isinstance(entry["files"], dict) for entry in owned.values()):
            raise KeyError("files")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise SkillError(f"{path} is not a readable hammer skill manifest; it was left unchanged") from exc
    return owned


def _write_manifest(directory, owned):
    path = Path(directory) / MANIFEST_NAME
    if not owned:
        path.unlink(missing_ok=True)
        return
    data = {"format": MANIFEST_FORMAT, "version": MANIFEST_VERSION, "hammer": __version__, "skills": owned}
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _is_link(path):
    return path.is_symlink() or path.is_junction()


def _present(target):
    """Return the files under an installed skill directory as {relative path: digest}."""
    found = {}
    for root, _directories, names in os.walk(target):
        for name in names:
            path = Path(root) / name
            found[path.relative_to(target).as_posix()] = _digest(path.read_bytes())
    return found


def _holds_link(target):
    """True when anything inside a directory is a link, looked at without following it."""
    for root, directories, names in os.walk(target):
        if any(_is_link(Path(root) / name) for name in (*directories, *names)):
            return True
    return False


def _state(target, owned_entry):
    """Classify an existing destination: absent, link, linked, foreign, changed or intact."""
    if _is_link(target):
        return "link"
    if not target.exists():
        return "absent"
    if target.is_dir() and _holds_link(target):
        # Reading or removing through a link would touch files elsewhere.
        return "linked"
    if owned_entry is None:
        return "foreign"
    return "intact" if target.is_dir() and _present(target) == owned_entry["files"] else "changed"


def _remove(target):
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()


_LINKS = ("link", "linked")
_CONFLICTS = {
    "link": "is a link to another installation; remove it yourself",
    "linked": "contains a link to somewhere else; remove it yourself",
    "foreign": "exists and was not installed by hammer",
    "changed": "was changed after hammer installed it",
}


def install(skills, directory, force=False):
    """Copy skills into a skill directory. Nothing is written when any skill conflicts."""
    directory = Path(directory)
    owned = _read_manifest(directory)
    states = {skill.name: _state(directory / skill.name, owned.get(skill.name)) for skill in skills}
    conflicts = [
        Outcome(name, "conflict", _CONFLICTS[state])
        for name, state in states.items()
        if state in _LINKS or (state in _CONFLICTS and not force)
    ]
    if conflicts:
        return conflicts
    outcomes = []
    for skill in skills:
        digests = {path: _digest(data) for path, data in skill.files.items()}
        state = states[skill.name]
        if state == "intact" and owned[skill.name]["files"] == digests:
            outcomes.append(Outcome(skill.name, "unchanged"))
            continue
        try:
            _put(skill, digests, directory, owned, replacing=state != "absent")
        except OSError as exc:
            kept = "; the copy that was there is still in place" if state != "absent" else ""
            raise SkillError(f"{skill.name} could not be installed in {directory}: {exc}{kept}") from exc
        outcomes.append(Outcome(skill.name, "installed" if state == "absent" else "replaced"))
    return outcomes


def _put(skill, digests, directory, owned, replacing):
    """Install one skill so that a failure leaves the copy that was there.

    The new copy is written beside the destination and checked first. Only
    then is the old copy moved aside and the new one moved in, and the old
    copy goes back if that or the manifest fails.
    """
    target = directory / skill.name
    staged = directory / f".{skill.name}.hammer-new"
    previous = directory / f".{skill.name}.hammer-old"
    for leftover in (staged, previous):
        if leftover.exists():
            _remove(leftover)
    try:
        for path, data in skill.files.items():
            file = staged / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
        if _present(staged) != digests:
            raise OSError("the files written do not match the bundle")
    except OSError:
        shutil.rmtree(staged, ignore_errors=True)
        raise
    if replacing:
        os.replace(target, previous)
    before = dict(owned)
    try:
        os.replace(staged, target)
        owned[skill.name] = {"files": digests}
        _write_manifest(directory, owned)
    except OSError:
        owned.clear()
        owned.update(before)
        if replacing:
            if target.exists():
                _remove(target)
            os.replace(previous, target)
        shutil.rmtree(staged, ignore_errors=True)
        raise
    if replacing:
        try:
            _remove(previous)
        except OSError:
            pass  # The next installation removes what is left of it.


def verify(directory):
    """Report each skill hammer installed here: intact, changed or missing, and whether the bundle moved on."""
    directory = Path(directory)
    current = {skill.name: {path: _digest(data) for path, data in skill.files.items()} for skill in bundled()}
    outcomes = []
    for name, entry in sorted(_read_manifest(directory).items()):
        state = _state(directory / name, entry)
        if state == "absent":
            outcomes.append(Outcome(name, "missing", "recorded in the manifest but not present"))
        elif state != "intact":
            outcomes.append(Outcome(name, "changed", _CONFLICTS[state]))
        elif name not in current:
            outcomes.append(Outcome(name, "intact", "no longer in the bundle"))
        elif entry["files"] != current[name]:
            outcomes.append(Outcome(name, "intact", "the bundle has a newer copy"))
        else:
            outcomes.append(Outcome(name, "intact"))
    return outcomes


def uninstall(directory, names=(), force=False):
    """Remove skills hammer installed here. Nothing is removed when any named skill conflicts."""
    directory = Path(directory)
    owned = _read_manifest(directory)
    unknown = sorted(set(names) - set(owned))
    if unknown:
        raise SkillError(f"not installed by hammer in {directory}: {', '.join(unknown)}")
    # A name given twice is one skill to remove.
    chosen = list(dict.fromkeys(names)) or sorted(owned)
    states = {name: _state(directory / name, owned[name]) for name in chosen}
    conflicts = [
        Outcome(name, "conflict", _CONFLICTS[state])
        for name, state in states.items()
        if state in _LINKS or (state == "changed" and not force)
    ]
    if conflicts:
        return conflicts
    outcomes = []
    for name in chosen:
        target = directory / name
        if states[name] != "absent":
            _remove(target)
        del owned[name]
        _write_manifest(directory, owned)
        outcomes.append(Outcome(name, "removed" if states[name] != "absent" else "already absent"))
    return outcomes
