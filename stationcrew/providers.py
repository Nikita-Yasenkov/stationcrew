"""Whether each provider is installed and signed in, and how to fix it when not."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from . import agents

# Only commands read on the provider's own pages (December 2026). The others get a link.
# Codex shows none for Windows, and Cursor's page gives a script from another company's address.
INSTALL = {
    "claude": {"win32": "irm https://claude.ai/install.ps1 | iex", "": "curl -fsSL https://claude.ai/install.sh | bash"},
    "codex": {"": "curl -fsSL https://chatgpt.com/codex/install.sh | sh"},
}
STATUS = {"claude": ["auth", "status", "--json"], "codex": ["login", "status"], "cursor": ["status", "--format", "json"]}
SIGN_IN = {"claude": ["auth", "login"], "codex": ["login"], "cursor": ["login"]}
ASKING = {item.id: threading.Lock() for item in agents.PROVIDERS}
ANSWERS: dict[str, tuple[float, bool]] = {}
PROGRAM = {"claude": "claude", "codex": "codex", "cursor": "agent"}


def _find(provider: str) -> agents.Provider:
    item = next((item for item in agents.PROVIDERS if item.id == provider), None)
    if not item:
        raise agents.AgentError(f"unknown provider: {provider}")
    return item


def _signed_in(provider: str, path: str) -> bool | None:
    """None when the provider did not give a clear answer. Its output names the account, so it never leaves this file."""
    try:
        done = subprocess.run(
            [path, *STATUS[provider]],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if provider == "codex":
        said = (done.stdout + done.stderr).lower()
        return False if "not logged in" in said else True if done.returncode == 0 and "logged in" in said else None
    try:
        answer = json.loads(done.stdout)["loggedIn" if provider == "claude" else "isAuthenticated"]
    except (ValueError, KeyError, TypeError):
        return None
    return answer if isinstance(answer, bool) else None


def signed_out(provider: str) -> bool:
    """Whether the provider clearly says so. Agents that fail together share one answer."""
    with ASKING[provider]:
        at, answer = ANSWERS.get(provider, (0.0, False))
        if time.monotonic() - at > 5 or not at:
            answer = check(provider)["state"] == "sign"
            ANSWERS[provider] = (time.monotonic(), answer)
        return answer


def check(provider: str) -> dict[str, Any]:
    """state is ready, sign or none. known is False when it runs, but its sign-in could not be checked."""
    item = _find(provider)
    commands = INSTALL.get(provider, {})
    system = sys.platform if sys.platform == "win32" else ""
    out = {"id": item.id, "name": item.name, "install": commands.get(system, ""), "link": item.install}
    try:
        path = agents.which_runtime(provider)
    except agents.AgentError:
        return {**out, "state": "none", "known": True}
    signed = _signed_in(provider, path)
    return {**out, "state": "sign" if signed is False else "ready", "known": signed is not None}


def check_all() -> list[dict[str, Any]]:
    with ThreadPoolExecutor(len(agents.PROVIDERS)) as pool:
        return list(pool.map(check, [item.id for item in agents.PROVIDERS]))


def sign_in(provider: str) -> dict[str, Any]:
    """Open the provider's own sign-in in a window. Where that can't be done, say what to type."""
    _find(provider)
    path = agents.which_runtime(provider)
    typed = " ".join([PROGRAM[provider], *SIGN_IN[provider]])
    if os.name != "nt":
        return {"opened": False, "command": typed}
    command = subprocess.list2cmdline([path, *SIGN_IN[provider]])
    subprocess.Popen(f'cmd /k "{command}"', cwd=str(agents.ROOT), creationflags=subprocess.CREATE_NEW_CONSOLE)
    return {"opened": True, "command": typed}
