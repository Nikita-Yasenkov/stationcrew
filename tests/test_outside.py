"""The second door: what the user's other devices may do, and that nobody else gets in."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import httpx
import websockets
from starlette.routing import Mount, WebSocketRoute

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from stationcrew import agents, attachments, browser, chats, outside, security, server, voice  # noqa: E402
from test_workspace import PageTests, use_home  # noqa: E402

FAR = "https://my-computer.my-network.ts.net"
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
        self.assertIn("/static/app/main.js", (await phone.get("/")).text)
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

    async def test_other_addresses_websites_and_the_public_are_refused(self) -> None:
        phone = await self.pair()
        for host in ("127.0.0.1", "localhost:8766", "evil.example", FAR.removeprefix("https://") + ".evil.example"):
            self.assertEqual((await phone.get("/api/chats", headers={"host": host})).status_code, 403, host)
        self.assertEqual((await phone.get("/api/chats", headers={"tailscale-funnel-request": "?1"})).status_code, 403)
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


class DevicePageTests(PageTests):
    async def asyncSetUp(self) -> None:
        for patch in (mock.patch.object(outside, "_code", {}), mock.patch.object(outside, "_seen", {}), mock.patch.object(outside, "_live", {}), mock.patch.object(outside, "door", outside.Door()), mock.patch.object(browser, "PORT", -1)):
            patch.start()
            self.addCleanup(patch.stop)
        await super().asyncSetUp()
        self.assertTrue(outside.FILE.is_relative_to(self.home))

    async def test_pairing_and_signing_out(self) -> None:
        manage, door = "document.querySelector('.manage').innerText", "document.querySelector('.top .door, #top .door')"
        await self.manage("Settings", "Devices")
        await self.until(f"{manage}.includes('only answers on this computer')")
        self.assertTrue(await self.js(f"{door}.hidden"))
        await self.js("document.querySelector('.manage .sw').click()")
        await self.until(f"{manage}.includes('no way to this computer yet') && !{door}.hidden")
        # Tailscale would give it an address. Here it is the door itself.
        address = f"http://127.0.0.1:{outside.status()['port']}"
        outside.set_address(address)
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
        await on_phone("!document.querySelector('#code') && document.querySelector('#top')")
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
        outside.set_address(FAR)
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
