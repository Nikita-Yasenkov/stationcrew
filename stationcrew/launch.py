"""The command that starts this server again: for the page to show when it can't be reached, and for at_login.py."""

from __future__ import annotations

import os
import re
import shlex
import sys
from pathlib import Path

from . import paths, upgrade


def _quoted(text: str, always: bool = False) -> str:
    if os.name != "nt":
        return shlex.quote(text)
    # PowerShell, the usual terminal on Windows.
    return text if not always and re.fullmatch(r"[\w:\\/.~-]+", text) else "'" + text.replace("'", "''") + "'"


def program() -> list[str]:
    # Set by npm/stationcrew.js, which runs uvx itself.
    if os.environ.get("STATIONCREW_STARTED_BY") == "npx":
        return ["npx", "stationcrew"]
    # uvx keeps what it runs in uv's cache.
    if any(re.match(r"(archive|environments)-v\d", part) for part in Path(sys.prefix).parts):
        return ["uvx", "stationcrew"]
    source = Path(__file__).resolve().parents[1]
    if (source / "pyproject.toml").is_file():
        return ["uv", "run", "--project", str(source), "stationcrew"]
    return ["stationcrew"]


def command() -> str:
    port, home = os.environ.get("STATIONCREW_PORT", ""), os.environ.get("STATIONCREW_HOME")
    text = " ".join(map(_quoted, program()))
    if port.isdigit() and int(port) != upgrade.DEFAULT_PORT:
        text += f" --port {port}"
    if home:
        # Without it, another set of chats would open.
        folder = _quoted(str(paths.ROOT), always=True)
        text = f"$env:STATIONCREW_HOME={folder}; {text}" if os.name == "nt" else f"STATIONCREW_HOME={folder} {text}"
    return text
