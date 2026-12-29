"""MCP servers the CLIs already know: list them, switch them on or off for agents here, add and remove.

Servers stay in each CLI's own config, so its connection check and sign-in keep working.
Being switched off is this controller's setting. Claude and Codex get it at launch, so your
own sessions are not affected. Cursor only has a switch per folder, which its CLI shares.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import agents
from . import team

try:
    import tomllib
except ImportError:  # Python 3.10
    tomllib = None

LOCK = threading.RLock()
# Names reach the CLIs through cmd.exe, and project files can come from anyone.
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._:-]{0,99}$")
NEW_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,49}$")
FIELD_NAME = re.compile(r"^[A-Za-z0-9_-]{1,100}$")


class McpError(Exception):
    """Raised for user-facing MCP errors."""


# --- what is installed -------------------------------------------------------


def _json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _servers(data: Any) -> dict[str, dict[str, Any]]:
    return {str(name): item for name, item in data.items() if isinstance(item, dict)} if isinstance(data, dict) else {}


def _codex_config() -> Path:
    return Path.home() / ".codex" / "config.toml"


def _codex_servers() -> dict[str, dict[str, Any]]:
    if tomllib is None:
        return {}
    try:
        return _servers(tomllib.loads(_codex_config().read_text(encoding="utf-8-sig")).get("mcp_servers"))
    except (OSError, ValueError):
        return {}


def _claude_plugins() -> list[tuple[str, dict[str, dict[str, Any]]]]:
    base = Path.home() / ".claude"
    enabled = _json(base / "settings.json").get("enabledPlugins") or {}
    out = []
    for key, installs in (_json(base / "plugins" / "installed_plugins.json").get("plugins") or {}).items():
        if not enabled.get(key):
            continue
        plugin = key.split("@")[0]
        for item in installs:
            data = _json(Path(item["installPath"]) / ".mcp.json")
            servers = _servers(data.get("mcpServers", data))
            out.append((plugin, {f"plugin:{plugin}:{name}": server for name, server in servers.items()}))
    return out


def _about(server: dict[str, Any]) -> str:
    """Where a server runs. Arguments, headers and queries can hold keys, so they never leave this file."""
    url = server.get("url") or server.get("serverUrl")
    if url:
        parts = urlsplit(str(url))
        return f"{parts.hostname or ''}{parts.path}".rstrip("/")
    program = re.split(r"[\\/]", str(server.get("command") or "a local program"))[-1]
    return f"Runs {program} on this computer"


def _sources() -> list[tuple[str, str, bool, dict[str, dict[str, Any]]]]:
    """(runtime, where it is configured, can be removed here, servers)"""
    home = Path.home()
    claude = _json(home / ".claude.json")
    found = [("claude", "Yours", True, _servers(claude.get("mcpServers")))]
    found.append(("claude", "claude.ai connector", False, {name: {"url": "https://claude.ai"} for name in claude.get("claudeAiMcpEverConnected") or []}))
    found += [("claude", f"{plugin} plugin", False, servers) for plugin, servers in _claude_plugins()]
    found.append(("cursor", "Yours", True, _servers(_json(home / ".cursor" / "mcp.json").get("mcpServers"))))
    found.append(("codex", "Yours", True, _codex_servers()))
    projects = {os.path.normcase(os.path.normpath(path)): item for path, item in _servers(claude.get("projects")).items()}
    for folder in agents.list_folders()["folders"]:
        path = Path(folder["path"])
        if not folder["exists"] or path == home:
            continue
        label = f"Folder {path.name}"
        found.append(("claude", label, False, _servers(projects.get(os.path.normcase(os.path.normpath(path)), {}).get("mcpServers"))))
        found.append(("claude", label, False, _servers(_json(path / ".mcp.json").get("mcpServers"))))
        found.append(("cursor", label, False, _servers(_json(path / ".cursor" / "mcp.json").get("mcpServers"))))
    return found


def catalog() -> list[dict[str, Any]]:
    off = set(_state()["off"])
    out: dict[str, dict[str, Any]] = {}
    for runtime, source, removable, servers in _sources():
        for name, server in servers.items():
            key = f"{runtime}:{name}"
            if key in out:
                if source not in out[key]["source"].split(", "):
                    out[key]["source"] += f", {source}"
                continue
            out[key] = {
                "id": key,
                "name": name,
                "runtime": runtime,
                "source": source,
                "about": _about(server),
                "removable": removable and bool(SAFE_NAME.match(name)),
                "switchable": bool((NEW_NAME if runtime == "codex" else SAFE_NAME).match(name)),
                "on": key not in off,
                # Codex servers can also be off in its own config; that applies here too.
                "off_in_cli": server.get("enabled") is False,
            }
    return sorted(out.values(), key=lambda item: item["name"].lower())


def _find(key: str) -> dict[str, Any]:
    item = next((entry for entry in catalog() if entry["id"] == key), None)
    if not item:
        raise McpError("This server is no longer configured. Refresh the list.")
    return item


# --- on and off --------------------------------------------------------------


def _state_path() -> Path:
    return team.STATE_DIR / "mcp.json"


def _state() -> dict[str, Any]:
    path = _state_path()
    if not path.exists():
        return {"off": [], "cursor": {}}
    # An unreadable file must not quietly switch servers back on.
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {"off": list(data["off"]), "cursor": dict(data["cursor"])}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise McpError(f"Could not read which MCP servers are off: {path}") from exc


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name, suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except OSError as exc:
        Path(tmp).unlink(missing_ok=True)
        raise McpError(f"Could not write {path}: {exc}") from exc


def set_on(key: str, on: bool) -> dict[str, Any]:
    if not _find(key)["switchable"]:
        raise McpError("This server's name has characters that can't be passed on safely, so it can't be switched here.")
    with LOCK:
        state = _state()
        state["off"] = sorted({*state["off"], key} - ({key} if on else set()))
        _write(_state_path(), json.dumps(state, indent=2))
    return _find(key)


def _off(runtime: str) -> list[str]:
    return [key.split(":", 1)[1] for key in _state()["off"] if key.startswith(f"{runtime}:")]


def launch_args(runtime: str) -> list[str]:
    """Options that keep switched-off servers out of one agent turn."""
    names = _off(runtime)
    if not names:
        return []
    if runtime == "claude":
        # A file, because cmd.exe would mangle JSON. Its name follows its content, so
        # agents starting at the same time never see it half written.
        text = json.dumps({"deniedMcpServers": [{"serverName": name} for name in names]})
        path = team.STATE_DIR / "mcp-off" / f"{hashlib.sha1(text.encode()).hexdigest()[:12]}.json"
        with LOCK:
            if not path.exists():
                _write(path, text)
        return ["--settings", str(path)]
    if runtime == "codex":
        # Codex rejects an override for a server that is gone from its config.
        known = _codex_servers()
        return [part for name in names if name in known for part in ("-c", f"mcp_servers.{name}.enabled=false")]
    return []


def _cli(runtime: str, args: list[str], cwd: Path | None = None, stdin: str | None = None, timeout: int = 60) -> str:
    try:
        done = subprocess.run(
            [agents.which_runtime(runtime), "mcp", *args],
            cwd=str(cwd) if cwd else None,
            input=stdin or "",
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except subprocess.TimeoutExpired as exc:
        raise McpError(f"{runtime} took too long to answer.") from exc
    except OSError as exc:
        raise McpError(f"Could not run {runtime}: {exc}") from exc
    if done.returncode:
        raise McpError((done.stderr or done.stdout).strip()[-400:] or f"{runtime} mcp {args[0]} failed")
    return done.stdout


def prepare(runtime: str, cwd: Path) -> None:
    """Cursor has no launch option for this, so bring its switches for this folder up to date."""
    if runtime != "cursor":
        return
    with LOCK:
        folder, want = os.path.normcase(str(cwd)), set(_off("cursor"))
        have = set(_state()["cursor"].get(folder, []))
        for name in sorted(want ^ have):
            try:
                _cli("cursor", ["disable" if name in want else "enable", name], cwd)
            except McpError:
                # Turning a server back on can fail because it was removed; turning one off must work.
                if name in want and f"cursor:{name}" in {item["id"] for item in catalog()}:
                    raise
            state = _state()
            done = set(state["cursor"].get(folder, []))
            state["cursor"][folder] = sorted(done | {name} if name in want else done - {name})
            _write(_state_path(), json.dumps(state, indent=2))


# --- add and remove ----------------------------------------------------------


def _backup(path: Path) -> None:
    if path.exists():
        copy = team.STATE_DIR / "mcp-backups" / f"{path.parent.name.lstrip('.')}-{datetime.now():%Y%m%d-%H%M%S-%f}-{path.name}"
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(path.read_bytes())


def _edit_cursor(change: Any) -> None:
    path = Path.home() / ".cursor" / "mcp.json"
    data: dict[str, Any] = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict) or not isinstance(data.setdefault("mcpServers", {}), dict):
                raise ValueError
        except (OSError, ValueError) as exc:
            raise McpError(f"{path} is not valid JSON, so it was left unchanged.") from exc
    change(data.setdefault("mcpServers", {}))
    _backup(path)
    _write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def _edit_codex(name: str, table: str | None) -> None:
    """Add or cut one server and leave every other line, comments included, as it was."""
    path = _codex_config()
    if tomllib is None:
        raise McpError("Changing Codex servers needs Python 3.11 or newer.")
    try:
        text = path.read_bytes().decode("utf-8-sig") if path.exists() else ""
        before = tomllib.loads(text)
    except (OSError, ValueError) as exc:
        raise McpError(f"{path} is not valid TOML, so it was left unchanged.") from exc
    want = json.loads(json.dumps(before, default=str))
    if table is None:
        keep, cutting = [], False
        for line in text.splitlines(keepends=True):
            header = re.match(r"\s*\[\[?\s*([^\]]+?)\s*\]", line)
            if header:
                cutting = bool(re.match(rf"mcp_servers\.[\"']?{re.escape(name)}[\"']?(\.|$)", header[1]))
            if not cutting:
                keep.append(line)
        new = "".join(keep)
        want.get("mcp_servers", {}).pop(name, None)
    else:
        new = text + ("\n" if text and not text.endswith("\n") else "") + ("\n" if text else "") + table
    try:
        after = json.loads(json.dumps(tomllib.loads(new), default=str))
    except ValueError as exc:
        raise McpError(f"Could not change {path} safely, so it was left unchanged.") from exc
    if table is not None:
        want.setdefault("mcp_servers", {})[name] = after.get("mcp_servers", {}).get(name)
    if not want.get("mcp_servers"):
        want.pop("mcp_servers", None)
        if not after.get("mcp_servers"):
            after.pop("mcp_servers", None)
    if after != want:
        raise McpError(f"Could not change {path} safely, so it was left unchanged. Edit the file yourself.")
    _backup(path)
    _write(path, new)


def _toml(name: str, server: dict[str, Any]) -> str:
    def text(value: str) -> str:
        return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")

    def table(values: dict[str, str]) -> str:
        return "{ " + ", ".join(f"{text(key)} = {text(value)}" for key, value in values.items()) + " }"

    lines = [f"[mcp_servers.{name}]"]
    if "url" in server:
        lines.append(f"url = {text(server['url'])}")
        if server.get("headers"):
            lines.append(f"http_headers = {table(server['headers'])}")
    else:
        lines.append(f"command = {text(server['command'])}")
        lines.append(f"args = [{', '.join(text(arg) for arg in server['args'])}]")
        if server.get("env"):
            lines.append(f"env = {table(server['env'])}")
    return "\n".join(lines) + "\n"


def _split(line: str) -> list[str]:
    """Split a command line. Double quotes group words; backslashes stay, as in Windows paths."""
    return [part.replace('"', "") for part in re.findall(r'(?:[^\s"]|"[^"]*")+', line)]


def _definition(url: str, line: str, fields: dict[str, str]) -> dict[str, Any]:
    url, (command, *args) = url.strip(), _split(line) or [""]
    if bool(url) == bool(command):
        raise McpError("Enter either a web address or a command.")
    for key, value in fields.items():
        if not FIELD_NAME.match(key) or "\n" in value or "\r" in value:
            raise McpError(f"Not a valid {'header' if url else 'variable'} name or value: {key}")
    if not url:
        return {"command": command, "args": args, **({"env": fields} if fields else {})}
    try:
        parts = urlsplit(url)
        local = parts.hostname in {"localhost", "127.0.0.1", "::1"}
    except ValueError:
        raise McpError("That is not a valid web address.") from None
    if not parts.hostname or parts.scheme not in {"https", "http"}:
        raise McpError("The web address must start with https://")
    if parts.scheme == "http" and not local:
        raise McpError("Use https:// so keys and data are encrypted. http:// only works for this computer.")
    return {"type": "http", "url": url, **({"headers": fields} if fields else {})}


def add(name: str, runtimes: list[str], url: str, command: str, fields: dict[str, str]) -> dict[str, Any]:
    """Add one server to the chosen CLIs. Reports each CLI, because one can fail after another worked."""
    name = name.strip()
    if not NEW_NAME.match(name):
        raise McpError("Use only letters, numbers, - and _ in the name.")
    runtimes = list(dict.fromkeys(runtimes))
    if not runtimes or not set(runtimes) <= set(agents.RUNTIMES):
        raise McpError("Choose at least one provider to add it to.")
    _definition(url, command, fields)
    with LOCK:
        taken = {item["id"].lower() for item in catalog()}
        for runtime in runtimes:
            if f"{runtime}:{name}".lower() in taken:
                raise McpError(f"{runtime.capitalize()} already has a server called {name}. Choose another name.")
        added, failed = [], {}
        for runtime in runtimes:
            server = _definition(url, command, fields)
            try:
                if runtime == "claude":
                    if os.name == "nt" and server.get("command", "").lower() in {"npx", "npm", "pnpm", "yarn", "bunx"}:
                        # These are .cmd scripts, which Claude Code can only start through cmd.
                        server = {**server, "command": "cmd", "args": ["/c", server["command"], *server["args"]]}
                    # The definition goes through stdin, so keys never show up in the process list.
                    _cli("claude", ["add-json", "--scope", "user", name, "-"], stdin=json.dumps({"type": "stdio", **server}))
                elif runtime == "cursor":
                    plain = {key: value for key, value in server.items() if key != "type"}
                    _edit_cursor(lambda servers, plain=plain: servers.update({name: plain}))
                else:
                    _edit_codex(name, _toml(name, server))
                added.append(runtime)
            except (McpError, agents.AgentError) as exc:
                failed[runtime] = str(exc)
        # A server with this name may have been off before it was removed.
        state = _state()
        state["off"] = [key for key in state["off"] if key not in {f"{runtime}:{name}" for runtime in added}]
        if added:
            _write(_state_path(), json.dumps(state, indent=2))
    if not added:
        raise McpError(" ".join(f"{runtime.capitalize()}: {text}" for runtime, text in failed.items()))
    return {"added": added, "failed": failed}


def remove(key: str) -> None:
    item = _find(key)
    if not item["removable"]:
        raise McpError(f"This server comes from {item['source']}, so remove it there. You can switch it off here.")
    with LOCK:
        if item["runtime"] == "claude":
            _cli("claude", ["remove", "--scope", "user", item["name"]])
        elif item["runtime"] == "cursor":
            _edit_cursor(lambda servers: servers.pop(item["name"], None))
        else:
            _edit_codex(item["name"], None)


# --- connections -------------------------------------------------------------


def _statuses(runtime: str, out: str) -> dict[str, str]:
    found = {}
    names = sorted((item["name"] for item in catalog() if item["runtime"] == runtime), key=len, reverse=True)
    for line in out.splitlines():
        name = next((name for name in names if line.strip().startswith(f"{name}:")), None)
        if name:
            # Claude prints "name: address - status". The address can hold keys, so keep the end only.
            rest = line.strip()[len(name) + 1 :]
            found[f"{runtime}:{name}"] = (rest.rsplit(" - ", 1)[-1] if runtime == "claude" else rest).strip(" ✓✔✗✘!⚠△⏸")[:120]
    return found


def check() -> dict[str, Any]:
    """Ask Claude and Cursor to connect to their servers. Codex has no such check."""
    default = agents.default_folder()
    cwd = Path(default) if default else agents.ROOT

    def ask(runtime: str) -> tuple[dict[str, str], str]:
        if not any(item["runtime"] == runtime for item in catalog()):
            return {}, ""
        try:
            return _statuses(runtime, _cli(runtime, ["list"], cwd, timeout=90)), ""
        except (McpError, agents.AgentError) as exc:
            return {}, f"{runtime.capitalize()}: {exc}"

    with ThreadPoolExecutor() as pool:
        results = list(pool.map(ask, ("claude", "cursor")))
    return {"status": {**results[0][0], **results[1][0]}, "errors": [error for _, error in results if error]}


def sign_in(key: str) -> None:
    """Open the CLI's own sign-in in a window, so its messages and any question are visible."""
    item = _find(key)
    if not SAFE_NAME.match(item["name"]):
        raise McpError("Sign in to this server from its own provider.")
    default = agents.default_folder()
    command = subprocess.list2cmdline([agents.which_runtime(item["runtime"]), "mcp", "login", item["name"]])
    if os.name != "nt":
        raise McpError(f"Run this in a terminal: {command}")
    subprocess.Popen(f'cmd /k "{command}"', cwd=default or str(agents.ROOT), creationflags=subprocess.CREATE_NEW_CONSOLE)
