import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import stand_in

from hammer import cli, engine, records, store, view

FIXTURES = Path(__file__).parent / "fixtures"


def wait_until(condition, seconds=20):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return False


class ViewCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.home, self.state, self.workspace = root / "home", root / "state", root / "workspace"
        for directory in (self.home, self.state, self.workspace):
            directory.mkdir()
        (self.home / "config.toml").write_text(stand_in.PROFILES, encoding="utf-8")
        self.campaign = store.create_campaign(self.home, "work", self.workspace)
        store.add_agent(self.campaign, "alpha", "main")

    def run_engine(self, report=None):
        return stand_in.make_engine(self.campaign, self.state, report).run()

    def send_and_run(self, text, name="alpha"):
        store.queue(self.campaign, name, text)
        return self.run_engine()


class ServerCase(ViewCase):
    def setUp(self):
        super().setUp()
        self.viewer = view.Viewer(self.campaign).start()
        self.addCleanup(self.viewer.close)
        self.base = f"http://127.0.0.1:{self.viewer.port}"

    def request(self, path, body=None, token=True, headers=None):
        """Return (status, content type, decoded body) of one request to the viewer."""
        sent = {view.TOKEN_HEADER: self.viewer.token} if token else {}
        if body is not None:
            sent.update({"Content-Type": "application/json", "Origin": self.base})
        sent.update(headers or {})
        data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode("utf-8"))
        asked = urllib.request.Request(self.base + path, data=data, headers={key: value for key, value in sent.items() if value is not None})
        try:
            with urllib.request.urlopen(asked, timeout=10) as response:
                status, kind, text = response.status, response.headers.get("Content-Type"), response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            status, kind, text = error.code, error.headers.get("Content-Type"), error.read().decode("utf-8")
        return status, kind, json.loads(text) if kind and kind.startswith("application/json") else text

    def get(self, path):
        status, _kind, answer = self.request(path)
        self.assertEqual(status, 200, answer)
        return answer

    def action(self, action, agent="alpha", text=""):
        return self.request("/api/action", {"action": action, "agent": agent, "text": text})


class PageTests(ServerCase):
    def test_the_page_is_one_file_that_loads_nothing_from_anywhere_else(self):
        status, kind, page = self.request("/", token=False)
        self.assertEqual((status, kind), (200, "text/html; charset=utf-8"))
        self.assertNotRegex(page, r"https?://|<link\b|\bsrc\s*=|@import|url\(")
        self.assertNotIn("__NONCE__", page)
        self.assertNotIn(self.viewer.token, page)

    def test_the_browser_is_told_to_run_only_the_pages_own_script_and_to_contact_only_this_server(self):
        with urllib.request.urlopen(self.base + "/", timeout=10) as response:
            policy = response.headers["Content-Security-Policy"]
            page = response.read().decode("utf-8")
            self.assertEqual(response.headers["X-Frame-Options"], "DENY")
            self.assertEqual(response.headers["Cache-Control"], "no-store")
        nonce = re.search(r"script-src 'nonce-([^']+)'", policy).group(1)
        self.assertIn("default-src 'none'", policy)
        self.assertIn("connect-src 'self'", policy)
        self.assertNotIn("unsafe", policy)
        self.assertEqual(page.count(f'nonce="{nonce}"'), 2)
        self.assertEqual(len(re.findall(r"<script\b", page)), 1)
        self.assertEqual(len(re.findall(r"<style\b", page)), 1)
        self.assertNotRegex(page, r"\sstyle=|\son[a-z]+=|innerHTML|document\.write|eval\(")

    def test_the_address_carries_the_token_where_a_browser_never_sends_it(self):
        self.assertEqual(self.viewer.url, f"{self.base}/#{self.viewer.token}")
        self.assertGreaterEqual(len(self.viewer.token), 32)
        another = view.Viewer(self.campaign)
        self.addCleanup(another.close)
        self.assertNotEqual(another.token, self.viewer.token)


class ProtectionTests(ServerCase):
    def test_data_is_refused_without_the_token(self):
        for path in ("/api/state", "/api/agent?name=alpha", "/api/turn?name=alpha&turn=1", "/api/output?name=alpha&turn=1&offset=0"):
            for headers in ({}, {view.TOKEN_HEADER: "wrong"}, {view.TOKEN_HEADER: self.viewer.token[:-1]}):
                with self.subTest(path=path, headers=headers):
                    status, _kind, answer = self.request(path, token=False, headers=headers)
                    self.assertEqual(status, 403)
                    self.assertIn("token", answer["error"])
        status, _kind, _answer = self.request(f"/api/state?token={self.viewer.token}", token=False)
        self.assertEqual(status, 403, "the token was accepted from the address, where it would be logged")

    def test_a_request_that_names_another_host_is_refused(self):
        for path in ("/", "/api/state"):
            for host in ("evil.example", f"evil.example:{self.viewer.port}", "127.0.0.1", f"127.0.0.1:{self.viewer.port + 1}"):
                with self.subTest(path=path, host=host):
                    self.assertEqual(self.request(path, headers={"Host": host})[0], 403)
        self.assertEqual(self.request("/api/state", headers={"Host": f"localhost:{self.viewer.port}"})[0], 200)

    def test_a_change_is_refused_unless_it_comes_from_the_views_own_page_as_json_with_the_token(self):
        body = {"action": "send", "agent": "alpha", "text": "hello"}
        cases = {
            "another origin": {"Origin": "http://evil.example"},
            "no origin": {"Origin": None},
            "the same host on another port": {"Origin": f"http://127.0.0.1:{self.viewer.port + 1}"},
            "no token": {view.TOKEN_HEADER: None},
            "a form": {"Content-Type": "application/x-www-form-urlencoded"},
            "plain text": {"Content-Type": "text/plain"},
        }
        for name, headers in cases.items():
            with self.subTest(case=name):
                status, _kind, answer = self.request("/api/action", body, headers=headers)
                self.assertIn(status, (403, 415), answer)
        self.assertEqual(self.request("/api/state", body)[0], 404)
        self.assertEqual(self.request("/api/action")[0], 404, "a change was accepted from a GET request")
        self.assertEqual(store.inbox(self.campaign, "alpha"), [])
        self.assertEqual(self.action("send", text="hello")[0], 200)
        self.assertEqual(store.inbox(self.campaign, "alpha"), [1])

    def test_a_request_never_reaches_a_file_by_a_path_of_its_own(self):
        secret = self.home / "config.toml"
        self.assertTrue(secret.exists())
        for path in (
            "/config.toml", "/../config.toml", "/api/../../config.toml", "/api/agent?name=../../config.toml", "/api/agent?name=..", "/api/agent?name=alpha/../alpha",
            "/api/turn?name=alpha&turn=../1", "/api/turn?name=alpha&turn=-1", "/api/output?name=alpha&turn=1&offset=-5", "/api/output?name=alpha&turn=x&offset=0",
        ):
            with self.subTest(path=path):
                status, _kind, answer = self.request(path)
                self.assertIn(status, (400, 404), answer)
                self.assertNotIn("[profiles", json.dumps(answer))
        status, _kind, answer = self.action("send", agent="../../elsewhere", text="hello")
        self.assertEqual(status, 400)
        self.assertIn("agent name", answer["error"])

    def test_a_malformed_or_oversized_change_is_refused_with_the_reason(self):
        self.assertEqual(self.request("/api/action", b"{not json")[0], 400)
        self.assertEqual(self.request("/api/action", [1, 2])[0], 400)
        self.assertEqual(self.request("/api/action", {"action": "send", "agent": "alpha", "text": 5})[0], 400)
        status, _kind, answer = self.action("explode")
        self.assertEqual(status, 400)
        self.assertIn("unknown action 'explode'", answer["error"])
        status, _kind, answer = self.action("send", text="x" * (view.BODY_LIMIT_BYTES + 1))
        self.assertEqual(status, 413)
        self.assertIn("--file", answer["error"])
        self.assertEqual(store.inbox(self.campaign, "alpha"), [])

    def test_a_browser_asking_leave_for_another_sites_request_is_never_given_it(self):
        asked = urllib.request.Request(
            self.base + "/api/state",
            method="OPTIONS",
            headers={"Origin": "http://elsewhere.example", "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "x-hammer-token"},
        )
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(asked, timeout=10)
        self.assertGreaterEqual(caught.exception.code, 400)
        self.assertEqual([name for name in caught.exception.headers if name.lower().startswith("access-control-")], [])
        caught.exception.close()
        with urllib.request.urlopen(urllib.request.Request(self.base + "/api/state", headers={view.TOKEN_HEADER: self.viewer.token}), timeout=10) as response:
            self.assertEqual([name for name in response.headers if name.lower().startswith("access-control-")], [])

    def test_the_viewer_listens_on_this_machine_only(self):
        self.assertEqual(self.viewer._server.server_address[0], "127.0.0.1")
        with self.assertRaisesRegex(store.StoreError, "could not listen on 127.0.0.1 port"):
            view.Viewer(self.campaign, self.viewer.port)


class StateTests(ServerCase):
    def test_the_state_lists_each_agent_as_the_status_command_does(self):
        store.add_agent(self.campaign, "beta", "main")
        self.send_and_run("say: one")
        self.send_and_run("stand-in: fail\nsay: two", "beta")
        store.queue(self.campaign, "alpha", "say: waiting")

        answer = self.get("/api/state")

        self.assertEqual((answer["campaign"], answer["workspace"]), ("work", str(self.workspace.resolve())))
        self.assertIsNone(answer["engine"])
        self.assertEqual(answer["limits"]["renew_after_turns"], 40)
        alpha, beta = answer["agents"]
        self.assertEqual((alpha["name"], alpha["status"], alpha["turns"], alpha["queued"], alpha["provider"], alpha["model"]), ("alpha", "queued", 1, 1, "copilot", "model-a"))
        self.assertEqual((alpha["has_session"], alpha["sessions"], alpha["session_turns"], alpha["renewal_due"]), (True, 1, 1, None))
        self.assertEqual((beta["status"], beta["blocked"]["turn"], beta["blocked"]["outcome"]), ("blocked", 1, "failed"))
        self.assertIn("the stand-in was told to fail", beta["blocked"]["reason"])

    def test_the_state_says_whether_an_engine_is_running(self):
        with engine.Lock(self.campaign):
            holder = self.get("/api/state")["engine"]
            self.assertTrue(holder["running"])
            self.assertEqual(holder["pid"], __import__("os").getpid())
        self.assertIsNone(self.get("/api/state")["engine"])

    def test_a_profile_that_can_no_longer_be_used_is_shown_not_hidden(self):
        (self.home / "config.toml").write_text("", encoding="utf-8")
        alpha = self.get("/api/state")["agents"][0]
        self.assertEqual((alpha["provider"], alpha["model"]), (None, None))
        self.assertIn("no profile named main", alpha["profile_problem"])

    def test_an_agents_turns_come_with_their_input_reply_and_what_is_queued(self):
        long = "say: " + "detail " * 300
        self.send_and_run("say: one")
        self.send_and_run(long)
        store.queue(self.campaign, "alpha", "say: waiting")
        store.note(self.campaign, "alpha", "Chose A because B.")

        answer = self.get("/api/agent?name=alpha")

        first, second = answer["turns"]
        self.assertEqual((first["number"], first["outcome"], first["input"], first["reply"]), (1, "completed", "say: one", "turn 1: say: one"))
        self.assertEqual((first["provider"], first["model"], first["resumed"], second["resumed"]), ("copilot", "model-a", False, True))
        self.assertEqual(first["session"], second["session"])
        self.assertTrue(second["input"].endswith(" ..."))
        self.assertLess(len(second["input"]), 700)
        self.assertEqual(second["input_characters"], len(long.rstrip()))
        self.assertEqual(answer["queued"], [{"number": 3, "text": "say: waiting\n"}])
        self.assertIn("Chose A because B.", answer["ledger"])

        whole = self.get("/api/turn?name=alpha&turn=2")
        self.assertEqual(whole["input"], long.rstrip())
        self.assertEqual(self.request("/api/turn?name=alpha&turn=9")[0], 400)
        self.assertEqual(self.request("/api/agent?name=nobody")[0], 400)

    def test_a_turns_output_is_read_from_where_the_page_left_off(self):
        self.send_and_run("say: one")

        first = self.get("/api/output?name=alpha&turn=1&offset=0")

        self.assertEqual([(event["kind"], event["text"]) for event in first["events"] if event["kind"] != "note"], [("says", "turn 1: say: one"), ("done", "the tool reported status 0")])
        self.assertEqual(first["outcome"], "completed")
        size = (store.turn_directory(self.campaign, "alpha", 1) / "output.jsonl").stat().st_size
        self.assertEqual(first["offset"], size)
        again = self.get(f"/api/output?name=alpha&turn=1&offset={size}")
        self.assertEqual((again["events"], again["offset"]), ([], size))

    def test_a_tool_call_made_during_a_turn_is_shown_between_what_started_it_and_the_reply(self):
        self.send_and_run("run: git status --short\nsay: one")

        shown = self.get("/api/output?name=alpha&turn=1&offset=0")

        kinds = [event["kind"] for event in shown["events"] if event["kind"] != "note"]
        self.assertEqual(kinds, ["tool", "says", "done"])
        self.assertIn("git status --short", next(event["text"] for event in shown["events"] if event["kind"] == "tool"))


class ActionTests(ServerCase):
    def test_each_button_does_what_its_command_does(self):
        status, _kind, answer = self.action("send", text="stand-in: fail\nsay: one")
        self.assertEqual((status, answer["message"]), (200, "Queued input 001 for alpha. It is delivered when the agent's next turn starts."))
        self.assertEqual(self.action("note", text="Chose A because B.")[0], 200)
        self.assertIn("Chose A because B.", store.ledger(self.campaign, "alpha").read_text(encoding="utf-8"))
        self.run_engine()
        self.assertEqual(store.read_agent(self.campaign, "alpha")["status"], "blocked")

        self.assertEqual(self.action("retry")[0], 200)
        self.assertEqual((store.status(self.campaign, store.read_agent(self.campaign, "alpha")), store.inbox(self.campaign, "alpha")), ("queued", [1]))
        self.run_engine()
        self.assertEqual(self.action("retry-fresh")[0], 200)
        self.assertTrue(store.read_agent(self.campaign, "alpha")["renew"])
        self.run_engine()
        self.assertEqual(self.action("release")[0], 200)
        self.assertEqual((store.read_agent(self.campaign, "alpha")["status"], store.inbox(self.campaign, "alpha")), ("idle", []))
        self.send_and_run("say: fine")
        self.assertEqual(self.action("renew")[0], 200)
        self.assertEqual(self.get("/api/state")["agents"][0]["renewal_due"], "a fresh session was asked for")

    def test_what_a_command_would_refuse_a_button_refuses_in_the_same_words(self):
        for action, text, message in (
            ("send", "  ", "the input is empty"),
            ("note", "", "the note is empty"),
            ("retry", "", "agent alpha is idle, not blocked"),
            ("release", "", "agent alpha is idle, not blocked"),
            ("renew", "", "agent alpha has no session to renew"),
            ("stop", "", "agent alpha is idle, not running; there is no turn to stop"),
        ):
            with self.subTest(action=action):
                status, _kind, answer = self.action(action, text=text)
                self.assertEqual((status, answer["error"]), (400, message))
        self.assertEqual(self.action("send", agent="nobody", text="x")[0], 400)

    def test_stopping_a_turn_from_the_page_ends_that_turn_only(self):
        store.add_agent(self.campaign, "beta", "main")
        store.queue(self.campaign, "alpha", "stand-in: hang")
        store.queue(self.campaign, "beta", "stand-in: pause 1\nsay: carry on")
        lines = []
        running = threading.Thread(target=lambda: self.run_engine(lines.append))
        running.start()
        try:
            self.assertTrue(wait_until((self.state / "hanging.json").exists), "the turn never started")
            status, _kind, answer = self.action("stop")
            self.assertEqual((status, answer["message"]), (200, "Asked the engine to stop turn 1 of alpha."))
        finally:
            running.join(timeout=30)
        self.assertFalse(running.is_alive(), "the engine did not end")

        alpha = store.read_agent(self.campaign, "alpha")
        self.assertEqual((alpha["status"], alpha["blocked"]["outcome"], alpha["blocked"]["reason"]), ("blocked", "interrupted", "the operator stopped this turn"))
        self.assertEqual(engine.read_result(self.campaign, "beta", 1)["outcome"], "completed")
        self.assertIn("alpha: stopping turn 1 at the operator's request", lines)
        self.assertFalse(store.stop_request(self.campaign, "alpha").exists())
        from hammer import process

        for pid in json.loads((self.state / "hanging.json").read_text(encoding="utf-8")):
            self.assertTrue(wait_until(lambda pid=pid: not process.alive(pid)), f"process {pid} is still running")
        # The stopped input is the operator's to retry, like any interrupted turn.
        self.assertEqual(self.action("retry")[0], 200)
        self.assertEqual(store.inbox(self.campaign, "alpha"), [1])

    def test_a_stop_request_left_for_a_turn_that_is_over_does_not_stop_the_next(self):
        self.send_and_run("say: one")
        store.write_state(store.stop_request(self.campaign, "alpha"), store.STOP_FORMAT, {"turn": 1, "requested": store.now()})

        self.send_and_run("say: two")

        self.assertEqual(engine.read_result(self.campaign, "alpha", 2)["outcome"], "completed")
        self.assertFalse(store.stop_request(self.campaign, "alpha").exists())


class RecordTests(unittest.TestCase):
    def events(self, provider, *lines):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "output.jsonl"
            path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
            return [(event["kind"], event["text"]) for event in records.read(provider, path)[0]]

    def test_a_recorded_turn_of_each_tool_reads_as_what_was_said_and_how_it_ended(self):
        expected = {
            "copilot-1.0.125-new-turn.jsonl": ("copilot", [("says", "ready"), ("done", "the tool reported status 0")]),
            "claude-2.1.358-new-turn.jsonl": ("claude", [("says", "stored"), ("done", "the tool reported that the turn finished")]),
            "codex-0.180.0-new-turn.jsonl": ("codex", [("says", "stored"), ("done", "the tool reported that the turn finished")]),
            "antigravity-1.6.5-new-turn.jsonl": ("antigravity", [("says", "stored"), ("done", "the tool reported that the turn finished")]),
        }
        for name, (provider, wanted) in expected.items():
            with self.subTest(fixture=name):
                events, offset = records.read(provider, FIXTURES / name)
                self.assertEqual([(event["kind"], event["text"]) for event in events if event["kind"] not in ("note", "other")], wanted)
                self.assertEqual(offset, (FIXTURES / name).stat().st_size)
        failed = records.read("codex", FIXTURES / "codex-0.180.0-failed-turn.jsonl")[0]
        self.assertEqual(failed[-1]["kind"], "failed")
        self.assertIn("is not supported", failed[-1]["text"])
        refused = records.read("grok", FIXTURES / "grok-1.0.122-refused-turn.jsonl")[0]
        self.assertTrue(any(event["kind"] in ("error", "failed") and "usage balance exhausted" in event["text"] for event in refused))

    def test_copilot_tool_calls_and_failures_are_shown_with_their_times(self):
        events = records.read
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "output.jsonl"
            path.write_text(
                "\n".join(
                    (
                        '{"type": "tool.execution_start", "timestamp": "2026-12-31T18:08:35.533Z", "data": {"toolName": "view", "arguments": {"path": "src/orders/totals.py"}}}',
                        '{"type": "tool.execution_complete", "data": {"success": true, "result": {"content": "..."}}}',
                        '{"type": "tool.execution_start", "data": {"toolName": "powershell", "arguments": {"command": "python -m unittest", "description": "Run tests"}}}',
                        '{"type": "tool.execution_complete", "data": {"success": false, "result": {"content": "Permission denied\\nand more"}}}',
                        '{"type": "assistant.message", "agentId": "explore-1", "data": {"content": "found it"}}',
                        '{"type": "session.compaction_complete", "data": {}}',
                        '{"type": "session.error", "data": {"message": "rate limited"}}',
                        '{"type": "something.new", "data": {}}',
                        '{"type": "result", "exitCode": 1}',
                    )
                )
                + "\n",
                encoding="utf-8",
            )
            found = events("copilot", path)[0]
        self.assertEqual(
            [(event["kind"], event["text"]) for event in found],
            [
                ("tool", "view src/orders/totals.py"),
                ("tool", "powershell python -m unittest"),
                ("error", "the tool call failed: Permission denied and more"),
                ("says", "[subagent] found it"),
                ("note", "the tool shortened the session's context (a compaction)"),
                ("error", "rate limited"),
                ("other", "something.new"),
                ("failed", "the tool reported status 1"),
            ],
        )
        self.assertEqual(found[0]["time"], "2026-12-31T18:08:35.533Z")
        self.assertIsNone(found[1]["time"])

    def test_codex_commands_show_what_ran_and_how_it_ended(self):
        self.assertEqual(
            self.events(
                "codex",
                '{"type": "item.started", "item": {"type": "command_execution", "command": "pwsh -Command \\"python -m unittest\\"", "status": "in_progress"}}',
                '{"type": "item.completed", "item": {"type": "command_execution", "command": "pwsh", "aggregated_output": "Ran 14 tests\\n\\nOK\\n", "exit_code": 0}}',
                '{"type": "item.completed", "item": {"type": "command_execution", "command": "pwsh", "aggregated_output": "boom", "exit_code": 2}}',
                '{"type": "item.started", "item": {"type": "mcp_tool_call", "server": "docs", "tool": "search", "arguments": {"query": "rounding"}}}',
                '{"type": "item.completed", "item": {"type": "mcp_tool_call", "server": "docs", "tool": "search", "error": {"message": "no index"}}}',
                '{"type": "item.started", "item": {"type": "tool_call", "tool": "exec"}}',
            ),
            [
                ("tool", 'shell pwsh -Command "python -m unittest"'),
                ("ok", "exit 0 · OK"),
                ("error", "exit 2 · boom"),
                ("tool", "docs.search rounding"),
                ("error", "the tool call failed: {'message': 'no index'}"),
            ],
        )

    def test_claude_tool_use_and_failed_results_are_shown(self):
        self.assertEqual(
            self.events(
                "claude",
                '{"type": "assistant", "message": {"content": [{"type": "text", "text": "Looking."}, {"type": "tool_use", "name": "Read", "input": {"file_path": "/work/a.py"}}]}}',
                '{"type": "user", "message": {"content": [{"type": "tool_result", "is_error": true, "content": "File does not exist."}]}}',
                '{"type": "system", "subtype": "compact_boundary"}',
                '{"type": "result", "is_error": true, "result": "credit balance is too low"}',
            ),
            [
                ("says", "Looking."),
                ("tool", "Read /work/a.py"),
                ("error", "the tool call failed: File does not exist."),
                ("note", "the tool shortened the session's context (a compaction)"),
                ("failed", "credit balance is too low"),
            ],
        )

    def test_a_line_the_tool_has_not_finished_is_left_for_the_next_read(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "output.jsonl"
            whole = '{"type": "assistant.message", "data": {"content": "first"}}\n'
            path.write_text(whole + '{"type": "assistant.message", "data": {"content": "sec', encoding="utf-8", newline="\n")

            events, offset = records.read("copilot", path)

            self.assertEqual(([event["text"] for event in events], offset), (["first"], len(whole.encode("utf-8"))))
            with open(path, "a", encoding="utf-8", newline="\n") as file:
                file.write('ond"}}\nnot a record\n')
            events, after = records.read("copilot", path, offset)
            self.assertEqual([(event["kind"], event["text"]) for event in events], [("says", "second"), ("other", "a line that is not a record: not a record")])
            self.assertEqual(after, path.stat().st_size)
            self.assertEqual(records.read("copilot", path, after), ([], after))
        self.assertEqual(records.read("copilot", Path(directory) / "missing.jsonl"), ([], 0))

    def test_text_is_never_dropped_only_shortened_and_no_record_is_hidden(self):
        long = "x" * (records.TEXT_LIMIT + 50)
        said = self.events("copilot", json.dumps({"type": "assistant.message", "data": {"content": long}}))
        self.assertEqual(said, [("says", "x" * records.TEXT_LIMIT + " ...")])
        self.assertEqual(self.events("unknown-tool", '{"type": "x"}'), [("other", "a record hammer cannot read for this tool")])
        for provider in ("copilot", "claude", "codex", "antigravity", "grok"):
            with self.subTest(provider=provider):
                self.assertEqual([kind for kind, _text in self.events(provider, '{"type": "never.seen", "event": "never.seen"}')], ["other"])



class SettingsTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.path = self.home / "config.toml"
        self.own = self.campaign.directory / "config.toml"
        self.path.write_text(
            stand_in.PROFILES + '# kept\n[defaults]\nprovider = "copilot"\n[models]\ncopilot = "model-a"\n[roles.coordinator]\nmodel = "model-big"\neffort = "high"\n',
            encoding="utf-8",
        )
        store.add_agent(self.campaign, "lead", role="coordinator")
        store.add_agent(self.campaign, "writer", role="peer-writer")

    def role(self, answer, name, set_name=None):
        return next(item for item in answer["roles"] if item["role"] == name and item["set"] == set_name)

    def save(self, scope, changes):
        return self.request("/api/settings", {"scope": scope, "changes": changes})

    def test_the_panel_is_given_each_role_as_each_file_writes_it_and_as_it_is_in_use(self):
        self.own.write_text('[roles.coordinator]\nmodel = "model-here"\n[roles.troubleshooter]\nprovider = "grok"\n', encoding="utf-8")

        answer = self.get("/api/settings")

        self.assertEqual(answer["files"], {"home": str(self.path), "campaign": str(self.own)})
        self.assertEqual(answer["default_tool"], {"home": "copilot", "campaign": None, "in_use": "copilot"})
        self.assertEqual([tool["key"] for tool in answer["tools"]], ["codex", "copilot", "claude", "antigravity", "grok"])
        self.assertIn({"tool": "copilot", "home": "model-a", "campaign": None, "in_use": "model-a"}, answer["models"])
        lead = self.role(answer, "coordinator")
        self.assertEqual((lead["title"], lead["table"], lead["agents"]), ("Coordinator", "roles.coordinator", ["lead"]))
        self.assertEqual((lead["home"], lead["campaign"]), ({"model": "model-big", "effort": "high"}, {"model": "model-here"}))
        self.assertEqual((lead["in_use"], lead["problem"]), ({"provider": "copilot", "model": "model-here", "effort": "high"}, None))
        lost = self.role(answer, "troubleshooter")
        self.assertIsNone(lost["in_use"])
        self.assertIn("no model is set for troubleshooter: set roles.troubleshooter.model or models.grok in", lost["problem"])
        writer = self.role(answer, "peer-writer", "default")
        self.assertEqual((writer["table"], writer["agents"], writer["in_use"]["model"]), ("pairs.default.writer", ["writer"], "model-a"))
        self.assertEqual(answer["profile_agents"], ["alpha"])
        self.assertEqual([(item["role"], item["set"]) for item in answer["roles"]][3:], [("peer-writer", "default"), ("peer-reviewer", "default")])

    def test_a_saved_change_is_written_to_the_chosen_file_keeps_its_comments_and_shows_on_the_agent(self):
        status, _kind, answer = self.save("home", {"roles.coordinator.model": "model-bigger", "roles.coordinator.effort": "", "pairs.planning.writer.model": "model-plan"})

        self.assertEqual((status, answer["message"]), (200, f"Saved 3 settings in {self.path}. Each agent uses them from its next turn."))
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("# kept\n", text)
        self.assertIn('[roles.coordinator]\nmodel = "model-bigger"\n', text)
        self.assertNotIn("effort", text)
        shown = self.get("/api/settings")
        self.assertEqual(self.role(shown, "coordinator")["in_use"], {"provider": "copilot", "model": "model-bigger", "effort": None})
        self.assertEqual(self.role(shown, "peer-writer", "planning")["in_use"]["model"], "model-plan")
        lead = next(agent for agent in self.get("/api/state")["agents"] if agent["name"] == "lead")
        self.assertEqual((lead["assigned"], lead["provider"], lead["model"]), ("coordinator", "copilot", "model-bigger"))

        status, _kind, answer = self.save("campaign", {"roles.coordinator.model": "model-here"})

        self.assertEqual(status, 200, answer)
        self.assertEqual(self.own.read_text(encoding="utf-8"), '[roles.coordinator]\nmodel = "model-here"\n')
        self.assertIn('model = "model-bigger"', self.path.read_text(encoding="utf-8"))

    def test_a_change_that_cannot_be_saved_is_refused_with_the_reason_and_nothing_is_written(self):
        before = self.path.read_text(encoding="utf-8")
        cases = [
            ({"scope": "home", "changes": {"roles.boss.model": "m"}}, 400, "roles.boss.model is not a setting"),
            ({"scope": "home", "changes": {"roles.coordinator.provider": "other"}}, 400, "known providers"),
            ({"scope": "home", "changes": {"models.copilot": "two\nlines"}}, 400, "on one line"),
            ({"scope": "elsewhere", "changes": {"models.copilot": "m"}}, 400, "unknown place 'elsewhere'"),
            ({"scope": "home", "changes": {}}, 400, "there is nothing to save"),
            ({"scope": "home", "changes": {"models.copilot": 3}}, 400, "gives each setting as text"),
            ({"scope": "home", "changes": ["models.copilot"]}, 400, "gives each setting as text"),
            ({"changes": {"models.copilot": "m"}}, 400, "names where to save it"),
        ]
        for body, status, message in cases:
            with self.subTest(body=body):
                got, _kind, answer = self.request("/api/settings", body)
                self.assertEqual(got, status)
                self.assertIn(message, answer["error"])
        self.assertEqual(self.request("/api/settings", {"scope": "home", "changes": {"models.copilot": "m"}}, token=False)[0], 403)
        self.assertEqual(self.request("/api/settings", {"scope": "home", "changes": {"models.copilot": "m"}}, headers={"Origin": "http://elsewhere.example"})[0], 403)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_a_configuration_file_with_a_mistake_is_reported_to_the_panel_by_file_and_key(self):
        self.own.write_text('[roles.boss]\nmodel = "m"\n', encoding="utf-8")

        status, _kind, answer = self.request("/api/settings")

        self.assertEqual(status, 400)
        self.assertIn(f"{self.own}: roles.boss is not a role", answer["error"])


class CommandTests(ViewCase):
    def test_the_view_command_prints_an_address_that_answers_and_stops_when_the_command_stops(self):
        environment = {**os.environ, "HAMMER_HOME": str(self.home), "PYTHONPATH": str(Path(__file__).parent.parent / "src")}
        served = subprocess.Popen([sys.executable, "-m", "hammer", "view", "work", "--no-browser"], env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
        try:
            first = served.stdout.readline()
            found = re.fullmatch(r"Browser view of work: (http://127\.0\.0\.1:\d+)/#(\S+)\n", first)
            self.assertTrue(found, first)
            self.assertIn("Only this machine can reach it", served.stdout.readline())
            self.assertIn("No engine is running this campaign. Start one in another terminal with: hammer run work --watch", served.stdout.readline())
            asked = urllib.request.Request(found.group(1) + "/api/state", headers={view.TOKEN_HEADER: found.group(2)})
            with urllib.request.urlopen(asked, timeout=10) as response:
                self.assertEqual(json.loads(response.read().decode("utf-8"))["campaign"], "work")
        finally:
            served.kill()
            served.communicate()
        with self.assertRaises(urllib.error.URLError):
            urllib.request.urlopen(asked, timeout=5)

    def test_stopping_a_turn_from_the_command_line_needs_a_running_turn(self):
        output, errors = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"HAMMER_HOME": str(self.home)}), contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            status = cli.main(["agent", "stop", "work", "alpha"])
        self.assertEqual((status, output.getvalue(), errors.getvalue()), (1, "", "hammer: agent alpha is idle, not running; there is no turn to stop\n"))


if __name__ == "__main__":
    unittest.main()
