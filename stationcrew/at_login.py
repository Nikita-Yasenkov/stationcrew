"""Starts stationcrew when the user logs in to the computer, if they want that.

It is for this user only, so it needs no administrator. Each home has an entry of its own, which starts stationcrew the way the
user last did, with "--at-login <home>". What can change more often is in state/at-login.json, for prepare() to read.

Windows: a shortcut in the Startup folder, which opens a small window. (A line in the registry can only have 260 characters.)
macOS: an agent of launchd. Linux: a file in the autostart folder, which only desktops look into. Both run without a window.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import logging
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import launch, paths, upgrade

log = logging.getLogger(__name__)
SYSTEM = sys.platform  # tests change it
NOW = False  # it was started by the entry
SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
# Those that look into the autostart folder, as they name themselves in XDG_CURRENT_DESKTOP. Sway, i3 and others don't.
DESKTOPS = {"gnome", "kde", "xfce", "x-cinnamon", "cinnamon", "mate", "lxqt", "lxde", "budgie", "unity", "pantheon", "deepin", "cosmic"}


class LoginError(Exception):
    """Why it can't be set up, for the user."""


# --- what the entry starts ----------------------------------------------------------


def _record_path() -> Path:
    return paths.STATE_DIR / "at-login.json"


def _record() -> dict[str, Any]:
    try:
        found = json.loads(paths.read_file(_record_path()))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _lasting(folder: str) -> str:
    """fnm gives each terminal a folder of its own, which leads to the one that stays."""
    return str(Path(folder).resolve()) if "fnm_multishells" in folder else folder


def _program(name: str) -> str | None:
    uv = os.environ.get("UV")  # uv says where it is itself. It may not be on the PATH.
    folders = [str(Path(sys.executable).parent), os.environ.get("PATH", ""), str(Path(uv).parent) if uv else "", str(Path.home() / ".local" / "bin"), str(Path.home() / ".cargo" / "bin")]
    found = shutil.which(name, path=os.pathsep.join(folder for folder in folders if folder))
    return str(Path(_lasting(str(Path(found).parent)), Path(found).name)) if found else None


def _command() -> list[str] | None:
    """As launch.command() has it, but with the full path, because fewer programs are found at login. None: it isn't found now either."""
    name, *rest = launch.program()
    found = _program(name)
    if not found:
        return None
    # npx may ask whether it should install a new version, and nobody would see that.
    return [found, *(["--yes"] if name == "npx" else []), *rest, "--at-login", str(paths.ROOT)]


def _path() -> list[str]:
    """Where programs are found now, without what uv adds for this one."""
    return [_lasting(one) for one in os.environ.get("PATH", "").split(os.pathsep) if one and not Path(one).is_relative_to(sys.prefix)]


# --- the entry ----------------------------------------------------------------------


def _name() -> str:
    usual = Path.home() / ".stationcrew"
    return "stationcrew" if paths.ROOT == usual.resolve() else f"stationcrew-{hashlib.sha256(os.path.normcase(paths.ROOT).encode()).hexdigest()[:8]}"


def _folder() -> Path:
    if SYSTEM == "win32":
        # The user can have moved it, so Windows is asked.
        found = ctypes.create_unicode_buffer(260)
        ctypes.OleDLL("shell32").SHGetFolderPathW(None, 7, None, 0, found)  # CSIDL_STARTUP
        return Path(found.value)
    if SYSTEM == "darwin":
        return Path.home() / "Library" / "LaunchAgents"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart"


def _entry() -> Path:
    return _folder() / (_name() + {"win32": ".lnk", "darwin": ".plist"}.get(SYSTEM, ".desktop"))


def _link(file: Path, command: list[str]) -> None:
    """A shortcut that opens a minimized window. Windows makes it, through COM: other ways lose letters that its old code pages don't have."""
    from ctypes import POINTER, c_int, c_void_p, c_wchar_p

    def guid(text: str) -> Any:
        made = (ctypes.c_byte * 16)()
        ole.CLSIDFromString(c_wchar_p(text), made)
        return made

    def call(thing: c_void_p, number: int, *args: Any, answer: Any = ctypes.HRESULT) -> None:
        kinds = [c_wchar_p if isinstance(arg, str) else c_int if isinstance(arg, int) else c_void_p for arg in args]
        ctypes.WINFUNCTYPE(answer, c_void_p, *kinds)(ctypes.cast(thing, POINTER(POINTER(c_void_p)))[0][number])(thing, *args)

    ole = ctypes.OleDLL("ole32")  # an error becomes an OSError
    try:
        ole.CoInitializeEx(None, 2)
        ours = True
    except OSError:
        ours = False  # this thread is set up already, in another way
    link, saved = c_void_p(), c_void_p()
    try:
        ole.CoCreateInstance(guid("{00021401-0000-0000-C000-000000000046}"), None, 1, guid("{000214F9-0000-0000-C000-000000000046}"), ctypes.byref(link))  # IShellLinkW
        call(link, 7, "Starts stationcrew when you log in")  # SetDescription
        call(link, 20, command[0])  # SetPath
        call(link, 11, subprocess.list2cmdline(command[1:]))  # SetArguments
        call(link, 9, str(Path.home()))  # SetWorkingDirectory
        call(link, 15, 7)  # SetShowCmd: minimized
        call(link, 0, ctypes.cast(guid("{0000010B-0000-0000-C000-000000000046}"), c_void_p), ctypes.cast(ctypes.byref(saved), c_void_p))  # as an IPersistFile
        call(saved, 6, str(file), 1)  # Save
    finally:
        for thing in (saved, link):
            if thing:
                call(thing, 2, answer=ctypes.c_ulong)  # Release
        if ours:
            ole.CoUninitialize()


def _agent(command: list[str]) -> bytes:
    log_file = str(paths.STATE_DIR / "at-login.log")
    return plistlib.dumps({
        "Label": _name(), "ProgramArguments": command, "RunAtLoad": True, "WorkingDirectory": str(Path.home()),
        "EnvironmentVariables": {"PATH": f"{Path(command[0]).parent}:{SYSTEM_PATH}"},  # npx needs the node beside it
        "ProcessType": "Interactive",  # macOS slows others down, and the agents with them
        "StandardOutPath": log_file, "StandardErrorPath": log_file,
    })


def _quoted(text: str) -> str:
    """As a part of Exec. Two rules apply, one after the other: first that of the command line, then that of any text in such a file."""
    for sign in '\\"`$':
        text = text.replace(sign, "\\" + sign)
    return '"' + text.replace("\\", "\\\\").replace("%", "%%") + '"'


def _desktop(command: list[str]) -> bytes:
    command = ["/usr/bin/env", f"PATH={Path(command[0]).parent}:{SYSTEM_PATH}", *command]
    return "\n".join([
        "[Desktop Entry]", "Type=Application", "Name=stationcrew", "Comment=Starts stationcrew when you log in",
        "Exec=" + " ".join(map(_quoted, command)), "Path=" + str(Path.home()).replace("\\", "\\\\"), "Terminal=false", "",
    ]).encode()


def _write(command: list[str]) -> None:
    """First what the entry needs, then the entry."""
    file = _entry()
    port = os.environ.get("STATIONCREW_PORT", "")
    record = {"command": command, "port": int(port) if port.isdigit() else upgrade.DEFAULT_PORT, "path": _path()}
    before = _record()
    if record != before:
        tmp = _record_path().with_suffix(".tmp")
        tmp.write_text(json.dumps(record, indent=2), encoding="utf-8")
        tmp.replace(_record_path())
    # Only if it changed: macOS tells the user about each new one.
    if file.is_file() and before.get("command") == command:
        return
    file.parent.mkdir(parents=True, exist_ok=True)
    if SYSTEM == "win32":
        _link(file, command)
        return
    tmp = file.with_suffix(".tmp")
    tmp.write_bytes((_agent if SYSTEM == "darwin" else _desktop)(command))
    tmp.replace(file)


# --- for the page, and at the start -------------------------------------------------


def _blocked(entry: Path) -> bool:
    """Whether the user switched the entry off in the settings of their system. macOS doesn't say."""
    if SYSTEM == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder") as key:
                return bool(winreg.QueryValueEx(key, entry.name)[0][0] & 1)
        except (OSError, IndexError, TypeError):
            return False
    if SYSTEM == "darwin":
        return False
    try:
        lines = {line.replace(" ", "").lower() for line in entry.read_text(encoding="utf-8").splitlines()}
    except (OSError, UnicodeDecodeError):
        return False
    return bool(lines & {"hidden=true", "x-gnome-autostart-enabled=false"})


def _works_here() -> bool:
    if SYSTEM in {"win32", "darwin"}:
        return True
    return bool(DESKTOPS & set(os.environ.get("XDG_CURRENT_DESKTOP", "").lower().split(":")))


def status() -> dict[str, Any]:
    """possible: stationcrew can set it up itself. command: for the user to do it, if not."""
    try:
        entry = _entry()
        on = entry.is_file()
    except OSError:  # Windows doesn't know the folder
        return {"possible": False, "on": False, "blocked": False, "command": launch.command()}
    return {"possible": on or (_works_here() and _command() is not None), "on": on, "blocked": on and _blocked(entry), "command": launch.command()}


def turn(on: bool) -> None:
    try:
        if not on:
            _entry().unlink(missing_ok=True)
            _record_path().unlink(missing_ok=True)
        elif command := _command():
            _write(command)
        else:
            raise LoginError(f"{launch.program()[0]} wasn’t found on this computer.")
    except OSError as exc:
        raise LoginError(f"This computer refused it: {exc.strerror or exc}") from exc


def keep_up() -> None:
    """The user started stationcrew themselves. From now on it starts at login the same way."""
    try:
        if not NOW and _entry().is_file() and (command := _command()):
            _write(command)
    except OSError:
        log.exception("What starts stationcrew at login could not be brought up to date.")


def prepare(home: str) -> list[str]:
    """Started by the entry. Before anything else, because most modules look up their folders when they are loaded. Returns the arguments."""
    global NOW
    NOW = True
    paths.use(Path(home))
    record = _record()
    if not record:
        raise SystemExit(f"Starting at login is switched off for {home}.")
    # As in the user's terminal, which often finds more programs than what is started at login.
    known = os.environ.get("PATH", "").split(os.pathsep)
    os.environ["PATH"] = os.pathsep.join(dict.fromkeys(one for one in [*record.get("path", []), *known] if one))
    return ["--port", str(record.get("port") or upgrade.DEFAULT_PORT)]
