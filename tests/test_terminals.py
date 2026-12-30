"""The user's own terminals, with a real shell."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import agents  # noqa: E402
from stationcrew import files  # noqa: E402
from stationcrew import team  # noqa: E402
from stationcrew import terminals  # noqa: E402

SHELL = terminals.shell
WINDOWS = sys.platform == "win32"
PY = f'& "{sys.executable}"' if WINDOWS else f"'{sys.executable}'"
CODES = re.compile(r"\x1b\[[0-9;?>=]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[=>]")


class TerminalTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = base / "my project"
        self.root.mkdir()
        for patch in (
            mock.patch.object(agents, "list_folders", return_value={"folders": [{"path": str(self.root)}], "nearby": []}),
            mock.patch.object(team, "STATE_DIR", base / "state"),
            mock.patch.object(agents, "CONFIG_PATH", base / "agents.json"),  # not the user's own variables
            mock.patch.object(terminals, "UNDO_SECONDS", 0.5),
            # Without the settings of whoever runs the tests.
            mock.patch.object(terminals, "shell", return_value=[shutil.which("powershell"), "-NoLogo", "-NoProfile"] if WINDOWS else ["/bin/sh"]),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.all = terminals.Terminals()

        async def stop() -> None:
            await self.all.stop()

        self.addAsyncCleanup(stop)

    def look(self, terminal: terminals.Terminal) -> terminals.Viewer:
        viewer = terminals.Viewer()
        terminal.viewers.append(viewer)
        return viewer

    async def until(self, terminal: terminals.Terminal, viewer: terminals.Viewer, wanted: str, seconds: float = 20) -> str:
        """Read like a page would, answering what a real terminal answers."""
        seen, end = "", time.monotonic() + seconds
        while time.monotonic() < end:
            for message in terminal.take(viewer):
                text = message.get("text", "")
                viewer.kept_up += len(text)
                seen += text
                for question, answer in (("\x1b[c", "\x1b[?1;2c"), ("\x1b[6n", "\x1b[1;1R")):
                    if question in text and terminal.accepts(answer, viewer):
                        terminal.write(answer)
            if wanted in CODES.sub("", seen):
                return CODES.sub("", seen)
            await asyncio.sleep(0.02)
        self.fail(f"never shown: {wanted!r} in {seen[-1500:]!r}")

    async def open(self) -> tuple[terminals.Terminal, terminals.Viewer]:
        terminal = self.all.create(str(self.root))
        viewer = self.look(terminal)
        terminal.size(100, 30)
        terminal.start()
        return terminal, viewer

    async def test_a_shell_in_the_project_folder(self) -> None:
        terminal, viewer = await self.open()
        terminal.write(f"{PY} -c \"import os; print('at', os.path.basename(os.getcwd()), os.get_terminal_size().columns, 'приве' + 'т')\"\r")
        await self.until(terminal, viewer, "at my project 100 привет")
        # Resizing reaches the program.
        terminal.size(70, 20)
        terminal.write(f"{PY} -c \"import os; print('now', *os.get_terminal_size())\"\r")
        await self.until(terminal, viewer, "now 70 20")
        # Ctrl+C stops what runs, not the shell.
        terminal.write(f"{PY} -c \"import time; print('wait' + 'ing', flush=True); time.sleep(60)\"\r")
        await self.until(terminal, viewer, "waiting")
        terminal.write("\x03")
        shown = await self.until(terminal, viewer, "KeyboardInterrupt")
        prompt = "my project>" if WINDOWS else "# " if os.geteuid() == 0 else "$ "
        if prompt not in shown.split("KeyboardInterrupt")[-1]:
            await self.until(terminal, viewer, prompt)  # Windows forgets what is typed before it is back.
        terminal.write("echo ali''ve\r")
        await self.until(terminal, viewer, "alive")
        # A lot of text arrives fast and whole.
        begin = time.monotonic()
        terminal.write(f"{PY} -X utf8 -c \"print('привет €\\n' * 20000 + 'do' + 'ne')\"\r")
        shown = await self.until(terminal, viewer, "done")
        self.assertNotIn("\ufffd", shown)
        self.assertLess(time.monotonic() - begin, 10)
        terminal.write("exit 3\r")
        end = time.monotonic() + 10
        while terminal.process and time.monotonic() < end:
            await asyncio.sleep(0.02)
        self.assertEqual((terminal.process, terminal.code), (None, 3))
        # It can be started again.
        terminal.start()
        terminal.write("echo ag''ain\r")
        await self.until(terminal, viewer, "again")

    async def test_closing_ends_what_runs_unless_it_is_undone(self) -> None:
        terminal, viewer = await self.open()
        beat = self.root / "beat.txt"
        code = "import time,pathlib\nwhile True: pathlib.Path('beat.txt').write_text(str(time.time())); time.sleep(.05)"
        (self.root / "beat.py").write_text(code, encoding="utf-8")
        terminal.write(f"{PY} beat.py\r")
        end = time.monotonic() + 20
        while not beat.exists() and time.monotonic() < end:
            await self.until(terminal, viewer, "")
            await asyncio.sleep(0.05)
        self.assertTrue(beat.exists())
        self.all.close(terminal.id)
        self.assertEqual(self.all.listed(), [])
        self.all.keep(terminal.id)
        await asyncio.sleep(0.8)
        self.assertEqual([item["alive"] for item in self.all.listed()], [True])
        self.all.close(terminal.id)
        end = time.monotonic() + 8
        while (terminal.process or terminal.id in self.all.all) and time.monotonic() < end:
            await asyncio.sleep(0.05)
        self.assertIsNone(terminal.process)
        await asyncio.sleep(0.3)
        last = beat.read_text(encoding="utf-8")
        await asyncio.sleep(0.4)
        self.assertEqual(beat.read_text(encoding="utf-8"), last, "the program still runs")
        self.assertEqual(list(self.all.folder().glob("*.json")), [])
        with self.assertRaisesRegex(terminals.TerminalError, "was closed"):
            self.all.get(terminal.id)

    async def test_output_comes_back_after_a_restart(self) -> None:
        terminal, viewer = await self.open()
        terminal.write("echo be''fore\r")
        await self.until(terminal, viewer, "before")
        second = self.all.create(str(self.root))
        self.assertEqual((terminal.number, second.number), (1, 2))
        await self.all.stop()
        self.all = terminals.Terminals()
        self.assertEqual(sorted((item["number"], item["alive"]) for item in self.all.listed()), [(1, False), (2, False)])
        again = self.all.get(terminal.id)
        viewer = self.look(again)
        first = next(message["again"] for message in again.take(viewer) if "again" in message)
        self.assertIn("before", CODES.sub("", first))
        again.start()
        again.write("echo af''ter\r")
        await self.until(again, viewer, "after")

    async def test_a_lot_of_output(self) -> None:
        terminal, viewer = await self.open()
        await self.until(terminal, viewer, "")
        with mock.patch.object(terminals, "LIMIT", 10_000), mock.patch.object(terminals, "AHEAD", 50_000):
            terminal._add("\x1b[?1049h")
            # A page that doesn't keep up is not sent more and more.
            for n in range(200):
                terminal._add(f"line {n} " + "x" * 990 + "\n")
                terminal.take(viewer)
            self.assertLess(viewer.at - viewer.kept_up, 60_000)
            self.assertLessEqual(len(terminal.text), 20_000)
            viewer.kept_up = viewer.at
            again = ["".join(message.get("again", "") + message.get("text", "") for message in terminal.take(viewer))]
            # It starts over with the newest output, still in full-screen mode, at the start of a line.
            self.assertRegex(again[0], r"^(\x1b\[\?\d+[hl])*line 1\d\d ")
            self.assertIn("\x1b[?1049h", again[0])
            self.assertIn("line 199 ", again[0])

    async def test_only_one_page_answers_a_program(self) -> None:
        terminal, old = await self.open()
        new = self.look(terminal)
        self.assertFalse(terminal.accepts("\x1b[12;1R", old))
        self.assertTrue(terminal.accepts("\x1b[12;1R", new))
        self.assertTrue(terminal.accepts("ls", old))
        self.assertFalse(terminal.accepts("\x1b[?1;2c", new))
        self.assertTrue(terminal.accepts("\x1b[A", new))

    async def test_only_in_the_users_folders(self) -> None:
        with self.assertRaises(files.FileError):
            self.all.create(str(self.root.parent))
        with mock.patch.object(Path, "home", return_value=self.root):
            home = self.all.create("")
            home.start()
            self.assertIsNotNone(home.process)
        gone = self.all.create(str(self.root))
        gone.root = str(self.root / "gone")
        with self.assertRaisesRegex(terminals.TerminalError, "no longer exists"):
            gone.start()

    def test_the_shell_of_this_computer(self) -> None:
        program = SHELL()[0]
        self.assertTrue(Path(program).is_file(), program)

    def test_the_environment_is_the_users_own(self) -> None:
        own = os.path.join(sys.prefix, "Scripts" if WINDOWS else "bin")
        given = {"PATH": os.pathsep.join([own, "keep"]), "VIRTUAL_ENV": sys.prefix, "npm_execpath": "x", "npm_config_yes": "1", "NPM_TOKEN": "t"}
        with mock.patch.dict(os.environ, given, clear=True), mock.patch.object(sys, "base_prefix", "elsewhere"):
            env = terminals.environment()
        self.assertEqual(env["PATH"], "keep")
        self.assertNotIn("VIRTUAL_ENV", env)
        self.assertEqual({name for name in env if name.lower().startswith("npm_")}, {"NPM_TOKEN"})

    def test_a_missing_package_is_explained(self) -> None:
        if not WINDOWS:
            self.skipTest("only Windows needs a package")
        with mock.patch.dict(sys.modules, {"winpty": None}), self.assertRaisesRegex(terminals.TerminalError, "pywinpty"):
            terminals._Windows(str(self.root), 80, 24)


if __name__ == "__main__":
    unittest.main()
