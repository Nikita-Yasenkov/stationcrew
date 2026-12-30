"""Waking up the user's other devices. Google or Apple carry the message, so it says nothing: not a word of a chat, only
"look". The device then asks this computer what happened."""

from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from . import certificate, paths

KEY = paths.STATE_DIR / "push.pem"
KEEP_SECONDS = 24 * 60 * 60  # how long the service keeps it for a device that is off
SIGNED_SECONDS = 12 * 60 * 60  # services refuse more than a day
# The services of the browsers. A device says which address to use, and this computer must not be sent just anywhere.
SERVICES = ("push.apple.com", "fcm.googleapis.com", "push.services.mozilla.com", "notify.windows.com")


_made: dict[tuple[str, str], tuple[float, str]] = {}  # Apple refuses a new signature for every message


class PushError(Exception):
    pass


class Gone(PushError):
    """The device no longer wants any."""


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_: object) -> None:
        return None


_web = urllib.request.build_opener(_Stay)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def public_key() -> str:
    """The browser ties a device's address to this key, so nobody else can use it."""
    point = certificate._key(Path(KEY)).public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return _b64(point)


def check(endpoint: str) -> str:
    try:
        parts = urlsplit(endpoint)
        fine = parts.scheme == "https" and parts.port in {None, 443} and not parts.username and any(parts.hostname == host or (parts.hostname or "").endswith("." + host) for host in SERVICES)
    except ValueError:
        fine = False
    if not fine or len(endpoint) > 2000 or not endpoint.isascii() or not endpoint.isprintable() or " " in endpoint:
        raise PushError("This browser's service for notifications isn't known here.")
    return endpoint


def _signed(endpoint: str, contact: str) -> str:
    host, now = urlsplit(endpoint).hostname or "", time.time()
    until, made = _made.get((host, contact), (0.0, ""))
    if until - now > SIGNED_SECONDS / 2:
        return made
    key = certificate._key(Path(KEY))
    claims = {"aud": f"https://{host}", "exp": int(now) + SIGNED_SECONDS, "sub": contact}
    text = ".".join(_b64(json.dumps(part, separators=(",", ":")).encode()) for part in ({"typ": "JWT", "alg": "ES256"}, claims))
    r, s = decode_dss_signature(key.sign(text.encode(), ec.ECDSA(hashes.SHA256())))
    made = f"{text}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
    _made[(host, contact)] = (now + SIGNED_SECONDS, made)
    return made


def send(endpoint: str, contact: str) -> None:
    """contact: an address of the sender, which the services ask for. The one of this stationcrew says no more than they know."""
    head = {"Authorization": f"vapid t={_signed(check(endpoint), contact)}, k={public_key()}", "TTL": str(KEEP_SECONDS), "Urgency": "high", "Topic": "stationcrew", "Content-Length": "0", "User-Agent": "stationcrew"}
    try:
        with _web.open(urllib.request.Request(endpoint, b"", head, method="POST"), timeout=20):
            return
    except urllib.error.HTTPError as exc:
        why = exc.read(300).decode("utf-8", "replace").strip()
        if exc.code in {404, 410}:
            raise Gone("This device no longer takes notifications.") from None
        raise PushError(f"The service for notifications refused it: {exc.code} {why}") from None
    except OSError:
        raise PushError("The service for notifications can't be reached right now.") from None
