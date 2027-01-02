"""The commands a newcomer and a script use: the short forms, ask, show, withdraw, and the page hammer opens on."""

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import hammer
import stand_in
from hammer import cli, engine, requests, store, view
from test_requests import block, says

ONE_TOOL = '[defaults]\nprovider = "copilot"\n[models]\ncopilot = "model-a"\n'


class _StandInEngines:
    """The engine module as the commands see it, with engines that launch the stand-in tool."""

    def __init__(self, state):
        self._state = state

    def __getattr__(self, name):
        return getattr(engine, name)

    def Engine(self, campaign, report=None, only=None):
        return stand_in.make_engine(campaign, self._state, report, only)


class CommandCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.home, self.state, self.workspace, self.other = root / "home", root / "state", root / "orders-service", root / "elsewhere"
        for directory in (self.home, self.state, self.workspace, self.other):
            directory.mkdir()
        (self.home / "config.toml").write_text(ONE_TOOL, encoding="utf-8")
        before = Path.cwd()
        self.addCleanup(os.chdir, before)
        os.chdir(self.workspace)
        # Turns the commands start run on the stand-in tool, as everywhere in the suite.
        patched = mock.patch.object(cli, "engine", _StandInEngines(self.state))
        patched.start()
        self.addCleanup(patched.stop)

    def run_cli(self, *arguments, answers=None, interactive=False):
        output, errors = io.StringIO(), io.StringIO()
        given = list(answers or [])

        def answer(_question):
            if not given:
                raise EOFError
            return given.pop(0)

        with mock.patch.dict(os.environ, {"HAMMER_HOME": str(self.home)}), mock.patch.object(cli, "_interactive", lambda: interactive), mock.patch(
            "builtins.input", answer
        ), contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            status = cli.main(list(arguments))
        return status, output.getvalue(), errors.getvalue()

    def campaign(self, name="orders", workspace=None):
        return store.create_campaign(self.home, name, workspace or self.workspace)

    def wait_for(self, condition, seconds=20):
        deadline = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), deadline, "what the test waited for never happened")
            time.sleep(0.05)


class DirectoryTests(CommandCase):
    def test_the_campaign_of_the_directory_and_its_only_agent_need_no_naming(self):
        campaign = self.campaign()
        store.add_agent(campaign, "lead", role="coordinator")

        self.assertEqual(self.run_cli("send", "say: one")[0], 0)
        self.assertEqual(store.inbox(campaign, "lead"), [1])
        status, output, _errors = self.run_cli("status")
        self.assertEqual(status, 0)
        self.assertIn("  lead: queued, coordinator, 0 turns\n", output)
        self.assertEqual(self.run_cli("run")[0], 0)
        status, output, _errors = self.run_cli("show")
        self.assertEqual(status, 0)
        self.assertIn("lead, turn 1 of 1: completed (copilot, model model-a)", output)
        self.assertIn("--- reply ---\nturn 1: say: one\n", output)

    def test_hammers_own_agent_is_not_the_one_meant_when_none_is_named(self):
        campaign = self.campaign()
        store.add_agent(campaign, "writer", role="coordinator")
        # hammer adds its own agent the first time a request needs it; the short commands still mean the operator's one.
        store.add_agent(campaign, store.SYS, None, store.SYS, None, system=True)

        self.assertEqual(self.run_cli("send", "say: one")[0], 0)
        self.assertEqual((store.inbox(campaign, "writer"), store.inbox(campaign, store.SYS)), ([1], []))
        self.assertEqual(self.run_cli("run")[0], 0)
        self.assertIn("writer, turn 1 of 1: completed", self.run_cli("show")[1])
        # With nothing queued, the agent hammer suggests giving work is one that takes it.
        status, output, _errors = self.run_cli("run")
        self.assertEqual(status, 0)
        self.assertIn('Give one work: hammer agent send orders writer "what to do"', output)
        # Named, hammer's own agent is shown like any other.
        self.assertEqual(self.run_cli("show", store.SYS)[0], 0)

    def test_ctrl_c_in_a_command_is_a_sentence_and_not_a_traceback(self):
        with mock.patch.object(cli, "_ask", side_effect=KeyboardInterrupt):
            status, output, errors = self.run_cli("ask", "say: one")
        self.assertEqual((status, output), (1, ""))
        self.assertIn("hammer: stopped; nothing more was changed", errors)

    def test_a_directory_with_no_campaign_or_with_two_and_a_campaign_with_no_or_several_agents_are_refused_by_name(self):
        status, _output, errors = self.run_cli("status")
        self.assertEqual(status, 1)
        self.assertIn(f"no campaign is for this directory, {Path.cwd()}", errors)
        self.assertIn("  Type: hammer   (opens the page, where you start a campaign in any directory)", errors)

        campaign = self.campaign()
        status, _output, errors = self.run_cli("show")
        self.assertEqual(status, 1)
        self.assertIn("campaign orders has no agents yet\n  Type: hammer agent add orders lead --role coordinator", errors)
        store.add_agent(campaign, "lead", role="coordinator")
        store.add_agent(campaign, "checker", role="troubleshooter")
        status, _output, errors = self.run_cli("send", "say: one")
        self.assertEqual((status, store.inbox(campaign, "lead"), store.inbox(campaign, "checker")), (1, [], []))
        self.assertIn("campaign orders has 2 agents: checker, lead. Name the one you mean", errors)
        self.assertEqual(self.run_cli("send", "say: one", "--to", "checker")[0], 0)
        self.assertEqual(store.inbox(campaign, "checker"), [1])

        self.campaign("orders-again")
        status, _output, errors = self.run_cli("status")
        self.assertEqual(status, 1)
        self.assertIn("2 campaigns are for this directory", errors)
        self.assertIn("orders, orders-again. Name the one you mean", errors)
        self.assertEqual(self.run_cli("status", "orders-again")[0], 0)
        self.assertEqual(self.run_cli("send", "say: two", "--to", "lead", "--campaign", "orders")[0], 0)

    def test_status_takes_a_campaign_name_and_says_what_a_missing_plan_is(self):
        self.campaign("billing", self.other)
        status, output, _errors = self.run_cli("status", "billing")
        self.assertEqual(status, 0)
        self.assertIn("Campaign billing: workspace", output)
        status, _output, errors = self.run_cli("monitor", "billing")
        self.assertEqual((status, errors), (1, "hammer: there is no plan file named billing. Watch a campaign with: hammer view\n"))

    def test_status_shows_each_running_turns_load_and_the_total_and_says_not_available_otherwise(self):
        campaign = self.campaign()
        for name in ("alpha", "beta"):
            store.add_agent(campaign, name, role="coordinator")
            agent = store.read_agent(campaign, name)
            agent.update(status="running", running={"turn": 1, "started": store.now()})
            store.write_agent(campaign, agent)
            store.turn_directory(campaign, name, 1).mkdir()
        mebibyte = 1024 * 1024
        with engine.Lock(campaign) as lock:
            def sample(name, **changes):
                data = {"processes": 2, "cpu_seconds": 7, "cpu_percent": 50, "memory_bytes": 200 * mebibyte, "sampled": time.monotonic(), "instance": lock.instance, **changes}
                (store.turn_directory(campaign, name, 1) / "load.json").write_text(json.dumps(data), encoding="utf-8")

            sample("alpha")
            sample("beta", processes=3, cpu_percent=None, memory_bytes=400 * mebibyte)
            said = self.run_cli("status", "orders")[1]
            self.assertIn("    now running: 2 processes, processor 50% of one core (7.0 s used), memory 200 MiB committed\n", said)
            self.assertIn("    now running: 3 processes, processor not available (7.0 s used), memory 400 MiB committed\n", said)
            self.assertIn("  All running turns: 5 processes, processor not available (14.0 s used), memory 600 MiB committed\n", said)
        said = self.run_cli("status", "orders")[1]
        self.assertIn("    now running: not available\n", said)
        self.assertIn("  All running turns: not available\n", said)
        self.assertNotIn(" 0 processes", said)

    def test_status_reads_a_campaign_whose_name_is_also_a_folder_here_and_a_plan_only_from_a_file(self):
        # A campaign named as a folder of the directory the command runs in is still a campaign.
        (self.workspace / "docs").mkdir()
        self.campaign("docs", self.other)
        status, output, _errors = self.run_cli("status", "docs", "--json")
        self.assertEqual((status, json.loads(output)["campaign"]), (0, "docs"))
        # A path that could only be a plan is read as one, there or not.
        status, _output, errors = self.run_cli("status", "plans/missing.json")
        self.assertEqual(status, 1)
        self.assertNotIn("campaign name", errors)
        plan = self.workspace / "plan.json"
        plan.write_text("{}", encoding="utf-8")
        status, output, errors = self.run_cli("status", "plan.json", "--json")
        self.assertEqual((status, output), (1, ""))
        self.assertIn("--json prints a campaign's status, and plan.json is a plan file", errors)

    def test_hammer_alone_prints_its_help_where_there_is_no_terminal_and_a_group_alone_prints_its_own(self):
        status, output, errors = self.run_cli()
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("the short way, from the directory the agents should work in:", output)
        status, output, errors = self.run_cli("agent")
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("usage: hammer agent", output)
        self.assertRegex(output, r"\n    withdraw +\S")


class AskTests(CommandCase):
    def test_ask_runs_the_turn_and_prints_only_the_reply_on_standard_output(self):
        campaign = self.campaign()
        store.add_agent(campaign, "lead", role="coordinator")

        status, output, errors = self.run_cli("ask", "run: git status\nsay: hello")

        self.assertEqual((status, output), (0, "turn 1: say: hello\n"))
        self.assertIn("lead: turn 1 started on copilot with model model-a\n", errors)
        self.assertIn("lead: turn 1 completed\n", errors)
        self.assertIn("   tool  shell git status\n", errors)
        self.assertNotIn("replied in turn", errors)

    def test_ask_adds_the_first_agent_and_says_the_command_for_it(self):
        campaign = self.campaign()
        status, output, errors = self.run_cli("ask", "say: hello")
        self.assertEqual((status, output), (0, "turn 1: say: hello\n"))
        self.assertIn("Added the campaign's first agent, lead, as coordinator: copilot, model model-a. The command for this: hammer agent add orders lead --role coordinator", errors)
        self.assertEqual([agent["name"] for agent in store.agents(campaign)], ["lead"])

    def test_ask_reports_a_turn_that_did_not_complete_and_refuses_a_blocked_agent(self):
        campaign = self.campaign()
        store.add_agent(campaign, "lead", role="coordinator")

        status, output, errors = self.run_cli("ask", "stand-in: fail\nsay: no")
        self.assertEqual((status, output), (1, ""))
        self.assertIn("lead, turn 1 failed: the tool exited with status 1", errors)
        # The commands name the campaign, the agent and the turn, so they work from any directory.
        self.assertIn("To give it that input again: hammer agent retry orders lead   To drop that input: hammer agent release orders lead   What the tool did: hammer agent show orders lead --turn 1 --output", errors)

        status, output, errors = self.run_cli("ask", "say: again")
        self.assertEqual((status, output, store.inbox(campaign, "lead")), (1, "", []))
        self.assertIn("lead is blocked: turn 1 failed", errors)
        self.assertIn("  Type: hammer agent retry orders lead", errors)
        self.assertEqual(self.run_cli("release")[0], 0)
        self.assertEqual(self.run_cli("ask", "say: again")[:2], (0, "turn 2: say: again\n"))

    def test_ask_waits_for_an_engine_that_is_already_running_the_campaign(self):
        campaign = self.campaign()
        store.add_agent(campaign, "lead", role="coordinator")
        failures = []

        def other_engine():
            # Another engine has the campaign when ask looks, watches for input and ends once it has run the turn.
            try:
                stand_in.make_engine(campaign, self.state).run(watch=True, until=lambda: (store.turn_directory(campaign, "lead", 1) / "result.json").exists())
            except Exception as exc:  # Reported by the test's own thread.
                failures.append(exc)

        thread = threading.Thread(target=other_engine, daemon=True)
        thread.start()
        self.wait_for(lambda: (engine.holder(campaign) or {}).get("running"))
        status, output, errors = self.run_cli("ask", "say: through the other engine")
        thread.join(20)

        self.assertEqual(failures, [])
        self.assertEqual((status, output), (0, "turn 1: say: through the other engine\n"))
        self.assertIn("Queued input 001 for lead.\n", errors)
        self.assertIn(f"The engine that is running this campaign (process {os.getpid()}) gives it to lead; waiting for the turn.", errors)
        self.assertNotIn("turn 1 started", errors)

    def held_by_another_engine(self, campaign, then):
        """Hold the campaign as an engine would, with no turn started, until ``then`` returns."""
        held, failures = threading.Event(), []

        def hold():
            try:
                with engine.Lock(campaign):
                    held.set()
                    then()
            except Exception as exc:  # Reported by the test's own thread.
                failures.append(exc)

        thread = threading.Thread(target=hold, daemon=True)
        thread.start()
        self.assertTrue(held.wait(20))
        return thread, failures

    def test_ask_stops_waiting_when_its_input_is_taken_back(self):
        campaign = self.campaign()
        store.add_agent(campaign, "lead", role="coordinator")

        def take_back():
            self.wait_for(lambda: store.inbox(campaign, "lead"))
            store.withdraw(campaign, "lead")
            time.sleep(1.5)  # The engine is still there when ask next looks.

        thread, failures = self.held_by_another_engine(campaign, take_back)
        status, output, errors = self.run_cli("ask", "say: never mind")
        thread.join(20)
        self.assertEqual((failures, status, output), ([], 1, ""))
        self.assertIn("Input 001 was taken back before a turn was given it, so there is no reply.", errors)
        self.assertEqual(store.turn_numbers(campaign, "lead"), [])

    def test_ask_runs_the_turn_itself_when_the_engine_it_waited_on_stops(self):
        campaign = self.campaign()
        store.add_agent(campaign, "lead", role="coordinator")
        thread, failures = self.held_by_another_engine(campaign, lambda: self.wait_for(lambda: store.inbox(campaign, "lead")))
        status, output, errors = self.run_cli("ask", "say: carried on")
        thread.join(20)
        self.assertEqual((failures, status, output), ([], 0, "turn 1: say: carried on\n"))
        self.assertIn("waiting for the turn", errors)
        self.assertIn("lead: turn 1 completed\n", errors)

    def test_ask_says_when_the_agent_became_blocked_on_an_earlier_turn(self):
        campaign = self.campaign()
        store.add_agent(campaign, "lead", role="coordinator")
        number = store.queue(campaign, "lead", "say: waiting")
        self.assertIsNone(cli._waits_on(campaign, "lead", number, 0))
        record = store.read_agent(campaign, "lead")
        record.update(status="blocked", blocked={"turn": 3, "outcome": "failed", "reason": "the tool exited with status 1"})
        store.write_agent(campaign, record)
        said = cli._waits_on(campaign, "lead", number, 0)
        self.assertIn("lead is blocked: turn 3 failed, the tool exited with status 1. Input 001 waits until that turn is retried or released:", said)
        self.assertIn("hammer agent retry orders lead", said)
        # Once a turn has taken the input, the block is that turn's own outcome and not a reason to stop waiting.
        (store.turn_directory(campaign, "lead", 4) / "input").mkdir(parents=True)
        os.replace(store.agent_directory(campaign, "lead") / "inbox" / "001.md", store.turn_directory(campaign, "lead", 4) / "input" / "001.md")
        self.assertIsNone(cli._waits_on(campaign, "lead", number, 0))

    def test_ask_starts_only_the_agent_it_asks_and_leaves_the_others_queued(self):
        campaign = self.campaign()
        store.add_agent(campaign, "lead", role="coordinator")
        store.add_agent(campaign, "checker", role="troubleshooter")
        store.queue(campaign, "checker", "say: not now")
        store.queue(campaign, "lead", "say: an earlier input")

        status, output, _errors = self.run_cli("ask", "--to", "lead", "say: this one")

        # Inputs queued for one agent are given to it together; the other agent's input still waits.
        self.assertEqual((status, output), (0, "turn 1: say: an earlier input | say: this one\n"))
        self.assertEqual((store.inbox(campaign, "checker"), store.turn_numbers(campaign, "checker")), ([1], []))

    def test_ask_takes_its_outcome_from_the_turn_that_first_took_the_input(self):
        campaign = self.campaign()
        store.add_agent(campaign, "lead", role="coordinator")
        # A turn that completed and reported another model than the one asked for leaves its agent blocked.
        status, output, errors = self.run_cli("ask", "stand-in: model model-z\nsay: hello")
        self.assertEqual((status, output), (1, "turn 1: say: hello\n"))
        self.assertIn("lead, turn 1 completed: ", errors)
        # A retry gives the same input to a later turn: the first turn stays the one the input was queued for.
        store.retry(campaign, "lead")
        stand_in.make_engine(campaign, self.state).run()
        self.assertEqual(store.turn_numbers(campaign, "lead"), [1, 2])
        self.assertEqual(cli._turn_given(campaign, "lead", 1), 1)
        self.assertEqual(cli._turn_given(campaign, "lead", 1, after=1), 2)

    def test_ask_adds_the_first_agent_from_the_campaigns_own_configuration(self):
        campaign = self.campaign()
        (self.home / "config.toml").write_text("", encoding="utf-8")
        (campaign.directory / "config.toml").write_text('[defaults]\nprovider = "copilot"\n\n[models]\ncopilot = "model-c"\n', encoding="utf-8")
        status, output, errors = self.run_cli("ask", "say: hello")
        self.assertEqual((status, output), (0, "turn 1: say: hello\n"))
        self.assertIn("lead, as coordinator: copilot, model model-c.", errors)

    def test_a_first_ask_in_a_terminal_asks_for_what_is_missing_and_nothing_is_asked_without_one(self):
        (self.home / "config.toml").unlink()
        status, _output, errors = self.run_cli("ask", "say: hello")
        self.assertEqual(status, 1)
        self.assertIn("no campaign is for this directory", errors)
        self.assertEqual(store.campaigns(self.home), [])

        ready = stand_in.probe("copilot")
        listed = mock.patch.object(cli.providers, "offered", lambda item: cli.providers.Models(item, ("model-b", "model-a"), listed=True))
        with mock.patch.object(cli.providers, "probe", lambda item: ready if item.key == "copilot" else cli.providers.Probe(item)), listed:
            # Enter takes the only tool that is ready. The tool names no default model, so Enter is no answer, and
            # neither is a number past the end of its list; 2 is the second name. Enter takes the suggested campaign name.
            status, output, errors = self.run_cli("ask", "say: hello", answers=["", "", "3", "2", ""], interactive=True)

        self.assertEqual(status, 0, errors)
        self.assertIn("Looking for the models copilot offers.\nModel to ask copilot for. Copilot lists these itself:\n   1. model-b\n   2. model-a\n  These are suggestions.", errors)
        self.assertIn("there are 2 in the list; type a number from 1 to 2, or a model name. A model whose name is a number is set with: hammer config set models.copilot 3", output)
        # What was set up is said on standard error, so standard output ends with the reply and nothing follows it.
        self.assertIn("Saved. The command for this: hammer config set defaults.provider copilot", errors)
        self.assertIn("an answer is needed; Ctrl+C stops", output)
        self.assertIn("Saved. The command for this: hammer config set models.copilot model-a", errors)
        self.assertIn(f"Created. The command for this: hammer campaign new orders-service --workspace {self.workspace}", errors)
        self.assertTrue(output.endswith("turn 1: say: hello\n"))
        self.assertIn("# hammer configuration.", (self.home / "config.toml").read_text(encoding="utf-8"))
        self.assertEqual(store.campaign_for(self.home, self.workspace), ["orders-service"])
        self.assertTrue(store.open_campaign(self.home, "orders-service").allow_all_tools)
        self.assertIn("Full access", errors)


class ReadingTests(CommandCase):
    def setUp(self):
        super().setUp()
        self.made = self.campaign()
        store.add_agent(self.made, "lead", role="coordinator")

    def test_both_show_commands_list_agent_calls_and_the_request_they_made(self):
        store.queue(self.made, "lead", "stand-in: use-tools")
        runner = stand_in.make_engine(self.made, self.state)
        runner._command = stand_in.command(self.state, mcp=True)
        self.assertEqual(runner.run(), [])
        turn = view.turn(self.made, "lead", 1)
        for command in (("agent", "show", "orders", "lead"), ("show", "lead")):
            status, said, errors = self.run_cli(*command)
            self.assertEqual(status, 0, errors)
            for words in ("Agent tools: Given", "add_agent", '"name": "second"', "refused, corrected by call 3", "request 1"):
                self.assertIn(words, said)
            for call in turn["calls"]:
                self.assertIn(call["answer"], said)
        for text in ("turn.call_count", "call.answer", "call.arguments", "call.corrected_by", "call.request", "request.tool"):
            self.assertTrue(text in view.page(), text)
        self.assertFalse("innerHTML" in view.page())

    def test_show_prints_everything_hammer_gave_the_tool_when_asked(self):
        self.run_cli("ask", "say: one")
        directory = store.turn_directory(self.made, "lead", 1)
        sent = view.turn(self.made, "lead", 1)["sent"]
        brief = (directory / "brief.md").read_text(encoding="utf-8")

        output = self.run_cli("agent", "show", "orders", "lead", "--sent")[1]

        self.assertIn(f"--- input ---\nsay: one\n\n--- what hammer sent ---\nThe command hammer ran, in {sent['folder']}:\n{sent['command']}\n", output)
        for key, value in sent["environment"].items():
            self.assertIn(f"with {key}={value} added to its environment\n", output)
        # lead is a coordinator, so its brief points to the method of that role, which is printed after the brief.
        method = store.agent_directory(self.made, "lead") / "method.md"
        pointed = f"A file the brief points to, as it is now: How an agent of its role works, {method} ({len(method.read_text(encoding='utf-8')):,} characters):\n{method.read_text(encoding='utf-8').rstrip()}"
        self.assertIn(f"\nThe brief that command points to, {directory / 'brief.md'} ({len(brief):,} characters):\n{brief.rstrip()}\n\n{pointed}\n\n{cli.SENT_NOTE}\n\n--- reply ---\n", output)
        self.assertIn("The tool adds its own instructions, skills and tools, and hammer cannot see them.", cli.SENT_NOTE)
        self.assertEqual(self.run_cli("show", "--sent")[1], output)
        self.assertEqual(json.loads(self.run_cli("show", "--json", "--sent")[1])["sent"], sent)
        # A part that is not on record is said to be missing, and a refused turn says why it has no command.
        (directory / "command.json").unlink()
        (directory / "brief.md").unlink()
        output = self.run_cli("show", "--sent")[1]
        self.assertIn(f"--- what hammer sent ---\nNo command is on record for this turn.\n\nNo brief is on record for this turn; it would be {directory / 'brief.md'}\n", output)
        refused = {**view.turn(self.made, "lead", 1), "outcome": "refused", "sent": {**sent, "command": None}}
        with mock.patch.object(view, "turn", return_value=refused):
            output = self.run_cli("show", "--sent")[1]
        self.assertIn("No command: hammer refused this turn before it ran a tool.\n\nThe brief hammer wrote for this turn, ", output)

    def test_show_lists_turns_and_queued_input_prints_the_ledger_and_gives_json(self):
        self.assertEqual(self.run_cli("show")[1], 'lead has had no turn yet; nothing is queued for it.\nGive it work: hammer agent send orders lead "what to do"\n')
        self.run_cli("ask", "say: one")
        self.run_cli("ask", "stand-in: fail\nsay: two")
        self.run_cli("release")
        self.run_cli("send", "say: three and more")
        self.run_cli("note", "Round once, after summing.")

        self.assertEqual(
            self.run_cli("agent", "show", "orders", "lead", "--list")[1].splitlines(),
            [
                "lead: queued, coordinator",
                "  turn 1: completed",
                "  turn 2: failed (the tool exited with status 1 and reported that the turn did not finish; the stand-in was told to fail)",
                "  input 003: queued  say: three and more",
                "One turn in full: hammer agent show orders lead --turn N",
            ],
        )
        self.assertIn("Round once, after summing.", self.run_cli("show", "--ledger")[1])
        output = self.run_cli("show", "--turn", "2", "--output")[1]
        self.assertIn("lead, turn 2 of 2: failed (copilot, model model-a)\nReason: the tool exited with status 1", output)
        self.assertIn("--- what the tool did ---\n", output)
        self.assertIn(" error  the stand-in was told to fail\n", output)
        self.assertIn("--- reply ---\n(no reply on record)\n", output)
        self.assertEqual(json.loads(self.run_cli("show", "--json", "--turn", "1")[1]), view.turn(self.made, "lead", 1))
        self.assertNotIn("what hammer sent", output)
        self.assertEqual(json.loads(self.run_cli("show", "--json", "--list")[1]), view.agent(self.made, "lead"))
        # Each shape of --json is one thing, and a combination it cannot give is refused and not half given.
        self.assertEqual(json.loads(self.run_cli("show", "--json", "--ledger")[1]), {"name": "lead", "ledger": view.agent(self.made, "lead")["ledger"]})
        status, output, errors = self.run_cli("show", "--json", "--output")
        self.assertEqual((status, output), (1, ""))
        self.assertIn("--json does not carry --output", errors)
        state = json.loads(self.run_cli("status", "--json")[1])
        self.assertEqual((state["campaign"], state["agents"][0]["name"], state["agents"][0]["queued"]), ("orders", "lead", 1))
        status, _output, errors = self.run_cli("show", "--turn", "9")
        self.assertEqual((status, errors), (1, "hammer: agent lead has no turn 9; its turns are 1 to 2\n"))
        store.add_agent(self.made, "newcomer", role="troubleshooter")
        status, output, errors = self.run_cli("agent", "show", self.made.name, "newcomer", "--json")
        self.assertEqual((status, output), (1, ""))
        self.assertIn("newcomer has had no turn yet, so there is no turn to print", errors)

    def test_queued_input_is_taken_back_and_a_turn_keeps_what_it_took(self):
        self.run_cli("send", "say: first")
        self.run_cli("send", "say: second")
        self.assertEqual(self.run_cli("withdraw")[1], "Took back input 002 from lead; no turn will be given it. It said:\nsay: second\n")
        status, _output, errors = self.run_cli("withdraw", "--input", "7")
        self.assertEqual(status, 1)
        self.assertIn("input 007 is not queued for lead; queued now: 001. An input a turn has taken cannot be taken back", errors)
        self.run_cli("run")
        status, _output, errors = self.run_cli("withdraw")
        self.assertEqual((status, errors), (1, "hammer: nothing is queued for lead; there is no input to take back\n"))
        self.assertEqual(view.turn(self.made, "lead", 1)["input"], "say: first")

    def test_retry_and_release_meant_for_another_turn_change_nothing(self):
        self.run_cli("ask", "stand-in: fail\nsay: no")
        for action in ("retry", "release"):
            status, _output, errors = self.run_cli(action, "--turn", "2")
            self.assertEqual((status, errors), (1, "hammer: agent lead is now blocked on turn 1, not turn 2; nothing was changed\n"))
        self.assertEqual(self.run_cli("agent", "release", "orders", "lead", "--turn", "1")[0], 0)

    def test_the_engine_prints_the_start_of_each_reply_and_where_the_rest_is(self):
        said = []
        store.queue(self.made, "lead", "say: a short reply")
        stand_in.make_engine(self.made, self.state, said.append).run()
        self.assertEqual(said[-3:], ["lead: turn 1 completed", "lead replied in turn 1:\n  | turn 1: say: a short reply", "lead: turn 1 made no request to hammer."])

        lines = engine.reply_lines(self.made, "lead", 4, "\n".join(f"line {number}" for number in range(40))).splitlines()
        self.assertEqual((lines[0], lines[1], lines[20], len(lines)), ("lead replied in turn 4:", "  | line 0", "  | line 19", 22))
        self.assertEqual(lines[-1], "  | ... the whole reply: hammer agent show orders lead --turn 4")
        long_line = engine.reply_lines(self.made, "lead", 4, "x" * 5000).splitlines()
        self.assertEqual((len(long_line), len(long_line[1])), (3, engine.REPLY_CHARACTERS + 4))

    def test_a_setting_that_changes_nothing_says_so_and_the_first_one_makes_the_explained_file(self):
        (self.home / "config.toml").unlink()
        self.assertIn("Set defaults.provider in", self.run_cli("config", "set", "defaults.provider", "copilot")[1])
        self.assertIn("# hammer configuration.", (self.home / "config.toml").read_text(encoding="utf-8"))
        self.assertIn("hammer does not check a model or effort name", self.run_cli("config", "set", "models.copilot", "model-a")[1])
        self.assertIn("models.copilot is already model-a in", self.run_cli("config", "set", "models.copilot", "model-a")[1])
        self.assertIn("models.codex was not set in", self.run_cli("config", "unset", "models.codex")[1])
        (self.home / "config.toml").unlink()
        self.assertIn("config.toml (not written yet)", self.run_cli("config", "show")[1])
        self.assertIn("To make the roles usable: hammer config set defaults.provider TOOL", self.run_cli("config", "show")[1])

    def test_every_action_of_the_page_has_a_command(self):
        parser = cli._parser()
        agent_actions = set(parser.groups["agent"]._subparsers._group_actions[0].choices)
        request_actions = set(parser.groups["request"]._subparsers._group_actions[0].choices)
        for action in view.ACTIONS:
            with self.subTest(action=action):
                if action in ("allow-tools", "agent-tools"):
                    self.assertIn(action, parser.groups["campaign"]._subparsers._group_actions[0].choices)
                    continue
                if action == "withdraw-task":
                    parsed = parser.parse_args(["task", "withdraw", "work", "7"])
                    self.assertEqual((parsed.action, parsed.campaign, parsed.number), ("withdraw", "work", 7))
                    continue
                if action == "accept-limit":
                    parsed = parser.parse_args(["limit", "accept", "work", "3"])
                    self.assertEqual((parsed.action, parsed.campaign, parsed.number), ("accept", "work", 3))
                    continue
                if action == "notice-seen":
                    parsed = parser.parse_args(["notice", "seen", "work", "7"])
                    self.assertEqual((parsed.action, parsed.campaign, parsed.number), ("seen", "work", 7))
                    continue
                if action.startswith("copy-"):
                    self.assertIn(action.removeprefix("copy-"), parser.groups["copy"]._subparsers._group_actions[0].choices)
                    continue
                # Retrying in a fresh session is the retry command with --new-session.
                # What decides a request is the hammer request command of the same name.
                self.assertIn("retry" if action == "retry-fresh" else action, request_actions if action in view.REQUEST_ACTIONS else agent_actions)
        self.assertIn("--new-session", parser.groups["agent"]._subparsers._group_actions[0].choices["retry"].format_help())

    def test_access_is_visible_at_creation_opening_and_in_the_campaign(self):
        self.assertIn("allow-tools", view.ACTIONS)
        self.assertNotIn("limit", view.ACTIONS)
        page = view.page()
        for part in ('id="place-access"', "project.allow_all_tools", 'action: "allow-tools"', "Full access", "Restricted", "outside the project"):
            with self.subTest(part=part):
                self.assertIn(part, page)


class RequestCommandTests(CommandCase):
    def test_scratch_list_shows_the_size_of_retained_scratch_folders(self):
        status, _, errors = self.started("First turn.")
        self.assertEqual((status, errors), (0, ""))
        campaign = store.open_campaign(self.home, "orders")
        first = store.turn_directory(campaign, "lead", 1) / "scratch"
        (first / "probe.txt").write_text("first", encoding="utf-8")
        status, _, errors = self.run_cli("agent", "send", "orders", "lead", "stand-in: write-scratch second!")
        self.assertEqual((status, errors), (0, ""))
        status, _, errors = self.run_cli("run", "orders")
        self.assertEqual((status, errors), (0, ""))

        status, said, errors = self.run_cli("scratch", "list", "orders", "--json")
        self.assertEqual((status, errors), (0, ""))
        data = json.loads(said)
        self.assertEqual(data["bytes"], 12)
        second = store.turn_directory(campaign, "lead", 2) / "scratch"
        self.assertEqual(
            [(item["agent"], item["turn"], item["path"], item["bytes"]) for item in data["turns"]],
            [("lead", 1, str(first), 5), ("lead", 2, str(second), 7)],
        )
        self.assertEqual((first / "probe.txt").read_text(encoding="utf-8"), "first")
        self.assertEqual((second / "probe.txt").read_text(encoding="utf-8"), "second!")

    def test_scratch_list_skips_turns_without_a_folder_and_does_not_follow_links_out(self):
        self.assertEqual(self.started("First turn.")[0], 0)
        campaign = store.open_campaign(self.home, "orders")
        scratch = store.turn_directory(campaign, "lead", 1) / "scratch"
        outside = Path(self.home) / "outside-data"
        outside.mkdir()
        (outside / "big.txt").write_text("x" * 100, encoding="utf-8")
        (scratch / "own.txt").write_text("abc", encoding="utf-8")
        linked = scratch / "linked"
        try:
            if os.name == "nt":
                subprocess.run(["cmd", "/c", "mklink", "/J", str(linked), str(outside)], check=True, capture_output=True)
            else:
                linked.symlink_to(outside, target_is_directory=True)
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("this machine cannot make a directory link")
        data = json.loads(self.run_cli("scratch", "list", "orders", "--json")[1])
        self.assertEqual(data["bytes"], 3)
        self.assertEqual([str(linked)], data["turns"][0]["unmeasured"])
        self.assertIn("Not measured completely", self.run_cli("scratch", "list", "orders")[1])
        linked.rmdir() if os.name == "nt" else linked.unlink()
        shutil.rmtree(scratch)
        self.assertEqual(json.loads(self.run_cli("scratch", "list", "orders", "--json")[1]), {"bytes": 0, "turns": []})
        self.assertEqual((outside / "big.txt").stat().st_size, 100)

    def test_the_operator_lists_and_accepts_open_limits_and_keeps_their_history(self):
        status, _, errors = self.started(
            "Two things are deferred.",
            block("limit", "The export format is deferred."),
            block("limit", "Large files are not tested."),
        )
        self.assertEqual((status, errors), (0, ""))

        status, said, errors = self.run_cli("limit", "list", "orders")
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("The export format is deferred.", said)
        self.assertIn("Large files are not tested.", said)
        status, said, errors = self.run_cli("limit", "accept", "orders", "1")
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("1", said)

        with self.subTest("an accepted limit leaves the default list"):
            said = self.run_cli("limit", "list", "orders")[1]
            self.assertNotIn("The export format is deferred.", said)
            self.assertIn("Large files are not tested.", said)
            self.assertIn("limit list orders --all", said)
        with self.subTest("its history stays under its number"):
            everything = json.loads(self.run_cli("limit", "list", "orders", "--all", "--json")[1])
            self.assertEqual(
                [(item["number"], item["state"], item["text"]) for item in everything["limits"]],
                [(1, "accepted", "The export format is deferred."), (2, "open", "Large files are not tested.")],
            )
            self.assertEqual(everything["limits"][0]["accepted"]["by"], "operator")
        with self.subTest("a limit that does not exist or is already accepted is refused"):
            self.assertEqual(self.run_cli("limit", "accept", "orders", "1")[0], 1)
            self.assertEqual(self.run_cli("limit", "accept", "orders", "9")[0], 1)

    def test_the_operator_lists_and_marks_outside_change_notices_seen_and_keeps_their_history(self):
        status, _, errors = self.started(
            "Two changes were made outside the project.",
            block("outside-change", "Edited a shared config file."),
            block("ask", "May I keep it?", to="operator", **{"outside-changes": '["Installed a global tool."]'}),
        )
        self.assertEqual((status, errors), (0, ""))

        status, said, errors = self.run_cli("notice", "list", "orders")
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("Edited a shared config file.", said)
        self.assertIn("Installed a global tool.", said)
        self.assertEqual(self.run_cli("notice", "seen", "orders", "1")[0], 0)

        with self.subTest("a seen notice leaves the default list but the question stays waiting"):
            said = self.run_cli("notice", "list", "orders")[1]
            self.assertNotIn("Edited a shared config file.", said)
            self.assertIn("Installed a global tool.", said)
            self.assertIn("notice list orders --all", said)
        with self.subTest("its history stays under its number"):
            everything = json.loads(self.run_cli("notice", "list", "orders", "--all", "--json")[1])
            self.assertEqual([(item["number"], bool(item["seen"])) for item in everything["notices"]], [(1, True), (2, False)])
        with self.subTest("a notice that does not exist or is already seen is refused"):
            self.assertEqual(self.run_cli("notice", "seen", "orders", "1")[0], 1)
            self.assertEqual(self.run_cli("notice", "seen", "orders", "9")[0], 1)

    def started(self, *parts, limit=None):
        """Make a campaign whose coordinator's first reply holds these parts, and run it."""
        self.run_cli("campaign", "new", "orders", *(("--message-limit", str(limit)) if limit is not None else ()))
        self.run_cli("agent", "add", "orders", "lead", "--role", "coordinator")
        self.run_cli("agent", "send", "orders", "lead", says(*parts))
        return self.run_cli("run", "orders")

    def test_what_waits_is_listed_shown_approved_and_answered(self):
        status, said, errors = self.started(
            "I need a writer, and a decision.",
            block("add-agent", "Writes the fixes.", name="impl-a", role="peer-writer"),
            block("ask", "Fix the parser first, or the totals?"),
        )
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("2 requests wait for you: hammer request list orders\n", said)
        self.assertIn("Tools act without asking: yes   (hammer campaign allow-tools orders off)\n", said)

        status, said, _ = self.run_cli("request", "list", "orders")
        self.assertEqual(status, 0)
        self.assertEqual(
            said,
            "Campaign orders: 2 requests wait for you\n"
            "  request 1 from lead, turn 1: add an agent: add impl-a as peer-writer\n"
            "    it would run on copilot, with model model-a\n"
            '    waits for you: hammer request approve orders 1   or: hammer request decline orders 1 "why"\n'
            "  request 2 from lead, turn 1: a question: to you: Fix the parser first, or the totals?\n"
            '    waits for your answer: hammer request answer orders 2 "your answer"\n'
            "Messages between agents: 0 of 30 passed.\n",
        )

        status, said, _ = self.run_cli("request", "show", "orders", "1")
        self.assertIn("Request 1 of campaign orders: add an agent\nFrom lead, in its turn 1, at ", said)
        self.assertIn("  name: impl-a\n  role: peer-writer\nAn approval would use copilot, with model model-a.\n\nWrites the fixes.\n\nWaits for you: hammer request approve orders 1", said)
        self.assertEqual(json.loads(self.run_cli("request", "show", "orders", "1", "--json")[1])["would_use"], {"tool": "copilot", "model": "model-a"})

        status, said, errors = self.run_cli("request", "approve", "orders", "1", "--tool", "codex", "--model", "model-x")
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("Approved request 1: impl-a was added as peer-writer of pair set default, on codex with model model-x. lead is told in its next turn.\n", said)
        self.assertEqual([agent["name"] for agent in store.agents(store.open_campaign(self.home, "orders"))], ["impl-a", "lead"])

        status, said, errors = self.run_cli("request", "answer", "orders", "2", "The parser first.")
        self.assertEqual((status, said), (0, "Answered request 2. lead is given your answer in its next turn.\n"))
        status, said, errors = self.run_cli("request", "answer", "orders", "2", "And then the totals.")
        self.assertEqual((status, said), (1, ""))
        self.assertIn("request 2 does not wait for you: it is done", errors)

        self.assertEqual(self.run_cli("request", "list", "orders")[1].splitlines()[0], "Campaign orders: nothing waits for you. Every request: hammer request list orders --all")
        everything = json.loads(self.run_cli("request", "list", "orders", "--all", "--json")[1])
        self.assertEqual([(item["number"], item["state"]) for item in everything["requests"]], [(1, "done"), (2, "done")])
        self.assertEqual((everything["waiting"], everything["held"], everything["limit"]), ([], 0, 30))
        said = self.run_cli("request", "list", "orders", "--all")[1]
        self.assertIn("    done: impl-a was added as peer-writer of pair set default, on codex with model model-x\n", said)

    def test_a_turn_is_printed_with_what_its_reply_asked_for(self):
        self.started("I need a writer.", block("add-agent", "Writes the fixes.", name="impl-a", role="peer-writer"), "That is all.")

        said = self.run_cli("agent", "show", "orders", "lead")[1]

        self.assertIn("--- reply ---\nI need a writer.\n\n[Request 1: add an agent]\n\nThat is all.\n", said)
        self.assertNotIn("kind: add-agent", said.split("--- reply ---")[1])
        self.assertIn("--- what this reply asked hammer for ---\nrequest 1, add an agent: add impl-a as peer-writer\n  waits for you: hammer request approve orders 1", said)
        turn = json.loads(self.run_cli("agent", "show", "orders", "lead", "--json")[1])
        self.assertEqual([(item["number"], item["kind"], item["text"]) for item in turn["requests"]], [(1, "add-agent", "Writes the fixes.")])

    def test_a_request_is_declined_with_a_reason_or_without(self):
        self.started(block("add-agent", name="impl-a", role="peer-writer"), block("add-agent", name="impl-b", role="peer-reviewer"))

        self.assertEqual(self.run_cli("request", "decline", "orders", "1", "One pair is enough for now.")[1], "Declined request 1. lead is told in its next turn, with your reason.\n")
        self.assertEqual(self.run_cli("request", "decline", "orders", "2")[1], "Declined request 2. lead is told in its next turn.\n")

        campaign = store.open_campaign(self.home, "orders")
        self.assertEqual([agent["name"] for agent in store.agents(campaign)], ["lead"])
        self.assertIn("    you declined it: One pair is enough for now.\n", self.run_cli("request", "list", "orders", "--all")[1])
        status, _, errors = self.run_cli("request", "approve", "orders", "1")
        self.assertEqual(status, 1)
        self.assertIn("request 1 does not wait for you: it is declined", errors)
        status, _, errors = self.run_cli("request", "show", "orders", "7")
        self.assertEqual(status, 1)
        self.assertIn("campaign orders has no request 7; its requests are 1 to 2", errors)

    def test_messages_held_at_the_limit_are_shown_and_delivered_when_the_operator_says_so(self):
        self.run_cli("campaign", "new", "orders", "--message-limit", "1")
        self.run_cli("agent", "add", "orders", "lead", "--role", "coordinator")
        self.run_cli("agent", "add", "orders", "impl-a", "--role", "coordinator-reviewer")
        self.run_cli("agent", "add", "orders", "impl-b", "--role", "troubleshooter")
        first = block("assign", "Fix the date parser.", task="parse-dates", to="impl-a")
        second = block("assign", "Check the totals.", task="totals", to="impl-b")
        (self.state / "script-impl-a.json").write_text(json.dumps({"1": "Done.\n\n" + block("report", "Fixed and tested.", task="parse-dates", outcome="done")}), encoding="utf-8")
        self.run_cli("agent", "send", "orders", "lead", says(first, second))
        self.run_cli("run", "orders")

        said = self.run_cli("status", "orders")[1]
        self.assertIn("2 messages between agents are held, because 1 of 1 have passed: hammer request carry-on orders\n", said)
        said = self.run_cli("request", "list", "orders")[1]
        self.assertIn("Messages between agents: 1 of 1 passed, 2 held. Deliver them: hammer request carry-on orders\n  held: a message for impl-b, from request 2\n  held: a message for lead, from request 3\n", said)
        said = self.run_cli("task", "list", "orders")[1]
        self.assertEqual(
            said,
            "Campaign orders: 2 tasks\n"
            "  parse-dates: done; for impl-a; given by lead in request 1\n"
            "  totals: open, with impl-b; for impl-b; given by lead in request 2\n",
        )
        self.assertEqual([task["state"] for task in json.loads(self.run_cli("task", "list", "orders", "--json")[1])], ["done", "open"])

        said = self.run_cli("campaign", "limit", "orders", "5")[1]
        self.assertEqual(said, "Campaign orders: agents may pass each other 5 messages before hammer holds the next ones for you; 1 has passed.\n2 are held now. Deliver them and start the count again: hammer request carry-on orders\n")
        said = self.run_cli("request", "carry-on", "orders")[1]
        self.assertEqual(said, "The agents carry on: 2 messages that waited were delivered, and the count starts again at 2 of 5.\n")
        campaign = store.open_campaign(self.home, "orders")
        self.assertEqual((len(store.inbox(campaign, "impl-b")), len(store.inbox(campaign, "lead"))), (1, 1))
        self.assertEqual(requests.summary(campaign)["held"], 0)

    def test_a_limit_must_be_a_whole_number_and_zero_holds_every_message(self):
        self.run_cli("campaign", "new", "orders")
        with self.assertRaises(SystemExit):
            self.run_cli("campaign", "limit", "orders", "-1")
        with self.assertRaisesRegex(Exception, "must be a whole number, 0 or more"):
            cli._count("1.5")
        self.assertEqual(store.open_campaign(self.home, "orders").agent_message_limit, 30)

        self.assertEqual(self.run_cli("campaign", "limit", "orders", "0")[0], 0)

        self.assertEqual(store.open_campaign(self.home, "orders").agent_message_limit, 0)

    def test_probe_reports_agent_tools_for_new_and_resumed_turns(self):
        missing = {"codex": ("resume/mcp",), "claude": ("mcp-allow",), "antigravity": ("add-directory",)}
        with mock.patch.object(cli.providers, "probe", lambda item: stand_in.probe(item.key, missing.get(item.key, ()))):
            status, said, errors = self.run_cli("providers", "--probe")
        self.assertEqual(status, 0, errors)
        self.assertEqual(said.count("agent tools: "), 5)
        self.assertIn("agent tools: new turns only", said)
        self.assertIn("agent tools: new and resumed turns", said)
        self.assertIn("agent tools: unavailable", said)

    def test_agent_tools_are_on_unless_the_operator_turns_them_off(self):
        self.run_cli("campaign", "new", "orders", "--restricted")
        self.assertEqual(json.loads(self.run_cli("campaign", "show", "orders", "--json")[1])["agent_tools"], "on")
        self.assertIn("Agent tools: on ", self.run_cli("campaign", "show", "orders")[1])
        # A campaign made before hammer had agent tools has no setting for them.
        path = store.open_campaign(self.home, "orders").directory / "campaign.json"
        record = json.loads(path.read_text(encoding="utf-8"))
        del record["settings"]["agent_tools"]
        path.write_text(json.dumps(record), encoding="utf-8")
        self.assertEqual(store.open_campaign(self.home, "orders").agent_tools, "on")
        for setting in ("off", "on"):
            self.assertEqual(self.run_cli("campaign", "new", setting, "--agent-tools", setting)[0], 0)
            self.assertEqual(store.open_campaign(self.home, setting).agent_tools, setting)
            status, said, errors = self.run_cli("campaign", "agent-tools", "orders", setting)
            self.assertEqual(status, 0, errors)
            self.assertIn("next turn", said)
            self.assertIn("Agent tools: " + setting, self.run_cli("campaign", "show", "orders")[1])
            data = json.loads(self.run_cli("status", "orders", "--json")[1])
            self.assertEqual((data["agent_tools"], data["allow_all_tools"]), (setting, False))

    def test_campaign_new_defaults_to_full_access_and_accepts_both_explicit_choices(self):
        for name, flags, allowed in (("orders", [], True), ("old-script", ["--allow-all-tools"], True), ("limited", ["--restricted"], False)):
            with self.subTest(name=name):
                status, said, errors = self.run_cli("campaign", "new", name, *flags)
                self.assertEqual(status, 0, errors)
                self.assertIs(store.open_campaign(self.home, name).allow_all_tools, allowed)
                self.assertIn("Full access" if allowed else "Restricted", said)
        with self.assertRaises(SystemExit):
            self.run_cli("campaign", "new", "both", "--restricted", "--allow-all-tools")
        self.assertNotIn("both", store.campaigns(self.home))

    def test_the_access_command_changes_the_next_turn(self):
        self.run_cli("campaign", "new", "orders", "--restricted")
        self.run_cli("agent", "add", "orders", "lead", "--role", "coordinator")
        campaign = store.open_campaign(self.home, "orders")
        self.run_cli("ask", "say: one", "--campaign", "orders")
        self.assertIs(store.read_state(store.turn_directory(campaign, "lead", 1) / "command.json", engine.COMMAND_FORMAT)["requested"]["allow_all_tools"], False)

        status, said, errors = self.run_cli("campaign", "allow-tools", "orders", "on")

        self.assertEqual((status, errors), (0, ""))
        self.assertIn("An agent can then run any command and change any file that you can on this machine.\nTake it back: hammer campaign allow-tools orders off\n", said)
        self.assertTrue(store.open_campaign(self.home, "orders").allow_all_tools)
        self.assertIn("Tools act without asking: yes   (hammer campaign allow-tools orders off)\n", self.run_cli("status", "orders")[1])
        self.assertTrue(json.loads(self.run_cli("status", "orders", "--json")[1])["allow_all_tools"])
        self.run_cli("ask", "say: two", "--campaign", "orders")
        self.assertIs(store.read_state(store.turn_directory(campaign, "lead", 2) / "command.json", engine.COMMAND_FORMAT)["requested"]["allow_all_tools"], True)

        self.run_cli("campaign", "allow-tools", "orders", "off")

        self.assertFalse(store.open_campaign(self.home, "orders").allow_all_tools)

    def test_the_help_names_every_request_command(self):
        with contextlib.redirect_stdout(io.StringIO()) as said, self.assertRaises(SystemExit):
            cli.main(["--help"])
        for command in ("hammer request list NAME", "hammer request approve NAME N", "hammer request decline NAME N", "hammer request answer NAME N", "hammer request carry-on NAME", "hammer task list NAME", "hammer campaign limit NAME N", "hammer campaign allow-tools NAME on"):
            with self.subTest(command=command):
                self.assertIn(command, said.getvalue())
        said = self.run_cli("request")[1]
        for action in ("list", "show", "approve", "decline", "answer", "carry-on"):
            self.assertIn(f"    {action} ", said)


class ModelQuestionTests(CommandCase):
    def ask(self, found, answers):
        said = []
        given = list(answers)
        with mock.patch.object(cli.providers, "offered", lambda item: found(item)), mock.patch("builtins.input", lambda question: (said.append(question), given.pop(0))[1]), contextlib.redirect_stdout(io.StringIO()):
            return cli._ask_model("grok", said.append), said

    def test_enter_takes_the_default_the_tool_itself_names_and_any_other_name_can_be_typed(self):
        def listed(item):
            return cli.providers.Models(item, ("grok-4.6", "grok-4.7"), default="grok-4.7", listed=True)

        chosen, said = self.ask(listed, [""])
        self.assertEqual(chosen, "grok-4.7")
        self.assertIn("   2. grok-4.7   (grok calls this its default)", said)
        self.assertEqual(said[-1], "Type a number from the list, or the full name of another model of grok [2]: ")
        self.assertEqual(self.ask(listed, ["1"])[0], "grok-4.6")
        self.assertEqual(self.ask(listed, ["002"])[0], "grok-4.7")
        # A name the list does not hold is taken as typed: the list never limits the choice.
        self.assertEqual(self.ask(listed, ["grok-5-preview"])[0], "grok-5-preview")
        # Only plain digits are a number from the list. A digit of another kind is a name, and a number past the list is asked again.
        self.assertEqual(self.ask(listed, ["\u00b2"])[0], "\u00b2")
        self.assertEqual(self.ask(listed, ["0", "123", "1"])[0], "grok-4.6")

    def test_hammers_own_suggestions_say_so_and_none_is_taken_without_being_chosen(self):
        def suggested(item):
            return cli.providers.Models(item, ("grok-4.7",), why="grok is not installed here")

        chosen, said = self.ask(suggested, ["", "1"])
        self.assertEqual(chosen, "grok-4.7")
        self.assertIn("Model to ask grok for. Grok is not installed here, so these are hammer's own suggestions, read from Grok 1.0.122; they may be out of date:", said)
        self.assertEqual(said[-1], "Type a number from the list, or the full name of another model of grok: ")

        chosen, said = self.ask(lambda item: cli.providers.Models(item, (), why="grok did not answer"), ["grok-4.7"])
        self.assertEqual((chosen, said[-1]), ("grok-4.7", "Model to ask grok for, named as grok itself accepts it: "))


class StartTests(CommandCase):
    """What hammer with no command serves: the campaigns there are, a directory to start one in, then that campaign."""

    def setUp(self):
        super().setUp()
        (self.workspace / "api").mkdir()
        (self.workspace / "web").mkdir()
        (self.workspace / "notes.txt").write_text("not a folder", encoding="utf-8")
        billing = self.campaign("billing", self.other)
        store.add_agent(billing, "lead", role="coordinator")
        self.viewer = view.Viewer(None, home=self.home, here=self.workspace).start()
        self.addCleanup(self.viewer.close)
        self.base = f"http://127.0.0.1:{self.viewer.port}"

    def request(self, path, body=None):
        headers = {view.TOKEN_HEADER: self.viewer.token}
        if body is not None:
            headers.update({"Content-Type": "application/json", "Origin": self.base})
        asked = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode("utf-8"), headers=headers)
        try:
            with urllib.request.urlopen(asked, timeout=10) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read().decode("utf-8"))

    def test_before_a_campaign_is_chosen_the_page_is_given_the_campaigns_and_folder_names_only(self):
        status, state = self.request("/api/state")
        self.assertEqual((status, state["campaign"], state["here"]), (200, None, str(self.workspace)))
        # The pages show the version as hammer --version prints it.
        self.assertEqual(state["version"], f"HAL {hammer.__version__}")
        # And where everything is kept, before a campaign is chosen and after.
        self.assertEqual((state["data"], view.state(store.open_campaign(self.home, "billing"))["data"]), (str(self.home), str(self.home)))
        self.assertEqual(view.state(store.open_campaign(self.home, "billing"))["version"], state["version"])
        self.assertEqual(
            state["projects"],
            [{"name": "billing", "workspace": str(self.other), "agents": ["lead"], "engine": False, "here": False, "allow_all_tools": True, "agent_tools": "on", "problem": None}],
        )
        status, place = self.request("/api/places")
        self.assertEqual((status, place["path"], place["directories"], place["suggested"]), (200, str(self.workspace), ["api", "web"], "orders-service"))
        self.assertEqual((place["parent"], place["campaigns"], place["more"]), (str(self.workspace.parent), [], 0))
        status, place = self.request("/api/places?path=" + urllib.request.quote(str(self.other)))
        self.assertEqual((status, place["campaigns"], place["suggested"]), (200, ["billing"], "elsewhere"))
        for path, message in (("relative/path", "give the whole path of a directory"), (str(self.workspace / "notes.txt"), "cannot be opened as a directory"), (str(self.workspace / "none"), "cannot be opened as a directory")):
            with self.subTest(path=path):
                status, answer = self.request("/api/places?path=" + urllib.request.quote(path))
                self.assertEqual(status, 400)
                self.assertIn(message, answer["error"])
        for path in ("/api/agent?name=lead", "/api/settings"):
            self.assertEqual(self.request(path), (409, {"error": "no campaign is chosen yet; choose one on this page first"}))
        self.assertEqual(self.request("/api/action", {"action": "send", "agent": "lead", "text": "x"})[0], 409)

    def test_a_new_campaign_is_started_in_the_chosen_directory_and_the_viewer_is_then_bound_to_it(self):
        self.assertEqual(self.request("/api/campaign", {"name": "Bad Name", "workspace": str(self.workspace)})[0], 400)
        self.assertEqual(self.request("/api/campaign", {"name": "orders", "workspace": "relative"})[0], 400)
        self.assertEqual(self.request("/api/campaign", {"name": "orders", "workspace": str(self.workspace / "none")})[0], 400)
        self.assertFalse(self.viewer.chosen.is_set())

        status, answer = self.request("/api/campaign", {"name": "orders", "workspace": str(self.workspace / "api")})

        self.assertEqual((status, answer), (200, {"message": f"Created campaign orders. Its agents work in {self.workspace / 'api'}."}))
        self.assertTrue(self.viewer.chosen.is_set())
        made = store.open_campaign(self.home, "orders")
        self.assertEqual((made.workspace, made.allow_all_tools), (str(self.workspace / "api"), True))
        status, state = self.request("/api/state")
        self.assertEqual((state["campaign"], state["agents"], [role["role"] for role in state["roles"]]), ("orders", [], list(store.AGENT_ROLES)))
        # Chosen once: the folder listing closes and no other campaign can be opened or made from this page.
        self.assertEqual(self.request("/api/places")[0], 404)
        status, answer = self.request("/api/campaign", {"name": "billing"})
        self.assertEqual((status, answer["error"]), (400, "this page already shows campaign orders; run hammer again to open another"))

    def test_agent_tools_on_the_page_before_and_after_the_engine_starts(self):
        for value in (True, "yes", None):
            self.assertEqual(self.request("/api/campaign", {"name": "billing", "agent_tools": value})[0], 400)
        self.assertEqual(self.request("/api/campaign", {"name": "billing", "agent_tools": "off"})[0], 200)
        self.assertEqual(self.request("/api/state")[1]["agent_tools"], "off")
        self.assertEqual(self.request("/api/action", {"action": "agent-tools"})[0], 400)
        self.assertEqual(self.request("/api/action", {"action": "agent-tools", "agent_tools": "on"})[0], 200)
        self.assertEqual(self.request("/api/state")[1]["agent_tools"], "on")
        for part in ('id="place-agent-tools"', 'action: "agent-tools"', "project.agent_tools", "campaign.agent_tools"):
            self.assertTrue(part in view.page(), part)

    def test_access_can_be_restricted_at_creation_and_changed_while_open(self):
        creating = {"name": "limited", "workspace": str(self.workspace)}
        for bad in ("false", 0, None):
            self.assertEqual(self.request("/api/campaign", dict(creating, allow_all_tools=bad))[0], 400)
        self.assertEqual(self.request("/api/campaign", dict(creating, allow_all_tools=False))[0], 200)
        self.assertFalse(self.request("/api/state")[1]["allow_all_tools"])
        for allowed in (True, False):
            self.assertEqual(self.request("/api/action", {"action": "allow-tools", "allow_all_tools": allowed})[0], 200)
            self.assertIs(store.open_campaign(self.home, "limited").allow_all_tools, allowed)
            self.assertIs(self.request("/api/state")[1]["allow_all_tools"], allowed)

    def test_access_can_be_changed_before_the_engine_starts_on_open(self):
        store.change_campaign(store.open_campaign(self.home, "billing"), allow_all_tools=False)
        self.assertEqual(self.request("/api/campaign", {"name": "billing", "allow_all_tools": True})[0], 200)
        self.assertTrue(self.viewer.campaign.allow_all_tools)
        self.assertTrue(store.open_campaign(self.home, "billing").allow_all_tools)

    def test_an_existing_campaign_is_opened_and_a_viewer_started_for_one_campaign_has_no_chooser(self):
        store.change_campaign(store.open_campaign(self.home, "billing"), allow_all_tools=False)
        self.assertFalse(self.request("/api/state")[1]["projects"][0]["allow_all_tools"])
        self.assertEqual(self.request("/api/campaign", {"name": "missing"})[0], 400)
        self.assertEqual(self.request("/api/campaign", {"name": "billing"}), (200, {"message": "Opened campaign billing."}))
        self.assertEqual(self.request("/api/state")[1]["campaign"], "billing")
        self.assertFalse(self.request("/api/state")[1]["allow_all_tools"])

        bound = view.Viewer(store.open_campaign(self.home, "billing")).start()
        self.addCleanup(bound.close)
        base, self.base, token, self.viewer.token = self.base, f"http://127.0.0.1:{bound.port}", self.viewer.token, bound.token
        try:
            self.assertEqual(self.request("/api/places")[0], 404)
            self.assertEqual(self.request("/api/campaign", {"name": "billing"})[0], 404)
        finally:
            self.base, self.viewer.token = base, token

    def test_hammer_start_serves_the_chooser_then_runs_the_chosen_campaign_and_says_each_step(self):
        result, ran, errors, said = self.start_and_choose()
        self.assertEqual((result, ran, errors), ([0], [("orders", True)], ""))
        self.assertIn(f"Everything it keeps is in {self.home}.", said)
        self.assertIn("Tool and model: copilot, model model-a", said)
        self.assertIn(f"Campaign orders: its agents work in {self.workspace}\n", said)
        self.assertIn("Full access", said)
        self.assertTrue(store.open_campaign(self.home, "orders").allow_all_tools)
        self.assertIn("The command for this campaign alone: hammer run orders --view\n", said)
        self.assertIn("To carry on: hammer   (and open orders on the page), or hammer run orders --view\n", said)

    def test_hammer_start_with_no_tool_chosen_says_how_to_choose_one_and_still_serves_the_page(self):
        # A campaign may carry its own choice, so a home without one does not stop the page from opening.
        (self.home / "config.toml").write_text("", encoding="utf-8")
        result, ran, errors, said = self.start_and_choose()
        self.assertEqual((result, ran, errors), ([0], [("orders", True)], ""))
        self.assertIn("No AI tool and model are chosen for every campaign yet. The page asks for them when you add an agent; from a terminal: hammer config set defaults.provider TOOL", said)

    def test_hammer_start_says_what_is_wrong_with_a_configuration_it_cannot_read(self):
        # A fault in the file is not a choice still to be made, and the page cannot put it right.
        (self.home / "config.toml").write_text("[defaults\nprovider = ", encoding="utf-8")
        result, ran, errors, said = self.start_and_choose()
        self.assertEqual((result, errors), ([0], ""))
        self.assertIn(f"The configuration cannot be used as it is: {self.home / 'config.toml'}", said)
        self.assertNotIn("The page asks for them", said)

    def test_hammer_start_asks_nothing_in_the_terminal_even_on_a_first_run(self):
        # Nothing is set and there is no campaign: the page asks for the tool and model where an agent is added.
        (self.home / "config.toml").unlink()
        for name in [campaign for campaign in store.campaigns(self.home)]:
            shutil.rmtree(store.open_campaign(self.home, name).directory)
        asked = []
        with mock.patch.object(cli, "_interactive", lambda: True), mock.patch("builtins.input", lambda question: asked.append(question) or ""), mock.patch.object(
            cli.providers, "probe", side_effect=AssertionError("no tool is looked for at start")
        ):
            result, ran, errors, said = self.start_and_choose(interactive=True)
        self.assertEqual((result, ran, errors, asked), ([0], [("orders", True)], "", []))
        self.assertIn("No AI tool and model are chosen for every campaign yet. The page asks for them when you add an agent", said)
        self.assertFalse((self.home / "config.toml").exists())

    def start_and_choose(self, interactive=False):
        """Run hammer start, start the campaign orders on its page, and return what it did and said."""
        ran, output, errors, result = [], io.StringIO(), io.StringIO(), []
        engines = _StandInEngines(self.state)
        engines.Engine = lambda campaign, report=None: types.SimpleNamespace(run=lambda watch=False: ran.append((campaign.name, watch)) or [])

        def start():
            with mock.patch.object(cli, "engine", engines):
                result.append(cli.main(["start", "--no-browser"]))

        with mock.patch.dict(os.environ, {"HAMMER_HOME": str(self.home)}), mock.patch.object(cli, "_interactive", lambda: interactive), contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            thread = threading.Thread(target=start, daemon=True)
            thread.start()
            deadline = time.monotonic() + 20
            found = None
            while not found and time.monotonic() < deadline:
                found = re.search(r"hammer in your browser: (http://127\.0\.0\.1:\d+)/#(\S+)\n(?=.*On that page)", output.getvalue(), re.S)
                time.sleep(0.05)
            self.assertTrue(found, output.getvalue() + errors.getvalue())
            asked = urllib.request.Request(
                found.group(1) + "/api/campaign",
                data=json.dumps({"name": "orders", "workspace": str(self.workspace)}).encode("utf-8"),
                headers={view.TOKEN_HEADER: found.group(2), "Content-Type": "application/json", "Origin": found.group(1)},
            )
            with urllib.request.urlopen(asked, timeout=10) as response:
                self.assertEqual(response.status, 200)
            thread.join(20)
        return result, ran, errors.getvalue(), output.getvalue()

    def test_the_page_adds_an_agent_and_takes_queued_input_back(self):
        self.request("/api/campaign", {"name": "billing"})
        billing = store.open_campaign(self.home, "billing")
        status, answer = self.request("/api/action", {"action": "add", "agent": "checker", "role": "peer-reviewer", "set": ""})
        self.assertEqual((status, answer["message"]), (200, "Added agent checker as peer-reviewer of pair set default: copilot, model model-a. Type what it should do and press Send."))
        self.assertEqual(self.request("/api/action", {"action": "add", "agent": "checker", "role": "coordinator"})[0], 400)
        self.assertEqual(self.request("/api/action", {"action": "add", "agent": "other"})[1]["error"], "choose a role for the agent: one of coordinator, coordinator-reviewer, troubleshooter, peer-writer, peer-reviewer")
        (self.home / "config.toml").write_text("", encoding="utf-8")
        status, answer = self.request("/api/action", {"action": "add", "agent": "other", "role": "coordinator"})
        self.assertEqual(status, 400)
        self.assertTrue(answer["error"].endswith("Choose them in this form, or under Roles and models at the top of this page"), answer["error"])
        self.assertEqual([agent["name"] for agent in store.agents(billing)], ["checker", "lead"])

        store.queue(billing, "lead", "say: one")
        store.queue(billing, "lead", "say: two")
        self.assertEqual(self.request("/api/action", {"action": "withdraw", "agent": "lead", "input": 1}), (200, {"message": "Took back input 001 from lead; no turn will be given it.", "text": "say: one\n"}))
        self.assertEqual(self.request("/api/action", {"action": "withdraw", "agent": "lead", "input": 1})[0], 400)
        self.assertEqual(self.request("/api/action", {"action": "withdraw", "agent": "lead", "input": "2"})[0], 400)
        self.assertEqual(store.inbox(billing, "lead"), [2])

    def add(self, agent, role, **more):
        return self.request("/api/action", {"action": "add", "agent": agent, "role": role, **more})

    def settings(self):
        found = store.configuration([self.home / "config.toml"])
        return found.default_provider, found.models

    def test_the_form_that_adds_an_agent_is_told_what_its_role_lacks_and_saves_the_choice_with_the_agent(self):
        self.request("/api/campaign", {"name": "billing"})
        models = {"copilot": "model-a"}
        self.assertEqual(self.request("/api/needs?role=coordinator"), (200, {"tool": "copilot", "model": "model-a", "own_model": None, "models": models}))
        self.assertEqual(self.request("/api/needs?role=peer-writer&set=")[1]["model"], "model-a")
        self.assertEqual(self.request("/api/needs?role=boss")[0], 400)
        # A pair set that is not defined is said while the form is filled in, not after it is sent.
        self.assertEqual(self.request("/api/needs?role=peer-writer&set=planning"), (400, {"error": "no pair set named planning; pair sets defined: default"}))

        # Nothing is set at all, as on a first run: the home has no configuration file.
        (self.home / "config.toml").unlink()
        self.assertEqual(self.request("/api/needs?role=coordinator")[1], {"tool": None, "model": None, "own_model": None, "models": {}})
        status, answer = self.add("other", "coordinator", tool="grok", model="grok-4.7")
        self.assertEqual(
            (status, answer["message"]),
            (
                200,
                "Saved for every campaign: defaults.provider grok, models.grok grok-4.7. You can change them under Roles and models. "
                "Added agent other as coordinator: grok, model grok-4.7. Type what it should do and press Send.",
            ),
        )
        # Saved as hammer config set saves them, in the file with every setting explained.
        self.assertIn("# hammer configuration.", (self.home / "config.toml").read_text(encoding="utf-8"))
        self.assertEqual(self.settings(), ("grok", {"grok": "grok-4.7"}))
        self.assertEqual(self.request("/api/needs?role=troubleshooter")[1], {"tool": "grok", "model": "grok-4.7", "own_model": None, "models": {"grok": "grok-4.7"}})

        # A role on a tool with no model lacks only the model, which is saved for that tool.
        store.set_values(self.home / "config.toml", {"roles.troubleshooter.provider": "codex"})
        self.assertEqual(self.request("/api/needs?role=troubleshooter")[1]["model"], None)
        status, answer = self.add("fixer", "troubleshooter", tool="codex", model="gpt-6.3-astra")
        self.assertEqual(status, 200, answer)
        self.assertTrue(answer["message"].startswith("Saved for every campaign: models.codex gpt-6.3-astra. "), answer["message"])
        self.assertEqual(self.settings(), ("grok", {"grok": "grok-4.7", "codex": "gpt-6.3-astra"}))
        # What the form sent and the role already has is no change, and the agent is added.
        status, answer = self.add("late", "coordinator", tool="grok", model="grok-4.7")
        self.assertEqual((status, answer["message"][:16]), (200, "Added agent late"))

    def test_a_refused_agent_saves_nothing_and_no_choice_that_is_made_is_ever_replaced(self):
        self.request("/api/campaign", {"name": "billing"})
        billing = store.open_campaign(self.home, "billing")
        config = self.home / "config.toml"
        config.unlink()

        def refused(expected, agent, role, **more):
            before, agents = (config.read_bytes() if config.exists() else None), [item["name"] for item in store.agents(billing)]
            status, answer = self.add(agent, role, **more)
            self.assertEqual(status, 400, answer)
            self.assertIn(expected, answer["error"])
            self.assertEqual(config.read_bytes() if config.exists() else None, before, "a refused agent changed the configuration")
            self.assertEqual([item["name"] for item in store.agents(billing)], agents)

        # Each of these is refused before anything is saved: the agent could not be added afterwards.
        refused("agent name 'Not A Name' must be lower-case words", "Not A Name", "coordinator", tool="grok", model="grok-4.7")
        refused("an agent named lead already exists in campaign billing", "lead", "coordinator", tool="grok", model="grok-4.7")
        refused("no pair set named planning", "writer", "peer-writer", set="planning", tool="grok", model="grok-4.7")
        refused("known providers", "other", "coordinator", tool="gemini", model="model-x")
        refused("choose the AI tool this agent's turns run on; nothing was saved", "other", "coordinator", model="grok-4.7")
        refused("choose the model to ask grok for; nothing was saved", "other", "coordinator", tool="grok")

        # A model is set for a tool that is not the default. Choosing that tool must not replace it.
        config.write_text('[models]\ngrok = "grok-4.7"\n', encoding="utf-8")
        self.assertEqual(self.request("/api/needs?role=coordinator")[1], {"tool": None, "model": None, "own_model": None, "models": {"grok": "grok-4.7"}})
        refused("the model for grok is already set, to grok-4.7, and the form asked for grok-4.6; nothing was saved", "other", "coordinator", tool="grok", model="grok-4.6")
        status, answer = self.add("other", "coordinator", tool="grok")
        self.assertEqual(status, 200, answer)
        self.assertTrue(answer["message"].startswith("Saved for every campaign: defaults.provider grok. "), answer["message"])
        self.assertEqual(self.settings(), ("grok", {"grok": "grok-4.7"}))

        # The role's tool changed after the form was drawn: the model typed for the old tool is not saved for the new one.
        store.set_values(config, {"roles.troubleshooter.provider": "codex"})
        refused("this role's tool is now codex, and the form showed grok; nothing was saved", "fixer", "troubleshooter", tool="grok", model="grok-4.6")
        # A role that names its own model keeps it whichever tool is chosen.
        store.set_values(config, {"roles.coordinator-reviewer.model": "gpt-6.3-astra", "roles.coordinator-reviewer.provider": "codex"})
        refused("the model for codex is already set, to gpt-6.3-astra", "checker", "coordinator-reviewer", tool="codex", model="gpt-6.2-sol")

    def test_a_choice_someone_else_saved_between_the_forms_question_and_its_answer_is_kept(self):
        self.request("/api/campaign", {"name": "billing"})
        billing = store.open_campaign(self.home, "billing")
        config = self.home / "config.toml"
        config.write_text("", encoding="utf-8")
        needs = view.needs

        def needs_then_another_saves(*arguments):
            # Another terminal chooses a tool after hammer has read that none is set.
            found = needs(*arguments)
            store.set_values(config, {"defaults.provider": "codex"})
            return found

        with mock.patch.object(view, "needs", needs_then_another_saves):
            status, answer = self.add("other", "coordinator", tool="grok", model="grok-4.7")
        self.assertEqual(status, 400, answer)
        self.assertIn("defaults.provider in", answer["error"])
        self.assertIn("is now 'codex', changed since it was read here; nothing was saved", answer["error"])
        self.assertEqual(self.settings(), ("codex", {}))
        self.assertEqual([item["name"] for item in store.agents(billing)], ["lead"])

    def test_a_turn_being_started_is_running_while_an_engine_is_and_left_behind_when_none_is(self):
        self.request("/api/campaign", {"name": "billing"})
        billing = store.open_campaign(self.home, "billing")
        # What the engine has done a moment before it marks the agent running: the turn's directory is there.
        (store.turn_directory(billing, "lead", 1) / "input").mkdir(parents=True)
        with engine.Lock(billing):
            self.assertEqual(view.agent(billing, "lead")["turns"][0]["outcome"], "running")
        # With no engine, that is a turn an engine left behind, and the page must not show it as running for ever.
        turn = view.agent(billing, "lead")["turns"][0]
        self.assertEqual(turn["outcome"], "unrecorded")
        self.assertIn("The next hammer run records it as interrupted", turn["reason"])

    def test_the_state_names_the_queued_inputs_so_a_changed_inbox_of_the_same_size_is_seen(self):
        billing = store.open_campaign(self.home, "billing")
        store.queue(billing, "lead", "say: one")
        store.withdraw(billing, "lead")
        store.queue(billing, "lead", "say: two")
        lead = view.state(billing)["agents"][0]
        self.assertEqual((lead["queued"], lead["inbox"]), (1, [2]))

    def test_a_path_is_whole_by_the_same_rule_on_every_python_and_a_suggested_name_always_fits(self):
        for path in ("relative", "", None, str(self.workspace) + "\x00", str(self.workspace) + "\nx", *(("\\work", "/work", "C:work") if sys.platform == "win32" else ())):
            with self.subTest(path=path), self.assertRaisesRegex(store.StoreError, "give the whole path of a directory"):
                view.whole_path(path)
        self.assertEqual(view.whole_path(str(self.workspace)), self.workspace)
        long = "x" * 80
        taken = {long[:64], *(f"{long[:64 - len(str(count)) - 1]}-{count}" for count in range(2, 1000))}
        name = store.suggest_name(self.workspace / long, taken)
        self.assertEqual((name, len(name)), ("x" * 59 + "-1000", 64))
        store.check_name("campaign", name)


if __name__ == "__main__":
    unittest.main()
