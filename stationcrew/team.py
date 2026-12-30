"""Shared team files for stationcrew."""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .blanks import blank
from .paths import CONFIG_PATH, ROOT, STATE_DIR, read_file

TIMELINE_PATH = STATE_DIR / "timeline.jsonl"
TEAM_LOCK = threading.Lock()
TEAM_FOLDER = ".stationcrew"
OLD_TEAM_FOLDER = ".local-agents"
MOVED_NOTE = "MOVED.txt"
FOLDER_LOCK = threading.Lock()
STATUS_RE = re.compile(r"(?im)^STATUS\s*:\s*(fix_requested|fix_done|passed|blocked)\b")
SAFE_NAME_RE = re.compile(r"[^a-z0-9_-]+")
MEMORY_LIMIT = 4000


def now_stamp() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%H:%M:%S")


def current_project() -> Path | None:
    if not CONFIG_PATH.exists():
        return None
    try:
        raw = json.loads(read_file(CONFIG_PATH)).get("project")
    except (OSError, json.JSONDecodeError):
        return None
    if not raw:
        return None
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = ROOT / path
    return path.resolve()


def team_root(project: str | Path | None = None) -> Path:
    project = Path(project) if project else current_project()
    root = project if project and project.is_dir() else ROOT
    path, old = root / TEAM_FOLDER, root / OLD_TEAM_FOLDER
    with FOLDER_LOCK:
        if path.is_dir():
            return path
        moved = old.is_dir()
        if moved:
            try:
                old.rename(path)
            except OSError:
                # Windows refuses while a file inside is open. Keep using it and try again next time.
                return old
        else:
            path.mkdir(parents=True, exist_ok=True)
        # Memory and task files are private until the user removes this file to share them.
        ignore = path / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")
        if moved:
            (path / MOVED_NOTE).write_text(f"This folder used to be called {OLD_TEAM_FOLDER}.\n", encoding="utf-8")
    return path


def was_moved(project: str | Path | None = None) -> bool:
    """Older chats still mention the old folder name, so agents need to be told."""
    return (team_root(project) / MOVED_NOTE).exists()


def _safe_part(value: str, fallback: str) -> str:
    cleaned = SAFE_NAME_RE.sub("-", (value or "").strip().lower()).strip("-")
    return cleaned or fallback


def memory_path(project: str | Path | None = None, group: str = "") -> Path:
    """The memory of a folder, or that of a named project, which is saved on this computer only."""
    if group:
        return STATE_DIR / "projects" / _safe_part(group, "project") / "MEMORY.md"
    return team_root(project) / "MEMORY.md"


def peek_memory(folder: str | Path) -> str:
    """Read the memory of a folder without making a team folder in it."""
    has = any((Path(folder) / name / "MEMORY.md").exists() for name in (TEAM_FOLDER, OLD_TEAM_FOLDER))
    return read_memory(folder) if has else ""


def read_memory(project: str | Path | None = None, group: str = "") -> str:
    path = memory_path(project, group)
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8")[:MEMORY_LIMIT].strip()


def whole_memory(project: str | Path | None = None, group: str = "") -> str:
    """All of it, for editing. Agents only get the start, but saving must not lose the rest."""
    path = memory_path(project, group)
    return path.read_text(encoding="utf-8").strip() if path.exists() else ""


def write_memory(text: str, project: str | Path | None = None, group: str = "") -> str:
    cleaned = (text or "").strip()
    path = memory_path(project, group)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(cleaned + ("\n" if cleaned else ""), encoding="utf-8")
    append_timeline("memory", None, "MEMORY.md updated")
    return cleaned


def artifact_path(agent: str, task: str = "current", project: str | Path | None = None) -> Path:
    return team_root(project) / "artifacts" / _safe_part(agent, "agent") / _safe_part(task, "current")


def artifact_dir(agent: str, task: str = "current", project: str | Path | None = None) -> Path:
    path = artifact_path(agent, task, project)
    path.mkdir(parents=True, exist_ok=True)
    return path


def handover_path(agent: str) -> Path:
    return artifact_path(agent, "handover") / "HANDOVER.md"


def write_handover(agent: str, text: str) -> Path:
    path = handover_path(agent)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = (text or "").strip() or f"{agent} had no last reply."
    path.write_text(f"# Handover for {agent}\n\n{body}\n", encoding="utf-8")
    append_timeline("handover", agent, f"HANDOVER written for {agent}")
    return path


def read_handover(agent: str) -> str:
    path = handover_path(agent)
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8")


def append_timeline(kind: str, agent: str | None, text: str, at: str | None = None) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    event = {
        "at": at or now_stamp(),
        "kind": kind,
        "agent": agent,
        "text": (text or "").strip(),
    }
    with TEAM_LOCK:
        with TIMELINE_PATH.open("a", encoding="utf-8") as fh:
            fh.write(blank(json.dumps(event, ensure_ascii=False)) + "\n")


def forget_agents(names: set[str]) -> None:
    """Remove what these agents said from the shared timeline."""
    with TEAM_LOCK:
        if not names or not TIMELINE_PATH.exists():
            return
        kept = []
        for line in TIMELINE_PATH.read_text(encoding="utf-8").split("\n"):
            try:
                if json.loads(line).get("agent") in names:
                    continue
            except (ValueError, AttributeError):
                pass  # Not ours to judge.
            kept.append(line)
        tmp = TIMELINE_PATH.with_suffix(".tmp")
        tmp.write_text("\n".join(kept), encoding="utf-8")
        os.replace(tmp, TIMELINE_PATH)


def read_timeline(limit: int = 200) -> list[dict[str, Any]]:
    if not TIMELINE_PATH.exists():
        return []
    events: list[dict[str, Any]] = []
    for line in TIMELINE_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict) and item.get("text"):
            events.append(item)
    return events[-limit:]


def thread_messages(limit: int = 200) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    for event in read_timeline(limit):
        kind = str(event.get("kind") or "")
        agent = str(event.get("agent") or "")
        text = str(event.get("text") or "")
        at = str(event.get("at") or "")
        if kind == "user":
            messages.append({"role": "user", "who": "you", "text": text, "at": at})
        elif kind == "reply":
            messages.append({"role": "assistant", "who": agent or "agent", "text": text, "at": at})
        else:
            messages.append({"role": "system", "who": agent or "team", "text": text, "at": at})
    return messages


def record_log_line(agent: str, line: str) -> None:
    text = line
    stamp = None
    if line.startswith("[") and "] " in line:
        stamp, text = line[1:].split("] ", 1)
    kind = None
    if text.startswith("YOU: "):
        kind = "user"
        text = text[5:]
        marker = "User message:"
        if marker in text:
            text = text.split(marker, 1)[1].strip()
    elif text.startswith(f"{agent}: "):
        kind = "reply"
        text = text[len(agent) + 2 :]
    elif text.startswith("CREATE "):
        kind = "create"
    elif text.startswith("HANDOFF "):
        kind = "handoff"
    elif text.startswith("RESULT "):
        kind = "result"
    elif text.startswith("LOOP "):
        kind = "loop"
    elif text.startswith("ERROR:"):
        kind = "error"
    elif text.startswith("CYCLE "):
        kind = "cycle"
    elif text.startswith("INTERRUPT "):
        kind = "interrupt"
    if kind:
        append_timeline(kind, agent, text, at=stamp)


def parse_child_status(text: str) -> str | None:
    if not text:
        return None
    matches = STATUS_RE.findall(text)
    return matches[-1].lower() if matches else None


def _live_named(roster: dict[str, dict[str, Any]], name: str) -> bool:
    agent = roster.get(name)
    return bool(agent) and not agent.get("killed")


def _live_by_role(roster: dict[str, dict[str, Any]], needle: str, exclude: str) -> str | None:
    for name, agent in roster.items():
        if name == exclude or agent.get("killed"):
            continue
        role = str(agent.get("role") or "").lower()
        if needle in role or name == needle:
            return name
    return None


def next_cycle_target(
    from_name: str,
    status: str | None,
    roster: dict[str, dict[str, Any]],
) -> str | None:
    if status == "fix_requested" and (
        from_name == "tester" or "tester" in str((roster.get(from_name) or {}).get("role") or "").lower()
    ):
        if _live_named(roster, "implementer"):
            return "implementer"
        return _live_by_role(roster, "implementer", from_name)
    if status == "fix_done" and (
        from_name == "implementer"
        or "implementer" in str((roster.get(from_name) or {}).get("role") or "").lower()
    ):
        if _live_named(roster, "tester"):
            return "tester"
        return _live_by_role(roster, "tester", from_name)
    return None
