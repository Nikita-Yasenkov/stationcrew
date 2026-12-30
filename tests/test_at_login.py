"""Starting stationcrew at login: what is written for each system, and what the start makes of it."""

from __future__ import annotations

import contextlib
import io
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from fastapi.testclient import TestClient  # noqa: E402
from stationcrew import at_login, cli, launch, paths, security, server, upgrade  # noqa: E402
from test_workspace import use_home  # noqa: E402

ODD = "Žofie Никита & 100% (日本)"


def exec_parts(text: str) -> list[str]:
    """What a desktop makes of Exec, by the rules of the desktop entry specification."""
    text = re.sub(r"\\(.)", lambda found: {"s": " ", "n": "\n", "t": "\t", "r": "\r"}.get(found[1], found[1]), text)
    if re.search(r"(?<!%)%(?:%%)*(?!%)", text):
        raise ValueError(f"a single percent sign: {text}")
    return [re.sub(r"\\(.)", r"\1", part).replace("%%", "%") for part in re.findall(r'"((?:[^"\\]|\\.)*)"', text)]


class LoginCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home, self.bin = self.tmp / ODD / "home", self.tmp / "bin"
        use_home(self, self.home)
        self.folder = self.home / "at login"  # as use_home() has it
        self.bin.mkdir()
        for name in ("uvx", "npx", "stationcrew"):
            path = self.bin / (f"{name}.cmd" if os.name == "nt" else name)
            path.write_text("", encoding="utf-8")
            path.chmod(0o755)
        self.patch(at_login, "NOW", False)
        env = mock.patch.dict(os.environ, {"PATH": str(self.bin), "STATIONCREW_PORT": "8901", "STATIONCREW_HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        self.program("uvx", "stationcrew")

    def patch(self, target: object, name: str, value: object) -> None:
        patch = mock.patch.object(target, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def program(self, *parts: str) -> None:
        self.patch(launch, "program", lambda: list(parts))

    def on(self, system: str, desktop: str = "") -> None:
        self.patch(at_login, "SYSTEM", system)
        os.environ["XDG_CURRENT_DESKTOP"] = desktop

    def entry(self) -> Path:
        [found] = self.folder.iterdir()
        return found

    def record(self) -> dict:
        return json.loads((self.home / "state" / "at-login.json").read_text(encoding="utf-8"))


class EntryTests(LoginCase):
    def test_on_a_mac(self) -> None:
        self.on("darwin")
        self.assertEqual((at_login.status()["possible"], at_login.status()["on"]), (True, False))
        at_login.turn(True)
        self.assertRegex(self.entry().name, r"^stationcrew-[0-9a-f]{8}\.plist$")
        found = plistlib.loads(self.entry().read_bytes())
        self.assertEqual(found["Label"] + ".plist", self.entry().name)
        self.assertEqual(Path(found["ProgramArguments"][0]).parent, self.bin)
        self.assertEqual(found["ProgramArguments"][1:], ["stationcrew", "--at-login", str(self.home)])
        self.assertEqual((found["RunAtLoad"], found["ProcessType"], found.get("KeepAlive")), (True, "Interactive", None))
        self.assertTrue(found["EnvironmentVariables"]["PATH"].startswith(f"{self.bin}:/usr/local/bin:"))
        self.assertTrue(at_login.status()["on"])
        at_login.turn(False)
        self.assertEqual((list(self.folder.iterdir()), at_login.status()["on"]), ([], False))
        self.assertFalse((self.home / "state" / "at-login.json").exists())
        at_login.turn(False)  # twice is fine

    def test_on_linux(self) -> None:
        self.on("linux", "ubuntu:GNOME")
        with mock.patch.object(at_login, "_command", return_value=["/opt/a b/uvx", "stationcrew", "--at-login", '/home/me/it\'s "so" $HOME `x` 100% \\n;é']):
            at_login.turn(True)
        lines = dict(line.split("=", 1) for line in self.entry().read_text(encoding="utf-8").splitlines()[1:])
        self.assertEqual((lines["Type"], lines["Name"], lines["Terminal"]), ("Application", "stationcrew", "false"))
        self.assertEqual(exec_parts(lines["Exec"]), ["/usr/bin/env", f"PATH={Path('/opt/a b')}:{at_login.SYSTEM_PATH}", "/opt/a b/uvx", "stationcrew", "--at-login", '/home/me/it\'s "so" $HOME `x` 100% \\n;é'])
        # Desktops switch such a file off by writing one of these into it.
        for line in ("Hidden=true", "X-GNOME-Autostart-enabled = false"):
            self.assertFalse(at_login.status()["blocked"])
            before = self.entry().read_text(encoding="utf-8")
            self.entry().write_text(before + line + "\n", encoding="utf-8")
            self.assertTrue(at_login.status()["blocked"])
            self.entry().write_text(before, encoding="utf-8")

    def test_where_it_does_not_work(self) -> None:
        for desktop in ("", "sway", "i3"):
            self.on("linux", desktop)
            self.assertEqual((at_login.status()["possible"], at_login.status()["command"]), (False, launch.command()))
        self.on("linux", "KDE")
        self.assertTrue(at_login.status()["possible"])
        self.program("uvx-that-is-not-here", "stationcrew")
        self.assertFalse(at_login.status()["possible"])
        with self.assertRaisesRegex(at_login.LoginError, "uvx-that-is-not-here wasn’t found"):
            at_login.turn(True)
        self.assertFalse(self.folder.exists())
        # Seen from a terminal without a desktop, one that is on can still be switched off.
        self.program("uvx", "stationcrew")
        at_login.turn(True)
        self.on("linux", "")
        self.assertEqual((at_login.status()["possible"], at_login.status()["on"]), (True, True))

    def test_a_refusal_is_told(self) -> None:
        self.on("darwin")
        self.folder.write_text("a file where the folder should be", encoding="utf-8")
        with self.assertRaisesRegex(at_login.LoginError, "refused"):
            at_login.turn(True)

    def test_each_home_has_its_own(self) -> None:
        self.on("darwin")
        at_login.turn(True)
        with mock.patch.object(paths, "ROOT", self.tmp / "other"):
            self.assertFalse(at_login.status()["on"])
            with mock.patch.object(Path, "home", return_value=self.tmp), mock.patch.object(paths, "ROOT", self.tmp / ".stationcrew"):
                self.assertEqual(at_login._entry().name, "stationcrew.plist")

    def test_npx_asks_nothing(self) -> None:
        self.program("npx", "stationcrew")
        self.assertEqual(at_login._command()[1:], ["--yes", "stationcrew", "--at-login", str(self.home)])
        if os.name == "nt":
            self.assertEqual(Path(at_login._command()[0]).suffix.lower(), ".cmd")  # beside it lies a script for other systems

    def test_what_fnm_and_uv_add_is_left_out(self) -> None:
        stays, passing = self.tmp / "node", self.tmp / "fnm_multishells" / "123"
        stays.mkdir()
        passing.parent.mkdir()
        try:
            passing.symlink_to(stays, target_is_directory=True)
        except OSError:
            subprocess.run(["cmd", "/c", "mklink", "/J", str(passing), str(stays)], check=True, capture_output=True)
        os.environ["PATH"] = os.pathsep.join([str(Path(sys.prefix) / "Scripts"), str(passing), str(self.bin)])
        self.assertEqual(at_login._path(), [str(stays), str(self.bin)])


class StartTests(LoginCase):
    def setUp(self) -> None:
        super().setUp()
        self.on("darwin")

    def test_it_starts_as_the_user_last_did(self) -> None:
        at_login.keep_up()
        self.assertFalse(self.folder.exists())  # off stays off
        at_login.turn(True)
        self.assertEqual((self.record()["port"], self.record()["path"]), (8901, [str(self.bin)]))
        made = self.entry().stat().st_mtime_ns
        time.sleep(0.02)
        os.environ["STATIONCREW_PORT"] = "8902"
        at_login.keep_up()
        self.assertEqual((self.record()["port"], self.entry().stat().st_mtime_ns), (8902, made))  # macOS would tell the user about a new one
        self.program("npx", "stationcrew")
        at_login.keep_up()
        self.assertIn("--yes", plistlib.loads(self.entry().read_bytes())["ProgramArguments"])
        # Started at login, there is nothing to learn from it.
        self.patch(at_login, "NOW", True)
        os.environ["STATIONCREW_PORT"] = "8903"
        at_login.keep_up()
        self.assertEqual(self.record()["port"], 8902)

    def test_the_start_takes_home_port_and_path(self) -> None:
        at_login.turn(True)
        os.environ["PATH"] = os.pathsep.join(["/system", str(self.bin)])
        with mock.patch.multiple(paths, ROOT=Path("x"), CONFIG_PATH=Path("x"), STATE_DIR=Path("x")):
            for name in ("STATIONCREW_HOME", "STATIONCREW_PORT"):
                del os.environ[name]
            self.assertEqual(at_login.prepare(str(self.home)), ["--port", "8901"])
            self.assertEqual((paths.ROOT, paths.CONFIG_PATH, paths.STATE_DIR), (self.home, self.home / "agents.json", self.home / "state"))
            self.assertEqual((os.environ["STATIONCREW_HOME"], os.environ["PATH"]), (str(self.home), os.pathsep.join([str(self.bin), "/system"])))
            self.assertTrue(at_login.NOW)
            # The usual home isn't named, or the command that the page shows would name it.
            with mock.patch.object(Path, "home", return_value=self.home.parent), self.assertRaisesRegex(SystemExit, "switched off"):
                at_login.prepare(str(self.home.parent / ".stationcrew"))
            self.assertNotIn("STATIONCREW_HOME", os.environ)

    def test_the_command_line(self) -> None:
        at_login.turn(True)
        with mock.patch.object(sys, "argv", ["stationcrew", "--at-login", str(self.home)]), mock.patch.object(cli, "serve") as serve, mock.patch.object(upgrade, "copy_old_data"), \
                mock.patch.multiple(paths, ROOT=self.home, CONFIG_PATH=paths.CONFIG_PATH, STATE_DIR=paths.STATE_DIR), mock.patch.object(sys, "stdout", mock.Mock()), mock.patch.object(sys, "stderr", mock.Mock()):
            cli.main()
        serve.assert_called_once_with(["--port", "8901"])

    def test_a_log_never_gets_the_access_link(self) -> None:
        for at_start, window, named in ((True, False, False), (True, True, True), (False, False, True)):
            out = io.StringIO()
            out.isatty = lambda window=window: window
            with mock.patch.object(at_login, "NOW", at_start), mock.patch.object(upgrade, "port_in_use", return_value=False), mock.patch("uvicorn.run") as run, \
                    mock.patch("stationcrew.setup_flow.first_run"), mock.patch("stationcrew.agents.start_all"), contextlib.redirect_stdout(out):
                cli.serve(["--port", "8901"])
            run.assert_called_once()
            self.assertIn("http://127.0.0.1:8901", out.getvalue())
            self.assertEqual(security.token() in out.getvalue(), named)

    def test_the_routes(self) -> None:
        with TestClient(server.app, base_url="http://127.0.0.1") as client:
            client.cookies.set(security.COOKIE, security.token())
            self.assertEqual(client.get("/api/at-login").json()["on"], False)
            self.assertEqual(client.post("/api/at-login", json={"on": True}).json(), {"possible": True, "on": True, "blocked": False, "command": launch.command()})
            self.program("not-here")
            self.assertEqual(client.post("/api/at-login", json={"on": True}).status_code, 400)
            self.assertEqual(client.post("/api/at-login", json={"on": False}).json()["on"], False)


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class WindowsTests(LoginCase):
    def read(self, link: Path) -> list[str]:
        """What another program finds in the shortcut."""
        script = "[Console]::OutputEncoding = [Text.Encoding]::UTF8; $f = (New-Object -ComObject Shell.Application).NameSpace($env:FOLDER).ParseName($env:NAME).GetLink; $f.Path; $f.Arguments; $f.ShowCommand"
        found = subprocess.run([shutil.which("powershell", path=self.system), "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, env={**os.environ, "PATH": self.system, "FOLDER": str(link.parent), "NAME": link.name}, timeout=60)
        return found.stdout.decode("utf-8").split("\r\n")[:3]

    def setUp(self) -> None:
        self.system = os.environ["PATH"]
        super().setUp()

    def test_the_shortcut(self) -> None:
        at_login.turn(True)
        self.assertEqual(self.entry().suffix, ".lnk")
        path, arguments, show = self.read(self.entry())
        self.assertEqual((Path(path), arguments, show), (self.bin / "uvx.cmd", subprocess.list2cmdline(["stationcrew", "--at-login", str(self.home)]), "7"))

    def test_it_starts_the_program(self) -> None:
        """As Windows does it at login."""
        out, script = self.tmp / "out.json", self.tmp / "show.py"
        script.write_text("import ctypes, json, os, sys\nwindow = ctypes.windll.kernel32.GetConsoleWindow()\n"
                          "text = json.dumps([sys.argv[2:], bool(ctypes.windll.user32.IsIconic(window)), os.getcwd()])\nopen(sys.argv[1] + '.tmp', 'w').write(text)\nos.replace(sys.argv[1] + '.tmp', sys.argv[1])\n", encoding="utf-8")
        with mock.patch.object(at_login, "_command", return_value=[sys.executable, str(script), str(out), "--at-login", str(self.home)]):
            at_login.turn(True)
        os.startfile(self.entry())
        end = time.monotonic() + 60
        while not out.exists() and time.monotonic() < end:
            time.sleep(0.05)
        said, minimized, where = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual((said, minimized, Path(where)), (["--at-login", str(self.home)], True, Path.home()))

    def test_switched_off_in_windows(self) -> None:
        import winreg

        entry = Path("stationcrew.lnk")
        with mock.patch.object(winreg, "OpenKey"):
            for value, blocked in ((b"\x02" + bytes(11), False), (b"\x03" + bytes(11), True), (b"\x01" + bytes(11), True), (b"", False), (None, False)):
                with mock.patch.object(winreg, "QueryValueEx", return_value=(value, 3)):
                    self.assertEqual(at_login._blocked(entry), blocked, value)
            with mock.patch.object(winreg, "QueryValueEx", side_effect=FileNotFoundError):
                self.assertFalse(at_login._blocked(entry))

    def test_the_folder_is_the_one_of_windows(self) -> None:
        found = REAL_FOLDER()
        self.assertTrue(found.is_dir())
        self.assertEqual(found.name, "Startup")


REAL_FOLDER = at_login._folder

if __name__ == "__main__":
    unittest.main()
