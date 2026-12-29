"""File explorer: read-only, limited to the user's folders, and able to follow agents' paths."""

from __future__ import annotations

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
from stationcrew import files  # noqa: E402


class FileTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.one, self.two = base / "one", base / "two"
        for path, data in {
            "one/content/views.py": b"a\r\nb\r\n",
            "one/catalog/admin.py": b"x",
            "one/content/admin.py": b"y",
            "one/node_modules/views.py": b"no",
            "one/logo.png": b"\x89PNG\0",
            "one/data.bin": b"\0\1",
            "two/notes.md": b"# Hi",
            "secret.txt": b"no",
        }.items():
            (base / path).parent.mkdir(parents=True, exist_ok=True)
            (base / path).write_bytes(data)
        listed = {"folders": [{"path": str(self.one)}, {"path": str(self.two)}], "nearby": []}
        patch = mock.patch.object(agents, "list_folders", return_value=listed)
        patch.start()
        self.addCleanup(patch.stop)

    def test_follows_paths_the_way_agents_write_them(self) -> None:
        root = str(self.one)
        self.assertEqual(files.open_path(root, "content/views.py")["text"], "a\nb\n")
        self.assertEqual(files.open_path(root, "views.py")["path"], "content/views.py")
        other = files.open_path(root, str(self.two / "notes.md"))
        self.assertEqual((other["root"], other["path"]), (str(self.two), "notes.md"))
        self.assertEqual(files.open_path(root, f"content{os.sep}")["kind"], "dir")
        with self.assertRaisesRegex(files.FileError, "2 files match"):
            files.open_path(root, "admin.py")

    def test_links_with_the_old_team_folder_name_still_open(self) -> None:
        note = self.one / ".stationcrew" / "plan.md"
        note.parent.mkdir()
        note.write_text("plan", encoding="utf-8")
        for path in (f".local-agents{os.sep}plan.md", str(self.one / ".local-agents" / "plan.md")):
            self.assertEqual(files.open_path(str(self.one), path)["path"], ".stationcrew/plan.md")

    def test_an_unchanged_file_is_not_read_again(self) -> None:
        root = str(self.one)
        first = files.open_path(root, "content/views.py")
        self.assertTrue(first["inside"])
        self.assertFalse(files.open_path(root, str(self.two / "notes.md"))["inside"])
        again = files.open_path(root, "content/views.py", first["modified"])
        self.assertTrue(again["same"])
        self.assertNotIn("text", again)
        os.utime(self.one / "content" / "views.py", (1, 1))
        self.assertEqual(files.open_path(root, "content/views.py", first["modified"])["text"], "a\nb\n")

    def test_tells_which_files_are_gone(self) -> None:
        there = ["content/views.py", str(self.two / "notes.md")]
        gone = ["views.py", "content", "../secret.txt", str(self.two / "no.md"), "bad\0name"]
        self.assertEqual(files.missing(str(self.one), [*there, *gone]), gone)
        with self.assertRaises(files.FileError):
            files.missing(str(self.two.parent), there)

    def test_never_asks_a_network_computer(self) -> None:
        for path in ("\\\\evil\\share\\a.txt", "//evil/share/a.txt"):
            with mock.patch.object(Path, "resolve", side_effect=AssertionError("looked")), self.assertRaisesRegex(files.FileError, "outside"):
                files.locate(str(self.one), path)

    def test_never_leaves_the_users_folders(self) -> None:
        root = str(self.one)
        secret = str(self.one.parent / "secret.txt")
        for path in ("../secret.txt", secret):
            with self.assertRaises(files.FileError):
                files.open_path(root, path)
        with self.assertRaises(files.FileError):
            files.list_dir(root, "..")
        with self.assertRaises(files.FileError):
            files.list_dir(str(self.one.parent))
        with self.assertRaises(files.FileError):
            files.image(root, "content/views.py")

    def test_lists_searches_and_recognises_kinds(self) -> None:
        root = str(self.one)
        names = [item["name"] for item in files.list_dir(root)["entries"]]
        self.assertEqual(names, ["catalog", "content", "node_modules", "data.bin", "logo.png"])
        self.assertEqual(files.search(root, "content adm")["files"], ["content/admin.py"])
        self.assertEqual(files.search(root, "views")["files"], ["content/views.py"])
        self.assertEqual(files.open_path(root, "logo.png")["kind"], "image")
        self.assertEqual(files.open_path(root, "data.bin")["kind"], "binary")


if __name__ == "__main__":
    unittest.main()
