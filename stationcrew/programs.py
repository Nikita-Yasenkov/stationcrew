"""Opens a document in the program the user has for it, on the computer stationcrew runs on."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

# Only documents. Opening a program or a script this way would start it.
MACROS = {".xlsm", ".xls", ".docm", ".doc", ".pptm", ".ppt"}  # These can hold macros. The old formats don't tell by their name.
DOCUMENTS = {".pdf", ".xlsx", ".csv", ".docx", ".pptx", ".odt", ".ods", ".odp", ".rtf"} | MACROS
SECONDS = 3  # A helper that finds no program says so quickly. One that found it may go on as long as the program does.


class ProgramError(Exception):
    """Raised when a document can't be opened."""


def kind(path: str | Path) -> str:
    """"" for anything that isn't a document, else "plain" or "macros"."""
    suffix = Path(path).suffix.lower()
    return "macros" if suffix in MACROS else "plain" if suffix in DOCUMENTS else ""


def open_file(path: Path) -> None:
    path = path.resolve()  # a link can have the name of a document and lead to a program
    if not kind(path) or not path.is_file():
        raise ProgramError(f"{path.name} is not a document that can be opened from here.")
    none = f"This computer has no program for {path.suffix.lower()} files, or it could not be started."
    try:
        if os.name == "nt":
            os.startfile(path)
            return
        if sys.platform == "darwin":
            command = "open"
        elif not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            raise ProgramError("stationcrew runs without a desktop here, so it can't open other programs.")
        elif not (command := shutil.which("xdg-open") or ""):
            raise ProgramError("To open files in other programs, install xdg-utils. It has the command xdg-open.")
        started = subprocess.Popen([command, str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            failed = started.wait(SECONDS)
        except subprocess.TimeoutExpired:
            failed = 0
    except OSError as exc:
        raise ProgramError(none) from exc
    if failed:
        raise ProgramError(none)
