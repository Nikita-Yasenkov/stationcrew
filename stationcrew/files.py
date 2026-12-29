"""Read-only file explorer for the folders the user works in."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from . import agents
from . import team

TEXT_LIMIT = 1_000_000
SEARCH_LIMIT = 100
SEARCH_SECONDS = 3.0
# Left out of search only. The tree still shows them.
SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", ".next", "dist", "build", ".mypy_cache", ".pytest_cache"}
IMAGES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".bmp": "image/bmp",
    ".ico": "image/x-icon",
    ".svg": "image/svg+xml",
}


class FileError(Exception):
    """Raised for user-facing explorer errors."""


def _known() -> list[Path]:
    listed = agents.list_folders()
    return [Path(item["path"]) for item in listed["folders"]] + [Path(path) for path in listed["nearby"]]


def _root(root: str) -> Path:
    path = Path(root)
    if path not in _known() or not path.is_dir():
        raise FileError(f"This is not one of your folders: {root}")
    return path.resolve()


def _inside(root: Path, path: str) -> Path:
    full = (root / path).resolve()
    if not full.is_relative_to(root):
        raise FileError("That path is outside this folder.")
    return full


def list_dir(root: str, path: str = "") -> dict[str, Any]:
    base = _root(root)
    folder = _inside(base, path)
    if not folder.is_dir():
        raise FileError("That folder no longer exists.")
    entries = []
    try:
        for item in os.scandir(folder):
            try:
                is_dir = item.is_dir()
                entries.append({"name": item.name, "dir": is_dir, "size": 0 if is_dir else item.stat().st_size})
            except OSError:
                continue
    except OSError as exc:
        raise FileError(f"Can't read this folder: {exc.strerror}") from exc
    entries.sort(key=lambda item: (not item["dir"], item["name"].lower()))
    return {"entries": entries}


def _walk(base: Path, deadline: float):
    for current, dirs, names in os.walk(base):
        dirs[:] = sorted(name for name in dirs if name not in SKIP)
        relative = Path(current).relative_to(base)
        for name in sorted(names):
            yield (relative / name).as_posix()
        if time.monotonic() > deadline:
            return


def search(root: str, query: str) -> dict[str, Any]:
    """Files whose path contains every word. Matches in the file name come first."""
    base = _root(root)
    words = query.lower().replace("\\", "/").split()
    deadline = time.monotonic() + SEARCH_SECONDS
    found = [path for path in _walk(base, deadline) if all(word in path.lower() for word in words)] if words else []
    found.sort(key=lambda path: (not all(word in path.rsplit("/", 1)[-1].lower() for word in words), len(path)))
    return {"files": found[:SEARCH_LIMIT], "more": len(found) > SEARCH_LIMIT or time.monotonic() > deadline}


def locate(root: str, path: str) -> tuple[Path, Path]:
    """Find a path as an agent wrote it: absolute, relative to the folder, or only the end of it."""
    wanted = Path(path)
    if path.replace("\\", "/").startswith("//") and not any(wanted.is_relative_to(item) for item in _known()):
        # Even looking for a file on a network computer can send it the user's sign-in.
        raise FileError("That file is outside your folders.")
    if team.OLD_TEAM_FOLDER in wanted.parts and not (Path(root) / wanted).exists():
        # Links in older chats use the folder's old name.
        wanted = Path(*(team.TEAM_FOLDER if part == team.OLD_TEAM_FOLDER else part for part in wanted.parts))
        path = str(wanted)
    if wanted.is_absolute():
        full = wanted.resolve()
        bases = [_root(root), *sorted((item.resolve() for item in _known()), key=lambda item: -len(item.parts))]
        base = next((item for item in bases if full.is_relative_to(item)), None)
        if base is None:
            raise FileError("That file is outside your folders.")
        if not full.exists():
            raise FileError(f"{full.name} no longer exists.")
        return base, full
    base = _root(root)
    full = _inside(base, path)
    if full.exists():
        return base, full
    tail = "/" + wanted.as_posix().strip("/").lower()
    matches = [item for item in _walk(base, time.monotonic() + SEARCH_SECONDS) if ("/" + item.lower()).endswith(tail)]
    if len(matches) == 1:
        return base, _inside(base, matches[0])
    if matches:
        raise FileError(f"{len(matches)} files match {path}. Search for it in Files to pick one.")
    raise FileError(f"{path} was not found in {base.name}.")


def missing(root: str, paths: list[str]) -> list[str]:
    """Which of these files are gone. The paths are the ones open_path returned."""
    base = _root(root)
    out = []
    for path in paths:
        try:
            full = locate(root, path)[1] if Path(path).is_absolute() else _inside(base, path)
            found = full.is_file()
        except (FileError, OSError, ValueError):
            found = False
        if not found:
            out.append(path)
    return out


def open_path(root: str, path: str, seen: float = 0) -> dict[str, Any]:
    """Read a file. With seen, the time it was changed when last read, an unchanged file is not read again."""
    base, full = locate(root, path)
    relative = "" if full == base else full.relative_to(base).as_posix()
    out: dict[str, Any] = {"root": str(base), "path": relative, "full": str(full), "name": full.name, "inside": base == _root(root)}
    if full.is_dir():
        return {**out, "kind": "dir"}
    try:
        stat = full.stat()
        out.update(size=stat.st_size, modified=stat.st_mtime)
        if seen and seen == stat.st_mtime:
            return {**out, "same": True}
        if full.suffix.lower() in IMAGES:
            return {**out, "kind": "image"}
        with full.open("rb") as fh:
            raw = fh.read(TEXT_LIMIT)
    except OSError as exc:
        raise FileError(f"Can't read {full.name}: {exc.strerror}") from exc
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16", errors="replace")
    elif b"\0" in raw[:8192]:
        return {**out, "kind": "binary"}
    else:
        text = raw.decode("utf-8-sig", errors="replace")
    return {**out, "kind": "text", "text": text.replace("\r\n", "\n"), "cut": stat.st_size > TEXT_LIMIT}


def image(root: str, path: str) -> tuple[Path, str]:
    full = _inside(_root(root), path)
    kind = IMAGES.get(full.suffix.lower())
    if not kind or not full.is_file():
        raise FileError("That is not an image.")
    return full, kind
