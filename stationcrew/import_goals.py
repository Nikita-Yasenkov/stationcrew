"""Import finished goals from the original UI's timeline as chats. Safe to run again: it skips goals it already imported."""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import agents
from . import chats
from . import commands
from . import team

# Checks of the controller itself, not real work. They go to Archived.
TEST_GOAL = re.compile(r"^(protocol test|question only\. do not|concurrent loop check)", re.I)


def dated_events() -> list[dict[str, Any]]:
    """The timeline stores only clock times. Work back from the file's last write to add dates."""
    path = team.TIMELINE_PATH
    if not path.exists():
        return []
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line.strip()]
    day = datetime.fromtimestamp(path.stat().st_mtime).date()
    later = None
    for event in reversed(events):
        clock = datetime.strptime(event["at"], "%H:%M:%S").time()
        # Entries can be a few seconds out of order, so only a big jump means a new day.
        if later and datetime.combine(day, clock) - datetime.combine(day, later) > timedelta(hours=1):
            day -= timedelta(days=1)
        later = clock
        event["iso"] = datetime.combine(day, clock).astimezone(timezone.utc).isoformat()
    return events


def build_goals(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    goals: list[dict[str, Any]] = []
    running: dict[str, dict[str, Any]] = {}
    for event in events:
        who, kind, text, at = event.get("agent"), event["kind"], event["text"], event["iso"]
        if kind == "loop" and text.startswith("LOOP started: "):
            goal = text[len("LOOP started: ") :].strip()
            old = running.pop(who, None)
            if old:
                old["ended"] = True
            running[who] = {"key": f"{who}|{at}", "who": who, "goal": goal, "messages": [("user", "you", goal, at)], "reply": "", "ended": False}
            goals.append(running[who])
            continue
        goal = running.get(who)
        if not goal:
            continue
        add = goal["messages"].append
        ending = re.match(r"LOOP (done|ask|stopped): ([\s\S]*)", text) if kind == "loop" else None
        handoff = re.match(r"HANDOFF (?!from )([\w-]+): ([\s\S]*)", text) if kind == "handoff" else None
        result = re.match(r"RESULT from ([\w-]+): ([\s\S]*)", text) if kind == "result" else None
        interrupt = re.match(r"INTERRUPT from user: ([\s\S]*)", text) if kind == "interrupt" else None
        if ending:
            status, short = ending.groups()
            if status == "stopped":
                add(("stopped", "controller", short, at))
            else:
                # The timeline kept only the first line of an answer. The reply itself has all of it.
                full = commands.parse_chat_reply(goal["reply"])
                body = full["text"] if full and full["kind"] == status else short
                add(("reply" if status == "done" else "ask", "master", body, at))
            goal["ended"] = True
            running.pop(who)
        elif handoff:
            add(("handoff", handoff[1], handoff[2], at))
        elif result:
            add(("result", result[1], re.sub(r"^RESULT:\s*", "", result[2]), at))
        elif interrupt:
            add(("user", "you", interrupt[1], at))
        elif kind == "reply":
            goal["reply"] = text
    active = {loop["orchestrator"] for loop in agents.active_loops()}
    for who, goal in running.items():
        goal["ended"] = who not in active
    return goals


def turn_folders(orchestrator: str) -> list[tuple[str, str]]:
    """(clock, folder) of each turn. The log has the time and the raw stream has the folder, in the same order."""
    log, raw = agents.log_path(orchestrator), agents.raw_path(orchestrator)
    if not log.exists() or not raw.exists():
        return []
    clocks = re.findall(r"^\[([\d:]{8})\] session ", log.read_text(encoding="utf-8"), re.M)
    folders = []
    for line in raw.read_text(encoding="utf-8").split("\n"):
        if '"subtype":"init"' in line.replace(" ", ""):
            folders.append(json.loads(line).get("cwd") or "")
    return list(zip(clocks, folders)) if len(clocks) == len(folders) else []


def folder_at(orchestrator: str, clock: str) -> str | None:
    """The folder of the goal's first turn. A goal that never got a turn uses the one before it."""
    turns = turn_folders(orchestrator)
    later = [folder for at, folder in turns if at >= clock]
    earlier = [folder for at, folder in turns if at < clock]
    folder = later[0] if later else earlier[-1] if earlier else None
    if folder and agents.is_managed_workspace(Path(folder)):
        return None
    project = agents.current_project()
    return folder or (str(project) if project else None)


def import_goals(dry_run: bool = False) -> list[dict[str, Any]]:
    goals = build_goals(dated_events())
    with chats.LOCK:
        items = chats._load()
        known = {item.get("imported") for item in items}
        next_id = max((int(item["id"]) for item in items), default=0) + 1
        added = []
        for goal in goals:
            if not goal["ended"] or goal["key"] in known:
                continue
            messages = goal["messages"]
            kind, who, text, at = next(item for item in reversed(messages) if item[0] != "handoff")
            title = " ".join(goal["goal"].split())
            chat = {
                "id": str(next_id),
                "title": title if len(title) <= chats.TITLE_LIMIT else title[: chats.TITLE_LIMIT - 1].rstrip() + "…",
                "project": folder_at(goal["who"], datetime.fromisoformat(messages[0][3]).astimezone().strftime("%H:%M:%S")),
                "created": messages[0][3],
                "updated": at,
                "count": len(messages),
                "read": len(messages),
                "unread": 0,
                "last_kind": kind,
                "last_who": who,
                "last_text": text[:200],
                "archived": bool(TEST_GOAL.match(goal["goal"])),
                "imported": goal["key"],
                "imported_count": len(messages),
            }
            next_id += 1
            added.append(chat)
            if dry_run:
                continue
            path = chats._events_path(chat["id"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                "".join(
                    json.dumps({"n": n, "at": when, "kind": k, "who": w, "text": t.strip()}, ensure_ascii=False) + "\n"
                    for n, (k, w, t, when) in enumerate(messages, 1)
                ),
                encoding="utf-8",
            )
        if added and not dry_run:
            chats._save(items + added)
    return added


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    for item in import_goals(dry):
        print(item["id"], "archived" if item["archived"] else "        ", item["updated"][:16], item["count"], item["last_kind"], "|", item["title"][:60], "|", item["project"])
