import contextlib
import hashlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hammer import cli, skills

BUNDLED = ["clarify-artifact", "hammer-coordinator", "hammer-pair", "write-for-agents", "write-for-humans"]
# Written for hammer: they say how an agent of a role works under it, and name nothing but hammer.
WRITTEN = ["hammer-coordinator", "hammer-pair"]
COPIED = [name for name in BUNDLED if name not in WRITTEN]


def valid_skill(name="example", description="Do one thing. Use when asked."):
    return {skills.SKILL_FILE: f"---\nname: {name}\ndescription: {description}\n---\n\n# Example\n".encode()}


class BundleTests(unittest.TestCase):
    def test_the_bundle_lists_its_skills_in_name_order(self):
        self.assertEqual([skill.name for skill in skills.bundled()], BUNDLED)

    def test_every_bundled_file_matches_its_recorded_digest(self):
        record = skills.provenance()
        for skill in skills.bundled():
            recorded = record["skills"][skill.name]["files"]
            with self.subTest(skill=skill.name):
                self.assertEqual(skill.origin, "written for hammer" if skill.name in WRITTEN else "copied unchanged")
                actual = {path: hashlib.sha256(data).hexdigest() for path, data in skill.files.items() if path != "LICENSE"}
                # A skill written for hammer is edited here: record its new digest in provenance.json with the change.
                self.assertEqual(actual, recorded)

    def test_a_copied_skill_carries_its_sources_license(self):
        for skill in skills.bundled():
            with self.subTest(skill=skill.name):
                if skill.name in WRITTEN:
                    # hammer's own skills are under hammer's license, and carry no other.
                    self.assertNotIn("LICENSE", skill.files)
                else:
                    self.assertIn(b"MIT License", skill.files["LICENSE"])

    def test_a_skill_written_for_hammer_says_what_the_runtime_does(self):
        from hammer import requests

        self.assertEqual(sorted(set(requests.METHODS.values())), WRITTEN)
        coordinator, pair = skills.text("hammer-coordinator"), skills.text("hammer-pair")
        self.assertTrue(coordinator.startswith("# Coordinate a hammer campaign\n"))
        self.assertTrue(pair.startswith("# Work in a hammer pair\n"))
        # Each kind, outcome and tag the skills name is one the runtime uses, so a change there is made here too.
        for kind in requests.KINDS:
            self.assertIn(f"kind {kind}", coordinator + pair)
        for word in (*requests.OUTCOMES, *requests.VERDICTS, requests.SILENT, requests.DISAGREED):
            self.assertIn(word, coordinator + pair)
        for tag in ("[hammer request N]", "[hammer reply to your turn T]", "[hammer notice, AGENT turn T]"):
            self.assertIn(tag, coordinator)
        self.assertIn({3: "three rounds"}[requests.ROUNDS], coordinator)
        self.assertIn({3: "three rounds"}[requests.ROUNDS], pair)
        for text in (coordinator, pair):
            self.assertLess(len(text), skills.SKILL_TEXT_LIMIT)

    def test_selecting_an_unknown_skill_names_the_available_ones(self):
        with self.assertRaisesRegex(skills.SkillError, "not in the bundle: nope; available: clarify-artifact"):
            skills.select(["nope"])
        self.assertEqual([skill.name for skill in skills.select([])], BUNDLED)
        self.assertEqual([skill.name for skill in skills.select(["write-for-humans"])], ["write-for-humans"])


class SkillRuleTests(unittest.TestCase):
    def test_a_well_formed_skill_has_no_problems(self):
        self.assertEqual(skills.skill_problems("example", valid_skill()), [])

    def test_each_rule_names_what_a_provider_would_reject(self):
        long_text = valid_skill()[skills.SKILL_FILE] + b"x" * skills.SKILL_TEXT_LIMIT
        for directory, files, expected in (
            ("example", {}, "SKILL.md is missing"),
            ("example", {skills.SKILL_FILE: b"# No frontmatter\n"}, "must start with a frontmatter block"),
            ("example", {skills.SKILL_FILE: b"---\nname: example\n"}, "not closed"),
            ("example", {skills.SKILL_FILE: b"---\nname: example\n  nested: x\n---\n"}, "unsupported frontmatter line"),
            ("example", {skills.SKILL_FILE: b"---\nname: example\nname: example\n---\n"}, "repeats 'name'"),
            ("example", {skills.SKILL_FILE: b"\xff\xfe"}, "codec"),
            ("other", valid_skill(), "differs from the directory name"),
            ("Example", valid_skill("Example"), "lower-case words"),
            ("a--b", valid_skill("a--b"), "lower-case words"),
            ("x" * 65, valid_skill("x" * 65), "at most 64"),
            ("example", valid_skill(description="x" * 1025), "longer than 1024"),
            ("example", valid_skill(description="Use <now>"), "angle bracket"),
            ("example", {skills.SKILL_FILE: b"---\nname: example\n---\n"}, "description is missing"),
            ("example", {skills.SKILL_FILE: b"---\nname: example\ndescription: d\ncompatibility: x\n---\n"}, "'compatibility' is not accepted"),
            ("example", {skills.SKILL_FILE: long_text}, "longer than 15000 characters"),
        ):
            with self.subTest(expected=expected):
                self.assertTrue(any(expected in problem for problem in skills.skill_problems(directory, files)))


class DestinationTests(unittest.TestCase):
    def test_each_provider_has_its_own_personal_and_project_directories(self):
        home = Path("/home/me")
        for provider, scope, environ, expected in (
            ("copilot", "user", {}, home / ".copilot" / "skills"),
            ("copilot", "user", {"COPILOT_HOME": "/elsewhere"}, Path("/elsewhere") / "skills"),
            ("copilot", "project", {}, Path("/repo") / ".github" / "skills"),
            ("claude", "user", {}, home / ".claude" / "skills"),
            ("claude", "user", {"CLAUDE_CONFIG_DIR": "/config"}, Path("/config") / "skills"),
            ("claude", "project", {}, Path("/repo") / ".claude" / "skills"),
            ("codex", "user", {}, home / ".agents" / "skills"),
            ("codex", "project", {}, Path("/repo") / ".agents" / "skills"),
            ("antigravity", "user", {}, home / ".agents" / "skills"),
            ("grok", "user", {}, home / ".grok" / "skills"),
            ("grok", "project", {}, Path("/repo") / ".grok" / "skills"),
        ):
            with self.subTest(provider=provider, scope=scope, environ=environ):
                self.assertEqual(skills.destination(provider, scope, "/repo", environ, home), expected)

    def test_a_directory_that_is_not_established_must_be_named(self):
        with self.assertRaisesRegex(skills.SkillError, "pass --dest"):
            skills.destination("antigravity", "project", "/repo", {}, Path("/home/me"))


class InstallationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name) / "skills"

    def statuses(self, outcomes):
        return {outcome.name: outcome.status for outcome in outcomes}

    def test_installing_copies_every_file_and_records_what_it_wrote(self):
        outcomes = skills.install(skills.bundled(), self.directory)
        self.assertEqual(self.statuses(outcomes), dict.fromkeys(BUNDLED, "installed"))
        for skill in skills.bundled():
            for path, data in skill.files.items():
                self.assertEqual((self.directory / skill.name / path).read_bytes(), data)
        manifest = json.loads((self.directory / skills.MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual((manifest["format"], manifest["version"]), (skills.MANIFEST_FORMAT, 1))
        self.assertEqual(sorted(manifest["skills"]), BUNDLED)
        self.assertEqual(self.statuses(skills.verify(self.directory)), dict.fromkeys(BUNDLED, "intact"))

    def test_installing_again_changes_nothing(self):
        skills.install(skills.bundled(), self.directory)
        before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in self.directory.rglob("*") if path.is_file()}
        self.assertEqual(self.statuses(skills.install(skills.bundled(), self.directory)), dict.fromkeys(BUNDLED, "unchanged"))
        self.assertEqual({path: (path.read_bytes(), path.stat().st_mtime_ns) for path in self.directory.rglob("*") if path.is_file()}, before)

    def test_a_skill_from_elsewhere_is_never_replaced_unasked(self):
        foreign = self.directory / "write-for-agents"
        foreign.mkdir(parents=True)
        (foreign / "SKILL.md").write_text("mine", encoding="utf-8")
        outcomes = skills.install(skills.bundled(), self.directory)
        self.assertEqual([(outcome.name, outcome.status) for outcome in outcomes], [("write-for-agents", "conflict")])
        self.assertIn("not installed by hammer", outcomes[0].detail)
        self.assertEqual((foreign / "SKILL.md").read_text(encoding="utf-8"), "mine")
        self.assertFalse((self.directory / "clarify-artifact").exists(), "a conflict must leave every skill uninstalled")

        self.assertEqual(self.statuses(skills.install(skills.bundled(), self.directory, force=True))["write-for-agents"], "replaced")
        self.assertEqual(self.statuses(skills.verify(self.directory)), dict.fromkeys(BUNDLED, "intact"))

    def test_local_changes_to_an_installed_skill_are_kept_unless_forced(self):
        skills.install(skills.select(COPIED), self.directory)
        edited = self.directory / "clarify-artifact" / "SKILL.md"
        edited.write_text("edited", encoding="utf-8")
        added = self.directory / "write-for-humans" / "notes.md"
        added.write_text("added", encoding="utf-8")
        (self.directory / "write-for-agents" / "references" / "writing-guidance.md").unlink()

        verified = {outcome.name: outcome for outcome in skills.verify(self.directory)}
        self.assertEqual({name: outcome.status for name, outcome in verified.items()}, dict.fromkeys(COPIED, "changed"))
        for action in (skills.install, lambda chosen, where: skills.uninstall(where, [skill.name for skill in chosen])):
            outcomes = action(skills.select(COPIED), self.directory)
            self.assertEqual(self.statuses(outcomes), dict.fromkeys(COPIED, "conflict"))
        self.assertEqual(edited.read_text(encoding="utf-8"), "edited")
        self.assertTrue(added.exists())

        self.assertEqual(self.statuses(skills.install(skills.select(COPIED), self.directory, force=True)), dict.fromkeys(COPIED, "replaced"))
        self.assertFalse(added.exists())

    def test_a_removed_skill_directory_is_reported_missing_and_reinstalled(self):
        skills.install(skills.select(["clarify-artifact"]), self.directory)
        (self.directory / "clarify-artifact" / "SKILL.md").unlink()
        (self.directory / "clarify-artifact" / "LICENSE").unlink()
        (self.directory / "clarify-artifact").rmdir()
        self.assertEqual(self.statuses(skills.verify(self.directory)), {"clarify-artifact": "missing"})
        self.assertEqual(self.statuses(skills.install(skills.select(["clarify-artifact"]), self.directory)), {"clarify-artifact": "installed"})

    def test_a_link_is_never_followed_or_removed(self):
        elsewhere = self.directory.parent / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "SKILL.md").write_text("linked", encoding="utf-8")
        self.directory.mkdir()
        link = self.directory / "clarify-artifact"
        try:
            os.symlink(elsewhere, link, target_is_directory=True)
        except OSError:
            if os.name != "nt":
                self.skipTest("this account cannot create symbolic links")
            # Windows accounts without the symbolic-link privilege can still
            # create junctions, which is what other installers leave behind.
            import _winapi

            _winapi.CreateJunction(str(elsewhere), str(link))
            self.addCleanup(os.rmdir, link)
        outcomes = skills.install(skills.select(["clarify-artifact"]), self.directory, force=True)
        self.assertEqual(self.statuses(outcomes), {"clarify-artifact": "conflict"})
        self.assertIn("link", outcomes[0].detail)
        self.assertTrue(os.path.lexists(link), "the link was removed")
        self.assertEqual((elsewhere / "SKILL.md").read_text(encoding="utf-8"), "linked")

    def test_a_link_inside_an_installed_skill_is_never_read_through_or_removed(self):
        skills.install(skills.select(["clarify-artifact"]), self.directory)
        elsewhere = self.directory.parent / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "kept.md").write_text("kept", encoding="utf-8")
        link = self.directory / "clarify-artifact" / "linked"
        try:
            os.symlink(elsewhere, link, target_is_directory=True)
        except OSError:
            if os.name != "nt":
                self.skipTest("this account cannot create symbolic links")
            import _winapi

            _winapi.CreateJunction(str(elsewhere), str(link))
        self.addCleanup(lambda: os.path.lexists(link) and os.rmdir(link))

        self.assertEqual(self.statuses(skills.verify(self.directory)), {"clarify-artifact": "changed"})
        self.assertIn("contains a link", skills.verify(self.directory)[0].detail)
        for action in (lambda: skills.install(skills.select(["clarify-artifact"]), self.directory, force=True), lambda: skills.uninstall(self.directory, force=True)):
            outcomes = action()
            self.assertEqual(self.statuses(outcomes), {"clarify-artifact": "conflict"})
            self.assertIn("contains a link", outcomes[0].detail)
            self.assertTrue(os.path.lexists(link), "the link was removed")
            self.assertEqual((elsewhere / "kept.md").read_text(encoding="utf-8"), "kept")

    def test_a_replacement_that_fails_leaves_the_copy_that_was_there(self):
        skills.install(skills.select(["clarify-artifact"]), self.directory)
        mine = self.directory / "clarify-artifact" / "SKILL.md"
        mine.write_text("my own edits", encoding="utf-8")
        manifest = (self.directory / skills.MANIFEST_NAME).read_text(encoding="utf-8")

        with mock.patch.object(skills, "_write_manifest", side_effect=OSError("the disk is full")):
            with self.assertRaisesRegex(skills.SkillError, "clarify-artifact could not be installed in .*the disk is full; the copy that was there is still in place"):
                skills.install(skills.select(["clarify-artifact"]), self.directory, force=True)
        self.assertEqual(mine.read_text(encoding="utf-8"), "my own edits")
        self.assertEqual((self.directory / skills.MANIFEST_NAME).read_text(encoding="utf-8"), manifest)
        self.assertEqual(sorted(entry.name for entry in self.directory.iterdir()), sorted(["clarify-artifact", skills.MANIFEST_NAME]))

        self.assertEqual(self.statuses(skills.install(skills.select(["clarify-artifact"]), self.directory, force=True)), {"clarify-artifact": "replaced"})
        self.assertEqual(self.statuses(skills.verify(self.directory)), {"clarify-artifact": "intact"})
        self.assertEqual(sorted(entry.name for entry in self.directory.iterdir()), sorted(["clarify-artifact", skills.MANIFEST_NAME]))

    def test_a_skill_named_twice_is_removed_once(self):
        skills.install(skills.bundled(), self.directory)
        outcomes = skills.uninstall(self.directory, ["clarify-artifact", "clarify-artifact"])
        self.assertEqual([(outcome.name, outcome.status) for outcome in outcomes], [("clarify-artifact", "removed")])

    def test_uninstalling_removes_only_what_hammer_installed(self):
        skills.install(skills.bundled(), self.directory)
        other = self.directory / "someone-elses"
        other.mkdir()
        self.assertEqual(self.statuses(skills.uninstall(self.directory, ["clarify-artifact"])), {"clarify-artifact": "removed"})
        self.assertFalse((self.directory / "clarify-artifact").exists())
        self.assertEqual(sorted(self.statuses(skills.verify(self.directory))), BUNDLED[1:])
        with self.assertRaisesRegex(skills.SkillError, "not installed by hammer"):
            skills.uninstall(self.directory, ["someone-elses"])

        self.assertEqual(self.statuses(skills.uninstall(self.directory)), dict.fromkeys(BUNDLED[1:], "removed"))
        self.assertFalse((self.directory / skills.MANIFEST_NAME).exists())
        self.assertTrue(other.exists())

    def test_an_unreadable_manifest_stops_every_action_and_is_left_alone(self):
        self.directory.mkdir()
        manifest = self.directory / skills.MANIFEST_NAME
        for content in ("{", "[]", '{"format": "something else", "version": 1, "skills": {}}', '{"format": "hammer skill installation", "version": 2, "skills": {}}', '{"format": "hammer skill installation", "version": 1, "skills": {"x": {}}}'):
            manifest.write_text(content, encoding="utf-8")
            for action in (lambda: skills.install(skills.bundled(), self.directory, force=True), lambda: skills.verify(self.directory), lambda: skills.uninstall(self.directory)):
                with self.subTest(content=content), self.assertRaisesRegex(skills.SkillError, "left unchanged"):
                    action()
            self.assertEqual(manifest.read_text(encoding="utf-8"), content)


class SkillCommandTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name) / "skills"

    def run_cli(self, *arguments):
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            status = cli.main(["skills", *arguments])
        return status, output.getvalue(), errors.getvalue()

    def test_list_names_each_skill_and_where_it_came_from(self):
        status, output, _ = self.run_cli("list")
        self.assertEqual(status, 0)
        self.assertIn("write-for-agents (copied unchanged): Write or substantially revise prose", output)

    def test_install_verify_and_uninstall_report_each_skill(self):
        destination = ("--dest", str(self.directory))
        self.assertEqual(self.run_cli("install", "clarify-artifact", *destination)[:2], (0, "clarify-artifact: installed\n"))
        self.assertEqual(self.run_cli("verify", *destination)[:2], (0, "clarify-artifact: intact\n"))
        (self.directory / "clarify-artifact" / "SKILL.md").write_text("edited", encoding="utf-8")
        status, output, errors = self.run_cli("verify", *destination)
        self.assertEqual((status, errors), (1, ""))
        self.assertIn("clarify-artifact: changed (was changed after hammer installed it)", output)
        status, output, errors = self.run_cli("uninstall", *destination)
        self.assertEqual(status, 1)
        self.assertIn("clarify-artifact: conflict", output)
        self.assertIn("Nothing was changed", errors)
        self.assertEqual(self.run_cli("uninstall", "--force", *destination)[:2], (0, "clarify-artifact: removed\n"))
        self.assertEqual(self.run_cli("verify", *destination)[0], 0)

    def test_a_project_installation_goes_to_the_providers_project_directory(self):
        project = self.directory.parent
        status, _, _ = self.run_cli("install", "clarify-artifact", "--provider", "copilot", "--scope", "project", "--project", str(project))
        self.assertEqual(status, 0)
        self.assertTrue((project / ".github" / "skills" / "clarify-artifact" / "SKILL.md").is_file())

    def test_mistakes_are_reported_without_a_traceback(self):
        for arguments, expected in (
            (("install",), "--provider or --dest"),
            (("install", "nope", "--dest", str(self.directory)), "not in the bundle"),
            (("install", "--provider", "antigravity", "--scope", "project"), "pass --dest"),
        ):
            with self.subTest(arguments=arguments):
                status, _, errors = self.run_cli(*arguments)
                self.assertEqual(status, 1)
                self.assertIn(expected, errors)


if __name__ == "__main__":
    unittest.main()
