import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hammer import cli, plans, providers


class ProviderTests(unittest.TestCase):
    def test_discovery_checks_each_executable(self):
        with patch("hammer.providers.shutil.which", side_effect=lambda name: "/bin/codex" if name == "codex" else None) as which:
            found = providers.discover()
        self.assertEqual([item.executable for item, _ in found], ["codex", "copilot", "claude", "antigravity", "grok"])
        self.assertEqual(found[0][1], "/bin/codex")
        self.assertTrue(all(path is None for _, path in found[1:]))
        self.assertEqual(which.call_count, 5)

    def test_providers_reports_unknown_models(self):
        output = io.StringIO()
        with patch("hammer.cli.discover", return_value=[(providers.PROVIDERS[0], None)]), contextlib.redirect_stdout(output):
            self.assertEqual(cli.main(["providers"]), 0)
        self.assertIn("Codex: not found", output.getvalue())
        self.assertIn("Model discovery is not implemented", output.getvalue())


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "plan.json"

    def write_plan(self, value):
        self.path.write_text(json.dumps(value), encoding="utf-8")

    def test_status_displays_agent_details(self):
        self.write_plan({"name": "Campaign", "agents": [
            {"name": "one", "role": "writer", "status": "working", "provider": "Codex", "model": "available-model"},
            {"name": "two", "role": "reviewer", "status": "waiting"},
        ]})
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(cli.main(["status", str(self.path)]), 0)
        self.assertIn("Plan: Campaign", output.getvalue())
        self.assertIn("one | writer | working (Codex / available-model)", output.getvalue())
        self.assertIn("two | reviewer | waiting", output.getvalue())

    def test_invalid_plans_fail_cleanly(self):
        for value in ([], {}, {"name": "x", "agents": [None]},
                      {"name": "x", "agents": [{"name": "bad\nname", "role": "writer", "status": "waiting"}]}):
            with self.subTest(value=value):
                self.write_plan(value)
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(cli.main(["status", str(self.path)]), 1)

    def test_missing_and_invalid_json_fail_cleanly(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["status", str(self.path)]), 1)
            self.path.write_text("{", encoding="utf-8")
            self.assertEqual(cli.main(["status", str(self.path)]), 1)

    def test_monitor_rereads_plan(self):
        self.write_plan({"name": "Campaign", "agents": []})

        output = io.StringIO()
        with patch("hammer.cli.load_plan", wraps=plans.load_plan) as load, \
                contextlib.redirect_stdout(output):
            def sleep(_):
                if load.call_count == 1:
                    self.write_plan({"name": "Updated", "agents": []})
                else:
                    raise KeyboardInterrupt
            with patch("hammer.cli.time.sleep", side_effect=sleep):
                self.assertEqual(cli.main(["monitor", str(self.path), "--interval", "0.01"]), 0)
        self.assertIn("Plan: Campaign", output.getvalue())
        self.assertIn("Plan: Updated", output.getvalue())
        self.assertEqual(load.call_count, 2)

    def test_invalid_intervals_are_rejected(self):
        for interval in ("0", "-1", "nan", "inf", "bad"):
            with self.subTest(interval=interval), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as exc:
                    cli.main(["monitor", str(self.path), "--interval", interval])
                self.assertEqual(exc.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
