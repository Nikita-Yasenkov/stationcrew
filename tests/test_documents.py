"""Documents: how they are recognised and read, and opening them in their own program."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from stationcrew import files  # noqa: E402
from stationcrew import programs  # noqa: E402
from stationcrew import security  # noqa: E402
from stationcrew import server  # noqa: E402
import pdfs  # noqa: E402
from test_workspace import PageTests, use_home  # noqa: E402


class DocumentTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        use_home(self, self.home / "home")
        self.shop = self.home / "shop"
        self.shop.mkdir()
        for name in ("plan.PDF", "table.xlsx", "old.xls", "run.exe", "run.bat", "page.html", "notes.csv"):
            (self.shop / name).write_bytes(b"a,b\n" if name.endswith("csv") else b"\0\1data")
        (self.shop / "plan.PDF").write_bytes(pdfs.make(["One"]))
        (self.shop / "folder.pdf").mkdir()
        (self.home / "secret.pdf").write_bytes(b"%PDF")
        patch = mock.patch.object(files.agents, "list_folders", return_value={"folders": [{"path": str(self.shop), "pinned": False, "exists": True}], "nearby": [], "default": None, "projects": []})
        patch.start()
        self.addCleanup(patch.stop)
        self.client = TestClient(server.app, base_url="http://127.0.0.1")
        self.client.cookies.set(security.COOKIE, security.token())

    def open(self, name: str) -> dict:
        return files.open_path(str(self.shop), name)

    def test_kinds(self) -> None:
        got = {name: (self.open(name)["kind"], self.open(name)["program"]) for name in ("plan.PDF", "table.xlsx", "old.xls", "run.exe", "page.html", "notes.csv", "folder.pdf")}
        self.assertEqual(got, {"plan.PDF": ("pdf", "plain"), "table.xlsx": ("binary", "plain"), "old.xls": ("binary", "macros"), "run.exe": ("binary", ""), "page.html": ("binary", ""), "notes.csv": ("text", "plain"), "folder.pdf": ("dir", "plain")})

    def test_a_pdf_is_read_in_parts_of_one_version(self) -> None:
        full, seen = self.shop / "plan.PDF", self.open("plan.PDF")["modified"]
        ask = {"root": str(self.shop), "path": "plan.PDF", "v": seen}
        got = self.client.get("/api/files/pdf", params=ask, headers={"Range": "bytes=0-3"})
        self.assertEqual((got.status_code, got.content, got.headers["content-type"], got.headers["accept-ranges"]), (206, b"%PDF", "application/pdf", "bytes"))
        self.assertIn("sandbox", got.headers["content-security-policy"])
        self.assertEqual(self.client.get("/api/files/pdf", params=ask).content, full.read_bytes())
        os.utime(full, (1, 1))
        self.assertEqual(self.client.get("/api/files/pdf", params=ask).status_code, 400)
        for path in ("table.xlsx", "folder.pdf", "../secret.pdf", "none.pdf"):
            self.assertEqual(self.client.get("/api/files/pdf", params={**ask, "path": path}).status_code, 400, path)

    def test_the_viewer_comes_with_the_right_types(self) -> None:
        for name, kind in {"pdf.min.mjs": "text/javascript", "wasm/openjpeg.wasm": "application/wasm", "pdf_viewer.css": "text/css"}.items():
            got = self.client.get(f"/static/app/lib/pdfjs/{name}")
            self.assertEqual((got.status_code, got.headers["content-type"].split(";")[0]), (200, kind))
        lib = ROOT / "stationcrew/static/app/lib/pdfjs"
        self.assertEqual([path.name for path in lib.rglob("*") if "quickjs" in path.name or "sandbox" in path.name], [], "scripts in PDFs must have nothing to run in")

    def test_only_documents_in_the_users_folders_are_opened(self) -> None:
        with mock.patch.object(programs, "open_file") as opened:
            self.assertEqual(self.client.post("/api/files/launch", json={"root": str(self.shop), "path": "table.xlsx"}).json(), {"ok": True})
            opened.assert_called_once_with(self.shop / "table.xlsx")
            self.assertEqual(self.client.post("/api/files/launch", json={"root": str(self.shop), "path": "../secret.pdf"}).status_code, 400)
            opened.assert_called_once()
        with mock.patch.object(os, "startfile", create=True) as start, mock.patch.object(subprocess, "Popen") as popen:
            for path in ("run.exe", "run.bat", "page.html", "folder.pdf"):
                got = self.client.post("/api/files/launch", json={"root": str(self.shop), "path": path})
                self.assertEqual(got.status_code, 400, path)
                self.assertIn("not a document", got.json()["detail"])
            start.assert_not_called()
            popen.assert_not_called()

    def test_a_link_can_not_pass_for_a_document(self) -> None:
        link = self.shop / "nice.pdf"
        try:
            link.symlink_to(self.shop / "run.exe")
        except OSError:
            self.skipTest("links need extra rights here")
        with mock.patch.object(os, "startfile", create=True) as start, self.assertRaises(programs.ProgramError):
            programs.open_file(link)
        start.assert_not_called()


class LaunchTests(unittest.TestCase):
    """Each system's own way. Nothing is really started."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name).resolve() / "a & b.docx"
        self.file.write_bytes(b"x")

    def on(self, system: str, **screen: str):
        """Path itself looks at os.name, so only the module under test sees another system."""
        fake = mock.Mock(wraps=os)
        fake.name, fake.environ = "nt" if system == "win32" else "posix", screen
        for patch in (mock.patch.object(programs, "os", fake), mock.patch.object(programs.sys, "platform", system)):
            patch.start()
            self.addCleanup(patch.stop)
        return fake

    def test_windows(self) -> None:
        fake = self.on("win32")
        fake.startfile = mock.Mock()
        programs.open_file(self.file)
        fake.startfile.assert_called_once_with(self.file)
        fake.startfile.side_effect = OSError(1155, "no program")
        with self.assertRaisesRegex(programs.ProgramError, r"no program for \.docx"):
            programs.open_file(self.file)

    def test_macos(self) -> None:
        self.on("darwin")
        with mock.patch.object(programs.subprocess, "Popen") as popen:
            popen.return_value.wait.return_value = 0
            programs.open_file(self.file)
            self.assertEqual(popen.call_args.args[0], ["open", str(self.file)])
            popen.return_value.wait.return_value = 1
            with self.assertRaisesRegex(programs.ProgramError, "no program"):
                programs.open_file(self.file)

    def test_linux(self) -> None:
        fake = self.on("linux")
        with self.assertRaisesRegex(programs.ProgramError, "without a desktop"):
            programs.open_file(self.file)
        fake.environ = {"WAYLAND_DISPLAY": "wayland-0"}
        with mock.patch.object(programs.shutil, "which", return_value=None), self.assertRaisesRegex(programs.ProgramError, "xdg-utils"):
            programs.open_file(self.file)
        with mock.patch.object(programs.shutil, "which", return_value="/usr/bin/xdg-open"), mock.patch.object(programs.subprocess, "Popen") as popen:
            # The program itself can keep the helper waiting. That is no failure.
            popen.return_value.wait.side_effect = subprocess.TimeoutExpired("xdg-open", 3)
            programs.open_file(self.file)
            self.assertEqual(popen.call_args.args[0], ["/usr/bin/xdg-open", str(self.file)])


class PdfPageTests(PageTests):
    """The viewer in a real browser."""

    PDF = "[...document.querySelectorAll('.pdf')].find(e => e.offsetParent)"
    BOX = "[...document.querySelectorAll('.pages')].find(e => e.offsetParent)"
    PAGE = "+document.querySelector('.pdf-tools .num').value"
    COVER = "[...document.querySelectorAll('.pdf-over')].find(e => e.offsetParent)?.innerText.trim()"

    async def show(self, data: bytes, name: str = "plan.pdf") -> Path:
        root = self.shop()
        (root / name).write_bytes(data)
        await self.size(1440)
        self.write("1", [("user", "you", "Go"), ("reply", "master", f"See [it]({name}).")])
        await self.open("1")
        await self.js("document.querySelector('.log a[data-path]').click()")
        await self.until(self.PDF)
        return root / name

    async def drawn(self, text: str) -> None:
        await self.until(f"[...document.querySelectorAll('.pdf .textLayer')].some(e => e.innerText.includes({text!r}))", 20)

    async def type_in(self, selector: str, text: str) -> None:
        await self.js(f"(() => {{ const e = document.querySelector({selector!r}); e.focus(); e.value = {text!r}; e.dispatchEvent(new Event('input', {{bubbles: true}})); }})()")

    async def dark_pixels(self) -> int:
        """How much is really drawn on the page that is on top."""
        return await self.js("(() => { const c = document.querySelector('.pdf canvas'); if (!c?.width) return 0; const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 0; i < d.length; i += 4) n += d[i] < 128; return n; })()")

    async def test_pages_zoom_search_and_changes(self) -> None:
        asked: list[str] = []
        real = files.pdf
        with mock.patch.object(files, "pdf", side_effect=lambda *a: (asked.append(a[1]), real(*a))[1]):
            path = await self.show(pdfs.make([f"Page number {n} {'needle' if n in (3, 40) else ''}" for n in range(1, 61)], links=("https://example.com/x", "javascript:alert(1)"), script="app.alert(1); this.x = 1"))
            await self.drawn("Page number 1")
        self.assertGreater(await self.dark_pixels(), 50)
        self.assertLess(await self.js("document.querySelectorAll('.pdf canvas').length"), 20, "only the pages near the screen are drawn")
        self.assertIn("of 60", await self.js("document.querySelector('.pdf-tools').innerText"))
        self.assertEqual(await self.js("[...document.querySelectorAll('.pdf .annotationLayer a[href]')].map(e => [e.href, e.target, e.rel.includes('noopener')])"), [["https://example.com/x", "_blank", True]])
        # Search goes to the match and counts.
        await self.js(f"{self.BOX}.focus()")
        await self.js(f"{self.BOX}.dispatchEvent(new KeyboardEvent('keydown', {{key: 'f', ctrlKey: true, bubbles: true, cancelable: true}}))")
        self.assertEqual(await self.js("document.activeElement.type"), "search")
        await self.type_in(".pdf-find input", "needle")
        await self.until("document.querySelector('.pdf-find [role=status]').innerText === '1 of 2'", 20)
        await self.until(f"{self.PAGE} === 3")
        await self.js("document.querySelector('.pdf-find [aria-label=\"Next match\"]').click()")
        await self.until(f"document.querySelector('.pdf-find [role=status]').innerText === '2 of 2' && {self.PAGE} === 40")
        await self.type_in(".pdf-find input", "nowhere")
        await self.until("document.querySelector('.pdf-find [role=status]').innerText === 'No matches'")
        await self.type_in(".pdf-find input", "")
        self.assertEqual(await self.js("document.documentElement.scrollHeight - innerHeight"), 0, "searching must not move the whole page")
        # The invisible text lies exactly on the drawn one, or marks and selections would be beside it.
        self.assertLess(await self.js("(() => { const p = document.querySelector('.pdf .page'), s = +getComputedStyle(p).getPropertyValue('--scale-factor'); return Math.abs(p.querySelector('.canvasWrapper').offsetWidth - 595 * s); })()"), 2)
        # A page number, and zoom.
        await self.js("(() => { const e = document.querySelector('.pdf-tools .num'); e.focus(); e.value = '25'; e.dispatchEvent(new Event('change')); e.blur(); })()")
        await self.drawn("Page number 25")
        before = await self.js("document.querySelector('.pdf .page').offsetWidth")
        await self.js("document.querySelector('.pdf-tools [aria-label=Larger]').click()")
        await self.until(f"document.querySelector('.pdf .page').offsetWidth > {before} * 1.15")
        self.assertEqual(await self.js(self.PAGE), 25)
        # An agent writes it again: the same page, at the same height and zoom.
        await self.js(f"{self.BOX}.scrollTop += 200")
        await asyncio.sleep(0.3)
        was = await self.js(f"[{self.BOX}.scrollTop, document.querySelector('.pdf .page').offsetWidth]")
        path.write_bytes(pdfs.make([f"New text {n}" for n in range(1, 61)]))
        await self.drawn("New text 25")
        now = await self.js(f"[{self.BOX}.scrollTop, document.querySelector('.pdf .page').offsetWidth]")
        self.assertAlmostEqual(was[0], now[0], delta=3)
        self.assertEqual(was[1], now[1])
        # While it is half written, the version before stays, and says so.
        path.write_bytes(b"%PDF-1.7\nhalf")
        await self.until("[...document.querySelectorAll('.pdf .note')].some(e => e.offsetParent && e.innerText.includes('version before'))", 12)
        self.assertTrue(await self.js("[...document.querySelectorAll('.pdf .textLayer')].some(e => e.innerText.includes('New text 25'))"))
        path.write_bytes(pdfs.make(["Short"]))
        await self.drawn("Short")
        self.assertFalse(await self.js("[...document.querySelectorAll('.pdf .note')].some(e => e.offsetParent)"))
        path.unlink()
        await self.until(f"{self.FILE}?.innerText.includes('no longer exists') && !{self.PDF}", 12)
        path.write_bytes(pdfs.make(["Back again"]))
        await self.drawn("Back again")

    async def test_the_place_stays_when_the_tab_is_hidden(self) -> None:
        await self.show(pdfs.make([f"Page number {n}" for n in range(1, 31)]))
        await self.drawn("Page number 1")
        await self.js(f"{self.BOX}.scrollTop = 5000")
        await asyncio.sleep(0.3)
        page = await self.js(self.PAGE)
        tabs = "[...document.querySelectorAll('.work:not(.manage) [role=tab]')]"
        await self.js("document.querySelector('.log a[data-path]').dataset.path = 'one.txt'; document.querySelector('.log a[data-path]').click()")
        await self.until(f"{self.CODE}?.innerText.includes('One')")
        await self.js(f"{tabs}.find(e => e.innerText.includes('plan')).click()")
        await self.until(self.BOX)
        await self.until(f"{self.BOX}.scrollTop === 5000")
        self.assertEqual(await self.js(self.PAGE), page)
        # A narrower window draws the pages narrower, and stays on the page.
        wide = await self.js("document.querySelector('.pdf .page').offsetWidth")
        await self.size(390)
        await self.until(f"document.querySelector('.pdf .page').offsetWidth < {wide} && document.querySelector('.pdf .page').offsetWidth <= 390", 12)
        self.assertEqual(await self.js(self.PAGE), page)
        self.assertLessEqual(await self.js("document.documentElement.scrollWidth"), 390)

    async def test_a_password(self) -> None:
        path = await self.show(pdfs.make(["Top secret"], password="abc"))
        await self.until(f"{self.COVER}?.includes('needs a password')", 20)
        answer = "(() => { const f = document.querySelector('.pdf-over form'); f.querySelector('input').value = %r; f.requestSubmit(); })()"
        await self.js(answer % "wrong")
        await self.until(f"{self.COVER}?.includes('is wrong')")
        await self.js(answer % "abc")
        await self.drawn("Top secret")
        # It is kept while the file is open here, but nowhere else.
        path.write_bytes(pdfs.make(["Changed secret"], password="abc"))
        await self.drawn("Changed secret")
        self.assertFalse(await self.js("JSON.stringify({...localStorage, ...sessionStorage}).includes('abc')"))

    async def test_damaged_scanned_and_asian(self) -> None:
        path = await self.show(b"%PDF-1.7\nnothing here")
        await self.until(f"{self.COVER}?.includes('damaged')", 20)
        path.write_bytes(pdfs.make(["", ""], scan=True))
        await self.until("document.querySelector('.pdf canvas')", 12)
        await self.until("document.querySelector('.pdf .textLayer')", 12)
        self.assertGreater(await self.dark_pixels(), 1000)
        await self.type_in(".pdf-find input", "word")
        await self.until("document.querySelector('.pdf-find [role=status]').innerText.includes('scan')")
        path.write_bytes(pdfs.make(["\u65e5\u672c\u8a9e"], asian=True))
        await self.drawn("\u65e5\u672c\u8a9e")
        self.assertGreater(await self.dark_pixels(), 50)

    async def test_a_large_file_is_not_read_whole(self) -> None:
        got: list[int] = []
        send = server.FileResponse.__call__

        async def count(response, scope, receive, sender):
            async def counted(message):
                if scope["path"] == "/api/files/pdf":
                    got.append(len(message.get("body", b"")))
                await sender(message)
            await send(response, scope, receive, counted)

        with mock.patch.object(server.FileResponse, "__call__", count):
            path = await self.show(pdfs.make([f"Page number {n}" for n in range(1, 31)], filler=1_500_000))
            await self.drawn("Page number 1")
            await asyncio.sleep(1)
            self.assertLess(sum(got), path.stat().st_size / 2)
            await self.js(f"{self.BOX}.scrollTop = {self.BOX}.scrollHeight")
            await self.drawn("Page number 30")

    async def test_opening_in_its_own_program(self) -> None:
        opened: list[str] = []
        root = self.shop()
        for name in ("table.xlsx", "old.xls"):
            (root / name).write_bytes(b"PK\0\1")
        with mock.patch.object(programs, "open_file", side_effect=lambda path: opened.append(path.name)):
            await self.show(pdfs.make(["One"]))
            button = "[...document.querySelectorAll('.work button')].find(e => e.offsetParent && e.innerText === 'Open in its own program')"
            await self.js(f"{button}.click()")
            await self.wait_for(lambda: opened == ["plan.pdf"])
            for name in ("table.xlsx", "old.xls"):
                await self.js(f"document.querySelector('.log a[data-path]').dataset.path = {name!r}; document.querySelector('.log a[data-path]').click()")
                await self.until(f"{self.FILE}?.getAttribute('aria-label') === {name!r} && {button}")
                await self.js(f"{button}.click()")
                if name == "table.xlsx":
                    await self.wait_for(lambda: opened[-1] == "table.xlsx")
            # The old formats can hold macros, so it asks first.
            await self.until("document.querySelector('dialog[open]')?.innerText.includes('macros')")
            self.assertEqual(len(opened), 2)
            await self.js("document.querySelector('dialog[open] [type=submit]').click()")
            await self.wait_for(lambda: opened[-1] == "old.xls")


# Only the new ones: the inherited tests run in test_workspace.
for _name in dir(PageTests):
    if _name.startswith("test_"):
        setattr(PdfPageTests, _name, None)
del PageTests


if __name__ == "__main__":
    unittest.main()
