"""The user's own terminals: a shell in a project folder, shown in the page.

They belong to the project, so every chat in a folder shows the same ones. They keep running while no page is open.
"""

from __future__ import annotations

import asyncio
import codecs
import ctypes
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from . import agents, files, team, variables, views
from .blanks import blank

LIMIT = 400_000  # Characters of output kept for each terminal.
AHEAD = 1_000_000  # Characters a page may be behind before it has to say it kept up.
SAVE_SECONDS = 5.0
UNDO_SECONDS = 12.0  # A closed terminal can be brought back for this long. The page offers it for 8.
WINDOWS = sys.platform == "win32"
# Settings of the screen, such as the one full-screen programs draw on. They still count when the output that set them is cut.
MODE = re.compile(r"\x1b\[\?([\d;]+)([hl])")
# What a terminal answers by itself, when a program asks where the cursor is or what it supports.
REPLY = re.compile(r"(?:\x1b\[[?>=]?[\d;]*[Rcn]|\x1b\[[IO]|\x1b\[\?[\d;]*\$y|\x1b[P\]][^\x07\x1b]*(?:\x07|\x1b\\))+")
NORMAL = "\x1b[?1049l\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1004l\x1b[?1006l\x1b[?2004l\x1b[?1l\x1b[?25h\x1b[0m"


class TerminalError(Exception):
    """Raised for user-facing terminal errors."""


def shell() -> list[str]:
    if WINDOWS:
        found = shutil.which("pwsh") or shutil.which("powershell")
        return [found, "-NoLogo"] if found else [os.environ.get("COMSPEC", "cmd.exe")]
    wanted = [os.environ.get("SHELL", ""), "/bin/zsh", "/bin/bash", "/bin/sh"] if sys.platform == "darwin" else [os.environ.get("SHELL", ""), "/bin/bash", "/bin/sh"]
    found = next((path for path in wanted if path and os.access(path, os.X_OK)), "/bin/sh")
    # Terminal programs on macOS start a login shell, which is what finds tools installed with Homebrew.
    return [found, "-l"] if sys.platform == "darwin" else [found]


def environment(place: str = "") -> dict[str, str]:
    """The user's own environment, without what was only set to run stationcrew, and with the variables saved for this place."""
    env = dict(os.environ)
    if sys.prefix != sys.base_prefix:
        own = {os.path.normcase(os.path.join(sys.prefix, name)) for name in ("Scripts", "bin")}
        env["PATH"] = os.pathsep.join(part for part in env.get("PATH", "").split(os.pathsep) if os.path.normcase(os.path.normpath(part or ".")) not in own)
        if os.path.normcase(env.get("VIRTUAL_ENV", "")) == os.path.normcase(sys.prefix):
            del env["VIRTUAL_ENV"]
    if any(name.lower() == "npm_execpath" for name in env):
        # Started with npx. Its settings would change how npm works in the terminal.
        env = {name: value for name, value in env.items() if not name.lower().startswith(("npm_config_", "npm_lifecycle_", "npm_package_", "npm_execpath", "npm_node_execpath", "npm_command"))}
    env.pop("UV_RUN_RECURSION_DEPTH", None)
    env.update(TERM="xterm-256color", COLORTERM="truecolor", TERM_PROGRAM="stationcrew")
    return variables.merge(env, variables.given("terminals", place)[0])


# --- the program behind it ---------------------------------------------------------


class _Windows:
    """Uses the plain PTY of pywinpty. Its PtyProcess passes everything through a local socket, which is far slower."""

    def __init__(self, cwd: str, cols: int, rows: int, place: str = "") -> None:
        try:
            from winpty import PTY, WinptyError
        except ImportError as exc:
            raise TerminalError("Terminals need the pywinpty package, which is missing. Reinstall stationcrew to add it.") from exc
        self.error = WinptyError
        # A program started in the background can have Ctrl+C switched off, and everything it starts inherits that.
        ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)
        program, *options = shell()
        env = "".join(f"{name}={value}\0" for name, value in environment(place).items())
        try:
            self.pty = PTY(cols, rows)
            self.pty.spawn(program, cwd=cwd, env=env, cmdline=" " + subprocess.list2cmdline(options) if options else None)
        except WinptyError as exc:
            raise OSError(str(exc)) from exc

    def read(self) -> str:
        while True:
            try:
                if text := self.pty.read(blocking=True):
                    return text
                over = self.pty.iseof() or not self.pty.isalive()
            except self.error as exc:
                raise EOFError from exc
            if over:
                raise EOFError
            time.sleep(0.01)

    def write(self, text: str) -> None:
        try:
            self.pty.write(text)
        except self.error as exc:
            raise EOFError from exc

    def size(self, cols: int, rows: int) -> None:
        try:
            self.pty.set_size(cols, rows)
        except self.error as exc:
            raise EOFError from exc

    def end(self) -> None:
        try:
            os.kill(self.pty.pid, signal.SIGTERM)
        except (AttributeError, OSError):
            pass  # It just ended.
        # Reading ends by itself now. Don't call cancel_io here: it can freeze the whole server.

    def code(self) -> int:
        return int(self.pty.get_exitstatus() or 0)

    def close(self) -> None:
        # Closing the console ends everything that still runs in it.
        self.pty = None


class _Unix:
    def __init__(self, cwd: str, cols: int, rows: int, place: str = "") -> None:
        import pty

        self.fd, inner = pty.openpty()
        self.size(cols, rows)
        # The shell needs this as its controlling terminal for Ctrl+C and job control. A small program sets that up and
        # becomes the shell, because running code between fork and exec isn't safe in a server with threads.
        start = "import fcntl,os,sys,termios;fcntl.ioctl(0,termios.TIOCSCTTY,0);os.execv(sys.argv[1],sys.argv[1:])"
        try:
            self.process = subprocess.Popen([sys.executable, "-I", "-S", "-c", start, *shell()], cwd=cwd, env=environment(place), stdin=inner, stdout=inner, stderr=inner, start_new_session=True)
        except BaseException:
            os.close(self.fd)
            raise
        finally:
            os.close(inner)
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")

    def read(self) -> str:
        while True:
            try:
                data = os.read(self.fd, 65536)
            except OSError as exc:  # Linux reports the end this way.
                raise EOFError from exc
            if not data:
                raise EOFError
            if text := self.decoder.decode(data):
                return text

    def write(self, text: str) -> None:
        data = text.encode("utf-8", errors="replace")
        while data:
            data = data[os.write(self.fd, data) :]

    def size(self, cols: int, rows: int) -> None:
        import fcntl
        import struct
        import termios

        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def end(self) -> None:
        groups = {self.process.pid}
        try:
            groups.add(os.tcgetpgrp(self.fd))  # What runs in front has a group of its own.
        except OSError:
            pass
        for sign in (signal.SIGHUP, signal.SIGKILL):
            for group in groups:
                try:
                    if group > 1:
                        os.killpg(group, sign)
                except (ProcessLookupError, PermissionError):
                    pass
            try:
                self.process.wait(0.5)
            except subprocess.TimeoutExpired:
                pass

    def code(self) -> int:
        try:
            return self.process.wait(2)
        except subprocess.TimeoutExpired:
            return 0

    def close(self) -> None:
        os.close(self.fd)


# --- one terminal ------------------------------------------------------------------


class Viewer:
    """One page that shows a terminal."""

    def __init__(self) -> None:
        self.wake = asyncio.Event()
        self.at = -1  # How much of the output it has. -1: nothing yet.
        self.kept_up = 0
        self.state: dict[str, Any] = {}


class Terminal:
    def __init__(self, shared: "Terminals", root: str, number: int, id: str = "", text: str = "", path: str = "", group: str = "") -> None:
        self.shared, self.root, self.number, self.id = shared, root, number, id or uuid.uuid4().hex[:12]
        self.path = path  # The folder in root where it starts.
        self.group = group  # The project with several folders it was opened in. That decides which variables it gets.
        self.lock = threading.RLock()
        self.text, self.first = text, 0  # The output, and how much was cut off before it.
        self.modes: dict[str, str] = {}
        self.told = len(text)  # Output up to here was shown before, so its questions have been answered.
        self.process: Any = None
        self.code: int | None = None
        self.cols, self.rows = 80, 24
        self.viewers: list[Viewer] = []  # The last one is the one in use.
        self.changed = bool(text)
        self.closing: asyncio.TimerHandle | None = None

    @property
    def end(self) -> int:
        return self.first + len(self.text)

    def state(self) -> dict[str, Any]:
        return {"alive": self.process is not None, "code": self.code, "cols": self.cols, "rows": self.rows}

    def start(self) -> None:
        with self.lock:
            if self.process:
                return
            cwd = self.root or str(Path.home())
            if not Path(cwd).is_dir():
                raise TerminalError(f"This folder no longer exists: {cwd}")
            if self.path and (Path(cwd) / self.path).is_dir():
                cwd = str(Path(cwd) / self.path)
            try:
                process = (_Windows if WINDOWS else _Unix)(cwd, self.cols, self.rows, f"project:{self.group}" if self.group and agents.find_project(agents.load_config(), self.group) else self.root)
            except (OSError, ValueError) as exc:
                raise TerminalError(f"Can't start a terminal: {exc}") from exc
            if self.text:
                # Windows draws from the top of an empty screen, so what was there moves up, out of the way.
                self._add(NORMAL + "\r\n" * (self.rows if WINDOWS else 1))
            self.told = self.end
            self.process, self.code = process, None
        threading.Thread(target=self._read, args=(process,), daemon=True, name=f"terminal {self.id}").start()
        self.wake()

    def _read(self, process: Any) -> None:
        while True:
            try:
                text = process.read()
            except (EOFError, OSError, ValueError):
                break
            with self.lock:
                self._add(text)
            self.wake()
        code = process.code()
        with self.lock:
            self.process, self.code = None, code
        process.close()
        self.wake()

    def _add(self, text: str) -> None:
        self.text += text
        self.changed = True
        if len(self.text) > 2 * LIMIT:
            cut = self.text.find("\n", len(self.text) - LIMIT) + 1 or len(self.text) - LIMIT
            for numbers, value in MODE.findall(self.text[:cut]):
                for number in numbers.split(";"):
                    self.modes[number] = value
            self.first += cut
            self.text = self.text[cut:]

    def wake(self) -> None:
        def run() -> None:
            for viewer in self.viewers:
                viewer.wake.set()

        try:
            self.shared.loop.call_soon_threadsafe(run)
        except RuntimeError:
            pass  # The server is stopping.

    def take(self, viewer: Viewer) -> list[dict[str, Any]]:
        """What this page has not seen yet."""
        with self.lock:
            out: list[dict[str, Any]] = []
            state = self.state()
            if state != viewer.state:
                viewer.state = state
                out.append(state)
            if viewer.at >= 0 and viewer.at - viewer.kept_up > AHEAD:
                return out  # It still draws what it has.
            if viewer.at < self.first:
                # New here, or too far behind: start over with what is kept. What was asked in it is not answered again.
                old = max(self.told - self.first, 0)
                modes = "".join(f"\x1b[?{number}{value}" for number, value in self.modes.items())
                out.append({"again": modes + self.text[:old]})
                viewer.at = self.first + old
                viewer.kept_up = viewer.at
            if viewer.at < self.end:
                out.append({"text": self.text[viewer.at - self.first :]})
                viewer.at = self.told = self.end
            return out

    def accepts(self, text: str, viewer: Viewer) -> bool:
        """Every open page answers a program's question, but it expects one answer: from the page used last."""
        if viewer is self.viewers[-1]:
            return True
        if REPLY.fullmatch(text):
            return False
        self.viewers.sort(key=lambda item: item is viewer)
        return True

    def write(self, text: str) -> None:
        if process := self.process:
            try:
                process.write(text)
            except (AttributeError, EOFError, OSError):
                pass  # It just ended.

    def size(self, cols: int, rows: int) -> None:
        cols, rows = max(2, min(int(cols), 1000)), max(1, min(int(rows), 500))
        with self.lock:
            if (cols, rows) == (self.cols, self.rows):
                return
            self.cols, self.rows = cols, rows
            if self.process:
                try:
                    self.process.size(cols, rows)
                except (EOFError, OSError):
                    pass
        self.wake()

    def stop(self) -> None:
        if process := self.process:
            process.end()

    def save(self) -> None:
        with self.lock:
            if not self.changed:
                return
            self.changed = False
            modes = "".join(f"\x1b[?{number}{value}" for number, value in self.modes.items())
            data = {"id": self.id, "root": self.root, "number": self.number, "path": self.path, "group": self.group, "text": blank(modes + self.text[-LIMIT:])}
        views.write_json(self.shared.path(self.id), data)


# --- all of them -------------------------------------------------------------------


class Terminals:
    def __init__(self) -> None:
        self.all: dict[str, Terminal] = {}
        self.loop = asyncio.get_running_loop()
        for file in sorted(self.folder().glob("*.json")):
            try:
                data = json.loads(file.read_text(encoding="utf-8"))
                self.all[data["id"]] = Terminal(self, data["root"], int(data["number"]), data["id"], data["text"], data.get("path", ""), data.get("group", ""))
            except (OSError, ValueError, KeyError, TypeError):
                continue  # A damaged file must not keep the server from starting.
        self.saving = self.loop.create_task(self._save())

    @staticmethod
    def folder() -> Path:
        return team.STATE_DIR / "terminals"

    def path(self, id: str) -> Path:
        return self.folder() / f"{id}.json"

    async def _save(self) -> None:
        while True:
            await asyncio.sleep(SAVE_SECONDS)
            for terminal in list(self.all.values()):
                if terminal.closing:
                    continue
                try:
                    await asyncio.to_thread(terminal.save)
                except OSError:
                    terminal.changed = True  # Tried again next time.

    def listed(self) -> list[dict[str, Any]]:
        return [{"id": item.id, "root": item.root, "number": item.number, "alive": item.process is not None} for item in self.all.values() if not item.closing]

    def get(self, id: str) -> Terminal:
        if id not in self.all:
            raise TerminalError("This terminal was closed.")
        return self.all[id]

    def create(self, root: str, path: str = "", group: str = "") -> Terminal:
        if root and not files._inside(files.folder(root), path).is_dir():
            raise TerminalError("That folder no longer exists.")
        used = {item.number for item in self.all.values() if item.root == root}
        terminal = Terminal(self, root, next(number for number in range(1, len(used) + 2) if number not in used), path=path if root else "", group=group)
        terminal.changed = True
        terminal.save()
        self.all[terminal.id] = terminal
        return terminal

    def close(self, id: str) -> None:
        """End a terminal, after some time in which the user can still change their mind."""
        terminal = self.get(id)
        if not terminal.closing:
            terminal.closing = self.loop.call_later(UNDO_SECONDS, lambda: self.loop.create_task(self._end(terminal)))

    def keep(self, id: str) -> None:
        terminal = self.get(id)
        if terminal.closing:
            terminal.closing.cancel()
            terminal.closing = None

    async def _end(self, terminal: Terminal) -> None:
        self.all.pop(terminal.id, None)
        await asyncio.to_thread(terminal.stop)
        self.path(terminal.id).unlink(missing_ok=True)
        terminal.wake()

    async def stop(self) -> None:
        """The server stops, and the terminals with it. Their output is kept."""
        self.saving.cancel()

        def last(terminal: Terminal) -> None:
            terminal.stop()
            if terminal.closing:
                self.path(terminal.id).unlink(missing_ok=True)
            else:
                terminal.save()

        await asyncio.gather(*(asyncio.to_thread(last, terminal) for terminal in self.all.values()), return_exceptions=True)


def about() -> dict[str, Any]:
    """What the page must know to draw it the way this system does."""
    return {"windows": sys.getwindowsversion().build if WINDOWS else 0}


