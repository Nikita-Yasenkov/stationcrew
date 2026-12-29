"""Files the user attaches to a message from anywhere on the computer.

stationcrew makes a copy. Until the message is sent, it waits in stationcrew's own folder, under an id of its own. Sending
moves it into a folder of the chat, inside the .stationcrew folder of its project, where agents can read. So whatever
happens to an unsent message, nothing that was sent is touched, and the user's own file never is.

In a tag, "attached" is the id while the file waits, and True once it was sent.
"""

from __future__ import annotations

import os
import re
import shutil
import threading
import time
import unicodedata
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from . import chats, team

FOLDER = "attachments"
PICTURES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}  # What providers take as a picture.
KEPT = 7 * 24 * 3600  # Seconds a file waits that no unsent message mentions.
LOCK = threading.RLock()  # Taken before chats.LOCK, never after it.
ID = re.compile(r"[0-9a-f]{32}")
# What some system doesn't allow in a name, what would end the path in a message to an agent, and invisible marks.
BAD = re.compile(r'[<>:"/\\|?*`\x00-\x1f\x7f-\x9f\u2028\u2029\u200e\u200f\u202a-\u202e\u2066-\u2069]')
# Windows opens a device instead of a file with one of these names, whatever its ending is.
DEVICE = re.compile(r"(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]|conin\$|conout\$)(?=\s*(\.|$))", re.IGNORECASE)


class AttachError(Exception):
    """Raised when a file can't be attached."""


def clean(name: str) -> str:
    """A name that Windows, macOS and Linux all allow."""
    name = BAD.sub("-", re.split(r"[/\\]", unicodedata.normalize("NFC", name))[-1]).rstrip(". ").lstrip()
    name = DEVICE.sub(r"\1_", name, count=1) if DEVICE.match(name) else name
    stem, suffix = os.path.splitext(name)
    if len(suffix.encode()) > 20:
        stem, suffix = name, ""
    # The longest name is 255 bytes on Linux, and Windows wants the whole path to be short.
    stem = stem.encode()[:120].decode(errors="ignore").rstrip(". ")
    return (stem or "file") + suffix


def _reserve(folder: Path, name: str) -> Path:
    """An empty file with this name, or with a number behind it if the name is taken."""
    stem, suffix = os.path.splitext(name)
    n = 1
    while True:
        path = folder / (name if n == 1 else f"{stem} ({n}){suffix}")
        try:
            path.open("xb").close()
            return path
        except FileExistsError:
            n += 1


def _waiting() -> Path:
    return team.STATE_DIR / FOLDER


def _tag(path: Path, attached: str | bool) -> dict[str, Any]:
    return {"path": str(path), "name": path.name, "dir": False, "attached": attached, "size": path.stat().st_size}


# --- before the message is sent ------------------------------------------------


@contextmanager
def receive(name: str) -> Iterator[Any]:
    """Write a file in parts. .tag is set at the end. If anything goes wrong, nothing stays."""
    key = uuid.uuid4().hex
    folder = _waiting() / key
    try:
        folder.mkdir(parents=True)
        path = folder / clean(name)
        with path.open("xb") as file:
            upload = _Upload(file)
            yield upload
        upload.tag = _tag(path, key)
    except BaseException as exc:
        shutil.rmtree(folder, ignore_errors=True)
        if isinstance(exc, OSError):
            raise AttachError(f"Could not save a copy of {name}: {exc.strerror}") from exc
        raise


class _Upload:
    def __init__(self, file: Any) -> None:
        self.write = file.write
        self.tag: dict[str, Any] = {}


def waiting(key: str) -> dict[str, Any] | None:
    """The tag of a file that was not sent yet."""
    if not ID.fullmatch(key):
        return None
    try:
        return next((_tag(path, key) for path in (_waiting() / key).iterdir() if path.is_file()), None)
    except OSError:
        return None


def waits(path: str) -> bool:
    file = Path(path)
    return file.parent.parent == _waiting() and (found := waiting(file.parent.name)) is not None and found["path"] == path


def discard(key: str) -> None:
    """Delete the copy. The file it was made from stays, and so does everything that was sent."""
    if ID.fullmatch(key):
        shutil.rmtree(_waiting() / key, ignore_errors=True)


def tidy(used: set[str]) -> None:
    """Delete what was attached to a message that nobody will send, such as an answer when the page was closed."""
    try:
        for folder in list(_waiting().iterdir()):
            if folder.name not in used and time.time() - folder.stat().st_mtime > KEPT:
                discard(folder.name)
    except OSError:
        pass  # nothing waits, or another program looks at it; there is a next time


# --- files of a chat -----------------------------------------------------------


def _make(project: str | None) -> Path:
    if project and not Path(project).is_dir():
        raise AttachError(f"This chat's folder is missing: {project}. Put it back, or move the chat to another project.")
    top = team.team_root(project) / FOLDER
    top.mkdir(exist_ok=True)
    # The user can share the team folder with git. That is not meant for what they attach.
    ignore = top / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")
    # Not the chat's number: another stationcrew home can have a chat with the same one in this project.
    folder = top / f"{time.strftime('%Y-%m-%d')}-{uuid.uuid4().hex[:8]}"
    folder.mkdir()
    return folder


def _move(source: Path, target: Path) -> None:
    try:
        os.replace(source, target)
    except OSError:  # on another drive, or open in another program
        shutil.copyfile(source, target)
        source.unlink(missing_ok=True)


def settle(chat_id: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Move the files that wait into the chat's folder, all or none. Returns the tags as they are saved with the message."""
    if not any(isinstance(item.get("attached"), str) for item in items):
        return items
    done: list[tuple[Path, Path]] = []
    out = []
    with LOCK:
        chat = chats.get_chat(chat_id)
        try:
            folder = Path(chat["attachments"]) if chat.get("attachments") else _make(chat.get("project"))
            folder.mkdir(parents=True, exist_ok=True)
            for item in items:
                if isinstance(item.get("attached"), str):
                    source, target = Path(item["path"]), _reserve(folder, item["name"])
                    done.append((source, target))
                    _move(source, target)
                    item = _tag(target, True)
                out.append(item)
        except OSError as exc:
            for source, target in done:
                try:
                    if source.exists():
                        target.unlink(missing_ok=True)
                    else:
                        _move(target, source)
                except OSError:
                    pass
            raise AttachError(f"Could not copy the attached files into the project: {exc.strerror}. The message was not sent.") from exc
        if chat.get("attachments") != str(folder):
            chats.update_chat(chat_id, attachments=str(folder))
    for source, _ in done:
        discard(source.parent.name)
    return out


def find(chat_id: str, name: str) -> Path | None:
    """A file that was sent with a message of this chat."""
    folder = chats.get_chat(chat_id).get("attachments")
    path = Path(folder or ".") / name
    return path if folder and name not in {"", ".", ".."} and not re.search(r"[/\\:]", name) and path.is_file() else None


def carry(chat_id: str) -> None:
    """Take a chat's files along to the project it is in now. If that can't be done they stay, and still work from there."""
    with LOCK:
        chat = chats.get_chat(chat_id)
        old = Path(chat["attachments"]) if chat.get("attachments") else None
        if not old or not old.is_dir():
            return
        try:
            new = _make(chat.get("project"))
        except (AttachError, OSError):
            return
        try:
            new.rmdir()
            try:
                os.rename(old, new)
            except OSError:
                shutil.copytree(old, new)
        except OSError:
            shutil.rmtree(new, ignore_errors=True)
            return
        chats.update_chat(chat_id, attachments=str(new))
        shutil.rmtree(old, ignore_errors=True)


def remove(chat: dict[str, Any]) -> None:
    """Delete what was attached to a chat. Files that were only tagged are somewhere else."""
    folder = Path(chat.get("attachments") or ".")
    if folder.is_absolute() and folder.parent.name == FOLDER:
        shutil.rmtree(folder, ignore_errors=True)
