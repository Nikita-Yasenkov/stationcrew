"""The menu of the project tree, in a real browser."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from stationcrew import programs  # noqa: E402
from test_workspace import PageTests  # noqa: E402


class ExplorerPageTests(PageTests):
    TABS = "[...document.querySelectorAll('.tab')].map(e => e.innerText.trim())"
    ROW = "[...document.querySelectorAll('[role=treeitem]')].find(e => e.offsetParent && e.querySelector('.grow').textContent === {})"

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.asked: list[tuple[str, str]] = []
        (self.home / "bin").mkdir()

        def trash(path: Path) -> None:
            path.rename(self.home / "bin" / path.name)

        for name, does in {"trash": trash, "reveal": lambda path: self.asked.append(("reveal", path.name)), "browse": lambda path: self.asked.append(("browse", path.name)), "open_file": lambda path: self.asked.append(("open", path.name))}.items():
            patch = mock.patch.object(programs, name, side_effect=does)
            patch.start()
            self.addCleanup(patch.stop)

    async def right(self, name: str) -> None:
        row = self.ROW.format(json.dumps(name))
        await self.until(row)
        await self.js(f"{row}.dispatchEvent(new MouseEvent('contextmenu', {{ bubbles: true, cancelable: true, clientX: 700, clientY: 200 }}))")
        await self.until("document.querySelector('[role=menu]')")

    async def pick(self, name: str, label: str) -> None:
        await self.right(name)
        await self.menu(label)

    async def answer(self, text: str | None = None) -> None:
        await self.until("document.querySelector('dialog[open]')")
        if text is not None:
            await self.js(f"document.querySelector('#dialog-field').value = {json.dumps(text)}")
        await self.js("document.querySelector('dialog [type=submit]').click()")

    async def key(self, name: str, key: str) -> None:
        row = self.ROW.format(json.dumps(name))
        await self.until(row)
        await self.js(f"{row}.focus()")
        await self.browser.press(self.tab, key)

    async def begin(self) -> Path:
        root = self.shop()
        (root / "page.html").write_text("<p>x", encoding="utf-8")
        (root / "sum.xlsm").write_bytes(b"x")
        await self.size(1440)
        await self.open("1")
        await self.js("document.querySelector('.tooling [aria-label=Files]').click()")
        await self.until(self.ROW.format("'one.txt'"))
        return root

    async def test_the_menu_of_the_tree(self) -> None:
        root = await self.begin()
        await self.right("page.html")
        reveal = "Reveal in File Explorer" if os.name == "nt" else ("Reveal in Finder" if sys.platform == "darwin" else "Reveal in file manager")
        items = await self.js("[...document.querySelectorAll('[role=menu] button')].map(e => e.innerText.trim())")
        self.assertEqual(items, ["Open in browser", reveal, "Open in terminal", "Add to message", "Cut", "Copy", "Copy path", "Copy relative path", "Rename…", "Delete"])
        await self.menu("Open in browser")
        await self.pick("src", reveal)
        await self.pick("sum.xlsm", "Open in its own program")
        await self.until("document.querySelector('dialog[open]')?.innerText.includes('macros')")
        await self.answer()
        await self.until("!document.querySelector('dialog[open]')")
        for _ in range(100):
            if len(self.asked) == 3:
                break
            await asyncio.sleep(0.05)
        self.assertCountEqual(self.asked, [("browse", "page.html"), ("reveal", "src"), ("open", "sum.xlsm")])  # None waits for another.

        # New folder and file. The file opens.
        await self.pick("src", "New folder…")
        await self.answer("parts")
        await self.until(f"document.activeElement === {self.ROW.format(json.dumps('parts'))}")
        await self.pick("parts", "New file…")
        await self.answer("lamp.ts")
        await self.until(f"{self.TABS}.join() === 'lamp.ts'")
        self.assertTrue((root / "src/parts/lamp.ts").is_file())
        # The project's own folder has no row. Its menu is at the top.
        await self.js("[...document.querySelectorAll('.own button')].find(e => e.offsetParent && e.title === 'Show files').click()")
        await self.js("[...document.querySelectorAll('.tree [aria-haspopup]')].find(e => e.offsetParent).click()")
        await self.menu("New file…")
        await self.answer("page.html")
        await self.until("document.querySelector('.toast')?.innerText.includes('already exists')")
        self.assertEqual((root / "page.html").read_text(encoding="utf-8"), "<p>x")

    async def test_an_open_file_follows_its_new_name(self) -> None:
        root = await self.begin()
        await self.row("src")
        await self.row("export.ts")
        await self.until(f"{self.TABS}.join() === 'export.ts'")
        await self.js("[...document.querySelectorAll('.own button')].find(e => e.offsetParent && e.title === 'Show files').click()")
        await self.key("export.ts", "F2")
        await self.until("document.querySelector('dialog[open]')")
        self.assertEqual(await self.js("(e => e.value.slice(e.selectionStart, e.selectionEnd))(document.querySelector('#dialog-field'))"), "export")
        await self.answer("out.ts")
        await self.until(f"{self.TABS}.join() === 'out.ts'")
        self.assertTrue((root / "src/out.ts").is_file())
        # Its folder too, and back again.
        await self.js("[...document.querySelectorAll('.own button')].find(e => e.offsetParent && e.title === 'Show files').click()")
        await self.pick("src", "Rename…")
        await self.answer("lib")
        await self.until("[...document.querySelectorAll('.tab')].some(e => e.title.startsWith('lib/out.ts'))")
        await self.until("document.querySelector('.cm-content')?.innerText.includes('line 1')")
        await self.js("[...document.querySelectorAll('.toast')].find(e => e.innerText.includes('Renamed to lib')).querySelector('button').click()")
        await self.until("[...document.querySelectorAll('.tab')].some(e => e.title.startsWith('src/out.ts'))")
        self.assertTrue((root / "src/out.ts").is_file())
        # With text that isn't saved it stays where it is.
        await self.until("document.querySelector('.cm-content')?.innerText.includes('line 1')")
        await self.js("[...document.querySelectorAll('.cm-content')].find(e => e.offsetParent).focus()")
        await self.type("NEW ")
        await self.js("[...document.querySelectorAll('.own button')].find(e => e.offsetParent && e.title === 'Show files').click()")
        await self.pick("src", "Delete")
        await self.until("document.querySelector('.toast')?.innerText.includes('out.ts has changes')")
        self.assertTrue((root / "src/out.ts").is_file())

    async def test_cut_copy_paste_and_delete(self) -> None:
        root = await self.begin()
        await self.key("one.txt", "Control+c")
        await self.key("one.txt", "Control+v")
        await self.until(self.ROW.format("'one copy.txt'"))
        await self.pick("one copy.txt", "Cut")
        await self.until(f"{self.ROW.format(json.dumps('one copy.txt'))}.classList.contains('cut')")
        await self.pick("docs", "Paste")
        await self.until(f"document.activeElement === {self.ROW.format(json.dumps('one copy.txt'))}")
        self.assertTrue((root / "docs/one copy.txt").is_file() and not (root / "one copy.txt").exists())
        # Open a file, then delete its folder: its tab goes away with it, and the tree stays.
        await self.row("guide.md")
        await self.until(f"{self.TABS}.join() === 'guide.md'")
        await self.js("[...document.querySelectorAll('.own button')].find(e => e.offsetParent && e.title === 'Show files').click()")
        await self.key("docs", "Delete")
        await self.until("document.querySelector('dialog[open]')?.innerText.includes('everything in it')")
        self.assertTrue((root / "docs").exists())
        await self.answer()
        await self.until(f"{self.TABS}.join() === 'Files'")
        self.assertTrue((self.home / "bin/docs/guide.md").is_file() and not (root / "docs").exists())


# Only what is new here runs again, not the tests of the page itself.
for _name in dir(PageTests):
    if _name.startswith("test_"):
        setattr(ExplorerPageTests, _name, None)
del PageTests


if __name__ == "__main__":
    unittest.main()
