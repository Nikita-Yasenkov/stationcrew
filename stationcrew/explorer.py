"""What the user can do with the files and folders in the project tree, as in a file manager."""

from __future__ import annotations

import os
import re
import shutil
import threading
from pathlib import Path
from typing import Any

from . import agents, edits, files, programs
from .files import FileError

LOCK = threading.Lock()
RESERVED = re.compile(r"(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(\..*)?", re.IGNORECASE)


def _place(root: str, path: str) -> tuple[Path, Path]:
    """The project's folder, and the item itself: a link stays the link, not what it leads to."""
    base = files.folder(root)
    full = Path(os.path.normpath(base / path))
    if full == base:
        return base, base
    full = files._inside(base, str(full.parent)) / full.name
    if not full.is_relative_to(base):
        raise FileError("That path is outside this folder.")
    if not os.path.lexists(full):
        raise FileError(f"{full.name} no longer exists.")
    return base, full


def _folder(root: str, path: str) -> tuple[Path, Path]:
    base = files.folder(root)
    full = files._inside(base, path)
    if not full.is_dir():
        raise FileError("That folder no longer exists.")
    return base, full


def _name(name: str) -> str:
    name = name.strip()
    if not name or name in {".", ".."} or re.search(r"[/\\\x00-\x1f]", name):
        raise FileError("A name can’t be empty or contain a slash.")
    if os.name == "nt" and (re.search(r'[<>:"|?*]', name) or name.endswith(".") or RESERVED.fullmatch(name)):
        raise FileError(f"Windows doesn’t allow the name {name}.")
    return name


def _inner(base: Path, full: Path) -> str:
    return full.relative_to(base).as_posix()


def _movable(full: Path) -> None:
    """Fails for a folder the user has in stationcrew, and for text that isn't saved yet: it belongs to the old place."""
    listed = agents.list_folders()
    for item in listed["folders"]:
        try:
            if Path(item["path"]).resolve().is_relative_to(full):
                raise FileError(f"{Path(item['path']).name} is one of your folders in stationcrew, so it can’t be moved, renamed or deleted here.")
        except OSError:
            continue
    for edit in edits.listed():
        path = Path(edit["root"]) / edit["path"]
        if path.is_relative_to(full) or path.resolve().is_relative_to(full):
            raise FileError(f"{path.name} has changes that are not saved. Save or discard them first.")


def _said(exc: OSError) -> str:
    return exc.strerror or str(exc)


def create(root: str, path: str, name: str, folder: bool) -> dict[str, Any]:
    base, parent = _folder(root, path)
    full = parent / _name(name)
    try:
        if folder:
            full.mkdir()
        else:
            full.open("xb").close()
    except FileExistsError as exc:
        raise FileError(f"{full.name} already exists here.") from exc
    except OSError as exc:
        raise FileError(f"Can’t create {full.name}: {_said(exc)}") from exc
    return {"path": _inner(base, full)}


def rename(root: str, path: str, name: str) -> dict[str, Any]:
    base, full = _place(root, path)
    target = full.with_name(_name(name))
    if target.name == full.name:
        return {"path": _inner(base, full)}
    _movable(full)
    with LOCK, files.SAVE_LOCK:
        # Only the case may change where the system takes both names for the same file.
        same = target.name.casefold() == full.name.casefold() and os.path.lexists(target) and os.path.samestat(os.lstat(target), os.lstat(full))
        if os.path.lexists(target) and not same:
            raise FileError(f"{target.name} already exists here.")
        try:
            os.rename(full, target)
        except OSError as exc:
            raise FileError(f"Can’t rename {full.name}: {_said(exc)}") from exc
    return {"path": _inner(base, target)}


def _free(folder: Path, name: str, is_dir: bool) -> Path:
    """The name itself, or with "copy" added when it is taken."""
    target, number = folder / name, 1
    stem, suffix = (name, "") if is_dir else (Path(name).stem, Path(name).suffix)
    while os.path.lexists(target):
        target = folder / f"{stem} copy{f' {number}' if number > 1 else ''}{suffix}"
        number += 1
    return target


def _make_copy(source: Path, target: Path) -> None:
    """The target is made first, and fails if it exists. So what is removed after a failure is only ever this copy."""
    if source.is_symlink():
        os.symlink(os.readlink(source), target, target_is_directory=source.is_dir())
        return
    is_dir = source.is_dir()
    if is_dir:
        _no_junctions(str(source.parent), [source.name])
        target.mkdir()
    else:
        target.open("xb").close()
    try:
        if is_dir:
            shutil.copytree(source, target, symlinks=True, ignore=_no_junctions, dirs_exist_ok=True)
        else:
            shutil.copy2(source, target)
    except (OSError, FileError):
        _remove(target)
        raise


def _no_junctions(folder: str, names: list[str]) -> list[str]:
    """Windows can link folders in a way that copying would follow, sometimes in a circle."""
    for name in names:
        if getattr(os.lstat(os.path.join(folder, name)), "st_reparse_tag", 0) == 0xA0000003:
            raise FileError(f"{name} is a link to another folder, so this can’t be copied here.")
    return []


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def paste(root: str, path: str, from_root: str, from_path: str, move: bool) -> dict[str, Any]:
    """Copy or move an item into a folder. Nothing that is there is ever replaced."""
    base, folder = _folder(root, path)
    source_base, source = _place(from_root, from_path)
    if source == source_base:
        raise FileError("The project’s own folder can’t be copied or moved here.")
    is_dir = source.is_dir() and not source.is_symlink()
    if is_dir and folder.is_relative_to(source):
        raise FileError(f"{source.name} can’t be put into itself.")
    if move:
        if source.parent == folder:
            return {"path": _inner(base, source)}
        _movable(source)
    with LOCK:
        target = folder / source.name if move else _free(folder, source.name, is_dir)
        if move and os.path.lexists(target):
            raise FileError(f"{target.name} already exists there.")
        if move:
            try:
                with files.SAVE_LOCK:
                    os.rename(source, target)
                return {"path": _inner(base, target)}
            except OSError as exc:
                if exc.errno != 18 and getattr(exc, "winerror", 0) != 17:  # 18, 17: it is on another drive
                    raise FileError(f"Can’t move {source.name}: {_said(exc)}") from exc
                raise FileError(f"{source.name} is on another drive. Copy it there, then delete it here.") from exc
        try:
            _make_copy(source, target)
        except OSError as exc:  # shutil.Error is one too, with a list of what failed
            why = "some of its files can’t be read" if isinstance(exc, shutil.Error) else _said(exc)
            raise FileError(f"Can’t copy {source.name}: {why}") from exc
    return {"path": _inner(base, target)}


def delete(root: str, path: str) -> None:
    """Move an item to the trash. It is never deleted for good."""
    base, full = _place(root, path)
    if full == base:
        raise FileError("The project’s own folder can’t be deleted here.")
    _movable(full)
    programs.trash(full)


def reveal(root: str, path: str) -> None:
    programs.reveal(_place(root, path)[1])


def browse(root: str, path: str) -> None:
    programs.browse(files._exact(root, path)[1])
