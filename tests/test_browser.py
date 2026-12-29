"""The browser: who may use it, what agents are given, and real pages in a real Chrome."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import agents  # noqa: E402
from stationcrew import browser  # noqa: E402
from stationcrew import chats  # noqa: E402
from stationcrew import security  # noqa: E402
from stationcrew import server  # noqa: E402

HERE = "http://127.0.0.1:8765"
AGENT = {"name": "tester-c1", "alias": "tester", "chat": "1", "runtime": "claude", "cwd": "x"}


class StateCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        for patch in (
            mock.patch.object(agents, "STATE_DIR", self.state),
            mock.patch.object(agents, "agent_configs", return_value={"tester-c1": AGENT, "tester": {**AGENT, "chat": None}}),
            mock.patch.object(chats, "get_chat", return_value={"id": "1"}),
        ):
            patch.start()
            self.addCleanup(patch.stop)


class AccessTests(StateCase):
    def setUp(self) -> None:
        super().setUp()
        server.app.state.browser = browser.Browser()
        self.addCleanup(lambda: delattr(server.app.state, "browser"))
        self.client = TestClient(server.app, base_url=HERE, follow_redirects=False)

    def ask(self, method: str = "ping", agent: str = "tester-c1", key: str | None = None, headers: dict | None = None, **params):
        auth = {"authorization": f"Bearer {browser.key_for(agent) if key is None else key}"}
        return self.client.post(f"/mcp/browser/{agent}", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, headers={**auth, **(headers or {})})

    def test_each_agent_needs_its_own_key(self) -> None:
        self.assertEqual(self.ask().json()["result"], {})
        for key in ("", "wrong", browser.key_for("planner-c1"), security.token()):
            self.assertEqual(self.ask(key=key).status_code, 401, key)
        self.assertEqual(self.ask(agent="tester").status_code, 404)  # Not in a chat.
        # The key opens nothing else.
        self.assertEqual(self.client.get("/api/chats", headers={"authorization": f"Bearer {browser.key_for('tester-c1')}"}).status_code, 401)

    def test_websites_can_not_reach_the_tools(self) -> None:
        self.assertEqual(self.ask(headers={"origin": "https://evil.example"}).status_code, 403)
        self.assertEqual(self.ask(headers={"host": "evil.example"}).status_code, 403)

    def test_protocol(self) -> None:
        for asked, given in (("2025-06-18", "2025-06-18"), ("2099-01-01", browser.VERSIONS[0])):
            self.assertEqual(self.ask("initialize", protocolVersion=asked).json()["result"]["protocolVersion"], given)
        names = [tool["name"] for tool in self.ask("tools/list").json()["result"]["tools"]]
        self.assertIn("browser_open", names)
        self.assertEqual(self.ask("nope").json()["error"]["code"], -32601)
        self.assertEqual(self.ask(headers={"mcp-protocol-version": "2026-07-28"}).status_code, 400)
        auth = {"authorization": f"Bearer {browser.key_for('tester-c1')}"}
        note = self.client.post("/mcp/browser/tester-c1", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=auth)
        self.assertEqual((note.status_code, note.content), (202, b""))
        self.assertEqual(self.client.post("/mcp/browser/tester-c1", content="{", headers=auth).status_code, 400)
        self.assertEqual(self.client.get("/mcp/browser/tester-c1", headers=auth).status_code, 405)

    def test_bad_calls_are_explained_without_starting_chrome(self) -> None:
        with mock.patch.object(browser, "find_browser", side_effect=AssertionError("started")):
            for tool, args, says in (
                ("browser_open", {}, "url is missing"),
                ("browser_open", {"url": "file:///C:/secret.txt"}, "Only web addresses"),
                ("browser_open", {"url": 5}, "must be of type string"),
                ("browser_click", {"what": "x"}, "Unknown argument"),
                ("browser_snapshot", {}, "browser_open"),
                ("browser_fly", {}, "no tool"),
            ):
                result = self.ask("tools/call", name=tool, arguments=args).json()["result"]
                self.assertTrue(result["isError"], tool)
                self.assertIn(says, result["content"][0]["text"])

    def test_the_live_panel_is_for_the_signed_in_page_only(self) -> None:
        def connects(**headers: str) -> bool:
            try:
                with self.client.websocket_connect("ws://127.0.0.1:8765/api/chats/1/browser", headers=headers) as socket:
                    return socket.receive_json()["tabs"] == []
            except WebSocketDisconnect:
                return False

        own = {"origin": HERE, "host": "127.0.0.1:8765"}
        self.assertFalse(connects(**own))
        self.client.get("/", params={"token": security.token()})
        self.assertTrue(connects(**own))
        self.assertFalse(connects(host="127.0.0.1:8765"))
        self.assertFalse(connects(**{**own, "origin": "https://evil.example"}))
        self.assertFalse(connects(origin="http://evil.example", host="evil.example"))


class LaunchTests(StateCase):
    def test_every_app_gets_the_browser_without_its_settings_changing(self) -> None:
        key = browser.key_for("tester-c1")
        for runtime in ("claude", "cursor"):
            flag, path = browser.launch_args({**AGENT, "runtime": runtime})
            saved = json.loads((Path(path) if runtime == "claude" else Path(path) / "mcp.json").read_text(encoding="utf-8"))
            self.assertEqual(flag, "--mcp-config" if runtime == "claude" else "--plugin-dir")
            self.assertEqual(saved["mcpServers"][browser.NAME]["headers"]["Authorization"], f"Bearer {key}")
            self.assertIsNone(browser.environment({**AGENT, "runtime": runtime}))
        codex = {**AGENT, "runtime": "codex"}
        self.assertNotIn(key, " ".join(browser.launch_args(codex)))
        self.assertEqual(browser.environment(codex)[browser.KEY_ENV], key)

    def test_agents_outside_chats_have_none(self) -> None:
        self.assertEqual(browser.launch_args({**AGENT, "chat": None}), [])

    def test_user_agent_does_not_say_headless(self) -> None:
        base = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
        for own, sent in (
            (base + "HeadlessChrome/131.0.6778.86 Safari/537.36", base + "Chrome/131.0.6778.86 Safari/537.36"),
            (base + "HeadlessChrome/140.0.0.0 Safari/537.36 Edg/140.0.0.0", base + "Chrome/140.0.0.0 Safari/537.36 Edg/140.0.0.0"),
            (base + "Chrome/131.0.0.0 Safari/537.36", base + "Chrome/131.0.0.0 Safari/537.36"),
        ):
            self.assertEqual(browser.clean_user_agent(own), sent)

    def test_addresses(self) -> None:
        for typed, opened in (("localhost:3000/a", "http://localhost:3000/a"), ("example.com", "https://example.com"), ("127.0.0.1:80", "http://127.0.0.1:80"), (" http://x.dev ", "http://x.dev")):
            self.assertEqual(browser.web_address(typed), opened)
        for bad in ("file:///c:/x", "javascript:alert(1)", "chrome://settings", "", "a b", "data://x", "http://"):
            with self.assertRaises(browser.BrowserError, msg=bad):
                browser.web_address(bad)


PAGES = {
    "/": """<title>Shop</title><h1>Shop <a href="/two">Next page</a></h1><style>.off{display:none}</style>
      <p>Read <b>this</b> first.</p><p class="off">Hidden words</p><script>console.log("hello log"); setTimeout(() => { throw new Error("broken") })</script>
      <form action="/two"><label>Email <input name="email" value="old"></label><input type="password" aria-label="Pass" value="hunter2">
      <select aria-label="Size"><option>Small<option>Large</select><input type="date" aria-label="Day"><button>Send</button></form>
      <button onclick="this.textContent = confirm('Sure?') ? 'yes' : 'no'">Ask</button>
      <div style="cursor:pointer" id="card">Card</div><script>card.addEventListener("click", () => card.textContent = "Card opened")</script>
      <div id="host"></div><script>host.attachShadow({mode:"open"}).innerHTML = "<button>Inside shadow</button>"</script>
      <iframe src="/frame" title="Inner" style="margin:30px"></iframe>
      <a href="/two" target="_blank" rel="noopener">New window</a>""",
    "/two": "<title>Two</title><p>Second page</p><button>Only here</button>",
    "/frame": "<button onclick=\"this.textContent='Frame clicked'\">In frame</button>",
    "/covered": "<button>Under</button><div style='position:fixed;inset:0;background:#fff'>Cookie banner</div>",
    "/long": "<p>" + "word " * 8000 + "</p><p>The end</p>",
}


class Site(BaseHTTPRequestHandler):
    agents: list[str] = []

    def do_GET(self) -> None:  # noqa: N802
        self.agents.append(self.headers.get("User-Agent", ""))
        page = PAGES.get(self.path.split("?")[0])
        self.send_response(200 if page else 404)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write((page or "").encode())

    def log_message(self, *_args) -> None:
        pass


def has_browser() -> bool:
    try:
        return bool(browser.find_browser())
    except browser.BrowserError:
        return False


@unittest.skipUnless(has_browser(), "needs Chrome or Edge")
class RealPageTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.object(agents, "STATE_DIR", Path(tmp.name))
        patch.start()
        self.addCleanup(patch.stop)
        site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        self.addCleanup(site.server_close)
        self.addCleanup(site.shutdown)
        self.site = f"http://127.0.0.1:{site.server_port}"
        self.browser = browser.Browser()
        self.addAsyncCleanup(self.browser.stop)

    async def use(self, tool: str, who: str = "tester", fails: bool = False, **args) -> str:
        result = await browser.run_tool(self.browser, "1", who, f"browser_{tool}", args)
        text = "\n".join(part.get("text", "") for part in result["content"])
        self.assertEqual(result["isError"], fails, text)
        return text

    @staticmethod
    def ref(page: str, label: str) -> str:
        return page.split(f'"{label}"')[0].rsplit("[", 1)[1].split()[0]

    async def test_reads_and_uses_a_page(self) -> None:
        page = await self.use("open", url=self.site)
        for part in ("# Shop", "Read this first.", "Inside shadow", "In frame", 'options=["Small", "Large"]'.replace(", ", ","), "Card"):
            self.assertIn(part, page)
        self.assertNotIn("Hidden words", page)
        self.assertNotIn("hunter2", page)
        self.assertIn('"new@x.dev"', await self.use("type", ref=self.ref(page, "Email"), text="new@x.dev"))
        self.assertIn('value="Large"', await self.use("select", ref=self.ref(page, "Size"), option="Large"))
        self.assertIn('value="2026-01-31"', await self.use("type", ref=self.ref(page, "Day"), text="2026-01-31"))
        self.assertIn("Card opened", await self.use("click", ref=self.ref(page, "Card")))
        self.assertIn("Frame clicked", await self.use("click", ref=self.ref(page, "In frame")))
        log = await self.use("console")
        self.assertIn("hello log", log)
        self.assertIn("broken", log)
        after = await self.use("type", ref=self.ref(page, "Email"), text="b@x.dev", submit=True)
        self.assertIn("Second page", after)
        self.assertIn("email=b%40x.dev", after)
        # A ref from the page before never points at something on this one.
        self.assertIn("not on the page any more", await self.use("click", fails=True, ref=self.ref(page, "Email")))
        self.assertIn("# Shop", await self.use("back"))
        self.assertIn("no page to go back", await self.use("back", fails=True))
        # The user can follow what happened and where, without seeing typed text.
        viewer = browser.Viewer("1")
        state = self.browser.state(viewer)
        texts = [step["text"] for step in state["steps"]]
        self.assertEqual(texts[:4], [f"Opened {self.site}", 'Typed in "Email"', 'Chose "Large" in "Size"', 'Typed in "Day"'])
        self.assertIn('Clicked "Card"', texts)
        self.assertNotIn("new@x.dev", " ".join(texts))
        self.assertEqual((texts[-1], state["steps"][-1]["failed"]), ("Going back did not work", True))
        self.assertFalse(state["spot"]["click"])
        self.assertTrue(0 < state["spot"]["x"] < browser.WIDTH and 0 < state["spot"]["y"] < browser.HEIGHT)

    async def test_dialogs_windows_and_covered_elements(self) -> None:
        page = await self.use("open", url=self.site)
        said = await self.use("click", ref=self.ref(page, "Ask"))
        self.assertIn('confirm dialog: "Sure?". It was dismissed', said)
        self.assertIn('button "no"', said)
        await self.use("dialog", accept=True)
        self.assertIn('button "yes"', await self.use("click", ref=self.ref(said, "no")))
        await self.use("click", ref=self.ref(page, "New window"))
        for _ in range(20):
            now = await self.use("snapshot")
            if "Second page" in now:
                break
            await asyncio.sleep(0.1)
        self.assertIn("Second page", now)
        self.assertIn("# Shop", await self.use("back"))
        covered = await self.use("open", url=f"{self.site}/covered")
        self.assertIn("Cookie banner", await self.use("click", fails=True, ref=self.ref(covered, "Under")))
        long = await self.use("open", url=f"{self.site}/long")
        self.assertNotIn("The end", long)
        self.assertIn("The end", await self.use("snapshot", start=39_000))

    async def test_agents_have_their_own_tabs_and_the_user_can_step_in(self) -> None:
        viewer = browser.Viewer("1")
        self.browser.viewers.add(viewer)
        await self.browser.user_action(viewer, {"do": "open", "url": self.site})
        self.assertEqual(self.browser.state(viewer)["who"], "You")
        # The first agent continues where the user is; the next one gets its own page.
        page = await self.use("snapshot")
        await asyncio.gather(self.use("open", who="researcher", url=f"{self.site}/two"), self.use("snapshot"))
        self.assertEqual({tab["who"] for tab in self.browser.state(viewer)["tabs"]}, {"tester", "researcher"})
        self.assertIn("# Shop", await self.use("snapshot"))

        await self.browser.user_action(viewer, {"do": "pick", "who": "tester"})
        await self.browser.update_casts()
        tab = self.browser.shown(viewer)
        for _ in range(50):
            if tab.frame:
                break
            await asyncio.sleep(0.1)
        self.assertTrue(tab.frame.startswith(b"\xff\xd8"), "no live picture")
        self.assertEqual(self.browser.state(viewer)["title"], "Shop")

        # A question caused by the user waits for the user.
        spot = await self.browser._call(tab, "point", self.ref(page, "Ask"))
        mouse = {"do": "mouse", "x": spot["x"], "y": spot["y"], "button": "left", "clickCount": 1}
        await self.browser.user_action(viewer, {**mouse, "type": "mousePressed", "buttons": 1})
        release = asyncio.create_task(self.browser.user_action(viewer, {**mouse, "type": "mouseReleased"}))
        for _ in range(50):
            if self.browser.state(viewer)["dialog"]:
                break
            await asyncio.sleep(0.05)
        self.assertEqual(self.browser.state(viewer)["dialog"]["text"], "Sure?")
        await self.browser.user_action(viewer, {"do": "dialog", "accept": True})
        await release
        self.assertIn('button "yes"', await self.use("snapshot"))

    async def test_pages_and_popups_do_not_say_headless(self) -> None:
        Site.agents.clear()
        page = await self.use("open", url=self.site)
        await self.use("click", ref=self.ref(page, "New window"))
        await self.use("wait", seconds=1)
        self.assertGreaterEqual(len(Site.agents), 3, Site.agents)  # the page, its frame and the popup
        for sent in Site.agents:
            self.assertIn("Chrome/", sent)
            self.assertNotIn("Headless", sent)
        for page in self.browser.tabs[("1", "tester")].pages:
            seen = await self.browser.cdp.send("Runtime.evaluate", {"expression": "navigator.userAgent", "returnByValue": True}, page.session)
            self.assertNotIn("Headless", seen["result"]["value"])

    async def test_starts_again_after_chrome_closes(self) -> None:
        await self.use("open", url=self.site)
        await self.browser.cdp.send("Browser.close")
        await asyncio.sleep(1)
        self.assertIn("browser_open", await self.use("snapshot", fails=True))
        self.assertIn("# Shop", await self.use("open", url=self.site))


if __name__ == "__main__":
    unittest.main()
