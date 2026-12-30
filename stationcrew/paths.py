"""Where stationcrew keeps the user's own data: settings, chats, sessions and the access token."""

from __future__ import annotations

import os
import time
from pathlib import Path

ROOT = Path(os.environ.get("STATIONCREW_HOME") or Path.home() / ".stationcrew").expanduser().resolve()
CONFIG_PATH = ROOT / "agents.json"
STATE_DIR = ROOT / "state"


def use(home: Path) -> None:
    """Another home. Only right at the start, because other modules keep these paths when they are loaded."""
    global ROOT, CONFIG_PATH, STATE_DIR
    ROOT = home.expanduser().resolve()
    CONFIG_PATH, STATE_DIR = ROOT / "agents.json", ROOT / "state"
    os.environ.pop("STATIONCREW_HOME", None)
    if ROOT != (Path.home() / ".stationcrew").resolve():
        os.environ["STATIONCREW_HOME"] = str(ROOT)


def read_file(path: Path) -> str:
    """Windows refuses to open a file in the moment another thread replaces it."""
    for _ in range(20):
        try:
            return path.read_text(encoding="utf-8")
        except PermissionError:
            time.sleep(0.01)
    return path.read_text(encoding="utf-8")
