import json
import unittest
from pathlib import Path

from hammer import launch, providers

FIXTURES = Path(__file__).parent / "fixtures"
SESSION = "b41b0f57-9007-4f5f-ad95-d7e033a2f601"


def probed(key, path=None, without=()):
    """A probed provider whose help text documents everything except the named capabilities."""
    item = providers.provider(key)
    capabilities = {name: name not in without for name in item.capabilities}
    return providers.Probe(item, path or f"/bin/{item.executable}", "version 1.2.3", (1, 2, 3), capabilities)


def copilot(path="/bin/copilot", without=()):
    return probed("copilot", path, without)


PROMPT = "Read task.md in the run records and follow it."


def request(**changes):
    values = {"prompt": PROMPT, "cwd": "/work"}
    values.update(changes)
    return launch.TurnRequest(**values)


class CopilotCommandTests(unittest.TestCase):
    def test_a_new_turn_names_its_session_and_settings(self):
        command = launch.turn_command(copilot(), request(session=SESSION, model="claude-sonnet-5.5", effort="high"))
        self.assertEqual(
            command.argv,
            (
                "/bin/copilot",
                "--prompt",
                "Read task.md in the run records and follow it.",
                "--output-format",
                "json",
                "--session-id",
                SESSION,
                "--model",
                "claude-sonnet-5.5",
                "--reasoning-effort",
                "high",
                "--no-ask-user",
            ),
        )
        self.assertEqual(command.cwd, "/work")
        self.assertEqual(command.environment, {"COPILOT_AUTO_UPDATE": "false"})

    def test_a_resumed_turn_continues_the_named_session(self):
        command = launch.turn_command(copilot(), request(session=SESSION, resume=True))
        self.assertEqual(command.argv[:3], ("/bin/copilot", "--resume", SESSION))
        self.assertNotIn("--session-id", command.argv)
        self.assertNotIn("--model", command.argv)

    def test_resuming_needs_a_session(self):
        with self.assertRaisesRegex(launch.LaunchError, "needs the session"):
            launch.turn_command(copilot(), request(resume=True))

    def test_permissions_and_directories_are_passed_when_asked(self):
        command = launch.turn_command(copilot(), request(allow_all_tools=True, add_directories=("/records", "/scratch")))
        self.assertIn("--allow-all-tools", command.argv)
        self.assertEqual([command.argv[index + 1] for index, value in enumerate(command.argv) if value == "--add-dir"], ["/records", "/scratch"])

    def test_a_new_session_identity_is_left_to_the_provider_when_it_takes_none(self):
        command = launch.turn_command(copilot(without=("session-id",)), request(session=SESSION))
        self.assertNotIn("--session-id", command.argv)

    def test_a_requested_setting_the_tool_cannot_honor_is_refused(self):
        for absent, changes in (
            ("effort", {"effort": "high"}),
            ("model", {"model": "claude-sonnet-5.5"}),
            ("allow-all-tools", {"allow_all_tools": True}),
            ("add-directory", {"add_directories": ("/records",)}),
        ):
            with self.subTest(absent=absent), self.assertRaisesRegex(launch.LaunchError, f"does not document {absent}"):
                launch.turn_command(copilot(without=(absent,)), request(**changes))

    def test_a_provider_missing_a_required_capability_is_refused(self):
        with self.assertRaisesRegex(launch.LaunchError, "does not document: resume"):
            launch.turn_command(copilot(without=("resume",)), request())

    def test_an_absent_provider_is_refused(self):
        with self.assertRaisesRegex(launch.LaunchError, "not installed"):
            launch.turn_command(providers.Probe(providers.provider("copilot")), request())

    def test_a_tool_that_did_not_answer_its_probe_is_refused_as_doctor_refuses_it(self):
        item = providers.provider("copilot")
        failed = providers.Probe(item, "/bin/copilot", None, None, {name: True for name in item.capabilities}, ("--help exited with status 1",))
        self.assertFalse(failed.ready)
        with self.assertRaisesRegex(launch.LaunchError, "did not answer when asked about itself: --help exited with status 1"):
            launch.turn_command(failed, request())

    def test_every_known_provider_has_a_command_builder_and_an_output_reader(self):
        for item in providers.PROVIDERS:
            with self.subTest(provider=item.key):
                self.assertTrue(launch.implemented(item.key))
                command = launch.turn_command(probed(item.key), request(model="model-a"))
                self.assertEqual(command.argv[0], f"/bin/{item.executable}")
                self.assertIn(PROMPT, command.argv)
                self.assertEqual(launch.read_turn(item.key, ""), launch.TurnResult())
        self.assertFalse(launch.implemented("something-else"))
        self.assertFalse(launch.implemented(None))


class OtherProviderCommandTests(unittest.TestCase):
    """Each tool spells a new turn, a resumed turn and the shared settings its own way."""

    settings = {"model": "model-x", "effort": "high", "allow_all_tools": True, "add_directories": ("/records",)}

    def argv(self, key, without=(), **changes):
        return launch.turn_command(probed(key, without=without), request(**changes)).argv

    def test_claude(self):
        self.assertEqual(
            self.argv("claude", session=SESSION, **self.settings),
            ("/bin/claude", "--print", PROMPT, "--output-format", "stream-json", "--verbose", "--session-id", SESSION)
            + ("--model", "model-x", "--effort", "high", "--permission-mode", "bypassPermissions", "--add-dir", "/records"),
        )
        self.assertEqual(
            self.argv("claude", session=SESSION, resume=True),
            ("/bin/claude", "--print", PROMPT, "--output-format", "stream-json", "--verbose", "--resume", SESSION),
        )

    def test_codex(self):
        self.assertEqual(
            self.argv("codex", session=SESSION, **self.settings),
            ("/bin/codex", "exec", "--json", "--skip-git-repo-check", "--cd", "/work", "--model", "model-x", "--effort", "high")
            + ("--dangerously-bypass-approvals-and-sandbox", "--add-dir", "/records", PROMPT),
        )
        self.assertEqual(
            self.argv("codex", session=SESSION, resume=True, model="model-x"),
            ("/bin/codex", "exec", "resume", "--json", "--skip-git-repo-check", "--model", "model-x", SESSION, PROMPT),
        )

    def test_codex_resume_is_judged_by_the_resume_subcommands_own_options(self):
        with self.assertRaisesRegex(launch.LaunchError, "does not document resume/add-directory"):
            self.argv("codex", without=("resume/add-directory",), session=SESSION, resume=True, add_directories=("/records",))
        self.assertIn("--add-dir", self.argv("codex", without=("resume/add-directory",), add_directories=("/records",)))

    def test_antigravity(self):
        self.assertEqual(
            self.argv("antigravity", session=SESSION, **self.settings),
            ("/bin/agy", "--print", PROMPT, "--output-format", "stream-json", "--model", "model-x", "--effort", "high")
            + ("--dangerously-skip-permissions", "--add-dir", "/records"),
        )
        self.assertEqual(
            self.argv("antigravity", session=SESSION, resume=True),
            ("/bin/agy", "--conversation", SESSION, "--print", PROMPT, "--output-format", "stream-json"),
        )

    def test_grok(self):
        # A headless Grok turn refuses another directory, so hammer never counts one as documented for it.
        self.assertFalse(launch.documented(probed("grok"), "add-directory"))
        with self.assertRaisesRegex(launch.LaunchError, "does not document add-directory"):
            self.argv("grok", session=SESSION, **self.settings)
        self.assertEqual(
            self.argv("grok", session=SESSION, **{**self.settings, "add_directories": ()}),
            ("/bin/grok", "--single", PROMPT, "--output-format", "streaming-json", "--session-id", SESSION, "--model", "model-x")
            + ("--reasoning-effort", "high", "--always-approve"),
        )
        self.assertEqual(
            self.argv("grok", session=SESSION, resume=True),
            ("/bin/grok", "--single", PROMPT, "--output-format", "streaming-json", f"--resume={SESSION}"),
        )

    def test_a_requested_setting_any_tool_cannot_honor_is_refused(self):
        for key, absent, changes in (
            ("claude", "permission-mode", {"allow_all_tools": True}),
            ("codex", "approve-all", {"allow_all_tools": True}),
            ("codex", "effort", {"effort": "high"}),
            ("antigravity", "model", {"model": "model-x"}),
            ("grok", "effort", {"effort": "high"}),
        ):
            with self.subTest(provider=key, absent=absent), self.assertRaisesRegex(launch.LaunchError, f"does not document {absent}"):
                self.argv(key, without=(absent,), **changes)


class PromptTests(unittest.TestCase):
    def test_prompts_that_are_not_short_single_line_pointers_are_refused(self):
        for prompt, reason in (
            ("  ", "empty"),
            ("x" * (launch.PROMPT_LIMIT + 1), "longer than"),
            ("first line\nsecond line", "line break"),
            ("--help me", "starts with a hyphen"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(launch.LaunchError, reason):
                launch.turn_command(copilot(), request(prompt=prompt))

    def test_a_windows_command_shim_refuses_characters_it_would_reparse(self):
        shim = copilot(path=r"C:\tools\copilot.CMD")
        with self.assertRaisesRegex(launch.LaunchError, "command shim"):
            launch.turn_command(shim, request(prompt='Read "task.md" & follow it'))
        launch.turn_command(shim, request(prompt="Read task.md and follow it."))
        launch.turn_command(copilot(), request(prompt='Read "task.md" & follow it'))

    def test_every_argument_is_held_to_what_a_command_can_carry_not_only_the_prompt(self):
        shim = copilot(path=r"C:\tools\copilot.cmd")
        for changes in ({"model": "model&calc"}, {"effort": "high|low"}, {"session": "50%done"}, {"add_directories": (r"C:\work\this & that",)}):
            with self.subTest(changes=changes), self.assertRaisesRegex(launch.LaunchError, "command shim re-parses"):
                launch.turn_command(shim, request(**changes))
        # Spaces and ordinary punctuation in a Windows path are carried as they are.
        command = launch.turn_command(shim, request(add_directories=(r"C:\Program Files (x86)\work, v2\records",)))
        self.assertIn(r"C:\Program Files (x86)\work, v2\records", command.argv)
        for changes in ({"model": "model\0a"}, {"model": "model\na"}, {"add_directories": ("/records\x07",)}):
            with self.subTest(changes=changes), self.assertRaisesRegex(launch.LaunchError, "line break or control character"):
                launch.turn_command(copilot(), request(**changes))


class CopilotOutputTests(unittest.TestCase):
    def read(self, name):
        return launch.read_turn("copilot", (FIXTURES / name).read_text(encoding="utf-8"))

    def test_a_new_turn_reports_its_session_reply_model_and_version(self):
        result = self.read("copilot-1.0.125-new-turn.jsonl")
        self.assertEqual(result, launch.TurnResult(SESSION, "ready", "claude-sonnet-5.5", "1.0.125", 0, ()))

    def test_a_resumed_turn_keeps_the_session(self):
        result = self.read("copilot-1.0.125-resumed-turn.jsonl")
        self.assertEqual((result.session, result.reply, result.exit_code), (SESSION, "ready", 0))
        self.assertIsNone(result.provider_version)

    def test_only_the_sessions_own_last_message_is_the_reply(self):
        output = "\n".join(
            (
                "a line that is not JSON",
                '{"type": "assistant.message", "data": {"content": "first", "model": "model-a"}}',
                '{"type": "assistant.message", "data": {"content": "final", "model": "model-b"}}',
                '{"type": "assistant.message", "agentId": "explore-1", "data": {"content": "subagent", "model": "model-c"}}',
                '{"type": "assistant.message", "data": {"content": "", "model": "model-d"}}',
                '{"type": "session.error", "data": {"message": "rate limited"}}',
                '{"type": "result", "sessionId": "s-1", "exitCode": 1}',
                '{"type": "result", "sessionId"',
            )
        )
        result = launch.read_turn("copilot", output)
        self.assertEqual(result, launch.TurnResult("s-1", "final", "model-b", None, 1, ("rate limited",)))

    def test_output_without_a_result_has_no_exit_code(self):
        self.assertEqual(launch.read_turn("copilot", ""), launch.TurnResult())

    def test_a_result_whose_status_is_not_a_number_is_not_a_success(self):
        for value in ("false", "true", "null", '"0"', "0.0"):
            with self.subTest(value=value):
                self.assertIsNone(launch.read_turn("copilot", '{"type": "result", "sessionId": "s-1", "exitCode": %s}' % value).exit_code)
        self.assertEqual(launch.read_turn("copilot", '{"type": "result", "sessionId": "s-1", "exitCode": 0}').exit_code, 0)

    def test_each_compaction_the_tool_reports_is_counted(self):
        output = "\n".join(
            (
                '{"type": "session.compaction_start", "data": {}}',
                '{"type": "session.compaction_complete", "data": {}}',
                '{"type": "assistant.message", "data": {"content": "done", "model": "model-a"}}',
                '{"type": "session.compaction_complete", "data": {}}',
                '{"type": "result", "sessionId": "s-1", "exitCode": 0}',
            )
        )
        self.assertEqual(launch.read_turn("copilot", output).compactions, 2)
        self.assertEqual(launch.read_turn("copilot", '{"type": "result", "sessionId": "s-1", "exitCode": 0}').compactions, 0)

    def test_reading_is_refused_for_an_unknown_provider(self):
        with self.assertRaisesRegex(launch.LaunchError, "not implemented for something-else"):
            launch.read_turn("something-else", "")


class OtherProviderOutputTests(unittest.TestCase):
    def read(self, key, name):
        return launch.read_turn(key, (FIXTURES / name).read_text(encoding="utf-8"))

    def test_claude_reports_its_session_reply_model_and_version(self):
        session = "54dcb4e4-30dd-4a3c-90b9-d91f1d3941e1"
        self.assertEqual(self.read("claude", "claude-2.1.358-new-turn.jsonl"), launch.TurnResult(session, "stored", "claude-fable-5-2", "2.1.358", 0, ()))

    def test_a_failed_claude_turn_reports_its_error_and_keeps_the_last_message(self):
        output = "\n".join(
            (
                '{"type": "assistant", "session_id": "s-1", "parent_tool_use_id": "tool-1", "message": {"content": [{"type": "text", "text": "subagent"}]}}',
                '{"type": "assistant", "session_id": "s-1", "parent_tool_use_id": null, "message": {"content": [{"type": "text", "text": "partial"}]}}',
                '{"type": "result", "session_id": "s-1", "subtype": "error_during_execution", "is_error": true, "result": "credit balance is too low"}',
            )
        )
        self.assertEqual(launch.read_turn("claude", output), launch.TurnResult("s-1", "partial", None, None, 1, ("credit balance is too low",)))

    def test_a_claude_result_that_does_not_say_whether_it_failed_is_not_a_success(self):
        for record in ('{"type": "result", "session_id": "s-1"}', '{"type": "result", "session_id": "s-1", "is_error": "false", "result": "done"}'):
            with self.subTest(record=record):
                result = launch.read_turn("claude", record)
                self.assertEqual((result.session, result.exit_code), ("s-1", None))
                self.assertEqual(result.errors, ("the result record does not say whether the turn failed",))
        self.assertEqual(launch.read_turn("claude", '{"type": "result", "session_id": "s-1", "is_error": false, "result": "done"}').exit_code, 0)

    def test_claude_compaction_boundaries_are_counted(self):
        output = "\n".join(
            (
                '{"type": "system", "subtype": "init", "session_id": "s-1", "model": "model-a"}',
                '{"type": "system", "subtype": "compact_boundary", "session_id": "s-1"}',
                '{"type": "result", "session_id": "s-1", "is_error": false, "result": "done"}',
            )
        )
        self.assertEqual(launch.read_turn("claude", output).compactions, 1)

    def test_a_reply_holding_characters_that_look_like_line_ends_is_read_whole(self):
        for separator in ("\u2028", "\u2029", "\x85"):
            with self.subTest(separator=repr(separator)):
                reply = f"first{separator}second"
                output = (
                    '{"type": "thread.started", "thread_id": "t-1"}\r\n'
                    '{"type": "item.completed", "item": {"type": "agent_message", "text": "%s"}}\r\n'
                    '{"type": "turn.completed"}\n' % reply
                )
                self.assertEqual(launch.read_turn("codex", output), launch.TurnResult("t-1", reply, None, None, 0, ()))
        escaped = '{"type": "item.completed", "item": {"type": "agent_message", "text": "one\\ntwo"}}\n{"type": "turn.completed"}'
        self.assertEqual(launch.read_turn("codex", escaped).reply, "one\ntwo")

    def test_codex_reports_its_thread_and_reply_but_no_model(self):
        thread = "01a2cd6a-0e28-7b22-a7d6-cdd773269344"
        self.assertEqual(self.read("codex", "codex-0.180.0-new-turn.jsonl"), launch.TurnResult(thread, "stored", None, None, 0, ()))
        self.assertEqual(self.read("codex", "codex-0.180.0-resumed-turn.jsonl"), launch.TurnResult(thread, "heron", None, None, 0, ()))

    def test_a_failed_codex_turn_reports_its_error_once(self):
        result = self.read("codex", "codex-0.180.0-failed-turn.jsonl")
        self.assertEqual((result.reply, result.exit_code), (None, 1))
        self.assertEqual(result.errors, ("The 'no-such-model-xyz' model is not supported when using Codex with a ChatGPT account.",))

    def test_antigravity_reports_its_conversation_and_reply_but_no_model(self):
        conversation = "d5f856af-97e9-4bdf-b8cf-fc72e5a1f94e"
        self.assertEqual(self.read("antigravity", "antigravity-1.6.5-new-turn.jsonl"), launch.TurnResult(conversation, "stored", None, None, 0, ()))

    def test_a_failed_antigravity_turn_reports_its_error(self):
        output = '{"event": "result", "result": {"conversation_id": "", "status": "ERROR", "response": "", "error": "invalid model selection"}}'
        self.assertEqual(launch.read_turn("antigravity", output), launch.TurnResult(None, None, None, None, 1, ("invalid model selection",)))

    def test_a_refused_grok_turn_reports_its_error(self):
        result = self.read("grok", "grok-1.0.122-refused-turn.jsonl")
        self.assertEqual((result.session, result.reply, result.exit_code), (None, None, 1))
        self.assertIn("usage balance exhausted", result.errors[0])

    def test_a_session_that_is_not_text_is_no_session(self):
        # A record may hold anything. A number where the session's name belongs must not reach the agent's record.
        lines = ['{"type": "thread.started", "thread_id": 12345}', '{"type": "item.completed", "item": {"type": "agent_message", "text": "ok"}}', '{"type": "turn.completed"}']
        found = launch.read_turn("codex", "\n".join(lines))
        self.assertEqual((found.session, found.reply, found.exit_code), (None, "ok", 0))
        lines[0] = '{"type": "thread.started", "thread_id": ["a", "b"]}'
        self.assertIsNone(launch.read_turn("codex", "\n".join(lines)).session)
        lines[0] = '{"type": "thread.started", "thread_id": "0198-abc"}'
        self.assertEqual(launch.read_turn("codex", "\n".join(lines)).session, "0198-abc")

    def test_a_grok_turn_reports_its_session_and_reply_and_no_model(self):
        # Recorded on 1.0.122, with paths, identifiers and signatures replaced. The turn asked for the model
        # grok-4.7; the usage record names what it was billed under, which is not a name to compare with it.
        result = self.read("grok", "grok-1.0.122-new-turn.jsonl")
        self.assertEqual(result, launch.TurnResult("01a2ce51-0000-7000-8000-000000000001", "persimmon", None, None, 0, ()))

    def test_a_grok_turn_given_up_for_want_of_an_approval_is_not_a_finished_turn(self):
        # Recorded on 1.0.122, with paths, identifiers, signatures and the tool's name replaced. The process
        # exited with status 0 and printed no error: only the stop reason says the turn was given up.
        result = self.read("grok", "grok-1.0.122-cancelled-turn.jsonl")
        self.assertEqual(
            result,
            launch.TurnResult(
                "01a2ce51-0000-7000-8000-000000000002",
                "I'll read the brief.",
                None,
                None,
                1,
                ("the tool ended the turn before it was finished, with the stop reason cancelled",),
            ),
        )
        unreadable = "the tool ended the turn before it was finished and gave no stop reason that can be read"
        for reason, said in (
            ("max_tokens", "the tool ended the turn before it was finished, with the stop reason max_tokens"),
            ("refusal", "the tool ended the turn before it was finished, with the stop reason refusal"),
            ("", unreadable),
            ("  ", unreadable),
            (7, unreadable),
        ):
            with self.subTest(reason=reason):
                ended = launch.read_turn("grok", json.dumps({"type": "end", "stopReason": reason, "sessionId": "abc123"}))
                self.assertEqual(ended, launch.TurnResult("abc123", None, None, None, 1, (said,)))
        # An end that names no stop reason is read as before: only what was observed is judged.
        self.assertEqual(launch.read_turn("grok", '{"type": "end", "sessionId": "abc123"}'), launch.TurnResult("abc123", None, None, None, 0, ()))

    def test_grok_messages_are_set_apart_and_their_pieces_keep_their_spaces(self):
        # Grok 1.0.122 prints a message in small pieces, a leading space in the piece that
        # needs one, and prints other records between one message and the next.
        output = "\n".join(
            json.dumps(record)
            for record in (
                {"type": "text", "data": "I"},
                {"type": "text", "data": "'ll"},
                {"type": "text", "data": " read"},
                {"type": "text", "data": " the brief."},
                {"type": "usage", "usage": {}},
                {"type": "tool_call", "toolCallId": "call_1", "toolName": "read_file"},
                {"type": "tool_call_update", "toolCallId": "call_1", "status": "completed"},
                {"type": "text", "data": "\n"},
                {"type": "thought", "data": "Thinking"},
                {"type": "text", "data": "It asks"},
                {"type": "text", "data": " for a summary.\n\nHere"},
                {"type": "text", "data": " it is. "},
                {"type": "end", "stopReason": "end_turn", "sessionId": "abc123"},
            )
        )
        reply = "I'll read the brief.\n\nIt asks for a summary.\n\nHere it is."
        self.assertEqual(launch.read_turn("grok", output), launch.TurnResult("abc123", reply, None, None, 0, ()))

    def test_grok_output_as_its_headless_guide_documents_it(self):
        # These lines follow the streaming-json examples in Grok's own headless-mode guide.
        output = "\n".join(
            (
                '{"type": "thought", "data": "Analyzing"}',
                '{"type": "text", "data": "Here is "}',
                '{"type": "text", "data": "a summary"}',
                '{"type": "end", "stopReason": "end_turn", "sessionId": "abc123", "modelUsage": {"grok-4.6": {"modelCalls": 2}}}',
            )
        )
        self.assertEqual(launch.read_turn("grok", output), launch.TurnResult("abc123", "Here is a summary", None, None, 0, ()))
        stopped = '{"type": "end", "sessionId": "abc123", "error": "stopped by a hook", "modelUsage": {"a": {}, "b": {}}}'
        self.assertEqual(launch.read_turn("grok", stopped), launch.TurnResult("abc123", None, None, None, 1, ("stopped by a hook",)))


if __name__ == "__main__":
    unittest.main()
