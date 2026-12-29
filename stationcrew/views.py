"""What the workspace page keeps for each chat: the open panes and the message being written."""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from . import chats, team

LOCK = threading.RLock()
NEW_CHAT = "new"  # The draft of a chat that does not exist yet.


def _path() -> Path:
    return team.STATE_DIR / "views.json"


def load() -> dict[str, dict[str, Any]]:
    with LOCK:
        try:
            views = json.loads(_path().read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}  # Losing a layout must never keep the page from opening.
        return views if isinstance(views, dict) else {}


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    for attempt in range(8):
        try:
            os.replace(tmp, path)
            return
        except OSError:  # On Windows another program may be reading it.
            if attempt == 7:
                raise
            time.sleep(0.05)


def _write(views: dict[str, dict[str, Any]]) -> None:
    write_json(_path(), views)


def save(chat_id: str, **fields: Any) -> None:
    if chat_id != NEW_CHAT:
        chats.get_chat(chat_id)
    with LOCK:
        views = load()
        views[chat_id] = {**views.get(chat_id, {}), **fields}
        _write(views)


def forget(chat_id: str) -> None:
    with LOCK:
        views = load()
        if views.pop(str(chat_id), None) is not None:
            _write(views)
