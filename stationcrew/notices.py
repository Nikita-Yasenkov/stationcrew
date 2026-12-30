"""What the user's other devices are told: a question, a failure, or that a request is done.

A chat that somebody is looking at is read at once, on whatever device. So it waits a moment, and only what is still
unread then is worth a notification.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import threading
import time
from typing import Any

from . import agents, outside, push, shifts

log = logging.getLogger(__name__)
LOOK_SECONDS = 3
WAIT_SECONDS = 8
AGAIN_SECONDS = 60
LONGEST = 180
PROVIDERS = {"claude": "Claude Code", "codex": "Codex", "cursor": "Cursor"}
Key = tuple[str, str]  # the chat or the worker, and what happened in it


def _plain(text: str | None) -> str:
    text = " ".join(re.sub(r"[*_`#>]+", "", text or "").split())
    return text if len(text) <= LONGEST else text[: LONGEST - 1].rstrip() + "…"


def _name(who: str) -> str:
    return who[:1].upper() + who[1:]


def things(chat: dict[str, Any]) -> dict[str, tuple[bool, str]]:
    """What there is to say about a chat: whether it needs the user, and the words. The same rules as in status.js."""
    if chat.get("archived"):
        return {}
    out: dict[str, tuple[bool, str]] = {}
    jobs, working = chat.get("jobs") or [], chat.get("working")
    unread = chat["unread"] > 0 and chat["count"] > (chat.get("imported_count") or 0)
    for job in jobs:
        if job["state"] == "asking" and unread:
            out[f"ask:{job['asked']}"] = (True, f"{_name(job['who'])} asks: {_plain(job['text'])}")
        elif job["state"] == "sign":
            out[f"sign:{job['provider']}"] = (True, f"{PROVIDERS.get(job['provider'], job['provider'])} is signed out. Sign in on your computer, then the work goes on.")
    for agent in (working or {}).get("all", []):
        if agent.get("silent"):
            out[f"silent:{agent['who']}"] = (True, f"{_name(agent['who'])} has shown no sign of life for {int(agent['silent']) // 60} minutes.")
    if working or not unread:
        return out
    number, text = chat["count"], _plain(chat.get("last_text"))
    if jobs:
        if not out:
            out[f"held:{number}"] = (True, "The work stopped, and you decide how it goes on.")
    elif chat.get("last_kind") == "ask":
        out[f"ask:{number}"] = (True, f"{_name(chat.get('last_who') or 'master')} asks: {_plain((chat.get('question') or {}).get('text') or text)}")
    elif chat.get("last_kind") == "stopped":
        if chat.get("last_outcome") == "failed":
            out[f"fail:{number}"] = (True, f"Failed: {text}")
    else:
        out[f"done:{number}"] = (False, text or "Finished.")
    return out


class Notices:
    def __init__(self) -> None:
        self.known: set[Key] | None = None  # None: what is there now is no news
        self.since: dict[Key, float] = {}
        self.waiting: dict[str, dict[Key, dict[str, Any]]] = {}  # what each device will hear when it asks
        self.later: dict[str, float] = {}  # devices still to wake, and when
        self.lock = threading.Lock()  # for waiting: a device can ask at any moment
        self.task: asyncio.Task | None = None

    def _look(self) -> dict[Key, dict[str, Any]]:
        found = {}
        for chat in agents.list_chats():
            for what, (needed, text) in things(chat).items():
                found[(chat["id"], what)] = {"chat": chat["id"], "title": chat["title"], "text": text, "needed": needed}
        for item in shifts.news():
            found[(f"worker {item['worker']}", item["key"])] = {key: item[key] for key in ("chat", "worker", "title", "text", "needed", "new")}
        return found

    def round(self) -> None:
        """Look once, and wake the devices if there is something new."""
        devices = outside.wanted()
        if not devices:
            self.known, self.since, self.waiting, self.later = None, {}, {}, {}
            return
        now, at = self._look(), time.monotonic()
        if self.known is None:
            # Shifts that were missed while the computer was off are noted in the moment stationcrew starts. They are news.
            self.known = {key for key, item in now.items() if not item.get("new")}
            return
        self.since = {key: seen for key, seen in self.since.items() if key in now}
        for key in now:
            if key not in self.known:
                self.known.add(key)
                self.since[key] = at
        # A question has a number and comes once. These can come back.
        self.known = {key for key in self.known if key in now or not key[1].startswith(("silent:", "sign:"))}
        ready = [key for key, seen in self.since.items() if at - seen >= WAIT_SECONDS]
        for key in ready:
            del self.since[key]
            for id in devices:
                self._add(id, key, now[key])
                self.later.setdefault(id, 0.0)
        for id, when in list(self.later.items()):
            if id not in devices:
                del self.later[id]
                self._take(id)
            elif when <= at:
                self.wake(id, devices[id])

    def _add(self, id: str, key: Key, item: dict[str, Any]) -> None:
        with self.lock:
            self.waiting.setdefault(id, {})[key] = item

    def _take(self, id: str) -> dict[Key, dict[str, Any]]:
        with self.lock:
            return self.waiting.pop(id, {})

    def wake(self, id: str, endpoint: str) -> None:
        self.later.pop(id, None)
        try:
            push.send(endpoint, outside.contact())
        except push.Gone:
            outside.want(id, "")
            self._take(id)
        except push.PushError as exc:
            log.warning("A device could not be told: %s", exc)
            self.later[id] = time.monotonic() + AGAIN_SECONDS

    def test(self, id: str) -> None:
        """Raises push.PushError when it doesn't work, so the user learns why."""
        endpoint = outside.wanted().get(id)
        if not endpoint:
            raise push.PushError("Turn notifications on first.")
        self._add(id, ("", "test"), {"chat": "", "title": "stationcrew", "text": "Notifications work. You hear from me when a chat needs you or is done.", "needed": False})
        try:
            push.send(endpoint, outside.contact())
        except push.Gone:
            outside.want(id, "")
            raise

    def news(self, id: str) -> dict[str, Any]:
        """What a device was woken for, as far as it is still true. count: the chats and workers that need the user."""
        now, mine = self._look(), self._take(id)
        return {"items": [now.get(key, item) for key, item in mine.items() if key in now or not key[0]], "count": len({key[0] for key, item in now.items() if item["needed"]})}

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(LOOK_SECONDS)
            try:
                await asyncio.to_thread(self.round)
            except Exception:
                log.exception("Looking for news for the other devices failed. It is tried again.")

    def begin(self) -> None:
        self.task = asyncio.create_task(self._run())

    async def end(self) -> None:
        if self.task:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task
            self.task = None


notices = Notices()
