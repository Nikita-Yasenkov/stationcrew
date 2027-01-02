"""The new workspace page: its files, and how it behaves in a real Chrome."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

import uvicorn
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import agents  # noqa: E402
from stationcrew import at_login  # noqa: E402
from stationcrew import attachments  # noqa: E402
from stationcrew import browser  # noqa: E402
from stationcrew import chats  # noqa: E402
from stationcrew import files  # noqa: E402
from stationcrew import launch  # noqa: E402
from stationcrew import mcps  # noqa: E402
from stationcrew import variables  # noqa: E402
from stationcrew import paths  # noqa: E402
from stationcrew import providers  # noqa: E402
from stationcrew import security  # noqa: E402
from stationcrew import server  # noqa: E402
from stationcrew import skills  # noqa: E402
from stationcrew import tags  # noqa: E402
from stationcrew import team as crew  # noqa: E402
from stationcrew import terminals  # noqa: E402
from stationcrew import views  # noqa: E402
from tests import shared_chrome  # noqa: E402
from tests.test_browser import has_browser  # noqa: E402

APP = ROOT / "stationcrew" / "static" / "app"
DESIGN = ROOT / "design"
CREATE_CHAT = chats.create_chat


def chat(number: int, title: str, project: str | None, **more: Any) -> dict[str, Any]:
    return {
        "id": str(number), "title": title, "project": project, "count": 2, "read": 2, "unread": 0, "archived": False,
        "last_kind": "reply", "last_who": "master", "last_text": "All done.", "working": None, **more,
    }


class Passwords(dict):
    """Stands in for the system's password store."""

    def __bool__(self) -> bool:
        return True

    def set_password(self, service: str, name: str, value: str) -> None:
        self[service, name] = value

    def get_password(self, service: str, name: str) -> str | None:
        return self.get((service, name))

    def delete_password(self, service: str, name: str) -> None:
        del self[service, name]


def use_home(test: unittest.TestCase, home: Path) -> None:
    """Point every module at an empty home. The page writes too, so one missed path would change the user's own chats."""
    real = paths.ROOT
    for module in [module for name, module in sys.modules.items() if name.startswith("stationcrew.")]:
        for name, value in list(vars(module).items()):
            if isinstance(value, Path) and value.is_relative_to(real):
                patch = mock.patch.object(module, name, home / value.relative_to(real))
                patch.start()
                test.addCleanup(patch.stop)
    # Nothing that a test does may start with the user's computer.
    patch = mock.patch.object(at_login, "_folder", return_value=home / "at login")
    patch.start()
    test.addCleanup(patch.stop)
    test.passwords = Passwords()
    patch = mock.patch.object(variables, "store", side_effect=lambda: test.passwords)  # never the user's own password store
    patch.start()
    test.addCleanup(patch.stop)
    paths.STATE_DIR.mkdir(parents=True)
    paths.CONFIG_PATH.write_text((ROOT / "stationcrew" / "agents.example.json").read_text(encoding="utf-8"), encoding="utf-8")
    for path in (agents.LOOP_PATH, chats._index_path(), agents.state_path("x"), agents.CONFIG_PATH):
        test.assertTrue(path.is_relative_to(home), path)


class FileTests(unittest.TestCase):
    @unittest.skipUnless(DESIGN.is_dir(), "the design folder is not part of the package")
    def test_design_files_are_unchanged_copies(self) -> None:
        for name in ("tokens.css", "icons.svg", "strings.json"):
            self.assertEqual((APP / name).read_text(encoding="utf-8"), (DESIGN / name).read_text(encoding="utf-8"), name)

    @unittest.skipUnless(DESIGN.is_dir(), "the design folder is not part of the package")
    def test_the_logo_is_the_one_from_the_kit(self) -> None:
        plain = lambda path: path.read_bytes().replace(b"\r\n", b"\n")  # noqa: E731
        for path in (APP / "logo").iterdir():
            self.assertEqual(plain(path), plain(DESIGN / "logo" / path.name), path.name)
        rings = re.findall(r'<path d="[^"]+"/>', (DESIGN / "logo" / "symbol.svg").read_text(encoding="utf-8"))
        self.assertEqual(len(rings), 3)
        for ring in rings:
            self.assertIn(ring, security.SIGN_IN_PAGE)

    def test_every_text_and_icon_exists_once(self) -> None:
        ours, extra = (json.loads((APP / name).read_text(encoding="utf-8")) for name in ("strings.json", "strings-extra.json"))
        self.assertEqual(set(ours) & set(extra), set())
        code = "\n".join(path.read_text(encoding="utf-8") for path in APP.glob("*.js"))
        used = set(re.findall(r'"([a-z]+\.[A-Za-z0-9]+)"', code)) - {"strings.json"}
        self.assertEqual(used - set(ours) - set(extra), set())
        icons, more = (set(re.findall(r'<symbol id="i-([a-z0-9-]+)"', (APP / name).read_text(encoding="utf-8"))) for name in ("icons.svg", "icons-extra.svg"))
        self.assertEqual(icons & more, set())
        self.assertEqual(more, set(re.findall(r'"([a-z0-9-]+)"', re.search(r"EXTRA = new Set\(\[(.*?)\]", code)[1])))
        named = set(re.findall(r'icon(?:Button)?\("([a-z0-9-]+)"', code)) | set(re.findall(r'icon: "([a-z0-9-]+)"', code))
        self.assertTrue(named)
        self.assertEqual(named - icons - more, set())

    def test_the_page_needs_the_access_link(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(agents, "STATE_DIR", Path(tmp)):
            client = TestClient(server.app, base_url="http://127.0.0.1:8765", follow_redirects=False)
            self.assertEqual(client.get("/").status_code, 401)
            self.assertEqual(client.get("/static/app/main.js").status_code, 401)
            reply = client.get("/", params={"token": security.token()})
            self.assertEqual((reply.status_code, reply.headers["location"]), (303, "/"))
            page = client.get("/")
            self.assertEqual(page.status_code, 200)
            self.assertIn("default-src 'self'", page.headers["content-security-policy"])
            self.assertIn("/static/app/main.js", page.text)
            self.assertEqual(client.get("/static/app/main.js").headers["cache-control"], "no-cache")
            for earlier in ("/workspace", "/old", "/classic"):
                self.assertEqual(client.get(earlier).headers["location"], "/")


@unittest.skipUnless(has_browser(), "needs Chrome or Edge")
class PageTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        asyncio.get_running_loop().set_debug(False)  # unittest turns it on. The door for devices runs in this loop too, and needs 12 seconds for a page with it.
        self.home = shared_chrome.folder(self)
        use_home(self, self.home / "home")
        self.sent: list[tuple[str | None, str]] = []
        self.started_with: dict[str, Any] = {}
        self.tagged: list[list[str]] = []
        self.jobs: dict[str, list[dict[str, Any]]] = {}
        self.acted: list[tuple[str, ...]] = []
        self.send_error = ""
        self.available = True
        self.signed: list[str] = []
        self.checked: list[str] = []
        self.states = {"claude": "ready", "codex": "sign", "cursor": "none"}
        self.window = True
        since = (datetime.now(timezone.utc) - timedelta(seconds=75)).isoformat()
        team = [{"who": who, "since": since, "note": ""} for who in ("tester", "researcher")]
        self.chats = [
            chat(1, "CSV export", "C:\\work\\shop", working={**team[0], "all": team}),
            chat(2, "Login <img src=x onerror=alert(1)>", "C:\\work\\shop", last_kind="ask", last_text="Sign **everyone** out?"),
            chat(3, "Docs", "/home/me/docs", unread=1),
            chat(4, "Old idea", "/home/me/docs", archived=True),
            chat(5, "Quick question", None, last_kind="stopped", last_outcome="stopped"),
        ]
        self.default = "C:\\work\\shop"
        folders = [{"path": path, "pinned": False, "exists": True} for path in ("C:\\work\\shop", "/home/me/docs")]
        for patch in (
            mock.patch.object(agents, "backfill_timeline"),
            mock.patch.object(agents, "resume_loop"),
            mock.patch.object(agents, "current_project", return_value=None),
            # The page must never start a real provider from a test, and none has to be installed for one.
            mock.patch.object(agents, "which_runtime", side_effect=lambda runtime: runtime),
            mock.patch.object(agents, "send_chat", side_effect=self.send),
            mock.patch.object(agents, "stop_chat", side_effect=lambda number: self.working.pop(number, None)),
            mock.patch.object(agents, "chat_status", side_effect=lambda item, loops: {**item, "working": self.working.get(item["id"]), "jobs": self.jobs.get(item["id"], [])}),
            # Skills, servers and agent files are read from the user's folder, and servers are saved there.
            mock.patch.object(Path, "home", return_value=self.home / "user"),
            mock.patch.object(skills, "BUNDLED", self.home / "bundled"),
            mock.patch.object(mcps, "_cli", side_effect=self.cli),
            mock.patch.object(mcps, "sign_in", side_effect=self.signed.append),
            mock.patch.object(providers, "check", side_effect=self.provider),
            mock.patch.object(providers, "sign_in", side_effect=self.sign_in),
            mock.patch.object(agents, "list_models", side_effect=self.models),
            mock.patch.object(agents, "list_skills", side_effect=self.skills),
            mock.patch.object(agents, "sync_skills"),
            mock.patch.object(agents, "default_folder", side_effect=lambda: self.default),
            mock.patch.object(agents, "list_folders", side_effect=lambda: {"folders": folders, "nearby": [], "default": None, "projects": agents.list_projects()}),
            mock.patch.object(agents, "set_default_folder", side_effect=self.set_default),
            mock.patch.object(agents, "pin_folder", side_effect=self.pin),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.folders = folders
        own = hasattr(getattr(self, self._testMethodName), "own_chrome")
        self.browser = browser.Browser() if own else shared_chrome.PageBrowser()
        self.addAsyncCleanup(self.browser.stop)
        if own:  # The server runs a Chrome too, for its Browser pane. Two can't share one profile.
            await shared_chrome.start(self.browser, self.home / "test-chrome")
        # On Windows, Python never notices the end of a connection that Chrome cut off. Without a limit the server waits for it for ever, and keeps its files open.
        web = self.web = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="error", timeout_graceful_shutdown=5))
        thread = threading.Thread(target=web.run, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 30)  # Its Chrome can take a while to close, and holds files in the folder until then.
        self.addCleanup(setattr, web, "should_exit", True)
        end = time.monotonic() + 15
        while not web.started and time.monotonic() < end:
            await asyncio.sleep(0.05)
        self.assertTrue(web.started, "the test server did not start")
        port = web.servers[0].sockets[0].getsockname()[1]
        self.tab = await self.browser.new_page(await self.browser.space("1", "tester"))
        # Without it the Chrome of the Browser pane starts twice, to find it out. test_browser.py tests that.
        server.app.state.browser.user_agent = self.browser.user_agent
        self.address = f"http://127.0.0.1:{port}/"
        await self.browser.navigate(self.tab, f"{self.address}?token={security.token()}")
        await self.opened()
        await self.painted()  # Until then the rows of the list have no text.

    @property
    def chats(self) -> list[dict[str, Any]]:
        return [{**item, "working": self.working.get(item["id"])} for item in chats.list_chats()]

    @chats.setter
    def chats(self, items: list[dict[str, Any]]) -> None:
        """Save them as the real server would, newest first."""
        self.working = {item["id"]: item["working"] for item in items if item["working"]}
        now = datetime.now(timezone.utc)
        with chats.LOCK:
            chats._save([{**{k: v for k, v in item.items() if k != "working"}, "updated": (now - timedelta(minutes=i)).isoformat()} for i, item in enumerate(items)])
            for item in items:
                if not chats._events_path(item["id"]).exists():
                    self.write(item["id"], [("user", "you", "Please start."), (item["last_kind"], item["last_who"], item["last_text"])])

    def write(self, number: str, events: list[tuple[Any, ...]]) -> None:
        """Replace a chat's messages: (kind, who, text[, extra])."""
        at = datetime.now(timezone.utc) - timedelta(minutes=5)
        rows = [{"n": n, "at": (at + timedelta(seconds=n)).isoformat(), "kind": e[0], "who": e[1], "text": e[2], **(e[3] if len(e) > 3 else {})} for n, e in enumerate(events, 1)]
        with chats.LOCK:
            path = chats._events_path(number)
            path.parent.mkdir(exist_ok=True)
            path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            chats.update_chat(number, count=len(rows), read=len(rows), last_kind=events[-1][0], last_text=events[-1][2])

    def send(self, number: str | None, message: str, project: str | None = None, models: dict[str, Any] | None = None, group: str = "", files: list[str] | None = None, again: bool = False, flow: str = "", instead: dict[str, str] | None = None, make: str = "", focus: str = "") -> dict[str, Any]:
        if self.send_error:
            raise agents.AgentError(self.send_error)
        sent = (number, message)
        self.started_with = {"project": project, "models": models}
        self.started_in = focus
        self.tagged.append([*(files or []), *(["again"] if again else [])])
        number = number or chats.create_chat(message, project)["id"]
        folders = agents.chat_folders(chats.get_chat(number)) if files else []
        tagged = attachments.settle(number, agents.check_tags(folders, files))
        self.chats = [{**item, "attachments": chats.get_chat(number).get("attachments")} if item["id"] == number else item for item in self.chats]
        chats.append_event(number, "user", "you", message, **agents.shown_tags(tagged))
        self.working[number] = {"who": "master", "since": datetime.now(timezone.utc).isoformat(), "note": "", "queued": False, "all": [{"who": "master"}]}
        self.sent.append(sent)  # At the end, because a test may answer as soon as it's there.
        return chats.get_chat(number)

    def models(self, runtime: str) -> dict[str, Any]:
        names = {"claude": ("opus", "haiku"), "codex": ("gpt-a", "gpt-b"), "cursor": ()}[runtime]
        return {
            "models": [{"id": name, "label": name.capitalize(), "efforts": ["low", "high"] if name != "haiku" else []} for name in names],
            "default": names[0] if names else "", "efforts": ["low", "high"] if names else [], "available": self.available and runtime != "cursor",
        }

    def skills(self, runtime: str | None = None, project: str | None = None, further: list[str] | None = None) -> list[dict[str, str]]:
        """Those that every chat has, and the ones that are really in the project's folders."""
        places = [Path(path, ".claude", "skills") for path in (project, *(further or [])) if path]
        names = ["review", "release", "test", *(name for here in places if here.is_dir() for name in sorted(path.name for path in here.iterdir()))]
        if held := getattr(self, "held", None):   # a slow answer, from folders read before the test changed them
            self.reading.set()
            held.wait(10)
        return [{"name": name, "description": f"About {name}"} for name in names]

    def cli(self, runtime: str, args: list[str], *_: Any, **__: Any) -> str:
        return "docs: https://docs.dev - ! Needs authentication\n" if args == ["list"] else ""

    def provider(self, name: str) -> dict[str, Any]:
        self.checked.append(name)
        full = {"claude": "Claude Code", "codex": "Codex", "cursor": "Cursor"}[name]
        return {"id": name, "name": full, "install": "" if name == "cursor" else f"install {name}", "link": f"https://{name}.example/", "state": self.states[name], "known": True}

    def sign_in(self, name: str) -> dict[str, Any]:
        self.signed.append(name)
        return {"opened": self.window, "command": f"{name} login"}

    async def open(self, number: str) -> None:
        await self.js(f"location.hash = '#/chat/{number}'")
        await self.until(f"document.querySelector('[aria-current]')?.href.endsWith('/{number}') && document.querySelector('.log').childElementCount")

    async def type(self, text: str) -> None:
        await self.browser.cdp.send("Input.insertText", {"text": text}, self.tab.session)

    async def menu(self, label: str) -> None:
        """Press an item in the open menu, by its text."""
        await self.until("document.querySelector('[role=menu]')")
        await self.js(f"[...document.querySelectorAll('[role=menu] button')].find(e => e.innerText.trim() === {json.dumps(label)}).click()")

    def set_default(self, path: str, group: str = "") -> str:
        self.default = path
        agents.save_config({**agents.load_config(), "new_chat_folder": path, "new_chat_group": group})
        return path

    def pin(self, path: str, pinned: bool) -> None:
        next(item for item in self.folders if item["path"] == path)["pinned"] = pinned

    async def js(self, code: str) -> Any:
        return await self.browser._evaluate(self.tab, code)

    async def until(self, code: str, seconds: float = 8) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if await self.js(f"!!({code})"):
                return
            await asyncio.sleep(0.05)
        self.fail(f"never true: {code}\n{await self.js('document.body.innerText')}")

    async def opened(self, seconds: float = 30) -> None:
        """Wait for the first look at the page. It loads many files, and four browsers at once on a slow computer have needed more than 8 seconds."""
        try:
            await self.until("document.querySelectorAll('.cr').length === 4", seconds)
        except AssertionError:
            files = await self.js("performance.getEntriesByType('resource').map(e => `${e.name.split('/').pop()} ${e.responseStatus} ${Math.round(e.startTime)}-${Math.round(e.responseEnd)} ms`).slice(-12).join(', ')")
            self.fail(f"The page did not open in {seconds} seconds: {await self.js('document.readyState')}. Its last files: {files}")

    async def wait_for(self, done: Any, seconds: float = 8) -> None:
        end = time.monotonic() + seconds
        while not done():
            self.assertLess(time.monotonic(), end, "never true")
            await asyncio.sleep(0.05)

    async def size(self, width: int, height: int = 800) -> None:
        await self.browser.cdp.send("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False}, self.tab.session)
        await self.until(f"innerWidth === {width}")
        await self.painted()  # The page reacts to the new size only when it draws. A click before that would be undone.

    async def painted(self) -> None:
        await self.js("(() => { const page = document.body; delete page.dataset.drawn; requestAnimationFrame(() => requestAnimationFrame(() => { page.dataset.drawn = 'yes'; })); })()")
        await self.until("document.body.dataset.drawn")

    async def test_chats_are_grouped_and_updated_in_place(self) -> None:
        self.assertEqual(await self.js("[...document.querySelectorAll('.grp')].map(e => e.innerText.trim())"), ["shop", "docs", "No project"])
        labels = await self.js("[...document.querySelectorAll('.ch .st')].map(e => e.getAttribute('aria-label'))")
        self.assertEqual(labels, ["Working", "Needs you", "Finished", "Stopped"])
        self.assertIn("2 agents working", await self.js("document.querySelector('.ch').innerText"))
        self.assertRegex(await self.js("document.querySelector('.ch .num').innerText"), r"^1:\d\d$")
        self.assertIn("Master: Sign everyone out?", await self.js("document.querySelectorAll('.ch')[1].innerText"))
        self.assertEqual(await self.js("document.querySelectorAll('.chats img').length"), 0)
        # A chat moving up keeps its row, and the row keeps the keyboard focus.
        await self.js("window.kept = document.querySelectorAll('.ch')[1]; kept.focus()")
        self.chats = [{**self.chats[1], "title": "Login"}, self.chats[0], *self.chats[2:]]
        await self.until("document.querySelector('.ch b').innerText === 'Login'")
        self.assertTrue(await self.js("document.querySelector('.ch') === kept && document.activeElement === kept"))
        # Archived chats are folded away at the end.
        self.assertFalse(await self.js("document.querySelector('.chats').textContent.includes('Old idea')"))
        await self.js("document.querySelector('.old').click()")
        self.assertTrue(await self.js("document.querySelector('.chats').textContent.includes('Old idea')"))

    async def test_search_and_opening_a_chat(self) -> None:
        find = "(() => { const f = document.querySelector('.chats input'); f.value = %s; f.dispatchEvent(new Event('input')); })()"
        await self.js(find % "'docs'")
        self.assertEqual(await self.js("[...document.querySelectorAll('.ch b')].map(e => e.textContent)"), ["Docs", "Old idea"])
        await self.js(find % "'zzz'")
        self.assertIn("No chat matches", await self.js("document.querySelector('.chats').innerText"))
        await self.js(find % "''")
        await self.js("document.querySelectorAll('.ch')[2].click()")
        await self.until("document.querySelector('h1:not([hidden] *, [hidden])').textContent === 'Docs'")
        self.assertEqual(await self.js("document.querySelector('.pick').innerText.trim()"), "docs")
        await self.until("document.querySelector('[aria-current]')?.innerText.includes('Docs')")
        await self.browser.navigate(self.tab, "about:blank")
        await self.browser.navigate(self.tab, f"{self.address}#/chat/3")
        await self.until("document.querySelector('h1:not([hidden] *, [hidden])')?.textContent === 'Docs'")
        self.chats = [item for item in self.chats if item["id"] != "3"]
        await self.until("document.querySelector('h1:not([hidden] *, [hidden])').textContent === 'What should the team build in shop?'")

    async def test_the_list_folds_and_floats(self) -> None:
        shown = "getComputedStyle(document.querySelector('.chats')).display !== 'none'"
        await self.size(1440)
        await self.browser.press(self.tab, "Control+b")
        await self.until(f"!({shown})")
        await self.browser.navigate(self.tab, self.address)
        await self.until("document.querySelectorAll('.cr').length === 4")
        self.assertFalse(await self.js(shown), "the fold is not remembered")
        await self.browser.press(self.tab, "Control+b")
        await self.until(shown)
        for width in (1440, 1024, 800, 390):
            await self.size(width)
            await self.until(f"({shown}) === {str(width >= 1000).lower()}")
            self.assertTrue(await self.js("document.documentElement.scrollWidth <= innerWidth"), f"scrolls sideways at {width}")
        await self.browser.press(self.tab, "Control+b")
        await self.until(f"({shown}) && document.activeElement === document.querySelector('.chats input') && document.querySelector('#body').inert")
        self.assertTrue(await self.js("document.documentElement.scrollWidth <= innerWidth"))
        small = "[...document.querySelectorAll('button, .ch, input')].filter(e => e.offsetParent).filter(e => e.offsetWidth < 40 || e.offsetHeight < 40).map(e => e.outerHTML)"
        self.assertEqual(await self.js(small), [], "too small for a finger")
        await self.browser.press(self.tab, "Escape")
        await self.until(f"!({shown}) && !document.querySelector('#body').inert && document.activeElement.getAttribute('aria-controls') === 'chats'")

    async def test_menus_projects_and_themes(self) -> None:
        await self.js("document.querySelector('.pick').click()")
        await self.until("document.querySelector('[role=menu]')")
        self.assertEqual(await self.js("[...document.querySelectorAll('[role=menu] button')].map(e => e.innerText.trim())"), ["New project", "Add a folder to shop", "shop", "docs", "Open another folder", "Pin shop"])
        self.assertEqual(await self.js("document.activeElement.textContent.trim()"), "shop")
        await self.browser.press(self.tab, "ArrowDown")
        self.assertEqual(await self.js("document.activeElement.innerText.trim()"), "docs")
        await self.browser.press(self.tab, "Escape")
        await self.until("!document.querySelector('[role=menu]') && document.activeElement.classList.contains('project')")
        await self.js("document.querySelector('.pick').click()")
        await self.menu("docs")
        await self.until("document.querySelector('h1:not([hidden] *, [hidden])').textContent === 'What should the team build in docs?'")
        self.assertEqual(self.default, "/home/me/docs")
        await self.manage("Settings")
        for index, color in ((2, "rgb(28, 28, 27)"), (1, "rgb(255, 255, 255)")):
            await self.js(f"document.querySelectorAll('.seg button')[{index}].click()")
            self.assertEqual(await self.js("getComputedStyle(document.body).backgroundColor"), color)
        await self.browser.navigate(self.tab, self.address)
        self.assertEqual(await self.js("document.documentElement.dataset.theme"), "light")

    async def test_signed_out_and_back(self) -> None:
        with mock.patch.object(security, "_matches", return_value=False):
            await self.until("document.querySelector('#notice').innerText.includes('signed out')")
        await self.until("document.querySelector('#notice').hidden")

    async def test_messages_and_agent_runs(self) -> None:
        self.write("1", [
            ("user", "you", "Add CSV <b>export</b>"),
            ("handoff", "implementer", "Write the export\nwith tests"), ("handoff", "tester", "Test it"),
            ("result", "tester", "tester failed: no Chrome", {"outcome": "failed"}), ("result", "implementer", "**Written**", {"outcome": "finished"}),
            ("reply", "master", "Exported."),
            ("user", "you", "Again"), ("handoff", "tester", "Test again"),
        ])
        await self.open("1")
        labels = "[...document.querySelectorAll('.job')].map(e => [e.querySelector('.st').getAttribute('aria-label'), e.querySelector('b').innerText])"
        self.assertEqual(await self.js(labels), [["Finished", "Implementer"], ["Failed", "Tester"], ["Working", "Tester"]])
        self.assertEqual(await self.js("document.querySelectorAll('.runs').length"), 2)
        self.assertIn("Add CSV <b>export</b>", await self.js("document.querySelector('.me').textContent"))
        await self.js("window.first = document.querySelector('.job')")
        # The run ends in place.
        with chats.LOCK:
            chats.append_event("1", "result", "tester", "All good", outcome="finished")
            chats.append_event("1", "stopped", "master", "It broke", outcome="failed")
            self.working.pop("1")
        await self.until("document.querySelector('.card.fail')")
        self.assertEqual((await self.js(labels))[2], ["Finished", "Tester"])
        self.assertTrue(await self.js("document.querySelector('.job') === first"))
        await self.until("document.querySelector('.ch .st').getAttribute('aria-label') === 'Failed'")
        await self.open("2")
        self.assertIn("Master asks", await self.js("document.querySelector('.log .card h3').innerText"))

    async def test_a_chat_never_shows_another_chats_messages(self) -> None:
        self.write("3", [("user", "you", "Hi"), ("reply", "master", "Only in Docs")])
        await self.open("3")
        await self.until("document.querySelector('.log').innerText.includes('Only in Docs')")
        with mock.patch.object(agents, "chat_detail", side_effect=agents.AgentError("could not read it")):
            await self.js("location.hash = '#/chat/2'")
            await self.until("document.querySelector('#notice').innerText.includes('could not read it')")
            self.assertEqual(await self.js("document.querySelector('.log').innerText"), "")
        await self.until("document.querySelector('.log').innerText.includes('Master asks') && document.querySelector('#notice').hidden")

    async def test_replies_cannot_run_code_or_load_pictures(self) -> None:
        self.write("3", [("user", "you", "Hi"), ("reply", "master", "\n\n".join((
            "Use `<Button>` and <Button>", "<script>window.bad = 1</script>", "<img src=x onerror='window.bad = 1'>", "![pic](https://example.com/spy.png)",
            "[bad](javascript:window.bad=1) [data](data:text/html,x) [good](https://example.com)", '<a href="#" onclick="window.bad = 1" style="position:fixed">x</a>',
            "| a | b |\n|---|---|\n| 1 | 2 |", "- [x] done",
        )))])
        await self.open("3")
        self.assertEqual(await self.js("document.querySelectorAll('.log img, .log script, .log [style], .log [onclick], .log input').length"), 0)
        self.assertIsNone(await self.js("window.bad ?? null"))
        self.assertEqual(await self.js("[...document.querySelectorAll('.md a[href]')].map(e => [e.href, e.target, e.rel])"), [
            ["https://example.com/spy.png", "_blank", "noopener noreferrer"], ["https://example.com/", "_blank", "noopener noreferrer"]])
        text = await self.js("document.querySelector('.md').innerText")
        self.assertIn("and <Button>", text)
        self.assertIn("☑ done", text)
        self.assertEqual(await self.js("document.querySelectorAll('.md td').length"), 2)

    async def test_typing_sending_and_stopping(self) -> None:
        await self.open("3")
        await self.until("document.activeElement.tagName === 'TEXTAREA'")
        await self.js("window.area = document.activeElement")
        await self.type("Half a thou")
        chats.append_event("3", "reply", "master", "News while typing")
        await self.until("document.querySelector('.log').innerText.includes('News while typing')")
        await self.type("ght")
        self.assertEqual(await self.js("[area.value, document.activeElement === area]"), ["Half a thought", True])
        await self.open("2")
        self.assertEqual(await self.js("area.value"), "")
        await self.browser.navigate(self.tab, "about:blank")
        await self.browser.navigate(self.tab, f"{self.address}#/chat/3")
        await self.until("document.querySelector('textarea')?.value === 'Half a thought'")
        await self.browser.press(self.tab, "Shift+Enter")
        self.assertEqual(self.sent, [])
        # A message that could not be sent stays in the box.
        self.send_error = "No provider"
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('#notice').innerText.includes('No provider')")
        self.assertIn("Half a thought", await self.js("document.querySelector('textarea').value"))
        self.send_error = ""
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('.log').innerText.includes('Half a thought') && !document.querySelector('textarea').value")
        self.assertEqual(self.sent, [("3", "Half a thought")])
        await self.until("document.querySelector('.log .job b')?.innerText === 'Master'")
        await self.browser.key(self.tab, ">", "Period", 190, 10)  # as a real keyboard sends Ctrl+Shift+.
        await self.until("!document.querySelector('.log .st.run')")
        self.assertNotIn("3", self.working)

    async def test_a_new_chat_with_a_skill_and_a_model(self) -> None:
        await self.until("document.activeElement.tagName === 'TEXTAREA'")
        await self.until("document.querySelector('.chip').innerText.includes('Claude Code Opus')")
        await self.type("Please /re")
        await self.until("document.querySelectorAll('.slash [role=option]').length === 2")
        await self.browser.press(self.tab, "ArrowDown")
        await self.browser.press(self.tab, "Enter")
        self.assertEqual(await self.js("[document.querySelector('textarea').value, document.querySelector('.slash').hidden]"), ["Please /release ", True])
        pick = "(() => { const s = document.querySelector('#model-%s'); s.value = '%s'; s.dispatchEvent(new Event('change')); })()"
        await self.js("document.querySelector('.chip').click()")
        self.assertEqual(await self.js("[...document.querySelectorAll('#model-provider option')].map(e => e.value)"), ["claude", "codex"])
        await self.js(pick % ("model", "haiku"))
        await self.until("!document.querySelector('#model-effort')")
        await self.js(pick % ("provider", "codex"))
        await self.until("document.querySelector('#model-model option[value=gpt-b]')")
        await self.js(pick % ("model", "gpt-b"))
        await self.until("document.querySelector('#model-model').value === 'gpt-b'")
        await self.js(pick % ("effort", "high"))
        await self.until("document.querySelector('.chip').innerText.replace(/\\s+/g, ' ').trim() === 'Codex Gpt-b High'")
        await self.browser.press(self.tab, "Escape")
        await self.js("document.querySelector('textarea').focus()")
        await self.browser.press(self.tab, "Enter")
        await self.until("location.hash === '#/chat/6' && document.querySelector('.me')")
        self.assertEqual(self.sent, [(None, "Please /release")])
        self.assertEqual(self.started_with, {"project": "C:\\work\\shop", "models": {"master": {"runtime": "codex", "model": "gpt-b", "effort": "high"}}})

    async def test_without_a_provider(self) -> None:
        self.available = False
        await self.browser.navigate(self.tab, self.address)
        await self.until("document.querySelector('textarea')?.disabled && document.querySelector('textarea').placeholder === 'Connect a provider to start'")

    async def test_the_start_screens(self) -> None:
        title = "document.querySelector('.start h1').innerText"
        ideas = "[...document.querySelectorAll('.start > .row:not([hidden]) button')].map(e => e.innerText.trim())"
        names = "[...document.querySelectorAll('.start .li b')].filter(e => e.offsetParent).map(e => e.innerText)"
        shop = self.shop()
        # A folder with files, then one without.
        await self.until(f"{title} === 'What should the team build in shop?'")
        self.assertEqual(await self.js(ideas), ["Explain this project", "Find a bug", "Add a feature"])
        self.assertEqual(await self.js(names), [])
        fresh = self.home / "fresh"
        (fresh / ".git").mkdir(parents=True)
        self.folders.append({"path": str(fresh), "pinned": False, "exists": True})
        self.default = str(fresh)
        await self.until(f"{title} === 'What should the team build in fresh?' && {ideas}.length === 2")
        await self.js("document.querySelector('.start > .row:not([hidden]) button').click()")
        self.assertEqual(await self.js("[document.activeElement.tagName, document.activeElement.value]"), ["TEXTAREA", "Set up a web app"])
        (fresh / "index.html").write_text("<p>", encoding="utf-8")
        await self.open("3")
        await self.js("location.hash = '#/new'")
        await self.until(f"{ideas}.length === 3")
        # Nobody is signed in: the providers are listed, with a way to fix each.
        self.states = {"claude": "sign", "codex": "sign", "cursor": "none"}
        await self.browser.navigate(self.tab, "about:blank")
        await self.browser.navigate(self.tab, self.address)
        await self.until(f"{title} === 'Connect a provider to start' && {names}.length === 3")
        self.assertEqual(await self.js(ideas), [])
        self.assertFalse(await self.js("document.querySelector('textarea').disabled"), "an installed provider may still work")
        await self.press("Sign in", ".start")
        await self.until("document.querySelector('.start .st.run')")
        self.assertEqual(self.signed, ["claude"])
        self.states["claude"] = "ready"
        await self.until(f"{title} === 'What should the team build in fresh?'", 12)
        # The first run: no folder yet.
        self.default = None
        await self.until(f"{title} === 'Pick a project folder' && {names}.join() === 'Codex,Claude Code,Cursor'")
        with mock.patch.object(agents, "choose_folder", return_value=shop), mock.patch.object(agents, "check_folder", side_effect=Path):
            await self.press("Choose folder", ".start")
            await self.until(f"{title} === 'What should the team build in my shop?'")

    async def test_when_stationcrew_is_not_running(self) -> None:
        await self.open("3")
        await self.js("document.querySelector('textarea').focus()")
        await self.type("Half a sentence")
        await self.js("window.kept = document.querySelector('textarea')")
        offline = {"latency": 0, "downloadThroughput": -1, "uploadThroughput": -1}
        await self.browser.cdp.send("Network.enable", {}, self.tab.session)
        await self.browser.cdp.send("Network.emulateNetworkConditions", {"offline": True, **offline}, self.tab.session)
        await self.until("document.querySelector('.down')?.open", 10)
        self.assertEqual(await self.js("document.activeElement.innerText"), "Try now")
        command = await self.js("document.querySelector('.down code').innerText")
        self.assertIn("stationcrew", command)
        self.assertNotEqual(command, "stationcrew start")
        await self.until("/^Trying again in [1-5]s$/.test(document.querySelector('.down .num').innerText)")
        await self.browser.press(self.tab, "Escape")
        await self.browser.press(self.tab, "Escape")
        await self.js("[...document.querySelectorAll('.down button')].find(e => e.innerText === 'Try now').click()")
        await asyncio.sleep(1)
        self.assertTrue(await self.js("document.querySelector('.down').open"))
        await self.browser.cdp.send("Network.emulateNetworkConditions", {"offline": False, **offline}, self.tab.session)
        await self.until("!document.querySelector('.down')", 12)
        self.assertEqual(await self.js("[location.hash, document.activeElement === kept, kept.value, document.querySelector('#notice').hidden]"), ["#/chat/3", True, "Half a sentence", True])

    @shared_chrome.own_chrome  # Chrome installs nothing from an incognito window.
    async def test_it_opens_while_stationcrew_is_stopped(self) -> None:
        """As an installed app does. The browser itself says whether it could be installed."""
        await self.until("navigator.serviceWorker.controller && localStorage.getItem('stationcrew.command')", 15)
        send = lambda method: self.browser.cdp.send(method, {}, self.tab.session)  # noqa: E731
        manifest = await send("Page.getAppManifest")
        self.assertEqual((manifest["errors"], json.loads(manifest["data"])["name"]), ([], "stationcrew"))
        self.assertEqual((await send("Page.getInstallabilityErrors"))["installabilityErrors"], [])
        # Only the page's own files are kept, never chats, files or the access link.
        await self.js("caches.keys().then(async names => (await Promise.all(names.map(async n => (await (await caches.open(n)).keys()).map(r => r.url.replace(location.origin, ''))))).flat()).then(all => { window.kept = all; }); 0")
        await self.until("window.kept")
        kept = await self.js("window.kept")
        self.assertIn("/", kept)
        self.assertEqual([path for path in kept if path != "/" and not path.startswith("/static/app/")], [])
        self.web.should_exit = True
        end = time.monotonic() + 15
        while self.web.started and self.web.servers and any(item.is_serving() for item in self.web.servers) and time.monotonic() < end:
            await asyncio.sleep(0.05)
        await send("Page.reload")
        await self.until("document.querySelector('.down')?.open", 15)
        self.assertEqual(await self.js("document.querySelector('.down code').innerText"), launch.command())
        self.assertTrue(await self.js("document.fonts.check('16px Inter') && !!document.querySelector('.down .logo')"))

    async def test_unread_chats_are_counted(self) -> None:
        news = "[...document.querySelectorAll('.ch .news')].map(e => e.innerText)"
        self.assertEqual(await self.js(news), ["", "", "1 new", ""])
        self.assertTrue((await self.js("document.title")).startswith("(1) "))
        with chats.LOCK:
            chats.append_event("3", "reply", "master", "More")
        await self.until(f"{news}.includes('2 new') && document.title.startsWith('(2) ')")
        await self.js("[...document.querySelectorAll('.fold')].find(e => e.innerText.includes('docs')).click()")
        await self.until("[...document.querySelectorAll('.fold')].find(e => e.innerText.includes('docs')).querySelector('.news').innerText === '2 new'")
        await self.js("[...document.querySelectorAll('.fold')].find(e => e.innerText.includes('docs')).click()")
        await self.open("3")
        await self.until(f"{news}.every(e => !e) && !document.title.startsWith('(')")

    async def test_pinning_and_moving(self) -> None:
        items = "[...document.querySelectorAll('[role=menu] > *')].map(e => e.innerText.trim())"
        self.folders.append({"path": "C:\\gone", "pinned": True, "exists": False})
        await self.js("document.querySelector('.pick').click()")
        await self.menu("Pin shop")
        await self.until("document.querySelector('.toast')?.innerText.includes('Pinned shop')")
        await self.js("document.querySelector('.pick').click()")
        await self.until("document.querySelector('[role=menu]')")
        self.assertEqual(await self.js(items), ["New project", "Add a folder to shop", "", "Pinned", "shop", "Other folders", "docs", "", "Open another folder", "Unpin shop", "Unpin gone (folder is missing)"])
        await self.menu("Unpin gone (folder is missing)")
        await self.until("[...document.querySelectorAll('.toast')].some(e => e.innerText.includes('Unpinned gone') && !e.innerText.includes('Undo'))")
        # A working chat can't move. Another can, and back.
        moved = []

        def move(number: str, path: str, group: str = "") -> dict[str, Any]:
            moved.append((number, path))
            return chats.update_chat(number, project=path)

        more = "[...document.querySelectorAll('.cr')].find(e => e.innerText.includes(%s)).querySelector('.cm').click()"
        await self.js(more % "'CSV export'")
        await self.until("document.querySelector('[role=menu]')")
        self.assertTrue(await self.js("[...document.querySelectorAll('[role=menu] button')].find(e => e.innerText.trim() === 'Move to another project').disabled"))
        await self.browser.press(self.tab, "Escape")
        with mock.patch.object(agents, "move_chat", side_effect=move):
            await self.js(more % "'Docs'")
            await self.menu("Move to another project")
            await self.until("document.querySelector('[role=menu]')?.innerText.includes('Pinned')")
            await self.menu("shop")
            await self.until("[...document.querySelectorAll('.toast')].some(e => e.innerText.includes('Docs now works in shop'))")
            await self.js("[...document.querySelectorAll('.toast')].find(e => e.innerText.includes('Docs now')).querySelector('.tb').click()")
            await self.until("[...document.querySelectorAll('.toast')].some(e => e.innerText.includes('Docs now works in docs'))")
        self.assertEqual(moved, [("3", "C:\\work\\shop"), ("3", "/home/me/docs")])

    async def test_a_project_with_several_folders(self) -> None:
        names = ("web", "api", "shared")
        for name in names:
            (self.home / name).mkdir()
        web, api, shared = (str(self.home / name) for name in names)
        self.chats = [chat(1, "CSV export", web), chat(3, "Docs", "/home/me/docs")]
        self.folders[:] = [{"path": path, "pinned": False, "exists": True} for path in (web, api)]
        self.default = web
        await self.browser.navigate(self.tab, "about:blank")
        await self.browser.navigate(self.tab, self.address)
        await self.open("1")
        row = "[...document.querySelectorAll('.parts li')].find(e => e.querySelector('b').innerText === '%s')"
        # Any project in the list has the button, also one that is not on screen. The menu has it for the one on screen.
        await self.js("document.querySelector('[aria-label=\"Add a folder to docs\"]').click()")
        await self.until("document.querySelector('.parts')?.innerText.includes('/home/me/docs')")
        await self.js("[...document.querySelectorAll('dialog button')].find(e => e.innerText === 'Cancel').click()")
        await self.until("document.activeElement.getAttribute('aria-label') === 'Add a folder to docs'")
        await self.js("document.querySelector('.pick').click()")
        await self.menu("Add a folder to web")
        await self.until("document.querySelector('dialog')?.innerText.includes('Agents work in this folder')")
        self.assertTrue(await self.js("document.querySelector('dialog h2').innerText === 'Make this folder a project' && document.activeElement.innerText === 'Add a folder'"))

        async def add(path: str) -> None:
            with mock.patch.object(agents, "choose_folder", return_value=path):
                await self.js("[...document.querySelectorAll('dialog button')].find(e => e.innerText === 'Add a folder').click()")
                await self.until("!document.querySelector('dialog [role=status]').innerText && !document.querySelector('dialog .tb').disabled")

        await add(api)
        await self.until("document.activeElement.getAttribute('aria-label') === 'What api is for'")
        await self.type("the server")
        # The same folder twice, and a cancelled choice, change nothing.
        await add(api)
        await self.until("document.querySelector('dialog [role=alert]').innerText === 'api is already in this project.'")
        await add("")
        self.assertEqual(await self.js("document.querySelectorAll('.parts li').length"), 2)
        self.assertIn("Every agent in this project can change files in all of these folders", await self.js("document.querySelector('dialog').innerText"))
        # What the server refuses is said in the window, and what was typed stays.
        (self.home / "web" / "inner").mkdir()
        await add(str(self.home / "web" / "inner"))
        await self.js("(e => { e.focus(); e.select(); })(document.querySelector('#project-name'))")
        await self.type("Shop <b>")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('dialog [role=alert]').innerText.includes('inner is inside web')")
        await self.js(f"{row % 'inner'}.querySelector('[aria-label^=Take]').click()")
        self.assertEqual(await self.js(f"{row % 'api'}.querySelector('input').value"), "the server")
        await self.js("document.querySelector('dialog [type=submit]').click()")
        await self.until("!document.querySelector('dialog') && [...document.querySelectorAll('.toast')].some(e => e.innerText.includes('Saved Shop <b>'))")
        saved = agents.list_projects()[0]
        self.assertEqual([(item["path"], item["note"]) for item in saved["folders"]], [(web, ""), (api, "the server")])
        groups = "[...document.querySelectorAll('.fold:not(.old)')].map(e => e.innerText.trim())"
        await self.until(f"{groups}.includes('Shop <b>') && document.querySelector('.pick').innerText.trim() === 'Shop <b>' && document.querySelector('.pick use').getAttribute('href').endsWith('layers')")
        self.assertEqual(sorted(await self.js(groups)), ["Shop <b>", "docs"])
        # A new chat starts in the project, and says its name.
        await self.js("document.querySelector('.pick').click()")
        await self.menu("Shop <b>")
        await self.until("document.querySelector('h1:not([hidden] *, [hidden])')?.textContent.includes('Shop <b>')")
        # Another folder first, with a missing one in the list.
        await self.open("1")
        (self.home / "api").rename(self.home / "gone")
        agents.save_project(saved["id"], "Shop", [*({"path": item["path"], "note": item["note"]} for item in saved["folders"]), {"path": shared}])
        await self.until("document.querySelector('.pick').innerText.trim() === 'Shop'")
        await self.js("document.querySelector('.pick').click()")
        await self.menu("Add or change folders in Shop")
        await self.until(f"{row % 'api'}?.innerText.includes('Missing: ')")
        self.assertTrue(await self.js(f"[...{row % 'api'}.querySelectorAll('button')].find(e => e.innerText === 'Start here').hidden"))
        await self.js(f"[...{row % 'shared'}.querySelectorAll('button')].find(e => e.innerText === 'Start here').click()")
        self.assertEqual(await self.js("[...document.querySelectorAll('.parts b')].map(e => e.innerText)"), ["shared", "web", "api"])
        for width in (1440, 390):
            await self.size(width)
            await self.until("document.documentElement.scrollWidth <= innerWidth && document.querySelector('dialog').scrollWidth <= document.querySelector('dialog').clientWidth")
        # Down to one folder.
        for name in ("web", "api"):
            await self.js(f"{row % name}.querySelector('[aria-label^=Take]').click()")
        await self.js("document.querySelector('dialog [type=submit]').click()")
        await self.until("!document.querySelector('dialog') && document.querySelector('.has').innerText.trim() === 'shared'")
        self.assertEqual((len(agents.list_projects()[0]["folders"]), chats.get_chat("1")["project"]), (1, shared))
        # Removing the project asks first, and keeps the chat.
        for sure in ("Cancel", "Remove project"):
            await self.js("document.querySelector('.has').click()")
            await self.until("document.querySelector('dialog .parts')")
            await self.js("[...document.querySelectorAll('dialog button')].find(e => e.innerText === 'Remove project').click()")
            await self.until("document.querySelector('dialog')?.innerText.includes('No files are deleted')")
            await self.js(f"[...document.querySelectorAll('dialog button')].find(e => e.innerText === '{sure}').click()")
            await self.until("!document.querySelector('dialog')")
            if sure == "Cancel":
                self.assertEqual(len(agents.list_projects()), 1)
        await self.until("[...document.querySelectorAll('.toast')].some(e => e.innerText.includes('Removed the project Shop'))")
        self.assertEqual((agents.list_projects(), chats.get_chat("1")["project"], chats.get_chat("1")["group"]), ([], shared, ""))

    async def test_a_new_project(self) -> None:
        for name in ("web", "api"):
            (self.home / name).mkdir()
        await self.js("document.querySelector('.newp').click()")
        await self.until("document.activeElement.id === 'project-name' && document.querySelector('dialog [type=submit]').disabled")
        await self.type("Shop")
        press = "[...document.querySelectorAll('dialog button')].find(e => e.innerText === 'Add a folder').click()"
        for path in ("", str(self.home / "web"), str(self.home / "api")):
            with mock.patch.object(agents, "choose_folder", return_value=path):
                await self.js(press)
                await self.until("!document.querySelector('dialog [role=status]').innerText && !document.querySelector('dialog .tb').disabled")
        self.assertEqual(await self.js("[...document.querySelectorAll('.parts b')].map(e => e.innerText)"), ["web", "api"])
        await self.js("document.querySelector('dialog [type=submit]').click()")
        # It opens a new chat there, and is in the list with its folders although it has no chat yet.
        await self.until("!document.querySelector('dialog') && document.querySelector('.pick').innerText.trim() === 'Shop' && document.querySelector('h1:not([hidden] *, [hidden])')?.textContent.includes('Shop')")
        await self.until("document.querySelector('.has')?.innerText.replace(/\\s+/g, ' ').trim() === 'web api'")
        await self.open("1")
        await self.js("[...document.querySelectorAll('button.ch')].find(e => e.innerText.includes('New chat in Shop')).click()")
        await self.until("document.querySelector('.pick').innerText.trim() === 'Shop'")
        for width in (1440, 390):
            await self.size(width)
            await self.until("document.documentElement.scrollWidth <= innerWidth")

    async def test_a_model_for_each_agent(self) -> None:
        pick = "(() => { const s = document.querySelector('#model-%s'); s.value = '%s'; s.dispatchEvent(new Event('change')); })()"
        await self.until("document.querySelector('.chip').innerText.includes('Claude Code Opus')")
        await self.js("document.querySelector('.chip').click()")
        await self.until("document.querySelector('#model-agent')")
        self.assertEqual(await self.js("[...document.querySelectorAll('#model-agent option')].slice(0, 2).map(e => e.innerText)"), ["Master", "Researcher"])
        await self.js(pick % ("agent", "tester"))
        self.assertIn("For Tester in this chat only", await self.js("document.querySelector('.form').innerText"))
        await self.js(pick % ("provider", "codex"))
        await self.until("document.querySelector('#model-model option[value=gpt-b]')")
        await self.js(pick % ("model", "gpt-b"))
        await self.until("[...document.querySelectorAll('#model-agent option')].some(e => e.innerText === 'Tester: Codex Gpt-b')")
        self.assertIn("Claude Code Opus", await self.js("document.querySelector('.chip').innerText"), "the button shows the master")
        await self.browser.press(self.tab, "Escape")
        await self.js("document.querySelector('textarea').focus()")
        await self.type("Go")
        await self.browser.press(self.tab, "Enter")
        await self.until("location.hash === '#/chat/6'")
        self.assertEqual(self.started_with["models"], {"tester": {"runtime": "codex", "model": "gpt-b", "effort": ""}})
        # In an existing chat it is saved at once.
        await self.js("document.querySelector('.chip').click()")
        await self.js(pick % ("agent", "researcher"))
        await self.js(pick % ("model", "haiku"))
        await self.until("[...document.querySelectorAll('#model-agent option')].some(e => e.innerText === 'Researcher: Claude Code Haiku')")
        self.assertEqual(chats.get_chat("6")["models"]["researcher"]["model"], "haiku")

    async def test_agents_that_arrive_after_the_model_menu_opened(self) -> None:
        late = "{ const real = fetch; window.fetch = async (url, more) => { if (String(url) === '/api/presets') await new Promise((go) => { window.arrive = go; }); return real(url, more); }; }"
        await self.browser.cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": late}, self.tab.session)
        await self.browser.navigate(self.tab, f"{self.address}?again")
        await self.until("document.querySelector('.chip')?.innerText.includes('Claude Code Opus')")
        await self.js("document.querySelector('.chip').click()")
        self.assertFalse(await self.js("!!document.querySelector('#model-agent')"))
        await self.js("document.querySelector('#model-model').focus()")
        await self.browser.cdp.send("Runtime.evaluate", {"expression": "window.arrive()"}, self.tab.session)
        await self.until("document.querySelectorAll('#model-agent option').length > 1")
        self.assertEqual(await self.js("document.activeElement.id"), "model-model")
        self.assertTrue(await self.js("(() => { const a = document.querySelector('.form').getBoundingClientRect(), b = document.querySelector('.chip').getBoundingClientRect(); return a.bottom <= b.top || a.top >= b.bottom; })()"), "it doesn't cover its button")

    async def test_a_model_saved_while_the_chats_are_read_again(self) -> None:
        await self.open("1")
        await self.js("document.querySelector('.chip').click()")
        # A list read before the choice was saved arrives before the answer does.
        slow = """(async () => {
            const real = window.fetch, before = await (await real('/api/chats')).text();
            let saving = false;
            window.fetch = async (url, ...more) => {
                if (saving && url === '/api/chats') return new Response(before, { headers: { 'Content-Type': 'application/json' } });
                if (!String(url).endsWith('/model')) return real(url, ...more);
                saving = true;
                const got = await real(url, ...more);
                await new Promise((done) => setTimeout(done, 2500));
                saving = false;
                return got;
            };
            document.body.dataset.slow = 'yes';
        })()"""
        await self.browser.cdp.send("Runtime.evaluate", {"expression": slow}, self.tab.session)
        await self.until("document.body.dataset.slow")
        await self.js("(() => { const s = window.old = document.querySelector('#model-model'); s.value = 'haiku'; s.dispatchEvent(new Event('change')); })()")
        await self.wait_for(lambda: (chats.get_chat("1").get("models") or {}).get("master"))
        await self.until("!window.old.isConnected && document.querySelector('#model-model')")
        self.assertEqual(await self.js("document.querySelector('#model-model').value"), "haiku")

    async def test_how_long_each_agent_worked(self) -> None:
        at = lambda second: {"at": (datetime.now(timezone.utc).replace(microsecond=0) - timedelta(seconds=600 - second)).isoformat()}  # noqa: E731
        self.write("3", [
            ("user", "you", "Go", at(0)), ("handoff", "implementer", "Write", at(10)), ("result", "implementer", "Done", at(70)),
            ("handoff", "tester", "Test", {**at(80), "batch": 2}), ("handoff", "reviewer", "Review", {**at(80), "batch": 2}),
            ("result", "tester", "Fine", at(90)), ("result", "reviewer", "Fine", at(110)), ("reply", "master", "All good", at(115)),
            ("user", "you", "Thanks", at(200)), ("reply", "master", "Sure", at(205)),
        ])
        await self.open("3")
        self.assertEqual(await self.js("document.querySelectorAll('.times').length"), 1, "one agent alone needs no bar")
        self.assertEqual(await self.js("document.querySelector('.times').getAttribute('aria-label')"),
                         "How long each agent worked: Master 0:10, Implementer 1:00, Master 0:10, Tester 0:10, Reviewer 0:30, Master 0:05")
        self.assertTrue(await self.js("document.querySelector('.times').previousElementSibling.innerText.includes('All good')"))
        wide = "[...document.querySelectorAll('.times > *')].map(e => Number(e.style.flexGrow))"
        self.assertEqual(await self.js(wide), [10, 60, 10, 30, 5])
        # An agent that was stopped and went on starts later in the bar. The wait is nobody's time.
        self.write("5", [
            ("user", "you", "Go", at(0)), ("handoff", "tester", "Test", {**at(10), "batch": 2}), ("handoff", "reviewer", "Review", {**at(10), "batch": 2}),
            ("result", "tester", "tester was stopped.", {**at(20), "outcome": "stopped"}), ("handoff", "tester", "Test", {**at(40), "again": True}),
            ("result", "reviewer", "Fine", {**at(50), "outcome": "finished"}), ("result", "tester", "tester was stopped.", {**at(60), "outcome": "stopped"}),
            ("handoff", "tester", "Test", {**at(90), "again": True}), ("result", "tester", "Fine", {**at(95), "outcome": "finished"}), ("reply", "master", "Ok", at(100)),
        ])
        await self.open("5")
        self.assertEqual(await self.js("[...document.querySelectorAll('.tl')].map(e => [...e.children].map(c => Number(c.style.flexGrow)))"), [[10, 40], [40, 10], [30, 20]])
        self.assertEqual(await self.js("[...document.querySelectorAll('.times > .tp')].map(e => e.innerText.replace(/\\s+/g, ' '))"), ["Master 0:10", "Tester 0:05", "Master 0:05"])
        await self.open("3")
        # While it runs, the bar grows.
        with chats.LOCK:
            chats.append_event("3", "user", "you", "More")
            chats.append_event("3", "handoff", "tester", "Test")
            self.working["3"] = {"who": "tester", "since": (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat(), "note": "", "queued": False, "all": [{"who": "tester", "since": None}]}
            chats.append_event("3", "handoff", "reviewer", "Review", batch=1)
        await self.until("document.querySelectorAll('.times').length === 2 && document.querySelector('.tp.now')")
        before = await self.js("Number(document.querySelector('.tp.now').style.flexGrow)")
        await self.until(f"Number(document.querySelector('.tp.now').style.flexGrow) > {before + 1}")

    async def test_rename_archive_and_delete(self) -> None:
        await self.open("3")
        await self.type("A draft")
        await self.js("document.querySelectorAll('.pick')[1].click()")
        await self.menu("Rename")
        await self.until("document.activeElement.id === 'dialog-field'")
        await self.type("Guides")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('[aria-current] b').innerText === 'Guides'")
        await self.js("document.querySelector('[aria-current]').dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 90, clientY: 300 }))")
        await self.menu("Archive")
        await self.until("document.querySelectorAll('.cr').length === 3")
        self.assertTrue(chats.get_chat("3")["archived"])
        more = "document.querySelectorAll('.pick')[1].click()"
        await self.js(more)
        await self.menu("Delete chat")
        await self.until("document.querySelector('dialog[open]')")
        await self.browser.press(self.tab, "Escape")
        await self.until("!document.querySelector('dialog')")
        self.assertEqual(chats.get_chat("3")["title"], "Guides")
        await self.js(more)
        await self.menu("Delete chat")
        await self.until("document.querySelector('dialog[open] .bad')")
        await self.js("document.querySelector('dialog .bad').click()")
        await self.until("location.hash === '#/new'")
        self.assertNotIn("3", [item["id"] for item in chats.list_chats()])
        self.assertNotIn("A draft", await self.js("localStorage['stationcrew.drafts'] || ''"))

    async def test_projects_fold(self) -> None:
        head = "document.querySelector('.grp .fold')"
        await self.js(f"{head}.click()")
        self.assertEqual(await self.js(f"[{head}.getAttribute('aria-expanded'), document.querySelectorAll('.cr').length]"), ["false", 2])
        # A folded project still shows the most urgent thing inside: a question, then a failure, then work.
        self.assertEqual(await self.js(f"{head}.querySelector('.st').getAttribute('aria-label')"), "Needs you")
        chats.update_chat("2", last_kind="reply")
        await self.until(f"{head}.querySelector('.st').getAttribute('aria-label') === 'Working'")
        await self.browser.navigate(self.tab, self.address)
        await self.until("document.querySelectorAll('.cr').length === 2")
        await self.js("(() => { const f = document.querySelector('.chats input'); f.value = 'csv'; f.dispatchEvent(new Event('input')); })()")
        self.assertEqual(await self.js("document.querySelectorAll('.cr').length"), 1)
        await self.js("(() => { const f = document.querySelector('.chats input'); f.value = ''; f.dispatchEvent(new Event('input')); })()")
        await self.js(f"{head}.click()")
        self.assertEqual(await self.js("document.querySelectorAll('.cr').length"), 4)

    async def test_a_project_shows_its_latest_chats(self) -> None:
        # A chat without a project can have "" as its folder, as well as none.
        self.chats = [*self.chats[:2], *(chat(10 + n, f"Docs {n}", "/home/me/docs") for n in range(1, 6)), chat(16, "Loose 1", ""), chat(17, "Loose 2", None)]
        group = "[...document.querySelectorAll('.chats section')].find(e => e.querySelector('.fold')?.innerText.includes({}))"
        docs, loose = group.format("'docs'"), group.format("'No project'")
        titles = f"[...{docs}.querySelectorAll('.cr b')].map(e => e.textContent).join()"
        more = f"{docs}.querySelector('.shown')"
        find = "(text => { const f = document.querySelector('.chats input'); f.value = text; f.dispatchEvent(new Event('input')); })"
        await self.until(f"{titles} === 'Docs 1,Docs 2,Docs 3'")
        self.assertEqual(await self.js(f"[{more}.hidden, {more}.innerText, {more}.ariaLabel, {more}.ariaExpanded]"), [False, "Show 2 more", "Show 2 more in docs", "false"])
        # Groups with two chats have no button, and no project has no button to add folders.
        self.assertEqual(await self.js(f"[...{loose}.querySelectorAll('.cr b')].map(e => e.textContent).join()"), "Loose 1,Loose 2")
        self.assertEqual(await self.js(f"[{loose}.querySelector('.shown').hidden, !!{loose}.querySelector('.addf')]"), [True, False])
        self.assertEqual(await self.js("document.querySelectorAll('.chats .shown:not([hidden])').length"), 1)
        # With the keyboard, and the button keeps the focus.
        await self.js(f"window.button = {more}; button.focus()")
        await self.browser.press(self.tab, "Enter")
        await self.until(f"{titles} === 'Docs 1,Docs 2,Docs 3,Docs 4,Docs 5'")
        self.assertEqual(await self.js(f"[{more}.innerText, {more}.ariaExpanded, document.activeElement === button && button === {more}]"), ["Show less", "true", True])
        # It stays so after a reload.
        await self.browser.navigate(self.tab, self.address)
        await self.until(f"{titles} === 'Docs 1,Docs 2,Docs 3,Docs 4,Docs 5'")
        await self.js(f"{more}.click()")
        await self.until(f"{titles} === 'Docs 1,Docs 2,Docs 3'")
        self.assertEqual(await self.js("localStorage['stationcrew.expanded']"), "[]")
        # A search shows every match, without a button.
        await self.js(f"{find}('docs')")
        await self.until(f"{titles} === 'Docs 1,Docs 2,Docs 3,Docs 4,Docs 5' && {more}.hidden")
        await self.js(f"{find}('')")
        await self.until(f"{titles} === 'Docs 1,Docs 2,Docs 3'")
        # The open chat and one that works stay in sight, and don't count.
        await self.open("14")
        await self.until(f"{titles} === 'Docs 1,Docs 2,Docs 3,Docs 4' && {more}.innerText === 'Show 1 more'")
        self.working["15"] = {"who": "master", "since": datetime.now(timezone.utc).isoformat(), "note": "", "queued": False, "all": [{"who": "master"}]}
        await self.until(f"{titles} === 'Docs 1,Docs 2,Docs 3,Docs 4,Docs 5' && {more}.hidden")
        # A folded project has no button.
        self.working.pop("15")
        await self.until(f"!{more}.hidden")
        await self.js(f"{docs}.querySelector('.fold').click()")
        await self.until(f"{titles} === '' && {more}.hidden")

    def ask(self, number: str, question: str, *options: str) -> None:
        with chats.LOCK:
            self.working.pop(number, None)
            chats.append_event(number, "ask", "master", question, question=question, options=list(options))

    async def test_answering_another_chat_with_the_keyboard(self) -> None:
        self.assertEqual(await self.js("document.querySelector('.att').getAttribute('aria-label')"), "1 chat needs you")
        await self.open("3")
        await self.type("A draft")
        self.ask("1", "Include refunds?", "Yes", "No")
        await self.until("document.querySelector('.att').innerText.trim() === '2'")
        await self.until("document.querySelector('[role=alert].sr').textContent === 'Master asks in CSV export: Include refunds?'")
        # From the list, without leaving the open chat.
        await self.js("document.querySelector('.att').focus()")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.activeElement.closest('.needs')")
        self.assertEqual(await self.js("document.querySelectorAll('.needs .card').length"), 2)
        self.assertEqual(await self.js("document.activeElement.innerText"), "Yes")
        await self.browser.press(self.tab, "Tab")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('.toast')?.innerText.includes('Answer sent to Master in CSV export')")
        self.assertEqual(self.sent, [("1", "No")])
        # The next question is ready. Its own words this time; an update must not disturb them.
        await self.until("document.querySelectorAll('.needs .card').length === 1 && document.activeElement.closest('.needs .card')")
        await self.browser.press(self.tab, "Enter")
        await self.type("Only ")
        chats.append_event("3", "reply", "master", "Meanwhile")
        await self.until("document.querySelector('.log').innerText.includes('Meanwhile')")
        await self.type("admins")
        await self.browser.press(self.tab, "Enter")
        await self.until("!document.querySelector('.needs') && document.activeElement.tagName === 'TEXTAREA'")
        self.assertEqual(self.sent[-1], ("2", "Only admins"))
        self.assertEqual(await self.js("[location.hash, document.activeElement.value]"), ["#/chat/3", "A draft"])
        self.assertEqual(await self.js("document.querySelector('.att').getAttribute('aria-label')"), "No chat needs you")

    async def test_going_to_the_next_question(self) -> None:
        await self.browser.key(self.tab, ".", "Period", 190, 2)
        await self.until("location.hash === '#/chat/2' && document.activeElement.closest('.log .card')")
        await self.browser.press(self.tab, "Enter")
        await self.type("Yes")
        await self.browser.press(self.tab, "Escape")
        self.assertEqual(await self.js("[document.activeElement.innerText.trim(), document.querySelectorAll('.log .card input').length]"), ["Write an answer", 0])
        await self.browser.press(self.tab, "Enter")
        await self.type("Yes, everyone")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('.log .said')?.innerText === 'You told Master: Yes, everyone' && document.activeElement.tagName === 'TEXTAREA'")
        await self.browser.key(self.tab, ".", "Period", 190, 2)
        await self.until("document.querySelector('.toast')?.innerText.includes('No chat needs you')")

    async def test_failures_and_trying_again(self) -> None:
        self.write("3", [("user", "you", "Update the docs"), ("handoff", "tester", "Check")])
        await self.open("3")
        chats.append_event("3", "stopped", "master", "tester failed: no Chrome", outcome="failed")
        await self.until("document.querySelector('[role=alert].sr').textContent === 'Master failed in Docs: tester failed: no Chrome.'")
        await self.js("document.querySelector('.log .card.fail button').click()")
        await self.until("!document.querySelector('.log .card.fail button')")
        # Nothing had begun here, so the request itself goes out again.
        self.write("5", [("user", "you", "Quick question"), ("stopped", "master", "Not signed in", {"outcome": "failed"})])
        chats.update_chat("5", last_outcome="failed", unread=1)
        await self.until("document.querySelector('.att').innerText.trim() === '2'")
        await self.open("5")
        await self.until("document.querySelector('.att').innerText.trim() === '1'")
        await self.js("document.querySelector('.log .card.fail button').click()")
        await self.until("!document.querySelector('.log .card.fail button')")
        self.assertEqual(self.sent, [("3", "Try again"), ("5", "Quick question")])
        self.assertEqual(self.tagged, [["again"], ["again"]])  # what was tagged goes along

    async def test_news_is_said_once_and_together(self) -> None:
        await self.open("3")
        await self.js("""window.heard = []; new MutationObserver(() => { const s = document.querySelector('[role=status].sr').textContent; if (s) heard.push(s); }).observe(document.querySelector('[role=status].sr'), { childList: true, characterData: true, subtree: true })""")
        with chats.LOCK:
            chats.append_event("3", "handoff", "tester", "Check")
            chats.append_event("3", "result", "tester", "Fine", outcome="finished")
            chats.append_event("3", "reply", "master", "All **good**")
        await self.until("heard.length")
        await asyncio.sleep(2.2)
        self.assertEqual(await self.js("heard"), ["Tester finished in Docs. New reply in Docs: All good."])

    async def test_undo_and_stopping(self) -> None:
        await self.open("3")
        chip = "document.querySelectorAll('.pick')[1].click()"
        await self.js(chip)
        await self.menu("Archive")
        await self.until("document.querySelector('.toast')?.innerText.includes('Archived Docs')")
        self.assertTrue(chats.get_chat("3")["archived"])
        await self.js("[...document.querySelectorAll('.toast button')].find(e => e.innerText === 'Undo').click()")
        await self.until("document.querySelectorAll('.cr').length === 4 && !document.querySelector('.toast')")
        self.assertFalse(chats.get_chat("3")["archived"])
        await self.open("1")
        await self.js(chip)
        await self.menu("Stop")
        await self.until("document.querySelector('.toast')?.innerText.includes('Stopped 2 agents')")
        self.assertEqual(await self.js("[...document.querySelectorAll('.toast button')].map(e => e.getAttribute('aria-label') || e.innerText)"), ["Resume", "Dismiss"])
        # It stays while it is used, and leaves by itself afterwards.
        await self.js("document.querySelector('.toast button').focus()")
        await asyncio.sleep(8.5)
        self.assertEqual(await self.js("document.querySelectorAll('.toast').length"), 1)
        await self.js("document.querySelector('textarea').focus()")
        await self.until("!document.querySelector('.toast')", 12)

    async def test_search_and_the_other_shortcuts(self) -> None:
        selected = "document.querySelector('.pal [aria-selected=true]')?.innerText"
        await self.browser.press(self.tab, "Control+k")
        await self.until("document.activeElement.closest('.pal')")
        await self.type("doc")
        await self.until(f"{selected}?.startsWith('Docs')")
        await self.browser.press(self.tab, "Enter")
        await self.until("location.hash === '#/chat/3' && !document.querySelector('dialog') && document.activeElement.tagName === 'TEXTAREA'")
        await self.browser.press(self.tab, "Control+k")
        await self.type("zzz")
        await self.until("document.querySelector('.pal').innerText.includes('Nothing matches')")
        await self.browser.press(self.tab, "Escape")
        await self.until("!document.querySelector('dialog') && document.activeElement.tagName === 'TEXTAREA'")
        await self.browser.press(self.tab, "Control+k")
        await self.type("dark")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.documentElement.dataset.theme === 'dark'")
        await self.browser.key(self.tab, "/", "Slash", 191, 2)
        await self.until("document.querySelector('dialog[open] .keys')")
        await self.browser.press(self.tab, "Escape")
        await self.until("!document.querySelector('dialog')")
        await self.js("document.querySelector('textarea').focus()")
        await self.browser.press(self.tab, "F6")
        await self.until("document.activeElement.getAttribute('aria-current') === 'page'")
        await self.browser.press(self.tab, "Shift+F6")
        await self.until("document.activeElement.tagName === 'TEXTAREA'")

    def member(self, number: str, alias: str, *lines: str) -> str:
        """Add an agent to a chat, with these lines in its log. NAME stands for its own name."""
        name = f"{alias}-c{number}"
        if alias not in agents.chat_members(number):
            agents.add_chat_member(number, alias, "claude", role=alias)
        for line in lines:
            agents.append_log(name, f"[10:20:30] {line.replace('NAME', name)}")
        return name

    async def three_agents(self) -> None:
        self.write("1", [("user", "you", "Go"), ("handoff", "tester", "First test"), ("result", "tester", "Good", {"outcome": "finished"}), ("handoff", "implementer", "Write it"),
                         ("result", "implementer", "implementer failed: no disk", {"outcome": "failed"}), ("handoff", "tester", "Second test")])
        self.member("1", "tester", "YOU: First test", *[f"tool: Bash: step {n}" for n in range(60)], "NAME: Good", "DONE", "YOU: Second **test**", "tool: Bash: npm test")
        self.member("1", "implementer", "YOU: Write it", "ERROR: no disk")
        await self.open("1")

    def act(self, action: str) -> Any:
        """Stands in for what the server does with one agent."""
        def done(number: str, alias: str, *more: str) -> str | None:
            if self.send_error:
                raise agents.AgentError(self.send_error)
            self.acted.append((action, number, alias, *more))
            with chats.LOCK:
                now = self.working.get(number)
                left = [item for item in (now or {}).get("all", []) if item["who"] != alias]
                self.jobs[number] = [job for job in self.jobs.get(number, []) if job["who"] != alias]
                if action == "stop":
                    chats.append_event(number, "result", alias, f"{alias} was stopped.", outcome="stopped", files=["src/a.ts"])
                    self.jobs[number].append({"who": alias, "state": "stopped", "restarted": False})
                elif action in {"resume", "give"}:
                    who = more[0] if more else alias
                    chats.append_event(number, "handoff", who, "Second test", again=True)
                    left.append({"who": who, "since": datetime.now(timezone.utc).isoformat(), "note": ""})
                self.working[number] = {**left[0], "queued": False, "all": left} if left else None
            return more[0] if more else None
        return done

    def agents_can(self) -> None:
        for name in ("stop", "resume", "give", "skip"):
            patch = mock.patch.object(agents, f"{name}_job", side_effect=self.act(name))
            patch.start()
            self.addCleanup(patch.stop)

    async def test_stopping_one_agent_and_going_on(self) -> None:
        self.agents_can()
        # The page has read the team already.
        agents.save_preset("implementer", "claude", "implementer", "", parallel=False)
        await self.browser.navigate(self.tab, "about:blank")
        await self.browser.navigate(self.tab, f"{self.address}#/chat/1")
        self.write("1", [("user", "you", "Go"), ("handoff", "tester", "Second test", {"batch": 2}), ("handoff", "researcher", "Look", {"batch": 2})])
        self.member("1", "tester")
        self.member("1", "researcher")
        await self.open("1")
        toast = "document.querySelector('.toast')?.innerText || ''"
        await self.until("document.querySelector('.runs [aria-label=\"Stop Tester\"]')")
        await self.js("document.querySelector('.runs [aria-label=\"Stop Tester\"]').click()")
        await self.until(f"({toast}).includes('Stopped Tester') && document.querySelector('.card.halt')")
        self.assertEqual(await self.js("[...document.querySelectorAll('.runs .st')].map(e => e.getAttribute('aria-label'))"), ["Stopped", "Working"])
        card = await self.js("document.querySelector('.card.halt').innerText")
        for part in ("Stopped: Tester", "Second test", "src/a.ts", "Resume", "Give to another agent", "Go on without it"):
            self.assertIn(part, card)
        self.assertEqual(await self.js("document.activeElement.tagName"), "TEXTAREA")
        await self.js("[...document.querySelectorAll('.toast button')].find(e => e.innerText === 'Resume').click()")
        await self.until("!document.querySelector('.card.halt') && document.querySelectorAll('.runs li').length === 3")
        # The same from the crew, and then to another agent.
        await self.js("document.querySelector('[aria-label=Crew]').click()")
        await self.until("document.querySelector('.li [aria-label=\"Stop Tester\"]')")
        await self.js("document.querySelector('.li [aria-label=\"Stop Tester\"]').click()")
        await self.until("document.querySelector('.li [aria-label=\"Resume: Tester\"]:not([hidden])')")
        self.assertFalse(await self.js("document.documentElement.scrollWidth > innerWidth"))
        await self.js("document.querySelector('.li [aria-label=\"More for Tester\"]').click()")
        await self.until("document.querySelector('[role=menu]')")
        items = await self.js("[...document.querySelectorAll('[role=menu] button')].map(e => e.innerText.trim())")
        self.assertEqual(items[:2], ["Go on without it", "Open full run"])
        self.assertIn("Implementer", items)
        self.assertNotIn("Tester", items)
        self.assertNotIn("Master", items)
        # The researcher is still working, and the implementer may only work alone.
        self.assertEqual(await self.js("[...document.querySelectorAll('[role=menu] button:disabled')].map(e => e.innerText.trim())"), ["Implementer"])
        await self.menu("Planner")
        await self.until("[...document.querySelectorAll('.runs li')].at(-1).innerText.includes('Planner')")
        self.assertEqual(self.acted, [("stop", "1", "tester"), ("resume", "1", "tester"), ("stop", "1", "tester"), ("give", "1", "tester", "planner")])

    async def test_agents_ask_while_another_works(self) -> None:
        self.agents_can()
        def answered(number: str, alias: str, text: str, asked: int, files: list[str]) -> None:
            if self.send_error:
                raise agents.AgentError(self.send_error)
            self.acted.append(("answer", number, alias, text, asked))
            with chats.LOCK:
                self.jobs[number] = [job for job in self.jobs[number] if job["who"] != alias]
                chats.append_event(number, "answer", "you", text, to=alias)
                chats.append_event(number, "handoff", alias, "Go on", again=True)
                self.working[number]["all"].append({"who": alias, "since": datetime.now(timezone.utc).isoformat(), "note": ""})
        patch = mock.patch.object(agents, "answer_job", side_effect=answered)
        patch.start()
        self.addCleanup(patch.stop)
        batch = {"batch": 3}
        self.write("1", [("user", "you", "Go"), ("handoff", "tester", "Test", batch), ("handoff", "researcher", "Look", batch), ("handoff", "planner", "Plan", batch)])
        for who in ("tester", "researcher", "planner"):
            self.member("1", who)
        await self.open("5")
        def ask(who: str, text: str, *options: str) -> None:
            with chats.LOCK:
                n = chats.append_event("1", "ask", who, text, question=text, options=list(options))["n"]
                self.jobs["1"] = [*self.jobs.get("1", []), {"who": who, "state": "asking", "restarted": False, "text": text, "options": list(options), "asked": n}]
                self.working["1"]["all"] = [item for item in self.working["1"]["all"] if item["who"] != who]
        self.working["1"]["all"].append({**self.working["1"]["all"][0], "who": "planner"})
        with chats.LOCK:
            ask("tester", "Which **browser**?", "Chrome", "Firefox")
            ask("researcher", "How deep?")
        # Both are said and shown, with another chat open.
        await self.until("(e => e.includes('Tester asks in CSV export: Which browser?') && e.includes('Researcher asks in CSV export: How deep?'))(document.querySelector('[role=alert].sr').textContent)")
        row = "document.querySelector('.cr a[href=\"#/chat/1\"]')"
        self.assertEqual(await self.js(f"[{row}.querySelector('.st').getAttribute('aria-label'), {row}.querySelector('.now').innerText]"), ["Needs you", "Tester: Which browser?"])
        # Answered from there, with only the keyboard.
        await self.js("document.querySelector('.att').focus()")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.activeElement.closest('.needs .card')")
        self.assertEqual(await self.js("[...document.querySelectorAll('.needs .card h3')].map(e => e.innerText)"), ["Tester asks", "Researcher asks", "Master asks"])
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelectorAll('.needs .card').length === 2 && document.activeElement.closest('.needs .card')")
        self.assertEqual([item[:4] for item in self.acted], [("answer", "1", "tester", "Chrome")])
        await self.browser.press(self.tab, "Escape")
        # In the chat, the open question stays at the end, and the answered one is part of the conversation.
        await self.open("1")
        await self.until("document.querySelectorAll('.log .card').length === 1")
        self.assertIn("You told Tester: Chrome", await self.js("document.querySelector('.log').innerText"))
        self.assertEqual(await self.js("[...document.querySelectorAll('.runs .st')].map(e => e.getAttribute('aria-label'))"), ["Finished", "Needs you", "Working", "Working"])
        self.assertTrue(await self.js("!!(document.querySelector('.log .card').compareDocumentPosition([...document.querySelectorAll('.runs')].at(-1)) & 2)"))
        # The crew leads to the question.
        await self.js("document.querySelector('[aria-label=Crew]').click()")
        await self.until("document.querySelector('.li [aria-label=\"Answer: Researcher\"]:not([hidden])')")
        self.assertIn("How deep?", await self.js("document.querySelector('.li [aria-label=\"Answer: Researcher\"]').closest('.li').innerText"))
        await self.js("document.querySelector('.li [aria-label=\"Answer: Researcher\"]').click()")
        await self.until("document.activeElement.closest('.log .card')")
        # What is typed survives a refusal and news from the others.
        await self.browser.press(self.tab, "Enter")
        await self.until("document.activeElement.matches('.log .card input')")
        await self.type("Two levels")
        chats.append_event("1", "note", "controller", "Something else happened.")
        await self.until("document.querySelector('.log').innerText.includes('Something else')")
        self.assertEqual(await self.js("document.activeElement.value"), "Two levels")
        self.send_error = "This question was already answered."
        await self.browser.press(self.tab, "Enter")
        await self.until("document.body.innerText.includes('already answered')")
        self.send_error = ""
        await self.until("!document.querySelector('.log .card input').disabled")
        self.assertEqual(await self.js("document.querySelector('.log .card input').value"), "Two levels")
        await self.js("document.querySelector('.log .card input').focus()")
        await self.browser.press(self.tab, "Enter")
        await self.until("!document.querySelector('.log .card')")
        self.assertEqual([item[:4] for item in self.acted][1:], [("answer", "1", "researcher", "Two levels")])
        self.assertFalse(await self.js("document.documentElement.scrollWidth > innerWidth"))

    async def test_a_signed_out_provider(self) -> None:
        self.agents_can()
        def go_on(alias: str) -> None:
            self.jobs["1"] = [job for job in self.jobs["1"] if job["who"] != alias]
            chats.append_event("1", "handoff", alias, "Go on", again=True)
            self.working["1"]["all"].append({"who": alias, "since": datetime.now(timezone.utc).isoformat(), "note": ""})
        def swapped(number: str, alias: str, provider: str) -> None:
            self.acted.append(("swap", number, alias, provider))
            with chats.LOCK:
                go_on(alias)
        def signed_in(ready: set[str], number: str | None = None) -> None:
            with chats.LOCK:
                for job in self.jobs.get("1", []):
                    if job.get("provider") in ready:
                        go_on(job["who"])
        for name, value in (("swap_provider", swapped), ("go_on_signed_in", signed_in)):
            patch = mock.patch.object(agents, name, side_effect=value)
            patch.start()
            self.addCleanup(patch.stop)
        batch = {"batch": 3}
        self.write("1", [("user", "you", "Go"), ("handoff", "tester", "Test", batch), ("handoff", "researcher", "Look", batch), ("handoff", "planner", "Plan", batch)])
        for who in ("tester", "researcher", "planner"):
            self.member("1", who)
        await self.open("1")
        def pause(*names: str) -> None:
            with chats.LOCK:
                for who in names:
                    chats.append_event("1", "result", who, f"{who} is paused, because Codex is signed out.", outcome="paused")
                self.jobs["1"] = [{"who": who, "state": "sign", "restarted": False, "provider": "codex"} for who in names]
                self.working["1"]["all"] = [{**self.working["1"]["all"][0], "who": "planner"}]
        pause("tester", "researcher")
        card = "document.querySelector('.log .card')"
        await self.until(card)
        text = await self.js(f"{card}.innerText")
        for part in ("Codex is signed out", "Tester, Researcher are paused", "Sign in", "Use Claude Code instead"):
            self.assertIn(part, text)
        self.assertNotIn("Cursor", text)  # not installed
        self.assertEqual(await self.js("[...document.querySelectorAll('.runs .st')].map(e => e.getAttribute('aria-label'))"), ["Sign-in needed", "Sign-in needed", "Working"])
        row = "document.querySelector('.cr a[href=\"#/chat/1\"]')"
        self.assertEqual(await self.js(f"[{row}.querySelector('.st').getAttribute('aria-label'), {row}.querySelector('.now').innerText]"), ["Sign-in needed", "Codex is signed out"])
        self.assertEqual(await self.js("document.querySelector('.att').innerText.trim()"), "2")
        # Another provider, for both of them.
        await self.js(f"[...{card}.querySelectorAll('button')].find(e => e.innerText.startsWith('Use Claude')).click()")
        await self.until(f"!{card}")
        self.assertEqual(self.acted, [("swap", "1", "tester", "claude"), ("swap", "1", "researcher", "claude")])
        # Signing in, from the list of chats that need the user. It goes on by itself.
        pause("tester")
        await self.until("document.querySelector('.att').innerText.trim() === '2'")
        await self.js("document.querySelector('.att').click()")
        await self.until("document.querySelector('.needs .card .pri')")
        await self.js("document.querySelector('.needs .card .pri').click()")
        await self.until("document.querySelector('.needs .card')?.innerText.includes('Waiting for your browser')")
        self.assertEqual(self.signed, ["codex"])
        self.assertFalse(await self.js("document.querySelector('.needs .card .pri').disabled"), "the window may have been closed")
        self.assertFalse(await self.js("document.documentElement.scrollWidth > innerWidth"))
        self.states["codex"] = "ready"
        await self.until("document.querySelector('.att').innerText.trim() === '1' && !document.querySelector('.log .card')", 15)

    async def test_an_agent_without_a_sign_of_life(self) -> None:
        self.agents_can()
        for name, action in (("keep_waiting", "wait"), ("restart_agent", "restart")):
            def done(number: str, alias: str, action: str = action) -> None:
                self.acted.append((action, number, alias))
                for item in self.working[number]["all"]:
                    item.pop("silent", None)
            patch = mock.patch.object(agents, name, side_effect=done)
            patch.start()
            self.addCleanup(patch.stop)
        self.write("1", [("user", "you", "Go"), ("handoff", "tester", "Second test", {"batch": 2}), ("handoff", "researcher", "Look", {"batch": 2})])
        self.member("1", "tester")
        self.member("1", "researcher")
        await self.open("1")
        tester = self.working["1"]["all"][0]
        tester.update(silent=605, doing="Bash: npm test")
        card = "document.querySelector('.log .card.quiet')"
        await self.until(card)
        text = await self.js(f"{card}.innerText")
        for part in ("Tester: no sign of life for 10 min", "Bash: npm test", "Keep waiting", "Restart", "Give to another agent"):
            self.assertIn(part, text)
        row = "document.querySelector('.cr a[href=\"#/chat/1\"]')"
        self.assertEqual(await self.js(f"[{row}.querySelector('.st').getAttribute('aria-label'), {row}.querySelector('.now').innerText]"), ["Needs you", "Tester: no sign of life for 10 min"])
        self.assertEqual(await self.js("document.querySelector('.att').innerText.trim()"), "2")
        # The minutes go up without the buttons losing the keyboard.
        await self.js(f"{card}.querySelectorAll('button')[1].focus()")
        tester["silent"] = 725
        await self.until(f"{card}.innerText.includes('12 min')")
        self.assertEqual(await self.js("document.activeElement.innerText"), "Restart")
        await self.js("document.activeElement.click()")
        await self.until(f"!{card}")
        # The crew offers the same.
        tester["silent"] = 605
        await self.js("document.querySelector('[aria-label=Crew]').click()")
        await self.until("document.querySelector('.li [aria-label=\"Restart: Tester\"]:not([hidden])')")
        self.assertEqual(await self.js("[...document.querySelectorAll('.work .li')].filter(e => e.querySelector('.st').getAttribute('aria-label') === 'Needs you').map(e => e.querySelector('.open span').innerText)"), ["No sign of life for 10 min"])
        self.assertFalse(await self.js("document.documentElement.scrollWidth > innerWidth"))
        await self.js("document.querySelector('.li [aria-label=\"More for Tester\"]').click()")
        await self.menu("Keep waiting")
        await self.until(f"!{card}")
        # And so does the list of chats that need the user. The master's work can't be given away.
        self.working["1"]["all"] = [{"who": "master", "since": tester["since"], "note": "", "silent": 660, "doing": ""}]
        await self.until("document.querySelector('.att').innerText.trim() === '2'")
        await self.js("document.querySelector('.att').click()")
        await self.until("document.querySelector('.needs .card.quiet')")
        self.assertNotIn("Give to", await self.js("document.querySelector('.needs .card.quiet').innerText"))
        await self.js("document.querySelector('.needs .card.quiet .pri').click()")
        await self.until("document.querySelector('.att').innerText.trim() === '1'")
        self.assertEqual(self.acted, [("restart", "1", "tester"), ("wait", "1", "tester"), ("wait", "1", "master")])

    async def test_restarting_stuck_agents_can_be_switched_on(self) -> None:
        await self.open("1")
        await self.manage("Settings", "Agents")
        switch = "document.querySelector('.manage .sw')"
        await self.until(switch)
        self.assertEqual(await self.js(f"{switch}.getAttribute('aria-checked')"), "false")
        await self.js(f"{switch}.click()")
        await self.wait_for(lambda: agents.load_config().get("restart_silent") is True)
        await self.js(f"{switch}.click()")
        await self.wait_for(lambda: agents.load_config().get("restart_silent") is False)

    async def test_a_request_that_a_restart_cut_off(self) -> None:
        self.agents_can()
        with chats.LOCK:
            self.write("3", [("user", "you", "Go"), ("handoff", "tester", "Check"), ("result", "tester", "stationcrew restarted while tester was working.", {"outcome": "interrupted"})])
            self.jobs["3"] = [{"who": "tester", "state": "stopped", "restarted": True}]
        await self.until("document.querySelector('.att').innerText.trim() === '2'")
        row = "document.querySelector('.cr a[href=\"#/chat/3\"]')"
        self.assertEqual(await self.js(f"[{row}.querySelector('.st').getAttribute('aria-label'), {row}.querySelector('.now').innerText]"), ["Stopped", "Stopped: Tester"])
        await self.js("document.querySelector('.att').click()")
        await self.until("document.querySelector('.needs .card.halt')")
        self.assertIn("stationcrew restarted while Tester was working", await self.js("document.querySelector('.needs .card.halt').innerText"))
        # What can't be done says why, and the buttons work again.
        self.send_error = "tester has moved on already."
        await self.js("document.querySelector('.needs .card.halt .pri').click()")
        await self.until("document.querySelector('.notice, [role=alert]:not(.sr)')?.innerText.includes('moved on') || document.body.innerText.includes('moved on already')")
        self.assertFalse(await self.js("document.querySelector('.needs .card.halt .pri').disabled"))
        self.send_error = ""
        await self.js("document.querySelector('.needs .card.halt .pri').click()")
        await self.until("document.querySelector('.att').innerText.trim() === '1'")
        self.assertEqual(self.acted, [("resume", "3", "tester")])

    async def test_a_long_chat_never_moves_the_page(self) -> None:
        """The top bar was gone and there was a gap at the bottom: names that only a screen reader reads made the page as tall as the chat."""
        answer = "\n\n".join(f"Paragraph {n}." for n in range(12))
        self.write("1", [event for n in range(12) for event in (("user", "you", f"Question {n}"), ("reply", "master", answer))])
        for width in (1440, 390):
            await self.size(width)
            await self.open("1")
            await self.until("document.querySelectorAll('.log .ai').length === 12")
            self.assertEqual(await self.js("document.documentElement.scrollHeight - innerHeight"), 0, width)
            await self.js("[...document.querySelectorAll('.log > *')].at(-1).scrollIntoView({ block: 'start' })")
            self.assertEqual(await self.js("(e => [e.top, e.bottom - innerHeight])(document.body.getBoundingClientRect())"), [0, 0], width)

    async def test_the_crew_and_a_full_run(self) -> None:
        await self.three_agents()
        await self.js("document.querySelector('[aria-label=Crew]').click()")
        await self.until("document.querySelectorAll('.work .li').length > 3")
        rows = await self.js("[...document.querySelectorAll('.work .li')].map(e => [e.querySelector('.st').getAttribute('aria-label'), e.querySelector('b').innerText, e.querySelector('.open span').innerText])")
        self.assertEqual(rows[:2], [["Failed", "Implementer", "implementer failed: no disk"], ["Working", "Tester", "Second test"]])
        self.assertEqual({row[0] for row in rows[2:]}, {"Idle"})
        self.assertIn("Master", [row[1] for row in rows])
        await self.js("[...document.querySelectorAll('.fc')].find(e => e.getAttribute('aria-label') === 'Failed: 1').click()")
        self.assertEqual(await self.js("document.querySelectorAll('.work .li').length"), 1)
        await self.js("document.querySelector('.fc').click()")
        # A run opens as a tab, at the task that was pressed.
        await self.js("document.querySelector('.job').click()")
        await self.until("document.querySelectorAll('.steps .told').length === 2")
        top = "document.querySelectorAll('.steps .told')[%d].getBoundingClientRect().top - document.querySelector('.steps').getBoundingClientRect().top"
        self.assertTrue(await self.js(f"0 <= {top % 0} && {top % 0} < 40"))
        await self.js("[...document.querySelectorAll('.job')].at(-1).click()")
        await self.until("(e => e.scrollHeight - e.scrollTop - e.clientHeight < 5)(document.querySelector('.steps'))")
        self.assertEqual(await self.js("document.querySelectorAll('.work:not(.manage) [role=tab]').length"), 2, "the same run opened twice")
        self.assertEqual(await self.js("document.querySelectorAll('.steps strong').length"), 1)
        # New steps are added below, and the old ones stay the same elements.
        await self.js("window.kept = document.querySelector('.steps .told')")
        self.member("1", "tester", "NAME: Nearly <b>there</b>", "tool: Bash: npm run last")
        await self.until("document.querySelector('.steps').innerText.includes('npm run last')")
        self.assertTrue(await self.js("kept === document.querySelector('.steps .told') && document.querySelector('.steps').innerText.includes('Nearly <b>there</b>')"))
        self.assertTrue(await self.js("(e => e.scrollHeight - e.scrollTop - e.clientHeight < 5)(document.querySelector('.steps'))"))
        # A chat from before there were logs still shows its messages.
        self.write("3", [("user", "you", "Hi"), ("handoff", "planner", "Plan it"), ("result", "planner", "The plan"), ("reply", "master", "Ok")])
        await self.open("3")
        await self.js("document.querySelector('.job').click()")
        await self.until("document.querySelector('.steps')?.innerText.includes('Plan it') && document.querySelector('.steps').innerText.includes('The plan')")

    async def test_panes_come_back_after_a_restart(self) -> None:
        await self.size(1440)
        await self.three_agents()
        tabs = "[...document.querySelectorAll('.pane')].filter(e => e.offsetParent).map(e => [...e.querySelectorAll('[role=tab]')].map(b => b.innerText + (b.getAttribute('aria-selected') === 'true' ? '*' : '')))"
        await self.js("document.querySelector('[aria-label=Crew]').click()")
        await self.js("document.querySelectorAll('.job')[1].click()")
        await self.js("document.querySelectorAll('.job')[0].click()")
        self.assertEqual(await self.js(tabs), [["Crew", "Implementer", "Tester*"]])
        await self.until("document.activeElement.innerText === 'Tester'")
        await self.browser.press(self.tab, "ArrowLeft")
        await self.until("document.activeElement.innerText === 'Implementer'")
        await self.js("document.querySelector('.pane .acts > :last-child').click()")
        await self.menu("Move tab to a lower pane")
        self.assertEqual(await self.js(tabs), [["Crew", "Tester*"], ["Implementer*"]])
        # The sizes change with the arrow keys, within limits.
        width = "document.querySelector('.chat').offsetWidth"
        self.assertEqual(await self.js(width), 440)
        await self.js("document.querySelector('.grip.v').focus()")
        await self.browser.press(self.tab, "ArrowRight")
        self.assertEqual(await self.js(f"[{width}, document.activeElement.getAttribute('aria-valuenow')]"), [460, "460"])
        await self.js("document.querySelector('.seam').focus()")
        await self.browser.press(self.tab, "ArrowUp")
        self.assertEqual(await self.js("[document.querySelector('.pane ~ .pane').offsetHeight, document.querySelector('.work').offsetHeight]"), [397, 754])
        await self.type("")
        await self.js("document.querySelector('textarea').focus()")
        await self.type("Not sent")
        end = time.monotonic() + 5
        while views.load().get("1", {}).get("draft") != "Not sent" and time.monotonic() < end:
            await asyncio.sleep(0.05)
        # A browser that knows nothing gets all of it from the server, without the tab of an agent that is gone.
        saved = views.load()["1"]
        self.assertEqual((saved["layout"]["wide"], [(pane["tabs"], pane["on"]) for pane in saved["layout"]["panes"]]), (False, [(["crew", "run:tester"], 1), (["run:implementer"], 0)]))
        saved["layout"]["panes"][0]["tabs"].append("run:gone")
        views.save("1", **saved)
        await self.browser.navigate(self.tab, "about:blank")
        await self.browser.cdp.send("Storage.clearDataForOrigin", {"origin": self.address.rsplit("/", 1)[0], "storageTypes": "local_storage"}, self.tab.session)
        await self.browser.navigate(self.tab, f"{self.address}#/chat/1")
        await self.until("document.querySelectorAll('.work:not(.manage) [role=tab]').length === 3")
        self.assertEqual(await self.js(tabs), [["Crew", "Tester*"], ["Implementer*"]])
        self.assertEqual(await self.js("document.querySelector('textarea').value"), "Not sent")
        # Closing a pane can be undone. Closing the last tab gives the chat the full width again.
        await self.js("document.querySelector('.pane ~ .pane .acts > :last-child').click()")
        await self.menu("Close pane")
        await self.until("document.querySelector('.toast')")
        self.assertEqual(await self.js(tabs), [["Crew", "Tester*"]])
        await self.js("[...document.querySelectorAll('.toast button')].find(e => e.innerText === 'Undo').click()")
        self.assertEqual(await self.js(tabs), [["Crew", "Tester*"], ["Implementer*"]])
        for _ in range(3):
            await self.browser.press(self.tab, "Delete")
        await self.until("!document.querySelector('.work').offsetParent && document.activeElement.tagName === 'TEXTAREA'")

    async def test_full_width_and_narrow_windows(self) -> None:
        await self.size(1440)
        await self.open("2")
        await self.js("document.querySelector('[aria-label=Crew]').click()")
        await self.js("document.querySelector('[aria-label=\"Full width, chat below\"]').click()")
        # The open question is answered from the chat below the work.
        await self.until("document.querySelector('.docked .card') && !document.querySelector('.log').offsetParent")
        self.assertTrue(await self.js("document.querySelector('.work').getBoundingClientRect().bottom <= document.querySelector('.chat').getBoundingClientRect().top + 1"))
        await self.js("document.querySelector('.docked .card button').click()")
        await self.type("Yes")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('.docked .last')?.innerText.includes('Master is working')")
        self.assertEqual(self.sent, [("2", "Yes")])
        await self.js("document.querySelector('.last').click()")
        await self.until("document.querySelector('.log').offsetParent && document.querySelector('.work').offsetParent")
        shown = "getComputedStyle(document.querySelector('.chats')).display !== 'none'"
        for width, both, beside in ((1440, True, True), (1100, True, False), (800, False, False), (390, False, False)):
            await self.size(width)
            await self.until(f"({shown}) === {str(beside).lower()} && !!document.querySelector('.work').offsetParent === {str(both).lower()}")
            self.assertTrue(await self.js("!!document.querySelector('.log').offsetParent && document.documentElement.scrollWidth <= innerWidth"), width)
        # One at a time: the tool buttons switch.
        await self.js("document.querySelector('[aria-label=Crew]').click()")
        await self.until("document.querySelector('.work').offsetParent && document.querySelector('.docked .last').offsetParent")
        self.assertTrue(await self.js("document.documentElement.scrollWidth <= innerWidth"))
        self.assertTrue(await self.js("document.querySelector('.ib.go').getBoundingClientRect().right <= document.querySelector('.comp form').getBoundingClientRect().right"))
        await self.js("document.querySelector('.tooling button').click()")
        await self.until("!document.querySelector('.work').offsetParent && document.querySelector('.log').offsetParent")

    STEPS = "[...document.querySelectorAll('.flow .step')].map(e => [e.querySelector('b').innerText, e.className.split(' ')[1]].join(' '))"

    def flow(self) -> None:
        """A request with a task that is sent back, two agents at once, and a question."""
        done = {"outcome": "finished"}
        self.write("1", [
            ("user", "you", "Export invoices as a PDF"),
            ("handoff", "researcher", "Compare the PDF libraries\nand their size", {"runtime": "claude"}), ("result", "researcher", "## Three libraries\nThe small one is enough.", done),
            ("handoff", "implementer", "Write the export", {"runtime": "codex"}), ("result", "implementer", "Written.\nSTATUS: fix_done", done),
            ("handoff", "tester", "Test the export", {"runtime": "claude", "by": "implementer"}), ("result", "tester", "December lands in January.\nSTATUS: fix_requested", done),
            ("handoff", "implementer", "Fix the reported bugs", {"runtime": "codex", "by": "tester", "returned": True}), ("result", "implementer", "Fixed.", done),
            ("handoff", "tester", "Look at the page", {"batch": 2}), ("handoff", "researcher", "Read the old code", {"batch": 2, "folder": "api"}),
            ("result", "researcher", "Nothing old is left.", done), ("ask", "tester", "Which month?", {"question": "Which month?", "options": []}),
            ("answer", "you", "June", {"to": "tester"}), ("handoff", "tester", "Look at the page", {"again": True}), ("result", "tester", "June works.", done),
            ("reply", "master", "The export **works**."),
        ])

    async def open_flow(self) -> None:
        await self.js("document.querySelector('.tooling button[aria-label=Flow]').click()")
        await self.until("document.querySelector('.flowing')")

    async def test_the_flow_of_a_request(self) -> None:
        self.working.pop("1")
        self.flow()
        await self.size(1440)
        await self.open("1")
        await self.open_flow()
        self.assertEqual(await self.js(self.STEPS), [f"{who} ok" for who in ("Researcher", "Implementer", "Tester", "Implementer", "Tester", "Researcher", "Tester", "Master")])
        said = await self.js("document.querySelector('.flow').innerText")
        for text in ("Compare the PDF libraries", "Three libraries", "Codex", "Tester sent it back", "At the same time", "api", "You answered: June", "The export works."):
            self.assertIn(text, said)
        self.assertNotIn("STATUS", said)
        self.assertEqual(await self.js("document.querySelectorAll('.flow .atonce .step').length"), 2)
        self.assertIn("7 steps", await self.js("document.querySelector('.flowing').parentNode.innerText"))
        # A step shows what went in and what came out, and stays open while the page is updated.
        head = "document.querySelectorAll('.did-head')[2]"
        await self.js(f"{head}.click()")
        self.assertEqual(await self.js(f"[...{head}.nextSibling.querySelectorAll('h3')].map(e => e.innerText)"), ["Task", "Result"])
        with chats.LOCK:
            chats.append_event("1", "user", "you", "Thanks")
            chats.append_event("1", "reply", "master", "You are welcome")
        # The newest request is shown by itself, and an older one can be picked.
        await self.until("document.querySelector('.flowing select')?.checkVisibility() && document.querySelector('.about').innerText === 'Thanks'")
        self.assertEqual(await self.js(self.STEPS), ["Master ok"])
        await self.js("(() => { const s = document.querySelector('.flowing select'); s.value = s.options[1].value; s.dispatchEvent(new Event('change')); })()")
        self.assertEqual(await self.js("document.querySelector('.about').innerText"), "Export invoices as a PDF")
        # The first run of the implementer is the one before its last.
        await self.js("document.querySelectorAll('.did-head')[1].click()")
        await self.js("document.querySelectorAll('.did-head')[1].nextSibling.querySelector('button').click()")
        await self.until("document.querySelector('.tab[aria-selected=true]').innerText.includes('Implementer')")

    async def test_the_flow_grows_while_agents_work(self) -> None:
        now = datetime.now(timezone.utc).isoformat()
        self.write("1", [("user", "you", "Go"), ("handoff", "tester", "Test it")])
        self.working["1"] = {"who": "tester", "since": now, "note": "", "queued": False, "all": [{"who": "tester", "since": now}]}
        await self.size(1440)
        await self.open("1")
        await self.open_flow()
        self.assertEqual(await self.js(self.STEPS), ["Tester run"])
        await self.js("document.querySelector('.did-head').click()")
        self.assertTrue(await self.js("!!document.querySelector('.step.run .num').dataset.since"))
        with chats.LOCK:
            chats.append_event("1", "result", "tester", "Broken", outcome="finished")
            self.working["1"] = {"who": "master", "since": now, "note": "", "queued": False, "all": [{"who": "master", "since": now}]}
        await self.until(f"{self.STEPS}.join() === 'Tester ok,Master run'")
        self.assertIn("Decides what comes next", await self.js("document.querySelector('.flow').innerText"))
        self.assertEqual(await self.js("document.querySelector('.did-head').getAttribute('aria-expanded')"), "true")
        self.assertIn("Broken", await self.js("document.querySelector('.in-out').innerText"))
        with chats.LOCK:
            chats.append_event("1", "stopped", "controller", "You stopped this.", outcome="stopped")
            self.working.pop("1")
        await self.until(f"{self.STEPS}.join() === 'Tester ok,stationcrew stop'")
        # Going on after a stop is still the same request, and a new message is a new one.
        with chats.LOCK:
            chats.append_event("1", "user", "you", "Go on", again=True)
            chats.append_event("1", "handoff", "tester", "Test again")
            chats.append_event("1", "result", "tester", "tester failed: no connection", outcome="failed")
            chats.append_event("1", "reply", "master", "Not tested")
        await self.until(f"{self.STEPS}.join() === 'Tester ok,stationcrew stop,Tester fail,Master ok'")
        self.assertIn("You: Go on", await self.js("document.querySelector('.flow').innerText"))
        with chats.LOCK:
            chats.append_event("1", "user", "you", "Something else")
        await self.until("document.querySelector('.about').innerText === 'Something else'")
        self.assertEqual(await self.js("document.querySelector('.flow').children.length"), 0)

    async def test_a_chat_without_a_flow(self) -> None:
        await self.js("location.hash = '#/new'")
        await self.until("location.hash === '#/new' && !document.querySelector('[aria-current]')")
        await self.open_flow()
        self.assertIn("Nothing here yet", await self.js("document.querySelector('.work').innerText"))
        self.assertFalse(await self.js("document.querySelector('.flowing').checkVisibility()"))

    def shop(self) -> Path:
        """Give chat 1 a project folder that really exists."""
        root = self.home / "my shop"
        for name, data in {
            "src/export.ts": "".join(f"line {n}\n" for n in range(1, 201)), "src/a b.ts": "spaced\n", "docs/guide.md": "# Guide\n\nSee [the export](../src/export.ts#L9) <img src=x onerror=alert(1)>\n",
            "one.txt": "One <b>1</b>\n",
        }.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(data, encoding="utf-8")
        (root / "raw.bin").write_bytes(b"\0\1")
        (root / "dot.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg' width='9' height='9'><script>alert(1)</script></svg>", encoding="utf-8")
        self.folders.append({"path": str(root), "pinned": False, "exists": True})
        self.chats = [{**item, "project": str(root)} if item["id"] == "1" else item for item in self.chats]
        return root

    TABS = "[...document.querySelectorAll('.work:not(.manage) [role=tab]')].map(b => b.innerText + (b.getAttribute('aria-selected') === 'true' ? '*' : ''))"
    FILE = "[...document.querySelectorAll('.file')].find(e => e.offsetParent)"
    CODE = "[...document.querySelectorAll('.code .cm-scroller')].find(e => e.offsetParent)"
    TEXT = "[...document.querySelectorAll('.code:not([hidden]) .cm-line')].filter(e => e.offsetParent).map(e => e.textContent).join('\\n')"
    BARS = "[...document.querySelectorAll('.bars .note')].filter(e => e.offsetParent).map(e => e.innerText.replace(/\\s*\\n\\s*/g, ' | ').trim())"

    async def row(self, name: str) -> None:
        """Press a row in the folder tree."""
        find = f"[...document.querySelectorAll('[role=treeitem]')].find(e => e.offsetParent && e.textContent.trim() === {json.dumps(name)})"
        await self.until(find)
        await self.js(f"{find}.click()")

    async def test_files_open_in_the_order_they_were_pressed(self) -> None:
        self.shop()
        await self.size(1440)
        self.write("1", [("user", "you", "Go"), ("reply", "master", "See [one](one.txt), [gone](gone.ts) and [the guide](docs/guide.md).")])
        await self.open("1")
        # The answer about the first file comes last.
        await self.browser.cdp.send("Runtime.evaluate", {"expression": "{ const real = fetch; window.fetch = async (url, more) => { if (String(url).includes('one.txt')) await new Promise((go) => setTimeout(go, 700)); return real(url, more); }; }"}, self.tab.session)
        await self.js("document.querySelectorAll('.log a[data-path]').forEach((link) => link.click())")
        await self.until(f"{self.FILE}?.querySelector('.doc')")
        await asyncio.sleep(1)
        self.assertEqual(await self.js(self.TABS), ["one.txt", "guide.md*"])

    async def test_links_in_messages_open_in_the_browser_pane(self) -> None:
        class Site(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"<title>Orders</title>")

            def log_message(self, *_: Any) -> None:
                pass

        site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        self.addCleanup(site.server_close)
        self.addCleanup(site.shutdown)
        root = self.shop()
        (root / "site").mkdir()
        # Its style comes from the same folder, and its script can't reach stationcrew's API.
        (root / "site" / "index.html").write_text("<link rel=stylesheet href=look.css><script>fetch('/api/chats').then(r => r.status, () => 'blocked').then(s => { document.title = 'Local ' + s + ' ' + getComputedStyle(document.body).color; })</script><body>Hi", encoding="utf-8")
        (root / "site" / "look.css").write_text("body { color: rgb(1, 2, 3) }", encoding="utf-8")
        orders = f"http://127.0.0.1:{site.server_address[1]}/orders"
        # A Windows path such as C:\...\index.html comes as a link to the file.
        self.write("1", [("user", "you", "Go"), ("reply", "master", f"See [the orders]({orders}), `site/index.html`, [the same]({(root / 'site' / 'index.html').as_uri()}), [mail](mailto:shop@example.com) and `one.txt`.")])
        await self.size(1440)
        await self.open("1")
        link = "[...document.querySelectorAll('.log a')].find(e => e.textContent === {})"
        press = f"((text, more = {{}}) => ({link.format('text')}).dispatchEvent(new MouseEvent(more.type || 'click', {{ bubbles: true, cancelable: true, button: 0, ...more }})))"
        # What the page would have done itself, and what it opened in the user's own browser.
        # The tests' own code runs beside the page's, which has its own window.open.
        opened = "(document.documentElement.dataset.opened || '').split(' ').filter(Boolean)"

        async def watch() -> None:
            await self.js("window.kept = []; addEventListener('click', (e) => { if (e.target.closest('.log a')) { kept.push(!e.defaultPrevented); e.preventDefault(); } })")
            stub = "delete document.documentElement.dataset.opened; window.open = (url) => { const all = document.documentElement.dataset; all.opened = `${all.opened || ''} ${url}`; }"
            await self.browser.cdp.send("Runtime.evaluate", {"expression": stub}, self.tab.session)

        await watch()
        # Ctrl+click and mail stay with the user's browser.
        await self.js(f"{press}('the orders', {{ ctrlKey: true }}); {press}('mail')")
        self.assertEqual(await self.js("kept"), [True, True])
        self.assertFalse(await self.js("!!document.querySelector('.web')"))
        await self.js(f"{press}('the orders')")
        await self.until("document.querySelector('canvas')?.getAttribute('aria-label') === 'Page: Orders'", 30)
        self.assertEqual(await self.js("kept.at(-1)"), False)
        await self.until(f"{self.TABS}.join() === 'Orders*'")
        # A web page from the project opens from stationcrew, beside it.
        await self.js(f"{press}('site/index.html')")
        await self.until(f"{self.TABS}.join() === 'Orders,Local blocked rgb(1, 2, 3)*'", 30)
        self.assertTrue(await self.js(f"document.querySelector('.addr input:not([hidden])') && [...document.querySelectorAll('.addr input')].some(e => e.offsetParent && e.value.startsWith('{self.address}local/') && e.value.endsWith('/site/index.html'))"))
        await self.js(f"{press}('the same')")
        await self.until(f"{self.TABS}.join() === 'Orders,Local blocked rgb(1, 2, 3),Local blocked rgb(1, 2, 3)*'", 30)
        # Other files still open in the file viewer.
        await self.js(f"{press}('one.txt')")
        await self.until(f"{self.TEXT}.includes('One <b>1</b>')")
        # Ctrl+click and the middle button open the web page in the user's own browser.
        await self.js(f"{press}('site/index.html', {{ ctrlKey: true }}); {press}('the same', {{ type: 'auxclick', button: 1 }})")
        await self.until(f"{opened}.length === 2")
        self.assertTrue(all(url.startswith(f"{self.address}local/") and url.endswith("/site/index.html") for url in await self.js(opened)))
        self.assertEqual(await self.js("document.querySelectorAll('.toast').length"), 0)
        # Without Chrome or Edge, both open there, and a note says why.
        with mock.patch.object(browser, "find_browser", side_effect=browser.BrowserError("No Chrome")):
            await self.reload()
            await self.until("document.querySelector('.log a')")
            await asyncio.sleep(0.5)  # the page asks whether the browser works just after it opened
        await watch()
        await self.js(f"{press}('the orders')")
        self.assertEqual(await self.js("kept"), [True])
        await self.until("document.querySelector('.toast')?.innerText.includes('The Browser can’t open here')")
        await self.js(f"{press}('site/index.html')")
        await self.until(f"{opened}.length === 1")

    async def test_files_open_from_replies(self) -> None:
        root = self.shop()
        await self.size(1440)
        self.write("1", [("user", "you", "Go"), ("reply", "master", "See `src/export.ts:120`, [the guide](docs/guide.md), `export.ts`, [`a b`](src/a%20b.ts), `python x.py`, `gone.ts`, [web](https://example.com/a.ts) and [bad](javascript:alert(1)).")])
        await self.open("1")
        links = "[...document.querySelectorAll('.log a[data-path]')]"
        self.assertEqual(await self.js(f"{links}.map(e => e.dataset.path)"), ["src/export.ts:120", "docs/guide.md", "export.ts", "src/a b.ts", "gone.ts"])
        self.assertEqual(await self.js("[...document.querySelectorAll('.log a[href]')].map(e => e.href)"), ["https://example.com/a.ts"])
        await self.js(f"{links}[0].focus()")
        await self.browser.press(self.tab, "Enter")
        # The line is marked and on screen.
        await self.until("document.querySelector('.cm-at')?.innerText === 'line 120'")
        await self.until("(() => { const m = document.querySelector('.cm-at').getBoundingClientRect(), f = document.querySelector('.code').getBoundingClientRect(); return m.top > f.top && m.bottom < f.bottom; })()")
        await self.js(f"{links}[2].click()")
        await self.js(f"{links}[1].click()")
        await self.until(f"{self.FILE}?.querySelector('.doc')")
        self.assertEqual(await self.js(self.TABS), ["export.ts", "guide.md*"], "the same file opened twice")
        self.assertEqual(await self.js("document.querySelectorAll('.doc img, .doc script').length"), 0)
        # A link in the file starts from the file's own folder.
        await self.js("document.querySelector('.doc a[data-path]').click()")
        await self.until("document.querySelector('.cm-at')?.innerText === 'line 9'")
        self.assertEqual(await self.js(self.TABS), ["export.ts*", "guide.md"])
        await self.js(f"{links}[3].click()")
        await self.until(f"{self.CODE}?.innerText.includes('spaced')")
        self.assertEqual(await self.js("document.getElementById(document.querySelector('.panel').getAttribute('aria-labelledby')).innerText"), "a b.ts")
        await self.js(f"{links}[4].click()")
        await self.until("document.querySelector('.toast')?.innerText.includes('gone.ts was not found')")
        # The page follows the disk, and does not move.
        await self.js("[...document.querySelectorAll('.work:not(.manage) [role=tab]')][0].click()")
        await self.until(f"{self.CODE}?.innerText.includes('line 9')")
        await self.js(f"{self.CODE}.scrollTop = 1000")
        await self.until(f"{self.CODE}.innerText.includes('line 50')")
        (root / "src" / "export.ts").write_text("".join(f"new {n}\n" for n in range(1, 201)), encoding="utf-8")
        await self.until(f"{self.CODE}.innerText.includes('new 50')")
        self.assertEqual(await self.js(f"{self.CODE}.scrollTop"), 1000)
        # After a restart, the tab of a deleted file is left out.
        end = time.monotonic() + 5
        while len(views.load().get("1", {}).get("layout", {}).get("panes", [{"tabs": []}])[0]["tabs"]) != 3 and time.monotonic() < end:
            await asyncio.sleep(0.05)
        (root / "docs" / "guide.md").unlink()
        await self.browser.navigate(self.tab, "about:blank")
        await self.browser.navigate(self.tab, f"{self.address}#/chat/1")
        await self.until(f"JSON.stringify({self.TABS}) === '[\"export.ts*\",\"a b.ts\"]'")

    async def test_the_folder_tree(self) -> None:
        root = self.shop()
        await self.size(1440)
        await self.open("1")
        await self.browser.press(self.tab, "Control+Shift+E")
        rows = "[...document.querySelectorAll('[role=treeitem]')].filter(e => e.offsetParent).map(e => e.textContent.trim())"
        await self.until(f"{rows}.length === 5")
        self.assertEqual(await self.js(rows), ["docs", "src", "dot.svg", "one.txt", "raw.bin"])
        # Arrow keys walk, unfold and fold.
        await self.js("document.querySelector('[role=treeitem]').focus()")
        await self.browser.press(self.tab, "ArrowDown")
        await self.browser.press(self.tab, "ArrowRight")
        await self.until(f"{rows}.length === 7")
        await self.browser.press(self.tab, "ArrowRight")
        self.assertEqual(await self.js("document.activeElement.textContent.trim()"), "a b.ts")
        await self.browser.press(self.tab, "ArrowLeft")
        await self.browser.press(self.tab, "ArrowLeft")
        await self.until(f"{rows}.length === 5")
        # New files appear by themselves. The picked file takes the place of the tree.
        (root / "new.txt").write_text("", encoding="utf-8")
        await self.until(f"{rows}.includes('new.txt')")
        await self.row("one.txt")
        await self.until(f"{self.CODE}?.innerText.includes('One <b>1</b>')")
        self.assertEqual(await self.js(self.TABS), ["one.txt*"])
        for name, shown in (("raw.bin", "innerText.includes('can’t be shown here')"), ("dot.svg", "querySelector('img')?.naturalWidth === 9"), ("new.txt", "")):
            await self.js("[...document.querySelectorAll('[aria-label=\"Show files\"]')].find(e => e.offsetParent).click()")
            await self.row(name)
            await self.until(f"{self.FILE}?.{shown}" if shown else f"{self.CODE} && {self.CODE}.querySelectorAll('.cm-line').length === 1 && !{self.CODE}.innerText.includes('One')")
            self.assertFalse(await self.js("[...document.querySelectorAll('.tree')].some(e => e.offsetParent)"))
        # The button puts the tabs away and brings them back.
        await self.browser.press(self.tab, "Control+Shift+E")
        await self.until("!document.querySelector('.work').offsetParent")
        await self.browser.press(self.tab, "Control+Shift+E")
        self.assertEqual(await self.js(self.TABS), ["one.txt", "raw.bin", "dot.svg", "new.txt*"])
        # Search finds files too.
        await self.browser.press(self.tab, "Control+k")
        await self.type("guide")
        await self.until("[...document.querySelectorAll('.pal li')].some(e => e.innerText.includes('guide.md'))")
        await self.browser.press(self.tab, "Enter")
        await self.until(f"{self.FILE}?.querySelector('.doc h1')?.innerText === 'Guide'")
        # A chat without a project says so.
        await self.open("5")
        await self.browser.press(self.tab, "Control+Shift+E")
        await self.until("document.querySelector('.tree')?.innerText.includes('no project folder')")

    ROWS = "[...document.querySelectorAll('[role=treeitem]')].filter(e => e.offsetParent).map(e => e.textContent.trim())"

    async def shops(self) -> tuple[Path, Path]:
        """Chat 1 in a project with two folders that both have a README.md. Chat 2 only in the second."""
        web, api = self.home / "web", self.home / "api"
        for root in (web, api):
            (root / "src").mkdir(parents=True)
            (root / "README.md").write_text(f"About {root.name}\n", encoding="utf-8")
            (root / "src" / "same.ts").write_text(f"{root.name} code\n", encoding="utf-8")
        (api / "main.go").write_text("go\n", encoding="utf-8")
        self.folders += [{"path": str(root), "pinned": False, "exists": True} for root in (web, api)]
        agents.save_config({**agents.load_config(), "projects": [{"id": "p1", "name": "Shop", "folders": [{"path": str(web), "note": ""}, {"path": str(api), "note": ""}]}]})
        self.chats = [{**item, "project": str(web), "group": "p1"} if item["id"] == "1" else {**item, "project": str(api)} if item["id"] == "2" else item for item in self.chats]
        await self.size(1440)
        return web, api

    OPTIONS = "[...document.querySelectorAll('.slash:not([hidden]) [role=option]')].map(e => [...e.querySelectorAll('b, span')].map(p => p.textContent).join(' ') + (e.getAttribute('aria-selected') === 'true' ? '*' : ''))"
    LABELS = "[...document.querySelectorAll('.comp .ref:not(.coming)')].map(e => e.querySelector('a').textContent + (e.classList.contains('gone') ? '!' : ''))"

    async def test_drafts_from_before_tags_are_kept(self) -> None:
        # One in this browser that never reached the server, one on the server.
        await self.browser.navigate(self.tab, f"{self.address}static/app/strings.json")
        await self.js("localStorage.setItem('stationcrew.drafts', JSON.stringify({ 3: 'Old draft' })); localStorage.removeItem('stationcrew.draftTags')")
        views.save("2", draft="From the server")
        await self.browser.navigate(self.tab, "about:blank")
        await self.browser.navigate(self.tab, f"{self.address}#/chat/3")
        await self.until("document.querySelector('textarea')?.value === 'Old draft'")
        await self.open("2")
        self.assertEqual(await self.js("document.querySelector('textarea').value"), "From the server")
        self.assertEqual(await self.js(self.LABELS), [])

    async def test_tagging_files_with_the_keyboard(self) -> None:
        web, api = await self.shops()
        (web / "a big file.md").write_text("Big\n", encoding="utf-8")
        await self.reload()
        await self.until("document.querySelector('.log')?.childElementCount")
        await self.js("document.querySelector('textarea').focus()")  # by itself only where there is a mouse
        await self.type("Compare @sam")
        await self.until(f"{self.OPTIONS}.length === 2")
        self.assertEqual(await self.js(self.OPTIONS), ["same.ts web/src*", "same.ts api/src"])
        await self.browser.press(self.tab, "ArrowDown")
        await self.browser.press(self.tab, "Enter")
        self.assertEqual(await self.js(f"[document.querySelector('textarea').value, document.querySelectorAll('.slash:not([hidden])').length, {self.LABELS}]"), ["Compare same.ts ", 0, ["same.tsapi/src"]])
        # Enter right after the last letter picks the file. It must not send half a name.
        await self.type("with @big")
        await self.browser.press(self.tab, "Enter")
        await self.until(f"{self.LABELS}.length === 2")
        await self.type("and @docs-that-do-not-exist me@example.com")
        self.assertEqual(await self.js(self.OPTIONS), [])
        self.assertEqual(self.sent, [])
        text = "Compare same.ts with a big file.md and @docs-that-do-not-exist me@example.com"
        await self.wait_for(lambda: len((views.load().get("1") or {}).get("tags") or []) == 2)
        # They stay with the draft, also in another browser.
        await self.js("localStorage.clear()")
        await self.reload()
        await self.until(f"{self.LABELS}.length === 2 && document.querySelector('textarea').value === {json.dumps(text)}")
        await self.open("2")
        self.assertEqual(await self.js(self.LABELS), [])
        await self.open("1")
        await self.js("document.querySelector('textarea').focus()")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelectorAll('.me .ref').length === 2")
        self.assertEqual((self.sent, self.tagged), ([("1", text)], [[str(api / "src" / "same.ts"), str(web / "a big file.md")]]))
        self.assertEqual(await self.js(f"[{self.LABELS}, document.querySelector('textarea').value]"), [[], ""])
        # In the sent message they open the file.
        await self.js("document.querySelector('.me .ref a').focus()")
        await self.browser.press(self.tab, "Enter")
        await self.until(f"{self.CODE}?.innerText.includes('api code')")

    async def test_a_tagged_file_that_is_gone_or_not_saved(self) -> None:
        web, api = await self.shops()
        await self.reload()
        await self.until("document.querySelector('.log')?.childElementCount")
        await self.js("document.querySelector('.comp .at').click()")
        await self.until(f"{self.OPTIONS}.length > 4")
        await self.type("main")
        await self.until(f"{self.OPTIONS}.join() === 'main.go api*'")
        await self.js("document.querySelector('.slash [role=option]').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, cancelable: true }))")
        await self.type("and @api")
        await self.until(f"{self.OPTIONS}[0] === 'api*'")
        await self.browser.press(self.tab, "Enter")
        self.assertEqual(await self.js(self.LABELS), ["main.goapi", "api"])
        (api / "main.go").rename(api / "other.go")
        patch = mock.patch.object(tags, "AGAIN", 0)  # The test is faster than anyone who adds a file and then tags it.
        patch.start()
        self.addCleanup(patch.stop)
        await self.browser.press(self.tab, "Enter")
        await self.until(f"{self.LABELS}[0].endsWith('!') && document.querySelector('.comp .wrong').innerText.includes('Remove it')")
        self.assertEqual(self.sent, [])
        await self.js("document.querySelector('.comp .ref button').click()")
        self.assertEqual(await self.js(f"[{self.LABELS}, document.activeElement.tagName, document.querySelector('.comp .wrong').innerText]"), [["api"], "TEXTAREA", ""])
        # A file with unsaved text.
        await self.js("document.querySelector('.comp .ref a').click()")
        await self.row("other.go")
        await self.until(f"{self.CODE}")
        await self.js("[...document.querySelectorAll('.cm-content')].find(e => e.offsetParent).focus()")
        await self.type("NEW ")
        await self.until(f"{self.BARS}.length")
        await self.js("document.querySelector('textarea').focus()")
        await self.type("@other")
        await self.until(f"{self.OPTIONS}.length === 1")
        await self.browser.press(self.tab, "Enter")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('dialog[open]')?.innerText.includes('api/other.go')")
        await self.browser.press(self.tab, "Escape")
        await self.until("!document.querySelector('dialog[open]')")
        self.assertEqual((self.sent, (api / "other.go").read_text(encoding="utf-8")), ([], "go\n"))
        await self.until("!document.querySelector('.go').disabled")  # until then the first try isn't over
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('dialog[open]')")
        await self.js("document.querySelector('dialog[open] [type=submit]').click()")
        await self.until("document.querySelectorAll('.me .ref').length === 2")
        self.assertEqual((api / "other.go").read_text(encoding="utf-8"), "NEW go\n")
        self.assertEqual(self.tagged, [[str(api), str(api / "other.go")]])

    async def test_tagging_from_files_and_from_the_editor(self) -> None:
        web, api = await self.shops()
        (api / "src" / "same.ts").write_text("".join(f"line {n}\n" for n in range(1, 9)), encoding="utf-8")
        await self.reload()
        await self.until("document.querySelector('.log')?.childElementCount")
        await self.js("document.querySelector('.tooling [aria-label=Files]').click()")
        # The button in the row, and the menu from the keyboard.
        api_row = "[...document.querySelectorAll('[role=treeitem]')].find(e => e.offsetParent && e.textContent.trim() === 'api')"
        await self.until(api_row)
        await self.js(f"{api_row}.querySelector('.add').dispatchEvent(new MouseEvent('click', {{ bubbles: true }}))")
        await self.until(f"{self.LABELS}.join() === 'api'")
        self.assertEqual(await self.js(f"{api_row}.getAttribute('aria-expanded')"), "false")
        await self.row("api")
        go = api_row.replace("'api'", "'main.go'")
        await self.until(go)
        await self.js(f"{go}.focus(); {go}.dispatchEvent(new MouseEvent('contextmenu', {{ bubbles: true, cancelable: true }}))")
        await self.menu("Add to message")
        self.assertEqual(await self.js(self.LABELS), ["api", "main.goapi"])
        self.assertTrue(await self.js(f"document.activeElement === {go}"))
        # Lines of a file outside the main folder, with changes that are not saved.
        src = api_row.replace("'api'", "'src'")
        await self.until(src)
        await self.js(f"{src}.click()")
        await self.row("same.ts")
        await self.until(f"{self.CODE}?.innerText.includes('line 8')")
        add = "[...document.querySelectorAll('.own button')].find(e => e.offsetParent && /^Add/.test(e.title))"
        await self.js(f"{add}.click()")
        self.assertEqual((await self.js(self.LABELS))[2:], ["same.tsapi/src"])
        await self.js("[...document.querySelectorAll('.cm-content')].find(e => e.offsetParent).focus()")
        await self.browser.press(self.tab, "Control+Home")
        await self.type("NEW ")
        await self.browser.press(self.tab, "ArrowDown")
        await self.browser.press(self.tab, "Home")
        # Down twice ends at the start of line 4, which is not meant.
        await self.browser.press(self.tab, "Shift+ArrowDown")
        await self.browser.press(self.tab, "Shift+ArrowDown")
        await self.js(f"{add}.dispatchEvent(new PointerEvent('pointerenter'))")
        self.assertEqual(await self.js(f"{add}.title"), "Add lines 2 to 3 to message")
        await self.js(f"{add}.click(); {add}.click()")
        self.assertEqual((await self.js(self.LABELS))[2:], ["same.tsapi/src", "same.ts:2-3api/src"])
        await self.wait_for(lambda: ((views.load().get("1") or {}).get("tags") or [{}])[-1].get("text") == "line 2\nline 3")
        await self.js("document.querySelector('textarea').focus()")
        await self.type("Why?")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('dialog[open]')")
        self.assertEqual((await self.js("document.querySelector('dialog[open] p').innerText")).count("same.ts"), 1)
        await self.js("[...document.querySelectorAll('dialog[open] button')].find(e => e.innerText === 'Send without saving').click()")
        await self.until("document.querySelectorAll('.me .ref').length === 4")
        same = str(api / "src" / "same.ts")
        self.assertEqual(self.tagged, [[str(api), str(api / "main.go"), same, {"path": same, "lines": (2, 3), "text": "line 2\nline 3"}]])
        # The label in the sent message goes to the line.
        await self.js("[...document.querySelectorAll('.me .ref a')].at(-1).click()")
        await self.until(f"{self.CODE}.querySelector('.cm-at')?.innerText === 'line 2'")

    async def test_tagging_in_an_answer(self) -> None:
        web, api = await self.shops()
        answered: list[tuple[Any, ...]] = []
        def answer(number: str, who: str, text: str, asked: int, files: list[str]) -> None:
            answered.append((number, who, text, files))
            chats.append_event(number, "answer", "you", text, to=who, **agents.shown_tags(agents.check_tags(agents.chat_folders(chats.get_chat(number)), files)))
            self.jobs[number] = []
        patch = mock.patch.object(agents, "answer_job", side_effect=answer)
        patch.start()
        self.addCleanup(patch.stop)
        n = chats.append_event("1", "ask", "tester", "Which file?", question="Which file?", options=[])["n"]
        self.jobs["1"] = [{"who": "tester", "state": "asking", "question": "Which file?", "options": [], "asked": n, "text": "Test"}]
        await self.reload()
        await self.until("document.querySelector('.log .card button')")
        await self.js("document.querySelector('.log .card button').click()")
        await self.type("This @main")
        await self.until(f"{self.OPTIONS}.length === 1")
        # Escape closes the list first, and then the answer.
        await self.browser.press(self.tab, "Escape")
        self.assertEqual(await self.js(f"[{self.OPTIONS}.length, document.activeElement.value]"), [0, "This @main"])
        await self.type(".")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('.card .ref a')?.textContent === 'main.goapi'")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('.said .ref')")
        self.assertEqual(answered, [("1", "tester", "This main.go", [str(api / "main.go")])])

    # Files as the browser hands them over: {name: content}, or a picture.
    GIVE = """(kind, target, files, text = '') => {
        const data = new DataTransfer(), png = Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='), c => c.charCodeAt(0));
        for (const [name, content] of files) data.items.add(new File([content ?? png], name, { type: content ? 'text/plain' : 'image/png' }));
        if (text) data.setData('text/plain', text);
        const node = document.querySelector(target), more = { bubbles: true, cancelable: true };
        if (kind === 'pick') { node.files = data.files; node.dispatchEvent(new Event('change', more)); return true; }
        return node.dispatchEvent(kind === 'paste' ? new ClipboardEvent('paste', { ...more, clipboardData: data }) : new DragEvent(kind, { ...more, dataTransfer: data }));
    }"""

    async def give(self, kind: str, target: str, *files: tuple[str, str | None], text: str = "") -> bool:
        """Returns False when the page took the files and stopped the browser from doing something with them."""
        return await self.js(f"({self.GIVE})({json.dumps(kind)}, {json.dumps(target)}, {json.dumps(files)}, {json.dumps(text)})")

    async def test_attaching_files(self) -> None:
        web, _ = await self.shops()
        await self.reload()
        await self.until("document.querySelector('.log')?.childElementCount")
        await self.js("document.querySelector('.comp textarea').focus()")
        # Text that comes with a picture of itself is pasted as text.
        self.assertTrue(await self.give("paste", ".comp textarea", ("image.png", None), text="A1\tB1"))
        self.assertFalse(await self.give("paste", ".comp textarea", ("image.png", None)))
        await self.until(f"{self.LABELS}.length === 1 && document.querySelector('.comp .ref img')?.naturalWidth === 1")
        self.assertRegex((await self.js(self.LABELS))[0], r"^screenshot \d{4}-\d\d-\d\d \d\d\.\d\d\.\d\d\.png$")
        # While files are over the page, the box says where to drop them. Elsewhere nothing happens to the page.
        self.assertFalse(await self.give("dragover", ".log", ("a.txt", "one")))
        self.assertTrue(await self.js("!!document.querySelector('.comp .drop').offsetParent"))
        self.assertFalse(await self.give("drop", ".log", ("a.txt", "one")))
        self.assertFalse(await self.js("!!document.querySelector('.comp .drop').offsetParent"))
        self.assertFalse(await self.give("drop", ".comp textarea", ("a.txt", "one")))
        await self.give("pick", ".comp input[type=file]", ("a.txt", "two"), ("gone.txt", "three"))
        await self.until(f"{self.LABELS}.slice(1).join() === 'a.txt,a.txt,gone.txt'")
        self.assertIn("providers can read it", await self.js("document.querySelector('.comp .copies').innerText"))
        await self.wait_for(lambda: len((views.load().get("1") or {}).get("tags") or []) == 4)
        gone = views.load()["1"]["tags"][3]
        # They stay with their own chat, also in another browser.
        await self.open("2")
        self.assertEqual(await self.js(self.LABELS), [])
        await self.open("1")
        await self.js("localStorage.clear()")
        await self.reload()
        await self.until(f"{self.LABELS}.length === 4")
        attachments.discard(gone["attached"])
        await self.js("document.querySelector('.comp textarea').focus()")
        await self.type("Look")
        await self.browser.press(self.tab, "Enter")
        await self.until(f"{self.LABELS}[3]?.endsWith('!') && document.querySelector('.comp .wrong').innerText.includes('attach it again')")
        self.assertEqual(self.sent, [])
        await self.js("[...document.querySelectorAll('.comp .ref button')].at(-1).click()")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelectorAll('.me .ref').length === 3 && document.querySelector('.me .ref img').naturalWidth === 1")
        self.assertEqual(await self.js(self.LABELS), [])
        self.assertEqual(await self.js("[...document.querySelectorAll('.me .ref')].slice(1).map(e => e.innerText.trim())"), ["a.txt", "a (2).txt"])
        folder = Path(chats.get_chat("1")["attachments"])
        self.assertTrue(folder.is_relative_to(web / ".stationcrew"))
        self.assertEqual((folder / "a (2).txt").read_text(encoding="utf-8"), "two")
        await self.js("[...document.querySelectorAll('.me .ref a')].at(-1).click()")
        await self.until(f"{self.CODE}?.innerText.includes('two')")

    async def test_attaching_waits_for_the_copy_and_can_be_taken_back(self) -> None:
        await self.shops()
        await self.reload()
        await self.until("document.querySelector('.log')?.childElementCount")
        free, real = threading.Event(), attachments._Upload
        self.addCleanup(free.set)

        def slow(file: Any) -> Any:
            upload = real(file)
            write = upload.write
            upload.write = lambda part: (free.wait(20), write(part))
            return upload

        patch = mock.patch.object(attachments, "_Upload", side_effect=slow)
        patch.start()
        self.addCleanup(patch.stop)
        await self.js("document.querySelector('.comp textarea').focus()")
        await self.type("Look")
        await self.give("drop", ".comp textarea", ("a.txt", "one"), ("b.txt", "two"))
        coming = "[...document.querySelectorAll('.comp .coming b')].map(e => e.textContent).join()"
        await self.until(f"{coming} === 'a.txt,b.txt'")
        await self.js("[...document.querySelectorAll('.comp .coming button')].at(-1).click()")
        await self.browser.press(self.tab, "Enter")
        await asyncio.sleep(0.3)
        self.assertEqual((self.sent, await self.js(coming)), ([], "a.txt"))
        free.set()
        await self.until("document.querySelectorAll('.me .ref').length === 1")
        self.assertEqual([len(files) for files in self.tagged], [1])
        # A copy that fails leaves the message where it is.
        with mock.patch.object(attachments, "receive", side_effect=attachments.AttachError("The disk is full.")):
            await self.type("Again")
            await self.give("drop", ".comp textarea", ("c.txt", "one"))
            await self.until("document.body.innerText.includes('The disk is full.')")
        self.assertEqual(await self.js("[document.querySelector('.comp textarea').value, document.querySelectorAll('.comp .ref').length]"), ["Again", 0])

    async def test_attaching_in_an_answer(self) -> None:
        await self.shops()
        got: list[Any] = []
        patch = mock.patch.object(agents, "answer_job", side_effect=lambda number, who, text, asked, files: got.append(files))
        patch.start()
        self.addCleanup(patch.stop)
        n = chats.append_event("1", "ask", "tester", "Which?", question="Which?", options=[])["n"]
        self.jobs["1"] = [{"who": "tester", "state": "asking", "question": "Which?", "options": [], "asked": n, "text": "Test"}]
        await self.reload()
        await self.until("document.querySelector('.log .card button')")
        waiting = lambda: len(list(attachments._waiting().iterdir()))  # noqa: E731
        for giving_up in (True, False):
            await self.js("document.querySelector('.log .card button').click()")
            await self.type("This")
            await self.give("paste", ".card .reply input.in", ("image.png", None))
            await self.until("document.querySelector('.card .ref img')")
            self.assertEqual(waiting(), 1)
            await self.browser.press(self.tab, "Escape" if giving_up else "Enter")
            if giving_up:
                await self.wait_for(lambda: waiting() == 0)
        await self.wait_for(lambda: got)
        self.assertEqual(list(got[0][0]), ["attached"])

    async def test_attaching_to_a_new_chat_without_a_project(self) -> None:
        await self.js("location.hash = '#/'")
        await self.until("document.querySelector('.start')?.offsetParent")
        await self.js("document.querySelector('.comp textarea').focus()")
        await self.give("paste", ".comp textarea", ("image.png", None))
        await self.until(f"{self.LABELS}.length === 1")
        await self.wait_for(lambda: (views.load().get("new") or {}).get("tags"))
        await self.type("Look")
        with mock.patch.object(chats, "create_chat", side_effect=lambda message, project: CREATE_CHAT(message, None)):
            await self.browser.press(self.tab, "Enter")
            await self.wait_for(lambda: self.sent)
        self.assertEqual(self.sent, [(None, "Look")])
        await self.until(f"{self.LABELS}.length === 0")

    async def reload(self) -> None:
        await self.browser.navigate(self.tab, "about:blank")
        await self.browser.navigate(self.tab, f"{self.address}#/chat/1")

    async def test_unsaved_text_from_earlier_versions_is_found_again(self) -> None:
        web, api = await self.shops()
        key = lambda root, path: json.dumps(f"stationcrew.edit:{root}\n{path}")  # noqa: E731
        edit = lambda text, base: json.dumps(json.dumps({"text": text, "base": base, "version": files._version(base.encode())}))  # noqa: E731
        # One only in this browser, one only on the server, and two for the same file from two projects.
        await self.js(f"localStorage.setItem({key(web, 'README.md')}, {edit('Mine web', 'About web' + chr(10))})")
        await self.js(f"localStorage.setItem({key(web, str(api / 'main.go'))}, {edit('Mine go', 'go' + chr(10))})")
        await self.js(f"localStorage.setItem({key(api, 'main.go')}, {edit('Other go', 'go' + chr(10))})")
        files.keep_edit(str(api), "README.md", "Mine api", "About api\n", files._version(b"About api\n"))
        views.save("1", layout={"wide": False, "panes": [{"tabs": ["file:README.md", f"file:{api / 'main.go'}", f"file:{api / 'README.md'}"], "on": 1}]})
        await self.reload()
        await self.until(f"{self.CODE}?.innerText.includes('go')")
        self.assertIn(await self.js(f"{self.CODE}.innerText.trim().split(String.fromCharCode(10)).at(-1)"), ["Mine go", "Other go"])
        self.assertEqual(await self.js("document.querySelectorAll('.work:not(.manage) .unsaved').length"), 3)
        self.assertEqual(await self.js("Object.keys(localStorage).filter(k => k.startsWith('stationcrew.edit:') && k.includes(String.fromCharCode(10))).length"), 1, "the second text for the same file waits")
        for n, text in ((0, "Mine web"), (2, "Mine api")):
            await self.js(f"document.querySelectorAll('.work:not(.manage) [role=tab]')[{n}].click()")
            await self.until("[...document.querySelectorAll('[aria-label=Edit]')].some(e => e.offsetParent)")
            await self.js("[...document.querySelectorAll('[aria-label=Edit]')].find(e => e.offsetParent).click()")
            await self.until(f"{self.CODE}?.innerText.includes('{text}')")

    async def test_files_of_a_project_with_several_folders(self) -> None:
        web, api = await self.shops()
        self.write("1", [("user", "you", "Go"), ("reply", "master", "See `README.md`, `api/README.md`, `main.go:1` and `same.ts`.")])
        await self.reload()
        await self.until("document.querySelectorAll('.log a[data-path]').length === 4")
        # Each folder is a row, and its files are below it.
        await self.browser.press(self.tab, "Control+Shift+E")
        await self.until(f"{self.ROWS}.join() === 'web,api'")
        await self.row("api")
        await self.until(f"{self.ROWS}.join() === 'web,api,src,main.go,README.md'")
        await self.js("[...document.querySelectorAll('[role=treeitem]')].find(e => e.textContent === 'main.go').focus()")
        await self.browser.press(self.tab, "ArrowLeft")
        self.assertEqual(await self.js("document.activeElement.textContent"), "api")
        # Search looks in both and names the folder.
        await self.js("(e => { e.value = 'readme'; e.dispatchEvent(new Event('input')); })([...document.querySelectorAll('.tree input')].find(e => e.offsetParent))")
        await self.until(f"{self.ROWS}.sort().join() === 'api/README.md,web/README.md'")
        await self.row("api/README.md")
        await self.until(f"{self.FILE}?.innerText.includes('About api')")
        tabs = "[...document.querySelectorAll('.work:not(.manage) [role=tab]')].map(e => e.innerText.replace(/\\s+/g, ' ').trim() + (e.ariaSelected === 'true' ? '*' : ''))"
        self.assertEqual(await self.js(tabs), ["README.md*"])
        # A name that fits several files asks. Cancel opens nothing.
        links = "[...document.querySelectorAll('.log a[data-path]')]"
        await self.js(f"{links}[0].click()")
        await self.until("document.querySelector('dialog h2')?.innerText === 'Which README.md?'")
        self.assertEqual(await self.js("[...document.querySelectorAll('.choice button')].map(e => e.textContent.trim())"), ["web/README.md", "api/README.md"])
        await self.js("[...document.querySelectorAll('dialog button')].at(-1).click()")
        await self.until("!document.querySelector('dialog')")
        self.assertEqual(await self.js(tabs), ["README.md*"])
        await self.js(f"{links}[0].click()")
        await self.until("document.querySelector('.choice button')")
        await self.browser.press(self.tab, "Enter")
        await self.until(f"{self.FILE}?.innerText.includes('About web')")
        self.assertEqual(await self.js(tabs), ["README.md api", "README.md web*"])
        self.assertIn("api/README.md", await self.js("document.querySelector('.work:not(.manage) [role=tab]').title"))
        # The folder's name in the link is enough, and the file does not open twice.
        await self.js(f"{links}[1].click()")
        await self.until(f"{tabs}.join() === 'README.md api*,README.md web'")
        await self.js(f"{links}[2].click()")
        await self.until(f"{tabs}.join() === 'README.md api,README.md web,main.go*'")
        # The palette names the folder too.
        await self.browser.press(self.tab, "Control+k")
        await self.type("same")
        await self.until("[...document.querySelectorAll('.pal li')].filter(e => /(web|api).src.same.ts/.test(e.innerText)).length === 2")
        await self.browser.press(self.tab, "Escape")
        await self.until("!document.querySelector('.pal')")  # Only then it gives the focus back, which would take it from the text.
        # Text typed here is there in the other project as well, and saving it there is enough.
        await self.write_here("My ")
        await self.eventually(lambda: self.kept() == ["My go\n"], "the server has the unsaved text")
        await self.open("2")
        await self.browser.press(self.tab, "Control+Shift+E")
        await self.until(f"{self.ROWS}.length === 3")
        await self.row("main.go Unsaved")
        await self.until(f"{self.CODE}?.innerText.includes('My go')")
        await self.browser.press(self.tab, "Control+s")
        await self.eventually(lambda: (api / "main.go").read_text(encoding="utf-8") == "My go\n", "saved")
        await self.open("1")
        await self.until(f"{self.CODE}?.innerText.includes('My go') && !document.querySelector('.work:not(.manage) .unsaved')")
        # A folder that is gone stays in the list, in red.
        shutil.rmtree(web / "src")
        web.rename(self.home / "moved")
        await self.js("[...document.querySelectorAll('[aria-label=\"Show files\"]')].find(e => e.offsetParent).click()")
        await self.until("[...document.querySelectorAll('[role=treeitem].bad')].some(e => e.offsetParent && e.title.startsWith('Missing'))")

    async def test_the_folder_a_chat_works_in(self) -> None:
        web, api = await self.shops()
        (web / ".claude" / "skills" / "paint").mkdir(parents=True)
        (api / ".claude" / "skills" / "deploy").mkdir(parents=True)
        line = "[...document.querySelectorAll('.focus:not([hidden]) button')].map(e => e.innerText.trim() + (e.ariaPressed === 'true' ? '*' : ''))"
        note, chip = "document.querySelector('.focus .row + p').innerText", "[...document.querySelectorAll('.where-to')].find(e => e.offsetParent)"
        # A single folder leaves nothing to choose.
        self.set_default(str(api))
        await self.reload()
        await self.js("location.hash = '#/new'")
        await self.until("document.querySelector('.start h1')?.innerText.includes('in api?')")
        self.assertEqual((await self.js(line), await self.js(f"!!{chip}")), ([], False))
        self.set_default(str(web), "p1")
        await self.until(f"{line}.join() === 'All folders*,web,api' && {chip}?.innerText.trim() === 'All folders'")
        self.assertEqual(await self.js(note), "Agents start in web and can change files in all of these folders.")
        # Its name is whole at any width, and no button runs into the next. A narrow box gives the folder a line of its own.
        whole = f"[...document.querySelectorAll('.comp .chip')].every(e => e.scrollWidth <= e.clientWidth) && {chip}.querySelector('.el').scrollWidth <= {chip}.querySelector('.el').clientWidth"
        for width, folder in ((390, True), (1440, False)):
            await self.size(width)
            await self.until(f"document.documentElement.scrollWidth <= innerWidth && {whole}")
            self.assertEqual(await self.js(self.LINES_OF_BUTTONS), [["All folders"], ["Send"]] if folder else [["All folders", "Send"]])
        # Both ways to choose show the same, and the keyboard stays on what was pressed.
        await self.js("(e => { e.focus(); e.click(); })([...document.querySelectorAll('.focus button')].find(e => e.innerText.trim() === 'api'))")
        await self.until(f"{line}.join() === 'All folders,web,api*' && {chip}.innerText.trim() === 'api'")
        self.assertEqual(await self.js(note), "Agents start in api. They change files in the other folders only if you ask.")
        self.assertEqual(await self.js("[document.activeElement.innerText.trim(), document.activeElement.isConnected]"), ["api", True])
        await self.js(f"{chip}.click()")
        await self.until("document.querySelector('[role=menu] [aria-checked=true]')?.innerText.trim() === 'api'")
        await self.menu("web")
        await self.until(f"{line}.join() === 'All folders,web*,api'")
        await self.js(f"{chip}.click()")
        await self.menu("api")
        # The list at / has the skills of every folder.
        await self.js("document.querySelector('textarea').focus()")
        await self.type("/")
        await self.until(f"{self.OPTIONS}.join().includes('/deploy') && {self.OPTIONS}.join().includes('/paint')")
        await self.browser.press(self.tab, "Escape")
        await self.js("document.querySelector('textarea').select()")
        await self.type("Add a price")
        await self.browser.press(self.tab, "Enter")
        await self.wait_for(lambda: self.sent)
        self.assertEqual((self.sent[-1], self.started_with["project"], self.started_in), ((None, "Add a price"), str(web), str(api)))
        # The choice was for that chat only.
        await self.until("location.hash.startsWith('#/chat/')")
        await self.js("location.hash = '#/new'")
        await self.until(f"{line}.join() === 'All folders*,web,api'")

    # Of each line of buttons in the message box: the one for the folder and the one that sends, if they are there.
    LINES_OF_BUTTONS = """(() => { const lines = new Map(); for (const e of document.querySelectorAll('.comp .tools button')) { if (!e.offsetParent) continue;
        const box = e.getBoundingClientRect(), at = box.top + box.height / 2, line = [...lines.keys()].find(y => Math.abs(y - at) < 15) ?? at, name = e.matches('.where-to') ? e.innerText.trim() : e.matches('.go') ? 'Send' : '';
        lines.set(line, [...(lines.get(line) || []), ...(name ? [name] : [])]); } return [...lines].sort((a, b) => a[0] - b[0]).map(e => e[1]); })()"""

    async def test_changing_the_folder_of_a_chat(self) -> None:
        web, api = await self.shops()
        chip = "[...document.querySelectorAll('.where-to')].find(e => e.offsetParent)"
        self.write("1", [("user", "you", "Go"), ("reply", "master", "See `README.md`.")])
        self.working["1"] = {"who": "master", "since": datetime.now(timezone.utc).isoformat(), "note": "", "queued": False, "all": [{"who": "master"}]}
        await self.reload()
        await self.open("1")
        # Not while the team works, and the menu says why.
        await self.until(f"{chip}?.innerText.trim() === 'All folders'")
        await self.until("document.querySelector('.comp [aria-label^=\"Stop\"]:not([hidden])')")
        await self.js(f"{chip}.click()")
        await self.until("document.querySelector('[role=menu]')?.innerText.includes('Stop the team or wait before changing this')")
        self.assertTrue(await self.js("[...document.querySelectorAll('[role=menu] button')].every(e => e.disabled)"))
        await self.js(f"{chip}.click()")
        await self.until("!document.querySelector('[role=menu]')")
        self.working.clear()
        await self.until("document.querySelector('.comp [aria-label^=\"Stop\"][hidden]')")
        await self.js(f"{chip}.click()")
        await self.menu("api")
        await self.until(f"{chip}.innerText.trim() === 'api' && document.querySelector('.log').innerText.includes('Now working in api')")
        self.assertEqual(chats.get_chat("1")["focus"], str(api))
        self.assertEqual(await self.js(f"{chip}.getAttribute('aria-label')"), "Folder to work in: api")
        # Both folders have this file. The agents mean the one where they work, so nothing is asked.
        await self.js("document.querySelector('.log a[data-path]').click()")
        await self.until(f"{self.FILE}?.innerText.includes('About api')")
        # Beside the file, the chat is as narrow as on a phone.
        await self.until(f"JSON.stringify({self.LINES_OF_BUTTONS}) === '[[\"api\"],[\"Send\"]]'")
        # Moving the chat away and back keeps its folder.
        await self.js("[...document.querySelectorAll('.cr')].find(e => e.innerText.includes('CSV export')).querySelector('.cm').click()")
        await self.menu("Move to another project")
        await self.until("document.querySelector('[role=menu]')?.innerText.includes('Other folders')")
        await self.menu("web")
        await self.until(f"!{chip} && [...document.querySelectorAll('.toast')].some(e => e.innerText.includes('CSV export now works in web'))")
        self.assertEqual(chats.get_chat("1")["focus"], "")
        await self.js("[...document.querySelectorAll('.toast')].find(e => e.innerText.includes('now works in web')).querySelector('.tb').click()")
        await self.until(f"{chip}?.innerText.trim() === 'api'")

    async def test_tabs_keep_their_files_when_the_main_folder_changes(self) -> None:
        web, api = await self.shops()
        views.save("1", layout={"wide": False, "root": str(web), "panes": [{"tabs": ["file:README.md", f"file:{api / 'README.md'}"], "on": 0}]})
        await self.reload()
        await self.until(f"{self.FILE}?.innerText.includes('About web')")
        cfg = agents.load_config()
        cfg["projects"][0]["folders"].reverse()
        agents.save_config(cfg)
        self.chats = [{**item, "project": str(api)} if item["id"] == "1" else item for item in self.chats]
        await self.eventually(lambda: views.load()["1"]["layout"]["panes"][0]["tabs"] == [f"file:{web / 'README.md'}", "file:README.md"], "the tabs name the same files")
        await self.until(f"{self.FILE}?.innerText.includes('About web')")

    async def bar(self, label: str) -> None:
        """Press a button in the lines above the file."""
        find = f"[...document.querySelectorAll('.bars button')].find(e => e.offsetParent && e.innerText === {json.dumps(label)})"
        await self.until(find)
        await self.js(f"{find}.click()")

    async def edit(self, name: str, text: str) -> None:
        """Open a file of chat 1 and type at its start."""
        await self.open("1")
        if not await self.js("[...document.querySelectorAll('.tree')].some(e => e.offsetParent)"):
            await self.browser.press(self.tab, "Control+Shift+E")
        await self.row(name)
        await self.until(self.CODE)
        await self.write_here(text)

    async def write_here(self, text: str) -> None:
        await self.js("[...document.querySelectorAll('.code .cm-content')].find(e => e.offsetParent).focus()")
        await self.browser.press(self.tab, "Control+Home")
        await self.type(text)

    def kept(self) -> list[str]:
        """The unsaved texts on the server."""
        return [json.loads(file.read_text(encoding="utf-8"))["text"] for file in (paths.STATE_DIR / "edits").glob("*.json")]

    async def eventually(self, check: Any, what: str) -> None:
        end = time.monotonic() + 8
        while not check():
            self.assertLess(time.monotonic(), end, what)
            await asyncio.sleep(0.05)

    async def test_editing_and_saving(self) -> None:
        root = self.shop()
        file = root / "one.txt"
        file.write_bytes(b"One\r\nTwo\r\n")
        await self.size(1440)
        await self.edit("one.txt", "My ")
        await self.until(f"{self.BARS}.join() === 'Unsaved changes | Discard | Save'")
        self.assertEqual(await self.js(self.TABS.replace("innerText", "textContent")), ["one.txt Unsaved*"])
        self.assertEqual(file.read_bytes(), b"One\r\nTwo\r\n")
        # It survives switching chats, with the undo steps.
        await self.eventually(lambda: self.kept() == ["My One\nTwo\n"], "the server has the unsaved text")
        await self.open("2")
        await self.open("1")
        await self.until(f"{self.TEXT} === 'My One\\nTwo\\n'")
        await self.js("[...document.querySelectorAll('.code .cm-content')].find(e => e.offsetParent).focus()")
        await self.browser.press(self.tab, "Control+z")
        await self.until(f"{self.TEXT} === 'One\\nTwo\\n' && !{self.BARS}.length")
        await self.eventually(lambda: not self.kept(), "nothing is unsaved")
        # And a reload.
        await self.write_here("Your ")
        await self.eventually(lambda: self.kept() == ["Your One\nTwo\n"], "the server has the unsaved text")
        await self.js("localStorage.clear()")
        await self.browser.navigate(self.tab, "about:blank")
        await self.browser.navigate(self.tab, f"{self.address}#/chat/1")
        await self.until(f"{self.TEXT} === 'Your One\\nTwo\\n'")
        self.assertEqual(await self.js(f"{self.BARS}"), ["Unsaved changes | Discard | Save"])
        # Saving keeps the line endings, and the focus.
        await self.write_here("")
        await self.browser.press(self.tab, "Control+s")
        await self.until(f"!{self.BARS}.length")
        self.assertEqual(file.read_bytes(), b"Your One\r\nTwo\r\n")
        self.assertTrue(await self.js("!!document.activeElement.closest('.cm-content')"))
        await self.eventually(lambda: not self.kept(), "nothing is unsaved")
        # Discarding can be undone.
        await self.write_here("X")
        await self.bar("Discard")
        await self.until(f"{self.TEXT} === 'Your One\\nTwo\\n'")
        await self.js("document.querySelector('.toast .tb').click()")
        await self.until(f"{self.TEXT} === 'XYour One\\nTwo\\n' && {self.BARS}.length === 1")
        # Closing the tab asks. Escape keeps it open.
        shut, dialog = "document.querySelector('.tw .tx').click()", "document.querySelector('dialog[open]')"
        await self.js(shut)
        await self.until(f"{dialog}?.innerText.includes('Save one.txt?')")
        await self.browser.press(self.tab, "Escape")
        await self.until(f"!{dialog}")
        self.assertEqual(await self.js(f"{self.TABS}.length"), 1)
        await self.js(shut)
        await self.until(dialog)
        await self.js(f"[...{dialog}.querySelectorAll('button')].find(e => e.innerText === 'Don’t save').click()")
        await self.until("!document.querySelector('.work').offsetParent")
        self.assertEqual(file.read_bytes(), b"Your One\r\nTwo\r\n")
        await self.eventually(lambda: not self.kept(), "nothing is unsaved")
        await self.edit("one.txt", "Z")
        await self.js(shut)
        await self.until(dialog)
        await self.js(f"{dialog}.querySelector('[type=submit]').click()")
        await self.until("!document.querySelector('.work').offsetParent")
        self.assertEqual(file.read_bytes(), b"ZYour One\r\nTwo\r\n")

    async def test_an_agent_changes_an_open_file(self) -> None:
        root = self.shop()
        file = root / "one.txt"
        file.write_text("a\nb\nc\n", encoding="utf-8")
        await self.size(1440)
        await self.edit("one.txt", "")
        await self.until(f"{self.TEXT} === 'a\\nb\\nc\\n'")
        self.working["1"] = {"who": "tester", "since": datetime.now(timezone.utc).isoformat(), "note": ""}
        file.write_text("a\nB\nc\nd\n", encoding="utf-8")
        await self.until(f"{self.BARS}.join() === 'Tester changed 2 lines | Undo change | Accept change'")
        self.assertEqual(await self.js("[...document.querySelectorAll('.cm-new')].map(e => e.innerText)"), ["B", "d"])
        self.assertEqual(await self.js(self.TABS.replace("innerText", "textContent")), ["one.txt Changed by Tester*"])
        await self.bar("Undo change")
        await self.until(f"!{self.BARS}.length && {self.TEXT} === 'a\\nb\\nc\\n'")
        self.assertEqual(file.read_text(encoding="utf-8"), "a\nb\nc\n")
        await self.js("document.querySelector('.toast .tb').click()")
        await self.until(f"{self.TEXT} === 'a\\nB\\nc\\nd\\n' && {self.BARS}.length === 1")
        await self.eventually(lambda: file.read_text(encoding="utf-8") == "a\nB\nc\nd\n", "the change is back")
        await self.bar("Accept change")
        await self.until(f"!{self.BARS}.length && !document.querySelector('.cm-new')")
        # A deleted file keeps its text here, and can be made again.
        file.unlink()
        await self.until(f"{self.BARS}.join() === 'This file no longer exists. | Create it again'")
        await self.bar("Create it again")
        await self.until(f"!{self.BARS}.length")
        self.assertEqual(file.read_bytes(), b"a\nB\nc\nd\n")

    async def test_both_changed_the_same_file(self) -> None:
        root = self.shop()
        file = root / "one.txt"
        theirs = lambda text: file.write_text(text, encoding="utf-8")  # noqa: E731
        theirs("a\nb\n")
        await self.size(1440)
        self.working["1"] = {"who": "tester", "since": datetime.now(timezone.utc).isoformat(), "note": ""}
        await self.edit("one.txt", "mine ")
        theirs("a\ntheirs\n")
        # Saving at once, before the page has noticed, must not replace the agent's text.
        await self.browser.press(self.tab, "Control+s")
        choices = "Tester changed this file while you were editing | Compare | Keep mine | Use Tester’s"
        await self.until(f"{self.BARS}.join() === {json.dumps(choices)}")
        self.assertEqual(file.read_text(encoding="utf-8"), "a\ntheirs\n")
        self.assertEqual(await self.js("document.activeElement.innerText"), "Compare")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('.diff .cm-deletedLine')")
        self.assertIn("theirs", await self.js("document.querySelector('.diff').innerText"))
        self.assertIn("mine a", await self.js("document.querySelector('.diff').innerText"))
        await self.bar("Back to my version")
        # Keeping mine doesn't save yet, and can be undone.
        await self.bar("Keep mine")
        await self.until(f"{self.BARS}.join() === 'Unsaved changes | Discard | Save'")
        self.assertEqual(file.read_text(encoding="utf-8"), "a\ntheirs\n")
        await self.js("document.querySelector('.toast .tb').click()")
        await self.until(f"{self.BARS}.join() === {json.dumps(choices)}")
        # The choice is still there after a reload.
        await self.browser.navigate(self.tab, "about:blank")
        await self.browser.navigate(self.tab, f"{self.address}#/chat/1")
        await self.until(f"{self.BARS}[0]?.startsWith('This file changed since you started editing it')")
        self.assertEqual(await self.js(self.TEXT), "mine a\nb\n")
        await self.bar("Use the other version")
        await self.until(f"{self.TEXT} === 'a\\ntheirs\\n' && !{self.BARS}.length")
        await self.js("document.querySelector('.toast .tb').click()")
        await self.until(f"{self.TEXT} === 'mine a\\nb\\n'")
        # Changed once more after choosing: the page asks again.
        await self.bar("Keep mine")
        theirs("a\nagain\n")
        await self.browser.press(self.tab, "Control+s")
        await self.until(f"{self.BARS}.length === 1 && {self.BARS}[0].includes('Compare')")
        self.assertEqual(file.read_text(encoding="utf-8"), "a\nagain\n")
        await self.bar("Keep mine")
        await self.bar("Save")
        await self.eventually(lambda: file.read_text(encoding="utf-8") == "mine a\nb\n", "my version is saved")
        # Gone while it was being edited.
        await self.until(f"!{self.BARS}.length")
        await self.write_here("still ")
        file.unlink()
        await self.browser.press(self.tab, "Control+s")
        await self.bar("Create it again")
        await self.eventually(lambda: file.exists() and file.read_text(encoding="utf-8") == "still mine a\nb\n", "it is made again")

    async def test_editing_formatted_and_locked_files(self) -> None:
        root = self.shop()
        (root / "old.txt").write_bytes("caf\xe9\n".encode("latin-1"))
        (root / "read.md").write_text("# Title\n", encoding="utf-8")
        await self.size(1440)
        await self.open("1")
        await self.browser.press(self.tab, "Control+Shift+E")
        await self.row("read.md")
        await self.until(f"{self.FILE}?.querySelector('h1')")
        await self.js("[...document.querySelectorAll('.own [aria-label=Edit]')].find(e => e.offsetParent).click()")
        await self.write_here("#")
        await self.js("[...document.querySelectorAll('.own [aria-label=Edit]')].find(e => e.offsetParent).click()")
        await self.until(f"{self.FILE}?.querySelector('h2')?.innerText === 'Title'")
        self.assertEqual(await self.js(self.BARS), ["Unsaved changes | Discard | Save"])
        # Esc and then Tab leaves the editor. Tab alone indents.
        await self.js("[...document.querySelectorAll('.own [aria-label=Edit]')].find(e => e.offsetParent).click()")
        await self.browser.press(self.tab, "Escape")
        await self.browser.press(self.tab, "Tab")
        self.assertFalse(await self.js("!!document.activeElement.closest('.cm-content')"))
        await self.js("[...document.querySelectorAll('[aria-label=\"Show files\"]')].find(e => e.offsetParent).click()")
        await self.row("old.txt")
        await self.until(f"{self.BARS}[0]?.startsWith('This file can only be read here')")
        await self.write_here("x")
        self.assertEqual(await self.js(self.TEXT), "caf\ufffd\n")

    async def test_terminals(self) -> None:
        root = self.shop()
        shared = server.app.state.terminals
        # One without a prompt of its own, so that the user's settings don't matter.
        shell = [shutil.which("powershell"), "-NoLogo", "-NoProfile"] if sys.platform == "win32" else ["/bin/sh"]
        patch = mock.patch.object(terminals, "shell", return_value=shell)
        patch.start()
        self.addCleanup(patch.stop)
        text = "[...document.querySelectorAll('.screen')].find(e => e.offsetParent)?.querySelector('.xterm-rows')?.innerText.replaceAll('\\xa0', ' ')"
        inside = "!!document.activeElement.closest('.screen')"
        await self.size(1440)
        await self.open("1")
        await self.browser.press(self.tab, "Control+Shift+E")
        await self.row("one.txt")
        await self.until(self.CODE)
        await self.js("document.querySelector('.comp textarea').focus()")
        await self.browser.press(self.tab, "Control+j")
        # It opens in the lower pane, in the project's folder, ready to type.
        await self.until(f"{text}?.includes('my shop')" if sys.platform == "win32" else f"{text}?.trim()", 20)
        self.assertEqual(await self.js(self.TABS), ["one.txt*", "Terminal*"])
        self.assertTrue(await self.js(inside + " && !!document.activeElement.closest('.pane ~ .pane')"))
        await self.type("echo he''llo; echo $((40+2))" if sys.platform != "win32" else "echo he''llo; echo $(40+2)")
        await self.browser.press(self.tab, "Enter")
        await self.until(f"{text}.includes('hello') && /^42/m.test({text})")
        # The shell gets the keys the page uses elsewhere. F6 and the Ctrl+Shift shortcuts still work.
        for key in ("Control+k", "Control+b", "Control+s", "Control+q", "Control+j"):
            await self.browser.press(self.tab, key)
        self.assertTrue(await self.js(inside + " && !document.querySelector('.pal') && document.documentElement.dataset.list === 'open'"))
        await self.browser.press(self.tab, "F6")
        self.assertFalse(await self.js(inside))
        # It goes on while another chat is open, and comes back as it was.
        await self.open("2")
        await self.open("1")
        await self.until(f"{text}?.includes('hello')")
        self.assertEqual(len(shared.listed()), 1)
        # A second one, closed and brought back.
        await self.js("[...document.querySelectorAll('.own [aria-label=\"New terminal\"]')].find(e => e.offsetParent).click()")
        await self.until(f"{self.TABS}.join() === 'one.txt*,Terminal,Terminal 2*' && {inside}")
        await self.until("document.querySelectorAll('.screen').length === 2")
        end = time.monotonic() + 10
        while sum(item["alive"] for item in shared.listed()) != 2 and time.monotonic() < end:
            await asyncio.sleep(0.05)
        await self.js("[...document.querySelectorAll('[aria-label=\"Close Terminal 2\"]')][0].click()")
        await self.until("document.querySelector('.toast')?.innerText.includes('Closed Terminal 2')")
        self.assertEqual(len(shared.listed()), 1)
        await self.js("document.querySelector('.toast .tb').click()")
        await self.until(f"{self.TABS}.join() === 'one.txt*,Terminal,Terminal 2*'")
        self.assertEqual([item["alive"] for item in shared.listed()], [True, True])
        # When the shell ends, it can be started again. It takes no keys before it is connected and shows its old text again.
        await self.until(f"{inside} && {text}?.trim()", 20)
        await self.type("exit 3")
        await self.browser.press(self.tab, "Enter")
        await self.until("[...document.querySelectorAll('.foot')].some(e => e.offsetParent && e.innerText.includes('The shell ended (code 3)'))", 15)
        await self.js("[...document.querySelectorAll('.foot button')].find(e => e.offsetParent && e.innerText === 'Start again').click()")
        await self.until("[...document.querySelectorAll('.foot')].some(e => e.offsetParent && e.innerText.includes('You are typing'))", 15)
        # The button puts them away and brings them back, still running.
        shown = self.TABS.replace("[role=tab]')]", "[role=tab]')].filter(e => e.offsetParent)")
        for tabs in (["one.txt*"], ["one.txt*", "Terminal", "Terminal 2*"]):
            await self.js("document.querySelector('.tooling [aria-label=Terminal]').click()")
            await self.until(f"JSON.stringify({shown}) === {json.dumps(json.dumps(tabs, separators=(',', ':')))}")
        self.assertEqual([item["alive"] for item in shared.listed()], [True, True])

    async def test_terminals_in_several_folders(self) -> None:
        web, api = await self.shops()
        shell = [shutil.which("powershell"), "-NoLogo", "-NoProfile"] if sys.platform == "win32" else ["/bin/sh"]
        patch = mock.patch.object(terminals, "shell", return_value=shell)
        patch.start()
        self.addCleanup(patch.stop)
        shared = server.app.state.terminals
        tabs = "[...document.querySelectorAll('.work:not(.manage) [role=tab]')].map(e => e.innerText.replace(/\\s+/g, ' ').trim() + (e.ariaSelected === 'true' ? '*' : '')).join()"
        foot = "[...document.querySelectorAll('.note.foot')].find(e => e.offsetParent)?.querySelector('.grow')"
        text = "[...document.querySelectorAll('.screen')].find(e => e.offsetParent)?.querySelector('.xterm-rows')?.innerText.replaceAll('\\xa0', ' ')"
        await self.reload()
        await self.until("document.querySelector('.log')?.childElementCount")
        await self.until(f"{tabs} === ''")
        # It asks for the folder. Cancel opens nothing.
        await self.browser.press(self.tab, "Control+j")
        await self.until("document.querySelector('dialog h2')?.innerText === 'Open a terminal in which folder?'")
        self.assertEqual(await self.js("[...document.querySelectorAll('.choice button')].map(e => e.textContent.trim())"), ["web", "api"])
        await self.js("[...document.querySelectorAll('dialog button')].at(-1).click()")
        await self.until("!document.querySelector('dialog')")
        self.assertEqual(shared.listed(), [])
        await self.browser.press(self.tab, "Control+j")
        await self.until("document.querySelector('.choice')")
        await self.js("[...document.querySelectorAll('.choice button')][1].click()")
        await self.until(f"{tabs} === 'Terminal api*' && {foot}?.innerText === 'api'")
        await self.js("[...document.querySelectorAll('.own [aria-label=\"New terminal\"]')].find(e => e.offsetParent).click()")
        await self.until("document.querySelector('.choice')")
        await self.browser.press(self.tab, "Enter")
        await self.until(f"{tabs} === 'Terminal api,Terminal web*' && {foot}.title === {json.dumps(str(web))}")
        self.assertEqual([item["root"] for item in shared.listed()], [str(api), str(web)])
        await self.until(f"{text}?.trim()", 20)
        await self.type("echo in-$((Get-Location | Split-Path -Leaf))" if sys.platform == "win32" else "echo in-$(basename $PWD)")
        await self.browser.press(self.tab, "Enter")
        await self.until(f"{text}.includes('in-web')", 20)

        async def restart() -> None:
            await shared.stop()
            server.app.state.terminals = terminals.Terminals()

        # After a restart both are back, each with its folder and what it showed.
        await self.browser.navigate(self.tab, "about:blank")
        await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(restart(), shared.loop))
        await self.reload()
        await self.until(f"{tabs} === 'Terminal api,Terminal web*' && {foot}?.innerText === 'web' && {text}?.trim()", 20)
        self.assertIn("in-web", "".join(item.text for item in server.app.state.terminals.all.values()))
        # A chat that only has the second folder shows only that one, and doesn't ask.
        await self.open("2")
        await self.browser.press(self.tab, "Control+j")
        await self.until(f"{tabs} === 'Terminal*' && {foot}?.innerText === 'api'")
        await self.js("[...document.querySelectorAll('.own [aria-label=\"New terminal\"]')].find(e => e.offsetParent).click()")
        await self.until(f"{tabs} === 'Terminal,Terminal 2*'")
        await self.open("1")
        await self.js("document.querySelector('[aria-label=\"Close Terminal web\"]').click()")
        await self.until("document.querySelector('.toast')?.innerText.includes('Closed Terminal web')")

    async def test_using_a_live_page(self) -> None:
        class Site(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"<title>Orders</title><body style='margin:0'><input style='position:absolute;left:0;top:0;width:600px;height:200px'>"
                                 b"<button style='position:absolute;left:640px;top:0;width:640px;height:400px' onclick=\"document.title = prompt('Your name?', 'Sam') || 'none'\">Ask</button>")

            def log_message(self, *_: Any) -> None:
                pass

        site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        self.addCleanup(site.server_close)
        self.addCleanup(site.shutdown)
        shared = server.app.state.browser
        await self.size(1440)
        await self.open("1")
        await self.js("document.querySelector('.tooling [aria-label=Browser]').click()")
        await self.until("document.querySelector('.web')?.innerText.includes('Enter a web address')")
        await self.js("document.querySelector('.addr input').focus()")
        await self.type(f"127.0.0.1:{site.server_address[1]}/orders")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('canvas').offsetParent && document.querySelector('canvas').width === 1280 && document.querySelector('canvas').getAttribute('aria-label') === 'Page: Orders'", 30)
        self.assertIn("You are using this page", await self.js("document.querySelector('.foot').innerText + document.querySelector('.note.foot').innerText"))
        live = shared.spaces[("1", "You")].current

        async def on_server(work: Any) -> Any:
            # The server's browser belongs to the server's own event loop.
            return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(work, shared.cdp.reader.get_loop()))

        async def inside(code: str) -> Any:
            return await on_server(shared._evaluate(live, code))

        async def press_at(x: float, y: float) -> None:
            box = await self.js("(b => [b.left, b.top, b.width / 1280])(document.querySelector('canvas').getBoundingClientRect())")
            await self.browser.click(self.tab, box[0] + x * box[2], box[1] + y * box[2])

        await self.js("window.kept = document.querySelector('canvas')")
        await press_at(300, 100)
        for key in "Hi":
            await self.browser.press(self.tab, key)
        await self.js("(() => { const data = new DataTransfer(); data.setData('text', ' there'); document.activeElement.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true })); })()")
        end = time.monotonic() + 8
        while await inside("document.querySelector('input').value") != "Hi there" and time.monotonic() < end:
            await asyncio.sleep(0.05)
        self.assertEqual(await inside("document.querySelector('input').value"), "Hi there")
        # On a phone, a finger held still is a right-click; a quick tap stays a click.
        await inside("window.got = []; for (const type of ['contextmenu', 'click']) addEventListener(type, (e) => got.push(type + ' ' + e.button + ' ' + e.clientX + ',' + e.clientY))")

        async def touch_at(x: float, y: float, seconds: float) -> None:
            box = await self.js("(b => [b.left, b.top, b.width / 1280])(document.querySelector('canvas').getBoundingClientRect())")
            point = [{"x": box[0] + x * box[2], "y": box[1] + y * box[2]}]
            await self.browser.cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": point}, self.tab.session)
            await asyncio.sleep(seconds)
            await self.browser.cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}, self.tab.session)

        await touch_at(300, 300, 0.8)
        end = time.monotonic() + 5
        while not await inside("got.length") and time.monotonic() < end:
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.3)
        self.assertEqual(await inside("got.map((g) => g.split(' ').slice(0, 2).join(' '))"), ["contextmenu 2"])
        x, y = map(float, (await inside("got[0]")).split()[2].split(","))
        self.assertTrue(abs(x - 300) < 3 and abs(y - 300) < 3, (x, y))
        await touch_at(300, 300, 0.05)
        end = time.monotonic() + 5
        while await inside("got.length") < 2 and time.monotonic() < end:
            await asyncio.sleep(0.05)
        self.assertEqual(await inside("got.slice(1).map((g) => g.split(' ').slice(0, 2).join(' '))"), ["click 0"])
        # The page asks something, and the answer goes back.
        await press_at(900, 200)
        await self.until("document.querySelector('.asks').offsetParent && document.activeElement.value === 'Sam'")
        self.assertIn("The page asks: Your name?", await self.js("document.querySelector('.asks').innerText"))
        await self.browser.press(self.tab, "Enter")
        await self.until("!document.querySelector('.asks').offsetParent", 5)
        self.assertEqual(await inside("document.title"), "Sam")
        self.assertTrue(await self.js("kept === document.querySelector('canvas') && document.activeElement === kept"))
        # Keys go to the page, and Shift+Escape gives them back.
        await self.browser.press(self.tab, "Control+k")
        self.assertFalse(await self.js("!!document.querySelector('.pal')"))
        await self.browser.press(self.tab, "Shift+Escape")
        await self.until("document.activeElement === document.querySelector('.addr input')")
        # An agent takes over the same page. While it is hidden, no pictures are sent.
        working = {**self.working["1"], "all": [{"who": "tester"}]} if "1" in self.working else {"who": "tester", "since": datetime.now(timezone.utc).isoformat(), "note": "", "queued": False, "all": [{"who": "tester"}]}
        self.working["1"] = working
        await on_server(shared.space("1", "tester"))
        await self.js("document.querySelector('.tooling [aria-label=Browser]').click()")
        end = time.monotonic() + 5
        while shared.viewers and time.monotonic() < end:
            await asyncio.sleep(0.05)
        self.assertFalse(shared.viewers)
        await self.js("document.querySelector('.tooling [aria-label=Browser]').click()")
        await self.until("document.querySelector('.note.foot')?.innerText.includes('Tester is using this page')")
        # Its pointer goes where it clicks, and the list says what it did.
        self.assertTrue(await self.js("document.querySelector('.pointer').hidden"))
        await on_server(browser.run_tool(shared, "1", "tester", "browser_snapshot", {}))
        asyncio.run_coroutine_threadsafe(browser.run_tool(shared, "1", "tester", "browser_click", {"x": 640, "y": 600}), shared.cdp.reader.get_loop())
        await self.until("document.querySelector('.pointer .hit')")
        await self.until("(() => { const p = document.querySelector('.pointer').getBoundingClientRect(), c = document.querySelector('canvas').getBoundingClientRect(); return Math.abs(p.x - c.x - c.width / 2) < 2 && Math.abs(p.y - c.y - 600 * c.width / 1280) < 2; })()")
        await self.until("document.querySelector('.note.foot').innerText.includes('Clicked the page')")
        await self.js("document.querySelector('[aria-label=\"What the agent did\"].ib').click()")
        await self.until("document.querySelector('.steps-done').innerText.includes('Clicked the page')")
        for width in (1024, 390):
            await self.size(width)
            # The page rearranges itself just after the window changes.
            await self.until(f"document.documentElement.dataset.docked === '{str(width < 1000).lower()}' && document.documentElement.scrollWidth <= innerWidth")


    async def test_a_new_chat_has_its_tools_before_the_first_message(self) -> None:
        class Site(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"<title>Orders</title>")

            def log_message(self, *_: Any) -> None:
                pass

        site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        self.addCleanup(site.server_close)
        self.addCleanup(site.shutdown)
        shared = server.app.state.browser
        root, other = self.shop(), self.home / "other"
        other.mkdir()
        (other / "one.txt").write_text("Another one\n", encoding="utf-8")
        self.folders.append({"path": str(other), "pinned": False, "exists": True})
        self.set_default(str(root))
        tool = "document.querySelector('.tooling [aria-label={}]').click()"
        names = "[...document.querySelectorAll('.tooling button')].filter(e => e.offsetParent).map(e => e.ariaLabel)"
        for width in (390, 1440):
            await self.size(width)
            await self.js("location.hash = '#/new'")
            await self.until("document.querySelector('.start h1')?.innerText.endsWith('my shop?')")
            self.assertEqual((await self.js(names))[-5:], ["Files", "Browser", "Terminal", "Crew", "Flow"])
        # Files: a file is tagged in the tree, and another one opened.
        await self.js(tool.format("Files"))
        row = "[...document.querySelectorAll('[role=treeitem]')].find(e => e.offsetParent && e.textContent.trim() === 'one.txt')"
        await self.until(row)
        self.assertTrue(await self.js("!!document.querySelector('.start h1').offsetParent"))
        await self.js(f"{row}.querySelector('.add').dispatchEvent(new MouseEvent('click', {{ bubbles: true }}))")
        await self.until(f"{self.LABELS}.join() === 'one.txt'")
        await self.row("one.txt")
        await self.until(f"{self.TEXT}.includes('One <b>1</b>')")
        # The crew is the team that can help. Nobody has a run to open yet.
        await self.js(tool.format("Crew"))
        await self.until("document.querySelectorAll('.work .list .li').length > 1")
        self.assertEqual(await self.js("[...document.querySelectorAll('.work .list .open')].filter(e => !e.disabled).length"), 0)
        # A page opened now is there for the agents later.
        await self.js(tool.format("Browser"))
        await self.until("document.querySelector('.web')?.innerText.includes('Enter a web address')")
        await self.js("document.querySelector('.addr input').focus()")
        await self.type(f"127.0.0.1:{site.server_address[1]}/")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('canvas')?.getAttribute('aria-label') === 'Page: Orders'", 30)
        # So is one in a tab beside it.
        await self.js("[...document.querySelectorAll('.own [aria-label=\"New browser tab\"]')].find(e => e.offsetParent).click()")
        await self.type(f"127.0.0.1:{site.server_address[1]}/")
        await self.browser.press(self.tab, "Enter")
        await self.until(f"{self.TABS}.join() === 'one.txt,Crew,Browser,Orders*'", 30)
        await self.js("[...document.querySelectorAll('.work:not(.manage) [role=tab]')][2].click()")
        # With the full width, only the message box is left of the chat.
        await self.js("document.querySelector('[aria-label=\"Full width, chat below\"]').click()")
        await self.until("document.documentElement.dataset.docked === 'true'")
        self.assertFalse(await self.js("!!document.querySelector('.start h1')?.offsetParent"))
        await self.js("document.querySelector('[aria-label=\"Chat beside the work\"]').click()")
        await self.until("document.querySelector('.start h1').offsetParent")
        # Another project never shows this one's files, and they are back with it.
        tabs = await self.js(self.TABS)
        self.assertEqual(tabs, ["one.txt", "Crew", "Browser*", "Orders"])
        self.set_default(str(other))
        await self.until(f"{self.TABS}.join() === 'Crew,Browser*,Orders'")
        await self.js(tool.format("Files"))
        await self.row("one.txt")
        await self.until(f"{self.TEXT}.includes('Another one')")
        self.set_default(str(root))
        await self.until(f"{self.TABS}.join() === {json.dumps(','.join(tabs))}")
        # A reload brings it all back.
        await asyncio.sleep(0.6)
        await self.browser.navigate(self.tab, "about:blank")
        await self.browser.navigate(self.tab, self.address)
        await self.until(f"{self.TABS}.join() === {json.dumps(','.join(tabs))} && {self.LABELS}.join() === 'one.txt'")
        await self.until("document.querySelector('canvas')?.getAttribute('aria-label') === 'Page: Orders'")
        # The first message takes everything along to the chat it makes.
        await self.js("window.kept = document.querySelector('.web'); document.querySelector('textarea').focus()")
        await self.type("Look at this")
        await self.browser.press(self.tab, "Enter")
        await self.until("/^#.chat/.test(location.hash) && document.querySelector('.me')")
        number = await self.js("location.hash.split('/').at(-1)")
        self.assertEqual(self.tagged, [[str(root / "one.txt")]])
        await self.until(f"{self.TABS}.join() === {json.dumps(','.join(tabs))}")
        self.assertTrue(await self.js("kept === document.querySelector('.web')"))
        self.assertEqual({key for key, space in shared.spaces.items() if space.pages}, {(number, "You")})
        await self.until("document.querySelector('canvas').offsetParent && document.querySelector('canvas').getAttribute('aria-label') === 'Page: Orders'")
        await self.js("[...document.querySelectorAll('.work:not(.manage) [role=tab]')][3].click()")
        await self.until("[...document.querySelectorAll('canvas')].find(e => e.offsetParent)?.getAttribute('aria-label') === 'Page: Orders'")
        tabs = await self.js(self.TABS)
        self.assertEqual((len(shared.spaces[(number, "You")].pages), tabs), (2, ["one.txt", "Crew", "Browser", "Orders*"]))
        # The next new chat starts empty.
        await self.js("location.hash = '#/new'")
        await self.until("document.querySelector('.start h1').offsetParent && !document.querySelector('.work').offsetParent")
        self.assertEqual(await self.js(self.LABELS), [])
        await self.open(number)
        await self.until(f"{self.TABS}.join() === {json.dumps(','.join(tabs))}")

    async def test_a_terminal_in_a_new_chat(self) -> None:
        root = self.shop()
        self.set_default(str(root))
        shell = [shutil.which("powershell"), "-NoLogo", "-NoProfile"] if sys.platform == "win32" else ["/bin/sh"]
        patch = mock.patch.object(terminals, "shell", return_value=shell)
        patch.start()
        self.addCleanup(patch.stop)
        await self.size(390)
        await self.until("document.querySelector('.start h1')?.innerText.endsWith('my shop?')")
        await self.browser.press(self.tab, "Control+j")
        await self.until(f"{self.TABS}.join() === 'Terminal*' && document.querySelector('.screen')?.offsetParent", 20)
        self.assertEqual([item["root"] for item in server.app.state.terminals.listed()], [str(root)])
        self.assertTrue(await self.js("document.documentElement.scrollWidth <= innerWidth"))
        # Back to the start screen, and the message goes to a chat that has the terminal.
        await self.js("document.querySelector('.tooling button').click()")
        await self.until("document.querySelector('.start h1').offsetParent")
        await self.type("Run the tests")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('.me')?.offsetParent")
        await self.browser.press(self.tab, "Control+j")
        await self.until(f"{self.TABS}.join() === 'Terminal*' && document.querySelector('.screen')?.offsetParent")
        self.assertEqual(len(server.app.state.terminals.listed()), 1)

    def colored(self) -> str:
        """A site with a red page, a green page and others. Its address."""
        class Site(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(f"<title>{self.path[1:]}</title><body style='margin:0;background:{'#fdd' if self.path == '/one' else '#dfd'}'><button style='width:600px;height:300px' onclick=\"document.title += '!'\">Press</button>".encode())

            def log_message(self, *_: Any) -> None:
                pass

        site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        self.addCleanup(site.server_close)
        self.addCleanup(site.shutdown)
        return f"127.0.0.1:{site.server_address[1]}"

    ADDRESS = "[...document.querySelectorAll('.addr input')].find(e => e.offsetParent)"

    async def paint(self, red: bool) -> None:
        """Wait until the browser tab on screen shows the red page, or the green one."""
        await self.until(f"(c => !!c?.width && (p => {'p[0] > 240 && p[1] < 235' if red else 'p[1] > 240 && p[0] < 235'})(c.getContext('2d').getImageData(900, 600, 1, 1).data))([...document.querySelectorAll('canvas')].find(e => e.offsetParent))", 20)

    async def test_the_plus_opens_a_browser_tab(self) -> None:
        address, shared = self.colored(), server.app.state.browser
        plus = "[...document.querySelectorAll('.own [aria-label=\"New browser tab\"]')].find(e => e.offsetParent).click()"
        shut = "[...document.querySelectorAll('.tw')].find(e => e.offsetParent && e.innerText.trim() === {!r}).querySelector('.tx').click()"
        pages = lambda: sorted(page.title for space in shared.spaces.values() for page in space.pages)  # noqa: E731
        go = "[...document.querySelectorAll('.work:not(.manage) [role=tab]')].find(e => e.innerText.trim() === {!r}).click()"
        await self.size(1440)
        await self.open("1")
        await self.js("document.querySelector('.tooling [aria-label=Browser]').click()")
        await self.until(f"{self.TABS}.join() === 'Browser*'")
        # As in a terminal: a tab of its own beside it, ready to type in.
        await self.js(plus)
        await self.until(f"{self.TABS}.join() === 'Browser,New tab*' && document.activeElement === {self.ADDRESS}")
        await self.type(f"{address}/one")
        await self.browser.press(self.tab, "Enter")
        await self.until(f"{self.TABS}.join() === 'Browser,one*'", 20)
        await self.paint(red=True)
        await self.js(plus)
        await self.until(f"{self.TABS}.join() === 'Browser,one,New tab*' && {self.ADDRESS}.value === '' && document.activeElement === {self.ADDRESS}")
        await self.type(f"{address}/two")
        await self.browser.press(self.tab, "Enter")
        await self.until(f"{self.TABS}.join() === 'Browser,one,two*'", 20)
        await self.paint(red=False)
        self.assertFalse(await self.js("[...document.querySelectorAll('.webtabs, [aria-label=\"Close tab\"]')].some(e => e.offsetParent)"))
        # Each has its own page, and the first one is still empty.
        await self.js(go.format("one"))
        await self.paint(red=True)
        await self.js(go.format("Browser"))
        await self.until("document.querySelector('.web')?.innerText.includes('Enter a web address, or ask an agent')")
        # Closing one closes its page. Undo opens it again.
        await self.js(shut.format("two"))
        await self.until(f"{self.TABS}.join() === 'Browser*,one' && document.querySelector('.toast')?.innerText.includes('Closed two')")
        await self.wait_for(lambda: pages() == ["one"])
        await self.js("document.querySelector('.toast button').click()")
        await self.until(f"{self.TABS}.join() === 'Browser,one,two*'")
        await self.paint(red=False)
        # They keep their names when the page is loaded again, and come back with the Browser button.
        await self.reload()
        await self.until(f"{self.TABS}.join() === 'Browser,one,two*'")
        await self.paint(red=False)
        self.assertEqual(pages(), ["one", "two"])
        await self.js("document.querySelector('.tooling [aria-label=Browser]').click()")
        await self.until("!document.querySelector('.work').offsetParent")
        await asyncio.sleep(0.6)  # the arrangement is saved
        await self.reload()
        await self.until("document.querySelector('.log')?.childElementCount")
        await self.js("document.querySelector('.tooling [aria-label=Browser]').click()")
        await self.until(f"{self.TABS}.join() === 'Browser*,one,two'")
        # A page that was closed because nobody used it opens again with its tab.
        loop = next(iter(shared.viewers)).wake._loop
        asyncio.run_coroutine_threadsafe(shared.close_page(next(page for space in shared.spaces.values() for page in space.pages if page.title == "one")), loop).result(5)
        self.assertEqual(pages(), ["two"])
        await self.js(go.format("one"))
        await self.paint(red=True)
        self.assertEqual(await self.js(self.TABS), ["Browser", "one*", "two"])
        # A mistake leaves the new tab empty. It closes without a question or a message.
        await self.js(plus)
        await self.until(f"{self.TABS}.join() === 'Browser,one,two,New tab*' && document.activeElement === {self.ADDRESS}")
        await self.type("file:///C:/secret.txt")
        await self.browser.press(self.tab, "Enter")
        await self.until(f"document.querySelector('.toast')?.innerText.includes('Only web addresses') && document.activeElement === {self.ADDRESS} && {self.ADDRESS}.value.startsWith('file:')")
        await self.js(shut.format("New tab"))
        await self.until(f"{self.TABS}.join() === 'Browser,one,two*'")
        self.assertFalse(await self.js("!!document.querySelector('.toast')?.innerText.includes('Closed')"))
        await self.size(390)
        await self.until("document.documentElement.scrollWidth <= innerWidth")

    async def test_tabs_and_taking_over(self) -> None:
        address, shared = self.colored(), server.app.state.browser
        self.working["1"] = {"who": "tester", "since": datetime.now(timezone.utc).isoformat(), "note": "", "queued": False, "all": [{"who": "tester"}]}
        await self.size(1440)
        await self.open("1")
        await self.js("document.querySelector('.tooling [aria-label=Browser]').click()")
        await self.until("document.querySelector('.web')?.innerText.includes('Enter a web address')")
        loop = next(iter(shared.viewers)).wake._loop  # the server's own, where its browser lives

        async def on_server(work: Any) -> Any:
            return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(work, loop))

        async def agent(tool: str, **args: Any) -> str:
            result = await on_server(browser.run_tool(shared, "1", "tester", f"browser_{tool}", args))
            return result["content"][0]["text"]

        async def press_at(x: float, y: float) -> None:
            box = await self.js("(b => [b.left, b.top, b.width / 1280])(document.querySelector('canvas').getBoundingClientRect())")
            await self.browser.click(self.tab, box[0] + x * box[2], box[1] + y * box[2])

        tabs = "[...document.querySelectorAll('.webtabs .fc')].map(e => e.innerText.replace(/\\s+/g, ' ').trim() + (e.ariaPressed === 'true' ? '*' : '')).join('|')"
        foot, control = "document.querySelector('.note.foot').innerText", "[...document.querySelectorAll('.note.foot .tb')].find(e => e.offsetParent)"
        painted = "(p => p[0] > 200)(document.querySelector('canvas').getContext('2d').getImageData(900, 600, 1, 1).data)"
        await agent("open", url=f"{address}/one")
        await self.until(f"{foot}.includes('Tester is using this page') && {painted}", 20)
        self.assertFalse(await self.js("!!document.querySelector('.webtabs').offsetParent"))
        # While the agent has the page, the user can't disturb it by accident.
        self.assertTrue(await self.js("document.querySelector('.addr input').readOnly && document.querySelector('[aria-label=Refresh]').disabled"))
        await press_at(200, 100)
        await self.browser.press(self.tab, "x")
        await self.until("document.querySelector('.hint')")
        await asyncio.sleep(0.4)
        self.assertEqual(shared.spaces[("1", "tester")].current.title, "one")
        # The keys of the workspace go on working there.
        await self.browser.press(self.tab, "Control+k")
        await self.until("document.querySelector('.pal')")
        await self.browser.press(self.tab, "Escape")
        await self.until("!document.querySelector('.pal')")
        # Taking over: the agent's next call waits, and the user's click arrives.
        await self.js(f"{control}.click()")
        await self.until(f"{foot}.includes('You are using this page') && {control}.innerText === 'Hand to Tester'")
        self.assertTrue(await self.js("document.activeElement === document.querySelector('canvas')"))
        waits = asyncio.create_task(agent("snapshot"))
        await self.until(f"{foot}.includes('You are using the page. Tester is waiting.')")
        await press_at(200, 100)
        await self.wait_for(lambda: shared.spaces[("1", "tester")].current.title == "one!")
        self.assertFalse(waits.done())
        # Nobody has to remember it: with the pane closed, the chat asks for the page.
        self.assertFalse(await self.js("!!document.querySelector('.log .card')"))
        await self.js("document.querySelector('.tooling [aria-label=Browser]').click()")
        card = "document.querySelector('.log .card')"
        await self.until(f"{card}?.innerText.includes('You are using the page. Tester is waiting.')")
        self.assertIn("2", await self.js("document.querySelector('.att').innerText"))  # another chat has a question
        await self.js(f"[...{card}.querySelectorAll('button')].find(e => e.innerText === 'Show the page').click()")
        await self.until(f"document.querySelector('canvas')?.offsetParent && {foot}.includes('Tester is waiting') && !{card}")
        await self.js("document.querySelector('.tooling [aria-label=Browser]').click()")
        await self.until(card)
        await self.js(f"[...{card}.querySelectorAll('button')].find(e => e.innerText === 'Hand to Tester').click()")
        self.assertIn("one!", await asyncio.wait_for(waits, 8))
        await self.until(f"!{card}")
        await self.js("document.querySelector('.tooling [aria-label=Browser]').click()")
        await self.until(f"document.querySelector('canvas')?.offsetParent && {foot}.includes('Tester is using this page') && document.activeElement.role === 'tab'")
        # A tab of the user's own beside it. The agent goes on in its tab.
        await self.js("document.querySelector('[aria-label=\"New browser tab\"]').click()")
        await self.until(f"{self.TABS}.join() === 'Browser,New tab*' && document.activeElement === {self.ADDRESS} && document.activeElement.value === ''")
        await self.type(f"{address}/two")
        await self.browser.press(self.tab, "Enter")
        second = "[...document.querySelectorAll('.note.foot')].find(e => e.offsetParent)?.innerText"
        await self.until(f"{self.TABS}.join() === 'Browser,two*' && {second}?.includes('You are using this page') && {second}.includes('Hand to Tester')", 20)
        self.assertIn("Tab: 1", await agent("snapshot"))
        await self.paint(red=False)
        # Looking at another tab than the one the agent waits for: the card brings that one back.
        await self.js("[...document.querySelectorAll('.work:not(.manage) [role=tab]')][0].click()")
        await self.until(f"{self.TABS}.join() === 'Browser*,two' && {foot}.includes('Tester is using') && !document.querySelector('.webtabs').offsetParent")
        waits = asyncio.create_task(agent("switch", tab=2))
        await self.until(card)
        await self.js(f"[...{card}.querySelectorAll('button')].find(e => e.innerText === 'Show the page').click()")
        await self.until(f"{tabs} === '1 one!|2 two*' && {foot}.includes('Tester is waiting')")
        # Handing it over keeps it on screen, and says where the agent is.
        await self.js(f"{control}.click()")
        self.assertIn("Tab: 2", await asyncio.wait_for(waits, 8))
        await agent("switch", tab=1)
        await self.until(f"{foot}.includes('Tester is working in tab 1') && {control}.innerText === 'Take over'")
        self.assertEqual(await self.js("document.querySelector('.webtabs .fc').getAttribute('aria-label')"), "Tab 1: one!. Tester works in this tab")
        # Each tab shows its own picture.
        await self.js("document.querySelector('.webtabs .fc').click()")
        await self.until("!document.querySelector('.webtabs').offsetParent")
        await self.paint(red=True)
        await agent("switch", tab=2)   # the pane follows the agent again
        await self.until(f"{tabs} === '1 one!|2 two*'")
        await self.paint(red=False)
        await self.js("document.querySelector('[aria-label=\"Close tab\"]').click()")
        await self.until(f"!document.querySelector('.webtabs').offsetParent && document.querySelector('canvas').getAttribute('aria-label') === 'Page: one!'")
        # When the agent is done, the page is the user's without any taking over.
        self.working.pop("1")
        await self.until(f"{foot}.includes('You are using this page') && !({control})")
        await self.size(390)
        await self.until("document.documentElement.scrollWidth <= innerWidth")

    LINES = "[...document.querySelectorAll('.manage .li .open b')].map(e => e.innerText)"
    ALERT = "document.querySelector('.manage .bad').innerText"

    async def manage(self, area: str, tab: str = "") -> None:
        """Open Team, Connections or Settings from the chat list."""
        await self.js(f"[...document.querySelectorAll('.mg')].find(e => e.offsetParent && e.title.startsWith({json.dumps(area)}) && e.ariaPressed !== 'true')?.click()")
        await self.until("!document.querySelector('.manage').hidden")
        if tab:
            await self.js(f"[...document.querySelectorAll('.sub button')].find(e => e.innerText.trim() === {json.dumps(tab)}).click()")
            await self.until(f"document.querySelector('.sub [aria-selected=true]').innerText.trim() === {json.dumps(tab)}")

    async def press(self, text: str, where: str = ".manage") -> None:
        """Press a button by its text or its label."""
        find = f"[...document.querySelectorAll('{where} button')].find(e => e.offsetParent && !e.disabled && [e.innerText.trim(), e.getAttribute('aria-label')].includes({json.dumps(text)}))"
        await self.until(find)
        await self.js(f"{find}.click()")

    async def item(self, name: str) -> None:
        find = f"[...document.querySelectorAll('.manage .li button.open')].find(e => e.querySelector('b').innerText === {json.dumps(name)})"
        await self.until(find)
        await self.js(f"{find}.click()")

    async def fill(self, label: str, text: str) -> None:
        find = f"[...document.querySelectorAll('.manage .f')].find(e => !e.hidden && e.querySelector('label')?.innerText === {json.dumps(label)}).querySelector('input, textarea, select')"
        await self.js(f"(() => {{ const e = {find}; e.focus(); e.value = {json.dumps(text)}; e.dispatchEvent(new Event('input', {{ bubbles: true }})); e.dispatchEvent(new Event('change', {{ bubbles: true }})); }})()")

    async def test_managing_agents(self) -> None:
        await self.manage("Team")
        await self.until(f"{self.LINES}.length > 3")
        self.assertEqual((await self.js(self.LINES))[0], "Orchestrator")
        # Edit, then undo.
        await self.item("Tester")
        self.assertEqual(await self.js("document.querySelector('.manage h1').innerText"), "Tester")
        await self.fill("Role", "Breaks things")
        await self.press("Save")
        await self.until("document.querySelector('.manage .page')?.innerText.includes('Breaks things')")
        self.assertEqual(agents.agent_configs()["tester"]["role"], "Breaks things")
        self.assertTrue(await self.js("document.querySelector('.manage').contains(document.activeElement)"))
        await self.press("Undo", "body")
        await self.until("!document.querySelector('.manage .page')?.innerText.includes('Breaks things')")
        # A copy is a new agent.
        await self.press("More for Tester")
        await self.menu("Duplicate")
        await self.until("document.querySelector('.manage form')")
        await self.press("Save")
        await self.until(f"{self.LINES}.includes('Tester 2') || {self.LINES}.includes('Tester-2')")
        self.assertIn("tester-2", agents.agent_configs())
        # Delete and restore.
        await self.press("More for Tester")
        await self.menu("Delete agent")
        await self.press("Restore")
        await self.until("![...document.querySelectorAll('.manage button')].some(e => e.innerText.trim() === 'Restore')")
        self.assertIn("tester", agents.agent_configs())
        # A name that is taken says so and keeps the form.
        await self.press("New agent")
        await self.fill("Name", "tester")
        await self.fill("Role", "Again")
        await self.fill("Instructions", "Test.")
        await self.press("Save")
        await self.until(self.ALERT)
        # Leaving asks first, everywhere.
        await self.js("document.querySelector('.manage [aria-label^=Close]').click()")
        await self.press("Cancel", "dialog")
        self.assertFalse(await self.js("document.querySelector('.manage').hidden"))
        await self.js("location.hash = '#/chat/3'")
        await self.until("document.querySelector('[aria-current]')?.href.endsWith('/3')")
        self.assertFalse(await self.js("document.querySelector('.manage').hidden"))
        await self.js("document.querySelector('.manage [aria-label^=Close]').click()")
        await self.until("document.querySelector('dialog')")
        await self.js("[...document.querySelectorAll('dialog button')].at(-1).click()")
        await self.until("document.querySelector('.manage').hidden")

    async def test_importing_agents(self) -> None:
        folder = self.home / "user" / ".claude" / "agents"
        folder.mkdir(parents=True)
        (folder / "helper.md").write_text("---\nname: helper\ndescription: Helps <b>out</b>.\ntools: Read\n---\nHelp.", encoding="utf-8")
        (folder / "tester.md").write_text("---\nname: tester\ndescription: Tests.\n---\nTest.", encoding="utf-8")
        await self.manage("Team")
        await self.press("Import")
        await self.until("document.querySelectorAll('dialog input').length === 2")
        self.assertEqual(await self.js("[...document.querySelectorAll('dialog input')].map(e => [e.checked, e.disabled])"), [[True, False], [False, True]])
        await self.press("Import", "dialog")
        await self.until(f"{self.LINES}.includes('Helper')")
        self.assertIn("Use only these tools: Read.", agents.agent_configs()["helper"]["instructions"])

    async def test_reading_and_editing_skills(self) -> None:
        root = self.home / "user" / ".claude" / "skills"
        text = "---\nname: tidy\ndescription: Tidies up.\n---\n# Tidy\n\nRead [the notes](notes.md), not `src/app.ts:3`. <img src=x onerror=alert(1)>\n"
        for name, data in {"tidy/SKILL.md": text, "tidy/notes.md": "Some **notes**\n", "synced/far/SKILL.md": text.replace("tidy", "far")}.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(data, encoding="utf-8")
        await self.manage("Team", "Skills")
        await self.until(f"{self.LINES}.join() === 'tidy,far'")
        await self.js("(() => { const e = document.querySelector('.manage .filt select'); e.value = 'mine'; e.dispatchEvent(new Event('change')); })()")
        self.assertEqual(await self.js(self.LINES), ["tidy"])
        await self.item("tidy")
        await self.until("document.querySelector('.manage .doc h1')")
        self.assertEqual(await self.js("[...document.querySelectorAll('.manage .doc a')].map(e => e.innerText)"), ["the notes"])
        self.assertFalse(await self.js("!!document.querySelector('.manage .doc img[onerror]')"))
        self.assertNotIn("description:", await self.js("document.querySelector('.manage .doc').textContent"))
        await self.js("document.querySelector('.manage .doc a').click()")
        await self.until("document.querySelector('.manage h1').innerText === 'notes.md'")
        await self.press("Back")
        await self.until("document.querySelector('.manage h1').innerText === 'tidy'")
        await self.press("Edit")
        await self.js("(() => { const e = document.querySelector('.manage textarea'); e.value = 'broken'; e.dispatchEvent(new Event('input', { bubbles: true })); })()")
        await self.press("Save")
        await self.until(self.ALERT)
        await self.js(f"(() => {{ const e = document.querySelector('.manage textarea'); e.value = {json.dumps(text)} + 'More'; e.dispatchEvent(new Event('input', {{ bubbles: true }})); }})()")
        await self.press("Save")
        await self.until("document.querySelector('.manage .doc')?.textContent.includes('More')")
        self.assertTrue((root / "tidy/SKILL.md").read_text(encoding="utf-8").rstrip().endswith("More"))
        await self.press("Undo", "body")
        await self.until("!document.querySelector('.manage .doc').textContent.includes('More')")
        # Synced skills can only be read.
        await self.press("Back")
        await self.js("(() => { const e = document.querySelector('.manage .filt select'); e.value = 'all'; e.dispatchEvent(new Event('change')); })()")
        await self.item("far")
        await self.until("document.querySelector('.manage .doc')?.textContent.includes('Read-only')")
        self.assertFalse(await self.js("[...document.querySelectorAll('.manage button')].some(e => e.offsetParent && e.innerText.trim() === 'Edit')"))

    async def test_the_slash_list_shows_a_skill_added_on_disk(self) -> None:
        shop = self.home / "shop"
        self.folders.append({"path": str(shop), "pinned": False, "exists": True})
        shop.mkdir()
        self.chats = [*self.chats, chat(6, "Fresh skills", str(shop))]
        offered = "[...document.querySelectorAll('.slash:not([hidden]) [role=option] b')].map(e => e.textContent).join()"
        clear = "(() => { const e = document.querySelector('.comp textarea'); e.value = ''; e.dispatchEvent(new Event('input', { bubbles: true })); })()"
        await self.until("[...document.querySelectorAll('.cr')].some(e => e.innerText.includes('Fresh skills'))")
        await self.open("6")
        await self.js("document.querySelector('.comp textarea').focus()")
        await self.type("/")
        await self.until(f"{offered} === '/review,/release,/test'")
        await self.js(clear)

        def add(name: str) -> None:
            (shop / ".claude/skills" / name).mkdir(parents=True)
            (shop / ".claude/skills" / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: New.\n---\n", encoding="utf-8")

        # Starting a / word asks again, and the open list takes it in. An answer still on its way
        # read the folders before the skill was added, so it asks once more after that one.
        self.held, self.reading = threading.Event(), threading.Event()
        await self.js("dispatchEvent(new Event('focus'))")
        await self.wait_for(self.reading.is_set)
        add("fresh")
        await self.type("/")
        held, self.held = self.held, None
        held.set()
        await self.until(f"{offered} === '/review,/release,/test,/fresh'")
        await self.js(clear)
        # So does the slash button.
        add("later")
        await self.js("document.querySelector('.comp [aria-label=Commands]').click()")
        await self.until(f"{offered} === '/review,/release,/test,/fresh,/later'")
        # Typing on in the same / word doesn't ask again.
        asked = agents.list_skills.call_count
        await self.type("la")
        await self.until(f"{offered} === '/later'")
        self.assertEqual(agents.list_skills.call_count, asked)
        await self.js(clear)
        # Coming back to the tab asks again, for a skill installed from a terminal.
        await self.js("window.dispatchEvent(new Event('focus'))")
        for _ in range(80):
            if agents.list_skills.call_count > asked:
                break
            await asyncio.sleep(0.1)
        self.assertGreater(agents.list_skills.call_count, asked)

    async def test_moving_and_copying_skills(self) -> None:
        mine, shop, docs = self.home / "user/.claude/skills", self.home / "shop", self.home / "docs"
        for name in ("tidy", "synced/far"):
            (mine / name).mkdir(parents=True)
            (mine / name / "SKILL.md").write_text(f"---\nname: {Path(name).name}\ndescription: Helps.\n---\n# Hello\n", encoding="utf-8")
        for path in (shop, docs):
            path.mkdir()
        self.folders[:] = [{"path": str(path), "pinned": False, "exists": True} for path in (shop, docs)]
        offered = "[...document.querySelectorAll('.slash [role=option] b')].map(e => e.textContent).join()"
        places, title = "[...document.querySelectorAll('dialog .rows button')].map(e => [e.textContent.trim(), e.disabled])", "document.querySelector('.manage h1').innerText"
        groups = "[...document.querySelectorAll('.manage .part')].map(e => e.innerText.replace(/\\s+/g, ' ').trim())"
        self.chats = [chat(1, "CSV export", str(shop)), chat(3, "Docs", str(docs))]
        await self.open("1")
        await self.manage("Team", "Skills")
        await self.until(f"{self.LINES}.join() === 'tidy,far'")
        # From the list.
        await self.press("More for tidy")
        await self.menu("Move to…")
        await self.until("document.querySelector('dialog .rows')")
        self.assertEqual(await self.js(places), [["All projects on this computer (already there)", True], ["shop", False], ["docs", False]])
        self.assertIn("Claude Code", await self.js("document.querySelector('dialog').innerText"))
        self.assertEqual(await self.js("document.activeElement.textContent.trim()"), "shop")
        await self.press("shop", "dialog")
        await self.until(f"{groups}.some(e => e.startsWith('Project: shop'))")
        await self.until("document.querySelector('.toast')?.innerText.includes('Moved tidy to shop')")
        self.assertEqual([(path / ".claude/skills/tidy/SKILL.md").is_file() for path in (shop, self.home / "user")], [True, False])
        self.assertEqual(await self.js("document.activeElement.querySelector('b')?.innerText"), "tidy")
        # Chats in that project offer it at / right away, and others don't.
        for number, names in (("1", "/tidy"), ("3", "")):
            await self.open(number)
            await self.js("document.querySelector('.comp textarea').focus()")
            await self.type("/t")
            await self.until(f"{offered} === {json.dumps(','.join(filter(None, ['/test', names])))}")
            await self.js("(() => { const e = document.querySelector('.comp textarea'); e.value = ''; e.dispatchEvent(new Event('input', { bubbles: true })); })()")
        await self.manage("Team", "Skills")
        # From the skill's own page, which goes on showing it. Undo works there as well.
        await self.item("tidy")
        await self.until(f"{title} === 'tidy'")
        await self.press("Move or copy")
        await self.menu("Move to…")
        await self.press("docs", "dialog")
        await self.until("document.querySelector('.manage .doc').innerText.includes('Project: docs')")
        self.assertFalse((shop / ".claude/skills/tidy").exists())
        await self.until("document.querySelector('.toasts').innerText.includes('Moved tidy to docs')")  # until then, the last Undo is the one from before
        await self.js("[...document.querySelectorAll('.toast button')].filter(e => e.innerText.trim() === 'Undo').at(-1).click()")
        await self.until("document.querySelector('.manage .doc').innerText.includes('Project: shop')")
        self.assertTrue((shop / ".claude/skills/tidy/SKILL.md").is_file())
        await self.press("Back")
        # What the user can't change can only be copied.
        await self.press("More for far")
        await self.until("document.querySelector('[role=menu]')")
        self.assertEqual(await self.js("[...document.querySelectorAll('[role=menu] button')].map(e => e.innerText.trim())"), ["Copy to…"])
        await self.menu("Copy to…")
        await self.press("docs", "dialog")
        await self.until(f"{self.LINES}.filter(e => e === 'far').length === 2")
        self.assertTrue((mine / "synced/far/SKILL.md").is_file() and (docs / ".claude/skills/far/SKILL.md").is_file())
        # One that comes with stationcrew is for all providers once it is copied.
        (skills.BUNDLED / "starter").mkdir(parents=True)
        (skills.BUNDLED / "starter/SKILL.md").write_text("---\nname: starter\ndescription: Helps.\n---\n# Hello\n", encoding="utf-8")
        await self.press("More for starter")
        await self.menu("Copy to…")
        await self.until("document.querySelector('dialog')?.innerText.includes('Claude Code, Codex, Cursor')")
        await self.press("All projects on this computer", "dialog")
        await self.until(f"{groups}.some(e => e.startsWith('Yours'))")
        self.assertTrue((self.home / "user/.agents/skills/starter/SKILL.md").is_file() and (mine / "starter/SKILL.md").is_file())

    async def test_commands(self) -> None:
        saved = lambda: {item["name"]: item for item in agents.load_config().get("commands", [])}  # noqa: E731
        await self.manage("Team", "Commands")
        await self.until(f"{self.LINES}.includes('HANDOFF')")
        count = len(await self.js(self.LINES))
        await self.js("document.querySelector('.manage [role=switch][aria-label=KILL]').click()")
        await self.until("document.querySelector('.manage [role=switch][aria-label=KILL]').getAttribute('aria-checked') === 'false'")
        end = time.monotonic() + 5
        while saved().get("KILL", {}).get("enabled") is not False and time.monotonic() < end:
            await asyncio.sleep(0.05)
        self.assertFalse(saved()["KILL"]["enabled"])
        await self.press("New command")
        await self.fill("Name", "question")
        await self.press("Save")
        await self.until(f"{self.LINES}.includes('QUESTION')")
        await self.press("More for QUESTION")
        await self.menu("Delete command")
        await self.until(f"{self.LINES}.length === {count}")
        await self.press("Reset commands")
        await self.press("Reset commands", "dialog")
        await self.until("document.querySelector('.manage [role=switch][aria-label=KILL]').getAttribute('aria-checked') === 'true'")

    async def test_project_memory(self) -> None:
        root = self.shop()
        long = "a" * 5000
        crew.write_memory(long, root)
        await self.open("1")
        await self.manage("Team", "Memory")
        await self.until("document.querySelector('.manage textarea')?.value.length === 5000")
        self.assertIn("4,000", await self.js("document.querySelector('.manage .asked').innerText"))
        await self.fill("Memory", long + " mine")
        await self.press("Save")
        # The button is also off while it saves.
        await self.wait_for(lambda: crew.whole_memory(root) == long + " mine")
        await self.until("document.querySelector('.manage .tb.pri').disabled && [...document.querySelectorAll('.toast')].some(e => e.innerText.includes('Saved'))")
        # An agent writes while the user types: nobody's text is lost.
        await self.fill("Memory", "from the user")
        crew.write_memory("from an agent", root)
        await self.press("Save")
        await self.until(self.ALERT)
        self.assertEqual(crew.whole_memory(root), "from an agent")
        self.assertEqual(await self.js("document.querySelector('.manage textarea').value"), "from the user")

    async def test_memory_of_a_project_and_its_folders(self) -> None:
        for name in ("web", "api"):
            (self.home / name).mkdir()
        web, api = str(self.home / "web"), str(self.home / "api")
        self.folders[:] = [{"path": path, "pinned": False, "exists": True} for path in (web, api, "/home/me/docs")]
        made = agents.save_project("", "Shop", [{"path": web, "note": ""}, {"path": api, "note": ""}])
        chats.update_chat("1", project=web, group=made["id"])
        crew.write_memory("In euros", group=made["id"])
        await self.open("1")
        await self.until("document.querySelector('.pick').innerText.trim() === 'Shop'")
        await self.manage("Team", "Memory")
        await self.until("document.querySelector('.manage textarea')?.value === 'In euros'")
        self.assertEqual(await self.js("[...document.querySelectorAll('.manage select option')].map(e => e.innerText.split(' · ')[0])"), ["Shop", "web", "api", "docs"])
        await self.fill("Memory", "In dollars")
        await self.press("Save")
        # The button is also off while it saves, and switching then would ask about unsaved changes.
        await self.until("document.querySelector('.manage .tb.pri').disabled && [...document.querySelectorAll('.toast')].some(e => e.innerText.includes('Saved'))")
        self.assertEqual((crew.whole_memory(group=made["id"]), crew.whole_memory(web)), ("In dollars", ""))
        await self.js(f"(s => {{ s.value = {json.dumps(api)}; s.dispatchEvent(new Event('change')); }})(document.querySelector('.manage select'))")
        await self.until("document.querySelector('.manage textarea').value === '' && document.querySelector('.manage').innerText.includes('the same in every project')")
        await self.fill("Memory", "In Go")
        await self.press("Save")
        await self.wait_for(lambda: crew.whole_memory(api) == "In Go")
        # The folder of a task is on the agent's line.
        self.write("1", [("user", "you", "Go")])
        chats.append_event("1", "handoff", "tester", "Look at the server", folder="api")
        chats.append_event("1", "handoff", "researcher", "Compare both")
        await self.js("document.querySelector('.manage [aria-label=Close]')?.click()")
        await self.until("[...document.querySelectorAll('.job .where')].map(e => e.hidden ? '' : e.innerText).join() === 'api,'")

    async def test_the_page_says_when_it_was_updated(self) -> None:
        notice = "document.querySelector('#notice')"
        await self.open("1")
        await asyncio.sleep(2)
        self.assertTrue(await self.js(f"{notice}.hidden"))
        with mock.patch.object(server, "VERSION", "another"):
            await self.until(f"{notice}.innerText.includes('stationcrew was updated')")
            # It can wait, and is not said again for the same version.
            await self.js(f"{notice}.querySelector('[aria-label]').click()")
            await asyncio.sleep(2)
            self.assertTrue(await self.js(f"{notice}.hidden"))
        await self.until(f"{notice}.innerText.includes('stationcrew was updated')")
        await self.js("(b => { b.focus(); })(document.querySelector('.box textarea, textarea'))")
        await self.type("Half a thought")
        await self.js("window.old = true; [...document.querySelectorAll('#notice button')].find(e => e.innerText === 'Reload').click()")
        await self.until("!window.old && document.querySelector('textarea')?.value === 'Half a thought'")
        self.assertTrue(await self.js(f"{notice}.hidden"))

    async def test_providers(self) -> None:
        await self.manage("Connections")
        groups = "[...document.querySelectorAll('.manage .part')].map(e => e.innerText.replace(/\\s+/g, ' ').trim())"
        await self.until(f"{groups}.length === 3 && !document.querySelector('.manage .page').innerText.includes('Checking')")
        self.assertEqual(await self.js(self.LINES), ["Codex", "Claude Code", "Cursor"])
        # Installing: a command where there is one, a link always.
        await self.press("Install")
        await self.until("document.querySelector('dialog a')")
        self.assertEqual(await self.js("[document.querySelector('dialog a').href, !!document.querySelector('dialog code')]"), ["https://cursor.example/", False])
        await self.browser.press(self.tab, "Escape")
        await self.until("!document.querySelector('dialog')")
        # The checks start each provider, so they don't repeat until a sign-in is under way.
        before = len(self.checked)
        await asyncio.sleep(6)
        self.assertEqual(len(self.checked), before)
        await self.press("Sign in")
        await self.until("document.querySelector('.manage .st.run')")
        self.assertEqual(self.signed, ["codex"])
        self.states["codex"] = "ready"
        await self.until(f"{groups}.length === 2", 12)
        # Where no window can open, the command is shown.
        self.states["codex"], self.window = "sign", False
        await self.press("Check all again")
        await self.press("Sign in")
        await self.until("document.querySelector('dialog code')?.innerText === 'codex login'")

    async def test_mcp_servers(self) -> None:
        user = self.home / "user"
        user.mkdir(exist_ok=True)
        (user / ".claude.json").write_text(json.dumps({"mcpServers": {"docs": {"url": "https://u:secret1@docs.dev/mcp?key=secret2"}}}), encoding="utf-8")
        await self.manage("Connections", "MCP servers")
        await self.until(f"{self.LINES}.join() === 'docs'")
        self.assertNotIn("secret", await self.js("document.body.innerHTML"))
        await self.js("document.querySelector('.manage [role=switch]').click()")
        end = time.monotonic() + 5
        while mcps.catalog()[0]["on"] and time.monotonic() < end:
            await asyncio.sleep(0.05)
        self.assertFalse(mcps.catalog()[0]["on"])
        await self.press("Check connections")
        await self.press("Sign in")
        end = time.monotonic() + 5
        while not self.signed and time.monotonic() < end:
            await asyncio.sleep(0.05)
        self.assertEqual(self.signed, ["claude:docs"])
        # Add one to Cursor, with a key.
        await self.press("Add server")
        await self.fill("Name", "board")
        await self.fill("Web address", "https://board.dev/mcp")
        await self.fill("Headers, one per line (optional)", "no colon")
        await self.js("[...document.querySelectorAll('.manage [type=checkbox]')].forEach(e => { if (e.checked !== (e.value === 'cursor')) e.click(); })")
        await self.press("Save")
        await self.until(self.ALERT)
        await self.fill("Headers, one per line (optional)", "Authorization: Bearer top:secret")
        await self.press("Save")
        await self.until(f"{self.LINES}.includes('board')")
        config = json.loads((user / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
        self.assertEqual(config["mcpServers"]["board"]["headers"], {"Authorization": "Bearer top:secret"})
        self.assertNotIn("top:secret", await self.js("document.body.innerHTML"))
        await self.press("More for board")
        await self.menu("Remove")
        await self.press("Remove", "dialog")
        await self.until(f"{self.LINES}.join() === 'docs'")
        self.assertEqual(json.loads((user / ".cursor" / "mcp.json").read_text(encoding="utf-8"))["mcpServers"], {})

    async def test_managing_covers_the_panes_and_gives_them_back(self) -> None:
        self.member("1", "tester", "Working on it")
        await self.open("1")
        await self.js("document.querySelector('.tooling [aria-label=Crew]').click()")
        await self.until("document.querySelector('.work:not(.manage)').offsetParent")
        panes = await self.js(self.TABS)
        await self.manage("Settings", "Shortcuts")
        self.assertFalse(await self.js("!!document.querySelector('.work:not(.manage)').offsetParent"))
        await self.browser.press(self.tab, "ArrowLeft")
        await self.until("document.querySelector('.sub [aria-selected=true]') === document.activeElement && document.activeElement.innerText.trim() !== 'Shortcuts'")
        await self.js("document.querySelector('.manage [aria-label^=Close]').click()")
        await self.until("document.querySelector('.work:not(.manage)').offsetParent")
        self.assertEqual(await self.js(self.TABS), panes)
        self.assertEqual(await self.js("[document.querySelector('.manage').hidden, document.activeElement.tagName]"), [True, "TEXTAREA"])
        # On a phone it takes the whole width, with a way back, and nothing sticks out sideways.
        await self.size(390)
        await self.js("document.querySelector('[aria-controls=chats]').click()")
        await self.manage("Team")
        await self.until(f"{self.LINES}.length > 3")
        self.assertEqual(await self.js("[document.documentElement.scrollWidth, Math.round(document.querySelector('.manage').getBoundingClientRect().width)]"), [390, 390])
        await self.item("Tester")
        self.assertEqual(await self.js("document.documentElement.scrollWidth"), 390)
        await self.js("document.querySelector('.manage [aria-label^=Close]').click()")
        await self.until("document.querySelector('.manage').hidden")
        self.assertEqual(await self.js("document.querySelectorAll('.mg').length"), 6)

if __name__ == "__main__":
    unittest.main()
