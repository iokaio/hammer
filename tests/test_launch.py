import unittest
from pathlib import Path

from hammer import launch, providers

FIXTURES = Path(__file__).parent / "fixtures"
SESSION = "b41b0f57-9007-4f5f-ad95-d7e033a2f601"


def copilot(path="/bin/copilot", without=()):
    """A probed Copilot whose help text documents everything except the named capabilities."""
    item = providers.provider("copilot")
    capabilities = {name: name not in without for name in item.capabilities}
    return providers.Probe(item, path, "GitHub Copilot CLI 1.0.125.", (1, 0, 125), capabilities)


def request(**changes):
    values = {"prompt": "Read task.md in the run records and follow it.", "cwd": "/work"}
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

    def test_providers_without_a_builder_are_refused_by_name(self):
        item = providers.provider("codex")
        probe = providers.Probe(item, "/bin/codex", "codex-cli 0.180.0", (0, 180, 0), {name: True for name in item.capabilities})
        with self.assertRaisesRegex(launch.LaunchError, "not implemented for Codex"):
            launch.turn_command(probe, request())
        self.assertFalse(launch.implemented("codex"))
        self.assertTrue(launch.implemented("copilot"))


class PromptTests(unittest.TestCase):
    def test_prompts_that_are_not_short_single_line_pointers_are_refused(self):
        for prompt, reason in (
            ("  ", "empty"),
            ("x" * (launch.PROMPT_LIMIT + 1), "longer than"),
            ("first line\nsecond line", "line break"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(launch.LaunchError, reason):
                launch.turn_command(copilot(), request(prompt=prompt))

    def test_a_windows_command_shim_refuses_characters_it_would_reparse(self):
        shim = copilot(path=r"C:\tools\copilot.CMD")
        with self.assertRaisesRegex(launch.LaunchError, "command shim"):
            launch.turn_command(shim, request(prompt='Read "task.md" & follow it'))
        launch.turn_command(shim, request(prompt="Read task.md and follow it."))
        launch.turn_command(copilot(), request(prompt='Read "task.md" & follow it'))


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

    def test_reading_is_refused_for_providers_without_a_reader(self):
        with self.assertRaisesRegex(launch.LaunchError, "not implemented for codex"):
            launch.read_turn("codex", "")


if __name__ == "__main__":
    unittest.main()
