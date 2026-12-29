"""Copy Claude Code agent files (.claude/agents/*.md) into this controller's presets."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Any

from . import agents

SIZE_LIMIT = 300_000


def _folders() -> list[tuple[str, Path]]:
    home = Path.home()
    found = [("Yours", home / ".claude" / "agents")]
    for item in agents.list_folders()["folders"]:
        path = Path(item["path"])
        if item["exists"] and path != home:
            found.append((f"Folder {path.name}", path / ".claude" / "agents"))
    return found


def _field(front: str, name: str) -> str:
    """A one-line value, or a list written on the lines below it."""
    match = re.search(rf"^{name}:[ \t]*(.*)((?:\n[ \t]*-[ \t]+.+)*)", front, re.MULTILINE)
    if not match:
        return ""
    items = re.findall(r"-[ \t]+(.+)", match[2]) if not match[1].strip() else [match[1].strip("[] \t")]
    return ", ".join(part.strip().strip("\"'") for item in items for part in item.split(",") if part.strip())


def _shorten(text: str, limit: int = 80) -> str:
    text = " ".join(text.replace("\\n", " ").split())
    first = re.split(r"(?<=[.!?])\s", text)[0].rstrip(".")
    return first if len(first) <= limit else first[: limit - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def _read(path: Path) -> dict[str, Any] | None:
    if path.stat().st_size > SIZE_LIMIT:
        return None
    text = path.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    end = text.find("\n---", 3) if text.startswith("---\n") else -1
    # Notes and READMEs in the folder have no header; Claude Code skips them too.
    if end == -1:
        return None
    front, body = text[3:end], text[end + 4 :].strip()
    description = agents.parse_skill(path)["description"] if _field(front, "description") else ""
    if not body or not description:
        return None
    name = re.sub(r"[^a-z0-9_-]+", "-", (_field(front, "name") or path.stem).lower())
    name = re.sub(r"^[^a-z]+", "", name)[:24].strip("-_")
    model = _field(front, "model")
    limits = [
        f"{label}: {value}."
        for label, value in (
            ("Use only these tools", _field(front, "tools")),
            ("Never use these tools", _field(front, "disallowedTools")),
        )
        if value
    ]
    return {
        "name": name or "agent",
        "role": _shorten(description),
        "model": model if agents.MODEL_RE.match(model) and model != "inherit" else "",
        "instructions": "\n\n".join([*limits, body]),
        "limited": bool(limits),
    }


def _scan() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for group, folder in _folders():
        if not folder.is_dir():
            continue
        for path in sorted(folder.rglob("*.md")):
            try:
                item = _read(path)
                real = os.path.normcase(str(path.resolve()))
            except OSError:
                continue
            key = hashlib.sha1(real.encode()).hexdigest()[:12]
            if item and key not in out:
                out[key] = {**item, "id": key, "group": group, "path": str(path)}
    return out


def catalog() -> list[dict[str, Any]]:
    taken = agents.agent_configs()
    return [
        {**{key: value for key, value in item.items() if key != "instructions"}, "exists": item["name"] in taken}
        for item in _scan().values()
    ]


def import_agents(ids: list[str]) -> dict[str, Any]:
    """Each file is copied once. Later edits to the file do not change the preset."""
    found, added, failed = _scan(), [], []
    for key in dict.fromkeys(ids):
        item = found.get(key)
        if not item:
            failed.append("One file is no longer there.")
            continue
        try:
            if item["name"] in agents.agent_configs():
                raise agents.AgentError("an agent with this name already exists")
            # Off, because agents that edit files must not share a folder at the same time.
            agents.create_agent(item["name"], "claude", item["role"], item["instructions"], model=item["model"], parallel=False)
            added.append(item["name"])
        except agents.AgentError as exc:
            failed.append(f"{item['name']}: {exc}")
    return {"added": added, "failed": failed}
