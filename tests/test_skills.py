"""Skill catalog: everything is listed once, only the user's own skills can change, and moving one loses nothing."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import agents  # noqa: E402
from stationcrew import programs  # noqa: E402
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
        self.shop, self.docs, self.bin = self.home / "work/shop", self.home / "work/docs", self.home / "bin"
        for path in (self.shop, self.docs, self.bin):
            path.mkdir(parents=True)
        info = self.home / ".claude" / "plugins"
        info.mkdir()
        (info / "installed_plugins.json").write_text(
            json.dumps({"plugins": {"shop@market": [{"installPath": str(plugin)}]}}), encoding="utf-8"
        )
        for patch in (
            mock.patch.object(Path, "home", return_value=self.home),
            mock.patch.object(skills, "BUNDLED", self.home / "bundled"),
            mock.patch.object(agents, "ROOT", self.home / "app"),
            mock.patch.object(agents, "CONFIG_PATH", config),
            mock.patch.object(team, "STATE_DIR", self.home / "state"),
            mock.patch.object(agents, "list_folders", side_effect=lambda: {"folders": [{"path": str(path), "exists": True} for path in (self.shop, self.docs)]}),
            # Never the real one.
            mock.patch.object(programs, "trash", side_effect=lambda path: path.rename(self.bin / path.name)),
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

    # --- moving and copying ---

    def link(self, path: str, to: Path) -> Path:
        place = self.home / path
        place.parent.mkdir(parents=True, exist_ok=True)
        self.assertTrue(skills._link(to, place))
        return place

    def tree(self) -> dict[str, str]:
        """Every file below the home, links included, so a test can say that nothing else changed."""
        return {str(path.relative_to(self.home)): path.read_text(encoding="utf-8") for path in self.home.rglob("*") if path.is_file()}

    def fails(self, text: str, work, *values) -> None:
        before = self.tree()
        with self.assertRaisesRegex(skills.SkillError, text):
            work(*values)
        self.assertEqual(self.tree(), before)

    def test_moves_a_skill_to_a_project_and_back(self) -> None:
        folder = self.home / ".claude/skills/mine"
        (folder / "scripts").mkdir()
        (folder / "scripts/run.py").write_text("1", encoding="utf-8")
        before, mine = self.tree(), self.by_name()["mine"]
        new = skills.place(mine["id"], str(self.shop), False)["id"]
        item = self.by_name()["mine"]
        self.assertEqual((item["id"], item["group"], item["runtimes"]), (new, "Project: shop", ["claude"]))
        self.assertFalse(folder.exists())
        self.assertEqual((self.shop / ".claude/skills/mine/scripts/run.py").read_text(encoding="utf-8"), "1")
        self.assertEqual(skills.back(new)["id"], mine["id"])
        self.assertEqual(self.tree(), before)
        self.assertFalse((self.shop / ".claude/skills/mine").exists())
        self.fails("undone any more", skills.back, new)

    def test_a_skill_with_a_link_moves_as_one(self) -> None:
        real, link = self.make(".agents/skills/tidy"), self.home / ".claude/skills/tidy"
        self.link(".claude/skills/tidy", real)
        item = self.by_name()["tidy"]
        self.assertEqual((item["runtimes"], item["stays"]), (["claude", "codex", "cursor"], ""))
        new = skills.place(item["id"], str(self.shop), False)["id"]
        self.assertFalse(real.exists() or os.path.lexists(link))  # no dead link is left
        self.assertTrue((self.shop / ".claude/skills/tidy").samefile(self.shop / ".agents/skills/tidy"))
        self.assertEqual(self.by_name()["tidy"]["runtimes"], ["claude", "codex", "cursor"])
        # On to the next project, then home.
        new = skills.place(new, str(self.docs), False)["id"]
        self.assertFalse(os.path.lexists(self.shop / ".claude/skills/tidy"))
        new = skills.place(new, "", False)["id"]
        self.assertEqual(new, item["id"])
        self.assertTrue(link.samefile(real))
        skills.back(new)
        self.assertTrue((self.docs / ".claude/skills/tidy").samefile(self.docs / ".agents/skills/tidy"))
        self.assertFalse(real.exists() or os.path.lexists(link))

    @unittest.skipUnless(os.name == "nt", "other systems always allow symbolic links")
    def test_moving_without_developer_mode(self) -> None:
        with mock.patch.object(os, "symlink", side_effect=OSError(1314, "not allowed")):
            self.test_a_skill_with_a_link_moves_as_one()

    def test_a_link_in_a_project_stays_right_when_the_project_moves(self) -> None:
        self.link(".claude/skills/tidy", self.make(".agents/skills/tidy"))
        skills.place(self.by_name()["tidy"]["id"], str(self.shop), True)
        if not (self.shop / ".claude/skills/tidy").is_symlink():
            self.skipTest("Windows allows only links with a full path here")
        self.shop.rename(self.home / "work/store")
        self.assertTrue((self.home / "work/store/.claude/skills/tidy/SKILL.md").is_file())

    def test_copies_keep_the_original_and_locked_skills_can_only_be_copied(self) -> None:
        names, before = self.by_name(), self.tree()
        self.fails("only be copied.*plugin", skills.place, names["shop:pay"]["id"], str(self.shop), False)
        new = skills.place(names["shop:pay"]["id"], str(self.shop), True)["id"]
        self.assertEqual(self.tree(), {**before, str(Path("work/shop/.claude/skills/pay/SKILL.md")): before[str(Path("plug/skills/pay/SKILL.md"))]})
        self.assertEqual({item["name"]: item["locked"] for item in skills.catalog()}["pay"], "")
        # Undo puts the copy into the trash, with what was changed in it.
        self.assertEqual(skills.back(new)["id"], names["shop:pay"]["id"])
        self.assertTrue((self.bin / "pay/SKILL.md").is_file())
        self.assertFalse((self.shop / ".claude/skills/pay").exists())

    def test_nothing_is_replaced(self) -> None:
        self.make("work/shop/.cursor/skills/mine")
        mine = next(item for item in skills.catalog() if item["group"] == "Yours")
        self.assertEqual([(place["name"], place["taken"]) for place in skills.places(mine["id"])], [("", True), ("shop", True), ("docs", False)])
        for keep in (True, False):
            self.fails("already a skill called mine", skills.place, mine["id"], str(self.shop), keep)
        with self.assertRaisesRegex(agents.AgentError, "not one of your folders"):
            skills.place(mine["id"], str(self.home / "app"), True)
        new = skills.place(mine["id"], str(self.docs), False)["id"]
        self.make(".claude/skills/mine")
        self.fails("There is a new mine", skills.back, new)

    def test_a_skill_that_others_link_to_stays(self) -> None:
        real = self.make(".agents/skills/tidy")
        self.link("work/shop/.claude/skills/tidy", real)
        item = self.by_name()["tidy"]
        self.assertIn("has a link to it", item["stays"])
        self.fails("only be copied", skills.place, item["id"], str(self.docs), False)
        # Files that are kept somewhere else, and only linked here, stay there too.
        self.link(".claude/skills/far", self.make("elsewhere/far"))
        self.fails("outside the folders", skills.place, self.by_name()["far"]["id"], str(self.docs), False)
        skills.place(self.by_name()["far"]["id"], str(self.docs), True)
        self.assertTrue((self.docs / ".claude/skills/far/SKILL.md").is_file())

    def test_a_failure_leaves_everything_as_it_was(self) -> None:
        self.link(".claude/skills/tidy", self.make(".agents/skills/tidy"))
        item = self.by_name()["tidy"]
        for keep in (True, False):
            with mock.patch.object(skills, "_link", side_effect=PermissionError(13, "no links here")):
                self.fails("no links here", skills.place, item["id"], str(self.shop), keep)
            self.assertFalse((self.shop / ".agents/skills/tidy").exists())
        with mock.patch.object(os, "rename", side_effect=PermissionError(13, "in use")):
            self.fails("in use", skills.place, item["id"], str(self.shop), False)

    def test_another_drive(self) -> None:
        mine, rename = self.by_name()["mine"], os.rename
        # Path.rename, which stands in for the trash, uses os.rename too.
        far = lambda source, target: rename(source, target) if Path(target).is_relative_to(self.bin) else (_ for _ in ()).throw(OSError(18, "another drive"))  # noqa: E731
        with mock.patch.object(os, "rename", side_effect=far):
            with mock.patch.object(programs, "trash", side_effect=programs.ProgramError("no trash")), self.assertRaises(programs.ProgramError):
                skills.place(mine["id"], str(self.shop), False)
            self.assertFalse((self.shop / ".claude/skills/mine").exists())
            skills.place(mine["id"], str(self.shop), False)
        self.assertTrue((self.shop / ".claude/skills/mine/SKILL.md").is_file())
        self.assertTrue((self.bin / "mine/SKILL.md").is_file())
        self.assertFalse((self.home / ".claude/skills/mine").exists())

    def test_a_plugin_that_is_one_skill_gets_the_skills_name(self) -> None:
        (self.home / "plug/SKILL.md").write_text(TEXT.format("checkout"), encoding="utf-8")
        skills.place(self.by_name()["shop:checkout"]["id"], str(self.shop), True)
        self.assertTrue((self.shop / ".claude/skills/checkout/SKILL.md").is_file())

    def test_a_skill_that_comes_with_stationcrew_is_used_where_it_is_copied_to(self) -> None:
        source = self.make("bundled/starter")
        item = self.by_name()["starter"]
        self.assertEqual((item["group"], item["runtimes"], bool(item["locked"])), ("Comes with stationcrew", [], True))
        self.assertNotIn("starter", [found["name"] for found in agents.list_skills("claude", str(self.shop))])
        self.fails("only be copied", skills.place, item["id"], str(self.shop), False)
        new = skills.place(item["id"], str(self.shop), True)["id"]
        copy = next(found for found in skills.catalog() if found["id"] == new)
        self.assertEqual((copy["group"], copy["runtimes"], copy["locked"]), ("Project: shop", ["claude", "codex", "cursor"], ""))
        self.assertTrue((source / "SKILL.md").is_file() and (self.shop / ".claude/skills/starter/SKILL.md").is_file())
        self.assertIn("starter", [found["name"] for found in agents.list_skills("claude", str(self.shop))])

    def test_agents_and_the_slash_menu_know_the_skills_of_a_project(self) -> None:
        skills.place(self.by_name()["mine"]["id"], str(self.shop), False)
        names = lambda project: [item["name"] for item in agents.list_skills("claude", project)]  # noqa: E731
        with mock.patch.object(agents, "current_project", return_value=None):
            self.assertIn("mine", names(str(self.shop)))
            self.assertNotIn("mine", names(str(self.docs)))
            self.assertNotIn("mine", names(None))

    def test_agents_know_the_skills_in_every_folder_of_a_project(self) -> None:
        for path in ("work/shop/.claude/skills/deploy", "work/docs/.claude/skills/deploy", "work/docs/.claude/skills/publish", "work/docs/.cursor/skills/draw"):
            self.make(path)
        found = {item["name"]: item for item in agents.list_skills("claude", str(self.shop), [str(self.docs)])}
        self.assertNotIn("draw", found)  # only for another provider
        # Of two with the same name, the one where the agent starts counts.
        self.assertEqual((found["deploy"]["path"], found["deploy"].get("folder")), (str(self.shop / ".claude/skills/deploy"), None))
        self.assertEqual(found["publish"]["folder"], str(self.docs))
        cfg = {"projects": [{"id": "p", "name": "Both", "folders": [{"path": str(self.shop), "note": ""}, {"path": str(self.docs), "note": ""}]}]}
        agents.save_config({**agents.load_config(), **cfg})
        agent = {"name": "dev-c1", "alias": "dev", "role": "developer", "runtime": "claude", "cwd": self.shop, "chat": "1", "project": str(self.shop)}
        chat = {"id": "1", "project": str(self.shop), "group": "p"}
        with mock.patch.object(agents.chats, "get_chat", return_value=chat), mock.patch.object(agents, "variables_text", return_value=""), mock.patch.object(agents, "active_loops", return_value=[]):
            prompt = agents.role_prompt(agent, "x")
            self.assertRegex(prompt, r"Available skills: [^.]*deploy")
            self.assertIn(f"Skills in other folders of this project: publish: {self.docs / '.claude' / 'skills' / 'publish' / 'SKILL.md'}.", prompt)
            chat["focus"] = str(self.docs)
            prompt = agents.role_prompt({**agent, "cwd": self.docs}, "x")
            self.assertRegex(prompt, r"Available skills: [^.]*publish")
            self.assertNotIn("Skills in other folders", prompt)

    def test_an_agent_starts_after_its_skill_was_moved(self) -> None:
        cwd = self.home / "app/workspace/dev"
        link, real = self.link("app/workspace/dev/.claude/skills/mine", self.home / ".claude/skills/mine"), self.make("work/docs/.claude/skills/mine")
        if not link.is_symlink():
            self.skipTest("links need a permission here")
        skills.place(next(item["id"] for item in skills.catalog() if item["group"] == "Yours"), str(self.shop), False)
        with mock.patch.object(agents, "current_project", return_value=self.docs):
            agents.sync_skills({"cwd": cwd, "runtime": "claude"})
        self.assertTrue(link.samefile(real))


class BundledTests(unittest.TestCase):
    """The skills that go out with the package."""

    def test_each_has_what_agents_need(self) -> None:
        folders = sorted(path for path in skills.BUNDLED.iterdir() if path.is_dir())
        self.assertEqual([path.name for path in folders], ["app-demo", "cartoon-reel", "ui-ux-profiler"])
        for folder in folders:
            found = agents.parse_skill(folder / "SKILL.md")
            self.assertEqual(found["name"], folder.name)
            self.assertTrue(found["description"])


if __name__ == "__main__":
    unittest.main()
