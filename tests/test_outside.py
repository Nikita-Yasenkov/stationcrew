"""The second door: what the user's other devices may do, and that nobody else gets in."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import os
import socket
import ssl
import struct
import sys
import tempfile
import time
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
from fastapi import HTTPException
from starlette.routing import Mount, WebSocketRoute

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from stationcrew import agents, attachments, browser, certificate, chats, notices, once, outside, push, security, server, shifts, views, voice, worker_book  # noqa: E402
from test_workspace import PageTests, use_home  # noqa: E402

FAR = "https://some-name.duckdns.org:8766"
# Every address that answers from outside. Something new on the server must not get here without a decision.
OPEN = {
    "GET /", "GET /sw.js", "GET /api/settings", "GET /api/chats", "POST /api/chats", "GET /api/chats/{chat_id}", "GET /api/chats/{chat_id}/runs/{alias}",
    "GET /api/chats/{chat_id}/attachments", "POST /api/chats/{chat_id}/send", "POST /api/chats/{chat_id}/stop", "POST /api/chats/{chat_id}/read",
    "POST /api/chats/{chat_id}/agents/{alias}/{action}", "GET /api/folders", "GET /api/models/{runtime}", "POST /api/attachments", "GET /api/attachments/{key}",
    "POST /api/attachments/{key}/discard", "GET /api/voice", "WS /api/voice/listen",
    "GET /api/push", "POST /api/push", "POST /api/push/off", "POST /api/push/test", "GET /api/news", "GET /api/presets", "GET /api/flows",
    "POST /api/flows/{flow_id}/{what}",  # only undo: test_a_phone_can_only_undo_a_flow
    "GET /api/workers", "GET /api/workers/{worker_id}", "POST /api/workers/{worker_id}/start", "POST /api/workers/{worker_id}/{what}",  # only off: test_what_a_phone_can_do_with_a_worker
}


class DoorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        use_home(self, self.tmp / "home")
        self.assertTrue(outside.FILE.is_relative_to(self.tmp))
        for patch in (mock.patch.object(outside, "_code", {}), mock.patch.object(outside, "_seen", {}), mock.patch.object(outside, "_live", {}), mock.patch.object(outside, "_busy", {}), mock.patch.object(outside, "door", outside.Door()),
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

        # The answer never says whether there is a code.
        self.assertEqual((await tried("ABCD2345"))[1], outside.WRONG)
        first, second = outside.new_code()["code"], outside.new_code()["code"]
        self.assertEqual((await tried(first))[1], outside.WRONG)
        self.assertEqual((await tried(second.lower().replace(" ", "-")))[0], 200)
        self.assertEqual((await tried(second))[1], outside.WRONG)
        code = outside.new_code()["code"]
        with mock.patch.object(outside.time, "monotonic", return_value=outside._code["until"] + 1):
            self.assertRaises(outside.OutsideError, outside.pair, code, "x")
        code = outside.new_code()["code"]
        self.assertEqual({(await tried("WRONG"))[1] for _ in range(outside.CODE_TRIES)}, {outside.WRONG})
        self.assertEqual((await tried(code))[1], outside.WRONG)
        self.assertEqual(len(outside.status()["devices"]), 1)
        # Whoever guesses keeps out only their own address, until all of them together tried too often.
        self.assertTrue(outside.pair(code, "x", "10.8.0.4"))
        code = outside.new_code()["code"]
        for number in range(outside.CODE_TRIES_ALL):
            self.assertTrue(outside.waiting())
            self.assertRaises(outside.OutsideError, outside.pair, "WRONG", "x", f"10.8.1.{number}")
        self.assertRaises(outside.OutsideError, outside.pair, code, "x", "10.8.0.4")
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
                filled = path.replace("{action}", "stop") if "agents" in path else path.replace("{action}", "install").replace("{what}", "off" if "workers" in path else "undo")
                for name in ("chat_id", "flow_id", "alias", "key", "runtime", "skill_id", "project_id", "variable_id", "worker_id", "provider", "name", "terminal_id", "device_id"):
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
        for path in ("/static/logo.svg", "/static/app/../../server.py", "/static/app/%2e%2e/%2e%2e/server.py", "//api/variables", "/api/chats/x/../../variables", "/mcp/browser/x",
                     "/static/app/%5c%5cevil%5cshare%5cx", "/static/app/C:/x", "/static/app//evil/share", "/static/app/.hidden"):
            self.assertIn((await phone.get(path)).status_code, {403, 404}, path)

    async def test_a_phone_can_only_undo_a_flow(self) -> None:
        phone = await self.pair()
        for what in ("rename", "copy", "remove", "restore"):
            self.assertEqual((await phone.post(f"/api/flows/build/{what}", json={"name": "x"}, headers={"origin": FAR})).status_code, 403, what)
        with mock.patch.object(agents, "change_flows", return_value=None) as change:
            got = await phone.post("/api/flows/build/undo", json={"version": 3}, headers={"origin": FAR})
        self.assertEqual((got.status_code, change.call_args.args[1:]), (200, ("build", 3)))

    async def test_what_a_phone_can_do_with_a_worker(self) -> None:
        phone, now = await self.pair(), time.time()
        for name in ("Mail", "Tests"):
            shifts.change(worker_book.save, worker_book.check({"name": name, "task": "x", "days": ["mon"], "times": ["08:00"]}, now, {}))
        shifts.change(worker_book.turn_on, "mail", now)
        self.assertEqual([one["on"] for one in (await phone.get("/api/workers")).json()["workers"]], [True, False])
        for path, body in (("", {"worker": {}}), ("/tests", {"worker": {}}), ("/tests/on", {}), ("/mail/drop", {}), ("/mail/remove", {}), ("/mail/restore", {}), ("/tests/start", {"draft": True}), ("/mail/note", {"text": "x"})):
            self.assertEqual((await phone.post(f"/api/workers{path}", json=body, headers={"origin": FAR})).status_code, 403, path)
        for path, body in (("at-login", {"on": True}), ("awake", {"shifts": "always"})):
            self.assertEqual((await phone.post(f"/api/{path}", json=body, headers={"origin": FAR})).status_code, 403, path)
            self.assertEqual((await phone.get(f"/api/{path}")).status_code, 403, path)
        with mock.patch.object(shifts.rota, "start_now", return_value=chats.create_chat("x", None)["id"]) as start:
            self.assertEqual((await phone.post("/api/workers/mail/start", json={}, headers={"origin": FAR})).status_code, 200)
        self.assertEqual(start.call_args.args, ("mail", False, None))
        self.assertEqual((await phone.post("/api/workers/mail/off", headers={"origin": FAR})).json()["workers"][0]["on"], False)

    async def test_nobody_can_shut_the_door(self) -> None:
        port, now = outside.status()["port"], asyncio.get_running_loop()
        now.set_exception_handler(lambda *_: None)  # asyncio reports each of these connections

        await asyncio.to_thread(reset, port)
        self.assertEqual(((await self.http.get("/")).status_code, outside.door.open), (401, True))
        # If it stops anyway, it says so and opens again at the same place.
        with mock.patch.object(outside, "_is_here", return_value=True):
            outside.door.server.taking.cancel()
            await self.until(lambda: not outside.door.open)
            await outside.door._open()
        self.assertEqual((outside.door.open, outside.status()["port"], (await self.client().get("/")).status_code), (True, port, 401))

    async def test_silent_and_too_many_connections_are_closed(self) -> None:
        phone = await self.pair()
        await outside.door._close()
        with mock.patch.object(outside, "FIRST_SECONDS", 0.5), mock.patch.object(outside, "MOST_ONE", 6):
            await outside.door._open()
            port = outside.status()["port"]
            silent = [await asyncio.open_connection("127.0.0.1", port) for _ in range(5)]
            silent[0][1].write(b"GET / HTTP/1.1\r\nHost: x")
            self.assertEqual((await phone.get("/api/chats")).status_code, 200)  # it takes the last place
            late, _ = await asyncio.open_connection("127.0.0.1", port)
            for reader in (late, *(one for one, _ in silent)):
                with contextlib.suppress(ConnectionError):
                    self.assertEqual(await asyncio.wait_for(reader.read(), 5), b"")
            self.assertEqual((await phone.get("/api/chats")).status_code, 200)
            await self.until(lambda: not outside.door.server.silent)

    async def test_what_belongs_to_this_computer_stays_there(self) -> None:
        phone = await self.pair()
        found = {"folders": [], "nearby": [str(self.tmp / "private")], "default": "", "projects": []}
        space = mock.Mock(chat=views.NEW_CHAT, who=browser.USER)
        shared = mock.Mock(spaces={(views.NEW_CHAT, browser.USER): space})
        with mock.patch.object(agents, "list_folders", return_value=found), mock.patch.object(server.app.state, "browser", shared, create=True), mock.patch.object(agents, "send_chat", return_value={"id": chats.create_chat("Hi", None)["id"]}):
            self.assertEqual((await phone.get("/api/folders")).json()["nearby"], [])
            self.assertEqual((await self.post("/api/chats", {"message": "Hi"}, phone)).status_code, 200)
            self.assertEqual(list(shared.spaces), [(views.NEW_CHAT, browser.USER)])
            async with httpx.AsyncClient(transport=httpx.ASGITransport(server.app), base_url="http://127.0.0.1:8765", headers={"cookie": f"{security.COOKIE}={security.token()}", "origin": "http://127.0.0.1:8765"}) as here:
                self.assertEqual(len((await here.get("/api/folders")).json()["nearby"]), 1)
                self.assertEqual((await here.post("/api/chats", json={"message": "Hi"})).status_code, 200)
            self.assertEqual(list(shared.spaces), [("1", browser.USER)])

    async def test_signing_out_ends_requests_and_clears_the_device(self) -> None:
        phone = await self.pair()
        begun = asyncio.Event()

        async def slowly() -> Any:
            yield b"part"
            begun.set()
            await asyncio.Event().wait()

        sending = asyncio.create_task(phone.post("/api/attachments", params={"name": "a.txt"}, content=slowly(), headers={"origin": FAR}))
        await asyncio.wait_for(begun.wait(), 5)
        await self.until(lambda: any(outside._busy.values()))
        self.assertIn("if (false) localStorage", (await self.http.get("/")).text)  # a device that is new here
        await asyncio.to_thread(outside.sign_out, outside.status()["devices"][0]["id"])
        await self.until(lambda: not any(outside._busy.values()))
        sending.cancel()
        self.assertEqual([path for path in attachments._waiting().rglob("*") if path.is_file()], [])  # nothing half-sent stays
        self.assertIn("if (true) localStorage", (await self.client(cookie=phone.headers["cookie"]).get("/")).text)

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
        self.assertEqual(chats.create_chat("Hi", None)["id"], "1")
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

    async def test_a_message_that_arrives_twice_counts_once(self) -> None:
        phone, chat = await self.pair(), chats.create_chat("Hi", None)["id"]
        sent: list[Any] = []

        def send(number: str | None, message: str, *_: Any, **__: Any) -> dict[str, Any]:
            if message == "refused":
                sent.append("refused")
                raise agents.AgentError("Not now.")
            time.sleep(0.1)  # the second one comes while the first is on its way
            sent.append((number, message))
            return chats.get_chat(number) if number else chats.create_chat(message, None)

        with mock.patch.object(agents, "send_chat", side_effect=send), mock.patch.object(agents, "answer_job", side_effect=lambda *call: sent.append(call[2])):
            both = await asyncio.gather(*[self.post("/api/chats", {"message": "New", "key": "a-1"}, phone) for _ in range(2)])
            self.assertEqual({reply.json()["chat"]["id"] for reply in both}, {"2"})
            for _ in range(2):
                self.assertEqual((await self.post(f"/api/chats/{chat}/send", {"message": "More", "key": "a-2"}, phone)).json()["chat"]["id"], chat)
                self.assertEqual((await self.post(f"/api/chats/{chat}/agents/tester/answer", {"text": "Yes", "asked": 3, "key": "a-3"}, phone)).status_code, 200)
            self.assertEqual(sent, [(None, "New"), (chat, "More"), "Yes"])
            # Refused is not sent, so it can be tried again. Without a key, or with another one, each counts.
            for body in ({"message": "refused", "key": "a-4"}, {"message": "refused", "key": "a-4"}, {"message": "More"}, {"message": "More"}, {"message": "More", "key": "a-5"}):
                await self.post(f"/api/chats/{chat}/send", body, phone)
            self.assertEqual(sent[3:], ["refused", "refused", *[(chat, "More")] * 3])
            self.assertEqual((await self.post(f"/api/chats/{chat}/send", {"message": "More", "key": "../x"}, phone)).status_code, 422)
        with mock.patch.object(once, "MOST", 2):
            for number in range(4):
                once.once(f"b-{number}", lambda: "x")
        self.assertEqual(list(once._load()), ["b-2", "b-3"])

    async def test_what_the_agents_are_told_stays_here(self) -> None:
        phone = await self.pair()
        seen = (await phone.get("/api/presets")).json()
        self.assertTrue(seen["presets"])
        self.assertTrue(any(item["instructions"] for item in server.get_presets(mock.Mock(scope={}))["presets"]))
        self.assertEqual(({item["instructions"] for item in seen["presets"]}, seen["removed"]), ({""}, []))

    async def test_notifications_for_a_device(self) -> None:
        phone, tablet = await self.pair(), await self.pair("Tablet")
        ids = {item["name"]: item["id"] for item in outside.status()["devices"]}
        news = notices.Notices()
        with mock.patch.object(notices, "notices", news), mock.patch.object(push, "send") as send:
            self.assertEqual((await phone.get("/api/push")).json(), {"key": push.public_key(), "on": False})
            self.assertEqual((await self.post("/api/push", {"endpoint": "https://127.0.0.1/x"}, phone)).status_code, 400)
            self.assertEqual((await self.post("/api/push/test", client=phone)).status_code, 400)
            self.assertTrue((await self.post("/api/push", {"endpoint": SERVICE}, phone)).json()["on"])
            self.assertEqual(outside.wanted(), {ids["Phone"]: SERVICE})
            self.assertFalse((await tablet.get("/api/push")).json()["on"])
            self.assertNotIn(SERVICE, json.dumps(outside.status()))  # whoever has it can wake the phone
            self.assertEqual((await self.post("/api/push/test", client=phone)).status_code, 200)
            send.assert_called_once_with(SERVICE, "https://some-name.duckdns.org")
            self.assertEqual((await tablet.get("/api/news")).json()["items"], [])
            self.assertIn("Notifications work", (await phone.get("/api/news")).json()["items"][0]["text"])
            self.assertFalse((await self.post("/api/push/off", client=phone)).json()["on"])
            await self.post("/api/push", {"endpoint": SERVICE}, phone)
            await asyncio.to_thread(outside.sign_out, ids["Phone"])
            self.assertEqual(outside.wanted(), {})
        # On the computer itself there is nothing to ask for.
        async with httpx.AsyncClient(transport=httpx.ASGITransport(server.app), base_url="http://127.0.0.1:8765", headers={"cookie": f"{security.COOKIE}={security.token()}"}) as here:
            self.assertEqual((await here.get("/api/news")).status_code, 400)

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


def reset(port: int) -> None:
    """Connections that are gone the moment they are made."""
    for _ in range(150):
        with socket.socket() as one:
            one.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if os.name == "nt" else "ii", 1, 0))
            one.connect(("127.0.0.1", port))


async def connect(base: str, origin: str, cookie: str, path: str = "/api/voice/listen") -> Any:
    return await websockets.connect(f"ws{base.removeprefix('http')}{path}", origin=origin, additional_headers={"Cookie": cookie}, proxy=None)


SERVICE = "https://web.push.apple.com/some-long-address"


class PushTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        for patch in (mock.patch.object(push, "KEY", Path(tmp.name) / "push.pem"), mock.patch.object(push, "_made", {})):
            patch.start()
            self.addCleanup(patch.stop)

    def test_an_empty_signed_message(self) -> None:
        with mock.patch.object(push._web, "open") as web:
            push.send(SERVICE, "https://some-name.duckdns.org")
        request = web.call_args.args[0]
        self.assertEqual((request.full_url, request.get_method(), request.data), (SERVICE, "POST", b""))
        head = {name.lower(): value for name, value in request.header_items()}
        self.assertEqual((head["ttl"], head["urgency"], head["content-length"]), ("86400", "high", "0"))
        decode = lambda text: base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))  # noqa: E731
        token, key = head["authorization"].removeprefix("vapid t=").split(", k=")
        self.assertEqual(key, push.public_key())
        first, second, signature = token.split(".")
        raw, public = decode(signature), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), decode(key))
        public.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")), f"{first}.{second}".encode(), ec.ECDSA(hashes.SHA256()))
        claims = json.loads(decode(second))
        self.assertEqual((claims["aud"], claims["sub"]), ("https://web.push.apple.com", "https://some-name.duckdns.org"))
        self.assertLess(claims["exp"] - datetime.now(timezone.utc).timestamp(), 24 * 60 * 60)
        # Used again for a while: Apple refuses senders that sign each message anew.
        self.assertEqual(push._signed(SERVICE, "https://some-name.duckdns.org"), token)
        with mock.patch.object(push.time, "time", return_value=claims["exp"] - 60):
            self.assertNotEqual(push._signed(SERVICE, "https://some-name.duckdns.org"), token)

    def test_only_to_the_services_of_browsers(self) -> None:
        for good in (SERVICE, "https://fcm.googleapis.com/fcm/send/x", "https://updates.push.services.mozilla.com/wpush/v2/x", "https://wns2-by3p.notify.windows.com/w/?token=x"):
            self.assertEqual(push.check(good), good)
        for bad in ("http://web.push.apple.com/x", "https://127.0.0.1/x", "https://evil.example/web.push.apple.com", "https://web.push.apple.com.evil.example/x", "https://evilfcm.googleapis.com/x", "https://a@web.push.apple.com/x",
                    "https://web.push.apple.com:8443/x", "https://web.push.apple.com/a b", "https://web.push.apple.com/\n", "https://[x/", "", SERVICE + "x" * 2000):
            self.assertRaises(push.PushError, push.check, bad)
        self.assertIsNone(push._Stay().redirect_request(None, None, 302, "", {}, "http://127.0.0.1/"))

    def test_what_the_service_answers(self) -> None:
        for code, kind in ((410, push.Gone), (404, push.Gone), (403, push.PushError), (429, push.PushError)):
            error = push.urllib.error.HTTPError(SERVICE, code, "", {}, mock.Mock(read=lambda *_: b'{"reason":"BadJwtToken"}'))  # type: ignore[arg-type]
            with mock.patch.object(push._web, "open", side_effect=error), self.assertRaises(kind) as caught:
                push.send(SERVICE, "https://x.example")
            self.assertEqual("BadJwtToken" in str(caught.exception), kind is push.PushError)


def row(**more: Any) -> dict[str, Any]:
    return {"id": "1", "title": "Shop", "archived": False, "count": 5, "unread": 1, "last_kind": "reply", "last_who": "master", "last_text": "**Done** it", "last_outcome": None, "question": None, "working": None, "jobs": [], **more}


class NoticeTests(unittest.TestCase):
    def test_what_is_worth_telling(self) -> None:
        asks = {"who": "tester", "state": "asking", "text": "Which *one*?", "asked": 4}
        for chat, expected in (
            (row(), {"done:5": (False, "Done it")}),
            (row(unread=0), {}),
            (row(archived=True), {}),
            (row(imported_count=5), {}),
            (row(working={"all": [{"who": "master"}]}), {}),
            (row(last_kind="ask", question={"text": "Sign out?"}), {"ask:5": (True, "Master asks: Sign out?")}),
            (row(last_kind="stopped", last_outcome="failed", last_text="No network"), {"fail:5": (True, "Failed: No network")}),
            (row(last_kind="stopped", last_outcome="stopped"), {}),
            (row(jobs=[asks]), {"ask:4": (True, "Tester asks: Which one?")}),
            (row(jobs=[asks], working={"all": [{"who": "coder"}]}), {"ask:4": (True, "Tester asks: Which one?")}),
            (row(jobs=[asks], unread=0), {}),
            (row(jobs=[{"who": "tester", "state": "failed"}]), {"held:5": (True, "The work stopped, and you decide how it goes on.")}),
        ):
            self.assertEqual(notices.things(chat), expected, chat)
        self.assertEqual(list(notices.things(row(unread=0, jobs=[{"who": "master", "state": "sign", "provider": "codex"}]))), ["sign:codex"])
        self.assertEqual(list(notices.things(row(unread=0, working={"all": [{"who": "tester", "silent": 700}]}))), ["silent:tester"])
        self.assertEqual(len(notices.things(row(last_text="word " * 100))["done:5"][1]), notices.LONGEST)

    def test_only_what_nobody_has_seen(self) -> None:
        told, chats_, clock = [], [row(id="old")], [1000.0]
        devices, answer = {"phone": SERVICE}, [None]

        def send(endpoint: str, _contact: str) -> None:
            told.append(endpoint)
            if answer[0]:
                raise answer[0]

        news = notices.Notices()
        with mock.patch.object(agents, "list_chats", side_effect=lambda: chats_), mock.patch.object(outside, "wanted", side_effect=lambda: devices), mock.patch.object(outside, "contact", return_value="https://x.example"), \
                mock.patch.object(shifts, "news", return_value=[]), mock.patch.object(outside, "want", side_effect=lambda id, _: devices.pop(id)), mock.patch.object(push, "send", side_effect=send), mock.patch.object(notices.time, "monotonic", side_effect=lambda: clock[0]):

            def after(seconds: float) -> int:
                clock[0] += seconds
                news.round()
                return len(told)

            self.assertEqual((after(0), after(60)), (0, 0))  # it was there before
            # Somebody is looking at the chat, so it is read at once.
            chats_.append(row(id="new"))
            after(3)
            chats_[1]["unread"] = 0
            self.assertEqual((after(3), after(60)), (0, 0))
            # Nobody is. It is told once, and still there when the device asks.
            chats_[1].update(unread=1, count=6, last_kind="ask", question={"text": "Which?"})
            self.assertEqual((after(3), after(3), after(6), after(60)), (0, 0, 1, 1))
            got = news.news("phone")
            self.assertEqual(([(item["chat"], item["text"]) for item in got["items"]], got["count"]), ([("new", "Master asks: Which?")], 1))
            self.assertEqual(news.news("phone")["items"], [])
            # The same question isn't told again because of another message.
            chats_[1]["unread"] = 0
            after(3)
            chats_[1]["unread"] = 2
            self.assertEqual((after(3), after(60)), (1, 1))
            # Answered on the computer before the phone asked.
            chats_[1].update(count=8, last_kind="reply", question=None)
            after(3)
            self.assertEqual(after(9), 2)
            chats_[1]["unread"] = 0
            self.assertEqual(news.news("phone"), {"items": [], "count": 0})
            # The service can't be reached: tried again, but not all the time.
            answer[0] = push.PushError("no")
            chats_[1].update(count=9, unread=1)
            after(3)
            with self.assertLogs(notices.log, logging.WARNING):
                self.assertEqual((after(9), after(3), after(30)), (3, 3, 3))
                answer[0] = None
                self.assertEqual((after(30), after(60)), (4, 4))
            self.assertEqual(len(news.news("phone")["items"]), 1)
            # The device doesn't want it any more.
            answer[0] = push.Gone("gone")
            chats_[1]["count"] = 10
            after(3)
            after(9)
            self.assertEqual((devices, after(60)), ({}, 5))


    def test_what_happened_to_a_worker(self) -> None:
        said = lambda key, **more: {"worker": "mail", "key": key, "title": "Mail", "text": key, "needed": False, "chat": "", "new": True, **more}  # noqa: E731
        told, found, clock = [], [said("failed:1", needed=True, new=False), said("missed:x")], [1000.0]
        news = notices.Notices()
        with mock.patch.object(agents, "list_chats", return_value=[row(id="mail", last_kind="ask")]), mock.patch.object(outside, "wanted", return_value={"phone": SERVICE}), mock.patch.object(outside, "contact", return_value="https://x.example"), \
                mock.patch.object(shifts, "news", side_effect=lambda: found), mock.patch.object(push, "send", side_effect=lambda *_: told.append(1)), mock.patch.object(notices.time, "monotonic", side_effect=lambda: clock[0]):

            def after(seconds: float) -> int:
                clock[0] += seconds
                news.round()
                return len(told)

            # A shift that was missed while the computer was off is noted in the moment stationcrew starts, and told. What is older isn't.
            self.assertEqual((after(0), after(3), after(9)), (0, 0, 1))
            got = news.news("phone")
            self.assertEqual([(item["worker"], item["chat"], item["text"]) for item in got["items"]], [("mail", "", "missed:x")])
            self.assertEqual(got["count"], 2)  # the chat's question, and the worker that was switched off. They only have the same id.
            found.append(said("busy:y", chat="7"))
            after(3)
            found[1]["new"] = False
            self.assertEqual((after(9), after(60)), (2, 2))
            self.assertEqual([item["chat"] for item in news.news("phone")["items"]], ["7"])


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

    async def test_connections_that_never_speak(self) -> None:
        await self.door.connect(server.app, "some-name", "token")
        port = outside.status()["port"]
        asyncio.get_running_loop().set_exception_handler(lambda *_: None)
        await asyncio.to_thread(reset, port)
        self.assertEqual(await self.ask(), 401)
        with mock.patch.object(outside, "FIRST_SECONDS", 0.3):
            silent = [await asyncio.open_connection("127.0.0.1", port) for _ in range(3)]
            silent[1][1].write(b"GET / HTTP/1.1\r\n\r\n")  # not https
            silent[2][1].write(b"\x16\x03\x01")  # the start of it
            for reader, _ in silent:
                with contextlib.suppress(ConnectionError):
                    await asyncio.wait_for(reader.read(), 5)
        await self.until(lambda: not self.door.server.silent and all(one.fileno() == -1 for _, one in self.door.server.opened))
        self.assertEqual(await self.ask(), 401)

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

        with mock.patch.object(outside, "_load", return_value={"on": True, "name": "some-name", "ip": "10.8.0.7", "port": 8766}) as saved, mock.patch.object(outside, "_powershell", side_effect=run):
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
            # Once nothing uses it, it can go.
            self.assertFalse(outside.close_firewall()["left"])
            self.assertFalse(any("RunAs" in script for script in ran))
            for unused in ({"on": False, "name": "some-name"}, {"on": True, "name": ""}):
                saved.return_value = {"ip": "10.8.0.7", "port": 8766, **unused}
                said[0] = "10.8.0.7 8766 True Allow"
                self.assertTrue(outside.firewall()["left"])
                self.assertRaisesRegex(outside.OutsideError, "didn't remove", outside.close_firewall)
                self.assertEqual(base64.b64decode(next(script for script in ran if "RunAs" in script).split("'")[-2]).decode("utf-16-le"), f"Remove-NetFirewallRule -Name {outside.RULE}")
                said[0] = ""
                self.assertFalse(outside.firewall()["left"])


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
        # The computer that runs the tests may have a rule of its own.
        no_rule = mock.patch.object(outside, "_powershell", return_value=mock.Mock(stdout=""))
        for patch in (mock.patch.object(outside, "_code", {}), mock.patch.object(outside, "_seen", {}), mock.patch.object(outside, "_live", {}), mock.patch.object(outside, "_busy", {}), mock.patch.object(outside, "door", outside.Door()), mock.patch.object(browser, "PORT", -1), no_rule):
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

    async def test_a_rule_that_is_left_over(self) -> None:
        left = {"needed": False, "there": False, "left": True, "command": "x"}
        with mock.patch.object(outside, "firewall", return_value=left), mock.patch.object(outside, "close_firewall", side_effect=[outside.OutsideError("Windows didn't."), {**left, "left": False}]):
            await self.manage("Settings", "Devices")
            await self.press("Remove rule")
            await self.until("document.body.innerText.includes('Windows didn')")
            await self.press("Remove rule")
            await self.until("document.body.innerText.includes('Rule removed') && !document.querySelector('.manage').innerText.includes('Windows Firewall')")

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
            # Asleep, the computer could not be reached.
            await self.press("Keep it awake")
            await self.until(f"{manage}.includes('stays awake while this is on') && !{manage}.includes('Keep it awake')")
            self.assertEqual(agents.load_config()["awake"], "devices")
            await self.press("Use another name")
            await self.press("Use another name", "dialog")
            await self.until(f"{manage}.includes('Connect it to your network')")
        await self.manage("Settings", "Agents")
        await self.until("document.querySelector('.manage select')?.value === 'devices'")
        await self.js("(() => { const pick = document.querySelector('.manage select'); pick.value = 'never'; pick.dispatchEvent(new Event('change')); })()")
        await self.wait_for(lambda: agents.load_config()["awake"] == "never")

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
        await on_phone("document.querySelector('#problem').textContent.startsWith('That code is wrong')")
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
        await self.wait_for(lambda: ("2", "From my phone") in self.sent)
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

    async def phone(self, width: int = 390, height: int = 844) -> Any:
        """A paired phone with stationcrew open. It gets do(code), until(code), size(width, height) and cut(work)."""
        await outside.door.turn(server.app, True)
        address, cdp = f"http://127.0.0.1:{outside.status()['port']}", self.browser.cdp
        self.pretend(address)
        phone = await self.browser.new_page(await self.browser.space("2", "phone"))

        async def do(code: str) -> Any:
            return await self.browser._evaluate(phone, code)

        async def until(code: str, seconds: float = 10) -> None:
            end = time.monotonic() + seconds
            while not await do(f"!!({code})"):
                if time.monotonic() > end:
                    self.fail(f"never true on the phone: {code}\n{await do('document.body.innerText')}\n{list(phone.console)[-5:]}")
                await asyncio.sleep(0.05)

        async def size(width: int, height: int) -> None:
            await cdp.send("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 2, "mobile": True}, phone.session)
            sides = {"top": 0, "bottom": 21, "left": 47, "right": 47} if width > height else {"top": 47, "bottom": 34, "left": 0, "right": 0}
            await cdp.send("Emulation.setSafeAreaInsetsOverride", {"insets": {**sides, **{f"{side}Max": size for side, size in sides.items()}}}, phone.session)
            await until(f"screen.width === {width} && (innerWidth === {width} || !document.querySelector('meta[name=viewport]'))")

        phone.do, phone.until, phone.size, phone.address = do, until, size, address
        await cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True}, phone.session)
        await size(width, height)
        await self.browser.navigate(phone, f"{address}/#pair={outside.new_code()['code'].replace(' ', '')}")
        await until("document.querySelector('#code').value")
        await do("document.querySelector('button').click()")
        await until("document.querySelectorAll('.cr').length === 4")
        return phone

    async def write_on(self, phone: Any, text: str) -> None:
        await phone.do(f"(() => {{ const box = document.querySelector('.comp textarea'); box.value = {json.dumps(text)}; box.dispatchEvent(new Event('input')); document.querySelector('.go').click(); }})()")

    async def test_the_phone_page_stays_inside_the_edges(self) -> None:
        long = "https://example.com/" + "averylongpathwithoutanybreak" * 6
        self.write("1", [("user", "you", "w" * 200), ("reply", "master", f"`src/{'verylongname' * 8}.ts` {long}\n\n| Name | What it does | Where | Notes |\n|---|---|---|---|\n| one | something quite long | src/app/one.ts | - |\n\n```ts\n{'const answer = 1; ' * 12}\n```")])
        self.write("2", [("user", "you", "Go"), ("ask", "master", "Which one?", {"question": "Which " + "option" * 20, "options": ["A long first option with many words so that it has to wrap somewhere", "No"]})])
        phone = await self.phone()
        # The chats come first, and above them those that wait for the user. The keyboard stays closed.
        self.assertEqual(await phone.do("document.querySelector('.grp').innerText.trim()"), "Needs you")
        self.assertTrue(await phone.do("document.querySelector('.cr').innerText.includes('Master: ')"))
        self.assertEqual(await phone.do("[document.querySelector('.chats').offsetWidth, document.activeElement.matches('input, textarea')]"), [390, False])
        # Everything that can be pressed, typed in or read is clear of the edges, and nothing makes the page wider.
        outside_of = """(() => { const [up, right, low, left] = ["up", "rt", "low", "lt"].map((side) => { const probe = document.body.appendChild(document.createElement("i")); probe.style.cssText = `position:fixed;height:var(--${side})`; const size = probe.offsetHeight; probe.remove(); return size; });
            if (!up && !left) return "no safe area";
            return [...document.querySelectorAll("button, a, input, textarea, h1, .me, .md, .card, .comp form")].filter((e) => e.checkVisibility() && !e.closest(".sr, [inert]") && !(e.closest(".scroll, .log, .needs") && !e.matches(".card"))).map((e) => [e, e.getBoundingClientRect()])
              .filter(([e, box]) => box.width && (box.left < left - 0.5 || box.right > innerWidth - right + 0.5 || (!e.closest(".log") && (box.top < up - 0.5 || box.bottom > innerHeight - low + 0.5)))).map(([e, box]) => `${e.tagName} ${e.className} ${JSON.stringify(box)}`).concat(document.documentElement.scrollWidth > innerWidth ? ["too wide"] : [], document.querySelector(".top").offsetHeight > up + 60 ? ["more than one row"] : [],
              [...document.querySelectorAll("input:not([type=file]), textarea")].filter((e) => parseFloat(getComputedStyle(e).fontSize) < 16).map((e) => `an iPhone zooms in on ${e.className}`)).join("\\n"); })()"""
        for width, height in ((320, 568), (430, 932), (844, 390)):
            await phone.size(width, height)
            for go, there in (("location.hash = '#/new'", "document.querySelector('.start').checkVisibility()"), ("location.hash = '#/chat/1'", "document.querySelector('.md')"), ("location.hash = '#/chat/2'", "document.querySelector('.log .card')"),
                              ("document.querySelector('.att').click()", "document.querySelector('.needs')"), ("(document.querySelector('.att').click(), document.querySelector('[aria-controls=chats]').click())", "document.querySelector('.chats').checkVisibility()")):
                await phone.do(go)
                await phone.until(there)
                self.assertEqual(await phone.do(outside_of), "", (width, go))
        await phone.size(390, 844)
        # The project can be picked where a chat begins.
        await phone.do("location.hash = '#/new'")
        await phone.until("document.querySelector('.which').checkVisibility()")
        await phone.do("document.querySelector('.which').click()")
        await phone.until("document.querySelectorAll('[role=menu] [role=menuitemradio]').length > 1")
        await phone.do("[...document.querySelectorAll('[role=menu] button')].find(e => e.innerText.trim() === 'docs').click()")
        await phone.until("document.querySelector('.start h1').innerText.includes('docs')")
        # With the keyboard open, the page takes what is left.
        await self.browser.cdp.send("Runtime.evaluate", {"expression": "Object.defineProperty(visualViewport, 'height', { value: 500, configurable: true }); Object.defineProperty(visualViewport, 'offsetTop', { value: 60, configurable: true }); visualViewport.dispatchEvent(new Event('resize'))"}, phone.session)
        self.assertEqual(await phone.do("(() => { const box = document.body.getBoundingClientRect(), form = document.querySelector('.comp form').getBoundingClientRect(); return [box.top, box.bottom, form.bottom > 530 && form.bottom <= 560]; })()"), [60, 560, True])
        await self.browser.cdp.send("Runtime.evaluate", {"expression": "delete visualViewport.height; delete visualViewport.offsetTop; visualViewport.dispatchEvent(new Event('resize'))"}, phone.session)
        self.assertEqual(await phone.do("document.body.getBoundingClientRect().bottom"), 844)

    async def test_an_iphone_that_leaves_the_page_moved(self) -> None:
        """Since iOS 26 the page can stay moved up after the keyboard has closed: the top bar under the clock, a gap at the bottom."""
        phone = await self.phone()
        await phone.do("location.hash = '#/chat/1'")
        await phone.until("document.querySelector('.comp form')?.checkVisibility()")

        async def pretend(height: str, top: str, event: str = "visualViewport.dispatchEvent(new Event('resize'))") -> None:
            code = f"for (const [name, value] of [['height', {height}], ['offsetTop', {top}]]) Object.defineProperty(visualViewport, name, {{ get: () => value, configurable: true }}); {event}"
            await self.browser.cdp.send("Runtime.evaluate", {"expression": code}, phone.session)

        place = "(() => { const box = document.body.getBoundingClientRect(); return [box.top, box.bottom]; })()"
        rest = await phone.do(place)
        self.assertEqual(rest, [0, 844])
        await pretend("500", "60")
        self.assertEqual(await phone.do(place), [60, 560])
        # The keyboard is gone, and what the user sees still begins 54 further down.
        await pretend("844", "54")
        self.assertEqual(await phone.do(place), [54, 898])
        self.assertEqual(await phone.do("getComputedStyle(document.documentElement).getPropertyValue('--low').trim() !== '0px'"), True)
        # Later it is put back without telling. Leaving a field or coming back to the app looks again.
        await pretend("844", "0", "dispatchEvent(new Event('focusout'))")
        await phone.until(f"String({place}) === '0,844'")
        # Or it is the page itself that was scrolled.
        await self.browser.cdp.send("Runtime.evaluate", {"expression": "document.documentElement.style.height = '900px'; document.documentElement.style.overflow = 'visible'; document.body.style.overflow = 'visible'; scrollTo(0, 50)"}, phone.session)
        await phone.until("scrollY === 0")

    async def test_what_an_installed_page_has_at_its_top(self) -> None:
        """iOS blurs the top of an installed page, unless something fixed, as wide as the page and in one color is there."""
        phone = await self.phone()
        strip = "(() => { const e = document.querySelector('.edge'), box = e.getBoundingClientRect(), style = getComputedStyle(e); return [style.display, style.position, box.top, box.width, box.height, style.backgroundColor === getComputedStyle(document.querySelector('.top')).backgroundColor, style.opacity, style.pointerEvents]; })()"
        self.assertEqual((await phone.do(strip))[0], "none")
        # A browser can't be told that it is installed, so the rules for that count here without it.
        rules = "[...document.styleSheets].filter(e => e.href.includes('app.css')).flatMap(e => [...e.cssRules]).filter(e => e.media?.mediaText.includes('display-mode: standalone'))"
        self.assertEqual(await phone.do(f"{rules}.map(e => {{ e.media.mediaText = '(pointer: coarse)'; }}).length"), 2)
        for width, height, up in ((390, 844, 47), (844, 390, 0)):
            await phone.size(width, height)
            self.assertEqual(await phone.do(strip), ["block", "fixed", 0, width, up, True, "1", "none"], width)
            # It covers only the clock, no button.
            self.assertEqual(await phone.do(f"[...document.querySelectorAll('.top button')].filter(e => e.checkVisibility() && e.getBoundingClientRect().top < {up}).length"), 0)

    async def test_the_flow_on_the_phone(self) -> None:
        self.working.pop("1")
        self.flow()
        phone = await self.phone(320, 640)
        await phone.do("location.hash = '#/chat/1'")
        await phone.until("document.querySelector('.log')?.childElementCount")
        await phone.do("document.querySelector('.tooling button[aria-label=Flow]').click()")
        await phone.until("document.querySelectorAll('.flow .step').length === 8")
        await phone.do("document.querySelectorAll('.did-head')[2].click()")
        for width, height in ((320, 640), (390, 844), (844, 390)):
            await phone.size(width, height)
            self.assertEqual(await phone.do("[...document.querySelectorAll('.flowing *')].filter(e => e.checkVisibility() && (e.getBoundingClientRect().right > innerWidth + 1 || e.getBoundingClientRect().left < 0)).length"), 0, width)
            self.assertGreaterEqual(await phone.do("Math.min(...[...document.querySelectorAll('.did-head, .in-out .tb')].filter(e => e.checkVisibility()).map(e => e.getBoundingClientRect().height))"), 40)
        # From there it goes on to everything the agent did.
        await phone.do("document.querySelector('.in-out:not([hidden]) button').click()")
        await phone.until("document.querySelector('.tab[aria-selected=true]')?.innerText.includes('Tester')")

    async def test_messages_wait_for_the_computer(self) -> None:
        phone = await self.phone()
        await phone.until("navigator.serviceWorker.controller")
        await phone.do("location.hash = '#/chat/3'")
        await phone.until("document.querySelector('.log').childElementCount")
        await outside.door._close()
        for text in ("First", "Second", "Third"):
            await self.write_on(phone, text)
            await phone.until(f"[...document.querySelectorAll('.outs .me')].some(e => e.innerText === '{text}') && !document.querySelector('.comp textarea').value")
        # The chat can still be read, and the page says since when.
        await phone.until("/hasn’t answered since \\d/.test(document.querySelector('#notice').innerText)")
        self.assertTrue(await phone.do("!document.querySelector('dialog') && !!document.querySelector('.log').childElementCount"))
        await phone.do("[...document.querySelectorAll('.outs li')][1].querySelector('button').click()")
        await phone.until("document.querySelector('.comp textarea').value === 'Second' && document.querySelectorAll('.outs li').length === 2")
        await phone.do("location.hash = '#/new'")
        await phone.until("document.querySelector('.outs').hidden")
        await self.write_on(phone, "A new one")
        await phone.until("document.querySelector('.outs .me')?.innerText === 'A new one'")
        # The phone closes the app. Without the computer it still opens, and knows what waits.
        await self.browser.cdp.send("Page.reload", {}, phone.session)
        await phone.until("document.querySelector('dialog.down')?.innerText.includes('3 messages wait here')")
        self.assertRegex(await phone.do("document.querySelector('dialog.down').innerText"), r"Your computer can’t be reached\s+Last reached: \d")
        self.assertNotIn("terminal", await phone.do("document.querySelector('dialog.down').innerText"))
        self.assertEqual(self.sent, [])
        await outside.door._open()
        await phone.do("document.querySelector('dialog.down .pri').click()")
        await self.wait_for(lambda: len(self.sent) == 3)
        self.assertEqual(self.sent, [("3", "First"), ("3", "Third"), (None, "A new one")])
        await phone.until("location.hash.startsWith('#/chat/') && [...document.querySelectorAll('.log .me')].some(e => e.innerText.includes('A new one')) && document.querySelector('.outs').hidden && document.querySelector('#notice').hidden")
        self.assertEqual(await phone.do("localStorage.getItem('stationcrew.outbox')"), "[]")

    async def test_a_lost_answer_sends_nothing_twice(self) -> None:
        phone = await self.phone()
        await phone.do("location.hash = '#/chat/2'")
        await phone.until("document.querySelector('.log .card')")
        # It arrives, and the connection ends before the phone hears of it.
        await self.browser.cdp.send("Runtime.evaluate", {"expression": "{ const real = fetch; let left = 1; window.fetch = async (url, options) => { const answer = await real(url, options); if (String(url).endsWith('/send') && left-- > 0) throw new TypeError('gone'); return answer; }; }"}, phone.session)
        await self.write_on(phone, "Only once")
        await self.wait_for(lambda: self.sent)
        await phone.until("document.querySelector('.outs').hidden && [...document.querySelectorAll('.log .me, .log .said')].some(e => e.innerText.includes('Only once'))")
        self.assertEqual(self.sent, [("2", "Only once")])
        # What the computer refuses goes back to the message box.
        await outside.door._close()
        await self.write_on(phone, "Not this")
        await phone.until("document.querySelector('.outs .me')")
        self.send_error = "The disk is full."
        await outside.door._open()
        await phone.until("document.querySelector('#notice').innerText.includes('The disk is full.') && document.querySelector('.comp textarea').value === 'Not this' && document.querySelector('.outs').hidden")

    async def signal(self, phone: Any, address: str, known: dict[str, str]) -> list[list[str]]:
        """Wake the page's worker, and return the title and text of every notification that is shown."""
        cdp = self.browser.cdp
        if not known:
            before = cdp.on_event

            def look(session: str | None, method: str, params: dict[str, Any]) -> None:
                if method == "ServiceWorker.workerRegistrationUpdated":
                    known.update({"id": item["registrationId"] for item in params["registrations"] if item["scopeURL"] == f"{address}/"})
                before(session, method, params)

            with mock.patch.object(cdp, "on_event", look):
                await cdp.send("ServiceWorker.enable", {}, phone.session)
                await self.wait_for(lambda: "id" in known)

        async def shown(code: str) -> Any:
            got = await cdp.send("Runtime.evaluate", {"expression": f"navigator.serviceWorker.ready.then(r => r.getNotifications()).then(all => {code})", "awaitPromise": True, "returnByValue": True}, phone.session)
            return got["result"].get("value")

        await shown("{ all.forEach(n => n.close()); }")
        await cdp.send("ServiceWorker.deliverPushMessage", {"origin": address, "registrationId": known["id"], "data": ""}, phone.session)
        for _ in range(100):
            if found := await shown("all.map(n => [n.title, n.body])"):
                return found
            await asyncio.sleep(0.05)
        self.fail("no notification was shown")

    async def test_notifications_on_the_phone(self) -> None:
        """Everything but the way through Google or Apple."""
        await outside.door.turn(server.app, True)
        address = f"http://127.0.0.1:{outside.status()['port']}"
        self.pretend(address)
        phone = await self.browser.new_page(await self.browser.space("2", "phone"))
        cdp = self.browser.cdp

        async def on_phone(code: str) -> Any:
            return await self.browser._evaluate(phone, code)

        async def until(code: str) -> None:
            for _ in range(200):
                if await on_phone(f"!!({code})"):
                    return
                await asyncio.sleep(0.05)
            self.fail(f"never true on the phone: {code}\n{await on_phone('document.body.innerText')}")

        # The browser's own service isn't asked for an address here.
        fake = f"""window.kept = null;
            const found = {{ endpoint: "{SERVICE}", unsubscribe: async () => {{ window.kept = null; return true; }} }};
            PushManager.prototype.getSubscription = async () => window.kept;
            PushManager.prototype.subscribe = async (options) => {{ if (options.applicationServerKey.length !== 65 || !options.userVisibleOnly) throw new Error("wrong key"); return window.kept = found; }};
            Notification.requestPermission = async () => "granted";"""
        await cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": fake}, phone.session)
        await self.browser.navigate(phone, f"{address}/#pair={outside.new_code()['code'].replace(' ', '')}")
        await until("document.querySelector('#code').value")
        await on_phone("document.querySelector('button').click()")
        await until("document.querySelectorAll('.cr').length === 4 && document.querySelector('.bell.off').innerText === 'Notifications are off'")
        await on_phone("document.querySelector('.bell').click()")
        await until("document.querySelector('dialog').innerText.includes('empty signal')")
        buttons = "[...document.querySelectorAll('dialog button')].map(e => [e.innerText, Math.round(e.getBoundingClientRect().top), Math.round(e.getBoundingClientRect().height)])"
        texts, tops, heights = zip(*await on_phone(buttons))
        self.assertEqual((texts, len(set(tops)), len(set(heights))), (("Close", "Turn on"), 1, 1))
        await on_phone("[...document.querySelectorAll('dialog button')].find(e => e.innerText === 'Turn on').click()")
        await until("document.querySelector('dialog').innerText.includes('You are told') && !document.querySelector('.bell.off')")
        self.assertEqual(list(outside.wanted().values()), [SERVICE])
        texts, tops, heights = zip(*await on_phone(buttons))
        self.assertEqual((texts, len(set(tops)), len(set(heights))), (("Turn off", "Send a test", "Close"), 1, 1))
        with mock.patch.object(push, "send") as send:
            await on_phone("[...document.querySelectorAll('dialog button')].find(e => e.innerText === 'Send a test').click()")
            await self.wait_for(lambda: send.called)
        # What the browser does when the signal arrives.
        workers: dict[str, str] = {}
        await cdp.send("Browser.grantPermissions", {"permissions": ["notifications"], "origin": address, **({"browserContextId": phone.context} if getattr(phone, "context", None) else {})})
        for text, title, body in (("Which one?", "Shop", "Tester asks: Which one?"), (None, "stationcrew", "Nothing waits for you any more.")):
            news = {"items": [{"chat": "2", "title": "Shop", "text": f"Tester asks: {text}", "needed": True}] if text else [], "count": 1 if text else 0}
            with mock.patch.object(notices.notices, "news", return_value=news):
                shown = await self.signal(phone, address, workers)
            self.assertIn([title, body], shown)
        items = [{"chat": "", "worker": "mail", "title": "Mail", "text": "Missed.", "needed": False}, {"chat": "", "worker": "post", "title": "Post", "text": "Missed, too.", "needed": False}, {"chat": "2", "worker": "post", "title": "Post", "text": "Waits.", "needed": False}]
        with mock.patch.object(notices.notices, "news", return_value={"items": items, "count": 0}):
            self.assertEqual(sorted(await self.signal(phone, address, workers)), [["Mail", "Missed."], ["Post", "Missed, too."], ["Post", "Waits."]])
        with mock.patch.object(notices.notices, "news", side_effect=HTTPException(503)):
            self.assertIn("turn on WireGuard", json.dumps(await self.signal(phone, address, workers)))
        await on_phone("[...document.querySelectorAll('dialog button')].find(e => e.innerText === 'Turn off').click()")
        await until("document.querySelector('.bell.off')")
        self.assertEqual(outside.wanted(), {})
        # The computer's own page has no bell.
        self.assertTrue(await self.js("!document.querySelector('.bell')"))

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
