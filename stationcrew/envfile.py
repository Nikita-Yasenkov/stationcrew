"""Brings values from a project's `.env` file into the password store.

A file is only read when the user picks it, and never changed. The page gets the names and what would happen to them,
but no value.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import agents, files, variables

LARGEST = 1_000_000
EXAMPLES = (".example", ".sample", ".template", ".dist")  # made to be copied, with nothing real in them
ENTRY = re.compile(r"[ \t]*(?:export[ \t]+)?([^\s=#'\"`]+)[ \t]*=[ \t]*")
QUOTED = {"'": re.compile(r"'([^']*)'"), "`": re.compile(r"`([^`]*)`"), '"': re.compile(r'"((?:[^"\\]|\\.)*)"', re.DOTALL)}
END = re.compile(r"[ \t]*(?:#[^\n]*)?(?:\n|\Z)")
ESCAPES = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}
SECRET = re.compile(r"KEY|SECRET|TOKEN|PASS|PWD|AUTH|CREDENTIAL|PRIVATE|SALT|DSN", re.IGNORECASE)
# Words, numbers, paths, and addresses without a sign-in. Blanking those would put holes in ordinary sentences.
PLAIN = re.compile(r"[A-Za-z]{1,20}|[\d.,:-]{1,20}|https?://[\w.-]+(?::\d+)?/?|(?:\.{1,2}|~|[A-Za-z]:|/(?:home|Users|var|opt|etc|tmp|usr|srv|mnt))[/\\][\w./\\ -]*")


def parse(text: str) -> tuple[dict[str, str], list[int]]:
    """The values by name, and the numbers of the lines that can't be read. If a name is there twice, the last one counts."""
    text, found, wrong, at, broken = text.replace("\r\n", "\n"), {}, [], 0, False
    while at < len(text):
        stop = text.find("\n", at) + 1 or len(text)
        line = text[at:stop].strip()
        if not line or line.startswith("#"):
            at, broken = stop, False
            continue
        entry = ENTRY.match(text, at, stop)
        # The last line of a key that was pasted without quotes ends with = too. It must not pass for a name.
        if entry and broken and not text[entry.end() - 1 : stop].strip(" \t\n="):
            entry = None
        if entry and (quote := text[entry.end() : entry.end() + 1]) in QUOTED:
            value = QUOTED[quote].match(text, entry.end())
            end = value and END.match(text, value.end())
            if end:
                inner = value[1]
                found.pop(entry[1], None)
                found[entry[1]] = re.sub(r"\\(.)", lambda sign: ESCAPES.get(sign[1], sign[0]), inner, flags=re.DOTALL) if quote == '"' else inner
                at, broken = max(end.end(), value.end()), False
                continue
            entry = None
        if entry:
            found.pop(entry[1], None)
            # A # starts a comment only after a space, so colors such as #fff stay whole.
            found[entry[1]] = re.split(r"\s#", text[entry.end() - 1 : stop].removeprefix("="), maxsplit=1)[0].strip()
        else:
            wrong.append(text.count("\n", 0, at) + 1)
        at, broken = stop, not entry
    return found, wrong


def _folders(place: str) -> list[dict[str, Any]]:
    if not place.startswith("project:"):
        return [{"path": str(files.folder(place)), "name": ""}]
    project = next((item for item in agents.list_projects() if item["id"] == place[8:]), None)
    if not project:
        raise variables.VariableError("This project no longer exists.")
    several = len(project["folders"]) > 1
    return [{"path": item["path"], "name": item["name"] if several else ""} for item in project["folders"] if item["exists"]]


def listed(place: str) -> list[dict[str, str]]:
    """The `.env` files at the top of a project's folders. Only their names, nothing is read."""
    found = []
    for folder in _folders(place):
        base = Path(folder["path"]).resolve()
        for path in sorted(base.glob(".env*")):
            if re.fullmatch(r"\.env(\..+)?", path.name) and not path.name.lower().endswith(EXAMPLES) and path.is_file() and path.resolve().is_relative_to(base):
                found.append({"path": str(path), "name": f"{folder['name']}/{path.name}" if folder["name"] else path.name})
    return found


def _read(place: str, path: str) -> tuple[dict[str, str], list[int]]:
    if not any(item["path"] == path for item in listed(place)):
        raise variables.VariableError("This file is no longer there.")
    try:
        with open(path, "rb") as fh:
            raw = fh.read(LARGEST + 1)
    except OSError:
        raise variables.VariableError("This file can’t be opened.") from None
    if len(raw) > LARGEST:
        raise variables.VariableError("This file is too large for a list of variables.")
    text = files._decode(raw)[0]
    if "\0" in text or "\ufffd" in text:
        raise variables.VariableError("This file isn’t plain text.")
    return parse(text)


def _hidden(name: str, value: str) -> bool:
    return bool(SECRET.search(name)) or not PLAIN.fullmatch(value)


def _own(place: str, name: str) -> dict[str, Any] | None:
    """What is saved for this name in this very place."""
    return next((item for item in variables._saved(agents.load_config()) if variables._same(item["name"], name) and any(variables._same_place(one, place) for one in item["places"])), None)


def look(place: str, path: str) -> dict[str, Any]:
    """The names in a file and what can be done with each. No value and no part of one."""
    found, wrong = _read(place, path)
    names = []
    for name, value in found.items():
        why = ""
        try:
            variables._check_name(name)
            if value:
                variables._check_value(value)
        except variables.VariableError as exc:
            why = str(exc)
        state = "refused" if why else "empty" if not value else "saved" if _own(place, name) else "new"
        names.append({"name": name, "state": state, "why": why, "hide": _hidden(name, value), "refers": bool(re.search(r"\$\{?[A-Za-z_]", value))})
    return {"names": names, "wrong": wrong}


def bring(place: str, path: str, names: list[str], uses: list[str]) -> dict[str, Any]:
    """Save the chosen names for this project. One that fails doesn't stop the others."""
    found, _ = _read(place, path)
    saved, failed = [], []
    for name in dict.fromkeys(names):
        try:
            if name not in found:
                raise variables.VariableError("It’s no longer in the file.")
            _save(place, name, found[name], uses)
            saved.append(name)
        except variables.VariableError as exc:
            failed.append({"name": name, "why": str(exc)})
    return {"saved": saved, "failed": failed}


def _save(place: str, name: str, value: str, uses: list[str]) -> None:
    had = _own(place, name)
    if had and len(had["places"]) == 1:
        variables.replace(had["id"], value)
        return
    if had:  # other projects share this one, and theirs must stay as it is
        variables._check_value(value)
        rest = [one for one in had["places"] if not variables._same_place(one, place)]
        variables.change(had["id"], False, rest, had["uses"], had["hide"])
    try:
        variables.add(name, value, False, [place], uses, _hidden(name, value))
    except Exception:
        if had:
            variables.change(had["id"], False, had["places"], had["uses"], had["hide"])
        raise
