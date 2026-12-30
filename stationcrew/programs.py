"""Other programs on the computer stationcrew runs on: the one for a document, the browser, the file manager and the trash."""

from __future__ import annotations

import ctypes
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

# Only documents. Opening a program or a script this way would start it.
MACROS = {".xlsm", ".xls", ".docm", ".doc", ".pptm", ".ppt"}  # These can hold macros. The old formats don't tell by their name.
DOCUMENTS = {".pdf", ".xlsx", ".csv", ".docx", ".pptx", ".odt", ".ods", ".odp", ".rtf"} | MACROS
# What every browser shows. Never a type that the system would start as a program.
PAGES = {".html", ".htm", ".xhtml"}
BROWSABLE = PAGES | {".svg", ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".bmp", ".ico", ".txt", ".json", ".xml"}
SECONDS = 3  # A helper that finds no program says so quickly. One that found it may go on as long as the program does.


def about() -> dict[str, Any]:
    """What the page must know to offer only what works, by its name on this system."""
    system = "windows" if os.name == "nt" else "mac" if sys.platform == "darwin" else "linux"
    return {"system": system, "documents": sorted(DOCUMENTS), "macros": sorted(MACROS), "pages": sorted(BROWSABLE)}


class ProgramError(Exception):
    """Raised when a document can't be opened."""


def kind(path: str | Path) -> str:
    """"" for anything that isn't a document, else "plain" or "macros"."""
    suffix = Path(path).suffix.lower()
    return "macros" if suffix in MACROS else "plain" if suffix in DOCUMENTS else ""


def _start(command: list[str] | str) -> bool:
    """Start a helper. False when it says that it failed."""
    started = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        return not started.wait(SECONDS)
    except subprocess.TimeoutExpired:
        return True


def _desktop() -> None:
    """On Linux, other programs need a screen to show up on."""
    if os.name != "nt" and sys.platform != "darwin" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        raise ProgramError("stationcrew runs without a desktop here, so it can't open other programs.")


def _xdg_open() -> str:
    if not (command := shutil.which("xdg-open")):
        raise ProgramError("To open files in other programs, install xdg-utils. It has the command xdg-open.")
    return command


def open_file(path: Path) -> None:
    path = path.resolve()  # a link can have the name of a document and lead to a program
    if not kind(path) or not path.is_file():
        raise ProgramError(f"{path.name} is not a document that can be opened from here.")
    none = f"This computer has no program for {path.suffix.lower()} files, or it could not be started."
    try:
        if os.name == "nt":
            os.startfile(path)
            return
        _desktop()
        if not _start(["open" if sys.platform == "darwin" else _xdg_open(), str(path)]):
            raise ProgramError(none)
    except OSError as exc:
        raise ProgramError(none) from exc


# --- the browser --------------------------------------------------------------------


def _windows_browser() -> str:
    """The command of the default browser, such as "C:\\...\\chrome.exe" --single-argument %1"""
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice") as key:
        name = winreg.QueryValueEx(key, "ProgId")[0]
    with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{name}\shell\open\command") as key:
        return winreg.QueryValueEx(key, None)[0]


def _mac_browser() -> str:
    """The id of the default browser. Without a choice of the user it is Safari."""
    try:
        with (Path.home() / "Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist").open("rb") as fh:
            handlers = plistlib.load(fh).get("LSHandlers", [])
    except (OSError, ValueError):
        handlers = []
    return next((item["LSHandlerRoleAll"] for item in handlers if item.get("LSHandlerURLScheme") == "http" and item.get("LSHandlerRoleAll")), "com.apple.safari")


def browse(path: Path) -> None:
    """Show a file in the user's default browser, even if another program opens its kind."""
    path = path.resolve()
    if path.suffix.lower() not in BROWSABLE or not path.is_file():
        raise ProgramError(f"{path.name} can't be shown in a browser.")
    address = path.as_uri()  # has no spaces or quotes left
    try:
        if os.name == "nt":
            command = _windows_browser()
            started = _start(command.replace("%1", address) if "%1" in command else f'{command} "{address}"')
        elif sys.platform == "darwin":
            started = _start(["open", "-b", _mac_browser(), str(path)])
        else:
            _desktop()
            settings, launch, name = shutil.which("xdg-settings"), shutil.which("gtk-launch"), ""
            if settings and launch:
                name = subprocess.run([settings, "get", "default-web-browser"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=SECONDS).stdout.strip()
            if name:
                started = _start([launch, name, address])
            elif path.suffix.lower() in PAGES:
                started = _start([_xdg_open(), str(path)])
            else:
                raise ProgramError("stationcrew can't tell which browser is your default one here.")
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ProgramError("Your default browser could not be started.") from exc
    if not started:
        raise ProgramError("Your default browser could not be started.")


# --- the file manager ----------------------------------------------------------------


def reveal(path: Path) -> None:
    """Show a file or folder, selected, in the system's file manager."""
    try:
        if os.name == "nt":
            # Explorer reads its command line in its own way, and reports a failure even when it worked.
            _start(f'"{os.path.join(os.environ.get("SystemRoot", "C:/Windows"), "explorer.exe")}" /select,"{path}"')
            return
        if sys.platform == "darwin":
            if not _start(["open", "-R", str(path)]):
                raise ProgramError("Finder could not be opened.")
            return
        _desktop()
        if bus := shutil.which("dbus-send"):
            # A comma would end the address here.
            address = path.as_uri().replace(",", "%2C")
            if _start([bus, "--session", "--print-reply", "--dest=org.freedesktop.FileManager1", "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1.ShowItems", f"array:string:{address}", "string:"]):
                return
        if not _start([_xdg_open(), str(path.parent)]):
            raise ProgramError("Your file manager could not be opened.")
    except OSError as exc:
        raise ProgramError("Your file manager could not be opened.") from exc


# --- the trash ----------------------------------------------------------------------


def _recycle(path: Path) -> None:
    """Move it to the Recycle Bin. Where there is none Windows would delete it for good, so that is refused."""

    class Operation(ctypes.Structure):
        _pack_ = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 1
        _fields_ = [
            ("window", ctypes.c_void_p), ("what", ctypes.c_uint), ("source", ctypes.c_void_p), ("target", ctypes.c_void_p),
            ("flags", ctypes.c_ushort), ("aborted", ctypes.c_int), ("names", ctypes.c_void_p), ("title", ctypes.c_void_p),
        ]

    drive = ctypes.create_unicode_buffer(300)
    if not ctypes.windll.kernel32.GetVolumePathNameW(str(path.parent), drive, len(drive)) or ctypes.windll.kernel32.GetDriveTypeW(drive) != 3:
        raise ProgramError("Only the drives of this computer have a Recycle Bin. Delete it in Explorer instead.")
    source = ctypes.create_unicode_buffer(f"{path}\0")  # the list of files ends with two zeros
    # Delete, with undo, without questions or windows. Only if it can't be kept, Windows asks first.
    operation = Operation(what=3, source=ctypes.addressof(source), flags=0x40 | 0x10 | 0x4 | 0x400 | 0x4000)
    failed = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(operation))
    if failed or operation.aborted or os.path.lexists(path):
        raise ProgramError(f"{path.name} could not be moved to the Recycle Bin. It may be open in another program.")


def trash(path: Path) -> None:
    if os.name == "nt":
        _recycle(path)
        return
    if sys.platform == "darwin":
        if path.is_symlink():
            raise ProgramError("A link can't be moved to the Trash from here. Delete it in Finder instead.")
        command = ["osascript", "-e", "on run argv", "-e", 'tell application "Finder" to delete (POSIX file (item 1 of argv) as alias)', "-e", "end run", str(path)]
    elif gio := shutil.which("gio"):
        command = [gio, "trash", "--", str(path)]
    else:
        raise ProgramError("stationcrew needs the command gio to move files to the trash. Install the package libglib2.0-bin or glib2.")
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ProgramError(f"{path.name} could not be moved to the trash.") from exc
    if done.returncode or os.path.lexists(path):
        raise ProgramError(f"{path.name} could not be moved to the trash.")
