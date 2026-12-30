"""Files tagged with @: finding them, refusing the wrong ones, and passing them on to every agent of the request."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import agents  # noqa: E402
from stationcrew import chats  # noqa: E402
from stationcrew import tags  # noqa: E402
from stationcrew import team  # noqa: E402
import test_chats  # noqa: E402


def git(folder: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "protocol.file.allow=always", *args], cwd=folder, check=True, capture_output=True)


def fill(root: Path, *paths: str) -> Path:
    for path in paths:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(path, encoding="utf-8")
    return root


class SearchTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(tags.LISTS.clear)
        tags.LISTS.clear()
        self.base = Path(tmp.name).resolve()

    def folders(self, *paths: Path) -> list[dict]:
        return [{"path": str(path), "name": path.name, "exists": path.is_dir()} for path in paths]

    def names(self, folders: list[dict], query: str) -> list[str]:
        return [item["name"] + ("/" if item["dir"] else "") for item in tags.search(folders, query)]

    def test_the_same_name_in_two_folders(self) -> None:
        web, api = fill(self.base / "web", "src/same.ts", "readme.md"), fill(self.base / "api", "src/same.ts", "a file.md")
        both = self.folders(web, api, self.base / "gone")
        self.assertEqual(self.names(both, "same"), ["web/src/same.ts", "api/src/same.ts"])
        self.assertEqual(tags.search(both, "same")[1]["path"], str(api / "src" / "same.ts"))
        self.assertEqual(self.names(both, "api/s"), ["api/src/", "api/src/same.ts"])
        # The name of a folder finds the folder, not everything in it.
        self.assertEqual(self.names(both, "web"), ["web/"])
        self.assertEqual(self.names(both, "SRC"), ["web/src/", "api/src/", "web/src/same.ts", "api/src/same.ts"])
        self.assertEqual(self.names(both, "a file"), ["api/a file.md"])
        self.assertEqual(self.names(both, "zzz"), [])
        self.assertEqual(self.names(self.folders(web), ""), ["readme.md", "src/", "src/same.ts"])

    def test_what_git_ignores_is_left_out(self) -> None:
        root = fill(self.base / "shop", ".gitignore", "kept.txt", "gone.txt", "logs/kept.log", "new/é.txt", "inner/kept.txt", "inner/secret.txt", "module/kept.txt")
        (root / ".gitignore").write_text("*.log\n", encoding="utf-8")
        for folder in (root / "module", root / "inner", root):
            git(folder, "init")
        (root / "inner" / ".gitignore").write_text("secret.txt\n", encoding="utf-8")
        git(root / "module", "add", ".")
        git(root / "module", "commit", "-m", "x")
        git(root, "add", "kept.txt", "gone.txt", "module")
        (root / "gone.txt").unlink()
        self.assertEqual(sorted(path for path, is_dir in tags.entries(root) if not is_dir), [".gitignore", "inner/.gitignore", "inner/kept.txt", "kept.txt", "module/kept.txt", "new/é.txt"])
        self.assertEqual(sorted(path for path, is_dir in tags.entries(root) if is_dir), ["inner", "module", "new"])
        # A folder that git ignores as a whole still shows its files.
        self.assertEqual([path for path, _ in tags.entries(root / "logs")], ["kept.log"])

    def test_without_git_the_usual_folders_are_left_out(self) -> None:
        root = fill(self.base / "shop", "a.txt", "node_modules/b.txt", ".stationcrew/c.txt")
        with mock.patch.object(tags.subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(tags.entries(root), [("a.txt", False)])

    def test_the_list_is_kept_for_a_moment(self) -> None:
        root = self.folders(fill(self.base / "shop", "a.txt"))
        self.assertEqual(self.names(root, "txt"), ["a.txt"])
        fill(self.base / "shop", "b.txt")
        self.assertEqual(self.names(root, "txt"), ["a.txt"])
        # Nothing found: the file may be newer than the list. One that is gone is never offered.
        with mock.patch.object(tags, "AGAIN", 0):
            self.assertEqual(self.names(root, "b.t"), ["b.txt"])
        (self.base / "shop" / "a.txt").unlink()
        self.assertEqual(self.names(root, "txt"), ["b.txt"])

    def test_only_what_is_in_the_project(self) -> None:
        web, _ = fill(self.base / "web", "a  b.ts"), fill(self.base / "web-old", "a.ts")
        folders = self.folders(web)
        self.assertEqual(tags.check(folders, [str(web / "a  b.ts"), str(web), str(web / "." / "a  b.ts")]), [{"path": str(web / "a  b.ts"), "name": "a  b.ts", "dir": False}, {"path": str(web), "name": "web", "dir": True}])
        wrong = [str(web / "none.ts"), str(self.base / "web-old" / "a.ts"), str(web / ".." / "web-old" / "a.ts"), "", "a  b.ts", "//server/share/x", f"{web}\n"]
        self.assertEqual(tags.missing(folders, wrong), wrong)
        with self.assertRaises(tags.TagError):
            tags.check(folders, wrong[:1])
        # Providers that get one line must still get the name as it is.
        self.assertIn("a  b.ts`", agents.flatten_prompt("Look\n\n  here" + tags.text(tags.check(folders, [str(web / "a  b.ts")]))))
        self.assertEqual(agents.flatten_prompt(" a\r\n\n  b\n"), "a b")


class RequestTests(unittest.TestCase):
    _start_agent = test_chats.ChatTests._start_agent
    _run_turn = test_chats.ChatTests._run_turn
    wait_turns = test_chats.ChatTests.wait_turns
    tearDown = test_chats.ChatTests.tearDown
    reply = test_chats.ChatTests.reply

    def setUp(self) -> None:
        test_chats.ChatTests.setUp(self)
        fill(self.project, "a b.ts", "docs/x.md", "more.md")
        self.file, self.docs, self.more = (str(Path(agents.default_folder()) / name) for name in ("a b.ts", "docs", "more.md"))

    def start(self, text: str = "Fix it", **more) -> str:
        chat = agents.send_chat(None, text, files=[self.file, self.docs], **more)["id"]
        self.wait_turns()
        return chat

    def last(self) -> str:
        return self.turns[-1][1]

    def tagged(self, chat: str, kind: str = "user") -> list:
        return [[file["name"] for file in item.get("files", [])] for item in chats.read_events(chat) if item["kind"] == kind]

    def test_messages_without_tags_stay_as_they_were(self) -> None:
        chat = agents.send_chat(None, "Hello")["id"]
        self.wait_turns()
        self.assertEqual(self.last(), "Hello")
        self.assertNotIn("files", chats.read_events(chat)[0])
        # A request that began before tags existed has no files.
        loop = agents.chat_loop(chat)
        del loop["files"]
        agents.save_loop(loop)
        self.reply(f"master-c{chat}", "HANDOFF researcher\nTASK: Look")
        self.assertEqual(self.last(), "Look")
        agents.send_chat(chat, "And this", files=[self.file])
        self.reply(f"researcher-c{chat}", "Found")
        self.assertIn(f"`{self.file}`", self.last())

    def test_every_agent_of_the_request_gets_them_and_the_next_message_starts_without(self) -> None:
        chat = self.start()
        self.assertTrue(self.last().startswith("Fix it\n\n"))
        self.assertIn(f"- `{self.file}`\n- `{self.docs}` (a folder", self.last())
        event = chats.read_events(chat)[0]
        self.assertEqual((event["text"], self.tagged(chat)), ("Fix it", [["a b.ts", "docs"]]))
        self.reply(f"master-c{chat}", "HANDOFF researcher\nTASK: Look")
        self.assertIn(self.file, self.last())
        self.assertEqual(chats.read_events(chat)[-1]["text"], "Look")
        self.reply(f"researcher-c{chat}", "Found")
        self.assertNotIn(self.file, self.last())
        self.reply(f"master-c{chat}", "HANDOFF researcher\nTASK: Again")
        self.assertIn(self.file, self.last())
        self.reply(f"researcher-c{chat}", "Found")
        self.reply(f"master-c{chat}", "DONE: Fixed")
        agents.send_chat(chat, "Next")
        self.reply(f"master-c{chat}", "HANDOFF researcher\nTASK: Other")
        self.assertEqual(self.last(), "Other")

    def test_a_message_and_an_answer_in_between_add_theirs(self) -> None:
        chat = self.start()
        self.reply(f"master-c{chat}", "HANDOFF researcher\nTASK: Look")
        self.reply(f"researcher-c{chat}", "ASK: Which one?")
        asked = chats.read_events(chat)[-1]["n"]
        with self.assertRaisesRegex(agents.AgentError, "no longer in this project"):
            agents.answer_job(chat, "researcher", "This", asked, [self.more + "x"])
        agents.answer_job(chat, "researcher", "This", asked, [self.more])
        self.wait_turns()
        self.assertIn(f"This\n\nThe user tagged these for this request. Read the ones your task needs, as they are now:\n- `{self.more}`", self.last())
        self.assertIn(self.file, self.last())
        self.assertEqual(self.tagged(chat, "answer"), [["more.md"]])
        self.reply(f"researcher-c{chat}", "Found")
        self.reply(f"master-c{chat}", "HANDOFF researcher\nTASK: Go on")
        self.assertIn(self.more, self.last())
        self.assertIn(self.file, self.last())

    def test_the_masters_question_and_a_stop_do_not_end_the_request(self) -> None:
        chat = self.start()
        self.reply(f"master-c{chat}", "ASK: Really?")
        agents.send_chat(chat, "Yes")
        self.wait_turns()
        self.assertEqual(self.last(), "Yes")
        self.reply(f"master-c{chat}", "HANDOFF researcher\nTASK: Look")
        self.assertIn(self.file, self.last())
        agents.stop_chat(chat)
        Path(self.file).unlink()  # The button can't take a tag back, so a file that is gone is left out.
        agents.send_chat(chat, "Go on", again=True)
        self.wait_turns()
        self.assertIn(self.docs, self.last())
        self.assertNotIn(self.file, self.last())
        self.assertEqual(self.tagged(chat), [["a b.ts", "docs"], [], ["docs"]])
        agents.stop_chat(chat)
        agents.write_state(f"master-c{chat}", {**agents.read_state(f"master-c{chat}"), "status": "idle"})
        agents.send_chat(chat, "Something else")
        self.wait_turns()
        self.assertEqual(self.last(), "Something else")

    def test_lines_go_along_with_their_text(self) -> None:
        code = "if a:\n    b = '```'"
        part = {"path": self.file, "lines": (3, 4), "text": code}
        chat = agents.send_chat(None, "Explain", files=[part, self.file, {**part, "lines": (3, 3), "text": "if a:"}, part])["id"]
        self.wait_turns()
        self.assertIn(f"- `{self.file}`, lines 3 to 4. {tags.QUOTED}\n````\n{code}\n````\n- `{self.file}`\n- `{self.file}`, line 3. ", self.last())
        self.assertEqual([item.get("lines") for item in chats.read_events(chat)[0]["files"]], [[3, 4], None, [3, 3]])
        self.reply(f"master-c{chat}", "HANDOFF researcher\nTASK: Look")
        self.assertIn(code, self.last())
        agents.stop_chat(chat)
        agents.write_state(f"master-c{chat}", {**agents.read_state(f"master-c{chat}"), "status": "idle"})
        agents.send_chat(chat, "Go on", again=True)
        self.wait_turns()
        self.assertIn(code, self.last())
        # A folder has no lines.
        self.assertNotIn("lines", tags.check(agents.chat_folders(chats.get_chat(chat)), [{"path": self.docs, "lines": (1, 2), "text": ""}])[0])

    def test_lines_reach_codex_and_cursor_with_their_line_breaks(self) -> None:
        chat = agents.send_chat(None, "Hi")["id"]
        self.wait_turns()
        name, started = f"master-c{chat}", []
        cfg = agents.load_config()
        next(item for item in cfg["agents"] if item["name"] == name)["runtime"] = "cursor"
        agents.save_config(cfg)

        def popen(cmd: list[str], **_) -> None:
            started.append(" ".join(cmd))
            raise OSError("not started")

        prompt = "Explain" + tags.text(tags.check([{"path": str(self.project), "name": "p", "exists": True}], [{"path": str(self.project / "a b.ts"), "lines": (1, 2), "text": "one\n  zwei_drei"}]))
        with mock.patch.object(agents, "which_runtime", side_effect=lambda runtime: runtime), mock.patch.object(agents.subprocess, "Popen", side_effect=popen), self.assertRaisesRegex(OSError, "not started"):
            test_chats.RUN_TURN(name, prompt)
        self.assertNotIn("zwei_drei", started[0])
        file = next(Path(self.root).rglob("TASK.md"))
        self.assertIn(str(file), started[0])
        self.assertIn("one\n  zwei_drei", file.read_text(encoding="utf-8"))
        # A long memory fills the command on its own. Then the instructions are in the file, too.
        team.write_memory("Never touch the database. " * 300, agents.require_agent(name)["project"])
        with mock.patch.object(agents, "which_runtime", side_effect=lambda runtime: runtime), mock.patch.object(agents.subprocess, "Popen", side_effect=popen), self.assertRaisesRegex(OSError, "not started"):
            test_chats.RUN_TURN(name, prompt)
        self.assertIn("Your instructions and your message are in the file", started[1])
        self.assertIn("one\n  zwei_drei", file.read_text(encoding="utf-8"))
        self.assertIn("Never touch the database.", file.read_text(encoding="utf-8"))

    def test_a_file_that_is_gone_stops_the_message(self) -> None:
        Path(self.file).unlink()
        with self.assertRaisesRegex(agents.AgentError, "no longer in this project"):
            self.start()
        self.assertEqual((chats.list_chats(), self.turns), ([], []))


if __name__ == "__main__":
    unittest.main()
