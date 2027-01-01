import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

import stand_in

import hammer
from hammer import engine, launch, process, providers, store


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

    def command(self, campaign, number, name="alpha"):
        return json.loads((store.turn_directory(campaign, name, number) / "command.json").read_text(encoding="utf-8"))

    def brief(self, campaign, number, name="alpha"):
        return (store.turn_directory(campaign, name, number) / "brief.md").read_text(encoding="utf-8")

    def send_and_run(self, campaign, text, name="alpha"):
        store.queue(campaign, name, text)
        return self.run_engine(campaign)


class TurnTests(EngineCase):
    def test_each_turn_names_a_distinct_writable_scratch_folder_in_hammer_home(self):
        campaign = self.campaign(allow_all_tools=False)
        store.add_agent(campaign, "alpha", "main")

        for number, word in enumerate(("first", "second"), 1):
            self.assertEqual(self.send_and_run(campaign, f"stand-in: write-scratch {word}"), [])
            scratch = store.turn_directory(campaign, "alpha", number) / "scratch"
            self.assertIn(f"Scratch folder for this turn: {scratch}", self.brief(campaign, number))
            self.assertTrue(scratch.is_relative_to(self.home))
            self.assertEqual((scratch / "probe.txt").read_text(encoding="utf-8"), word)

        first = store.turn_directory(campaign, "alpha", 1) / "scratch" / "probe.txt"
        self.assertEqual(first.read_text(encoding="utf-8"), "first")
        self.assertFalse((self.workspace / "probe.txt").exists())

    def test_one_queued_input_becomes_one_recorded_completed_turn(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "say: hello")
        self.assertEqual(store.status(campaign, self.agent(campaign)), "queued")

        self.assertEqual(self.run_engine(campaign), [])

        turn = store.turn_directory(campaign, "alpha", 1)
        self.assertEqual(sorted(entry.name for entry in turn.iterdir()), ["brief.md", "command.json", "input", "output.jsonl", "requests.json", "result.json", "scratch", "stderr.txt"])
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

        def report(line):
            # More input for an agent whose turn is running must wait for it.
            if line.startswith("alpha: turn 1 started"):
                store.queue(campaign, "alpha", "stand-in: pause 0.2\nsay: again")

        self.assertEqual(self.run_engine(campaign, report), [])

        events = sorted(
            (json.loads(path.read_text(encoding="utf-8")) for path in (self.state / "events").iterdir()), key=lambda event: event["time"]
        )
        running, most = [], 0
        for event in events:
            if event["event"] == "start":
                self.assertNotIn(event["agent"], running, "an agent had two turns running at once")
                running.append(event["agent"])
            else:
                running.remove(event["agent"])
            most = max(most, len(running))
        self.assertEqual(most, 2)
        self.assertEqual([event["agent"] for event in events if event["event"] == "start"].count("alpha"), 2)
        self.assertEqual([self.result(campaign, 1, name)["outcome"] for name in ("alpha", "beta", "gamma")], ["completed"] * 3)
        self.assertEqual(self.result(campaign, 2)["reply"], "turn 2: say: again")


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
        # An ordinary retry continues the session the failed turn reported.
        requested = self.command(campaign, 2)["requested"]
        self.assertEqual((requested["resume"], requested["session"]), (True, self.result(campaign, 1)["session"]))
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
        self.send_and_run(campaign, "say: next")
        self.assertNotIn("stand-in: fail", self.brief(campaign, 2))
        self.assertEqual(self.result(campaign, 2)["reply"], "turn 2: say: next")

    def test_releasing_keeps_input_queued_since_and_drops_what_a_cut_short_retry_queued(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "stand-in: fail\nsay: old")
        self.run_engine(campaign)
        store.queue(campaign, "alpha", "say: newer")
        inbox = store.agent_directory(campaign, "alpha") / "inbox"
        # What a retry leaves when it stops after queueing and before unblocking.
        (inbox / "001.md").write_bytes((store.turn_directory(campaign, "alpha", 1) / "input" / "001.md").read_bytes())

        store.release(campaign, "alpha")

        self.assertEqual(store.inbox(campaign, "alpha"), [2])
        self.run_engine(campaign)
        self.assertEqual(self.result(campaign, 2)["reply"], "turn 2: say: newer")

    def test_a_retry_cut_short_can_be_repeated_and_never_replaces_another_input(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "stand-in: fail\nsay: old")
        self.run_engine(campaign)
        inbox = store.agent_directory(campaign, "alpha") / "inbox"
        (inbox / "001.md").write_text("something else\n", encoding="utf-8")

        with self.assertRaisesRegex(store.StoreError, "already holds a different input; nothing was changed"):
            store.retry(campaign, "alpha")

        self.assertEqual((inbox / "001.md").read_text(encoding="utf-8"), "something else\n")
        self.assertEqual(self.agent(campaign)["status"], "blocked")
        (inbox / "001.md").write_bytes((store.turn_directory(campaign, "alpha", 1) / "input" / "001.md").read_bytes())
        store.retry(campaign, "alpha")
        self.assertEqual((store.status(campaign, self.agent(campaign)), store.inbox(campaign, "alpha")), ("queued", [1]))

    def test_a_failure_explained_only_on_standard_error_is_quoted_in_the_reason(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        self.send_and_run(campaign, "say: first")
        for record in self.state.glob("session-*.json"):
            record.unlink()

        self.send_and_run(campaign, "say: second")

        reason = self.blocked(campaign)["reason"]
        self.assertIn("exited with status 3 and printed no result", reason)
        self.assertIn("to resume", reason)
        self.assertIn(str(store.turn_directory(campaign, "alpha", 2) / "stderr.txt"), reason)

    def test_a_turn_the_tool_gave_up_fails_although_it_exits_cleanly_and_its_error_output_says_why(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        self.send_and_run(campaign, "stand-in: give-up\nsay: hi")

        reason = self.blocked(campaign)["reason"]
        self.assertIn("the tool exited with status 0 and reported that the turn did not finish; the stand-in gave the turn up; its error output, kept whole in ", reason)
        self.assertTrue(reason.endswith("ends: permission required: a tool was not run, as a headless run cannot ask for approval"), reason)

    def test_a_recorded_grok_turn_that_was_given_up_is_concluded_as_failed_with_its_cause(self):
        # The records and the error output of a real turn of Grok 1.0.122, printed again by a child process that exits cleanly.
        (self.home / "config.toml").write_text('[profiles.main]\nprovider = "grok"\nmodel = "grok-4.7"\n', encoding="utf-8")
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "Give me a summary of this repository.")
        fixture = Path(__file__).with_name("fixtures") / "grok-1.0.122-cancelled-turn.jsonl"
        cause = "permission required: notes__overview was not run, as a headless run cannot ask for approval"
        script = "import sys; sys.stdout.buffer.write(open(sys.argv[1], 'rb').read()); sys.stdout.flush(); print('Hooks loaded with 1 error.', file=sys.stderr); print(sys.argv[2], file=sys.stderr)"
        command = lambda probe, request: launch.TurnCommand((sys.executable, "-c", script, str(fixture), cause), request.cwd, {})

        engine.Engine(campaign, models=stand_in.no_models, probe=stand_in.probe, command=command, report=lambda _line: None, poll_seconds=0.05).run()

        result = self.result(campaign, 1)
        self.assertEqual((result["outcome"], result["exit_status"], result["reply"]), ("failed", 0, "I'll read the brief."))
        directory = store.turn_directory(campaign, "alpha", 1)
        # The recorded turn names its own session, which is not the one this engine asked for, and the reason says that too.
        reason, _, session = self.blocked(campaign)["reason"].partition("; the tool reported session ")
        self.assertEqual(
            reason,
            "the tool exited with status 0 and reported that the turn did not finish; "
            "the tool ended the turn before it was finished, with the stop reason cancelled; "
            f"its error output, kept whole in {directory / 'stderr.txt'}, ends: Hooks loaded with 1 error. {cause}",
        )
        self.assertTrue(session.startswith("01a2ce51-0000-7000-8000-000000000002 where "), session)

    def test_the_error_output_is_left_out_of_a_reason_only_when_a_recorded_error_holds_all_of_it(self):
        adds = engine._adds
        self.assertFalse(adds("", ["failed"]))
        self.assertTrue(adds("permission required for read_file", []))
        # The same words, and the same words spread over lines, add nothing.
        self.assertFalse(adds("the model is not supported", ["the model is not supported"]))
        self.assertFalse(adds("the model is not supported", ["Error:\n  the model   is not supported\n"]))
        # Error output that repeats a recorded error among other words is kept: the other words can be the cause.
        self.assertTrue(adds("failed: permission required for read_file", ["failed"]))
        self.assertTrue(adds("warning: slow start the model is not supported", ["the model is not supported"]))
        # A long error output is cut at its start, and is still recognised inside a recorded error.
        self.assertFalse(adds("... of a long message", ["the end of a long message"]))

    def test_what_the_tool_reported_is_said_in_words_and_a_status_only_when_the_tool_gave_one(self):
        self.assertEqual(engine._said(None), "printed no result")
        self.assertEqual(engine._said(0), "reported that the turn finished")
        self.assertEqual(engine._said(1), "reported that the turn did not finish")
        self.assertEqual(engine._said(4), "reported that the turn did not finish, with status 4")

    def test_a_tool_that_cannot_be_started_fails_the_turn_instead_of_hanging_the_engine(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "say: hi")
        for argv, expected in (((sys.executable, "-c", "pass", "bad\0argument"), "could not be started: ValueError"), ((str(self.state / "no-such-tool"),), "could not be started")):
            with self.subTest(argv=argv):
                broken = lambda _probe, request, argv=argv: launch.TurnCommand(argv, request.cwd, {})
                engine.Engine(campaign, models=stand_in.no_models, probe=stand_in.probe, command=broken, report=lambda _line: None, poll_seconds=0.05).run()
                self.assertEqual(self.blocked(campaign)["outcome"], "failed")
                self.assertIn(expected, self.blocked(campaign)["reason"])
                store.retry(campaign, "alpha")

    def test_a_turn_beyond_its_time_limit_is_ended_with_everything_it_started(self):
        campaign = self.campaign(time_limit_minutes=0.05)
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "stand-in: hang")

        self.run_engine(campaign)

        blocked = self.blocked(campaign)
        self.assertEqual(blocked["outcome"], "timed-out")
        self.assertIn("0.05 minutes", blocked["reason"])
        self.assert_job_peak_after_end(campaign)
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

    def test_a_reported_session_other_than_the_requested_one_blocks_the_agent_and_is_recorded(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "stand-in: other-session\nsay: hi")

        self.run_engine(campaign)

        requested = self.command(campaign, 1)["requested"]["session"]
        self.assertEqual(self.blocked(campaign)["reason"], f"the tool reported session another-{requested} where {requested} was requested")
        self.assertEqual(self.agent(campaign)["session"], f"another-{requested}")

    def test_a_turn_the_installed_tool_cannot_express_is_refused_before_anything_runs(self):
        campaign = self.campaign()
        (campaign.directory / "config.toml").write_text('[profiles.main]\nprovider = "copilot"\nmodel = "model-a"\neffort = "high"\n', encoding="utf-8")
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "say: hi")
        lacking = lambda key: stand_in.probe(key, without=("effort",))

        engine.Engine(campaign, models=stand_in.no_models, probe=lacking, report=lambda _line: None, poll_seconds=0.05).run()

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
        self.assert_job_peak_after_end(campaign)
        for pid in json.loads((self.state / "hanging.json").read_text(encoding="utf-8")):
            self.assertTrue(wait_until(lambda pid=pid: not process.alive(pid)), f"process {pid} is still running")
        self.assertFalse((campaign.directory / "engine.lock").exists())

    def test_stopping_the_engine_before_the_tool_starts_leaves_no_agent_marked_running(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "say: hi")

        def interrupted(_key):
            raise KeyboardInterrupt

        engine.Engine(campaign, models=stand_in.no_models, probe=interrupted, command=stand_in.command(self.state), report=lambda _line: None, poll_seconds=0.05).run()

        blocked = self.blocked(campaign)
        self.assertEqual((blocked["turn"], blocked["outcome"]), (1, "interrupted"))
        self.assertIn("before this turn's tool was started", blocked["reason"])
        self.assertFalse((campaign.directory / "engine.lock").exists())
        store.retry(campaign, "alpha")
        self.run_engine(campaign)
        self.assertEqual(self.result(campaign, 2)["reply"], "turn 1: say: hi")

    @unittest.skipUnless(process.WINDOWS, "the job is how a tree is held on Windows")
    def test_a_tree_that_could_not_be_put_in_a_job_is_still_ended_and_the_result_says_so(self):
        campaign = self.campaign(time_limit_minutes=0.05)
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "stand-in: hang")

        with unittest.mock.patch.object(process, "_job_for", return_value=(None, "refused for the test")):
            self.run_engine(campaign)

        self.assertEqual(self.result(campaign, 1)["outcome"], "timed-out")
        self.assertEqual(self.result(campaign, 1)["containment"], "not held: refused for the test")
        self.assertIsNone(self.result(campaign, 1)["load_peak"])
        for pid in json.loads((self.state / "hanging.json").read_text(encoding="utf-8")):
            self.assertTrue(wait_until(lambda pid=pid: not process.alive(pid)), f"process {pid} is still running")

    def test_a_result_says_how_the_tools_processes_were_held(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        self.send_and_run(campaign, "say: hi")
        self.assertEqual(self.result(campaign, 1)["containment"], "job" if process.WINDOWS else "process group")

    def assert_job_peak_after_end(self, campaign):
        turn = store.turn_directory(campaign, "alpha", 1)
        self.assertFalse((turn / engine.LOAD_FILE).exists())
        result = self.result(campaign, 1)
        if result["containment"] == "job":
            self.assertGreaterEqual(result["load_peak"]["processes"], 1)
            self.assertGreater(result["load_peak"]["memory_bytes"], 0)
        else:
            self.assertIsNone(result["load_peak"])

    @unittest.skipUnless(process.WINDOWS, "Windows can refuse to replace an open file")
    def test_a_live_load_replace_collision_does_not_fail_the_turn(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        replace = os.replace
        collisions = []

        def replace_after_read(source, target):
            if Path(target).name == engine.LOAD_FILE:
                collisions.append(target)
                raise PermissionError("load sample is open in another process")
            return replace(source, target)

        with unittest.mock.patch.object(os, "replace", side_effect=replace_after_read):
            self.assertEqual(self.send_and_run(campaign, "say: completed despite the collision"), [])
        self.assertTrue(collisions)
        self.assertEqual(self.result(campaign, 1)["outcome"], "completed")
        self.assert_job_peak_after_end(campaign)
        turn = store.turn_directory(campaign, "alpha", 1)
        self.assertFalse((turn / f"{engine.LOAD_FILE}.tmp").exists())

    @unittest.skipUnless(process.WINDOWS, "Windows job accounting")
    def test_a_finished_turn_records_its_job_high_water_figures(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        self.assertEqual(self.send_and_run(campaign, "stand-in: pause 0.4\nsay: hello"), [])
        result = self.result(campaign, 1)
        self.assertEqual(result["outcome"], "completed")
        if result["containment"] != "job":
            self.skipTest(result["containment"])
        peak = result.get("load_peak", {})
        for name, minimum in (("processes", 1), ("cpu_seconds", 0), ("memory_bytes", 1)):
            with self.subTest(figure=name):
                self.assertGreaterEqual(peak[name], minimum)

    @unittest.skipUnless(process.WINDOWS, "Windows job accounting")
    def test_a_running_turn_keeps_live_load_figures_beside_it_that_end_with_the_turn(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "stand-in: pause 1.5\nsay: hello")
        seen = []
        finished = threading.Event()
        observer = None

        def watch():
            path = store.turn_directory(campaign, "alpha", 1) / "load.json"
            while not finished.is_set():
                try:
                    seen.append(json.loads(path.read_text(encoding="utf-8")))
                    return
                except (OSError, ValueError):
                    finished.wait(0.02)

        def report(line):
            nonlocal observer
            if line.startswith("alpha: turn 1 started"):
                observer = threading.Thread(target=watch)
                observer.start()

        try:
            self.run_engine(campaign, report)
        finally:
            finished.set()
            if observer is not None:
                observer.join()
        self.assertEqual(self.result(campaign, 1)["outcome"], "completed")
        if self.result(campaign, 1)["containment"] != "job":
            self.skipTest("no job")
        self.assertTrue(seen, "load.json must appear while the turn runs")
        for name in ("processes", "cpu_seconds", "memory_bytes"):
            with self.subTest(figure=name):
                self.assertGreaterEqual(seen[0][name], 0)
        self.assertFalse((store.turn_directory(campaign, "alpha", 1) / "load.json").exists())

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
        # The session the tool had already reported is kept, so a retry continues it.
        self.assertTrue(self.result(campaign, 1)["session"])
        self.assertEqual(self.agent(campaign)["session"], self.result(campaign, 1)["session"])
        if process.WINDOWS:
            for pid in json.loads((self.state / "hanging.json").read_text(encoding="utf-8")):
                self.assertTrue(wait_until(lambda pid=pid: not process.alive(pid)), f"process {pid} outlived its engine")
        store.retry(campaign, "alpha")
        self.assertEqual(store.inbox(campaign, "alpha"), [1])


class RecoveryTests(EngineCase):
    """An engine that stopped between recording a result and the agent's state."""

    def unapplied(self, campaign, before):
        """Put the agent back as it was while the turn ran, leaving the recorded result."""
        agent = self.agent(campaign)
        agent.update(before, status="running", blocked=None, running={"turn": agent["turns"], "started": store.now()})
        store.write_agent(campaign, agent)

    def test_an_engine_for_one_agent_leaves_the_unread_reply_of_another_for_an_engine_for_all(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.add_agent(campaign, "beta", "main")
        self.send_and_run(campaign, "say: one")
        read = store.turn_directory(campaign, "alpha", 1) / "requests.json"
        self.assertTrue(read.exists())
        read.unlink()  # The engine stopped after it recorded the result and before it read the reply.
        store.queue(campaign, "beta", "say: two")

        stand_in.make_engine(campaign, self.state, only=("beta",)).run()
        self.assertEqual((self.agent(campaign, "beta")["turns"], read.exists()), (1, False))

        self.run_engine(campaign)
        self.assertTrue(read.exists())

    def test_a_recorded_failure_still_blocks_the_agent_and_keeps_its_session(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        before = {key: value for key, value in self.agent(campaign).items() if key in ("session", "sessions", "session_turns", "session_compactions")}
        self.send_and_run(campaign, "stand-in: fail\nsay: try")
        session = self.result(campaign, 1)["session"]
        self.unapplied(campaign, before)
        store.queue(campaign, "alpha", "say: must wait for the operator")

        self.assertEqual(self.run_engine(campaign), ["alpha"])

        agent = self.agent(campaign)
        self.assertEqual((agent["status"], agent["blocked"]["turn"], agent["blocked"]["outcome"]), ("blocked", 1, "failed"))
        self.assertEqual((agent["turns"], agent["session"], agent["session_turns"]), (1, session, 1))
        self.assertEqual(store.inbox(campaign, "alpha"), [2])

    def test_a_recorded_completion_keeps_the_session_it_started(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        before = {key: value for key, value in self.agent(campaign).items() if key in ("session", "sessions", "session_turns", "session_compactions")}
        self.send_and_run(campaign, "say: first")
        self.unapplied(campaign, before)

        self.send_and_run(campaign, "say: second")

        self.assertEqual(self.result(campaign, 2)["reply"], "turn 2: say: second")
        self.assertEqual(self.result(campaign, 2)["session"], self.result(campaign, 1)["session"])
        self.assertEqual(self.agent(campaign)["session_turns"], 2)

    def test_a_result_already_applied_is_not_applied_again(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        self.send_and_run(campaign, "say: first")
        before = self.agent(campaign)

        self.run_engine(campaign)
        self.run_engine(campaign)

        self.assertEqual(self.agent(campaign), before)

    def test_a_turn_whose_files_were_begun_and_never_marked_running_is_interrupted(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "say: hi")
        with store.agent_lock(campaign, "alpha"):
            store.take_inbox(campaign, "alpha", store.turn_directory(campaign, "alpha", 1) / "input")

        self.assertEqual(self.run_engine(campaign), ["alpha"])

        self.assertEqual(self.agent(campaign)["blocked"]["outcome"], "interrupted")
        store.retry(campaign, "alpha")
        self.assertEqual(store.inbox(campaign, "alpha"), [1])

    def test_a_record_of_another_format_stops_the_engine_and_is_left_unchanged(self):
        for name in ("result.json", "command.json"):
            with self.subTest(file=name):
                campaign = store.create_campaign(self.home, name.split(".")[0], self.workspace)
                store.add_agent(campaign, "alpha", "main")
                self.send_and_run(campaign, "say: first")
                path = store.turn_directory(campaign, "alpha", 1) / name
                if name == "command.json":
                    (path.parent / "result.json").unlink()
                text = json.dumps({**json.loads(path.read_text(encoding="utf-8")), "version": 2})
                path.write_text(text, encoding="utf-8")
                agent = self.agent(campaign)
                agent.update(status="running", running={"turn": 1, "started": store.now()})
                store.write_agent(campaign, agent)

                with self.assertRaisesRegex(store.StoreError, "left unchanged"):
                    self.run_engine(campaign)

                self.assertEqual(path.read_text(encoding="utf-8"), text)
                self.assertFalse((campaign.directory / "engine.lock").exists())


class ProbeTests(EngineCase):
    def test_a_tool_is_asked_about_itself_once_while_it_answers_and_its_file_is_unchanged(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        asked = []

        def probe(key):
            asked.append(key)
            return stand_in.probe(key)

        running = engine.Engine(campaign, models=stand_in.no_models, probe=probe, command=stand_in.command(self.state), report=lambda _line: None, poll_seconds=0.05)
        for text in ("say: one", "say: two", "say: three"):
            store.queue(campaign, "alpha", text)
            running.run()

        self.assertEqual(asked, ["copilot"])
        self.assertEqual(self.result(campaign, 3)["reply"], "turn 3: say: three")

    def test_a_tool_that_did_not_answer_is_asked_again_on_the_next_turn(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "say: hi")
        answers = [providers.Probe(providers.provider("copilot")), stand_in.probe()]
        running = engine.Engine(campaign, models=stand_in.no_models, probe=lambda _key: answers.pop(0), command=launch.turn_command, report=lambda _line: None, poll_seconds=0.05)

        self.assertEqual(running.run(), ["alpha"])
        self.assertEqual(self.agent(campaign)["blocked"]["reason"], "Copilot is not installed")
        store.retry(campaign, "alpha")
        running._command = stand_in.command(self.state)
        running.run()

        self.assertEqual(self.result(campaign, 2)["outcome"], "completed")
        self.assertEqual(answers, [])

    def test_a_tool_whose_file_changed_is_asked_again(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        tool = self.state / "tool"
        tool.write_text("one", encoding="utf-8")
        asked = []

        def probe(key):
            asked.append(key)
            found = stand_in.probe(key)
            return providers.Probe(found.provider, str(tool), found.version_text, found.version, found.capabilities)

        running = engine.Engine(campaign, models=stand_in.no_models, probe=probe, command=stand_in.command(self.state), report=lambda _line: None, poll_seconds=0.05)
        store.queue(campaign, "alpha", "say: one")
        running.run()
        tool.write_text("a newer version", encoding="utf-8")
        store.queue(campaign, "alpha", "say: two")
        running.run()

        self.assertEqual(len(asked), 2)
        self.assertEqual(self.command(campaign, 2)["probed"], {"path": str(tool), "version": "stand-in 1.0.0"})


class RenewalTests(EngineCase):
    def requested(self, campaign, number):
        return self.command(campaign, number)["requested"]

    def test_after_the_turn_limit_the_next_turn_starts_a_fresh_session_given_the_records(self):
        campaign = self.campaign(renew_after_turns=2)
        store.add_agent(campaign, "alpha", "main")
        self.send_and_run(campaign, "say: build the importer\nKeep every decision in the ledger.")
        self.send_and_run(campaign, "say: now the exporter")
        store.note(campaign, "alpha", "Chose streaming because the files are larger than memory.")
        lines = []
        store.queue(campaign, "alpha", "say: and the report")

        self.run_engine(campaign, lines.append)

        self.assertIn("alpha: turn 3 started on copilot with model model-a in a fresh session: the session has run 2 turns", lines)
        self.assertEqual(self.requested(campaign, 2)["resume"], True)
        self.assertEqual(self.requested(campaign, 3)["resume"], False)
        self.assertEqual(self.command(campaign, 3)["renewed_because"], "the session has run 2 turns")
        self.assertIsNone(self.command(campaign, 2)["renewed_because"])
        third = self.result(campaign, 3)
        # The stand-in counts turns for each session: this one is new.
        self.assertEqual(third["reply"], "turn 1: say: and the report")
        self.assertNotEqual(third["session"], self.result(campaign, 1)["session"])
        agent = self.agent(campaign)
        self.assertEqual([entry["first_turn"] for entry in agent["sessions"]], [1, 3])
        self.assertEqual((agent["session"], agent["session_turns"], agent["status"]), (third["session"], 1, "idle"))

        brief = self.brief(campaign, 3)
        turns = store.agent_directory(campaign, "alpha") / "turns"
        for expected in (
            "## You are continuing earlier work in a fresh session",
            "### Your original instructions\n\nsay: build the importer\nKeep every decision in the ledger.",
            "### Decisions and reasons recorded so far",
            "Chose streaming because the files are larger than memory.",
            f"- Turn 1 (completed), in {turns / '001'}. Input: say: build the importer Keep every decision in the ledger. Reply: turn 1: say: build the importer",
            f"- Turn 2 (completed), in {turns / '002'}. Input: say: now the exporter Reply: turn 2: say: now the exporter",
            "### The latest 2 turns in full",
            "#### Turn 2 (completed)\n\nYou were given:\n\nsay: now the exporter\n\nYou replied:\n\nturn 2: say: now the exporter",
            "## What to do in this turn\n\n## Input 003\n\nsay: and the report",
        ):
            self.assertIn(expected, brief)
        self.assertNotIn("continuing earlier work", self.brief(campaign, 2))

    def test_compactions_the_tool_reports_are_counted_and_bring_a_fresh_session(self):
        campaign = self.campaign(renew_after_compactions=3)
        store.add_agent(campaign, "alpha", "main")
        self.send_and_run(campaign, "stand-in: compact 2\nsay: one")
        self.send_and_run(campaign, "stand-in: compact 1\nsay: two")
        self.assertEqual((self.result(campaign, 1)["compactions"], self.agent(campaign)["session_compactions"]), (2, 3))
        self.assertEqual(self.requested(campaign, 2)["resume"], True)

        self.send_and_run(campaign, "say: three")

        self.assertEqual(self.command(campaign, 3)["renewed_because"], "the session's context was compacted 3 times")
        self.assertEqual(self.requested(campaign, 3)["resume"], False)
        self.assertEqual(self.agent(campaign)["session_compactions"], 0)

    def test_the_operator_can_ask_for_a_fresh_session(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        with self.assertRaisesRegex(store.StoreError, "has no session to renew"):
            store.renew(campaign, "alpha")
        self.send_and_run(campaign, "say: one")

        store.renew(campaign, "alpha")
        self.send_and_run(campaign, "say: two")
        self.send_and_run(campaign, "say: three")

        self.assertEqual(self.command(campaign, 2)["renewed_because"], "a fresh session was asked for")
        self.assertEqual([self.requested(campaign, number)["resume"] for number in (1, 2, 3)], [False, False, True])
        self.assertEqual(self.result(campaign, 3)["session"], self.result(campaign, 2)["session"])
        self.assertFalse(self.agent(campaign)["renew"])

    def test_a_retry_in_a_new_session_is_given_the_records(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        self.send_and_run(campaign, "say: one")
        self.send_and_run(campaign, "stand-in: fail\nsay: two")

        store.retry(campaign, "alpha", new_session=True)
        self.run_engine(campaign)

        self.assertEqual(self.requested(campaign, 3)["resume"], False)
        self.assertIn("- Turn 2 (failed)", self.brief(campaign, 3))
        self.assertIn("### Your original instructions\n\nsay: one", self.brief(campaign, 3))

    def test_a_fresh_session_that_never_began_is_tried_again_and_the_old_one_is_kept(self):
        campaign = self.campaign(renew_after_turns=1)
        store.add_agent(campaign, "alpha", "main")
        self.send_and_run(campaign, "say: one")
        first = self.result(campaign, 1)["session"]

        self.send_and_run(campaign, "stand-in: silent\nsay: two")

        agent = self.agent(campaign)
        self.assertEqual((agent["status"], agent["session"]), ("blocked", first))
        self.assertEqual(self.requested(campaign, 2)["resume"], False)
        store.release(campaign, "alpha")
        self.send_and_run(campaign, "say: three")
        self.assertEqual(self.requested(campaign, 3)["resume"], False)
        self.assertEqual(self.result(campaign, 3)["reply"], "turn 1: say: three")
        self.assertEqual(self.agent(campaign)["session"], self.result(campaign, 3)["session"])

    def test_only_the_latest_turns_are_given_in_full_and_every_turn_is_listed(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        long = "word " * 200
        for number in range(1, 8):
            self.send_and_run(campaign, f"say: step {number} {long if number == 2 else ''}".rstrip())

        context = engine.renewal_context(campaign, "alpha", 8)

        self.assertIn("### The latest 5 turns in full", context)
        self.assertEqual([f"#### Turn {number} (completed)" in context for number in range(1, 8)], [False, False, True, True, True, True, True])
        self.assertEqual([f"- Turn {number} (completed), in " in context for number in range(1, 8)], [True] * 7)
        second = next(line for line in context.splitlines() if line.startswith("- Turn 2 "))
        self.assertIn(" ... Reply: ", second)
        self.assertLess(len(second), 2 * engine.EXCERPT_CHARACTERS + 400)
        self.assertEqual(engine.renewal_context(campaign, "alpha", 1), "")


class LockTests(EngineCase):
    def record(self, campaign, pid, host=None):
        import socket

        store.write_state(campaign.directory / "engine.lock", engine.LOCK_FORMAT, {"pid": pid, "host": host or socket.gethostname(), "started": store.now()})

    def test_an_engine_that_cannot_remove_its_record_lets_go_of_the_campaign_all_the_same(self):
        campaign = self.campaign()
        refused = PermissionError("another program has the file open")
        # A page reads the record as the engine ends: for a moment, and then for as long as the engine tries.
        for failures in (3, None):
            with self.subTest(failures=failures):
                left, remove = [failures], Path.unlink

                def unlink(path, *arguments, **named):
                    if path.name == "engine.lock" and left[0] != 0:
                        left[0] = left[0] and left[0] - 1
                        raise refused
                    return remove(path, *arguments, **named)

                lock = engine.Lock(campaign)
                self.addCleanup(lambda lock=lock: lock._handle and store.drop_guard(lock._handle))
                with unittest.mock.patch.object(Path, "unlink", unlink):
                    with lock:
                        self.assertTrue(engine.holder(campaign)["running"])
                self.assertEqual(lock.path.exists(), failures is None)
                self.assertFalse((engine.holder(campaign) or {}).get("running"))
                with engine.Lock(campaign):
                    pass

        # A failed cleanup must not hide why the engine stopped.
        problem = RuntimeError("turn failed")
        with self.assertRaises(RuntimeError) as caught:
            with unittest.mock.patch.object(Path, "unlink", side_effect=OSError("record is busy")):
                with engine.Lock(campaign):
                    raise problem
        self.assertIs(caught.exception, problem)
        self.assertFalse(engine.holder(campaign)["running"])

    def test_a_second_engine_refuses_and_names_the_holder(self):
        campaign = self.campaign()
        with engine.Lock(campaign):
            with self.assertRaisesRegex(engine.EngineError, f"already running this campaign: process {os.getpid()} on host"):
                stand_in.make_engine(campaign, self.state).run()
            self.assertTrue((campaign.directory / "engine.lock").exists(), "the refused engine removed the holder's record")
        self.assertFalse((campaign.directory / "engine.lock").exists())
        with engine.Lock(campaign):
            pass

    def test_a_lock_left_by_a_process_that_is_gone_is_replaced(self):
        campaign = self.campaign()
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        self.record(campaign, gone.pid)

        with engine.Lock(campaign):
            holder = json.loads((campaign.directory / "engine.lock").read_text(encoding="utf-8"))
            self.assertEqual(holder["pid"], os.getpid())

    def test_a_record_whose_process_number_now_belongs_to_another_program_is_not_a_running_engine(self):
        campaign = self.campaign()
        with engine.Lock(campaign):
            self.assertTrue(engine.holder(campaign)["running"])
            # Looking does not disturb the engine: it still holds the campaign.
            with self.assertRaises(engine.EngineError):
                engine.Lock(campaign).__enter__()
        # An engine that was killed leaves its record and its guard file. The record names a process that is
        # alive, this one, as it would after the number was given to another program; nothing holds the guard.
        self.record(campaign, os.getpid())
        (campaign.directory / "engine.guard").touch()
        self.assertEqual((engine.holder(campaign)["here"], engine.holder(campaign)["running"]), (True, False))
        with engine.Lock(campaign):
            self.assertTrue(engine.holder(campaign)["running"])
        self.assertEqual((process.alive(0), process.alive(-1), process.alive(os.getpid())), (False, False, True))

    def test_of_two_engines_that_find_a_dead_holder_only_one_takes_the_campaign(self):
        campaign = self.campaign()
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        self.record(campaign, gone.pid)
        first, second = engine.Lock(campaign), engine.Lock(campaign)

        with first:
            with self.assertRaisesRegex(engine.EngineError, "already running this campaign"):
                second.__enter__()
            # The loser leaving must not take the winner's lock with it.
            second.__exit__(None, None, None)
            self.assertTrue((campaign.directory / "engine.lock").exists())
            with self.assertRaises(engine.EngineError):
                engine.Lock(campaign).__enter__()

    def test_a_lock_from_another_host_is_reported_and_left(self):
        campaign = self.campaign()
        self.record(campaign, 4242, "another-host")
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
        (campaign.directory / "engine.lock").unlink()
        with engine.Lock(campaign):
            pass


class GrantTests(EngineCase):
    def run_two_turns(self, without=()):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        requests = []
        build = stand_in.command(self.state)

        def command(probe, request):
            requests.append(request)
            return build(probe, request)

        for text in ("say: one", "say: two"):
            store.queue(campaign, "alpha", text)
            engine.Engine(campaign, models=stand_in.no_models, probe=lambda key: stand_in.probe(key, without), command=command, report=lambda _line: None, poll_seconds=0.05).run()
        return campaign, requests

    def test_new_and_resumed_turns_are_granted_the_agents_directory_and_the_record_says_so(self):
        campaign, requests = self.run_two_turns()
        directory = str(store.agent_directory(campaign, "alpha"))
        self.assertEqual([request.add_directories for request in requests], [(directory,), (directory,)])
        self.assertEqual([request.resume for request in requests], [False, True])
        self.assertEqual([self.command(campaign, number)["agent_directory_granted"] for number in (1, 2)], [True, True])

    def test_a_tool_that_documents_no_grant_runs_without_one_and_the_record_says_so(self):
        campaign, requests = self.run_two_turns(without=("add-directory",))
        self.assertEqual([request.add_directories for request in requests], [(), ()])
        self.assertEqual([self.command(campaign, number)["agent_directory_granted"] for number in (1, 2)], [False, False])
        self.assertEqual(self.result(campaign, 2)["outcome"], "completed")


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
