"""Documents: how they are recognised and read, and opening them in their own program."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import struct
import tempfile
import unittest
import zipfile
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
from stationcrew import unpack  # noqa: E402
import pdfs  # noqa: E402
import sheets  # noqa: E402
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
        self.assertEqual(got, {"plan.PDF": ("pdf", "plain"), "table.xlsx": ("sheet", "plain"), "old.xls": ("sheet", "macros"), "run.exe": ("binary", ""), "page.html": ("binary", ""), "notes.csv": ("text", "plain"), "folder.pdf": ("dir", "plain")})

    def test_a_pdf_is_read_in_parts_of_one_version(self) -> None:
        full, seen = self.shop / "plan.PDF", self.open("plan.PDF")["modified"]
        ask = {"root": str(self.shop), "path": "plan.PDF", "v": seen}
        got = self.client.get("/api/files/document", params=ask, headers={"Range": "bytes=0-3"})
        self.assertEqual((got.status_code, got.content, got.headers["content-type"], got.headers["accept-ranges"]), (206, b"%PDF", "application/pdf", "bytes"))
        self.assertIn("sandbox", got.headers["content-security-policy"])
        self.assertEqual(self.client.get("/api/files/document", params=ask).content, full.read_bytes())
        os.utime(full, (1, 1))
        self.assertEqual(self.client.get("/api/files/document", params=ask).status_code, 400)
        for path in ("page.html", "run.exe", "folder.pdf", "../secret.pdf", "none.pdf"):
            self.assertEqual(self.client.get("/api/files/document", params={**ask, "path": path}).status_code, 400, path)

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

    def test_a_file_that_unpacks_to_a_huge_size(self) -> None:
        bomb = self.shop / "bomb.xlsx"
        with mock.patch.object(unpack, "LIMIT", 3_000_000):
            bomb.write_bytes(sheets.make({"One": ({1: sheets.cell("A1", 1)}, "")}, extra={"xl/big.xml": bytes(4_000_000)}))
            self.assertLess(bomb.stat().st_size, 20_000)
            ask = {"root": str(self.shop), "path": "bomb.xlsx"}
            got = self.client.get("/api/files/document", params={**ask, "v": bomb.stat().st_mtime})
            self.assertEqual(got.status_code, 413)
            # The size written in the ZIP says it is small. It is still measured.
            data = bytearray(bomb.read_bytes())
            data = data.replace(struct.pack("<I", 4_000_000), struct.pack("<I", 10))
            bomb.write_bytes(data)
            self.assertEqual(max(item.file_size for item in zipfile.ZipFile(bomb).infolist()) < 4_000_000, True)
            self.assertFalse(unpack.fits(bomb))
            # Many small ones count together.
            bomb.write_bytes(sheets.make({"One": ({}, "")}, extra={f"xl/{n}.xml": bytes(1_000_000) for n in range(4)}))
            self.assertFalse(unpack.fits(bomb))
            bomb.write_bytes(sheets.make({"One": ({}, "")}, extra={f"xl/{n}.xml": bytes(1_000_000) for n in range(2)}))
            self.assertTrue(unpack.fits(bomb))
            for damaged in (b"", b"PK\3\4", bomb.read_bytes()[:-30], b"PK\5\6" + bytes(18)):
                bomb.write_bytes(damaged)
                self.assertTrue(unpack.fits(bomb), "the viewer says that it is damaged")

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
    COVER = "[...document.querySelectorAll('.doc-over')].find(e => e.offsetParent)?.innerText.trim()"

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
        real = files.document
        with mock.patch.object(files, "document", side_effect=lambda *a: (asked.append(a[1]), real(*a))[1]):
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
        answer = "(() => { const f = document.querySelector('.doc-over form'); f.querySelector('input').value = %r; f.requestSubmit(); })()"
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
                if scope["path"] == "/api/files/document":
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
        for name, data in {"text.docx": b"PK\0\1", "table.xlsx": sheets.make({"One": ({1: sheets.cell("A1", 1)}, "")}), "old.xls": sheets.OLD}.items():
            (root / name).write_bytes(data)
        with mock.patch.object(programs, "open_file", side_effect=lambda path: opened.append(path.name)):
            await self.show(pdfs.make(["One"]))
            button = "[...document.querySelectorAll('.work button')].find(e => e.offsetParent && e.innerText === 'Open in its own program')"
            await self.js(f"{button}.click()")
            await self.wait_for(lambda: opened == ["plan.pdf"])
            for name in ("text.docx", "table.xlsx", "old.xls"):
                await self.js(f"document.querySelector('.log a[data-path]').dataset.path = {name!r}; document.querySelector('.log a[data-path]').click()")
                await self.until(f"document.querySelector('.work:not(.manage) [role=tab][aria-selected=true]').innerText.trim() === {name!r} && {button}")
                await self.js(f"{button}.click()")
                if name != "old.xls":
                    await self.wait_for(lambda: opened[-1] == name)
            # The old formats can hold macros, so it asks first.
            await self.until("document.querySelector('dialog[open]')?.innerText.includes('macros')")
            self.assertEqual(opened, ["plan.pdf", "text.docx", "table.xlsx"])
            await self.js("document.querySelector('dialog[open] [type=submit]').click()")
            await self.wait_for(lambda: opened[-1] == "old.xls")


class SheetPageTests(PdfPageTests):
    """Tables in a real browser."""

    GRID = "[...document.querySelectorAll('.grid')].find(e => e.offsetParent)"
    CELLS = "[...document.querySelectorAll('.grid')].find(e => e.offsetParent)?.innerText.split(/\\n+/).join('|')"
    COVER = "[...document.querySelectorAll('.doc-over')].find(e => e.offsetParent)?.innerText.trim()"
    BAR = "[document.querySelector('.spot').innerText, document.querySelector('.formula').textContent].join(' ')"
    ABOUT = "document.querySelector('.sheet-about').innerText"

    async def at(self, row: int, col: int) -> str:
        """What a cell on the screen shows. Both are counted from 0."""
        return await self.js(f"document.querySelector('.cell[data-r=\"{row}\"][data-c=\"{col}\"]')?.innerText")

    async def table(self, data: bytes, name: str) -> Path:
        root = self.shop()
        (root / name).write_bytes(data)
        await self.size(1440)
        self.write("1", [("user", "you", "Go"), ("reply", "master", f"See [it]({name}).")])
        await self.open("1")
        await self.js("document.querySelector('.log a[data-path]').click()")
        return root / name

    def book(self, first: str = "Lamps") -> bytes:
        c = sheets.cell
        rows = {
            1: c("A1", "Item") + c("B1", "Date") + c("C1", "Amount") + c("D1", "Share") + c("E1", "Double") + c("F1", "secret") + c("G1", "Last"),
            2: c("A2", first) + c("B2", 46085, 3) + c("C2", 1234.5, 2) + c("D2", 0.125, 1) + c("E2", 2469, 0, "C2*2") + c("F2", "x") + c("G2", True),
            -3: c("A3", "hidden row"),
            4: c("A4", "=<b>not</b> a formula") + c("B4", 46085, 4) + c("C4", 0, 0) + c("E4", None, 0, "SUM(C2:C4)"),
            6: c("A6", "Across") + c("D6", "beside"),
            9: c("A9", "00123") + c("G9", "end"),
        }
        around = '<cols><col min="1" max="1" width="30" customWidth="1"/><col min="6" max="6" width="9" hidden="1"/></cols>|<mergeCells count="1"><mergeCell ref="A6:C7"/></mergeCells>'
        return sheets.make({"Sales": (rows, around), "Second <i>": ({2: c("B2", "two")}, ""), "Secret": ({1: c("A1", "no")}, ""), "Empty": ({}, "")}, hidden=("Secret",), extra={"xl/charts/chart1.xml": b"<x/>"})

    async def test_a_workbook(self) -> None:
        path = await self.table(self.book(), "a.xlsx")
        await self.until(f"{self.GRID} && document.querySelector('.cell[data-r]')?.innerText", 20)
        self.assertEqual([await self.at(1, col) for col in range(6)], ["Lamps", "04.03.2026", "1,234.50 €", "12.5%", "2469", "TRUE"])
        # The hidden row and column are left out, and the others keep their numbers.
        self.assertEqual(await self.js("[...document.querySelectorAll('.grid .side')].map(e => e.innerText).join()"), "1,2,4,5,6,7,8,9")
        self.assertEqual(await self.js("[...document.querySelectorAll('.cell.name')].map(e => e.innerText).join()"), "A,B,C,D,E,G")
        self.assertEqual([await self.at(2, 0), await self.at(2, 2), await self.at(2, 4), await self.at(7, 0)], ["=<b>not</b> a formula", "0", "=SUM(C2:C4)", "00123"])
        self.assertRegex(await self.at(2, 1), r"^\d+[./-]\d+[./-]\d+$")
        about = await self.js(self.ABOUT)
        for part in ("charts", "hidden rows", "hidden sheets", "no result yet"):
            self.assertIn(part, about)
        self.assertNotIn("pictures", about)
        # A merged cell covers its place.
        joined = await self.js("(e => [e.innerText, e.offsetHeight, e.offsetWidth])(document.querySelector('.cell.joined'))")
        self.assertEqual(joined[:2], ["Across", 52])
        self.assertIsNone(await self.at(4, 1))
        self.assertEqual(await self.at(4, 3), "beside")
        # The bar shows the formula, and the arrows go from cell to cell.
        await self.js("document.querySelector('.cell[data-r=\"1\"][data-c=\"4\"]').click()")
        await self.until(f"{self.BAR} === 'E2 =C2*2  →  2469'")
        await self.js(f"{self.GRID}.focus()")
        await self.browser.press(self.tab, "ArrowRight")
        await self.until(f"{self.BAR} === 'G2 TRUE'")
        self.assertEqual(await self.js(f"document.getElementById({self.GRID}.getAttribute('aria-activedescendant')).innerText"), "TRUE")
        await self.browser.press(self.tab, "Control+Home")
        for _ in range(5):
            await self.browser.press(self.tab, "ArrowDown")
        await self.until(f"{self.BAR} === 'A8 '")
        await self.browser.press(self.tab, "ArrowUp")
        await self.until(f"{self.BAR} === 'A6 Across'")
        # Sheets are tabs. An agent's change keeps the sheet.
        self.assertEqual(await self.js("[...document.querySelectorAll('.sheet')].map(e => e.innerText)"), ["Sales", "Second <i>", "Empty"])
        await self.js("document.querySelectorAll('.sheet')[2].click()")
        await self.until(f"{self.COVER}?.includes('empty')")
        await self.js("document.querySelectorAll('.sheet')[1].click()")
        await self.until("document.querySelector('.cell[data-r=\"1\"][data-c=\"1\"]')?.innerText === 'two'")
        path.write_bytes(self.book("Chairs"))
        await asyncio.sleep(4)
        self.assertEqual(await self.js("document.querySelector('.sheet[aria-selected=true]').innerText"), "Second <i>")
        await self.js("document.querySelectorAll('.sheet')[0].click()")
        await self.until("document.querySelector('.cell[data-r=\"1\"][data-c=\"0\"]')?.innerText === 'Chairs'")
        self.assertEqual(await self.js(self.BAR), "A6 Across")
        path.write_bytes(b"PK\3\4half")
        await self.until("[...document.querySelectorAll('.doc-view .note')].some(e => e.offsetParent && e.innerText.includes('version before'))", 12)
        self.assertEqual(await self.at(1, 0), "Chairs")
        await self.size(390)
        self.assertLessEqual(await self.js("document.documentElement.scrollWidth"), 390)

    async def test_100000_rows(self) -> None:
        rows = {n: "".join(sheets.cell(f"{letter}{n}", n * 10 + i) for i, letter in enumerate("ABCDEFGHIJ")) for n in range(1, 100_001)}
        path = await self.table(sheets.make({"Big": (rows, "")}), "big.xlsx")
        await self.until("document.querySelector('.cell[data-r]')?.innerText === '10'", 40)
        self.assertLess(await self.js("document.querySelectorAll('.cell').length"), 1000, "only what is on the screen is in the page")
        await self.js(f"{self.GRID}.scrollTop = 50000 * 26")
        await self.until("document.querySelector('.cell[data-r=\"50000\"]')?.innerText === '500010'")
        place = await self.js(f"{self.GRID}.scrollTop")
        # Another tab in front, and back.
        await self.js("document.querySelector('.log a[data-path]').dataset.path = 'one.txt'; document.querySelector('.log a[data-path]').click()")
        await self.until(f"{self.CODE}?.innerText.includes('One')")
        await self.js("[...document.querySelectorAll('.work:not(.manage) [role=tab]')].find(e => e.innerText.includes('big')).click()")
        await self.until(f"{self.GRID}?.scrollTop === {place}")
        rows[50_001] = sheets.cell("A50001", "changed")
        path.write_bytes(sheets.make({"Big": (rows, "")}))
        await self.until("document.querySelector('.cell[data-r=\"50000\"]')?.innerText === 'changed'", 40)
        self.assertEqual(await self.js(f"{self.GRID}.scrollTop"), place)
        await self.js(f"{self.GRID}.focus()")
        await self.browser.press(self.tab, "Control+End")
        await self.until(f"{self.BAR} === 'J100000 1000009'")
        self.assertTrue(await self.js("(() => { const a = document.querySelector('.cell[aria-selected=true]').getBoundingClientRect(), b = document.querySelector('.grid').getBoundingClientRect(); return a.bottom <= b.bottom && a.right <= b.right; })()"))

    async def test_a_csv(self) -> None:
        path = await self.table("Name;Betrag;Code\n\"Müller; Söhne\";1,5;00123\n=1+1;<b>x</b>;\n".encode(), "a.csv")
        await self.until("document.querySelector('.cell[data-r=\"1\"]')?.innerText === 'Müller; Söhne'", 20)
        self.assertEqual([await self.at(1, 1), await self.at(1, 2), await self.at(2, 0), await self.at(2, 1)], ["1,5", "00123", "=1+1", "<b>x</b>"])
        self.assertTrue(await self.js("document.querySelector('.sheets').hidden"))
        # It can still be edited as text, and the table shows what isn't saved yet.
        edit = "[...document.querySelectorAll('.work:not(.manage) button[aria-label=Edit]')].find(e => e.offsetParent)"
        await self.js(f"{edit}.click()")
        await self.until(f"{self.CODE}?.innerText.includes('Betrag')")
        await self.js(f"{self.CODE}.querySelector('.cm-content').focus()")
        await self.browser.press(self.tab, "Control+Home")
        await self.type("New")
        await self.js(f"{edit}.click()")
        await self.until("document.querySelector('.cell[data-r=\"0\"]')?.innerText === 'NewName'")
        self.assertIn("Unsaved", (await self.js(self.BARS))[0])
        self.assertTrue(path.read_text("utf-8").startswith("Name"))

    async def test_old_locked_and_damaged_tables(self) -> None:
        path = await self.table(sheets.OLD, "old.xls")
        await self.until("document.querySelector('.cell[data-r=\"0\"]')?.innerText === 'Größe'", 20)
        self.assertEqual([await self.at(1, 0), await self.at(2, 1)], ["04.03.2026", "12.5"])
        root = path.parent
        # What Excel makes of a file with a password: not a ZIP any more.
        (root / "locked.xlsx").write_bytes(sheets.LOCKED)
        (root / "bad.xlsx").write_bytes(b"PK\3\4 nothing")
        (root / "half.xlsx").write_bytes(self.book()[:-900])
        (root / "noise.xlsx").write_bytes(b"\1\2 no table")
        (root / "web.xls").write_bytes(b"<table><tr><td>from a website</td></tr></table>")
        (root / "utf16.csv").write_bytes("a\tb\nü\t2\n".encode("utf-16"))
        with mock.patch.object(unpack, "fits", side_effect=lambda full: full.name != "large.xlsx"):
            (root / "large.xlsx").write_bytes(self.book())
            for name, says in {"locked.xlsx": "password", "bad.xlsx": "damaged", "half.xlsx": "damaged", "noise.xlsx": "damaged", "large.xlsx": "too large"}.items():
                await self.js(f"document.querySelector('.log a[data-path]').dataset.path = {name!r}; document.querySelector('.log a[data-path]').click()")
                await self.until(f"{self.COVER}?.includes({says!r})", 12)
        for name, says in {"utf16.csv": "ü", "web.xls": "from a website"}.items():
            await self.js(f"document.querySelector('.log a[data-path]').dataset.path = {name!r}; document.querySelector('.log a[data-path]').click()")
            await self.until(f"{self.CELLS}?.includes({says!r})", 12)


# Only the new ones: the inherited tests run in test_workspace.
for _name in dir(PdfPageTests):
    if _name.startswith("test_"):
        setattr(SheetPageTests, _name, None)
for _name in dir(PageTests):
    if _name.startswith("test_"):
        setattr(PdfPageTests, _name, None)
del PageTests


if __name__ == "__main__":
    unittest.main()
