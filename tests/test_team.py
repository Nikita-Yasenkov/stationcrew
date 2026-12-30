"""Public team-controller seams: memory, artifacts, timeline, status cycle, handover."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import team  # noqa: E402


class TeamTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.state = self.root / ".state"
        self.state.mkdir()
        self.config = self.root / "agents.json"
        self.config.write_text(
            json.dumps({"project": str(self.project), "agents": []}),
            encoding="utf-8",
        )
        self._orig = {
            "ROOT": team.ROOT,
            "CONFIG_PATH": team.CONFIG_PATH,
            "STATE_DIR": team.STATE_DIR,
            "TIMELINE_PATH": team.TIMELINE_PATH,
        }
        team.ROOT = self.root
        team.CONFIG_PATH = self.config
        team.STATE_DIR = self.state
        team.TIMELINE_PATH = self.state / "timeline.jsonl"

    def tearDown(self) -> None:
        for key, value in self._orig.items():
            setattr(team, key, value)
        self.tmp.cleanup()

    def test_memory_round_trip_lives_in_project_folder(self) -> None:
        saved = team.write_memory("Use recipes as the app name.")
        self.assertEqual(saved, "Use recipes as the app name.")
        self.assertEqual(team.read_memory(), "Use recipes as the app name.")
        self.assertTrue((self.project / ".stationcrew" / "MEMORY.md").is_file())

    def test_old_folder_is_renamed_with_its_files(self) -> None:
        old = self.project / ".local-agents"
        (old / "artifacts").mkdir(parents=True)
        (old / "MEMORY.md").write_text("Keep me.", encoding="utf-8")
        with mock.patch.object(Path, "rename", side_effect=PermissionError):
            self.assertEqual(team.team_root(), old)
        self.assertEqual(team.read_memory(), "Keep me.")
        self.assertFalse(old.exists())
        self.assertTrue(team.was_moved())

    def test_new_folder_is_private_until_the_user_shares_it(self) -> None:
        ignore = team.team_root() / ".gitignore"
        self.assertEqual(ignore.read_text(encoding="utf-8"), "*\n")
        self.assertFalse(team.was_moved())
        ignore.unlink()
        team.team_root()
        self.assertFalse(ignore.exists())

    def test_artifact_dir_is_created_per_agent_and_task(self) -> None:
        path = team.artifact_dir("tester", "login-story")
        self.assertTrue(path.is_dir())
        self.assertEqual(path, self.project / ".stationcrew" / "artifacts" / "tester" / "login-story")
        planned = team.artifact_path("planner", "spec")
        self.assertFalse(planned.exists())

    def test_timeline_keeps_handoff_and_result_in_order(self) -> None:
        team.append_timeline("handoff", "orchestrator", "HANDOFF tester: check login")
        team.append_timeline("result", "tester", "STATUS: fix_requested")
        events = team.read_timeline()
        self.assertEqual([item["kind"] for item in events], ["handoff", "result"])
        self.assertEqual(events[0]["text"], "HANDOFF tester: check login")
        self.assertEqual(events[1]["agent"], "tester")
        thread = team.thread_messages()
        self.assertEqual(thread[0]["role"], "system")
        self.assertEqual(thread[1]["who"], "tester")
        team.append_timeline("reply", "tester", "Login form is visible.")
        self.assertEqual(team.thread_messages()[-1]["role"], "assistant")

    def test_parse_child_status_reads_last_status_line(self) -> None:
        text = "Looked at the form.\nSTATUS: fix_requested\nNeed a clearer error."
        self.assertEqual(team.parse_child_status(text), "fix_requested")
        self.assertEqual(team.parse_child_status("STATUS: passed"), "passed")
        self.assertIsNone(team.parse_child_status("all good"))

    def test_bug_cycle_routes_tester_and_implementer(self) -> None:
        roster = {
            "tester": {"name": "tester", "role": "browser tester", "killed": False},
            "implementer": {"name": "implementer", "role": "implementer", "killed": False},
        }
        self.assertEqual(
            team.next_cycle_target("tester", "fix_requested", roster),
            "implementer",
        )
        self.assertEqual(
            team.next_cycle_target("implementer", "fix_done", roster),
            "tester",
        )
        self.assertIsNone(team.next_cycle_target("tester", "passed", roster))
        self.assertIsNone(team.next_cycle_target("researcher", "fix_requested", roster))

    def test_handover_file_keeps_last_reply_for_respawn(self) -> None:
        path = team.write_handover("implementer", "Fixed the login error.\nSTATUS: fix_done")
        self.assertTrue(path.is_file())
        self.assertIn("Fixed the login error.", team.read_handover("implementer"))
        self.assertEqual(path.name, "HANDOVER.md")


if __name__ == "__main__":
    unittest.main()
