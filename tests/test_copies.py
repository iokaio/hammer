"""Opt-in Git worktrees for hammer pairs."""

import json
import shutil
import subprocess
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from test_commands import CommandCase
from test_requests import block, says
from test_view import ServerCase

from hammer import copies, requests, store, view


@skipUnless(shutil.which("git"), "Git is needed only for campaign copies")
class CopyTests(CommandCase):
    def git(self, directory, *arguments):
        return subprocess.run(
            ["git", "-C", str(directory), *arguments],
            check=True,
            capture_output=True,
            encoding="utf-8",
        ).stdout.strip()

    def repository(self):
        self.git(self.workspace, "init", "-q", "-b", "main")
        self.git(self.workspace, "config", "user.name", "Copy Test")
        self.git(self.workspace, "config", "user.email", "copies@example.invalid")
        self.git(self.workspace, "config", "commit.gpgSign", "false")
        (self.workspace / "project.txt").write_text("base\n", encoding="utf-8")
        self.git(self.workspace, "add", "--", "project.txt")
        self.git(self.workspace, "commit", "-qm", "Initial project")
        return self.campaign()

    def test_operator_can_enable_a_copy_for_one_pair_set(self):
        campaign = self.repository()
        store.add_agent(campaign, "builder", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        before = self.git(self.workspace, "rev-parse", "HEAD")
        status, output, errors = self.run_cli(
            "copy", "enable", campaign.name, "--pair", "default", "--acknowledge-git"
        )
        self.assertEqual(status, 0, errors)
        # Read Git's inventory independently of hammer's copy record.
        places = [
            Path(line.removeprefix("worktree ")).resolve()
            for line in self.git(self.workspace, "worktree", "list", "--porcelain").splitlines()
            if line.startswith("worktree ")
        ]
        self.assertEqual(len(places), 2)
        copy = next(path for path in places if path != self.workspace)
        self.assertTrue(copy.is_relative_to(self.home))
        self.assertIn(str(copy), output)
        self.assertEqual(self.git(copy, "rev-parse", "HEAD"), before)
        self.assertNotEqual(self.git(copy, "branch", "--show-current"), "main")
        self.assertEqual(self.git(self.workspace, "branch", "--show-current"), "main")
        self.assertEqual(self.git(self.workspace, "rev-parse", "HEAD"), before)
        self.assertEqual(self.git(self.workspace, "status", "--porcelain"), "")

    def test_pair_turns_run_in_their_copy_and_other_agents_in_the_project(self):
        campaign = self.repository()
        store.add_agent(campaign, "builder", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        store.add_agent(campaign, "lead", role="coordinator")
        status, output, errors = self.run_cli("copy", "enable", campaign.name, "--pair", "default", "--acknowledge-git")
        self.assertEqual(status, 0, errors)
        copy = next(line.split(": ", 1)[1].strip() for line in output.splitlines() if "own copy: " in line)

        def directory_of(agent):
            self.assertEqual(self.run_cli("ask", "say: hi", "--to", agent)[0], 0)
            turn = store.turn_directory(campaign, agent, 1)
            return json.loads((turn / "command.json").read_text(encoding="utf-8"))["cwd"]

        self.assertEqual(directory_of("builder"), copy)
        self.assertEqual(directory_of("checker"), copy)
        self.assertEqual(directory_of("lead"), str(self.workspace))

    def test_moving_a_writer_to_its_copy_starts_a_fresh_session(self):
        campaign = self.repository()
        store.add_agent(campaign, "builder", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        status, _, errors = self.run_cli("ask", "say: shared project", "--to", "builder")
        self.assertEqual(status, 0, errors)
        original = store.read_agent(campaign, "builder")["session"]
        self.assertTrue(original)
        status, _, errors = self.run_cli("copy", "enable", campaign.name, "--pair", "default", "--acknowledge-git")
        self.assertEqual(status, 0, errors)
        status, _, errors = self.run_cli("ask", "say: pair copy", "--to", "builder")
        self.assertEqual(status, 0, errors)
        turn = store.turn_directory(campaign, "builder", 2)
        command = json.loads((turn / "command.json").read_text(encoding="utf-8"))
        self.assertFalse(command["requested"]["resume"])
        self.assertNotEqual(store.read_agent(campaign, "builder")["session"], original)

    def test_a_copy_is_not_enabled_while_a_pair_member_has_open_work(self):
        campaign = self.repository()
        store.add_agent(campaign, "builder", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        store.queue(campaign, "checker", "say: waiting")
        status, _, errors = self.run_cli("copy", "enable", campaign.name, "--pair", "default", "--acknowledge-git")
        self.assertEqual(status, 1)
        self.assertIn("checker has input waiting", errors)
        self.assertEqual(len(self.git(self.workspace, "worktree", "list", "--porcelain").split("\n\n")), 1)
        self.assertEqual(self.git(self.workspace, "branch", "--list", "hammer/*"), "")
        self.assertFalse((self.home / "copies").exists())

    def test_campaign_opt_in_creates_one_copy_for_each_pair_set(self):
        campaign = self.repository()
        store.set_values(self.home / "config.toml", {"pairs.docs.writer.model": "model-a"})
        store.add_agent(campaign, "builder", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        store.add_agent(campaign, "editor", role="peer-writer", set_name="docs")
        store.add_agent(campaign, "reader", role="peer-reviewer", set_name="docs")
        status, _, errors = self.run_cli("copy", "enable", campaign.name, "--acknowledge-git")
        self.assertEqual(status, 0, errors)
        self.assertEqual(len(self.git(self.workspace, "worktree", "list", "--porcelain").split("\n\n")), 3)

    def test_campaign_opt_out_disables_all_current_copies_without_removing_them(self):
        campaign = self.repository()
        store.set_values(self.home / "config.toml", {"pairs.docs.writer.model": "model-a"})
        for set_name, writer, reviewer in (("default", "builder", "checker"), ("docs", "editor", "reader")):
            store.add_agent(campaign, writer, role="peer-writer", set_name=set_name)
            store.add_agent(campaign, reviewer, role="peer-reviewer", set_name=set_name)
        self.assertEqual(self.run_cli("copy", "enable", campaign.name, "--acknowledge-git")[0], 0)
        status, _, errors = self.run_cli("copy", "disable", campaign.name)
        self.assertEqual(status, 0, errors)
        for name in ("default", "docs"):
            copy = copies.read(campaign, name)
            self.assertFalse(copy["active"])
            self.assertTrue(Path(copy["directory"]).is_dir())

    def test_join_merges_two_pairs_in_an_integration_copy_and_leaves_the_project_alone(self):
        campaign = self.repository()
        store.set_values(self.home / "config.toml", {"pairs.docs.writer.model": "model-a"})
        for name, role, set_name in (("builder", "peer-writer", None), ("checker", "peer-reviewer", None), ("editor", "peer-writer", "docs"), ("reader", "peer-reviewer", "docs")):
            store.add_agent(campaign, name, role=role, set_name=set_name)
        self.assertEqual(self.run_cli("copy", "enable", campaign.name, "--acknowledge-git")[0], 0)
        before = self.git(self.workspace, "rev-parse", "HEAD")
        for set_name, filename in (("default", "code.txt"), ("docs", "guide.txt")):
            copy = Path(copies.read(campaign, set_name)["directory"])
            (copy / filename).write_text(f"{set_name}\n", encoding="utf-8")
            self.git(copy, "add", "--", filename)
            self.git(copy, "commit", "-qm", f"Add {filename}")
        status, output, errors = self.run_cli("copy", "join", campaign.name)
        self.assertEqual(status, 0, errors)
        integration = Path(next(line.split("integration copy: ", 1)[1].strip() for line in output.splitlines() if "integration copy: " in line))
        self.assertTrue(integration.is_relative_to(self.home))
        self.assertEqual((integration / "code.txt").read_text(encoding="utf-8"), "default\n")
        self.assertEqual((integration / "guide.txt").read_text(encoding="utf-8"), "docs\n")
        self.assertEqual(self.git(self.workspace, "rev-parse", "HEAD"), before)
        self.assertEqual(self.git(self.workspace, "branch", "--show-current"), "main")
        self.assertEqual(self.git(self.workspace, "status", "--porcelain"), "")
        self.assertFalse((self.workspace / "code.txt").exists())

    def test_join_conflict_keeps_participants_and_explains_what_blocks_another_join(self):
        campaign = self.repository()
        store.set_values(self.home / "config.toml", {"pairs.docs.writer.model": "model-a"})
        for set_name, writer, reviewer in (("default", "builder", "checker"), ("docs", "editor", "reader")):
            store.add_agent(campaign, writer, role="peer-writer", set_name=set_name)
            store.add_agent(campaign, reviewer, role="peer-reviewer", set_name=set_name)
        self.assertEqual(self.run_cli("copy", "enable", campaign.name, "--acknowledge-git")[0], 0)
        tips = {}
        for name in ("default", "docs"):
            place = Path(copies.read(campaign, name)["directory"])
            (place / "project.txt").write_text(f"{name}\n", encoding="utf-8")
            self.git(place, "commit", "-qam", f"Change the project in {name}")
            tips[place] = self.git(place, "rev-parse", "HEAD")

        status, _, errors = self.run_cli("copy", "join", campaign.name)
        self.assertEqual(status, 1)
        place = Path(copies.read(campaign, copies.INTEGRATION)["directory"])
        self.assertIn(str(place), errors)
        self.assertIn("project.txt", errors)
        for pair, tip in tips.items():
            self.assertEqual(self.git(pair, "rev-parse", "HEAD"), tip)
        self.assertEqual((self.workspace / "project.txt").read_text(encoding="utf-8"), "base\n")

        merging = self.git(place, "rev-parse", "--verify", "MERGE_HEAD")
        status, _, errors = self.run_cli("copy", "join", campaign.name)
        self.assertEqual(status, 1)
        self.assertIn("resolve or abort the merge", errors)
        self.assertEqual(self.git(place, "rev-parse", "--verify", "MERGE_HEAD"), merging)

    def test_remove_refuses_a_copy_whose_commit_is_not_joined(self):
        campaign = self.repository()
        store.add_agent(campaign, "builder", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        self.assertEqual(self.run_cli("copy", "enable", campaign.name, "--acknowledge-git")[0], 0)
        place = Path(copies.read(campaign, "default")["directory"])
        (place / "result.txt").write_text("work\n", encoding="utf-8")
        self.git(place, "add", "--", "result.txt")
        self.git(place, "commit", "-qm", "Finish the work")
        tip = self.git(place, "rev-parse", "HEAD")
        status, _, errors = self.run_cli("copy", "remove", campaign.name, "--pair", "default")
        self.assertEqual(status, 1)
        self.assertIn("not joined", errors)
        self.assertTrue((place / "result.txt").is_file())
        self.assertEqual(self.git(self.workspace, "rev-parse", "hammer/orders/default"), tip)

        self.assertEqual(self.run_cli("copy", "join", campaign.name)[0], 0)
        self.git(self.workspace, "config", "core.excludesFile", str(self.state / "ignored"))
        (self.state / "ignored").write_text("build.log\n", encoding="utf-8")
        for filename in ("unfinished.txt", "build.log"):
            with self.subTest(filename=filename):
                extra = place / filename
                extra.write_text("still needed\n", encoding="utf-8")
                status, _, errors = self.run_cli("copy", "remove", campaign.name, "--pair", "default")
                self.assertEqual(status, 1)
                self.assertIn("removing it would lose", errors)
                self.assertEqual(extra.read_text(encoding="utf-8"), "still needed\n")
                extra.unlink()
        status, _, errors = self.run_cli("copy", "remove", campaign.name, "--pair", "default")
        self.assertEqual(status, 0, errors)
        self.assertFalse(place.exists())
        self.assertEqual(self.git(self.workspace, "rev-parse", "hammer/orders/default"), tip)

    def test_disabling_a_pair_copy_keeps_it_and_returns_future_turns_to_the_original(self):
        campaign = self.repository()
        store.add_agent(campaign, "builder", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        status, _, errors = self.run_cli("copy", "enable", campaign.name, "--pair", "default", "--acknowledge-git")
        self.assertEqual(status, 0, errors)
        place = Path(copies.read(campaign, "default")["directory"])
        marker = place / "unfinished.txt"
        marker.write_text("keep this work\n", encoding="utf-8")
        self.assertEqual(self.run_cli("ask", "say: copy", "--to", "builder")[0], 0)
        status, _, errors = self.run_cli("copy", "disable", campaign.name, "--pair", "default")
        self.assertEqual(status, 0, errors)
        self.assertEqual(marker.read_text(encoding="utf-8"), "keep this work\n")
        self.assertEqual(self.run_cli("ask", "say: original", "--to", "builder")[0], 0)
        turn = store.turn_directory(campaign, "builder", 2)
        command = json.loads((turn / "command.json").read_text(encoding="utf-8"))
        self.assertEqual(command["cwd"], str(self.workspace))
        self.assertFalse(command["requested"]["resume"])

    def test_enabling_a_disabled_copy_reuses_it_with_its_unfinished_work(self):
        campaign = self.repository()
        store.add_agent(campaign, "builder", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        self.assertEqual(self.run_cli("copy", "enable", campaign.name, "--pair", "default", "--acknowledge-git")[0], 0)
        place = Path(copies.read(campaign, "default")["directory"])
        (place / "unfinished.txt").write_text("keep this work\n", encoding="utf-8")
        self.assertEqual(self.run_cli("copy", "disable", campaign.name, "--pair", "default")[0], 0)
        status, output, errors = self.run_cli("copy", "enable", campaign.name, "--pair", "default", "--acknowledge-git")
        self.assertEqual(status, 0, errors)
        self.assertIn(str(place), output)
        self.assertEqual((place / "unfinished.txt").read_text(encoding="utf-8"), "keep this work\n")
        self.assertEqual(self.run_cli("ask", "say: again", "--to", "builder")[0], 0)
        command = json.loads((store.turn_directory(campaign, "builder", 1) / "command.json").read_text(encoding="utf-8"))
        self.assertEqual(command["cwd"], str(place))
        self.assertEqual(len(self.git(self.workspace, "worktree", "list", "--porcelain").split("\n\n")), 2)

    def test_shared_work_uses_a_writer_in_the_original_project(self):
        campaign = self.repository()
        store.set_values(self.home / "config.toml", {"pairs.pool.writer.model": "model-a"})
        store.add_agent(campaign, "alpha", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        store.add_agent(campaign, "pool", role="peer-writer", set_name="pool")
        store.add_agent(campaign, "lead", role="coordinator")
        self.assertEqual(self.run_cli("copy", "enable", campaign.name, "--pair", "default", "--acknowledge-git")[0], 0)
        shared = block("assign", "Check the original project.", task="check-project", role="peer-writer", parallel="yes")
        store.queue(campaign, "lead", says(shared))
        status, _, errors = self.run_cli("run", campaign.name)
        self.assertEqual(status, 0, errors)
        (task,) = requests.tasks(campaign)
        self.assertEqual(task["agent"], "pool")
        command = json.loads((store.turn_directory(campaign, "pool", 1) / "command.json").read_text(encoding="utf-8"))
        self.assertEqual(command["cwd"], str(self.workspace))

    def test_status_names_the_directory_each_agent_works_in(self):
        campaign = self.repository()
        store.add_agent(campaign, "builder", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        store.add_agent(campaign, "lead", role="coordinator")
        self.assertEqual(self.run_cli("copy", "enable", campaign.name, "--pair", "default", "--acknowledge-git")[0], 0)
        place = copies.read(campaign, "default")["directory"]
        status, output, errors = self.run_cli("campaign", "status", campaign.name, "--json")
        self.assertEqual(status, 0, errors)
        where = {agent["name"]: agent["directory"] for agent in json.loads(output)["agents"]}
        self.assertEqual(where, {"builder": place, "checker": place, "lead": str(self.workspace)})
        status, output, errors = self.run_cli("campaign", "status", campaign.name)
        self.assertEqual(status, 0, errors)
        self.assertIn(place, output)

    def test_a_turn_is_refused_when_its_copy_was_replaced_by_an_ordinary_folder(self):
        campaign = self.repository()
        store.add_agent(campaign, "builder", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        self.assertEqual(self.run_cli("copy", "enable", campaign.name, "--acknowledge-git")[0], 0)
        directory = Path(copies.read(campaign, "default")["directory"])
        self.git(self.workspace, "worktree", "remove", "--force", str(directory))
        directory.mkdir()
        (directory / "project.txt").write_text("not the recorded copy\n", encoding="utf-8")
        self.run_cli("ask", "say: hi", "--to", "builder")
        turn = store.turn_directory(campaign, "builder", 1)
        result = json.loads((turn / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["outcome"], "refused")
        self.assertIn(str(directory), result["reason"])
        self.assertFalse((turn / "command.json").exists())
        self.assertEqual(sorted(path.name for path in directory.iterdir()), ["project.txt"])

    def test_enable_finishes_a_creation_that_stopped_after_git_made_the_worktree(self):
        campaign = self.repository()
        store.add_agent(campaign, "builder", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        self.assertEqual(self.run_cli("copy", "enable", campaign.name, "--acknowledge-git")[0], 0)
        record = copies.read(campaign, "default")
        path = copies.record_path(campaign, "default")
        path.write_text(path.read_text(encoding="utf-8").replace('"state": "ready"', '"state": "creating"'), encoding="utf-8")
        self.assertEqual(copies.read(campaign, "default")["state"], "creating")
        status, _, errors = self.run_cli("copy", "enable", campaign.name, "--acknowledge-git")
        self.assertEqual(status, 0, errors)
        self.assertEqual(copies.read(campaign, "default"), record)
        self.assertEqual(self.git(self.workspace, "worktree", "list", "--porcelain").count("worktree "), 2)

    def test_enable_after_remove_makes_a_new_copy_and_keeps_the_retired_branch(self):
        campaign = self.repository()
        store.add_agent(campaign, "builder", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        self.assertEqual(self.run_cli("copy", "enable", campaign.name, "--acknowledge-git")[0], 0)
        retired = copies.read(campaign, "default")
        status, _, errors = self.run_cli("copy", "remove", campaign.name, "--pair", "default")
        self.assertEqual(status, 0, errors)
        status, _, errors = self.run_cli("copy", "enable", campaign.name, "--acknowledge-git")
        self.assertEqual(status, 0, errors)
        now = copies.read(campaign, "default")
        self.assertEqual(now["state"], "ready")
        self.assertNotEqual(now["branch"], retired["branch"])
        self.assertNotEqual(now["directory"], retired["directory"])
        self.assertTrue(Path(now["directory"], "project.txt").is_file())
        self.git(self.workspace, "show-ref", "--verify", f"refs/heads/{retired['branch']}")
        self.assertEqual(self.git(self.workspace, "worktree", "list", "--porcelain").count("worktree "), 2)

    def test_the_operator_page_can_enable_a_pair_copy(self):
        campaign = self.repository()
        store.add_agent(campaign, "builder", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        self.viewer = view.Viewer(campaign).start()
        self.addCleanup(self.viewer.close)
        self.base = f"http://127.0.0.1:{self.viewer.port}"
        status, _, response = ServerCase.request(
            self, "/api/action", {"action": "copy-enable", "set": "default", "acknowledge_git": True}
        )
        self.assertEqual(status, 200, response)
        copy = copies.read(campaign, "default")
        self.assertIn(copy["directory"], response["message"])
        self.assertTrue(Path(copy["directory"], "project.txt").is_file())

    def test_the_operator_page_can_finish_with_and_remove_a_copy(self):
        campaign = self.repository()
        store.add_agent(campaign, "builder", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        self.assertEqual(self.run_cli("copy", "enable", campaign.name, "--pair", "default", "--acknowledge-git")[0], 0)
        place = Path(copies.read(campaign, "default")["directory"])
        self.viewer = view.Viewer(campaign).start()
        self.addCleanup(self.viewer.close)
        self.base = f"http://127.0.0.1:{self.viewer.port}"

        def action(name, **fields):
            status, _, result = ServerCase.request(self, "/api/action", {"action": name, **fields})
            self.assertEqual(status, 200, result)
            return result["message"]

        self.assertIn(str(place), action("copy-disable", set="default"))
        self.assertTrue(place.is_dir())
        self.assertIn("integration", action("copy-join"))
        self.assertIn(str(place), action("copy-remove", set="default"))
        self.assertFalse(place.exists())
        self.assertIn('id="copies"', view.page())

    def test_the_copies_panel_offers_to_enable_one_pair(self):
        self.assertIn("Give this pair its own copy", view.page())

    def test_creation_refuses_a_dirty_source_or_a_missing_git_before_writing_a_branch(self):
        campaign = self.repository()
        store.add_agent(campaign, "builder", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        enable = ("copy", "enable", campaign.name, "--pair", "default", "--acknowledge-git")
        with patch.object(copies.shutil, "which", return_value=None):
            status, _, errors = self.run_cli(*enable)
        self.assertEqual(status, 1)
        self.assertIn("copies need Git", errors)
        pending = self.workspace / "pending.txt"
        pending.write_text("working draft\n", encoding="utf-8")
        status, _, errors = self.run_cli(*enable)
        self.assertEqual(status, 1)
        self.assertIn("pending.txt", errors)
        self.assertEqual(pending.read_text(encoding="utf-8"), "working draft\n")
        self.assertEqual(self.git(self.workspace, "branch", "--list", "hammer/*"), "")
        self.assertIsNone(copies.read(campaign, "default"))

    def test_existing_branch_collision_keeps_the_branch_and_creates_no_worktree(self):
        campaign = self.repository()
        store.add_agent(campaign, "builder", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        name = copies.branch_name(campaign, "default")
        self.git(self.workspace, "branch", name)
        tip = self.git(self.workspace, "rev-parse", name)
        status, _, errors = self.run_cli("copy", "enable", campaign.name, "--pair", "default", "--acknowledge-git")
        self.assertEqual(status, 1)
        self.assertIn(f"the branch {name} already exists", errors)
        self.assertEqual(self.git(self.workspace, "rev-parse", name), tip)
        self.assertIsNone(copies.read(campaign, "default"))

    def test_a_failed_git_creation_keeps_its_intent_and_partial_branch(self):
        campaign = self.repository()
        store.add_agent(campaign, "builder", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        name = copies.branch_name(campaign, "default")
        base = self.git(self.workspace, "rev-parse", "HEAD")
        real_git = copies.git

        def partially_create(directory, *arguments):
            if arguments[:2] == ("worktree", "add"):
                self.assertEqual(copies.read(campaign, "default")["state"], "creating")
                self.git(directory, "branch", name)
                return 1, "", "checkout stopped after creating the branch"
            return real_git(directory, *arguments)

        enable = ("copy", "enable", campaign.name, "--pair", "default", "--acknowledge-git")
        with patch.object(copies, "git", side_effect=partially_create):
            status, _, errors = self.run_cli(*enable)
        self.assertEqual(status, 1)
        self.assertIn("checkout stopped after creating the branch", errors)
        status, _, errors = self.run_cli(*enable)
        self.assertEqual(status, 1)
        self.assertIn(f"the branch {name} already exists", errors)
        self.assertEqual(copies.read(campaign, "default")["state"], "creating")
        self.assertEqual(self.git(self.workspace, "rev-parse", name), base)

    def test_copy_accepts_a_linked_git_worktree_as_the_original_project(self):
        self.repository()
        linked = self.state / "linked"
        self.git(self.workspace, "worktree", "add", "-qb", "linked", str(linked))
        campaign = store.create_campaign(self.home, "linked", linked)
        store.add_agent(campaign, "builder", role="peer-writer")
        store.add_agent(campaign, "checker", role="peer-reviewer")
        record, = copies.enable(campaign, "default", acknowledge_git=True)
        self.assertEqual(copies.turn_directory(campaign, record), record["directory"])
        self.assertEqual(self.git(linked, "branch", "--show-current"), "linked")
        self.assertEqual(self.git(self.workspace, "branch", "--show-current"), "main")

    def test_copy_refuses_a_project_subfolder_and_a_submodule_entry(self):
        campaign = self.repository()
        nested = self.workspace / "nested"
        nested.mkdir()
        subfolder_campaign = self.campaign("nested", nested)
        for current in (campaign, subfolder_campaign):
            store.add_agent(current, "builder", role="peer-writer")
            store.add_agent(current, "checker", role="peer-reviewer")
        status, _, errors = self.run_cli("copy", "enable", subfolder_campaign.name, "--acknowledge-git")
        self.assertEqual(status, 1)
        self.assertIn("is a folder inside the repository", errors)
        tip = self.git(self.workspace, "rev-parse", "HEAD")
        self.git(self.workspace, "update-index", "--add", "--cacheinfo", f"160000,{tip},nested")
        self.git(self.workspace, "commit", "-qm", "Add a Git link")
        status, _, errors = self.run_cli("copy", "enable", campaign.name, "--acknowledge-git")
        self.assertEqual(status, 1)
        self.assertIn("submodules", errors)

    def test_separate_copy_writers_can_overlap(self):
        campaign = self.repository()
        store.set_values(self.home / "config.toml", {"pairs.docs.writer.model": "model-a"})
        for set_name, writer, reviewer in (("default", "builder", "checker"), ("docs", "editor", "reader")):
            store.add_agent(campaign, writer, role="peer-writer", set_name=set_name)
            store.add_agent(campaign, reviewer, role="peer-reviewer", set_name=set_name)
        self.assertEqual(self.run_cli("copy", "enable", campaign.name, "--acknowledge-git")[0], 0)
        for name in ("builder", "editor"):
            store.queue(campaign, name, "stand-in: await-starts 2\nsay: working")
        status, _, errors = self.run_cli("run", campaign.name)
        self.assertEqual(status, 0, errors)
        events = [json.loads(path.read_text(encoding="utf-8")) for path in (self.state / "events").glob("*.json")]
        starts = [event["time"] for event in events if event["event"] == "start"]
        ends = [event["time"] for event in events if event["event"] == "end"]
        self.assertEqual(len(starts), 2)
        self.assertEqual(len(ends), 2)
        self.assertLess(max(starts), min(ends))
        directories = {}
        for name in ("builder", "editor"):
            directory = store.turn_directory(campaign, name, 1)
            result = json.loads((directory / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["outcome"], "completed")
            command = json.loads((directory / "command.json").read_text(encoding="utf-8"))
            directories[name] = command["cwd"]
        self.assertNotEqual(directories["builder"], directories["editor"])
