"""The menu of the project tree: new, rename, copy, move and delete, and showing things in other programs."""

from __future__ import annotations

import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import agents, explorer, files, programs, team  # noqa: E402


class ExplorerTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.one, self.two, self.bin = self.base / "one", self.base / "two", self.base / "bin"
        for path in ("one/src/a.txt", "one/src/deep/b.txt", "one/a.txt", "one/.env", "two/n.md", "secret.txt"):
            (self.base / path).parent.mkdir(parents=True, exist_ok=True)
            (self.base / path).write_text(path, encoding="utf-8")
        self.bin.mkdir()
        self.listed = {"folders": [{"path": str(self.one)}, {"path": str(self.two)}], "nearby": []}
        for patch in (
            mock.patch.object(agents, "list_folders", side_effect=lambda: self.listed),
            mock.patch.object(agents, "list_chats", return_value=[]),
            mock.patch.object(team, "STATE_DIR", self.base / "state"),
            # Never the real one.
            mock.patch.object(programs, "trash", side_effect=lambda path: path.rename(self.bin / path.name)),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.root = str(self.one)

    def fails(self, text: str, work, *values) -> None:
        with self.assertRaisesRegex(files.FileError, text):
            work(*values)

    def link(self, path: Path, to: Path) -> None:
        try:
            path.symlink_to(to, target_is_directory=to.is_dir())
        except OSError:
            self.skipTest("links need a permission here")

    def test_new_files_and_folders(self) -> None:
        self.assertEqual(explorer.create(self.root, "src", " new file.ts ", False), {"path": "src/new file.ts"})
        self.assertEqual((self.one / "src/new file.ts").read_bytes(), b"")
        self.assertEqual(explorer.create(self.root, "", "docs", True), {"path": "docs"})
        self.assertTrue((self.one / "docs").is_dir())
        self.fails("already exists", explorer.create, self.root, "", "a.txt", False)
        self.fails("already exists", explorer.create, self.root, "", "src", True)
        self.assertEqual((self.one / "a.txt").read_text(), "one/a.txt")
        for name in ("", " ", ".", "..", "../x", "a/b", "a\\b", "a\0b", "a\nb"):
            self.fails("empty or contain", explorer.create, self.root, "", name, False)
        self.fails("outside", explorer.create, self.root, "..", "x", False)
        self.fails("no longer exists", explorer.create, self.root, "a.txt", "x", False)
        self.fails("not one of your folders", explorer.create, str(self.base), "", "x", False)

    @unittest.skipUnless(os.name == "nt", "only Windows has these rules")
    def test_names_windows_does_not_allow(self) -> None:
        for name in ("a:b", "a?", "con", "NUL.txt", "com1", "end."):
            self.fails("Windows doesn’t allow", explorer.create, self.root, "", name, False)

    def test_renaming(self) -> None:
        self.assertEqual(explorer.rename(self.root, "src/a.txt", "b.txt"), {"path": "src/b.txt"})
        self.assertEqual((self.one / "src/b.txt").read_text(), "one/src/a.txt")
        self.assertEqual(explorer.rename(self.root, "src/b.txt", "B.txt"), {"path": "src/B.txt"})
        self.assertEqual(sorted(os.listdir(self.one / "src")), ["B.txt", "deep"])
        self.fails("already exists", explorer.rename, self.root, "src/B.txt", "deep")
        self.fails("already exists", explorer.rename, self.root, ".env", "a.txt")
        self.assertEqual((self.one / "a.txt").read_text(), "one/a.txt")
        self.assertEqual(explorer.rename(self.root, "src", "lib"), {"path": "lib"})
        self.assertTrue((self.one / "lib/deep/b.txt").is_file())
        self.fails("no longer exists", explorer.rename, self.root, "src", "x")
        self.fails("empty or contain", explorer.rename, self.root, "lib", "../lib")
        self.fails("one of your folders", explorer.rename, self.root, "", "x")
        for path in ("../secret.txt", str(self.base / "secret.txt"), "src/../../secret.txt"):
            self.fails("outside", explorer.rename, self.root, path, "x")

    def test_copying_and_moving(self) -> None:
        paste = lambda to, path, move=False, root=self.root: explorer.paste(root, to, self.root, path, move)["path"]  # noqa: E731
        self.assertEqual([paste("", "a.txt"), paste("", "a.txt"), paste("", ".env")], ["a copy.txt", "a copy 2.txt", ".env copy"])
        self.assertEqual(paste("", "src"), "src copy")
        self.assertTrue((self.one / "src copy/deep/b.txt").is_file())
        self.assertEqual(paste("", "src", root=str(self.two)), "src")
        self.assertTrue((self.one / "src/deep/b.txt").is_file() and (self.two / "src/deep/b.txt").is_file())
        self.fails("already exists", paste, "src", "a.txt", True)
        self.assertEqual((self.one / "src/a.txt").read_text(), "one/src/a.txt")
        self.assertEqual(paste("src/deep", "a.txt", True), "src/deep/a.txt")
        self.assertFalse((self.one / "a.txt").exists())
        self.assertEqual(paste("src/deep", "src/deep/a.txt", True), "src/deep/a.txt")
        for move in (True, False):
            self.fails("into itself", paste, "src/deep", "src", move)
            self.fails("own folder", explorer.paste, str(self.two), "", self.root, ".", move)
            self.fails("outside", paste, "", "../secret.txt", move)

    def test_a_copy_that_fails_leaves_nothing_behind(self) -> None:
        with mock.patch.object(explorer.shutil, "copy2", side_effect=OSError(28, "No space left")):
            self.fails("No space left", explorer.paste, str(self.two), "", self.root, "a.txt", False)
        with mock.patch.object(explorer.shutil, "copytree", side_effect=explorer.shutil.Error([("a", "b", "locked")])):
            self.fails("can’t be read", explorer.paste, str(self.two), "", self.root, "src", False)
        self.assertEqual(os.listdir(self.two), ["n.md"])
        # Something with that name came up in the meantime. It isn't ours to remove.
        with mock.patch.object(explorer, "_free", return_value=self.two / "n.md"):
            self.fails("Can’t copy", explorer.paste, str(self.two), "", self.root, "a.txt", False)
        self.assertEqual((self.two / "n.md").read_text(), "two/n.md")

    def test_deleting_goes_to_the_trash(self) -> None:
        explorer.delete(self.root, "src")
        self.assertTrue((self.bin / "src/deep/b.txt").is_file() and not (self.one / "src").exists())
        for path, text in (("", "own folder"), (".", "own folder"), ("src", "no longer exists"), ("../secret.txt", "outside")):
            self.fails(text, explorer.delete, self.root, path)

    def test_folders_the_user_has_in_stationcrew_stay(self) -> None:
        self.listed["folders"].append({"path": str(self.one / "src/deep")})
        for work in (lambda: explorer.delete(self.root, "src"), lambda: explorer.rename(self.root, "src", "x"), lambda: explorer.paste(str(self.two), "", self.root, "src", True)):
            self.fails("deep is one of your folders", work)
        explorer.delete(self.root, "src/a.txt")

    def test_text_that_is_not_saved_stays_with_its_file(self) -> None:
        files.keep_edit(self.root, "src/deep/b.txt", "mine", "one/src/deep/b.txt", "v")
        for path in ("src", "src/deep/b.txt"):
            self.fails("b.txt has changes", explorer.delete, self.root, path)
            self.fails("b.txt has changes", explorer.rename, self.root, path, "x")
        explorer.rename(self.root, "src/a.txt", "x")

    def test_a_link_is_not_what_it_leads_to(self) -> None:
        self.link(self.one / "out", self.two)
        self.fails("outside", explorer.delete, self.root, "out/n.md")
        self.fails("outside", explorer.create, self.root, "out", "x", False)
        explorer.paste(self.root, "src", self.root, "out", False)
        self.assertTrue((self.one / "src/out").is_symlink())
        explorer.rename(self.root, "out", "away")
        explorer.delete(self.root, "away")
        self.assertTrue((self.two / "n.md").is_file())


class ProgramTests(unittest.TestCase):
    """Each system's own way. Nothing is really started."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.page = self.folder / "a & b,1%.html"
        self.page.write_text("x", encoding="utf-8")

    def on(self, system: str, *commands: str, **screen: str) -> mock.Mock:
        fake = mock.Mock(wraps=os)
        fake.name, fake.environ = "nt" if system == "win32" else "posix", screen
        popen = mock.Mock()
        popen.return_value.wait.return_value = 0
        for patch in (mock.patch.object(programs, "os", fake), mock.patch.object(programs.sys, "platform", system), mock.patch.object(programs.subprocess, "Popen", popen),
                      mock.patch.object(programs.shutil, "which", side_effect=lambda name: f"/bin/{name}" if name in commands else None)):
            patch.start()
            self.addCleanup(patch.stop)
        return popen

    def test_the_browser_on_windows(self) -> None:
        popen, address = self.on("win32"), self.page.as_uri()
        self.assertNotRegex(address, r'[ "]')
        for command, wanted in (('"C:\\b.exe" --one %1', f'"C:\\b.exe" --one {address}'), ('"C:\\b.exe" -url "%1"', f'"C:\\b.exe" -url "{address}"'), ('"C:\\b.exe"', f'"C:\\b.exe" "{address}"')):
            with mock.patch.object(programs, "_windows_browser", return_value=command):
                programs.browse(self.page)
            self.assertEqual(popen.call_args.args[0], wanted)
        with mock.patch.object(programs, "_windows_browser", side_effect=OSError), self.assertRaisesRegex(programs.ProgramError, "default browser"):
            programs.browse(self.page)

    def test_the_browser_on_macos(self) -> None:
        popen = self.on("darwin")
        with mock.patch.object(programs.Path, "home", return_value=self.folder):
            programs.browse(self.page)
            self.assertEqual(popen.call_args.args[0], ["open", "-b", "com.apple.safari", str(self.page)])
            chosen = self.folder / "Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist"
            chosen.parent.mkdir(parents=True)
            chosen.write_bytes(plistlib.dumps({"LSHandlers": [{"LSHandlerContentType": "x"}, {"LSHandlerURLScheme": "http", "LSHandlerRoleAll": "org.mozilla.firefox"}]}, fmt=plistlib.FMT_BINARY))
            programs.browse(self.page)
        self.assertEqual(popen.call_args.args[0][2], "org.mozilla.firefox")

    def test_the_browser_on_linux(self) -> None:
        popen = self.on("linux", "xdg-settings", "gtk-launch", "xdg-open", DISPLAY=":0")
        with mock.patch.object(programs.subprocess, "run", return_value=SimpleNamespace(stdout="firefox.desktop\n")):
            programs.browse(self.page)
        self.assertEqual(popen.call_args.args[0], ["/bin/gtk-launch", "firefox.desktop", self.page.as_uri()])

    def test_the_browser_on_a_small_linux(self) -> None:
        popen = self.on("linux", "xdg-open", DISPLAY=":0")
        programs.browse(self.page)
        self.assertEqual(popen.call_args.args[0], ["/bin/xdg-open", str(self.page)])
        picture = self.page.with_suffix(".svg")
        picture.write_text("x", encoding="utf-8")
        with self.assertRaisesRegex(programs.ProgramError, "default one"):
            programs.browse(picture)

    def test_programs_never_go_to_the_browser(self) -> None:
        self.on("win32")
        for name in ("run.exe", "run.bat", "run.js", "page.hta", "page.url"):
            (self.folder / name).write_text("x", encoding="utf-8")
            with self.assertRaisesRegex(programs.ProgramError, "can't be shown"):
                programs.browse(self.folder / name)

    def test_the_file_manager_on_windows(self) -> None:
        popen = self.on("win32", SystemRoot="C:\\Windows")
        popen.return_value.wait.return_value = 1  # as Explorer always says
        programs.reveal(self.page)
        self.assertRegex(popen.call_args.args[0], r'^"C:\\Windows.explorer\.exe" /select,"')
        self.assertTrue(popen.call_args.args[0].endswith(f'"{self.page}"'))

    def test_the_file_manager_on_macos(self) -> None:
        popen = self.on("darwin")
        programs.reveal(self.page)
        self.assertEqual(popen.call_args.args[0], ["open", "-R", str(self.page)])

    def test_the_file_manager_on_linux(self) -> None:
        popen = self.on("linux", "dbus-send", "xdg-open", DISPLAY=":0")
        programs.reveal(self.page)
        self.assertIn(f"array:string:{self.page.as_uri()}", popen.call_args.args[0])
        self.assertEqual(self.page.as_uri().count(","), 0)
        popen.return_value.wait.side_effect = [1, 0]  # no file manager that can select a file: only its folder
        programs.reveal(self.page)
        self.assertEqual(popen.call_args.args[0], ["/bin/xdg-open", str(self.folder)])

    def test_without_a_desktop(self) -> None:
        self.on("linux", "xdg-open")
        for work in (programs.reveal, programs.browse):
            with self.assertRaisesRegex(programs.ProgramError, "without a desktop"):
                work(self.page)

    def test_the_trash_on_macos_and_linux(self) -> None:
        for system, first in (("darwin", "osascript"), ("linux", "/bin/gio")):
            self.on(system, "gio")
            with mock.patch.object(programs.subprocess, "run", return_value=SimpleNamespace(returncode=1)) as run, self.assertRaisesRegex(programs.ProgramError, "could not be moved"):
                programs.trash(self.page)
            self.assertEqual((run.call_args.args[0][0], run.call_args.args[0][-1]), (first, str(self.page)))
            self.assertTrue(self.page.exists())

            def run_it(*_, **__):
                self.page.rename(self.folder / "gone")
                return SimpleNamespace(returncode=0)

            with mock.patch.object(programs.subprocess, "run", side_effect=run_it):
                programs.trash(self.page)
            (self.folder / "gone").rename(self.page)
            with mock.patch.object(programs.subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 1)), self.assertRaises(programs.ProgramError):
                programs.trash(self.page)

    def test_linux_without_a_trash(self) -> None:
        self.on("linux")
        with self.assertRaisesRegex(programs.ProgramError, "needs the command gio"):
            programs.trash(self.page)

    @unittest.skipUnless(os.name == "nt", "only Windows")
    def test_a_drive_without_a_recycle_bin(self) -> None:
        with mock.patch.object(programs.ctypes.windll.kernel32, "GetDriveTypeW", return_value=4), mock.patch.object(programs.ctypes.windll.shell32, "SHFileOperationW", side_effect=AssertionError("deleted")):
            with self.assertRaisesRegex(programs.ProgramError, "Recycle Bin"):
                programs.trash(self.page)


if __name__ == "__main__":
    unittest.main()
