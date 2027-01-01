"""File explorer: limited to the user's folders, and able to follow agents' paths."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import agents  # noqa: E402
from stationcrew import files  # noqa: E402
from stationcrew import team  # noqa: E402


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
        self.chats: list[dict] = []
        for patch in (
            mock.patch.object(agents, "list_folders", return_value=listed),
            mock.patch.object(agents, "list_chats", side_effect=lambda: self.chats),
            mock.patch.object(team, "STATE_DIR", base / "state"),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def save(self, path: str, text: str) -> dict:
        root = str(self.one)
        return files.save(root, path, text, files.open_path(root, path, exact=True)["version"])

    def test_saving_only_replaces_the_version_that_was_open(self) -> None:
        root, file = str(self.one), self.one / "content" / "admin.py"
        version = files.open_path(root, "content/admin.py")["version"]
        file.write_bytes(b"theirs")
        got = files.save(root, "content/admin.py", "mine", version)
        self.assertEqual((got["conflict"]["text"], file.read_bytes()), ("theirs", b"theirs"))
        saved = files.save(root, "content/admin.py", "mine", got["conflict"]["version"])
        self.assertEqual((saved["version"], file.read_bytes()), (files.open_path(root, "content/admin.py")["version"], b"mine"))
        file.unlink()
        self.assertEqual(files.save(root, "content/admin.py", "more", saved["version"]), {"gone": True})
        self.assertFalse(file.exists())
        # It must not find the other admin.py, which has the same name.
        self.assertEqual(files.open_path(root, "content/admin.py", exact=True)["kind"], "gone")
        files.save(root, "content/admin.py", "more", "")
        self.assertEqual(file.read_bytes(), b"more")
        self.assertEqual(files.save(root, "content/admin.py", "again", "")["conflict"]["text"], "more")

    def test_saving_keeps_how_the_file_was_written(self) -> None:
        for before, text, after in (
            (b"a\r\nb\r\n", "a\nX\nb\n", b"a\r\nX\r\nb\r\n"),
            (b"a\nb\n", "a\r\nX\n", b"a\nX\n"),
            (b"a\r\nb\nc\r\nd\r\n", "a\nb\nX\nd\n", b"a\r\nb\nX\r\nd\r\n"),
            (b"a\nb\r\nc\n", "a\nb\nc\nX", b"a\nb\r\nc\nX"),
            (b"\xef\xbb\xbfa\n", "é\n", b"\xef\xbb\xbf\xc3\xa9\n"),
            ("\ufeffa\n".encode("utf-16-le"), "é\n", "\ufeffé\n".encode("utf-16-le")),
            (b"", "a\n", b"a\n"),
            (b"a\r\n", "", b""),
        ):
            (self.one / "f.txt").write_bytes(before)
            self.assertIn("version", self.save("f.txt", text))
            self.assertEqual((self.one / "f.txt").read_bytes(), after, before)

    def test_files_that_saving_would_damage_are_locked(self) -> None:
        for raw in (b"caf\xe9\n", b"a\rb\n", b"x" * (files.TEXT_LIMIT + 1)):
            (self.one / "f.txt").write_bytes(raw)
            self.assertTrue(files.open_path(str(self.one), "f.txt")["locked"])
            with self.assertRaises(files.FileError):
                self.save("f.txt", "new")
            self.assertEqual((self.one / "f.txt").read_bytes(), raw)
        (self.one / "f.txt").write_bytes(b"a")
        for text in ("x" * (files.TEXT_LIMIT + 1), "\ud800"):
            with self.assertRaises(files.FileError):
                self.save("f.txt", text)
            self.assertEqual((self.one / "f.txt").read_bytes(), b"a")

    def test_saving_stays_inside_the_folders(self) -> None:
        outside = self.one.parent / "secret.txt"
        for path in ("../secret.txt", str(outside), "//server/share/x.txt", "../new.txt"):
            for version in ("", "x"):
                with self.assertRaises(files.FileError, msg=path):
                    files.save(str(self.one), path, "mine", version)
            with self.assertRaises(files.FileError, msg=path):
                files.keep_edit(str(self.one), path, "mine")
        self.assertEqual(outside.read_bytes(), b"no")
        self.assertFalse((self.one.parent / "new.txt").exists())

    def test_unsaved_text_is_kept_until_it_is_saved(self) -> None:
        root = str(self.one)
        got = files.open_path(root, "content/views.py")
        self.assertIsNone(got["edit"])
        files.keep_edit(root, "content/views.py", "mine", got["text"], got["version"])
        self.assertEqual(files.edits.listed(), [{"root": root, "path": "content/views.py"}])
        kept = {"text": "mine", "base": "a\nb\n", "version": got["version"]}
        self.assertEqual(files.open_path(root, "content/views.py")["edit"], kept)
        (self.one / "content" / "views.py").unlink()
        self.assertEqual(files.open_path(root, "content/views.py", exact=True)["edit"], kept)
        files.save(root, "content/views.py", "mine", "")
        self.assertEqual(files.edits.listed(), [])
        files.keep_edit(root, "content/views.py", "more")
        files.keep_edit(root, "content/views.py", None)
        self.assertEqual(files.edits.listed(), [])

    def test_who_changed_a_file_is_only_said_when_it_is_known(self) -> None:
        def by(*chats: dict) -> tuple[str, bool]:
            self.chats = [{"id": str(i), "project": str(self.one), "working": None, "updated": "2020-01-01T00:00:00+00:00", "last_kind": "reply", "last_who": "tester", **item} for i, item in enumerate(chats)]
            got = files.open_path(str(self.one), "content/views.py")["by"]
            return got["who"], got["agent"]

        now = datetime.now(timezone.utc).isoformat()
        one = {"working": {"who": "tester", "all": [{"who": "tester"}]}}
        self.assertEqual(by(), ("", False))
        self.assertEqual(by({}), ("", False))
        self.assertEqual(by(one), ("tester", True))
        self.assertEqual(by({"updated": now}), ("tester", True))
        self.assertEqual(by({"updated": now, "last_kind": "user", "last_who": "you"}), ("", False))
        self.assertEqual(by(one, {"updated": now, "last_who": "writer"}), ("", True))
        self.assertEqual(by({"working": {"who": "a", "all": [{"who": "a"}, {"who": "b"}]}}), ("", True))
        self.assertEqual(by({**one, "project": str(self.two)}), ("", False))
        # For a file in another folder, only the agents who work there count.
        self.chats[0]["project"] = str(self.two)
        self.assertEqual(files.open_path(str(self.one), str(self.two / "notes.md"))["by"], {"who": "tester", "agent": True})

    def test_follows_paths_the_way_agents_write_them(self) -> None:
        root = str(self.one)
        self.assertEqual(files.open_path(root, "content/views.py")["text"], "a\nb\n")
        self.assertEqual(files.open_path(root, "views.py")["path"], "content/views.py")
        other = files.open_path(root, str(self.two / "notes.md"))
        self.assertEqual((other["root"], other["path"]), (str(self.two), "notes.md"))
        self.assertEqual(files.open_path(root, f"content{os.sep}")["kind"], "dir")
        with self.assertRaisesRegex(files.FileError, "2 files match"):
            files.open_path(root, "admin.py")

    def test_a_link_can_mean_a_file_in_any_folder_of_the_project(self) -> None:
        root = str(self.one)
        (self.two / "content").mkdir()
        (self.two / "content" / "admin.py").write_bytes(b"z")
        (self.two / "only.py").write_bytes(b"only")
        config = {"projects": [{"id": "p", "name": "Shop", "folders": [{"path": root, "note": ""}, {"path": str(self.two), "note": ""}]}]}
        with mock.patch.object(agents, "load_config", return_value=config):
            found = lambda path, group="p": [(item["folder"], item["path"]) for item in files.open_path(root, path, group=group)["files"]]  # noqa: E731
            self.assertEqual(found("content/admin.py"), [("one", "content/admin.py"), ("two", "content/admin.py")])
            self.assertEqual(sorted(found("admin.py")), [("one", "catalog/admin.py"), ("one", "content/admin.py"), ("two", "content/admin.py")])
            self.assertEqual([item["dir"] for item in files.open_path(root, "content", group="p")["files"]], [True, True])
            # With the folder's name, or with only one such file, nothing has to be asked.
            for path, text in (("two/content/admin.py", "z"), ("only.py", "only"), ("views.py", "a\nb\n"), (str(self.two / "only.py"), "only")):
                self.assertEqual(files.open_path(root, path, group="p")["text"], text)
            self.assertFalse(files.open_path(root, "only.py", group="p")["inside"])
            with self.assertRaisesRegex(files.FileError, "nope.py was not found in Shop"):
                files.open_path(root, "nope.py", group="p")
            for path in ("../secret.txt", "..\\secret.txt"):
                with self.assertRaises(files.FileError):
                    files.open_path(root, path, group="p")
            # A folder on its own also asks, and never looks elsewhere.
            self.assertEqual(sorted(found("admin.py", "")), [("one", "catalog/admin.py"), ("one", "content/admin.py")])
            with self.assertRaises(files.FileError):
                files.open_path(root, "only.py", group="")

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

    def test_web_pages_are_served_only_from_the_users_folders(self) -> None:
        patch = mock.patch.object(agents, "STATE_DIR", self.one.parent / "state")  # the key comes from the access token, which must not be the user's own
        patch.start()
        self.addCleanup(patch.stop)
        (self.one / "site" / "css").mkdir(parents=True)
        (self.one / "site" / "index.html").write_text("<title>Hi</title>", encoding="utf-8")
        (self.one / "site" / "css" / "a.css").write_text("b{}", encoding="utf-8")
        (self.one / "page.HTM").write_text("x", encoding="utf-8")
        # On Windows open_path gives paths with backslashes.
        key, rest = files.page(str(self.one), str(Path("site", "index.html"))).split("/", 1)
        self.assertEqual((rest, len(key)), ("site/index.html", 32))
        self.assertEqual(files.page(str(self.one), "page.HTM"), f"{key}/page.HTM")
        self.assertNotEqual(files.page_key(self.two), key)
        # The page's own files come from the same folder, and a folder gives its index.html.
        self.assertEqual(files.served(key, "site/css/a.css"), (self.one / "site" / "css" / "a.css").resolve())
        self.assertEqual(files.served(key, "site"), (self.one / "site" / "index.html").resolve())
        for wrong, path in ((key, "../secret.txt"), (key, "nothing.html"), ("0" * 32, "site/index.html"), (files.page_key(self.one.parent), "secret.txt")):
            with self.assertRaises(files.FileError, msg=path):
                files.served(wrong, path)
        # Only web pages, and only in the user's folders.
        for root, path in ((str(self.one), "content/views.py"), (str(self.one), "../secret.txt"), (str(self.one.parent), "secret.txt"), (str(self.one), "site")):
            with self.assertRaises(files.FileError, msg=path):
                files.page(root, path)
        # The key stays the same after a restart, and a folder that is no longer the user's is closed.
        self.assertEqual(files.page_key(self.one), key)
        with mock.patch.object(agents, "list_folders", return_value={"folders": [{"path": str(self.two)}], "nearby": []}), self.assertRaises(files.FileError):
            files.served(key, "site/index.html")


if __name__ == "__main__":
    unittest.main()
