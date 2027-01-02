import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

import stand_in
from hammer import engine, launch, mcp, providers, requests, store, view

SOURCE = str(Path(__file__).resolve().parent.parent / "src")
TOOLS = ["list_models", "show_campaign", "add_agent", "assign_task", "report_task", "ask_question", "answer_question", "add_note", "record_limit", "disclose_outside_change"]


def exchange(home, data, arguments=("demo", "writer", "--turn", "1")):
    return subprocess.run(
        [sys.executable, "-m", "hammer", "mcp", *arguments, "--home", str(home)],
        input=data,
        capture_output=True,
        env={**os.environ, "PYTHONPATH": SOURCE, "PYTHONIOENCODING": "ascii"},
        timeout=60,
    )


def speak(home, *messages, **options):
    """Give the server these messages on its standard input, then close it; return (answers by line, exit status, error output)."""
    done = exchange(home, b"".join(json.dumps(message).encode("utf-8") + b"\n" for message in messages), **options)
    return [json.loads(line) for line in done.stdout.decode("utf-8").split("\n") if line], done.returncode, done.stderr.decode("utf-8", "replace")


def initialize(number=1, version="2025-11-25"):
    return {"jsonrpc": "2.0", "id": number, "method": "initialize", "params": {"protocolVersion": version, "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}}


def call(tool, /, **arguments):
    return {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name) / "home"
        workspace = Path(folder.name) / "workspace"
        workspace.mkdir()
        self.campaign = store.create_campaign(self.home, "demo", str(workspace))

    def test_the_server_opens_a_session_and_lists_the_same_tools_for_every_agent(self):
        # Every one of these tools but Grok asks for server/discover first and goes on when it is unknown.
        answers, status, errors = speak(
            self.home,
            {"jsonrpc": "2.0", "id": "probe-1", "method": "server/discover", "params": {}},
            initialize(7),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 8, "method": "tools/list", "params": {}},
        )
        self.assertEqual((status, errors), (0, ""))
        self.assertEqual([answer["id"] for answer in answers], ["probe-1", 7, 8])
        self.assertEqual(answers[0]["error"]["code"], -32601)
        self.assertEqual(answers[1]["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual((answers[1]["result"]["serverInfo"]["name"], answers[1]["result"]["capabilities"]), ("hammer", {"tools": {}}))
        self.assertEqual([tool["name"] for tool in answers[2]["result"]["tools"]], TOOLS)
        for tool in answers[2]["result"]["tools"]:
            self.assertTrue(tool["description"])
            self.assertEqual(tool["inputSchema"]["type"], "object")
            read_only = tool["name"] in ("list_models", "show_campaign")
            self.assertEqual(tool["annotations"]["readOnlyHint"], read_only)
            self.assertFalse(tool["annotations"]["openWorldHint"])
            if not read_only:
                self.assertFalse(tool["annotations"]["destructiveHint"])

    def test_a_bad_line_does_not_break_the_next_message(self):
        done = exchange(
            self.home,
            b'{"broken"\n\xff\n' + '{"jsonrpc":"2.0","method":"ping","id":"été"}\n'.encode("utf-8"),
        )
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        self.assertNotIn(b"\r", done.stdout)
        first, second, last, end = done.stdout.decode("utf-8").split("\n")
        self.assertEqual(end, "")
        for line in first, second:
            error = json.loads(line)
            self.assertEqual((error["id"], error["error"]["code"]), (None, -32700))
        self.assertEqual(json.loads(last), {"jsonrpc": "2.0", "id": "été", "result": {}})

    def test_an_idle_agent_cannot_make_a_call_for_a_turn_that_is_not_running(self):
        (self.home / "config.toml").write_text('[defaults]\nprovider = "codex"\n[models]\ncodex = "model-a"\n', encoding="utf-8")
        store.add_agent(self.campaign, "writer", role="peer-writer")
        answers, status, errors = speak(
            self.home,
            initialize(),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            call("show_campaign"),
        )
        self.assertEqual((status, errors), (0, ""))
        result = answers[1]["result"]
        self.assertTrue(result["isError"])
        self.assertIn("not running", result["content"][0]["text"].lower())


class CallTests(unittest.TestCase):
    """Calls in a turn that is running: the engine's lock is held here and the agent is marked as the engine marks it."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name) / "home"
        workspace = Path(folder.name) / "workspace"
        workspace.mkdir()
        self.campaign = store.create_campaign(self.home, "demo", str(workspace))
        (self.home / "config.toml").write_text('[defaults]\nprovider = "codex"\n[models]\ncodex = "model-a"\n', encoding="utf-8")
        store.add_agent(self.campaign, "lead", role="coordinator")
        store.add_agent(self.campaign, "writer", role="peer-writer")
        lock = engine.Lock(self.campaign)
        lock.__enter__()
        self.addCleanup(lock.__exit__)
        for name in ("lead", "writer"):
            self.start(name, 1)
        self.lead = mcp.Server(self.home, "demo", "lead", 1)
        self.writer = mcp.Server(self.home, "demo", "writer", 1)

    def start(self, name, number):
        directory = store.turn_directory(self.campaign, name, number)
        directory.mkdir(parents=True)
        store.write_state(directory / "command.json", engine.COMMAND_FORMAT, {"agent_tools": True, "requested": {"provider": "codex", "model": "model-a"}})
        agent = store.read_agent(self.campaign, name)
        agent.update(status="running", turns=number, running={"turn": number, "started": store.now()})
        store.write_agent(self.campaign, agent)

    def call(self, agent, name, /, **arguments):
        """Return (whether it was refused, the text) of one call in the first turn of the agent."""
        answers, status, errors = speak(self.home, initialize(), call(name, **arguments), arguments=("demo", agent, "--turn", "1"))
        self.assertEqual((status, errors), (0, ""))
        result = answers[1]["result"]
        return result["isError"], result["content"][0]["text"]

    def test_show_campaign_tells_an_agent_what_it_can_name_in_a_request(self):
        refused, text = self.call("writer", "show_campaign")
        self.assertFalse(refused, text)
        # Every agent may ask another, so each is shown all names, with itself marked; hammer's own agent is not one of them.
        self.assertIn("lead: coordinator", text)
        self.assertIn("writer: peer-writer of pair set default (you)", text)
        self.assertNotIn(store.SYS, text)
        self.assertIn("Tasks you have: none", text)
        self.assertIn("Questions put to you and not answered: none", text)
        self.assertIn("Waiting for the operator: none", text)

    def test_models_use_the_campaign_choice_and_the_tools_own_words(self):
        item = providers.provider("codex")
        offer = providers.Models(item, ("model-b", "model-c"), listed=True)
        with mock.patch.object(providers, "models", return_value=offer) as ask:
            summary = self.lead.call("list_models", {})
            for known in providers.PROVIDERS:
                self.assertIn(known.key, summary)
            self.assertIn("model-a", summary)
            with self.assertRaisesRegex(store.StoreError, "codex.*copilot"):
                self.lead.call("list_models", {"tool": "other"})
            ask.assert_not_called()
            names = self.lead.call("list_models", {"tool": "codex"})
            ask.assert_called_once_with(item)
            self.assertIn("model-b, model-c", names)
            self.assertIn(offer.source, names)

    def test_slow_model_lookup_releases_the_lock_and_rechecks_the_turn(self):
        def lookup(item):
            with store.requests_lock(self.campaign):
                store.request_stop(self.campaign, "lead", 1)
            return providers.Models(item, ("late",), listed=True)

        with mock.patch.object(providers, "models", side_effect=lookup):
            with self.assertRaisesRegex(store.StoreError, "stopped"):
                self.lead.call("list_models", {"tool": "codex"})

    def finish(self, name, reply="", outcome="completed"):
        result = {"outcome": outcome, "reply": reply}
        directory = store.turn_directory(self.campaign, name, 1)
        store.write_state(directory / "result.json", engine.RESULT_FORMAT, result)
        engine.Engine(self.campaign)._settle(name, 1, result)
        requests.take(self.campaign, name, 1, result)
        return directory

    def test_shared_call_needs_no_writer_but_says_so(self):
        with mock.patch.object(store, "agents", return_value=[store.read_agent(self.campaign, "lead")]):
            answer = self.lead.call("assign_task", {"task": "x", "text": "Check.", "role": "peer-writer", "parallel": "yes"})
        self.assertIn("no peer writer", answer)

    def test_shared_call_and_block_make_one_waiting_task(self):
        answer = self.lead.call("assign_task", {"task": "first", "role": "peer-writer", "text": "Check it."})
        self.assertIn("accepted", answer)
        self.assertEqual(requests.tasks(self.campaign), [])
        self.finish("lead", "```hammer-request\nkind: assign\ntask: first\nrole: peer-writer\n\nCheck it.\n```")
        self.assertEqual(requests.numbers(self.campaign), [1])
        task, = requests.tasks(self.campaign)
        self.assertEqual((task["state"], task["with"], task["parallel"]), ("waiting", None, False))
        self.assertEqual(store.inbox(self.campaign, "writer"), [])
        self.assertEqual(requests.summary(self.campaign)["passed"], 0)

    def test_correct_and_retry_one_call_then_recover_a_completed_turn(self):
        bad = self.lead.answer(call("add_agent", name="new"))
        self.assertTrue(bad["result"]["isError"])
        self.assertIn("role", bad["result"]["content"][0]["text"])
        fields = {"name": "new", "role": "peer-writer", "model": "custom"}
        answer = self.lead.call("add_agent", fields)
        self.assertIn("operator", answer)
        self.assertEqual(self.lead.call("add_agent", fields), answer)
        self.assertIn("accepted", self.lead.call("add_note", {"text": "Keep this."}).lower())
        self.assertEqual(requests.listing(self.campaign), [])
        self.assertFalse(store.ledger(self.campaign, "lead").exists())
        reply = "```hammer-request\nkind: add-agent\nname: new\nrole: peer-writer\n\nSame agent.\n```\n```hammer-request\nkind: note\n\nAnother.\n```"
        directory = self.finish("lead", reply)
        (directory / "requests.json").unlink()
        engine.Engine(self.campaign, report=lambda line: None)._recover()
        made = requests.listing(self.campaign)
        self.assertEqual([r["state"] for r in made], ["waiting", "done", "done"])
        self.assertEqual(made[0]["fields"], fields)
        self.assertFalse(store.has_agent(self.campaign, "new"))
        self.assertEqual(store.ledger(self.campaign, "lead").read_text(encoding="utf-8").count("Keep this."), 1)
        self.assertEqual(requests.of_turn(self.campaign, "lead", 1), [1, 2, 3])
        self.assertEqual(requests.of_turn(self.campaign, "lead", 1, blocks_only=True), [1, 3])
        log = requests.calls(directory)
        self.assertEqual(len(log), 4)
        self.assertTrue(log[0]["isError"])
        self.assertEqual(log[2]["repeat"], 2)
        self.assertFalse(store.has_agent(self.campaign, store.SYS))

    def test_an_accepted_call_keeps_a_promise_and_a_refused_one_does_not(self):
        promise = "I'll add a reviewer."
        self.assertIn("accepted", self.writer.call("add_note", {"text": "Keep this."}).lower())
        self.finish("writer", promise)
        self.assertEqual(store.inbox(self.campaign, "writer"), [])
        self.assertIsNone(view.turn(self.campaign, "writer", 1)["request_status"])

        self.assertTrue(self.lead.answer(call("add_agent", name="new"))["result"]["isError"])
        self.finish("lead", promise)
        (queued,) = store.inbox(self.campaign, "lead")
        text = (store.agent_directory(self.campaign, "lead") / "inbox" / f"{store.ordinal(queued)}.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("[hammer follow-up, turn 1]"), text)
        self.assertIn(promise, text)
        self.assertIn("as this turn's guide says", text)
        self.assertNotIn("block", text)
        self.assertIn("queued a follow-up", view.turn(self.campaign, "lead", 1)["request_status"]["text"])

    def test_refusals_make_no_requests_and_failed_turns_do_nothing(self):
        for tool, args, reason in (
            ("add_agent", {"name": "other", "role": "peer-writer"}, "coordinator"),
            ("ask_question", {"kind": "note", "text": "No."}, "kind"),
            ("report_task", {"task": "../other", "outcome": "done", "text": "No."}, "task"),
            ("add_note", {"text": ["not text"]}, "text"),
            ("add_note", {"text": "ok", "allow_all_tools": "true"}, "allow_all_tools"),
            ("assign_task", {"to": "writer", "task": "x", "text": "Go."}, "coordinator"),
        ):
            with self.assertRaisesRegex(store.StoreError, reason):
                self.writer.call(tool, args)
        self.lead.call("add_note", {"text": "Dropped."})
        self.finish("lead", outcome="interrupted")
        self.finish("writer")
        self.assertEqual(requests.listing(self.campaign), [])
        self.assertFalse(store.has_agent(self.campaign, store.SYS))
        self.assertFalse(store.inbox(self.campaign, "writer"))

    def test_assign_report_ask_and_answer_share_tasks_ownership_and_the_limit(self):
        store.change_campaign(self.campaign, agent_message_limit=2)
        task = {"pair": "default", "task": "check", "text": "Review."}
        with self.assertRaisesRegex(store.StoreError, "reviewer"):
            self.lead.call("assign_task", task)
        store.add_agent(self.campaign, "reader", role="peer-reviewer")
        self.lead.call("assign_task", dict(task, text="Review this."))
        with self.assertRaisesRegex(store.StoreError, "check"):
            self.lead.call("assign_task", dict(task, text="Again."))
        self.lead.call("ask_question", {"to": "writer", "text": "Why?"})
        self.finish("lead")
        self.assertEqual(requests.tasks(self.campaign)[0]["with"], "writer")
        store.take_inbox(self.campaign, "writer", store.turn_directory(self.campaign, "writer", 1) / "input")
        self.assertIn("check", self.writer.call("show_campaign", {}))
        report = {"task": "check", "outcome": "done", "text": "Tested."}
        self.writer.call("report_task", report)
        with self.assertRaisesRegex(store.StoreError, "check"):
            self.writer.call("report_task", dict(report, outcome="failed"))
        self.writer.call("answer_question", {"question": 2, "text": "Because."})
        with self.assertRaisesRegex(store.StoreError, "2"):
            self.writer.call("answer_question", {"question": 2, "text": "Again."})
        self.finish("writer", "All done.")
        self.assertEqual(requests.tasks(self.campaign)[0]["with"], "reader")
        self.assertEqual(requests.read(self.campaign, 2)["answered"], 4)
        self.assertEqual(requests.summary(self.campaign)["held"], 2)
        self.assertEqual(requests.looked_for(self.campaign, "writer", 1), [])
        self.assertFalse(store.inbox(self.campaign, "writer"))

    def test_a_reviewer_states_open_limits_with_a_native_array(self):
        store.add_agent(self.campaign, "reader", role="peer-reviewer")
        self.lead.call("assign_task", {"pair": "default", "task": "check", "text": "Review this."})
        self.finish("lead")
        store.take_inbox(self.campaign, "writer", store.turn_directory(self.campaign, "writer", 1) / "input")
        self.writer.call("report_task", {"task": "check", "outcome": "done", "text": "Tested."})
        self.finish("writer")
        self.start("reader", 1)
        reader = mcp.Server(self.home, "demo", "reader", 1)
        store.take_inbox(self.campaign, "reader", store.turn_directory(self.campaign, "reader", 1) / "input")
        with self.subTest("a value that is no array of strings is refused"):
            with self.assertRaisesRegex(store.StoreError, "open_limits"):
                reader.call("report_task", {"task": "check", "outcome": "agree", "text": "Fine.", "open_limits": "One limit."})
        reader.call("report_task", {"task": "check", "outcome": "agree", "text": "Fine.", "open_limits": ["No test for a missing file.", "Unicode paths were not run."]})
        self.finish("reader")
        self.assertEqual(
            [(limit["number"], limit["by"], limit["task"], limit["text"]) for limit in requests.limits(self.campaign)],
            [(1, "reader", "check", "No test for a missing file."), (2, "reader", "check", "Unicode paths were not run.")],
        )

    def test_outside_changes_in_a_report_question_and_standalone_tool(self):
        self.lead.call("assign_task", {"to": "writer", "task": "check", "text": "Check the export."})
        self.finish("lead")
        store.take_inbox(self.campaign, "writer", store.turn_directory(self.campaign, "writer", 1) / "input")
        self.writer.call("report_task", {
            "task": "check", "outcome": "done", "text": "Checked.",
            "outside_changes": ["Updated a setting in the external fixture."],
        })
        self.finish("writer")

        store.add_agent(self.campaign, "helper", role="coordinator-reviewer")
        self.start("helper", 1)
        helper = mcp.Server(self.home, "demo", "helper", 1)
        helper.call("ask_question", {
            "to": "operator", "text": "May I keep it?",
            "outside_changes": ["Wrote a temporary result beside the project."],
        })
        helper.call("disclose_outside_change", {"text": "Removed an old fixture that I created earlier."})
        self.finish("helper")

        self.assertEqual(
            [(notice["number"], notice["by"], notice["changes"]) for notice in requests.outside_notices(self.campaign)],
            [(2, "writer", ["Updated a setting in the external fixture."]),
             (3, "helper", ["Wrote a temporary result beside the project."]),
             (4, "helper", ["Removed an old fixture that I created earlier."])],
        )
        self.assertEqual(requests.read(self.campaign, 3)["state"], requests.WAITING)

    def test_twenty_requests_across_both_forms_and_one_hundred_calls(self):
        for i in range(20):
            self.lead.call("add_note", {"text": str(i)})
        with self.assertRaisesRegex(store.StoreError, "20"):
            self.lead.call("add_note", {"text": "21"})
        for i in range(79):
            self.lead.call("list_models", {})
        with self.assertRaisesRegex(store.StoreError, "100"):
            self.lead.call("show_campaign", {})
        directory = self.finish("lead", "```hammer-request\nkind: note\n\n0\n```\n```hammer-request\nkind: note\n\nnew\n```")
        self.assertEqual(len(requests.calls(directory)), 100)
        self.assertEqual(len(requests.listing(self.campaign)), 21)
        self.assertEqual(requests.read(self.campaign, 21)["state"], requests.REFUSED)

    def test_an_initialized_server_is_recorded_even_when_the_client_never_lists_tools(self):
        directory = store.turn_directory(self.campaign, "writer", 1)
        answers, status, error = speak(self.home, initialize())
        self.assertEqual((status, error), (0, ""))
        self.assertIn("result", answers[0])
        self.assertTrue((directory / "mcp.started").is_file())

    def test_a_refusal_explains_how_to_correct_tool_arguments(self):
        failed, why = self.call("lead", "assign_task", task="review", to="writer")
        self.assertTrue(failed)
        self.assertIn("text", why)
        self.assertNotIn("empty line", why)
        self.assertNotIn("header", why)

    def test_tool_and_block_question_share_the_default_recipient_and_one_slot(self):
        self.writer.call("ask_question", {"text": "Need a call?\r\nWhich one?"})
        self.finish("writer", "```hammer-request\nkind: ask\n\nNeed a call?\nWhich one?\n```")
        self.assertEqual(requests.of_turn(self.campaign, "writer", 1), [1])
        self.assertEqual(store.inbox(self.campaign, "lead"), [1])

    def test_an_agent_directory_cannot_offer_a_previous_turn_plugin_after_settlement(self):
        agent = store.agent_directory(self.campaign, "writer")
        server = launch.server_command(self.campaign, "writer", 1)
        req = launch.TurnRequest("Read brief.md", str(self.home), server=server, add_directories=(str(agent),))
        command = launch.turn_command(stand_in.probe("antigravity"), req)
        self.assertTrue(command.agent_tools)
        path = agent / ".agents" / "plugins" / "hammer" / "mcp_config.json"
        self.assertTrue(path.exists())
        self.finish("writer", outcome="failed")
        self.assertFalse(path.exists())

    def test_the_operator_can_read_a_refused_call_in_the_turn_details(self):
        refusal = self.lead.answer(call("add_agent", name="second"))["result"]
        self.finish("lead")
        turn = view.turn(self.campaign, "lead", 1)
        self.assertEqual(
            [(item["tool"], item["arguments"], item["isError"], item["answer"]) for item in turn.get("calls", [])],
            [("add_agent", {"name": "second"}, True, refusal["content"][0]["text"])],
        )

    def test_the_page_can_notice_calls_before_the_agent_finishes(self):
        def stamp():
            return next(item for item in view.state(self.campaign)["agents"] if item["name"] == "lead")["calls_bytes"]

        self.assertEqual(stamp(), 0)
        self.lead.call("show_campaign", {})
        self.assertGreater(stamp(), 0)
        turn = view.agent(self.campaign, "lead")["turns"][0]
        self.assertEqual((turn["call_count"], turn["calls"]), (1, None))
        self.assertTrue("agent.calls_bytes" in view.page())

    def test_corrections_repeats_and_request_origins(self):
        self.lead.answer(call("add_agent", name="unrelated"))
        self.lead.answer(call("add_agent", name="second"))
        for _ in range(2):
            self.lead.call("add_agent", {"name": "second", "role": "peer-writer"})
        self.finish("lead", "```hammer-request\nkind: note\n\nBy block.\n```")
        turn = view.turn(self.campaign, "lead", 1)
        self.assertEqual([item["corrected_by"] for item in turn["calls"]], [None, 3, None, None])
        self.assertEqual([item["request"] for item in turn["calls"]], [None, None, 1, 1])
        self.assertEqual([card.get("tool") for card in turn["requests"]], ["add_agent", None])
        self.assertEqual(view.state(self.campaign)["requests"]["waiting"][0]["tool"], "add_agent")

    def test_a_corrected_name_counts_as_a_correction(self):
        for name in ("Helper One", "helper-one", "lead", "helper-two", "Helper Six"):
            self.lead.answer(call("add_agent", name=name, role="troubleshooter", text=f"Look at {len(name)}."))
        self.finish("lead")
        turn = view.turn(self.campaign, "lead", 1)
        # lead is taken, and helper-two has another purpose too, so it is another agent.
        self.assertEqual([item["corrected_by"] for item in turn["calls"]], [2, None, None, None, None])
        self.assertEqual([item["isError"] for item in turn["calls"]], [True, False, True, False, True])

    def test_a_busy_requests_lock_preserves_the_result_and_tells_the_caller_to_retry(self):
        self.lead.call("add_note", {"text": "Remember this."})
        said = []
        runner = engine.Engine(self.campaign, report=said.append, models=stand_in.no_models)
        with store.requests_lock(self.campaign), mock.patch.object(store, "_GUARD_SECONDS", 0):
            answer = self.lead.answer(call("show_campaign"))["result"]
            self.assertTrue(answer["isError"])
            self.assertIn("try again", answer["content"][0]["text"])
            runner._record("lead", 1, "completed", None, details={"reply": "Done."})
            store.queue(self.campaign, "lead", "More.")
            runner._offers = {}
            with mock.patch.object(runner, "_start", return_value=True) as start:
                runner._schedule()
                runner._schedule()
                start.assert_not_called()
        self.assertEqual(len([line for line in said if "gets no other turn until" in line]), 1)
        self.assertEqual(engine.read_result(self.campaign, "lead", 1)["reply"], "Done.")
        runner._recover()
        self.assertEqual(requests.of_turn(self.campaign, "lead", 1), [1])

    def test_a_call_after_the_stop_or_the_result_of_its_turn_is_refused(self):
        store.request_stop(self.campaign, "writer", 1)
        self.assertEqual(self.call("writer", "show_campaign"), (True, "The operator stopped turn 1 of writer, so hammer takes no call for it"))
        store.write_state(store.turn_directory(self.campaign, "lead", 1) / "result.json", engine.RESULT_FORMAT, {"outcome": "completed"})
        refused, text = self.call("lead", "show_campaign")
        self.assertTrue(refused)
        self.assertIn("Turn 1 of lead is not running", text)


class LaunchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "two words"
        self.agent = self.root / "writer"
        self.directory = self.agent / "turns" / "002"
        self.directory.mkdir(parents=True)
        self.argv = (sys.executable, "hammer.pyz", "mcp", "demo", "writer", "--turn", "2", "--home", str(self.root))

    def build(self, key, resume=False, without=(), full=True):
        request = launch.TurnRequest(
            "Read brief.md", str(self.root), resume=resume, session="my-session", allow_all_tools=full,
            add_directories=(str(self.agent),) if key == "antigravity" else (), server=launch.ServerCommand(self.directory, self.argv),
        )
        return launch.turn_command(stand_in.probe(key, without), request)

    def test_flags_are_probed_in_the_current_help(self):
        for key, flags in (
            ("claude", ("--mcp-config", "--allowedTools")), ("copilot", ("--additional-mcp-config", "--allow-tool")),
            ("grok", ("--agent", "--allow")), ("antigravity", ("--settings",)), ("codex", ("--config",)),
        ):
            with self.subTest(key=key), mock.patch.object(providers, "locate", return_value="provider"):
                probe = providers.probe(providers.provider(key), run=lambda argv, env: ("".join(f"  {f} ARG\n" for f in flags), None))
                self.assertTrue(launch.documented(probe, "mcp"))
                if len(flags) > 1:
                    self.assertTrue(launch.documented(probe, "mcp-allow"))
                if key == "codex":
                    self.assertTrue(launch.documented(probe, "mcp", resume=True))

    def test_codex_approves_only_hammers_tools_in_restricted_turns(self):
        for resume in False, True:
            argv = self.build("codex", resume, full=False).argv
            config = tomllib.loads(argv[argv.index("--config") + 1])
            self.assertEqual(list(config), ["mcp_servers"])
            self.assertEqual(list(config["mcp_servers"]), ["hammer"])
            self.assertEqual(config["mcp_servers"]["hammer"]["default_tools_approval_mode"], "approve")
            self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", argv)

    def test_definitions_for_new_and_resumed_turns(self):
        for resume in False, True:
            for key in ("copilot", "claude", "antigravity", "grok", "codex"):
                with self.subTest(key=key, resume=resume):
                    command = self.build(key, resume)
                    self.assertTrue(command.agent_tools, command.tools_reason)
                    argv = command.argv
                    if key == "codex":
                        self.assertEqual(argv[-1], "Read brief.md")
                        config = argv[argv.index("--config") + 1]
                        self.assertNotIn('"', config)
                        entry = tomllib.loads(config)["mcp_servers"]["hammer"]
                    elif key == "grok":
                        self.assertEqual(argv[argv.index("--allow") + 1], "MCPTool(hammer__*)")
                        definition = Path(argv[argv.index("--agent") + 1]).read_text(encoding="utf-8")
                        self.assertIn("mcpServers:\n  - hammer:", definition)
                        self.assertIn("args: " + json.dumps(list(self.argv[1:])), definition)
                        continue
                    else:
                        if key == "antigravity":
                            settings = Path(argv[argv.index("--settings") + 1])
                            self.assertEqual(json.loads(settings.read_text(encoding="utf-8"))["permissions"]["allow"], ["mcp(hammer_hammer/*)"])
                            path = self.agent / ".agents" / "plugins" / "hammer" / "mcp_config.json"
                            self.assertEqual(json.loads(path.with_name("plugin.json").read_text(encoding="utf-8"))["name"], "hammer")
                        elif key == "claude":
                            self.assertEqual(argv[argv.index("--allowedTools") + 1], "mcp__hammer")
                            path = Path(argv[argv.index("--mcp-config") + 1])
                        else:
                            self.assertIn("--allow-tool=hammer", argv)
                            value = argv[argv.index("--additional-mcp-config") + 1]
                            self.assertTrue(value.startswith("@"))
                            path = Path(value[1:])
                        entry = json.loads(path.read_text(encoding="utf-8"))["mcpServers"]["hammer"]
                        if key == "copilot":
                            self.assertTrue(entry["disableToolCache"])
                    self.assertEqual((entry["command"], *entry["args"]), self.argv)

    def test_agent_tools_do_not_give_a_restricted_grok_full_access(self):
        for resume in (False, True):
            command = self.build("grok", resume, full=False)
            self.assertTrue(command.agent_tools, command.tools_reason)
            self.assertNotIn("--always-approve", command.argv)

    def test_unavailable_tools_leave_the_underlying_turn_alone(self):
        for key, resume, missing in (("codex", True, "resume/mcp"), ("claude", False, "mcp-allow"), ("copilot", True, "mcp")):
            command = self.build(key, resume, (missing,))
            self.assertFalse(command.agent_tools)
            self.assertIn("document", command.tools_reason)
            self.assertIn("Read brief.md", command.argv)
        self.argv = (*self.argv, "can't")
        command = self.build("codex")
        self.assertFalse(command.agent_tools)
        self.assertIn("quote", command.tools_reason)

class EngineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.campaign = store.create_campaign(root / "home", "demo", str(root))
        (self.campaign.home / "config.toml").write_text('[defaults]\nprovider = "copilot"\n[models]\ncopilot = "model-a"\n', encoding="utf-8")
        store.add_agent(self.campaign, "lead", role="coordinator")
        self.runner = engine.Engine(
            self.campaign, probe=stand_in.probe, command=stand_in.command(root, mcp=True), report=lambda _: None,
            models=lambda key: providers.Models(providers.provider(key), ("fake-model",), listed=True), poll_seconds=0.01,
        )

    def run_turn(self, text):
        store.queue(self.campaign, "lead", text)
        self.assertEqual(self.runner.run(), [])
        number = store.read_agent(self.campaign, "lead")["turns"]
        directory = store.turn_directory(self.campaign, "lead", number)
        return directory, store.read_state(directory / "command.json", engine.COMMAND_FORMAT), engine.read_result(self.campaign, "lead", number)

    def test_the_tool_can_launch_the_server_in_a_new_and_resumed_turn(self):
        for resume in False, True:
            directory, command, result = self.run_turn("stand-in: use-tools")
            self.assertTrue(command.get("agent_tools"), command)
            self.assertEqual(command["requested"]["resume"], resume)
            self.assertTrue(result["mcp_started"])
            self.assertIn("fake-model", result["reply"])
            self.assertIn("role", result["reply"])
            self.assertIn("operator", result["reply"])
            self.assertEqual(len(requests.calls(directory)), 3)
        self.assertEqual([r["state"] for r in requests.listing(self.campaign)], ["waiting", "waiting"])

    def test_off_missing_option_and_server_never_started_are_distinct(self):
        lines = []
        self.runner._report = lines.append
        _, command, result = self.run_turn("say: no client")
        self.assertTrue(command.get("agent_tools"))
        self.assertFalse(result["mcp_started"])
        self.runner._probe = lambda key: stand_in.probe(key, without=("mcp",))
        self.runner._probes.clear()
        _, command, _ = self.run_turn("say: no flag")
        self.assertFalse(command["agent_tools"])
        self.assertIn("document", command["tools_reason"])
        store.change_campaign(self.campaign, agent_tools="off")
        _, command, _ = self.run_turn("say: off")
        self.assertFalse(command["agent_tools"])
        self.assertIn("off", command["tools_reason"])
        notices = [line for line in lines if "agent tools" in line.lower()]
        self.assertEqual(len(notices), 2)
        self.assertIn("never started", notices[0])
        self.assertIn("does not document", notices[1])

    def test_sent_includes_blocks_only_when_the_brief_names_them(self):
        for number, setting in enumerate(("on", "off"), 1):
            store.change_campaign(self.campaign, agent_tools=setting)
            self.run_turn("say: done")
            sent = view.turn(self.campaign, "lead", number)["sent"]
            self.assertEqual("blocks.md" in [file["name"] for file in sent["files"]], setting == "on")

    def test_every_brief_and_method_follow_the_current_turn(self):
        for step in ("on", "on", "off", "on"):
            store.change_campaign(self.campaign, agent_tools=step)
            directory, command, _ = self.run_turn("say: choose")
            brief = (directory / "brief.md").read_text(encoding="utf-8")
            agent = store.agent_directory(self.campaign, "lead")
            guide = (agent / "guide.md").read_text(encoding="utf-8")
            method = (agent / "method.md").read_text(encoding="utf-8")
            self.assertNotIn("request blocks in your final reply", method)
            self.assertIn("this turn", method)
            for text in (brief, guide):
                if step == "on":
                    self.assertIn("hammer-add_agent", text)
                    self.assertIn("hammer-list_models", text)
                    self.assertNotIn("```hammer-request", text)
                    self.assertIn("only if", text.lower())
                else:
                    self.assertIn("request block", text)
                    self.assertNotIn("hammer-add_agent", text)

    def test_each_provider_gets_its_own_tool_names(self):
        agent = store.read_agent(self.campaign, "lead")
        for key, expected in (
            ("claude", "mcp__hammer__report_task"), ("codex", "mcp__hammer__report_task"),
            ("grok", "hammer__report_task"), ("copilot", "hammer-report_task"), ("antigravity", "hammer_hammer"),
        ):
            self.assertIn(expected, requests.tool_guide(agent, key))
            self.assertIn("If several variants fit, suggest one", requests.tool_guide(agent, key))


if __name__ == "__main__":
    unittest.main()
