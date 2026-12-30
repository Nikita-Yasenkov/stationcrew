"""The second door: what the user's other devices may do, and that nobody else gets in."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import ssl
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest import mock

import httpx
import websockets
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from starlette.routing import Mount, WebSocketRoute

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from stationcrew import agents, attachments, browser, certificate, chats, outside, security, server, voice  # noqa: E402
from test_workspace import PageTests, use_home  # noqa: E402

FAR = "https://some-name.duckdns.org:8766"
# Every address that answers from outside. Something new on the server must not get here without a decision.
OPEN = {
    "GET /", "GET /sw.js", "GET /api/settings", "GET /api/chats", "POST /api/chats", "GET /api/chats/{chat_id}", "GET /api/chats/{chat_id}/runs/{alias}",
    "GET /api/chats/{chat_id}/attachments", "POST /api/chats/{chat_id}/send", "POST /api/chats/{chat_id}/stop", "POST /api/chats/{chat_id}/read",
    "POST /api/chats/{chat_id}/agents/{alias}/{action}", "GET /api/folders", "GET /api/models/{runtime}", "POST /api/attachments", "GET /api/attachments/{key}",
    "POST /api/attachments/{key}/discard", "GET /api/voice", "WS /api/voice/listen",
}


class DoorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        use_home(self, self.tmp / "home")
        self.assertTrue(outside.FILE.is_relative_to(self.tmp))
        for patch in (mock.patch.object(outside, "_code", {}), mock.patch.object(outside, "_seen", {}), mock.patch.object(outside, "_live", {}), mock.patch.object(outside, "door", outside.Door()),
                      mock.patch.object(browser, "PORT", -1), mock.patch.object(asyncio, "sleep", self.sleep)):  # -1: any free port
            patch.start()
            self.addCleanup(patch.stop)
        outside.set_address(FAR)
        await outside.door.turn(server.app, True)
        self.assertTrue(outside.door.open)
        self.base = f"http://127.0.0.1:{outside.status()['port']}"
        self.http = self.client()

    async def asyncTearDown(self) -> None:
        await outside.door.stop()

    @staticmethod
    async def sleep(seconds: float, *_: Any, real: Any = asyncio.sleep) -> None:
        await real(min(seconds, 0.02))

    def client(self, **headers: str) -> httpx.AsyncClient:
        client = httpx.AsyncClient(base_url=self.base, headers={"host": FAR.removeprefix("https://"), **headers}, timeout=20)
        self.addAsyncCleanup(client.aclose)
        return client

    async def post(self, path: str, body: Any = None, client: httpx.AsyncClient | None = None, **headers: str) -> httpx.Response:
        return await (client or self.http).post(path, json=body or {}, headers={"origin": FAR, **headers})

    async def pair(self, name: str = "Phone") -> httpx.AsyncClient:
        """A client that is a paired device."""
        reply = await self.post("/pair", {"code": outside.new_code()["code"], "name": name})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.cookie = reply.headers["set-cookie"]
        return self.client(cookie=self.cookie.split(";")[0])

    async def test_only_a_paired_device_gets_in(self) -> None:
        page = await self.http.get("/")
        self.assertEqual(page.status_code, 401)
        self.assertIn("Connect this device", page.text)
        self.assertEqual((await self.http.get("/api/chats")).status_code, 401)
        # The link of this computer opens nothing here, neither as a link nor as a cookie.
        self.assertEqual((await self.http.get("/", params={"token": security.token()})).status_code, 401)
        self.assertEqual((await self.client(cookie=f"{security.COOKIE}={security.token()}").get("/api/chats")).status_code, 401)
        phone = await self.pair()
        for part in ("Secure", "HttpOnly", "SameSite=lax"):
            self.assertIn(part.lower(), self.cookie.lower())
        self.assertEqual((await phone.get("/api/chats")).status_code, 200)
        page = (await phone.get("/")).text
        self.assertIn("/static/app/main.js", page)
        self.assertIn('data-away="yes"', page)
        id, _, key = self.cookie.split(";")[0].partition("=")[2].partition(".")
        self.assertNotIn(key, outside.FILE.read_text(encoding="utf-8"))
        for wrong in (f"{id}.", f"{id}.x", id, f"x.{key}", "", "é.é"):
            self.assertEqual((await self.client(cookie=f"{outside.COOKIE}=".encode() + wrong.encode()).get("/api/chats")).status_code, 401, wrong)
        # And the key of a device opens nothing on the address of this computer.
        async with httpx.AsyncClient(transport=httpx.ASGITransport(server.app), base_url="http://127.0.0.1:8765", headers={"cookie": f"{outside.COOKIE}={id}.{key}"}) as here:
            self.assertEqual((await here.get("/api/chats")).status_code, 401)

    async def test_a_code_works_once_and_not_for_long(self) -> None:
        async def tried(code: str) -> tuple[int, str]:
            reply = await self.post("/pair", {"code": code, "name": "x"})
            return reply.status_code, reply.json().get("detail", "")

        self.assertIn("no code", (await tried("ABCD2345"))[1])
        first, second = outside.new_code()["code"], outside.new_code()["code"]
        self.assertEqual((await tried(first))[1], "That code is wrong.")
        self.assertEqual((await tried(second.lower().replace(" ", "-")))[0], 200)
        self.assertIn("no code", (await tried(second))[1])
        code = outside.new_code()["code"]
        with mock.patch.object(outside.time, "monotonic", return_value=outside._code["until"] + 1):
            self.assertRaises(outside.OutsideError, outside.pair, code, "x")
        code = outside.new_code()["code"]
        answers = [(await tried("WRONG"))[1] for _ in range(outside.CODE_TRIES)]
        self.assertIn("too often", answers[-1])
        self.assertIn("no code", (await tried(code))[1])
        self.assertEqual(len(outside.status()["devices"]), 1)
        for body in ("[]", "{}", "x", '{"code": 1, "name": 2}', "[" * 1900):
            self.assertEqual((await self.http.post("/pair", content=body, headers={"origin": FAR})).status_code, 400, body[:20])
        self.assertEqual((await self.http.post("/pair", content="x" * 3000, headers={"origin": FAR})).status_code, 413)

    async def test_the_picture_leads_to_the_page_with_the_code(self) -> None:
        with mock.patch.object(outside.segno, "make", wraps=outside.segno.make) as make:
            got = outside.new_code()
        self.assertEqual(make.call_args.args[0], f"{FAR}/#pair={got['code'].replace(' ', '')}")
        self.assertTrue(got["picture"].startswith("data:image/svg+xml"))
        outside.drop_code()
        self.assertFalse(outside.waiting())

    async def test_only_what_is_on_the_list_is_open(self) -> None:
        answers, allowed = [], set()
        for route in server.app.routes:
            if isinstance(route, Mount):
                continue
            path = route.path
            for method in ["WS"] if isinstance(route, WebSocketRoute) or not hasattr(route, "methods") else sorted(route.methods - {"HEAD"}):
                filled = path.replace("{action}", "stop") if "agents" in path else path.replace("{action}", "install")
                for name in ("chat_id", "alias", "key", "runtime", "skill_id", "project_id", "variable_id", "provider", "name", "terminal_id", "device_id"):
                    filled = filled.replace("{%s}" % name, "x1")
                if any(method == one and pattern.fullmatch(filled) for one, pattern in outside.ALLOWED):
                    allowed.add(f"{method} {path}")
                else:
                    answers.append((method, filled))
        self.assertEqual(allowed, OPEN)
        self.assertGreater(len(answers), 60)
        phone = await self.pair()
        for method, path in answers:
            if method != "WS":
                self.assertEqual((await phone.request(method, path, headers={"origin": FAR})).status_code, 403, f"{method} {path}")
        for path in ("/static/logo.svg", "/static/app/../../server.py", "/static/app/%2e%2e/%2e%2e/server.py", "//api/variables", "/api/chats/x/../../variables", "/mcp/browser/x"):
            self.assertIn((await phone.get(path)).status_code, {403, 404}, path)

    async def test_other_addresses_and_websites_are_refused(self) -> None:
        phone = await self.pair()
        for host in ("127.0.0.1", "localhost:8766", "evil.example", FAR.removeprefix("https://") + ".evil.example"):
            self.assertEqual((await phone.get("/api/chats", headers={"host": host})).status_code, 403, host)
        for origin in ("https://evil.example", "null", "http://127.0.0.1:8765"):
            self.assertEqual((await self.post("/api/chats/1/stop", client=phone, origin=origin)).status_code, 403, origin)
        self.assertEqual((await phone.post("/api/chats/1/stop", json={})).status_code, 403)  # nothing said about where it is from
        self.assertEqual((await phone.get("/api/chats", headers={"sec-fetch-site": "cross-site"})).status_code, 403)
        self.assertEqual((await phone.get("/", headers={"sec-fetch-site": "cross-site"})).status_code, 200)
        # A request can say what it wants about being on this computer.
        self.assertEqual((await phone.get("/api/variables", headers={"x-forwarded-for": "127.0.0.1", "x-forwarded-host": "127.0.0.1:8765"})).status_code, 403)

    async def test_chatting_from_outside(self) -> None:
        phone = await self.pair()
        known, other = self.tmp / "shop", self.tmp / "private"
        known.mkdir()
        other.mkdir()
        agents.pin_folder(str(known), True)
        with mock.patch.object(agents, "send_chat", return_value={"id": "1"}) as send:
            self.assertEqual((await self.post("/api/chats", {"message": "Hi", "project": str(other)}, phone)).status_code, 403)
            send.assert_not_called()
            self.assertEqual((await self.post("/api/chats", {"message": "Hi", "project": str(known)}, phone)).status_code, 200)
            self.assertEqual((await self.post("/api/chats", {"message": "Hi"}, phone)).status_code, 200)
            send.reset_mock()
            for tag in (str(known / "a.txt"), {"path": "a.txt", "lines": [1, 2], "text": "x"}):
                self.assertEqual((await self.post("/api/chats/1/send", {"message": "Hi", "files": [tag]}, phone)).status_code, 403)
            send.assert_not_called()
            sent = await phone.post("/api/attachments", params={"name": "photo.png"}, content=b"picture", headers={"origin": FAR})
            self.assertEqual(sent.status_code, 200, sent.text)
            key = sent.json()["file"]["attached"]
            self.assertEqual((await phone.get(f"/api/attachments/{key}")).content, b"picture")
            self.assertEqual((await self.post("/api/chats/1/send", {"message": "Hi", "files": [{"attached": key}]}, phone)).status_code, 200)
            self.assertEqual(send.call_args.kwargs["files"], [{"attached": key}])
            attachments.discard(key)

    async def test_an_answer_from_two_devices_counts_once(self) -> None:
        phone, tablet = await self.pair(), await self.pair("Tablet")
        chat = chats.create_chat("Hi", None)["id"]
        answered: list[str] = []

        def answer(_chat: str, _alias: str, text: str, asked: int, _files: Any) -> None:
            if answered:
                raise agents.AgentError("This question was already answered.")
            answered.append(text)

        with mock.patch.object(agents, "answer_job", side_effect=answer) as job:
            replies = [await self.post(f"/api/chats/{chat}/agents/tester/answer", {"text": text, "asked": 3}, one) for text, one in (("Yes", phone), ("No", tablet))]
        self.assertEqual(([reply.status_code for reply in replies], answered), ([200, 400], ["Yes"]))
        self.assertEqual([call.args[3] for call in job.call_args_list], [3, 3])

    async def test_signing_out_ends_everything_at_once(self) -> None:
        phone, tablet = await self.pair(), await self.pair("Tablet")
        cookie = phone.headers["cookie"]
        ids = {item["name"]: item["id"] for item in outside.status()["devices"]}

        # The client for live connections says the address it connects to, so that one counts here.
        outside.set_address(self.base)
        here = self.base
        with mock.patch.object(voice, "Ear", side_effect=lambda: mock.Mock(heard=asyncio.Queue())):
            for wrong in ({"origin": "https://evil.example"}, {"origin": here, "cookie": ""}, {"origin": here, "path": "/api/terminals/1"}, {"origin": here, "path": "/api/chats/1/browser"}):
                with self.assertRaises(websockets.InvalidStatus):
                    await connect(self.base, **{"cookie": cookie, **wrong})
            socket = await connect(self.base, origin=here, cookie=cookie)
            other = await connect(self.base, origin=here, cookie=tablet.headers["cookie"])
            await self.until(lambda: all(item["live"] for item in outside.status()["devices"]))
            await asyncio.to_thread(outside.sign_out, ids["Phone"])
            await asyncio.wait_for(socket.wait_closed(), 5)
            self.assertEqual(socket.close_code, 1008)
            await self.until(lambda: [item["live"] for item in outside.status()["devices"]] == [True])
            self.assertIsNone(other.close_code)
            # Turning it off ends the others too.
            await outside.door.turn(server.app, False)
            await asyncio.wait_for(other.wait_closed(), 5)
        with self.assertRaises(httpx.ConnectError):
            await self.client(host=here.removeprefix("http://")).get("/")
        # A device stays paired while the door is closed, and the signed-out one stays out.
        port = outside.status()["port"]
        await outside.door.turn(server.app, True)
        self.assertEqual(outside.status()["port"], port)
        host = here.removeprefix("http://")
        self.assertEqual([(await one.get("/api/chats", headers={"host": host})).status_code for one in (phone, tablet)], [401, 200])

    async def until(self, done: Any) -> None:
        for _ in range(300):
            if done():
                return
            await asyncio.sleep(0.02)
        self.fail("never true")

    async def test_it_is_off_until_it_is_turned_on(self) -> None:
        outside.FILE.unlink()
        door = outside.Door()
        await door.start(server.app)
        self.assertEqual((door.open, outside.status()["on"]), (False, False))
        with mock.patch.object(outside, "door", door):
            self.assertRaisesRegex(outside.OutsideError, "Turn on", outside.new_code)
        # A file that was cut short signs everybody out, and stationcrew still starts.
        outside.FILE.write_text('{"on": tr', encoding="utf-8")
        with self.assertLogs(outside.log, logging.WARNING):
            await door.start(server.app)
        self.assertFalse(door.open)

    async def test_a_port_that_is_taken(self) -> None:
        door = outside.Door()
        await door.start(server.app)  # the first one still has it
        self.assertEqual((door.open, door.problem), (False, "port"))
        await door.stop()

    async def test_when_a_device_was_last_here(self) -> None:
        phone = await self.pair()
        data = json.loads(outside.FILE.read_text(encoding="utf-8"))
        data["devices"][0]["seen"] = "2026-01-01T00:00:00+00:00"
        outside.FILE.write_text(json.dumps(data), encoding="utf-8")
        await phone.get("/api/settings")
        saved = outside.status()["devices"][0]["seen"]
        self.assertGreater(saved, "2026-01-02")
        with mock.patch.object(outside, "_save") as save:
            await phone.get("/api/settings")
        save.assert_not_called()


async def connect(base: str, origin: str, cookie: str, path: str = "/api/voice/listen") -> Any:
    return await websockets.connect(f"ws{base.removeprefix('http')}{path}", origin=origin, additional_headers={"Cookie": cookie}, proxy=None)


TOKEN = "11111111-duck-token-2222"
HOST = "some-name.duckdns.org"


def make_certificate(host: str = HOST, days: int = 90, age: int = 0) -> bytes:
    """What Let's Encrypt would give, signed by nobody."""
    key, start = ec.generate_private_key(ec.SECP256R1()), datetime.now(timezone.utc) - timedelta(days=age, minutes=1)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "test")])
    made = x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(start).not_valid_after(start + timedelta(days=days))
    done = made.add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False).sign(key, hashes.SHA256())
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()) + done.public_bytes(serialization.Encoding.PEM)


class NetworkTests(unittest.IsolatedAsyncioTestCase):
    """The door in the user's own network. Here that network is this computer alone."""

    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        use_home(self, self.tmp / "home")
        self.assertTrue(certificate.FOLDER.is_relative_to(self.tmp))
        self.here, self.issued, self.dns = True, [], []
        real = outside._is_here

        def issue(host: str, publish: Any) -> None:
            publish("proof")
            self.issued.append(host)
            certificate._write(certificate.file(), make_certificate(host))

        for patch in (mock.patch.object(outside, "_code", {}), mock.patch.object(outside, "_seen", {}), mock.patch.object(outside, "door", outside.Door()), mock.patch.object(browser, "PORT", -1), mock.patch.object(outside, "WATCH_SECONDS", 0.05),
                      mock.patch.object(outside, "_look_up", return_value="127.0.0.1"), mock.patch.object(outside, "_is_here", side_effect=lambda ip: self.here and real(ip)),
                      mock.patch.object(certificate, "issue", side_effect=issue), mock.patch.object(certificate, "duckdns", side_effect=lambda *all: self.dns.append(all))):
            patch.start()
            self.addCleanup(patch.stop)
        self.door = outside.door
        await self.door.turn(server.app, True)

    async def asyncTearDown(self) -> None:
        await self.door.stop()

    async def until(self, done: Any) -> None:
        for _ in range(200):
            if done():
                return
            await asyncio.sleep(0.05)
        self.fail(f"never true: {outside.status()}")

    async def ask(self) -> int:
        """Over https, at the name, as a device would."""
        trust = ssl.create_default_context(cadata=certificate.file().read_text(encoding="ascii").partition("-----END PRIVATE KEY-----")[2])
        trust.verify_flags &= ~ssl.VERIFY_X509_STRICT
        port = outside.status()["port"]
        async with httpx.AsyncClient(verify=trust, trust_env=False) as client:
            reply = await client.get(f"https://127.0.0.1:{port}/", headers={"host": f"{HOST}:{port}"}, extensions={"sni_hostname": HOST})
        return reply.status_code

    async def test_connecting_with_a_name(self) -> None:
        await self.door.connect(server.app, " https://Some-Name.duckdns.org/ ", TOKEN)
        now = outside.status()
        self.assertEqual((now["open"], now["name"], now["ip"], now["step"], now["problem"]), (True, "some-name", "127.0.0.1", "", ""))
        self.assertEqual(now["address"], f"https://{HOST}:{now['port']}")
        self.assertEqual(await self.ask(), 401)
        self.assertEqual(list(self.passwords.values()), [TOKEN])
        self.assertNotIn(TOKEN, json.dumps(now) + "".join(path.read_text(encoding="utf-8", errors="replace") for path in self.tmp.rglob("*") if path.is_file()))
        self.assertTrue(outside.new_code()["link"].startswith(f"https://{HOST}:"))
        # Another token: the certificate is still good, but the token is tried all the same.
        self.dns.clear()
        await self.door.connect(server.app, "some-name", TOKEN + "x")
        self.assertEqual((self.issued, self.dns, list(self.passwords.values())), ([HOST], [("some-name", TOKEN + "x", None)], [TOKEN + "x"]))
        await self.door.forget(server.app)
        self.assertEqual((dict(self.passwords), outside.status()["name"], outside.status()["address"]), ({}, "", ""))

    async def test_what_goes_wrong_leaves_nothing_behind(self) -> None:
        for name, token, text in (("a.b", TOKEN, "Enter only the name"), ("", TOKEN, "Enter only the name"), ("a&token=x", TOKEN, "Enter only the name"), ("a", " ", "Enter the token")):
            with self.assertRaisesRegex(outside.OutsideError, text):
                await self.door.connect(server.app, name, token)
        with mock.patch.object(certificate, "issue", side_effect=certificate.CertificateError("Too many today.")), self.assertRaisesRegex(outside.OutsideError, "Too many"):
            await self.door.connect(server.app, "some-name", TOKEN)
        self.assertEqual((dict(self.passwords), outside.status()["name"], self.door.step), ({}, "", ""))

    async def test_the_network_comes_and_goes(self) -> None:
        await self.door.connect(server.app, "some-name", TOKEN)
        port = outside.status()["port"]
        self.here = False
        await self.until(lambda: not self.door.open and self.door.problem == "network")
        self.here = True
        await self.until(lambda: self.door.open)
        self.assertEqual((outside.status()["port"], self.door.problem), (port, ""))
        self.assertEqual(await self.ask(), 401)
        # stationcrew starts before the network is there.
        await self.door.stop()
        self.here = False
        await self.door.start(server.app)
        self.assertEqual((self.door.open, self.door.problem), (False, "network"))
        self.here = True
        await self.until(lambda: self.door.open)

    async def test_a_new_certificate_before_the_old_one_runs_out(self) -> None:
        await self.door.connect(server.app, "some-name", TOKEN)
        certificate._write(certificate.file(), make_certificate(age=59))
        self.assertFalse(certificate.state(HOST)["renew"])
        self.issued.clear()
        certificate._write(certificate.file(), make_certificate(age=61))
        await self.until(lambda: self.issued)
        await self.until(lambda: not certificate.state(HOST)["renew"])
        await asyncio.sleep(0.2)
        self.assertEqual(await self.ask(), 401)  # which only trusts the new one
        # When it can't be renewed, the page says why, and it isn't tried all the time.
        self.passwords.clear()
        self.door.next_try = 0.0
        certificate._write(certificate.file(), make_certificate(age=61))
        await self.until(lambda: "no longer in the password store" in self.door.renewal)
        self.assertGreater(self.door.next_try, 0)
        self.assertTrue(self.door.open)
        await self.door.stop()
        certificate._write(certificate.file(), make_certificate(age=91))
        await self.door.start(server.app)
        self.assertEqual((self.door.open, self.door.problem), (False, "certificate"))


class NameTests(unittest.TestCase):
    def test_only_an_own_private_address(self) -> None:
        def look(ip: Any, here: bool = True) -> str:
            with mock.patch.object(outside.socket, "gethostbyname", **({"side_effect": ip} if isinstance(ip, Exception) else {"return_value": ip})), mock.patch.object(outside, "_is_here", return_value=here):
                return outside._look_up(HOST)

        self.assertEqual([look("10.8.0.7"), look("192.168.1.5"), look("100.80.1.2")], ["10.8.0.7", "192.168.1.5", "100.80.1.2"])
        for ip in ("8.8.8.8", "127.0.0.1", "0.0.0.0", "169.254.1.1", "224.0.0.1"):
            self.assertRaisesRegex(outside.OutsideError, "set its IP", look, ip)
        self.assertRaisesRegex(outside.OutsideError, "Is WireGuard on", look, "10.8.0.7", False)
        self.assertRaisesRegex(outside.OutsideError, "leads nowhere", look, OSError())
        self.assertEqual((outside._is_here("127.0.0.1"), outside._is_here("192.0.2.1")), (True, False))

    @unittest.skipUnless(os.name == "nt", "Windows Firewall")
    def test_the_firewall_rule(self) -> None:
        said, ran = [""], []

        def run(script: str) -> Any:
            ran.append(script)
            return mock.Mock(stdout=said[0])

        with mock.patch.object(outside, "_load", return_value={"name": "some-name", "ip": "10.8.0.7", "port": 8766}), mock.patch.object(outside, "_powershell", side_effect=run):
            found = outside.firewall()
            self.assertEqual((found["needed"], found["there"]), (True, False))
            self.assertIn("-LocalAddress 10.8.0.7 -LocalPort 8766", found["command"])
            self.assertRaisesRegex(outside.OutsideError, "choose Yes", outside.open_firewall)
            asked = next(script for script in ran if "RunAs" in script)
            self.assertIn(found["command"], base64.b64decode(asked.split("'")[-2]).decode("utf-16-le"))
            said[0] = "10.8.0.7 8766 True Allow\n"
            ran.clear()
            self.assertTrue(outside.open_firewall()["there"])
            self.assertFalse(any("RunAs" in script for script in ran))
            said[0] = "Any 8766 True Allow"  # a wider rule is not ours
            self.assertFalse(outside.firewall()["there"])


class CertificateTests(unittest.TestCase):
    """Against a small stand-in. It was also tried with Pebble, the test server of Let's Encrypt."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.said, self.nonces, self.fail, self.key, self.count = [], set(), 0, None, 0
        for patch in (mock.patch.object(certificate, "FOLDER", Path(tmp.name)), mock.patch.object(certificate.urllib.request, "urlopen", side_effect=self.answer)):
            patch.start()
            self.addCleanup(patch.stop)

    def answer(self, request: Any, **_: Any) -> Any:
        path, self.count = request.full_url.removeprefix("https://acme.test/"), self.count + 1
        nonce, headers, data = f"n{self.count}", {}, {}
        self.nonces.add(nonce)

        def refuse(kind: str) -> None:
            raise certificate.urllib.error.HTTPError(request.full_url, 400, "", {"Replay-Nonce": nonce}, mock.Mock(read=lambda *_: json.dumps({"type": f"urn:ietf:params:acme:error:{kind}", "detail": kind}).encode()))  # type: ignore[arg-type]

        if path == "dir":
            data = {name: f"https://acme.test/{name}" for name in ("newNonce", "newAccount", "newOrder")}
        elif request.get_method() != "HEAD":
            sent = json.loads(request.data)
            decode = lambda text: base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))  # noqa: E731
            head = json.loads(decode(sent["protected"]))
            self.assertEqual((head["alg"], head["url"]), ("ES256", request.full_url))
            if head["nonce"] not in self.nonces or self.count == 5:
                refuse("badNonce")
            self.nonces.remove(head["nonce"])
            if "jwk" in head:
                x, y = (int.from_bytes(decode(head["jwk"][part]), "big") for part in "xy")
                self.key = ec.EllipticCurvePublicNumbers(x, y, ec.SECP256R1()).public_key()
            raw = decode(sent["signature"])
            self.key.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")), f"{sent['protected']}.{sent['payload']}".encode(), ec.ECDSA(hashes.SHA256()))
            body = json.loads(decode(sent["payload"]) or "null")
            if path == "newAccount":
                headers["Location"] = "https://acme.test/me"
            elif path == "newOrder":
                self.assertEqual(body["identifiers"], [{"type": "dns", "value": HOST}])
                self.tried, headers["Location"], data = False, "https://acme.test/order", {"authorizations": ["https://acme.test/authz"], "finalize": "https://acme.test/finalize"}
            elif path == "authz":
                state = "pending" if not self.tried else "invalid" if self.fail else "valid"
                self.fail -= state == "invalid"
                data = {"status": state, "challenges": [{"type": "http-01"}, {"type": "dns-01", "token": "tok", "url": "https://acme.test/try", **({"error": {"detail": "no text"}} if state == "invalid" else {})}]}
            elif path == "try":
                self.assertTrue(self.said[-1])
                self.tried = True
            elif path == "finalize":
                self.assertTrue(x509.load_der_x509_csr(decode(body["csr"])).is_signature_valid)
            elif path == "order":
                data = {"status": "valid", "certificate": "https://acme.test/cert"}
        text = make_certificate().partition(b"-----END PRIVATE KEY-----\n")[2] if path == "cert" else json.dumps(data).encode()
        reply = mock.MagicMock(headers={"Replay-Nonce": nonce, **headers})
        reply.read.return_value = text
        reply.__enter__.return_value = reply
        return reply

    def issue(self) -> None:
        certificate.issue(HOST, self.said.append, "https://acme.test/dir", pause=lambda _: None)

    def test_a_certificate_is_issued_and_saved(self) -> None:
        self.issue()
        self.assertEqual((len(self.said), self.said[1]), (2, None))  # set, then cleared
        state = certificate.state(HOST)
        self.assertEqual((state["good"], state["renew"]), (True, False))
        self.assertEqual((certificate.state("other.duckdns.org")["good"], certificate.state("other.duckdns.org")["renew"]), (False, True))
        account = (certificate.FOLDER / "account.pem").read_bytes()
        self.issue()
        self.assertEqual((certificate.FOLDER / "account.pem").read_bytes(), account)
        if os.name != "nt":
            self.assertEqual(certificate.file().stat().st_mode & 0o777, 0o600)

    def test_a_check_that_fails_is_tried_once_more(self) -> None:
        self.fail = 1
        self.issue()
        self.assertEqual(len(self.said), 4)
        self.fail = 5
        self.assertRaisesRegex(certificate.CertificateError, "couldn't check the name: no text", self.issue)
        self.assertIsNone(self.said[-1])

    def test_the_token_is_in_no_error(self) -> None:
        for reply in ({"side_effect": OSError(f"https://x?token={TOKEN}")}, {"return_value": mock.MagicMock(**{"__enter__.return_value.read.return_value": b"KO"})}):
            with mock.patch.object(certificate.urllib.request, "urlopen", **reply), self.assertRaises(certificate.CertificateError) as caught:
                certificate.duckdns("some-name", TOKEN, "text")
            self.assertNotIn(TOKEN, f"{caught.exception} {caught.exception.__cause__}")
            self.assertTrue(caught.exception.__suppress_context__ or caught.exception.__context__ is None)


class DevicePageTests(PageTests):
    async def asyncSetUp(self) -> None:
        for patch in (mock.patch.object(outside, "_code", {}), mock.patch.object(outside, "_seen", {}), mock.patch.object(outside, "_live", {}), mock.patch.object(outside, "door", outside.Door()), mock.patch.object(browser, "PORT", -1)):
            patch.start()
            self.addCleanup(patch.stop)
        await super().asyncSetUp()
        self.assertTrue(outside.FILE.is_relative_to(self.home))

    def pretend(self, address: str) -> None:
        """As if a name led to the door."""
        real = outside.status
        patch = mock.patch.object(outside, "status", side_effect=lambda: {**real(), "name": "some-name"})
        patch.start()
        self.addCleanup(patch.stop)
        outside.set_address(address)

    async def test_connecting_with_a_name(self) -> None:
        async def connect(_app: Any, name: str, token: str) -> None:
            if token == "wrong":
                raise outside.OutsideError("DuckDNS doesn't accept this.")
            outside.door.step = "certificate"
            await asyncio.sleep(1)
            outside.door.step = ""
            outside._save({**outside._load(), "name": name, "ip": "10.8.0.7", "address": FAR})

        rule = {"needed": True, "there": False, "command": "New-NetFirewallRule -Name x"}
        manage = "document.querySelector('.manage').innerText"
        with mock.patch.object(outside.door, "connect", side_effect=connect) as asked, mock.patch.object(outside, "firewall", return_value=rule), mock.patch.object(outside, "open_firewall", return_value={**rule, "there": True}):
            await self.manage("Settings", "Devices")
            await self.until("document.querySelector('.manage .sw')")
            await self.js("document.querySelector('.manage .sw').click()")
            await self.until(f"{manage}.includes('Connect it to your network')")
            await self.fill("Name", "some-name")
            await self.fill("DuckDNS token", "wrong")
            await self.press("Connect")
            await self.until("document.querySelector('.manage [role=alert]').innerText.includes('accept this')")
            self.assertEqual(await self.js("[...document.querySelectorAll('.manage .in')].map(e => e.value)"), ["some-name", "wrong"])
            await self.fill("DuckDNS token", TOKEN)
            await self.press("Connect")
            await self.until(f"{manage}.includes('New-NetFirewallRule') && {manage}.includes('{FAR}')", 12)
            self.assertEqual(asked.call_args.args[1:], ("some-name", TOKEN))
            await self.press("Add rule")
            await self.until(f"!{manage}.includes('New-NetFirewallRule') && document.body.innerText.includes('Rule added')")
            self.assertNotIn(TOKEN, await self.js("JSON.stringify([{ ...localStorage }, { ...sessionStorage }]) + document.documentElement.outerHTML + [...document.querySelectorAll('input')].map(e => e.value)"))
            await self.press("Use another name")
            await self.press("Use another name", "dialog")
            await self.until(f"{manage}.includes('Connect it to your network')")

    async def test_pairing_and_signing_out(self) -> None:
        manage, door = "document.querySelector('.manage').innerText", "document.querySelector('.top .door, #top .door')"
        await self.manage("Settings", "Devices")
        await self.until(f"{manage}.includes('only answers on this computer')")
        self.assertTrue(await self.js(f"{door}.hidden"))
        await self.js("document.querySelector('.manage .sw').click()")
        await self.until(f"{manage}.includes('Connect it to your network') && !{door}.hidden")
        # A name would lead to it. Here it is the door itself.
        address = f"http://127.0.0.1:{outside.status()['port']}"
        self.pretend(address)
        await self.press("Add a device")
        await self.until("document.querySelector('dialog .qr')?.naturalWidth && document.querySelector('dialog .code').innerText")
        code = await self.js("document.querySelector('dialog .code').innerText")
        self.assertRegex(await self.js("document.querySelector('dialog').innerText"), r"Works once, for [45]:\d\d more")
        # Another browser, with a storage of its own, is the phone.
        phone = await self.browser.new_page(await self.browser.space("2", "phone"))
        await self.browser.navigate(phone, f"{address}/#pair={code.replace(' ', '')}")

        async def on_phone(text: str) -> None:
            for _ in range(160):
                if await self.browser._evaluate(phone, f"!!({text})"):
                    return
                await asyncio.sleep(0.05)
            self.fail(f"never true on the phone: {text}\n{await self.browser._evaluate(phone, 'document.body.innerText')}")

        await on_phone(f"document.querySelector('#code').value === {json.dumps(code.replace(' ', ''))} && location.hash === ''")
        await self.browser._evaluate(phone, "(() => { document.querySelector('#code').value = 'WRONG'; document.querySelector('#name').value = 'My phone'; document.querySelector('button').click(); })()")
        await on_phone("document.querySelector('#problem').textContent === 'That code is wrong.'")
        await self.browser._evaluate(phone, f"(() => {{ document.querySelector('#code').value = {json.dumps(code)}; document.querySelector('button').click(); }})()")
        await self.until("!document.querySelector('dialog') && document.querySelector('.manage .li')?.innerText.includes('My phone')")
        await on_phone("!document.querySelector('#code') && document.querySelectorAll('.cr').length === 4")
        # What is refused there isn't shown, and nothing complains about it.
        await self.browser._evaluate(phone, "document.querySelector('.cr a, a.cr, .ch').click()")
        await on_phone("document.querySelector('.log').childElementCount && document.querySelector('#notice').hidden")
        shown = await self.browser._evaluate(phone, "[...document.querySelectorAll('button')].filter(e => e.offsetParent).map(e => e.getAttribute('aria-label') || e.innerText.trim())")
        for gone in ("Files", "Browser", "Terminal", "Settings", "Connections", "Team", "New project"):
            self.assertNotIn(gone, " ".join(shown).replace("Find a chat", ""), shown)
        await self.browser._evaluate(phone, "(() => { const box = document.querySelector('.comp textarea'); box.value = 'From my phone'; box.dispatchEvent(new Event('input')); document.querySelector('.go').click(); })()")
        await self.wait_for(lambda: ("1", "From my phone") in self.sent)
        self.assertFalse(outside.waiting())
        await self.press("Sign out My phone")
        await self.press("Sign out", "dialog")
        await self.until(f"{manage}.includes('No devices yet')")
        await self.browser.navigate(phone, address)
        await on_phone("document.querySelector('#code')")
        await self.js("document.querySelector('.manage .sw').click()")
        await self.until(f"{manage}.includes('only answers on this computer') && {door}.hidden")
        for width in (1440, 390):
            await self.size(width)
            self.assertTrue(await self.js("document.documentElement.scrollWidth <= innerWidth"), width)

    async def test_an_old_code_offers_a_new_one(self) -> None:
        await self.manage("Settings", "Devices")
        await self.until("document.querySelector('.manage .sw')")
        await self.js("document.querySelector('.manage .sw').click()")
        await self.until("!document.querySelector('#top .door').hidden")
        self.pretend(FAR)
        await self.press("Add a device")
        await self.until("document.querySelector('dialog .code')?.innerText")
        outside.drop_code()
        await self.until("document.querySelector('dialog').innerText.includes('no longer works') && !document.querySelector('dialog .qr').offsetParent")
        await self.press("New code", "dialog")
        await self.until("document.querySelector('dialog .qr').offsetParent")
        self.assertTrue(outside.waiting())
        await self.press("Close", "dialog")
        await self.wait_for(lambda: not outside.waiting())


# Only what is new here runs again, not the tests of the page itself.
for _name in dir(PageTests):
    if _name.startswith("test_"):
        setattr(DevicePageTests, _name, None)
del PageTests


if __name__ == "__main__":
    unittest.main()
