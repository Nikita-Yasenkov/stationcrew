"""The files in the folders the user works in: listing, searching, reading and saving them."""

from __future__ import annotations

import codecs
import hashlib
import hmac
import mmap
import os
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import agents
from . import cells
from . import copies
from . import edits
from . import office
from . import paragraphs
from . import programs
from . import security
from . import team
from . import unpack

TEXT_LIMIT = 1_000_000
SAVE_LOCK = threading.Lock()
JUST_NOW = 10  # Seconds after its turn in which a change is still taken for the agent's.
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
SHEETS = (".xlsx", ".xlsm", ".xls")
TABLES = (".csv", ".tsv")
WORDS = (".docx", ".docm")


class FileError(Exception):
    """Raised for user-facing explorer errors."""


class Changed(FileError):
    """Raised when a document is no longer the version the user was looking at."""


class TooLarge(FileError):
    """Raised when a document would need too much memory."""


def _known() -> list[Path]:
    listed = agents.list_folders()
    return [Path(item["path"]) for item in listed["folders"]] + [Path(path) for path in listed["nearby"]]


def _root(root: str) -> Path:
    path = Path(root)
    if path not in _known() or not path.is_dir():
        raise FileError(f"This is not one of your folders: {root}")
    return path.resolve()


def folder(root: str) -> Path:
    """One of the user's folders. Fails for any other."""
    return _root(root)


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


def _project(root: str, group: str) -> dict[str, Any] | None:
    """The named project, if this folder is one of its own."""
    project = agents.find_project(agents.load_config(), group)
    return project if project and any(os.path.normcase(item["path"]) == os.path.normcase(root) for item in project["folders"]) else None


def folders_of(root: str, group: str) -> list[dict[str, Any]]:
    """Every folder of the project the user looks at, the main one first."""
    _root(root)
    return agents.chat_folders({"project": root, "group": group if _project(root, group) else ""})


def find(root: str, path: str, group: str) -> list[tuple[Path, Path]]:
    """Like locate, but in every folder of a named project, and with all files the path could mean."""
    wanted = Path(path)
    if wanted.is_absolute() or path.replace("\\", "/").startswith("//") or team.OLD_TEAM_FOLDER in wanted.parts:
        return [locate(root, path)]
    main, project = _root(root), _project(root, group)
    bases = [main]
    if project:
        bases += [found for item in project["folders"] if (found := Path(item["path"]).resolve()) != main and found.is_dir()]
    found: list[tuple[Path, Path]] = []
    tail = "/" + wanted.as_posix().strip("/").lower()
    for base, name in zip(bases, agents.folder_names([str(base) for base in bases])):
        inner = [path]
        if len(bases) > 1 and tail.startswith(f"/{name.lower()}/"):
            inner.append(wanted.as_posix().strip("/")[len(name) + 1 :])  # shop-api/src/main.go
        for part in inner:
            full = (base / part).resolve()
            if full.is_relative_to(base) and full.exists() and (base, full) not in found:
                found.append((base, full))
    if found:
        return found
    if len(bases) == 1:
        _inside(main, path)  # says so when it leads outside
    deadline = time.monotonic() + SEARCH_SECONDS
    found = [(base, base / item) for base in bases for item in _walk(base, deadline) if ("/" + item.lower()).endswith(tail)]
    if not found:
        raise FileError(f"{path} was not found in {project['name'] if len(bases) > 1 else main.name}.")
    return found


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


def _exact(root: str, path: str) -> tuple[Path, Path]:
    """The file at this very path, which may be gone. locate would look for one with a similar name."""
    if Path(path).is_absolute() or path.replace("\\", "/").startswith("//"):
        try:
            return locate(root, path)
        except FileError:
            full = Path(path)
            base = next((item for item in _known() if full.is_relative_to(item)), None)
            if base is None or path.replace("\\", "/").startswith("//"):
                raise
            return base.resolve(), _inside(base.resolve(), str(full))
    base = _root(root)
    return base, _inside(base, path)


def _version(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:32]


def _decode(raw: bytes) -> tuple[str, str]:
    """The text and how it was written. The second is empty when saving it again would change it."""
    for mark, name in ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16-le"), (codecs.BOM_UTF16_BE, "utf-16-be"), (b"", "utf-8")):
        if raw.startswith(mark):
            break
    body = raw if name == "utf-8-sig" else raw[len(mark):]
    try:
        text = body.decode(name)
    except UnicodeDecodeError:
        return body.decode(name, errors="replace"), ""
    # The editor would turn a lone carriage return into a new line.
    return text, "" if "\r" in text.replace("\r\n", "") else name


def _encode(text: str, raw: bytes) -> bytes:
    """Write the new text the way the old one was: same encoding, same line endings."""
    old, name = _decode(raw)
    if not name:
        raise FileError("This file can only be read here.")
    windows, plain = old.count("\r\n"), old.count("\n") - old.count("\r\n")
    ending = "\r\n" if windows > plain else "\n"
    if windows and plain:
        # Both kinds are used. Lines above and below the change keep their own.
        was, now = old.split("\n"), text.split("\n")
        same = lambda a, b: a.removesuffix("\r") == b  # noqa: E731
        top = 0
        while top < min(len(was), len(now)) and same(was[top], now[top]):
            top += 1
        end = 0
        while end < min(len(was), len(now)) - top and same(was[-1 - end], now[-1 - end]):
            end += 1
        middle = now[top : len(now) - end]
        kept = [line if ending == "\n" or (not end and i == len(middle) - 1) else line + "\r" for i, line in enumerate(middle)]
        text = "\n".join([*was[:top], *kept, *was[len(was) - end :]])
    elif ending != "\n":
        text = text.replace("\n", ending)
    mark = {"utf-16-le": codecs.BOM_UTF16_LE, "utf-16-be": codecs.BOM_UTF16_BE}.get(name, b"")
    return mark + text.encode(name)


def _who(file: Path) -> dict[str, Any]:
    """Who may have just changed this file. who is empty when it could be several, agent is False when no agent worked."""
    names, now, cfg = set(), datetime.now(timezone.utc), agents.load_config()
    for chat in agents.list_chats():
        if not any(file.is_relative_to(folder["path"]) for folder in agents.chat_folders(chat, cfg)):
            continue
        if chat.get("working"):
            names |= {(chat["id"], item["who"]) for item in chat["working"].get("all") or [chat["working"]]}
            continue
        try:
            recent = (now - datetime.fromisoformat(chat["updated"])).total_seconds() < JUST_NOW
        except (KeyError, TypeError, ValueError):
            continue
        if recent and chat.get("last_kind") in {"reply", "result", "ask", "stopped"}:
            names.add((chat["id"], chat.get("last_who") or ""))
    who = next(iter(names))[1] if len(names) == 1 else ""
    return {"who": "" if who in {"you", "controller"} else who, "agent": bool(names)}


def save(root: str, path: str, text: str, version: str) -> dict[str, Any]:
    """Save a file, but only over the version the user was editing. An empty version creates a file that is gone."""
    full = _exact(root, path)[1]
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    with SAVE_LOCK:
        try:
            if not version:
                full.parent.mkdir(parents=True, exist_ok=True)
                raw = text.encode("utf-8")
                try:
                    with full.open("xb") as fh:
                        fh.write(raw)
                except FileExistsError:
                    return {"conflict": open_path(root, path, exact=True)}
            else:
                # Written in place, so the file keeps its permissions and links to it still work.
                with full.open("r+b") as fh:
                    old = fh.read()
                    if len(old) > TEXT_LIMIT:
                        raise FileError("Files over 1 MB can't be saved here.")
                    if _version(old) != version:
                        return {"conflict": open_path(root, path, exact=True)}
                    raw = _encode(text, old)
                    if len(raw) > TEXT_LIMIT:
                        raise FileError("Files over 1 MB can't be saved here.")
                    try:
                        fh.seek(0)
                        fh.write(raw)
                        fh.truncate()
                        fh.flush()
                    except OSError:
                        fh.seek(0)
                        fh.write(old)
                        fh.truncate()
                        raise
        except FileNotFoundError:
            return {"gone": True}
        except OSError as exc:
            raise FileError(f"Can't save {full.name}: {exc.strerror}") from exc
        except UnicodeEncodeError as exc:
            raise FileError(f"Can't save {full.name}: it has a character that can't be written.") from exc
        edits.forget(full)
        return {"version": _version(raw), "modified": full.stat().st_mtime}


def keep_edit(root: str, path: str, text: str | None, base: str = "", version: str = "") -> None:
    """Remember unsaved changes, or with None forget them."""
    full = _exact(root, path)[1]
    if text is None:
        edits.forget(full)
    else:
        edits.save(full, root, path, text, base, version)


def open_path(root: str, path: str, seen: float = 0, exact: bool = False, group: str | None = None) -> dict[str, Any]:
    """Read a file. With seen, the time it was changed when last read, an unchanged file is not read again.

    With group, a project's id or "" for a plain folder, a path that fits several files returns them all to choose from.
    """
    if group is not None and not exact:
        found = find(root, path, group)
        if len(found) > 1:
            names = dict(zip(bases := list(dict.fromkeys(base for base, _ in found)), agents.folder_names([str(base) for base in bases])))
            return {"kind": "choose", "more": len(found) > SEARCH_LIMIT, "files": [{"folder": names[base], "path": full.relative_to(base).as_posix(), "full": str(full), "dir": full.is_dir()} for base, full in found[:SEARCH_LIMIT]]}
        path = str(found[0][1])
    base, full = _exact(root, path) if exact else locate(root, path)
    if exact and not full.exists():
        return {"kind": "gone", "name": full.name, "full": str(full), "edit": edits.load(full)}
    relative = "" if full == base else full.relative_to(base).as_posix()
    out: dict[str, Any] = {"root": str(base), "path": relative, "full": str(full), "name": full.name, "inside": base == _root(root), "program": programs.kind(full)}
    if full.is_dir():
        return {**out, "kind": "dir"}
    try:
        stat = full.stat()
        out.update(size=stat.st_size, modified=stat.st_mtime)
        if seen and seen == stat.st_mtime:
            return {**out, "same": True}
        if full.suffix.lower() in IMAGES:
            return {**out, "kind": "image"}
        if full.suffix.lower() == ".pdf":
            return {**out, "kind": "pdf", "original": copies.original(full, stat.st_mtime), "signed": signed(full, stat.st_mtime)}
        if full.suffix.lower() in SHEETS:
            return {**out, "kind": "sheet", "original": copies.original(full, stat.st_mtime)}
        if full.suffix.lower() in WORDS:
            return {**out, "kind": "word", "original": copies.original(full, stat.st_mtime)}
        with full.open("rb") as fh:
            raw = fh.read(TEXT_LIMIT)
    except OSError as exc:
        raise FileError(f"Can't read {full.name}: {exc.strerror}") from exc
    if not raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) and b"\0" in raw[:8192]:
        return {**out, "kind": "sheet" if full.suffix.lower() in TABLES else "binary"}
    text, written = _decode(raw)
    cut = stat.st_size > TEXT_LIMIT
    out.update(kind="text", text=text.replace("\r\n", "\n"), cut=cut, version=_version(raw), locked=cut or not written)
    return {**out, "edit": edits.load(full), "by": _who(full)}


_measured: dict[tuple[str, float], bool] = {}
_signed: dict[tuple[str, float], bool] = {}


def document(root: str, path: str, seen: float) -> tuple[Path, str]:
    """A document for its viewer. A PDF is read in parts, and parts of two versions don't fit together, so seen says which one is being read."""
    full = _inside(_root(root), path)
    suffix = full.suffix.lower()
    if suffix not in (".pdf", *SHEETS, *TABLES, *WORDS) or not full.is_file():
        raise FileError("That is not a document that can be shown.")
    if (modified := full.stat().st_mtime) != seen:
        raise FileError("This file has changed.")
    if suffix == ".pdf":
        return full, "application/pdf"
    _measure(full, modified)
    return full, "application/octet-stream"


def _measure(full: Path, modified: float) -> None:
    key = str(full), modified
    if key not in _measured:
        if len(_measured) > 100:
            _measured.clear()
        _measured[key] = unpack.fits(full)
    if not _measured[key]:
        raise TooLarge("This file is too large to be shown here.")


def _opened_elsewhere(full: Path) -> bool:
    """Excel, Word and LibreOffice put a file beside one that is open. On Windows the file itself is locked too."""
    names = [f"~${full.name}", f"~${full.name[2:]}", f".~lock.{full.name}#"]
    return any((full.parent / name).exists() for name in names)


def change_document(root: str, path: str, seen: float, make: Callable[[Path, bytes], bytes]) -> dict[str, Any]:
    """Replace a document, but only the version the user was looking at. make gets it as it is, and returns the new one."""
    full = _exact(root, path)[1]
    newer = "This file was changed by someone else in the meantime, so your change was not saved. Look at the new version and try again."
    taken = f"{full.name} is open in another program. Close it there, then try again."
    try:
        if full.stat().st_mtime != seen:
            raise Changed(newer)
        if full.suffix.lower() != ".pdf":
            _measure(full, seen)
        old = full.read_bytes()
        new = make(full, old)
        with SAVE_LOCK:
            if new == old:
                return {"modified": seen, "original": copies.original(full, seen)}
            if _opened_elsewhere(full):
                raise FileError(taken)
            # Written in place, so the file keeps its permissions and links to it still work.
            with full.open("r+b") as fh:
                if fh.read() != old:
                    raise Changed(newer)
                copies.before(full, old)
                try:
                    fh.seek(0)
                    fh.write(new)
                    fh.truncate()
                    fh.flush()
                except OSError:
                    fh.seek(0)
                    fh.write(old)
                    fh.truncate()
                    raise
            modified = full.stat().st_mtime
            copies.after(full, new, modified)
            return {"modified": modified, "original": copies.original(full, modified)}
    except FileNotFoundError as exc:
        raise FileError("This file was deleted.") from exc
    except PermissionError as exc:
        raise FileError(taken if os.name == "nt" else f"Can't save {full.name}: {exc.strerror}") from exc
    except OSError as exc:
        raise FileError(f"Can't save {full.name}: {exc.strerror}") from exc


def change_cell(root: str, path: str, seen: float, sheet: str, cell: str, kind: str, value: Any) -> dict[str, Any]:
    def make(full: Path, old: bytes) -> bytes:
        if full.suffix.lower() not in (".xlsx", ".xlsm"):
            raise FileError("Only .xlsx and .xlsm files can be changed here.")
        try:
            return cells.change(old, sheet, cell, kind, value)
        except cells.CellError as exc:
            raise FileError(str(exc)) from exc

    return change_document(root, path, seen, make)


def _words_only(full: Path) -> None:
    if full.suffix.lower() not in WORDS:
        raise FileError("Only .docx and .docm files can be changed here.")


def paragraph(root: str, path: str, seen: float, number: int) -> dict[str, Any]:
    """The words of one paragraph of a Word file, as they can be changed."""
    full = document(root, path, seen)[0]
    _words_only(full)
    try:
        return paragraphs.read(full.read_bytes(), number)
    except office.OfficeError as exc:
        raise FileError(str(exc)) from exc


def change_paragraph(root: str, path: str, seen: float, number: int, text: str, was: str) -> dict[str, Any]:
    def make(full: Path, old: bytes) -> bytes:
        _words_only(full)
        try:
            return paragraphs.change(old, number, text, was)
        except office.OfficeError as exc:
            raise FileError(str(exc)) from exc

    return change_document(root, path, seen, make)


def signed(full: Path, modified: float) -> bool:
    """Whether a PDF has a digital signature. Any change would make it count as changed after signing."""
    key = str(full), modified
    if key not in _signed:
        if len(_signed) > 100:
            _signed.clear()
        with full.open("rb") as fh:
            if not os.fstat(fh.fileno()).st_size:
                return False
            with mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as data:
                _signed[key] = data.find(b"/ByteRange") >= 0
    return _signed[key]


def change_form(root: str, path: str, seen: float, new: bytes) -> dict[str, Any]:
    """Save a PDF whose form was filled in. The page makes the new file, and it may only add to the end of the old one."""
    def make(full: Path, old: bytes) -> bytes:
        if full.suffix.lower() != ".pdf":
            raise FileError("Only PDF files have forms that can be filled in here.")
        if signed(full, seen):
            raise FileError("This PDF is signed. A change would break the signature.")
        if not new.startswith(old) or (new != old and b"%%EOF" not in new[len(old) :]):
            raise FileError("The form could not be saved without changing the rest of the file, so nothing was saved.")
        return new

    return change_document(root, path, seen, make)


def go_back(root: str, path: str, seen: float, which: str) -> dict[str, Any]:
    """Undo the last change, or all since the first copy. The version before this step becomes the last copy, so this can be undone too."""
    def make(full: Path, old: bytes) -> bytes:
        found = copies.get(full, which, old)
        if found is None:
            raise Changed("This file has changed since then, so going back would lose the newer changes.")
        return found

    return change_document(root, path, seen, make)


def launch(root: str, path: str) -> None:
    programs.open_file(_exact(root, path)[1])


def image(root: str, path: str) -> tuple[Path, str]:
    full = _inside(_root(root), path)
    kind = IMAGES.get(full.suffix.lower())
    if not kind or not full.is_file():
        raise FileError("That is not an image.")
    return full, kind


# --- web pages from the user's folders, for the Browser pane ---
PAGES = (".html", ".htm")


def page_key(base: Path) -> str:
    """The part of a page's address that opens one folder. Only this server can make it, and it stays the same after a restart."""
    return hmac.new(security.token().encode(), os.path.normcase(str(base.resolve())).encode(), hashlib.sha256).hexdigest()[:32]


def page(root: str, path: str) -> str:
    """Where the Browser pane opens a web page of the user's: "<key>/<path in the folder>". root is a folder that open_path returned."""
    wanted = Path(root).resolve()
    base = next((item.resolve() for item in _known() if item.is_dir() and item.resolve() == wanted), None)
    if base is None:
        raise FileError(f"This is not one of your folders: {root}")
    full = _inside(base, path)
    if full.suffix.lower() not in PAGES or not full.is_file():
        raise FileError("Only a web page can be opened in the browser.")
    return f"{page_key(base)}/{full.relative_to(base).as_posix()}"


def served(key: str, path: str) -> Path:
    """A file that a page opened this way uses: the page itself, or its pictures, styles and scripts in the same folder."""
    base = next((found for item in _known() if item.is_dir() and hmac.compare_digest(page_key(found := item.resolve()), key)), None)
    if base is None:
        raise FileError("This page is no longer in one of your folders.")
    full = _inside(base, path)
    if full.is_dir():
        full = full / "index.html"
    if not full.is_file():
        raise FileError(f"{full.name} was not found.")
    return full
