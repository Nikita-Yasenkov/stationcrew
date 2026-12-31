"""The browser: who may use it, what agents are given, and real pages in a real Chrome."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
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
from tests import shared_chrome  # noqa: E402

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
                ("browser_click", {"x": 1, "y": 1, "button": "back"}, "Unknown button: back. Use left, right or middle"),
                ("browser_click", {"x": 1, "y": 1, "modifiers": ["Hyper"]}, "Unknown modifier: Hyper"),
                ("browser_click", {"x": 1, "y": 1, "modifiers": "Control"}, "must be of type array"),
                ("browser_drag", {"ref": "1-1", "to": "1-2"}, "Unknown argument: to"),
                ("browser_snapshot", {}, "browser_open"),
                ("browser_fly", {}, "no tool"),
            ):
                result = self.ask("tools/call", name=tool, arguments=args).json()["result"]
                self.assertTrue(result["isError"], tool)
                self.assertIn(says, result["content"][0]["text"])

    def test_the_live_panel_is_for_the_signed_in_page_only(self) -> None:
        def connects(query: str = "", **headers: str) -> bool:
            try:
                with self.client.websocket_connect(f"ws://127.0.0.1:8765/api/chats/1/browser{query}", headers=headers) as socket:
                    return socket.receive_json()["tabs"] == []
            except WebSocketDisconnect:
                return False

        own = {"origin": HERE, "host": "127.0.0.1:8765"}
        self.assertFalse(connects(**own))
        self.client.get("/", params={"token": security.token()})
        self.assertTrue(connects(**own))
        self.assertTrue(connects("?tab=m1k2", **own))
        self.assertFalse(connects("?tab=../x", **own))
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


class UploadTests(StateCase):
    def setUp(self) -> None:
        super().setUp()
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.project, self.outside = Path(tmp.name) / "project", Path(tmp.name) / "elsewhere"
        for folder in (self.project, self.outside):
            folder.mkdir()
        self.resume = self.project / "resume.pdf"
        self.resume.write_bytes(b"%PDF-1.4 resume")

    def test_arguments_are_checked_without_starting_chrome(self) -> None:
        tool = next(item for item in browser.TOOLS if item["name"] == "browser_upload")
        self.assertEqual(tool["inputSchema"]["properties"]["paths"]["type"], "array")
        self.assertEqual(tool["inputSchema"]["properties"]["paths"]["items"], {"type": "string"})
        self.assertEqual(tool["inputSchema"]["required"], ["paths"])
        self.assertIn("instead of asking the user", tool["description"])
        (self.outside / "secret.txt").write_text("x", encoding="utf-8")
        with mock.patch.object(browser, "find_browser", side_effect=AssertionError("started")), mock.patch.object(browser, "working_folders", return_value=[self.project]):
            for args, says in (
                ({}, "paths is missing"),
                ({"paths": str(self.resume)}, "must be of type array"),
                ({"paths": [5]}, "list of strings"),
                ({"paths": [str(self.resume)], "ref": 3}, "must be of type string"),
                ({"paths": []}, "paths is empty"),
                ({"paths": [str(self.outside / "secret.txt")]}, "outside the folders"),
                ({"paths": [str(self.resume)]}, "browser_open"),  # Allowed, but no tab is open yet.
            ):
                result = asyncio.run(browser.run_tool(browser.Browser(), "1", "tester", "browser_upload", args))
                self.assertTrue(result["isError"], args)
                self.assertIn(says, result["content"][0]["text"])

    def test_only_files_in_the_working_folders(self) -> None:
        folders = [self.project]
        self.assertEqual(browser.check_files([str(self.resume)], folders), [str(self.resume.resolve())])
        (self.outside / "id.pdf").write_bytes(b"x")
        (self.project / "sub").mkdir()
        for paths, says in (
            (["resume.pdf"], "not an absolute path"),
            ([str(self.project / "missing.pdf")], "does not exist"),
            ([str(self.project / "sub")], "is a folder"),
            ([str(self.project)], "is a folder"),
            ([str(self.outside / "id.pdf")], "outside the folders"),
            ([str(self.project / ".." / "elsewhere" / "id.pdf")], "outside the folders"),
            ([str(self.resume)] * (browser.UPLOADS + 1), f"At most {browser.UPLOADS}"),
        ):
            with self.assertRaises(browser.BrowserError, msg=paths) as caught:
                browser.check_files(paths, folders)
            self.assertIn(says, str(caught.exception))
        with mock.patch.object(browser, "UPLOAD_BYTES", 4), self.assertRaisesRegex(browser.BrowserError, "larger than"):
            browser.check_files([str(self.resume)], folders)
        # Stationcrew's own folder, with the browser profile and the keys, is never sent.
        (self.state / "token").write_text("key", encoding="utf-8")
        with self.assertRaisesRegex(browser.BrowserError, "outside the folders"):
            browser.check_files([str(self.state / "token")], [self.state.parent])

    def test_a_link_can_not_lead_out(self) -> None:
        link = self.project / "link.pdf"
        try:
            link.symlink_to(self.outside / "id.pdf")
        except (OSError, NotImplementedError):
            self.skipTest("this system does not allow symbolic links")
        (self.outside / "id.pdf").write_bytes(b"x")
        with self.assertRaisesRegex(browser.BrowserError, "outside the folders"):
            browser.check_files([str(link)], [self.project])

    def test_without_project_folders_only_the_home_folder(self) -> None:
        self.assertEqual(browser.working_folders("1"), [])  # The chat has no project.
        with mock.patch.object(chats, "get_chat", side_effect=chats.ChatError("unknown chat: 1")):
            self.assertEqual(browser.working_folders("1"), [])
        with mock.patch.object(agents, "chat_folders", return_value=[{"path": str(self.project), "exists": True}, {"path": str(self.outside / "gone"), "exists": False}]):
            self.assertEqual(browser.working_folders("1"), [self.project])
        with mock.patch.object(Path, "home", return_value=self.project), self.assertLogs("stationcrew.browser", "WARNING"):
            self.assertEqual(len(browser.check_files([str(self.resume)], [])), 1)
            (self.outside / "id.pdf").write_bytes(b"x")
            with self.assertRaisesRegex(browser.BrowserError, "outside the folders"):
                browser.check_files([str(self.outside / "id.pdf")], [])

    def test_without_a_ref_the_only_file_input(self) -> None:
        own = browser.Browser()
        space = browser.Space("1", "tester")
        page = browser.Page(space, "target", "session")
        space.pages, space.current, space.told = [page], page, page
        sent, asked = [], []

        class Cdp:
            open = True

            async def send(self, method, params=None, session=None, timeout=15):
                sent.append((method, params))
                return {}

        async def evaluate(_page, code, by_value=True):
            asked.append(code)
            if code.startswith("crew.fileField"):
                return {"input": True, "multiple": False, "name": "Resume"}
            if code.startswith("crew.fileInput"):
                self.assertFalse(by_value)
                return {"type": "object", "objectId": "input-1"}
            return {"title": "Apply", "url": "https://jobs.example", "text": "Resume: resume.pdf"}

        async def settle(*_args, **_kwargs):
            return None

        own.cdp, own._evaluate, own._settle = Cdp(), evaluate, settle
        files = [str(self.resume)]
        text = asyncio.run(browser.use_tool(own, space, page, "upload", {"paths": files}))[0]["text"]
        self.assertIn('Attached "resume.pdf" to "Resume"', text)
        self.assertEqual(asked[:2], ['crew.fileField("")', 'crew.fileInput("")'])
        self.assertEqual(sent, [("DOM.setFileInputFiles", {"files": files, "objectId": "input-1"})])
        with self.assertRaisesRegex(browser.BrowserError, "one file only"):
            asyncio.run(browser.use_tool(own, space, page, "upload", {"paths": files * 2}))
        # Without a ref, the agent must have read the tab as it is now.
        space.told = None
        with self.assertRaisesRegex(browser.BrowserError, "not read it"):
            browser.check_place(space, page, "upload", {"paths": files})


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
    "/pop": """<title>Shop login</title><button onclick="window.open('/signin')">Sign in</button><p id="who">Signed out</p>
      <script>onmessage = (e) => { who.textContent = e.data }</script>""",
    "/flood": "<title>Flood</title><button onclick=\"for (let i = 0; i < 25; i++) window.open('/two')\">Go</button>",
    "/signin": """<title>Provider</title><button onclick="opener.postMessage('Signed in as Sam'); window.close()">Yes, it is me</button>""",
    "/count": """<title>Count</title><button style="position:absolute;left:0;top:0;width:400px;height:300px" onmousedown="down.textContent=++window.d||(window.d=1)" onclick="n.textContent=++window.c||(window.c=1)">More</button>
      <p style="margin-top:320px">clicks <b id="n">0</b> downs <b id="down">0</b></p>""",
    "/long": "<p>" + "word " * 8000 + "</p><p>The end</p>",
    "/files": """<title>Apply</title><p id="log"></p><script>const seen = (e) => log.textContent += e.target.id + " " + e.type + " "</script>
      <label>Cover letter <input type="file" id="plain"></label>
      <div><input type="file" id="picker" multiple hidden><button onclick="picker.click()">Select file</button></div>
      <button>Does nothing</button>
      <script>for (const el of [plain, picker]) for (const type of ["input", "change"]) el.addEventListener(type, seen)</script>""",
    "/gestures": """<title>Gestures</title><p id="log"></p><div id="menu" hidden><button>Rename</button></div>
      <button id="file" oncontextmenu="event.preventDefault(); menu.hidden = false; note('contextmenu ' + event.button)">File</button>
      <button id="link" onclick="note('click ctrl=' + event.ctrlKey + ' shift=' + event.shiftKey + ' alt=' + event.altKey)">Link</button>
      <button id="wheel" onauxclick="note('auxclick ' + event.button)" onclick="note('click')">Wheel</button>
      <button id="knob" style="position:absolute;left:100px;top:400px">Knob</button>
      <div role="button" id="card" draggable="true" style="position:absolute;left:100px;top:500px;width:120px;height:40px">Card A</div>
      <div role="button" id="zone" style="position:absolute;left:600px;top:500px;width:200px;height:100px">Drop here</div>
      <script>
        const note = (text) => log.textContent += text + "; ";
        let held = false;
        knob.addEventListener("pointerdown", () => { held = true; });
        addEventListener("pointermove", (e) => { if (held && e.buttons === 1) { knob.style.left = e.clientX - 20 + "px"; knob.style.top = e.clientY - 10 + "px"; } });
        addEventListener("pointerup", (e) => { if (held) note("knob at " + e.clientX + "," + e.clientY); held = false; });
        card.addEventListener("dragstart", (e) => e.dataTransfer.setData("text/plain", card.textContent));
        zone.addEventListener("dragover", (e) => e.preventDefault());
        zone.addEventListener("drop", (e) => { e.preventDefault(); zone.append(card); note("dropped " + e.dataTransfer.getData("text/plain")); });
      </script>""",
    "/one": """<title>One</title><p id="log"></p><input type="file" id="only" style="display:none" onchange="log.textContent = 'got ' + this.files[0].name">""",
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


GUID_TMP = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\.tmp$")


def chrome_temp_leftovers(folder: Path) -> set[str]:
    """Chrome writes extension install files here: scoped_dir*, GUID.tmp, chrome_chrome_*."""
    found: set[str] = set()
    try:
        entries = list(folder.iterdir())
    except OSError:
        return found
    for path in entries:
        name = path.name
        if name.startswith(("scoped_dir", "chrome_chrome_")) or GUID_TMP.match(name):
            found.add(name)
    return found


def browser_commands() -> list[tuple[int, str]]:
    """PID and command line of each Chrome or Edge process."""
    found: list[tuple[int, str]] = []
    if os.name == "nt":
        raw = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe' OR Name='msedge.exe'\" | ForEach-Object { '{0}|{1}' -f $_.ProcessId, $_.CommandLine }"],
            text=True, stderr=subprocess.DEVNULL,
        )
        for line in raw.splitlines():
            pid, _, command = line.partition("|")
            if pid.isdigit() and command:
                found.append((int(pid), command))
    else:
        raw = subprocess.check_output(["ps", "-ax", "-o", "pid=,command="], text=True, stderr=subprocess.DEVNULL)
        for line in raw.splitlines():
            pid, _, command = line.strip().partition(" ")
            if pid.isdigit() and command:
                found.append((int(pid), command))
    return found


def browsers_using(profile: Path) -> list[str]:
    """Command lines of Chrome or Edge still holding this profile."""
    needle = str(profile)
    return [command for _, command in browser_commands() if needle in command]


@unittest.skipUnless(has_browser(), "needs Chrome or Edge")
class RealPageTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        home = shared_chrome.folder(self)
        self.files = home / "project"  # The only folder files can be uploaded from.
        self.files.mkdir()
        for patch in (mock.patch.object(agents, "STATE_DIR", home / "state"), mock.patch.object(browser, "working_folders", return_value=[self.files])):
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
        tab = self.browser.seen(viewer)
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

    async def test_an_agent_works_in_several_tabs(self) -> None:
        first = await self.use("open", url=f"{self.site}/count")
        self.assertIn("Tab: 1\n", first)
        second = await self.use("open", url=f"{self.site}/count", new_tab=True)
        self.assertIn("Tab: 2 (you have 2 tabs", second)
        # The same address twice: a ref from one tab is refused in the other, and nothing is clicked.
        self.assertIn("is in tab 1, but your current tab is 2", await self.use("click", fails=True, ref=self.ref(first, "More")))
        self.assertIn("clicks 1", await self.use("click", ref=self.ref(second, "More")))
        self.assertIn("clicks 0", await self.use("switch", tab=1))
        self.assertIn("clicks 1", await self.use("click", ref=self.ref(first, "More")))
        await self.use("open", url=f"{self.site}/two", new_tab=True)
        tabs = await self.use("tabs")
        self.assertIn('Tab 1: "Count"', tabs)
        self.assertIn('Tab 3 (current): "Two"', tabs)
        self.assertIn("no tab 9", await self.use("close", fails=True, tab=9))
        # Closing another tab leaves the current one alone. Closing the current one goes to one the agent has to look at first.
        self.assertNotIn("You are now in", await self.use("close", tab=2))
        self.assertIn("You are now in tab 1", await self.use("close"))
        for tool, args in (("press", {"key": "Enter"}), ("click", {"x": 5, "y": 5})):
            self.assertIn("not read it since it changed", await self.use(tool, fails=True, **args))
        self.assertIn("clicks 1", await self.use("snapshot"))
        await self.use("click", x=5, y=5)
        # Two calls at the same time stay in order.
        await asyncio.gather(self.use("snapshot"), self.use("tabs"), self.use("screenshot"))
        self.assertIn("no tabs open", await self.use("close"))
        self.assertIn("browser_open", await self.use("snapshot", fails=True))
        self.assertIn("Tab: 4", await self.use("open", url=f"{self.site}/two"))  # Numbers are not used twice.

    async def test_a_sign_in_window_leads_back(self) -> None:
        page = await self.use("open", url=f"{self.site}/pop")
        self.assertIn("Tab: 2", await self.read_until("Yes, it is me", await self.use("click", ref=self.ref(page, "Sign in"))))
        window = await self.use("snapshot")
        # The tab below still works while the window is open.
        self.assertIn("Signed out", await self.use("switch", tab=1))
        await self.use("screenshot")
        await self.use("switch", tab=2)
        after = await self.read_until("Signed in as Sam", await self.use("click", ref=self.ref(window, "Yes, it is me")))
        self.assertIn("Tab: 1\n", after)
        self.assertEqual(len(self.browser.spaces[("1", "tester")].pages), 1)

    async def test_a_press_that_closes_its_window_worked_even_if_chrome_does_not_say_so(self) -> None:
        async def unanswered(raw: str) -> None:
            data = json.loads(raw)
            if data["params"].get("type") in {"mouseReleased", "keyDown"}:
                data["id"] += 1_000_000  # The answer finds nobody who waits for it.
            await send(json.dumps(data))

        for by_key in (False, True):
            page = await self.use("open", url=f"{self.site}/pop")
            window = await self.read_until("Yes, it is me", await self.use("click", ref=self.ref(page, "Sign in")))
            if by_key:
                await self.use("press", key="Tab")
            send = self.browser.cdp.ws.send
            began = time.monotonic()
            with mock.patch.object(self.browser.cdp.ws, "send", unanswered):
                after = await (self.use("press", key="Enter") if by_key else self.use("click", ref=self.ref(window, "Yes, it is me")))
            self.assertLess(time.monotonic() - began, 10)  # Without the answer, it waited 15 seconds and said that it failed.
            await self.read_until("Signed in as Sam", after)

    async def test_a_page_that_floods_windows_is_stopped(self) -> None:
        page = await self.use("open", url=f"{self.site}/flood")
        said = await self.use("click", ref=self.ref(page, "Go"))
        await asyncio.sleep(2)
        said += await self.use("snapshot")
        self.assertLessEqual(len(self.browser.spaces[("1", "tester")].pages), browser.POPUPS + 1)
        targets = (await self.browser.cdp.send("Target.getTargets"))["targetInfos"]
        self.assertLessEqual(sum(item["url"].endswith("/two") for item in targets), browser.POPUPS)

    async def read_until(self, text: str, page: str) -> str:
        for _ in range(40):
            if text in page:
                return page
            await asyncio.sleep(0.1)
            page = await self.use("snapshot")
        self.fail(f"never showed {text}: {page}")

    async def test_taking_over_in_the_middle_of_a_click(self) -> None:
        viewer = browser.Viewer("1")
        self.browser.viewers.add(viewer)
        page = await self.use("open", url=f"{self.site}/count")
        tab = self.browser.seen(viewer)
        counts = "document.querySelector('p').innerText"
        real, sent = self.browser.mouse, []

        async def slow(where, kind, x, y, **more):
            sent.append(kind)
            await real(where, kind, x, y, **more)
            if kind == at:
                began.set()
                await asyncio.sleep(0.3)

        for at, clicked in (("none", 0), ("mouseMoved", 0), ("mousePressed", 1)):
            sent.clear()
            began = asyncio.Event()
            with mock.patch.object(self.browser, "mouse", slow):
                click = asyncio.create_task(self.use("click", fails=True, ref=self.ref(page, "More")))
                # "none": while the pointer is still on its way.
                await (asyncio.sleep(0.15) if at == "none" else began.wait())
                await self.browser.user_action(viewer, {"do": "take"})
                self.assertIn("The user took over tab 1 while you used it", await click)
                await asyncio.sleep(0.6)
            # A press that had begun is let go, so the page isn't left with a button held down. Nothing else gets there.
            self.assertEqual(sent.count("mousePressed"), sent.count("mouseReleased"), at)
            self.assertEqual(await self.browser._evaluate(tab, counts), f"clicks {clicked} downs {clicked}", at)
            await self.browser.user_action(viewer, {"do": "hand"})
            page = await self.use("snapshot")
            self.assertIn("The user handed tab 1 back", page)

    async def test_nothing_reaches_a_page_the_user_has(self) -> None:
        (self.files / "cv.pdf").write_bytes(b"%PDF")
        viewer = browser.Viewer("1")
        self.browser.viewers.add(viewer)
        page = await self.use("open", url=self.site)
        tab = self.browser.seen(viewer)
        await self.browser.user_action(viewer, {"do": "take"})
        await self.browser._evaluate(tab, "document.title = 'My secret account'")
        await asyncio.sleep(0.3)
        ref = self.ref(page, "Email")
        calls = [("snapshot", {}), ("screenshot", {}), ("console", {}), ("click", {"ref": ref}), ("type", {"ref": ref, "text": "x"}), ("press", {"key": "a"}), ("scroll", {}), ("hover", {"ref": ref}), ("drag", {"ref": ref, "to_x": 5, "to_y": 5}),
                 ("back", {}), ("wait", {"seconds": 1}), ("open", {"url": f"{self.site}/two"}), ("close", {}), ("close", {"tab": 1}), ("switch", {"tab": 1}), ("select", {"ref": ref, "option": "x"}), ("dialog", {"accept": True}), ("upload", {"ref": ref, "paths": [str(self.files / "cv.pdf")]})]
        self.assertEqual({name for name, _ in calls} | {"tabs"}, {tool["name"].removeprefix("browser_") for tool in browser.TOOLS}, "a new tool needs a line here")
        real = self.browser.cdp.send
        with mock.patch.object(browser, "HOLD_SECONDS", 0.2), mock.patch.object(self.browser.cdp, "send", side_effect=real) as sent:
            for name, args in calls:
                said = await self.use(name, fails=True, **args)
                self.assertIn("The user is using tab 1", said, name)
                self.assertNotIn("secret", said, name)
            self.assertFalse([call for call in sent.call_args_list if not call.args[0].endswith("ScreencastFrameAck") and not call.args[0].endswith("screencastFrameAck")])
        said = await self.use("tabs")
        self.assertIn("Tab 1 (current): the user has taken it over", said)
        self.assertNotIn("secret", said)
        self.assertTrue(self.browser.state(viewer)["wanted"])
        # The pane is closed or shows another tab: then the chat says that the agent waits.
        self.assertEqual(self.browser.waiting("1"), [])
        self.browser.viewers.clear()
        self.assertEqual(self.browser.waiting("1"), ["tester"])
        self.browser.viewers.add(viewer)
        # The agent can work in another tab, and the user goes on looking at theirs.
        self.assertIn("Second page", await self.use("open", url=f"{self.site}/two", new_tab=True))
        self.assertIs(self.browser.seen(viewer), tab)
        self.assertFalse(self.browser.state(viewer)["wanted"])
        # It never lands in the user's tab by closing its own.
        self.assertIn("You are now in tab 1", await self.use("close"))
        # A call that waits goes on as soon as the page is handed back.
        waits = asyncio.create_task(self.use("snapshot"))
        await asyncio.sleep(0.3)
        self.assertFalse(waits.done())
        await self.browser.user_action(viewer, {"do": "hand"})
        self.assertIn("# Shop", await asyncio.wait_for(waits, 5))

    async def test_the_user_and_the_agent_look_at_different_tabs(self) -> None:
        viewer, beside = browser.Viewer("1"), browser.Viewer("1", "a")
        self.browser.viewers |= {viewer, beside}
        page = await self.use("open", url=f"{self.site}/count")
        space = self.browser.spaces[("1", "tester")]
        mine = space.current
        await self.browser.user_action(beside, {"do": "open", "url": f"{self.site}/two", "take": True})
        other = self.browser.seen(beside)
        self.assertEqual((other.number, other.held, space.current), (2, True, mine))
        self.assertIn("clicks 1", await self.use("click", ref=self.ref(page, "More")))
        state = self.browser.state(beside)
        self.assertEqual((state["title"], state["spot"], [tab["n"] for tab in state["pages"]], state["at"]["n"]), ("Two", None, [2], 1))
        # The panel that follows the agent has nothing to do with it, until the user looks at it there.
        self.assertEqual([tab["n"] for tab in self.browser.state(viewer)["pages"]], [1])
        await self.browser.user_action(viewer, {"do": "pick", "page": other.target})
        self.assertEqual([(tab["n"], tab["current"]) for tab in self.browser.state(viewer)["pages"]], [(1, True), (2, False)])
        # What the user does names the tab they saw, wherever the pane went meanwhile.
        await self.browser.user_action(viewer, {"do": "pick", "page": mine.target})
        self.assertIsNone(viewer.page)  # Follows the agent again.
        await self.browser.user_action(viewer, {"do": "close", "page": other.target})
        self.assertEqual(space.pages, [mine])
        await self.browser.user_action(viewer, {"do": "reload", "page": other.target})  # Gone: nothing happens.
        # The user closes the tab the agent is waiting in.
        waits = asyncio.create_task(self.use("wait", fails=True, text="never", seconds=20))
        await asyncio.sleep(0.4)
        await self.browser.user_action(viewer, {"do": "close"})
        self.assertIn("The user closed tab 1", await asyncio.wait_for(waits, 5))

    async def test_tabs_the_user_opened_have_their_own_pages(self) -> None:
        main, one, two = browser.Viewer("1"), browser.Viewer("1", "a"), browser.Viewer("1", "b")
        self.browser.viewers |= {main, one, two}
        for viewer, path in ((main, ""), (one, "/two"), (two, "/count")):
            await self.browser.user_action(viewer, {"do": "open", "url": f"{self.site}{path}"})
        titles = lambda: [self.browser.state(viewer)["title"] for viewer in (main, one, two)]  # noqa: E731
        self.assertEqual(titles(), ["Shop", "Two", "Count"])
        # The user goes back to the first of them and asks an agent, which goes on in that one.
        self.browser.arrive(one)
        self.assertIn("Page: Two", await self.use("snapshot"))
        self.assertEqual(titles(), ["Two", "Two", "Count"])  # the panel without a page of its own follows the agent
        # Another address doesn't replace what the user has there.
        page = await self.use("open", url=self.site)
        self.assertIn("Tab: 4 (you have 4 tabs", page)
        self.assertEqual(titles(), ["Shop", "Two", "Count"])
        self.assertIn("Tab: 4", await self.use("open", url=f"{self.site}/long"))  # its own it does
        # A window that a page opens stays with the tab it came from.
        await self.use("switch", tab=2)
        await self.use("open", url=self.site)
        shop = self.browser.spaces[("1", "tester")].current
        shop.own = "a"
        await self.use("click", ref=self.ref(await self.use("snapshot"), "New window"))
        await self.use("wait", seconds=1)
        popup = self.browser.spaces[("1", "tester")].current
        self.assertEqual((popup.opener, popup.own), (shop, "a"))
        # Reading a page is using it. One that nobody looks at is closed after a while.
        self.browser.viewers.discard(two)
        for page in self.browser.spaces[("1", "tester")].pages:
            page.used -= browser.IDLE_SECONDS + 1
        watched = [self.browser.seen(viewer) for viewer in (main, one)]
        await self.browser.close_idle()
        self.assertTrue(all(page.open for page in watched))
        self.assertEqual(self.browser.state(browser.Viewer("1", "b"))["page"], "")
        # Closing the tab closes every page in it, also while an agent waits in one.
        waits = asyncio.create_task(self.use("wait", fails=True, text="never", seconds=20))
        await asyncio.sleep(0.4)
        await self.browser.close_own("1", "a")
        self.assertIn("The user closed tab", await asyncio.wait_for(waits, 5))
        self.assertFalse(any(page.own == "a" for page in self.browser.spaces[("1", "tester")].pages))

    async def test_an_agent_does_not_read_what_the_user_is_typing(self) -> None:
        viewer = browser.Viewer("1")
        self.browser.viewers.add(viewer)
        await self.browser.user_action(viewer, {"do": "open", "url": self.site})
        await self.browser.user_action(viewer, {"do": "text", "text": "hi"})
        with mock.patch.object(browser, "TYPING_SECONDS", 1.0):
            began = asyncio.get_running_loop().time()
            self.assertIn("# Shop", await self.use("snapshot"))
        self.assertGreater(asyncio.get_running_loop().time() - began, 0.8)
        self.assertEqual(viewer.picked, "")
        self.assertEqual(self.browser.state(viewer)["who"], "tester")

    async def test_tabs_nobody_uses_are_closed_and_the_agent_hears_it(self) -> None:
        await self.use("open", url=self.site)
        await self.use("open", url=f"{self.site}/two", new_tab=True)
        space = self.browser.spaces[("1", "tester")]
        for page in space.pages:
            page.used -= browser.IDLE_SECONDS + 1
        self.browser.take(space.pages[1])  # The user has this one, so it stays.
        await self.browser.close_idle()
        self.assertEqual([page.number for page in space.pages], [2])
        self.browser.hand(space.pages[0])
        self.assertIn("Tab 1 was closed, because nobody used it for 30 minutes", await self.use("snapshot"))

    async def test_pages_and_popups_do_not_say_headless(self) -> None:
        Site.agents.clear()
        page = await self.use("open", url=self.site)
        await self.use("click", ref=self.ref(page, "New window"))
        await self.use("wait", seconds=1)
        self.assertGreaterEqual(len(Site.agents), 3, Site.agents)  # the page, its frame and the popup
        for sent in Site.agents:
            self.assertIn("Chrome/", sent)
            self.assertNotIn("Headless", sent)
        for page in self.browser.spaces[("1", "tester")].pages:
            seen = await self.browser.cdp.send("Runtime.evaluate", {"expression": "navigator.userAgent", "returnByValue": True}, page.session)
            self.assertNotIn("Headless", seen["result"]["value"])

    async def test_starts_again_after_chrome_closes(self) -> None:
        await self.use("open", url=self.site)
        await self.browser.cdp.send("Browser.close")
        await asyncio.sleep(1)
        self.assertIn("browser_open", await self.use("snapshot", fails=True))
        self.assertIn("# Shop", await self.use("open", url=self.site))

    async def test_stopping_chrome_leaves_no_temporary_files(self) -> None:
        system_temp = Path(tempfile.gettempdir())
        before = chrome_temp_leftovers(system_temp)
        await self.use("open", url=self.site)
        profile = Path(agents.STATE_DIR) / "browser-profile"
        self.assertTrue((profile / "tmp").is_dir())
        pids = {pid for pid, command in browser_commands() if str(profile) in command}
        self.assertTrue(pids)
        leaked = {name for name in chrome_temp_leftovers(system_temp) - before if any(f"{pid}_" in name for pid in pids)}
        self.assertEqual(leaked, set())
        await self.browser.stop()
        end = time.monotonic() + 60
        while (left := browsers_using(profile)) and time.monotonic() < end:  # On a busy computer, one that was told to end can need many seconds.
            await asyncio.sleep(0.2)
        self.assertEqual(left, [])
        self.assertFalse((profile / "tmp").exists())
        shutil.rmtree(profile)

    async def test_attaches_files_to_inputs_and_to_buttons_that_open_one(self) -> None:
        resume, letter = self.files / "resume.pdf", self.files / "letter.txt"
        resume.write_bytes(b"%PDF-1.4 resume")
        letter.write_text("Dear team", encoding="utf-8")

        async def value(code: str):
            page = self.browser.spaces[("1", "tester")].current
            return await self.browser._evaluate(page, code)

        page = await self.use("open", url=f"{self.site}/files")
        # A plain file input, by its ref.
        after = await self.use("upload", ref=self.ref(page, "Cover letter"), paths=[str(letter)])
        self.assertIn('Attached "letter.txt" to "Cover letter"', after)
        self.assertEqual(await value("document.getElementById('plain').files[0].name"), "letter.txt")
        self.assertIn("plain input plain change", await value("log.textContent"))
        # A hidden input that a button opens, as on Workday.
        after = await self.use("upload", ref=self.ref(after, "Select file"), paths=[str(resume), str(letter)])
        self.assertIn('Attached "resume.pdf", "letter.txt" to "Select file"', after)
        self.assertEqual(await value("[...document.getElementById('picker').files].map((f) => f.name).join()"), "resume.pdf,letter.txt")
        self.assertIn("picker input picker change", await value("log.textContent"))
        # The picker is only caught while the tool waits for it.
        self.assertIsNone(self.browser.spaces[("1", "tester")].current.chooser)
        self.assertIn("did not open a file picker", await self.use("upload", fails=True, ref=self.ref(after, "Does nothing"), paths=[str(resume)]))
        self.assertIn("takes one file only", await self.use("upload", fails=True, ref=self.ref(after, "Cover letter"), paths=[str(resume), str(letter)]))
        self.assertIn("2 file fields", await self.use("upload", fails=True, paths=[str(resume)]))
        # Without a ref, the page's only file input, even a hidden one.
        await self.use("open", url=f"{self.site}/one")
        self.assertIn("got resume.pdf", await self.use("upload", paths=[str(resume)]))
        steps = [step["text"] for step in self.browser.state(browser.Viewer("1"))["steps"]]
        self.assertIn('Attached "resume.pdf"', steps[-1])
        self.assertIn("Attaching the file did not work", steps)

    async def test_right_middle_and_modifier_clicks_and_dragging(self) -> None:
        async def log() -> str:
            return await self.browser._evaluate(self.browser.spaces[("1", "tester")].current, "log.textContent")

        page = await self.use("open", url=f"{self.site}/gestures")
        self.assertNotIn("Rename", page)
        # A right-click opens the page's own menu.
        after = await self.use("click", ref=self.ref(page, "File"), button="right")
        self.assertIn('Right-clicked "File".', after)
        self.assertIn("Rename", after)
        self.assertIn("contextmenu 2", await log())
        # Keys held while clicking reach the page.
        after = await self.use("click", ref=self.ref(page, "Link"), modifiers=["Control"])
        self.assertIn('Clicked "Link" with Control held.', after)
        self.assertIn("click ctrl=true shift=false alt=false", await log())
        await self.use("click", ref=self.ref(page, "Link"), modifiers=["shift", "ctrl", "Alt"])
        self.assertIn("click ctrl=true shift=true alt=true", await log())
        # A middle-click is an auxclick, not a click.
        self.assertIn('Middle-clicked "Wheel".', await self.use("click", ref=self.ref(page, "Wheel"), button="middle"))
        self.assertIn("auxclick 1", await log())
        self.assertNotIn("; click;", await log())
        self.assertIn("Double-right-clicked", await self.use("click", ref=self.ref(page, "File"), button="Right", double=True))
        # Hovering by a point from a screenshot.
        self.assertIn("Moved to the page.", await self.use("hover", x=10, y=10))
        # Dragging with the mouse, to a point.
        after = await self.use("drag", ref=self.ref(page, "Knob"), to_x=420, to_y=300)
        self.assertIn('Dragged from "Knob" to 420, 300.', after)
        self.assertIn("knob at 420,300", await log())
        # Dragging a draggable element onto a drop zone: HTML drag and drop, with its data.
        after = await self.use("drag", ref=self.ref(page, "Card A"), to_ref=self.ref(page, "Drop here"))
        self.assertIn('Dragged from "Card A" to "Drop here" (the page took it as a drag and drop).', after)
        self.assertIn("dropped Card A", await log())
        self.assertEqual(await self.browser._evaluate(self.browser.spaces[("1", "tester")].current, "card.parentElement.id"), "zone")
        self.assertIn("Give to_ref, or both to_x and to_y", await self.use("drag", fails=True, ref=self.ref(page, "Knob")))
        self.assertIn("Give a ref, or both x and y", await self.use("drag", fails=True, to_x=5, to_y=5))
        steps = [step["text"] for step in self.browser.state(browser.Viewer("1"))["steps"]]
        self.assertIn('Right-clicked "File"', steps)
        self.assertIn("Dragging did not work", steps)


if __name__ == "__main__":
    unittest.main()
