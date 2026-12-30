"""Using stationcrew from the user's other devices.

Outside access has a door of its own: a second port, only on this computer's address in the user's private network, such
as WireGuard. So the port itself says that somebody comes from outside, and nothing a request says about itself has to be
believed. Only what is on the list below works there, and only for devices that were paired on this computer.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import errno
import hashlib
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import subprocess
import tempfile
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import segno
import uvicorn
from starlette.requests import HTTPConnection, Request
from starlette.responses import HTMLResponse, JSONResponse, Response

from . import browser, certificate, paths, variables

log = logging.getLogger(__name__)
FILE = paths.STATE_DIR / "devices.json"
COOKIE = "stationcrew_device"
COOKIE_SECONDS = 400 * 24 * 60 * 60  # browsers keep none longer
CODE_SECONDS = 5 * 60
CODE_TRIES = 5  # wrong codes from one address
CODE_TRIES_ALL = 50  # and from all of them. A code has 40 bits, so this is still far from guessing it.
WRONG = "That code is wrong or no longer valid. Make a new one on your computer."  # the same for both, so nobody learns whether there is one
FIRST_SECONDS = 15  # for a new connection to ask for something
MOST, MOST_ONE = 256, 64  # open connections, all together and from one address
LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # without those that look alike
SEEN_SECONDS = 60
WATCH_SECONDS = 15
RENEW_AGAIN = 6 * 60 * 60
TOKEN = "DuckDNS token"  # what its entry in the password store is called
RULE = "stationcrew-devices"  # the rule in Windows Firewall
LOCK = threading.RLock()

# Everything else is refused, also what is added to the server later.
ALLOWED = [(method, re.compile(pattern)) for method, pattern in (
    ("GET", r"/"),
    ("GET", r"/sw\.js"),
    ("GET", r"/static/app(/[A-Za-z0-9_-][A-Za-z0-9_.-]*)+"),  # no \ and no :, which Windows could take for another computer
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
    ("GET", r"/api/push"),
    ("POST", r"/api/push(/off|/test)?"),
    ("GET", r"/api/news"),
    ("GET", r"/api/presets"),
    ("GET", r"/api/flows"),
    ("POST", r"/api/flows/[^/]+/undo"),
    ("GET", r"/api/workers(/[^/]+)?"),
    ("POST", r"/api/workers/[^/]+/(off|start)"),  # switching on needs the computer: a worker goes on after a device is signed out
)]

_code: dict[str, Any] = {}  # the code for pairing: only here, never on the disk
_seen: dict[str, str] = {}
_live: dict[str, set[asyncio.Event]] = {}  # the open connections of each device, to end them
_busy: dict[str, set[asyncio.Event]] = {}  # the same for its requests that are being answered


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
    # name: the one at DuckDNS. ip: where it leads, which is this computer in the user's network. token: where to find it.
    return {"on": False, "port": 0, "address": "", "name": "", "ip": "", "token": None, "devices": [], **data}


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
    """Where the other devices find stationcrew."""
    with LOCK:
        _save({**_load(), "address": address.rstrip("/")})


# ---------- the way in ----------


def host_of(name: str) -> str:
    return f"{name}.duckdns.org"


def _is_here(ip: str) -> bool:
    """Whether this computer has the address right now. A VPN that is off takes it away."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.bind((ip, 0))
        except OSError:
            return False
    return True


def _check_name(name: str) -> str:
    name = name.strip().lower().removeprefix("https://").rstrip("/").removesuffix(".duckdns.org")
    if not re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?", name):
        raise OutsideError("Enter only the name, such as my-name for my-name.duckdns.org.")
    return name


def _look_up(host: str) -> str:
    """The address of this computer that the name leads to. Never a public one, and never all of them."""
    try:
        ip = socket.gethostbyname(host)
    except OSError:
        raise OutsideError(f"{host} leads nowhere. Create it at duckdns.org. If it is there, your network's DNS server may hide names that lead to private addresses.") from None
    found = ipaddress.ip_address(ip)
    if found.is_global or found.is_loopback or found.is_unspecified or found.is_link_local or found.is_multicast:
        raise OutsideError(f"{host} leads to {ip}. At duckdns.org, set its IP to the address of this computer in your private network, such as WireGuard. A change can take a few minutes to arrive.")
    if not _is_here(ip):
        raise OutsideError(f"{host} leads to {ip}, but this computer doesn't have that address right now. Is WireGuard on?")
    return ip


def _get_certificate(name: str, token: str) -> None:
    try:
        certificate.issue(host_of(name), lambda text: certificate.duckdns(name, token, text))
    except certificate.CertificateError as exc:
        raise OutsideError(str(exc)) from None


def _renew() -> None:
    data = _load()
    token = data["token"] and variables._get(TOKEN, data["token"])
    if not token:
        raise OutsideError("The DuckDNS token is no longer in the password store. Connect again.")
    _get_certificate(data["name"], token)


# ---------- Windows Firewall ----------


def _powershell(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=120, creationflags=subprocess.CREATE_NO_WINDOW)


def firewall() -> dict[str, Any]:
    """The rule that lets the devices reach the door, and whether it is there. Other systems have none that is known here.

    left: it is still there, but nothing uses it.
    """
    data = _load()
    if os.name != "nt":
        return {"needed": False, "there": False, "left": False, "command": ""}
    script = f"$r = Get-NetFirewallRule -Name {RULE} -ErrorAction SilentlyContinue; if ($r) {{ \"$(($r | Get-NetFirewallAddressFilter).LocalAddress) $(($r | Get-NetFirewallPortFilter).LocalPort) $($r.Enabled) $($r.Action)\" }}"
    try:
        found = _powershell(script).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        found = ""
    if not data["on"] or not data["name"]:
        return {"needed": False, "there": False, "left": bool(found), "command": f"Remove-NetFirewallRule -Name {RULE}"}
    ip, port = str(ipaddress.ip_address(data["ip"])), int(data["port"])
    command = f"New-NetFirewallRule -Name {RULE} -DisplayName 'stationcrew: your devices' -Direction Inbound -Action Allow -Protocol TCP -LocalAddress {ip} -LocalPort {port}"
    return {"needed": True, "there": found == f"{ip} {port} True Allow", "left": False, "command": command}


def _as_admin(script: str) -> None:
    """Windows asks the user first. Whether it worked is checked afterwards."""
    coded = base64.b64encode(script.encode("utf-16-le")).decode()
    try:
        _powershell(f"Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '-NoProfile','-NonInteractive','-EncodedCommand','{coded}'")
    except (OSError, subprocess.TimeoutExpired):
        pass


def open_firewall() -> dict[str, Any]:
    """Add the rule."""
    found = firewall()
    if not found["needed"] or found["there"]:
        return found
    _as_admin(f"Remove-NetFirewallRule -Name {RULE} -ErrorAction SilentlyContinue; {found['command']}")
    found = firewall()
    if not found["there"]:
        raise OutsideError("Windows didn't add the rule. Try again and choose Yes when Windows asks.")
    return found


def close_firewall() -> dict[str, Any]:
    """Take a rule back out that nothing uses any more."""
    found = firewall()
    if found["left"]:
        _as_admin(found["command"])
        found = firewall()
        if found["left"]:
            raise OutsideError("Windows didn't remove the rule. Try again and choose Yes when Windows asks.")
    return found


# ---------- pairing ----------


def new_code() -> dict[str, Any]:
    """A code that pairs one device. A new one replaces the one before."""
    address = _load()["address"]
    if not address or not door.open:
        raise OutsideError("Turn on access from outside first.")
    code = "".join(secrets.choice(LETTERS) for _ in range(8))
    with LOCK:
        _code.clear()
        _code.update(code=code, until=time.monotonic() + CODE_SECONDS, tries=Counter())
    link = f"{address}/#pair={code}"  # After the #, so it is in no request and no log.
    picture = segno.make(link, error="m", micro=False).svg_data_uri(scale=6, border=4, light="#fff")
    return {"code": f"{code[:4]} {code[4:]}", "link": link, "picture": picture, "seconds": CODE_SECONDS}


def drop_code() -> None:
    with LOCK:
        _code.clear()


def waiting() -> bool:
    with LOCK:
        return bool(_code) and time.monotonic() < _code["until"]


def pair(code: str, name: str, who: str = "") -> str:
    """What the new device keeps as its cookie. The code works once, and only a few wrong ones are taken from each address."""
    given = re.sub(r"[\s-]", "", code).upper()
    with LOCK:
        if not waiting():
            _code.clear()
            raise OutsideError(WRONG)
        tries = _code["tries"]
        if tries[who] >= CODE_TRIES or not secrets.compare_digest(given.encode(), _code["code"].encode()):
            tries[who] += 1
            if tries.total() >= CODE_TRIES_ALL:
                _code.clear()
            raise OutsideError(WRONG)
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


def want(id: str, endpoint: str) -> None:
    """Where to wake this device for a notification, or "" for no more of them."""
    with LOCK:
        data = _load()
        for item in data["devices"]:
            if item["id"] == id:
                item["push"] = endpoint
        _save(data)


def wanted() -> dict[str, str]:
    """The devices that want to be told, and where."""
    data = _load()
    return {item["id"]: item["push"] for item in data["devices"] if item.get("push")} if data["on"] else {}


def is_on() -> bool:
    return bool(_load()["on"])


def contact() -> str:
    return f"https://{urlsplit(_load()['address']).hostname or 'stationcrew.example'}"


def status() -> dict[str, Any]:
    data = _load()
    valid = certificate.state(host_of(data["name"]))["until"] if data["name"] else ""
    return {
        "name": data["name"], "ip": data["ip"], "step": door.step, "until": valid, "renewal": door.renewal,
        "on": data["on"], "open": door.open, "address": data["address"], "port": data["port"], "problem": door.problem, "waiting": waiting(),
        "devices": [{key: item[key] for key in ("id", "name", "made", "seen")} | {"live": bool(_live.get(item["id"])), "told": bool(item.get("push"))} for item in data["devices"]],
    }


# ---------- the door ----------

SIGNED_OUT = "This device is signed out. Open stationcrew again to connect it."
PAIR_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>stationcrew</title>
<link rel="icon" href="/static/app/logo/favicon.svg"><link rel="apple-touch-icon" href="/static/app/logo/apple-touch-icon-180.png"><link rel="manifest" href="/static/app/manifest.webmanifest">
<style nonce="{nonce}">:root{{color-scheme:light dark}}body{{font:17px/1.5 system-ui;max-width:24rem;margin:12vh auto;padding:0 1.25rem}}h1{{font-size:1.5rem}}label{{display:block;margin:1rem 0 .3rem;font-weight:600}}input,button{{box-sizing:border-box;width:100%;font:inherit;padding:.7rem;border-radius:8px;border:1px solid #888}}#code{{font-family:ui-monospace,monospace;letter-spacing:.15em;text-transform:uppercase}}button{{margin-top:1.5rem;border:0;background:#1c1c1c;color:#fff;font-weight:600}}@media(prefers-color-scheme:dark){{button{{background:#ececea;color:#1c1c1c}}}}#problem{{color:light-dark(#b3261e,#ff958c)}}</style>
<h1>Connect this device</h1><p id="how">On your computer, open stationcrew, then Settings, Devices, Add a device. Scan the picture or type the code from there.</p>
<form><label for="code">Code</label><input id="code" autocomplete="one-time-code" autocapitalize="characters" spellcheck="false" maxlength="11" required>
<label for="name">Name of this device</label><input id="name" maxlength="40" required autocomplete="off"><p id="problem" role="alert"></p><button>Connect</button></form>
<script nonce="{nonce}">
if ({gone}) localStorage.clear();  // signed out, so nothing the user wrote stays here
const [code, name, problem, form] = ["code", "name", "problem"].map((id) => document.getElementById(id)).concat(document.forms[0]);
const fill = () => {{ const given = /^#pair=(\\w+)$/.exec(location.hash); if (given) {{ code.value = given[1]; history.replaceState(null, "", "/"); }} }};
fill(); addEventListener("hashchange", fill);
if (navigator.standalone || matchMedia("(display-mode: standalone)").matches) document.getElementById("how").textContent = "On your computer, open Settings, Devices, Add a device, and type the code from there. Scanning it would open your browser instead.";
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
        self.watcher: asyncio.Task | None = None
        self.step = ""  # what connecting is busy with
        self.renewal = ""  # why the certificate could not be renewed
        self.next_try = 0.0

    @property
    def open(self) -> bool:
        return bool(self.server and self.server.taking and not self.server.taking.done() and not self.server.should_exit)

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] not in {"http", "websocket"}:
            return
        if self.server and scope.get("client"):
            self.server.silent.discard(tuple(scope["client"]))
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
            return HTMLResponse(PAIR_PAGE.format(nonce=nonce, gone=str(COOKIE in request.cookies).lower()), status_code=401, headers={"Content-Security-Policy": policy, "Cache-Control": "no-store"})
        return _refuse(401, SIGNED_OUT)

    async def _pair(self, request: Request, address: str) -> Response:
        try:
            body = b""
            async for part in request.stream():
                body += part
                if len(body) > 2000:
                    return _refuse(413, "That is too long.")
            data = json.loads(body)
            cookie = await asyncio.to_thread(pair, str(data["code"]), str(data["name"]), request.client.host if request.client else "")
        except (ValueError, KeyError, TypeError, RecursionError):
            return _refuse(400, WRONG)
        except OutsideError as exc:
            await asyncio.sleep(1)
            return _refuse(400, str(exc))
        answer = JSONResponse({"ok": True})
        answer.set_cookie(COOKIE, cookie, max_age=COOKIE_SECONDS, httponly=True, samesite="lax", secure=address.startswith("https:"))
        return answer

    async def _through(self, device: str, scope: dict[str, Any], receive: Any, send: Any) -> None:
        # Only the server can write into the scope, so what is behind can rely on it.
        scope = {**scope, "outside": device}
        if device == "page":
            await self.app(scope, receive, send)
            return
        gone, web, begun = asyncio.Event(), scope["type"] == "http", False
        open_ones = (_busy if web else _live).setdefault(device, set())
        open_ones.add(gone)
        if not any(item["id"] == device for item in _load()["devices"]):
            gone.set()  # Signed out since it was checked.

        async def answer(message: dict[str, Any]) -> None:
            nonlocal begun
            begun = True
            await send(message)

        work, end = asyncio.ensure_future(self.app(scope, receive, answer)), asyncio.ensure_future(gone.wait())
        try:
            await asyncio.wait([work, end], return_when=asyncio.FIRST_COMPLETED)
            if gone.is_set() and not work.done():
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)
                with contextlib.suppress(Exception):  # it may have closed by itself just now
                    if not web:
                        await send({"type": "websocket.close", "code": 1008})
                    elif not begun:
                        await _refuse(401, SIGNED_OUT)(scope, receive, send)
            else:
                await work
        finally:
            work.cancel()
            end.cancel()
            open_ones.discard(gone)

    def end(self, device: str = "") -> None:
        """Close the open connections of one device, or of all."""

        def close() -> None:
            for id, events in [*_live.items(), *_busy.items()]:
                if not device or id == device:
                    for event in list(events):
                        event.set()

        if self.loop:
            self.loop.call_soon_threadsafe(close)

    async def start(self, app: Any) -> None:
        """Open it if the user turned it on, and look after it from then on."""
        self.app, self.loop, self.problem = app, asyncio.get_running_loop(), ""
        data = _load()
        if data["on"]:
            await self._open()
            if data["name"] and not self.watcher:
                self.watcher = asyncio.create_task(self._watch())

    async def _open(self) -> None:
        if self.open:
            return
        if self.server:
            await self._close()  # it stopped by itself, and would keep the port
        data, self.problem = _load(), ""
        ip = data["ip"] if data["name"] else "127.0.0.1"
        secure: dict[str, Any] = {}
        if data["name"]:
            if not _is_here(ip):
                self.problem = "network"
                return
            if not certificate.state(host_of(data["name"]))["good"]:
                self.problem = "certificate"
                return
            secure = {"ssl_certfile": str(certificate.file())}
        listener = socket.socket()
        listener.setblocking(False)
        try:
            if os.name == "nt":
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                listener.bind((ip, data["port"] or browser.PORT + 1))
            except (OSError, OverflowError):
                if data["port"]:
                    raise  # The devices know this one, so another one would not help.
                listener.bind((ip, 0))
        except OSError as exc:
            listener.close()
            self.problem = "network" if exc.errno == errno.EADDRNOTAVAIL or getattr(exc, "winerror", 0) == 10049 else "port"
            return
        port = listener.getsockname()[1]
        with LOCK:
            data = _load()
            _save({**data, "port": port, **({"address": f"https://{host_of(data['name'])}:{port}"} if data["name"] else {})})
        # Its own signals would keep Ctrl+C from the real server, and the real one looks after starting and stopping.
        # Headers about where a request came from are not believed.
        self.server = _Server(uvicorn.Config(self, lifespan="off", proxy_headers=False, access_log=False, log_level="warning", server_header=False, log_config=None, ws_max_size=1_000_000, **secure))
        self.task = asyncio.create_task(self.server.serve(sockets=[listener]))
        while not self.server.started and not self.task.done():
            await asyncio.sleep(0.01)

    async def _close(self) -> None:
        self.end()
        if self.server and self.task:
            self.server.should_exit = True
            _, late = await asyncio.wait([self.task], timeout=3)
            if late:
                self.server.force_exit = True
                await asyncio.wait([self.task], timeout=3)
        self.server = self.task = None

    async def _watch(self) -> None:
        """The VPN can come and go, and a certificate runs out."""
        while True:
            await asyncio.sleep(WATCH_SECONDS)
            try:
                data = await asyncio.to_thread(_load)
                if await asyncio.to_thread(lambda: certificate.state(host_of(data["name"]))["renew"]) and time.monotonic() >= self.next_try and not self.step:
                    self.next_try = time.monotonic() + RENEW_AGAIN
                    try:
                        await asyncio.to_thread(_renew)
                        self.renewal = ""
                        if self.open and self.server and self.server.config.ssl:
                            self.server.config.ssl.load_cert_chain(certificate.file())  # for every connection from now on
                    except OutsideError as exc:
                        self.renewal = str(exc)
                async with self.turning:
                    if self.open and not _is_here(data["ip"]):
                        await self._close()
                        self.problem = "network"
                    elif not self.open:
                        await self._open()
            except Exception:
                log.exception("Looking after the access from outside failed. It is tried again.")

    async def stop(self) -> None:
        if self.watcher:
            self.watcher.cancel()
            await asyncio.gather(self.watcher, return_exceptions=True)
            self.watcher = None
        await self._close()
        self.problem, self.loop = "", None

    async def turn(self, app: Any, on: bool) -> None:
        async with self.turning:
            with LOCK:
                _save({**_load(), "on": on})
            drop_code()
            await (self.start(app) if on else self.stop())

    async def connect(self, app: Any, name: str, token: str) -> None:
        """Use this name from now on. Getting the certificate takes about a minute."""
        if self.step:
            raise OutsideError("It is being connected already.")
        try:
            self.step = "name"
            name, token = _check_name(name), token.strip()
            if not token:
                raise OutsideError("Enter the token from duckdns.org.")
            ip = await asyncio.to_thread(_look_up, host_of(name))
            # First, so nobody waits for a certificate that can't be renewed later.
            place = await asyncio.to_thread(variables._put, TOKEN, token)
            try:
                self.step = "certificate"
                await asyncio.to_thread(self._try_token, name, token)
                if (await asyncio.to_thread(certificate.state, host_of(name)))["renew"]:
                    await asyncio.to_thread(_get_certificate, name, token)
            except BaseException:
                await asyncio.to_thread(variables._drop, TOKEN, place, True)
                raise
            await self._use(app, {"name": name, "ip": ip, "token": place, "port": 0})
        finally:
            self.step = ""

    @staticmethod
    def _try_token(name: str, token: str) -> None:
        """A saved certificate needs no token now, but its renewal will."""
        try:
            certificate.duckdns(name, token, None)
        except certificate.CertificateError as exc:
            raise OutsideError(str(exc)) from None

    async def forget(self, app: Any) -> None:
        """Take the name back out, with its token."""
        await self._use(app, {"name": "", "ip": "", "token": None, "port": 0, "address": ""})

    async def _use(self, app: Any, new: dict[str, Any]) -> None:
        async with self.turning:
            await self.stop()
            with LOCK:
                before = _load()
                _save({**before, **new})
            if before["token"]:
                await asyncio.to_thread(variables._drop, TOKEN, before["token"], True)
            self.renewal, self.next_try = "", 0.0
            drop_code()
            await self.start(app)


class _Server(uvicorn.Server):
    """Takes the connections itself. On Windows, asyncio closes the port for good when one is reset right after it was made,
    and nothing there limits how many may be open, or for how long before the first request."""

    def __init__(self, config: uvicorn.Config) -> None:
        super().__init__(config)
        self.taking: asyncio.Task | None = None
        self.silent: set[tuple[str, int]] = set()  # connections without a request yet
        self.opened: list[tuple[str, socket.socket]] = []
        self.begun: set[asyncio.Task] = set()

    @contextlib.contextmanager
    def capture_signals(self) -> Any:
        yield

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        listener = (sockets or [])[0]
        listener.listen(self.config.backlog)
        await super().startup(sockets=[])
        self.taking = asyncio.create_task(self._take(listener))

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        if self.taking:
            self.taking.cancel()
            await asyncio.gather(self.taking, return_exceptions=True)
        for task in list(self.begun):
            task.cancel()
        await super().shutdown(sockets)

    async def _take(self, listener: socket.socket) -> None:
        loop = asyncio.get_running_loop()
        while listener.fileno() != -1:
            try:
                sock, peer = await loop.sock_accept(listener)
            except OSError as exc:
                if exc.errno in {errno.EMFILE, errno.ENFILE, errno.ENOBUFS, errno.ENOMEM}:
                    await asyncio.sleep(1)  # too much is open; some of it closes
                continue  # otherwise only this connection failed
            self.opened = [item for item in self.opened if item[1].fileno() != -1]
            if len(self.opened) >= MOST or sum(host == peer[0] for host, _ in self.opened) >= MOST_ONE:
                sock.close()
                continue
            self.opened.append((peer[0], sock))
            task = asyncio.create_task(self._begin(sock, peer[:2]))
            self.begun.add(task)
            task.add_done_callback(self.begun.discard)

    async def _begin(self, sock: socket.socket, peer: tuple[str, int]) -> None:
        loop, config = asyncio.get_running_loop(), self.config
        secure = {"ssl": config.ssl, "ssl_handshake_timeout": FIRST_SECONDS} if config.ssl else {}
        self.silent.add(peer)
        try:
            transport, _ = await loop.connect_accepted_socket(lambda: config.http_protocol_class(config=config, server_state=self.server_state, app_state=self.lifespan.state), sock, **secure)
        except (OSError, asyncio.CancelledError):  # it left, or doesn't speak https
            sock.close()
            self.silent.discard(peer)
            return

        def check() -> None:
            if peer in self.silent:
                self.silent.discard(peer)
                transport.abort()

        loop.call_later(FIRST_SECONDS, check)


door = Door()
