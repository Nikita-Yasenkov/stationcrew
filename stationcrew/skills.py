"""Every installed skill in one catalog, safe edits to the ones the user owns, and moving them between projects."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import tempfile
import threading
import tomllib
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from . import agents
from . import explorer
from . import programs
from . import team

# Skills that come with stationcrew. No provider looks here, so each is only used where the user copies it to.
BUNDLED = Path(__file__).with_name("bundled")
EVERYONE = {"claude", "codex", "cursor"}
FILE_LIMIT = 400
VIEW_LIMIT = 300_000
# The last scan, so opening one skill does not read all of them again.
LAST: dict[str, dict[str, Any]] = {}
PLAIN_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
LOCK = threading.Lock()
# How to take back a move or a copy, by the skill's id in its new place.
PLACED: dict[str, dict[str, Any]] = {}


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

    def root(path: Path, group: str, runtimes: set[str], locked: str = "", prefix: str = "", base: Path = home) -> dict[str, Any]:
        return {"path": path, "group": group, "runtimes": runtimes, "locked": locked, "prefix": prefix, "base": base}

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
    for base, group in [(agents.ROOT, f"Controller: {agents.ROOT.name}"), *((Path(path), f"Project: {name}") for path, name in _projects())]:
        found.append(root(base / ".claude" / "skills", group, {"claude"}, base=base))
        found.append(root(base / ".agents" / "skills", group, {"codex", "cursor"}, base=base))
        found.append(root(base / ".cursor" / "skills", group, {"cursor"}, base=base))
    found.append(root(agents.ROOT / "skills", f"Controller: {agents.ROOT.name}", EVERYONE, base=agents.ROOT))
    for item in agents.load_config().get("skill_dirs", []):
        path = Path(item)
        owner = next((part for part in reversed(path.parts) if part != "skills" and not part.startswith(".")), path.name)
        found.append(root(path, f"Shared folder: {owner}", EVERYONE, base=path))
    found.append(root(BUNDLED, "Comes with stationcrew", set(), "Copy it to a project, or to all of them, to use it and change it.", base=BUNDLED))
    for name, path in _plugin_roots(home):
        found.append(root(path, f"Plugin: {name}", {"claude"}, f"Part of the {name} plugin, which overwrites it on update.", name, path))
    return found


def _projects() -> list[tuple[str, str]]:
    """The folders the user works in, with their names."""
    paths = [item["path"] for item in agents.list_folders()["folders"] if item["exists"]]
    return list(zip(paths, agents.folder_names(paths)))


def _key(skill_md: Path) -> str:
    return hashlib.sha1(os.path.normcase(str(skill_md)).encode()).hexdigest()[:12]


def _scan() -> dict[str, dict[str, Any]]:
    """Skills by id. A skill reached through several folders or links appears once."""
    found: dict[str, dict[str, Any]] = {}
    for root in _roots():
        if not root["path"].is_dir():
            continue
        for folder in agents.skill_folders(root["path"]):
            skill_md = folder / "SKILL.md"
            try:
                real = skill_md.resolve(strict=True)
                info = agents.parse_skill(skill_md)
            except OSError:
                continue
            key = _key(real)
            if key in found:
                # A nested root repeats its parent's files; only a separate link adds a tool.
                if root["path"].resolve() not in found[key]["root"].parents:
                    found[key]["runtimes"] |= root["runtimes"]
                    found[key]["at"].append((root, folder))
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
                "at": [(root, folder)],
            }
    for item in found.values():
        item["stays"] = _stays(item)
    LAST.clear()
    LAST.update(found)
    return found


def _public(item: dict[str, Any]) -> dict[str, Any]:
    out = {key: item[key] for key in ("id", "name", "description", "group", "locked", "stays")}
    return {**out, "runtimes": sorted(item["runtimes"]), "path": str(item["file"].parent)}


def catalog() -> list[dict[str, Any]]:
    return [_public(item) for item in sorted(_scan().values(), key=lambda item: item["name"].lower())]


# --- the list at / ------------------------------------------------------------
#
# Agents are told only about the skills in agents.list_skills. What follows, a provider tells them by itself.


def _read(path: Path) -> dict[str, Any]:
    """A provider's settings file, or nothing if it isn't there or is broken."""
    try:
        text = path.read_text(encoding="utf-8-sig")
        data = tomllib.loads(text) if path.suffix == ".toml" else json.loads(text)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _newest(folders: Iterable[Path]) -> list[tuple[str, Path]]:
    """Of each plugin in a cache (its name, the version that came last). Earlier ones can stay there for a while."""
    last: dict[Path, Path] = {}
    for path in sorted((path for path in folders if path.is_dir()), key=lambda path: path.stat().st_mtime):
        last[path.parent] = path
    return sorted((folder.name, path) for folder, path in last.items())


def _claude_plugins(project: str | None) -> list[tuple[str, Path]]:
    """Those switched on: (name, folder). A project's own settings count more than the user's."""
    base, on = Path.home() / ".claude", {}
    for path in (base / "settings.json", *(Path(project) / ".claude" / name for name in ("settings.json", "settings.local.json") if project)):
        on.update(_read(path).get("enabledPlugins") or {})
    installed = _read(base / "plugins" / "installed_plugins.json").get("plugins") or {}
    found = [(key.split("@")[0], Path(item["installPath"])) for key, installs in installed.items() if on.get(key) for item in installs]
    # Those of the user's claude.ai account are on unless switched off.
    return found + [(path.name, path) for path in sorted((base / "plugins" / "synced").glob("*/*")) if path.is_dir() and on.get(f"{path.name}@synced", True)]


def _plugin_skills(name: str, plugin: Path, tool: str) -> list[tuple[str, Path]]:
    """What a plugin offers: (the name it gives itself, file). Its skills are in skills/ and the folders it names, one level down."""
    about = _read(plugin / tool / "plugin.json")
    named = about.get("skills") or []
    more = [plugin / str(path) for path in ([named] if isinstance(named, str) else named)]
    found = [path for folder in (plugin / "skills", *more) for path in (folder / "SKILL.md", *sorted(folder.glob("*/SKILL.md")))]
    if not more and not (plugin / "skills").is_dir():
        found = [plugin / "SKILL.md"]  # the plugin is one skill
    if tool == ".claude-plugin":
        found += sorted((plugin / "commands").glob("*.md"))
    return [(about.get("name") or name, path) for path in found if path.is_file()]


def _brought(runtime: str | None, project: str | None) -> list[tuple[str, Path]]:
    """The skills a provider knows besides those in agents.list_skills: (plugin or nothing, file)."""
    home = Path.home()
    if runtime == "claude":
        return [item for plugin in _claude_plugins(project) for item in _plugin_skills(*plugin, ".claude-plugin")]
    if runtime == "codex":
        plugins = _read(home / ".codex" / "config.toml").get("plugins") or {}
        on = [key.partition("@") for key, item in plugins.items() if isinstance(item, dict) and item.get("enabled", True)]
        cached = _newest(path for name, _, market in on for path in (home / ".codex" / "plugins" / "cache" / market / name).glob("*"))
        own = [("", path / "SKILL.md") for path in agents.skill_folders(home / ".codex" / "skills")]
        return own + [item for plugin in cached for item in _plugin_skills(*plugin, ".codex-plugin")]
    if runtime == "cursor":
        # Cursor also reads what is there for Claude Code, and doesn't put a plugin's name before its skills.
        plugins = home / ".cursor" / "plugins"
        own = [item for plugin in [*_newest(plugins.glob("cache/*/*/*")), *((path.name, path) for path in sorted(plugins.glob("local/*")))] for item in _plugin_skills(*plugin, ".cursor-plugin")]
        theirs = [item for plugin in _claude_plugins(project) for item in _plugin_skills(*plugin, ".claude-plugin") if item[1].name == "SKILL.md"]
        folders = [path for base in (home, *([Path(project)] if project else [])) for path in agents.skill_folders(base / ".claude" / "skills")]
        return [("", path / "SKILL.md") for path in folders] + [("", path) for _, path in own + theirs]
    return []


def offered(runtime: str | None = None, project: str | None = None, further: list[str] | None = None) -> list[dict[str, str]]:
    """Every skill the provider can use: first those of the user and the project, then those it brings along."""
    found = agents.list_skills(runtime, project, further)
    names, same = {item["name"] for item in found}, {(item["name"], item["description"]) for item in found}
    more = []
    for plugin, path in _brought(runtime, project):
        try:
            info = agents.parse_skill(path)
        except OSError:
            continue
        own = info["name"] if path.name == "SKILL.md" else path.stem
        name = f"{plugin}:{own}" if plugin else own
        # claude.ai can send a skill twice, by itself and as a plugin.
        if name in names or (own, info["description"]) in same:
            continue
        names.add(name)
        more.append({**info, "name": name})
    return found + sorted(more, key=lambda item: item["name"].lower())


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


# --- moving and copying ------------------------------------------------------
#
# In its new place a skill is found by the tools that found it before. Its files are there once; if Claude Code
# needs it besides others, it gets a link in .claude/skills, as the skills installer makes them.


def _is_link(path: Path) -> bool:
    try:
        os.readlink(path)  # Also reads Windows junctions, which is_symlink() doesn't count.
    except (OSError, ValueError):
        return False
    return True


def _direct(place: Path, folder: Path) -> bool:
    """Whether the skill's own files are in this place, not a link to them."""
    return place.parent.resolve() / place.name == folder


def _stays(item: dict[str, Any]) -> str:
    """Why a skill can't be moved away, or nothing when it can."""
    folder = item["file"].parent
    locked = next((root["locked"] for root, _ in item["at"] if root["locked"]), "")
    if locked:
        return locked
    own = next((root for root, place in item["at"] if _direct(place, folder) and place != root["path"]), None)
    if not own or item["file"].name != "SKILL.md":
        return f"Its files are in {folder}, outside the folders where agents look for skills."
    for root, place in item["at"]:
        if not _direct(place, folder) and (root["base"] != own["base"] or not _is_link(place)):
            return f"{root['path']} has a link to it, which would stop working."
    return ""


def _folder_name(item: dict[str, Any]) -> str:
    """What to call the folder. A plugin can be one skill, and its own folder is then named after a version."""
    folder, name = item["file"].parent, item["name"].rsplit(":", 1)[-1]
    return name if folder == item["root"] and PLAIN_NAME.fullmatch(name) else folder.name


def _has(base: Path, name: str) -> bool:
    return any(os.path.lexists(base / tool / "skills" / name) for tool in (".agents", ".claude", ".cursor", ".codex"))


def places(skill_id: str) -> list[dict[str, Any]]:
    """Where a skill can go: to all projects, which is the user's own folder and has no path here, or to one of them."""
    item = _find(skill_id)
    name, home, here = _folder_name(item), Path.home(), {root["base"] for root, _ in item["at"]}
    bases = [("", "", home), *((path, label, Path(path)) for path, label in _projects() if Path(path) != home)]
    return [{"path": path, "name": label, "taken": base in here or _has(base, name)} for path, label, base in bases]


def _link(folder: Path, link: Path) -> bool:
    """False if the link isn't needed, because .claude/skills as a whole already leads to the skill."""
    link.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(link):
        return False
    try:
        where = os.path.relpath(folder.resolve(), link.parent.resolve())  # still right after the project is moved or cloned
    except ValueError:  # on another drive
        where = str(folder)
    try:
        os.symlink(where, link, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        import _winapi

        _winapi.CreateJunction(str(folder.resolve()), str(link))  # Without Developer Mode, Windows allows only these.
    return True


def _carry(source: Path, target: Path, keep: bool) -> None:
    """Move a skill's folder, or copy it if the original is to be kept."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if not keep:
            explorer._movable(source)
            try:
                os.rename(source, target)
                return
            except OSError as exc:
                if exc.errno != 18 and getattr(exc, "winerror", 0) != 17:  # 18, 17: it is on another drive
                    raise
        explorer._make_copy(source, target)
    except OSError as exc:  # shutil.Error is one too, with a list of what failed
        raise SkillError(f"Can’t {'copy' if keep else 'move'} {source.name}: {exc.strerror or 'some of its files can’t be read'}") from exc
    if not keep:
        try:
            programs.trash(source)
        except programs.ProgramError:
            explorer._remove(target)
            raise


def place(skill_id: str, to: str, keep: bool) -> dict[str, str]:
    """Move or copy a skill to one of the user's folders, or to all projects. Nothing that is there is ever replaced."""
    with LOCK:
        item = _scan().get(skill_id)
        if not item:
            raise SkillError("This skill is no longer installed. Reload the list.")
        base, source, name, tools = Path(agents.known_folder(to) or Path.home()), item["file"].parent, _folder_name(item), item["runtimes"] or EVERYONE
        if item["file"].name != "SKILL.md":
            raise SkillError(f"Its SKILL.md is a link to {item['file']}, so it can’t be moved or copied here.")
        if item["stays"] and not keep:
            raise SkillError(f"This skill can only be copied. {item['stays']}")
        if not base.is_dir():
            raise SkillError(f"The folder is missing: {base}")
        if _has(base, name):
            raise SkillError(f"There is already a skill called {name} in {base}.")
        if base.resolve().is_relative_to(source):
            raise SkillError(f"{base.name} is inside this skill’s own folder.")
        spot = ".claude" if tools == {"claude"} else ".cursor" if tools == {"cursor"} else ".agents"
        target, link = base / spot / "skills" / name, base / ".claude" / "skills" / name
        old = [] if keep else list(dict.fromkeys(path for _, path in item["at"] if _is_link(path)))
        _carry(source, target, keep)
        try:
            made = [link] if "claude" in tools and link != target and _link(target, link) else []
        except OSError as exc:
            explorer._remove(target) if keep else _carry(target, source, False)
            raise SkillError(f"Can’t make the link that Claude Code needs in {link.parent}: {exc.strerror or exc}") from exc
        for path in old:
            with contextlib.suppress(OSError):  # A link that leads nowhere does no harm.
                os.unlink(path)
        new = _key(target.resolve() / "SKILL.md")
        PLACED[new] = {"from": source, "to": target, "keep": keep, "made": made, "old": old}
        _scan()
        return {"id": new}


def back(skill_id: str) -> dict[str, str]:
    """Take back a move, or put a copy into the trash."""
    with LOCK:
        was = PLACED.get(skill_id)
        if not was or not was["to"].is_dir():
            raise SkillError("This can’t be undone any more.")
        source, target = was["from"], was["to"]
        if was["keep"]:
            programs.trash(target)
        elif os.path.lexists(source):
            raise SkillError(f"There is a new {source.name} in {source.parent}, so this can’t be undone.")
        else:
            _carry(target, source, False)
        del PLACED[skill_id]
        try:
            for link in was["made"]:
                if _is_link(link):
                    os.unlink(link)
            for link in was["old"]:
                _link(source, link)
        except OSError as exc:
            raise SkillError(f"The skill is back, but not its link for Claude Code: {exc.strerror or exc}") from exc
        finally:
            _scan()
        return {"id": _key(source / "SKILL.md")}
