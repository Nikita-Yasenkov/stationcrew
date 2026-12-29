"""Public loop seams: concurrent master goals and spawning busy roles."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import agents  # noqa: E402
from stationcrew import commands  # noqa: E402
from stationcrew import team  # noqa: E402


class LoopTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        self.state = self.root / ".state"
        self.state.mkdir()
        self.config = self.root / "agents.json"
        self.config.write_text(
            json.dumps(
                {
                    "project": str(self.project),
                    "agents": [
                        {
                            "name": "orchestrator",
                            "runtime": "claude",
                            "role": "orchestrator",
                            "instructions": "Hand out work.",
                            "cwd": "workspace/orchestrator",
                        },
                        {
                            "name": "researcher",
                            "runtime": "claude",
                            "role": "researcher",
                            "instructions": "Research.",
                            "cwd": "workspace/researcher",
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )
        self._orig = {
            "agents.CONFIG_PATH": agents.CONFIG_PATH,
            "agents.STATE_DIR": agents.STATE_DIR,
            "agents.LOOP_PATH": agents.LOOP_PATH,
            "agents.ROOT": agents.ROOT,
            "team.CONFIG_PATH": team.CONFIG_PATH,
            "team.STATE_DIR": team.STATE_DIR,
            "team.TIMELINE_PATH": team.TIMELINE_PATH,
            "team.ROOT": team.ROOT,
            "commands.CONFIG_PATH": commands.CONFIG_PATH,
            "start_agent": agents.start_agent,
            "run_turn": agents.run_turn,
            "which_runtime": agents.which_runtime,
            "sync_skills": agents.sync_skills,
        }
        agents.CONFIG_PATH = self.config
        agents.STATE_DIR = self.state
        agents.LOOP_PATH = self.state / "loop.json"
        agents.ROOT = self.root
        team.CONFIG_PATH = self.config
        team.STATE_DIR = self.state
        team.TIMELINE_PATH = self.state / "timeline.jsonl"
        team.ROOT = self.root
        commands.CONFIG_PATH = self.config
        agents.start_agent = self._start_agent
        agents.run_turn = self._run_turn
        agents.which_runtime = lambda runtime: runtime
        agents.sync_skills = lambda agent: None
        self._openai_key = os.environ.get("OPENAI_API_KEY")
        self.turns: list[tuple[str, str]] = []

    def tearDown(self) -> None:
        agents.CONFIG_PATH = self._orig["agents.CONFIG_PATH"]
        agents.STATE_DIR = self._orig["agents.STATE_DIR"]
        agents.LOOP_PATH = self._orig["agents.LOOP_PATH"]
        agents.ROOT = self._orig["agents.ROOT"]
        team.CONFIG_PATH = self._orig["team.CONFIG_PATH"]
        team.STATE_DIR = self._orig["team.STATE_DIR"]
        team.TIMELINE_PATH = self._orig["team.TIMELINE_PATH"]
        team.ROOT = self._orig["team.ROOT"]
        commands.CONFIG_PATH = self._orig["commands.CONFIG_PATH"]
        agents.start_agent = self._orig["start_agent"]
        agents.run_turn = self._orig["run_turn"]
        agents.which_runtime = self._orig["which_runtime"]
        agents.sync_skills = self._orig["sync_skills"]
        if self._openai_key is None:
            os.environ.pop("OPENAI_API_KEY", None)
        else:
            os.environ["OPENAI_API_KEY"] = self._openai_key
        self.tmp.cleanup()

    def _start_agent(self, name: str, reopen_terminal: bool = False) -> dict:
        agent = agents.require_agent(name)
        state = agents.read_state(name)
        state["status"] = "idle"
        agents.write_state(name, state)
        return agents.snapshot_agent(name)

    def _run_turn(self, name: str, prompt: str) -> None:
        self.turns.append((name, prompt))
        state = agents.read_state(name)
        state["status"] = "busy"
        state["pid"] = os.getpid()
        state["last_message"] = prompt
        agents.write_state(name, state)

    def wait_turns(self) -> None:
        for worker in list(agents.WORKERS.values()):
            worker.join(timeout=2)

    def test_second_master_message_starts_another_loop(self) -> None:
        agents.send_master("Build login")
        self.wait_turns()
        first = agents.loop_snapshot()
        self.assertTrue(first["active"])
        self.assertEqual(first["goal"], "Build login")

        agents.send_master("Add a settings page")
        self.wait_turns()
        snapshot = agents.loop_snapshot()
        active = [item for item in snapshot.get("loops") or [] if item.get("active")]
        self.assertEqual(len(active), 2)
        self.assertEqual({item["goal"] for item in active}, {"Build login", "Add a settings page"})
        self.assertFalse(any(item.get("pending_user") for item in active))

    def test_busy_orchestrator_spawns_another_orchestrator(self) -> None:
        agents.send_master("Build login")
        self.wait_turns()
        agents.send_master("Add a settings page")
        self.wait_turns()
        names = {item["name"] for item in agents.list_snapshots()}
        self.assertIn("orchestrator2", names)
        active = [item for item in agents.loop_snapshot().get("loops") or [] if item.get("active")]
        orchestrators = {item["orchestrator"] for item in active}
        self.assertEqual(orchestrators, {"orchestrator", "orchestrator2"})

    def test_handoff_to_busy_researcher_spawns_clone(self) -> None:
        agents.send_master("Build login")
        self.wait_turns()
        state = agents.read_state("orchestrator")
        state["status"] = "idle"
        state["last_reply"] = "HANDOFF researcher\nTASK: Research login"
        agents.write_state("orchestrator", state)
        agents.continue_loop("orchestrator")
        self.wait_turns()

        researcher = agents.read_state("researcher")
        self.assertEqual(researcher["status"], "busy")

        agents.send_master("Add a settings page")
        self.wait_turns()
        spawned = agents.read_state("orchestrator2")
        spawned["status"] = "idle"
        spawned["last_reply"] = "HANDOFF researcher\nTASK: Research settings"
        agents.write_state("orchestrator2", spawned)
        agents.continue_loop("orchestrator2")

        names = {item["name"] for item in agents.list_snapshots()}
        self.assertIn("researcher2", names)
        second = next(
            item
            for item in agents.loop_snapshot()["loops"]
            if item.get("goal") == "Add a settings page"
        )
        self.assertEqual(second["waiting_on"], "researcher2")
        first = next(item for item in agents.loop_snapshot()["loops"] if item.get("goal") == "Build login")
        self.assertTrue(first["active"])
        self.assertEqual(first["waiting_on"], "researcher")

    def test_crashed_orchestrator_stops_the_loop_instead_of_repeating_a_handoff(self) -> None:
        agents.send_master("Build login")
        self.wait_turns()
        state = agents.read_state("orchestrator")
        state.update(status="dead", last_reply="HANDOFF researcher\nTASK: Again", last_error="exit code 1")
        agents.write_state("orchestrator", state)
        agents.continue_loop("orchestrator")
        self.wait_turns()
        self.assertEqual([name for name, _ in self.turns], ["orchestrator"])
        loop = agents.loop_snapshot()
        self.assertFalse(loop["active"])
        self.assertIn("exit code 1", loop["last_error"])

    def test_long_claude_prompt_is_not_on_the_command_line(self) -> None:
        agent = agents.require_agent("orchestrator")
        self.assertNotIn("", agents.build_command(agent, "", "session")[1:])
        seen = {}

        class Done(Exception):
            pass

        def popen(cmd, **kwargs):
            seen.update(cmd=cmd, stdin=kwargs["stdin"])
            raise Done

        original = agents.subprocess.Popen
        agents.subprocess.Popen = popen
        try:
            with self.assertRaises(Done):
                self._orig["run_turn"]("orchestrator", "x" * 20000)
        finally:
            agents.subprocess.Popen = original
        self.assertLess(len(" ".join(seen["cmd"])), 1000)
        self.assertEqual(seen["stdin"], agents.subprocess.PIPE)

    def test_master_create_command_adds_a_new_agent(self) -> None:
        agents.send_master(
            "CREATE imagegen\nRUNTIME: claude\nROLE: image generator\nINSTRUCTIONS: Generate pictures and save them under media/."
        )
        names = {item["name"] for item in agents.list_snapshots()}
        self.assertIn("imagegen", names)
        created = next(item for item in agents.list_snapshots() if item["name"] == "imagegen")
        self.assertEqual(created["role"], "image generator")
        self.assertEqual(created["runtime"], "claude")

    def test_orchestrator_create_adds_agent_and_continues(self) -> None:
        agents.send_master("Need pictures")
        self.wait_turns()
        state = agents.read_state("orchestrator")
        state["status"] = "idle"
        state["last_reply"] = (
            "CREATE imagegen\nRUNTIME: claude\nROLE: image generator\n"
            "INSTRUCTIONS: Generate pictures and save them under media/."
        )
        agents.write_state("orchestrator", state)
        agents.continue_loop("orchestrator")
        self.wait_turns()
        names = {item["name"] for item in agents.list_snapshots()}
        self.assertIn("imagegen", names)
        self.assertTrue(any(name == "orchestrator" for name, _prompt in self.turns[1:]))

    def test_llm_prompt_does_not_include_api_key_status_or_secret(self) -> None:
        os.environ["OPENAI_API_KEY"] = "test-key-not-a-secret-value"
        prompt = agents.role_prompt(agents.require_agent("orchestrator"), "Generate pictures with ChatGPT")
        self.assertNotIn("OPENAI_API_KEY", prompt)
        self.assertNotIn("test-key-not-a-secret-value", prompt)
        self.assertNotIn("API keys:", prompt)

    def test_master_asks_user_to_set_up_missing_key(self) -> None:
        os.environ.pop("OPENAI_API_KEY", None)
        agents.send_master("Generate pictures with ChatGPT")
        loop = next(item for item in agents.loop_snapshot()["loops"] if item.get("goal") == "Generate pictures with ChatGPT")
        self.assertEqual(loop["status"], "ask")
        self.assertFalse(loop["active"])
        self.assertEqual(self.turns, [])
        messages = team.thread_messages()
        self.assertTrue(any("set" in (item.get("text") or "").lower() and "key" in (item.get("text") or "").lower() for item in messages))
        self.assertFalse(any("test-key" in (item.get("text") or "") for item in messages))

    def test_handoff_asks_user_when_required_api_key_is_missing(self) -> None:
        os.environ.pop("OPENAI_API_KEY", None)
        agents.create_agent(
            "imagegen",
            "claude",
            "image generator",
            "Generate pictures and save them under media/.",
        )
        agents.send_master("Need a hero image")
        self.wait_turns()
        state = agents.read_state("orchestrator")
        state["status"] = "idle"
        state["last_reply"] = "HANDOFF imagegen\nTASK: Make a hero image"
        agents.write_state("orchestrator", state)
        agents.continue_loop("orchestrator")
        loop = next(item for item in agents.loop_snapshot()["loops"] if item.get("goal") == "Need a hero image")
        self.assertEqual(loop["status"], "ask")
        self.assertFalse(loop["active"])
        imagegen = agents.read_state("imagegen")
        self.assertNotEqual(imagegen.get("status"), "busy")
        messages = team.thread_messages()
        self.assertTrue(any("key" in (item.get("text") or "").lower() for item in messages))

    def test_handoff_proceeds_when_required_api_key_is_set(self) -> None:
        os.environ["OPENAI_API_KEY"] = "test-key-not-a-secret-value"
        agents.create_agent(
            "imagegen",
            "claude",
            "image generator",
            "Generate pictures and save them under media/.",
        )
        agents.send_master("Generate pictures with ChatGPT")
        self.wait_turns()
        state = agents.read_state("orchestrator")
        state["status"] = "idle"
        state["last_reply"] = "HANDOFF imagegen\nTASK: Make a hero image"
        agents.write_state("orchestrator", state)
        agents.continue_loop("orchestrator")
        self.wait_turns()
        loop = next(item for item in agents.loop_snapshot()["loops"] if item.get("goal") == "Generate pictures with ChatGPT")
        self.assertTrue(loop["active"])
        self.assertEqual(loop["waiting_on"], "imagegen")
        imagegen_prompt = agents.role_prompt(agents.require_agent("imagegen"), "Make a hero image")
        self.assertNotIn("test-key-not-a-secret-value", imagegen_prompt)
        self.assertNotIn("OPENAI_API_KEY", imagegen_prompt)

    def test_master_can_edit_commands_and_orchestrator_instructions(self) -> None:
        agents.send_master(
            "SETCOMMAND ARCHIVE\nACTION: kill\nUSAGE: ARCHIVE <agent>\nHELP: Archive an agent.\nENABLED: true"
        )
        names = [item["name"] for item in commands.load_commands()]
        self.assertIn("ARCHIVE", names)
        agents.send_master(
            "UPDATE orchestrator\nINSTRUCTIONS: You may edit commands and your own instructions."
        )
        orchestrator = agents.require_agent("orchestrator")
        self.assertIn("edit commands", orchestrator["instructions"])


if __name__ == "__main__":
    unittest.main()
