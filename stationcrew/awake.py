"""Keeps the computer from falling asleep by itself, if the user wants that. The screen may still turn off.

Closing the lid, pressing the power button or choosing Sleep still work: those are the user's own decision.
"""

from __future__ import annotations

import ctypes
import logging
import subprocess
import sys
import threading
import time
from typing import Any

from . import agents, outside, shifts

log = logging.getLogger(__name__)
MODES = ("never", "work", "devices")  # devices: while agents work, and also while the user's other devices may connect
SHIFTS = {"never": 0.0, "before": 8 * 3600.0, "always": float("inf")}  # how long before a worker's next shift. Until it is done, in any case.
LOOK_SECONDS = 10
REST_SECONDS = 60  # after the last work, so that a device can still be told about it
AGAIN_SECONDS = 60
CONTINUOUS, SYSTEM_REQUIRED = 0x80000000, 0x00000001


def mode() -> str:
    found = agents.load_config().get("awake")
    return found if found in MODES else "never"


def for_shifts() -> str:
    found = agents.load_config().get("awake_shifts")
    return found if isinstance(found, str) and found in SHIFTS else "never"


def _set(key: str, value: str, allowed: Any) -> None:
    if value not in allowed:
        raise agents.AgentError(f"{key} must be one of: {', '.join(allowed)}")
    with agents.CONFIG_LOCK:
        cfg = agents.load_config()
        cfg[key] = value
        agents.save_config(cfg)
    awake.look()


def set_mode(value: str) -> None:
    _set("awake", value, MODES)


def set_for_shifts(value: str) -> None:
    _set("awake_shifts", value, SHIFTS)


def _command() -> list[str]:
    """Holds the computer awake for as long as it runs. cat ends with our end of the pipe, so also when we crash."""
    if sys.platform == "darwin":
        return ["caffeinate", "-i", "cat"]
    return ["systemd-inhibit", "--what=idle:sleep", "--who=stationcrew", "--why=Agents are working or about to, or your devices are connected", "--mode=block", "cat"]


class Awake:
    def __init__(self) -> None:
        self.held = False
        self.problem = ""  # "missing" or "failed"
        self.worked = float("-inf")
        self.next_try = 0.0
        self.process: subprocess.Popen[bytes] | None = None
        self.ended, self.wake = False, threading.Event()
        self.thread: threading.Thread | None = None

    def status(self) -> dict[str, Any]:
        return {"mode": mode(), "shifts": for_shifts(), "held": self.held, "problem": self.problem}

    def wanted(self) -> bool:
        now, early = mode(), SHIFTS[for_shifts()]
        if now == "never" and not early:
            return False
        busy = [chat for chat in agents.list_chats() if chat.get("working")]
        # A shift that is due starts a moment later. The time after the last work also covers that.
        if (now != "never" and busy) or (early and (any(chat.get("worker") for chat in busy) or shifts.rota.soon(early))):
            self.worked = time.monotonic()
        return time.monotonic() - self.worked < REST_SECONDS or (now == "devices" and outside.is_on())

    def round(self) -> None:
        """On Windows only the thread that asked for it holds it, so this always runs in the same one."""
        wanted = self.wanted()
        if self.held and self.process and self.process.poll() is not None:  # it was refused, or somebody ended it
            self.release()
            self.problem, self.next_try = "failed", time.monotonic() + AGAIN_SECONDS
        if not wanted:
            self.release()
            self.problem, self.next_try = "", 0.0
        elif not self.held and time.monotonic() >= self.next_try:
            self.hold()

    def hold(self) -> None:
        if sys.platform == "win32":
            self.held = bool(ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(CONTINUOUS | SYSTEM_REQUIRED)))
            self.problem = "" if self.held else "failed"
        else:
            try:
                self.process = subprocess.Popen(_command(), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.held, self.problem = True, ""
            except OSError:
                self.problem = "missing"
        if not self.held:
            self.next_try = time.monotonic() + AGAIN_SECONDS

    def release(self) -> None:
        if self.held and sys.platform == "win32":
            ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(CONTINUOUS))
        if self.process:
            if self.process.stdin:
                self.process.stdin.close()
            try:
                self.process.wait(5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.process = None
        self.held = False

    def _run(self) -> None:
        while not self.ended:
            try:
                self.round()
            except Exception:
                log.exception("Keeping the computer awake failed. It is tried again.")
            self.wake.wait(LOOK_SECONDS)
            self.wake.clear()
        self.release()

    def look(self) -> None:
        """Look again now, not only in a few seconds."""
        self.wake.set()

    def begin(self) -> None:
        self.ended = False
        self.thread = threading.Thread(target=self._run, name="awake", daemon=True)
        self.thread.start()

    def end(self) -> None:
        self.ended = True
        self.look()
        if self.thread:
            self.thread.join(8)
            self.thread = None


awake = Awake()
