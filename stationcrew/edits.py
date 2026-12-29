"""Changes to files that the user has not saved yet. Kept here so that closing the page or a crash doesn't lose them."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from . import team, views


def _path(full: Path) -> Path:
    name = hashlib.sha256(os.path.normcase(str(full)).encode()).hexdigest()[:32]
    return team.STATE_DIR / "edits" / f"{name}.json"


def _read(path: Path) -> dict[str, Any] | None:
    try:
        edit = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return edit if isinstance(edit, dict) else None


def load(full: Path) -> dict[str, Any] | None:
    """text is what the user wrote, base the text they started from, and version that of the file back then."""
    edit = _read(_path(full))
    return {key: edit.get(key, "") for key in ("text", "base", "version")} if edit else None


def save(full: Path, root: str, path: str, text: str, base: str, version: str) -> None:
    file = _path(full)
    file.parent.mkdir(parents=True, exist_ok=True)
    with views.LOCK:
        views.write_json(file, {"root": root, "path": path, "text": text, "base": base, "version": version})


def forget(full: Path) -> None:
    _path(full).unlink(missing_ok=True)


def listed() -> list[dict[str, str]]:
    found = [_read(file) for file in sorted((team.STATE_DIR / "edits").glob("*.json"))]
    return [{"root": edit["root"], "path": edit["path"]} for edit in found if edit and "root" in edit and "path" in edit]
