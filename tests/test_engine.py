import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import stand_in

import hammer
from hammer import engine, launch, process, store


def wait_until(condition, seconds=20):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return False


class EngineCase(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.home = root / "home"
        self.state = root / "state"
        self.workspace = root / "workspace"
        for directory in (self.home, self.state, self.workspace):
            directory.mkdir()
        (self.home / "config.toml").write_text(stand_in.PROFILES, encoding="utf-8")

    def campaign(self, **settings):
        campaign = store.create_campaign(self.home, "work", self.workspace, **settings)
        return campaign

    def run_engine(self, campaign, report=None):
        return stand_in.make_engine(campaign, self.state, report).run()

    def agent(self, campaign, name="alpha"):
        return store.read_agent(campaign, name)

    def result(self, campaign, number, name="alpha"):
        return engine.read_result(campaign, name, number)


class TurnTests(EngineCase):
    def test_one_queued_input_becomes_one_recorded_completed_turn(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "say: hello")
        self.assertEqual(store.status(campaign, self.agent(campaign)), "queued")

        self.assertEqual(self.run_engine(campaign), [])

        turn = store.turn_directory(campaign, "alpha", 1)
        self.assertEqual(sorted(entry.name for entry in turn.iterdir()), ["brief.md", "command.json", "input", "output.jsonl", "result.json", "stderr.txt"])
        result = self.result(campaign, 1)
        self.assertEqual((result["outcome"], result["reason"], result["reply"], result["model"]), ("completed", None, "turn 1: say: hello", "model-a"))
        agent = self.agent(campaign)
        self.assertEqual((agent["status"], agent["turns"], agent["session"]), ("idle", 1, result["session"]))
        self.assertTrue(result["session"])
        brief = (turn / "brief.md").read_text(encoding="utf-8")
        self.assertIn("# Turn 1 for agent alpha in campaign work", brief)
        self.assertIn("say: hello", brief)
        command = json.loads((turn / "command.json").read_text(encoding="utf-8"))
        self.assertEqual(command["argv"][-1], f"Read the file {turn / 'brief.md'} and follow the instructions in it.")
        self.assertEqual(command["cwd"], str(self.workspace.resolve()))
        self.assertEqual(store.inbox(campaign, "alpha"), [])

    def test_input_that_arrives_during_a_turn_gets_a_second_turn_in_the_same_session(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "stand-in: pause 0.3\nsay: first")

        def report(line):
            if line.startswith("alpha: turn 1 started"):
                store.queue(campaign, "alpha", "say: second")

        self.run_engine(campaign, report)

        first, second = self.result(campaign, 1), self.result(campaign, 2)
        self.assertEqual(second["reply"], "turn 2: say: second")
        self.assertEqual(second["session"], first["session"])
        self.assertEqual(self.agent(campaign)["turns"], 2)

    def test_a_new_engine_continues_the_session_an_earlier_one_started(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "say: first")
        self.run_engine(campaign)
        store.queue(campaign, "alpha", "say: later")

        self.run_engine(store.open_campaign(self.home, "work"))

        self.assertEqual(self.result(campaign, 2)["reply"], "turn 2: say: later")
        self.assertEqual(self.result(campaign, 2)["session"], self.result(campaign, 1)["session"])
        command = json.loads((store.turn_directory(campaign, "alpha", 2) / "command.json").read_text(encoding="utf-8"))
        self.assertEqual(command["requested"]["resume"], True)

    def test_a_turn_takes_everything_queued_in_order(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        for word in ("one", "two", "three"):
            store.queue(campaign, "alpha", f"say: {word}")

        self.run_engine(campaign)

        self.assertEqual(self.result(campaign, 1)["reply"], "turn 1: say: one | say: two | say: three")
        self.assertEqual(self.agent(campaign)["turns"], 1)
        self.assertEqual(store.queue(campaign, "alpha", "say: four"), 4)

    def test_no_more_turns_run_at_once_than_the_limit_and_never_two_for_one_agent(self):
        campaign = self.campaign(concurrency=2)
        for name in ("alpha", "beta", "gamma"):
            store.add_agent(campaign, name, "main")
        # The first two turns each wait for the other to have started, then
        # stay long enough that a third turn started too early would overlap.
        for name in ("alpha", "beta"):
            store.queue(campaign, name, "stand-in: await-starts 2\nstand-in: pause 0.4\nsay: go")
        store.queue(campaign, "gamma", "say: go")

        self.assertEqual(self.run_engine(campaign), [])

        events = sorted(
            (json.loads(path.read_text(encoding="utf-8")) for path in (self.state / "events").iterdir()), key=lambda event: event["time"]
        )
        running, most = set(), 0
        for event in events:
            if event["event"] == "start":
                self.assertNotIn(event["session"], running)
                running.add(event["session"])
            else:
                running.discard(event["session"])
            most = max(most, len(running))
        self.assertEqual(most, 2)
        self.assertEqual([self.result(campaign, 1, name)["outcome"] for name in ("alpha", "beta", "gamma")], ["completed"] * 3)


class FailureTests(EngineCase):
    def blocked(self, campaign):
        agent = self.agent(campaign)
        self.assertEqual(agent["status"], "blocked")
        return agent["blocked"]

    def test_a_failed_turn_blocks_the_agent_until_the_operator_retries(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "stand-in: fail\nsay: try")

        self.assertEqual(self.run_engine(campaign), ["alpha"])

        blocked = self.blocked(campaign)
        self.assertEqual((blocked["turn"], blocked["outcome"]), (1, "failed"))
        self.assertIn("exited with status 1", blocked["reason"])
        self.assertIn("the stand-in was told to fail", blocked["reason"])

        self.run_engine(campaign)
        self.assertEqual(self.agent(campaign)["turns"], 1, "a blocked agent must not run again by itself")

        store.retry(campaign, "alpha")
        self.assertEqual(store.status(campaign, self.agent(campaign)), "queued")
        self.run_engine(campaign)
        second = store.turn_directory(campaign, "alpha", 2)
        self.assertIn("say: try", (second / "brief.md").read_text(encoding="utf-8"))
        self.assertEqual(self.result(campaign, 2)["outcome"], "failed")
        self.assertEqual(sorted(entry.name for entry in (store.turn_directory(campaign, "alpha", 1) / "input").iterdir()), ["001.md"])

    def test_a_tool_that_prints_no_result_has_failed_even_when_it_exits_cleanly(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "stand-in: silent")

        self.run_engine(campaign)

        self.assertEqual(self.blocked(campaign)["outcome"], "failed")
        self.assertIn("exited with status 0 and printed no result", self.blocked(campaign)["reason"])

    def test_a_released_agent_does_not_receive_its_unfinished_input_again(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "stand-in: fail")
        self.run_engine(campaign)

        store.release(campaign, "alpha")

        self.assertEqual(store.status(campaign, self.agent(campaign)), "idle")
        with self.assertRaisesRegex(store.StoreError, "is idle, not blocked"):
            store.retry(campaign, "alpha")

    def test_a_turn_beyond_its_time_limit_is_ended_with_everything_it_started(self):
        campaign = self.campaign(time_limit_minutes=0.05)
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "stand-in: hang")

        self.run_engine(campaign)

        blocked = self.blocked(campaign)
        self.assertEqual(blocked["outcome"], "timed-out")
        self.assertIn("0.05 minutes", blocked["reason"])
        for pid in json.loads((self.state / "hanging.json").read_text(encoding="utf-8")):
            self.assertTrue(wait_until(lambda pid=pid: not process.alive(pid)), f"process {pid} is still running")

    def test_a_reported_model_other_than_the_requested_one_blocks_the_agent(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "stand-in: model model-b\nsay: hi")

        self.run_engine(campaign)

        self.assertEqual(self.result(campaign, 1)["outcome"], "completed")
        blocked = self.blocked(campaign)
        self.assertEqual(blocked["outcome"], "completed")
        self.assertIn("reported model model-b where model-a was requested", blocked["reason"])

    def test_a_completed_turn_that_reports_no_session_blocks_the_agent(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "stand-in: no-session\nsay: hi")

        self.run_engine(campaign)

        self.assertIn("reported no session", self.blocked(campaign)["reason"])
        self.assertIsNone(self.agent(campaign)["session"])

    def test_a_turn_the_installed_tool_cannot_express_is_refused_before_anything_runs(self):
        campaign = self.campaign()
        (campaign.directory / "config.toml").write_text('[profiles.main]\nprovider = "copilot"\nmodel = "model-a"\neffort = "high"\n', encoding="utf-8")
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "say: hi")
        lacking = lambda key: stand_in.probe(key, without=("effort",))

        engine.Engine(campaign, probe=lacking, report=lambda _line: None, poll_seconds=0.05).run()

        blocked = self.blocked(campaign)
        self.assertEqual(blocked["outcome"], "refused")
        self.assertIn("does not document effort", blocked["reason"])
        self.assertFalse((store.turn_directory(campaign, "alpha", 1) / "command.json").exists())
        self.assertFalse((self.state / "events").exists())

    def test_a_profile_removed_after_the_agent_was_added_refuses_the_turn(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "say: hi")
        (self.home / "config.toml").write_text("", encoding="utf-8")

        self.run_engine(campaign)

        self.assertIn("no profile named main", self.blocked(campaign)["reason"])

    def test_stopping_the_engine_ends_running_turns_as_interrupted(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "stand-in: hang")

        def report(line):
            if "started" in line:
                self.assertTrue(wait_until((self.state / "hanging.json").exists))
                raise KeyboardInterrupt

        self.run_engine(campaign, report)

        blocked = self.blocked(campaign)
        self.assertEqual(blocked["outcome"], "interrupted")
        for pid in json.loads((self.state / "hanging.json").read_text(encoding="utf-8")):
            self.assertTrue(wait_until(lambda pid=pid: not process.alive(pid)), f"process {pid} is still running")
        self.assertFalse((campaign.directory / "engine.lock").exists())

    def test_a_turn_left_running_by_a_killed_engine_is_interrupted_and_does_not_rerun(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "stand-in: hang")
        environment = {**os.environ, "PYTHONPATH": str(Path(hammer.__file__).parents[1])}
        driver = subprocess.Popen([sys.executable, stand_in.__file__, str(self.home), "work", str(self.state)], env=environment)
        try:
            self.assertTrue(wait_until((self.state / "hanging.json").exists), "the turn never started")
        finally:
            driver.kill()
            driver.wait()
        self.assertEqual(self.agent(campaign)["status"], "running")

        self.run_engine(campaign)

        blocked = self.blocked(campaign)
        self.assertEqual((blocked["turn"], blocked["outcome"]), (1, "interrupted"))
        self.assertEqual(self.agent(campaign)["turns"], 1)
        if process.WINDOWS:
            for pid in json.loads((self.state / "hanging.json").read_text(encoding="utf-8")):
                self.assertTrue(wait_until(lambda pid=pid: not process.alive(pid)), f"process {pid} outlived its engine")
        store.retry(campaign, "alpha")
        self.assertEqual(store.inbox(campaign, "alpha"), [1])


class LockTests(EngineCase):
    def test_a_second_engine_refuses_and_names_the_holder(self):
        campaign = self.campaign()
        with engine.Lock(campaign):
            with self.assertRaisesRegex(engine.EngineError, f"already running this campaign: process {os.getpid()} on host"):
                stand_in.make_engine(campaign, self.state).run()
        self.assertFalse((campaign.directory / "engine.lock").exists())

    def test_a_lock_left_by_a_process_that_is_gone_is_replaced(self):
        campaign = self.campaign()
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        engine.Lock(campaign, pid=gone.pid).__enter__()

        with engine.Lock(campaign):
            holder = json.loads((campaign.directory / "engine.lock").read_text(encoding="utf-8"))
            self.assertEqual(holder["pid"], os.getpid())

    def test_a_lock_from_another_host_is_reported_and_left(self):
        campaign = self.campaign()
        engine.Lock(campaign, host="another-host").__enter__()
        before = (campaign.directory / "engine.lock").read_bytes()

        with self.assertRaisesRegex(engine.EngineError, "on host another-host"):
            with engine.Lock(campaign):
                pass

        self.assertEqual((campaign.directory / "engine.lock").read_bytes(), before)

    def test_an_unreadable_lock_is_left_for_the_operator(self):
        campaign = self.campaign()
        (campaign.directory / "engine.lock").write_text("not json", encoding="utf-8")

        with self.assertRaisesRegex(engine.EngineError, "cannot be read"):
            with engine.Lock(campaign):
                pass

        self.assertEqual((campaign.directory / "engine.lock").read_text(encoding="utf-8"), "not json")


class DirectoryGrantTests(unittest.TestCase):
    def test_a_resumed_turn_is_judged_by_the_resume_subcommands_help(self):
        from hammer import providers

        item = providers.provider("codex")
        probe = providers.Probe(item, "/bin/codex", capabilities={name: name != "resume/add-directory" for name in item.capabilities})
        self.assertTrue(launch.documented(probe, "add-directory"))
        self.assertFalse(launch.documented(probe, "add-directory", resume=True))
        self.assertTrue(launch.documented(stand_in.probe(), "add-directory", resume=True))


if __name__ == "__main__":
    unittest.main()
