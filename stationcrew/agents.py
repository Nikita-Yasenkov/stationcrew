"""Local multi-agent controller for Claude Code, Codex, and Cursor CLIs."""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple

from . import attachments
from . import chats
from . import views
from . import commands
from . import flow_book
from . import flows
from . import tags
from . import team
from . import variables
from .blanks import blank
from .paths import CONFIG_PATH, ROOT, STATE_DIR, read_file

LOOP_PATH = STATE_DIR / "loop.json"
LOCKS: dict[str, threading.Lock] = {}
WORKERS: dict[str, threading.Thread] = {}
PROCS: dict[str, subprocess.Popen[str]] = {}
# Which run the current thread carries out. Results of an older run are dropped.
TURN = threading.local()
CLOSE_SECONDS = 20
# How long each working agent has given no sign of life: agent -> {run, silent}.
LIFE: dict[str, dict[str, Any]] = {}
LOOK_SECONDS = 2.0
LEFT_SECONDS = 10.0  # how long a command in the background may go on after its agent has finished
# States of a task that wait for the user. A signed-out provider pauses its agents.
HELD = {"stopped", "asking", "sign"}
SIGN_SECONDS = 20.0
SIGN_WATCH: list[threading.Thread] = []
SILENT_SECONDS = 600
CONFIG_LOCK = threading.Lock()
PICK_LOCK = threading.Lock()
# Re-entrant: dispatch_loop_message stops the loop while it already holds this lock.
LOOP_LOCK = threading.RLock()
CHAT_LOCK = threading.Lock()
NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/\[\]-]{0,99}$")
CURSOR_MODELS: dict[str, Any] = {}


class Provider(NamedTuple):
    id: str
    name: str
    install: str


# In the order setup offers them.
PROVIDERS = [
    Provider("claude", "Claude Code", "https://code.claude.com/docs/en/setup"),
    Provider("codex", "Codex", "https://developers.openai.com/codex/cli"),
    Provider("cursor", "Cursor", "https://cursor.com/cli"),
]
RUNTIMES = {provider.id for provider in PROVIDERS}
# Claude Code uses the nearest lower level when a model lacks one. Codex lists its own per model.
CLAUDE_EFFORTS = ["low", "medium", "high", "xhigh", "max"]
OPTION_RE = re.compile(r"(?m)^[ \t]*(?:(?:[-*]|\d+[.)])[ \t]+)?[*_`]*OPTION(?: \w)?:[*_`]*[ \t]*(\S.*)$")
# The standard instructions for the master once kept it to one implementer. Saved copies still say so.
ONE_AT_A_TIME = "Then send the implementer one ticket at a time."
ALL_AT_ONCE = (
    "Then give out the tickets: in one reply, start an implementer for every ticket that does not depend on another "
    "and does not touch the same files. Send the rest once those are done."
)
FINISHED_RE = re.compile(r"(?im)^[\s*_`>#-]*STATUS[*_`]*[ \t]*:[*_`]*[ \t]*[*_`]*(passed|fix[_ ]requested|fix[_ ]done|blocked|done)\b")
EDIT_RE = re.compile(r"(?m)^\[\d\d:\d\d:\d\d\] tool: (?:Edit|Write|MultiEdit|Delete): (.+)$")
EFFORT_RE = re.compile(r"^[a-z]{1,20}$")
PROMPT_LIMIT = 6000
COMMAND_LIMIT = 7900  # cmd.exe cuts a command off at 8191 characters
HUNG = "You gave no sign of life for a long time, so you were stopped and started again. If a command hung, run it differently, such as in the background or with a time limit."
SIGNED_OUT = "Your last run ended early, because your provider was signed out. It works again."
RETOLD = "You were told:\n"
ORCHESTRATOR_PROTOCOL = (
    "Handoff protocol: reply with exactly one of these forms. "
    "To assign work, write HANDOFF <agent-name> on its own line, then TASK: and the task. "
    "When the user goal is finished, write DONE: and a short summary. "
    "When you need the user, write ASK: and the question. "
    "Hand off only to live agent names. If the needed role is missing, CREATE that agent first. After a child RESULT arrives, choose the next handoff. "
    "If tester reports STATUS: fix_requested, hand off implementer. "
    "If implementer reports STATUS: fix_done, hand off tester to retest. "
    "The controller may also route that bug cycle automatically."
)
PICK_SCRIPT = """
import sys
from tkinter import Tk, filedialog
initial = sys.argv[1] if len(sys.argv) > 1 else ""
root = Tk()
root.withdraw()
root.lift()
root.attributes("-topmost", True)
root.update()
path = filedialog.askdirectory(
    title="Select project folder",
    initialdir=initial or None,
    mustexist=True,
)
print(path or "", end="")
root.destroy()
"""


class AgentError(Exception):
    """Raised for user-facing controller errors."""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%H:%M:%S")


def sample_config() -> dict[str, Any]:
    """The settings a new user starts with: the default team."""
    return json.loads(Path(__file__).with_name("agents.example.json").read_text(encoding="utf-8"))


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        # Any command can get here first. The mark keeps setup for the next start of the browser UI.
        save_config({"setup": "pending", **sample_config()})
    return json.loads(read_file(CONFIG_PATH))


def save_config(cfg: dict[str, Any]) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(cfg, indent=2) + "\n"
    last_error: Exception | None = None
    for _ in range(8):
        fd, tmp_name = tempfile.mkstemp(prefix="agents.", suffix=".tmp", dir=CONFIG_PATH.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.replace(tmp_name, CONFIG_PATH)
            return
        except OSError as exc:
            last_error = exc
            try:
                os.remove(tmp_name)
            except OSError:
                pass
            time.sleep(0.05)
    raise AgentError(f"could not write agents.json: {last_error}")


def set_killed(name: str, killed: bool) -> None:
    with CONFIG_LOCK:
        cfg = load_config()
        found = False
        for item in cfg.get("agents", []):
            if item.get("name") == name:
                item["killed"] = killed
                found = True
                break
        if not found:
            raise AgentError(f"unknown agent: {name}")
        save_config(cfg)


def current_project() -> Path | None:
    raw = load_config().get("project")
    if not raw:
        return None
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = ROOT / path
    return path.resolve()


def require_project() -> Path | None:
    path = current_project()
    if path is None:
        return None
    if not path.is_dir():
        raise AgentError(f"project folder is missing: {path}")
    return path


def agent_cwd(item: dict[str, Any], project: Path | None) -> Path:
    if item.get("chat"):
        project = Path(item.get("focus") or item["project"]) if item.get("project") else None
    if project is not None:
        return project
    cwd = Path(item.get("cwd") or f"workspace/{item['name']}")
    if not cwd.is_absolute():
        cwd = (ROOT / cwd).resolve()
    cwd.mkdir(parents=True, exist_ok=True)
    return cwd


def runs_in_parallel(role: str) -> bool:
    """The default for agents whose switch was never set: everyone but the master."""
    return "orchestrator" not in role.lower()


def agent_configs() -> dict[str, dict[str, Any]]:
    cfg = load_config()
    project = require_project()
    out: dict[str, dict[str, Any]] = {}
    by_name = {item["name"]: item for item in cfg.get("agents", [])}
    for item in cfg.get("agents", []):
        name = item["name"]
        # An agent inside a chat follows its preset unless the chat changed it.
        # A second copy in a chat follows the first one, which follows the preset.
        chain, source = [item], by_name.get(item.get("preset") or "")
        while source and source not in chain:
            chain.append(source)
            source = by_name.get(source.get("preset") or "")
        role = next((entry["role"] for entry in chain if entry.get("role")), "assistant")
        parallel = next((entry["parallel"] for entry in chain if entry.get("parallel") is not None), None)
        out[name] = {
            "name": name,
            "runtime": item["runtime"],
            "role": role,
            "instructions": next((entry["instructions"] for entry in chain if entry.get("instructions")), "").replace(ONE_AT_A_TIME, ALL_AT_ONCE),
            # A model name only means something to the CLI it belongs to.
            "model": next((e["model"] for e in chain if e.get("model") and e["runtime"] == item["runtime"]), ""),
            "effort": next((e["effort"] for e in chain if e.get("effort") and e["runtime"] == item["runtime"]), ""),
            "parallel": runs_in_parallel(role) if parallel is None else bool(parallel),
            "cwd": agent_cwd(item, project),
            "killed": bool(item.get("killed")),
            "chat": item.get("chat"),
            "alias": item.get("alias") or name,
            "copy_of": item.get("copy_of"),
            "project": item.get("project"),
        }
    return out


def team_agents() -> dict[str, dict[str, Any]]:
    """Presets only: every agent that does not belong to a chat."""
    return {name: agent for name, agent in agent_configs().items() if not agent.get("chat")}


def any_agent_busy() -> str | None:
    for name, agent in team_agents().items():
        if agent.get("killed"):
            continue
        state = refresh_liveness(name, read_state(name))
        if state.get("status") == "busy":
            return name
    return None


def set_project(path: str | Path) -> Path:
    folder = Path(path).expanduser().resolve()
    if not folder.is_dir():
        raise AgentError(f"folder does not exist: {folder}")
    busy = any_agent_busy()
    if busy:
        raise AgentError(f"{busy} is busy; wait before changing the folder")
    with CONFIG_LOCK:
        cfg = load_config()
        cfg["project"] = str(folder)
        cfg["new_chat_folder"] = str(folder)
        cfg.pop("new_chat_group", None)
        save_config(cfg)
    return folder


def choose_folder(initial: Path) -> str:
    """Show the Windows folder dialog. Returns an empty string if the user cancels."""
    if not PICK_LOCK.acquire(blocking=False):
        raise AgentError("folder dialog is already open")
    try:
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        result = subprocess.run(
            [sys.executable, "-c", PICK_SCRIPT, str(initial)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
        )
        if result.returncode != 0:
            err = (result.stderr or result.stdout or "folder dialog failed").strip()
            raise AgentError(err)
        return (result.stdout or "").strip()
    finally:
        PICK_LOCK.release()


def pick_project_folder() -> dict[str, Any]:
    project = current_project()
    chosen = choose_folder(project or Path.home())
    if not chosen:
        return {"project": str(project) if project else None, "cancelled": True}
    return {"project": str(set_project(chosen)), "cancelled": False}


def require_agent(name: str) -> dict[str, Any]:
    agents = agent_configs()
    if name not in agents:
        raise AgentError(f"unknown agent: {name}")
    return agents[name]


def lock_for(name: str) -> threading.Lock:
    if name not in LOCKS:
        LOCKS[name] = threading.Lock()
    return LOCKS[name]


def state_path(name: str) -> Path:
    return STATE_DIR / f"{name}.json"


def log_path(name: str) -> Path:
    return STATE_DIR / f"{name}.log"


def raw_path(name: str) -> Path:
    return STATE_DIR / f"{name}.jsonl"


def default_state(agent: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": agent["name"],
        "runtime": agent["runtime"],
        "role": agent.get("role") or "assistant",
        "instructions": agent.get("instructions") or "",
        "cwd": str(agent["cwd"]),
        "status": "stopped",
        "pid": None,
        "session_id": None,
        "last_message": None,
        "last_reply": None,
        "last_error": None,
        "started_at": None,
        "busy_since": None,
        "updated_at": None,
        "terminal_opened": False,
    }


def read_state(name: str) -> dict[str, Any]:
    path = state_path(name)
    agent = require_agent(name)
    if not path.exists():
        return default_state(agent)
    state = json.loads(read_file(path))
    state["role"] = agent["role"]
    state["instructions"] = agent["instructions"]
    state["runtime"] = agent["runtime"]
    return state


def write_state(name: str, state: dict[str, Any]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    payload = blank(json.dumps(state, indent=2))
    last_error: Exception | None = None
    for _ in range(8):
        fd, tmp_name = tempfile.mkstemp(prefix=f"{name}.", suffix=".tmp", dir=STATE_DIR)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.replace(tmp_name, state_path(name))
            return
        except OSError as exc:
            last_error = exc
            try:
                os.remove(tmp_name)
            except OSError:
                pass
            time.sleep(0.05)
    raise last_error or OSError(f"could not write state for {name}")


def append_log(name: str, line: str) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    line = blank(line)
    with log_path(name).open("a", encoding="utf-8") as fh:
        fh.write(line.rstrip() + "\n")
    team.record_log_line(name, line)


def _runtime_works(path: str) -> bool:
    try:
        result = subprocess.run(
            [path, "--version"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def which_runtime(runtime: str) -> str:
    extra: list[str] = []
    local_app = os.environ.get("LOCALAPPDATA")
    if runtime == "cursor" and local_app:
        extra.append(str(Path(local_app) / "cursor-agent"))
    if runtime in {"claude", "codex"}:
        # fnm only puts its Node programs on the PATH of terminals it set up. This folder is always there.
        homes = [os.environ.get("FNM_DIR"), *(str(Path(base) / "fnm") for base in (os.environ.get("APPDATA"), local_app) if base)]
        extra.extend(str(Path(home) / "aliases" / "default") for home in homes if home)
    search_path = os.pathsep.join(extra + [os.environ.get("PATH", "")])
    names = {
        "claude": ["claude.cmd", "claude.exe", "claude"],
        "codex": ["codex.cmd", "codex.exe", "codex"],
        "cursor": ["agent.cmd", "agent.exe", "cursor-agent.cmd", "cursor-agent"],
    }[runtime]
    seen: set[str] = set()
    for name in names:
        found = shutil.which(name, path=search_path)
        if not found or found in seen:
            continue
        seen.add(found)
        if _runtime_works(found):
            return found
    raise AgentError(f"{runtime} CLI not found or not runnable")


def pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    if os.name == "nt":
        result = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}"],
            capture_output=True,
            text=True,
            check=False,
        )
        return str(pid) in result.stdout
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def process_made(pid: int) -> str | None:
    """When a process was started, to tell it from a later one with the same number. None if it is gone or unknown."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.restype = wintypes.HANDLE
            handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return None
            try:
                made, ended, *rest = (wintypes.FILETIME() for _ in range(4))
                ok = kernel.GetProcessTimes(wintypes.HANDLE(handle), *(ctypes.byref(item) for item in (made, ended, *rest)))
                gone = ended.dwLowDateTime or ended.dwHighDateTime
                return f"{made.dwHighDateTime}:{made.dwLowDateTime}" if ok and not gone else None
            finally:
                kernel.CloseHandle(wintypes.HANDLE(handle))
        stat = Path(f"/proc/{pid}/stat")
        if stat.exists():
            return stat.read_text().rsplit(")", 1)[1].split()[19]
        done = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=5)
        return done.stdout.strip() or None
    except (OSError, subprocess.SubprocessError, IndexError):
        return None


def refresh_liveness(name: str, state: dict[str, Any]) -> dict[str, Any]:
    proc = PROCS.get(name)
    if proc is not None and proc.poll() is None:
        state["status"] = "busy"
        state["pid"] = proc.pid
        return state
    if state.get("status") == "busy" and not pid_alive(state.get("pid")):
        latest = read_state(name)
        if latest.get("status") != "busy" or latest.get("pid") != state.get("pid"):
            return latest
        if pid_alive(latest.get("pid")):
            return latest
        latest["status"] = "dead"
        latest["pid"] = None
        latest["busy_since"] = None
        latest["last_error"] = latest.get("last_error") or "process exited unexpectedly"
        write_state(name, latest)
        append_log(name, f"[{now_iso()}] DEAD: process is gone")
        return latest
    return state


def open_terminal(name: str) -> None:
    cfg = load_config()
    if os.name != "nt" or not cfg.get("open_terminals", True):
        return
    log = log_path(name)
    log.touch(exist_ok=True)
    title = f"agent:{name}"
    wt = shutil.which("wt")
    command = (
        f"$Host.UI.RawUI.WindowTitle = '{title}'; "
        f"Write-Host 'Watching {name}. Close this window freely; the agent keeps running.'; "
        f"Get-Content -LiteralPath '{log}' -Wait -Tail 80"
    )
    if wt:
        subprocess.Popen(
            [wt, "-w", "0", "new-tab", "--title", title, "powershell", "-NoExit", "-Command", command],
            cwd=str(ROOT),
        )
        return
    subprocess.Popen(
        ["powershell", "-NoExit", "-Command", command],
        cwd=str(ROOT),
        creationflags=subprocess.CREATE_NEW_CONSOLE,
    )


def start_agent(name: str, *, reopen_terminal: bool = True) -> None:
    agents = agent_configs()
    if name not in agents:
        raise AgentError(f"unknown agent: {name}")
    if agents[name].get("killed"):
        set_killed(name, False)
        agents = agent_configs()
    with lock_for(name):
        state = refresh_liveness(name, read_state(name))
        if state["status"] == "busy":
            print(f"{name} is already busy")
            return
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        log_path(name).touch(exist_ok=True)
        if state["status"] in {"stopped", "dead"} or not state.get("started_at"):
            state["started_at"] = datetime.now(timezone.utc).isoformat()
        new_cwd = str(agents[name]["cwd"])
        old_cwd = state.get("cwd")
        if old_cwd and Path(old_cwd).resolve() != Path(new_cwd).resolve():
            state["session_id"] = None
        state["cwd"] = new_cwd
        state["role"] = agents[name]["role"]
        state["instructions"] = agents[name]["instructions"]
        state["status"] = "idle"
        state["pid"] = None
        state["busy_since"] = None
        state["last_error"] = None
        write_state(name, state)
        sync_skills(agents[name])
        append_log(name, f"[{now_iso()}] START {name} ({agents[name]['runtime']}) cwd={agents[name]['cwd']}")
        if reopen_terminal and not state.get("terminal_opened"):
            open_terminal(name)
            state["terminal_opened"] = True
            write_state(name, state)
        print(f"started {name} [{agents[name]['runtime']}]")


def start_all() -> None:
    for name, agent in team_agents().items():
        if not agent.get("killed"):
            start_agent(name)


def check_model(model: str | None) -> str:
    """Model names reach claude.cmd through cmd.exe, so only plain characters are allowed."""
    model = (model or "").strip()
    if model and not MODEL_RE.match(model):
        raise AgentError(f"not a valid model name: {model}")
    return model


def check_effort(runtime: str, effort: str | None) -> str:
    effort = (effort or "").strip()
    if not effort:
        return ""
    if runtime == "cursor":
        raise AgentError("Cursor has no separate effort setting. Choose a model with the effort in its name.")
    if not EFFORT_RE.match(effort) or (runtime == "claude" and effort not in CLAUDE_EFFORTS):
        raise AgentError(f"not a valid effort: {effort}")
    return effort


def codex_models() -> list[dict[str, Any]]:
    """The models Codex offers, from the list it keeps itself."""
    try:
        cache = json.loads((Path.home() / ".codex" / "models_cache.json").read_text(encoding="utf-8"))
        return [
            {
                "id": item["slug"],
                "label": item.get("display_name") or item["slug"],
                "efforts": [level["effort"] for level in item.get("supported_reasoning_levels") or []],
                "effort": item.get("default_reasoning_level") or "",
            }
            for item in cache["models"]
            if item.get("visibility") == "list"
        ]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def default_effort(runtime: str, model: str) -> str:
    """What to say to a resumed session that should go back to the default. Only Codex sessions keep an effort."""
    if runtime != "codex":
        return ""
    try:
        config = (Path.home() / ".codex" / "config.toml").read_text(encoding="utf-8-sig")
    except (OSError, ValueError):
        config = ""
    top = re.split(r"^\s*\[", config, maxsplit=1, flags=re.MULTILINE)[0]
    own = re.search(r"^\s*model_reasoning_effort\s*=\s*[\"']([a-z]+)[\"']", top, re.MULTILINE)
    if own:
        return own[1]
    models = codex_models()
    return next((item["effort"] for item in models if item["id"] == model), models[0]["effort"] if models else "")


def default_model(runtime: str) -> str:
    """What the CLI uses when no model is given, as far as its settings say."""
    if runtime == "claude":
        try:
            settings = json.loads((Path.home() / ".claude" / "settings.json").read_text(encoding="utf-8"))
            return check_model(settings.get("model")) or "default"
        except (OSError, ValueError, AttributeError, AgentError):
            return "default"
    return "auto" if runtime == "cursor" else ""


def list_models(runtime: str) -> dict[str, Any]:
    """Models to offer for a runtime. Codex and Cursor report their own."""
    models: list[dict[str, Any]] = []
    efforts: list[str] = []  # For the default model and names typed by hand.
    if runtime == "claude":
        efforts = CLAUDE_EFFORTS
        # Aliases: each one follows the newest version.
        models = [{"id": name, "label": name.capitalize()} for name in ("opus", "sonnet", "haiku", "fable")]
    elif runtime == "codex":
        models = codex_models()
        if models:
            efforts = [level for level in models[0]["efforts"] if all(level in item["efforts"] for item in models)]
    elif runtime == "cursor":
        saved = CURSOR_MODELS.get("models")
        if not saved or time.monotonic() - CURSOR_MODELS["at"] > 3600:
            try:
                out = subprocess.run(
                    [which_runtime("cursor"), "models"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=30,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                ).stdout
                found = re.findall(r"^(\S+) - (.+)$", out, re.MULTILINE)
                saved = [
                    {"id": name, "label": re.sub(r"\s*\((?:current|default|, )+\)|\u200b", "", label).strip()}
                    for name, label in found
                    if MODEL_RE.match(name)
                ]
            except (OSError, subprocess.SubprocessError, AgentError):
                saved = saved or []
            if saved:
                CURSOR_MODELS.update(models=saved, at=time.monotonic())
        models = saved
    else:
        raise AgentError("provider must be claude, codex, or cursor")
    try:
        which_runtime(runtime)
        available = True
    except AgentError:
        available = False
    return {"models": models, "default": default_model(runtime), "available": available, "efforts": efforts}


def with_model(agent: dict[str, Any]) -> dict[str, Any]:
    """The agent as its next turn runs: a chat's own provider and model win over the agent's usual ones."""
    if agent.get("chat"):
        choice = (chats.get_chat(agent["chat"]).get("models") or {}).get(agent["copy_of"] or agent["alias"])
        if choice:
            # What the chat leaves open follows the agent's usual settings, which only fit its own provider.
            usual = agent if choice["runtime"] == agent["runtime"] else {}
            return {
                **agent,
                "runtime": choice["runtime"],
                "model": choice["model"] or usual.get("model") or "",
                "effort": choice.get("effort") or usual.get("effort") or "",
            }
    return {**agent, "model": agent.get("model") or "", "effort": agent.get("effort") or ""}


def model_for(agent: dict[str, Any]) -> str:
    return with_model(agent)["model"]


def session_for(agent: dict[str, Any], state: dict[str, Any], runtime: str) -> tuple[str | None, bool]:
    """The session to resume, and whether the agent has to catch up because it moved to another provider."""
    session_id = state.get("session_id")
    if not session_id:
        return None, bool(state.get("switched"))
    # Sessions saved before chats could choose a provider belong to the agent's own one.
    if (state.get("session_runtime") or agent["runtime"]) != runtime:
        return None, True
    return session_id, False


def full_access() -> bool:
    """Agents skip every permission check only if the user set "permissions": "full" in agents.json."""
    return load_config().get("permissions") == "full"


def build_command(agent: dict[str, Any], prompt: str, session_id: str | None) -> list[str]:
    from . import browser  # these import this module
    from . import mcps

    runtime = agent["runtime"]
    binary = which_runtime(runtime)
    cwd = str(agent["cwd"])
    model, effort = agent.get("model"), agent.get("effort")
    mcp_args = [*mcps.launch_args(runtime), *browser.launch_args(agent)]
    # Claude takes every word up to the next option as a folder, so these never come last.
    more = [part for path in agent.get("further") or [] for part in ("--add-dir", path)]
    if runtime == "claude":
        cmd = [
            binary,
            "--output-format",
            "stream-json",
            "--verbose",
            *more,
            "--permission-mode",
            "bypassPermissions" if full_access() else "auto",
            *mcp_args,
        ]
        if model:
            cmd.extend(["--model", model])
        if effort:
            cmd.extend(["--effort", effort])
        if session_id:
            cmd.extend(["--resume", session_id])
        cmd.append("-p")
        if prompt:
            cmd.append(prompt)
        return cmd
    if runtime == "codex":
        cmd = [
            binary,
            "exec",
            "--json",
            "--skip-git-repo-check",
            "--approve-for-me",
            "-C",
            cwd,
            *more,
            *mcp_args,
        ]
        if model:
            cmd.extend(["--model", model])
        if effort:
            cmd.extend(["-c", f"model_reasoning_effort={effort}"])
        if session_id:
            cmd.extend(["resume", session_id, prompt])
        else:
            cmd.append(prompt)
        if agent.get("pictures"):
            # It can take every word that follows, so it comes last. When a session goes on, it takes only one.
            cmd.extend(part for path in agent["pictures"] for part in ("--image", path))
        return cmd
    if runtime == "cursor":
        cmd = [
            binary,
            "-p",
            "--force" if full_access() else "--auto-review",
            "--trust",
            "--output-format",
            "stream-json",
            "--workspace",
            cwd,
            *more,
            *mcp_args,
        ]
        if model:
            cmd.extend(["--model", model])
        if session_id:
            cmd.extend(["--resume", session_id])
        cmd.append(prompt)
        return cmd
    raise AgentError(f"unsupported runtime: {runtime}")


def extract_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = [extract_text(item) for item in value]
        return "".join(part for part in parts if part)
    if isinstance(value, dict):
        for key in ("text", "result", "message", "content"):
            if key in value:
                text = extract_text(value[key])
                if text:
                    return text
    return ""


def tool_line(tool: str, args: Any) -> str:
    """One readable line for a tool an agent used, such as "Bash: npm test"."""
    if tool.startswith("mcp__"):
        tool = " ".join(part for part in tool.split("__")[1:] if part)
    args = args if isinstance(args, dict) else {}
    keys = ("command", "file_path", "path", "pattern", "globPattern", "query", "url", "skill", "description", "prompt")
    detail = next((str(args[key]) for key in keys if args.get(key)), "")
    detail = " ".join(detail.split())
    return f"{tool}: {detail[:499]}…" if len(detail) > 500 else f"{tool}: {detail}" if detail else tool


def tools_used(event: dict[str, Any]) -> list[str]:
    """The tools in one Claude Code or Cursor event."""
    if event.get("type") == "assistant":
        message = event.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        blocks = content if isinstance(content, list) else []
        return [tool_line(str(item.get("name") or "tool"), item.get("input")) for item in blocks if isinstance(item, dict) and item.get("type") == "tool_use"]
    if event.get("subtype") == "completed":
        return []  # Cursor reports each tool twice.
    call = event.get("tool_call") or event.get("tool_name") or event.get("name") or "tool"
    if not isinstance(call, dict):
        return [str(call)]
    kind = next((key for key in call if key.endswith("ToolCall")), None)
    if not kind:
        return [tool_line(str(call.get("name") or "tool"), call.get("args"))]
    detail = call[kind] if isinstance(call[kind], dict) else {}
    return [tool_line(kind.removesuffix("ToolCall").capitalize(), detail.get("args"))]


def handle_event(name: str, runtime: str, event: dict[str, Any], state: dict[str, Any]) -> None:
    session_id = (
        event.get("session_id")
        or event.get("thread_id")
        or event.get("conversation_id")
        or (event.get("session") or {}).get("id")
    )
    if session_id:
        state["session_id"] = session_id

    etype = event.get("type")
    if runtime == "codex":
        if etype == "thread.started" and event.get("thread_id"):
            state["session_id"] = event["thread_id"]
            append_log(name, f"[{now_iso()}] session {event['thread_id']}")
        elif etype == "item.completed":
            item = event.get("item") or {}
            item_type = item.get("type") or item.get("item_type")
            if item_type in {"agent_message", "assistant_message"}:
                text = item.get("text") or extract_text(item)
                if text:
                    state["last_reply"] = text
                    append_log(name, f"[{now_iso()}] {name}: {text}")
            elif item_type == "command_execution":
                append_log(name, f"[{now_iso()}] tool: {tool_line('Shell', item)}")
            elif item_type == "file_change":
                paths = [str(change["path"]) for change in item.get("changes") or [] if isinstance(change, dict) and change.get("path")]
                append_log(name, f"[{now_iso()}] tool: {tool_line('Edit', {'path': ', '.join(paths)})}")
            elif item_type == "mcp_tool_call":
                tool = " ".join(str(item[key]) for key in ("server", "tool") if item.get(key)) or "tool"
                append_log(name, f"[{now_iso()}] tool: {tool_line(tool, item.get('arguments'))}")
            elif item_type == "web_search":
                append_log(name, f"[{now_iso()}] tool: {tool_line('Web search', item)}")
        elif etype in {"turn.failed", "error"}:
            err = extract_text(event.get("error") or event) or json.dumps(event)
            state["last_error"] = err
            append_log(name, f"[{now_iso()}] ERROR: {err}")
        return

    if etype == "system" and event.get("subtype") == "init":
        append_log(name, f"[{now_iso()}] session {state.get('session_id') or '?'}")
        return
    if etype == "assistant":
        text = extract_text(event.get("message") or event)
        if text:
            state["last_reply"] = text
            append_log(name, f"[{now_iso()}] {name}: {text}")
        for line in tools_used(event):
            append_log(name, f"[{now_iso()}] tool: {line}")
        return
    if etype == "tool_call":
        for line in tools_used(event):
            append_log(name, f"[{now_iso()}] tool: {line}")
        return
    if etype == "result":
        text = event.get("result") or extract_text(event)
        if text:
            text = text if isinstance(text, str) else extract_text(text)
            last = (state.get("last_reply") or "").strip()
            # Cursor joins all messages of the turn without a break, which hides a command in the last one.
            # As with the other providers, only the last message is the reply.
            if not (runtime == "cursor" and last and text.rstrip().endswith(last)):
                state["last_reply"] = text
        if event.get("is_error"):
            state["last_error"] = state.get("last_reply") or "run failed"
            append_log(name, f"[{now_iso()}] ERROR: {state['last_error']}")
        return
    if etype == "error":
        err = extract_text(event) or json.dumps(event)
        state["last_error"] = err
        append_log(name, f"[{now_iso()}] ERROR: {err}")


def pictures_for(agent: dict[str, Any], prompt: str) -> list[str]:
    """Pictures named in this message, for a provider that takes them beside the text. The others open them from the path."""
    if agent["runtime"] != "codex" or not agent.get("chat"):
        return []
    found: list[str] = []
    for item in (chat_loop(agent["chat"]) or {}).get("files") or []:
        path = item["path"]
        # A comma would split the path in two. The command has a limited length. In both cases the path in the text is left.
        if Path(path).suffix.lower() in attachments.PICTURES and f"`{path}`" in prompt and "," not in path and path not in found and sum(map(len, [*found, path])) < 2000 and Path(path).is_file():
            found.append(path)
    return found


class Ending:
    """Tells when an agent has finished, although a command it started in the background still runs.

    Claude Code stays open for such a command, up to 10 minutes. After that it takes one more turn, whose short message
    would replace the report. That's right for an agent that waits for its tests, but a forgotten server holds up the chat.
    So the agent's own words decide: with a STATUS line, a question or a command of the master, it has finished.
    """

    def __init__(self, agent: dict[str, Any]) -> None:
        self.agent, self.master = agent, is_orchestrator(agent)
        try:
            self.shift = bool(self.master and agent.get("chat") and chats.get_chat(str(agent["chat"])).get("worker"))  # of a scheduled worker
        except chats.ChatError:
            self.shift = False  # the chat was deleted
        self.tasks: list[dict[str, Any]] = []
        self.reply = ""  # the last one with which the agent had finished
        self.due: float | None = None

    def finished(self, text: str) -> str:
        """How the agent finished with this reply: with a report, or with a question or command, to which nothing can be added.

        "end" is an answer without DONE that ends a scheduled worker's shift.
        """
        if self.master:
            if self.agent.get("chat") and flows.STEER_RE.search(text):
                return "command"
            said = commands.parse_chat_reply(text) if self.agent.get("chat") else parse_orchestrator_reply(text)
            if said:
                return "report" if said["kind"] == "done" else "command"
            if self.shift:
                from . import shifts  # it needs this module

                return "end" if shifts.has_ended(text) else ""
            return ""
        if self.agent.get("chat") and commands.find_question(text):
            return "command"
        return "report" if FINISHED_RE.search(text) else ""

    def see(self, event: dict[str, Any], state: dict[str, Any]) -> None:
        """Follow the agent's output. The state already has what the event says."""
        kind = (event.get("type"), event.get("subtype"))
        if kind == ("system", "background_tasks_changed"):
            self.tasks = [task for task in event.get("tasks") or [] if isinstance(task, dict)]
            if not self.tasks:
                self.due = None  # it exits by itself, or has something to add
        elif kind == ("system", "init") or kind[0] in {"assistant", "user"}:
            self.due = None  # a further turn, because a command has ended
        elif kind[0] == "result" and not event.get("is_error"):
            said = state.get("last_reply") or ""
            again = self.finished(said)
            if said != self.reply and self.finished(self.reply) in {"report", "end"} and not (self.master and again in {"report", "command"}):
                self.reply = self.added(said)
            elif again:
                self.reply = said
            if self.reply:
                state["last_reply"] = self.reply
            # Subagents and the like are the agent's own work, so they are always waited for.
            if again and self.tasks and all(task.get("task_type") == "local_bash" for task in self.tasks):
                self.due = time.monotonic() + LEFT_SECONDS

    def added(self, said: str) -> str:
        """The report with what the agent said later."""
        if self.shift:
            from . import shifts  # it needs this module

            return shifts.add(self.reply, said)
        return f"{self.reply}\n\n{said}"

    def left(self) -> str:
        return "; ".join(flatten_prompt(str(task.get("description") or "a command"))[:100].rstrip(".") for task in self.tasks)


def end_finished(proc: subprocess.Popen[str]) -> None:
    """End an agent that has finished, together with the commands it left running."""
    if os.name != "nt":
        # Its commands can have process groups of their own. Asked politely, Claude Code ends them itself.
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(5)
        except (OSError, subprocess.TimeoutExpired):
            pass
    end_process(proc.pid)


def run_turn(name: str, prompt: str) -> None:
    from . import browser  # these import this module
    from . import mcps

    run = getattr(TURN, "run", None)
    prompt = blank(prompt)  # What the user or an agent pasted: the agent sees the variable's name instead.
    agents = agent_configs()
    agent = agents[name]
    if agent.get("chat") and not is_current(name, run):
        return  # stopped before it began
    state = read_state(name)
    chosen = with_model(agent)
    session_id, switched = session_for(agent, state, chosen["runtime"])
    if state.get("cwd") and Path(state["cwd"]).resolve() != agent["cwd"]:
        session_id = None
    if chosen["runtime"] != agent["runtime"]:
        sync_skills(chosen)
    agent, model = {**chosen, "switched": switched}, chosen["model"]
    if not model and session_id and state.get("model"):
        # A resumed session keeps its last model, so going back to the default must be said.
        model = default_model(agent["runtime"])
    effort = agent["effort"]
    if not effort and session_id and state.get("effort"):
        effort = default_effort(agent["runtime"], model)
    agent = {**agent, "model": model, "effort": effort}
    if agent.get("chat"):
        chat = chats.get_chat(agent["chat"])
        agent["further"] = other_folders(chat)
        attached = chat.get("attachments")
        if attached and Path(attached).is_dir() and not Path(attached).is_relative_to(agent["cwd"]):
            agent["further"].append(attached)
        agent["pictures"] = pictures_for(agent, prompt)
        loop = loop_waiting_on(name)
        if flows.running(loop) and loop.get("jobs"):
            agent["browser"] = flows.step_of(loop["flow"]).get("browser", True)
    place = variables_place(agent)
    values, lost = variables.given("agents", place)
    env, agent["variables"], agent["withheld"] = variables.for_agent(agent["runtime"], browser.environment(agent) or dict(os.environ), values)
    if lost:
        tell_lost(agent, lost)
    wrapped = role_prompt(agent, prompt)
    # claude.cmd goes through cmd.exe, which cuts off at 8191 characters, so Claude reads stdin.
    piped = wrapped if agent["runtime"] == "claude" else None
    too_long = lambda text: len(text) > PROMPT_LIMIT or len(subprocess.list2cmdline(build_command(agent, text, session_id))) > COMMAND_LIMIT  # noqa: E731
    if not piped and (too_long(wrapped) or tags.QUOTED in prompt):  # on one line, code would be unreadable
        task_file = team.artifact_dir(name, "current", agent.get("project")) / "TASK.md"
        task_file.write_text(prompt, encoding="utf-8")
        told = "Read all of it first, then do what it says."
        short = role_prompt(agent, f"Your full message is in the file {task_file}. {told}")
        if too_long(short):
            # Memories and folders can fill a command on their own. So everything goes into the file.
            task_file.write_text(role_prompt(agent, prompt, in_file=True), encoding="utf-8")
            short = f"You are agent '{agent['alias']}' with role '{agent['role']}' in a stationcrew team. Your instructions and your message are in the file {task_file}. {told}"
            if is_orchestrator(agent):
                # Read as a mere task, some would do it all themselves, with helpers the user can't see.
                short += (
                    " Your reply must be a controller command described there, such as HANDOFF or DONE:. "
                    "HANDOFF is the only way to give work to others: never start subagents of your own, because the user can't see them."
                )
        wrapped = short
    mcps.prepare(agent["runtime"], agent["cwd"])
    cmd = build_command(agent, "" if piped else wrapped, session_id)
    append_log(name, f"[{now_iso()}] YOU: {prompt}")
    raw_path(name).parent.mkdir(parents=True, exist_ok=True)

    creationflags = 0
    if os.name == "nt":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP

    proc = subprocess.Popen(
        cmd,
        cwd=str(agent["cwd"]),
        stdin=subprocess.PIPE if piped else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creationflags,
        env=env,
        start_new_session=os.name != "nt",  # so that stopping it also stops what it started
    )
    PROCS[name] = proc
    made = process_made(proc.pid)
    with lock_for(name):
        state = read_state(name)
        state["status"] = "busy"
        state["pid"] = proc.pid
        state["pid_made"] = made
        state["busy_since"] = datetime.now(timezone.utc).isoformat()
        state["cwd"] = str(agent["cwd"])
        state["session_id"] = session_id
        state["session_runtime"] = agent["runtime"]
        state["switched"] = switched
        state["model"] = model or None
        state["effort"] = effort or None
        state["last_message"] = prompt
        state["last_error"] = None
        # Otherwise a failed turn would be read as a repeat of the previous reply.
        state["last_reply"] = None
        if is_run(state, run):
            write_state(name, state)

    if agent.get("chat") and not is_current(name, run):
        # The user pressed Stop while this process was starting.
        end_process(proc.pid)
        with lock_for(name):
            state = read_state(name)
            if is_run(state, run):
                state["status"] = "stopped"
                write_state(name, state)

    lines: queue.Queue[str | None] = queue.Queue()

    def pump() -> None:
        # A program the agent started can hold the output open long after the agent is gone, so nobody waits for this thread.
        assert proc.stdout is not None
        with proc.stdout:
            for line in proc.stdout:
                lines.put(line)
        lines.put(None)

    threading.Thread(target=pump, daemon=True).start()
    LIFE[name] = life = {"run": run, "silent": 0.0}
    if piped and proc.stdin is not None:
        try:
            proc.stdin.write(piped)
            proc.stdin.close()
        except OSError:
            pass  # The process already exited; its exit code is handled below.
    looked = time.monotonic()
    ending, ended = Ending(agent), False
    with raw_path(name).open("a", encoding="utf-8") as raw:
        while True:
            if ending.due and time.monotonic() >= ending.due and proc.poll() is None:
                ended = True
                end_finished(proc)
                break
            try:
                line = lines.get(timeout=min(LOOK_SECONDS, max(0.01, ending.due - time.monotonic())) if ending.due else LOOK_SECONDS)
            except queue.Empty:
                if proc.poll() is not None:
                    break
                looked = count_silence(name, life, looked)
                continue
            if line is None:
                break
            life["silent"], looked = 0.0, time.monotonic()
            line = blank(line)
            raw.write(line)
            raw.flush()
            stripped = line.strip()
            if not stripped:
                continue
            try:
                event = json.loads(stripped)
            except json.JSONDecodeError:
                append_log(name, f"[{now_iso()}] {stripped}")
                continue
            with lock_for(name):
                state = read_state(name)
                if is_run(state, run):
                    handle_event(name, agent["runtime"], event, state)
                    ending.see(event, state)
                    write_state(name, state)

    while proc.poll() is None:  # it may close its output and still hang
        try:
            proc.wait(LOOK_SECONDS)
        except subprocess.TimeoutExpired:
            looked = count_silence(name, life, looked)
    code = 0 if ended else proc.returncode
    # Asked before anything is locked, because the provider may take a while to answer.
    signed_out = agent["runtime"] if code and agent.get("chat") and is_current(name, run) and is_signed_out(agent["runtime"]) else ""
    if LIFE.get(name) is life:
        LIFE.pop(name)
    with lock_for(name):
        state = read_state(name)
        if PROCS.get(name) is proc:
            PROCS.pop(name)
        if not is_run(state, run):
            return
        state["pid"] = None
        state["busy_since"] = None
        state["signed_out"] = signed_out
        stopped, left = state.get("status") == "stopped", ""
        if ending.reply:
            state["last_reply"] = ending.reply  # not what it was saying when it was ended
        if stopped:
            pass
        elif code == 0:
            state["status"] = "idle"
            state["last_error"] = None
            if ended:
                left = f"{agent['alias']} had finished, so stationcrew stopped what it had left running in the background: {ending.left()}."
                append_log(name, f"[{now_iso()}] {left}")
                if not ending.master and ending.finished(ending.reply) == "report":
                    # Its report may say that a server still runs, and the master must know better.
                    state["last_reply"], left = f"{ending.reply}\n\n({left})", ""
            append_log(name, f"[{now_iso()}] DONE")
        else:
            state["status"] = "dead"
            state["last_error"] = state.get("last_error") or f"exit code {code}"
            append_log(name, f"[{now_iso()}] EXIT {code}")
        write_state(name, state)
    if left and agent.get("chat"):
        chats.append_event(agent["chat"], "note", "controller", left)
    if stopped:
        stop_loop_if_waiting(name, f"{name} was stopped", run)
    else:
        continue_loop(name, run=run)


def variables_place(agent: dict[str, Any]) -> str:
    """Whose variables an agent gets: those of its chat's project, or of the folder it works in."""
    chat = chats.get_chat(agent["chat"]) if agent.get("chat") else None
    if chat and find_project(load_config(), chat.get("group")):
        return f"project:{chat['group']}"
    return str((chat["project"] if chat else agent.get("project") or current_project()) or "")


def tell_lost(agent: dict[str, Any], names: list[str]) -> None:
    text = f"{', '.join(names)}: {'this value' if len(names) == 1 else 'these values'} couldn’t be read, so {agent['alias']} works without. Replace it under Connections, Variables, or unlock {variables.store_name()}."
    append_log(agent["name"], f"[{now_iso()}] ERROR: {text}")
    if agent.get("chat") and not any(event["text"] == text for event in chats.read_events(agent["chat"])):
        chats.append_event(agent["chat"], "note", "controller", text)


def variables_text(agent: dict[str, Any]) -> str:
    text = ""
    if agent.get("variables"):
        text = (
            f" The user saved these environment variables for you, and your commands have them: {', '.join(agent['variables'])}. "
            "The programs you run may use them as usual. Refer to them by name, and don't display, copy or save the values yourself."
        )
        if agent["runtime"] == "claude" and (own := [name for name in agent["variables"] if name.upper().startswith(variables.OWN["claude"])]):
            text += f" In PowerShell, read {', '.join(f'$env:{name} from $env:{variables.FOR_COMMANDS}{name}' for name in own)}."
    if agent.get("withheld"):
        text += f" The user also saved {', '.join(agent['withheld'])}, but you can't get that one, because {provider_name(agent['runtime'])} would sign in with it."
    return text


def is_signed_out(runtime: str) -> bool:
    from . import providers  # it imports this module

    try:
        return providers.signed_out(runtime)
    except Exception:  # an unclear answer must not hide the failure itself
        return False


def provider_name(runtime: str) -> str:
    return next((item.name for item in PROVIDERS if item.id == runtime), runtime)


def sign_of_life(name: str) -> None:
    """An agent did something that its output does not show, such as using the browser."""
    if life := LIFE.get(name):
        life["silent"] = 0.0


def count_silence(name: str, life: dict[str, Any], looked: float) -> float:
    """Add the time since the last look. Returns when that was."""
    now = time.monotonic()
    before = life["silent"]
    # After the computer slept, the time asleep does not count.
    life["silent"] = before + min(now - looked, LOOK_SECONDS * 2)
    if before < SILENT_SECONDS <= life["silent"]:
        append_log(name, f"[{now_iso()}] SILENT: no sign of life for {SILENT_SECONDS // 60} minutes")
        if load_config().get("restart_silent"):
            # In another thread, because the new run waits for this one to end.
            threading.Thread(target=restart_silent, args=(name, life["run"]), daemon=True).start()
    return now


def last_tool(name: str) -> str:
    """What an agent was doing when it was last heard of."""
    path = log_path(name)
    if not path.exists():
        return ""
    with path.open("rb") as fh:
        fh.seek(max(0, fh.seek(0, 2) - 20_000))
        text = fh.read().decode("utf-8", errors="replace")
    found = re.findall(r"(?m)^\[\d\d:\d\d:\d\d\] tool: (.+)$", text[text.rfind("] YOU: ") + 1 :].replace("\r", ""))
    return found[-1][:200] if found else ""


def flatten_prompt(text: str) -> str:
    """The same text without line breaks. Other spaces stay, because they can be part of a file's name."""
    return re.sub(r"\s*[\r\n]\s*", " ", text).strip()


def skill_roots(project: Path | None = None) -> list[tuple[Path, set[str]]]:
    home = Path.home()
    roots: list[tuple[Path, set[str]]] = [
        (ROOT / "skills", {"claude", "codex", "cursor"}),
        (ROOT / ".claude" / "skills", {"claude"}),
        (ROOT / ".agents" / "skills", {"codex", "claude"}),
        (ROOT / ".cursor" / "skills", {"cursor"}),
        (home / ".claude" / "skills", {"claude"}),
        (home / ".agents" / "skills", {"codex", "claude", "cursor"}),
        (home / ".cursor" / "skills", {"cursor"}),
        (home / ".cursor" / "skills-cursor", {"cursor"}),
    ]
    for item in load_config().get("skill_dirs", []):
        roots.append((Path(item), {"claude", "codex", "cursor"}))
    project = project or current_project()
    return roots + folder_skills(project) if project is not None else roots


def folder_skills(folder: Path) -> list[tuple[Path, set[str]]]:
    """Where a project's folder keeps skills, and which providers look there."""
    return [
        (folder / ".claude" / "skills", {"claude"}),
        (folder / ".agents" / "skills", {"codex", "claude"}),
        (folder / ".cursor" / "skills", {"cursor"}),
    ]


def parse_skill(skill_md: Path) -> dict[str, str]:
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    name = skill_md.parent.name
    description = ""
    body = text
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            front = text[3:end]
            body = text[end + 4 :]
            lines = front.splitlines()
            index = 0
            while index < len(lines):
                line = lines[index]
                if line.startswith("name:"):
                    name = line.split(":", 1)[1].strip().strip("\"'") or name
                elif line.startswith("description:"):
                    description = line.split(":", 1)[1].strip().strip("\"'")
                    if description in {">", "|", ">-", "|-"}:
                        chunks: list[str] = []
                        index += 1
                        while index < len(lines) and (lines[index].startswith(" ") or lines[index].startswith("\t") or not lines[index].strip()):
                            if lines[index].strip():
                                chunks.append(lines[index].strip())
                            index += 1
                        description = " ".join(chunks)
                        continue
                index += 1
    if not description:
        for line in body.splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                description = stripped
                break
    return {
        "name": name,
        "description": description,
        "path": str(skill_md.parent),
    }


def skill_folders(root: Path) -> list[Path]:
    """Every folder with a skill. rglob passes over symbolic links, so linked skills are looked up on their own."""
    found = {path.parent for path in root.rglob("SKILL.md") if ".trash" not in path.parts}
    try:
        found |= {path for path in root.iterdir() if path.is_symlink() and (path / "SKILL.md").is_file()}
    except OSError:
        pass
    return sorted(found)


def list_skills(runtime: str | None = None, project: str | None = None, further: list[str] | None = None) -> list[dict[str, str]]:
    """The user's own skills, and those in the project's folder. Those only in one of its further folders also say which: "folder"."""
    found: dict[str, dict[str, str]] = {}
    roots = [(*root, "") for root in skill_roots(Path(project) if project else None)]
    for root, runtimes, folder in [*roots, *((*root, path) for path in further or [] for root in folder_skills(Path(path)))]:
        if runtime and runtime not in runtimes:
            continue
        if not root.exists():
            continue
        for path in skill_folders(root):
            skill = parse_skill(path / "SKILL.md")
            skill["source"] = str(root)
            skill["runtimes"] = ",".join(sorted(runtimes))
            if folder:
                skill["folder"] = folder
            found.setdefault(skill["name"], skill)
    return [found[name] for name in sorted(found)]


def is_managed_workspace(path: Path) -> bool:
    try:
        path.resolve().relative_to((ROOT / "workspace").resolve())
        return True
    except ValueError:
        return False


def sync_skills(agent: dict[str, Any]) -> None:
    if not is_managed_workspace(agent["cwd"]):
        return
    runtime = agent["runtime"]
    dest_root = {
        "claude": agent["cwd"] / ".claude" / "skills",
        "codex": agent["cwd"] / ".agents" / "skills",
        "cursor": agent["cwd"] / ".cursor" / "skills",
    }[runtime]
    dest_root.mkdir(parents=True, exist_ok=True)
    for skill in list_skills(runtime):
        src = Path(skill["path"])
        dest = dest_root / skill["name"]
        if dest.exists() or not src.exists():
            continue
        if dest.is_symlink():
            dest.unlink()  # the skill it led to was moved or removed
        try:
            os.symlink(src, dest, target_is_directory=True)
        except OSError:
            shutil.copytree(src, dest)


def is_orchestrator(agent: dict[str, Any]) -> bool:
    return agent["name"] == "orchestrator" or agent.get("role", "").strip().lower() == "orchestrator"


def find_orchestrator() -> str | None:
    for name, agent in team_agents().items():
        if not agent.get("killed") and is_orchestrator(agent):
            return name
    return None


def default_provider(master: dict[str, Any] | None = None) -> str:
    """The provider for agents created without one: the user's default, or else the master's."""
    chosen = load_config().get("default_provider")
    if chosen in RUNTIMES:
        return chosen
    if master is None and (name := find_orchestrator()):
        master = require_agent(name)
    return with_model(master)["runtime"] if master else PROVIDERS[0].id


def agent_is_busy(name: str) -> bool:
    state = refresh_liveness(name, read_state(name))
    return state.get("status") == "busy"


def agent_in_active_loop(name: str) -> bool:
    for loop in read_loops():
        if loop.get("active") and name in {loop.get("orchestrator"), *waiting_names(loop)}:
            return True
    return False


def agent_is_free(name: str) -> bool:
    agent = agent_configs().get(name)
    if not agent or agent.get("killed"):
        return False
    return not agent_is_busy(name) and not agent_in_active_loop(name)


def spawn_clone(source_name: str) -> str:
    source = require_agent(source_name)
    role = str(source.get("role") or "").strip().lower()
    for name, agent in team_agents().items():
        if name == source_name or agent.get("killed"):
            continue
        if str(agent.get("role") or "").strip().lower() == role and agent_is_free(name):
            return name
    base = re.sub(r"\d+$", "", source_name) or source_name
    for index in range(2, 21):
        candidate = f"{base}{index}"
        existing = agent_configs().get(candidate)
        if existing and not existing.get("killed"):
            continue
        create_agent(
            candidate,
            source["runtime"],
            source.get("role") or "assistant",
            source.get("instructions") or "",
            model=source.get("model") or "",
            effort=source.get("effort") or "",
        )
        log_loop(source_name, f"SPAWN {candidate} from {source_name}")
        return candidate
    raise AgentError(f"could not spawn another {source_name}")


def acquire_orchestrator() -> str:
    live = [
        name
        for name, agent in team_agents().items()
        if not agent.get("killed") and is_orchestrator(agent)
    ]
    if not live:
        raise AgentError("no live orchestrator; create one or message an agent directly")
    for name in live:
        if agent_is_free(name):
            return name
    return spawn_clone(live[0])


def resolve_handoff_target(name: str, orchestrator: str) -> str:
    if name not in team_agents():
        for candidate, agent in team_agents().items():
            role = str(agent.get("role") or "").strip().lower()
            if agent.get("killed"):
                continue
            if candidate == name or name in role or role == name:
                name = candidate
                break
        else:
            raise AgentError(f"unknown handoff target: {name}")
    agent = require_agent(name)
    if agent.get("killed"):
        raise AgentError(f"handoff target is killed: {name}")
    if name == orchestrator:
        raise AgentError("orchestrator cannot hand off to itself")
    if agent_is_free(name):
        return name
    return spawn_clone(name)


def send_master(prompt: str) -> None:
    prompt = prompt.strip()
    if not prompt:
        raise AgentError("message is empty")
    parsed = commands.parse_user_command(prompt)
    if parsed:
        team.append_timeline("user", "you", prompt)
        result = execute_command(parsed, source="user")
        team.append_timeline("command", parsed.get("agent") or "team", result)
        return
    orchestrator = acquire_orchestrator()
    if goal_needs_openai_key(prompt) and not secret_is_set("OPENAI_API_KEY", str(current_project() or "")):
        append_log(orchestrator, f"[{now_iso()}] YOU: {prompt}")
        loop_id = start_loop(orchestrator, prompt)
        finish_loop_ask(loop_id, orchestrator, setup_key_ask())
        return
    send_message(orchestrator, prompt, source="master")


def execute_command(parsed: dict[str, str], *, source: str = "loop") -> str:
    kind = parsed.get("kind") or ""
    agent = (parsed.get("agent") or "").strip()
    text = (parsed.get("text") or parsed.get("task") or "").strip()
    command = parsed.get("command") or kind.upper()
    if kind == "kill":
        if not agent:
            raise AgentError(f"{command} needs an agent name")
        kill_agent(agent)
        return f"{command} {agent}: archived"
    if kind == "restore":
        if not agent:
            raise AgentError(f"{command} needs an agent name")
        restore_agent(agent)
        return f"{command} {agent}: restored"
    if kind == "respawn":
        if not agent:
            raise AgentError(f"{command} needs an agent name")
        respawn_agent(agent)
        return f"{command} {agent}: respawned"
    if kind == "create":
        if not agent:
            raise AgentError(f"{command} needs an agent name")
        runtime = (parsed.get("runtime") or "").strip().lower() or default_provider()
        role = (parsed.get("role") or agent).strip() or agent
        instructions = (parsed.get("instructions") or text).strip()
        try:
            create_agent(agent, runtime, role, instructions)
            result = f"{command} {agent}: created ({runtime}, {role})"
        except AgentError as exc:
            if "already exists" not in str(exc):
                raise
            result = f"{command} {agent}: already exists"
        return result
    if kind == "update":
        if not agent:
            raise AgentError(f"{command} needs an agent name")
        update_agent(agent, role=parsed.get("role") or "", instructions=parsed.get("instructions") or text)
        return f"{command} {agent}: updated"
    if kind == "commands":
        return commands.commands_text()
    if kind == "setcommand":
        target = (parsed.get("target") or "").strip().upper()
        if not target:
            raise AgentError(f"{command} needs a command name")
        existing = next((item for item in commands.load_commands() if item["name"] == target), None)
        action = (parsed.get("action") or (existing or {}).get("action") or "").strip().lower()
        if not action:
            raise AgentError(f"{command} needs ACTION")
        enabled_raw = parsed.get("enabled")
        item = {
            "name": target,
            "action": action,
            "usage": parsed.get("usage") or (existing or {}).get("usage") or target,
            "help": parsed.get("help") or (existing or {}).get("help") or "",
            "enabled": True if enabled_raw in (None, "") else enabled_raw == "true",
        }
        if existing and enabled_raw in (None, ""):
            item["enabled"] = existing.get("enabled", True)
        try:
            commands.upsert_command(item)
        except commands.CommandError as exc:
            raise AgentError(str(exc)) from exc
        return f"{command} {target}: saved"
    if kind == "memory":
        if text:
            team.write_memory(text)
            return f"{command}: saved"
        current = team.read_memory()
        return current or f"{command}: empty"
    if kind == "pause":
        pause_loop()
        return f"{command}: pause requested"
    if kind == "resume":
        unpause_loop()
        return f"{command}: resumed"
    if kind == "stop":
        stop_loop(f"stopped by {command}", outcome="stopped")
        return f"{command}: stopped"
    if source == "user" and kind in {"handoff", "done", "ask"}:
        orchestrator = find_orchestrator()
        if not orchestrator:
            raise AgentError("no live orchestrator; create one or message an agent directly")
        send_message(orchestrator, f"{command} {agent} {text}".strip())
        return f"{command}: sent to {orchestrator}"
    raise AgentError(f"cannot execute command: {command}")


def read_windows_env(name: str) -> str:
    if os.name != "nt":
        return ""
    import winreg  # only exists on Windows

    locations = (
        (winreg.HKEY_CURRENT_USER, r"Environment"),
        (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
    )
    for root, path in locations:
        try:
            with winreg.OpenKey(root, path) as key:
                value, _kind = winreg.QueryValueEx(key, name)
        except OSError:
            continue
        text = str(value or "").strip()
        if text:
            return text
    return ""


def secret_is_set(name: str, place: str = "") -> bool:
    if name in variables.names("agents", place):
        return True
    if (os.environ.get(name) or "").strip():
        return True
    return bool(read_windows_env(name))


def required_keys_for_agent(agent: dict[str, Any]) -> list[str]:
    role = str(agent.get("role") or "").lower()
    if "image" in role and "generat" in role:
        return ["OPENAI_API_KEY"]
    return []


def missing_keys_for_agent(name: str) -> list[str]:
    agent = require_agent(name)
    return [key for key in required_keys_for_agent(agent) if not secret_is_set(key, variables_place(agent))]


def goal_needs_openai_key(text: str) -> bool:
    lowered = text.lower()
    return any(token in lowered for token in ("chatgpt", "openai", "dall-e", "dalle", "gpt-image", "gpt image"))


def setup_key_ask() -> str:
    return (
        "ChatGPT image generation needs an API key. "
        "Add OPENAI_API_KEY under Connections, Variables, then reply here when it is ready."
    )


def split_options(text: str) -> tuple[str, list[str]]:
    """Take the OPTION: lines out of a question. They become buttons in the chat."""
    parts = re.split(r"(?s)(```.*?```)", text)  # every second part is a code block, which stays as it is
    options = list(dict.fromkeys(match.strip() for part in parts[::2] for match in OPTION_RE.findall(part)))
    question = "".join(part if n % 2 else OPTION_RE.sub("", part) for n, part in enumerate(parts)).strip()
    return (question, options) if question else (text, [])


def list_options(text: str) -> str:
    """The same text with its options as a plain list, for places that have no buttons."""
    question, options = split_options(text)
    return "\n".join([question, "", *(f"- {option}" for option in options)]).strip()


def finish_loop_ask(loop_id: str, orchestrator: str, text: str, left: Any = None) -> None:
    finish_loop(loop_id, orchestrator, "ask", text, left)


def finish_loop(loop_id: str, orchestrator: str, status: str, text: str, left: Any = None) -> None:
    """left: what a scheduled worker's shift leaves, see read_chat_reply."""
    from . import shifts  # it needs this module

    with LOOP_LOCK:
        current = find_loop(loop_id)
        if not current or not current.get("active"):
            return
        # Before the request is over, because the next shift can start right after it.
        note = shifts.keep_note(current["chat"], left.note) if left else ""
        # The user wrote in the moment between the master's answer and here.
        unread = bool(current.get("chat") and current.get("pending_user"))
        # The master often forgets ASK:. An answer that offers options is a question all the same.
        if current.get("chat") and split_options(text)[1]:
            status = "ask"
        if not unread:
            current.update(
                {
                    "active": False,
                    "waiting_on": None,
                    "awaiting_reply": False,
                    "status": status,
                    "last_error": None,
                    "paused": False,
                    "pending_user": None,
                    "paused_continue": None,
                    "jobs": None,
                }
            )
            if current.get("flow") and current["flow"]["at"] and not flows.running(current):
                current["flow"].update(at="", done=True)
            save_loop(current)
    more = {"left": note} if note else {}
    if unread:
        chats.append_event(current["chat"], "reply", "master", list_options(text), **more)
        apply_pending_interrupt(loop_id)
        return
    log_loop(orchestrator, f"LOOP {status}: {text}")
    if current.get("chat"):
        if status == "done" and left:
            shifts.finish(current["chat"], text, note, left.quiet)
            return
        if status == "done":
            chats.append_event(current["chat"], "reply", "master", text)
            return
        question, options = split_options(text)
        chats.append_event(current["chat"], "ask", "master", list_options(text), question=question, options=options, **more)


def roster_text(chat_id: str | None = None) -> str:
    names = [
        f"{agent['alias']} ({agent['role']})"
        for agent in (chat_roster(chat_id) if chat_id else team_agents()).values()
        if not agent.get("killed")
    ]
    return ", ".join(names) if names else "none"


def live_with_role(roster: dict[str, dict[str, Any]], role: str) -> str | None:
    """The agent with this name, or else the first whose role mentions it."""
    live = {alias: agent for alias, agent in roster.items() if not agent.get("killed")}
    return role if role in live else next((alias for alias, agent in live.items() if role in agent["role"].lower()), None)


def role_prompt(agent: dict[str, Any], prompt: str, in_file: bool = False) -> str:
    """The agent's instructions and its message. in_file: they aren't part of a command, so the message keeps its lines."""
    instructions = flatten_prompt(agent.get("instructions") or "")
    extra = f" Role instructions: {instructions}" if instructions else ""
    chat = chats.get_chat(agent["chat"]) if agent.get("chat") else {}
    skills = list_skills(agent["runtime"], start_folder(chat), other_folders(chat))
    skill_text = ""
    if names := ", ".join(skill["name"] for skill in skills if not skill.get("folder")):
        skill_text = f" Available skills: {names}. Use a skill when the task matches it."
    # A provider only looks for skills where the agent starts.
    if away := "; ".join(f"{skill['name']}: {Path(skill['path']) / 'SKILL.md'}" for skill in skills if skill.get("folder")):
        skill_text += f" Skills in other folders of this project: {away}. When the task matches one, read that file and follow it."
    folders = chat_folders(chat) if chat else []
    focus = next((item for item in folders if item["path"] == chat.get("focus")), None)
    group = chat.get("group") if chat and find_project(load_config(), chat.get("group")) else ""
    # The folder of the agent's task. One taken out of the project meanwhile no longer counts.
    named = next(((loop["jobs"].get(agent["name"]) or {}).get("folder") for loop in active_loops() if loop.get("jobs") and agent["name"] in loop["jobs"]), None)
    here = next((item for item in folders if named and item["path"] == named["path"] and item["exists"]), None)
    protocol, step = "", None
    if is_orchestrator(agent):
        roster = chat_roster(agent["chat"]) if agent.get("chat") else team_agents()
        protocol = (
            f" Live agents: {roster_text(agent.get('chat'))}. "
            f"{commands.protocol_text(live_with_role(roster, 'tester'), live_with_role(roster, 'implementer'), bool(agent.get('chat')))} "
            "If a needed role is missing, CREATE that agent first. "
            "If a needed agent is busy, still hand off to that role; the controller will spawn another agent."
        )
        if agent.get("chat"):
            protocol += (
                " You are the master agent in a chat with the user. The user reads your DONE: and ASK: text as chat messages, "
                "so write the full answer there in Markdown. If you can answer well by yourself, reply DONE: with the answer. "
                "If a question to the user has a few likely answers, end it with one line for each, written as OPTION: and the short answer, "
                "best first. The user can press one or write something else. "
                "Otherwise hand off. Agents start fresh for this chat and remember only this chat, so put all needed context in TASK:. "
                "The user also sees each agent's result, so do not repeat it at length. "
                "An agent you CREATE appears on the user's Agents page and works in every chat, so keep its instructions general "
                "and put project details in TASK:. UPDATE changes an agent for this chat only; the user edits it for all chats on the Agents page."
            )
            able = [item["alias"] for item in chat_roster(agent["chat"]).values() if item["parallel"] and not item["copy_of"]]
            if able:
                protocol += (
                    " One exception to replying with exactly one command: agents can work at the same time if you write several "
                    f"HANDOFF blocks in one reply, each with its own TASK:. Only these can: {', '.join(able)}. "
                    "An agent's name stands for a kind of worker, not for one worker: write a HANDOFF to the same name once for each independent task, "
                    "and every task gets its own copy. Use as many as there are independent tasks; there is no limit. "
                    "Do this only when no task needs another's result. All agents share the same files, so never give two of them the same ones to change. "
                    "You get all their results together."
                )
            if commands.ask_name():
                protocol += " An agent that needs a decision asks the user itself. You get its result once the user has answered."
            if len(folders) > 1:
                protocol += (
                    " With every HANDOFF, write a line with FOLDER: and the name of the folder the task is about, right before TASK:. "
                    "Leave it out only if the task covers several folders. The agent then also gets that folder's memory."
                )
                if focus:
                    protocol += f" The user chose {focus['name']} for this chat, so every task is in that folder, unless the user asks for work in another one."
                if noted := [item["name"] for item in folders if item["exists"] and team.peek_memory(item["path"])]:
                    protocol += f" Folders with a memory: {', '.join(noted)}. Read it with MEMORY before you set limits that could go against it. In TASK:, name the rules that matter for the task."
            if group:
                protocol += (
                    " MEMORY is about the whole project. Each of its folders also has a memory of its own, for what is true whichever project uses it: "
                    "write FOLDER: and its name on the line after MEMORY to read or replace that one."
                )
            if (chat.get("imported") or chat.get("moved")) and not agent.get("switched"):
                protocol += (
                    f" This chat began before your session. If you have not read its history yet, read {chats._events_path(agent['chat'])} first."
                )
    elif loop := next((item for item in active_loops() if agent["name"] in waiting_names(item)), None):
        step = flows.step_of(loop["flow"]) if flows.running(loop) else None
        protocol = " Your reply is handed on to whoever does the next step." if step else " Your reply goes back to the orchestrator. End with a short result the orchestrator can use."
        if ask := commands.ask_name() if agent.get("chat") else "":
            protocol += (
                f" If you cannot go on without a decision that only the user can make, stop and end your reply with a line that starts with {ask}: "
                "and the question. The user sees only what follows it, so include what they need to decide. "
                "If there are a few likely answers, add one line for each, written as OPTION: and the short answer, best first. "
                "Their answer is your next message. Ask only when a wrong guess would cost real work; "
                f"otherwise choose yourself and say what you assumed. A reply with {ask}: needs no STATUS line."
            )
        if len(loop.get("jobs") or {}) > 1:
            protocol += (
                " Other agents are working in this folder at the same time. "
                "Change only the files your task requires, and keep notes in your own task folder."
            )
    if agent.get("chat") and agent.get("switched"):
        protocol += (
            " You were moved to another provider during this chat, so you do not remember it. "
            f"Read its history first: {chats._events_path(agent['chat'])}."
        )
    if agent.get("chat"):
        protocol += folders_text(folders, here, focus)
        protocol += variables_text(agent)
    if agent.get("chat") and agent.get("browser") is not False:
        protocol += (
            " You have a web browser that the user watches live: the browser_ tools of the stationcrew-browser MCP server. "
            "Use it, and not another browser, to open pages and to check web apps you work on. "
            "You can keep several tabs open; close those you no longer need. "
            "If a page needs the user, such as to sign in, ask them to do it in the Browser panel. "
            "When the user has taken over a tab, leave it to them until they hand it back."
        )
    if agent["runtime"] == "claude":
        ending = "a controller command" if is_orchestrator(agent) else "a STATUS line or a question to the user"
        protocol += (
            " What you start in the background, such as a server, ends with your turn, and your turn can't end while it runs. "
            "So stop what you no longer need before your last message. "
            f"If you still wait for something in the background, say so without {ending}: you go on once it has finished."
        )
    role = str(agent.get("role") or "").lower()
    status_text = ""
    if step:
        pass  # its task says how to end
    elif agent["alias"] == "tester" or "tester" in role:
        status_text = " End with STATUS: passed, STATUS: fix_requested, or STATUS: blocked."
    elif agent["alias"] == "implementer" or "implementer" in role:
        status_text = " If you were fixing a tester bug, end with STATUS: fix_done or STATUS: blocked."
    if group:
        start = focus or (folders[0] if folders else None)
        place = here or (start if start and start["exists"] else None)
        found = [("Project memory", team.read_memory(group=group)), *([(f"Memory of the folder {place['name']}", team.peek_memory(place["path"]))] if place else [])]
    else:
        found = [("Team memory", team.read_memory(agent.get("project")))]
    memory_text = "".join(f" {label}: {flatten_prompt(text)}" for label, text in found if text)
    if memory_text:
        # Seen in practice: an agent followed only its task, and left out a rule the task didn't mention.
        memory_text += (
            " The user relies on what these memories say. Follow every rule in them that applies to your work, also when your task doesn't mention it. "
            "If your task contradicts one, follow the memory and say so in your reply, unless the user asked for the exception. "
            "Before you finish, check what you changed against each rule."
        )
    artifacts = team.artifact_dir(agent["name"], "current", agent.get("project"))
    artifact_text = f" Keep your own notes, plans and other working files under: {artifacts}. Files that belong to the project go where the project needs them, not there."
    if team.was_moved(agent.get("project")):
        artifact_text += (
            f" The {team.OLD_TEAM_FOLDER} folder is now called {team.TEAM_FOLDER}; "
            "older messages may use the old name."
        )
    handover_text = ""
    if not agent.get("chat") and team.read_handover(agent["name"]):
        handover_text = (
            f" Previous session handover is at {team.handover_path(agent['name'])}. "
            "Read it before continuing."
        )
    keep_lines = in_file or agent["runtime"] == "claude"
    message = prompt.strip() if keep_lines else flatten_prompt(prompt)
    return (
        f"You are agent '{agent['alias']}' with role '{agent['role']}'. "
        f"Work in folder: {agent['cwd']}. "
        f"Stay in this role.{extra}{skill_text}{protocol}{status_text}"
        f"{memory_text}{artifact_text}{handover_text} User message: {message}"
    )


def default_loop() -> dict[str, Any]:
    return {
        "id": None,
        "active": False,
        "orchestrator": None,
        "waiting_on": None,
        "awaiting_reply": False,
        "hops": 0,
        "goal": None,
        "parse_retries": 0,
        "last_error": None,
        "status": "idle",
        "paused": False,
        "pending_user": None,
        "paused_continue": None,
        "chat": None,
        "run": None,
        "jobs": None,
        "flow": None,
    }


def _normalize_loop(data: dict[str, Any], fallback_id: str) -> dict[str, Any]:
    loop = default_loop()
    loop.update(data)
    if not loop.get("id"):
        loop["id"] = fallback_id
    return loop


def read_loops() -> list[dict[str, Any]]:
    if not LOOP_PATH.exists():
        return []
    try:
        with LOOP_LOCK:
            data = json.loads(read_file(LOOP_PATH))
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(data, dict) and isinstance(data.get("loops"), list):
        return [
            _normalize_loop(item, str(index + 1))
            for index, item in enumerate(data["loops"])
            if isinstance(item, dict)
        ]
    if isinstance(data, dict) and (
        data.get("active") or data.get("goal") or data.get("status") not in {None, "idle"}
    ):
        return [_normalize_loop(data, "1")]
    return []


def write_loops(loops: list[dict[str, Any]]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    payload = blank(json.dumps({"loops": loops}, indent=2))
    last_error: Exception | None = None
    for _ in range(8):
        fd, tmp_name = tempfile.mkstemp(prefix="loop.", suffix=".tmp", dir=STATE_DIR)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.replace(tmp_name, LOOP_PATH)
            return
        except OSError as exc:
            last_error = exc
            try:
                os.remove(tmp_name)
            except OSError:
                pass
            time.sleep(0.05)
    raise AgentError(f"could not write loop state: {last_error}")


def save_loop(loop: dict[str, Any]) -> None:
    loops = read_loops()
    loop_id = str(loop.get("id") or "")
    for index, item in enumerate(loops):
        if str(item.get("id") or "") == loop_id:
            loops[index] = loop
            write_loops(loops)
            return
    loops.append(loop)
    write_loops(loops)


def read_loop() -> dict[str, Any]:
    loops = read_loops()
    active = [item for item in loops if item.get("active")]
    if active:
        return dict(active[-1])
    if loops:
        return dict(loops[-1])
    return default_loop()


def write_loop(loop: dict[str, Any]) -> None:
    if not loop.get("id"):
        current = read_loop()
        loop = {**loop, "id": current.get("id") or "1"}
    save_loop(loop)


def active_loops() -> list[dict[str, Any]]:
    return [item for item in read_loops() if item.get("active")]


def find_loop(loop_id: str) -> dict[str, Any] | None:
    return next((item for item in read_loops() if str(item.get("id")) == str(loop_id)), None)


def waiting_names(loop: dict[str, Any]) -> list[str]:
    """Agents whose turn is running.

    In a chat, "jobs" has one entry per agent the master gave work to: agent -> {task, shown, folder, run, state, result}.
    A state is working, asking, stopped, sign (its provider is signed out; these three wait for the user), finished, failed or skipped. While the master itself works, "jobs" is None.
    """
    if loop.get("jobs") is not None:
        return [name for name, job in loop["jobs"].items() if job["state"] == "working"]
    return [loop["waiting_on"]] if loop.get("waiting_on") else []


def new_run() -> str:
    return uuid.uuid4().hex[:12]


def is_run(state: dict[str, Any], run: str | None) -> bool:
    """Whether an agent's saved state still belongs to this run."""
    return run is None or state.get("run") == run


def is_current(name: str, run: str | None) -> bool:
    """Whether a request still waits for this run of the agent."""
    loop = loop_waiting_on(name)
    if not loop:
        return False
    return run is None or run == (loop["jobs"][name]["run"] if loop.get("jobs") is not None else loop.get("run"))


def loop_waiting_on(name: str) -> dict[str, Any] | None:
    for loop in active_loops():
        if name in waiting_names(loop) or loop.get("paused_continue") == name:
            return loop
    return None


def next_loop_id() -> str:
    ids = [int(item["id"]) for item in read_loops() if str(item.get("id") or "").isdigit()]
    return str((max(ids) if ids else 0) + 1)


def loop_snapshot() -> dict[str, Any]:
    loops = read_loops()
    active = [item for item in loops if item.get("active")]
    if active:
        snap = dict(active[-1])
        snap["active"] = True
        snap["loops"] = loops
        snap["waiting_on"] = ", ".join(", ".join(waiting_names(item)) or "?" for item in active)
        if any(item.get("paused") or item.get("status") == "paused" for item in active):
            snap["paused"] = True
            snap["status"] = "paused" if all(item.get("paused") or item.get("status") == "paused" for item in active) else "running"
        else:
            snap["status"] = "running"
        return snap
    if loops:
        snap = dict(loops[-1])
        snap["loops"] = loops
        return snap
    snap = default_loop()
    snap["loops"] = []
    return snap


def log_loop(name: str | None, text: str) -> None:
    if name:
        append_log(name, f"[{now_iso()}] {text}")


def _stopped_loop(loop: dict[str, Any], reason: str) -> dict[str, Any]:
    updated = dict(loop)
    updated.update(
        {
            "active": False,
            "waiting_on": None,
            "awaiting_reply": False,
            "status": "stopped",
            "last_error": reason,
            "paused": False,
            "pending_user": None,
            "paused_continue": None,
            "jobs": None,
        }
    )
    return updated


def stop_loop(reason: str, loop_id: str | None = None, outcome: str = "failed") -> None:
    """End a loop early. The outcome tells the page why: failed, stopped (by the user) or interrupted (by a restart)."""
    with LOOP_LOCK:
        loops = read_loops()
        changed = False
        stopped: list[str] = []
        stopped_chats: list[str] = []
        for index, loop in enumerate(loops):
            if loop_id and str(loop.get("id")) != str(loop_id):
                continue
            if not loop.get("active") and loop.get("status") == "idle":
                continue
            if not loop.get("active") and loop_id is None:
                continue
            loops[index] = _stopped_loop(loop, reason)
            stopped.append(str(loop.get("orchestrator") or ""))
            if loop.get("chat") and loop.get("active"):
                stopped_chats.append(str(loop["chat"]))
            changed = True
        if changed:
            write_loops(loops)
    for orchestrator in stopped:
        log_loop(orchestrator or None, f"LOOP stopped: {reason}")
    for chat_id in stopped_chats:
        chats.append_event(chat_id, "stopped", "controller", reason, outcome=outcome)


def stop_loop_if_waiting(name: str, reason: str, run: str | None = None) -> None:
    for loop in active_loops():
        if loop.get("jobs") is not None and name in waiting_names(loop):
            finish_job(str(loop["id"]), name, reason, run=run, outcome="stopped")
        elif name in {loop.get("waiting_on"), loop.get("orchestrator")} and (run is None or run == loop.get("run")):
            stop_loop(reason, str(loop.get("id")), "stopped")


def parse_orchestrator_reply(text: str) -> dict[str, str] | None:
    return commands.parse_reply(text)


def read_chat_reply(chat_id: str, reply: str) -> tuple[dict[str, Any] | None, str, Any]:
    """The command in the master's reply, if there is one, the text for the user, and what a scheduled worker's shift leaves, see shifts.Left."""
    if chats.get_chat(chat_id).get("worker"):
        from . import shifts  # it needs this module

        return shifts.read_reply(reply)
    parsed = commands.parse_chat_reply(reply)
    return parsed, parsed["text"] if parsed else reply, None


def start_loop(orchestrator: str, goal: str, run: str | None = None, files: list[dict[str, Any]] | None = None, flow: dict[str, Any] | None = None) -> str:
    with LOOP_LOCK:
        loop_id = next_loop_id()
        save_loop(
            {
                "id": loop_id,
                "active": True,
                "orchestrator": orchestrator,
                "waiting_on": orchestrator,
                "awaiting_reply": True,
                "hops": 0,
                "goal": goal,
                "parse_retries": 0,
                "last_error": None,
                "status": "running",
                "paused": False,
                "pending_user": None,
                "paused_continue": None,
                "run": run,
                "chat": require_agent(orchestrator).get("chat"),
                "files": files or [],  # What the user tagged. Every agent that works on this gets it.
                "flow": flow,  # Its steps and how far it is, see flows.py. Without one, the master decides who goes next.
            }
        )
    log_loop(orchestrator, f"LOOP started: {goal}")
    return loop_id


def dispatch_loop_message(name: str, prompt: str, loop_id: str | None = None) -> None:
    with LOOP_LOCK:
        loop = None
        if loop_id:
            loop = next((item for item in read_loops() if str(item.get("id")) == str(loop_id)), None)
        if loop is None:
            loop = loop_waiting_on(name) or (active_loops()[-1] if active_loops() else None)
        if not loop or not loop.get("active"):
            raise AgentError("handoff loop is not running")
        loop["hops"] = int(loop.get("hops") or 0) + 1
        loop["waiting_on"] = name
        loop["jobs"] = None
        loop["run"] = run = new_run()
        loop["awaiting_reply"] = True
        loop["status"] = "running"
        save_loop(loop)
        current_id = str(loop.get("id"))
    send_message(name, prompt, source="loop", run=run)
    return current_id


def apply_pending_interrupt(loop_id: str | None = None) -> None:
    with LOOP_LOCK:
        loop = None
        if loop_id:
            loop = next((item for item in read_loops() if str(item.get("id")) == str(loop_id)), None)
        if loop is None:
            loop = next((item for item in active_loops() if item.get("pending_user")), None)
        if not loop:
            return
        message = str(loop.get("pending_user") or "").strip()
        orchestrator = loop.get("orchestrator")
        if not loop.get("active") or not message or not orchestrator:
            return
        steering = flows.running(loop)
        if steering:
            if loop.get("jobs"):
                loop["flow"]["held"] = next((flows.as_planned(job) for job in loop["jobs"].values()), None)
            message = flows.steer_text(loop["flow"], message, job_results(loop["jobs"] or {}))
        elif loop.get("jobs"):
            message = f"{message}\n\n{job_results(loop['jobs'])}"
        loop["jobs"] = None
        loop["pending_user"] = None
        loop["paused"] = False
        loop["paused_continue"] = None
        loop["status"] = "running"
        save_loop(loop)
        current_id = str(loop.get("id"))
    log_loop(orchestrator, f"INTERRUPT from user: {message}")
    try:
        dispatch_loop_message(
            orchestrator,
            message if steering else f"USER INTERRUPT: {message}\n\nAdjust the plan. Reply with one controller command: {commands.command_names(bool(loop.get('chat')))}.",
            current_id,
        )
    except AgentError as exc:
        stop_loop(str(exc), current_id)


def interrupt_loop(message: str, loop_id: str | None = None, files: list[dict[str, Any]] | None = None) -> None:
    message = message.strip()
    if not message:
        raise AgentError("message is empty")
    message += tags.text(files)
    loop = next((item for item in active_loops() if loop_id is None or str(item.get("id")) == loop_id), None)
    if not loop:
        raise AgentError("handoff loop is not running")
    with LOOP_LOCK:
        current = next((item for item in read_loops() if str(item.get("id")) == str(loop.get("id"))), None)
        if not current or not current.get("active"):
            raise AgentError("handoff loop is not running")
        queued = str(current.get("pending_user") or "").strip()
        current["pending_user"] = f"{queued}\n\n{message}" if queued else message
        current["files"] = tags.merge(current.get("files"), files)
        save_loop(current)
        # Only a paused request has nobody at work on it. Otherwise the message is read at the next step.
        idle = not current.get("awaiting_reply") and bool(current.get("paused_continue"))
        current_id = str(current.get("id"))
    log_loop(loop.get("orchestrator"), f"INTERRUPT queued: {message}")
    if idle:
        apply_pending_interrupt(current_id)
    else:
        advance(current_id, "")  # when everyone left is stopped


def pause_loop() -> None:
    loops = active_loops()
    if not loops:
        raise AgentError("handoff loop is not running")
    with LOOP_LOCK:
        for loop in active_loops():
            loop["paused"] = True
            if not loop.get("awaiting_reply"):
                loop["status"] = "paused"
            save_loop(loop)
            log_loop(loop.get("orchestrator"), "LOOP pause requested")


def unpause_loop() -> None:
    loops = active_loops()
    if not loops:
        raise AgentError("handoff loop is not running")
    resume: list[str] = []
    with LOOP_LOCK:
        for loop in active_loops():
            loop["paused"] = False
            loop["status"] = "running"
            continue_name = loop.get("paused_continue")
            loop["paused_continue"] = None
            save_loop(loop)
            log_loop(loop.get("orchestrator"), "LOOP resumed")
            if continue_name:
                resume.append(str(continue_name))
    for name in resume:
        continue_loop(name, force=True)


def continue_loop(name: str, *, run: str | None = None, force: bool = False) -> None:
    loop = loop_waiting_on(name)
    if not loop or not loop.get("active"):
        return
    loop_id = str(loop.get("id"))
    if loop.get("jobs") is not None:
        finish_job(loop_id, name, run=run, force=force)
        return
    if force:
        if loop.get("waiting_on") != name and loop.get("paused_continue") != name:
            return
    elif loop.get("waiting_on") != name or not loop.get("awaiting_reply"):
        return
    orchestrator = loop.get("orchestrator")
    if not orchestrator:
        stop_loop("loop has no orchestrator", loop_id)
        return
    state = read_state(name)
    reply = (state.get("last_reply") or "").strip()
    error = (state.get("last_error") or "").strip()
    chat_id = loop.get("chat")
    label = require_agent(name)["alias"]
    outcome = "failed" if state.get("status") == "dead" else "finished"
    if outcome == "failed":
        reply = f"{label} failed: {error or 'unknown error'}\n\n{reply}".strip()
    if not force:
        with LOOP_LOCK:
            loop = next((item for item in read_loops() if str(item.get("id")) == loop_id), None)
            if not loop or not loop.get("active") or loop.get("waiting_on") != name or not loop.get("awaiting_reply"):
                return
            if run and loop.get("run") != run:
                return
            loop["awaiting_reply"] = False
            save_loop(loop)

    loop = next((item for item in read_loops() if str(item.get("id")) == loop_id), None) or loop
    if loop.get("pending_user"):
        if chat_id:
            keep_reply_before_interrupt(chat_id, reply)
        apply_pending_interrupt(loop_id)
        return
    if loop.get("paused") and not force:
        with LOOP_LOCK:
            current = next((item for item in read_loops() if str(item.get("id")) == loop_id), None)
            if not current:
                return
            current["paused_continue"] = name
            current["status"] = "paused"
            save_loop(current)
        log_loop(orchestrator, "LOOP paused")
        return

    if name != orchestrator:
        result = reply or error or f"{name} finished with no reply"
        status = team.parse_child_status(result)
        if status:
            team.append_timeline("status", name, f"STATUS: {status}")
        cycle_target = team.next_cycle_target(label, status, team_agents())
        if cycle_target:
            try:
                cycle_target = resolve_handoff_target(cycle_target, orchestrator)
            except AgentError as exc:
                stop_loop(str(exc), loop_id)
                return
            _, prompt = cycle_task(name, cycle_target, status, result)
            try:
                dispatch_loop_message(cycle_target, prompt, loop_id)
            except AgentError as exc:
                stop_loop(str(exc), loop_id)
            return
        log_loop(orchestrator, f"RESULT from {name}: {result}")
        log_loop(name, f"RESULT sent to {orchestrator}")
        try:
            dispatch_loop_message(
                orchestrator,
                f"RESULT from {label}:\n{result}\n\nChoose the next command: {commands.command_names()}.",
                loop_id,
            )
        except AgentError as exc:
            stop_loop(str(exc), loop_id)
        return

    if state.get("status") == "dead" and chat_id and state.get("signed_out"):
        with LOOP_LOCK:
            current = find_loop(loop_id)
            if current and current.get("active"):
                current["signed_out"] = state["signed_out"]
                save_loop(current)
        watch_sign_ins()
        return
    if state.get("status") == "dead" or (chat_id and not reply):
        stop_loop(reply or "The master finished without a reply.", loop_id)
        return
    if chat_id and (flows.running(loop) or pick_up_flow(loop, reply)):
        steer_flow(loop_id, orchestrator, reply)
        return
    parsed, said, left = read_chat_reply(chat_id, reply) if chat_id else (parse_orchestrator_reply(reply), reply, None)
    if parsed is None and chat_id:
        # A plain answer is a fine chat message; it does not need the DONE: marker.
        finish_loop(loop_id, orchestrator, "done", said, left)
        return
    if parsed is None:
        retries = int(loop.get("parse_retries") or 0)
        if retries < 1:
            with LOOP_LOCK:
                current = next((item for item in read_loops() if str(item.get("id")) == loop_id), None)
                if not current:
                    return
                current["parse_retries"] = retries + 1
                save_loop(current)
            log_loop(orchestrator, f"LOOP parse failed; asking orchestrator to use {commands.command_names()}")
            try:
                dispatch_loop_message(
                    orchestrator,
                    "Your last reply had no controller command. "
                    f"Reply again using one of: {commands.command_names()}.",
                    loop_id,
                )
            except AgentError as exc:
                stop_loop(str(exc), loop_id)
            return
        stop_loop("orchestrator did not use the handoff protocol", loop_id)
        return

    if parsed["kind"] == "done":
        finish_loop(loop_id, orchestrator, "done", parsed["text"], left)
        return

    if parsed["kind"] == "ask":
        finish_loop_ask(loop_id, orchestrator, parsed["text"], left)
        return

    if parsed["kind"] == "startflow":
        begin_flow(loop_id, chat_id, orchestrator, parsed)
        return

    if parsed["kind"] != "handoff":
        try:
            result = run_chat_command(chat_id, parsed) if chat_id else execute_command(parsed, source="loop")
        except AgentError as exc:
            stop_loop(str(exc), loop_id)
            return
        log_loop(orchestrator, result)
        if parsed["kind"] in {"stop", "pause"} and not chat_id:
            return
        try:
            dispatch_loop_message(
                orchestrator,
                f"RESULT from controller:\n{result}\n\nChoose the next command: {commands.command_names(bool(chat_id))}.",
                loop_id,
            )
        except AgentError as exc:
            stop_loop(str(exc), loop_id)
        return

    if chat_id:
        start_handoffs(loop_id, chat_id, orchestrator, [parsed, *(parsed.get("more") or [])])
        return

    try:
        target = resolve_handoff_target(parsed["agent"], orchestrator)
    except AgentError as exc:
        stop_loop(str(exc), loop_id)
        return
    if missing_keys_for_agent(target):
        finish_loop_ask(loop_id, orchestrator, setup_key_ask())
        return
    log_loop(orchestrator, f"HANDOFF {target}: {parsed['task']}")
    log_loop(target, f"HANDOFF from {orchestrator}: {parsed['task']}")
    try:
        dispatch_loop_message(target, parsed["task"], loop_id)
    except AgentError as exc:
        stop_loop(str(exc), loop_id)


def cycle_task(name: str, target: str, status: str | None, result: str) -> tuple[str, str]:
    """What the next agent of the fix-and-retest cycle should do, and its full message."""
    log_loop(name, f"CYCLE {status} -> {target}")
    log_loop(target, f"CYCLE from {name}: {result}")
    follow = (
        "Fix the reported bugs, then reply with STATUS: fix_done or STATUS: blocked."
        if "implementer" in str(require_agent(target).get("role") or "").lower() or target == "implementer"
        else "Retest the user story, then reply with STATUS: passed, STATUS: fix_requested, or STATUS: blocked."
    )
    return follow, f"CYCLE from {require_agent(name)['alias']} ({status}):\n{result}\n\n{follow}"


def start_handoffs(loop_id: str, chat_id: str, orchestrator: str, handoffs: list[dict[str, str]]) -> None:
    """Start the agents the master named. If any of them can't run this way, start none and tell the master why."""
    try:
        roster = chat_roster(chat_id)
        aliases = [find_chat_alias(chat_id, item["agent"]) for item in handoffs]
        if not all(item["task"].strip() for item in handoffs):
            raise AgentError("Every HANDOFF needs its own TASK:.")
        alone = sorted({alias for alias in aliases if not roster[alias]["parallel"]})
        if alone and len(handoffs) > 1:
            raise AgentError(f"{', '.join(alone)} can't work at the same time as others. Hand off to one agent at a time there.")
        places = [task_folder(chat_id, item.get("folder") or "") for item in handoffs]
        names: list[str] = []
        for alias in aliases:
            names.append(chat_copy(chat_id, alias, names))
    except AgentError as exc:
        try:
            dispatch_loop_message(orchestrator, f"RESULT from controller:\nNo agent was started. {exc}", loop_id)
        except AgentError as failed:
            stop_loop(str(failed), loop_id)
        return
    if any(missing_keys_for_agent(name) for name in names):
        finish_loop_ask(loop_id, orchestrator, setup_key_ask())
        return
    for name, item in zip(names, handoffs):
        log_loop(orchestrator, f"HANDOFF {name}: {item['task']}")
        log_loop(name, f"HANDOFF from {orchestrator}: {item['task']}")
    start_jobs(loop_id, [(name, item["task"], item["task"], place) for name, item, place in zip(names, handoffs, places)])


def task_folder(chat_id: str, name: str) -> dict[str, str] | None:
    """The folder a task is about, by the name or path the master gave. An unknown one is an error, so no agent has to guess."""
    chat, cfg = chats.get_chat(chat_id), load_config()
    folders = chat_folders(chat, cfg)
    if not name or not find_project(cfg, chat.get("group")):
        return None  # a plain folder is the only one there is
    same = lambda a, b: a.replace("\\", "/").rstrip("/").lower() == b.replace("\\", "/").rstrip("/").lower()  # noqa: E731
    found = next((item for item in folders if same(name, item["name"]) or same(name, item["path"])), None)
    if not found:
        raise AgentError(f"There is no folder called {name} in this project. Its folders are: {', '.join(item['name'] for item in folders)}.")
    if not found["exists"]:
        raise AgentError(f"The folder {found['name']} is missing at the moment.")
    return {"name": found["name"], "path": found["path"]}


def shown_job(name: str, job: dict[str, Any]) -> dict[str, str]:
    """What the chat's events keep about a task: the provider that does it, and its folder."""
    return {"runtime": with_model(require_agent(name))["runtime"], **({"folder": job["folder"]["name"]} if job.get("folder") else {})}


def start_jobs(loop_id: str, work: list[tuple[str, str, str, dict[str, str] | None]], *, say: str = "", flow: dict[str, Any] | None = None, **more: Any) -> None:
    """Give each agent its task: (agent, what the chat shows, the full message, its folder in a project with several).

    more is saved with the chat's events, such as by: the agent this comes from, and returned: that one sent it back.
    With say, the agent is told that instead of its task, because it knows the task already. flow is how far a flow is with this.
    """
    with LOOP_LOCK:
        loop = find_loop(loop_id)
        if not loop or not loop.get("active"):
            return
        # The master can forget to name what the user tagged, so every agent is told.
        tagged = tags.text(loop.get("files"))
        jobs = {name: {"task": task + tagged, "shown": shown, "folder": place, "run": new_run(), "state": "working", "result": None} for name, shown, task, place in work}
        hops = int(loop.get("hops") or 0) + len(jobs)
        # Record everyone first: a quick agent may finish before the last one has started.
        loop.update(hops=hops, waiting_on=None, run=None, jobs=jobs, awaiting_reply=True, status="running", flow=flow or loop.get("flow"))
        save_loop(loop)
        together = {"batch": len(jobs)} if len(jobs) > 1 else {}
        for name, job in jobs.items():
            chats.append_event(loop["chat"], "handoff", require_agent(name)["alias"], job["shown"], **together, **more, **shown_step(loop), **shown_job(name, job))
    for name, job in jobs.items():
        if not is_current(name, job["run"]):
            continue  # stopped by the user meanwhile
        try:
            send_message(name, say or job["task"], source="loop", run=job["run"])
        except Exception as exc:  # whatever it was, the others must still start
            finish_job(loop_id, name, f"could not start: {exc}", run=job["run"])


def job_results(jobs: dict[str, dict[str, Any]]) -> str:
    """What the master reads about each agent."""
    parts = []
    for name, job in jobs.items():
        text = job["result"]
        if job["state"] in HELD | {"skipped"}:
            text = f"{text} It did not finish this task:\n{job['shown']}"
            if job["state"] == "skipped":
                text = f"The user wants to go on without this result. {text}"
            if job.get("partial"):
                text += f"\n\nThe last thing it wrote:\n{job['partial']}"
        if job.get("from"):
            text = f"(The user gave it this task after {job['from']} did not finish it.)\n{text}"
        parts.append(f"RESULT from {require_agent(name)['alias']}:\n{text}")
    return "\n\n".join(parts)


def edited_files(name: str) -> list[str]:
    """The files an agent edited in its last run, as far as its log shows. Commands it ran may have changed others."""
    path = log_path(name)
    if not path.exists():
        return []
    with path.open("rb") as fh:
        fh.seek(max(0, fh.seek(0, 2) - 2_000_000))
        text = fh.read().decode("utf-8", errors="replace")
    last = text[text.rfind("] YOU: ") + 1 :]
    folder, found = str(require_agent(name)["cwd"]), []
    for match in EDIT_RE.finditer(last):
        for file in match[1].strip().split(", "):
            file = os.path.relpath(file, folder) if Path(file).is_absolute() and Path(file).is_relative_to(folder) else file
            if file not in found and not file.endswith("…"):
                found.append(file)
    return found[:30]


def record_job(loop: dict[str, Any], name: str, state: str, result: str, **more: Any) -> None:
    """Save and post how an agent's run ended. The caller holds LOOP_LOCK."""
    if state != "finished":
        try:
            more["files"] = edited_files(name)
        except (OSError, ValueError):
            pass  # a missing hint must not lose the result
    loop["jobs"][name].update(state=state, result=result)
    save_loop(loop)
    chats.append_event(loop["chat"], "result", require_agent(name)["alias"], result, **{"outcome": state, **more}, **shown_step(loop))


def hold_job(loop: dict[str, Any], name: str, *, restarted: bool = False) -> None:
    """Stop waiting for an agent, but keep its task so that the user can decide. The caller holds LOOP_LOCK."""
    label = require_agent(name)["alias"]
    loop["jobs"][name].update(partial=(read_state(name).get("last_reply") or "").strip(), restarted=restarted)
    text = f"stationcrew restarted while {label} was working." if restarted else f"{label} was stopped."
    record_job(loop, name, "stopped", text, outcome="interrupted" if restarted else "stopped")


def finish_job(
    loop_id: str, name: str, problem: str | None = None, *, run: str | None = None, force: bool = False, outcome: str = "failed"
) -> None:
    """Record and post one agent's result. When it was the last one, go on with the request."""
    label = require_agent(name)["alias"]
    with LOOP_LOCK:
        loop = find_loop(loop_id)
        job = (loop.get("jobs") or {}).get(name) if loop and loop.get("active") else None
        if not job or (run and job["run"] != run):
            return
        if job["state"] != "working":
            if not force:
                return
        elif outcome == "stopped":
            hold_job(loop, name)
        else:
            state = read_state(name)
            reply, error = (state.get("last_reply") or "").strip(), (state.get("last_error") or "").strip()
            result, outcome = reply or error or f"{label} finished with no reply", "finished"
            if problem:
                result, outcome = f"{label} failed: {problem}", "failed"
            elif state.get("status") == "dead" and state.get("signed_out"):
                runtime = state["signed_out"]
                loop["jobs"][name].update(partial=reply if reply != error else "", provider=runtime)
                record_job(loop, name, "sign", f"{label} is paused, because {provider_name(runtime)} is signed out.", outcome="paused")
                outcome = "sign"
            elif state.get("status") == "dead":
                said = "" if reply == error else reply  # some providers give the error as their answer
                result, outcome = f"{label} failed: {error or 'unknown error'}\n\n{said}".strip(), "failed"
            question = commands.find_question(result) if outcome == "finished" else ""
            if outcome == "finished" and not question and commands.ask_name() and split_options(result)[1]:
                question = result  # it forgot the marker
            made = flows.judge(loop["flow"], result) if outcome == "finished" and not question and flows.running(loop) else {}
            if made:
                keep_step(loop, name, result)
            if question:
                ask_user(loop, name, question, result)
            elif made.get("go") == "ask":
                ask_about_step(loop, name, made, result)
            elif outcome != "sign":
                job["made"] = made
                record_job(loop, name, outcome, result)
    if outcome == "sign":
        watch_sign_ins()
    advance(loop_id, name, force=force)


def ask_user(loop: dict[str, Any], name: str, text: str, reply: str) -> None:
    """Keep an agent's question open until the user answers it. The caller holds LOOP_LOCK."""
    label = require_agent(name)["alias"]
    question, options = split_options(text)
    event = chats.append_event(loop["chat"], "ask", label, list_options(text), question=question, options=options, **shown_step(loop))
    loop["jobs"][name].update(
        state="asking", question=question, options=options, asked=event["n"], partial=list_options(reply), result=f"{label} asked the user something and got no answer."
    )
    save_loop(loop)


def advance(loop_id: str, name: str, *, force: bool = False) -> None:
    """Go on with the request once nobody works on it any more and no agent waits for the user."""
    with LOOP_LOCK:
        loop = find_loop(loop_id)
        if not loop or not loop.get("active") or not loop.get("jobs") or waiting_names(loop):
            return
        if not force and not loop.get("awaiting_reply"):
            return  # another thread is already moving it on
        interrupted = bool(loop.get("pending_user"))
        # A message to the master is read at once, together with what is unfinished.
        # In a flow, one that failed waits too: nobody else would decide about its step.
        if not interrupted and any(job["state"] in HELD or (job["state"] == "failed" and flows.running(loop)) for job in loop["jobs"].values()):
            return
        # From here on only this thread moves the request forward.
        loop["awaiting_reply"] = False
        if not interrupted and loop.get("paused") and not force:
            loop.update(paused_continue=name, status="paused")
            save_loop(loop)
            return
        save_loop(loop)
    jobs, orchestrator = loop["jobs"], loop["orchestrator"]
    (only, job), status = next(iter(jobs.items())), None
    if len(jobs) == 1 and job["state"] in {"finished", "failed"}:
        status = team.parse_child_status(job["result"])
        if status:
            team.append_timeline("status", only, f"STATUS: {status}")
    if interrupted:
        apply_pending_interrupt(loop_id)
        return
    if flows.running(loop):
        go_step(loop_id, job.get("made") or {"go": "skip"})
        return
    try:
        if status:
            next_alias = team.next_cycle_target(require_agent(only)["alias"], status, chat_roster(loop["chat"]))
            if next_alias:
                target = resolve_chat_target(loop["chat"], next_alias)
                came = {"by": require_agent(only)["alias"], **({"returned": True} if status == "fix_requested" else {})}
                start_jobs(loop_id, [(target, *cycle_task(only, target, status, job["result"]), job.get("folder"))], **came)
                return
        ending = "" if len(jobs) == 1 else f"All {len(jobs)} agents are done. "
        log_loop(orchestrator, f"RESULT from {', '.join(jobs)}")
        dispatch_loop_message(
            orchestrator,
            f"{job_results(jobs)}\n\n{ending}Choose the next command: {commands.command_names(True)}.",
            loop_id,
        )
    except Exception as exc:  # nobody else would move the request on
        stop_loop(str(exc), loop_id)


# --- flows: stationcrew itself goes from step to step --------------------------


def flow_folder(loop: dict[str, Any]) -> Path:
    """Where the results of a flow's steps are kept. A flow that went on after a stop keeps its folder."""
    run = loop["flow"]
    return team.artifact_dir(f"flow-c{loop['chat']}", f"{run['id']}-{run['n']}", chats.get_chat(loop["chat"]).get("project"))


def shown_step(loop: dict[str, Any]) -> dict[str, Any]:
    """What the chat's events keep about the step of a flow. Nothing outside of one."""
    run = loop.get("flow")
    return {"step": run["at"], **({"item": run["item"] + 1} if flows.this_item(run) else {})} if flows.running(loop) else {}


def keep_step(loop: dict[str, Any], name: str, result: str) -> None:
    """Write down what a step gave. The caller holds LOOP_LOCK and saves the loop."""
    run, at = loop["flow"], shown_step(loop)
    kept = flows.notes(run)
    if any(not any(trees.values()) for trees in kept["before"].values()):
        try:
            kept["files"][run["at"]] = sorted({*(kept["files"].get(run["at"]) or []), *edited_files(name)})
        except (OSError, ValueError):
            pass  # a missing hint must not lose the result
    file = f"{len(run['results']) + 1:02d}-{'-'.join(str(part) for part in at.values())}.md"
    try:
        (flow_folder(loop) / file).write_text(result, encoding="utf-8")
    except OSError as exc:
        append_log(name, f"[{now_iso()}] ERROR: could not save the result: {exc}")
        return
    run["results"].append({"step": run["at"], "item": at.get("item", 0), "file": file})


def ask_about_step(loop: dict[str, Any], name: str, made: dict[str, Any], result: str) -> None:
    """Let the user decide how the flow goes on. The caller holds LOOP_LOCK."""
    question = f"{made['question']}\n\n{result}"
    event = chats.append_event(
        loop["chat"], "ask", require_agent(name)["alias"], question, question=question, options=made["options"], decide=made["kind"], **shown_step(loop)
    )
    loop["jobs"][name].update(state="asking", question=question, options=made["options"], asked=event["n"], partial=result, result=result, decide=made["kind"], gives=made.get("gives"))
    save_loop(loop)


def go_step(loop_id: str, *moves: dict[str, Any]) -> None:
    """Go where a step's end leads, see flows.judge, and start what comes there."""
    try:
        loop = find_loop(loop_id)
        if not loop or not loop.get("active"):
            return
        run, made, folder = loop["flow"], moves[-1], flow_folder(loop)
        for one in moves:
            run = flows.move(run, one)
        loop["flow"] = run
        if not flows.running(loop):
            with LOOP_LOCK:
                current = find_loop(loop_id)
                if not current or not current.get("active"):
                    return
                current["flow"] = run
                save_loop(current)
            dispatch_loop_message(loop["orchestrator"], flows.summary(run, str(folder)), loop_id)
            return
        step, changes = flows.step_of(run), ""
        watch = flows.to_watch(run) if run.get("project") else []
        if watch or (run.get("project") and step.get("back")):
            now = {place["path"]: flows.snapshot(place["path"]) for place in chat_folders(chats.get_chat(loop["chat"])) if place["exists"]}
            flows.notes(run)["before"].update(dict.fromkeys(watch, now))
            changes = flows.changed(run, now)
        same = run["by"].get(step["id"])
        target = same if same in agent_configs() else resolve_chat_target(loop["chat"], step["agent"])
        if missing_keys_for_agent(target):
            raise AgentError(setup_key_ask())
        if flows.fresh(run):
            with lock_for(target):
                state = read_state(target)
                state.update(session_id=None, session_runtime=None)
                write_state(target, state)
        run["by"][step["id"]] = target
        whole = flows.task(run, str(folder), changes)
        say = flows.once_more(run, made.get("why") or "", whole) if made["go"] == "again" and target == same else ""
        came = {"returned": True, "by": flows.step_of(run, run["returned"])["name"]} if made["go"] == "back" else {}
        start_jobs(loop_id, [(target, flows.label(run), whole, None)], say=say, flow=run, **came, **({"again": True} if say else {}))
    except Exception as exc:  # nobody else would move the request on
        stop_loop(str(exc), loop_id)


def steer_flow(loop_id: str, orchestrator: str, reply: str) -> None:
    """The master read what the user wrote while a flow runs, and says how it goes on."""
    said, what, remark = flows.steered(reply)
    asked = None if flows.STEER_RE.search(reply) else commands.parse_chat_reply(reply)
    if asked and asked["kind"] == "ask":
        finish_loop_ask(loop_id, orchestrator, asked["text"])
        return
    with LOOP_LOCK:
        loop = find_loop(loop_id)
        if not loop or not loop.get("active"):
            return
        run, chat_id = loop["flow"], loop["chat"]
        if what == "stop":
            run["at"] = ""
        save_loop(loop)
    if what == "stop":
        finish_loop(loop_id, orchestrator, "done", said or f"I stopped the flow {run['name']}.")
        return
    if said:
        chats.append_event(chat_id, "reply", "master", said, going=True)
    *first, last = flows.steer(run, what)
    go_step(loop_id, *first, {**last, "remark": remark or last.get("remark") or ""})


def open_flow(chat_id: str) -> dict[str, Any] | None:
    """The chat's latest flow, if it was stopped before its end."""
    last = next((loop for loop in reversed(read_loops()) if loop.get("chat") == str(chat_id) and loop.get("flow")), None)
    return last["flow"] if last and not last.get("active") and flows.running(last) else None


def pick_up_flow(loop: dict[str, Any], reply: str) -> bool:
    """Whether the master wants a stopped flow to go on with this request, see flows.paused_text. Then it belongs to the request."""
    found = open_flow(loop["chat"]) if flows.STEER_RE.search(reply) and not loop.get("flow") else None
    if not found:
        return False
    with LOOP_LOCK:
        current = find_loop(str(loop["id"]))
        if not current or not current.get("active"):
            return False
        current["flow"] = found
        save_loop(current)
        if flows.steered(reply)[1] != "stop":
            chats.append_event(loop["chat"], "note", "controller", f"The flow {found['name']} goes on.", goes_on=found["n"])
    return True


def begin_flow(loop_id: str, chat_id: str, orchestrator: str, parsed: dict[str, str]) -> None:
    """The master starts a flow because the user asked for it. It belongs to this request."""
    try:
        plan = ready_flow(flow_book.find(flows_book(), parsed["target"]), chats.get_chat(chat_id).get("project"), {})
    except AgentError as exc:
        try:
            dispatch_loop_message(orchestrator, f"RESULT from controller:\nThe flow was not started. {exc}\n\nChoose the next command: {commands.command_names(True)}.", loop_id)
        except AgentError as failed:
            stop_loop(str(failed), loop_id)
        return
    with LOOP_LOCK:
        loop = find_loop(loop_id)
        if not loop or not loop.get("active"):
            return
        goal = parsed["task"] or loop["goal"]
        event = chats.append_event(chat_id, "note", "controller", f"The flow {plan['name']} starts.", flow=plan["name"], task=goal)
        loop["flow"] = flows.begin(plan, event["n"], goal)
        save_loop(loop)
    go_step(loop_id, {"go": "begin"})


def flows_book() -> dict[str, Any]:
    return load_config().get("flows") or {}


def change_flows(change: Any, *args: Any) -> Any:
    """Change the book of flows with one of the functions in flow_book.py."""
    with CONFIG_LOCK:
        cfg = load_config()
        book = cfg.setdefault("flows", {})
        try:
            out = change(book, *args)
        except flow_book.FlowError as exc:
            raise AgentError(str(exc)) from exc
        save_config(cfg)
    return out


def flow_agents() -> tuple[dict[str, str], set[str]]:
    """The agents a flow can use, with their roles, and the names of those the user removed. The default team joins when it is needed."""
    live = {agent["name"]: agent["role"] for agent in presets() if not is_orchestrator(agent)}
    gone = set(team_agents()) - {agent["name"] for agent in presets()}
    return {**{agent["name"]: agent["role"] for agent in sample_config()["agents"] if agent["name"] not in gone and not is_orchestrator(agent)}, **live}, gone


def command_name(action: str) -> str:
    """What the user calls the command that does this."""
    return next(item["name"] for item in commands.load_commands() if item["action"] == action)


def write_flow(chat_id: str, text: str) -> str:
    """The master's SAVEFLOW. The chat shows the flow as a picture, which can be started and undone there."""
    try:
        data = flow_book.read(text)
        known, gone = flow_agents()
        flow_id = data.get("id") or ""
        if flow_id and not flow_book.find(flows_book(), str(flow_id)):
            raise flow_book.FlowError(f"There is no flow with the id {flow_id}. Leave \"id\" out for a new one.")
        flow = change_flows(flow_book.save, flow_book.check(data, set(known), gone), str(flow_id))
    except (flow_book.FlowError, AgentError) as exc:
        return f"The flow was not saved:\n{exc}\n\nPut that right, and send {command_name('saveflow')} again with the whole flow."
    result = f"{'Changed' if flow_id else 'Saved'} the flow {flow['name']}."
    chats.append_event(chat_id, "note", "master", result, plan={"id": flow["id"], "version": flow["version"], "name": flow["name"], "about": flow.get("about") or "", "steps": flows.brief(flow)})
    from . import shifts  # it needs this module

    return f"{result} Its id is {flow['id']}. The user sees it as a picture above your answer, with buttons to start it and to undo this, so don't repeat its steps. Tell them in a sentence or two what it does and what you assumed.{shifts.keeping(flow)}"


def flow_help(flow_id: str = "") -> str:
    """What the master needs to write or change a flow."""
    from . import mcps  # it needs this module

    book, known = flows_book(), flow_agents()[0]
    out = [flow_book.GUIDE, "Agents you can use: " + "; ".join(f"{name} ({role})" for name, role in known.items()) + "."]
    try:
        tools = sorted({f"{item['name']} ({provider_name(item['runtime'])})" for item in mcps.catalog() if item["on"] and not item["off_in_cli"]})
    except (OSError, ValueError):
        tools = []
    if tools:
        out.append(f"Tools that are connected, each only for agents of the provider in brackets: {', '.join(tools)}. If a step needs one that isn't there, say so to the user.")
    if flow_id:
        flow = flow_book.find(book, flow_id)
        out.append(f"The flow {flow['name']} is now:\n{flow_book.text(flow)}" if flow else f"There is no flow with the id {flow_id}.")
    if not flow_id or not flow:
        out.append("The flows so far:\n" + ("\n".join(f"- {one['id']}: {one['name']}. {one.get('about') or ''}".rstrip() for one in flow_book.all_flows(book)) or "none"))
    return "\n\n".join(out)


def make_text(flow_id: str) -> str:
    """What the master is told when the user wants to make or change a flow: "new", or the id of the one to change."""
    name = "" if flow_id == "new" else flow_book.find(flows_book(), flow_id)["name"]
    what = f"wants to change the saved flow {name}. Do only that" if name else "wants a new flow, so that this can be done again and again. Don't do the work itself now"
    return (
        f"stationcrew adds: the user pressed a button to say that this {'change' if name else 'idea'} is for flows, and {what}. "
        "If something is unclear that would change the steps, ask first, a few short questions at once. Otherwise write the flow and save it with SAVEFLOW. "
        "It should do what the user described, with as few steps as that needs. If an agent with other skills would do a step clearly better than those on the team, bring it along.\n\n"
        f"{flow_help('' if flow_id == 'new' else flow_id)}"
    )


def ready_flow(flow: dict[str, Any] | None, project: str | None, instead: dict[str, str]) -> dict[str, Any]:
    """The flow with agents for all its steps. Those it brings along are added to the team when it is first used."""
    if not flow:
        raise AgentError("This flow no longer exists.")
    if flow.get("project") and not project:
        raise AgentError(f"{flow['name']} works on a project. Pick one first.")
    known, live = team_agents(), {agent["name"] for agent in presets()}
    brought = {**{agent["name"]: agent for agent in sample_config()["agents"]}, **(flow.get("agents") or {})}
    wanted = {name: instead.get(name) or name for name in flows.agents_of(flow)}
    if gone := [name for name in wanted.values() if name not in live and (name in known or name not in brought)]:
        raise AgentError(f"{gone[0]} isn't on your team any more. Choose who does its steps.")
    for name in dict.fromkeys(wanted.values()):
        if name not in live:
            create_agent(name, default_provider(), brought[name]["role"], brought[name]["instructions"], start=False)
    for step in flow["steps"]:
        for one in step["steps"] if step.get("each") else [step]:
            one["agent"] = wanted.get(one["agent"], one["agent"])
    return flow


def offered_flows() -> list[dict[str, Any]]:
    live, book = {agent["name"] for agent in presets()}, flows_book()
    found = flow_book.all_flows(book)
    more = [{"version": flow["version"], "example": flow["id"] not in book, "undo": flow_book.can_undo(book, flow["id"])} for flow in found]
    return [{**one, **extra} for one, extra in zip(flows.offered(found, live, set(team_agents()) - live), more)]


# --- what the user can do with one agent of a request --------------------------


def open_job(chat_id: str, alias: str, *states: str) -> tuple[dict[str, Any], str]:
    """The request and the agent's full name, if its task is in one of these states. The caller holds LOOP_LOCK."""
    loop, member = chat_loop(chat_id), chat_members(chat_id).get(alias)
    job = (loop.get("jobs") or {}).get(member["name"]) if loop and member else None
    if not job or job["state"] not in states or not loop.get("awaiting_reply"):
        raise AgentError(f"{alias} has moved on already.")
    return loop, member["name"]


def stop_job(chat_id: str, alias: str) -> None:
    """Stop one agent. The others go on, and the request waits until the user says what to do with its task."""
    with LOOP_LOCK:
        loop, name = open_job(chat_id, alias, "working")
        hold_job(loop, name)
    if agent_is_busy(name):
        stop_agent(name)
    advance(str(loop["id"]), name)


def begin_again(loop: dict[str, Any], name: str, prompt: str) -> None:
    job = loop["jobs"][name]
    try:
        send_message(name, prompt, source="loop", run=job["run"])
    except Exception as exc:
        finish_job(str(loop["id"]), name, f"could not start: {exc}", run=job["run"])


def set_restart_silent(on: bool) -> None:
    with CONFIG_LOCK:
        cfg = load_config()
        cfg["restart_silent"] = on
        save_config(cfg)


def restart_silent(name: str, run: str | None) -> None:
    """Restart an agent that gave no sign of life, once in each request. After that, the user decides."""
    agent = require_agent(name)
    if not agent.get("chat"):
        return
    try:
        with LOOP_LOCK:
            loop = chat_loop(agent["chat"])
            if not loop or not is_current(name, run) or name in (loop.get("revived") or []):
                return
            loop["revived"] = [*(loop.get("revived") or []), name]
            save_loop(loop)
        chats.append_event(agent["chat"], "note", "controller", f"{agent['alias']} gave no sign of life for {SILENT_SECONDS // 60} minutes and was restarted.")
        restart_agent(agent["chat"], agent["alias"], run)
    except AgentError as exc:
        append_log(name, f"[{now_iso()}] ERROR: {exc}")


def keep_waiting(chat_id: str, alias: str) -> None:
    """The user knows that a silent agent is fine. Ask again after the same time."""
    if member := chat_members(chat_id).get(alias):
        sign_of_life(member["name"])


def restart_agent(chat_id: str, alias: str, run: str | None = None) -> None:
    """End an agent's process and let it go on with the same work. Also for the master."""
    member = chat_members(chat_id).get(alias)
    with LOOP_LOCK:
        loop = chat_loop(chat_id)
        if not loop or not member or not is_current(member["name"], run) or not loop.get("awaiting_reply"):
            raise AgentError(f"{alias} has moved on already.")
        name = member["name"]
        if loop.get("jobs") is None:
            loop["run"] = run = new_run()
            save_loop(loop)
        else:
            run = None
    if run is None:
        resume_job(chat_id, alias, restart=True)
        return
    if agent_is_busy(name):
        stop_agent(name)
    tell_again(loop, name, run, HUNG)


def tell_again(loop: dict[str, Any], name: str, run: str, why: str) -> None:
    """Start the master's last turn again."""
    told = (read_state(name).get("last_message") or loop.get("goal") or "").split(RETOLD)[-1]
    try:
        send_message(name, f"{why}\n\nCheck what is already done, then go on. {RETOLD}{told}", source="loop", run=run)
    except Exception as exc:
        stop_loop(f"master could not start again: {exc}", str(loop["id"]))


def resume_job(chat_id: str, alias: str, *, restart: bool = False) -> None:
    """Let a stopped or failed agent go on with its task. With restart, one that hangs."""
    with LOOP_LOCK:
        loop, name = open_job(chat_id, alias, *(["working"] if restart else ["stopped", "failed", "sign"]))
        job = loop["jobs"][name]
        if set(waiting_names(loop)) - {name} and not require_agent(name)["parallel"]:
            raise AgentError(f"{alias} can't work at the same time as others. Wait until they are done.")
        if restart:
            hold_job(loop, name)
        why = HUNG if restart else SIGNED_OUT if job["state"] == "sign" else "You were stopped before you finished this task." if job["state"] == "stopped" else f"Your last run ended with a problem: {job['result']}"
        job.update(state="working", run=new_run(), result=None, restarted=False, partial="", question="")
        save_loop(loop)
        chats.append_event(chat_id, "handoff", alias, job["shown"], again=True, **shown_step(loop), **shown_job(name, job))
    if restart and agent_is_busy(name):
        stop_agent(name)
    begin_again(loop, name, f"{why}\n\nCheck what is already done, then go on with it. The task:\n{job['task']}")


def go_on_signed_in(ready: set[str], chat_id: str | None = None) -> None:
    """Let paused agents go on whose provider is signed in, or that use another one now."""
    for loop in active_loops():
        if not loop.get("chat") or (chat_id and loop["chat"] != chat_id):
            continue
        for name, job in (loop.get("jobs") or {}).items():
            if job["state"] == "sign" and may_go_on(name, job["provider"], ready):
                try:
                    resume_job(loop["chat"], require_agent(name)["alias"])
                except AgentError:
                    pass  # somebody else was faster, or it must wait for the others
        master = loop["orchestrator"]
        if not loop.get("signed_out") or not may_go_on(master, loop["signed_out"], ready):
            continue
        with LOOP_LOCK:
            current = find_loop(str(loop["id"]))
            if not current or not current.get("active") or not current.get("signed_out"):
                continue
            current.update(signed_out="", run=new_run(), awaiting_reply=True)
            save_loop(current)
        tell_again(current, master, current["run"], SIGNED_OUT)


def may_go_on(name: str, provider: str, ready: set[str]) -> bool:
    return provider in ready or with_model(require_agent(name))["runtime"] != provider


def paused_providers() -> set[str]:
    loops = [loop for loop in active_loops() if loop.get("chat")]
    jobs = [job for loop in loops for job in (loop.get("jobs") or {}).values()]
    return {loop["signed_out"] for loop in loops if loop.get("signed_out")} | {job["provider"] for job in jobs if job["state"] == "sign"}


def watch_sign_ins() -> None:
    """Look now and then whether the user has signed in, for as long as an agent waits for that."""
    from . import providers  # it imports this module

    def watch() -> None:
        while True:
            time.sleep(SIGN_SECONDS)
            with LOOP_LOCK:
                waiting = paused_providers()
                if not waiting:
                    SIGN_WATCH.clear()
                    return
            try:
                found = [providers.check(provider) for provider in waiting]
                go_on_signed_in({item["id"] for item in found if item["state"] == "ready" and item["known"]})
            except Exception as exc:  # the next look may work
                print(f"could not check the sign-in: {exc}")

    with LOOP_LOCK:
        if not SIGN_WATCH and paused_providers():
            SIGN_WATCH.append(threading.Thread(target=watch, daemon=True))
            SIGN_WATCH[0].start()


def swap_provider(chat_id: str, alias: str, provider: str) -> None:
    """Use another provider for an agent in this chat, and let it go on."""
    from . import providers  # it imports this module

    member = chat_members(chat_id).get(alias)
    if not member:
        raise AgentError(f"There is no agent called {alias}.")
    found = providers.check(provider)
    if found["state"] != "ready":
        raise AgentError(f"{found['name']} is {'signed out too' if found['state'] == 'sign' else 'not installed'}.")
    set_chat_models(chat_id, {member["copy_of"] or alias: {"runtime": provider}})
    go_on_signed_in(set(), chat_id)


def answer_job(chat_id: str, alias: str, text: str, asked: int, files: list[str | dict[str, Any]] | None = None) -> None:
    """The user's answer starts the agent's next turn. Asked is the question it belongs to, in case two pages answer."""
    text = blank(text.strip())
    if not text:
        raise AgentError("message is empty")
    tagged = check_tags(chat_folders(chats.get_chat(chat_id)), files)
    with LOOP_LOCK:
        loop, name = open_job(chat_id, alias, "asking")
        job = loop["jobs"][name]
        if job["asked"] != asked:
            raise AgentError("This question was already answered.")
        question = "\n".join([job["question"], *(f"- {option}" for option in job["options"])])
        tagged = attachments.settle(chat_id, tagged)
        if decision := bool(job.get("decide")):
            made = flows.decided(loop["flow"], job, text)
            if made.get("remark"):
                made["remark"] += tags.text(tagged)
            job.update(state="finished", made=made, question="", options=[])
            loop["files"] = tags.merge(loop.get("files"), tagged)
            save_loop(loop)
            chats.append_event(chat_id, "answer", "you", text, to=alias, **({"ok": True} if job["decide"] == "ok" and made["go"] == "next" else {}), **shown_step(loop), **shown_tags(tagged))
            chats.mark_read(chat_id, asked)
    if decision:
        advance(str(loop["id"]), name)
        return
    with LOOP_LOCK:
        loop, name = open_job(chat_id, alias, "asking")
        job = loop["jobs"][name]
        if job["asked"] != asked:
            raise AgentError("This question was already answered.")
        full = text + tags.text(tagged)
        told, task = f"Your question:\n{question}\n\nTheir answer:\n{full}", job["task"]
        job.update(state="working", run=new_run(), result=None, partial="", question="", options=[])
        # Whoever goes on with this task later must know it too.
        job["task"] = f"{task}\n\nThe user was asked about this task:\n{question}\n\nThe user answered:\n{full}"
        loop["files"] = tags.merge(loop.get("files"), tagged)
        save_loop(loop)
        chats.append_event(chat_id, "answer", "you", text, to=alias, **shown_step(loop), **shown_tags(tagged))
        chats.append_event(chat_id, "handoff", alias, job["shown"], again=True, **shown_step(loop), **shown_job(name, job))
        chats.mark_read(chat_id, asked)
    begin_again(loop, name, f"The user answered your question.\n\n{told}\n\nGo on with your task:\n{task}")


def give_job(chat_id: str, alias: str, to: str) -> str:
    """Give an agent's task to another one, and stop it if it still works. Returns who got it."""
    with LOOP_LOCK:
        loop, name = open_job(chat_id, alias, "stopped", "failed", "working", "asking", "sign")
        old = loop["jobs"][name]
        wanted = find_chat_alias(chat_id, to)
        if wanted == alias:
            raise AgentError(f"{alias} already has this task. Pick another agent.")
        others = [job for key, job in loop["jobs"].items() if key != name and job["state"] in HELD | {"working"}]
        if others and not chat_roster(chat_id)[wanted]["parallel"]:
            raise AgentError(f"{wanted} can't work at the same time as others. Pick another agent, or wait until they are done.")
        target = chat_copy(chat_id, wanted, list(loop["jobs"]))
        if missing_keys_for_agent(target):
            raise AgentError(setup_key_ask())
        label, working = require_agent(target)["alias"], old["state"] == "working"
        if working:
            hold_job(loop, name)
        new = {"task": old["task"], "shown": old["shown"], "folder": old.get("folder"), "run": new_run(), "state": "working", "result": None, "from": alias}
        if flows.running(loop):
            loop["flow"]["by"][loop["flow"]["at"]] = target
        loop["jobs"] = {(target if key == name else key): (new if key == name else job) for key, job in loop["jobs"].items()}
        save_loop(loop)
        chats.append_event(chat_id, "note", "controller", f"You gave {alias}'s task to {label}.", left=alias, **shown_step(loop))
        chats.append_event(chat_id, "handoff", label, old["shown"], again=True, **shown_step(loop), **shown_job(target, new))
    if working and agent_is_busy(name):
        stop_agent(name)
    wrote = old.get("partial") or old["result"]
    begin_again(
        loop,
        target,
        f"You take over a task that {alias} did not finish. Files may be half changed, so check what is already done, then go on.\n\n"
        f"The task:\n{old['task']}\n\nThe last thing from {alias}:\n{wrote}",
    )
    return label


def skip_job(chat_id: str, alias: str) -> None:
    """Go on without the result of an agent that waits for the user."""
    with LOOP_LOCK:
        loop, name = open_job(chat_id, alias, *HELD, "failed")
        loop["jobs"][name].update(state="skipped", made={"go": "skip"})
        save_loop(loop)
        chats.append_event(chat_id, "note", "controller", f"The team goes on without {alias}.", left=alias, **shown_step(loop))
    advance(str(loop["id"]), name)


def end_leftover(name: str, state: dict[str, Any]) -> None:
    """End a provider's process that outlived the server which started it. Its output can't be read any more."""
    pid = state.get("pid")
    # Another program may have got the same number since, so the start time must match too.
    if pid and state.get("pid_made") and process_made(pid) == state["pid_made"]:
        append_log(name, f"[{now_iso()}] KILLED pid={pid}")
        end_process(pid)


def resume_loop() -> None:
    for loop in active_loops():
        waiting = loop.get("waiting_on")
        loop_id = str(loop.get("id"))
        if loop.get("chat"):
            # The turn's output went to the previous controller process and cannot be picked up again.
            for member in chat_members(loop["chat"]).values():
                state = read_state(member["name"])
                end_leftover(member["name"], state)
                state.update(status="stopped", pid=None, busy_since=None)
                write_state(member["name"], state)
            if working := waiting_names(loop) if loop.get("jobs") else []:
                with LOOP_LOCK:
                    for name in working:
                        hold_job(loop, name, restarted=True)
                watch_sign_ins()
                continue
            if loop.get("signed_out") or any(job["state"] in HELD for job in (loop.get("jobs") or {}).values()):
                watch_sign_ins()
                continue  # still waits for the user
            stop_loop("The controller restarted during this turn. Send a message to carry on.", loop_id, "interrupted")
            continue
        if not waiting:
            stop_loop("loop had no waiting agent", loop_id)
            continue
        try:
            state = refresh_liveness(waiting, read_state(waiting))
        except AgentError as exc:
            stop_loop(str(exc), loop_id)
            continue
        if state.get("status") == "busy":
            continue
        if loop.get("paused"):
            continue
        if loop.get("pending_user") and not loop.get("awaiting_reply"):
            apply_pending_interrupt(loop_id)
            continue
        if loop.get("awaiting_reply"):
            continue_loop(waiting)
        elif loop.get("paused_continue"):
            continue_loop(str(loop["paused_continue"]), force=True)


def send_message(name: str, prompt: str, *, source: str = "user", run: str | None = None, files: list[dict[str, Any]] | None = None) -> None:
    agent = require_agent(name)
    if not prompt.strip():
        raise AgentError("message is empty")
    prompt = prompt.strip()
    started_loop_id = None
    if source == "user" and active_loops():
        interrupt_loop(prompt)
        print("queued loop interrupt")
        return
    with lock_for(name):
        state = refresh_liveness(name, read_state(name))
        # A crashed chat agent picks its session up again; there is no respawn button in a chat.
        stopped = state["status"] == "stopped" or (state["status"] == "dead" and agent.get("chat"))
        if stopped:
            # From here on, the end of the run that was stopped no longer counts. It could mark the new one as dead.
            run = state["run"] = run or new_run()
            write_state(name, state)
    if stopped:
        start_agent(name, reopen_terminal=not agent.get("chat"))
    with lock_for(name):
        state = refresh_liveness(name, read_state(name))
        if state["status"] == "busy":
            raise AgentError(f"{name} is busy; wait, or kill and respawn it")
        if state["status"] == "dead":
            raise AgentError(f"{name} is dead; respawn it first")
        run = run or new_run()
        state["run"] = run
        write_state(name, state)
    if source in {"user", "master"} and is_orchestrator(agent):
        started_loop_id = start_loop(name, prompt, run, files)
    try:
        worker = threading.Thread(target=guarded_turn, args=(name, prompt, run, WORKERS.get(name)), daemon=True)
        WORKERS[name] = worker
        worker.start()
    except Exception:
        if started_loop_id:
            stop_loop("could not start orchestrator turn", started_loop_id)
        raise
    print(f"sent to {name}")


def guarded_turn(name: str, prompt: str, run: str, previous: threading.Thread | None = None) -> None:
    """Run a turn; in a chat, show a crash of the turn itself instead of waiting forever."""
    TURN.run = run
    try:
        if previous:
            # A stopped process may still be closing. Two at once would share one session.
            previous.join(CLOSE_SECONDS)
            if previous.is_alive() and (agent_configs().get(name) or {}).get("chat"):
                raise AgentError("its last run is still closing. Try again in a moment")
        run_turn(name, prompt)
    except Exception as exc:
        agent = agent_configs().get(name) or {}
        if not agent.get("chat"):
            raise
        append_log(name, f"[{now_iso()}] ERROR: {exc}")
        with lock_for(name):
            state = read_state(name)
            if is_run(state, run):
                proc = PROCS.get(name)
                if proc is not None and not (previous and previous.is_alive()):
                    PROCS.pop(name)
                    if proc.poll() is None:
                        end_process(proc.pid)
                state.update(status="dead", pid=None, busy_since=None, last_error=str(exc))
                write_state(name, state)
        loop = loop_waiting_on(name)
        if not loop or not is_current(name, run):
            return
        if loop.get("jobs") is not None:
            finish_job(str(loop["id"]), name, run=run)
        else:
            stop_loop(f"{agent['alias']} could not run: {exc}", str(loop["id"]))


# --- chats -------------------------------------------------------------------
# A chat owns one master and its own copies of the presets, so each chat has separate sessions.


def presets() -> list[dict[str, Any]]:
    """Agents a chat can use, without the numbered copies the controller spawned by itself."""
    live = {name: agent for name, agent in team_agents().items() if not agent["killed"]}
    out = []
    for name, agent in live.items():
        original = live.get(re.sub(r"\d+$", "", name))
        if original and original["name"] != name and all(
            original[key] == agent[key] for key in ("role", "instructions", "runtime")
        ):
            continue
        out.append(agent)
    return out


def chat_members(chat_id: str) -> dict[str, dict[str, Any]]:
    return {agent["alias"]: agent for agent in agent_configs().values() if agent.get("chat") == str(chat_id)}


def chat_roster(chat_id: str) -> dict[str, dict[str, Any]]:
    roster = {agent["name"]: agent for agent in presets()}
    roster.update(chat_members(chat_id))
    return {alias: agent for alias, agent in roster.items() if not is_orchestrator(agent)}


def add_chat_member(chat_id: str, alias: str, runtime: str, **fields: Any) -> str:
    name = f"{alias[: 30 - len(str(chat_id))]}-c{chat_id}"
    with CONFIG_LOCK:
        cfg = load_config()
        if any(item["name"] == name for item in cfg["agents"]):
            raise AgentError(f"agent already exists: {alias}")
        chat = chats.get_chat(chat_id)
        cfg["agents"].append(
            {
                "name": name,
                "alias": alias,
                "chat": str(chat_id),
                "project": chat["project"],
                **({"focus": chat["focus"]} if chat.get("focus") else {}),
                "runtime": runtime,
                "cwd": f"workspace/{name}",
                **fields,
            }
        )
        save_config(cfg)
    return name


def find_chat_alias(chat_id: str, wanted: str) -> str:
    wanted = wanted.strip().lower()
    roster = chat_roster(chat_id)
    alias = wanted if wanted in roster else None
    if alias is None:
        alias = next((key for key, agent in roster.items() if wanted in {agent["name"], agent["role"].lower()}), None)
    if alias is None:
        alias = next((key for key, agent in roster.items() if wanted in agent["role"].lower()), None)
    if alias is None:
        raise AgentError(
            f"There is no agent called {wanted}. Available: {', '.join(roster) or 'none'}. CREATE one if you need another role."
        )
    return alias


def resolve_chat_target(chat_id: str, wanted: str) -> str:
    alias = find_chat_alias(chat_id, wanted)
    members = chat_members(chat_id)
    if alias in members:
        return members[alias]["name"]
    return add_chat_member(chat_id, alias, chat_roster(chat_id)[alias]["runtime"], preset=alias)


def chat_copy(chat_id: str, alias: str, taken: list[str]) -> str:
    """The chat's agent, or another copy of it when it already has a task in this batch."""
    first = resolve_chat_target(chat_id, alias)
    if first not in taken:
        return first
    agent = require_agent(first)
    original = agent["copy_of"] or alias
    members = chat_members(chat_id)
    for member in members.values():
        if original in {member["alias"], member["copy_of"]} and member["name"] not in taken:
            return member["name"]
    number = 2
    while f"{original[:24]}-{number}" in chat_roster(chat_id):
        number += 1
    source = resolve_chat_target(chat_id, original)
    return add_chat_member(chat_id, f"{original[:24]}-{number}", agent["runtime"], preset=source, copy_of=original)


def run_chat_command(chat_id: str, parsed: dict[str, str]) -> str:
    """Commands from a chat's master act on that chat. Only CREATE reaches further: it adds a preset every chat can use."""
    kind, alias = parsed["kind"], (parsed.get("agent") or "").strip().lower()
    if kind in {"stop", "pause", "resume", "kill", "restore"}:
        return f"{parsed['command']} is not available in a chat. Agents stop after each turn. Continue, or reply DONE: or ASK:."
    if kind == "memory":
        chat, text = chats.get_chat(chat_id), (parsed.get("text") or "").strip()
        try:
            place = task_folder(chat_id, parsed.get("folder") or "")
        except AgentError as exc:
            return f"Nothing was read or saved. {exc}"  # the master can try again
        where = (place["path"], "") if place else (chat["project"], chat.get("group") if find_project(load_config(), chat.get("group")) else "")
        whose = f"The memory of the folder {place['name']}" if place else "Project memory" if where[1] else "Team memory"
        if not text:
            return team.read_memory(*where) or f"{whose} is empty."
        team.write_memory(text, *where)
        result = f"{whose} is saved."
    elif kind == "flows":
        return flow_help(parsed["target"])
    elif kind == "saveflow":
        return write_flow(chat_id, parsed["text"])
    elif kind in {"workers", "saveworker"}:
        from . import shifts  # it needs this module

        return shifts.guide(chat_id, parsed["target"]) if kind == "workers" else shifts.prepare(chat_id, parsed["text"])
    elif kind == "create":
        master = next((agent for agent in chat_members(chat_id).values() if is_orchestrator(agent)), None)
        runtime = (parsed.get("runtime") or default_provider(master)).lower()
        if alias in chat_roster(chat_id):
            return f"{alias} is already available. Hand off to it."
        if not NAME_RE.match(alias) or runtime not in RUNTIMES:
            return "CREATE needs a simple lower-case name. RUNTIME: is optional and can be claude, codex or cursor."
        role = parsed.get("role") or alias
        if role.strip().lower() == "orchestrator" or alias == "orchestrator":
            return "A chat has one master. Create a different role."
        if alias in agent_configs():
            return f"The user removed an agent called {alias}. Pick another name, or ask them to restore it on the Agents page."
        try:
            create_agent(alias, runtime, role, parsed.get("instructions") or "")
        except AgentError as exc:
            return f"Could not create {alias}: {exc}"
        result = f"Added {alias} ({role}) to your agents. Every chat can use it."
    elif kind in {"update", "respawn"}:
        members = chat_members(chat_id)
        master = next((agent for agent in members.values() if is_orchestrator(agent)), None)
        if alias in {"master", "orchestrator"} and master:
            name = master["name"]
        else:
            try:
                name = resolve_chat_target(chat_id, alias)
            except AgentError as exc:
                return str(exc)
        if kind == "update":
            if not parsed.get("role") and not parsed.get("instructions"):
                return "UPDATE needs ROLE: or INSTRUCTIONS:."
            update_agent(name, role=parsed.get("role") or "", instructions=parsed.get("instructions") or "")
            result = f"Changed {alias} for this chat."
        else:
            with lock_for(name):
                write_state(name, default_state(require_agent(name)))
            result = f"Restarted {alias} with an empty session."
    else:
        return execute_command(parsed, source="loop")
    chats.append_event(chat_id, "note", "master", result)
    return result


def keep_reply_before_interrupt(chat_id: str, reply: str) -> None:
    """The user wrote while the master was working. Keep the answer it gave."""
    if flows.running(chat_loop(chat_id)) or (flows.STEER_RE.search(reply) and open_flow(chat_id)):
        reply = flows.steered(reply)[0]
    parsed, said, left = read_chat_reply(chat_id, reply)
    if reply and (parsed is None or parsed["kind"] in {"done", "ask"}):
        from . import shifts  # it needs this module

        note = shifts.keep_note(chat_id, left.note) if left else ""
        chats.append_event(chat_id, "reply", "master", list_options(said), **({"left": note} if note else {}))


def chat_loop(chat_id: str) -> dict[str, Any] | None:
    return next((loop for loop in active_loops() if loop.get("chat") == str(chat_id)), None)


def set_chat_models(chat_id: str | None, wanted: dict[str, str | dict[str, str]]) -> dict[str, dict[str, str]]:
    """Choose models for one chat, as a name or as {runtime, model, effort} to use another provider.

    An empty model or effort means the provider's default, or the agent's usual one if it is the agent's own provider.
    """
    known = chat_roster(chat_id) if chat_id else {item["name"]: item for item in presets() if not is_orchestrator(item)}
    master = find_orchestrator()
    own = chat_members(chat_id).get("master") if chat_id else None
    if own or master:
        known["master"] = own or require_agent(master)
    models = dict(chats.get_chat(chat_id).get("models") or {}) if chat_id else {}
    for alias, choice in wanted.items():
        if alias not in known:
            raise AgentError(f"There is no agent called {alias}.")
        usual = known[alias]["runtime"]
        choice = choice if isinstance(choice, dict) else {"model": choice}
        runtime, model = choice.get("runtime") or usual, check_model(choice.get("model"))
        if runtime not in RUNTIMES:
            raise AgentError("provider must be claude, codex, or cursor")
        effort = check_effort(runtime, choice.get("effort"))
        if runtime != usual:
            which_runtime(runtime)
        models.pop(alias, None)
        if model or effort or runtime != usual:
            models[alias] = {"runtime": runtime, "model": model, **({"effort": effort} if effort else {})}
    if chat_id:
        chats.update_chat(chat_id, models=models)
    return models


def send_chat(
    chat_id: str | None,
    message: str,
    project: str | None = None,
    models: dict[str, str | dict[str, str]] | None = None,
    group: str = "",
    files: list[str | dict[str, Any]] | None = None,
    again: bool = False,
    flow: str = "",
    instead: dict[str, str] | None = None,
    make: str = "",
    shift: dict[str, Any] | None = None,
    focus: str = "",
) -> dict[str, Any]:
    """Send to a chat, or start a new one when chat_id is None. focus is the folder of its project that a new one works in, or nothing for all.

    With flow, the message starts that flow, and can be empty if the flow asks for nothing. instead names other agents for those that are no longer on the team.
    With make, it says what a flow should do: "new", or the id of the one to change.
    shift starts a scheduled worker's chat, see shifts.py. It brings its own copy of the flow, a text that only the agents see, and one for the master's last reply.

    files are the paths the user tagged, parts of files, or attached files, see tags.check. With again, the message goes on with the last request, and so do its tags.
    """
    message = blank(message.strip())
    known = flow_book.find(flows_book(), flow or make) if flow or make else None
    if shift and shift["flow"]:
        flow, known = shift["flow"]["id"], shift["flow"]
    if (flow or (make and make != "new")) and not known:
        raise AgentError("This flow no longer exists.")
    if not message and (not flow or known.get("ask")):
        raise AgentError("message is empty")
    with CHAT_LOCK:
        loop = chat_loop(chat_id) if chat_id else None
        if loop and (flow or make):
            raise AgentError(f"The team is still at work here. {'Start' if flow else 'Change'} the flow when it is done, or in a new chat.")
        folders = chat_folders(chats.get_chat(chat_id)) if chat_id else []
        tagged = check_tags(folders, files) if chat_id else []
        if again and not loop:
            tagged = tags.merge(tags.check(folders, request_tags(chat_id, again=True), skip_missing=True), tagged)
        # An answer to the master goes on with the request it asked about.
        earlier = tags.check(folders, request_tags(chat_id), skip_missing=True) if chat_id and not loop else []
        if loop:
            tagged = attachments.settle(chat_id, tagged)
            chats.append_event(chat_id, "user", "you", message, **shown_tags(tagged))
            try:
                interrupt_loop(message, str(loop["id"]), tagged)
                return chats.get_chat(chat_id)
            except AgentError:
                pass  # It ended just now, so this message starts the next request.
        preset = find_orchestrator()
        if chat_id:
            chat = chats.get_chat(chat_id)
            if chat.get("project") and not Path(chat["project"]).is_dir():
                raise AgentError(f"This chat's folder is missing: {chat['project']}. Put it back, or move the chat to another project.")
            if chat.get("focus") and not Path(chat["focus"]).is_dir():
                raise AgentError(f"The folder this chat works in is missing: {chat['focus']}. Put it back, or choose another one in the message box.")
            plan = ready_flow(known, chat.get("project"), instead or {}) if flow else None
        else:
            if not preset:
                raise AgentError("There is no master agent. Add one with the role orchestrator.")
            if group:
                project = main_folder(group)
            # A worker without a project has none. Where the user was last has nothing to do with it.
            folder = str(check_folder(project)) if project else None if shift else default_folder()
            plan = ready_flow(known, folder, instead or {}) if flow else None
            chosen = set_chat_models(None, models or {})
            folders = chat_folders({"project": folder, "group": group})
            tagged, focus = check_tags(folders, files), check_focus(folders, focus)
            chat = chats.create_chat(shift["title"], folder, group, worker=shift["worker"], slot=shift["slot"]) if shift else chats.create_chat(message or known["name"], folder, group, **({"focus": focus} if focus else {}))
            if chosen:
                chats.update_chat(chat["id"], models=chosen)
        master = next((item["name"] for item in chat_members(chat["id"]).values() if is_orchestrator(item)), None)
        if not master:
            if not preset:
                raise AgentError("There is no master agent. Add one with the role orchestrator.")
            master = add_chat_member(chat["id"], "master", require_agent(preset)["runtime"], preset=preset)
        if not loop:
            try:
                tagged = attachments.settle(chat["id"], tagged)
            except attachments.AttachError:
                if not chat_id:
                    erase_chat(chat)  # The message stays in the box, so this chat would be an empty one.
                raise
            # The last request goes on where it was, also in a flow: after a stop, or with an answer to the master.
            before = open_flow(chat["id"]) if not flow and not make and (again or chat.get("last_kind") == "ask") else None
            event = chats.append_event(chat["id"], "user", "you", message, **shown_tags(tagged), **({"again": True} if again or before else {}), **({"flow": plan["name"]} if plan else {}), **({"makes": known["name"] if known else ""} if make else {}))
            if plan or before:
                full, files = message + tags.text(tagged) + (f"\n\n{shift['text']}" if shift else ""), tags.merge(earlier, tagged)
                loop_id = start_loop(master, full, new_run(), files, before or flows.begin(plan, event["n"], full, shift["ending"] if shift else ""))
                if before and not again:
                    try:
                        dispatch_loop_message(master, flows.steer_text(before, full, ""), loop_id)
                    except AgentError as exc:
                        stop_loop(str(exc), loop_id)
                else:
                    go_step(loop_id, before.get("held") or {"go": "again"} if before else {"go": "begin"})
                return chats.get_chat(chat["id"])
        halted = None if make else open_flow(chat["id"])
        added = f"{shift['text']}\n{shift['ending']}".strip() if shift else make_text(make) if make else flows.paused_text(halted) if halted else ""
        try:
            send_message(master, message + tags.text(tagged) + (f"\n\n{added}" if added else ""), source="master", files=tags.merge(earlier, tagged))
        except AgentError as exc:
            chats.append_event(chat["id"], "stopped", "controller", str(exc), outcome="failed")
        return chats.get_chat(chat["id"])


def check_tags(folders: list[dict[str, Any]], wanted: list[str | dict[str, Any]] | None) -> list[dict[str, Any]]:
    try:
        return tags.check(folders, wanted or [])
    except tags.TagError as exc:
        raise AgentError(str(exc)) from exc


def shown_tags(tagged: list[dict[str, Any]]) -> dict[str, Any]:
    """What the chat's events keep about the files the user tagged."""
    return {"files": tagged} if tagged else {}


def request_tags(chat_id: str | None, *, again: bool = False) -> list[dict[str, Any]]:
    """What was tagged for the last request, if it still goes on: the master asked something, or, with again, it was stopped."""
    events = [item for item in chats.read_events(chat_id) if item["kind"] != "note"] if chat_id else []
    if again:
        while events and events[-1]["kind"] == "stopped":
            events.pop()
    elif not events or (events[-1]["kind"], events[-1]["who"]) != ("ask", "master"):
        return []
    found: list[dict[str, Any]] = []
    for item in reversed(events):
        if item["kind"] in {"reply", "stopped"} and not item.get("going"):
            break
        if item["kind"] in {"user", "answer"}:
            found = [*(item.get("files") or []), *found]
    return found


def check_folder(path: str) -> Path:
    folder = Path(path).expanduser()
    if not folder.is_absolute() or not folder.is_dir():
        raise AgentError(f"folder does not exist: {path}")
    return folder.resolve()


def default_folder() -> str | None:
    """New chats start in the folder the user chose last, wherever they chose it."""
    cfg = load_config()
    if group := find_project(cfg, cfg.get("new_chat_group")):
        return group["folders"][0]["path"]
    recent = sorted(chats.list_chats(), key=lambda chat: int(chat["id"]), reverse=True)
    used = [chat.get("project") for chat in recent if not chat.get("imported") and not chat.get("worker")]
    for path in [cfg.get("new_chat_folder"), cfg.get("project"), *used]:
        if path and Path(path).is_dir():
            return path
    return None


def default_group() -> str:
    """The project with several folders that new chats start in, if it is one."""
    cfg = load_config()
    return cfg["new_chat_group"] if find_project(cfg, cfg.get("new_chat_group")) else ""


def set_default_folder(path: str, group: str = "") -> str:
    folder = main_folder(group) if group else str(check_folder(path))
    with CONFIG_LOCK:
        cfg = load_config()
        if (cfg.get("new_chat_folder"), cfg.get("new_chat_group") or "") != (folder, group):
            cfg["new_chat_folder"], cfg["new_chat_group"] = folder, group
            save_config(cfg)
    return folder


# --- named projects, with one or more folders --------------------------------
#
# A folder on its own is a project without a name. Named ones are saved in agents.json. Their first folder is
# the main one: chats keep it as their "project", and agents start there, unless the user chose another of its
# folders for a chat. That is the chat's "focus", which its agents' entries repeat. Sessions belong to where agents start.


def find_project(cfg: dict[str, Any], id: str | None) -> dict[str, Any] | None:
    return next((item for item in cfg.get("projects") or [] if id and item["id"] == id), None)


def main_folder(id: str) -> str:
    found = find_project(load_config(), id)
    if not found:
        raise AgentError("This project no longer exists.")
    return found["folders"][0]["path"]


def folder_names(paths: list[str]) -> list[str]:
    """Short names. Two folders with the same one also show the folder above."""
    names = [Path(path).name or path for path in paths]
    return ["/".join(Path(path).parts[-2:]) if [item.lower() for item in names].count(name.lower()) > 1 else name for name, path in zip(names, paths)]


def list_projects() -> list[dict[str, Any]]:
    out = []
    for item in load_config().get("projects") or []:
        names = folder_names([folder["path"] for folder in item["folders"]])
        out.append({**item, "folders": [{**folder, "name": name, "exists": Path(folder["path"]).is_dir()} for folder, name in zip(item["folders"], names)]})
    return out


def chat_folders(chat: dict[str, Any], cfg: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Every folder a chat works in, the main one first."""
    if not chat.get("project"):
        return []
    found = find_project(cfg or load_config(), chat.get("group"))
    items = found["folders"] if found else [{"path": chat["project"], "note": ""}]
    names = folder_names([item["path"] for item in items])
    return [{**item, "name": name, "exists": Path(item["path"]).is_dir()} for item, name in zip(items, names)]


def start_folder(chat: dict[str, Any]) -> str | None:
    """Where a chat's agents start."""
    return chat.get("focus") or chat.get("project")


def other_folders(chat: dict[str, Any]) -> list[str]:
    """The folders of its project that a chat's agents can also work in."""
    return [item["path"] for item in chat_folders(chat) if item["exists"] and item["path"] != start_folder(chat)]


def check_focus(folders: list[dict[str, Any]], path: str) -> str:
    """The one of these folders that a chat works in. Nothing means all of them."""
    if not path:
        return ""
    found = next((item for item in folders if os.path.normcase(item["path"]) == os.path.normcase(path)), None)
    if not found:
        raise AgentError(f"{Path(path).name} is no longer in this project. Choose another folder to work in.")
    if not found["exists"]:
        raise AgentError(f"The folder {found['name']} is missing at the moment.")
    return found["path"]


def folders_text(folders: list[dict[str, Any]], here: dict[str, Any] | None = None, focus: dict[str, Any] | None = None) -> str:
    """What agents hear about the folders. here is the one of their task, and focus the one the user chose for the chat."""
    if len(folders) < 2:
        return f" About this project's folder: {flatten_prompt(folders[0]['note'])}." if folders and folders[0]["note"] else ""
    first = focus or folders[0]
    folders = [first, *(item for item in folders if item is not first)]
    shown = "; ".join(f"{item['name']}{' (' + flatten_prompt(item['note']) + ')' if item['note'] else ''}: {item['path']}" for item in folders if item["exists"])
    text = (
        f" This project has several folders, and you can read and change files in all of them: {shown}. You start in the first one. "
        + (f"But your task is in {here['name']}, so work in {here['path']}. " if here and here is not first else "Your task is there. " if here else "")
        + (f"The user chose {focus['name']} for this chat: do the work there, and change files in the other folders only if the user or your task asks for that. " if focus and here in (None, focus) else "")
        + "Before you work in another one, read its AGENTS.md or CLAUDE.md, if it has one, and follow it there. "
        "Write the full path of files outside the first folder. Each folder can be its own git repository."
    )
    if gone := [item for item in folders if not item["exists"]]:
        text += f" Missing at the moment, so leave them alone: {', '.join(item['name'] for item in gone)}."
    return text


def save_project(id: str, name: str, folders: list[dict[str, str]], start: str = "") -> dict[str, Any]:
    """Change a project or make a new one. Given the folder start, that folder becomes the project and brings its chats."""
    # Only this function changes projects, always under CHAT_LOCK. chat_loop() must not be asked under CONFIG_LOCK.
    with CHAT_LOCK:
        cfg = load_config()
        old = find_project(cfg, id)
        if id and not old:
            raise AgentError("This project no longer exists.")
        same = lambda a, b: os.path.normcase(a or "") == os.path.normcase(b or "")  # noqa: E731
        had = [item["path"] for item in old["folders"]] if old else []
        found: list[dict[str, str]] = []
        for item in folders:
            # One that is missing for now can stay, but a new one has to exist.
            kept = next((path for path in had if same(path, item["path"])), None)
            path = kept or str(check_folder(item["path"]))
            for other in found:
                if same(path, other["path"]):
                    raise AgentError(f"{Path(path).name} is already in this project.")
                inner, outer = (path, other["path"]) if Path(path).is_relative_to(other["path"]) else (other["path"], path)
                if Path(inner).is_relative_to(outer):
                    raise AgentError(f"{Path(inner).name} is inside {Path(outer).name}, so its files would appear twice. Agents can already work in it.")
            found.append({"path": path, "note": flatten_prompt(item.get("note") or "")[:200]})
        if not found:
            raise AgentError("A project needs at least one folder.")
        main, mine = found[0]["path"], [chat for chat in chats.list_chats() if (chat.get("group") == id if old else not chat.get("group") and start and same(chat.get("project"), start))]
        moving = [chat for chat in mine if not same(chat.get("project"), main)]
        if busy := next((chat for chat in moving if chat_loop(chat["id"])), None):
            raise AgentError(f"“{busy['title']}” is working. Stop it or wait before changing the main folder.")
        lost = [chat for chat in mine if chat.get("focus") and not any(same(chat["focus"], item["path"]) for item in found)]
        if busy := next((chat for chat in lost if chat_loop(chat["id"])), None):
            raise AgentError(f"“{busy['title']}” is working in {Path(busy['focus']).name}. Stop it or wait before taking this folder out.")
        # Agents of a chat with a folder of its own stay there when only the main one changes.
        elsewhere = [chat for chat in mine if chat in lost or (chat in moving and not chat.get("focus"))]
        group = id or uuid.uuid4().hex[:12]
        project = {"id": group, "name": " ".join(name.split())[:80] or Path(main).name, "folders": found}
        others = [item for item in cfg.get("projects") or [] if not old or item["id"] != id]
        at = next((n for n, item in enumerate(cfg.get("projects") or []) if old and item["id"] == id), len(others))
        starts_here = cfg.get("new_chat_group") == id if old else not default_group() and same(default_folder(), start)
        with CONFIG_LOCK:
            cfg = load_config()
            cfg["projects"] = [*others[:at], project, *others[at:]]
            for item in cfg.get("agents", []):
                if any(item.get("chat") == chat["id"] for chat in moving):
                    item["project"] = main
                if any(item.get("chat") == chat["id"] for chat in lost):
                    item.pop("focus", None)
            if starts_here:
                cfg["new_chat_folder"], cfg["new_chat_group"] = main, group
            if start and not old:
                variables.moved(cfg, start, f"project:{group}")
            if start and not old and "folders" in cfg:
                cfg["folders"] = [path for path in cfg["folders"] if not same(path, start)]  # the project takes its place
            save_config(cfg)
        for chat in mine:
            chats.update_chat(chat["id"], group=group, project=main, **({"moved": True} if chat in elsewhere else {}), **({"focus": ""} if chat in lost else {}))
        for chat in moving:
            attachments.carry(chat["id"])
        for chat in elsewhere:
            chats.append_event(chat["id"], "note", "controller", f"Now working in {main}")
        return project


def remove_project(id: str) -> str:
    """Forget a project. Its chats stay in the folder their agents start in, and nothing on the disk changes."""
    with CHAT_LOCK:
        main, mine = main_folder(id), [chat for chat in chats.list_chats() if chat.get("group") == id]
        leaving = [chat for chat in mine if chat.get("focus") and os.path.normcase(chat["focus"]) != os.path.normcase(main)]
        if busy := next((chat for chat in leaving if chat_loop(chat["id"])), None):
            raise AgentError(f"“{busy['title']}” is working in {Path(busy['focus']).name}. Stop it or wait before removing the project.")
        with CONFIG_LOCK:
            cfg = load_config()
            cfg["projects"] = [item for item in cfg["projects"] if item["id"] != id]
            for item in cfg.get("agents", []):
                if any(item.get("chat") == chat["id"] for chat in mine):
                    item.pop("focus", None)
            variables.moved(cfg, f"project:{id}", main)
            if cfg.get("new_chat_group") == id:
                cfg["new_chat_group"] = ""
            save_config(cfg)
        for chat in mine:
            chats.update_chat(chat["id"], group="", focus="", **({"moved": True} if chat in leaving else {}))
        for chat in leaving:
            chats.append_event(chat["id"], "note", "controller", f"Now working in {main}")
        return main


def pinned_folders(cfg: dict[str, Any]) -> list[str]:
    """Until the user pins something, start with the current project."""
    if "folders" in cfg:
        return list(cfg["folders"])
    project = current_project()
    return [str(project)] if project and project.is_dir() else []


def nearby_folders(known: list[str]) -> list[str]:
    """Other projects that sit next to the folders already in use."""
    home = Path.home().resolve()
    parents = dict.fromkeys(Path(path).parent for path in known)
    out = []
    for parent in parents:
        # Listing a whole drive or home folder would be noise, not projects.
        if parent == home or parent == Path(parent.anchor) or not parent.is_dir():
            continue
        try:
            found = [item for item in parent.iterdir() if item.is_dir() and not item.name.startswith((".", "$"))]
        except OSError:
            continue
        out += [str(item) for item in sorted(found, key=lambda item: item.name.lower())]
    return out


def list_folders() -> dict[str, Any]:
    """Pinned folders first, then every other folder a chat has used, newest first, and the one for new chats."""
    pinned = pinned_folders(load_config())
    project, start = current_project(), default_folder()
    projects = list_projects()
    used = [chat["project"] for chat in chats.list_chats() if chat.get("project") and not find_project({"projects": projects}, chat.get("group"))]
    parts = [folder["path"] for item in projects for folder in item["folders"]]
    alone = {os.path.normcase(path) for path in [*pinned, *used]}
    out: dict[str, dict[str, Any]] = {}
    for path in [*pinned, *used, *([str(project)] if project else []), *([start] if start else []), *parts]:
        key = os.path.normcase(path)
        if key not in out:
            # part: only used inside a project with several folders.
            out[key] = {"path": path, "pinned": path in pinned, "exists": Path(path).is_dir(), "part": key not in alone and any(os.path.normcase(part) == key for part in parts)}
    known = [item for item in out.values() if item["pinned"] or item["exists"]]
    return {
        "folders": known,
        "nearby": [path for path in nearby_folders([item["path"] for item in known]) if os.path.normcase(path) not in out],
        "default": start,
        "projects": projects,
    }


def pin_folder(path: str, pinned: bool) -> None:
    folder = str(check_folder(path)) if pinned else path
    with CONFIG_LOCK:
        cfg = load_config()
        others = [item for item in pinned_folders(cfg) if os.path.normcase(item) != os.path.normcase(folder)]
        cfg["folders"] = [*others, folder] if pinned else others
        save_config(cfg)


def known_folder(path: str | None) -> str | None:
    """Limit memory reads and writes to folders the user has chosen."""
    if path and not any(item["path"] == path for item in list_folders()["folders"]):
        raise AgentError(f"not one of your folders: {path}")
    return path or None


def known_memory(path: str | None, group: str = "") -> tuple[str | None, str]:
    """Which memory the page means: that of a named project, or that of a folder."""
    if group and not find_project(load_config(), group):
        raise AgentError("This project no longer exists.")
    return (None, group) if group else (known_folder(path), "")


def move_chat(chat_id: str, path: str, group: str = "") -> dict[str, Any]:
    """Switch a chat's folder or project. CLI sessions belong to a folder, so the next turn starts a new one."""
    folder = str(check_folder(main_folder(group) if group else path))
    with CHAT_LOCK:
        chat = chats.get_chat(chat_id)
        if chat.get("project") and os.path.normcase(chat["project"]) == os.path.normcase(folder) and (chat.get("group") or "") == group:
            return chat
        if chat_loop(chat_id):
            raise AgentError("This chat is working. Stop it or wait before changing its folder.")
        with CONFIG_LOCK:
            cfg = load_config()
            for item in cfg.get("agents", []):
                if item.get("chat") == str(chat_id):
                    item["project"] = folder
                    item.pop("focus", None)
            cfg["new_chat_folder"], cfg["new_chat_group"] = folder, group
            save_config(cfg)
        chats.update_chat(chat_id, project=folder, group=group, focus="", moved=True)
        attachments.carry(chat_id)
        chats.append_event(chat_id, "note", "controller", f"Now working in {find_project(cfg, group)['name'] if group else folder}")
        return chats.get_chat(chat_id)


def focus_chat(chat_id: str, path: str) -> dict[str, Any]:
    """Choose the folder of its project that a chat works in, or all of them. As in move_chat, agents that start elsewhere begin new sessions."""
    with CHAT_LOCK:
        chat = chats.get_chat(chat_id)
        folders = chat_folders(chat)
        focus = check_focus(folders, path)
        if focus == (chat.get("focus") or ""):
            return chat
        if chat_loop(chat_id):
            raise AgentError("This chat is working. Stop it or wait before changing its folder.")
        with CONFIG_LOCK:
            cfg = load_config()
            for item in cfg.get("agents", []):
                if item.get("chat") == str(chat_id):
                    item["focus"] = focus
            save_config(cfg)
        chats.update_chat(chat_id, focus=focus, **({"moved": True} if (focus or chat["project"]) != start_folder(chat) else {}))
        name = next((item["name"] for item in folders if item["path"] == focus), "all folders of the project")
        chats.append_event(chat_id, "note", "controller", f"Now working in {name}")
        return chats.get_chat(chat_id)


def stop_chat(chat_id: str) -> None:
    with LOOP_LOCK:  # so that nobody new starts between looking and stopping
        loop = chat_loop(chat_id)
        if not loop:
            return
        working = waiting_names(loop)
        stop_loop("You stopped this.", str(loop["id"]), "stopped")
    for name in working:
        if agent_is_busy(name):
            stop_agent(name)


def delete_chat(chat_id: str) -> None:
    """Remove a chat, its agents, their logs and what was attached for good. Files the agents wrote stay where they are."""
    chat = chats.get_chat(chat_id)
    stop_chat(chat_id)
    names = [agent["name"] for agent in chat_members(chat_id).values()]
    for name in names:
        # A stopped turn still writes its last lines, which would bring the files back.
        worker = WORKERS.get(name)
        if worker and worker is not threading.current_thread():
            worker.join(timeout=10)
            if worker.is_alive():
                raise AgentError("This chat is still stopping. Try again in a moment.")
    with CHAT_LOCK:
        if chat_loop(chat_id):
            raise AgentError("This chat started working again. Stop it first.")
        erase_chat(chat)


def erase_chat(chat: dict[str, Any]) -> None:
    """Remove a chat that nobody works in. The caller holds CHAT_LOCK."""
    chat_id = chat["id"]
    names = [agent["name"] for agent in chat_members(chat_id).values()]
    with CONFIG_LOCK:
        cfg = load_config()
        cfg["agents"] = [item for item in cfg.get("agents", []) if item.get("chat") != str(chat_id)]
        save_config(cfg)
    with LOOP_LOCK:
        write_loops([item for item in read_loops() if item.get("chat") != str(chat_id)])
    chats.delete_chat(chat_id)
    for name in names:
        WORKERS.pop(name, None)
        for path in (state_path(name), log_path(name), raw_path(name)):
            path.unlink(missing_ok=True)
    team.forget_agents(set(names))
    views.forget(chat_id)
    attachments.remove(chat)


def chat_status(chat: dict[str, Any], loops: list[dict[str, Any]]) -> dict[str, Any]:
    loop = next((item for item in loops if item.get("chat") == chat["id"]), None)
    working = None
    if loop:
        if loop.get("signed_out"):
            return {**chat, "working": None, "jobs": [{"who": "master", "state": "sign", "restarted": False, "provider": loop["signed_out"]}]}
        everyone, waits = [], []
        jobs = loop.get("jobs") or {}
        # Agents that ask, stopped or failed, as long as the user can still decide about them.
        if loop.get("awaiting_reply"):
            waits = [
                {"who": require_agent(name)["alias"], "state": job["state"], "restarted": bool(job.get("restarted")), **({"flow": True} if flows.running(loop) else {}),
                 **({"text": job["question"], "options": job["options"], "asked": job["asked"]} if job["state"] == "asking" else {"provider": job["provider"]} if job["state"] == "sign" else {})}
                for name, job in jobs.items()
                if job["state"] in HELD | {"failed"}
            ]
            if jobs and not waiting_names(loop):
                return {**chat, "working": None, "jobs": waits}
        for name in waiting_names(loop) or [loop["orchestrator"]]:
            agent = require_agent(name)
            state = read_state(name)
            note = "" if is_orchestrator(agent) else (state.get("last_reply") or "")[-600:]
            one = {"who": agent["alias"], "since": state.get("busy_since"), "note": note}
            silent = (LIFE.get(name) or {}).get("silent", 0)
            if silent >= SILENT_SECONDS:
                one.update(silent=int(silent), doing=last_tool(name))
            everyone.append(one)
        working = {**everyone[0], "queued": bool(loop.get("pending_user")), "all": everyone}
    return {**chat, "working": working, "jobs": waits if loop else []}


def list_chats() -> list[dict[str, Any]]:
    loops = active_loops()
    return [chat_status(chat, loops) for chat in chats.list_chats()]


def chat_detail(chat_id: str) -> dict[str, Any]:
    chat = chat_status(chats.get_chat(chat_id), active_loops())
    members = [
        {"alias": item["alias"], "role": item["role"], "runtime": item["runtime"], "model": item["model"], "effort": item["effort"], "copy_of": item["copy_of"]}
        for item in chat_members(chat_id).values()
    ]
    # One that went on after a stop is a new request here, and the same flow for the user.
    plans = {loop["flow"]["n"]: flows.shown(loop["flow"], bool(loop["active"])) for loop in read_loops() if loop.get("chat") == str(chat_id) and loop.get("flow")}
    return {"chat": chat, "events": chats.read_events(chat_id), "members": members, "flows": list(plans.values())}


def preset_view(agent: dict[str, Any]) -> dict[str, Any]:
    return {
        **{key: agent[key] for key in ("name", "runtime", "role", "instructions", "model", "effort", "parallel")},
        "master": agent["name"] == find_orchestrator(),
    }


def save_preset(
    name: str, runtime: str, role: str, instructions: str, model: str | None = None, parallel: bool | None = None, effort: str | None = None
) -> dict[str, Any]:
    """None keeps the current model or effort, unless it belongs to another runtime."""
    if model is not None:
        model = check_model(model)
    if runtime not in RUNTIMES:
        raise AgentError("provider must be claude, codex, or cursor")
    if effort is not None:
        effort = check_effort(runtime, effort)
    if not role.strip():
        raise AgentError("role is required")
    if name not in team_agents():
        raise AgentError(f"unknown agent: {name}")
    if name == find_orchestrator() and name != "orchestrator" and role.strip().lower() != "orchestrator":
        raise AgentError("the master's role must stay orchestrator")
    if agent_is_busy(name):
        raise AgentError(f"{name} is busy; wait before changing it")
    which_runtime(runtime)
    with CONFIG_LOCK:
        cfg = load_config()
        item = next(entry for entry in cfg["agents"] if entry["name"] == name)
        changed = item["runtime"] != runtime
        item.update(runtime=runtime, role=role.strip(), instructions=instructions.strip())
        if model is not None or changed:
            item["model"] = model or ""
        if effort is not None or changed:
            item["effort"] = effort or ""
        if parallel is not None:
            item["parallel"] = parallel
        save_config(cfg)
    if changed:
        state = read_state(name)
        state["session_id"] = None
        write_state(name, state)
    return preset_view(require_agent(name))


def remove_preset(name: str, removed: bool) -> None:
    if name not in team_agents():
        raise AgentError(f"unknown agent: {name}")
    if removed and name == find_orchestrator():
        raise AgentError("chats need a master agent, so it can't be removed")
    if removed and not agent_is_free(name):
        raise AgentError(f"{name} is busy; wait before removing it")
    set_killed(name, removed)


def end_process(pid: int) -> None:
    """End a provider's process and everything it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False)
        return
    try:
        os.killpg(pid, 9)
    except ProcessLookupError:
        pass  # It ended by itself.


def stop_agent(name: str) -> None:
    require_agent(name)
    with lock_for(name):
        state = read_state(name)
        pid = state.get("pid")
        proc = PROCS.get(name)
        if proc is not None and proc.poll() is None:
            pid = proc.pid
        if pid and pid_alive(pid):
            end_process(pid)
            append_log(name, f"[{now_iso()}] KILLED pid={pid}")
        else:
            append_log(name, f"[{now_iso()}] KILL requested; no live process")
        PROCS.pop(name, None)
        state["status"] = "stopped"
        state["pid"] = None
        state["busy_since"] = None
        write_state(name, state)
        print(f"killed {name}")


def capture_handover(name: str) -> None:
    require_agent(name)
    state = read_state(name)
    reply = (state.get("last_reply") or "").strip() or "(none)"
    recent = ""
    path = log_path(name)
    if path.exists():
        recent = "\n".join(path.read_text(encoding="utf-8").splitlines()[-30:])
    team.write_handover(name, f"## Last reply\n{reply}\n\n## Recent log\n{recent}")


def kill_agent(name: str) -> None:
    capture_handover(name)
    stop_agent(name)
    stop_loop_if_waiting(name, f"{name} was killed")
    set_killed(name, True)
    append_log(name, f"[{now_iso()}] ARCHIVED {name}; chat and session kept")
    print(f"archived {name}")


def restore_agent(name: str) -> dict[str, Any]:
    require_agent(name)
    start_agent(name, reopen_terminal=False)
    append_log(name, f"[{now_iso()}] RESTORED {name}")
    print(f"restored {name}")
    return snapshot_agent(name)


def respawn_agent(name: str) -> None:
    capture_handover(name)
    stop_agent(name)
    with lock_for(name):
        agents = agent_configs()
        state = default_state(agents[name])
        before = read_state(name)
        state.update(terminal_opened=before.get("terminal_opened", False), run=before.get("run"))
        write_state(name, state)
        append_log(name, f"[{now_iso()}] RESPAWN {name}; session cleared")
    start_agent(name, reopen_terminal=True)
    print(f"respawned {name}")


def format_status(name: str) -> str:
    state = refresh_liveness(name, read_state(name))
    busy_for = ""
    if state.get("busy_since"):
        started = datetime.fromisoformat(state["busy_since"])
        busy_for = f"{int((datetime.now(timezone.utc) - started).total_seconds())}s"
    reply = (state.get("last_reply") or "").replace("\n", " ")
    if len(reply) > 80:
        reply = reply[:77] + "..."
    return (
        f"{name:10} {state['runtime']:7} {state['status']:8} "
        f"pid={state.get('pid') or '-':<6} busy={busy_for or '-':<6} "
        f"session={state.get('session_id') or '-'}  {reply}"
    )


def show_status(name: str | None = None) -> None:
    names = [name] if name else list(agent_configs())
    for item in names:
        print(format_status(item))
        state = read_state(item)
        if name and state.get("last_error"):
            print(f"  error: {state['last_error']}")
        if name and state.get("last_message"):
            print(f"  last message: {state['last_message']}")
        if name:
            print(f"  log: {log_path(item)}")


def show_logs(name: str, lines: int = 40) -> None:
    path = log_path(name)
    if not path.exists():
        print(f"no log yet for {name}")
        return
    content = path.read_text(encoding="utf-8").splitlines()
    print("\n".join(content[-lines:]))


def print_help() -> None:
    print(
        "commands:\n"
        "  start [name]         start one agent or all agents\n"
        "  send <name> <text>   send a message\n"
        "  status [name]        show status\n"
        "  logs <name>          show recent log lines\n"
        "  kill <name>          kill an agent and hide it; keep chat and session\n"
        "  restore <name>       bring back a killed agent with its context\n"
        "  respawn <name>       kill, clear session, start again\n"
        "  folder               choose the project folder\n"
        "  loop                 show handoff loop status\n"
        "  stoploop             stop the handoff loop\n"
        "  pause                pause the handoff loop after the current turn\n"
        "  resume               resume a paused handoff loop\n"
        "  interrupt <text>     send a new instruction into the running loop\n"
        "  memory [text]        show or replace team MEMORY.md\n"
        "  timeline             show the shared team timeline\n"
        "  list                 list configured agents\n"
        "  help                 show this help\n"
        "  quit                 exit the REPL"
    )


def list_agents() -> None:
    for name, agent in agent_configs().items():
        print(f"{name:10} {agent['runtime']:7} {agent['role']:12} {agent['cwd']}")


def snapshot_agent(name: str) -> dict[str, Any]:
    agent = require_agent(name)
    state = refresh_liveness(name, read_state(name))
    return {
        "name": name,
        "runtime": agent["runtime"],
        "role": agent["role"],
        "instructions": agent["instructions"],
        "cwd": str(agent["cwd"]),
        "project": str(current_project()) if current_project() else None,
        "killed": bool(agent.get("killed")),
        "status": "killed" if agent.get("killed") else state.get("status"),
        "pid": state.get("pid"),
        "session_id": state.get("session_id"),
        "last_message": state.get("last_message"),
        "last_reply": state.get("last_reply"),
        "last_error": state.get("last_error"),
        "busy_since": state.get("busy_since"),
        "started_at": state.get("started_at"),
        "artifact_dir": str(team.artifact_path(name, "current")),
        "handover": str(team.handover_path(name)) if team.read_handover(name) else None,
    }


def list_snapshots() -> list[dict[str, Any]]:
    return [snapshot_agent(name) for name, agent in team_agents().items() if not agent.get("killed")]


def backfill_timeline() -> None:
    if team.TIMELINE_PATH.exists() and team.TIMELINE_PATH.stat().st_size:
        return
    records: list[tuple[str, str]] = []
    for name in agent_configs():
        path = log_path(name)
        if not path.exists():
            continue
        current: list[str] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("[") and "] " in line:
                if current:
                    records.append((name, current[-1] if len(current) == 1 else "\n".join(current)))
                    current = []
                current = [line]
            elif current:
                current.append(line)
        if current:
            records.append((name, "\n".join(current)))
    records.sort(key=lambda item: item[1][1:9] if item[1].startswith("[") else "")
    for name, record in records:
        team.record_log_line(name, record)


def create_agent(
    name: str,
    runtime: str,
    role: str,
    instructions: str = "",
    *,
    model: str = "",
    effort: str = "",
    parallel: bool | None = None,
    start: bool = True,
) -> dict[str, Any]:
    name = name.strip().lower()
    runtime = runtime.strip().lower()
    role = role.strip()
    instructions = instructions.strip()
    if not NAME_RE.match(name):
        raise AgentError("name must start with a letter and use only a-z, 0-9, _ or -")
    if runtime not in RUNTIMES:
        raise AgentError("provider must be claude, codex, or cursor")
    if not role:
        raise AgentError("role is required")
    model, effort = check_model(model), check_effort(runtime, effort)
    which_runtime(runtime)
    with CONFIG_LOCK:
        cfg = load_config()
        existing = next((item for item in cfg.get("agents", []) if item.get("name") == name), None)
        if existing and not existing.get("killed"):
            raise AgentError(f"agent already exists: {name}")
        if existing and existing.get("killed"):
            existing["runtime"] = runtime
            existing["role"] = role
            existing["instructions"] = instructions
            existing["model"] = model
            existing["effort"] = effort
            existing["parallel"] = parallel
            existing["killed"] = False
            save_config(cfg)
        else:
            cfg.setdefault("agents", []).append(
                {
                    "name": name,
                    "runtime": runtime,
                    "role": role,
                    "instructions": instructions,
                    "model": model,
                    "effort": effort,
                    "parallel": parallel,
                    "cwd": f"workspace/{name}",
                }
            )
            save_config(cfg)
    if start:
        start_agent(name, reopen_terminal=False)
    return snapshot_agent(name)


def update_agent(name: str, role: str = "", instructions: str = "") -> dict[str, Any]:
    name = name.strip().lower()
    role = role.strip()
    instructions = instructions.strip()
    if not role and not instructions:
        raise AgentError("UPDATE needs ROLE or INSTRUCTIONS")
    with CONFIG_LOCK:
        cfg = load_config()
        existing = next((item for item in cfg.get("agents", []) if item.get("name") == name), None)
        if not existing:
            raise AgentError(f"unknown agent: {name}")
        if role:
            existing["role"] = role
        if instructions:
            existing["instructions"] = instructions
        save_config(cfg)
    state = read_state(name)
    if role:
        state["role"] = role
    if instructions:
        state["instructions"] = instructions
    write_state(name, state)
    return snapshot_agent(name)


def dispatch(argv: list[str]) -> bool:
    if not argv:
        return True
    cmd = argv[0].lower()
    if cmd in {"quit", "exit"}:
        return False
    if cmd == "help":
        print_help()
    elif cmd == "list":
        list_agents()
    elif cmd == "start":
        if len(argv) == 1:
            start_all()
        else:
            start_agent(argv[1])
    elif cmd == "send":
        if len(argv) < 3:
            raise SystemExit("usage: send <name> <message>")
        send_message(argv[1], " ".join(argv[2:]))
    elif cmd == "status":
        show_status(argv[1] if len(argv) > 1 else None)
    elif cmd == "logs":
        if len(argv) < 2:
            raise SystemExit("usage: logs <name>")
        show_logs(argv[1])
    elif cmd == "kill":
        if len(argv) < 2:
            raise SystemExit("usage: kill <name>")
        kill_agent(argv[1])
    elif cmd == "restore":
        if len(argv) < 2:
            raise SystemExit("usage: restore <name>")
        restore_agent(argv[1])
    elif cmd == "respawn":
        if len(argv) < 2:
            raise SystemExit("usage: respawn <name>")
        respawn_agent(argv[1])
    elif cmd == "folder":
        result = pick_project_folder()
        print(result["project"] or "no folder selected")
    elif cmd == "loop":
        print(json.dumps(loop_snapshot(), indent=2))
    elif cmd == "stoploop":
        stop_loop("stopped from CLI", outcome="stopped")
        print("loop stopped")
    elif cmd == "pause":
        pause_loop()
        print("loop pause requested")
    elif cmd == "resume":
        unpause_loop()
        print("loop resumed")
    elif cmd == "interrupt":
        if len(argv) < 2:
            raise SystemExit("usage: interrupt <message>")
        interrupt_loop(" ".join(argv[1:]))
        print("interrupt queued")
    elif cmd == "memory":
        if len(argv) == 1:
            print(team.read_memory() or "(empty)")
        else:
            print(team.write_memory(" ".join(argv[1:])))
    elif cmd == "timeline":
        for event in team.read_timeline():
            agent = event.get("agent") or "-"
            print(f"{event.get('at')} {event.get('kind')} {agent}: {event.get('text')}")
    else:
        raise SystemExit(f"unknown command: {cmd}")
    return True


def repl() -> None:
    print("stationcrew  |  type help")
    list_agents()
    while True:
        try:
            line = input("agents> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            continue
        try:
            if not dispatch(line.split()):
                break
        except (SystemExit, AgentError) as exc:
            print(exc)


def main(argv: list[str]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if not argv:
        repl()
        # Keep the process alive briefly so background sends can start.
        return
    try:
        dispatch(argv)
    except AgentError as exc:
        raise SystemExit(str(exc)) from exc
    # Turns run in this process, so they would end with it. Each one can start the next.
    if any(worker.is_alive() for worker in list(WORKERS.values())):
        print("Agents are working. Keep this open until they are done.", flush=True)
    while running := next((worker for worker in list(WORKERS.values()) if worker.is_alive()), None):
        running.join()
    if argv[0] == "send" and argv[1] in WORKERS:
        show_status(argv[1])
