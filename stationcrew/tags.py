"""Files and folders the user tags in a message with @: finding them, checking them, and telling the agents.

A tag is {"path": full path, "name": how the page shows it, "dir": is it a folder}. Agents get the path and read the file
themselves, as it is at that moment. A tag for some lines also has "lines": [first, last] and "text", what they said when
they were tagged, because lines can move before an agent looks. Folders are those of the chat, the main one first: {"path", "name", "exists"}.
A file from outside the project has "attached", see attachments.py.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from . import attachments, team

SHOWN = 50
FRESH = 15.0  # Seconds a list of files is kept, so that typing doesn't read the whole project again for each letter.
AGAIN = 1.0  # When nothing fits, a list older than this is read again: the file may be new.
SECONDS = 4.0  # The longest look at one folder.
# Left out where git can't say what belongs to a project.
SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", ".next", "dist", "build", ".mypy_cache", ".pytest_cache", team.TEAM_FOLDER, team.OLD_TEAM_FOLDER}
LINES = re.compile(r"[\x00-\x1f\x7f\x85\u2028\u2029]")  # A path with one of these can't be told to an agent.
QUOTED = "When the user tagged them, they said:"  # Text below this needs its line breaks.
LOCK = threading.Lock()
LISTS: dict[str, tuple[float, list[tuple[str, bool]]]] = {}


class TagError(Exception):
    """Raised when a tagged file can't be sent."""


def _place(folders: list[dict[str, Any]], path: str) -> tuple[dict[str, Any], str] | None:
    """The folder of the chat a path is in, and the path from there. The deepest one, if a folder is inside another."""
    if not path or LINES.search(path):
        return None
    full, found = os.path.normcase(os.path.normpath(path)), None
    for folder in folders:
        base = os.path.normpath(folder["path"])
        start = os.path.normcase(base)
        if (full == start or full.startswith(start.rstrip(os.sep) + os.sep)) and (not found or len(base) > len(found[1])):
            found = (folder, base)
    if not found:
        return None
    inner = os.path.relpath(os.path.normpath(path), found[1])
    return found[0], "" if inner == "." else inner.replace(os.sep, "/")


def tag(folders: list[dict[str, Any]], path: str) -> dict[str, Any] | None:
    """What is saved about a path, or None if it is gone or not in the chat's folders."""
    place = _place(folders, path)  # first, because even looking at a network path can send the user's sign-in
    if not place:
        return None
    folder, inner = place
    full = Path(os.path.normpath(path))
    try:
        if not full.exists():
            return None
        return {"path": str(full), "name": "/".join(part for part in ([folder["name"]] if len(folders) > 1 or not inner else []) + [inner] if part), "dir": full.is_dir()}
    except OSError:
        return None


def check(folders: list[dict[str, Any]], wanted: list[str | dict[str, Any]], *, skip_missing: bool = False) -> list[dict[str, Any]]:
    """The tags for these paths, or for {"path", "lines", "text"}. A missing one is an error, unless the user has no way to remove it."""
    found = []
    for one in wanted:
        one = {"path": one} if isinstance(one, str) else one
        if one.get("attached"):
            # True only comes from what was saved with a message. The page can name only a file that waits.
            item = attachments.waiting(one["attached"]) if isinstance(one["attached"], str) else one if os.path.isfile(one["path"]) else None
            if item:
                found.append(item)
            elif not skip_missing:
                raise TagError("An attached file is gone, so the message was not sent. Attach it again.")
            continue
        path = one["path"]
        item = tag(folders, path)
        if item:
            if one.get("lines") and not item["dir"]:
                item.update(lines=list(one["lines"]), text=one.get("text") or "")
            found.append(item)
        elif not skip_missing:
            raise TagError(f"{path} is no longer in this project, so the message was not sent.")
    return merge(found)


def missing(folders: list[dict[str, Any]], paths: list[str]) -> list[str]:
    return [path for path in paths if not attachments.waits(path) and not tag(folders, path)]


def merge(*groups: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """All of them, each file or part of it once."""
    return list({(os.path.normcase(item["path"]), *(item.get("lines") or [])): item for group in groups for item in group or []}.values())


def _told(item: dict[str, Any]) -> str:
    if item.get("attached"):
        picture = Path(item["path"]).suffix.lower() in attachments.PICTURES
        return f"- `{item['path']}` ({'a picture the user attached: open it to see it' if picture else 'a file the user attached'})"
    if not item.get("lines"):
        return f"- `{item['path']}`{' (a folder: look in it for what you need)' if item['dir'] else ''}"
    first, last = item["lines"]
    # The text can have a block of its own, so the marks around it must be longer.
    fence = "`" * max(3, *(len(run) + 1 for run in re.findall("`+", item["text"])), 3)
    return f"- `{item['path']}`, {f'line {first}' if first == last else f'lines {first} to {last}'}. {QUOTED}\n{fence}\n{item['text']}\n{fence}"


def text(items: list[dict[str, Any]] | None) -> str:
    """What the agents read below the message. Some providers get it all on one line, so each path is marked."""
    if not items:
        return ""
    # No double quotes: cmd.exe would take them for the end of the message.
    listed = "\n".join(_told(item) for item in items)
    return f"\n\nThe user {'attached or ' if any(item.get('attached') for item in items) else ''}tagged these for this request. Read the ones your task needs, as they are now:\n{listed}"


# --- the list that opens at @ --------------------------------------------------


def _git(base: Path, *args: str, seconds: float) -> list[str]:
    done = subprocess.run(
        # A repository can name a program that git would start here. That must not happen just by looking.
        ["git", "-c", "core.fsmonitor=false", "ls-files", "-z", *args],
        cwd=base,
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=max(0.1, seconds),
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    if done.returncode:
        raise OSError("not a git repository")
    return [item for item in done.stdout.decode("utf-8", errors="replace").split("\0") if item]


def _repo_files(base: Path, end: float) -> list[str]:
    """Every file git knows or would add, also in repositories inside this one."""
    left = lambda: end - time.monotonic()  # noqa: E731
    known = [line.partition("\t")[::2] for line in _git(base, "-s", seconds=left())]
    others = _git(base, "-o", "--exclude-standard", seconds=left())
    gone = set(_git(base, "-d", seconds=left()))
    found = {path for kind, path in known if not kind.startswith("160000")} | {path for path in others if not path.endswith("/")}
    for inner in [path for kind, path in known if kind.startswith("160000")] + [path.rstrip("/") for path in others if path.endswith("/")]:
        if (base / inner / ".git").exists() and left() > 0:
            found |= {f"{inner}/{path}" for path in _files(base / inner, end)}
    return list(found - gone)


def _walked(base: Path, end: float) -> list[str]:
    found: list[str] = []
    for current, dirs, names in os.walk(base):
        dirs[:] = [name for name in dirs if name not in SKIP]
        start = Path(current).relative_to(base).as_posix()
        found += [name if start == "." else f"{start}/{name}" for name in names]
        if time.monotonic() > end:
            break
    return found


def _files(base: Path, end: float) -> list[str]:
    try:
        # Nothing at all: git may ignore this whole folder, and the user still wants its files.
        if found := _repo_files(base, end):
            return found
    except (OSError, subprocess.SubprocessError):
        pass  # no git, or no repository
    return _walked(base, end)


def entries(base: Path, fresh: float | None = None) -> list[tuple[str, bool]]:
    """Every file and folder below base, as (path, is it a folder), as they were at most this many seconds ago."""
    key = str(base)
    with LOCK:  # The next letter waits here for the same list instead of reading it too.
        now = time.monotonic()
        for old in [old for old, (at, _) in LISTS.items() if now - at > FRESH or (old == key and fresh is not None and now - at > fresh)]:
            del LISTS[old]
        if key not in LISTS:
            files = _files(base, now + SECONDS)
            dirs = set()
            for path in files:
                while (path := path.rpartition("/")[0]) and path not in dirs:
                    dirs.add(path)
            LISTS[key] = (time.monotonic(), [(path, False) for path in files if not LINES.search(path)] + [(path, True) for path in dirs if not LINES.search(path)])
        return LISTS[key][1]


def search(folders: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    """Files and folders whose path contains the query. Those whose name starts with it come first."""
    return _search(folders, query, None) or _search(folders, query, AGAIN)


def _search(folders: list[dict[str, Any]], query: str, fresh: float | None) -> list[dict[str, Any]]:
    wanted = query.lower().replace("\\", "/").lstrip("/")
    several, found, seen = len(folders) > 1, [], set()

    def rank(name: str) -> int | None:
        name = name.lower()
        leaf = name.rpartition("/")[2]
        return 0 if leaf.startswith(wanted) else 1 if wanted in leaf else 2 if wanted in name else None

    for n, folder in enumerate(folders):
        if not folder["exists"]:
            continue
        if several and (place := rank(folder["name"])) is not None:
            found.append((place, 0, n, folder["name"], "", True))
        for path, is_dir in entries(Path(folder["path"]), fresh):
            shown = f"{folder['name']}/{path}" if several else path
            # The name of the folder counts only once something is typed after it. Else "web" lists everything in web.
            place = rank(path)
            if place is None and several and "/" in wanted:
                place = rank(shown)
            if place is not None:
                # Without a query the top of the project comes first.
                found.append((place, len(path) if wanted else path.count("/") + 1, n, shown, path, is_dir))
    out = []
    for _, _, n, shown, path, is_dir in sorted(found):
        full = str(Path(folders[n]["path"]) / path) if path else str(Path(folders[n]["path"]))
        # A folder of the project can be inside another one.
        if (key := os.path.normcase(full)) in seen or not os.path.lexists(full):
            continue
        seen.add(key)
        out.append({"path": full, "name": shown, "dir": is_dir})
        if len(out) == SHOWN:
            break
    return out
