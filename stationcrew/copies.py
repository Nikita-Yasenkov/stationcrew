"""Keeps a document as it was before the user first changed it in stationcrew, and as it was before the last change."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import team
from . import views

FIRST, LAST = "first", "last"


def _folder(full: Path) -> Path:
    name = str(full).lower() if os.name == "nt" else str(full)
    return team.STATE_DIR / "documents" / hashlib.sha256(name.encode()).hexdigest()[:24]


def mark(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _info(full: Path) -> dict[str, Any]:
    try:
        info = json.loads((_folder(full) / "info.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return info if isinstance(info, dict) else {}


def _write(path: Path, data: bytes) -> None:
    """Whole or not at all: a half copy is worse than none."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def before(full: Path, old: bytes) -> None:
    """Call before the file is written. A file someone else changed since then starts again with a new first copy."""
    folder, info = _folder(full), _info(full)
    if info.get("ours") != mark(old) or not (folder / FIRST).exists():
        _write(folder / FIRST, old)
        info = {"path": str(full), "at": datetime.now(timezone.utc).isoformat(), "first": mark(old), "ours": mark(old)}
        views.write_json(folder / "info.json", info)
    _write(folder / LAST, old)


def after(full: Path, new: bytes, modified: float) -> None:
    views.write_json(_folder(full) / "info.json", {**_info(full), "ours": mark(new), "modified": modified})


def original(full: Path, modified: float) -> str | None:
    """When the first copy was made. None when there is none, the file is like it, or someone else changed the file since."""
    info = _info(full)
    return info["at"] if info.get("modified") == modified and info.get("ours") != info.get("first") else None


def get(full: Path, which: str, now: bytes) -> bytes | None:
    """The first or the last copy, if the file is still as stationcrew left it."""
    try:
        return (_folder(full) / which).read_bytes() if _info(full).get("ours") == mark(now) else None
    except OSError:
        return None
