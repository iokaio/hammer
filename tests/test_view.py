import contextlib
import dataclasses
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

import hammer
import stand_in

from hammer import cli, engine, providers, records, store, view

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

    def action(self, action, agent="alpha", text="", turn=None):
        return self.request("/api/action", {"action": action, "agent": agent, "text": text, **({} if turn is None else {"turn": turn})})


class PageTests(ServerCase):
    def test_the_page_is_one_file_that_loads_nothing_from_anywhere_else(self):
        status, kind, page = self.request("/", token=False)
        self.assertEqual((status, kind), (200, "text/html; charset=utf-8"))
        self.assertNotRegex(page, r"https?://|<link\b|\bsrc\s*=|@import|url\(")
        self.assertNotIn("__NONCE__", page)
        self.assertNotIn(self.viewer.token, page)

    def test_the_tutorial_is_reading_matter_that_runs_no_script_and_asks_for_nothing(self):
        with urllib.request.urlopen(self.base + "/tutorial", timeout=10) as response:
            policy = response.headers["Content-Security-Policy"]
            kind = response.headers["Content-Type"]
            tutorial = response.read().decode("utf-8")
        self.assertEqual(kind, "text/html; charset=utf-8")
        # No script may run and nothing may be fetched: the tutorial says nothing of any campaign and needs no token.
        self.assertIn("default-src 'none'", policy)
        self.assertNotIn("script-src", policy)
        self.assertNotIn("connect-src", policy)
        self.assertNotIn("unsafe", policy)
        nonce = re.search(r"style-src 'nonce-([^']+)'", policy).group(1)
        self.assertEqual(tutorial.count(f'nonce="{nonce}"'), 1)
        self.assertNotRegex(tutorial, r"<script\b|https?://|<link\b|\bsrc\s*=|@import|url\(|\sstyle=|\son[a-z]+=|__[A-Z]+__")
        self.assertNotIn(self.viewer.token, tutorial)
        # It carries the version as hammer --version prints it, and every place it points to within itself is there.
        self.assertEqual(tutorial.count(f"HAL {hammer.__version__}"), 2)
        for target in re.findall(r'href="#([^"]+)"', tutorial):
            self.assertIn(f'id="{target}"', tutorial)
        self.assertEqual(re.findall(r'href="(?!#)([^"]+)"', tutorial), [])
        for heading in ("Your first project", "More than one agent", "Inputs that work", "What an agent remembers", "What a turn may do", "From the terminal and from scripts", "Where everything is kept"):
            self.assertIn(f">{heading}</h2>", tutorial)
        # The page points to it from the header, the choice of a campaign, the first steps and the explanation, each in a tab of its own.
        page = self.request("/", token=False)[2]
        self.assertEqual(page.count('href="/tutorial" target="_blank" rel="noopener"'), 4)
        self.assertEqual(self.request("/tutorial/", token=False)[0], 404)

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

    def test_the_page_sends_what_the_operator_was_looking_at_with_each_change(self):
        # What a browser does with the page is checked by hand and recorded in docs/compatibility.rst.
        # This keeps the parts of the page the server's refusals depend on from being dropped unnoticed.
        page = view.page()
        for needed in (
            "change.turn = agent.running.turn",
            "change.turn = agent.blocked.turn",
            "seen: seen",
            'role="log" aria-live="off"',
            "Release without retrying",
            # The output's options are behind one button, and steering is a text box and short buttons
            # whose hints are their descriptions. Retry and Release are on the strip for a blocked agent.
            'id="open-options" aria-expanded="false" aria-controls="options"',
            'id="options" role="group" aria-label="Options for the tool output" hidden',
            '<label for="words" id="words-label">',
            'button[aria-disabled="true"]',
            'if (button.getAttribute("aria-disabled") === "true") say(button.dataset.off);',
            "function markPending()",
            'id="send" data-action="send" aria-describedby="hint-send">Send</button>',
            'id="note" data-action="note" aria-describedby="hint-note">Save Note</button>',
            'id="renew" data-action="renew" aria-describedby="hint-renew">New Session</button>',
            'id="stop" data-action="stop" aria-describedby="hint-stop" hidden>Stop</button>',
            '"hammer agent renew " + to',
            'add("retry-fresh", "Retry in a fresh session"',
            "/api/queued?name=",
            # A text shown in full can be brought back to its first lines by the button that showed it,
            # and a turn's input opens on everything hammer gave the tool.
            'toggle.setAttribute("aria-expanded", String(open));',
            'toggle.setAttribute("aria-controls", fold.extra ? text.id + " " + extra.id : text.id);',
            "text.textContent = first || \"(none)\";",
            "if (unfolded.has(key)) show(true, null);",
            'more: "Everything hammer sent",',
            'less: turn.input_truncated ? "Only the first lines of my input" : "Only my input",',
            'more: "All of it · " + characters(turn.reply_characters),',
            '"The command hammer ran"',
            "The tool adds its own instructions, skills and tools, and hammer cannot see them.",
            'data-command="agent show NAME AGENT --sent"',
            # What a newcomer is shown, and the changes the page asks for by name.
            'id="choose"',
            'id="start-steps"',
            'id="help"',
            'id="version"',
            'action: "add"',
            'action: "withdraw"',
            '"/api/campaign"',
            "Take this input back",
        ):
            with self.subTest(needed=needed):
                self.assertIn(needed, page)
        self.assertNotIn('id="engine" role="status">updated', page)
        # The button that showed a text in full used to remove itself, which left no way back.
        self.assertNotIn("more.remove()", page)
        # The page and the command say the same about what was sent.
        self.assertIn(cli.SENT_NOTE, page)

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

    def test_status_and_page_state_count_only_fresh_samples_from_the_current_engine(self):
        store.add_agent(self.campaign, "beta", "main")
        samples = []
        for name in ("alpha", "beta"):
            agent = store.read_agent(self.campaign, name)
            agent.update(status="running", running={"turn": 1, "started": store.now()})
            store.write_agent(self.campaign, agent)
            directory = store.turn_directory(self.campaign, name, 1)
            directory.mkdir()
            samples.append(directory / "load.json")
        alpha, beta = samples
        figures = {"processes": 2, "cpu_seconds": 7, "cpu_percent": 50, "memory_bytes": 200}
        with engine.Lock(self.campaign) as lock:
            def sample(path, **changes):
                data = {**figures, "sampled": time.monotonic(), "instance": lock.instance, **changes}
                path.write_text(json.dumps(data), encoding="utf-8")

            sample(alpha)
            sample(beta, processes=3, memory_bytes=400)
            fresh = self.get("/api/state")
            with self.subTest(case="per-turn"):
                self.assertEqual(fresh["agents"][0]["load"], figures)
            with self.subTest(case="total"):
                self.assertEqual(fresh["load_total"], {"processes": 5, "cpu_seconds": 14, "cpu_percent": 100, "memory_bytes": 600})
            for condition, changes in (
                ("expired", {"sampled": time.monotonic() - 60}),
                ("another engine", {"instance": "previous-engine"}),
                ("unavailable field", {"memory_bytes": None}),
            ):
                with self.subTest(case=condition):
                    sample(beta, **changes)
                    partial = self.get("/api/state")
                    self.assertIsNone(partial["load_total"]["memory_bytes"])
                    self.assertEqual(partial["agents"][0]["load"], figures)
            sample(beta)
            with self.subTest(case="running turn has no detail record"):
                agent = store.read_agent(self.campaign, "beta")
                agent["running"] = None
                store.write_agent(self.campaign, agent)
                self.assertIsNone(self.get("/api/state")["load_total"]["processes"])
        stopped = self.get("/api/state")
        with self.subTest(case="engine gone"):
            self.assertIsNone(stopped["agents"][0]["load"])
            self.assertIsNone(stopped["load_total"]["processes"])

    def test_invalid_load_values_cannot_break_campaign_state(self):
        agent = store.read_agent(self.campaign, "alpha")
        agent.update(status="running", running={"turn": 1, "started": store.now()})
        store.write_agent(self.campaign, agent)
        directory = store.turn_directory(self.campaign, "alpha", 1)
        directory.mkdir()
        path = directory / "load.json"
        with engine.Lock(self.campaign) as lock:
            sample = {"instance": lock.instance, "sampled": time.monotonic(), "processes": 2, "cpu_percent": 20}
            with self.subTest(case="missing file"):
                self.assertIsNone(view.state(self.campaign)["agents"][0]["load"])
            with self.subTest(case="invalid JSON"):
                path.write_text("{", encoding="utf-8")
                self.assertIsNone(view.state(self.campaign)["agents"][0]["load"])
            with self.subTest(case="oversized file"):
                path.write_text(json.dumps(sample) + " " * 1024, encoding="utf-8")
                self.assertIsNone(view.state(self.campaign)["agents"][0]["load"])
            with self.subTest(case="future timestamp"):
                path.write_text(json.dumps({**sample, "sampled": time.monotonic() + 60}), encoding="utf-8")
                self.assertIsNone(view.state(self.campaign)["agents"][0]["load"])
            with self.subTest(case="oversized timestamp"):
                path.write_text(json.dumps({**sample, "sampled": 10**400}), encoding="utf-8")
                self.assertIsNone(view.state(self.campaign)["agents"][0]["load"])
            with self.subTest(case="oversized or non-finite figures"):
                path.write_text(json.dumps({**sample, "memory_bytes": 10**400, "cpu_seconds": float("nan")}), encoding="utf-8")
                state = view.state(self.campaign)
                load = state["agents"][0]["load"]
                self.assertEqual(load, {"processes": 2, "cpu_percent": 20, "memory_bytes": None, "cpu_seconds": None})
                self.assertEqual(state["load_total"], load)

    def test_a_profile_that_can_no_longer_be_used_is_shown_not_hidden(self):
        (self.home / "config.toml").write_text("", encoding="utf-8")
        alpha = self.get("/api/state")["agents"][0]
        self.assertEqual((alpha["provider"], alpha["model"]), (None, None))
        self.assertIn("no profile named main", alpha["problem"])

    def test_an_agents_turns_come_with_their_input_reply_and_what_is_queued(self):
        long = "say: " + "detail " * 300
        self.send_and_run("say: one")
        self.send_and_run(long)
        store.queue(self.campaign, "alpha", "say: waiting")
        store.note(self.campaign, "alpha", "Chose A because B.")

        answer = self.get("/api/agent?name=alpha")

        first, second = answer["turns"]
        self.assertEqual((first["number"], first["outcome"], first["input"], first["reply"]), (1, "completed", "say: one", "turn 1: say: one"))
        self.assertEqual((first["provider"], first["model_requested"], first["resumed"], second["resumed"]), ("copilot", "model-a", False, True))
        self.assertEqual(first["session_reported"], second["session_reported"])
        self.assertEqual(second["session_requested"], first["session_reported"])
        self.assertTrue(second["input"].endswith(" ..."))
        self.assertLess(len(second["input"]), 700)
        self.assertEqual((first["input_truncated"], second["input_truncated"], second["reply_truncated"]), (False, True, True))
        self.assertEqual(answer["queued"], [{"number": 3, "text": "say: waiting\n", "truncated": False, "characters": 13}])
        self.assertIn("Chose A because B.", answer["ledger"])

        # The list says how long each text is, so that the page can say what showing all of it will bring.
        self.assertEqual((first["input_characters"], first["reply_characters"]), (len("say: one"), len("turn 1: say: one")))
        self.assertEqual(second["input_characters"], len(long.rstrip()))
        self.assertEqual((first["sent"], second["sent"]), (None, None))

        whole = self.get("/api/turn?name=alpha&turn=2")
        self.assertEqual((whole["input"], whole["input_truncated"]), (long.rstrip(), False))
        self.assertEqual(self.request("/api/turn?name=alpha&turn=9")[0], 400)
        self.assertEqual(self.request("/api/agent?name=nobody")[0], 400)

    def test_a_turn_read_in_full_carries_everything_hammer_gave_the_tool(self):
        self.send_and_run("say: one")
        directory = store.turn_directory(self.campaign, "alpha", 1)
        command = store.read_state(directory / "command.json", engine.COMMAND_FORMAT)

        sent = self.get("/api/turn?name=alpha&turn=1")["sent"]

        self.assertEqual(sent["argv"], command["argv"])
        self.assertEqual(sent["command"], view._command_line(command["argv"]))
        self.assertIn(f'"Read the file {directory / "brief.md"} and follow the instructions in it."', sent["command"])
        self.assertEqual((sent["folder"], sent["environment"]), (command["cwd"], command["environment"]))
        self.assertEqual(sent["brief_file"], str(directory / "brief.md"))
        self.assertEqual(sent["brief"], (directory / "brief.md").read_text(encoding="utf-8"))
        self.assertTrue(sent["brief"].startswith("# Turn 1 for agent alpha in campaign "))
        self.assertTrue(sent["brief"].endswith("## Input 001\n\nsay: one\n"))
        self.assertEqual(self.request("/api/turn?name=alpha&turn=1", token=False)[0], 403)

    def test_what_was_sent_says_which_part_is_not_on_record(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            # A refused turn ran no command, and its brief is still there to read.
            (directory / "brief.md").write_text("# Turn 1\n", encoding="utf-8", newline="\n")
            self.assertEqual(
                view._sent(directory, {}),
                {"command": None, "argv": [], "folder": None, "environment": {}, "brief": "# Turn 1\n", "brief_file": str(directory / "brief.md"), "files": []},
            )
            (directory / "brief.md").unlink()
            self.assertIsNone(view._sent(directory, {"argv": ["tool"], "cwd": "D:\\work"})["brief"])
            # A record that is not what it should be is read as having no command, never shown as one.
            self.assertEqual(view._sent(directory, {"argv": "tool --flag", "cwd": "D:\\work", "environment": ["A=1"]})["command"], None)

    def test_a_command_is_shown_on_one_line_with_its_arguments_told_apart(self):
        self.assertEqual(view._command_line(["C:\\tools\\grok.exe", "--single", "Read the file D:\\a b\\brief.md and follow it.", "--model", "grok-4.7"]), 'C:\\tools\\grok.exe --single "Read the file D:\\a b\\brief.md and follow it." --model grok-4.7')
        self.assertEqual(view._command_line(["tool", "", 'say "hi"', 7]), 'tool "" "say \\"hi\\"" 7')

    def test_a_text_just_over_the_excerpt_says_it_was_shortened_and_can_be_read_whole(self):
        just_over = "say: " + "x" * (view.EXCERPT_CHARACTERS - 4)
        self.assertEqual(len(just_over), view.EXCERPT_CHARACTERS + 1)
        self.send_and_run("say: short")
        self.send_and_run(just_over)
        store.queue(self.campaign, "alpha", just_over)
        store.queue(self.campaign, "alpha", "say: brief")

        answer = self.get("/api/agent?name=alpha")

        first, second = answer["turns"]
        self.assertEqual((first["input_truncated"], first["reply_truncated"]), (False, False))
        self.assertEqual((second["input_truncated"], second["reply_truncated"]), (True, True))
        self.assertEqual([(item["number"], item["truncated"]) for item in answer["queued"]], [(3, True), (4, False)])
        self.assertEqual(self.get("/api/turn?name=alpha&turn=2")["input"], just_over)
        self.assertEqual(self.get("/api/queued?name=alpha&number=3"), {"number": 3, "text": just_over + "\n"})
        status, _kind, answer = self.request("/api/queued?name=alpha&number=9")
        self.assertEqual((status, answer["error"]), (400, "input 009 is no longer queued for alpha; it was taken into a turn"))
        self.assertEqual(self.request("/api/queued?name=alpha&number=x")[0], 400)
        self.assertEqual(self.request("/api/queued?name=alpha&number=3", token=False)[0], 403)

    def test_a_turns_inputs_are_shown_in_the_order_they_were_given_past_input_999(self):
        self.send_and_run("say: one")
        given = store.turn_directory(self.campaign, "alpha", 1) / "input"
        for number in (1000, 999):
            (given / f"{store.ordinal(number)}.md").write_text(f"input {number}\n", encoding="utf-8")

        self.assertEqual([path.name for path in store.turn_inputs(self.campaign, "alpha", 1)], ["001.md", "999.md", "1000.md"])
        self.assertEqual(self.get("/api/turn?name=alpha&turn=1")["input"], "say: one\n\ninput 999\n\ninput 1000")

    def test_an_input_taken_into_a_turn_while_the_page_asks_is_left_out_not_an_error(self):
        store.queue(self.campaign, "alpha", "say: one")
        with mock.patch.object(store, "inbox", return_value=[1, 2]):
            answer = self.get("/api/agent?name=alpha")
        self.assertEqual([item["number"] for item in answer["queued"]], [1])

    def test_a_turn_is_shown_as_running_only_while_the_agent_is_on_it(self):
        self.send_and_run("say: one")
        self.send_and_run("say: two")
        first, second = (store.turn_directory(self.campaign, "alpha", number) / "result.json" for number in (1, 2))
        first.unlink()
        second.write_text("{not json", encoding="utf-8")

        shown = self.get("/api/agent?name=alpha")["turns"]

        self.assertEqual([turn["outcome"] for turn in shown], ["unrecorded", "unreadable"])
        self.assertIn("has no result on record", shown[0]["reason"])
        self.assertIn("result.json", shown[1]["reason"])
        output = self.get("/api/output?name=alpha&turn=1&offset=0")
        self.assertEqual((output["outcome"], output["more"]), ("unrecorded", False))
        self.assertEqual([event["text"] for event in output["events"] if event["kind"] == "says"], ["turn 1: say: one"])

    def test_the_state_carries_what_the_agent_card_needs_to_supervise_a_turn(self):
        store.add_agent(self.campaign, "beta", "main")
        self.send_and_run("stand-in: compact 2\nsay: one")
        before = self.get("/api/state")["agents"][0]
        self.assertEqual((before["session_compactions"], before["last_output"], before["ledger_bytes"], before["assigned"]), (2, None, 0, "profile main"))
        store.note(self.campaign, "alpha", "Chose A because B.")
        self.assertGreater(self.get("/api/state")["agents"][0]["ledger_bytes"], 0)

        store.queue(self.campaign, "alpha", "stand-in: hang")
        running = threading.Thread(target=self.run_engine)
        running.start()
        try:
            self.assertTrue(wait_until((self.state / "hanging.json").exists), "the turn never started")
            alpha = self.get("/api/state")["agents"][0]
            self.assertEqual((alpha["status"], alpha["running"]["turn"], alpha["stop_requested"]), ("running", 2, False))
            self.assertRegex(alpha["last_output"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")
            self.assertEqual(self.get("/api/agent?name=alpha")["turns"][-1]["outcome"], "running")
        finally:
            store.request_stop(self.campaign, "alpha")
            running.join(timeout=30)
        self.assertFalse(running.is_alive(), "the engine did not end")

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
        self.assertEqual(kinds, ["tool", "other", "says", "done"])
        self.assertIn("git status --short", next(event["text"] for event in shown["events"] if event["kind"] == "tool"))


class ActionTests(ServerCase):
    def test_each_action_the_page_asks_for_does_what_its_command_does(self):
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

    def test_what_a_command_would_refuse_the_same_action_refuses_in_the_same_words(self):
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

    def test_a_retry_or_release_meant_for_a_turn_the_agent_has_left_changes_nothing(self):
        self.send_and_run("stand-in: fail\nsay: one")
        for action in ("retry", "retry-fresh", "release"):
            with self.subTest(action=action):
                status, _kind, answer = self.action(action, turn=2)
                self.assertEqual((status, answer["error"]), (400, "agent alpha is now blocked on turn 1, not turn 2; nothing was changed"))
        for turn in (0, -1, "1", 1.5, True):
            with self.subTest(turn=turn):
                status, _kind, answer = self.action("release", turn=turn)
                self.assertEqual(status, 400)
                self.assertIn("the number of the turn or queued input it is about", answer["error"])
        agent = store.read_agent(self.campaign, "alpha")
        self.assertEqual((agent["status"], agent["blocked"]["turn"], store.inbox(self.campaign, "alpha")), ("blocked", 1, []))
        self.assertEqual(self.action("retry", turn=1)[0], 200)
        self.assertEqual(store.inbox(self.campaign, "alpha"), [1])

    def test_a_stop_meant_for_a_turn_that_has_ended_does_not_stop_the_turn_running_now(self):
        self.send_and_run("say: one")
        store.queue(self.campaign, "alpha", "stand-in: hang")
        running = threading.Thread(target=self.run_engine)
        running.start()
        try:
            self.assertTrue(wait_until((self.state / "hanging.json").exists), "the turn never started")
            status, _kind, answer = self.action("stop", turn=1)
            self.assertEqual((status, answer["error"]), (400, "turn 1 of alpha has ended and turn 2 is running now; nothing was stopped"))
            self.assertFalse(store.stop_request(self.campaign, "alpha").exists())
            with self.assertRaisesRegex(store.StoreError, "nothing was stopped"):
                store.request_stop(self.campaign, "alpha", 1)
            status, _kind, answer = self.action("stop", turn=2)
            self.assertEqual((status, answer["message"]), (200, "Asked the engine to stop turn 2 of alpha."))
        finally:
            store.request_stop(self.campaign, "alpha") if store.read_agent(self.campaign, "alpha")["status"] == "running" else None
            running.join(timeout=30)
        self.assertFalse(running.is_alive(), "the engine did not end")
        self.assertEqual(store.read_agent(self.campaign, "alpha")["blocked"]["turn"], 2)

    def test_a_stop_asked_for_before_the_tool_starts_ends_the_turn_without_starting_it(self):
        store.queue(self.campaign, "alpha", "say: one")
        asked = []

        def probe(key):
            # The agent is already marked running while its tool is asked about itself.
            asked.append(store.request_stop(self.campaign, "alpha"))
            return stand_in.probe(key)

        engine.Engine(self.campaign, models=stand_in.no_models, probe=probe, command=stand_in.command(self.state), report=lambda _line: None, poll_seconds=0.05).run()

        self.assertEqual(asked, [1])
        result = engine.read_result(self.campaign, "alpha", 1)
        self.assertEqual((result["outcome"], result["reason"]), ("interrupted", "the operator stopped this turn before its tool was started"))
        self.assertFalse((store.turn_directory(self.campaign, "alpha", 1) / "command.json").exists())
        self.assertFalse((self.state / "events").exists(), "the tool was started")
        self.assertFalse(store.stop_request(self.campaign, "alpha").exists())
        self.assertEqual(store.read_agent(self.campaign, "alpha")["status"], "blocked")

    def test_a_stop_request_that_cannot_be_removed_does_not_fail_the_turn_that_follows(self):
        self.send_and_run("say: one")
        request = store.stop_request(self.campaign, "alpha")
        store.write_state(request, store.STOP_FORMAT, {"turn": 1, "requested": store.now()})
        unlink = Path.unlink

        def held_open(path, *arguments, **options):
            if path.name == request.name:
                raise PermissionError(13, "another program has the file open", str(path))
            return unlink(path, *arguments, **options)

        with mock.patch.object(Path, "unlink", held_open), mock.patch.object(store, "_REPLACE_PAUSE_SECONDS", 0):
            self.assertFalse(store.clear_stop(self.campaign, "alpha"))
            self.assertEqual(self.send_and_run("say: two"), [])

        self.assertEqual(engine.read_result(self.campaign, "alpha", 2)["outcome"], "completed")
        self.assertTrue(request.exists())
        self.assertTrue(store.clear_stop(self.campaign, "alpha"))
        self.assertFalse(request.exists())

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
            return [(event["kind"], event["text"]) for event in records.read(provider, path, final=True)[0]]

    def test_a_recorded_turn_of_each_tool_reads_as_what_was_said_and_how_it_ended(self):
        expected = {
            "copilot-1.0.125-new-turn.jsonl": ("copilot", [("says", "ready"), ("done", "the tool reported status 0")]),
            "claude-2.1.358-new-turn.jsonl": ("claude", [("says", "stored"), ("done", "the tool reported that the turn finished")]),
            "codex-0.180.0-new-turn.jsonl": ("codex", [("says", "stored"), ("done", "the tool reported that the turn finished")]),
            "antigravity-1.6.5-new-turn.jsonl": ("antigravity", [("says", "stored"), ("done", "the tool reported that the turn finished")]),
        }
        for name, (provider, wanted) in expected.items():
            with self.subTest(fixture=name):
                events, offset, _more = records.read(provider, FIXTURES / name)
                self.assertEqual([(event["kind"], event["text"]) for event in events if event["kind"] not in ("note", "other")], wanted)
                self.assertEqual(offset, (FIXTURES / name).stat().st_size)
        failed = records.read("codex", FIXTURES / "codex-0.180.0-failed-turn.jsonl")[0]
        self.assertEqual(failed[-1]["kind"], "failed")
        self.assertIn("is not supported", failed[-1]["text"])
        # Grok says a reply a few characters at a time; the pieces are shown as the one thing it said.
        said = records.read("grok", FIXTURES / "grok-1.0.122-new-turn.jsonl")[0]
        self.assertEqual(
            [(event["kind"], event["text"]) for event in said if event["kind"] != "other"],
            [("tool", "read_file D:\\hammer-demo\\records\\brief.md"), ("ok", "completed"), ("says", "persimmon"), ("done", "the tool reported that the turn finished")],
        )
        refused = records.read("grok", FIXTURES / "grok-1.0.122-refused-turn.jsonl")[0]
        self.assertTrue(any(event["kind"] in ("error", "failed") and "usage balance exhausted" in event["text"] for event in refused))
        # A turn Grok gave up says which call failed, why, and that the turn did not finish.
        given_up = records.read("grok", FIXTURES / "grok-1.0.122-cancelled-turn.jsonl")[0]
        self.assertEqual(
            [(event["kind"], event["text"]) for event in given_up if event["kind"] != "other"][-3:],
            [
                ("tool", 'use_tool {"tool_name": "notes__overview", "tool_input": {"brief": true}}'),
                ("error", "the tool call failed: User cancelled the execution for tool `use_tool`"),
                ("failed", "the tool ended the turn before it was finished, with the stop reason cancelled"),
            ],
        )
        self.assertEqual(self.events("grok", '{"type": "tool_call_update", "status": "failed", "content": []}'), [("error", "the tool call failed")])

    def test_grok_pieces_keep_the_spaces_between_their_words_and_each_message_is_its_own_line(self):
        pieces = lambda *texts: [json.dumps({"type": "text", "data": text}) for text in texts]
        self.assertEqual(
            self.events(
                "grok",
                *pieces("Aspect", " interception", ":", " pre", ",", " post", ", and", " both", ".\n"),
                '{"type": "tool_call", "toolName": "read_file", "rawInput": {"path": "D:\\\\hammer-demo\\\\notes.md"}}',
                *pieces(" ", "\n"),
                '{"type": "tool_call_update", "status": "completed"}',
                *pieces("  Two lines:\n", "- one\n", "- two  "),
            ),
            [
                ("says", "Aspect interception: pre, post, and both."),
                ("tool", "read_file D:\\hammer-demo\\notes.md"),
                ("ok", "completed"),
                ("says", "Two lines:\n- one\n- two"),
            ],
        )

    def test_a_message_grok_is_still_printing_is_read_whole_once_it_is_over(self):
        piece = lambda text: json.dumps({"type": "text", "data": text}) + "\n"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "output.jsonl"
            call = '{"type": "tool_call", "toolName": "read_file", "rawInput": {"path": "notes.md"}}\n'
            path.write_bytes((call + piece("Two") + piece(" lines")).encode())
            # The turn runs: what Grok has said so far may go on, so it is not shown yet, and the page is not told to ask again at once.
            events, offset, more = records.read("grok", path)
            self.assertEqual(([(event["kind"], event["text"]) for event in events], offset, more), ([("tool", "read_file notes.md")], len(call.encode()), False))
            self.assertEqual(records.read("grok", path, offset), ([], offset, False))
            with path.open("ab") as file:
                file.write((piece(" of it.") + '{"type": "tool_call_update", "status": "completed"}\n' + piece("And")).encode())
            events, after, more = records.read("grok", path, offset)
            self.assertEqual([(event["kind"], event["text"]) for event in events], [("says", "Two lines of it."), ("ok", "completed")])
            # The turn ends: nothing more will come, and the last words are shown.
            events, end, more = records.read("grok", path, after, final=True)
            self.assertEqual(([(event["kind"], event["text"]) for event in events], end, more), ([("says", "And")], path.stat().st_size, False))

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
                ("other", "tool.execution_complete"),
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
        self.assertIsNone(found[2]["time"])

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
                ("other", "item.started/tool_call"),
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

            events, offset, _more = records.read("copilot", path)

            self.assertEqual(([event["text"] for event in events], offset), (["first"], len(whole.encode("utf-8"))))
            with open(path, "a", encoding="utf-8", newline="\n") as file:
                file.write('ond"}}\nnot a record\n')
            events, after, _more = records.read("copilot", path, offset)
            self.assertEqual([(event["kind"], event["text"]) for event in events], [("says", "second"), ("other", "a line that is not a record: not a record")])
            self.assertEqual(after, path.stat().st_size)
            self.assertEqual(records.read("copilot", path, after), ([], after, False))
        self.assertEqual(records.read("copilot", Path(directory) / "missing.jsonl"), ([], 0, False))

    def test_a_record_that_is_not_what_its_type_promises_does_not_hide_the_records_after_it(self):
        found = self.events(
            "copilot",
            '{"type": "tool.execution_start", "data": {"toolName": ["not", "a", "name"], "arguments": 7}}',
            '{"type": "session.start", "data": "not an object"}',
            '{"type": "assistant.message", "data": {"content": "still here"}}',
        )
        self.assertEqual(found[-1], ("says", "still here"))
        self.assertEqual(len(found), 3)
        with mock.patch.dict(records._RENDERERS, {"copilot": lambda record: record["missing"]}):
            broken = self.events("copilot", '{"type": "assistant.message", "data": {"content": "x"}}', '{"type": "result", "exitCode": 0}')
        self.assertEqual(broken, [("other", f"{kind}: a record hammer could not put into words (KeyError); it is in the output file") for kind in ("assistant.message", "result")])
        for provider, line in (("claude", '{"type": "assistant", "message": {"content": [{"type": "text", "text": 5}]}}'), ("codex", '{"type": "item.completed", "item": {"type": "agent_message", "text": ["a"]}}'), ("antigravity", '{"event": "result", "result": {"response": 5, "status": "SUCCESS"}}')):
            with self.subTest(provider=provider):
                self.assertTrue(self.events(provider, line))

    def test_the_last_record_of_a_finished_turn_is_read_even_without_a_line_feed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "output.jsonl"
            whole = '{"type": "assistant.message", "data": {"content": "first"}}\n'
            path.write_text(whole + '{"type": "result", "exitCode": 0}', encoding="utf-8", newline="\n")

            running = records.read("copilot", path)
            ended = records.read("copilot", path, final=True)

            self.assertEqual(([event["text"] for event in running[0]], running[1], running[2]), (["first"], len(whole.encode("utf-8")), True))
            self.assertEqual(([event["kind"] for event in ended[0]], ended[1], ended[2]), (["says", "done"], path.stat().st_size, False))

    def test_output_longer_than_one_read_says_that_more_is_waiting(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "output.jsonl"
            line = json.dumps({"type": "assistant.message", "data": {"content": "y" * 200}}) + "\n"
            path.write_text(line * 40, encoding="utf-8", newline="\n")
            with mock.patch.object(records, "CHUNK_BYTES", len(line) * 15 + 7):
                offset, counts, more = 0, [], True
                while more:
                    events, offset, more = records.read("copilot", path, offset, final=True)
                    counts.append(len(events))
            self.assertEqual((counts, offset), ([15, 15, 10], path.stat().st_size))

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

    def save(self, scope, changes, seen=None):
        return self.request("/api/settings", {"scope": scope, "changes": changes, **({} if seen is None else {"seen": seen})})

    def test_a_change_based_on_what_the_panel_showed_is_refused_once_someone_else_changed_it(self):
        store.set_values(self.path, {"roles.coordinator.model": "model-other"})
        before = self.path.read_text(encoding="utf-8")

        status, _kind, answer = self.save("home", {"roles.coordinator.model": "model-mine", "models.codex": "model-c"}, {"roles.coordinator.model": "model-big", "models.codex": ""})

        self.assertEqual(status, 400)
        self.assertEqual(answer["error"], f"roles.coordinator.model in {self.path} is now 'model-other', changed since it was read here; nothing was saved. Look at the values as they are now and make the change again")
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        status, _kind, answer = self.save("home", {"roles.coordinator.model": "model-mine", "models.codex": "model-c"}, {"roles.coordinator.model": "model-other", "models.codex": ""})
        self.assertEqual(status, 200, answer)
        self.assertEqual(self.role(self.get("/api/settings"), "coordinator")["in_use"]["model"], "model-mine")
        self.assertEqual(self.save("home", {"models.codex": "m"}, {"models.codex": 3})[0], 400)

    def test_a_tool_no_turn_was_seen_to_finish_on_says_so_in_the_panel(self):
        unseen = dataclasses.replace(providers.provider("grok"), unverified="no successful turn has been observed yet")
        with mock.patch.object(view.providers, "PROVIDERS", tuple(unseen if item.key == "grok" else item for item in providers.PROVIDERS)):
            tools = {tool["key"]: tool["unverified"] for tool in self.get("/api/settings")["tools"]}
        self.assertEqual(tools["copilot"], None)
        self.assertEqual(tools["grok"], "no successful turn has been observed yet")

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
        self.assertEqual([(item["role"], item["set"], item["title"]) for item in answer["roles"]][3:], [("sys-q", None, "SysQ, hammer's own agent"), ("peer-writer", "default", "Peer writer"), ("peer-reviewer", "default", "Peer reviewer")])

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


class ModelListTests(ServerCase):
    def test_the_page_is_given_the_models_a_tool_offers_and_where_they_come_from(self):
        def offered(item):
            if item.key == "grok":
                return providers.Models(item, ("grok-4.7", "grok-4.6"), default="grok-4.7", listed=True)
            return providers.Models(item, item.known_models, why=f"{item.key} has no command that lists its models")

        def probe(item):
            # Grok answers and documents all a turn needs; Claude Code is found but its help documents nothing; the rest are not installed.
            if item.key == "grok":
                return providers.Probe(item, path="/bin/grok", capabilities={name: True for name in item.required})
            return providers.Probe(item, path="/bin/claude" if item.key == "claude" else None)

        with mock.patch("hammer.view.providers.offered", side_effect=offered), mock.patch("hammer.view.providers.probe", side_effect=probe) as probed, mock.patch.dict(view._STANDING.found, clear=True):
            self.assertEqual(
                self.get("/api/models?tool=grok"),
                {"tool": "grok", "name": "Grok", "models": ["grok-4.7", "grok-4.6"], "default": "grok-4.7", "listed": True, "source": "Grok lists these itself.", "ready": True, "standing": None},
            )
            # Whether a tool can run turns here is asked of it once.
            self.assertEqual((self.get("/api/models?tool=grok")["ready"], probed.call_count), (True, 1))
            self.assertEqual((self.get("/api/models?tool=codex")["ready"], self.get("/api/models?tool=codex")["standing"]), (False, "not found on this machine"))
            self.assertEqual(self.get("/api/models?tool=claude")["standing"], "found, but it cannot run turns; hammer doctor says why")
            answer = self.get("/api/models?tool=claude")
            self.assertEqual((answer["models"], answer["listed"]), (list(providers.provider("claude").known_models), False))
            self.assertEqual(answer["source"], "Claude has no command that lists its models, so these are hammer's own suggestions, read from Claude Code 2.1.358; they may be out of date.")
            status, _kind, answer = self.request("/api/models?tool=gemini")
            self.assertEqual(status, 400)
            self.assertIn("unknown provider 'gemini'", answer["error"])
            self.assertEqual(self.request("/api/models?tool=grok", token=False)[0], 403)

    def test_the_page_carries_the_requests_and_the_form_that_offer_models(self):
        # What the page does with these is shown by driving it in a browser, which compatibility.rst records.
        text = view.page()
        self.assertIn('ask("/api/models?tool=" + encodeURIComponent(tool.key))', text)
        self.assertIn('<div id="model-lists" hidden></div>', text)
        self.assertIn("you can name any other model by its full name", text)
        # The form that adds an agent asks for a tool and a model where the role has none.
        self.assertIn('<div id="add-choice" hidden>', text)
        self.assertIn('ask("/api/needs?role="', text)
        self.assertEqual([tool["key"] for tool in view.state(self.campaign)["tools"]], [item.key for item in providers.PROVIDERS])


class PictureTests(ServerCase):
    def test_the_picture_is_served_as_a_png_without_the_token(self):
        with urllib.request.urlopen(self.base + "/hal.png", timeout=10) as response:
            self.assertEqual((response.status, response.headers["Content-Type"]), (200, "image/png"))
            body = response.read()
        self.assertEqual(body[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(body, view.picture())
        for path in ("/hal.png/", "/view.html", "/hal.png/../view.html", "/pages/hal.png"):
            with self.subTest(path=path):
                self.assertEqual(self.request(path, token=False)[0], 404)

    def test_the_picture_is_refused_to_a_request_that_names_another_host(self):
        for host in ("evil.example", f"evil.example:{self.viewer.port}", f"127.0.0.1:{self.viewer.port + 1}"):
            with self.subTest(host=host):
                self.assertEqual(self.request("/hal.png", headers={"Host": host})[0], 403)

    def test_only_the_page_may_load_a_picture_and_only_from_this_server(self):
        policies = {}
        for path in ("/", "/tutorial"):
            with urllib.request.urlopen(self.base + path, timeout=10) as response:
                policies[path] = [part.strip() for part in response.headers["Content-Security-Policy"].split(";")]
        self.assertEqual([part for part in policies["/"] if part.startswith("img-src")], ["img-src 'self'"])
        self.assertEqual([part for part in policies["/tutorial"] if part.startswith("img-src")], [])

    def test_the_page_shows_the_picture_for_a_sent_input_that_names_hal_and_can_close_it(self):
        text = view.page()
        self.assertIn(r'if (done && action === "send" && /\bHAL\b/.test(text)) showHal();', text)
        self.assertIn('<div id="hal" hidden><button id="hal-close" aria-label="Close">×</button></div>', text)
        self.assertIn('$("hal-close").addEventListener("click", closeHal);', text)
        self.assertEqual(text.count("showHal()"), 2, "something other than a sent input shows the picture")

    def test_the_page_draws_live_load_per_running_agent_and_for_all_running_turns(self):
        text = view.page()
        for marker in ("agent.load", "campaign.load_total", "now running: ", "All running turns: ", "not available", "function loadWords("):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)
        self.assertEqual(text.count("function oneDecimal("), 1, "the live and finished figures need one formatter")
        self.assertIn("loadWords(agent.load)", text)
        self.assertIn("loadWords(campaign.load_total)", text)


class CommandTests(ViewCase):
    def test_the_finished_turn_shows_recorded_peak_load_and_still_reads_older_results(self):
        self.assertEqual(self.send_and_run("say: orchard"), [])
        result_path = store.turn_directory(self.campaign, "alpha", 1) / "result.json"
        result = engine.read_result(self.campaign, "alpha", 1)
        peak = {"processes": 4, "cpu_percent": 225, "cpu_seconds": 8.5, "memory_bytes": 320 * 1024**2}

        def show():
            output = io.StringIO()
            with mock.patch.dict(os.environ, {"HAMMER_HOME": str(self.home)}), contextlib.redirect_stdout(output):
                self.assertEqual(cli.main(["agent", "show", "work", "alpha", "--turn", "1"]), 0)
            written = output.getvalue()
            self.assertIn("turn 1 of 1: completed", written)
            self.assertIn("say: orchard", written)
            return written

        store.write_state(result_path, engine.RESULT_FORMAT, {**result, "load_peak": peak})
        with self.subTest(case="turn data"):
            self.assertEqual(view.turn(self.campaign, "alpha", 1)["load_peak"], peak)
        with self.subTest(case="page label"):
            self.assertIn("Peak job load", view.page())
        written = show()
        for piece in ("Peak job load", "4 processes (sampled)", "225% of one core (sampled peak)", "8.5 s used", "320 MiB committed (OS peak)"):
            with self.subTest(figure=piece):
                self.assertIn(piece, written)

        for saved in ({**result, "load_peak": None}, {key: value for key, value in result.items() if key != "load_peak"}):
            with self.subTest(peak_field_present="load_peak" in saved):
                store.write_state(result_path, engine.RESULT_FORMAT, saved)
                self.assertIn("Peak job load: not available", show())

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

    def test_the_status_command_says_whether_an_engine_runs_and_what_a_cut_off_turn_needs(self):
        def last_line():
            output = io.StringIO()
            with mock.patch.dict(os.environ, {"HAMMER_HOME": str(self.home)}), contextlib.redirect_stdout(output):
                self.assertEqual(cli.main(["campaign", "status", "work"]), 0)
            return output.getvalue().splitlines()[-1]

        self.assertEqual(last_line(), "No engine is running this campaign.")
        store.queue(self.campaign, "alpha", "say: one")
        self.assertEqual(last_line(), "No engine is running this campaign. Queued input waits until you start one: hammer run work")
        with engine.Lock(self.campaign):
            self.assertEqual(last_line(), f"An engine is running this campaign: process {os.getpid()}.")
        # What a killed engine leaves: an agent marked running and no engine.
        agent = store.read_agent(self.campaign, "alpha")
        agent.update(status="running", running={"turn": 1, "started": store.now()})
        store.write_agent(self.campaign, agent)
        self.assertEqual(
            last_line(),
            "No engine is running this campaign. A turn shown as running was cut off when its engine stopped: "
            "hammer run work records it as interrupted, and hammer agent retry then gives the agent its input again.",
        )
        lock = self.campaign.directory / "engine.lock"
        store.write_state(lock, engine.LOCK_FORMAT, {"pid": 4242, "host": "another-machine", "started": store.now()})
        self.assertEqual(last_line(), "The campaign's engine record names process 4242 on another-machine; whether it still runs cannot be told from this machine.")

    def test_stopping_a_turn_from_the_command_line_needs_a_running_turn(self):
        output, errors = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"HAMMER_HOME": str(self.home)}), contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            status = cli.main(["agent", "stop", "work", "alpha"])
        self.assertEqual((status, output.getvalue(), errors.getvalue()), (1, "", "hammer: agent alpha is idle, not running; there is no turn to stop\n"))


if __name__ == "__main__":
    unittest.main()
