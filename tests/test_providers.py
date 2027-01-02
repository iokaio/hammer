import contextlib
import dataclasses
import io
import json
import sys
import threading
import time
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

    def probe_script(self, script):
        """Probe a stand-in tool that is a real process, so its two output streams are real."""

        def run(argv, environment):
            return providers._run([sys.executable, "-c", script], environment)

        with patch("hammer.providers.shutil.which", return_value="/bin/copilot"):
            return providers.probe(providers.provider("copilot"), run=run)

    def test_a_warning_on_the_error_stream_is_not_taken_for_the_version(self):
        result = self.probe_script(
            "import sys; print('WARNING: proceeding, even though 9.9.9 could not update PATH', file=sys.stderr, flush=True); print('GitHub Copilot CLI 1.0.125.')"
        )
        self.assertEqual(result.version_text, "GitHub Copilot CLI 1.0.125.")
        self.assertEqual(result.version, (1, 0, 125))

    def test_a_warning_printed_before_the_version_is_not_shown_as_the_version(self):
        result = self.probe_copilot("WARNING: the cache could not be read\nGitHub Copilot CLI 1.0.125.\n")
        self.assertEqual(result.version_text, "GitHub Copilot CLI 1.0.125.")
        self.assertEqual(result.version, (1, 0, 125))

    def test_a_tool_that_answers_only_on_the_error_stream_is_still_read(self):
        result = self.probe_script("import sys; print('GitHub Copilot CLI 1.0.125.\\n  --model <model>', file=sys.stderr)")
        self.assertEqual(result.version_text, "GitHub Copilot CLI 1.0.125.")
        self.assertTrue(result.capabilities["model"])

    def test_an_answer_without_a_version_number_is_shown_as_it_is(self):
        result = self.probe_copilot("development build\nsecond line\n")
        self.assertEqual(result.version_text, "development build")
        self.assertIsNone(result.version)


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


GROK_MODELS = """You are logged in with grok.com.

Default model: grok-4.7

Available models:
  * grok-4.7 (default)
  - grok-4.7-build-fast
  - grok-4.6
"""
ANTIGRAVITY_MODELS = "Fetching available models...\ngemini-4-neon-high\tGemini Neon (High)\ngemini-4-carbon-low\tGemini Carbon (Low)\nclaude-opus-5-5-high\tClaude Opus 5.5 (High)\n"
CODEX_MODELS = "warning: a note before the catalog\n" + json.dumps(
    {
        "models": [
            {"slug": "gpt-6.2-sol", "visibility": "list", "priority": 3},
            {"slug": "gpt-reserve", "visibility": "hide", "priority": 2},
            {"slug": "gpt-6.3-astra", "visibility": "list", "priority": 1},
            {"slug": 7, "visibility": "list", "priority": 0},
        ]
    }
)
COPILOT_MODELS = """  `logLevel`: log level for CLI; defaults to "default".
    - Change it in the /settings dialog

  `model`: AI model to use for Copilot CLI; can be changed with /model command or --model flag option.
    - "claude-sonnet-5.5"
    - "gpt-6.2-sol"
    - "mai-code-2"
    - "mai-code-2-flash"
    - "claude-sonnet-5.5"
    - "not a name"

  `contextTier`: context window tier.
    - "default"
"""


def listing(text, problem=None):
    """A runner that answers the command that lists models, and records what it was asked."""
    asked = []

    def run(argv, environment):
        asked.append((argv[1:], environment))
        return text, problem

    run.asked = asked
    return run


class ModelsTests(unittest.TestCase):
    def offered(self, key, text, problem=None):
        run = listing(text, problem)
        with patch("hammer.providers.shutil.which", return_value=f"/bin/{key}"):
            return providers.models(providers.provider(key), run=run), run.asked

    def test_each_tool_that_prints_its_models_is_read_in_its_own_order(self):
        found, asked = self.offered("grok", GROK_MODELS)
        self.assertEqual((found.names, found.default, found.listed), (("grok-4.7", "grok-4.7-build-fast", "grok-4.6"), "grok-4.7", True))
        self.assertEqual(found.source, "grok lists these itself")
        self.assertEqual(asked, [(["models"], {})])

        found, _asked = self.offered("antigravity", ANTIGRAVITY_MODELS)
        self.assertEqual((found.names, found.default), (("gemini-4-neon-high", "gemini-4-carbon-low", "claude-opus-5-5-high"), None))

        # Codex's catalog: only what it shows in its own list, in the order it gives them.
        found, asked = self.offered("codex", CODEX_MODELS)
        self.assertEqual(found.names, ("gpt-6.3-astra", "gpt-6.2-sol"))
        self.assertEqual(asked[0][0], ["debug", "models"])

        # Copilot's help on configuration: the names under its model setting and no other list, each once.
        found, asked = self.offered("copilot", COPILOT_MODELS)
        self.assertEqual(found.names, ("claude-sonnet-5.5", "gpt-6.2-sol", "mai-code-2", "mai-code-2-flash"))
        # Asked of the installed build, as its turns are.
        self.assertEqual(asked, [(["help", "config"], {"COPILOT_AUTO_UPDATE": "false"})])

    def test_a_tool_that_cannot_list_its_models_is_given_hammers_suggestions_and_the_reason(self):
        grok = providers.provider("grok")
        found, _asked = self.offered("grok", "", "models exited with status 1")
        self.assertEqual((found.names, found.listed, found.default), (grok.known_models, False, None))
        self.assertEqual(
            found.source,
            "grok did not list its models (models exited with status 1), so these are hammer's own suggestions, read from Grok 1.0.122; they may be out of date",
        )
        found, _asked = self.offered("grok", "Nothing here names a model.\n")
        self.assertEqual((found.names, found.listed), (grok.known_models, False))
        self.assertIn("grok models printed no model names hammer could read, so these are hammer's own suggestions", found.source)

        run = listing(GROK_MODELS)
        with patch("hammer.providers.shutil.which", return_value=None):
            found = providers.models(grok, run=run)
        self.assertEqual((found.names, run.asked), (grok.known_models, []))
        self.assertIn("grok is not installed here", found.source)

        # Claude Code prints no list, so it is never asked for one.
        found, asked = self.offered("claude", "claude-made-up\tA name\n")
        self.assertEqual((found.names, found.listed, asked), (providers.provider("claude").known_models, False, []))
        self.assertIn("claude has no command that lists its models", found.source)

        # A catalog of another shape than Codex's is no list, and no reason to stop.
        for shape in ('{"models": 1}', '{"models": {"slug": "gpt-x"}}', "[1, 2]", "{not json", ""):
            found, _asked = self.offered("codex", shape)
            self.assertEqual((found.names, found.listed), (providers.provider("codex").known_models, False), shape)

        bare = dataclasses.replace(providers.provider("claude"), known_models=())
        self.assertEqual(providers.models(bare).source, "claude has no command that lists its models, and hammer has no names to suggest for it")

    def test_every_tool_has_suggestions_that_say_which_version_they_were_read_from(self):
        for item in providers.PROVIDERS:
            with self.subTest(item.key):
                self.assertTrue(item.known_models)
                self.assertRegex(item.known_models_from, rf"^{item.name}.* \d+\.\d+\.\d+$")
                self.assertEqual(len(set(item.known_models)), len(item.known_models))
                for name in item.known_models:
                    self.assertRegex(name, r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")
        # The Microsoft models are among Copilot's.
        self.assertTrue({"mai-code-2", "mai-code-2-flash"} <= set(providers.provider("copilot").known_models))

    def test_a_long_list_is_cut_and_a_tool_is_asked_once_while_the_program_runs(self):
        many = "".join(f"model-{number}\tModel {number}\n" for number in range(providers.MODELS_LIMIT + 5))
        found, _asked = self.offered("antigravity", many)
        self.assertEqual(len(found.names), providers.MODELS_LIMIT)

        grok, calls = providers.provider("grok"), []
        with patch.dict(providers._OFFERED.found, clear=True), patch("hammer.providers.models", side_effect=lambda item: calls.append(item.key) or providers.Models(item, ("model-g",), listed=True)):
            self.assertEqual(providers.offered(grok).names, ("model-g",))
            self.assertEqual(providers.offered(grok).names, ("model-g",))
        self.assertEqual(calls, ["grok"])

    def test_a_tool_asked_by_several_at_the_same_moment_is_asked_once(self):
        kept, started, calls = providers.Once(), threading.Event(), []

        def slow():
            calls.append(1)
            started.set()
            time.sleep(0.2)
            return "the answer"

        answers = []
        first = threading.Thread(target=lambda: answers.append(kept.get("grok", slow)))
        first.start()
        self.assertTrue(started.wait(5))
        # The second comes while the first is still asking, waits for it and is given its answer.
        answers.append(kept.get("grok", slow))
        first.join(5)
        self.assertEqual((answers, len(calls)), (["the answer", "the answer"], 1))
        # Another tool is asked for itself.
        self.assertEqual((kept.get("codex", lambda: "another"), kept.found), ("another", {"grok": "the answer", "codex": "another"}))


class ModelsCommandTests(unittest.TestCase):
    def run_cli(self, *arguments):
        def offered(item):
            if item.key == "grok":
                return providers.Models(item, ("grok-4.7", "grok-4.6"), default="grok-4.7", listed=True)
            return providers.Models(item, item.known_models, why=f"{item.key} is not installed here")

        output = io.StringIO()
        with patch("hammer.cli.providers.offered", side_effect=offered), contextlib.redirect_stdout(output):
            status = cli.main(["models", *arguments])
        return status, output.getvalue()

    def test_models_lists_what_one_tool_offers_and_how_to_choose(self):
        status, text = self.run_cli("grok")
        self.assertEqual(
            (status, text),
            (
                0,
                "Grok lists these itself:\n  grok-4.7   (grok calls this its default)\n  grok-4.6\n  Choose one: hammer config set models.grok MODEL\n"
                "These are suggestions. You can name any other model by its full name, and a tool may refuse a name it lists if your account cannot use it.\n",
            ),
        )

    def test_models_lists_every_tool_and_prints_json_as_the_page_reads_it(self):
        status, text = self.run_cli()
        self.assertEqual(status, 0)
        self.assertIn("Copilot is not installed here, so these are hammer's own suggestions, read from Copilot 1.0.125; they may be out of date:\n  claude-sonnet-5.5\n", text)
        self.assertIn("  mai-code-2\n", text)
        self.assertIn("  Choose one: hammer config set models.claude MODEL\n", text)

        status, text = self.run_cli("--json")
        found = {entry["tool"]: entry for entry in json.loads(text)["tools"]}
        self.assertEqual(list(found), [item.key for item in providers.PROVIDERS])
        self.assertEqual(found["grok"], {"tool": "grok", "name": "Grok", "models": ["grok-4.7", "grok-4.6"], "default": "grok-4.7", "listed": True, "source": "Grok lists these itself."})
        self.assertEqual((found["codex"]["listed"], found["codex"]["default"]), (False, None))
