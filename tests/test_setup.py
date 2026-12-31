"""First-run setup: what it asks, what it saves, and what it never touches."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from prompt_toolkit.application import create_app_session  # noqa: E402
from prompt_toolkit.data_structures import Size  # noqa: E402
from prompt_toolkit.input import create_pipe_input  # noqa: E402
from prompt_toolkit.output.vt100 import Vt100_Output  # noqa: E402

from stationcrew import agents, chats, cli, commands, paths, security, server, setup_flow, team, upgrade, voice  # noqa: E402

TEAM = ["orchestrator", "researcher", "planner", "implementer", "tester"]
DOWN = "\x1b[B"


class SetupTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.home, self.work = base / "home", base / "work"
        self.work.mkdir()
        self.config, state = self.home / "agents.json", self.home / "state"
        self.installed = ["claude", "codex"]
        self.started: list[str] = []
        for target, name, value in (
            *((module, "CONFIG_PATH", self.config) for module in (paths, agents, commands, team)),
            *((module, "ROOT", self.home) for module in (paths, agents, team)),
            *((module, "STATE_DIR", state) for module in (paths, agents, team)),
            (agents, "LOOP_PATH", state / "loop.json"),
            (team, "TIMELINE_PATH", state / "timeline.jsonl"),
            (agents, "which_runtime", self.which),
            (agents, "list_skills", lambda runtime=None, project=None, further=None: []),
            (agents, "start_all", lambda: self.started.append("agents")),
            (security, "token", lambda: "token"),
            (upgrade, "copy_old_data", lambda: False),
            (upgrade, "port_in_use", lambda port: False),
            (cli, "first_project", lambda: self.work),
            (setup_flow, "interactive", lambda: True),
            (voice, "VOICE", self.home / "voice"),
            (voice, "unsupported", lambda: "system"),
        ):
            self.patch(target, name, value)
        patch = mock.patch("uvicorn.run", lambda *args, **kwargs: self.started.append("server"))
        patch.start()
        self.addCleanup(patch.stop)

    def patch(self, target: object, name: str, value: object) -> None:
        patch = mock.patch.object(target, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def which(self, provider: str) -> str:
        if provider not in self.installed:
            raise agents.AgentError(f"{provider} CLI not found or not runnable")
        return provider

    def run_cli(self, *argv: str, keys: str = "") -> tuple[int, str]:
        """The exit code and everything printed, with the keys typed into the real prompt."""
        out, screen = io.StringIO(), io.StringIO()
        out.reconfigure = lambda **kwargs: None
        code = 0
        with (
            create_pipe_input() as pipe,
            create_app_session(input=pipe, output=Vt100_Output(screen, lambda: Size(rows=40, columns=120))),
            mock.patch.object(sys, "argv", ["stationcrew", *argv]),
            mock.patch.dict("os.environ", {"TERM": "xterm"}),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(out),
        ):
            pipe.send_text(keys)
            try:
                cli.main()
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 1
                if isinstance(exc.code, str):
                    out.write(exc.code)
        self.screen = screen.getvalue()
        return code, out.getvalue()

    def settings(self) -> dict:
        return json.loads(self.config.read_text(encoding="utf-8"))

    def roster(self) -> dict[str, str]:
        return {item["name"]: item["runtime"] for item in self.settings()["agents"] if not item.get("killed")}

    def master(self) -> dict:
        return next(item for item in self.settings()["agents"] if item["name"] == "orchestrator")

    def save(self, *names: str, **extra: object) -> None:
        """Settings of an existing user, on Claude Code."""
        self.home.mkdir(exist_ok=True)
        samples = {item["name"]: item for item in agents.sample_config()["agents"]}
        items = [samples.get(name) or {"name": name, "runtime": "claude", "role": name} for name in names]
        self.config.write_text(json.dumps({"agents": items, **extra}), encoding="utf-8")

    # --- first run -----------------------------------------------------------

    def test_two_enters_give_the_default_team_on_the_first_provider(self) -> None:
        code, out = self.run_cli(keys="\r\r")
        self.assertEqual((code, self.started), (0, ["agents", "server"]))
        self.assertEqual(self.roster(), dict.fromkeys(TEAM, "claude"))
        cfg = self.settings()
        self.assertEqual((cfg["default_provider"], cfg["project"], "setup" in cfg), ("claude", str(self.work), False))
        for text in (
            "Welcome to stationcrew. Two quick choices, and you can change both later.",
            "  Claude Code    found\n  Codex          found\n  Cursor         not found\n",
            "1 of 2  Which provider should be your default? Your master agent uses it.\n  Claude Code\n",
            f"Ready\n  Default provider  Claude Code\n  Start             Default team\n  Folder            {self.work}\n",
            "Open stationcrew: http://127.0.0.1:",
        ):
            self.assertIn(text, out)
        self.assertIn("  > ", self.screen)
        self.assertIn(setup_flow.HINT, self.screen)
        self.assertNotIn("?1 of 2", self.screen)

    def test_talking_is_asked_last_and_not_preselected(self) -> None:
        self.patch(voice, "unsupported", lambda: "")
        self.patch(voice, "missing", lambda: {"model": (self.home, [{"size": 204_000_000}])})
        code, out = self.run_cli(keys="\r\r\r")
        self.assertEqual((code, "voice" in self.settings()), (0, False))
        self.assertIn("Three quick choices", out)
        self.assertIn("3 of 3  Do you want to talk to your agents instead of typing?\n  Not now", out)
        self.assertNotIn("Voice  ", out)
        self.config.unlink()
        self.installed = ["codex"]
        code, out = self.run_cli(keys="\r2\r")
        self.assertIn("Two quick choices", out)
        self.assertIn("2 of 2  Do you want to talk", out)
        self.assertIn("Downloads 204 MB", out)
        self.assertIn("  Voice             Downloads while you work.", out)
        self.assertEqual(self.settings()["voice"], voice.WANTED)
        # The download starts with stationcrew, and only once.
        with mock.patch.object(voice, "install") as install:
            voice.begin()
            voice.begin()
        self.assertEqual((install.call_count, self.settings()["voice"]), (1, True))
        # Cancelling the last question saves nothing either.
        self.config.unlink()
        self.assertIn("Nothing was saved", self.run_cli(keys="\r\x03")[1])
        self.assertFalse(self.config.exists())

    def test_arrows_and_number_keys_move_and_only_enter_chooses(self) -> None:
        self.run_cli(keys=f"{DOWN}\r2\r")
        self.assertEqual(self.roster(), {"orchestrator": "codex"})
        self.config.unlink()
        self.run_cli(keys="21\r12\r")
        self.assertEqual(self.roster(), {"orchestrator": "claude"})

    def test_one_provider_skips_the_first_question(self) -> None:
        self.installed = ["codex"]
        code, out = self.run_cli(keys="\r")
        self.assertEqual(code, 0)
        self.assertEqual(self.roster(), dict.fromkeys(TEAM, "codex"))
        self.assertIn("Your default provider is Codex, the only one found.", out)
        self.assertNotIn("1 of 2", out)

    def test_no_provider_shows_links_and_saves_nothing(self) -> None:
        self.installed = []
        for argv in ((), ("setup",), ("setup", "--start", "team")):
            code, out = self.run_cli(*argv)
            self.assertEqual(code, 1)
            self.assertIn("No provider found. stationcrew needs at least one of these:", out)
            for provider in agents.PROVIDERS:
                self.assertIn(provider.install, out)
            self.assertIn("Install one, then run stationcrew again.", out)
        self.assertEqual(self.started, [])
        self.assertFalse(self.home.exists())

    def test_cancelling_either_question_saves_nothing(self) -> None:
        for keys in ("\x03", "\r\x03"):
            code, out = self.run_cli(keys=keys)
            self.assertEqual(code, 1)
            self.assertIn("Setup cancelled. Nothing was saved.", out)
            self.assertNotIn("Traceback", out)
        self.assertEqual(self.started, [])
        self.assertFalse(self.home.exists())

    def test_without_a_terminal_it_asks_nothing(self) -> None:
        self.patch(setup_flow, "interactive", lambda: False)
        self.installed = ["codex", "cursor"]
        code, out = self.run_cli()
        self.assertEqual((code, self.started), (0, ["agents", "server"]))
        self.assertEqual(self.roster(), dict.fromkeys(TEAM, "codex"))
        self.assertIn('Using the default team on Codex. Run "stationcrew setup" to change this.', out)

    def test_without_a_terminal_or_provider_it_starts_and_asks_next_time(self) -> None:
        self.installed = []
        with mock.patch.object(setup_flow, "interactive", lambda: False):
            code, out = self.run_cli()
        self.assertEqual((code, self.started), (0, ["agents", "server"]))
        self.assertIn("No provider found. Agents can't answer until you install one.", out)
        self.assertEqual(self.settings()["project"], str(self.work))
        self.installed = ["cursor"]
        _, out = self.run_cli(keys="\r")
        self.assertIn("Welcome to stationcrew. One quick choice", out)
        self.assertEqual(self.roster(), dict.fromkeys(TEAM, "cursor"))

    def test_another_command_first_does_not_hide_setup(self) -> None:
        code, _ = self.run_cli("status")
        self.assertEqual((code, self.settings()["setup"]), (0, "pending"))
        _, out = self.run_cli(keys="2\r\r")
        self.assertIn("1 of 2", out)
        self.assertEqual(self.roster(), dict.fromkeys(TEAM, "codex"))

    def test_setup_keeps_agents_made_before_it_was_finished(self) -> None:
        self.run_cli("status")
        cfg = self.settings()
        cfg["agents"].append({"name": "designer", "runtime": "claude", "role": "designer"})
        next(item for item in cfg["agents"] if item["name"] == "tester")["instructions"] = "Mine."
        cfg["agents"].append({"name": "planner-c1", "alias": "planner", "chat": "1", "runtime": "claude", "preset": "planner"})
        self.config.write_text(json.dumps(cfg), encoding="utf-8")
        self.run_cli("setup", "--provider", "codex", "--start", "master")
        self.assertEqual(
            self.roster(),
            {"orchestrator": "codex", "planner": "codex", "tester": "codex", "designer": "claude", "planner-c1": "claude"},
        )

    def test_master_only_keeps_a_default_agent_that_has_a_session(self) -> None:
        self.run_cli("status")
        agents.write_state("researcher", {**agents.read_state("researcher"), "session_id": "s1"})
        agents.write_state("planner", agents.read_state("planner"))
        self.run_cli("setup", "--provider", "claude", "--start", "master")
        self.assertEqual(self.roster(), dict.fromkeys(["orchestrator", "researcher"], "claude"))
        self.assertEqual(agents.read_state("researcher")["session_id"], "s1")

    def test_only_a_choice_overrides_changes_made_before_setup(self) -> None:
        def prepare() -> None:
            self.config.unlink(missing_ok=True)
            self.run_cli("status")
            cfg = self.settings()
            by_name = {item["name"]: item for item in cfg["agents"]}
            by_name["researcher"].update(runtime="cursor", model="m1", effort="high")
            by_name["tester"]["killed"] = True
            self.config.write_text(json.dumps(cfg), encoding="utf-8")

        self.installed = ["codex", "cursor"]
        for argv in ((), ("setup",)):
            prepare()
            with mock.patch.object(setup_flow, "interactive", lambda: False):
                self.assertEqual(self.run_cli(*argv)[0], 0)
            self.assertEqual(
                self.roster(),
                {"orchestrator": "codex", "researcher": "cursor", "planner": "codex", "implementer": "codex"},
            )
            researcher = next(item for item in self.settings()["agents"] if item["name"] == "researcher")
            self.assertEqual((researcher["model"], researcher["effort"]), ("m1", "high"))
            self.assertNotIn("setup", self.settings())
        prepare()
        self.run_cli("setup", "--provider", "codex", "--start", "team")
        self.assertEqual(self.roster(), dict.fromkeys(TEAM, "codex"))

    def test_existing_settings_are_left_alone(self) -> None:
        self.save("orchestrator")
        before = self.config.read_bytes()
        code, out = self.run_cli()
        self.assertEqual((code, self.started), (0, ["agents", "server"]))
        self.assertNotIn("Welcome", out)
        self.assertEqual(self.config.read_bytes(), before)

    def test_numbers_work_where_the_prompt_cannot_draw(self) -> None:
        self.patch(setup_flow, "_arrow_prompt", mock.Mock(side_effect=OSError("no console")))
        with mock.patch("builtins.input", side_effect=["7", "x", "2", ""]) as typed:
            code, out = self.run_cli()
        self.assertEqual((code, typed.call_count), (0, 4))
        self.assertIn("  1  Claude Code\n  2  Codex\n", out)
        self.assertEqual(out.count("Type a number from 1 to 2."), 2)
        self.assertEqual(self.roster(), dict.fromkeys(TEAM, "codex"))
        self.config.unlink()
        for stop in (KeyboardInterrupt, EOFError):
            with mock.patch("builtins.input", side_effect=stop):
                code, out = self.run_cli()
            self.assertEqual(code, 1)
            self.assertIn("Setup cancelled. Nothing was saved.", out)
        self.assertFalse(self.config.exists())

    # --- flags ---------------------------------------------------------------

    def test_flags_ask_nothing_and_do_not_start_the_server(self) -> None:
        self.patch(setup_flow, "choose", mock.Mock(side_effect=AssertionError("asked")))
        code, out = self.run_cli("setup", "--provider", "codex", "--start", "master")
        self.assertEqual((code, self.started), (0, []))
        self.assertEqual(self.roster(), {"orchestrator": "codex"})
        self.assertTrue(out.endswith("Start it with: stationcrew\n"))

    def test_a_wrong_or_missing_provider_saves_nothing(self) -> None:
        code, out = self.run_cli("setup", "--provider", "gemini", "--start", "team")
        self.assertNotEqual(code, 0)
        self.assertIn("gemini", out)
        code, out = self.run_cli("setup", "--provider", "cursor", "--start", "team")
        self.assertEqual(code, 1)
        self.assertIn("Cursor was not found", out)
        self.assertFalse(self.home.exists())
        self.save(*TEAM)
        before = self.config.read_bytes()
        self.assertEqual(self.run_cli("setup", "--provider", "cursor")[0], 1)
        self.assertEqual(self.config.read_bytes(), before)

    def test_flags_never_remove_an_existing_agent(self) -> None:
        self.save(*TEAM, "designer")
        self.run_cli("setup", "--provider", "codex", "--start", "master")
        self.assertEqual(self.roster(), {**dict.fromkeys([*TEAM, "designer"], "claude"), "orchestrator": "codex"})

    # --- run again -----------------------------------------------------------

    def test_changing_the_default_provider_changes_only_the_master(self) -> None:
        self.save(*TEAM, "designer")
        code, out = self.run_cli("setup", keys="\r2\r")
        self.assertEqual((code, self.started), (0, []))
        self.assertIn("You have 6 agents. Setup keeps all of them.", out)
        self.assertIn("Your default provider is now Codex.", out)
        self.assertIn("Start it with: stationcrew", out)
        self.assertEqual(self.roster(), {**dict.fromkeys([*TEAM, "designer"], "claude"), "orchestrator": "codex"})
        self.assertEqual(self.settings()["default_provider"], "codex")

    def test_started_chats_keep_their_provider(self) -> None:
        self.save(*TEAM)
        chat = chats.create_chat("Hello", str(self.work))["id"]
        name = agents.add_chat_member(chat, "master", "claude", preset="orchestrator")
        self.run_cli("setup", "--provider", "codex")
        self.assertEqual(agents.with_model(agents.require_agent(name))["runtime"], "claude")

    def test_cancel_and_ctrl_c_change_nothing(self) -> None:
        self.save(*TEAM)
        before = self.config.read_bytes()
        self.assertEqual(self.run_cli("setup", keys="3\r")[0], 0)
        self.assertEqual(self.run_cli("setup", keys="\r\x03")[0], 1)
        self.assertEqual(self.config.read_bytes(), before)

    def test_a_busy_master_stops_the_change(self) -> None:
        self.save(*TEAM)
        before = self.config.read_bytes()
        with mock.patch.object(agents, "agent_is_busy", return_value=True):
            code, out = self.run_cli("setup", keys="\r2\r")
        self.assertEqual(code, 1)
        self.assertIn("orchestrator is busy; wait before changing it", out)
        self.assertEqual(self.config.read_bytes(), before)

    def test_missing_agents_are_added_and_removed_ones_come_back_as_they_were(self) -> None:
        self.save("orchestrator", "researcher", "implementer", "designer", default_provider="codex")
        cfg = self.settings()
        cfg["agents"][1].update(killed=True, instructions="Mine.")
        self.config.write_text(json.dumps(cfg), encoding="utf-8")
        _, out = self.run_cli("setup", keys="2\r")
        self.assertIn("Added researcher, planner and tester. Your other agents are unchanged.", out)
        self.assertEqual(
            self.roster(),
            {"orchestrator": "claude", "researcher": "codex", "implementer": "claude", "designer": "claude", "planner": "codex", "tester": "codex"},
        )
        self.assertEqual(self.settings()["agents"][1]["instructions"], "Mine.")
        self.assertIn("No default agents are missing.", self.run_cli("setup", keys="2\r")[1])

    def test_adding_agents_keeps_what_a_server_saves_during_the_check(self) -> None:
        self.save("orchestrator")

        def slow_check(provider: str) -> str:
            self.config.write_text(json.dumps({**self.settings(), "permissions": "full"}), encoding="utf-8")
            return self.which(provider)

        self.patch(agents, "which_runtime", slow_check)
        self.run_cli("setup", "--start", "team")
        self.assertEqual(self.settings().get("permissions"), "full")
        self.assertEqual(list(self.roster()), TEAM)

    def test_adding_agents_saves_nothing_if_the_provider_cannot_run(self) -> None:
        self.save("orchestrator", default_provider="cursor")
        before = self.config.read_bytes()
        code, out = self.run_cli("setup", "--start", "team")
        self.assertEqual(code, 1)
        self.assertIn("Cursor was not found", out)
        self.assertEqual(self.config.read_bytes(), before)

    def test_a_master_with_another_name_is_not_doubled(self) -> None:
        self.save("boss")
        cfg = self.settings()
        cfg["agents"][0]["role"] = "orchestrator"
        self.config.write_text(json.dumps(cfg), encoding="utf-8")
        self.run_cli("setup", "--start", "team")
        self.assertEqual(list(self.roster()), ["boss", *TEAM[1:]])

    # --- the master ----------------------------------------------------------

    def master_prompt(self) -> str:
        chat = chats.create_chat("Hello", str(self.work))["id"]
        name = agents.add_chat_member(chat, "master", self.master()["runtime"], preset="orchestrator")
        return agents.role_prompt(agents.with_model(agents.require_agent(name)), "Hello")

    def test_a_lone_master_never_hears_of_other_agents(self) -> None:
        self.run_cli("setup", "--provider", "codex", "--start", "master")
        for prompt in (self.master_prompt(), agents.role_prompt(agents.require_agent("orchestrator"), "Hello")):
            for name in TEAM[1:]:
                self.assertNotIn(name, prompt.lower())
        self.run_cli("setup", "--start", "team")
        self.assertEqual(self.master()["instructions"], agents.sample_config()["agents"][0]["instructions"])
        self.assertIn("If tester reports STATUS: fix_requested, hand off implementer.", self.master_prompt())

    def test_an_agent_with_both_roles_is_not_told_to_hand_off_to_itself(self) -> None:
        self.save("orchestrator", "builder")
        agents.update_agent("builder", role="implementer and tester")
        self.assertNotIn("If builder reports", self.master_prompt())

    def test_an_edited_master_keeps_its_instructions(self) -> None:
        self.run_cli("setup", "--provider", "codex", "--start", "master")
        agents.update_agent("orchestrator", instructions="Be brief.")
        self.run_cli("setup", "--start", "team")
        self.assertEqual(self.master()["instructions"], "Be brief.")

    def test_created_agents_use_the_default_provider_and_leave_a_note(self) -> None:
        self.save("orchestrator", default_provider="codex")
        chat = chats.create_chat("Hello", str(self.work))["id"]
        agents.add_chat_member(chat, "master", "claude", preset="orchestrator")
        agents.run_chat_command(chat, commands.parse_reply("CREATE designer\nROLE: designer\nINSTRUCTIONS: Draw."))
        agents.run_chat_command(chat, commands.parse_reply("CREATE writer\nRUNTIME: claude\nROLE: writer"))
        agents.execute_command(commands.parse_reply("CREATE painter\nROLE: painter"))
        roster = self.roster()
        self.assertEqual([roster[name] for name in ("designer", "writer", "painter")], ["codex", "claude", "codex"])
        note = chats.read_events(chat)[0]
        self.assertEqual((note["kind"], note["text"]), ("note", "Added designer (designer) to your agents. Every chat can use it."))

    def test_without_a_default_created_agents_use_the_masters_provider(self) -> None:
        self.save("orchestrator")
        chat = chats.create_chat("Hello", str(self.work))["id"]
        agents.add_chat_member(chat, "master", "claude", preset="orchestrator")
        chats.update_chat(chat, models={"master": {"runtime": "codex", "model": ""}})
        agents.run_chat_command(chat, commands.parse_reply("CREATE designer\nROLE: designer"))
        agents.execute_command(commands.parse_reply("CREATE painter\nROLE: painter"))
        self.assertEqual((self.roster()["designer"], self.roster()["painter"]), ("codex", "claude"))

    def test_saved_commands_get_the_new_create_help_unless_edited(self) -> None:
        create = {"name": "CREATE", "action": "create", "usage": "CREATE <agent>", "enabled": True}
        self.save("orchestrator", commands=[{**create, "help": commands.OLD_CREATE_HELP}])
        self.assertIn("is optional", commands.protocol_text())
        self.save("orchestrator", commands=[{**create, "help": "My help."}])
        self.assertIn("My help.", commands.protocol_text())

    # --- providers -----------------------------------------------------------

    def test_a_new_provider_in_the_list_appears_in_setup(self) -> None:
        self.patch(agents, "PROVIDERS", [*agents.PROVIDERS, agents.Provider("other", "Other", "https://example.com/other")])
        self.installed = ["claude", "other"]
        _, out = self.run_cli(keys="2\r\r")
        self.assertIn("  Other          found", out)
        self.assertEqual(self.roster(), dict.fromkeys(TEAM, "other"))
        self.config.unlink()
        self.installed = []
        self.assertIn("https://example.com/other", self.run_cli()[1])

    def test_pipes_and_the_empty_device_are_not_terminals(self) -> None:
        with open("NUL" if sys.platform == "win32" else "/dev/null", encoding="utf-8") as empty:
            self.assertFalse(setup_flow._is_terminal(empty))
        self.assertFalse(setup_flow._is_terminal(None))
        self.assertFalse(setup_flow._is_terminal(io.StringIO()))


if __name__ == "__main__":
    unittest.main()
