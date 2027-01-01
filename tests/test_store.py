import contextlib
import io
import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from hammer import cli, store


class StoreCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name) / "home"
        self.workspace = Path(temporary.name) / "workspace"
        self.home.mkdir()
        self.workspace.mkdir()

    def profiles(self, text, directory=None):
        (directory or self.home).joinpath("config.toml").write_text(text, encoding="utf-8")

    def campaign(self):
        return store.create_campaign(self.home, "work", self.workspace)


class HomeTests(unittest.TestCase):
    def test_the_home_is_the_variable_when_set_and_a_folder_beside_the_program_otherwise(self):
        self.assertEqual(store.home({"HAMMER_HOME": "/somewhere/else"}), Path(os.path.abspath("/somewhere/else")))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            # A copy of the source tree keeps its data at the top of the copy.
            (root / "copy" / "src" / "hammer").mkdir(parents=True)
            (root / "copy" / "pyproject.toml").write_text("", encoding="utf-8")
            module = root / "copy" / "src" / "hammer" / "store.py"
            self.assertEqual(store.home({}, module), root / "copy" / ".hammer")
            self.assertEqual(store.home({"HAMMER_HOME": ""}, module), root / "copy" / ".hammer")
            # The package folder copied alone keeps it beside the package.
            (root / "tools" / "hammer").mkdir(parents=True)
            self.assertEqual(store.home({}, root / "tools" / "hammer" / "store.py"), root / "tools" / ".hammer")
            # The single-file build keeps it beside the file.
            (root / "one").mkdir()
            (root / "one" / "hammer.pyz").write_bytes(b"")
            self.assertEqual(store.home({}, root / "one" / "hammer.pyz" / "hammer" / "store.py"), root / "one" / ".hammer")
            # Installed into Python's own package folder, the data stays out of it.
            (root / "python" / "Lib" / "site-packages" / "hammer").mkdir(parents=True)
            self.assertEqual(store.home({}, root / "python" / "Lib" / "site-packages" / "hammer" / "store.py"), Path.home() / ".hammer")

    def test_a_relative_home_is_made_absolute_because_agents_work_in_another_directory(self):
        self.assertEqual(store.home({"HAMMER_HOME": "records"}), Path.cwd() / "records")
        with tempfile.TemporaryDirectory() as directory:
            before = os.getcwd()
            os.chdir(directory)
            try:
                os.mkdir("records")
                campaign = store.create_campaign("records", "work", directory)
                self.assertTrue(campaign.directory.is_absolute())
                self.assertTrue(store.open_campaign("records", "work").directory.is_absolute())
            finally:
                os.chdir(before)


class CampaignTests(StoreCase):
    def test_a_campaign_keeps_its_workspace_and_settings(self):
        store.create_campaign(self.home, "work", self.workspace, time_limit_minutes=30, concurrency=2, allow_all_tools=True)

        campaign = store.open_campaign(self.home, "work")

        self.assertEqual(campaign.workspace, str(self.workspace.resolve()))
        self.assertEqual((campaign.time_limit_seconds, campaign.concurrency, campaign.allow_all_tools), (1800, 2, True))
        self.assertEqual(store.campaigns(self.home), ["work"])

    def test_new_campaigns_default_to_two_hours_four_turns_and_full_access(self):
        campaign = self.campaign()
        self.assertEqual((campaign.time_limit_seconds, campaign.concurrency, campaign.allow_all_tools), (7200, 4, True))
        self.assertTrue(store.open_campaign(self.home, "work").allow_all_tools)

    def test_existing_campaigns_keep_restricted_access_even_with_no_recorded_setting(self):
        campaign = store.create_campaign(self.home, "old", self.workspace, allow_all_tools=False)
        self.assertFalse(store.open_campaign(self.home, "old").allow_all_tools)
        path = campaign.directory / "campaign.json"
        record = json.loads(path.read_text(encoding="utf-8"))
        del record["settings"]["allow_all_tools"]
        path.write_text(json.dumps(record), encoding="utf-8")
        self.assertFalse(store.open_campaign(self.home, "old").allow_all_tools)
        self.assertNotIn("allow_all_tools", path.read_text(encoding="utf-8"))

    def test_names_that_are_not_plain_hyphenated_words_are_refused(self):
        for name in ("Work", "two words", "-lead", "trail-", "a--b", "../up", "", "x" * 65):
            with self.subTest(name=name), self.assertRaises(store.StoreError):
                store.create_campaign(self.home, name, self.workspace)

    def test_a_campaign_is_not_created_twice_or_for_a_missing_workspace(self):
        self.campaign()
        with self.assertRaisesRegex(store.StoreError, "already exists"):
            self.campaign()
        with self.assertRaisesRegex(store.StoreError, "is not a directory"):
            store.create_campaign(self.home, "other", self.workspace / "missing")

    def test_a_directory_left_by_a_creation_that_was_stopped_does_not_keep_the_name(self):
        # Stopped after making the directories and before writing the record: nothing lists it, and it must not refuse its name for good.
        (self.home / "campaigns" / "work" / "agents").mkdir(parents=True)
        self.assertEqual(store.campaigns(self.home), [])
        campaign = self.campaign()
        self.assertEqual(store.campaigns(self.home), ["work"])
        # A directory that holds a file is somebody's, whatever it lacks.
        (self.home / "campaigns" / "other").mkdir()
        (self.home / "campaigns" / "other" / "notes.txt").write_text("kept", encoding="utf-8")
        with self.assertRaisesRegex(store.StoreError, "already exists"):
            store.create_campaign(self.home, "other", self.workspace)
        self.profiles('[profiles.main]\nprovider = "copilot"\nmodel = "model-a"\n')
        (store.agent_directory(campaign, "alpha") / "inbox").mkdir(parents=True)
        self.assertFalse(store.has_agent(campaign, "alpha"))
        store.add_agent(campaign, "alpha", "main")
        self.assertEqual([agent["name"] for agent in store.agents(campaign)], ["alpha"])

    def test_of_several_who_add_an_agent_of_one_name_at_once_one_succeeds_and_the_others_are_refused(self):
        self.profiles('[profiles.main]\nprovider = "copilot"\nmodel = "model-a"\n')
        campaign = self.campaign()
        outcomes, start = [], threading.Barrier(6)

        def add():
            start.wait()
            try:
                store.add_agent(campaign, "alpha", "main")
                outcomes.append("added")
            except store.StoreError as exc:
                outcomes.append(str(exc))

        threads = [threading.Thread(target=add) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(outcomes), ["added"] + ["an agent named alpha already exists in campaign work"] * 5)
        self.assertEqual(store.read_agent(campaign, "alpha")["status"], "idle")

    def test_an_unknown_campaign_names_the_ones_that_exist(self):
        self.campaign()
        with self.assertRaisesRegex(store.StoreError, "no campaign named other .*campaigns there: work"):
            store.open_campaign(self.home, "other")

    def test_a_state_file_of_another_format_or_version_is_refused_and_left_unchanged(self):
        campaign = self.campaign()
        path = campaign.directory / "campaign.json"
        valid = json.loads(path.read_text(encoding="utf-8"))
        store.open_campaign(self.home, "work")
        texts = [json.dumps({**valid, "version": 2}), json.dumps({**valid, "format": "something else"}), "[1, 2]", "not json"]
        for text in texts:
            with self.subTest(text=text):
                path.write_text(text, encoding="utf-8")
                with self.assertRaisesRegex(store.StoreError, "left unchanged"):
                    store.open_campaign(self.home, "work")
                self.assertEqual(path.read_text(encoding="utf-8"), text)

    def test_a_setting_of_the_wrong_kind_is_refused_by_name_and_never_converted(self):
        campaign = self.campaign()
        path = campaign.directory / "campaign.json"
        valid = json.loads(path.read_text(encoding="utf-8"))
        cases = {
            "allow_all_tools": ["false", 1, None],
            "concurrency": [0, -1, True, 2.0, "4"],
            "turn_time_limit_seconds": [0, -5, "60", True, float("inf"), float("nan")],
            "renew_after_turns": [0, "40", True],
            "renew_after_compactions": [0, 1.5],
        }
        for key, values in cases.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    text = json.dumps({**valid, "settings": {**valid["settings"], key: value}})
                    path.write_text(text, encoding="utf-8")
                    with self.assertRaisesRegex(store.StoreError, f"settings.{key} is .* but must be .*left unchanged"):
                        store.open_campaign(self.home, "work")
                    self.assertEqual(path.read_text(encoding="utf-8"), text)
        for key in ("concurrency", "turn_time_limit_seconds"):
            with self.subTest(missing=key):
                settings = {name: value for name, value in valid["settings"].items() if name != key}
                path.write_text(json.dumps({**valid, "settings": settings}), encoding="utf-8")
                with self.assertRaisesRegex(store.StoreError, f"settings.{key} is missing"):
                    store.open_campaign(self.home, "work")
        for change, message in (({"name": "other"}, "names campaign 'other'"), ({"workspace": 5}, "workspace must be a directory path"), ({"settings": []}, "settings is missing")):
            with self.subTest(change=change):
                path.write_text(json.dumps({**valid, **change}), encoding="utf-8")
                with self.assertRaisesRegex(store.StoreError, message):
                    store.open_campaign(self.home, "work")

    def test_a_campaign_made_before_sessions_were_renewed_opens_with_the_default_limits(self):
        campaign = self.campaign()
        path = campaign.directory / "campaign.json"
        valid = json.loads(path.read_text(encoding="utf-8"))
        settings = {name: value for name, value in valid["settings"].items() if not name.startswith("renew_")}
        path.write_text(json.dumps({**valid, "settings": settings}), encoding="utf-8")

        opened = store.open_campaign(self.home, "work")

        self.assertEqual((opened.renew_after_turns, opened.renew_after_compactions), (40, 3))

    def test_the_renewal_limits_are_kept(self):
        store.create_campaign(self.home, "work", self.workspace, renew_after_turns=12, renew_after_compactions=1)
        opened = store.open_campaign(self.home, "work")
        self.assertEqual((opened.renew_after_turns, opened.renew_after_compactions), (12, 1))
        with self.assertRaisesRegex(store.StoreError, "at least 1"):
            store.create_campaign(self.home, "other", self.workspace, renew_after_turns=0)


class ProfileTests(StoreCase):
    def test_a_profile_names_a_tool_a_model_and_optionally_an_effort(self):
        self.profiles('[profiles.driver]\nprovider = "copilot"\nmodel = "model-a"\neffort = "high"\n[profiles.checker]\nprovider = "claude"\nmodel = "model-b"\n')

        found = store.profiles(self.campaign())

        self.assertEqual(found["driver"], store.Profile("driver", "copilot", "model-a", "high"))
        self.assertEqual(found["checker"], store.Profile("checker", "claude", "model-b", None))

    def test_a_campaigns_profile_replaces_the_home_profile_of_the_same_name_whole(self):
        campaign = self.campaign()
        self.profiles('[profiles.driver]\nprovider = "copilot"\nmodel = "model-a"\neffort = "high"\n[profiles.other]\nprovider = "codex"\nmodel = "model-c"\n')
        self.profiles('[profiles.driver]\nprovider = "claude"\nmodel = "model-b"\n', campaign.directory)

        found = store.profiles(campaign)

        self.assertEqual(found["driver"], store.Profile("driver", "claude", "model-b", None))
        self.assertEqual(found["other"].provider, "codex")

    def test_no_profile_is_shipped(self):
        self.assertEqual(store.profiles(self.campaign()), {})

    def test_a_profile_without_a_model_uses_the_one_set_for_its_tool(self):
        campaign = self.campaign()
        self.profiles('[models]\ncopilot = "model-a"\ncodex = "model-c"\n[profiles.plain]\nprovider = "copilot"\neffort = "high"\n[profiles.own]\nprovider = "copilot"\nmodel = "model-b"\n')

        self.assertEqual(store.profile(campaign, "plain"), store.Profile("plain", "copilot", "model-a", "high"))
        self.assertEqual(store.profile(campaign, "own").model, "model-b")

    def test_a_campaigns_model_for_a_tool_replaces_the_homes(self):
        campaign = self.campaign()
        self.profiles('[models]\ncopilot = "model-a"\ncodex = "model-c"\n[profiles.one]\nprovider = "copilot"\n[profiles.two]\nprovider = "codex"\n')
        self.profiles('[models]\ncopilot = "model-z"\n', campaign.directory)

        self.assertEqual(store.profile(campaign, "one").model, "model-z")
        self.assertEqual(store.profile(campaign, "two").model, "model-c")

    def test_a_profile_with_no_model_anywhere_is_refused_naming_where_to_set_one(self):
        campaign = self.campaign()
        self.profiles('[models]\ncodex = "model-c"\n[profiles.plain]\nprovider = "copilot"\n')

        with self.assertRaises(store.StoreError) as raised:
            store.profile(campaign, "plain")

        message = str(raised.exception)
        self.assertIn("no model is set for copilot: set models.copilot in", message)
        self.assertIn(str(self.home / "config.toml"), message)
        self.assertIn(str(campaign.directory / "config.toml"), message)
        self.assertIn("or a model in profile plain", message)

    def test_the_new_configuration_file_lists_every_tool_chooses_nothing_and_is_never_replaced(self):
        path = store.create_configuration(self.home)

        text = path.read_text(encoding="utf-8")
        for key in ("codex", "copilot", "claude", "antigravity", "grok"):
            self.assertIn(f'# {key} = ""', text)
        self.assertEqual(store.read_configuration([path]), ({}, {}))
        path.write_text('[models]\ncopilot = "mine"\n', encoding="utf-8")
        with self.assertRaisesRegex(store.StoreError, "already exists; it was left unchanged"):
            store.create_configuration(self.home)
        self.assertEqual(path.read_text(encoding="utf-8"), '[models]\ncopilot = "mine"\n')

    def test_a_malformed_profile_is_refused_with_its_file_and_key(self):
        campaign = self.campaign()
        path = self.home / "config.toml"
        cases = {
            '[profiles.a]\nprovider = "copilot"\nmodel = "m"\ncolor = "red"\n': "unknown key profiles.a.color",
            '[profiles.a]\nmodel = "m"\n': "profiles.a.provider is missing",
            '[models]\nnobody = "m"\n': "models.nobody is 'nobody'; known providers: codex, copilot",
            '[models]\ncopilot = ""\n': "models.copilot must be a non-empty string",
            'models = "all"\n': "models must be a table",
            '[profiles.a]\nprovider = "copilot"\nmodel = ""\n': "profiles.a.model must be a non-empty string",
            '[profiles.a]\nprovider = "copilot"\nmodel = 5\n': "profiles.a.model must be a non-empty string",
            '[profiles.a]\nprovider = "nobody"\nmodel = "m"\n': "profiles.a.provider is 'nobody'; known providers: codex, copilot",
            '[settings]\nx = 1\n': "unknown key settings",
            'profiles = "all"\n': "profiles must be a table",
            '[profiles]\na = "copilot"\n': "profiles.a must be a table",
            "[profiles.a\n": "cannot be read as TOML",
        }
        for text, message in cases.items():
            with self.subTest(text=text):
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(store.StoreError) as raised:
                    store.profiles(campaign)
                self.assertIn(str(path), str(raised.exception))
                self.assertIn(message, str(raised.exception))
                self.assertEqual(path.read_text(encoding="utf-8"), text)


class AgentTests(StoreCase):
    def setUp(self):
        super().setUp()
        self.profiles('[profiles.main]\nprovider = "copilot"\nmodel = "model-a"\n')

    def test_an_agent_needs_a_defined_profile_and_a_new_name(self):
        campaign = self.campaign()
        with self.assertRaisesRegex(store.StoreError, "no profile named missing; profiles defined: main"):
            store.add_agent(campaign, "alpha", "missing")
        store.add_agent(campaign, "alpha", "main")
        with self.assertRaisesRegex(store.StoreError, "already exists"):
            store.add_agent(campaign, "alpha", "main")
        with self.assertRaisesRegex(store.StoreError, "no agent named beta .*agents there: alpha"):
            store.read_agent(campaign, "beta")

    def test_queued_input_is_numbered_in_order_and_makes_an_idle_agent_queued(self):
        campaign = self.campaign()
        agent = store.add_agent(campaign, "alpha", "main")
        self.assertEqual(store.status(campaign, agent), "idle")

        self.assertEqual([store.queue(campaign, "alpha", text) for text in ("first", "second\n")], [1, 2])

        self.assertEqual(store.inbox(campaign, "alpha"), [1, 2])
        self.assertEqual(store.status(campaign, agent), "queued")
        inbox = store.agent_directory(campaign, "alpha") / "inbox"
        self.assertEqual((inbox / "001.md").read_bytes(), b"first\n")
        self.assertEqual((inbox / "002.md").read_bytes(), b"second\n")
        with self.assertRaisesRegex(store.StoreError, "empty"):
            store.queue(campaign, "alpha", "  \n")

    def test_a_number_is_not_used_again_after_a_turn_took_its_input(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "first")

        taken = store.take_inbox(campaign, "alpha", store.turn_directory(campaign, "alpha", 1) / "input")

        self.assertEqual(taken, [(1, "first\n")])
        self.assertEqual(store.inbox(campaign, "alpha"), [])
        self.assertEqual(store.queue(campaign, "alpha", "second"), 2)

    def test_senders_and_a_consumer_working_at_once_never_share_a_number_or_lose_an_input(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        numbers, taken, failures = [], [], []
        sending = threading.Event()

        def send(sender):
            try:
                for item in range(6):
                    numbers.append((store.queue(campaign, "alpha", f"{sender}-{item}"), f"{sender}-{item}\n"))
            except Exception as exc:  # A thread's failure must reach the test.
                failures.append(exc)

        def consume():
            turn = 0
            while not sending.is_set() or store.inbox(campaign, "alpha"):
                turn += 1
                with store.agent_lock(campaign, "alpha"):
                    taken.extend(store.take_inbox(campaign, "alpha", store.turn_directory(campaign, "alpha", turn) / "input"))

        senders = [threading.Thread(target=send, args=(sender,)) for sender in range(6)]
        consumer = threading.Thread(target=consume)
        consumer.start()
        for thread in senders:
            thread.start()
        for thread in senders:
            thread.join()
        sending.set()
        consumer.join()

        self.assertEqual(failures, [])
        self.assertEqual(sorted(number for number, _text in numbers), list(range(1, 37)))
        self.assertEqual(sorted(taken), sorted(numbers))
        self.assertEqual(store.read_agent(campaign, "alpha")["inputs"], 36)

    def test_an_input_still_being_written_is_not_in_the_inbox(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        inbox = store.agent_directory(campaign, "alpha") / "inbox"
        (inbox / "001.md.4242.tmp").write_text("half", encoding="utf-8")

        self.assertEqual(store.inbox(campaign, "alpha"), [])
        self.assertEqual(store.queue(campaign, "alpha", "whole"), 1)
        self.assertEqual(sorted(entry.name for entry in inbox.iterdir()), ["001.md", "001.md.4242.tmp"])

    def test_an_agent_made_before_inputs_were_counted_continues_from_its_records(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "first")
        store.queue(campaign, "alpha", "second")
        with store.agent_lock(campaign, "alpha"):
            store.take_inbox(campaign, "alpha", store.turn_directory(campaign, "alpha", 1) / "input")
            agent = store.read_agent(campaign, "alpha")
            del agent["inputs"]
            store.write_agent(campaign, agent)

        self.assertEqual(store.queue(campaign, "alpha", "third"), 3)

    def test_a_change_waits_for_another_process_and_gives_up_without_changing_anything(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        with mock.patch.object(store, "_GUARD_SECONDS", 0.2), store.agent_lock(campaign, "alpha"):
            with self.assertRaisesRegex(store.StoreError, "being changed by another hammer process; nothing was changed"):
                store.queue(campaign, "alpha", "text")
        self.assertEqual(store.inbox(campaign, "alpha"), [])
        self.assertEqual(store.queue(campaign, "alpha", "text"), 1)

    def test_an_agent_record_that_describes_another_agent_or_no_agent_is_refused(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.add_agent(campaign, "beta", "main")
        alpha = store.agent_directory(campaign, "alpha") / "agent.json"
        beta = store.agent_directory(campaign, "beta") / "agent.json"
        shutil.copyfile(alpha, beta)
        with self.assertRaisesRegex(store.StoreError, "name is 'alpha' where the directory is beta.*left unchanged"):
            store.read_agent(campaign, "beta")
        with self.assertRaisesRegex(store.StoreError, "name is 'alpha' where the directory is beta"):
            store.agents(campaign)
        valid = json.loads(alpha.read_text(encoding="utf-8"))
        for change, message in (
            ({"status": "sleeping"}, "status is 'sleeping'"),
            ({"turns": "3"}, "turns is not a count"),
            ({"session": 7}, "session is not an identity"),
            ({"status": "blocked"}, "status and blocked disagree"),
            ({"blocked": {"outcome": "failed"}}, "blocked does not name a turn"),
            ({"profile": None}, "profile is not a name"),
        ):
            with self.subTest(change=change):
                beta.write_text(json.dumps({**valid, "name": "beta", **change}), encoding="utf-8")
                with self.assertRaisesRegex(store.StoreError, message):
                    store.read_agent(campaign, "beta")

    def test_notes_are_kept_in_order_in_the_agents_ledger(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.note(campaign, "alpha", "Chose the queue because a socket needs a server.")
        store.note(campaign, "alpha", "  Second decision.\n")

        text = store.ledger(campaign, "alpha").read_text(encoding="utf-8")

        self.assertLess(text.index("Chose the queue because a socket needs a server."), text.index("Second decision."))
        self.assertEqual(text.count("## "), 2)

    def test_text_outside_the_console_encoding_is_stored_as_utf8(self):
        campaign = self.campaign()
        store.add_agent(campaign, "alpha", "main")
        store.queue(campaign, "alpha", "naïve → 日本語")
        self.assertEqual((store.agent_directory(campaign, "alpha") / "inbox" / "001.md").read_bytes(), "naïve → 日本語\n".encode("utf-8"))


class CommandTests(StoreCase):
    def run_cli(self, *arguments):
        output, errors = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"HAMMER_HOME": str(self.home)}), contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            status = cli.main(list(arguments))
        return status, output.getvalue(), errors.getvalue()

    def test_a_campaign_is_created_given_an_agent_and_input_and_shown(self):
        self.profiles('[profiles.main]\nprovider = "copilot"\nmodel = "model-a"\n')
        brief = self.workspace / "brief.md"
        brief.write_text("a longer brief\nwith two lines\n", encoding="utf-8")

        self.assertEqual(self.run_cli("campaign", "new", "work", "--workspace", str(self.workspace))[0], 0)
        self.assertEqual(self.run_cli("campaign", "list")[1], "work\n")
        self.assertEqual(self.run_cli("agent", "add", "work", "alpha", "--profile", "main")[0], 0)
        sent = self.run_cli("agent", "send", "work", "alpha", "one line")[1]
        self.assertEqual(
            sent.splitlines(),
            [
                "Queued input 001 for alpha",
                "No engine is running this campaign. Start the turn: hammer run work   (add --view to watch it in your browser)",
                "To take it back before then: hammer agent withdraw work alpha --input 1",
            ],
        )
        self.assertTrue(self.run_cli("agent", "send", "work", "alpha", "--file", str(brief))[1].startswith("Queued input 002 for alpha\n"))
        status, output, _errors = self.run_cli("campaign", "status", "work")

        self.assertEqual(status, 0)
        self.assertIn("alpha: queued, profile main, 0 turns", output)
        inbox = store.agent_directory(store.open_campaign(self.home, "work"), "alpha") / "inbox"
        self.assertEqual((inbox / "002.md").read_text(encoding="utf-8"), "a longer brief\nwith two lines\n")

    def test_the_configuration_is_created_and_shown(self):
        status, output, _errors = self.run_cli("config", "init")
        self.assertEqual(status, 0)
        self.assertIn(str(self.home / "config.toml"), output)
        self.assertEqual(self.run_cli("config", "init")[0], 1)

        self.profiles('[models]\ncopilot = "model-a"\n[profiles.main]\nprovider = "copilot"\n[profiles.lost]\nprovider = "grok"\n')
        status, output, _errors = self.run_cli("config", "show")

        self.assertEqual(status, 0)
        self.assertIn("  copilot: model-a\n", output)
        self.assertIn("  codex: not set\n", output)
        self.assertIn("  main: copilot, model model-a\n", output)
        self.assertIn("  lost: cannot be used: no model is set for grok", output)

    def test_mistakes_are_reported_in_one_line_with_status_1(self):
        self.profiles('[profiles.main]\nprovider = "copilot"\nmodel = "model-a"\n')
        self.run_cli("campaign", "new", "work", "--workspace", str(self.workspace))
        self.run_cli("agent", "add", "work", "alpha", "--profile", "main")
        cases = {
            ("campaign", "status", "missing"): "no campaign named missing",
            ("agent", "add", "work", "beta", "--profile", "nope"): "no profile named nope",
            ("agent", "send", "work", "alpha"): "give the input as text or with --file PATH\n  Type: hammer agent send work alpha \"what to do\"",
            ("agent", "send", "work", "alpha", "text", "--file", "x"): "give the input as text or with --file PATH, not both",
            ("agent", "add", "work", "beta"): "give the agent a role with --role: one of coordinator, coordinator-reviewer, troubleshooter, peer-writer, peer-reviewer",
            ("agent", "renew", "work", "alpha"): "alpha has no session to renew",
            ("agent", "note", "work", "alpha", "  "): "the note is empty",
            ("agent", "send", "work", "alpha", "--file", str(self.workspace / "missing.md")): "there is no file named",
            ("agent", "retry", "work", "alpha"): "alpha is idle, not blocked",
            ("run", "missing"): "no campaign named missing",
        }
        for arguments, message in cases.items():
            with self.subTest(arguments=arguments):
                status, _output, errors = self.run_cli(*arguments)
                self.assertEqual(status, 1)
                self.assertIn(message, errors)
                # One line says what is wrong; a second may name the command that puts it right.
                self.assertEqual(len([line for line in errors.splitlines() if not line.startswith("  Type: ")]), 1)

    def test_running_with_a_tool_that_is_not_installed_blocks_the_agent_and_says_why(self):
        self.profiles('[profiles.main]\nprovider = "copilot"\nmodel = "model-a"\n')
        self.run_cli("campaign", "new", "work", "--workspace", str(self.workspace))
        self.run_cli("agent", "add", "work", "alpha", "--profile", "main")
        self.run_cli("agent", "send", "work", "alpha", "hello")

        with mock.patch("hammer.providers.locate", return_value=None):
            status, output, _errors = self.run_cli("run", "work")

        self.assertEqual(status, 1)
        self.assertIn("alpha: turn 1 refused (Copilot is not installed)", output)
        self.assertIn("alpha: blocked, profile main, 1 turn\n    turn 1 refused: Copilot is not installed", output)

        self.assertEqual(self.run_cli("agent", "retry", "work", "alpha")[0], 0)
        self.assertIn("alpha: queued", self.run_cli("campaign", "status", "work")[1])
        self.assertEqual(self.run_cli("agent", "release", "work", "alpha")[2].strip(), "hammer: agent alpha is queued, not blocked")


if __name__ == "__main__":
    unittest.main()
