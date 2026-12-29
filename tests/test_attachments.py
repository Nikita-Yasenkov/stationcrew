"""Files attached to a message: the copy, its name, where it goes, and what the agents are told."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from stationcrew import agents  # noqa: E402
from stationcrew import attachments  # noqa: E402
from stationcrew import chats  # noqa: E402
from stationcrew import security  # noqa: E402
from stationcrew import server  # noqa: E402
from stationcrew import views  # noqa: E402
import test_chats  # noqa: E402


class NameTests(unittest.TestCase):
    def test_names_that_every_system_allows(self) -> None:
        for given, wanted in {
            "a b.png": "a b.png", ".env": ".env", "é.txt": "é.txt", "e\u0301.txt": "é.txt",
            "../../x.txt": "x.txt", "C:\\Users\\me\\x.txt": "x.txt", 'a:b*c?"d`.md': "a-b-c--d-.md",
            "CON": "CON_", "nul.txt": "nul_.txt", "com1 .log": "com1_.log", "console.log": "console.log",
            "end. . ": "end", "": "file", "...": "file", "a\nb\u202egnp.exe": "a-b-gnp.exe",
        }.items():  # fmt: skip
            self.assertEqual(attachments.clean(given), wanted, given)
        long = attachments.clean("é" * 300 + ".jpeg")
        self.assertTrue(long.endswith("é.jpeg") and len(long.encode()) <= 140)


class AttachTests(unittest.TestCase):
    _start_agent = test_chats.ChatTests._start_agent
    _run_turn = test_chats.ChatTests._run_turn
    wait_turns = test_chats.ChatTests.wait_turns
    tearDown = test_chats.ChatTests.tearDown
    reply = test_chats.ChatTests.reply

    def setUp(self) -> None:
        test_chats.ChatTests.setUp(self)
        self.folder = Path(agents.default_folder())
        self.other = Path(self.root) / "other"
        self.other.mkdir()

    def put(self, name: str = "shot.png", data: bytes = b"data") -> dict:
        with attachments.receive(name) as upload:
            upload.write(data)
        return upload.tag

    def send(self, chat: str | None, text: str, *files: dict, **more) -> str:
        chat = agents.send_chat(chat, text, files=[{"attached": file["attached"]} for file in files], **more)["id"]
        self.wait_turns()
        return chat

    def files(self, chat: str, n: int = 0) -> list[dict]:
        return [item for item in chats.read_events(chat) if item["kind"] in {"user", "answer"}][n]["files"]

    def left(self) -> list[str]:
        base = attachments._waiting()
        return [path.name for path in base.iterdir()] if base.exists() else []

    def test_both_files_with_the_same_name_reach_every_agent(self) -> None:
        one, two = self.put(data=b"one"), self.put(data=b"two")
        chat = self.send(None, "Look", one, two)
        found = self.files(chat)
        self.assertEqual([(file["name"], file["attached"], file["size"], Path(file["path"]).read_bytes()) for file in found], [("shot.png", True, 3, b"one"), ("shot (2).png", True, 3, b"two")])
        inside = Path(found[0]["path"])
        self.assertEqual(inside.parents[2], self.folder / ".stationcrew")
        self.assertEqual((inside.parents[1] / ".gitignore").read_text(encoding="utf-8"), "*\n")
        self.assertEqual(self.left(), [])
        self.assertIn(f"- `{found[1]['path']}` (a picture the user attached", self.turns[-1][1])
        self.reply(f"master-c{chat}", "HANDOFF researcher\nTASK: Look")
        self.assertIn(found[0]["path"], self.turns[-1][1])
        # More while an agent works, and in an answer.
        self.send(chat, "And this", self.put("notes.txt"))
        self.reply(f"researcher-c{chat}", "ASK: Which?")
        self.assertEqual(self.files(chat, 1)[0]["name"], "notes.txt")
        self.assertEqual(Path(self.files(chat, 1)[0]["path"]).parent, inside.parent)

    def test_an_answer(self) -> None:
        chat = self.send(None, "Look")
        self.reply(f"master-c{chat}", "HANDOFF researcher\nTASK: Look")
        self.reply(f"researcher-c{chat}", "ASK: Which?")
        asked, file = chats.read_events(chat)[-1]["n"], self.put("notes.txt")
        with self.assertRaisesRegex(agents.AgentError, "already answered"):
            agents.answer_job(chat, "researcher", "This", asked + 1, [{"attached": file["attached"]}])
        self.assertTrue(attachments.waits(file["path"]))
        agents.answer_job(chat, "researcher", "This", asked, [{"attached": file["attached"]}])
        self.wait_turns()
        self.assertIn(f"`{self.files(chat, 1)[0]['path']}` (a file the user attached)", self.turns[-1][1])

    def test_a_chat_without_a_project(self) -> None:
        with mock.patch.object(agents, "default_folder", return_value=None):
            chat = self.send(None, "Look", self.put())
        path = Path(self.files(chat)[0]["path"])
        self.assertIsNone(chats.get_chat(chat)["project"])
        self.assertTrue(path.is_file() and path.is_relative_to(self.root))
        agents.stop_chat(chat)
        agents.move_chat(chat, str(self.other))
        self.assertFalse(path.exists())
        self.assertEqual(Path(self.files(chat)[0]["path"]).parents[2], self.other.resolve() / ".stationcrew")

    def test_moving_and_deleting_a_chat(self) -> None:
        kept = self.folder / "kept.txt"
        kept.write_text("mine", encoding="utf-8")
        chat = agents.send_chat(None, "Look", files=[str(kept), {"attached": self.put()["attached"]}])["id"]
        self.wait_turns()
        old = Path(self.files(chat)[1]["path"])
        agents.stop_chat(chat)
        agents.move_chat(chat, str(self.other))
        new = Path(self.files(chat)[1]["path"])
        self.assertEqual((old.parent.exists(), new.read_bytes(), new.is_relative_to(self.other.resolve())), (False, b"data", True))
        # Going on with the request still has the picture.
        agents.write_state(f"master-c{chat}", {**agents.read_state(f"master-c{chat}"), "status": "idle"})
        agents.send_chat(chat, "Go on", again=True)
        self.wait_turns()
        self.assertIn(str(new), self.turns[-1][1])
        agents.stop_chat(chat)
        # The main folder of a project changes.
        project = agents.save_project("", "Shop", [{"path": str(self.other), "note": ""}], str(self.other))
        agents.save_project(project["id"], "Shop", [{"path": str(self.folder), "note": ""}, {"path": str(self.other), "note": ""}])
        self.assertTrue(Path(self.files(chat)[1]["path"]).is_relative_to(self.folder / ".stationcrew"))
        waiting = self.put()
        views.save(chat, tags=[waiting])
        folder = Path(chats.get_chat(chat)["attachments"])
        agents.delete_chat(chat)
        self.assertEqual((folder.exists(), self.left(), kept.read_text(encoding="utf-8")), (False, [], "mine"))

    def test_files_that_cannot_move_still_work_from_where_they_are(self) -> None:
        chat = self.send(None, "Look", self.put())
        agents.stop_chat(chat)
        with mock.patch.object(attachments.os, "rename", side_effect=OSError), mock.patch.object(attachments.shutil, "copytree", side_effect=OSError):
            agents.move_chat(chat, str(self.other))
        self.assertTrue(Path(self.files(chat)[0]["path"]).is_file())

    def test_what_goes_wrong_loses_nothing(self) -> None:
        one, two = self.put(), self.put("b.txt")
        real = attachments._move

        def move(source: Path, target: Path) -> None:
            if source.name == "b.txt":
                raise OSError(28, "No space left on device")
            real(source, target)

        with mock.patch.object(attachments, "_move", side_effect=move), self.assertRaisesRegex(attachments.AttachError, "No space left"):
            self.send(None, "Look", one, two)
        self.assertEqual((chats.list_chats(), self.turns), ([], []))
        self.assertTrue(attachments.waits(one["path"]) and attachments.waits(two["path"]))
        attachments.discard(one["attached"])
        with self.assertRaisesRegex(agents.AgentError, "attached file is gone"):
            self.send(None, "Look", one, two)
        for key in ("..", "../..", "", "x" * 32):
            attachments.discard(key)
            self.assertIsNone(attachments.waiting(key))
        self.assertTrue(attachments.waits(two["path"]))
        with self.assertRaises(ValueError), attachments.receive("c.txt") as upload:
            upload.write(b"half")
            raise ValueError
        self.assertEqual(self.left(), [two["attached"]])
        # Only what no unsent message mentions is tidied away, and not at once.
        three = self.put()
        views.save("new", tags=[two])
        views.tidy()
        self.assertEqual(len(self.left()), 2)
        for key in self.left():
            os.utime(attachments._waiting() / key, (1, 1))
        views.tidy()
        self.assertEqual(self.left(), [two["attached"]])
        self.assertFalse(attachments.waits(three["path"]))

    def test_codex_gets_pictures_beside_the_text(self) -> None:
        chat = self.send(None, "Look", self.put(), self.put("a,b.png"), self.put("notes.txt"))
        shot, comma, _ = (file["path"] for file in self.files(chat))
        name, started = f"master-c{chat}", []
        prompt = self.turns[-1][1]

        def popen(cmd: list[str], **_) -> None:
            started.append(cmd)
            raise OSError("not started")

        for runtime in ("codex", "cursor", "claude"):
            cfg = agents.load_config()
            next(item for item in cfg["agents"] if item["name"] == name)["runtime"] = runtime
            agents.save_config(cfg)
            for text in (prompt, "Without"):
                with mock.patch.object(agents, "which_runtime", side_effect=lambda runtime: runtime), mock.patch.object(agents.subprocess, "Popen", side_effect=popen), self.assertRaisesRegex(OSError, "not started"):
                    test_chats.RUN_TURN(name, text)
        self.assertEqual(started[0][-2:], ["--image", shot])
        self.assertIn(comma, " ".join(started[0]))
        for cmd in started[1:]:
            self.assertNotIn("--image", cmd)

    def test_the_page_can_upload_and_open_but_nothing_else(self) -> None:
        with TestClient(server.app, base_url="http://127.0.0.1") as client:
            self.assertEqual(client.post("/api/attachments?name=a.png", content=b"x").status_code, 401)
            client.cookies.set(security.COOKIE, security.token())
            file = client.post("/api/attachments", params={"name": "ä/shot.png"}, content=b"x" * 3_000_000).json()["file"]
            self.assertEqual((file["name"], file["size"]), ("shot.png", 3_000_000))
            page = client.post("/api/attachments", params={"name": "page.html"}, content=b"<script>").json()["file"]
            shown = client.get(f"/api/attachments/{file['attached']}")
            self.assertEqual((shown.headers["content-type"], len(shown.content)), ("image/png", 3_000_000))
            saved = client.get(f"/api/attachments/{page['attached']}")
            self.assertTrue(saved.headers["content-disposition"].startswith("attachment"))
            self.assertIn("sandbox", saved.headers["content-security-policy"])
            missing = client.post("/api/tags/missing", json={"paths": [file["path"], str(self.folder / "x")]}).json()
            self.assertEqual(missing, {"missing": [str(self.folder / "x")]})
            chat = client.post("/api/chats", json={"message": "Look", "files": [{"attached": file["attached"]}]}).json()["chat"]["id"]
            self.wait_turns()
            address = f"/api/chats/{chat}/attachments"
            self.assertEqual(len(client.get(address, params={"name": "shot.png"}).content), 3_000_000)
            for name in ("../.gitignore", "..\\.gitignore", "..", "", str(self.folder / "x"), "none.png"):
                self.assertEqual(client.get(address, params={"name": name}).status_code, 400, name)
            client.post(f"/api/attachments/{page['attached']}/discard", json={})
            self.assertEqual(client.get(f"/api/attachments/{page['attached']}").status_code, 400)


if __name__ == "__main__":
    unittest.main()
