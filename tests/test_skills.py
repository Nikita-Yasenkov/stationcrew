"""Skill catalog: everything is listed once, and only the user's own skills can change."""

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

from stationcrew import agents  # noqa: E402
from stationcrew import skills  # noqa: E402
from stationcrew import team  # noqa: E402

TEXT = "---\nname: {0}\ndescription: Does {0}.\n---\n\n# {0}\n"


class SkillTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        (self.home / "app").mkdir()
        config = self.home / "app" / "agents.json"
        config.write_text(json.dumps({"agents": [], "skill_dirs": []}), encoding="utf-8")
        plugin = self.home / "plug"
        for path in (".claude/skills/mine", ".claude/skills/synced/x/cloud", ".cursor/skills-cursor/canvas", "plug/skills/pay"):
            self.make(path)
        info = self.home / ".claude" / "plugins"
        info.mkdir()
        (info / "installed_plugins.json").write_text(
            json.dumps({"plugins": {"shop@market": [{"installPath": str(plugin)}]}}), encoding="utf-8"
        )
        for patch in (
            mock.patch.object(Path, "home", return_value=self.home),
            mock.patch.object(agents, "ROOT", self.home / "app"),
            mock.patch.object(agents, "CONFIG_PATH", config),
            mock.patch.object(team, "STATE_DIR", self.home / "state"),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def make(self, path: str) -> Path:
        folder = self.home / path
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_bytes(TEXT.format(folder.name).replace("\n", "\r\n").encode())
        return folder

    def by_name(self) -> dict:
        return {item["name"]: item for item in skills.catalog()}

    def test_lists_each_skill_once_and_locks_managed_ones(self) -> None:
        items = skills.catalog()
        self.assertEqual([item["name"] for item in items], ["canvas", "cloud", "mine", "shop:pay"])
        self.assertEqual([item["name"] for item in items if not item["locked"]], ["mine"])

    def test_save_keeps_line_endings_and_a_backup(self) -> None:
        item = skills.detail(self.by_name()["mine"]["id"])
        saved = skills.save(item["id"], item["text"] + "More\n", item["version"])
        self.assertTrue(saved["text"].endswith("More\n"))
        raw = (self.home / ".claude/skills/mine/SKILL.md").read_bytes()
        self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"))
        self.assertEqual(len(list((self.home / "state/skill-backups").iterdir())), 1)
        with self.assertRaisesRegex(skills.SkillError, "changed on disk"):
            skills.save(item["id"], item["text"], item["version"])

    def test_refuses_locked_broken_and_outside_files(self) -> None:
        names = self.by_name()
        locked = skills.detail(names["shop:pay"]["id"])
        with self.assertRaisesRegex(skills.SkillError, "plugin"):
            skills.save(locked["id"], locked["text"], locked["version"])
        mine = skills.detail(names["mine"]["id"])
        with self.assertRaisesRegex(skills.SkillError, "description"):
            skills.save(mine["id"], "---\nname: mine\n---\n", mine["version"])
        with self.assertRaises(skills.SkillError):
            skills.read_file(mine["id"], "../synced/x/cloud/SKILL.md")


if __name__ == "__main__":
    unittest.main()
