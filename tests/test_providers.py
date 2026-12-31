import contextlib
import dataclasses
import io
import unittest
from pathlib import Path
from unittest.mock import patch

from hammer import cli, providers

FIXTURES = Path(__file__).parent / "fixtures"
COPILOT_HELP = (FIXTURES / "copilot-1.0.125-help.txt").read_text(encoding="utf-8")


def answering(version, help_text):
    """A probe runner that answers --version and the help command from fixed text."""

    def run(argv, environment):
        return (version if argv[1:] == ["--version"] else help_text), None

    return run


class DiscoveryTests(unittest.TestCase):
    def test_discovery_reports_each_provider_once(self):
        def which(name):
            return "/bin/codex" if name == "codex" else None

        with patch("hammer.providers.shutil.which", side_effect=which):
            found = providers.discover()
        self.assertEqual([item.key for item, _ in found], ["codex", "copilot", "claude", "antigravity", "grok"])
        self.assertEqual(found[0][1], "/bin/codex")
        self.assertTrue(all(path is None for _, path in found[1:]))

    def test_a_provider_is_found_under_any_of_its_executable_names(self):
        with patch("hammer.providers.shutil.which", side_effect=lambda name: "/bin/antigravity" if name == "antigravity" else None):
            self.assertEqual(providers.locate(providers.provider("antigravity")), "/bin/antigravity")

    def test_unknown_provider_names_the_known_ones(self):
        with self.assertRaisesRegex(ValueError, "known providers: codex, copilot"):
            providers.provider("gemini")


class VersionTests(unittest.TestCase):
    def test_versions_are_read_from_each_tools_own_wording(self):
        for text, expected in (
            ("GitHub Copilot CLI 1.0.125.\nRun 'copilot update' to check for updates.", (1, 0, 125)),
            ("codex-cli 0.180.0", (0, 180, 0)),
            ("2.1.358 (Claude Code)", (2, 1, 358)),
            ("grok 1.0.122 (6601fc1d2a9d) [stable]", (1, 0, 122)),
            ("1.0.125-1.unstable.r49385676310.g5d55d6d", (1, 0, 125)),
            ("no version here", None),
            ("", None),
        ):
            with self.subTest(text=text):
                self.assertEqual(providers.parse_version(text), expected)


class ProbeTests(unittest.TestCase):
    def probe_copilot(self, version, help_text=COPILOT_HELP):
        with patch("hammer.providers.shutil.which", return_value="/bin/copilot"):
            return providers.probe(providers.provider("copilot"), run=answering(version, help_text))

    def test_copilot_at_its_baseline_documents_every_capability(self):
        result = self.probe_copilot("GitHub Copilot CLI 1.0.125.")
        self.assertEqual(result.version, (1, 0, 125))
        self.assertEqual(result.standing, "at or above baseline 1.0.125")
        self.assertTrue(all(result.capabilities.values()), result.capabilities)
        self.assertTrue(result.ready)

    def test_an_older_version_is_reported_but_judged_by_its_capabilities(self):
        result = self.probe_copilot("GitHub Copilot CLI 1.0.117.")
        self.assertEqual(result.standing, "older than baseline 1.0.125")
        self.assertTrue(result.ready)

    def test_a_missing_required_capability_makes_the_provider_not_ready(self):
        without_resume = "\n".join(line for line in COPILOT_HELP.splitlines() if "--resume" not in line)
        result = self.probe_copilot("GitHub Copilot CLI 1.0.125.", without_resume)
        self.assertEqual(result.missing, ("resume",))
        self.assertFalse(result.ready)

    def test_an_option_is_not_matched_inside_a_longer_option_or_a_description(self):
        help_text = "Options:\n      --model-list\n      --other  see also --model\n"
        result = self.probe_copilot("1.0.125", help_text)
        self.assertFalse(result.capabilities["model"])

    def test_a_failed_probe_command_is_a_problem_not_a_missing_capability(self):
        def run(argv, environment):
            return "", "--help exited with status 1"

        with patch("hammer.providers.shutil.which", return_value="/bin/copilot"):
            result = providers.probe(providers.provider("copilot"), run=run)
        self.assertEqual(len(result.problems), 2)
        self.assertIsNone(result.version)
        self.assertEqual(result.standing, "version unknown")
        self.assertFalse(result.ready)

    def test_probes_run_with_the_providers_environment(self):
        seen = []

        def run(argv, environment):
            seen.append(environment)
            return "", None

        with patch("hammer.providers.shutil.which", return_value="/bin/copilot"):
            providers.probe(providers.provider("copilot"), run=run)
        self.assertEqual(seen, [{"COPILOT_AUTO_UPDATE": "false"}] * 2)

    def test_a_subcommands_options_are_read_from_its_own_help(self):
        texts = {
            ("--version",): "codex-cli 0.180.0",
            ("exec", "--help"): "Commands:\n  resume  Resume a session\nOptions:\n      --json\n      --add-dir <DIR>\n  -m, --model <MODEL>\n",
            ("exec", "resume", "--help"): "Options:\n      --json\n  -m, --model <MODEL>\n",
        }
        with patch("hammer.providers.shutil.which", return_value="/bin/codex"):
            result = providers.probe(providers.provider("codex"), run=lambda argv, environment: (texts[tuple(argv[1:])], None))
        self.assertTrue(result.ready)
        self.assertTrue(result.capabilities["add-directory"])
        self.assertFalse(result.capabilities["resume/add-directory"])
        self.assertTrue(result.capabilities["resume/model"])

    def test_an_absent_provider_is_not_run(self):
        def run(argv, environment):
            raise AssertionError("an absent tool must not be run")

        with patch("hammer.providers.shutil.which", return_value=None):
            result = providers.probe(providers.provider("grok"), run=run)
        self.assertEqual(result.standing, "not found")
        self.assertFalse(result.ready)

    def test_a_tool_that_cannot_start_is_reported(self):
        output, problem = providers._run(["hammer-test-no-such-executable", "--version"], {})
        self.assertEqual(output, "")
        self.assertIn("could not run", problem)


class ProbeListingTests(unittest.TestCase):
    def test_the_plain_listing_marks_a_tool_no_turn_has_been_observed_on(self):
        unseen = dataclasses.replace(providers.provider("grok"), unverified="no successful turn has been observed yet")
        found = [(unseen if item.key == "grok" else item, f"/bin/{item.executable}" if item.key in ("copilot", "grok") else None) for item in providers.PROVIDERS]
        output = io.StringIO()
        with patch("hammer.cli.providers.discover", return_value=found), contextlib.redirect_stdout(output):
            self.assertEqual(cli.main(["providers"]), 0)
        text = output.getvalue()
        self.assertIn("Copilot: /bin/copilot\n", text)
        self.assertIn("/bin/grok (unverified: no successful turn has been observed yet)\n", text)
        self.assertIn("Codex: not found\n", text)

    def test_probe_listing_says_which_providers_can_run_turns(self):
        def fake(item):
            if item.key == "copilot":
                capabilities = {name: True for name in item.capabilities}
                return providers.Probe(item, "/bin/copilot", "GitHub Copilot CLI 1.0.125.", (1, 0, 125), capabilities)
            if item.key == "codex":
                capabilities = {name: name not in ("resume", "effort") for name in item.capabilities}
                return providers.Probe(item, "/bin/codex", "codex-cli 0.90.0", (0, 90, 0), capabilities)
            return providers.Probe(item)

        output = io.StringIO()
        with patch("hammer.cli.providers.probe", side_effect=fake), contextlib.redirect_stdout(output):
            self.assertEqual(cli.main(["providers", "--probe"]), 0)
        text = output.getvalue()
        self.assertIn("Copilot: /bin/copilot\n  version: GitHub Copilot CLI 1.0.125. (at or above baseline 1.0.125)\n  headless turns: ready", text)
        self.assertIn("  headless turns: not available; the help text does not document resume\n  not documented: effort", text)
        self.assertIn("Grok: not found", text)


if __name__ == "__main__":
    unittest.main()
