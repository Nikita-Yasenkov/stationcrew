"""A certificate for this computer's name in the user's own network, from Let's Encrypt.

An iPhone only allows notifications, the microphone and an installed page over https. Nobody outside can reach this
computer to check that the name is the user's, so that is shown with a DNS entry at DuckDNS instead.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from . import paths

DIRECTORY = "https://acme-v02.api.letsencrypt.org/directory"
DUCKDNS = "https://www.duckdns.org/update"
FOLDER = paths.STATE_DIR / "certificate"
WAITS = (30, 90)  # seconds until the DNS entry is everywhere; the second time it gets longer


class CertificateError(Exception):
    """Its text is shown to the user, so it never holds the token."""


def duckdns(name: str, token: str, text: str | None) -> None:
    """Set the DNS text of a name, or clear it with None."""
    query = {"domains": name, "token": token, "txt": text or "", **({"clear": "true"} if text is None else {})}
    try:
        with urllib.request.urlopen(f"{DUCKDNS}?{urllib.parse.urlencode(query)}", timeout=30) as reply:  # DuckDNS takes the token no other way
            said = reply.read(100)
    except OSError:
        raise CertificateError("DuckDNS can't be reached right now.") from None  # the cause could hold the address with the token
    if not said.startswith(b"OK"):
        raise CertificateError("DuckDNS doesn't accept this name and token. Copy both again from duckdns.org.")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _key(path: Path) -> ec.EllipticCurvePrivateKey:
    """The key in this file, made on first use."""
    try:
        return serialization.load_pem_private_key(path.read_bytes(), None)  # type: ignore[return-value]
    except FileNotFoundError:
        key = ec.generate_private_key(ec.SECP256R1())
        _write(path, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        return key


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_suffix(".new")
    new.unlink(missing_ok=True)
    with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb") as fh:
        fh.write(data)
    os.replace(new, path)


class _Client:
    """The part of ACME (RFC 8555) that one certificate needs."""

    def __init__(self, directory: str, context: ssl.SSLContext | None) -> None:
        self.context, self.key, self.account, self.nonce = context, _key(FOLDER / "account.pem"), "", ""
        numbers = self.key.public_key().public_numbers()
        self.jwk = {"crv": "P-256", "kty": "EC", "x": _b64(numbers.x.to_bytes(32, "big")), "y": _b64(numbers.y.to_bytes(32, "big"))}
        self.urls = json.loads(self._ask(urllib.request.Request(directory))[0])

    def _ask(self, request: urllib.request.Request) -> tuple[bytes, Any]:
        request.add_header("User-Agent", "stationcrew")
        try:
            with urllib.request.urlopen(request, timeout=30, context=self.context) as reply:
                self.nonce = reply.headers.get("Replay-Nonce") or self.nonce
                return reply.read(1_000_000), reply.headers
        except urllib.error.HTTPError as exc:
            self.nonce = exc.headers.get("Replay-Nonce") or ""
            try:
                problem = json.loads(exc.read(100_000))
            except ValueError:
                problem = {}
            error = CertificateError(f"Let's Encrypt refused: {problem.get('detail') or exc.code}")
            error.kind = str(problem.get("type", "")).rpartition(":")[2]  # type: ignore[attr-defined]
            raise error from None
        except OSError:
            raise CertificateError("Let's Encrypt can't be reached right now.") from None

    def post(self, url: str, body: Any = None) -> tuple[bytes, Any]:
        """Every request is signed. Without a body it only reads."""
        for attempt in range(8):
            if not self.nonce:
                self._ask(urllib.request.Request(self.urls["newNonce"], method="HEAD"))
            head = {"alg": "ES256", "nonce": self.nonce, "url": url, **({"kid": self.account} if self.account else {"jwk": self.jwk})}
            self.nonce = ""  # each works once
            protected, payload = _b64(json.dumps(head).encode()), "" if body is None else _b64(json.dumps(body).encode())
            r, s = decode_dss_signature(self.key.sign(f"{protected}.{payload}".encode(), ec.ECDSA(hashes.SHA256())))
            data = {"protected": protected, "payload": payload, "signature": _b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))}
            try:
                return self._ask(urllib.request.Request(url, json.dumps(data).encode(), {"Content-Type": "application/jose+json"}))
            except CertificateError as exc:
                if getattr(exc, "kind", "") != "badNonce" or attempt == 7:
                    raise
        raise AssertionError

    def wait(self, url: str, pause: Callable[[float], None]) -> dict[str, Any]:
        """Ask until it is decided."""
        for _ in range(40):
            now = json.loads(self.post(url)[0])
            if now["status"] not in {"pending", "processing"}:
                return now
            pause(3)
        raise CertificateError("Let's Encrypt took too long. Try again later.")

    def proof(self, token: str) -> str:
        thumb = _b64(hashlib.sha256(json.dumps(self.jwk, sort_keys=True, separators=(",", ":")).encode()).digest())
        return _b64(hashlib.sha256(f"{token}.{thumb}".encode()).digest())


def issue(host: str, publish: Callable[[str | None], None], directory: str = DIRECTORY, context: ssl.SSLContext | None = None, pause: Callable[[float], None] = time.sleep) -> None:
    """Get a certificate and save it. publish sets the DNS text of the host. Takes about a minute."""
    client = _Client(directory, context)
    client.account = client.post(client.urls["newAccount"], {"termsOfServiceAgreed": True})[1]["Location"]
    for attempt, seconds in enumerate(WAITS):
        data, headers = client.post(client.urls["newOrder"], {"identifiers": [{"type": "dns", "value": host}]})
        order, place = json.loads(data), headers["Location"]
        try:
            for url in order["authorizations"]:
                asked = json.loads(client.post(url)[0])
                if asked["status"] == "valid":
                    continue
                task = next(item for item in asked["challenges"] if item["type"] == "dns-01")
                publish(client.proof(task["token"]))
                pause(seconds)
                client.post(task["url"], {})
                if (done := client.wait(url, pause))["status"] != "valid":
                    why = next((item["error"].get("detail") for item in done.get("challenges", []) if item.get("error")), done["status"])
                    raise CertificateError(f"Let's Encrypt couldn't check the name: {why}")
            break
        except CertificateError as exc:
            if attempt == len(WAITS) - 1 or "couldn't check" not in str(exc):
                raise
        finally:
            try:
                publish(None)
            except CertificateError:
                pass  # An old text does no harm.
    key = ec.generate_private_key(ec.SECP256R1())
    request = x509.CertificateSigningRequestBuilder().subject_name(x509.Name([])).add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False).sign(key, hashes.SHA256())
    client.post(order["finalize"], {"csr": _b64(request.public_bytes(serialization.Encoding.DER))})
    done = client.wait(place, pause)
    if done["status"] != "valid":
        raise CertificateError("Let's Encrypt didn't issue the certificate. Try again later.")
    chain = client.post(done["certificate"])[0]
    # One file, so key and certificate always belong together.
    _write(file(), key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()) + chain)


def file() -> Path:
    return FOLDER / "certificate.pem"


def state(host: str) -> dict[str, Any]:
    """Until when the saved one is valid for this host, and whether it is time for a new one."""
    try:
        found = x509.load_pem_x509_certificates(re.sub(rb"-----BEGIN PRIVATE KEY-----.*?-----END PRIVATE KEY-----", b"", file().read_bytes(), flags=re.DOTALL))[0]
        names = found.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
    except (OSError, ValueError, x509.ExtensionNotFound):
        return {"until": "", "good": False, "renew": True}
    start, end, now = found.not_valid_before_utc, found.not_valid_after_utc, datetime.now(timezone.utc)
    mine = host in names
    return {"until": end.isoformat(timespec="seconds"), "good": mine and now < end, "renew": not mine or end - now < (end - start) / 3}
