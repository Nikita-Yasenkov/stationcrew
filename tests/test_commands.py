"""Public command-protocol seams: defaults, parse, rename, and extend."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import commands  # noqa: E402


class CommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = self.root / "agents.json"
        self.config.write_text(json.dumps({"agents": []}), encoding="utf-8")
        self._orig = commands.CONFIG_PATH
        commands.CONFIG_PATH = self.config

    def tearDown(self) -> None:
        commands.CONFIG_PATH = self._orig
        self.tmp.cleanup()

    def test_defaults_include_handoff_and_kill(self) -> None:
        names = [item["name"] for item in commands.load_commands()]
        self.assertIn("HANDOFF", names)
        self.assertIn("DONE", names)
        self.assertIn("ASK", names)
        self.assertIn("KILL", names)
        self.assertIn("CREATE", names)
        self.assertIn("SETCOMMAND", names)
        self.assertIn("UPDATE", names)
        self.assertIn("COMMANDS", names)

    def test_saved_commands_gain_create_when_missing(self) -> None:
        self.config.write_text(
            json.dumps(
                {
                    "agents": [],
                    "commands": [
                        {
                            "name": "HANDOFF",
                            "action": "handoff",
                            "usage": "HANDOFF <agent>",
                            "help": "Assign work.",
                            "enabled": True,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        names = [item["name"] for item in commands.load_commands()]
        self.assertIn("CREATE", names)
        self.assertIn("HANDOFF", names)

    def test_parse_create_reads_runtime_role_and_instructions(self) -> None:
        parsed = commands.parse_reply(
            "CREATE imagegen\nRUNTIME: claude\nROLE: image generator\nINSTRUCTIONS: Generate pictures and save them under media/."
        )
        self.assertEqual(parsed["kind"], "create")
        self.assertEqual(parsed["agent"], "imagegen")
        self.assertEqual(parsed["runtime"], "claude")
        self.assertEqual(parsed["role"], "image generator")
        self.assertIn("Generate pictures", parsed["instructions"])

    def test_parse_default_handoff_and_kill(self) -> None:
        handoff = commands.parse_reply("HANDOFF tester\nTASK: Check login")
        self.assertEqual(handoff["kind"], "handoff")
        self.assertEqual(handoff["agent"], "tester")
        self.assertEqual(handoff["task"], "Check login")
        self.assertEqual(handoff["command"], "HANDOFF")
        kill = commands.parse_reply("KILL tester")
        self.assertEqual(kill["kind"], "kill")
        self.assertEqual(kill["agent"], "tester")
        self.assertEqual(kill["command"], "KILL")

    def test_commands_about_workers(self) -> None:
        read = commands.parse_chat_reply
        self.assertEqual([(got["kind"], got["target"]) for got in (read("WORKERS"), read("Let me look.\n\n**WORKERS** `Morning-Mail`"))], [("workers", ""), ("workers", "morning-mail")])
        for text in ("WORKERS are busy today", "Workers", "SAVEWORKER is a command", "WORKERS mail: it is on"):
            self.assertIsNone(read(text), text)
        for text in ("SAVEWORKER\n{\"name\": \"x\"}", "SAVEWORKER {\"name\": \"x\"}", "Here:\nSAVEWORKER:\n```json\n{\"name\": \"x\"}\n```"):
            self.assertEqual(read(text)["kind"], "saveworker", text)
            self.assertIn('{"name": "x"}', read(text)["text"])
        # They need a chat, where the user sees the card.
        self.assertNotIn("WORKERS", commands.protocol_text())
        self.assertIn("SAVEWORKER", commands.protocol_text(chat=True))

    def test_renamed_command_still_runs_the_same_action(self) -> None:
        items = commands.load_commands()
        for item in items:
            if item["name"] == "HANDOFF":
                item["name"] = "ASSIGN"
        commands.save_commands(items)
        parsed = commands.parse_reply("ASSIGN researcher\nTASK: Find sources")
        self.assertEqual(parsed["kind"], "handoff")
        self.assertEqual(parsed["agent"], "researcher")
        self.assertEqual(parsed["command"], "ASSIGN")

    def test_parse_setcommand_and_update(self) -> None:
        parsed = commands.parse_reply(
            "SETCOMMAND ARCHIVE\nACTION: kill\nUSAGE: ARCHIVE <agent>\nHELP: Archive an agent.\nENABLED: true"
        )
        self.assertEqual(parsed["kind"], "setcommand")
        self.assertEqual(parsed["target"], "ARCHIVE")
        self.assertEqual(parsed["action"], "kill")
        self.assertEqual(parsed["usage"], "ARCHIVE <agent>")
        update = commands.parse_reply(
            "UPDATE orchestrator\nROLE: orchestrator\nINSTRUCTIONS: Edit commands when a needed capability is missing."
        )
        self.assertEqual(update["kind"], "update")
        self.assertEqual(update["agent"], "orchestrator")
        self.assertIn("capability is missing", update["instructions"])

    def test_extended_command_can_map_to_kill(self) -> None:
        items = commands.load_commands()
        items.append(
            {
                "name": "ARCHIVE",
                "action": "kill",
                "usage": "ARCHIVE <agent>",
                "help": "Archive an agent.",
                "enabled": True,
            }
        )
        commands.save_commands(items)
        parsed = commands.parse_reply("ARCHIVE tester")
        self.assertEqual(parsed["kind"], "kill")
        self.assertEqual(parsed["agent"], "tester")
        self.assertEqual(parsed["command"], "ARCHIVE")


if __name__ == "__main__":
    unittest.main()
