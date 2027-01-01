import contextlib
import io
import json
import os
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

import stand_in

from hammer import cli, engine, store

ONE_TOOL = '[defaults]\nprovider = "copilot"\n\n[models]\ncopilot = "model-a"\n'


class RoleCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.home, self.state, self.workspace = root / "home", root / "state", root / "workspace"
        for directory in (self.home, self.state, self.workspace):
            directory.mkdir()
        self.path = self.home / "config.toml"

    def write(self, text, path=None):
        (path or self.path).write_text(text, encoding="utf-8", newline="\n")

    def campaign(self):
        return store.create_campaign(self.home, "work", self.workspace)

    def settled(self, role, set_name=None, files=None):
        found = store.settle_role(files or [self.path], role, set_name)
        return found.provider, found.model, found.effort


class RoleTests(RoleCase):
    def test_with_one_tool_every_role_runs_on_it_and_differs_only_in_the_model_it_sets(self):
        self.write(
            ONE_TOOL
            + '[roles.coordinator]\nmodel = "model-big"\neffort = "high"\n'
            + '[roles.troubleshooter]\nmodel = "model-deep"\n'
            + '[pairs.default.writer]\nmodel = "model-fast"\n'
            + '[pairs.default.reviewer]\nmodel = "model-careful"\neffort = "high"\n'
        )

        self.assertEqual(self.settled("coordinator"), ("copilot", "model-big", "high"))
        self.assertEqual(self.settled("coordinator-reviewer"), ("copilot", "model-a", None))
        self.assertEqual(self.settled("troubleshooter"), ("copilot", "model-deep", None))
        self.assertEqual(self.settled("peer-writer"), ("copilot", "model-fast", None))
        self.assertEqual(self.settled("peer-reviewer", "default"), ("copilot", "model-careful", "high"))

    def test_a_role_may_name_a_tool_of_its_own_and_then_uses_that_tools_model(self):
        self.write(ONE_TOOL + 'codex = "model-c"\n[roles.coordinator-reviewer]\nprovider = "codex"\n[roles.troubleshooter]\nprovider = "claude"\nmodel = "model-t"\n')

        self.assertEqual(self.settled("coordinator-reviewer"), ("codex", "model-c", None))
        self.assertEqual(self.settled("troubleshooter"), ("claude", "model-t", None))

    def test_pair_sets_are_named_and_the_default_set_needs_no_table(self):
        self.write(ONE_TOOL + '[pairs.planning.writer]\nmodel = "model-plan"\n')

        self.assertEqual(self.settled("peer-writer", "planning"), ("copilot", "model-plan", None))
        self.assertEqual(self.settled("peer-reviewer", "planning"), ("copilot", "model-a", None))
        self.assertEqual(self.settled("peer-writer"), ("copilot", "model-a", None))
        with self.assertRaisesRegex(store.StoreError, "no pair set named other; pair sets defined: default, planning"):
            self.settled("peer-writer", "other")
        self.assertEqual(
            store.role_slots(store.configuration([self.path])),
            [
                ("coordinator", None),
                ("coordinator-reviewer", None),
                ("troubleshooter", None),
                ("sys-q", None),
                ("peer-writer", "default"),
                ("peer-reviewer", "default"),
                ("peer-writer", "planning"),
                ("peer-reviewer", "planning"),
            ],
        )

    def test_a_role_with_no_tool_or_no_model_is_refused_naming_where_to_set_it_and_nothing_is_substituted(self):
        self.write("")
        with self.assertRaises(store.StoreError) as caught:
            self.settled("coordinator")
        self.assertIn("no tool is set for coordinator: set roles.coordinator.provider or defaults.provider in", str(caught.exception))
        self.assertIn(str(self.path), str(caught.exception))

        self.write('[defaults]\nprovider = "copilot"\n[models]\ncodex = "model-c"\n')
        with self.assertRaises(store.StoreError) as caught:
            self.settled("peer-reviewer")
        self.assertIn("no model is set for peer-reviewer of pair set default: set pairs.default.reviewer.model or models.copilot in", str(caught.exception))

    def test_a_campaigns_file_replaces_only_the_keys_it_sets_for_a_role(self):
        campaign = self.campaign()
        files = store.configuration_files(self.home, campaign)
        self.write(ONE_TOOL + '[roles.coordinator]\nmodel = "model-big"\neffort = "high"\n[pairs.default.writer]\nmodel = "model-fast"\n')
        self.write('[roles.coordinator]\nmodel = "model-here"\n[pairs.default.reviewer]\neffort = "low"\n', files[1])

        self.assertEqual(self.settled("coordinator", files=files), ("copilot", "model-here", "high"))
        self.assertEqual(self.settled("peer-writer", files=files), ("copilot", "model-fast", None))
        self.assertEqual(self.settled("peer-reviewer", files=files), ("copilot", "model-a", "low"))
        self.assertEqual(self.settled("coordinator"), ("copilot", "model-big", "high"))

    def test_a_malformed_role_is_refused_with_its_file_and_key(self):
        cases = {
            '[roles.boss]\nmodel = "m"\n': "roles.boss is not a role; the roles set here are: coordinator, coordinator-reviewer, troubleshooter",
            '[roles.peer-writer]\nmodel = "m"\n': r"peer-writer is set for a pair set, under \[pairs.NAME.writer\], not under roles",
            '[roles.coordinator]\ntool = "copilot"\n': "unknown key roles.coordinator.tool",
            '[roles.coordinator]\nprovider = "other"\n': "roles.coordinator.provider is 'other'; known providers:",
            '[roles.coordinator]\nmodel = 3\n': "roles.coordinator.model must be a non-empty string",
            '[roles]\ncoordinator = "copilot"\n': "roles.coordinator must be a table",
            '[pairs.default.editor]\nmodel = "m"\n': "pairs.default.editor is not a member of a pair; the members are: writer, reviewer",
            '[pairs.Big_Set.writer]\nmodel = "m"\n': "pair set name 'Big_Set' must be lower-case words joined by single hyphens",
            '[defaults]\nprovider = "other"\n': "defaults.provider is 'other'; known providers:",
            '[defaults]\nmodel = "m"\n': "unknown key defaults.model",
            '[models]\ncopilot = " padded "\n': "models.copilot must have no space before or after it",
            '[roles.coordinator]\neffort = "two\\nlines"\n': "roles.coordinator.effort must be at most 200 characters on one line",
        }
        for text, message in cases.items():
            with self.subTest(text=text):
                self.write(text)
                with self.assertRaisesRegex(store.StoreError, message) as caught:
                    store.configuration([self.path])
                self.assertIn(str(self.path), str(caught.exception))

    def test_an_unknown_role_or_a_set_for_a_single_role_is_refused(self):
        self.write(ONE_TOOL)
        with self.assertRaisesRegex(store.StoreError, "unknown role 'boss'; the roles are: coordinator, coordinator-reviewer, troubleshooter, peer-writer, peer-reviewer"):
            self.settled("boss")
        with self.assertRaisesRegex(store.StoreError, "role coordinator belongs to no pair set"):
            self.settled("coordinator", "default")
        with self.assertRaisesRegex(store.StoreError, "pair set name 'Bad Name'"):
            self.settled("peer-writer", "Bad Name")


class AgentRoleTests(RoleCase):
    def test_an_agent_takes_a_role_or_a_profile_and_its_record_says_which(self):
        self.write(ONE_TOOL + '[profiles.main]\nprovider = "copilot"\n[pairs.planning.writer]\nmodel = "model-plan"\n')
        campaign = self.campaign()

        lead = store.add_agent(campaign, "lead", role="coordinator")
        writer = store.add_agent(campaign, "writer", role="peer-writer")
        planner = store.add_agent(campaign, "planner", role="peer-writer", set_name="planning")
        plain = store.add_agent(campaign, "plain", "main")

        self.assertEqual((lead["role"], lead["set"], lead["profile"]), ("coordinator", None, None))
        self.assertEqual((writer["role"], writer["set"]), ("peer-writer", "default"))
        self.assertEqual([store.assigned(agent) for agent in (lead, writer, planner, plain)], ["coordinator", "peer-writer of pair set default", "peer-writer of pair set planning", "profile main"])
        self.assertEqual(store.assignment(campaign, store.read_agent(campaign, "planner")).model, "model-plan")
        self.assertEqual(store.assignment(campaign, store.read_agent(campaign, "plain")).model, "model-a")

    def test_an_agent_is_not_added_with_a_role_that_cannot_run_or_with_both_or_neither(self):
        self.write('[profiles.main]\nprovider = "copilot"\nmodel = "model-a"\n')
        campaign = self.campaign()
        cases = [
            (dict(role="coordinator"), "no tool is set for coordinator"),
            (dict(role="boss"), "unknown role 'boss'"),
            (dict(role="coordinator", set_name="planning"), "role coordinator belongs to no pair set"),
            (dict(profile_name="main", role="coordinator"), "give the agent a role or a profile, not both"),
            (dict(), "give the agent a role or a profile, not both"),
            (dict(profile_name="main", set_name="planning"), "a pair set goes with a peer role, not with a profile"),
        ]
        for arguments, message in cases:
            with self.subTest(arguments=arguments):
                with self.assertRaisesRegex(store.StoreError, message):
                    store.add_agent(campaign, "alpha", **arguments)
                self.assertFalse(store.agent_directory(campaign, "alpha").exists())

    def test_an_agent_record_with_a_role_that_is_none_or_with_a_role_and_a_profile_is_refused(self):
        self.write(ONE_TOOL)
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", role="peer-writer")
        path = store.agent_directory(campaign, "alpha") / "agent.json"
        good = json.loads(path.read_text(encoding="utf-8"))
        for change, message in (
            ({"role": "boss"}, "role is 'boss', not one of"),
            ({"profile": "main"}, "it has both a role and a profile"),
            ({"role": "coordinator"}, "set does not name a pair set of a peer role"),
            ({"set": "Bad Name"}, "set does not name a pair set of a peer role"),
            ({"role": None}, "profile is not a name"),
        ):
            with self.subTest(change=change):
                path.write_text(json.dumps({**good, **change}), encoding="utf-8")
                with self.assertRaisesRegex(store.StoreError, message):
                    store.read_agent(campaign, "alpha")

    def test_an_agent_made_before_roles_is_read_as_having_its_profile(self):
        self.write(ONE_TOOL + '[profiles.main]\nprovider = "copilot"\n')
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        path = store.agent_directory(campaign, "alpha") / "agent.json"
        old = {key: value for key, value in json.loads(path.read_text(encoding="utf-8")).items() if key not in ("role", "set", "session_provider")}
        path.write_text(json.dumps(old), encoding="utf-8")

        agent = store.read_agent(campaign, "alpha")

        self.assertEqual(store.assigned(agent), "profile main")
        self.assertEqual(store.assignment(campaign, agent).model, "model-a")


class EditTests(RoleCase):
    def test_every_setting_of_a_new_file_can_be_set_in_place_of_its_commented_line_and_the_comments_stay(self):
        store.create_configuration(self.home)
        template = self.path.read_text(encoding="utf-8")
        self.assertEqual(tomllib.loads(template), {"defaults": {}, "models": {}, "roles": {role: {} for role in store.ROLES}, "pairs": {"default": {"writer": {}, "reviewer": {}}}})
        changes = {"defaults.provider": "copilot", "models.copilot": "model-a", "models.codex": "model-c"}
        for table in ("roles.coordinator", "roles.coordinator-reviewer", "roles.troubleshooter", "pairs.default.writer", "pairs.default.reviewer"):
            changes.update({f"{table}.provider": "codex", f"{table}.model": f"model for {table}", f"{table}.effort": "high"})

        store.set_values(self.path, changes)

        text = self.path.read_text(encoding="utf-8")
        self.assertEqual(len(text.splitlines()), len(template.splitlines()))
        self.assertEqual([line for line in text.splitlines() if line.startswith("# ") and "=" not in line], [line for line in template.splitlines() if line.startswith("# ") and "=" not in line])
        self.assertIn('[roles.coordinator]\nprovider = "codex"\nmodel = "model for roles.coordinator"\neffort = "high"\n', text)
        self.assertIn('# [profiles.extra]\n# provider = "copilot"\n# model = ""\n# effort = "high"\n', text)
        self.assertEqual(self.settled("peer-reviewer"), ("codex", "model for pairs.default.reviewer", "high"))
        self.assertEqual(self.settled("coordinator"), ("codex", "model for roles.coordinator", "high"))

    def test_a_value_is_changed_where_it_stands_added_after_its_tables_last_key_or_in_a_new_table_at_the_end(self):
        self.write('# mine\n[models]\ncopilot = "old"  # the fast one\n\n# about roles\n[roles.coordinator]\n  model = "m1"\n\n# closing words\n')

        store.set_values(self.path, {"models.copilot": "new", "roles.coordinator.effort": "high", "roles.coordinator.model": "m2", "pairs.planning.writer.model": "m3"})

        self.assertEqual(
            self.path.read_text(encoding="utf-8"),
            '# mine\n[models]\ncopilot = "new"  # the fast one\n\n# about roles\n[roles.coordinator]\n  model = "m2"\neffort = "high"\n\n# closing words\n\n[pairs.planning.writer]\nmodel = "m3"\n',
        )

    def test_a_comment_after_a_value_and_a_commented_line_the_operator_wrote_are_kept(self):
        text = "[models]\ncopilot = 'old' # approved for the production campaign\ncodex = \"a # b\"\t# not a comment inside the quotes\n# claude = \"kept for later\"\n"
        self.write(text)

        store.set_values(self.path, {"models.copilot": "new", "models.codex": "c", "models.claude": "now"})

        self.assertEqual(
            self.path.read_text(encoding="utf-8"),
            '[models]\ncopilot = "new" # approved for the production campaign\ncodex = "c"\t# not a comment inside the quotes\nclaude = "now"\n# claude = "kept for later"\n',
        )

    def test_a_change_that_changes_nothing_writes_nothing_and_a_real_change_keeps_each_lines_own_ending(self):
        campaign = self.campaign()
        own = campaign.directory / "config.toml"
        store.set_values(own, {"roles.coordinator.model": None})
        self.assertFalse(own.exists())

        mixed = b'[models]\r\ncopilot = "a"\n\n[roles.coordinator]\r\nmodel = "m"\r\n\n\n'
        self.path.write_bytes(mixed)
        stamp = self.path.stat().st_mtime_ns
        store.set_values(self.path, {"roles.troubleshooter.model": None, "models.copilot": "a"})
        self.assertEqual((self.path.read_bytes(), self.path.stat().st_mtime_ns), (mixed, stamp))

        store.set_values(self.path, {"models.copilot": "b", "roles.coordinator.effort": "high"})
        self.assertEqual(self.path.read_bytes(), b'[models]\r\ncopilot = "b"\n\n[roles.coordinator]\r\nmodel = "m"\r\neffort = "high"\r\n\n\n')

    def test_a_key_is_added_after_a_last_line_that_has_no_line_feed(self):
        self.path.write_bytes(b'[models]\ncopilot = "a"')
        store.set_values(self.path, {"models.codex": "c"})
        self.assertEqual(self.path.read_bytes(), b'[models]\ncopilot = "a"\ncodex = "c"\n')

    def test_a_change_based_on_a_value_that_has_since_changed_is_refused(self):
        self.write(ONE_TOOL + '[roles.coordinator]\nmodel = "first"\n')
        store.set_values(self.path, {"roles.coordinator.model": "second"}, seen={"roles.coordinator.model": "first"})
        before = self.path.read_text(encoding="utf-8")

        with self.assertRaisesRegex(store.StoreError, "roles.coordinator.model in .* is now 'second', changed since it was read here; nothing was saved"):
            store.set_values(self.path, {"roles.coordinator.model": "third"}, seen={"roles.coordinator.model": "first"})
        with self.assertRaisesRegex(store.StoreError, "roles.coordinator.effort in .* is now not set, changed since it was read here"):
            store.set_values(self.path, {"roles.coordinator.effort": "low"}, seen={"roles.coordinator.effort": "high"})

        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        store.set_values(self.path, {"roles.coordinator.effort": "low"}, seen={"roles.coordinator.effort": None, "roles.coordinator.model": "second"})
        self.assertEqual(self.settled("coordinator"), ("copilot", "second", "low"))

    def test_a_file_another_program_saves_during_the_change_is_not_replaced(self):
        self.write(ONE_TOOL)
        saved_by_editor = ONE_TOOL + "# saved by an editor meanwhile\n"
        checked = store._checked

        def check_then_save(path, data):
            found = checked(path, data)
            if "codex" in data.get("models", {}):
                # The moment after hammer accepted the new text and before it writes.
                self.write(saved_by_editor)
            return found

        with mock.patch.object(store, "_checked", check_then_save):
            with self.assertRaisesRegex(store.StoreError, "was changed by another program while hammer was changing it; nothing was written"):
                store.set_values(self.path, {"models.codex": "c"})
        self.assertEqual(self.path.read_text(encoding="utf-8"), saved_by_editor)

    def test_a_new_file_is_not_written_over_one_that_a_change_is_creating(self):
        guard = store.take_guard(self.path.with_name("config.toml.guard"))
        self.addCleanup(store.drop_guard, guard)
        with mock.patch.object(store, "_GUARD_SECONDS", 0.2):
            with self.assertRaisesRegex(store.StoreError, "is being changed by another hammer process; nothing was changed"):
                store.create_configuration(self.home)
        self.assertFalse(self.path.exists())

    def test_removing_a_value_removes_its_line_and_leaves_what_it_falls_back_on(self):
        self.write(ONE_TOOL + '[roles.coordinator]\nmodel = "model-big"\neffort = "high"\n')

        store.set_values(self.path, {"roles.coordinator.model": None, "roles.troubleshooter.model": None})

        self.assertEqual(self.path.read_text(encoding="utf-8"), ONE_TOOL + '[roles.coordinator]\neffort = "high"\n')
        self.assertEqual(self.settled("coordinator"), ("copilot", "model-a", "high"))

    def test_a_value_set_again_after_removal_does_not_land_in_a_commented_out_table(self):
        store.create_configuration(self.home)
        store.set_values(self.path, {"pairs.default.reviewer.model": "one"})
        store.set_values(self.path, {"pairs.default.reviewer.model": None})

        store.set_values(self.path, {"pairs.default.reviewer.model": "two"})

        text = self.path.read_text(encoding="utf-8")
        self.assertIn('[pairs.default.reviewer]\nmodel = "two"\n# provider = ""\n# effort = ""\n', text)
        self.assertIn('# [profiles.extra]\n# provider = "copilot"\n# model = ""\n', text)

    def test_a_file_that_is_not_there_is_created_and_windows_line_endings_are_kept(self):
        campaign = self.campaign()
        path = campaign.directory / "config.toml"
        store.set_values(path, {"roles.coordinator.model": "model-here"})
        self.assertEqual(path.read_bytes(), b'[roles.coordinator]\nmodel = "model-here"\n')

        self.path.write_bytes(b'[models]\r\ncopilot = "a"\r\n')
        store.set_values(self.path, {"models.codex": "c"})
        self.assertEqual(self.path.read_bytes(), b'[models]\r\ncopilot = "a"\r\ncodex = "c"\r\n')

    def test_a_value_with_quotes_backslashes_or_other_scripts_is_read_back_exactly(self):
        value = 'mod"el\\name é 模型 😀'
        store.set_values(self.path, {"models.copilot": value})
        self.assertEqual(store.configuration([self.path]).models["copilot"], value)

    def test_a_change_hammer_cannot_make_safely_or_that_makes_the_file_unusable_changes_nothing(self):
        cases = [
            ('roles.coordinator.model = "dotted"\n', {"roles.coordinator.model": "new"}, "is written in a way hammer cannot change safely; change roles.coordinator.model there in a text editor"),
            ('["roles"."coordinator"]\nmodel = "quoted"\n', {"roles.coordinator.model": None}, "cannot change safely"),
            ('[models]\ncopilot = """\n[roles.coordinator]\n"""\n', {"roles.coordinator.model": "new"}, "models.copilot must have no space before or after it"),
            ('[models]\ncopilot = """three quotes"""\n', {"models.copilot": "new"}, "cannot change safely"),
            ('[models]\ncopilot = "a" "b"\n', {"models.codex": "new"}, "cannot be read as TOML"),
            ('[models]\ncopilot = " padded "\n', {"models.codex": "new"}, "models.copilot must have no space before or after it"),
            ('[profiles.main]\nmodel = "m"\n', {"models.copilot": "new"}, "profiles.main.provider is missing"),
            ("[models\n", {"models.copilot": "new"}, "cannot be read as TOML"),
            ('[profiles.main]\nprovider = "copilot"\n', {"profiles.main.provider": None}, "profiles.main.provider is missing"),
        ]
        for text, changes, message in cases:
            with self.subTest(text=text):
                self.write(text)
                with self.assertRaisesRegex(store.StoreError, message):
                    store.set_values(self.path, changes)
                self.assertEqual(self.path.read_text(encoding="utf-8"), text)

    def test_a_key_that_is_not_a_setting_or_a_value_it_cannot_hold_is_refused_before_the_file_is_read(self):
        self.write("this is not TOML [")
        cases = [
            ("roles.boss.model", "m", "roles.boss.model is not a setting; the settings are"),
            ("roles.peer-writer.model", "m", "is not a setting"),
            ("pairs.default.editor.model", "m", "is not a setting"),
            ("pairs.Bad.writer.model", "m", "is not a setting"),
            ("models.other", "m", "is not a setting"),
            ("settings.x", "m", "is not a setting"),
            ("roles.coordinator.model", "", "roles.coordinator.model must be a non-empty string; remove the setting to leave it unset"),
            ("roles.coordinator.model", " padded ", "roles.coordinator.model must have no space before or after it"),
            ("roles.coordinator.model", "two\nlines", "must be at most 200 characters on one line"),
            ("roles.coordinator.model", "m" * 201, "must be at most 200 characters on one line"),
            ("roles.coordinator.provider", "other", "roles.coordinator.provider is 'other'; known providers:"),
            ("defaults.provider", "other", "defaults.provider is 'other'; known providers:"),
        ]
        for key, value, message in cases:
            with self.subTest(key=key, value=value):
                with self.assertRaisesRegex(store.StoreError, message):
                    store.set_values(self.path, {key: value})
        self.assertEqual(self.path.read_text(encoding="utf-8"), "this is not TOML [")

    def test_a_change_waits_for_another_process_changing_the_same_file_and_gives_up_without_writing(self):
        self.write(ONE_TOOL)
        guard = store.take_guard(self.path.with_name("config.toml.guard"))
        self.addCleanup(store.drop_guard, guard)
        with mock.patch.object(store, "_GUARD_SECONDS", 0.2):
            with self.assertRaisesRegex(store.StoreError, "is being changed by another hammer process; nothing was changed"):
                store.set_values(self.path, {"models.copilot": "new"})
        self.assertEqual(self.path.read_text(encoding="utf-8"), ONE_TOOL)


class RoleCommandTests(RoleCase):
    def run_cli(self, *arguments):
        output, errors = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"HAMMER_HOME": str(self.home)}), contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            status = cli.main(list(arguments))
        return status, output.getvalue(), errors.getvalue()

    def test_roles_are_set_from_the_command_line_shown_and_given_to_agents(self):
        self.assertEqual(self.run_cli("config", "init")[0], 0)
        for key, value in (("defaults.provider", "copilot"), ("models.copilot", "model-a"), ("roles.coordinator.model", "model-big"), ("pairs.planning.reviewer.effort", "high")):
            status, output, errors = self.run_cli("config", "set", key, value)
            self.assertEqual((status, errors), (0, ""))
            self.assertIn(f"Set {key} in {self.path}", output)

        status, output, _errors = self.run_cli("config", "show")

        self.assertEqual(status, 0)
        self.assertIn("Default tool: copilot\n", output)
        self.assertIn("  coordinator: copilot, model model-big\n", output)
        self.assertIn("  troubleshooter: copilot, model model-a\n", output)
        self.assertIn("  peer-writer of pair set default: copilot, model model-a\n", output)
        self.assertIn("  peer-reviewer of pair set planning: copilot, model model-a, effort high\n", output)

        self.assertEqual(self.run_cli("campaign", "new", "work", "--workspace", str(self.workspace))[0], 0)
        self.assertEqual(
            self.run_cli("agent", "add", "work", "lead", "--role", "coordinator")[1],
            'Added agent lead as coordinator: copilot, model model-big\nNext, give it work: hammer agent send work lead "what to do"\n',
        )
        self.assertTrue(
            self.run_cli("agent", "add", "work", "checker", "--role", "peer-reviewer", "--set", "planning")[1].startswith(
                "Added agent checker as peer-reviewer of pair set planning: copilot, model model-a, effort high\n"
            )
        )
        self.assertIn("  lead: idle, coordinator, 0 turns\n", self.run_cli("campaign", "status", "work")[1])

    def test_a_campaign_keeps_its_own_values_and_a_removed_one_falls_back(self):
        self.write(ONE_TOOL + '[roles.coordinator]\nmodel = "model-big"\n')
        self.run_cli("campaign", "new", "work", "--workspace", str(self.workspace))
        own = self.home / "campaigns" / "work" / "config.toml"

        self.assertEqual(self.run_cli("config", "set", "roles.coordinator.model", "model-here", "--campaign", "work")[0], 0)
        self.assertIn("  coordinator: copilot, model model-here\n", self.run_cli("config", "show", "work")[1])
        self.assertIn("  coordinator: copilot, model model-big\n", self.run_cli("config", "show")[1])
        status, output, _errors = self.run_cli("config", "unset", "roles.coordinator.model", "--campaign", "work")

        self.assertEqual(status, 0)
        self.assertIn(f"Removed roles.coordinator.model in {own}", output)
        self.assertIn("  coordinator: copilot, model model-big\n", self.run_cli("config", "show", "work")[1])

    def test_role_mistakes_are_reported_in_one_line_with_status_1(self):
        self.write('[models]\ncopilot = "model-a"\n')
        self.run_cli("campaign", "new", "work", "--workspace", str(self.workspace))
        cases = {
            ("agent", "add", "work", "lead", "--role", "coordinator"): "no tool is set for coordinator: set roles.coordinator.provider or defaults.provider in",
            ("agent", "add", "work", "other", "--role", "troubleshooter"): "Type: hammer config set defaults.provider TOOL   (TOOL is one of: codex, copilot, claude, antigravity, grok)",
            ("agent", "add", "work", "lead", "--role", "peer-writer", "--set", "missing"): "no pair set named missing",
            ("config", "set", "roles.boss.model", "m"): "roles.boss.model is not a setting",
            ("config", "set", "defaults.provider", "other"): "defaults.provider is 'other'; known providers:",
            ("config", "set", "models.copilot", "m", "--campaign", "missing"): "no campaign named missing",
        }
        for arguments, message in cases.items():
            with self.subTest(arguments=arguments):
                status, _output, errors = self.run_cli(*arguments)
                self.assertEqual(status, 1)
                self.assertIn(message, errors)
                # One line says what is wrong; a second may name the command that puts it right.
                self.assertEqual(len([line for line in errors.splitlines() if not line.startswith("  Type: ")]), 1)
        self.assertEqual(self.path.read_text(encoding="utf-8"), '[models]\ncopilot = "model-a"\n')


class RoleTurnTests(RoleCase):
    def run_engine(self, campaign):
        return stand_in.make_engine(campaign, self.state).run()

    def command(self, campaign, number, name="lead"):
        return json.loads((store.turn_directory(campaign, name, number) / "command.json").read_text(encoding="utf-8"))

    def test_a_turn_asks_for_its_roles_model_and_a_change_applies_from_the_next_turn_in_the_same_session(self):
        self.write(ONE_TOOL + '[roles.coordinator]\nmodel = "model-big"\n')
        campaign = self.campaign()
        store.add_agent(campaign, "lead", role="coordinator")
        store.queue(campaign, "lead", "say: one")
        self.assertEqual(self.run_engine(campaign), [])

        store.set_values(self.path, {"roles.coordinator.model": "model-bigger"})
        store.queue(campaign, "lead", "say: two")
        self.assertEqual(self.run_engine(campaign), [])

        first, second = self.command(campaign, 1), self.command(campaign, 2)
        self.assertEqual((first["requested"]["model"], first["requested"]["resume"], first["chosen_by"]), ("model-big", False, "coordinator"))
        self.assertEqual((second["requested"]["model"], second["requested"]["resume"]), ("model-bigger", True))
        self.assertEqual(second["requested"]["session"], first["requested"]["session"])
        agent = store.read_agent(campaign, "lead")
        self.assertEqual((agent["session_provider"], len(agent["sessions"])), ("copilot", 1))

    def test_a_role_moved_to_another_tool_starts_a_fresh_session_from_the_records(self):
        self.write(ONE_TOOL + 'codex = "model-c"\n')
        campaign = self.campaign()
        store.add_agent(campaign, "lead", role="coordinator")
        store.queue(campaign, "lead", "say: one")
        self.assertEqual(self.run_engine(campaign), [])

        store.set_values(self.path, {"roles.coordinator.provider": "codex"})
        store.queue(campaign, "lead", "say: two")
        self.assertEqual(self.run_engine(campaign), [])

        second = self.command(campaign, 2)
        self.assertEqual((second["requested"]["provider"], second["requested"]["model"], second["requested"]["resume"]), ("codex", "model-c", False))
        self.assertEqual(second["renewed_because"], "the agent's tool was changed from copilot to codex")
        self.assertNotEqual(second["requested"]["session"], self.command(campaign, 1)["requested"]["session"])
        brief = (store.turn_directory(campaign, "lead", 2) / "brief.md").read_text(encoding="utf-8")
        self.assertIn("## You are continuing earlier work in a fresh session", brief)
        self.assertIn("say: one", brief)
        # The turn ran on the other tool, which names its own session, and the next turn continues that session.
        result = engine.read_result(campaign, "lead", 2)
        self.assertEqual((result["outcome"], result["provider"], result["reply"]), ("completed", "codex", "turn 1: say: two"))
        agent = store.read_agent(campaign, "lead")
        self.assertEqual((agent["session_provider"], agent["session"], len(agent["sessions"])), ("codex", result["session"], 2))
        store.queue(campaign, "lead", "say: three")
        self.assertEqual(self.run_engine(campaign), [])
        third = self.command(campaign, 3)
        self.assertEqual((third["requested"]["provider"], third["requested"]["resume"], third["requested"]["session"]), ("codex", True, result["session"]))
        self.assertEqual(engine.read_result(campaign, "lead", 3)["reply"], "turn 2: say: three")

    def test_an_agent_made_before_the_sessions_tool_was_recorded_does_not_resume_it_with_another_tool(self):
        self.write(ONE_TOOL + 'codex = "model-c"\n[profiles.main]\nprovider = "copilot"\n')
        campaign = self.campaign()
        store.add_agent(campaign, "lead", "main")
        store.queue(campaign, "lead", "say: one")
        self.assertEqual(self.run_engine(campaign), [])
        path = store.agent_directory(campaign, "lead") / "agent.json"
        old = {key: value for key, value in json.loads(path.read_text(encoding="utf-8")).items() if key not in ("role", "set", "session_provider")}
        path.write_text(json.dumps(old), encoding="utf-8")

        store.queue(campaign, "lead", "say: two")
        self.assertEqual(self.run_engine(campaign), [])
        self.assertTrue(self.command(campaign, 2)["requested"]["resume"])
        self.assertEqual(store.read_agent(campaign, "lead")["session_provider"], "copilot")

        path.write_text(json.dumps(old), encoding="utf-8")
        store.set_values(self.path, {"profiles.main.provider": "codex"})
        store.queue(campaign, "lead", "say: three")
        self.run_engine(campaign)
        third = self.command(campaign, 3)
        self.assertEqual((third["requested"]["resume"], third["renewed_because"]), (False, "the agent's tool was changed from copilot to codex"))

    def test_a_session_whose_tool_is_not_on_record_anywhere_is_not_resumed(self):
        self.write(ONE_TOOL)
        campaign = self.campaign()
        store.add_agent(campaign, "lead", role="coordinator")
        store.queue(campaign, "lead", "say: one")
        self.assertEqual(self.run_engine(campaign), [])
        path = store.agent_directory(campaign, "lead") / "agent.json"
        old = {key: value for key, value in json.loads(path.read_text(encoding="utf-8")).items() if key != "session_provider"}
        path.write_text(json.dumps(old), encoding="utf-8")
        (store.turn_directory(campaign, "lead", 1) / "command.json").unlink()

        store.queue(campaign, "lead", "say: two")
        self.assertEqual(self.run_engine(campaign), [])

        second = self.command(campaign, 2)
        self.assertEqual((second["requested"]["resume"], second["renewed_because"]), (False, "the tool that made the agent's session is not on record"))

    def test_a_role_that_can_no_longer_run_refuses_the_turn_with_the_reason_and_keeps_the_input(self):
        self.write(ONE_TOOL)
        campaign = self.campaign()
        store.add_agent(campaign, "lead", role="coordinator")
        store.set_values(self.path, {"models.copilot": None})
        store.queue(campaign, "lead", "say: one")

        self.assertEqual(self.run_engine(campaign), ["lead"])

        agent = store.read_agent(campaign, "lead")
        self.assertEqual(agent["blocked"]["outcome"], "refused")
        self.assertIn("no model is set for coordinator: set roles.coordinator.model or models.copilot in", agent["blocked"]["reason"])
        store.set_values(self.path, {"roles.coordinator.model": "model-big"})
        store.retry(campaign, "lead")
        self.assertEqual(self.run_engine(campaign), [])
        self.assertEqual(self.command(campaign, 2)["requested"]["model"], "model-big")


if __name__ == "__main__":
    unittest.main()
