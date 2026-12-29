"""Where stationcrew keeps the user's own data: settings, chats, sessions and the access token."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(os.environ.get("STATIONCREW_HOME") or Path.home() / ".stationcrew").expanduser().resolve()
CONFIG_PATH = ROOT / "agents.json"
STATE_DIR = ROOT / "state"
