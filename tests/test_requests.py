import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock
import urllib.error
import urllib.request
from pathlib import Path

import stand_in

from hammer import cli, engine, providers, requests, skills, store, view

CONFIG = '[defaults]\nprovider = "copilot"\n\n[models]\ncopilot = "model-a"\ncodex = "model-c"\n'


def block(kind, text="", fence="```", **headers):
    """Return a request block as an agent would write it."""
    lines = [f"{fence}hammer-request", f"kind: {kind}", *(f"{key}: {value}" for key, value in headers.items())]
    return "\n".join([*lines, "", text, fence] if text else [*lines, fence])


def says(*parts):
    """Return input that makes the stand-in reply with these parts, word for word."""
    return "reply:\n" + "\n\n".join(parts)


class ReadingTests(unittest.TestCase):
    def test_only_a_clear_promise_of_a_request_gets_a_follow_up(self):
        agents = {"impl-a", "checker"}
        promises = (
            "I will add another pair.",
            "I'm going to start a writer.",
            "Let me add a reviewer.",
            "I’ll assign the task to the pair.",
            "I will assign this to another pair.",
            "I'll ask the operator.",
            "I will ask impl-a to check the totals.",
            "The totals are off, so I'll add the pair.",
            "**I'll add the pair** now.",
            "I'll give `impl-a` the task.",
            "I'll set up a writer/reviewer pair for this fix.",
        )
        for sentence in promises:
            with self.subTest(sentence=sentence):
                self.assertEqual(requests.promise(f"The plan is ready. {sentence} That is next.", agents), sentence)

        ordinary = (
            "I'll add tests.",
            "I added the pair of brackets.",
            "I'll add a pair of brackets.",
            "I'll add a reviewer field.",
            "I will assign this to the reviewer field.",
            "I will assign the task to checker-2.",
            "I will ask the operator for approval, provided you agree.",
            "I'll pass the value to the writer.",
            "I'll add the pair\nif you like.",
            "I'll add the pair. Does that suit you?",
            'You wrote: "Fine. I\'ll add the pair."',
            "I can add the pair.",
            "I'll add the pair if you like.",
            "Once you approve, I'll add the pair.",
            "I'll add the pair?",
            "I won't add the pair.",
            "I will not start a writer.",
            "I'll ask a friend.",
            "I'll ask unknown.",
            "The example says “I'll add the pair.”",
            "> I'll add the pair.",
            "`I'll add the pair.`",
            "```text\nI'll add the pair.\n```",
            "~~~~\n~~~\nI'll add the pair.\n~~~~",
        )
        for reply in ordinary:
            with self.subTest(reply=reply):
                self.assertIsNone(requests.promise(reply, agents))

    def test_a_block_is_headers_an_empty_line_and_text(self):
        reply = "I will use a pair.\n\n" + block("add-agent", "Writes the fixes.\n\nIn two steps.", name="impl-a", role="peer-writer") + "\n\nThat is all."
        (found,) = requests.blocks(reply)
        self.assertEqual(found["headers"], {"kind": "add-agent", "name": "impl-a", "role": "peer-writer"})
        self.assertEqual((found["text"], found["problem"]), ("Writes the fixes.\n\nIn two steps.", None))
        self.assertEqual((found["first"], found["last"]), (2, 10))
        self.assertEqual(requests.shown(reply, [7]), "I will use a pair.\n\n[Request 7: add an agent]\n\nThat is all.")

    def test_several_blocks_other_fences_and_longer_fences_are_told_apart(self):
        inner = block("report", "Done, and checked with the suite.", task="fix-a", outcome="done")
        reply = "\n".join(
            (
                "Here is an example, which is not a request:",
                "````markdown",
                block("note", "An example only."),
                "````",
                "```python",
                "print('kind: note')",
                "```",
                block("assign", f"Fix it.\n\nreply:\n{inner}", fence="````", task="fix-a", to="impl-a"),
                "~~~hammer-request",
                "kind: note",
                "",
                "Rounding happens once.",
                "~~~",
            )
        )
        first, second = requests.blocks(reply)
        self.assertEqual(first["headers"], {"kind": "assign", "task": "fix-a", "to": "impl-a"})
        self.assertEqual(first["text"], f"Fix it.\n\nreply:\n{inner}")
        self.assertEqual((second["headers"], second["text"]), ({"kind": "note"}, "Rounding happens once."))
        self.assertEqual(requests.blocks("No request here.\n```\nkind: note\n```"), [])
        self.assertEqual(requests.blocks(None), [])
        # A reply whose blocks are not the ones on record is shown as it is.
        self.assertEqual(requests.shown(reply, [1]), reply)

    def test_a_line_that_begins_with_inline_code_opens_no_fence(self):
        # After a fence of backticks no backtick follows, so this line is prose and the block after it is a request.
        reply = "```totals.py``` was changed.\n\n" + block("note", "Rounding happens once.") + "\n\n```` four ```` too."
        (found,) = requests.blocks(reply)
        self.assertEqual((found["headers"], found["text"], found["problem"]), ({"kind": "note"}, "Rounding happens once.", None))
        # A fence of tildes may be followed by anything, as before.
        self.assertEqual(len(requests.blocks("~~~hammer-request\nkind: note\n\nA `word`.\n~~~")), 1)

    def test_a_block_that_cannot_be_read_says_what_is_wrong_with_it(self):
        unclosed = requests.blocks("```hammer-request\nkind: note\n\ntext")[0]
        self.assertIn("the block is never closed", unclosed["problem"])
        no_gap = requests.blocks("```hammer-request\nkind: note\nRounding happens once.\n```")[0]
        self.assertIn("is not a header of the form key: value; put an empty line between the headers and the text", no_gap["problem"])
        twice = requests.blocks("```hammer-request\nkind: note\nkind: ask\n\ntext\n```")[0]
        self.assertEqual(twice["problem"], "the header kind is given twice")


class RequestCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.home, self.state, self.workspace = root / "home", root / "state", root / "workspace"
        for directory in (self.home, self.state, self.workspace):
            directory.mkdir()
        (self.home / "config.toml").write_text(CONFIG, encoding="utf-8")
        self.campaign = self.make()

    def make(self, **settings):
        # These tests are of what hammer does by its rules alone; SysQTests turns its own agent on.
        settings.setdefault("decisions", "off")
        campaign = store.create_campaign(self.home, settings.pop("name", "work"), self.workspace, **settings)
        store.add_agent(campaign, "lead", role="coordinator")
        return campaign

    def worker(self, name="impl-a", role="coordinator-reviewer", set_name=None, campaign=None):
        return store.add_agent(campaign or self.campaign, name, role=role, set_name=set_name)

    def run_engine(self, campaign=None):
        self.said = []
        return stand_in.make_engine(campaign or self.campaign, self.state, self.said.append).run()

    def send(self, text, name="lead", campaign=None):
        store.queue(campaign or self.campaign, name, text)
        return self.run_engine(campaign)

    def script(self, name, *replies):
        """Lay down what an agent replies in its first turns, whatever it is given."""
        (self.state / f"script-{name}.json").write_text(json.dumps({str(turn): reply for turn, reply in enumerate(replies, 1)}), encoding="utf-8")

    def inputs(self, name, campaign=None):
        """Return every input an agent was given or has waiting, oldest first."""
        campaign = campaign or self.campaign
        paths = [path for number in store.turn_numbers(campaign, name) for path in store.turn_inputs(campaign, name, number)]
        paths += [store.agent_directory(campaign, name) / "inbox" / f"{store.ordinal(number)}.md" for number in store.inbox(campaign, name)]
        return [path.read_text(encoding="utf-8") for path in paths]

    def request(self, number, campaign=None):
        return requests.read(campaign or self.campaign, number)

    def task(self, name, campaign=None):
        return {task["name"]: task for task in requests.tasks(campaign or self.campaign)}[name]


class AddingAgentTests(RequestCase):
    def test_an_agent_cannot_change_access_even_in_a_full_access_campaign(self):
        for allowed in (True, False):
            with self.subTest(allowed=allowed):
                self.assertIs(store.open_campaign(self.home, "work").allow_all_tools, allowed)
                self.send(says(block("allow-tools", "off" if allowed else "on")))
                self.assertEqual(requests.listing(self.campaign)[-1]["state"], "refused")
                self.assertIs(store.open_campaign(self.home, "work").allow_all_tools, allowed)
                store.change_campaign(self.campaign, allow_all_tools=False)

    def test_a_coordinator_asks_for_an_agent_and_nothing_is_added_until_the_operator_approves(self):
        self.send(says("I will use a writer.", block("add-agent", "Writes the fixes.", name="impl-a", role="peer-writer", tool="codex", model="model-x")))

        request = self.request(1)
        self.assertEqual((request["from"], request["turn"], request["kind"], request["state"]), ("lead", 1, "add-agent", "waiting"))
        self.assertEqual(request["fields"], {"name": "impl-a", "role": "peer-writer", "tool": "codex", "model": "model-x"})
        self.assertEqual([agent["name"] for agent in store.agents(self.campaign)], ["lead"])
        self.assertEqual(self.inputs("lead"), [says("I will use a writer.", block("add-agent", "Writes the fixes.", name="impl-a", role="peer-writer", tool="codex", model="model-x")) + "\n"])
        self.assertIn("lead: request 1, add an agent: waits for you", self.said)
        self.assertIn("lead waits for you: hammer request list work", self.said)
        self.assertEqual(requests.of_turn(self.campaign, "lead", 1), [1])
        waiting = requests.summary(self.campaign)["waiting"]
        self.assertEqual([(item["number"], item["title"], item["would_use"]) for item in waiting], [(1, "add an agent", {"tool": "codex", "model": "model-x"})])

        said = requests.approve(self.campaign, 1)

        self.assertEqual(said, "Approved request 1: impl-a was added as peer-writer of pair set default, on codex with model model-x. lead is told in its next turn.")
        added = store.read_agent(self.campaign, "impl-a")
        self.assertEqual((added["role"], added["set"]), ("peer-writer", "default"))
        profile = store.assignment(self.campaign, added)
        self.assertEqual((profile.provider, profile.model), ("codex", "model-x"))
        # The choice is the campaign's own: the configuration every campaign shares is as it was.
        self.assertEqual((self.home / "config.toml").read_text(encoding="utf-8"), CONFIG)
        self.assertEqual(self.request(1)["state"], "done")
        told = self.inputs("lead")[-1]
        self.assertTrue(told.startswith("[hammer reply to your turn 1] hammer's answers to the requests in your turn 1:\n\n- Request 1, add an agent: done. impl-a was added as peer-writer of pair set default, on codex with model model-x. You can give it work now."), told)
        # An approval is the operator's doing and does not count against what agents may start.
        self.assertEqual(requests.summary(self.campaign)["passed"], 0)
        with self.assertRaisesRegex(store.StoreError, "request 1 does not wait for you: it is done"):
            requests.approve(self.campaign, 1)

    def test_the_operator_chooses_the_tool_and_model_and_a_role_in_use_is_not_changed_under_another_agent(self):
        self.send(says(block("add-agent", name="impl-a", role="peer-writer"), block("add-agent", name="impl-b", role="peer-writer", model="model-y"), block("add-agent", name="check", role="peer-reviewer", set="second")))
        self.assertEqual(requests.card(self.campaign, self.request(1))["would_use"], {"tool": "copilot", "model": "model-a"})
        with self.assertRaisesRegex(store.StoreError, r"the tool 'gemini' is not one hammer knows"):
            requests.approve(self.campaign, 1, tool="gemini")
        self.assertEqual(self.request(1)["state"], "waiting")

        requests.approve(self.campaign, 1, tool="codex", model="model-z")

        profile = store.assignment(self.campaign, store.read_agent(self.campaign, "impl-a"))
        self.assertEqual((profile.provider, profile.model), ("codex", "model-z"))
        # impl-a now uses the writer of the default pair set: another writer of that set shares its tool and model.
        with self.assertRaisesRegex(store.StoreError, "peer-writer of pair set default already runs on codex with model model-z, and impl-a uses it"):
            requests.approve(self.campaign, 2)
        requests.approve(self.campaign, 2, model="model-z")
        # Two of the three are decided, and lead is told once all of them are.
        self.assertEqual(len(self.inputs("lead")), 1)
        requests.approve(self.campaign, 3)
        check = store.read_agent(self.campaign, "check")
        self.assertEqual((check["set"], store.assignment(self.campaign, check).provider), ("second", "copilot"))
        told = self.inputs("lead")[-1]
        self.assertEqual(told.count("- Request "), 3)
        self.assertEqual(len(self.inputs("lead")), 2)

    def test_a_declined_request_tells_the_agent_why(self):
        self.send(says(block("add-agent", name="impl-a", role="peer-writer")))
        self.assertEqual(requests.decline(self.campaign, 1, "One agent is enough for this."), "Declined request 1. lead is told in its next turn, with your reason.")
        self.assertEqual(self.request(1)["state"], "declined")
        self.assertIn("- Request 1, add an agent: the operator declined it, and says: One agent is enough for this.", self.inputs("lead")[-1])
        self.assertFalse(store.agent_directory(self.campaign, "impl-a").exists())

    def test_a_request_hammer_cannot_grant_is_refused_and_the_agent_is_told_at_once(self):
        self.worker()
        self.send(
            says(
                block("add-agent", name="Not A Name", role="peer-writer"),
                block("add-agent", name="lead", role="coordinator"),
                block("add-agent", name="impl-b", role="tester"),
                block("add-agent", name="impl-b", role="peer-writer", colour="red"),
                block("add-agent", role="peer-writer"),
                block("conquer", "everything"),
                "```hammer-request\nname: impl-b\n```",
                block("note"),
            )
        )
        states = [(request["number"], request["state"]) for request in requests.listing(self.campaign)]
        self.assertEqual(states, [(number, "refused") for number in range(1, 9)])
        reasons = [request["reason"] for request in requests.listing(self.campaign)]
        for number, wanted in enumerate(
            (
                "lower-case words",
                "an agent named lead already exists in this campaign",
                "unknown role 'tester'",
                "a request of kind add-agent has no header colour; its headers are: kind, name, role, set, tool, model. Put everything else in the text, after an empty line",
                "a request of kind add-agent needs the header name",
                "the header kind is 'conquer'; it must be one of: add-agent, assign, report, ask, answer, note",
                "the block has no header kind",
                "a request of kind note needs text under its headers, after an empty line",
            )
        ):
            self.assertIn(wanted, reasons[number])
        # lead was given a second turn with all eight refusals in one input.
        told = self.inputs("lead")[1]
        self.assertTrue(told.startswith("[hammer reply to your turn 1] hammer's answers to the requests in your turn 1:"))
        self.assertEqual(told.count(": refused. "), 8)
        self.assertEqual(store.read_agent(self.campaign, "lead")["turns"], 2)
        self.assertEqual(requests.summary(self.campaign)["passed"], 1)

    def test_only_a_coordinator_may_add_agents_or_give_work(self):
        self.worker()
        self.send(says(block("add-agent", name="impl-b", role="peer-writer"), block("assign", "Do it.", task="fix-a", to="lead")), name="impl-a")
        self.assertEqual([request["state"] for request in requests.listing(self.campaign)], ["refused", "refused"])
        self.assertIn("only a coordinator may make a request of kind add-agent; you may use: report, ask, answer, note", self.request(1)["reason"])

    def test_a_reply_may_hold_a_limited_number_of_requests(self):
        self.send(says(*(block("note", f"Note {number}.") for number in range(requests.REQUESTS_PER_REPLY + 1))))
        found = requests.listing(self.campaign)
        self.assertEqual([request["state"] for request in found], ["done"] * requests.REQUESTS_PER_REPLY + ["refused"])
        self.assertIn("a reply may hold 20 requests, and this is one more", found[-1]["reason"])


class ChosenToolTests(RequestCase):
    def test_a_model_the_request_suggests_is_not_carried_to_another_tool_the_operator_chooses(self):
        self.send(says(block("add-agent", name="impl-a", role="peer-writer", tool="codex", model="model-x"), block("add-agent", name="impl-b", role="peer-reviewer", model="model-y")))

        # model-x was suggested for codex, and grok has no model set: hammer asks instead of sending grok a codex model.
        with self.assertRaisesRegex(store.StoreError, "choose the model to ask grok for"):
            requests.approve(self.campaign, 1, tool="grok")
        self.assertEqual(self.request(1)["state"], "waiting")
        self.assertEqual([agent["name"] for agent in store.agents(self.campaign)], ["lead"])
        # A tool that has a model set uses it; model-y was suggested for the role's own tool, copilot.
        self.assertIn("on codex with model model-c", requests.approve(self.campaign, 2, tool="codex"))
        # The request's own tool keeps the request's model.
        self.assertIn("on codex with model model-x", requests.approve(self.campaign, 1, tool="codex"))


def shared(task, text="Check it.", **fields):
    return block("assign", text, role="peer-writer", task=task, **fields)


class SharedTests(RequestCase):
    def test_queue_without_a_writer_and_refuse_ambiguous_or_invented_assignments(self):
        store.change_campaign(self.campaign, decisions="apply")
        self.worker("helper", "troubleshooter")
        self.script("sys-q", decision(8, kind="assign", task="eight", role="peer-writer", parallel="yes", text="Check it."))
        self.send(says(
            shared("one", parallel="yes"),
            block("assign", "Check it.", task="one", to="helper"),
            shared("two", parallel="maybe"),
            shared("three", to="helper"),
            block("assign", "Check it.", task="four", role="troubleshooter"),
            block("assign", "Check it.", task="five", to="helper", parallel="yes"),
            shared("Bad Name"),
            block("assign", "Check it.", task="eight", to="unknown"),
        ))
        self.assertEqual([item["state"] for item in requests.listing(self.campaign)[:8]], ["done"] + ["refused"] * 7)
        self.assertEqual([task["name"] for task in requests.tasks(self.campaign)], ["one"])
        self.assertTrue(self.task("one")["parallel"])
        self.assertIn("peer-writer", self.request(5)["reason"])
        self.assertIn("no peer writer", self.request(1)["result"])
        self.assertIn("shared", requests.line(self.request(1)))


    def test_full_engine_fills_slots_in_order_and_unmarked_tasks_run_alone(self):
        self.worker("b", "peer-writer")
        self.worker("a", "peer-writer")
        marked = [shared(name, parallel="yes") for name in ("first", "second")]
        store.queue(self.campaign, "lead", says(*marked, shared("third"), shared("fourth", parallel="yes")))
        stand_in.make_engine(self.campaign, self.state, only=["lead", "a"]).run()
        self.assertEqual([t["state"] for t in requests.tasks(self.campaign)], ["waiting"] * 4)
        self.script("a", *(block("report", "Checked.", task=t, outcome="done") for t in ("first", "third", "fourth")))
        self.script("b", block("report", "Checked.", task="second", outcome="done"))
        self.run_engine()
        self.assertEqual([t["state"] for t in requests.tasks(self.campaign)], ["done"] * 4)
        self.assertEqual([t["agent"] for t in requests.tasks(self.campaign)], ["a", "b", "a", "a"])
        events = [line.split(" on ")[0] for line in self.said if line.startswith(("a: turn ", "b: turn "))]
        self.assertEqual(events[:2], ["a: turn 1 started", "b: turn 1 started"])
        self.assertEqual(events[-4:], ["a: turn 2 started", "a: turn 2 completed", "a: turn 3 started", "a: turn 3 completed"])
        self.assertEqual(requests.summary(self.campaign)["passed"], 8)

    def test_an_engine_waits_out_a_busy_lock_and_keeps_its_running_turns(self):
        """Another hammer process may hold the campaign's requests for longer than the engine waits."""
        held, real = [3, 3], store.requests_lock

        @contextlib.contextmanager
        def busy(campaign):
            caller = sys._getframe(2).f_code.co_name
            at = {"turn_lock": 0, "dispatch": 1}.get(caller)
            if at is not None and held[at]:
                held[at] -= 1
                raise store.Busy("the requests are being changed by another hammer process; nothing was changed, try again")
            with real(campaign):
                yield

        self.worker("a", "peer-writer")
        self.script("a", block("report", "Checked.", task="first", outcome="done"))
        with mock.patch.object(store, "requests_lock", busy):
            self.send(says(shared("first")))
        self.assertEqual(held, [0, 0])
        self.assertEqual(self.task("first")["state"], "done")
        self.assertEqual(store.turn_numbers(self.campaign, "a"), [1])
        self.assertEqual(sum("waits for another hammer process" in line for line in self.said), 2, self.said)

    def test_waits_for_a_writer_and_for_the_limit_without_holding_an_input(self):
        self.send(says(shared("first")))
        self.assertTrue(any("1 shared task" in line and "no peer writer" in line for line in self.said), self.said)
        self.worker("a", "peer-writer")
        store.change_campaign(self.campaign, agent_message_limit=0)
        self.run_engine()
        self.assertTrue(any("message limit" in line for line in self.said))
        self.assertEqual((self.inputs("a"), requests.summary(self.campaign)["held"]), ([], 0))
        store.change_campaign(self.campaign, agent_message_limit=1)
        self.script("a", block("report", "Finished.", task="first", outcome="done"))
        self.run_engine()
        self.assertEqual((self.task("first")["state"], requests.summary(self.campaign)["held"]), ("done", 1))

    def test_shared_input_gets_its_own_turn_before_later_input(self):
        self.worker("a", "peer-writer")
        self.script("a", block("report", "Finished.", task="first", outcome="done"))
        start = engine.Engine._start

        def race(runner, name):
            if name == "a" and not store.turn_numbers(self.campaign, name):
                store.queue(self.campaign, name, "Later")
            return start(runner, name)

        with mock.patch.object(engine.Engine, "_start", race):
            self.send(says(shared("first")))
        self.assertEqual([len(store.turn_inputs(self.campaign, "a", n)) for n in (1, 2)], [1, 1])
        self.assertEqual(self.inputs("a")[1], "Later\n")


    def test_stop_either_side_of_publication_recovers_same_writer_and_one_charge(self):
        for published in (False, True):
            with self.subTest(published=published):
                campaign = self.make(name="after" if published else "before")
                self.worker("b", "peer-writer", campaign=campaign)
                store.queue(campaign, "lead", says(shared("first")))
                publish = store._publish

                def stop(path, data):
                    if path.parent.name == "inbox" and path.parent.parent.name == "b":
                        if published:
                            publish(path, data)
                        raise InterruptedError()
                    publish(path, data)

                with mock.patch.object(store, "_publish", stop), self.assertRaises(InterruptedError):
                    self.run_engine(campaign)
                self.worker("a", "peer-writer", campaign=campaign)
                store.queue(campaign, "b", "Later")
                self.script("b", block("report", "Finished.", task="first", outcome="done"))
                self.run_engine(campaign)
                self.assertEqual(self.inputs("a", campaign), [])
                self.assertEqual(len(self.inputs("b", campaign)), 2)
                self.assertEqual(requests.summary(campaign)["passed"], 2)

    def test_unanswered_questions_in_either_direction_keep_writers_busy(self):
        self.worker("a", "peer-writer", "default")
        self.worker("b", "peer-writer", "default")
        self.worker("c", "peer-writer")
        self.send(says(block("ask", "Which?", to="operator")), "a")
        self.send(says(block("ask", "Where?", to="b")))
        self.script("c", block("report", "Checked.", task="first", outcome="done"))
        self.send(says(shared("first")))
        self.assertEqual(self.task("first")["agent"], "c")


    def test_silence_holds_the_list_until_withdrawal_and_late_reports_are_refused(self):
        self.worker("a", "peer-writer")
        self.worker("b", "peer-writer")
        self.send(says(shared("first"), shared("next", parallel="yes")))
        self.assertEqual([t["state"] for t in requests.tasks(self.campaign)], ["silent", "waiting"])
        self.assertIn("holds the shared list", self.inputs("lead")[-1])
        self.assertIn("withdraw", self.inputs("lead")[-1])
        self.assertIn("silent", requests.summary(self.campaign)["tasks"][1]["reason"])
        self.assertIn("withdrawn", view.decide(self.campaign, "withdraw-task", 1))
        self.assertEqual(self.task("first")["state"], "withdrawn")
        self.assertEqual(requests.summary(self.campaign)["passed"], 3)
        self.assertIn("withdrawn", self.inputs("lead")[-1])
        with self.assertRaises(store.StoreError):
            view.decide(self.campaign, "withdraw-task", 1)
        with self.assertRaisesRegex(store.StoreError, "not yours"):
            requests.stage(self.campaign, store.read_agent(self.campaign, "a"),
                           requests.blocks(block("report", "Late.", task="first", outcome="done"))[0], [])

    def test_retry_holds_the_same_task_and_withdrawing_its_input_ends_it(self):
        self.worker("a", "peer-writer")
        self.send(says(shared("first", "stand-in: fail"), shared("next")))
        self.assertEqual(self.task("next")["state"], "waiting")
        self.assertIn("holds the shared list", self.inputs("lead")[-1])
        view.act(self.campaign, "retry", "a", turn=1)
        store.queue(self.campaign, "a", "Later")
        self.assertEqual(store.inbox(self.campaign, "a"), [1, 2])
        self.assertEqual(self.task("first")["with"], "a")
        view.withdraw(self.campaign, "a", 2)
        self.assertEqual(self.task("first")["state"], "open")
        view.withdraw(self.campaign, "a", 1)
        self.assertEqual(self.task("first")["state"], "withdrawn")
        self.assertIn("withdrawn", self.inputs("lead")[-1])
        self.assertEqual(requests.summary(self.campaign)["passed"], 2)

    def test_release_after_a_later_failure_ends_the_task_and_notifies_at_the_limit(self):
        self.worker("a", "peer-writer")
        store.change_campaign(self.campaign, agent_message_limit=2)
        self.script("a", block("ask", "Which file?", to="operator"))
        self.send(says(shared("first")))
        self.send("stand-in: fail", "a")
        view.act(self.campaign, "release", "a", turn=2)
        self.assertEqual(self.task("first")["state"], "released")
        self.assertIn("released", self.inputs("lead")[-1])
        self.assertEqual(requests.summary(self.campaign)["passed"], 2)


    def test_list_and_withdraw_by_request_on_the_page_and_by_command(self):
        self.send(says(shared("one"), shared("two", parallel="yes")))
        rows = view.state(self.campaign)["requests"]["tasks"]
        self.assertIn("no peer writer", rows[0]["reason"])
        self.assertIn("behind one", rows[1]["reason"])
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"HAMMER_HOME": str(self.home)}), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["task", "list", "work"]), 0)
            self.assertIn("no peer writer", out.getvalue())
            self.assertIn("parallel", out.getvalue())
            self.assertEqual(cli.main(["task", "withdraw", "work", "1"]), 0)
        self.assertEqual(self.task("one")["state"], "withdrawn")
        self.assertIn("withdraw-task", view.page())
        self.assertIn("withdraw-task", view.REQUEST_ACTIONS)
        view.decide(self.campaign, "withdraw-task", 2)
        self.assertEqual(self.task("two")["state"], "withdrawn")
        self.assertEqual(requests.summary(self.campaign)["passed"], 0)

    def test_coordinator_and_writer_are_told_what_shared_work_means(self):
        lead = store.read_agent(self.campaign, "lead")
        for guide in (requests.guide(self.campaign, lead), requests.tool_guide(lead, "copilot"), skills.text("hammer-coordinator")):
            self.assertIn("peer-writer", guide)
            self.assertIn("parallel", guide)
        self.assertIn("shared task", skills.text("hammer-pair"))
        self.send(says(shared("one", parallel="yes")))
        self.assertIn("shared, parallel", requests.standing(self.campaign, lead, lookup=True))


    def test_restricted_engine_reports_what_remains_when_its_input_finishes(self):
        store.queue(self.campaign, "lead", says(shared("first")))
        lines = []
        runner = stand_in.make_engine(self.campaign, self.state, lines.append, only=["lead"])
        runner.run(until=lambda: bool(requests.tasks(self.campaign)))
        self.assertEqual(sum("1 shared task waits" in line and "selected agents" in line for line in lines), 1)
        lines.clear()
        scans = iter((False, False, False, True))
        stand_in.make_engine(self.campaign, self.state, lines.append).run(watch=True, until=lambda: next(scans))
        self.assertEqual(sum("1 shared task waits" in line for line in lines), 1)

    def test_zero_limit_names_the_command_that_can_allow_progress(self):
        self.worker("a", "peer-writer")
        store.change_campaign(self.campaign, agent_message_limit=0)
        self.send(says(shared("first")))
        self.assertIn("campaign limit work", requests.summary(self.campaign)["tasks"][0]["reason"])

    def test_pending_release_after_a_stop_can_be_finished_only_once(self):
        self.worker("a", "peer-writer")
        self.send(says(shared("first", "stand-in: fail")))
        with mock.patch.object(store, "write_agent", side_effect=InterruptedError), self.assertRaises(InterruptedError):
            view.act(self.campaign, "release", "a", turn=1)
        self.run_engine()
        self.run_engine()
        self.assertEqual(self.task("first")["state"], "released")
        self.assertEqual(sum("was released" in text for text in self.inputs("lead")), 1)

    def test_shared_input_respects_earlier_named_input_and_active_pair_review(self):
        self.worker("a", "peer-writer")
        self.worker("review", "peer-reviewer")
        self.script("a", block("report", "Finished.", task="pair", outcome="done"))
        self.script("review", block("ask", "What version?", to="operator"))
        self.send(says(block("assign", "Check it.", task="pair", pair="default")))
        self.assertEqual(self.task("pair")["with"], "review")
        self.worker("b", "peer-writer")
        store.queue(self.campaign, "b", "Earlier")
        self.script("b", "Read.", block("report", "Checked.", task="next", outcome="done"))
        self.send(says(shared("next")))
        self.assertEqual(self.task("next")["agent"], "b")
        self.assertEqual(store.turn_numbers(self.campaign, "b"), [1, 2])


    def test_sysq_cannot_turn_a_misspelled_shared_assignment_into_named_work(self):
        store.change_campaign(self.campaign, decisions="apply")
        self.worker("a", "peer-writer")
        self.script("sys-q", decision(1, kind="assign", task="one", to="a", text="Check a file."))
        self.send(says(block("asign", "Check a file.", task="one", role="peer-writer")))
        self.assertEqual(self.request(1)["state"], "refused")
        self.assertEqual(requests.tasks(self.campaign), [])

    def test_a_failed_writer_holds_unmarked_work_until_operator_releases_it(self):
        self.worker("a", "peer-writer")
        self.worker("b", "peer-writer")
        self.send(says(shared("first", "stand-in: fail"), shared("second", parallel="yes")))
        self.assertEqual(self.task("second")["state"], "waiting")
        self.assertIn("blocked", requests.summary(self.campaign)["tasks"][1]["reason"])
        self.script("a", "", block("report", "Checked.", task="second", outcome="done"))
        view.act(self.campaign, "release", "a", turn=1)
        self.run_engine()
        self.assertEqual([t["state"] for t in requests.tasks(self.campaign)], ["released", "done"])


    def test_open_task_can_be_withdrawn_after_a_question_or_a_taken_back_answer(self):
        self.worker("writer", "peer-writer")
        self.script("writer", block("ask", "Which file?", to="operator"))
        self.send(says(shared("one"), shared("two")))
        self.assertEqual(self.task("one")["state"], "open")
        requests.answer(self.campaign, 3, "Input.")
        with self.assertRaisesRegex(store.StoreError, "hammer agent withdraw work writer --input 2"):
            requests.withdraw_task(self.campaign, 1)
        view.withdraw(self.campaign, "writer", 2)
        self.assertIn("withdrawn", view.decide(self.campaign, "withdraw-task", 1))
        self.assertEqual(self.task("one")["state"], "withdrawn")
        self.script("writer", "", block("report", "Done.", task="two", outcome="done"))
        self.run_engine()
        self.assertEqual(self.task("two")["state"], "done")

    def test_withdrawal_requires_a_finished_read_turn_and_an_empty_inbox(self):
        self.worker("writer", "peer-writer")
        self.script("writer", block("ask", "Which file?", to="lead"))
        self.send(says(shared("one")))
        writer = store.read_agent(self.campaign, "writer")
        for status, fields, command in (
            ("running", {"running": {"turn": 2}}, "hammer agent stop work writer --turn 2"),
            ("blocked", {"blocked": {"turn": 1}}, "hammer agent release work writer --turn 1"),
            ("idle", {"turns": 2}, "hammer run work"),
        ):
            with self.subTest(status=status):
                store.write_agent(self.campaign, dict(writer, status=status, **fields))
                with self.assertRaisesRegex(store.StoreError, command):
                    requests.withdraw_task(self.campaign, 1)
                self.assertEqual(self.task("one")["state"], "open")
        store.write_agent(self.campaign, writer)
        with mock.patch.dict(os.environ, {"HAMMER_HOME": str(self.home)}), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["task", "withdraw", "work", "1"]), 0)
        self.assertEqual(self.task("one")["state"], "withdrawn")
        self.assertEqual(requests.summary(self.campaign)["questions"], [2])

    def test_withdrawal_cancels_a_held_reminder_but_keeps_unrelated_work(self):
        self.worker("writer", "peer-writer")
        store.change_campaign(self.campaign, agent_message_limit=1)
        self.send(says(shared("one")))
        self.send(says(block("assign", "Separate.", task="named", to="writer")))
        self.assertEqual(requests.summary(self.campaign)["held"], 2)
        requests.withdraw_task(self.campaign, 1)
        self.assertEqual(requests.summary(self.campaign)["holding"], [{"to": "writer", "request": 2}])
        requests.carry_on(self.campaign)
        self.assertIn("task named", self.inputs("writer")[-1])
        self.assertEqual(requests.summary(self.campaign)["held"], 0)

    def test_held_answer_for_shared_work_is_not_sent_after_withdrawal(self):
        self.worker("writer", "peer-writer")
        store.change_campaign(self.campaign, agent_message_limit=2)
        self.script("writer", block("ask", "Which file?", to="lead"))
        self.script("lead", shared("one"), block("answer", "Input.", question=2))
        self.send("Start.")
        self.assertEqual(requests.summary(self.campaign)["held"], 1)
        requests.withdraw_task(self.campaign, 1)
        requests.carry_on(self.campaign)
        self.assertEqual(store.inbox(self.campaign, "writer"), [])
        self.assertEqual(requests.summary(self.campaign)["passed"], 0)

    def test_old_questions_are_explained_to_the_operator_and_coordinator(self):
        self.worker("writer", "peer-writer")
        self.script("writer", block("ask", "Which file?", to="lead"), block("report", "Done.", task="one", outcome="done"))
        self.send(says(shared("one"), shared("two")))
        self.send("Report now.", "writer")
        self.assertEqual(self.task("one")["state"], "done")
        self.worker("other", "peer-writer")
        self.send(says(block("ask", "Which?", to="operator")), "other")
        reason = requests.summary(self.campaign)["tasks"][1]["reason"]
        self.assertIn("writer", reason)
        self.assertIn("lead owes the answer to question 3", reason)
        self.assertIn("other", reason)
        self.assertIn("hammer request answer work 5", reason)
        for lookup in (False, True):
            text = requests.standing(self.campaign, store.read_agent(self.campaign, "lead"), lookup=lookup)
            self.assertIn(reason, next(line for line in text.splitlines() if line.startswith("- two:")))
        self.assertTrue(any(reason in line for line in self.said))
        self.assertEqual(self.task("two")["state"], "waiting")


    def test_report_cancels_only_the_shared_part_of_a_combined_held_reminder(self):
        self.worker("writer", "peer-writer")
        self.script("writer", block("ask", "Which file?", to="operator"), "Still reading.",
                    block("report", "Done.", task="one", outcome="done"))
        self.send(says(shared("one")))
        store.change_campaign(self.campaign, agent_message_limit=2)
        self.send(says(block("assign", "Separate.", task="named", to="writer")))
        self.assertEqual(requests.summary(self.campaign)["held"], 1)
        self.send("Report now.", "writer")
        requests.carry_on(self.campaign)
        reminder = self.inputs("writer")[-1]
        self.assertIn("task named", reminder)
        self.assertNotIn("one (from lead)", reminder)


    def test_barrier_and_each_busy_writer_are_explained_beside_waiting_work(self):
        self.worker("a", "peer-writer")
        self.script("a", block("ask", "Which?", to="lead"))
        self.send(says(shared("one"), shared("two"), shared("three")))
        self.worker("b", "peer-writer")
        store.queue(self.campaign, "b", "Next.")
        rows = requests.summary(self.campaign)["tasks"]
        self.assertIn("lead owes the answer to question 4", rows[1]["reason"])
        self.assertIn("b has queued input", rows[1]["reason"])
        self.assertIn("behind two", rows[2]["reason"])
        self.assertIn("question 4", rows[2]["reason"])
        self.assertIn(rows[2]["reason"], requests.standing(self.campaign, store.read_agent(self.campaign, "lead")))


class TaskTests(RequestCase):
    def test_work_given_to_an_agent_is_a_task_and_its_report_goes_back(self):
        self.worker()
        report = block("report", "Rounded once, after summing. The suite passes.", task="fix-rounding", outcome="done")
        self.send(says("impl-a takes the rounding.", block("assign", f"Round once, after summing.\n\nreply:\nI did it.\n\n{report}", fence="````", task="fix-rounding", to="impl-a")))

        work = self.inputs("impl-a")[0]
        self.assertTrue(work.startswith("[hammer request 1] lead gives you the task fix-rounding.\n\nThis task owes a report."), work)
        self.assertIn("```hammer-request\nkind: report\ntask: fix-rounding\noutcome: done\n\nWhat you did and how you checked it.\n```", work)
        self.assertIn("The task:\n\nRound once, after summing.", work)
        task = self.task("fix-rounding")
        self.assertEqual((task["by"], task["agent"], task["state"], task["with"], task["reports"]), ("lead", "impl-a", "done", None, [2]))
        self.assertEqual((self.request(1)["result"], self.request(2)["result"]), ("given to impl-a as task fix-rounding", "task fix-rounding is done, and lead was told"))
        back = self.inputs("lead")[-1]
        self.assertEqual(back, "[hammer request 2] impl-a reports the task fix-rounding as done.\n\nRounded once, after summing. The suite passes.\n")
        # lead took a turn for the report, and nothing is left waiting or owed.
        self.assertEqual((store.read_agent(self.campaign, "lead")["turns"], store.read_agent(self.campaign, "impl-a")["turns"]), (2, 1))
        self.assertEqual(requests.summary(self.campaign)["passed"], 2)
        self.assertEqual(requests.shown(engine.read_result(self.campaign, "impl-a", 1)["reply"], [2]), "I did it.\n\n[Request 2: a report on a task]")
        # A task that has ended may be given again, and a report on one that is not open is refused.
        self.send(says(block("report", "Again.", task="fix-rounding", outcome="done")), name="impl-a")
        self.assertIn("task fix-rounding is not yours to report on now: it is done", self.request(3)["reason"])

    def test_a_task_needs_a_name_one_agent_or_pair_and_is_not_given_twice_while_open(self):
        self.worker()
        self.send(
            says(
                block("assign", "Wait for more.\nsay: waiting", task="fix-a", to="impl-a"),
                block("assign", "Again.", task="fix-a", to="impl-a"),
                block("assign", "Do it.", task="Fix B", to="impl-a"),
                block("assign", "Do it.", task="fix-c", to="nobody"),
                block("assign", "Do it.", task="fix-d", to="lead"),
                block("assign", "Do it.", task="fix-e"),
                block("assign", "Do it.", task="fix-f", to="impl-a", pair="default"),
                block("assign", "Do it.", task="fix-g", pair="default"),
            )
        )
        reasons = [request["reason"] or "" for request in requests.listing(self.campaign)][:8]
        self.assertEqual(self.request(1)["state"], "done")
        for number, wanted in enumerate(
            (
                "",
                "task fix-a is open and impl-a has it; wait for its report, or give this work another task name",
                "lower-case words",
                "no agent is named 'nobody'; the agents of this campaign are: impl-a, lead",
                "work cannot be addressed to yourself",
                "exactly one of to (agent name), pair (pair set) or role (peer-writer)",
                "exactly one of to (agent name), pair (pair set) or role (peer-writer)",
                "pair set default has no writer; a pair needs exactly one writer and one reviewer",
            )
        ):
            self.assertIn(wanted, reasons[number])

    def test_a_turn_that_ends_without_a_report_is_reminded_once_and_then_the_task_is_silent(self):
        self.worker()
        self.send(says(block("assign", "Look at the totals.\nsay: looking", task="look", to="impl-a")))

        task = self.task("look")
        self.assertEqual((task["state"], task["with"], task["reminded"], task["silent_turn"]), ("silent", "impl-a", 1, 2))
        reminder = self.inputs("impl-a")[1]
        self.assertTrue(reminder.startswith("[hammer reminder, turn 1] Your turn 1 ended without a report on the task look, which lead gave you. A task owes a report."), reminder)
        notice = self.inputs("lead")[-1]
        self.assertTrue(notice.startswith("[hammer notice, impl-a turn 2] impl-a ended turn 2 without a report on the task look, after one reminder. Its last reply began:\n\nturn 2:"), notice)
        self.assertIn("impl-a: turn 1 ended without a report on the task look; it was reminded", self.said)
        self.assertIn("impl-a: silent on the task look after a reminder; lead was told", self.said)
        self.assertEqual(requests.summary(self.campaign)["tasks"][0]["state"], "silent")
        # A silent agent may still report, which ends the task.
        self.send(says(block("report", "It took a while.", task="look", outcome="done")), name="impl-a")
        self.assertEqual(self.task("look")["state"], "done")

    def test_an_agent_that_asks_is_not_silent_and_its_question_is_answered_by_the_one_asked(self):
        self.worker()
        self.script("impl-a", block("ask", "Keep the old rounding, or change the reports?"))
        self.script("lead", block("assign", "Fix the rounding.", task="fix-rounding", to="impl-a"), block("answer", "Keep it behind a setting.", question="2"))
        self.send("Have the rounding fixed.")

        question = self.request(2)
        self.assertEqual((question["kind"], question["fields"]["to"], question["state"], question["answered"]), ("ask", "lead", "done", 3))
        asked = self.inputs("lead")[1]
        self.assertTrue(asked.startswith("[hammer request 2] impl-a asks you a question and waits for the answer:\n\nKeep the old rounding, or change the reports?"), asked)
        self.assertIn("```hammer-request\nkind: answer\nquestion: 2\n\nYour answer.\n```", asked)
        self.assertEqual(self.inputs("impl-a")[1], "[hammer request 3] lead answers your question, request 2:\n\nKeep it behind a setting.\n")
        # The turn that asked was not reminded; the turn after the answer said nothing of the task, and was.
        task = self.task("fix-rounding")
        self.assertEqual((task["state"], task["reminded"]), ("silent", 2))
        self.send(says(block("answer", "Twice.", question="2")))
        self.assertIn("question 2 was already answered, by request 3", requests.listing(self.campaign)[-1]["reason"])

    def test_an_agent_with_two_tasks_is_reminded_of_both_at_once_and_both_are_told_when_it_stays_silent(self):
        self.worker()
        self.script("lead", block("assign", "Look at the totals.", task="look", to="impl-a") + "\n\n" + block("assign", "Look at the rounding.", task="round", to="impl-a"), "Noted.", "Noted.")
        self.script("impl-a", "Still looking.", "Still looking.")

        self.send("Have the totals and the rounding looked at.")

        look, rounding = self.task("look"), self.task("round")
        self.assertEqual([(task["state"], task["reminded"], task["silent_turn"]) for task in (look, rounding)], [("silent", 1, 2)] * 2)
        reminders = [text for text in self.inputs("impl-a") if text.startswith("[hammer reminder")]
        self.assertEqual(len(reminders), 1)
        self.assertTrue(reminders[0].startswith("[hammer reminder, turn 1] Your turn 1 ended without a report on these tasks: look (from lead) and round (from lead). A task owes a report."), reminders[0])
        notices = [text for text in self.inputs("lead") if text.startswith("[hammer notice")]
        self.assertEqual(len(notices), 1)
        self.assertTrue(notices[0].startswith("[hammer notice, impl-a turn 2] impl-a ended turn 2 without a report on the tasks look and round, after one reminder."), notices[0])
        self.assertIn("The tasks are marked silent. impl-a may still report on them.", notices[0])

    def test_a_turn_that_fails_with_a_task_is_told_to_whoever_gave_it(self):
        self.worker()
        self.send(says(block("assign", "Try it.\nstand-in: fail", task="try-it", to="impl-a")))
        self.assertEqual(store.read_agent(self.campaign, "impl-a")["status"], "blocked")
        notice = self.inputs("lead")[-1]
        self.assertTrue(notice.startswith("[hammer notice, impl-a turn 1] Turn 1 of impl-a ended as failed while it had the task try-it: the tool exited with status 1"), notice)
        self.assertIn("impl-a is blocked until the operator retries or releases it.", notice)
        self.assertEqual(self.task("try-it")["state"], "open")
        self.assertIn("impl-a: its turn did not complete while it had the task try-it; lead was told", self.said)

    def test_a_question_for_the_operator_waits_and_the_answer_is_given_to_the_asker(self):
        self.send(says(block("ask", "May I add a reviewer later?"), block("note", "Round once, after summing.")))
        question = self.request(1)
        self.assertEqual((question["fields"], question["state"]), ({"to": "operator"}, "waiting"))
        self.assertEqual(self.request(2)["result"], "added to the ledger of lead")
        ledger = store.ledger(self.campaign, "lead").read_text(encoding="utf-8")
        self.assertIn("Round once, after summing.\n\n(request 2, noted by lead itself in turn 1)", ledger)
        with self.assertRaisesRegex(store.StoreError, "request 1 is a question, which is not something to approve; answer it: hammer request answer work 1"):
            requests.approve(self.campaign, 1)
        with self.assertRaisesRegex(store.StoreError, "the answer is empty"):
            requests.answer(self.campaign, 1, "  ")

        self.assertEqual(requests.answer(self.campaign, 1, "Yes, once the fixes are in."), "Answered request 1. lead is given your answer in its next turn.")

        self.assertEqual(self.inputs("lead")[-1], "[hammer reply to your turn 1] hammer's answers to the requests in your turn 1:\n\n- Request 1, a question: the operator answers:\n\nYes, once the fixes are in.\n")
        self.assertEqual(requests.summary(self.campaign)["waiting"], [])


class PairTests(RequestCase):
    def setUp(self):
        super().setUp()
        self.worker("write", "peer-writer")
        self.worker("check", "peer-reviewer")

    def pair_task(self, *replies):
        """Give the pair a task, with what each of the two replies in its turns laid down beforehand."""
        for name in ("write", "check"):
            self.script(name, *(block("report", words, task="fix-a", outcome=outcome) for who, _turn, outcome, words in replies if who == name))
        return self.send(says(block("assign", "Fix the rounding.", task="fix-a", pair="default")))

    def test_the_writers_report_goes_to_the_reviewer_whose_agreement_ends_the_task(self):
        self.pair_task(("write", 1, "done", "Rounded once."), ("check", 1, "agree", "Read the diff; the suite passes."))

        task = self.task("fix-a")
        self.assertEqual((task["pair"], task["agent"], task["state"], task["rounds"], task["with"]), ({"set": "default", "writer": "write", "reviewer": "check"}, "write", "done", 1, None))
        self.assertTrue(self.inputs("write")[0].startswith("[hammer request 1] lead gives the pair default the task fix-a. You write; check reviews what you report."))
        review = self.inputs("check")[0]
        self.assertTrue(review.startswith("[hammer request 2] Review the task fix-a, round 1 of 3. lead gave it to write, who reports it done."), review)
        self.assertIn("kind: report\ntask: fix-a\noutcome: agree\n\nWhat you found and how you checked it.", review)
        self.assertIn("Use outcome changes, with what must change, to send it back to the writer", review)
        self.assertIn("write reports:\n\nRounded once.", review)
        self.assertEqual(self.inputs("lead")[-1], "[hammer request 3] The pair default finished the task fix-a: write wrote and check agrees.\n\ncheck says:\n\nRead the diff; the suite passes.\n\nwrite last said:\n\nRounded once.\n")
        self.assertEqual(self.request(2)["result"], "sent to check for review, round 1 of 3")

    def test_changes_go_back_to_the_writer_and_three_rounds_without_agreement_go_to_the_coordinator(self):
        self.pair_task(
            ("write", 1, "done", "First try."), ("check", 1, "changes", "The tax is rounded twice."),
            ("write", 2, "done", "Second try."), ("check", 2, "changes", "Still twice."),
            ("write", 3, "done", "Third try."), ("check", 3, "changes", "No."),
        )
        task = self.task("fix-a")
        self.assertEqual((task["state"], task["rounds"], task["with"]), ("disagreed", 3, None))
        back = self.inputs("write")[1]
        self.assertTrue(back.startswith("[hammer request 3] check reviewed the task fix-a and asks for changes, in round 1 of 3."), back)
        self.assertIn("check says:\n\nThe tax is rounded twice.", back)
        told = self.inputs("lead")[-1]
        self.assertTrue(told.startswith("[hammer request 7] The pair default did not agree on the task fix-a in 3 rounds. Decide between them, or ask the operator.\n\ncheck says:\n\nNo.\n\nwrite last said:\n\nThird try."), told)

    def test_each_of_a_pair_reports_only_in_its_turn_and_with_its_own_outcomes(self):
        self.pair_task(("write", 1, "agree", "I agree with myself."))
        self.assertIn("the outcome is 'agree'; for this task yours must be one of: done, failed, blocked", self.request(2)["reason"])
        self.send(says(block("report", "Not mine yet.", task="fix-a", outcome="agree")), name="check")
        self.assertIn("task fix-a is not yours to report on now: it is silent and write has it", requests.listing(self.campaign)[-1]["reason"])

    def test_a_reviewer_is_told_to_question_the_task_and_a_flaw_goes_to_its_giver_and_not_the_writer(self):
        self.worker("lead-two", "coordinator")
        self.script("write", block("report", "The callback is wired up.", task="fix-a", outcome="done"))
        self.script(
            "check",
            block("ask", "The callback can throw, and then the lock is never released. Should the task allow a change to the caller?", to="lead"),
            block("report", "The task cannot be made safe without the change to the caller.", task="fix-a", outcome="blocked"),
        )
        self.script(
            "lead",
            block("assign", "Wire up the callback.", task="fix-a", pair="default"),
            block("answer", "No change to the caller is allowed.", question=3),
        )
        self.send("Begin.")

        with self.subTest("the reviewer is told to question the task itself"):
            for number in (1, 2):
                brief_path = store.turn_directory(self.campaign, "check", number) / "brief.md"
                guidance = brief_path.read_text(encoding="utf-8").lower().split("## what to do in this turn", 1)[0]
                for duty in (
                    "question the task", "safe", "complete", "callback", "dependency", "cleanup", "untrusted", "missing test", "ask",
                ):
                    self.assertIn(duty, guidance)
        with self.subTest("the question goes to the named giver and the answer comes back"):
            self.assertEqual((self.request(3)["kind"], self.request(3)["fields"]["to"]), ("ask", "lead"))
            self.assertEqual(self.request(4)["kind"], "answer")
            self.assertEqual(self.inputs("lead-two"), [])
        with self.subTest("blocked reaches the giver in round one and the writer is sent no changes"):
            task = self.task("fix-a")
            self.assertEqual((task["state"], task["rounds"]), ("blocked", 1))
            self.assertIn("check reports the task fix-a as blocked", self.inputs("lead")[-1])
            self.assertFalse([item for item in requests.listing(self.campaign) if item["fields"].get("outcome") == "changes"])
            self.assertEqual(len(self.inputs("write")), 1)

    def test_a_pair_set_needs_one_writer_and_one_reviewer(self):
        self.worker("write-two", "peer-writer")
        self.send(says(block("assign", "Do it.", task="fix-a", pair="default"), block("assign", "Do it.", task="fix-b", pair="second")))
        self.assertIn("pair set default has 2 writers: write, write-two; a pair needs exactly one writer and one reviewer", self.request(1)["reason"])
        self.assertIn("pair set second has no writer", self.request(2)["reason"])


class OpenLimitTests(RequestCase):
    def test_a_writers_open_limits_reach_the_coordinator_after_agreement(self):
        self.worker("write", "peer-writer")
        self.worker("check", "peer-reviewer")
        self.script(
            "write",
            block(
                "report", "The label display is fixed.", task="fix-labels", outcome="done",
                **{"open-limits": json.dumps(["Check non-ASCII labels.", "No large-file test."])},
            ),
        )
        self.script("check", block("report", "The display matches the brief.", task="fix-labels", outcome="agree"))
        self.send(says(block("assign", "Fix the label display.", task="fix-labels", pair="default")))

        with self.subTest("report routes to the reviewer and agreement completes the task"):
            self.assertEqual(self.task("fix-labels")["state"], "done")
        with self.subTest("first open limit persists into the coordinator's next turn"):
            brief = store.turn_directory(self.campaign, "lead", 2) / "brief.md"
            self.assertTrue(brief.is_file(), "The coordinator did not get a turn after the task")
            self.assertRegex(brief.read_text(encoding="utf-8"), r"(?m)^- (?:Limit )?#?1\b(?=[^\n]*fix-labels)[^\n]*Check non-ASCII labels\.")
        with self.subTest("the report's second limit has a separate number"):
            brief = store.turn_directory(self.campaign, "lead", 2) / "brief.md"
            self.assertTrue(brief.is_file(), "The coordinator did not get a turn after the task")
            self.assertRegex(brief.read_text(encoding="utf-8"), r"(?m)^- (?:Limit )?#?2\b(?=[^\n]*fix-labels)[^\n]*No large-file test\.")

    def test_a_coordinator_can_record_campaign_limits_without_a_task_report(self):
        self.worker()
        self.send(says(block("limit", "The export format is deferred.")))
        self.send(says(block("limit", "This agent does not have a task.")), name="impl-a")

        with self.subTest("only the coordinator's standalone limit was recorded"):
            self.assertEqual(
                [(item["number"], item["by"], item["task"], item["text"]) for item in requests.limits(self.campaign)],
                [(1, "lead", None, "The export format is deferred.")],
            )
        with self.subTest("attempts by another agent are refused on authority"):
            self.assertEqual(self.request(2)["state"], requests.REFUSED)
            self.assertIn("only a coordinator", self.request(2)["reason"])

    def test_a_later_pairs_agreement_closes_a_limit_and_keeps_its_origin(self):
        self.worker("write", "peer-writer")
        self.worker("check", "peer-reviewer")
        self.script(
            "write",
            block("report", "Small files pass.", task="small-files", outcome="done",
                  **{"open-limits": '["Large files were not checked.", "Empty files were not checked."]'}),
            block("report", "Large files now pass.", task="large-files", outcome="done"),
        )
        self.script(
            "check",
            block("report", "Verified the small-file cases.", task="small-files", outcome="agree"),
            "\n\n".join([
                block("report", "Verified large files.", task="large-files", outcome="agree",
                      **{"closed-limits": "[1, 99]"}),
                block("ask", "Is there another large-file case to check?", to="lead"),
            ]),
        )
        self.send(says(block("assign", "Check small files.", task="small-files", pair="default")))
        self.send(says(block("assign", "Check large files.", task="large-files", pair="default")))
        self.assertEqual([item["state"] for item in requests.limits(self.campaign)], ["open", "open"])
        self.assertEqual(self.task("large-files")["with"], "check")

        self.send(says(
            block("report", "Verified large files.", task="large-files", outcome="agree", **{"closed-limits": "[1]"})
        ), name="check")
        self.assertEqual(self.task("large-files")["state"], "done")
        first, second = requests.limits(self.campaign)
        self.assertEqual((first["state"], second["state"]), ("closed", "open"))
        self.assertEqual((first["task"], first["by"], first["assignment"]), ("small-files", "write", 1))
        closing = first["closed"]
        self.assertEqual((closing["task"], closing["by"]), ("large-files", "check"))
        self.assertEqual(self.request(closing["request"])["text"], "Verified large files.")

    def test_the_page_shows_every_limit_with_its_history_and_lets_the_operator_accept_one(self):
        self.worker("write", "peer-writer")
        self.worker("check", "peer-reviewer")
        self.script(
            "write",
            block("report", "Small files pass.", task="small-files", outcome="done",
                  **{"open-limits": '["Large files were not checked.", "Empty files were not checked."]'}),
        )
        self.script("check", block("report", "Verified.", task="small-files", outcome="agree"))
        self.send(says(block("assign", "Check small files.", task="small-files", pair="default")))
        self.assertEqual(self.task("small-files")["state"], "done")

        shown = view.state(self.campaign)["task_limits"]
        self.assertEqual([(item["number"], item["state"], item["task"], item["text"]) for item in shown], [
            (1, "open", "small-files", "Large files were not checked."),
            (2, "open", "small-files", "Empty files were not checked."),
        ])
        self.assertIn("accept-limit", view.page())
        self.assertIn("accept-limit", view.REQUEST_ACTIONS)

        self.assertEqual(view.decide(self.campaign, "accept-limit", 2), "Accepted limit 2.")
        shown = view.state(self.campaign)["task_limits"]
        self.assertEqual([(item["number"], item["state"]) for item in shown], [(1, "open"), (2, "accepted")])
        self.assertEqual(shown[1]["accepted"]["by"], "operator")
        with self.assertRaises(store.StoreError):
            view.decide(self.campaign, "accept-limit", 2)
        with self.assertRaises(store.StoreError):
            view.decide(self.campaign, "accept-limit")

    def test_an_unreadable_open_limits_header_refuses_the_report_and_changes_nothing(self):
        self.worker()
        self.send(says(block("assign", "Fix it.\nsay: working", task="fix-a", to="impl-a")))
        bad = {
            "blank": "",
            "deeply nested": "[" * 100000 + "]" * 100000,
            "escaped lone surrogate": '["Case \\ud800 is unchecked."]',
        }
        for label, value in bad.items():
            with self.subTest(label):
                before = len(requests.listing(self.campaign))
                self.send(says(block("report", "Fixed.", task="fix-a", outcome="done", **{"open-limits": value})), name="impl-a")
                (request,) = requests.listing(self.campaign)[before:]
                self.assertEqual(request["state"], requests.REFUSED)
                self.assertIn("open-limits", request["reason"])
                self.assertEqual(self.task("fix-a")["with"], "impl-a")
                self.assertEqual(requests.limits(self.campaign), [])

        self.send(says(block("report", "Fixed.", task="fix-a", outcome="done", **{"open-limits": '["Case 1 is unchecked."]'})), name="impl-a")
        self.assertEqual(self.task("fix-a")["state"], "done")
        self.assertEqual([item["text"] for item in requests.limits(self.campaign)], ["Case 1 is unchecked."])

    def test_an_interrupted_closure_leaves_no_partial_changes_before_operator_action(self):
        self.worker()
        self.send(says(
            block("limit", "Large files are unchecked."),
            block("limit", "Empty files are unchecked."),
            block("assign", "Check both sizes.", task="check-sizes", to="impl-a"),
        ))
        number = max(store.turn_numbers(self.campaign, "impl-a")) + 1
        store.turn_directory(self.campaign, "impl-a", number).mkdir()
        result = {"outcome": "completed", "reply": block(
            "report", "Checked both sizes.", task="check-sizes", outcome="done", **{"closed-limits": "[1, 2]"}
        )}
        write = store.write_state

        def interrupt(path, kind, data):
            if path == self.campaign.directory / "limits.json" or (
                path.parent == self.campaign.directory / "limits" and data.get("number") == 2
            ):
                raise RuntimeError("engine stopped before publication")
            write(path, kind, data)

        with mock.patch.object(store, "write_state", side_effect=interrupt):
            with self.assertRaisesRegex(RuntimeError, "engine stopped before publication"):
                requests.take(self.campaign, "impl-a", number, result, decide=False)

        with self.subTest("both limits are still open when the operator acts"):
            self.assertEqual([item["state"] for item in requests.limits(self.campaign)], ["open", "open"])
        requests.accept_limit(self.campaign, 2)
        requests.take(self.campaign, "impl-a", number, result, decide=False)
        with self.subTest("the replay refuses the now-invalid report without partial closure"):
            self.assertEqual(requests.listing(self.campaign)[-1]["state"], requests.REFUSED)
            self.assertEqual([item["state"] for item in requests.limits(self.campaign)], ["open", "accepted"])

    def test_a_fresh_coordinator_brief_links_the_complete_list_when_the_excerpt_is_full(self):
        campaign = self.make(name="renewing", renew_after_turns=1)
        self.send(says(*(block("limit", f"Unchecked case {number:02}.") for number in range(1, 12))), campaign=campaign)
        self.send("say: Checking the list.", campaign=campaign)

        directory = store.turn_directory(campaign, "lead", 2)
        brief = (directory / "brief.md").read_text(encoding="utf-8")
        standing = brief.split("## What to do in this turn", 1)[0].split("Open limits, reported by agents and still open:", 1)[-1]
        self.assertIn("Unchecked case 01.", standing)
        self.assertNotIn("Unchecked case 11.", standing)
        complete = store.agent_directory(campaign, "lead") / "open-limits.md"
        self.assertIn(str(complete), standing)
        self.assertIn("Unchecked case 11.", complete.read_text(encoding="utf-8"))
        self.assertIn("Unchecked case 11.", requests.standing(campaign, store.read_agent(campaign, "lead"), lookup=True))

        requests.accept_limit(campaign, 1)
        requests.standing(campaign, store.read_agent(campaign, "lead"))
        self.assertNotIn("Unchecked case 01.", complete.read_text(encoding="utf-8"))


class OutsideChangeTests(RequestCase):
    def test_outside_changes_on_a_report_a_question_and_alone_are_shown_to_the_operator(self):
        self.worker("write", "peer-writer")
        self.worker("other", "coordinator-reviewer")
        self.worker("impl-a", "peer-writer")
        self.send(says(block("assign", "Fix the export.", task="export", to="write")))
        self.send(
            says(block("report", "Fixed.", task="export", outcome="done", **{"outside-changes": '["Edited ~/.gitconfig to set autocrlf."]'})),
            name="write",
        )
        self.send(says(block("ask", "May I keep it?", to="operator", **{"outside-changes": '["Installed a global tool."]'})), name="other")
        self.send(says(block("outside-change", "Wrote a cache file under the user profile.")), name="impl-a")

        notices = requests.outside_notices(self.campaign)
        with self.subTest("each request yields a notice numbered like the request"):
            self.assertEqual(
                [(item["number"], item["by"], item["changes"], item["seen"]) for item in notices],
                [
                    (2, "write", ["Edited ~/.gitconfig to set autocrlf."], False),
                    (3, "other", ["Installed a global tool."], False),
                    (4, "impl-a", ["Wrote a cache file under the user profile."], False),
                ],
            )
        with self.subTest("a notice names its turn and time"):
            self.assertTrue(all(item["turn"] and item["time"] for item in notices))
        with self.subTest("the question is still waiting while its notice is shown"):
            self.assertEqual(self.request(3)["state"], requests.WAITING)

    def test_the_page_lists_unread_notices_and_marks_one_seen_apart_from_answering(self):
        self.worker("other", "coordinator-reviewer")
        self.worker("impl-a", "peer-writer")
        self.send(says(block("ask", "May I keep it?", to="operator", **{"outside-changes": '["Installed a global tool."]'})), name="other")
        self.send(says(block("outside-change", "Wrote a cache file under the user profile.")), name="impl-a")
        self.assertIn("notice-seen", view.page())
        self.assertIn("notice-seen", view.REQUEST_ACTIONS)
        self.assertEqual([item["number"] for item in view.state(self.campaign)["outside_notices"]], [1, 2])

        with self.subTest("answering the question leaves its notice unread"):
            view.decide(self.campaign, "answer", 1, text="Yes.")
            self.assertEqual(self.request(1)["state"], requests.DONE)
            self.assertEqual([item["number"] for item in view.state(self.campaign)["outside_notices"]], [1, 2])
        with self.subTest("marking a notice seen removes it from the page and keeps its record"):
            self.assertEqual(view.decide(self.campaign, "notice-seen", 2), "Marked notice 2 seen.")
            self.assertEqual([item["number"] for item in view.state(self.campaign)["outside_notices"]], [1])
            self.assertEqual([(item["number"], bool(item["seen"])) for item in requests.outside_notices(self.campaign)], [(1, False), (2, True)])
        with self.subTest("a notice that does not exist or is already seen is refused"):
            for number in (2, 9):
                with self.assertRaises(store.StoreError):
                    view.decide(self.campaign, "notice-seen", number)


class LimitTests(RequestCase):
    def test_at_the_limit_messages_between_agents_wait_until_the_operator_lets_them_carry_on(self):
        campaign = self.make(name="tight", agent_message_limit=1)
        self.worker(campaign=campaign)
        report = block("report", "Done.", task="fix-a", outcome="done")
        self.send(says(block("assign", f"Fix it.\n\nreply:\n{report}", fence="````", task="fix-a", to="impl-a")), campaign=campaign)

        # The work was passed on, which reached the limit; the report back waits.
        summary = requests.summary(campaign)
        self.assertEqual((summary["passed"], summary["held"], summary["limit"]), (1, 1, 1))
        self.assertEqual(self.request(2, campaign)["result"], "task fix-a is done, and lead was told; its message waits at the limit")
        self.assertEqual(len(self.inputs("lead", campaign)), 1)

        said = requests.carry_on(campaign)

        self.assertEqual(said, "The agents carry on: 1 message that waited was delivered, and the count starts again at 1 of 1.")
        self.assertEqual(self.inputs("lead", campaign)[-1], "[hammer request 2] impl-a reports the task fix-a as done.\n\nDone.\n")
        summary = requests.summary(campaign)
        self.assertEqual((summary["passed"], summary["held"]), (1, 0))

    def test_a_limit_of_nothing_holds_every_message_and_the_limit_can_be_changed(self):
        campaign = self.make(name="step", agent_message_limit=0)
        self.worker(campaign=campaign)
        self.send(says(block("assign", "Fix it.\nsay: working", task="fix-a", to="impl-a")), campaign=campaign)
        self.assertEqual((requests.summary(campaign)["held"], self.inputs("impl-a", campaign)), (1, []))
        self.assertIn("its message waits, because the limit on messages between agents is reached", self.request(1, campaign)["result"])
        self.assertEqual(requests.carry_on(campaign), "The agents carry on: 0 messages that waited were delivered, and the count starts again at 0 of 0. 1 still waits, because the limit is reached again.")

        changed = store.change_campaign(campaign, agent_message_limit=5)

        self.assertEqual((changed.agent_message_limit, store.open_campaign(self.home, "step").agent_message_limit), (5, 5))
        requests.carry_on(campaign)
        self.assertEqual(len(self.inputs("impl-a", campaign)), 1)
        with self.assertRaisesRegex(store.StoreError, "agent_message_limit cannot be set to -1"):
            store.change_campaign(campaign, agent_message_limit=-1)
        with self.assertRaisesRegex(store.StoreError, "concurrency cannot be set"):
            store.change_campaign(campaign, concurrency=9)


class RepeatTests(RequestCase):
    def test_reading_a_turn_again_makes_no_second_request_and_no_second_message(self):
        self.worker()
        report = block("report", "Done.", task="fix-a", outcome="done")
        self.send(says(block("assign", f"Fix it.\n\nreply:\n{report}", fence="````", task="fix-a", to="impl-a"), block("add-agent", name="impl-b", role="peer-writer"), block("note", "Chose A.")))
        before = (requests.listing(self.campaign), self.inputs("lead"), self.inputs("impl-a"), requests.summary(self.campaign), store.ledger(self.campaign, "lead").read_text(encoding="utf-8"))

        for name, turn in (("lead", 1), ("impl-a", 1), ("lead", 2)):
            result = engine.read_result(self.campaign, name, turn)
            self.assertEqual(requests.take(self.campaign, name, turn, result), [])
            # As after an engine that stopped before it had noted that the turn was read.
            (store.turn_directory(self.campaign, name, turn) / "requests.json").unlink()
            requests.take(self.campaign, name, turn, result)

        after = (requests.listing(self.campaign), self.inputs("lead"), self.inputs("impl-a"), requests.summary(self.campaign), store.ledger(self.campaign, "lead").read_text(encoding="utf-8"))
        self.assertEqual(after, before)

    def test_an_engine_that_starts_again_reads_the_requests_of_a_turn_it_had_only_recorded(self):
        self.send(says(block("note", "Chose A.")))
        (store.turn_directory(self.campaign, "lead", 1) / "requests.json").unlink()
        for path in (self.campaign.directory / "requests").iterdir():
            path.unlink()
        self.run_engine()
        self.assertEqual([(request["kind"], request["state"]) for request in requests.listing(self.campaign)], [("note", "done")])
        self.assertEqual(requests.of_turn(self.campaign, "lead", 1), [1])

    def test_a_writers_report_carried_out_twice_opens_one_round(self):
        self.worker("write", "peer-writer")
        self.worker("check", "peer-reviewer")
        self.script("write", block("report", "Rounded once.", task="fix-a", outcome="done"))
        store.queue(self.campaign, "lead", says(block("assign", "Fix the rounding.", task="fix-a", pair="default")))
        stand_in.make_engine(self.campaign, self.state, only=("lead", "write")).run()
        self.assertEqual((self.task("fix-a")["rounds"], self.task("fix-a")["with"], len(self.inputs("check"))), (1, "check", 1))

        # As after an engine that stopped when the task was saved and the request not yet marked done.
        report = self.request(2)
        report.update(state="accepted", result=None, decided=None)
        requests._write(self.campaign, report)
        (store.turn_directory(self.campaign, "write", 1) / "requests.json").unlink()
        requests.take(self.campaign, "write", 1, engine.read_result(self.campaign, "write", 1))

        task = self.task("fix-a")
        self.assertEqual((task["rounds"], task["with"], task["reports"], len(self.inputs("check"))), (1, "check", [2], 1))
        self.assertEqual((self.request(2)["state"], self.request(2)["result"]), ("done", "sent to check for review, round 1 of 3"))

    def test_carrying_on_that_is_stopped_partway_loses_no_message_and_delivers_none_twice(self):
        campaign = self.make(name="tight", agent_message_limit=1)
        self.worker(campaign=campaign)
        self.worker("impl-b", "troubleshooter", campaign=campaign)
        self.script("impl-a", block("report", "Fixed.", task="fix-a", outcome="done"))
        self.send(says(block("assign", "Fix it.", task="fix-a", to="impl-a"), block("assign", "Check it.", task="check-a", to="impl-b")), campaign=campaign)
        self.assertEqual([(item["to"], item["request"]) for item in requests.summary(campaign)["holding"]], [("impl-b", 2), ("lead", 3)])
        store.change_campaign(campaign, agent_message_limit=5)

        # Stopped after the first message was queued and before that was written down.
        write, calls = requests._write_state, []

        def stopping(*arguments):
            calls.append(arguments)
            if len(calls) == 2:
                raise OSError("stopped here")
            return write(*arguments)

        with mock.patch.object(requests, "_write_state", stopping), self.assertRaises(OSError):
            requests.carry_on(campaign)
        self.assertEqual((requests.summary(campaign)["held"], len(self.inputs("impl-b", campaign))), (2, 1))

        # Stopped before the second message was queued.
        queue, queued = store.queue, []

        def failing(*arguments):
            queued.append(arguments)
            raise OSError("stopped here")

        with mock.patch.object(store, "queue", failing), self.assertRaises(OSError):
            requests.carry_on(campaign)
        self.assertEqual((requests.summary(campaign)["held"], len(self.inputs("impl-b", campaign)), len(queued)), (1, 1, 1))

        self.assertEqual(requests.carry_on(campaign), "The agents carry on: 1 message that waited was delivered, and the count starts again at 1 of 5.")
        self.assertEqual((requests.summary(campaign)["held"], len(self.inputs("impl-b", campaign))), (0, 1))
        self.assertEqual(self.inputs("lead", campaign)[-1], "[hammer request 3] impl-a reports the task fix-a as done.\n\nFixed.\n")

    def test_a_turn_that_did_not_complete_makes_no_requests(self):
        self.send("stand-in: fail\n" + says(block("note", "Chose A.")))
        self.assertEqual((requests.listing(self.campaign), requests.of_turn(self.campaign, "lead", 1)), ([], []))


class BriefTests(RequestCase):
    def brief(self, name, number):
        return (store.turn_directory(self.campaign, name, number) / "brief.md").read_text(encoding="utf-8")

    def test_a_brief_tells_an_agent_how_to_ask_and_a_coordinator_what_there_is(self):
        self.worker()
        self.send(says(block("assign", "Fix it.\nsay: working", task="fix-a", to="impl-a")))

        first = self.brief("lead", 1)
        self.assertIn("## How to ask hammer for something\n\nYou cannot run hammer, and you reach nobody by running a command.", first)
        self.assertIn("```hammer-request\nkind: KIND\nheader: value\n\nFree text.\n```", first)
        for kind in requests.KINDS:
            self.assertIn(f"- kind: {kind}. Headers: ", first)
        self.assertIn("## The campaign now\n\nAgents:\n- impl-a: coordinator-reviewer, idle\n- lead: coordinator (you)", first)
        self.assertTrue(first.endswith("## What to do in this turn\n\n## Input 001\n\n" + says(block("assign", "Fix it.\nsay: working", task="fix-a", to="impl-a")) + "\n"))
        guide = (store.agent_directory(self.campaign, "lead") / "guide.md").read_text(encoding="utf-8")
        self.assertIn(guide.strip(), first)

        worker = self.brief("impl-a", 1)
        self.assertNotIn("kind: add-agent", worker)
        self.assertNotIn("kind: assign", worker)
        self.assertIn("- kind: ask. Headers: none, or to, naming an agent or operator; without it the question goes to the coordinator, lead. Text: the question.", worker)
        self.assertIn("## Your tasks\n\nTasks you have, each of which owes a report: fix-a (from lead).", worker)
        # A continued session is told where the guide is, and a coordinator what has changed.
        later = self.brief("lead", 2)
        self.assertNotIn("## How to ask hammer for something", later)
        directory = store.agent_directory(self.campaign, "lead")
        self.assertIn(f"How to ask hammer for something, with a request block in your final reply, is in {directory / 'guide.md'}, and how you work in your role in {directory / 'method.md'}. Read them again if you are not sure.", later)
        self.assertIn("Tasks you gave:\n- fix-a: silent, with impl-a", later)

    def test_a_coordinator_is_told_every_tool_and_the_models_offered_so_that_it_looks_nothing_up(self):
        asked = []

        def models(key):
            """Two tools are installed here: one that lists its models, and one hammer suggests names for."""
            asked.append(key)
            found = {"claude": (("claude-opus-5-6", "claude-haiku-5-5"), False), "antigravity": (("gemini-4-neon-high", "gemini-4-neon-low"), True)}.get(key)
            return providers.Models(providers.provider(key), found[0], listed=found[1]) if found else None

        self.worker()
        for name in ("lead", "impl-a"):
            store.queue(self.campaign, name, "say: one")
        stand_in.make_engine(self.campaign, self.state, models=models).run()
        store.queue(self.campaign, "lead", "say: two")
        stand_in.make_engine(self.campaign, self.state, models=models).run()

        guide = (store.agent_directory(self.campaign, "lead") / "guide.md").read_text(encoding="utf-8")
        self.assertIn(guide.strip(), self.brief("lead", 1))
        self.assertIn("- claude: claude-opus-5-6, claude-haiku-5-5", guide)
        self.assertIn("- antigravity: gemini-4-neon-high, gemini-4-neon-low", guide)
        self.assertIn("Not installed here: codex, copilot, grok.", guide)
        # A continued session may have read an older guide, so each of its briefs says this too.
        for text in (guide, self.brief("lead", 2)):
            self.assertIn("Run no command and read no file of hammer's to learn more", text)
        # Only a coordinator may ask for an agent, so only it is told, and only its turns have the tools asked.
        self.assertNotIn("claude-opus-5-6", self.brief("impl-a", 1))
        self.assertEqual(sorted(asked), sorted([item.key for item in providers.PROVIDERS] * 2))

    def test_an_agent_whose_tool_ends_the_turn_at_a_refused_command_is_told_so_in_every_brief(self):
        warning = "Run no shell command in this turn."
        store.change_campaign(self.campaign, allow_all_tools=False)
        self.worker()
        (self.campaign.directory / "config.toml").write_text('[roles.coordinator]\nprovider = "grok"\nmodel = "model-g"\n', encoding="utf-8")
        for text in ("say: one", "say: two"):
            store.queue(self.campaign, "impl-a", text)
            self.assertEqual(self.send(text), [])
        self.assertEqual(engine.read_result(self.campaign, "lead", 2)["reply"], "turn 2: say: two")
        # A first brief and a continued session's: the tool cancels the turn, so the agent would never learn it otherwise.
        for number in (1, 2):
            brief = self.brief("lead", number)
            self.assertIn(warning, brief)
            self.assertLess(brief.index(warning), brief.index("## Input "))
            # Copilot answers a refused command with an error and goes on, so its agents may try one.
            self.assertNotIn(warning, self.brief("impl-a", number))
        # The next turn follows the operator's change to the campaign.
        store.change_campaign(self.campaign, allow_all_tools=True)
        self.assertEqual(self.send("say: three"), [])
        self.assertNotIn(warning, self.brief("lead", 3))
        for number in (1, 2, 3):
            command = store.read_state(store.turn_directory(self.campaign, "lead", number) / "command.json", engine.COMMAND_FORMAT)
            self.assertEqual(command["requested"]["allow_all_tools"], number == 3)

    def test_every_brief_says_which_directory_the_work_is_in(self):
        self.worker()
        for text in ("say: one", "say: two"):
            store.queue(self.campaign, "impl-a", text)
            self.send(text)
        # The brief lies in hammer's records, and an agent told of "this directory" would otherwise take it for that one.
        for name in ("lead", "impl-a"):
            for number in (1, 2):
                opening = self.brief(name, number).split("## ")[0]
                self.assertIn(f"Work in {self.campaign.workspace}", opening)
                self.assertIn('"this directory" and "the project"', opening)
                self.assertIn("hammer's records, so change nothing there", opening)

    def test_a_coordinator_and_a_pair_are_pointed_to_the_method_of_their_role_and_others_are_not(self):
        self.worker("impl-a", "peer-writer")
        self.worker("impl-b", "peer-reviewer")
        self.worker("checker", "troubleshooter")
        self.script("impl-a", "Done.\n\n" + block("report", "Fixed.", task="fix-a", outcome="done"))
        self.script("impl-b", "Read.\n\n" + block("report", "Right.", task="fix-a", outcome="agree"))
        self.send(says(block("assign", "Fix it.", task="fix-a", pair="default"), block("assign", "Look on.", task="look", to="checker")))

        for name, skill in (("lead", "hammer-coordinator"), ("impl-a", "hammer-pair"), ("impl-b", "hammer-pair")):
            with self.subTest(agent=name):
                method = store.agent_directory(self.campaign, name) / "method.md"
                # The file is the bundled skill, so the agent has it wherever its tool looks for skills.
                self.assertEqual(method.read_text(encoding="utf-8"), skills.text(skill))
                self.assertFalse(method.read_text(encoding="utf-8").startswith("---"))
                role = store.assigned(store.read_agent(self.campaign, name))
                self.assertIn(f"## How you work in your role\n\nYour role is {role}. How an agent of that role works under hammer is in {method}, the skill {skill}. Read that file before you act in this turn, and follow it.", self.brief(name, 1))
        self.assertFalse((store.agent_directory(self.campaign, "checker") / "method.md").exists())
        self.assertNotIn("How you work in your role", self.brief("checker", 1))
        later = self.brief("checker", 2)
        self.assertIn(f"is in {store.agent_directory(self.campaign, 'checker') / 'guide.md'}. Read it again if you are not sure of the form.", later)

    def test_everything_hammer_sent_includes_the_files_the_brief_points_to(self):
        self.send("say: one")
        self.send("say: two")

        directory = store.agent_directory(self.campaign, "lead")
        first, second = (view.turn(self.campaign, "lead", number)["sent"]["files"] for number in (1, 2))
        # A session's first brief holds the guide itself and points to the method; a continued one points to both.
        self.assertEqual([(file["name"], file["file"], file["text"]) for file in first], [("method.md", str(directory / "method.md"), skills.text("hammer-coordinator"))])
        self.assertEqual([(file["name"], file["title"]) for file in second], [("guide.md", "How to ask hammer for something"), ("method.md", "How an agent of its role works")])
        self.assertEqual(second[0]["text"], (directory / "guide.md").read_text(encoding="utf-8"))
        (directory / "method.md").unlink()
        self.assertIsNone(view.turn(self.campaign, "lead", 2)["sent"]["files"][1]["text"])

    def test_a_coordinator_with_no_other_coordinator_asks_the_operator(self):
        guide = requests.guide(self.campaign, store.read_agent(self.campaign, "lead"))
        self.assertIn("without it the question goes to the operator. Text: the question.", guide)
        self.assertIn("A kind has only the headers listed for it: everything else is text, after the empty line.", guide)
        self.assertEqual(requests.standing(self.campaign, store.read_agent(self.campaign, "lead")), "## The campaign now\n\nAgents:\n- lead: coordinator (you)")


class PageTests(RequestCase):
    """What the page reads of requests, and what its buttons do: each is the hammer request command of the same name."""

    def test_the_state_carries_what_waits_the_count_the_tasks_and_whether_tools_act_without_asking(self):
        self.worker()
        self.script("impl-a", "I need to know more.\n\n" + block("ask", "Which parser?"))
        self.send(says(block("add-agent", "Writes the fixes.", name="impl-b", role="peer-writer"), block("assign", "Fix the date parser.", task="parse-dates", to="impl-a")))

        state = view.state(self.campaign)

        found = state["requests"]
        self.assertEqual([(item["number"], item["title"], item["line"], item["would_use"]) for item in found["waiting"]], [(1, "add an agent", "add impl-b as peer-writer", {"tool": "copilot", "model": "model-a"})])
        # The task, and the question its agent put to the coordinator.
        self.assertEqual((found["passed"], found["held"], found["holding"], found["limit"]), (2, 0, [], 30))
        self.assertEqual(found["questions"], [3])
        self.assertEqual([(task["name"], task["by"], task["with"], task["state"]) for task in found["tasks"]], [("parse-dates", "lead", "impl-a", "open")])
        self.assertIs(state["allow_all_tools"], True)
        store.change_campaign(self.campaign, allow_all_tools=False)
        # The setting is read again each time: a command may have changed it since the page was opened.
        self.assertIs(view.state(self.campaign)["allow_all_tools"], False)

    def test_a_turn_shows_each_request_as_a_line_in_the_reply_and_a_card_under_it(self):
        long = "Fix the date parser. " * 60
        self.worker()
        self.send(says("Two things.", block("assign", long, task="parse-dates", to="impl-a"), block("report", "Nothing to report.", task="no-such-task", outcome="done"), "That is all."))

        listed = view.agent(self.campaign, "lead")["turns"][0]
        whole = view.turn(self.campaign, "lead", 1)

        self.assertEqual(whole["reply"], "Two things.\n\n[Request 1: work for an agent]\n\n[Request 2: a report on a task]\n\nThat is all.")
        self.assertEqual(listed["reply"], whole["reply"])
        self.assertEqual([(card["number"], card["kind"], card["state"], card["line"]) for card in whole["requests"]], [(1, "assign", "done", "task parse-dates for impl-a"), (2, "report", "refused", "task no-such-task, outcome done")])
        self.assertEqual(whole["requests"][0]["text"], long.strip())
        self.assertIn("there is no task named 'no-such-task'", whole["requests"][1]["reason"])
        # In the list of turns a long request is cut, and says how long it is.
        self.assertEqual((len(listed["requests"][0]["text"]), listed["requests"][0]["characters"]), (view.EXCERPT_CHARACTERS + 4, len(long.strip())))
        # A turn whose reply asked for nothing has no cards, and its reply is as the tool gave it.
        self.assertEqual(view.turn(self.campaign, "impl-a", 1)["requests"], [])

    def test_the_buttons_decide_as_the_commands_do(self):
        self.send(says(block("add-agent", name="impl-a", role="peer-writer"), block("add-agent", name="impl-b", role="peer-reviewer"), block("ask", "The parser first?")))

        with self.assertRaisesRegex(store.StoreError, "the tool 'nonesuch' is not one hammer knows"):
            view.decide(self.campaign, "approve", 1, tool="nonesuch")
        with self.assertRaisesRegex(store.StoreError, "name the request to approve, by its number"):
            view.decide(self.campaign, "approve")
        self.assertEqual(view.decide(self.campaign, "approve", 1, tool="codex", model=" model-x "), "Approved request 1: impl-a was added as peer-writer of pair set default, on codex with model model-x. lead is told in its next turn.")
        self.assertEqual(view.decide(self.campaign, "decline", 2, "One is enough."), "Declined request 2. lead is told in its next turn, with your reason.")
        with self.assertRaisesRegex(store.StoreError, "the answer is empty"):
            view.decide(self.campaign, "answer", 3, "  ")
        self.assertEqual(view.decide(self.campaign, "answer", 3, "Yes."), "Answered request 3. lead is given your answer in its next turn.")
        self.assertEqual(view.decide(self.campaign, "carry-on"), "The agents carry on: 0 messages that waited were delivered, and the count starts again at 0 of 30.")

        self.assertEqual([request["state"] for request in requests.listing(self.campaign)], ["done", "declined", "done"])
        self.assertEqual([agent["name"] for agent in store.agents(self.campaign)], ["impl-a", "lead"])
        # The three decisions reach the agent together, as one input.
        told = [text for text in self.inputs("lead") if text.startswith("[hammer reply to your turn 1]")]
        self.assertEqual(len(told), 1)
        self.assertIn("the operator declined it, and says: One is enough.", told[0])
        self.assertIn("the operator answers:\n\nYes.", told[0])

    def test_the_page_decides_only_with_its_token_and_names_the_request_by_a_whole_number(self):
        self.send(says(block("add-agent", name="impl-a", role="peer-writer"), shared("first")))
        viewer = view.Viewer(self.campaign).start()
        self.addCleanup(viewer.close)
        base = f"http://127.0.0.1:{viewer.port}"

        def post(body, token=viewer.token):
            asked = urllib.request.Request(
                base + "/api/action", data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json", "Origin": base, **({view.TOKEN_HEADER: token} if token else {})}
            )
            try:
                with urllib.request.urlopen(asked, timeout=10) as response:
                    return response.status, json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as error:
                return error.code, json.loads(error.read().decode("utf-8"))

        self.assertEqual(post({"action": "approve", "request": 1}, token=None)[0], 403)
        self.assertEqual(post({"action": "withdraw-task", "request": 2}, token=None)[0], 403)
        self.assertEqual(post({"action": "withdraw-task", "request": 2})[0], 200)
        self.assertEqual(self.task("first")["state"], "withdrawn")
        self.assertEqual(post({"action": "withdraw-task", "request": 2})[0], 400)
        for number in ("1", 1.5, True, 0, -1):
            with self.subTest(number=number):
                self.assertEqual(post({"action": "approve", "request": number})[0], 400)
        self.assertEqual(self.request(1)["state"], "waiting")
        status, answer = post({"action": "approve", "request": 9})
        self.assertEqual(status, 400, answer)
        self.assertIn("campaign work has no request 9", answer["error"])

        status, answer = post({"action": "approve", "request": 1, "tool": "codex", "model": "model-x"})

        self.assertEqual((status, answer), (200, {"message": "Approved request 1: impl-a was added as peer-writer of pair set default, on codex with model model-x. lead is told in its next turn."}))
        self.assertEqual(post({"action": "carry-on"})[0], 200)
        self.assertEqual(post({"action": "limit", "text": "on"})[0], 400)
        change = {"action": "allow-tools", "allow_all_tools": False}
        self.assertEqual(post(change, token=None)[0], 403)
        for bad in (None, "false", 0, 1):
            self.assertEqual(post(dict(change, allow_all_tools=bad))[0], 400)
        self.assertTrue(store.open_campaign(self.home, "work").allow_all_tools)
        self.assertEqual(post(change)[0], 200)
        self.assertIs(store.open_campaign(self.home, "work").allow_all_tools, False)


class PromiseTests(RequestCase):
    """What hammer does when a reply promises a request and holds no block that makes it."""

    def test_a_promise_with_no_block_is_followed_up_once_and_an_ordinary_reply_is_not(self):
        self.script("lead", "The plan is clear. I'll add the pair.", "I have nothing to ask.", "The totals are right.")
        self.send("Have a pair work on the totals.")

        given = self.inputs("lead")
        self.assertEqual(len(given), 2, given)
        self.assertTrue(given[1].startswith("[hammer follow-up, turn 1] "), given[1])
        self.assertIn("I'll add the pair.", given[1])
        self.assertEqual(requests.numbers(self.campaign), [])
        self.assertEqual([agent["name"] for agent in store.agents(self.campaign)], ["lead"])

        self.send("Are the totals right?")
        self.assertEqual(len(self.inputs("lead")), 3)

    def test_a_completed_turn_that_asked_for_nothing_says_so_where_the_operator_looks(self):
        self.script("lead", "The totals are right.", "I'll add the pair.", "I'll add the pair.", block("note", "Round once."))
        self.send("Are the totals right?")
        nothing = "This turn made no request to hammer."
        self.assertIn("lead: turn 1 made no request to hammer.", self.said)
        self.assertEqual(view.turn(self.campaign, "lead", 1)["request_status"], {"text": nothing, "missed": False})
        self.assertIn(nothing, self.shown("lead", 1))

        # The promise is followed up once. The turn that answers breaks it again, and the operator is told so.
        self.send("Have a pair work on the totals.")
        promised = view.turn(self.campaign, "lead", 2)["request_status"]
        self.assertEqual(promised, {"text": nothing + " hammer queued a follow-up because the agent wrote \"I'll add the pair.\"", "missed": False})
        missed = view.turn(self.campaign, "lead", 3)["request_status"]
        self.assertEqual(missed, {"text": nothing + " The agent promised one in turn 2, but made none even after a follow-up.", "missed": True})
        self.assertIn(missed["text"], self.shown("lead", 3))
        self.assertEqual(json.loads(self.shown("lead", 3, "--json"))["request_status"], missed)
        self.assertEqual(view.agent(self.campaign, "lead")["turns"][2]["request_status"], missed)
        self.assertTrue(any("even after a follow-up" in line for line in self.said))
        self.assertEqual(store.turn_numbers(self.campaign, "lead"), [1, 2, 3])

        self.send("Note the rounding.")
        self.assertIsNone(view.turn(self.campaign, "lead", 4)["request_status"])

    def test_a_follow_up_waits_at_the_limit_and_is_delivered_once_even_after_a_restart(self):
        store.change_campaign(self.campaign, agent_message_limit=0)
        self.script("lead", "I'll add the pair.", "I'll add the pair.")
        self.send("Have a pair work on the totals.")
        self.assertTrue(any("held a follow-up at the message limit" in line for line in self.said))
        self.assertIn("held a follow-up at the message limit", view.turn(self.campaign, "lead", 1)["request_status"]["text"])
        self.assertEqual(len(self.inputs("lead")), 1)

        # The engine can stop after holding the message or after queueing it, before marking the reply read.
        path = store.turn_directory(self.campaign, "lead", 1) / "requests.json"
        result = engine.read_result(self.campaign, "lead", 1)
        self.assertEqual(requests.take(self.campaign, "lead", 1, result), [])
        path.unlink()
        self.assertIsNone(view.turn(self.campaign, "lead", 1)["request_status"])
        self.run_engine()
        self.assertEqual(requests.summary(self.campaign)["held"], 1)
        store.change_campaign(self.campaign, agent_message_limit=1)
        requests.carry_on(self.campaign)
        path.unlink()
        self.run_engine()
        summary = requests.summary(self.campaign)
        self.assertEqual((summary["passed"], summary["held"]), (1, 0))
        self.assertEqual(len(self.inputs("lead")), 2)
        self.assertTrue(view.turn(self.campaign, "lead", 2)["request_status"]["missed"])

    def test_a_failed_turn_gets_no_follow_up_even_if_it_left_a_promise(self):
        self.send("stand-in: fail")
        result = engine.read_result(self.campaign, "lead", 1)
        self.assertEqual(result["outcome"], "failed")
        (store.turn_directory(self.campaign, "lead", 1) / "requests.json").unlink()
        result["reply"] = "I'll add the pair."
        self.assertEqual(requests.take(self.campaign, "lead", 1, result), [])
        self.assertEqual(len(self.inputs("lead")), 1)
        self.assertIsNone(view.turn(self.campaign, "lead", 1)["request_status"])

    def test_an_agent_that_waits_for_an_answer_may_say_what_it_will_do_next(self):
        add = block("add-agent", "Writes the fixes.", name="impl-a", role="peer-writer")
        self.script("lead", add, "I'll give the writer the fix next.", "Noted.")
        self.send("Have the totals fixed.")
        self.send("Keep the old rounding.")

        # hammer starts its next turn when the request is decided, so nothing is lost by waiting.
        self.assertEqual(self.request(1)["state"], "waiting")
        self.assertEqual(len(self.inputs("lead")), 2)
        self.assertEqual(view.turn(self.campaign, "lead", 2)["request_status"], {"text": "This turn made no request to hammer.", "missed": False})

    def test_a_promise_waits_for_another_agents_answer_but_a_later_promise_can_be_followed_up(self):
        self.worker()
        promise = "I'll add a reviewer."
        self.script("lead", block("ask", "Is a review needed?", to="impl-a"), promise, promise, "Noted.")
        self.script("impl-a", "I need to check.", block("answer", "Yes.", question=1))
        self.send("Check whether to add a reviewer.")
        self.send("Keep the old rounding.")
        self.assertEqual(requests.summary(self.campaign)["questions"], [1])
        self.assertEqual(len(self.inputs("lead")), 2)

        self.send("Answer the question.", name="impl-a")
        self.assertEqual(requests.summary(self.campaign)["questions"], [])
        self.assertEqual(len(self.inputs("lead")), 4)
        self.assertTrue(self.inputs("lead")[-1].startswith("[hammer follow-up, turn 3]"))

    def test_no_follow_up_while_sysq_reads_a_request_or_its_reading_waits_for_the_operator(self):
        store.change_campaign(self.campaign, decisions="suggest")
        self.script("lead", block("note", "Round once.", topic="totals"), "I'll add a writer.", "I'll add a writer.")
        self.script("sys-q", decision(1, kind="note", text="Round once."))
        store.queue(self.campaign, "lead", "Record the decision.")
        stand_in.make_engine(self.campaign, self.state).run(until=lambda: bool(store.inbox(self.campaign, store.SYS)))
        self.assertEqual(self.request(1)["state"], "deciding")
        store.queue(self.campaign, "lead", "Keep the old rounding.")
        stand_in.make_engine(self.campaign, self.state, only=["lead"]).run()
        self.assertEqual(len(self.inputs("lead")), 2)

        self.run_engine()
        self.assertEqual(self.request(1)["state"], "suggested")
        self.send("What happens next?")
        self.assertEqual(len(self.inputs("lead")), 3)
        self.assertEqual(requests.summary(self.campaign)["passed"], 0)

    def test_an_agent_that_owes_a_report_gets_only_the_task_reminder(self):
        self.worker()
        self.script("impl-a", "I'll ask the operator.", "I'll ask the operator.")
        self.send(says(block("assign", "Check the totals.", task="totals", to="impl-a")))
        given = self.inputs("impl-a")
        self.assertEqual(len(given), 2)
        self.assertTrue(given[1].startswith("[hammer reminder, turn 1]"))
        self.assertEqual(self.task("totals")["state"], "silent")

    def test_only_the_agents_own_block_in_the_follow_up_can_request_a_new_agent(self):
        self.script("lead", "I'll add a writer.", block("add-agent", name="writer", role="peer-writer"))
        for case in ("off", "suggest", "apply", "blocked", "no-tool"):
            with self.subTest(case=case):
                config = CONFIG.replace("[defaults]", "[roles.coordinator]") if case == "no-tool" else CONFIG
                (self.home / "config.toml").write_text(config, encoding="utf-8")
                campaign = self.make(name=case, decisions=case if case in ("off", "suggest") else "apply")
                if case == "blocked":
                    own = store.add_agent(campaign, store.SYS, role=store.SYS, system=True)
                    own.update(status="blocked", blocked={"turn": 1, "outcome": "failed", "reason": "unavailable"})
                    store.write_agent(campaign, own)
                if case == "no-tool":
                    with self.assertRaisesRegex(store.StoreError, "no tool is set"):
                        store.add_agent(campaign, store.SYS, role=store.SYS, system=True)
                self.send("Add a writer.", campaign=campaign)
                self.assertEqual(store.turn_numbers(campaign, "lead"), [1, 2])
                self.assertEqual(requests.of_turn(campaign, "lead", 1), [])
                (request,) = requests.listing(campaign)
                self.assertEqual((request["turn"], request["kind"], request["state"]), (2, "add-agent", "waiting"))
                self.assertFalse(store.has_agent(campaign, "writer"))
                self.assertEqual(store.has_agent(campaign, store.SYS), case == "blocked")
                self.assertEqual(self.inputs(store.SYS, campaign), [])
                self.assertEqual(requests.summary(campaign)["passed"], 1)

    def shown(self, name, number, *options):
        """Return what hammer agent show prints of one turn."""
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"HAMMER_HOME": str(self.home)}), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["agent", "show", "work", name, "--turn", str(number), *options]), 0)
        return out.getvalue()


def decision(number, verdict="repair", why="The header was named wrongly.", text="", fence="```", **headers):
    """Return a decision block as hammer's own agent would write it."""
    lines = [f"{fence}hammer-decision", f"request: {number}", f"verdict: {verdict}", f"why: {why}", *(f"{key}: {value}" for key, value in headers.items())]
    return "\n".join([*lines, "", text, fence] if text else [*lines, fence])


WRONG_HEADER = "I rounded once.\n\n```hammer-request\nkind: report\ntask: fix-rounding\nresult: done\n\nRounded once, after summing.\n```"
WRONG_REASON = "a request of kind report has no header result; its headers are: kind, task, outcome, open-limits, closed-limits, outside-changes. Put everything else in the text, after an empty line"


class SysQTests(RequestCase):
    """What hammer does with a request it cannot read by its rules, when its own agent is asked what was meant."""

    def setUp(self):
        super().setUp()
        store.change_campaign(self.campaign, decisions="apply")
        self.worker()

    def given(self, *replies, task="fix-rounding"):
        """Have lead give impl-a a task, and impl-a reply to it with these replies in its first turns."""
        self.script("lead", block("assign", "Round once, after summing.", task=task, to="impl-a"))
        self.script("impl-a", *replies)

    def test_a_report_with_a_wrong_header_is_read_and_carried_out_as_the_agent_meant_it(self):
        self.given(WRONG_HEADER)
        self.script("sys-q", "It wrote result where the header is outcome.\n\n" + decision(2, kind="report", task="fix-rounding", outcome="done", text="Rounded once, after summing."))

        self.send("Have the rounding fixed.")

        request = self.request(2)
        self.assertEqual((request["kind"], request["fields"], request["text"], request["state"]), ("report", {"task": "fix-rounding", "outcome": "done"}, "Rounded once, after summing.", "done"))
        self.assertEqual(request["reason"], WRONG_REASON)
        self.assertEqual(request["written"], WRONG_HEADER.split("\n\n", 1)[1])
        self.assertEqual(
            request["interpreted"],
            {"by": "sys-q", "turn": 1, "taken": True, "why": "The header was named wrongly.", "original": {"kind": "report", "fields": {"task": "fix-rounding", "result": "done"}, "text": "Rounded once, after summing."}},
        )
        task = self.task("fix-rounding")
        self.assertEqual((task["state"], task["reports"], task["reminded"]), ("done", [2], None))
        self.assertEqual(self.inputs("lead")[-1], "[hammer request 2] impl-a reports the task fix-rounding as done.\n\nRounded once, after summing.\n")
        # Nothing was refused and nobody was reminded: impl-a had one turn.
        self.assertEqual(len(self.inputs("impl-a")), 1)
        self.assertIn(f"impl-a: request 2, a report on a task: hammer asks SysQ how to read it ({WRONG_REASON})", self.said)
        self.assertIn("impl-a: request 2, a report on a task, as SysQ read it (task fix-rounding: done): task fix-rounding is done, and lead was told", self.said)
        # The agent is hammer's own: it has the role that is kept for it, and its turns are on record like any other's.
        own = store.read_agent(self.campaign, "sys-q")
        self.assertEqual((own["role"], own["turns"], store.is_system(own)), ("sys-q", 1, True))
        self.assertEqual(requests.of_turn(self.campaign, "sys-q", 1), [])
        self.assertIsNone(view.turn(self.campaign, "sys-q", 1)["request_status"])
        # What the agent is told when it next has a turn.
        standing = requests.standing(self.campaign, store.read_agent(self.campaign, "impl-a"))
        self.assertIn("hammer could not read by its rules what you asked in turn 1, and took it as its own agent SysQ read it: request 2 did not fit the form", standing)
        self.assertIn("was read as a report on a task: task fix-rounding: done. It will not always be read for you.", standing)

    def test_sysq_is_sent_what_hammer_found_the_names_and_the_whole_reply_and_runs_apart_from_the_work(self):
        self.given(WRONG_HEADER)
        self.script("sys-q", decision(2, "none", "Nothing."))
        store.change_campaign(self.campaign, allow_all_tools=True)
        self.send("Have the rounding fixed.")

        (sent,) = self.inputs("sys-q")
        self.assertTrue(sent.startswith("[hammer decision, impl-a turn 1] hammer could not read by its rules what impl-a asked in its turn 1. For each request below, say what impl-a meant, if its reply shows it."), sent)
        self.assertIn(f"### Request 2\n\nhammer refused this block of the reply: {WRONG_REASON}\n\n````\n```hammer-request\nkind: report\ntask: fix-rounding\nresult: done", sent)
        self.assertIn("## What impl-a may ask\n\nimpl-a is coordinator-reviewer. The kinds of request it may make, and the headers of each:\n\n- kind: report. Headers: task and outcome", sent)
        self.assertNotIn("kind: assign.", sent.split("## The names of this campaign")[0].split("## What impl-a may ask")[1])
        self.assertIn("Agents: impl-a (coordinator-reviewer), lead (coordinator). Questions may also go to operator.", sent)
        self.assertIn("Tasks impl-a has: fix-rounding, from lead, with outcome one of done, failed, blocked.", sent)
        self.assertIn(f"## The whole reply of impl-a, turn 1\n\n````\n{WRONG_HEADER}\n````", sent)
        brief = (store.turn_directory(self.campaign, "sys-q", 1) / "brief.md").read_text(encoding="utf-8")
        self.assertTrue(brief.startswith("# Turn 1 for agent sys-q in campaign work\n\nYou are SysQ, hammer's own agent."), brief[:200])
        self.assertIn("```hammer-decision\nrequest: 12\nverdict: repair", brief)
        self.assertNotIn("How to ask hammer for something", brief)
        asked = store.read_state(store.turn_directory(self.campaign, "sys-q", 1) / "command.json", engine.COMMAND_FORMAT)
        # It runs in its own directory, in a fresh session, and never with leave to use every tool.
        self.assertEqual(Path(asked["cwd"]), store.agent_directory(self.campaign, "sys-q"))
        self.assertEqual((asked["requested"]["allow_all_tools"], asked["requested"]["resume"], asked["agent_directory_granted"]), (False, False, False))
        self.assertFalse((store.agent_directory(self.campaign, "sys-q") / "guide.md").exists())
        # A note is how the operator tells it what they want, and it is given every note at every turn.
        store.note(self.campaign, "sys-q", "Read result as outcome.")
        self.assertIn("## What the operator wants of you", requests.decision_brief(self.campaign, 2, []))
        self.assertIn("Read result as outcome.", requests.decision_brief(self.campaign, 2, []))

    def test_sysq_on_grok_is_warned_even_when_the_campaign_allows_all_tools(self):
        (self.campaign.directory / "config.toml").write_text('[roles.sys-q]\nprovider = "grok"\nmodel = "model-g"\n', encoding="utf-8")
        self.assertTrue(self.campaign.allow_all_tools)
        self.given(WRONG_HEADER)
        self.script("sys-q", decision(2, "none", "Nothing."))
        self.assertEqual(self.send("Have the rounding fixed."), [])
        directory = store.turn_directory(self.campaign, "sys-q", 1)
        brief = (directory / "brief.md").read_text(encoding="utf-8")
        self.assertIn("Run no shell command in this turn.", brief.split("## What hammer asks in this turn")[0])
        self.assertNotIn(f"Work in {self.campaign.workspace}", brief)
        self.assertFalse(store.read_state(directory / "command.json", engine.COMMAND_FORMAT)["requested"]["allow_all_tools"])

    def test_a_reply_that_reports_in_plain_words_is_read_as_the_report_it_owed(self):
        self.given("Rounded once, after summing. The suite passes.\n\nThat is the task done.")
        self.script("sys-q", decision(2, why="The reply says the task is done.", kind="report", task="fix-rounding", outcome="done", text="Rounded once, after summing. The suite passes."))

        self.send("Have the rounding fixed.")

        request = self.request(2)
        self.assertEqual((request["missing"], request["index"], request["kind"], request["fields"], request["state"]), ("fix-rounding", None, "report", {"task": "fix-rounding", "outcome": "done"}, "done"))
        self.assertEqual(request["reason"], "turn 1 ended without a report on the task fix-rounding, which lead gave impl-a, and without a question")
        self.assertEqual((requests.of_turn(self.campaign, "impl-a", 1), requests.looked_for(self.campaign, "impl-a", 1)), ([], [2]))
        self.assertEqual(self.task("fix-rounding")["state"], "done")
        self.assertEqual(len(self.inputs("impl-a")), 1)
        self.assertIn("### Request 2\n\nTurn 1 ended without a report on the task fix-rounding, which lead gave impl-a, and without a question. If the reply says in plain words", self.inputs("sys-q")[0])
        self.assertIn("impl-a: request 2, no report on the task fix-rounding in turn 1: hammer asks SysQ whether the reply holds one in plain words", self.said)
        # The page shows it under the turn, though the reply held no block for it.
        shown = view.turn(self.campaign, "impl-a", 1)
        self.assertIsNone(shown["request_status"])
        self.assertEqual((shown["reply"], [card["number"] for card in shown["requests"]]), ("Rounded once, after summing. The suite passes.\n\nThat is the task done.", [2]))
        self.assertIn("your reply held no report block, and was read as a report on the task fix-rounding with outcome done (request 2)", requests.standing(self.campaign, store.read_agent(self.campaign, "impl-a")))

    def test_when_sysq_finds_nothing_hammer_does_what_it_does_without_it(self):
        self.given(WRONG_HEADER)
        self.script("sys-q", decision(2, "none", "It could be done or blocked."))
        self.send("Have the rounding fixed.")

        request = self.request(2)
        self.assertEqual((request["state"], request["reason"], request["fields"]), ("refused", WRONG_REASON, {"task": "fix-rounding", "result": "done"}))
        self.assertEqual(request["interpreted"], {"by": "sys-q", "turn": 1, "taken": False, "why": "SysQ found nothing it could be sure of: It could be done or blocked."})
        told = [text for text in self.inputs("impl-a") if text.startswith("[hammer reply to your turn 1]")]
        self.assertEqual(len(told), 1)
        self.assertIn(f"- Request 2, a report on a task: refused. {WRONG_REASON}.", told[0])
        # What the turn owed was settled only then: it made no report, so it was reminded, once.
        self.assertEqual(self.task("fix-rounding")["reminded"], 1)
        self.assertEqual(len([text for text in self.inputs("impl-a") if text.startswith("[hammer reminder, turn 1]")]), 1)
        self.assertIn("impl-a: request 2: SysQ found nothing it could be sure of: It could be done or blocked; refused as written (" + WRONG_REASON + ")", self.said)

    def test_a_reply_in_which_sysq_finds_no_report_is_reminded_as_usual_and_is_not_read_twice(self):
        self.given("Still looking at the totals.")
        self.script("sys-q", decision(2, "none", "It says it is still working."))
        self.send("Have the rounding fixed.")

        request = self.request(2)
        self.assertEqual((request["state"], request["result"], request["told"]), ("nothing", "SysQ found nothing it could be sure of: It says it is still working.", False))
        self.assertEqual(requests.line(request), "no report on the task fix-rounding in the reply of turn 1")
        # The reminder was given, impl-a said nothing of the task again, and the task went silent without another question to SysQ.
        task = self.task("fix-rounding")
        self.assertEqual((task["state"], task["reminded"], task["silent_turn"]), ("silent", 1, 2))
        self.assertEqual((store.read_agent(self.campaign, "sys-q")["turns"], len(requests.listing(self.campaign))), (1, 2))
        self.assertFalse([text for text in self.inputs("impl-a") if text.startswith("[hammer reply")])

    def test_a_reading_that_changes_what_was_asked_is_set_aside(self):
        self.worker("impl-b")
        reply = "\n\n".join(
            (
                "```hammer-request\nkind: note\n```",
                "```hammer-request\nkind: note\ntopic: rounding\n\nRound once.\n```",
                "```hammer-request\nkind: ask\nto: nobody\n\nWhich rounding?\n```",
                "```hammer-request\nkind: note\nabout: x\n\nKept.\n```",
                "```hammer-request\nkind: ask\nto: somebody\n\nWhen?\n```",
                "```hammer-request\nkind: note\nsubject: y\n\nLast.\n```",
            )
        )
        self.script("lead", reply)
        self.script(
            "sys-q",
            "\n\n".join(
                (
                    decision(1, kind="note", text="Rounding happens once, after summing."),
                    decision(2, kind="assign", task="round-once", to="impl-a", text="Round once."),
                    decision(3, kind="ask", to="impl-b", text="Which rounding?"),
                    decision(4, "perhaps", kind="note", text="Kept."),
                    "```hammer-decision\nrequest: 5\nverdict: repair\nnot a header\n```",
                )
            ),
        )
        self.send("Decide on the rounding.")

        found = requests.listing(self.campaign)
        self.assertEqual([request["state"] for request in found], ["refused"] * 6)
        for request, wanted in zip(
            found,
            (
                "the reading of SysQ holds a line that is not a line of the reply of lead: 'Rounding happens once, after summing.'",
                "SysQ read a request of kind note as kind assign; it may correct a request, not make another of it",
                "the reading of SysQ names to impl-b, which lead did not write in its reply",
                "the answer of SysQ has the verdict 'perhaps', which must be repair or none",
                "the answer of SysQ could not be read: the line 'not a header' is not a header of the form key: value",
                "SysQ gave no answer for it",
            ),
        ):
            self.assertIn(wanted, request["interpreted"]["why"])
            self.assertIs(request["interpreted"]["taken"], False)
        # Each is as its agent wrote it, and nothing was done for any.
        self.assertEqual(found[1]["fields"], {"topic": "rounding"})
        self.assertEqual((requests.tasks(self.campaign), self.inputs("impl-a"), self.inputs("impl-b")), ([], [], []))
        self.assertFalse(store.ledger(self.campaign, "lead").exists())
        told = [text for text in self.inputs("lead") if text.startswith("[hammer reply to your turn 1]")]
        self.assertEqual((len(told), told[0].count(": refused. ")), (1, 6))

    def test_a_line_of_a_reading_must_be_a_whole_line_of_the_reply(self):
        # "done." is in the reply, and says the opposite of the line it is part of.
        self.given("The rounding is **not** done.\n\n- I will report when the sums agree.")
        self.script("sys-q", decision(2, kind="report", task="fix-rounding", outcome="done", text="done."))
        self.send("Have the rounding fixed.")

        request = self.request(2)
        self.assertEqual(request["state"], "nothing")
        self.assertIn("the reading of SysQ holds a line that is not a line of the reply of impl-a: 'done.'", request["interpreted"]["why"])
        self.assertEqual(self.task("fix-rounding")["reminded"], 1)

    def test_a_line_of_a_reading_may_leave_out_the_marks_of_a_list_and_of_emphasis(self):
        self.given("Here is where it stands.\n\n- **Rounded once**, after summing.\n- That finishes fix-rounding.")
        self.script("sys-q", decision(2, kind="report", task="fix-rounding", outcome="done", text="Rounded once, after summing."))
        self.send("Have the rounding fixed.")

        request = self.request(2)
        self.assertEqual((request["state"], request["text"], self.task("fix-rounding")["state"]), ("done", "Rounded once, after summing.", "done"))

    def test_what_is_queued_for_sysq_when_its_turn_fails_is_taken_back_and_costs_no_later_turn(self):
        self.worker("impl-b")
        wrong = "```hammer-request\nkind: report\ntask: {}\nresult: done\n\nRounded once.\n```"
        # impl-b ends its turn while the turn of SysQ that reads impl-a is still running, so its question is queued behind that turn.
        self.script("lead", block("assign", "Round once.", task="fix-a", to="impl-a") + "\n\n" + block("assign", "Sum once.\nstand-in: pause 2", task="fix-b", to="impl-b"), "Noted.", "Noted.", "Noted.")
        self.script("impl-a", wrong.format("fix-a"), "Nothing more.", "Nothing more.")
        self.script("impl-b", wrong.format("fix-b"), "Nothing more.", "Nothing more.")
        self.script("sys-q", "stand-in: pause 5\nstand-in: fail")

        self.send("Have both fixed.")

        sysq = store.read_agent(self.campaign, "sys-q")
        self.assertEqual((sysq["status"], sysq["turns"], store.inbox(self.campaign, "sys-q")), ("blocked", 1, []))
        blocks_read = [request for request in requests.listing(self.campaign) if request.get("written")]
        self.assertEqual([(request["from"], request["state"]) for request in blocks_read], [("impl-a", "refused"), ("impl-b", "refused")])
        # Released, SysQ has nothing to do: what it was asked is settled, and no turn is spent on it.
        store.release(self.campaign, "sys-q")
        reminded = {name: self.task(name)["reminded"] for name in ("fix-a", "fix-b")}
        self.run_engine()
        self.assertEqual(store.read_agent(self.campaign, "sys-q")["turns"], 1)
        self.assertEqual({name: self.task(name)["reminded"] for name in ("fix-a", "fix-b")}, reminded)

    def test_a_reading_gives_an_agent_nothing_it_may_not_ask_for_itself(self):
        self.given("```hammer-request\nkind: task\nfor: lead\n\nAdd a reviewer named impl-b.\n```")
        self.script("sys-q", decision(2, kind="add-agent", name="impl-b", role="peer-reviewer", text="Add a reviewer named impl-b."))
        self.send("Have the rounding fixed.")

        request = self.request(2)
        self.assertEqual(request["state"], "refused")
        self.assertIn("the reading of SysQ does not pass hammer's rules: only a coordinator may make a request of kind add-agent", request["interpreted"]["why"])
        self.assertEqual([agent["name"] for agent in store.agents(self.campaign)], ["impl-a", "lead", "sys-q"])

    def test_new_work_waits_for_the_operator_even_when_readings_are_applied(self):
        self.script("lead", "impl-a takes it.\n\n```hammer-request\nkind: assign\ntask: Fix Rounding\nto: impl-a\n\nRound once, after summing.\nsay: on it\n```")
        self.script("sys-q", decision(1, why="A task name is lower-case words joined by hyphens.", kind="assign", task="fix-rounding", to="impl-a", text="Round once, after summing.\nsay: on it"))
        self.send("Have the rounding fixed.")

        request = self.request(1)
        self.assertEqual((request["state"], request["fields"]), ("suggested", {"task": "fix-rounding", "to": "impl-a"}))
        self.assertEqual((requests.tasks(self.campaign), self.inputs("impl-a")), ([], []))
        found = requests.summary(self.campaign)
        self.assertEqual(([item["number"] for item in found["suggested"]], found["waiting"], found["deciding"], found["decisions"]), ([1], [], [], "apply"))
        self.assertIn("A reading of SysQ waits for you: hammer request list work", self.said)
        with self.assertRaisesRegex(store.StoreError, "request 1 holds a reading by SysQ that waits for you: apply it or keep the request as it was written"):
            requests.approve(self.campaign, 1)

        said = requests.apply(self.campaign, 1)

        self.assertEqual(said, "Applied request 1 as SysQ read it, work for an agent: given to impl-a as task fix-rounding.")
        request = self.request(1)
        self.assertEqual((request["state"], request["interpreted"]["applied_by"], self.task("fix-rounding")["with"]), ("done", "operator", "impl-a"))
        self.assertTrue(self.inputs("impl-a")[0].startswith("[hammer request 1] lead gives you the task fix-rounding."))
        with self.assertRaisesRegex(store.StoreError, "request 1 holds no reading by SysQ that waits for you: it is done"):
            requests.keep(self.campaign, 1)

    def test_in_suggest_mode_every_reading_waits_and_keeping_one_ends_the_request_as_written(self):
        store.change_campaign(self.campaign, decisions="suggest")
        self.given(WRONG_HEADER, WRONG_HEADER)
        self.script("sys-q", decision(2, kind="report", task="fix-rounding", outcome="done", text="Rounded once, after summing."), decision(3, kind="report", task="fix-rounding", outcome="done", text="Rounded once, after summing."))
        self.send("Have the rounding fixed.")

        self.assertEqual((self.request(2)["state"], self.task("fix-rounding")["state"], self.task("fix-rounding")["reminded"]), ("suggested", "open", None))
        self.assertEqual(len(self.inputs("impl-a")), 1)

        said = requests.keep(self.campaign, 2)

        self.assertEqual(said, "Kept request 2 as it was written. It is refused, and impl-a is told why in its next turn.")
        request = self.request(2)
        self.assertEqual((request["state"], request["fields"], request["reason"]), ("refused", {"task": "fix-rounding", "result": "done"}, WRONG_REASON))
        self.assertEqual(request["interpreted"]["reading"], {"kind": "report", "fields": {"task": "fix-rounding", "outcome": "done"}, "text": "Rounded once, after summing.", "why": "The header was named wrongly."})
        self.assertEqual(request["interpreted"]["why"], "the operator kept the request as it was written")
        # Only now is it settled that the turn made no report: impl-a is told of the refusal and reminded.
        self.assertEqual(self.task("fix-rounding")["reminded"], 1)
        self.assertEqual(sorted(text.split("]")[0] for text in self.inputs("impl-a")[1:]), ["[hammer reminder, turn 1", "[hammer reply to your turn 1"])

        # Its next turn makes the same mistake, and this time the operator applies the reading.
        self.run_engine()
        self.assertEqual(self.request(3)["state"], "suggested")
        self.assertEqual(view.decide(self.campaign, "apply", 3), "Applied request 3 as SysQ read it, a report on a task: task fix-rounding is done, and lead was told.")
        self.assertEqual((self.task("fix-rounding")["state"], self.request(3)["state"]), ("done", "done"))

    def test_a_reading_is_checked_again_when_it_is_applied(self):
        store.change_campaign(self.campaign, decisions="suggest")
        self.given(WRONG_HEADER)
        self.script("sys-q", decision(2, kind="report", task="fix-rounding", outcome="done", text="Rounded once, after summing."))
        self.send("Have the rounding fixed.")
        # Meanwhile the task ended another way.
        task = self.task("fix-rounding")
        task.update(state="failed", **{"with": None})
        requests._write_task(self.campaign, task)

        said = requests.apply(self.campaign, 2)

        self.assertIn("Request 2 could not be applied: task fix-rounding is not yours to report on now: it is failed. It is refused, and impl-a is told why in its next turn.", said)
        self.assertEqual((self.request(2)["state"], self.request(2)["fields"]), ("refused", {"task": "fix-rounding", "result": "done"}))

    def test_a_turn_of_sysq_that_fails_ends_everything_it_was_asked_as_written_and_a_blocked_sysq_is_not_asked(self):
        self.given(WRONG_HEADER, WRONG_HEADER)
        self.script("sys-q", "stand-in: fail", decision(4, kind="report", task="fix-rounding", outcome="done", text="Rounded once, after summing."))
        self.send("Have the rounding fixed.")

        self.assertEqual(store.read_agent(self.campaign, "sys-q")["status"], "blocked")
        request = self.request(2)
        self.assertEqual((request["state"], request["reason"]), ("refused", WRONG_REASON))
        self.assertIn("the turn of SysQ ended as failed", request["interpreted"]["why"])
        # impl-a was told and reminded, answered with the same mistake, and this time nobody was asked.
        self.assertEqual((self.request(3)["state"], self.request(3).get("interpreted")), ("refused", None))
        self.assertIn("impl-a: hammer's own agent SysQ is blocked and could not be asked what was meant, so hammer went by its rules alone. Clear it with: hammer agent release work sys-q", self.said)
        self.assertEqual((store.read_agent(self.campaign, "sys-q")["turns"], self.task("fix-rounding")["state"]), (1, "silent"))

        # Released, it is asked again.
        store.release(self.campaign, "sys-q")
        self.send("say: once more\nreply:\n" + WRONG_HEADER, name="impl-a")
        self.assertEqual((self.request(4)["state"], self.task("fix-rounding")["state"]), ("done", "done"))

    def test_sysq_is_not_asked_when_the_campaign_says_so_or_when_the_engine_cannot_give_it_a_turn(self):
        store.change_campaign(self.campaign, decisions="off")
        self.given(WRONG_HEADER)
        self.send("Have the rounding fixed.")
        self.assertEqual((self.request(2)["state"], self.request(2).get("interpreted")), ("refused", None))
        self.assertFalse(store.agent_directory(self.campaign, "sys-q").exists())

        # An engine that runs one agent only, as hammer ask does, could never give SysQ its turn.
        (self.state / "script-lead.json").unlink()
        other = self.make(name="other", decisions="apply")
        store.queue(other, "lead", "reply:\n```hammer-request\nkind: note\ntopic: x\n\nKept.\n```")
        stand_in.make_engine(other, self.state, only=["lead"]).run()
        self.assertEqual(self.request(1, other)["state"], "refused")
        self.assertFalse(store.agent_directory(other, "sys-q").exists())

    def test_a_campaign_that_stops_asking_ends_what_sysq_was_already_asked_as_written(self):
        self.given(WRONG_HEADER)
        self.script("sys-q", decision(2, kind="report", task="fix-rounding", outcome="done", text="Rounded once, after summing."))
        store.queue(self.campaign, "lead", "Have the rounding fixed.")
        stand_in.make_engine(self.campaign, self.state).run(until=lambda: store.agent_directory(self.campaign, "sys-q").exists() and bool(store.inbox(self.campaign, "sys-q")))
        self.assertEqual(self.request(2)["state"], "deciding")
        self.assertEqual([item["number"] for item in requests.summary(self.campaign)["deciding"]], [2])

        store.change_campaign(self.campaign, decisions="off")
        self.run_engine()

        self.assertEqual((self.request(2)["state"], self.request(2)["interpreted"]["why"]), ("refused", "this campaign no longer asks SysQ"))

    def test_reading_the_turns_again_changes_nothing(self):
        self.given(WRONG_HEADER)
        self.script("sys-q", decision(2, kind="report", task="fix-rounding", outcome="done", text="Rounded once, after summing."))
        self.send("Have the rounding fixed.")
        before = (requests.listing(self.campaign), self.inputs("lead"), self.inputs("impl-a"), self.inputs("sys-q"), requests.tasks(self.campaign), requests.summary(self.campaign))

        for name, turn in (("impl-a", 1), ("sys-q", 1)):
            result = engine.read_result(self.campaign, name, turn)
            self.assertEqual(requests.take(self.campaign, name, turn, result), [])
            (store.turn_directory(self.campaign, name, turn) / "requests.json").unlink()
            requests.take(self.campaign, name, turn, result)

        self.assertEqual((requests.listing(self.campaign), self.inputs("lead"), self.inputs("impl-a"), self.inputs("sys-q"), requests.tasks(self.campaign), requests.summary(self.campaign)), before)

    def test_a_reading_that_was_taken_and_not_yet_carried_out_is_carried_out_when_the_turn_is_read_again(self):
        self.given(WRONG_HEADER)
        self.script("sys-q", decision(2, kind="report", task="fix-rounding", outcome="done", text="Rounded once, after summing."))
        store.queue(self.campaign, "lead", "Have the rounding fixed.")

        class Stopped(BaseException):
            """The engine's process ending at that moment."""

        real = requests._carry_out

        def stopping(campaign, request):
            if request["number"] == 2:
                raise Stopped
            return real(campaign, request)

        with mock.patch.object(requests, "_carry_out", stopping), self.assertRaises(Stopped):
            stand_in.make_engine(self.campaign, self.state).run()
        self.assertEqual((self.request(2)["state"], self.task("fix-rounding")["state"]), ("accepted", "open"))

        self.run_engine()

        self.assertEqual((self.request(2)["state"], self.task("fix-rounding")["state"]), ("done", "done"))
        self.assertEqual(len([text for text in self.inputs("lead") if text.startswith("[hammer request 2]")]), 1)


class KeptNameTests(RequestCase):
    """The name and the role of hammer's own agent are its alone."""

    def test_no_agent_of_the_operators_can_have_the_name_or_the_role(self):
        with self.assertRaisesRegex(store.StoreError, "the name sys-q is kept for hammer's own agent, SysQ, which reads the requests hammer cannot read by its rules; choose another name"):
            store.add_agent(self.campaign, "sys-q", role="troubleshooter")
        with self.assertRaisesRegex(store.StoreError, "the role sys-q is for hammer's own agent, SysQ, which hammer adds itself; the roles are: coordinator, coordinator-reviewer, troubleshooter, peer-writer, peer-reviewer"):
            store.add_agent(self.campaign, "helper", role="sys-q")
        with self.assertRaisesRegex(store.StoreError, "hammer's own agent is named sys-q and has the role sys-q"):
            store.add_agent(self.campaign, "helper", role="sys-q", system=True)
        with self.assertRaisesRegex(store.StoreError, "the name sys-q is kept for hammer's own agent"):
            view.add(self.campaign, "sys-q", "troubleshooter", tool="copilot", model="model-a")
        with self.assertRaisesRegex(store.StoreError, "the role sys-q is for hammer's own agent"):
            view.needs(self.campaign, "sys-q")
        self.assertNotIn("sys-q", store.AGENT_ROLES)
        self.assertEqual([agent["name"] for agent in store.agents(self.campaign)], ["lead"])
        # Other names that only begin like it are the operator's to use.
        self.assertEqual(store.add_agent(self.campaign, "sys", role="troubleshooter")["name"], "sys")

    def test_an_agent_cannot_ask_for_it_or_address_it(self):
        store.change_campaign(self.campaign, decisions="apply")
        self.send(
            says(
                block("add-agent", name="sys-q", role="troubleshooter"),
                block("add-agent", name="helper", role="sys-q"),
                block("ask", "What do you think?", to="sys-q"),
                block("assign", "Read this.", task="read-this", to="sys-q"),
            )
        )
        found = requests.listing(self.campaign)
        self.assertEqual([request["state"] for request in found], ["refused"] * 4)
        for request, wanted in zip(
            found,
            (
                "the name sys-q is kept for hammer's own agent",
                "the role sys-q is for hammer's own agent",
                "SysQ is hammer's own agent; a question cannot be addressed to it",
                "SysQ is hammer's own agent; work cannot be addressed to it",
            ),
        ):
            self.assertIn(wanted, request["reason"])
            # None of these is unclear: each is refused at once, and SysQ is never asked.
            self.assertIsNone(request.get("interpreted"))
        self.assertFalse(store.agent_directory(self.campaign, "sys-q").exists())

    def test_the_operator_gives_it_notes_and_never_input(self):
        own = store.add_agent(self.campaign, "sys-q", role="sys-q", system=True)
        self.assertIs(store.is_system(own), True)
        with self.assertRaises(store.StoreError) as refused:
            store.queue(self.campaign, "sys-q", "Read this.")
        self.assertEqual(str(refused.exception), "SysQ is hammer's own agent and takes its input from hammer alone")
        self.assertEqual(refused.exception.hint, 'hammer agent note work sys-q "..."   (a note tells SysQ how you want unclear requests read)')
        with self.assertRaisesRegex(store.StoreError, "takes its input from hammer alone"):
            view.act(self.campaign, "send", "sys-q", "Read this.")
        self.assertEqual(view.act(self.campaign, "note", "sys-q", "Read result as outcome."), "Recorded in the ledger of sys-q.")
        self.assertEqual(store.queue(self.campaign, "sys-q", "[hammer decision, lead turn 1] x", system=True), 1)

    def test_an_agent_of_that_name_from_before_the_name_was_kept_stays_the_operators(self):
        with mock.patch.object(store, "check_agent_name"):
            store.add_agent(self.campaign, "sys-q", role="troubleshooter")
        store.change_campaign(self.campaign, decisions="apply")
        self.send(says("```hammer-request\nkind: note\ntopic: x\n\nKept.\n```"))

        self.assertEqual((self.request(1)["state"], self.request(1).get("interpreted")), ("refused", None))
        self.assertIn("lead: this campaign has an agent of yours named sys-q, from before hammer kept that name for its own agent, so hammer cannot add its own and went by its rules alone", self.said)
        self.assertEqual(store.queue(self.campaign, "sys-q", "say: still yours"), 1)
        self.assertIs(view.state(self.campaign)["agents"][1]["system"], False)


class SysQCommandTests(RequestCase):
    """The commands and the page for hammer's own agent: each button is the command of the same name."""

    def run_cli(self, *arguments):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"HAMMER_HOME": str(self.home)}), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(list(arguments))
        return code, out.getvalue()

    def test_a_campaign_asks_sysq_and_applies_unless_told_otherwise(self):
        self.assertEqual((store.DEFAULT_DECISIONS, store.create_campaign(self.home, "fresh", self.workspace).decisions), ("apply", "apply"))
        code, said = self.run_cli("campaign", "new", "quiet", "--workspace", str(self.workspace), "--decisions", "off")
        self.assertEqual((code, store.open_campaign(self.home, "quiet").decisions), (0, "off"))
        # A campaign made before there was such a setting asks too.
        path = self.campaign.directory / "campaign.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        del data["settings"]["decisions"]
        path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(store.open_campaign(self.home, "work").decisions, "apply")
        with self.assertRaisesRegex(store.StoreError, "what SysQ does with an unclear request must be one of: off, suggest, apply"):
            store.create_campaign(self.home, "wrong", self.workspace, decisions="always")

    def test_the_commands_change_the_setting_and_decide_a_reading(self):
        code, said = self.run_cli("campaign", "decisions", "work", "suggest")
        self.assertEqual(code, 0, said)
        self.assertIn("Campaign work: a request hammer cannot read by its rules is now read by SysQ, and every reading waits for you.", said)
        self.assertIn("SysQ runs on copilot, model model-a. Change it: hammer config set roles.sys-q.model MODEL", said)
        self.assertEqual(self.run_cli("config", "set", "roles.sys-q.model", "model-small")[0], 0)
        self.assertEqual(store.settle_role(store.configuration_files(self.home, self.campaign), "sys-q").model, "model-small")
        self.worker()
        self.script("lead", block("assign", "Round once, after summing.", task="fix-rounding", to="impl-a"))
        self.script("impl-a", WRONG_HEADER, WRONG_HEADER)
        self.script("sys-q", decision(2, kind="report", task="fix-rounding", outcome="done", text="Rounded once, after summing."), decision(3, kind="report", task="fix-rounding", outcome="done", text="Rounded once, after summing."))
        self.send("Have the rounding fixed.")

        code, said = self.run_cli("campaign", "status", "work")
        self.assertIn("1 reading of SysQ waits for you: hammer request list work", said)
        self.assertIn("Requests hammer cannot read by its rules: read by SysQ, and every reading waits for you   (hammer campaign decisions work off | suggest | apply)", said)
        code, said = self.run_cli("request", "list", "work")
        self.assertIn("Campaign work: 1 request waits for you", said)
        self.assertIn("request 2 from impl-a, turn 1: a report on a task: task fix-rounding: done", said)
        self.assertIn("SysQ read it so, and it waits for you: hammer request apply work 2   or: hammer request keep work 2", said)
        self.assertIn(f"as written, hammer could not read it: {WRONG_REASON}", said)
        code, said = self.run_cli("request", "show", "work", "2")
        self.assertIn("As impl-a wrote it:\n\n```hammer-request\nkind: report\ntask: fix-rounding\nresult: done", said)
        listed = json.loads(self.run_cli("request", "list", "work", "--json")[1])
        self.assertEqual(([item["number"] for item in listed["suggested"]], listed["decisions"]), ([2], "suggest"))

        code, said = self.run_cli("request", "keep", "work", "2")
        self.assertEqual((code, said.splitlines()[0]), (0, "Kept request 2 as it was written. It is refused, and impl-a is told why in its next turn."))
        self.run_engine()
        code, said = self.run_cli("request", "apply", "work", "3")
        self.assertEqual((code, said.splitlines()[0]), (0, "Applied request 3 as SysQ read it, a report on a task: task fix-rounding is done, and lead was told."))
        code, said = self.run_cli("request", "show", "work", "3")
        self.assertIn("Done: task fix-rounding is done, and lead was told\n    as SysQ read it in its turn 2, and you applied it: The header was named wrongly.", said)
        code, said = self.run_cli("campaign", "status", "work")
        self.assertIn("  sys-q: idle, SysQ, hammer's own agent, 2 turns\n", said)
        code, said = self.run_cli("request", "show", "work", "2")
        self.assertIn("SysQ read it as a report on a task (task fix-rounding, outcome done), which was set aside.", said)
        code, said = self.run_cli("request", "apply", "work", "3")
        self.assertEqual(code, 1)
        self.assertIn("request 3 holds no reading by SysQ that waits for you: it is done", said)
        # The operator cannot send it input from the terminal, and is told what to do instead.
        code, said = self.run_cli("agent", "send", "work", "sys-q", "Read this.")
        self.assertEqual(code, 1)
        self.assertIn("SysQ is hammer's own agent and takes its input from hammer alone", said)
        self.assertIn('hammer agent note work sys-q "..."', said)
        code, said = self.run_cli("agent", "add", "work", "sys-q", "--role", "troubleshooter")
        self.assertEqual(code, 1)
        self.assertIn("the name sys-q is kept for hammer's own agent", said)

    def test_the_page_is_told_of_sysq_and_its_buttons_are_the_commands(self):
        store.change_campaign(self.campaign, decisions="suggest")
        self.worker()
        self.script("lead", block("assign", "Round once, after summing.", task="fix-rounding", to="impl-a"))
        self.script("impl-a", WRONG_HEADER)
        self.script("sys-q", decision(2, kind="report", task="fix-rounding", outcome="done", text="Rounded once, after summing."))
        self.send("Have the rounding fixed.")

        state = view.state(self.campaign)

        self.assertEqual((state["system"], state["system_title"]), ("sys-q", "SysQ"))
        self.assertEqual([(agent["name"], agent["system"]) for agent in state["agents"]], [("impl-a", False), ("lead", False), ("sys-q", True)])
        self.assertEqual([role["role"] for role in state["roles"]], list(store.AGENT_ROLES))
        found = state["requests"]
        self.assertEqual(([item["number"] for item in found["suggested"]], found["decisions"], found["stamp"]), ([2], "suggest", "0/1/0/0/0/1/0"))
        card = view.turn(self.campaign, "impl-a", 1)["requests"][0]
        self.assertEqual((card["state"], card["line"], card["interpreted"]["turn"], card["written"].splitlines()[3]), ("suggested", "task fix-rounding: done", 1, "result: done"))
        self.assertIn("apply", view.REQUEST_ACTIONS)
        self.assertIn("keep", view.REQUEST_ACTIONS)
        viewer = view.Viewer(self.campaign).start()
        self.addCleanup(viewer.close)
        base = f"http://127.0.0.1:{viewer.port}"

        def post(body, token=viewer.token):
            asked = urllib.request.Request(
                base + "/api/action", data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json", "Origin": base, **({view.TOKEN_HEADER: token} if token else {})}
            )
            try:
                with urllib.request.urlopen(asked, timeout=10) as response:
                    return response.status, json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as error:
                return error.code, json.loads(error.read().decode("utf-8"))

        self.assertEqual(post({"action": "apply", "request": 2}, token=None)[0], 403)
        self.assertEqual(post({"action": "apply", "request": 2}), (200, {"message": "Applied request 2 as SysQ read it, a report on a task: task fix-rounding is done, and lead was told."}))
        status, answer = post({"action": "keep", "request": 2})
        self.assertEqual(status, 400, answer)
        self.assertIn("request 2 holds no reading by SysQ that waits for you: it is done", answer["error"])
        status, answer = post({"action": "send", "agent": "sys-q", "text": "Read this."})
        self.assertEqual(status, 400, answer)
        self.assertIn("takes its input from hammer alone", answer["error"])
        # Nothing the page can send changes whether SysQ is asked.
        status, answer = post({"action": "decisions", "agent": "lead", "text": "off"})
        self.assertEqual(status, 400, answer)
        self.assertEqual(store.open_campaign(self.home, "work").decisions, "suggest")
        page = (Path(view.__file__).parent / "pages" / "view.html").read_text(encoding="utf-8")
        for words in ("Apply: treat it as ", "Keep as written", "hammer request apply ", "hammer request keep ", "campaign decisions NAME suggest"):
            self.assertIn(words, page)


class NumberTests(RequestCase):
    """A number an agent writes is one only in plain digits; anything else is a fault of form and stops no engine."""

    def test_a_question_number_that_is_not_in_plain_digits_is_refused_and_not_an_error(self):
        self.worker()
        self.script("lead", block("ask", "Which file holds the totals?", to="impl-a"))
        self.script("impl-a", block("answer", "orders/totals.py", question="\u00b2"))

        self.send("Ask impl-a where the totals are.")

        request = self.request(2)
        self.assertEqual((request["state"], request["reason"]), ("refused", "the header question is '\u00b2'; it must be the number of the request that asked you"))

    def test_an_answer_of_sysq_numbered_in_other_digits_is_no_answer(self):
        store.change_campaign(self.campaign, decisions="apply")
        self.worker()
        self.script("lead", block("assign", "Round once, after summing.", task="fix-rounding", to="impl-a"))
        self.script("impl-a", WRONG_HEADER)
        self.script("sys-q", decision("\u00b2", kind="report", task="fix-rounding", outcome="done", text="Rounded once, after summing."))

        self.send("Have the rounding fixed.")

        request = self.request(2)
        self.assertEqual((request["state"], request["reason"]), ("refused", WRONG_REASON))
        self.assertEqual(request["interpreted"]["why"], "SysQ gave no answer for it")


class OwedTwiceTests(RequestCase):
    def test_a_turn_read_again_after_its_reminder_is_not_taken_for_a_second_silence(self):
        self.worker()
        self.script("lead", block("assign", "Look at the totals.", task="look", to="impl-a"))
        store.queue(self.campaign, "lead", "Have the totals looked at.")
        stand_in.make_engine(self.campaign, self.state, only=["lead", "impl-a"]).run(until=lambda: store.read_agent(self.campaign, "impl-a")["turns"] == 1 and store.read_agent(self.campaign, "impl-a")["status"] == "idle")
        self.assertEqual((self.task("look")["state"], self.task("look")["reminded"]), ("open", 1))

        # As after an engine that stopped before it had noted that the turn was read.
        (store.turn_directory(self.campaign, "impl-a", 1) / "requests.json").unlink()
        requests.take(self.campaign, "impl-a", 1, engine.read_result(self.campaign, "impl-a", 1))

        self.assertEqual((self.task("look")["state"], self.task("look")["reminded"]), ("open", 1))
        self.assertEqual(len([text for text in self.inputs("impl-a") if text.startswith("[hammer reminder, turn 1]")]), 1)


if __name__ == "__main__":
    unittest.main()
