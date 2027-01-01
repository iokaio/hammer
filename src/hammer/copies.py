"""Separate copies of a project, one Git worktree for each pair set that asks for one.

A copy is off until the operator enables it. hammer only reads the operator's
checkout and never writes to its branch, index or files.
"""

import contextlib
import os
import shutil
import subprocess
from pathlib import Path

from . import store

COPY_FORMAT = "hammer copy"
BRANCH_PREFIX = "hammer"
INTEGRATION = "_integration"


def git(directory, *arguments):
    """Run Git in a directory without the repository variables of the caller and without refreshing its index."""
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_") or key in ("GIT_EXEC_PATH", "GIT_SSL_CAINFO")}
    environment["GIT_OPTIONAL_LOCKS"] = "0"
    environment["GIT_TERMINAL_PROMPT"] = "0"
    try:
        done = subprocess.run(
            ["git", "-C", str(directory), "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}", *arguments],
            capture_output=True, encoding="utf-8", errors="replace", env=environment, stdin=subprocess.DEVNULL, check=False,
        )
    except OSError as exc:
        raise store.StoreError(f"Git could not be run: {exc}") from exc
    return done.returncode, done.stdout.strip(), done.stderr.strip()


def _git_ok(directory, *arguments):
    code, out, err = git(directory, *arguments)
    if code:
        raise store.StoreError(f"git {' '.join(arguments)} failed in {directory}: {err or out}")
    return out


def record_path(campaign, set_name):
    return campaign.directory / "copies" / f"{set_name}.json"


def read(campaign, set_name):
    path = record_path(campaign, set_name)
    return store.read_state(path, COPY_FORMAT) if path.exists() else None


def for_agent(campaign, agent):
    """Return the copy selected for a peer's turns."""
    if agent.get("role") in store.PAIR_ROLES:
        copy = read(campaign, agent.get("set") or store.DEFAULT_SET)
        if copy and copy["state"] != "removed" and copy.get("active", True):
            return copy
    return None


def turn_directory(campaign, copy):
    """Refuse a turn whose selected copy is unavailable."""
    try:
        return str(_worktree(campaign, copy))
    except store.StoreError as exc:
        raise store.StoreError(f"pair {copy['set']} cannot use its copy at {copy['directory']}: {exc}") from exc


def _write(campaign, set_name, data):
    path = record_path(campaign, set_name)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        store.write_state(path, COPY_FORMAT, data)
    except OSError as exc:
        raise store.StoreError(f"cannot save the copy record at {path}: {exc}") from exc


def copy_directory(campaign, set_name):
    return campaign.home / "copies" / campaign.name / set_name


def branch_name(campaign, set_name):
    return f"{BRANCH_PREFIX}/{campaign.name}/{set_name}"


def _checkout_name(set_name, generation):
    return f"{set_name}_{generation}" if generation > 1 else set_name


def _common(directory):
    return (Path(directory) / _git_ok(directory, "rev-parse", "--git-common-dir")).resolve()


def _checkout_path(campaign, record):
    place = Path(record["directory"])
    name = _checkout_name(record["set"], record.get("generation", 1))
    expected = copy_directory(campaign, name)
    try:
        resolved = place.resolve()
        within_home = resolved.is_relative_to(campaign.home.resolve())
        in_source = resolved.is_relative_to(Path(campaign.workspace).resolve())
    except (OSError, RuntimeError) as exc:
        raise store.StoreError(f"cannot resolve the worktree path at {place}: {exc}") from exc
    if in_source:
        raise store.StoreError(f"{place} is inside the original project; choose a hammer home outside the project for copies")
    if place != expected or not within_home or resolved != expected.absolute() or record["branch"] != branch_name(campaign, name):
        raise store.StoreError(f"worktree path {place} does not identify the recorded copy under the hammer home")
    return place


def _worktree(campaign, record, state="ready"):
    """Check ownership and the branch before acting on a saved worktree."""
    place = _checkout_path(campaign, record)
    if record["state"] != state or not place.is_dir():
        raise store.StoreError(f"worktree {place} is missing or unfinished; check the copy record and Git worktree list")
    top = _git_ok(place, "rev-parse", "--show-toplevel")
    branch = _git_ok(place, "symbolic-ref", "--quiet", "HEAD")
    if Path(top).resolve() != place or _common(place) != Path(record["common"]) or branch != f"refs/heads/{record['branch']}":
        raise store.StoreError(f"{place} no longer names the worktree and branch {record['branch']} that hammer recorded")
    return place


def check_source(campaign):
    """Refuse, with the reason, a project that cannot give a faithful copy. Return its HEAD commit."""
    if shutil.which("git") is None:
        raise store.StoreError("copies need Git, which is not on this machine's path; the pair keeps working in the shared directory")
    workspace = Path(campaign.workspace)
    code, top, err = git(workspace, "rev-parse", "--show-toplevel")
    if code:
        raise store.StoreError(f"{workspace} is not inside a Git repository ({err}); copies need one")
    if Path(top).resolve() != workspace.resolve():
        raise store.StoreError(f"{workspace} is a folder inside the repository at {top}; a copy holds the whole repository, so make the repository's root the campaign's workspace")
    code, head, err = git(workspace, "rev-parse", "--verify", "HEAD")
    if code:
        raise store.StoreError(f"{workspace} has no commit yet; a copy starts from a commit ({err})")
    if (workspace / ".gitmodules").exists() or any(line.startswith("160000 ") for line in _git_ok(workspace, "ls-files", "--stage").splitlines()):
        raise store.StoreError("the project has submodules, which copies do not support")
    changes = _git_ok(workspace, "status", "--porcelain", "--untracked-files=all").splitlines()
    if changes:
        shown = "\n".join(f"  {line}" for line in changes[:20]) + (f"\n  and {len(changes) - 20} more" if len(changes) > 20 else "")
        raise store.StoreError(
            f"{workspace} has changes that are not committed, and a copy starts from the last commit, so it would lack them:\n{shown}\n"
            "Commit them on your own branch or set them aside yourself; hammer never does either."
        )
    return head


@contextlib.contextmanager
def idle_pairs(campaign, set_names):
    """Keep the selected pairs' work and delivery state stable while changing their copies."""
    from . import requests

    with store.requests_lock(campaign), contextlib.ExitStack() as held:
        requests.recover_shared(campaign)
        members = [agent["name"] for agent in store.agents(campaign) if agent.get("set") in set_names]
        for name in members:
            held.enter_context(store.agent_lock(campaign, name))
        for task in requests.tasks(campaign):
            pair = task.get("pair") or {}
            if task["state"] in (requests.OPEN, requests.SILENT) and (
                pair.get("set") in set_names or task.get("with") in members
            ):
                raise store.StoreError(f"task {task['name']} is {task['state']}; finish it before changing its copy")
        for name in members:
            agent = store.read_agent(campaign, name)
            if agent["status"] != "idle":
                raise store.StoreError(f"{name} is {agent['status']}; settle that turn before changing its copy")
            if store.inbox(campaign, name):
                raise store.StoreError(f"{name} has input waiting; settle that input before changing its copy")
            if agent["turns"] and requests.turn_record(campaign, name, agent["turns"]) is None:
                raise store.StoreError(f"{name} has an unread turn; let hammer finish reading it before changing its copy")
        yield members


def enable(campaign, set_name=None, acknowledge_git=False):
    """Give one pair set, or with no name every pair set now in the campaign, its own copy. Return the records."""
    if set_name is not None:
        store.check_name("pair set", set_name)
    named = {agent["set"] for agent in store.agents(campaign) if agent.get("set")}
    with idle_pairs(campaign, named if set_name is None else {set_name}) as members:
        if set_name is None:
            # The snapshot is taken again under the locks, so a set added meanwhile is not half enabled.
            names = sorted({store.read_agent(campaign, name)["set"] for name in members})
            if not names:
                raise store.StoreError(f"campaign {campaign.name} has no pair sets")
        elif not members:
            raise store.StoreError(f"campaign {campaign.name} has no pair set named {set_name}")
        else:
            names = [set_name]
        records = []
        for name in names:
            try:
                records.append(_enable(campaign, name, acknowledge_git))
            except store.StoreError as exc:
                if records:
                    made = ", ".join(record["set"] for record in records)
                    raise store.StoreError(f"{exc}\nCopies already made for: {made}. They are kept; enable the others one at a time with --pair.") from exc
                raise
        return records


def _enable(campaign, set_name, acknowledge_git):
    record = read(campaign, set_name)
    if record and record["state"] == "ready":
        _worktree(campaign, record)
        if not record.get("active", True):
            record["active"] = True
            _write(campaign, set_name, record)
        return record
    if not acknowledge_git:
        raise store.StoreError(
            "Git records each copy and the integration checkout in the project's common Git directory. "
            "Repeat the command with --acknowledge-git to let hammer add those worktree records and branches."
        )
    if record and record["state"] == "creating":
        return _finish_creation(campaign, record)
    if record and record["state"] != "removed":
        raise store.StoreError(f"the copy record for {set_name} is {record['state']}; see hammer copy list {campaign.name}")
    generation = record.get("generation", 1) + 1 if record else 1
    head = check_source(campaign)
    return _create(campaign, set_name, head, _common(campaign.workspace), generation)


def _create(campaign, set_name, head, common, generation=1):
    name = _checkout_name(set_name, generation)
    place = copy_directory(campaign, name)
    branch = branch_name(campaign, name)
    record = {
        "set": set_name, "state": "creating", "directory": str(place), "branch": branch, "base": head,
        "source": campaign.workspace, "common": str(common), "generation": generation,
    }
    _checkout_path(campaign, record)
    if place.exists():
        raise store.StoreError(f"{place} already exists; choose an unused copy location")
    _refuse_existing_branch(campaign, branch)
    _write(campaign, set_name, record)
    return _add_worktree(campaign, record, place)


def _refuse_existing_branch(campaign, branch):
    code, _, err = git(campaign.workspace, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}")
    if code == 0:
        raise store.StoreError(f"the branch {branch} already exists; inspect Git's worktree list and keep the existing branch and files")
    if code != 1:
        raise store.StoreError(f"cannot check the branch {branch} in {campaign.workspace}: {err}")


def _add_worktree(campaign, record, place):
    try:
        place.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise store.StoreError(f"cannot prepare the worktree folder at {place}: {exc}") from exc
    code, out, err = git(campaign.workspace, "worktree", "add", "--no-track", "-b", record["branch"], str(place), record["base"])
    if code:
        detail = err or out
        hint = " Try a shorter hammer home or campaign name for long paths." if "too big" in detail or "too long" in detail else ""
        raise store.StoreError(f"Git could not create the copy at {place}: {detail}. The creation record and any Git work are kept.{hint}")
    return _ready(campaign, record)


def _ready(campaign, record):
    record["state"] = "ready"
    record["active"] = True
    _write(campaign, record["set"], record)
    return record


def _finish_creation(campaign, record):
    """Resume an explicit creation only when Git's remaining state is unambiguous."""
    place = _checkout_path(campaign, record)
    if _common(campaign.workspace) != Path(record["common"]):
        raise store.StoreError(f"the unfinished copy at {place} belongs to a different repository")
    if not place.exists():
        _refuse_existing_branch(campaign, record["branch"])
        return _add_worktree(campaign, record, place)
    _worktree(campaign, record, state="creating")
    if _git_ok(place, "rev-parse", "--verify", "HEAD") != record["base"] or _git_ok(place, "status", "--porcelain", "--untracked-files=all", "--ignored"):
        raise store.StoreError(f"the unfinished worktree at {place} contains changes; inspect it before retrying creation")
    return _ready(campaign, record)


def records(campaign):
    """Return the saved pair copies in pair set order."""
    root = record_path(campaign, INTEGRATION).parent
    return [read(campaign, path.stem) for path in sorted(root.glob("*.json")) if path.stem != INTEGRATION]


def summary(campaign):
    """Report pair settings and worktree locations without needing Git."""
    sets = sorted({agent["set"] for agent in store.agents(campaign) if agent.get("set")})
    return {"sets": sets, "pairs": records(campaign), "integration": read(campaign, INTEGRATION)}


def join(campaign):
    """Merge committed pair results in a dedicated worktree for operator testing."""
    names = {record["set"] for record in records(campaign) if record["state"] != "removed"}
    if not names:
        raise store.StoreError("enable at least one pair copy before joining")
    with idle_pairs(campaign, names):
        common = _common(campaign.workspace)
        tips = []
        for name in sorted(names):
            record = read(campaign, name)
            place = _worktree(campaign, record)
            if Path(record["common"]) != common:
                raise store.StoreError(f"the copy at {place} belongs to a different repository")
            if _git_ok(place, "status", "--porcelain", "--untracked-files=all"):
                raise store.StoreError(f"the copy at {place} has uncommitted work; commit the intended changes before joining")
            tips.append((name, _git_ok(place, "rev-parse", "--verify", "HEAD")))
        integration = read(campaign, INTEGRATION)
        if integration is None:
            base = _git_ok(campaign.workspace, "rev-parse", "--verify", "HEAD")
            integration = _create(campaign, INTEGRATION, base, common)
        elif integration["state"] == "creating":
            integration = _finish_creation(campaign, integration)
        if Path(integration["common"]) != common:
            raise store.StoreError("the integration copy belongs to a different repository")
        place = _worktree(campaign, integration)
        if git(place, "rev-parse", "-q", "--verify", "MERGE_HEAD")[0] == 0:
            raise store.StoreError(f"a merge is open in the integration copy at {place}; resolve or abort the merge there (git merge --abort) before joining again")
        if _git_ok(place, "status", "--porcelain", "--untracked-files=all"):
            raise store.StoreError(f"the integration copy at {place} has unfinished work; finish it before joining again")
        for name, tip in tips:
            code, out, err = git(place, "merge", "--ff", "--no-edit", "--no-autostash", "--no-overwrite-ignore", tip)
            if code:
                raise store.StoreError(f"could not join pair {name} in the integration copy at {place}: {out or err}")
        return integration


def disable(campaign, set_name=None):
    """Send a pair's later turns, or with no name every pair's, back to the project. The copies and all work in them stay."""
    if set_name is not None:
        store.check_name("pair set", set_name)
    named = {agent["set"] for agent in store.agents(campaign) if agent.get("set")}
    with idle_pairs(campaign, named if set_name is None else {set_name}):
        if set_name is None:
            found = [record for record in records(campaign) if record["state"] != "removed" and record.get("active", True)]
            if not found:
                raise store.StoreError(f"campaign {campaign.name} has no enabled pair copy to disable")
        else:
            record = read(campaign, set_name)
            if record is None or record["state"] == "removed":
                raise store.StoreError(f"pair set {set_name} has no copy to disable")
            if not record.get("active", True):
                raise store.StoreError(f"the copy of pair set {set_name} is already disabled")
            found = [record]
        for record in found:
            record["active"] = False
            _write(campaign, record["set"], record)
        return found


def remove(campaign, set_name):
    """Remove only an idle, clean worktree whose commit is already preserved."""
    store.check_name("pair set", set_name)
    with idle_pairs(campaign, {set_name}):
        record = read(campaign, set_name)
        if record is None or record["state"] == "removed":
            raise store.StoreError(f"pair set {set_name} has no copy to remove")
        place = _worktree(campaign, record)
        changes = _git_ok(place, "status", "--porcelain", "--untracked-files=all", "--ignored")
        if changes:
            raise store.StoreError(f"the copy at {place} has uncommitted, untracked or ignored files; removing it would lose them")
        tip = _git_ok(place, "rev-parse", "--verify", "HEAD")
        if tip != record["base"]:
            integration = read(campaign, INTEGRATION)
            joined = False
            if integration and integration["state"] == "ready" and integration["common"] == record["common"]:
                code, _, err = git(place, "merge-base", "--is-ancestor", tip, f"refs/heads/{integration['branch']}")
                if code not in (0, 1):
                    raise store.StoreError(f"cannot verify joined work from pair {set_name}: {err}")
                joined = code == 0
            if not joined:
                raise store.StoreError(f"the commit {tip[:12]} in pair {set_name} is not joined; use hammer copy join {campaign.name} before removing its copy")
        if _common(campaign.workspace) != Path(record["common"]):
            raise store.StoreError(f"{place} belongs to a different repository than the campaign workspace")
        _git_ok(campaign.workspace, "worktree", "remove", "--", str(place))
        record["state"] = "removed"
        _write(campaign, set_name, record)
        return record
