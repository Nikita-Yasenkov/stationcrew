"""A message counts once, however often it arrives.

When the answer to a message gets lost on the way, another device can't know whether the message arrived, and sends it
again. It gives each one a key, and what came out of the last ones is kept here under it.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from pathlib import Path

from . import team
from .views import write_json

MOST = 500
LOCK = threading.Lock()  # held while a message is sent: the same one can arrive again before the first is through


def _path() -> Path:
    return team.STATE_DIR / "sent.json"


def _load() -> dict[str, str]:
    try:
        return json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def once(key: str, work: Callable[[], str]) -> str:
    """Do the work, or return what came out of it if that key was here before. An error counts as not sent."""
    if not key:
        return work()
    with LOCK:
        known = _load()
        if key not in known:
            known[key] = work()
            write_json(_path(), dict(list(known.items())[-MOST:]))
        return known[key]
