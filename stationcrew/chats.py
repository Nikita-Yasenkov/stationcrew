"""Chat storage: one list of chats, and one append-only message file per chat."""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import team
from .blanks import blank

LOCK = threading.RLock()
# Messages that should mark a chat as unread. Handoffs and notes are progress, not replies.
REPLY_KINDS = {"result", "reply", "ask", "stopped"}
TITLE_LIMIT = 80


class ChatError(Exception):
    """Raised for user-facing chat errors."""


def _index_path() -> Path:
    return team.STATE_DIR / "chats.json"


def _events_path(chat_id: str) -> Path:
    return team.STATE_DIR / "chats" / f"{chat_id}.jsonl"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load() -> list[dict[str, Any]]:
    path = _index_path()
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8")).get("chats", [])


def _last_id(items: list[dict[str, Any]]) -> int:
    """The highest number any chat ever had. A deleted chat's number is never used again: its agents' files may remain."""
    path = _index_path()
    kept = json.loads(path.read_text(encoding="utf-8")).get("last_id", 0) if path.exists() else 0
    return max([kept, *(int(item["id"]) for item in items)])


def _save(items: list[dict[str, Any]]) -> None:
    path = _index_path()
    last = _last_id([*_load(), *items])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"last_id": last, "chats": items}, indent=2, ensure_ascii=False), encoding="utf-8")
    for attempt in range(8):
        try:
            os.replace(tmp, path)
            return
        except OSError:
            if attempt == 7:
                raise
            time.sleep(0.05)


def _find(items: list[dict[str, Any]], chat_id: str) -> dict[str, Any]:
    for item in items:
        if item["id"] == str(chat_id):
            return item
    raise ChatError(f"unknown chat: {chat_id}")


def list_chats() -> list[dict[str, Any]]:
    with LOCK:
        return sorted(_load(), key=lambda item: datetime.fromisoformat(item["updated"]), reverse=True)


def get_chat(chat_id: str) -> dict[str, Any]:
    with LOCK:
        return _find(_load(), chat_id)


def create_chat(first_message: str, project: str | None, group: str = "", **more: Any) -> dict[str, Any]:
    """more: the "worker" and the "slot" of a scheduled worker's shift, see shifts.py."""
    with LOCK:
        items = _load()
        line = " ".join(blank(first_message).split())
        chat = {
            "id": str(_last_id(items) + 1),
            "title": line if len(line) <= TITLE_LIMIT else line[: TITLE_LIMIT - 1].rstrip() + "…",
            "project": project,
            "group": group,  # Its project, if that has several folders. "project" is then the main one.
            "created": _now(),
            "updated": _now(),
            "count": 0,
            "read": 0,
            "unread": 0,
            "last_kind": None,
            "last_who": None,
            "last_text": "",
            "archived": False,
            **more,
        }
        items.append(chat)
        _save(items)
        return chat


def update_chat(chat_id: str, **fields: Any) -> dict[str, Any]:
    with LOCK:
        items = _load()
        chat = _find(items, chat_id)
        chat.update(fields)
        _save(items)
        return chat


def delete_chat(chat_id: str) -> None:
    with LOCK:
        items = _load()
        items.remove(_find(items, chat_id))
        _save(items)
        _events_path(str(chat_id)).unlink(missing_ok=True)


def append_event(chat_id: str, kind: str, who: str, text: str, **extra: Any) -> dict[str, Any]:
    with LOCK:
        items = _load()
        chat = _find(items, chat_id)
        event = {"n": chat["count"] + 1, "at": _now(), "kind": kind, "who": who, "text": (text or "").strip(), **extra}
        event = json.loads(blank(json.dumps(event, ensure_ascii=False)))
        path = _events_path(chat["id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
        chat["count"] = event["n"]
        if kind == "user":
            chat["read"], chat["unread"] = event["n"], 0
        elif kind in REPLY_KINDS:
            chat["unread"] += 1
        if kind == "user" or kind in REPLY_KINDS:
            chat.update(updated=event["at"], last_kind=kind, last_who=who, last_text=extra.get("question", event["text"])[:200], last_outcome=extra.get("outcome"))
            chat["question"] = {"text": extra.get("question", event["text"]), "options": extra.get("options", [])} if kind == "ask" else None
        _save(items)
        return event


def read_events(chat_id: str) -> list[dict[str, Any]]:
    with LOCK:
        chat = get_chat(chat_id)
        path = _events_path(chat["id"])
        if not path.exists():
            return []
        out = []
        for line in path.read_text(encoding="utf-8").split("\n"):
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            for file in event.get("files") or []:
                # An agent's result has plain paths. What the user attached moves with the chat.
                if isinstance(file, dict) and file.get("attached") and chat.get("attachments"):
                    file["path"] = str(Path(chat["attachments"]) / file["name"])
            out.append(event)
        return out


def mark_read(chat_id: str, upto: int) -> dict[str, Any]:
    with LOCK:
        chat = get_chat(chat_id)
        upto = max(chat["read"], min(int(upto), chat["count"]))
        unread = 0
        if upto < chat["count"]:
            unread = sum(1 for item in read_events(chat_id) if item["n"] > upto and item["kind"] in REPLY_KINDS)
        return update_chat(chat_id, read=upto, unread=unread)
