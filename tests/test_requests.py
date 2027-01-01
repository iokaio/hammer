import json
import tempfile
import unittest
from unittest import mock
import urllib.error
import urllib.request
from pathlib import Path

import stand_in

from hammer import cli, engine, requests, skills, store, view

CONFIG = '[defaults]\nprovider = "copilot"\n\n[models]\ncopilot = "model-a"\ncodex = "model-c"\n'


def block(kind, text="", fence="```", **headers):
    """Return a request block as an agent would write it."""
    lines = [f"{fence}hammer-request", f"kind: {kind}", *(f"{key}: {value}" for key, value in headers.items())]
    return "\n".join([*lines, "", text, fence] if text else [*lines, fence])


def says(*parts):
    """Return input that makes the stand-in reply with these parts, word for word."""
    return "reply:\n" + "\n\n".join(parts)


class ReadingTests(unittest.TestCase):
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
                "needs one of the headers to, naming an agent, and pair, naming a pair set",
                "needs one of the headers to, naming an agent, and pair, naming a pair set",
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

    def test_a_pair_set_needs_one_writer_and_one_reviewer(self):
        self.worker("write-two", "peer-writer")
        self.send(says(block("assign", "Do it.", task="fix-a", pair="default"), block("assign", "Do it.", task="fix-b", pair="second")))
        self.assertIn("pair set default has 2 writers: write, write-two; a pair needs exactly one writer and one reviewer", self.request(1)["reason"])
        self.assertIn("pair set second has no writer", self.request(2)["reason"])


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
        self.assertIs(state["allow_all_tools"], False)
        store.change_campaign(self.campaign, allow_all_tools=True)
        # The setting is read again each time: a command may have changed it since the page was opened.
        self.assertIs(view.state(self.campaign)["allow_all_tools"], True)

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
        self.send(says(block("add-agent", name="impl-a", role="peer-writer")))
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
        # Nothing the page can send changes what tools may do or how many messages may pass.
        for action in ("allow-tools", "limit"):
            with self.subTest(action=action):
                status, answer = post({"action": action, "agent": "lead", "text": "on"})
                self.assertEqual(status, 400, answer)
                self.assertIn("unknown action", answer["error"])
        self.assertIs(store.open_campaign(self.home, "work").allow_all_tools, False)


if __name__ == "__main__":
    unittest.main()
