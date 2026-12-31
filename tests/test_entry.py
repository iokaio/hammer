import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hammer import cli, compat, entry, providers

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_pyz  # noqa: E402


class InterpreterTests(unittest.TestCase):
    def test_supported_and_unsupported_interpreters_are_told_apart(self):
        for version in ((3, 12, 0), (3, 12, 10), (3, 14, 5), (4, 0, 0)):
            with self.subTest(version=version):
                self.assertIsNone(compat.python_problem(version))
        self.assertEqual(compat.python_problem((3, 11, 9)), "hammer needs Python 3.12 or later; this is Python 3.11.9")
        self.assertIsNone(compat.python_problem())

    def test_an_unsupported_interpreter_stops_before_the_program_loads(self):
        errors = io.StringIO()
        with patch("hammer.entry.python_problem", return_value="hammer needs Python 3.12 or later; this is Python 3.9.1"), contextlib.redirect_stderr(errors):
            with self.assertRaises(SystemExit) as exit_:
                entry.run()
        self.assertEqual(exit_.exception.code, 1)
        self.assertIn("needs Python 3.12", errors.getvalue())

    def test_an_unsupported_interpreter_never_loads_the_program(self):
        # In an interpreter of its own, where nothing has loaded the program yet.
        script = (
            "import sys\n"
            "import hammer.entry as entry\n"
            "assert 'hammer.cli' not in sys.modules, 'the program loaded before the check'\n"
            "entry.python_problem = lambda: 'hammer needs Python 3.12 or later; this is Python 3.9.1'\n"
            "try:\n"
            "    entry.run()\n"
            "except SystemExit as stop:\n"
            "    assert stop.code == 1, stop.code\n"
            "else:\n"
            "    raise AssertionError('the entry point went on')\n"
            "assert 'hammer.cli' not in sys.modules, 'the program loaded after a failed check'\n"
        )
        done = subprocess.run([sys.executable, "-c", script], env={**os.environ, "PYTHONPATH": str(ROOT / "src")}, capture_output=True, encoding="utf-8")
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)
        self.assertEqual(done.stderr.strip(), "hammer needs Python 3.12 or later; this is Python 3.9.1")

    def test_modules_loaded_before_the_interpreter_check_use_no_newer_syntax(self):
        # ast.parse with an old feature version rejects syntax that interpreter
        # would not accept, which is what would hide the clear message.
        import ast

        for name in ("compat.py", "entry.py", "__main__.py", "__init__.py"):
            with self.subTest(module=name):
                source = (ROOT / "src" / "hammer" / name).read_text(encoding="utf-8")
                ast.parse(source, feature_version=(3, 7))


class OutputEncodingTests(unittest.TestCase):
    def test_text_the_console_cannot_encode_is_escaped_rather_than_fatal(self):
        with tempfile.TemporaryDirectory() as directory:
            plan = Path(directory) / "plan.json"
            plan.write_text('{"name": "Campa\u00f1a \u2713", "agents": []}', encoding="utf-8")
            environment = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONIOENCODING": "ascii"}
            done = subprocess.run([sys.executable, "-m", "hammer", "status", str(plan)], env=environment, capture_output=True)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        self.assertIn(b"Plan: Campa\\xf1a \\u2713", done.stdout)


class DoctorTests(unittest.TestCase):
    def run_doctor(self, results):
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as home:
            with patch("hammer.cli.providers.probe", side_effect=lambda item: results.get(item.key, providers.Probe(item))), patch(
                "hammer.cli.skills.destination", side_effect=lambda key, scope: Path(home) / key
            ), contextlib.redirect_stdout(output):
                status = cli.main(["doctor"])
        return status, output.getvalue()

    def test_a_machine_with_a_launchable_tool_is_ready(self):
        item = providers.provider("copilot")
        probe = providers.Probe(item, "/bin/copilot", "GitHub Copilot CLI 1.0.125.", (1, 0, 125), {name: True for name in item.capabilities})
        status, output = self.run_doctor({"copilot": probe})
        self.assertEqual(status, 0)
        self.assertIn("supported (3.12 or later)", output)
        self.assertIn("bundled: clarify-artifact, write-for-agents, write-for-humans", output)
        self.assertIn("0 of 3 installed by hammer", output)
        self.assertTrue(output.rstrip().endswith("Ready to launch turns with: Copilot."))

    def test_a_tool_never_seen_to_work_is_marked_unverified(self):
        item = providers.provider("grok")
        probe = providers.Probe(item, "/bin/grok", "grok 1.0.122", (1, 0, 122), {name: True for name in item.capabilities})
        status, output = self.run_doctor({"grok": probe})
        self.assertEqual(status, 0)
        self.assertIn("headless turns: ready (unverified: no successful turn has been observed yet)", output)
        self.assertTrue(output.rstrip().endswith("Ready to launch turns with: Grok (unverified)."))

    def test_a_machine_without_a_launchable_tool_is_not_ready(self):
        item = providers.provider("codex")
        probe = providers.Probe(item, "/bin/codex", "codex-cli 0.90.0", (0, 90, 0), {name: name != "resume" for name in item.capabilities})
        for results in ({}, {"codex": probe}):
            with self.subTest(results=sorted(results)):
                status, output = self.run_doctor(results)
                self.assertEqual(status, 1)
                self.assertIn("Not ready: no installed AI tool can run headless turns through hammer.", output)


class HelpTests(unittest.TestCase):
    def help_of(self, *arguments):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as stopped:
            cli.main([*arguments, "--help"])
        self.assertEqual(stopped.exception.code, 0)
        return output.getvalue()

    def test_the_first_help_lists_every_command_and_the_order_of_a_first_run(self):
        text = self.help_of()
        for command in ("doctor", "providers", "skills", "config", "campaign", "agent", "run", "view", "status", "monitor"):
            self.assertRegex(text, rf"\n    {command} +\S")
        # The commands of a first run come in the order they are run in.
        steps = ("a first run:", "hammer doctor ", "hammer config init ", "hammer campaign new NAME --workspace DIR ", "hammer agent add NAME AGENT --role coordinator ", 'hammer agent send NAME AGENT "what to do" ', "hammer run NAME --view ", "hammer COMMAND ACTION --help")
        places = [text.find(step) for step in steps]
        self.assertNotIn(-1, places, [step for step, place in zip(steps, places) if place < 0])
        self.assertEqual(places, sorted(places))

    def test_every_command_and_action_says_what_it_does_in_its_own_help(self):
        actions = {
            "skills": ("list", "install", "verify", "uninstall"),
            "config": ("init", "show", "set", "unset"),
            "campaign": ("new", "list", "status"),
            "agent": ("add", "send", "retry", "release", "renew", "stop", "note"),
        }
        for command in ("doctor", "providers", "skills", "config", "campaign", "agent", "run", "view", "status", "monitor"):
            listed = self.help_of(command)
            for action in actions.get(command, ()):
                with self.subTest(command=command, action=action):
                    self.assertRegex(listed, rf"\n    {action} +\S")
                    own = self.help_of(command, action)
                    described = own.split("\n\n")[1]
                    self.assertTrue(described and not described.startswith(("positional arguments", "options")), own)
            with self.subTest(command=command):
                described = listed.split("\n\n")[1]
                self.assertTrue(described and not described.startswith(("positional arguments", "options")), listed)


class SingleFileTests(unittest.TestCase):
    def test_the_single_file_build_runs_and_carries_the_skills(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = build_pyz.build(Path(directory) / "hammer.pyz")
            environment = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
            done = subprocess.run(
                [sys.executable, str(archive), "skills", "install", "--dest", str(Path(directory) / "skills")],
                cwd=directory,
                env=environment,
                capture_output=True,
                encoding="utf-8",
            )
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            self.assertEqual(done.stdout.splitlines(), ["clarify-artifact: installed", "write-for-agents: installed", "write-for-humans: installed"])
            self.assertTrue((Path(directory) / "skills" / "write-for-agents" / "references" / "writing-guidance.md").is_file())

    def test_the_single_file_build_carries_the_page_of_the_browser_view(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = build_pyz.build(Path(directory) / "hammer.pyz")
            environment = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
            script = "import sys; sys.path.insert(0, sys.argv[1]); from hammer import view; page = view.page(); print('__NONCE__' in page, 'Roles and models' in page)"
            done = subprocess.run([sys.executable, "-c", script, str(archive)], cwd=directory, env=environment, capture_output=True, encoding="utf-8")
            self.assertEqual((done.returncode, done.stderr, done.stdout.strip()), (0, "", "True True"))


if __name__ == "__main__":
    unittest.main()
