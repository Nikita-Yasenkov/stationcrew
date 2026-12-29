"""Every installed skill in one catalog, and safe edits to the ones the user owns."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from . import agents
from . import team

FILE_LIMIT = 400
VIEW_LIMIT = 300_000
# The last scan, so opening one skill does not read all of them again.
LAST: dict[str, dict[str, Any]] = {}


class SkillError(Exception):
    """Raised for user-facing skill errors."""


def _plugin_roots(home: Path) -> list[tuple[str, Path]]:
    path = home / ".claude" / "plugins" / "installed_plugins.json"
    try:
        plugins = json.loads(path.read_text(encoding="utf-8"))["plugins"]
    except (OSError, ValueError, KeyError):
        return []
    return [(name.split("@")[0], Path(item["installPath"])) for name, installs in plugins.items() for item in installs]


def _roots() -> list[dict[str, Any]]:
    """Where skills live. Folders that a tool overwrites on update are read-only here."""
    home = Path.home()
    everyone = {"claude", "codex", "cursor"}

    def root(path: Path, group: str, runtimes: set[str], locked: str = "", prefix: str = "") -> dict[str, Any]:
        return {"path": path, "group": group, "runtimes": runtimes, "locked": locked, "prefix": prefix}

    found = [
        root(home / ".claude" / "skills" / "synced", "Synced from claude.ai", {"claude"}, "Synced from claude.ai, so changes made here would be overwritten."),
        root(home / ".cursor" / "skills-cursor", "Built into Cursor", {"cursor"}, "Comes with Cursor, which overwrites it on update."),
        root(home / ".codex" / "skills" / ".system", "Built into Codex", {"codex"}, "Comes with Codex, which overwrites it on update."),
        root(home / ".claude" / "skills", "Yours", {"claude"}),
        # Claude Code does not read this folder itself; it needs a link in .claude/skills.
        root(home / ".agents" / "skills", "Yours", {"codex", "cursor"}),
        root(home / ".cursor" / "skills", "Yours", {"cursor"}),
        root(home / ".codex" / "skills", "Yours", {"codex"}),
    ]
    bases = [(agents.ROOT, "Controller"), (agents.current_project(), "Project")]
    for base, label in bases:
        if base:
            group = f"{label}: {base.name}"
            found.append(root(base / ".claude" / "skills", group, {"claude"}))
            found.append(root(base / ".agents" / "skills", group, {"codex", "cursor"}))
            found.append(root(base / ".cursor" / "skills", group, {"cursor"}))
    found.append(root(agents.ROOT / "skills", f"Controller: {agents.ROOT.name}", everyone))
    for item in agents.load_config().get("skill_dirs", []):
        path = Path(item)
        owner = next((part for part in reversed(path.parts) if part != "skills" and not part.startswith(".")), path.name)
        found.append(root(path, f"Shared folder: {owner}", everyone))
    for name, path in _plugin_roots(home):
        found.append(root(path, f"Plugin: {name}", {"claude"}, f"Part of the {name} plugin, which overwrites it on update.", name))
    return found


def _scan() -> dict[str, dict[str, Any]]:
    """Skills by id. A skill reached through several folders or links appears once."""
    found: dict[str, dict[str, Any]] = {}
    for root in _roots():
        if not root["path"].is_dir():
            continue
        for skill_md in sorted(root["path"].rglob("SKILL.md")):
            if ".trash" in skill_md.parts:
                continue
            try:
                real = skill_md.resolve(strict=True)
                info = agents.parse_skill(skill_md)
            except OSError:
                continue
            key = hashlib.sha1(os.path.normcase(str(real)).encode()).hexdigest()[:12]
            if key in found:
                # A nested root repeats its parent's files; only a separate link adds a tool.
                if root["path"].resolve() not in found[key]["root"].parents:
                    found[key]["runtimes"] |= root["runtimes"]
                continue
            found[key] = {
                "id": key,
                "name": f"{root['prefix']}:{info['name']}" if root["prefix"] else info["name"],
                "description": info["description"],
                "group": root["group"],
                "runtimes": set(root["runtimes"]),
                "locked": root["locked"],
                "file": real,
                "root": root["path"].resolve(),
            }
    LAST.clear()
    LAST.update(found)
    return found


def _public(item: dict[str, Any]) -> dict[str, Any]:
    out = {key: item[key] for key in ("id", "name", "description", "group", "locked")}
    return {**out, "runtimes": sorted(item["runtimes"]), "path": str(item["file"].parent)}


def catalog() -> list[dict[str, Any]]:
    return [_public(item) for item in sorted(_scan().values(), key=lambda item: item["name"].lower())]


def _find(skill_id: str) -> dict[str, Any]:
    item = LAST.get(skill_id)
    if not item or not item["file"].is_file():
        item = _scan().get(skill_id)
    if not item:
        raise SkillError("This skill is no longer installed. Reload the list.")
    return item


def _version(raw: bytes) -> str:
    return hashlib.sha1(raw).hexdigest()


def detail(skill_id: str) -> dict[str, Any]:
    item = _find(skill_id)
    raw = item["file"].read_bytes()
    folder = item["file"].parent
    files = []
    for current, dirs, names in os.walk(folder):
        dirs[:] = sorted(name for name in dirs if name not in {".git", "node_modules", "__pycache__"})
        files += [(Path(current) / name).relative_to(folder).as_posix() for name in sorted(names)]
        if len(files) > FILE_LIMIT:
            break
    item.update((key, value) for key, value in agents.parse_skill(item["file"]).items() if key == "description")
    return {
        **_public(item),
        "text": raw.decode("utf-8-sig", errors="replace").replace("\r\n", "\n"),
        "version": _version(raw),
        "files": [name for name in files if name != "SKILL.md"][:FILE_LIMIT],
    }


def read_file(skill_id: str, name: str) -> dict[str, str]:
    folder = _find(skill_id)["file"].parent
    path = (folder / name).resolve()
    if not path.is_relative_to(folder) or not path.is_file():
        raise SkillError("That file is not part of this skill.")
    raw = path.read_bytes()
    if len(raw) > VIEW_LIMIT or b"\0" in raw[:4096]:
        raise SkillError(f"{name} is not a text file, or is too large to show here.")
    return {"name": name, "text": raw.decode("utf-8", errors="replace")}


def save(skill_id: str, text: str, version: str) -> dict[str, Any]:
    item = _find(skill_id)
    if item["locked"]:
        raise SkillError(item["locked"])
    path = item["file"]
    before = path.read_bytes()
    if _version(before) != version:
        raise SkillError("This file changed on disk after you opened it. Copy your edits, reload the skill, and apply them again.")
    text = text.replace("\r\n", "\n")
    end = text.find("\n---", 3) if text.startswith("---\n") else -1
    header = text[3:end].split("\n") if end != -1 else []
    for field in ("name:", "description:"):
        if not any(line.startswith(field) and line[len(field) :].strip() for line in header):
            raise SkillError(f"The file must start with a --- block that has a {field[:-1]}. Agents use it to find the skill.")
    if b"\r\n" in before:
        text = text.replace("\n", "\r\n")
    raw = text.encode("utf-8")
    if before.startswith(b"\xef\xbb\xbf"):
        raw = b"\xef\xbb\xbf" + raw
    backup = team.STATE_DIR / "skill-backups" / f"{path.parent.name}-{datetime.now():%Y%m%d-%H%M%S-%f}.md"
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(before)
    fd, tmp = tempfile.mkstemp(prefix="SKILL.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
        os.replace(tmp, path)
    except OSError as exc:
        Path(tmp).unlink(missing_ok=True)
        raise SkillError(f"Could not save the skill: {exc}") from exc
    return detail(skill_id)
