"""Environment variables the user saves for agents and terminals.

A value goes into the system's password store and never comes back to the page. Only the names, and where each one
counts, are in the settings. Without a password store nothing is saved, unless the user accepts a plain file for this
computer.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import agents, paths

log = logging.getLogger(__name__)
FILE = paths.STATE_DIR / "variables.json"
LONGEST = 20_000
# Windows takes 2560 bytes for one entry, in UTF-16. 600 characters fit even if all of them need four bytes.
PIECE = 600 if os.name == "nt" else LONGEST
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,99}")
USES = ("agents", "terminals")
LOCK = threading.Lock()  # for the file
# These decide which programs start, what gets loaded into them, or where they keep the user's settings.
REFUSED = set(
    "PATH PATHEXT COMSPEC SYSTEMROOT SYSTEMDRIVE WINDIR HOME HOMEDRIVE HOMEPATH USERPROFILE USER USERNAME APPDATA LOCALAPPDATA "
    "PROGRAMDATA PROGRAMFILES TEMP TMP TMPDIR SHELL ENV BASH_ENV ZDOTDIR IFS SHELLOPTS BASHOPTS PROMPT_COMMAND PSMODULEPATH "
    "NODE_OPTIONS NODE_PATH PERL5LIB PERL5OPT RUBYLIB RUBYOPT JAVA_TOOL_OPTIONS _JAVA_OPTIONS JDK_JAVA_OPTIONS "
    "PYTHONPATH PYTHONHOME PYTHONSTARTUP PYTHONINSPECT CLAUDE_CONFIG_DIR CODEX_HOME CURSOR_CONFIG_DIR".split()
)
REFUSED_STARTS = ("LD_", "DYLD_", "STATIONCREW_", "GIT_CONFIG", "BASH_FUNC_")


class VariableError(Exception):
    """Its text is shown to the user, so it never holds a value."""


class NoStore(VariableError):
    pass


# ---------- where the values are ----------


def store() -> Any:
    """The system's password store, or None. Chosen here and not by keyring, whose own choice can be a plain file."""
    import keyring.backends.kwallet
    import keyring.backends.macOS
    import keyring.backends.SecretService
    import keyring.backends.Windows

    kinds = {"win32": [keyring.backends.Windows.WinVaultKeyring], "darwin": [keyring.backends.macOS.Keyring]}
    found = [kind for kind in kinds.get(sys.platform, [keyring.backends.SecretService.Keyring, keyring.backends.kwallet.DBusKeyring]) if kind.viable]
    if not found:
        return None
    chosen = max(found, key=lambda kind: kind.priority)()
    if sys.platform == "win32":
        chosen.persist = "local machine"  # the library's default follows a work account to other computers
    return chosen


def store_name() -> str:
    return {"win32": "Windows Credential Manager", "darwin": "macOS Keychain"}.get(sys.platform, "your desktop’s password store")


def _service(key: str, part: int) -> str:
    # One of its own for each entry: Windows moves entries around when two share a service.
    return f"stationcrew/{key}/{part}"


def _read_file() -> dict[str, str]:
    try:
        return json.loads(paths.read_file(FILE))
    except FileNotFoundError:
        return {}


def _write_file(values: dict[str, str]) -> None:
    if not values:
        FILE.unlink(missing_ok=True)
        return
    FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix="variables.", suffix=".tmp", dir=FILE.parent)  # readable only by this user
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(values, fh)
        os.replace(name, FILE)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def _failed(what: str, exc: Exception) -> VariableError:
    # Only the kind of the error: its text could hold anything.
    log.warning("the password store failed to %s: %s", what, type(exc).__name__)
    return VariableError(f"{store_name()[0].upper()}{store_name()[1:]} didn’t {what} it. Unlock it and try again.")


def _put(name: str, value: str) -> dict[str, Any]:
    """Save a value under a new key. Returns what is needed to find it again."""
    key, chosen = uuid.uuid4().hex, store()
    if not chosen:
        if not agents.load_config().get("variables_file"):
            raise NoStore("This computer has no password store, so nothing was saved.")
        with LOCK:
            _write_file({**_read_file(), key: value})
        return {"key": key, "parts": 0}
    pieces = [value[at : at + PIECE] for at in range(0, len(value), PIECE)]
    place = {"key": key, "parts": len(pieces)}
    try:
        for n, piece in enumerate(pieces):
            chosen.set_password(_service(key, n), name, piece)
        whole = _get(name, place, chosen) == value
    except Exception as exc:
        _drop(name, place, quiet=True)
        raise _failed("save", exc) from None
    if not whole:
        _drop(name, place, quiet=True)
        raise VariableError(f"{store_name()} changed the value, so it wasn’t saved.")
    return place


def _get(name: str, place: dict[str, Any], chosen: Any = None) -> str | None:
    if not place["parts"]:
        with LOCK:
            return _read_file().get(place["key"])
    chosen = chosen or store()
    if not chosen:
        return None
    pieces = [chosen.get_password(_service(place["key"], n), name) for n in range(place["parts"])]
    return None if None in pieces else "".join(pieces)


def _drop(name: str, place: dict[str, Any], quiet: bool = False) -> None:
    """Delete a value. An entry that is gone already is fine; one that can't be deleted is an error."""
    if not place["parts"]:
        with LOCK:
            _write_file({key: value for key, value in _read_file().items() if key != place["key"]})
        return
    try:
        chosen = store()
        if not chosen:
            raise RuntimeError("no store")
        for n in range(place["parts"]):
            try:
                chosen.delete_password(_service(place["key"], n), name)
            except Exception:
                if chosen.get_password(_service(place["key"], n), name) is not None:
                    raise
    except Exception as exc:
        if not quiet:
            raise _failed("delete", exc) from None


# ---------- the list ----------


def _saved(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    return cfg.get("variables") or []


def _find(cfg: dict[str, Any], id: str) -> dict[str, Any]:
    found = next((item for item in _saved(cfg) if item["id"] == id), None)
    if not found:
        raise VariableError("This variable no longer exists.")
    return found


def status() -> dict[str, Any]:
    cfg = agents.load_config()
    shown = [{**{key: item[key] for key in ("id", "name", "everywhere", "places", "uses")}, "file": not item["parts"]} for item in _saved(cfg)]
    found = store() is not None
    return {"store": store_name() if found else "", "file": bool(cfg.get("variables_file")), "path": str(FILE), "variables": sorted(shown, key=lambda item: item["name"].lower())}


def accept_file() -> None:
    with agents.CONFIG_LOCK:
        cfg = agents.load_config()
        cfg["variables_file"] = True
        agents.save_config(cfg)


def _same(a: str, b: str) -> bool:
    return a.upper() == b.upper() if os.name == "nt" else a == b


def _same_place(a: str, b: str) -> bool:
    return os.path.normcase(a) == os.path.normcase(b)


def _check_name(name: str) -> str:
    name = name.strip()
    if not NAME.fullmatch(name):
        raise VariableError("Use only letters, numbers and _ in the name, and don’t start with a number.")
    if name.upper() in REFUSED or name.upper().startswith(REFUSED_STARTS):
        raise VariableError(f"{name} changes how programs start, so it can’t be set here.")
    return name


def _check_value(value: str) -> str:
    value = value.removeprefix("\ufeff")  # an invisible mark at the start of some files, which Windows would drop
    if not value:
        raise VariableError("Enter a value.")
    if len(value) > LONGEST:
        raise VariableError(f"A value can have up to {LONGEST:,} characters.")
    if "\0" in value or any("\ud800" <= sign <= "\udfff" for sign in value):
        raise VariableError("This value has characters that a variable can’t hold.")
    return value


def _check_places(cfg: dict[str, Any], everywhere: bool, places: list[str], had: list[str] = []) -> list[str]:
    if everywhere:
        return []
    if not places:
        raise VariableError("Choose at least one project.")
    for place in places:
        known = agents.find_project(cfg, place[8:]) if place.startswith("project:") else Path(place).is_dir()
        if not known and place not in had:
            raise VariableError("This project no longer exists.")
    return list(dict.fromkeys(places))


def _check_free(cfg: dict[str, Any], name: str, everywhere: bool, places: list[str], id: str = "") -> None:
    """One value for a name in each place. A project may have its own beside the one for everywhere."""
    for item in _saved(cfg):
        if item["id"] == id or not _same(item["name"], name):
            continue
        if (everywhere and item["everywhere"]) or any(_same_place(a, b) for a in places for b in item["places"]):
            raise VariableError("This name already exists there. Replace its value instead.")


def _uses(uses: list[str]) -> list[str]:
    return [use for use in USES if use in uses]


def add(name: str, value: str, everywhere: bool, places: list[str], uses: list[str]) -> str:
    name, value, cfg = _check_name(name), _check_value(value), agents.load_config()
    places = _check_places(cfg, everywhere, places)
    _check_free(cfg, name, everywhere, places)
    # The password store can wait for the user to unlock it, so it is never asked under the lock.
    place = _put(name, value)
    item = {"id": uuid.uuid4().hex[:12], "name": name, "everywhere": everywhere, "places": places, "uses": _uses(uses), **_now(), **place}
    try:
        with agents.CONFIG_LOCK:
            cfg = agents.load_config()
            _check_free(cfg, name, everywhere, places)
            cfg["variables"] = [*_saved(cfg), item]
            agents.save_config(cfg)
    except Exception:
        _drop(name, place, quiet=True)
        raise
    return item["id"]


def _now() -> dict[str, str]:
    return {"saved": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def change(id: str, everywhere: bool, places: list[str], uses: list[str]) -> None:
    with agents.CONFIG_LOCK:
        cfg = agents.load_config()
        item = _find(cfg, id)
        places = _check_places(cfg, everywhere, places, item["places"])
        _check_free(cfg, item["name"], everywhere, places, id)
        item.update(everywhere=everywhere, places=places, uses=_uses(uses))
        agents.save_config(cfg)


def replace(id: str, value: str) -> None:
    value = _check_value(value)
    name = _find(agents.load_config(), id)["name"]
    place = _put(name, value)
    try:
        with agents.CONFIG_LOCK:
            cfg = agents.load_config()
            item = _find(cfg, id)
            old = {key: item[key] for key in ("key", "parts")}
            item.update(**_now(), **place)
            agents.save_config(cfg)
    except Exception:
        _drop(name, place, quiet=True)
        raise
    _drop(name, old)


def remove(id: str) -> None:
    # The value first. If that fails the row stays, so nobody believes it is gone.
    item = _find(agents.load_config(), id)
    _drop(item["name"], item)
    with agents.CONFIG_LOCK:
        cfg = agents.load_config()
        cfg["variables"] = [other for other in _saved(cfg) if other["id"] != id]
        agents.save_config(cfg)


# ---------- projects that change ----------


def moved(cfg: dict[str, Any], old: str, new: str) -> None:
    """A folder became a project, or a project became a folder again. Its chats go along, so its variables do too. The caller saves."""
    for item in _saved(cfg):
        if not any(_same_place(place, old) for place in item["places"]):
            continue
        # The new place can have a value for this name already. That one stays.
        taken = any(other is not item and _same(other["name"], item["name"]) and any(_same_place(place, new) for place in other["places"]) for other in _saved(cfg))
        kept = [place for place in item["places"] if not _same_place(place, old)]
        item["places"] = kept if taken else list(dict.fromkeys([*kept, new]))


def only_for(place: str) -> list[str]:
    """The ids of the variables that no other project has."""
    return [item["id"] for item in _saved(agents.load_config()) if item["places"] and all(_same_place(one, place) for one in item["places"])]
