"""Keep other websites and other users on this computer away from the local server.

The server can start agents that run commands, so every request must come from this
computer's browser, from our own page, and carry the access token.
"""

from __future__ import annotations

import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Request, WebSocket
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from . import agents

COOKIE = "stationcrew_token"
COOKIE_SECONDS = 365 * 24 * 60 * 60
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
# The logo is inside the page, because nothing else is given out before signing in.
SIGN_IN_PAGE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>stationcrew</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 width=%2264%22 height=%2264%22 viewBox=%220 0 64 64%22%3E%3Crect width=%2264%22 height=%2264%22 rx=%2212%22 fill=%22%23282622%22/%3E%3Cg fill=%22%23F5F2EC%22%3E%3Cpath d=%22M32 7 A25 25 0 0 1 47.3915 51.7003 L38.7723 40.6681 A11 11 0 0 0 32 21 Z%22/%3E%3Cpath d=%22M39.7254 55.7764 A25 25 0 0 1 9.9263 43.7368 L22.2876 37.1642 A11 11 0 0 0 35.3992 42.4616 Z%22/%3E%3Cpath d=%22M7.2433 35.4793 A25 25 0 0 1 24.2746 8.2236 L28.6008 21.5384 A11 11 0 0 0 21.1071 33.5309 Z%22/%3E%3C/g%3E%3C/svg%3E">
<body style="font:16px system-ui;max-width:34rem;margin:15vh auto;padding:0 1rem">
<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48" role="img" aria-label="stationcrew" viewBox="0 0 64 64"><g fill="currentColor"><path d="M32 7 A25 25 0 0 1 46.6946 52.2254 L38.4656 40.8992 A11 11 0 0 0 32 21 Z"/><path d="M40.5505 55.4923 A25 25 0 0 1 9.5301 42.9593 L22.1133 36.8221 A11 11 0 0 0 35.7622 42.3366 Z"/><path d="M7.3798 36.3412 A25 25 0 0 1 25.1091 7.9685 L28.968 21.4261 A11 11 0 0 0 21.1671 33.9101 Z"/></g></svg>
<h1>Open the link from your terminal</h1>
<p>This page needs your access link. It is printed in the terminal each time the server starts.</p>
<p>You only need to open it once in each browser.</p>"""


def token() -> str:
    """The access token, created on first use and kept so a browser stays signed in."""
    path: Path = agents.STATE_DIR / "token"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        saved = path.read_text(encoding="utf-8").strip()
        if saved:
            return saved
        # Never accept an empty token: replace a file that was cut short.
        path.unlink()
        return token()
    value = secrets.token_urlsafe(32)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(value)
    return value


def _matches(given: str | None) -> bool:
    return bool(given) and secrets.compare_digest(given.encode(), token().encode())


def _host_is_local(host: str) -> bool:
    try:
        return urlsplit(f"//{host}").hostname in LOCAL_HOSTS
    except ValueError:
        return False


def _from_other_site(request: Request) -> bool:
    origin = request.headers.get("origin")
    if origin is not None and origin != f"{request.url.scheme}://{request.headers.get('host', '')}":
        return True
    # Browsers leave Origin out of some GET requests but still say where they came from.
    # A link from another site may open the page itself, but not call the API.
    return request.url.path.startswith("/api/") and request.headers.get("sec-fetch-site", "none") not in {
        "same-origin",
        "none",
    }


def socket_allowed(socket: WebSocket) -> bool:
    """The same checks for a live connection, which the guard below does not see."""
    if socket.scope.get("outside"):
        return True  # outside.py checked it
    host = socket.headers.get("host", "")
    own_page = socket.headers.get("origin") in {f"http://{host}", f"https://{host}"}
    return _host_is_local(host) and own_page and _matches(socket.cookies.get(COOKIE))


async def guard(request: Request, call_next) -> Response:
    if request.scope.get("outside"):
        return await call_next(request)  # Came through the other door, where outside.py checked it with its own rules.
    # A website can point its own domain at 127.0.0.1; its Host header gives it away.
    if not _host_is_local(request.headers.get("host", "")):
        return JSONResponse(status_code=403, content={"detail": "This server only answers on this computer."})
    if request.url.path.startswith("/local/") and request.method in {"GET", "HEAD"}:
        # Web pages from the user's folders, for the Browser pane, whose Chrome isn't signed in. The key in the address opens one folder and nothing else.
        # Their sandbox gives them an origin of their own, so even their requests for their own files come from "another site".
        return await call_next(request)
    if _from_other_site(request):
        return JSONResponse(status_code=403, content={"detail": "Requests from other websites are blocked."})
    if request.url.path.startswith("/mcp/"):
        # Agents' tools. Each address checks its own key, which opens nothing else.
        return await call_next(request)
    given = request.query_params.get("token")
    if request.method == "GET" and request.url.path in {"/", "/workspace", "/old", "/classic"} and _matches(given):
        response = RedirectResponse(request.url.path, status_code=303)
        response.set_cookie(COOKIE, token(), max_age=COOKIE_SECONDS, httponly=True, samesite="lax")
        return response
    if _matches(request.cookies.get(COOKIE)):
        return await call_next(request)
    if request.url.path.startswith("/api/"):
        return JSONResponse(status_code=401, content={"detail": "Open the access link printed in the terminal to sign in."})
    return HTMLResponse(SIGN_IN_PAGE, status_code=401)
