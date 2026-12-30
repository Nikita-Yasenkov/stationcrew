"""Using stationcrew from the user's other devices.

Outside access has a door of its own: a second port, which also only this computer can reach. Tailscale leads to it from
the user's own devices. So the port itself says that somebody comes from outside, and nothing a request says about
itself has to be believed. Only what is on the list below works there, and only for devices that were paired on this
computer.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import secrets
import socket
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import segno
import uvicorn
from starlette.requests import HTTPConnection, Request
from starlette.responses import HTMLResponse, JSONResponse, Response

from . import browser, paths

log = logging.getLogger(__name__)
FILE = paths.STATE_DIR / "devices.json"
COOKIE = "stationcrew_device"
COOKIE_SECONDS = 400 * 24 * 60 * 60  # browsers keep none longer
CODE_SECONDS = 5 * 60
CODE_TRIES = 5
LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # without those that look alike
SEEN_SECONDS = 60
LOCK = threading.RLock()

# Everything else is refused, also what is added to the server later.
ALLOWED = [(method, re.compile(pattern)) for method, pattern in (
    ("GET", r"/"),
    ("GET", r"/sw\.js"),
    ("GET", r"/static/app/.+"),
    ("GET", r"/api/settings"),
    ("GET", r"/api/chats"),
    ("POST", r"/api/chats"),
    ("GET", r"/api/chats/[^/]+"),
    ("POST", r"/api/chats/[^/]+/(send|stop|read)"),
    ("GET", r"/api/chats/[^/]+/runs/[^/]+"),
    ("POST", r"/api/chats/[^/]+/agents/[^/]+/(stop|resume|give|skip|restart|wait|answer|swap)"),
    ("GET", r"/api/chats/[^/]+/attachments"),
    ("GET", r"/api/folders"),
    ("GET", r"/api/models/[^/]+"),
    ("POST", r"/api/attachments"),
    ("GET", r"/api/attachments/[^/]+"),
    ("POST", r"/api/attachments/[^/]+/discard"),
    ("GET", r"/api/voice"),
    ("WS", r"/api/voice/listen"),
)]

_code: dict[str, Any] = {}  # the code for pairing: only here, never on the disk
_seen: dict[str, str] = {}
_live: dict[str, set[asyncio.Event]] = {}  # the open connections of each device, to end them


class OutsideError(Exception):
    pass


# ---------- what is saved ----------


def _load() -> dict[str, Any]:
    try:
        data = json.loads(paths.read_file(FILE))
    except FileNotFoundError:
        data = {}
    except ValueError:  # Nobody gets in, and stationcrew itself still starts.
        log.warning("%s can't be read. Access from outside is off, and all devices are signed out.", FILE)
        data = {}
    return {"on": False, "port": 0, "address": "", "devices": [], **data}


def _save(data: dict[str, Any]) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix="devices.", suffix=".tmp", dir=FILE.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        for attempt in range(8):
            try:
                os.replace(name, FILE)
                return
            except PermissionError:  # Windows, while another thread reads it
                if attempt == 7:
                    raise
                time.sleep(0.05)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()  # The key is long and random, so nobody can guess it from this.


def set_address(address: str) -> None:
    """Where the other devices find stationcrew, such as https://my-computer.my-network.ts.net."""
    with LOCK:
        _save({**_load(), "address": address.rstrip("/")})


# ---------- pairing ----------


def new_code() -> dict[str, Any]:
    """A code that pairs one device. A new one replaces the one before."""
    address = _load()["address"]
    if not address or not door.open:
        raise OutsideError("Turn on access from outside first.")
    code = "".join(secrets.choice(LETTERS) for _ in range(8))
    with LOCK:
        _code.clear()
        _code.update(code=code, until=time.monotonic() + CODE_SECONDS, tries=CODE_TRIES)
    link = f"{address}/#pair={code}"  # After the #, so it is in no request and no log.
    picture = segno.make(link, error="m", micro=False).svg_data_uri(scale=6, border=4, light="#fff")
    return {"code": f"{code[:4]} {code[4:]}", "link": link, "picture": picture, "seconds": CODE_SECONDS}


def drop_code() -> None:
    with LOCK:
        _code.clear()


def waiting() -> bool:
    with LOCK:
        return bool(_code) and time.monotonic() < _code["until"]


def pair(code: str, name: str) -> str:
    """What the new device keeps as its cookie. The code works once, and only a few wrong ones are taken."""
    given = re.sub(r"[\s-]", "", code).upper()
    with LOCK:
        if not waiting():
            _code.clear()
            raise OutsideError("There is no code to use right now. Make a new one on your computer.")
        if not secrets.compare_digest(given.encode(), _code["code"].encode()):
            _code["tries"] -= 1
            if not _code["tries"]:
                _code.clear()
                raise OutsideError("That was wrong too often. Make a new code on your computer.")
            raise OutsideError("That code is wrong.")
        _code.clear()
        key, data = secrets.token_urlsafe(32), _load()
        device = {"id": secrets.token_hex(6), "name": " ".join(name.encode("utf-8", "replace").decode().split())[:40] or "Device", "key": _hash(key), "made": _now(), "seen": _now()}
        data["devices"].append(device)
        _save(data)
    return f"{device['id']}.{key}"


def device_of(cookie: str | None) -> str:
    """The id of the paired device this cookie belongs to, or ""."""
    id, _, key = (cookie or "").partition(".")
    if not key:
        return ""
    found = next((item for item in _load()["devices"] if item["id"] == id), None)
    if not found or not secrets.compare_digest(found["key"], _hash(key)):
        return ""
    before = _seen.get(id) or found["seen"]
    if (datetime.now(timezone.utc) - datetime.fromisoformat(before)).total_seconds() > SEEN_SECONDS:
        _seen[id] = _now()
        with LOCK:
            data = _load()
            for item in data["devices"]:
                if item["id"] == id:
                    item["seen"] = _seen[id]
            _save(data)
    return id


def sign_out(id: str) -> None:
    """Its key stops working at once, and its open connections end."""
    with LOCK:
        data = _load()
        data["devices"] = [item for item in data["devices"] if item["id"] != id]
        _save(data)
    door.end(id)


def status() -> dict[str, Any]:
    data = _load()
    return {
        "on": data["on"], "open": door.open, "address": data["address"], "port": data["port"], "problem": door.problem, "waiting": waiting(),
        "devices": [{key: item[key] for key in ("id", "name", "made", "seen")} | {"live": bool(_live.get(item["id"]))} for item in data["devices"]],
    }


# ---------- the door ----------

PAIR_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>stationcrew</title>
<link rel="icon" href="/static/app/logo/favicon.svg"><link rel="apple-touch-icon" href="/static/app/logo/apple-touch-icon-180.png"><link rel="manifest" href="/static/app/manifest.webmanifest">
<style nonce="{nonce}">:root{{color-scheme:light dark}}body{{font:17px/1.5 system-ui;max-width:24rem;margin:12vh auto;padding:0 1.25rem}}h1{{font-size:1.5rem}}label{{display:block;margin:1rem 0 .3rem;font-weight:600}}input,button{{box-sizing:border-box;width:100%;font:inherit;padding:.7rem;border-radius:8px;border:1px solid #888}}#code{{font-family:ui-monospace,monospace;letter-spacing:.15em;text-transform:uppercase}}button{{margin-top:1.5rem;border:0;background:#1c1c1c;color:#fff;font-weight:600}}@media(prefers-color-scheme:dark){{button{{background:#ececea;color:#1c1c1c}}}}#problem{{color:light-dark(#b3261e,#ff958c)}}</style>
<h1>Connect this device</h1><p>On your computer, open stationcrew, then Settings, Devices, Add a device. Scan the picture or type the code from there.</p>
<form><label for="code">Code</label><input id="code" autocomplete="one-time-code" autocapitalize="characters" spellcheck="false" maxlength="11" required>
<label for="name">Name of this device</label><input id="name" maxlength="40" required autocomplete="off"><p id="problem" role="alert"></p><button>Connect</button></form>
<script nonce="{nonce}">
const [code, name, problem, form] = ["code", "name", "problem"].map((id) => document.getElementById(id)).concat(document.forms[0]);
const fill = () => {{ const given = /^#pair=(\\w+)$/.exec(location.hash); if (given) {{ code.value = given[1]; history.replaceState(null, "", "/"); }} }};
fill(); addEventListener("hashchange", fill);
name.value = /iPhone|iPad|Android/.exec(navigator.userAgent)?.[0] || "Computer";
form.onsubmit = async (e) => {{
  e.preventDefault(); problem.textContent = "";
  try {{
    const res = await fetch("/pair", {{ method: "POST", headers: {{ "Content-Type": "application/json" }}, body: JSON.stringify({{ code: code.value, name: name.value }}) }});
    if (res.ok) location.replace("/"); else problem.textContent = (await res.json()).detail;
  }} catch {{ problem.textContent = "Your computer can't be reached."; }}
}};
</script></html>"""


def _refuse(status: int, text: str) -> Response:
    return JSONResponse({"detail": text}, status_code=status)


class Door:
    """The ASGI app behind the second port. It lets allowed requests of paired devices through to the real one."""

    def __init__(self) -> None:
        self.app: Any = None
        self.server: uvicorn.Server | None = None
        self.task: asyncio.Task | None = None
        self.problem = ""
        self.loop: asyncio.AbstractEventLoop | None = None
        self.turning = asyncio.Lock()

    @property
    def open(self) -> bool:
        return bool(self.server and self.server.started and not self.server.should_exit)

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] not in {"http", "websocket"}:
            return
        answer = await self._check(scope, receive)
        if isinstance(answer, str):
            await self._through(answer, scope, receive, send)
        elif scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
        else:
            await answer(scope, receive, send)

    async def _check(self, scope: dict[str, Any], receive: Any) -> Response | str:
        """The device's id if it may, otherwise the answer."""
        request, path, live = HTTPConnection(scope), scope["path"], scope["type"] == "websocket"
        method = "WS" if live else scope["method"]
        address = _load()["address"]
        if not address or request.headers.get("host", "").lower() != urlsplit(address).netloc.lower():
            return _refuse(403, "stationcrew has another address.")
        if "tailscale-funnel-request" in request.headers:
            return _refuse(403, "This address is open to the public. Turn Tailscale Funnel off.")
        # Only this page may change something or listen. A link from elsewhere may open the page, nothing more.
        origin, site = request.headers.get("origin"), request.headers.get("sec-fetch-site", "none")
        if (origin != address if method != "GET" or origin is not None else path.startswith("/api/") and site not in {"same-origin", "none"}):
            return _refuse(403, "Requests from other websites are blocked.")
        if (method, path) == ("POST", "/pair"):
            return await self._pair(Request(scope, receive), address)
        if not any(method == allowed and pattern.fullmatch(path) for allowed, pattern in ALLOWED):
            return _refuse(403, "This only works on the computer that runs stationcrew.")
        if path.startswith("/static/app/"):
            return "page"  # The page's own files hold nothing about the user, and the page for pairing needs its picture.
        device = await asyncio.to_thread(device_of, request.cookies.get(COOKIE))
        if device:
            return device
        if path == "/":
            nonce = secrets.token_urlsafe(16)
            policy = f"default-src 'none'; img-src 'self'; manifest-src 'self'; connect-src 'self'; style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
            return HTMLResponse(PAIR_PAGE.format(nonce=nonce), status_code=401, headers={"Content-Security-Policy": policy, "Cache-Control": "no-store"})
        return _refuse(401, "This device is signed out. Open stationcrew again to connect it.")

    async def _pair(self, request: Request, address: str) -> Response:
        try:
            body = b""
            async for part in request.stream():
                body += part
                if len(body) > 2000:
                    return _refuse(413, "That is too long.")
            data = json.loads(body)
            cookie = await asyncio.to_thread(pair, str(data["code"]), str(data["name"]))
        except (ValueError, KeyError, TypeError, RecursionError):
            return _refuse(400, "That code is wrong.")
        except OutsideError as exc:
            await asyncio.sleep(1)
            return _refuse(400, str(exc))
        answer = JSONResponse({"ok": True})
        answer.set_cookie(COOKIE, cookie, max_age=COOKIE_SECONDS, httponly=True, samesite="lax", secure=address.startswith("https:"))
        return answer

    async def _through(self, device: str, scope: dict[str, Any], receive: Any, send: Any) -> None:
        # Only the server can write into the scope, so what is behind can rely on it.
        scope = {**scope, "outside": device}
        if scope["type"] == "http":
            await self.app(scope, receive, send)
            return
        gone = asyncio.Event()
        _live.setdefault(device, set()).add(gone)
        if not any(item["id"] == device for item in _load()["devices"]):
            gone.set()  # Signed out since it was checked.
        work, end = asyncio.ensure_future(self.app(scope, receive, send)), asyncio.ensure_future(gone.wait())
        try:
            await asyncio.wait([work, end], return_when=asyncio.FIRST_COMPLETED)
            if gone.is_set() and not work.done():
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)
                with contextlib.suppress(Exception):  # it may have closed by itself just now
                    await send({"type": "websocket.close", "code": 1008})
            else:
                await work
        finally:
            work.cancel()
            end.cancel()
            _live[device].discard(gone)

    def end(self, device: str = "") -> None:
        """Close the open connections of one device, or of all."""

        def close() -> None:
            for id, events in _live.items():
                if not device or id == device:
                    for event in list(events):
                        event.set()

        if self.loop:
            self.loop.call_soon_threadsafe(close)

    async def start(self, app: Any) -> None:
        """Open it if the user turned it on."""
        self.app, self.loop, self.problem = app, asyncio.get_running_loop(), ""
        data = _load()
        if not data["on"] or self.open:
            return
        wanted = data["port"] or browser.PORT + 1
        listener = socket.socket()
        try:
            if os.name == "nt":
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                listener.bind(("127.0.0.1", wanted))
            except OSError:
                if data["port"]:
                    raise  # Tailscale leads to this one, so another one would not help.
                listener.bind(("127.0.0.1", 0))
        except OSError:
            listener.close()
            self.problem = "port"
            return
        with LOCK:
            _save({**_load(), "port": listener.getsockname()[1]})
        # Its own signals would keep Ctrl+C from the real server, and the real one looks after starting and stopping.
        # Headers about where a request came from are not believed.
        self.server = _Quiet(uvicorn.Config(self, lifespan="off", proxy_headers=False, access_log=False, log_level="warning", server_header=False, log_config=None, ws_max_size=1_000_000))
        self.task = asyncio.create_task(self.server.serve(sockets=[listener]))
        while not self.server.started and not self.task.done():
            await asyncio.sleep(0.01)

    async def stop(self) -> None:
        self.problem = ""
        self.end()
        if self.server and self.task:
            self.server.should_exit = True
            _, late = await asyncio.wait([self.task], timeout=3)
            if late:
                self.server.force_exit = True
                await asyncio.wait([self.task], timeout=3)
        self.server = self.task = self.loop = None

    async def turn(self, app: Any, on: bool) -> None:
        async with self.turning:
            with LOCK:
                _save({**_load(), "on": on})
            drop_code()
            await (self.start(app) if on else self.stop())


class _Quiet(uvicorn.Server):
    @contextlib.contextmanager
    def capture_signals(self) -> Any:
        yield


door = Door()
