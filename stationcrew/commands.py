"""Editable controller commands for the orchestrator protocol."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .paths import CONFIG_PATH, read_file

NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,31}$")
AGENT_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
ACTIONS = {
    "handoff",
    "done",
    "ask",
    "kill",
    "restore",
    "respawn",
    "create",
    "update",
    "commands",
    "setcommand",
    "memory",
    "pause",
    "resume",
    "stop",
    "flows",
    "saveflow",
    "startflow",
    "workers",
    "saveworker",
}
CHAT_ACTIONS = {"flows", "saveflow", "startflow", "workers", "saveworker"}  # these work only in chats
AGENT_ACTIONS = {"handoff", "kill", "restore", "respawn", "create", "update"}
TEXT_ACTIONS = {"done", "ask"}
DEFAULT_COMMANDS: list[dict[str, Any]] = [
    {
        "name": "HANDOFF",
        "action": "handoff",
        "usage": "HANDOFF <agent>",
        "help": "Assign work to a live agent. Put TASK: and the task on the next lines.",
        "enabled": True,
    },
    {
        "name": "DONE",
        "action": "done",
        "usage": "DONE: <summary>",
        "help": "Finish the current user goal.",
        "enabled": True,
    },
    {
        "name": "ASK",
        "action": "ask",
        "usage": "ASK: <question>",
        "help": "Ask the user a question and pause the loop.",
        "enabled": True,
    },
    {
        "name": "KILL",
        "action": "kill",
        "usage": "KILL <agent>",
        "help": "Kill and archive an agent. Chat and session are kept.",
        "enabled": True,
    },
    {
        "name": "RESTORE",
        "action": "restore",
        "usage": "RESTORE <agent>",
        "help": "Bring a killed agent back with its context.",
        "enabled": True,
    },
    {
        "name": "RESPAWN",
        "action": "respawn",
        "usage": "RESPAWN <agent>",
        "help": "Clear an agent session and start it again.",
        "enabled": True,
    },
    {
        "name": "CREATE",
        "action": "create",
        "usage": "CREATE <agent>",
        "help": (
            "Create and start a new agent. Put ROLE: and INSTRUCTIONS: on the next lines. "
            "RUNTIME: claude, codex or cursor is optional; without it, the agent uses the default provider."
        ),
        "enabled": True,
    },
    {
        "name": "UPDATE",
        "action": "update",
        "usage": "UPDATE <agent>",
        "help": "Edit an agent role or instructions, including the orchestrator. Put ROLE: and INSTRUCTIONS: on the next lines.",
        "enabled": True,
    },
    {
        "name": "COMMANDS",
        "action": "commands",
        "usage": "COMMANDS",
        "help": "List the current controller commands.",
        "enabled": True,
    },
    {
        "name": "SETCOMMAND",
        "action": "setcommand",
        "usage": "SETCOMMAND <name>",
        "help": "Add or edit a controller command. Put ACTION:, USAGE:, HELP:, and ENABLED: on the next lines.",
        "enabled": True,
    },
    {
        "name": "MEMORY",
        "action": "memory",
        "usage": "MEMORY",
        "help": "Show team memory, or replace it with TEXT: and the new memory.",
        "enabled": True,
    },
    {
        "name": "PAUSE",
        "action": "pause",
        "usage": "PAUSE",
        "help": "Pause the handoff loop after the current turn.",
        "enabled": True,
    },
    {
        "name": "RESUME",
        "action": "resume",
        "usage": "RESUME",
        "help": "Resume a paused handoff loop.",
        "enabled": True,
    },
    {
        "name": "STOP",
        "action": "stop",
        "usage": "STOP",
        "help": "Stop the handoff loop.",
        "enabled": True,
    },
    {
        "name": "FLOWS",
        "action": "flows",
        "usage": "FLOWS",
        "help": (
            "List the saved flows: ways of working that the user can start and that stationcrew goes through step by step. "
            "FLOWS and an id shows that flow as JSON. Both also tell you how to write one."
        ),
        "enabled": True,
    },
    {
        "name": "SAVEFLOW",
        "action": "saveflow",
        "usage": "SAVEFLOW",
        "help": "Add or change a flow, if the user wants that. Use FLOWS first, then put the whole flow as JSON on the next lines.",
        "enabled": True,
    },
    {
        "name": "STARTFLOW",
        "action": "startflow",
        "usage": "STARTFLOW <id>",
        "help": "Start a flow, only if the user asks for it. Put TASK: and what the user wants from it on the next lines.",
        "enabled": True,
    },
    {
        "name": "WORKERS",
        "action": "workers",
        "usage": "WORKERS",
        "help": "List the scheduled workers: jobs that start by themselves at set times. WORKERS and an id shows one. Both also tell you how to write one.",
        "enabled": True,
    },
    {
        "name": "SAVEWORKER",
        "action": "saveworker",
        "usage": "SAVEWORKER",
        "help": "Prepare or change one, if the user wants something done later or regularly. Use WORKERS first, then put it as JSON on the next lines.",
        "enabled": True,
    },
]
# Saved commands include the help text. This older default asked for a RUNTIME: line every time.
OLD_CREATE_HELP = "Create and start a new agent. Put RUNTIME:, ROLE:, and INSTRUCTIONS: on the next lines."


class CommandError(Exception):
    """Raised for invalid command configuration."""


def _load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        return {}
    return json.loads(read_file(CONFIG_PATH))


def _save_config(cfg: dict[str, Any]) -> None:
    tmp = CONFIG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    tmp.replace(CONFIG_PATH)


def normalize_command(item: dict[str, Any]) -> dict[str, Any]:
    name = str(item.get("name") or "").strip().upper()
    action = str(item.get("action") or "").strip().lower()
    usage = str(item.get("usage") or name).strip()
    help_text = str(item.get("help") or "").strip()
    enabled = bool(item.get("enabled", True))
    if not NAME_RE.match(name):
        raise CommandError("command name must start with a letter and use A-Z, 0-9, or _")
    if action not in ACTIONS:
        raise CommandError(f"unknown command action: {action}")
    return {
        "name": name,
        "action": action,
        "usage": usage or name,
        "help": help_text,
        "enabled": enabled,
    }


def load_commands() -> list[dict[str, Any]]:
    raw = _load_config().get("commands")
    if not raw:
        return [dict(item) for item in DEFAULT_COMMANDS]
    commands = [normalize_command(item) for item in raw]
    for item in commands:
        if item["help"] == OLD_CREATE_HELP:
            item["help"] = next(default["help"] for default in DEFAULT_COMMANDS if default["name"] == "CREATE")
    names = [item["name"] for item in commands]
    if len(names) != len(set(names)):
        raise CommandError("command names must be unique")
    actions = {item["action"] for item in commands}
    for item in DEFAULT_COMMANDS:
        if item["action"] not in actions and item["name"] not in names:
            commands.append(dict(item))
            actions.add(item["action"])
            names.append(item["name"])
    return commands


def upsert_command(item: dict[str, Any]) -> list[dict[str, Any]]:
    incoming = normalize_command(item)
    items = load_commands()
    replaced = False
    for index, current in enumerate(items):
        if current["name"] == incoming["name"]:
            merged = dict(current)
            for key in ("action", "usage", "help", "enabled"):
                if item.get(key) not in (None, ""):
                    merged[key] = incoming[key] if key != "enabled" else incoming["enabled"]
            if "enabled" in item:
                merged["enabled"] = bool(item.get("enabled"))
            items[index] = normalize_command(merged)
            replaced = True
            break
    if not replaced:
        items.append(incoming)
    return save_commands(items)


def commands_text() -> str:
    lines = []
    for item in load_commands():
        state = "on" if item.get("enabled") else "off"
        lines.append(f"{item['name']} ({item['action']}, {state}): {item.get('usage') or item['name']}")
    return "\n".join(lines) if lines else "none"


def save_commands(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    commands = [normalize_command(item) for item in items]
    if not commands:
        raise CommandError("at least one command is required")
    names = [item["name"] for item in commands]
    if len(names) != len(set(names)):
        raise CommandError("command names must be unique")
    cfg = _load_config()
    cfg["commands"] = commands
    _save_config(cfg)
    return commands


def reset_commands() -> list[dict[str, Any]]:
    return save_commands([dict(item) for item in DEFAULT_COMMANDS])


def enabled_commands() -> list[dict[str, Any]]:
    return [item for item in load_commands() if item.get("enabled")]


def ask_name() -> str:
    """What the command for asking the user is called, or nothing if it is switched off."""
    return next((item["name"] for item in enabled_commands() if item["action"] == "ask"), "")


def find_question(text: str) -> str:
    """The question in an agent's answer: everything after the first line that starts with ASK:, outside code blocks."""
    name, in_code, lines = ask_name(), False, (text or "").splitlines()
    for index, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            in_code = not in_code
        elif name and not in_code and (match := re.match(rf"^[\s*_#>]*{name}[*_]*:[*_]*[ \t]*(.*)$", line)):
            return "\n".join([match[1], *lines[index + 1 :]]).strip()
    return ""


def command_names(chat: bool = False) -> str:
    names = [item["name"] for item in enabled_commands() if chat or item["action"] not in CHAT_ACTIONS]
    return ", ".join(names) if names else "none"


def protocol_text(tester: str | None = None, implementer: str | None = None, chat: bool = False) -> str:
    """How the master gives commands. The bug cycle is explained only if two different agents can take part."""
    lines = [
        "Controller commands: reply with exactly one enabled command.",
        "The controller executes the command. You do not kill or start processes yourself.",
    ]
    for item in enabled_commands():
        if item["action"] in CHAT_ACTIONS and not chat:
            continue
        help_text = f" {item['help']}" if item.get("help") else ""
        lines.append(f"{item['usage']}: {help_text}".rstrip())
    lines.append("Hand off only to live agent names. If the needed role is missing, CREATE that agent first.")
    lines.append("You can edit your own capabilities: COMMANDS lists them, SETCOMMAND adds or changes a command, UPDATE changes an agent role or instructions, MEMORY reads or writes team memory.")
    lines.append("After a child RESULT arrives, choose the next command.")
    if tester and implementer and tester != implementer:
        lines.append(f"If {tester} reports STATUS: fix_requested, hand off {implementer}.")
        lines.append(f"If {implementer} reports STATUS: fix_done, hand off {tester} to retest.")
    return " ".join(lines)


def _command_map() -> dict[str, dict[str, Any]]:
    return {item["name"]: item for item in enabled_commands() if item["action"] not in CHAT_ACTIONS}


def parse_reply(text: str) -> dict[str, str] | None:
    if not text or not text.strip():
        return None
    mapping = _command_map()
    handoff: dict[str, str] | None = None
    created: dict[str, str] | None = None
    updated: dict[str, str] | None = None
    configured: dict[str, str] | None = None
    memory_cmd: dict[str, str] | None = None
    task_lines: list[str] = []
    instruction_lines: list[str] = []
    memory_lines: list[str] = []
    in_task = False
    in_instructions = False
    in_memory = False
    other: dict[str, str] | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        matched = None
        for name, item in mapping.items():
            one_line = re.match(
                rf"(?i)^{re.escape(name)}\s*:?\s*([a-z][a-z0-9_-]{{0,31}})\s*[:\-]\s*(.+)$",
                line,
            )
            named = re.match(rf"(?i)^{re.escape(name)}\s*:?\s*([a-z][a-z0-9_-]{{0,31}})\s*$", line)
            named_runtime = re.match(
                rf"(?i)^{re.escape(name)}\s*:?\s*([a-z][a-z0-9_-]{{0,31}})\s+(claude|codex|cursor)\s*$",
                line,
            )
            named_command = re.match(
                rf"(?i)^{re.escape(name)}\s*:?\s*([A-Za-z][A-Za-z0-9_]{{0,31}})(?:\s+([a-z]+))?\s*$",
                line,
            )
            bare = re.match(rf"(?i)^{re.escape(name)}\s*:?\s*(.*)$", line)
            if item["action"] == "handoff" and one_line:
                matched = {
                    "kind": "handoff",
                    "agent": one_line.group(1).lower(),
                    "task": one_line.group(2).strip(),
                    "command": name,
                    "text": one_line.group(2).strip(),
                }
                in_task = False
                in_instructions = False
                break
            if item["action"] == "setcommand" and named_command:
                matched = {
                    "kind": "setcommand",
                    "agent": "",
                    "target": named_command.group(1).upper(),
                    "action": (named_command.group(2) or "").lower(),
                    "usage": "",
                    "help": "",
                    "enabled": "",
                    "task": "",
                    "command": name,
                    "text": "",
                }
                in_task = False
                in_instructions = False
                in_memory = False
                break
            if item["action"] == "update" and named:
                matched = {
                    "kind": "update",
                    "agent": named.group(1).lower(),
                    "role": "",
                    "instructions": "",
                    "task": "",
                    "command": name,
                    "text": "",
                }
                in_task = False
                in_instructions = False
                in_memory = False
                break
            if item["action"] == "create" and (named_runtime or named):
                agent_name = (named_runtime or named).group(1).lower()
                runtime = named_runtime.group(2).lower() if named_runtime else ""
                matched = {
                    "kind": "create",
                    "agent": agent_name,
                    "runtime": runtime,
                    "role": "",
                    "instructions": "",
                    "task": "",
                    "command": name,
                    "text": "",
                }
                in_task = False
                in_instructions = False
                break
            if item["action"] in AGENT_ACTIONS and named:
                matched = {
                    "kind": item["action"],
                    "agent": named.group(1).lower(),
                    "task": "",
                    "command": name,
                    "text": "",
                }
                in_task = False
                in_instructions = False
                break
            if item["action"] in {"handoff", "create", "update", "setcommand"} and bare and not named:
                continue
            if item["action"] == "memory" and bare:
                matched = {
                    "kind": "memory",
                    "agent": "",
                    "task": "",
                    "command": name,
                    "text": bare.group(1).strip(),
                }
                in_memory = True
                in_task = False
                in_instructions = False
                break
            if bare and item["action"] not in AGENT_ACTIONS:
                matched = {
                    "kind": item["action"],
                    "agent": "",
                    "task": "",
                    "command": name,
                    "text": bare.group(1).strip() or text.strip(),
                }
                in_task = False
                in_instructions = False
                break
        if matched:
            if matched["kind"] == "handoff":
                handoff = matched
            elif matched["kind"] == "create":
                created = matched
            elif matched["kind"] == "update":
                updated = matched
            elif matched["kind"] == "setcommand":
                configured = matched
            elif matched["kind"] == "memory":
                memory_cmd = matched
                if matched.get("text"):
                    memory_lines.append(matched["text"])
            elif other is None:
                other = matched
            continue
        task_match = re.match(r"(?i)^TASK\s*:?\s*(.*)$", line)
        if task_match and handoff:
            in_task = True
            in_instructions = False
            if task_match.group(1).strip():
                task_lines.append(task_match.group(1).strip())
            continue
        runtime_match = re.match(r"(?i)^RUNTIME\s*:?\s*(claude|codex|cursor)\s*$", line)
        if runtime_match and created:
            created["runtime"] = runtime_match.group(1).lower()
            in_instructions = False
            continue
        role_match = re.match(r"(?i)^ROLE\s*:?\s*(.+)$", line)
        if role_match and created:
            created["role"] = role_match.group(1).strip()
            in_instructions = False
            continue
        if role_match and updated:
            updated["role"] = role_match.group(1).strip()
            in_instructions = False
            continue
        instructions_match = re.match(r"(?i)^INSTRUCTIONS\s*:?\s*(.*)$", line)
        if instructions_match and (created or updated):
            in_instructions = True
            in_task = False
            in_memory = False
            if instructions_match.group(1).strip():
                instruction_lines.append(instructions_match.group(1).strip())
            continue
        action_match = re.match(r"(?i)^ACTION\s*:?\s*([a-z]+)\s*$", line)
        if action_match and configured:
            configured["action"] = action_match.group(1).lower()
            continue
        usage_match = re.match(r"(?i)^USAGE\s*:?\s*(.+)$", line)
        if usage_match and configured:
            configured["usage"] = usage_match.group(1).strip()
            continue
        help_match = re.match(r"(?i)^HELP\s*:?\s*(.+)$", line)
        if help_match and configured:
            configured["help"] = help_match.group(1).strip()
            continue
        enabled_match = re.match(r"(?i)^ENABLED\s*:?\s*(true|false|on|off|yes|no)\s*$", line)
        if enabled_match and configured:
            configured["enabled"] = "true" if enabled_match.group(1).lower() in {"true", "on", "yes"} else "false"
            continue
        text_match = re.match(r"(?i)^TEXT\s*:?\s*(.*)$", line)
        if text_match and memory_cmd:
            in_memory = True
            if text_match.group(1).strip():
                memory_lines.append(text_match.group(1).strip())
            continue
        if in_task:
            task_lines.append(raw_line)
            continue
        if in_instructions:
            instruction_lines.append(raw_line)
            continue
        if in_memory:
            memory_lines.append(raw_line)
    if handoff:
        if not handoff.get("task"):
            handoff["task"] = "\n".join(task_lines).strip() or text.strip()
        return handoff
    if created:
        created["instructions"] = "\n".join(instruction_lines).strip()
        created["text"] = created["instructions"]
        return created
    if updated:
        updated["instructions"] = "\n".join(instruction_lines).strip()
        updated["text"] = updated["instructions"]
        return updated
    if configured:
        return configured
    if memory_cmd:
        memory_cmd["text"] = "\n".join(memory_lines).strip() or memory_cmd.get("text") or ""
        return memory_cmd
    return other


def parse_user_command(text: str) -> dict[str, str] | None:
    parsed = parse_reply(text)
    if not parsed:
        return None
    first = text.strip().splitlines()[0].strip()
    command = parsed.get("command") or ""
    if not re.match(rf"(?i)^{re.escape(command)}\b", first):
        return None
    return parsed


def _task_text(body: str) -> str:
    return re.sub(r"^[*_`]*TASK[*_`]*\s*:?[*_`]*\s*", "", body.strip()).strip()


FOLDER_LINE = re.compile(r"^[\s*_`]*FOLDER[*_`]*\s*:[*_`\s]*(.*?)[*_`\s]*$")


def _take_folder(body: str) -> tuple[str, str]:
    """The folder named in the first line, or in the last one, where it is put by mistake. Then the text without it."""
    lines = body.strip().splitlines()
    for at in (0, -1):
        if lines and (match := FOLDER_LINE.match(lines[at])):
            del lines[at]
            return match[1], "\n".join(lines).strip()
    return "", body


def _handoff(agent: str, body: str) -> dict[str, str]:
    folder, task = _take_folder(body)
    return {"agent": agent, "folder": folder, "task": _task_text(task)}


def _split_handoffs(name: str, text: str) -> list[tuple[str, str]]:
    """Cut a reply at each later line that is only a handoff, ignoring code blocks."""
    start = re.compile(rf"^[\s*_#]*{re.escape(name)}\b[*_]*\s*:?\s*[*_`<]*([A-Za-z][\w-]*)[*_`>]*\s*(?::[*_]*\s*(.*))?$")
    blocks: list[tuple[str, list[str]]] = [("", [])]
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        match = None if fenced else start.match(line)
        if match:
            blocks.append((match.group(1).lower(), [match.group(2) or ""]))
        else:
            blocks[-1][1].append(line)
    return [(agent, "\n".join(lines)) for agent, lines in blocks]


FLOW_ID = re.compile(r"^\s*:?\s*[*_`<]*([A-Za-z0-9][A-Za-z0-9-]*)?[*_`>]*\s*(?::[*_`]*\s*(.*))?$")


def _flow_command(name: str, action: str, rest: str, below: str) -> dict[str, str] | None:
    """A command about flows or workers: its line holds nothing but an id, and SAVEFLOW and SAVEWORKER can begin their JSON there."""
    if action in {"saveflow", "saveworker"}:
        body = f"{rest}\n{below}".strip()
        return {"kind": action, "agent": "", "command": name, "target": "", "task": "", "text": body} if "{" in rest or not rest.strip(" :*_`") else None
    match = FLOW_ID.match(rest)
    if not match or (action in {"flows", "workers"} and match[2]) or (action == "startflow" and not match[1]):
        return None
    return {"kind": action, "agent": "", "command": name, "target": (match[1] or "").lower(), "task": _task_text(f"{match[2] or ''}\n{below}"), "text": ""}


def parse_chat_reply(text: str) -> dict[str, str] | None:
    """Read the master's reply in a chat.

    Answers here are free-form Markdown, so only an upper-case command at the start of a
    line counts, the first one wins, and DONE and ASK keep everything written after them.
    """
    actions = {item["name"]: item["action"] for item in enabled_commands()}
    lines = (text or "").splitlines()
    for index, line in enumerate(lines):
        match = re.match(r"^[\s*_`#>]*([A-Z][A-Z0-9_]*)\b[*_`]*(.*)$", line)
        if not match or match.group(1) not in actions:
            continue
        name, rest = match.groups()
        action = actions[name]
        rest_text = "\n".join([rest, *lines[index + 1 :]]).strip()
        if action in {"done", "ask"}:
            if rest.strip() and not rest.lstrip().startswith(":"):
                continue
            body = re.sub(r"^:[*_`]*\s*", "", rest_text)
            before = "\n".join(lines[:index]).strip()
            return {
                "kind": action,
                "agent": "",
                "task": "",
                "command": name,
                "text": f"{before}\n\n{body}".strip(),
            }
        if action in CHAT_ACTIONS:
            if found := _flow_command(name, action, rest, "\n".join(lines[index + 1 :])):
                return found
            continue
        if action == "handoff":
            target = re.match(r"^\s*:?\s*[*_`<]*([A-Za-z][\w-]*)[*_`>]*[ \t]*[:\-]?[ \t]*", rest_text)
            if not target:
                continue
            blocks = _split_handoffs(name, rest_text[target.end() :])
            first = _handoff(target.group(1).lower(), blocks[0][1])
            return {
                "kind": "handoff",
                **first,
                "command": name,
                "text": first["task"],
                # Further handoffs in the same reply: these agents work at the same time.
                "more": [_handoff(agent, body) for agent, body in blocks[1:]],
            }
        parsed = parse_reply("\n".join(lines[index:]))
        if parsed and parsed.get("command") == name:
            if parsed["kind"] == "memory":
                parsed["folder"], parsed["text"] = _take_folder(parsed["text"])
            return parsed
    return None
