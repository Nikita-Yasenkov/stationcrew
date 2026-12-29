"""The full run of one agent in a chat: its log, read as separate steps."""

from __future__ import annotations

import re
from typing import Any

from . import agents

RECORD_RE = re.compile(r"^\[(\d\d:\d\d:\d\d)\] ?(.*)$")
# Lines the controller writes about its own work. The agent's messages already say the same.
CONTROLLER = ("START ", "session ", "HANDOFF ", "RESULT ", "LOOP ", "CYCLE ", "INTERRUPT ", "CREATE ", "RESPAWN ", "RESTORED ", "ARCHIVED ")
# Cursor's tool lines were once saved as JSON, cut off at 200 characters.
OLD_TOOL_RE = re.compile(r'^\{"(\w+?)(?:ToolCall)?": \{"args": \{(?:.*?"(?:path|command|pattern|globPattern|query|url)": "((?:[^"\\]|\\.)*))?')


def step(name: str, at: str, text: str) -> dict[str, str] | None:
    if text.startswith("YOU: "):
        body = text[5:]
        return {"at": at, "kind": "task", "text": body.split("User message:", 1)[-1].strip()}
    if text.startswith(f"{name}: "):
        return {"at": at, "kind": "say", "text": text[len(name) + 2 :].strip()}
    if text.startswith("tool: "):
        body = text[6:]
        if old := OLD_TOOL_RE.match(body):
            body = ": ".join(part for part in (old[1].capitalize(), (old[2] or "").replace("\\\\", "\\")) if part)
        return {"at": at, "kind": "tool", "text": body}
    if text == "file change":
        return {"at": at, "kind": "tool", "text": "Edit"}
    if text.startswith("ERROR: ") or text.startswith(("EXIT ", "DEAD: ")):
        return {"at": at, "kind": "error", "text": text.removeprefix("ERROR: ")}
    if text == "DONE":
        return {"at": at, "kind": "done", "text": ""}
    if text.startswith(("KILLED ", "KILL requested")):
        return {"at": at, "kind": "stopped", "text": ""}
    if text.startswith("SILENT: "):
        return {"at": at, "kind": "error", "text": text[8:].capitalize()}
    if text.startswith(CONTROLLER) or not text.strip():
        return None
    return {"at": at, "kind": "note", "text": text}


def read(chat_id: str, alias: str, after: int = 0) -> dict[str, Any]:
    """The steps written after this position in the log, and the position to ask from next time."""
    member = agents.chat_members(chat_id).get(alias)
    path = agents.log_path(member["name"]) if member else None
    if not path or not path.exists():
        return {"steps": [], "next": 0}
    with path.open("rb") as fh:
        size = fh.seek(0, 2)
        after = after if 0 <= after <= size else 0
        fh.seek(after)
        data = fh.read()
    data = data[: data.rfind(b"\n") + 1]  # The last line may still be on its way.
    steps: list[dict[str, str]] = []
    records: list[list[str]] = []
    # Only "\n" ends a line: replies can contain other characters that splitlines() would split on.
    for line in data.decode("utf-8", errors="replace").replace("\r\n", "\n").split("\n")[:-1]:
        if match := RECORD_RE.match(line):
            records.append([match[1], match[2]])
        elif records:
            records[-1][1] += "\n" + line
        else:
            steps.append({"at": "", "kind": "more", "text": line})  # The rest of a step sent last time.
    for at, text in records:
        item = step(member["name"], at, text)
        # Cursor's old lines come twice: when a tool starts and when it ends.
        if item and not (item["kind"] == "tool" and steps and steps[-1]["kind"] == "tool" and steps[-1]["text"] == item["text"]):
            steps.append(item)
    return {"steps": steps, "next": after + len(data)}
