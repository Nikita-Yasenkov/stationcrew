"""Documents: how they are recognised and read, and opening them in their own program."""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import struct
import tempfile
import time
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
import words  # noqa: E402
from test_workspace import PageTests, use_home  # noqa: E402


class DocumentTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        use_home(self, self.home / "home")
        self.shop = self.home / "shop"
        self.shop.mkdir()
        for name in ("plan.PDF", "table.xlsx", "letter.docx", "old.xls", "run.exe", "run.bat", "page.html", "notes.csv"):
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
        got = {name: (self.open(name)["kind"], self.open(name)["program"]) for name in ("plan.PDF", "table.xlsx", "letter.docx", "old.xls", "run.exe", "page.html", "notes.csv", "folder.pdf")}
        self.assertEqual(got, {"plan.PDF": ("pdf", "plain"), "table.xlsx": ("sheet", "plain"), "letter.docx": ("word", "plain"), "old.xls": ("sheet", "macros"), "run.exe": ("binary", ""), "page.html": ("binary", ""), "notes.csv": ("text", "plain"), "folder.pdf": ("dir", "plain")})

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

    def cell(self, name: str, seen: float, cell: str, value: object, kind: str = "number") -> tuple[int, dict]:
        got = self.client.post("/api/files/cell", json={"root": str(self.shop), "path": name, "v": seen, "sheet": "One", "cell": cell, "kind": kind, "value": value})
        return got.status_code, got.json()

    def back(self, name: str, seen: float, which: str) -> tuple[int, dict]:
        got = self.client.post("/api/files/back", json={"root": str(self.shop), "path": name, "v": seen, "which": which})
        return got.status_code, got.json()

    def test_changing_a_cell_and_going_back(self) -> None:
        full = self.shop / "a.xlsx"
        first = sheets.make({"One": ({1: sheets.cell("A1", 1)}, "")})
        full.write_bytes(first)
        os.utime(full, (1000, 1000))
        got = self.open("a.xlsx")
        self.assertIsNone(got["original"])
        status, one = self.cell("a.xlsx", got["modified"], "A1", 2)
        self.assertEqual((status, one["modified"]), (200, full.stat().st_mtime))
        second = full.read_bytes()
        self.assertIn(b"<v>2</v>", zipfile.ZipFile(full).read("xl/worksheets/sheet1.xml"))
        self.assertEqual(self.open("a.xlsx")["original"], one["original"])
        self.assertTrue(one["original"])
        # An older version is never saved over.
        status, says = self.cell("a.xlsx", got["modified"], "A1", 3)
        self.assertEqual((status, full.read_bytes()), (409, second))
        self.assertIn("was not saved", says["detail"])
        _, two = self.cell("a.xlsx", one["modified"], "B1", "x", "text")
        third = full.read_bytes()
        # One step back, that step undone, then all the way, and that undone.
        for which, wanted in (("last", second), ("last", third), ("first", first), ("last", third)):
            status, two = self.back("a.xlsx", two["modified"], which)
            self.assertEqual((status, full.read_bytes()), (200, wanted), which)
            self.assertEqual(two["original"] is None, wanted == first)
        # Someone else changed it: there is no way back that would lose their change, and a new first copy.
        theirs = sheets.make({"One": ({1: sheets.cell("A1", 50)}, "")})
        full.write_bytes(theirs)
        os.utime(full, (2000, 2000))
        self.assertIsNone(self.open("a.xlsx")["original"])
        self.assertEqual(self.back("a.xlsx", 2000, "first")[0], 409)
        _, now = self.cell("a.xlsx", 2000, "A1", 51)
        self.back("a.xlsx", now["modified"], "first")
        self.assertEqual(full.read_bytes(), theirs)

    def test_changing_a_paragraph_and_going_back(self) -> None:
        full = self.shop / "a.docx"
        first = words.make(words.p("One"), words.p("Two"))
        full.write_bytes(first)
        got = self.open("a.docx")
        ask = lambda v, n: self.client.get("/api/files/paragraph", params={"root": str(self.shop), "path": "a.docx", "v": v, "n": n})  # noqa: E731
        put = lambda v, n, text, was, path="a.docx": self.client.post("/api/files/paragraph", json={"root": str(self.shop), "path": path, "v": v, "n": n, "text": text, "was": was})  # noqa: E731
        self.assertEqual(ask(got["modified"], 1).json(), {"text": "Two", "tracked": False, "things": False})
        self.assertEqual((ask(got["modified"] - 1, 1).status_code, ask(got["modified"], 7).status_code), (400, 400))
        made = put(got["modified"], 1, "Three", "Two")
        self.assertEqual(made.status_code, 200)
        self.assertEqual(ask(made.json()["modified"], 1).json()["text"], "Three")
        # Not over a newer version, nor over another paragraph that has this number now.
        os.utime(full, (3000, 3000))
        self.assertEqual(put(made.json()["modified"], 0, "x", "One").status_code, 409)
        self.assertEqual(put(3000, 0, "x", "Not this").status_code, 400)
        (self.shop / "a.xlsx").write_bytes(sheets.make({"One": ({1: ""}, "")}))
        os.utime(self.shop / "a.xlsx", (3000, 3000))
        self.assertEqual(put(3000, 0, "x", "", "a.xlsx").status_code, 400)
        os.utime(full, (made.json()["modified"],) * 2)
        self.assertEqual(self.back("a.docx", full.stat().st_mtime, "first")[0], 200)
        self.assertEqual(full.read_bytes(), first)

    def test_a_form_only_adds_to_its_file(self) -> None:
        full = self.shop / "form.pdf"
        first = pdfs.make(["Form"], form=True)
        full.write_bytes(first)
        got = self.open("form.pdf")
        self.assertFalse(got["signed"])
        send = lambda v, data, path="form.pdf": self.client.post("/api/files/form", params={"root": str(self.shop), "path": path, "v": v}, content=data)  # noqa: E731
        for bad in (b"", first[:-20] + b"9 0 obj 1 endobj %%EOF", b"x" + first, first + b"half"):
            self.assertEqual(send(got["modified"], bad).status_code, 400)
        self.assertEqual(send(got["modified"] - 1, first + b"more %%EOF").status_code, 409)
        self.assertEqual(full.read_bytes(), first)
        made = send(got["modified"], first + b"more\n%%EOF\n")
        self.assertEqual((made.status_code, full.read_bytes()), (200, first + b"more\n%%EOF\n"))
        self.assertEqual(self.back("form.pdf", made.json()["modified"], "first")[0], 200)
        self.assertEqual(full.read_bytes(), first)
        with mock.patch.object(server, "FORM_BYTES", 10):
            self.assertEqual(send(got["modified"], first).status_code, 413)
        signed = pdfs.make(["Form"], signed=True)
        (self.shop / "signed.pdf").write_bytes(signed)
        got = self.open("signed.pdf")
        self.assertTrue(got["signed"])
        self.assertIn("signed", send(got["modified"], signed + b"%%EOF", "signed.pdf").json()["detail"])
        (self.shop / "empty.pdf").write_bytes(b"")
        self.assertFalse(self.open("empty.pdf")["signed"])

    def test_what_can_not_be_changed(self) -> None:
        full = self.shop / "a.xlsx"
        data = sheets.make({"One": ({1: sheets.cell("A1", 1)}, "")})
        for name in ("a.xlsx", "b.csv", "c.xls"):
            (self.shop / name).write_bytes(data)
        seen = full.stat().st_mtime
        for args, why in (((full.name, seen, "A1", "SUM(1;2)", "formula"), "comma"), (("b.csv", (self.shop / "b.csv").stat().st_mtime, "A1", 1), "Only .xlsx"), (("c.xls", (self.shop / "c.xls").stat().st_mtime, "A1", 1), "Only .xlsx")):
            status, says = self.cell(*args)
            self.assertEqual(status, 400)
            self.assertIn(why, says["detail"])
        self.assertNotEqual(self.cell("../secret.pdf", seen, "A1", 1)[0], 200)
        for lock in ("~$a.xlsx", ".~lock.a.xlsx#"):
            (self.shop / lock).write_bytes(b"")
            status, says = self.cell("a.xlsx", seen, "A1", 5)
            self.assertEqual(status, 400)
            self.assertIn("open in another program", says["detail"])
            (self.shop / lock).unlink()
        self.assertEqual(full.read_bytes(), data)
        self.assertFalse((self.home / "home" / "state" / "documents").exists())
        # A disk that fails halfway.
        with mock.patch.object(files.copies, "before", side_effect=OSError(28, "No space left on device")):
            status, says = self.cell("a.xlsx", seen, "A1", 5)
        self.assertEqual((status, full.read_bytes()), (400, data))
        self.assertIn("No space", says["detail"])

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

    async def test_filling_in_a_form(self) -> None:
        name, box, colors = ("document.querySelector('.annotationLayer " + what + "')" for what in ("input[type=text]", "input[type=checkbox]", "select"))
        note = "[...document.querySelectorAll('.pdf .note')].filter(e => e.offsetParent).map(e => e.innerText).join()"
        first = pdfs.make(["Page number 1", "Page number 2"], form=True)
        path = await self.show(first)
        await self.until(f"{name}?.value === 'Ann'", 15)
        self.assertEqual(await self.js(f"[{box}.checked, {colors}.value, {note}, document.querySelector('.pdf .sheet-about').hidden]"), [False, "red", "", True])
        # Typing and ticking, then the button.
        await self.js(f"{name}.focus(); {name}.select()")
        await self.type("Zoë 漢")
        await self.until(f"{note}.includes('saved yet')")
        self.assertEqual(path.read_bytes(), first)
        await self.js(f"{box}.click()")
        await self.js(f"{colors}.value = 'blue'; {colors}.dispatchEvent(new Event('input', {{bubbles: true}}))")
        await self.js("[...document.querySelectorAll('.pdf .note button')].find(e => e.innerText === 'Save').click()")
        await self.until("[...document.querySelectorAll('.toast')].some(e => e.innerText.includes('Form saved'))", 12)
        second = path.read_bytes()
        self.assertTrue(second.startswith(first) and len(second) > len(first))
        self.assertIn("Zoë 漢".encode("utf-16-be"), second.replace(b"\\", b""))
        await self.until(f"document.querySelector('.bars').innerText.includes('You changed this file here') && {name}?.value === 'Zoë 漢' && {box}.checked && {colors}.value === 'blue' && !{note} && !document.querySelector('.pdfViewer').inert", 15)
        # Discarding shows the file again.
        await self.js(f"{name}.focus(); {name}.select()")
        await self.type("Nobody")
        await self.until(f"{note}.includes('saved yet')")
        await self.js("[...document.querySelectorAll('.pdf .note button')].find(e => e.innerText === 'Discard').click()")
        await self.until(f"{name}?.value === 'Zoë 漢' && !{note}", 15)
        self.assertEqual(path.read_bytes(), second)
        # Going elsewhere saves.
        await self.js(f"{name}.focus(); {name}.select()")
        await self.type("Bea")
        await self.js("document.querySelector('.comp textarea').focus()")
        await self.until("[...document.querySelectorAll('.pdf .annotationLayer input')].some(e => e.value === 'Bea') && !document.querySelector('.pdfViewer').inert", 15)
        end = time.monotonic() + 10
        while path.read_bytes() == second and time.monotonic() < end:
            await asyncio.sleep(0.1)
        self.assertIn(b"Bea", path.read_bytes()[len(second):])
        await self.until(f"{name}?.value === 'Bea' && !{note} && !document.querySelector('.pdfViewer').inert", 15)
        # Someone else was faster: nothing of theirs is lost, and what was typed stays on the screen until it is discarded.
        await asyncio.sleep(1)
        await self.js(f"{name}.focus(); {name}.select()")
        await self.type("Mine")
        path.write_bytes(first + b"\n")
        await self.until(f"{note}.includes('changed by someone else')", 12)
        self.assertEqual(await self.js(f"{name}.value"), "Mine")
        await self.js("[...document.querySelectorAll('.pdf .note button')].find(e => e.innerText === 'Discard').click()")
        await self.until(f"{name}?.value === 'Ann'", 15)
        self.assertEqual(path.read_bytes(), first + b"\n")

    async def test_forms_that_are_signed_or_calculate(self) -> None:
        about = "document.querySelector('.pdf .sheet-about').innerText"
        path = await self.show(pdfs.make(["Page number 1"], signed=True))
        await self.until(f"{about}.includes('signed') && [...document.querySelectorAll('.annotationLayer :is(input, select)')].length === 3 && [...document.querySelectorAll('.annotationLayer :is(input, select)')].every(e => e.disabled)", 15)
        path.write_bytes(pdfs.make(["Page number 1"], form=True, sums=True))
        await self.until(f"{about}.includes('scripts') && document.querySelector('.annotationLayer input:enabled')", 15)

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
    BAR = "[document.querySelector('.spot').innerText, document.querySelector('input.formula').hidden ? document.querySelector('output.formula').textContent : [document.querySelector('input.formula').value, document.querySelector('.result').textContent].filter(Boolean).join('  ')].join(' ')"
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
        rows = (await self.js("[...document.querySelectorAll('.grid .side')].map(e => e.innerText).join()")).split(",")
        self.assertEqual(rows[:20], ["1", "2", *(str(n) for n in range(4, 22))])  # Row 3 is hidden. How many fit depends on the window.
        self.assertEqual(await self.js("[...document.querySelectorAll('.cell.name')].map(e => e.innerText).join()"), "A,B,C,D,E,G,H,I,J")
        self.assertEqual([await self.at(2, 0), await self.at(2, 2), await self.at(2, 4), await self.at(7, 0)], ["=<b>not</b> a formula", "0", "=SUM(C2:C4)", "00123"])
        self.assertRegex(await self.at(2, 1), r"^\d+[./-]\d+[./-]\d+$")
        about = await self.js(self.ABOUT)
        for part in ("charts", "hidden rows", "hidden sheets", "no result until Excel"):
            self.assertIn(part, about)
        self.assertNotIn("pictures", about)
        # A merged cell covers its place.
        joined = await self.js("(e => [e.innerText, e.offsetHeight, e.offsetWidth])(document.querySelector('.cell.joined'))")
        self.assertEqual(joined[:2], ["Across", 52])
        self.assertIsNone(await self.at(4, 1))
        self.assertEqual(await self.at(4, 3), "beside")
        # The bar shows the formula, and the arrows go from cell to cell.
        await self.js("document.querySelector('.cell[data-r=\"1\"][data-c=\"4\"]').click()")
        await self.until(f"{self.BAR} === 'E2 =C2*2  → 2469'")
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

    FIELD = "document.querySelector('input.formula')"

    async def test_changing_cells(self) -> None:
        c = sheets.cell
        path = await self.table(sheets.make({"Sales": ({1: c("A1", "Item") + c("B1", 1234.5, 2) + c("C1", 46085, 3) + c("D1", 0.125, 1), 2: c("A2", "00123") + c("B2", 2469, 0, "B1*2"), 4: c("A4", "last")}, "")}), "a.xlsx")
        read = lambda: zipfile.ZipFile(path).read("xl/worksheets/sheet1.xml").decode()  # noqa: E731
        await self.until(f"{self.GRID} && document.querySelector('.cell[data-r]')?.innerText", 20)

        async def pick(row: int, col: int) -> str:
            await self.js(f"document.querySelector('.cell[data-r=\"{row}\"][data-c=\"{col}\"]').click()")
            await self.until(f"document.querySelector('.cell[data-r=\"{row}\"][data-c=\"{col}\"]')?.ariaSelected === 'true'")
            return await self.js(f"{self.FIELD}.value")

        # What can be typed is not what is shown: no currency, and text that looks like a number has a mark.
        self.assertEqual([await pick(0, 0), await pick(0, 1), await pick(1, 0), await pick(1, 1)], ["Item", "1234.5", "'00123", "=B1*2"])
        self.assertEqual(await self.js("document.querySelector('.result').innerText"), "→ 2469")
        # Typing replaces the cell, Enter saves it and goes down.
        await pick(0, 1)
        await self.js(f"{self.GRID}.focus()")
        await self.browser.press(self.tab, "5")
        self.assertEqual(await self.js(f"[document.activeElement === {self.FIELD}, {self.FIELD}.value]"), [True, "5"])
        await self.type("0%")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('.toast')?.innerText.includes('B1 saved')")
        self.assertIn('<c r="B1" s="2"><v>0.5</v></c>', read())
        await self.until("document.querySelector('.cell[data-r=\"0\"][data-c=\"1\"]').innerText === '0.50 €' && document.querySelector('.cell[data-r=\"1\"][data-c=\"1\"]').innerText === '=B1*2'")
        self.assertEqual(await self.js("[document.querySelector('.spot').innerText, document.activeElement.className]"), ["B2", "grid"])
        self.assertIn("no result until Excel", await self.js(self.ABOUT))
        # The bar above says that the file was changed. Undo brings back the result too.
        self.assertIn("You changed this file here", await self.js(f"{self.BARS}.join()"))
        await self.browser.press(self.tab, "Control+z")
        await self.until("document.querySelector('.cell[data-r=\"1\"][data-c=\"1\"]').innerText === '2469'")
        self.assertIn("<v>1234.5</v>", read())
        # Escape leaves everything as it was. A date is typed as a date. A mistake stays in the field.
        await pick(0, 2)
        shown = await self.js(f"{self.FIELD}.value")
        self.assertRegex(shown, r"^\d+\D\d+\D\d+$")
        await self.js(f"{self.FIELD}.focus(); {self.FIELD}.select()")
        await self.type("2026-03-05")
        await self.browser.press(self.tab, "Escape")
        self.assertEqual(await self.js(f"{self.FIELD}.value"), shown)
        await self.browser.press(self.tab, "F2")
        await self.js(f"{self.FIELD}.select()")
        await self.type("2026-03-05")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('.cell[data-r=\"0\"][data-c=\"2\"]').innerText === '05.03.2026'")
        self.assertIn('<c r="C1" s="3"><v>46086</v></c>', read())
        # In a cell for percentages, 9 is 9%.
        self.assertEqual(await pick(0, 3), "12.5%")
        await self.js(f"{self.GRID}.focus()")
        await self.browser.press(self.tab, "9")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('.cell[data-r=\"0\"][data-c=\"3\"]').innerText.startsWith('9')")
        self.assertIn('<c r="D1" s="1"><v>0.09</v></c>', read())
        await pick(5, 0)
        await self.browser.press(self.tab, "Enter")
        await self.type("=SUM(B1;B2)")
        await self.browser.press(self.tab, "Enter")
        await self.until("[...document.querySelectorAll('.toast')].some(e => e.innerText.includes('comma'))")
        self.assertEqual(await self.js(f"[document.activeElement === {self.FIELD}, {self.FIELD}.value, document.querySelector('.spot').innerText]"), [True, "=SUM(B1;B2)", "A6"])
        await self.js(f"{self.FIELD}.value = '=SUM(B1,B2)'")
        # Going to another cell saves too. This one is below everything that was in the file.
        await self.browser.click(self.tab, *await self.js("(b => [b.x + 9, b.y + 9])(document.querySelector('.cell[data-r=\"3\"][data-c=\"0\"]').getBoundingClientRect())"))
        await self.until("document.querySelector('.spot').innerText === 'A4'")
        await self.until("document.querySelector('.cell[data-r=\"5\"][data-c=\"0\"]').innerText === '=SUM(B1,B2)'")
        self.assertIn('<row r="6"><c r="A6"><f>SUM(B1,B2)</f></c></row>', read())
        await self.browser.press(self.tab, "Delete")
        await self.until("document.querySelector('.cell[data-r=\"3\"][data-c=\"0\"]').innerText === ''")
        # An agent was faster: its version is shown, and nothing is lost on either side.
        await pick(0, 0)
        await self.browser.press(self.tab, "Enter")
        await self.type(" mine")
        path.write_bytes(sheets.make({"Sales": ({1: c("A1", "Theirs") + c("B1", 7)}, "")}))
        await self.browser.press(self.tab, "Enter")
        await self.until("[...document.querySelectorAll('.toast')].some(e => e.innerText.includes('someone else'))")
        self.assertIn("Theirs", read())
        await self.until("document.querySelector('.cell[data-r=\"0\"][data-c=\"0\"]').innerText === 'Theirs'", 10)
        self.assertEqual(await self.js(f"{self.FIELD}.value"), "Item mine")
        await self.browser.press(self.tab, "Enter")
        await self.until("document.querySelector('.cell[data-r=\"0\"][data-c=\"0\"]').innerText === 'Item mine'")
        # All the way back, on a phone.
        await self.size(390)
        await self.js("[...document.querySelectorAll('.bars button')].find(e => e.innerText === 'Go back to it').click()")
        await self.until("document.querySelector('.cell[data-r=\"0\"][data-c=\"0\"]').innerText === 'Theirs'")
        self.assertEqual(await self.js(self.BARS), [])
        self.assertTrue(await self.js("document.documentElement.scrollWidth <= innerWidth"))


class WordPageTests(PdfPageTests):
    """Word files in a real browser."""

    FRAME = "[...document.querySelectorAll('iframe.word')].find(e => e.offsetParent)?.contentDocument"
    TEXT = FRAME + "?.body?.innerText.replace(/\\s+/g, ' ')"
    COVER = "[...document.querySelectorAll('.doc-over')].find(e => e.offsetParent)?.innerText.trim()"
    SCALE = "parseInt(document.querySelector('.pdf-tools .scale').innerText)"

    async def word(self, data: bytes, name: str = "a.docx") -> Path:
        root = self.shop()
        (root / name).write_bytes(data)
        await self.size(1440)
        self.write("1", [("user", "you", "Go"), ("reply", "master", f"See [it]({name}).")])
        await self.open("1")
        await self.js("document.querySelector('.log a[data-path]').click()")
        return root / name

    async def test_a_letter(self) -> None:
        d = words
        await self.word(d.make(
            d.p("Agreement", look='<w:pStyle w:val="Heading1"/>'), d.p("Plain ", d.run("bold", "<w:b/>"), " and ", d.COMMENTED, d.NOTED), d.table([["A1", "B1"], ["A2", "<b>B2"]]), d.p(d.picture()),
            d.p('<w:fldSimple w:instr=" DATE ">' + d.run("simple") + "</w:fldSimple>", '<w:customXml w:element="x">' + d.run(" custom") + "</w:customXml>", d.text_box("boxed")),
            d.p(d.link("good", "good"), " ", d.link("bad", "bad")), d.BREAK, d.p("Second page"),
            header="Top line", footer="Bottom line", comment="Is this right?", note="A footnote", links={"good": "https://example.com/x", "bad": "javascript:document.title='bad'"},
        ))
        await self.until(f"{self.FRAME}?.querySelectorAll('section').length === 2", 20)
        text = await self.js(self.TEXT)
        for part in ("Top line Agreement Plain bold and commented", "A1 B1 A2 <b>B2", "simple custom boxed", "good bad", "A footnote", "Bottom line Top line Second page Bottom line"):
            self.assertIn(part, text)
        self.assertTrue(await self.js("document.querySelector('.sheet-about').hidden"))
        self.assertFalse(await self.js("[...document.querySelectorAll('.pdf-tools .tb')].some(e => e.offsetParent && e.innerText === 'Show changes')"))
        self.assertEqual(await self.js(f"(e => [e.offsetWidth, e.offsetHeight, e.naturalWidth])({self.FRAME}.querySelector('img'))"), [100, 40, 1])
        # The comment appears for the keyboard too.
        comment = f"{self.FRAME}.querySelector('.docx-comment-popover')"
        self.assertFalse(await self.js(f"!!{comment}.offsetParent"))
        await self.js(f"{self.FRAME}.querySelector('.docx-comment-ref').focus()")
        await self.until(f"{comment}.offsetParent && {comment}.innerText.includes('Is this right?')")
        # Only real web addresses are links, and they open outside of the frame.
        async def page(code: str) -> object:  # self.js has its own window, so its open() isn't the one the page calls.
            return (await self.browser.cdp.send("Runtime.evaluate", {"expression": code, "returnByValue": True}, self.tab.session))["result"].get("value")
        await page("window.opened = []; window.open = (...all) => { opened.push(all); }")
        links = f"[...{self.FRAME}.querySelectorAll('a')]"
        self.assertEqual(await self.js(f"{links}.map(e => [e.innerText, e.getAttribute('href'), e.dataset.link || ''])"), [["good", None, "https://example.com/x"], ["bad", None, ""]])
        await self.js(f"{links}.forEach(e => e.click())")
        self.assertEqual(await page("opened"), [["https://example.com/x", "_blank", "noopener,noreferrer"]])
        # Zoom, the width of the pane, and the workspace's keys.
        fits = await self.js(self.SCALE)
        await self.js("document.querySelector('.pdf-tools [aria-label=Larger]').click()")
        self.assertGreater(await self.js(self.SCALE), fits)
        await self.js("document.querySelector('.pdf-tools .scale').click()")
        self.assertEqual(await self.js(self.SCALE), fits)
        self.assertEqual(await self.js("document.activeElement.tagName"), "IFRAME")
        await self.browser.press(self.tab, "Control+k")
        await self.until("document.querySelector('.pal')")
        await self.browser.press(self.tab, "Escape")
        await self.size(390)
        await self.until(f"{self.SCALE} < {fits} && {self.FRAME}.documentElement.scrollWidth <= {self.FRAME}.documentElement.clientWidth")
        self.assertTrue(await self.js("document.documentElement.scrollWidth <= innerWidth"))

    async def test_changes_and_what_is_not_shown(self) -> None:
        d = words
        await self.word(d.make(
            d.p("Kept ", d.added("new"), d.removed("old")), d.p(d.moved("away", "here")), d.p(d.text_box("lost", old=False)), d.p(d.chart()), '<w:altChunk r:id="page"/>',
            page="<script>parent.document.title = 'bad'</script><img src=x onerror=\"parent.document.title = 'bad'\">WEBPAGE",
        ))
        await self.until(f"{self.TEXT}?.includes('Kept newold awayhere')", 20)
        self.assertEqual(await self.js("document.querySelector('.sheet-about').innerText"), "Not shown here: text boxes, charts, embedded web pages or files.")
        self.assertEqual(await self.js(f"[{self.FRAME}.querySelectorAll('iframe, script').length, document.title.includes('bad'), {self.TEXT}.includes('WEBPAGE')]"), [0, False, False])
        shown = "[...document.querySelectorAll('.pdf-tools .tb')].find(e => e.innerText === 'Show changes')"
        self.assertEqual(await self.js(f"{shown}.ariaPressed"), "true")
        for width in (1440, 390):
            await self.size(width)
            await self.js(f"{shown}.click()")
            await self.until(f"{self.TEXT}.includes({json.dumps('Kept new here' if width == 1440 else 'Kept newold awayhere')})")
            self.assertTrue(await self.js(f"!!{shown}.offsetParent"))
        self.assertEqual(await self.js(f"{shown}.ariaPressed"), "true")

    async def test_text_that_would_be_lost_is_reported(self) -> None:
        d = words
        await self.word(d.make(d.p("Fine"), "<w:strange>" + d.p("Nobody sees this") + "</w:strange>"))
        await self.until(f"{self.TEXT}?.includes('Fine')", 20)
        self.assertEqual(await self.js("document.querySelector('.sheet-about').innerText"), "Not shown here: some of the text.")

    async def test_a_new_version_keeps_the_place(self) -> None:
        d = words
        path = await self.word(d.make(*(d.p(f"Line {n}") for n in range(400))))
        await self.until(f"{self.TEXT}?.includes('Line 399')", 20)
        top = f"[...{self.FRAME}.querySelectorAll('article p')].find(e => e.getBoundingClientRect().bottom > 0).innerText"
        await self.js(f"(page => {{ page.documentElement.scrollTop = 3000 }})({self.FRAME})")
        await asyncio.sleep(0.3)
        line = await self.js(top)
        self.assertGreater(int(line.split()[1]), 50)
        path.write_bytes(d.make(*(d.p(f"Before {n}") for n in range(30)), *(d.p(f"Line {n}") for n in range(400))))
        await self.until(f"{self.TEXT}?.includes('Before 29')", 15)
        self.assertEqual(await self.js(top), line)
        # Moved to another pane, the frame starts again and has to be filled again.
        await self.js("document.querySelector('.tooling [aria-label=Crew]').click()")
        await self.js("document.querySelector('.pane .acts > :last-child').click()")
        await self.menu("Move tab to a lower pane")
        await self.js("[...document.querySelectorAll('.work [role=tab]')].find(e => e.innerText.includes('a.docx')).click()")
        await self.until(f"{self.TEXT}?.includes('Line 399') && {top} === {json.dumps(line)}", 15)
        # A half-written file doesn't take the good one away.
        whole = path.read_bytes()
        path.write_bytes(whole[:2000])
        await self.until("[...document.querySelectorAll('.doc-view .note')].some(e => e.offsetParent && e.innerText.includes('the version before'))", 15)
        self.assertIn("Line 399", await self.js(self.TEXT))
        path.write_bytes(whole)
        await self.until("![...document.querySelectorAll('.doc-view .note')].some(e => e.offsetParent)", 15)

    async def test_changing_paragraphs(self) -> None:
        d = words
        field, line, toast = "document.querySelector('.word-bar textarea')", f"[...{self.FRAME}.querySelectorAll('article p')]", "[...document.querySelectorAll('.toast')].some(e => e.innerText.includes({}))".format
        text = lambda: " ".join(re.findall(r"<w:t[^>]*>([^<]*)<", zipfile.ZipFile(path).read("word/document.xml").decode()))  # noqa: E731
        path = await self.word(d.make(d.p("The ", d.run("quick", "<w:b/>"), " fox"), d.p("Second"), "<w:p/>", d.BREAK, d.table([["Cell", "Other"]]), d.p("See ", d.picture()), *(d.p(f"Line {n}") for n in range(60)), header="On top"))
        await self.until(f"{self.TEXT}?.includes('Line 59')", 20)
        self.assertEqual(await self.js(f"{self.FRAME}.querySelectorAll('span[id^=stationcrew]').length"), 0)

        async def pick(words: str, kind: str = "click") -> None:
            await self.js(f"{line}.find(e => e.innerText.trim() === {json.dumps(words)}).dispatchEvent(new MouseEvent('{kind}', {{bubbles: true}}))")

        # A double click opens the words of a paragraph, and Enter saves them.
        self.assertTrue(await self.js("document.querySelector('.word-bar').hidden"))
        await pick("The quick fox", "dblclick")
        await self.until(f"{field}.value === 'The quick fox' && document.activeElement === {field}")
        self.assertEqual(await self.js(f"{self.FRAME}.querySelector('.edited').innerText"), "The quick fox")
        await self.js(f"{field}.value = 'The slow fox'")
        await self.browser.press(self.tab, "Enter")
        await self.until(f"{toast(json.dumps('Paragraph saved'))} && document.querySelector('.word-bar').hidden")
        self.assertTrue(text().startswith("The  slow  fox"), text())
        await self.until(f"{self.TEXT}?.includes('The slow fox')")
        self.assertEqual(await self.js(f"getComputedStyle({line}[0].querySelectorAll('span')[1]).fontWeight"), "700")
        self.assertIn("You changed this file here", await self.js("document.querySelector('.bars').innerText"))
        # With the button, for the keyboard and phones. The arrows go on to the next paragraph and save on the way.
        await self.js("[...document.querySelectorAll('.pdf-tools .tb')].find(e => e.innerText === 'Change text').click()")
        await self.until(f"{field}.value === 'The slow fox' && !document.querySelector('.word-bar').hidden")
        await self.js("document.querySelector('.word-bar [name=after]').click()")
        await self.until(f"{field}.value === 'Second'")
        await self.js(f"{field}.value = 'Third'")
        await self.js("document.querySelector('.word-bar [name=after]').click()")
        await self.until(f"{field}.value === '' && {self.FRAME}.querySelector('.edited')?.dataset.n === '2'")
        self.assertIn("Third", text())
        # While the bar is open, one click is enough. A cell of a table is a paragraph too.
        await self.until(f"{self.TEXT}?.includes('Third')")
        await pick("Cell")
        await self.until(f"{field}.value === 'Cell'")
        await self.browser.press(self.tab, "Escape")
        self.assertTrue(await self.js("document.querySelector('.word-bar').hidden"))
        # A picture stays. What can't be saved is still in the field.
        await pick("See", "dblclick")
        await self.until(f"{field}.value === 'See \ufffc' && document.querySelector('.word-bar p').innerText.includes('picture')")
        await self.js(f"{field}.value = 'See'")
        await self.js("document.querySelector('.word-bar [name=save]').click()")
        await self.until(toast(json.dumps("has to stay")))
        self.assertEqual(await self.js(f"[{field}.value, document.querySelector('.word-bar').hidden]"), ["See", False])
        await self.js("document.querySelector('.word-bar [name=cancel]').click()")
        self.assertIn("See ", text())
        # An agent was faster, and this number is another paragraph now.
        await pick("Line 3", "dblclick")
        await self.until(f"{field}.value === 'Line 3'")
        newer = d.make(d.p("New at the top"), *(d.p(f"Line {n}") for n in range(60)))
        path.write_bytes(newer)
        await self.until(f"{self.TEXT}?.includes('New at the top')", 12)
        await self.js(f"{field}.value = 'Mine'")
        await self.browser.press(self.tab, "Enter")
        await self.until(toast(json.dumps("moved or changed")))
        self.assertEqual((path.read_bytes(), await self.js(f"{field}.value")), (newer, "Mine"))
        await self.browser.press(self.tab, "Escape")
        # Going elsewhere saves, and Ctrl+Z in the pages takes it back.
        await pick("Line 3", "dblclick")
        await self.until(f"{field}.value === 'Line 3'")
        await self.js(f"{field}.value = 'Line three'")
        await self.js("document.querySelector('.comp textarea').focus()")
        await self.until(f"{self.TEXT}?.includes('Line three')", 12)
        await self.js(f"{self.FRAME}.dispatchEvent(new KeyboardEvent('keydown', {{key: 'z', ctrlKey: true, bubbles: true, cancelable: true}}))")
        await self.until(f"{self.TEXT}?.includes('Line 3 ')", 12)
        self.assertEqual(path.read_bytes(), newer)
        await self.js("document.querySelector('.word-bar [name=cancel]').click()")
        self.assertFalse(await self.js(f"!!{self.FRAME}.querySelector('.edited')"))

    async def test_locked_damaged_and_large_files(self) -> None:
        path = await self.word(b"\xd0\xcf\x11\xe0" + b"\0" * 600)
        await self.until(f"{self.COVER}?.includes('has a password')", 20)
        for data, words_ in ((b"PK\3\4 not really", "damaged"), (words.make(words.p("x" * 21_000_000)), "too large")):
            path.write_bytes(data)
            await self.until(f"{self.COVER}?.includes({json.dumps(words_)})", 20)
        path.write_bytes(words.make(words.p("Well again")))
        await self.until(f"{self.TEXT}?.includes('Well again')", 20)


# Only the new ones: the inherited tests run in test_workspace.
for _name in dir(PdfPageTests):
    if _name.startswith("test_"):
        setattr(SheetPageTests, _name, None)
        setattr(WordPageTests, _name, None)
for _name in dir(PageTests):
    if _name.startswith("test_"):
        setattr(PdfPageTests, _name, None)
del PageTests
