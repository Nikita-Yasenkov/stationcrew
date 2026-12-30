"""Panes on the canvas: dragged, resized, joined and kept, in a real browser."""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from stationcrew import browser, views  # noqa: E402
from test_workspace import PageTests  # noqa: E402


class CanvasTests(PageTests):
    # What is in each pane, with * for the tab on top.
    PANES = "[...document.querySelectorAll('.pane')].filter(e => e.offsetParent).map(e => [...e.querySelectorAll('.tab')].map(b => b.childNodes[1].textContent + (b.ariaSelected === 'true' ? '*' : '')))"
    # The canvas starts where the chat ends.
    WORK = "(b => [b.left, b.top, b.width, b.height])(document.querySelector('.work').getBoundingClientRect())"
    FORM = "document.querySelector('.work').dataset.form"

    async def begin(self, *names: str) -> None:
        self.shop()
        await self.size(1440)
        await self.open("1")
        for name in names:
            await self.browser.press(self.tab, "Control+k")
            await self.until("document.querySelector('.pal input')")
            await self.type(name)
            row = f"[...document.querySelectorAll('.pal [role=option]')].find(e => e.innerText.includes({json.dumps(name)}) && e.querySelector('[href$=file-code]'))"
            await self.until(row)
            await self.js(f"{row}.click()")
            await self.until(f"{self.PANES}.flat().includes({json.dumps(name + '*')})")

    async def box(self, name: str) -> dict[str, int]:
        """Where the pane with this tab is on the screen."""
        return await self.js(f"(b => ({{x: b.left, y: b.top, w: b.width, h: b.height}}))([...document.querySelectorAll('.tab')].find(e => e.innerText.includes({json.dumps(name)})).closest('.pane').getBoundingClientRect())")

    async def spot(self, code: str, x: float = 0.5, y: float = 0.5) -> tuple[float, float]:
        return tuple(await self.js(f"(b => [b.left + b.width * {x}, b.top + b.height * {y}])(({code}).getBoundingClientRect())"))

    def tab_of(self, name: str) -> str:
        return f"[...document.querySelectorAll('.tab')].find(e => e.innerText.includes({json.dumps(name)}))"

    def pane_of(self, name: str, part: str) -> str:
        return f"{self.tab_of(name)}.closest('.pane').querySelector({json.dumps(part)})"

    async def drag(self, start: tuple[float, float], to: tuple[float, float], let_go: bool = True) -> None:
        await self.browser.mouse(self.tab, "mousePressed", *start, button="left", buttons=1, clickCount=1)
        for part in (0.3, 0.6, 1):
            await self.browser.mouse(self.tab, "mouseMoved", *(a + (b - a) * part for a, b in zip(start, to)), button="left", buttons=1)
        if let_go:
            await self.let_go(to)

    async def let_go(self, at: tuple[float, float]) -> None:
        await self.browser.mouse(self.tab, "mouseReleased", *at, button="left", clickCount=1)
        await asyncio.sleep(0.1)  # Right after that, a press still counts as part of the dragging.

    async def pane_menu(self, name: str, label: str) -> None:
        await self.js(f"{self.pane_of(name, '.acts > [aria-haspopup=menu]')}.click()")
        await self.menu(label)

    def saved(self) -> list[dict[str, Any]]:
        return views.load().get("1", {}).get("layout", {}).get("panes", [])

    async def test_a_tab_goes_where_it_is_let_go(self) -> None:
        await self.begin("one.txt", "guide.md")
        self.assertEqual((await self.js(self.PANES), await self.js(self.FORM)), ([["one.txt", "guide.md*"]], "stack"))
        left, top, width, height = await self.js(self.WORK)
        to = (left + width * 0.6, top + height * 0.5)
        await self.drag(await self.spot(self.tab_of("guide.md")), to, let_go=False)
        # The outline shows the place before.
        self.assertIn("Let go to put it here", await self.js("document.querySelector('.ghost').innerText"))
        outline = await self.js("(b => [b.left, b.top, b.width, b.height])(document.querySelector('.landing').getBoundingClientRect())")
        await self.let_go(to)
        self.assertEqual((await self.js(self.PANES), await self.js(self.FORM)), ([["one.txt*"], ["guide.md*"]], "free"))
        guide, one = await self.box("guide.md"), await self.box("one.txt")
        self.assertEqual([guide[key] for key in "xywh"], outline)
        # It is under the pointer and on the screen, and the pane that filled everything made room.
        self.assertTrue(guide["x"] < to[0] < guide["x"] + guide["w"] and guide["y"] < to[1] < guide["y"] + 38)
        self.assertLessEqual((guide["x"] + guide["w"], guide["y"] + guide["h"]), (left + width, top + height))
        self.assertLessEqual(one["x"] + one["w"], guide["x"])
        self.assertTrue(await self.js("(e => e.scrollWidth === e.clientWidth && e.scrollHeight === e.clientHeight)(document.querySelector('.work'))"))
        # The same after a restart, in a browser that knows nothing.
        await self.wait_for(lambda: len(self.saved()) == 2 and all(pane.get("box") for pane in self.saved()))
        await self.browser.navigate(self.tab, "about:blank")
        await self.browser.cdp.send("Storage.clearDataForOrigin", {"origin": self.address.rsplit("/", 1)[0], "storageTypes": "local_storage"}, self.tab.session)
        await self.browser.navigate(self.tab, f"{self.address}#/chat/1")
        await self.until(f"{self.PANES}.length === 2")
        self.assertEqual((await self.box("guide.md"), await self.box("one.txt")), (guide, one))
        # Tidying up fills the space again, and can be undone.
        await self.pane_menu("one.txt", "Tidy up")
        self.assertEqual(await self.js(self.FORM), "stack")
        self.assertEqual((await self.box("one.txt"))["w"], width)
        await self.js("[...document.querySelectorAll('.toast button')].find(e => e.innerText === 'Undo').click()")
        self.assertEqual((await self.box("guide.md"), await self.box("one.txt")), (guide, one))

    async def test_moving_and_resizing(self) -> None:
        await self.begin("one.txt", "guide.md")
        left, top, width, height = await self.js(self.WORK)
        # Escape gives up, and the pane fills everything as before.
        mover = self.pane_of("guide.md", ".mover")
        start = await self.spot(mover)
        await self.drag(start, (start[0] + 90, start[1] + 70), let_go=False)
        self.assertEqual(await self.js(self.FORM), "free")
        await self.browser.press(self.tab, "Escape")
        await self.let_go(start)
        self.assertEqual((await self.js(self.FORM), (await self.box("guide.md"))["w"]), ("stack", width))
        # A pane that filled everything gets smaller, and stays under the pointer.
        await self.drag(start, (start[0] + 90, start[1] + 70), let_go=False)
        at = await self.box("guide.md")
        self.assertLess(at["w"], width * 0.7)
        # The page keeps looking for news meanwhile. The pane stays where it is held.
        await asyncio.sleep(2)
        self.assertEqual(await self.box("guide.md"), at)
        await self.let_go((start[0] + 90, start[1] + 70))
        self.assertEqual(await self.box("guide.md"), at)
        # The lower right corner.
        corner = (at["x"] + at["w"] - 1, at["y"] + at["h"] - 1)
        await self.drag(corner, (corner[0] - 100, corner[1] - 60))
        now = await self.box("guide.md")
        self.assertEqual((now["x"], now["y"], now["w"], now["h"]), (at["x"], at["y"], at["w"] - 100, at["h"] - 60))
        # The empty part of the bar moves it as well. Close to the edge, it goes exactly there.
        gap = await self.js(f"({self.pane_of('guide.md', '.tabl')}.getBoundingClientRect().right + {self.pane_of('guide.md', '.acts')}.getBoundingClientRect().left) / 2")
        bar = (gap, now["y"] + 19)
        await self.drag(bar, (bar[0] + left + width - 8 - now["x"] - now["w"] - 5, bar[1]))
        self.assertEqual(await self.js(self.PANES), [["one.txt", "guide.md*"]])
        moved = await self.box("guide.md")
        self.assertEqual((moved["x"] + moved["w"], moved["y"]), (left + width - 8, now["y"]))
        # The keyboard does both.
        await self.js(f"{mover}.focus()")
        for key in ("ArrowLeft", "ArrowDown", "Shift+ArrowRight", "Shift+ArrowUp"):
            await self.browser.press(self.tab, key)
        keyed = await self.box("guide.md")
        self.assertEqual([keyed[key] for key in "xywh"], [moved["x"] - 20, moved["y"] + 20, moved["w"] + 20, moved["h"] - 20])
        self.assertTrue(await self.js(f"document.activeElement === {mover}"))
        # Past the edge, the canvas gets larger. It never loses a pane on the left or above.
        for _ in range(8):
            await self.browser.press(self.tab, "ArrowRight")
        self.assertTrue(await self.js("(e => e.scrollWidth > e.clientWidth && e.scrollLeft > 0)(document.querySelector('.work'))"))
        # On the way back it stays under the pointer, also where the canvas isn't needed any more, and nothing jumps when it is let go.
        x, y = await self.spot(mover)
        await self.drag((x, y), (x - 200, y), let_go=False)
        held = await self.spot(mover)
        self.assertAlmostEqual(held[0], x - 200, delta=9)
        await self.let_go((x - 200, y))
        self.assertEqual(await self.spot(mover), held)
        await self.drag(held, (left - 200, top - 40))
        self.assertEqual(await self.js("(e => [e.offsetLeft, e.offsetTop])(document.querySelector('.pane'))"), [8, 8])
        try:
            await self.wait_for(lambda: [self.saved()[0]["box"][key] for key in "xy"] == [8, 8])
        except AssertionError:
            self.fail(f"saved: {self.saved()}")

    async def test_joining_ordering_and_what_is_in_front(self) -> None:
        await self.begin("one.txt", "guide.md", "export.ts")
        # Another order among its own tabs.
        await self.drag(await self.spot(self.tab_of("export.ts")), await self.spot(self.tab_of("one.txt"), 0.1))
        self.assertEqual((await self.js(self.PANES), await self.js(self.FORM)), ([["export.ts*", "one.txt", "guide.md"]], "stack"))
        left, top, width, height = await self.js(self.WORK)
        await self.drag(await self.spot(self.tab_of("one.txt")), (left + width * 0.55, top + height * 0.2))
        await self.drag(await self.spot(self.tab_of("guide.md")), (left + width * 0.5, top + height * 0.5))
        self.assertEqual(await self.js(self.PANES), [["export.ts*"], ["one.txt*"], ["guide.md*"]])
        # The last one put down is in front, until another one is pressed.
        shown = "document.elementFromPoint({}, {}).closest('.pane').innerText.includes({})".format
        guide, one = await self.box("guide.md"), await self.box("one.txt")
        x, y = max(guide["x"], one["x"]) + 60, guide["y"] + 60
        self.assertTrue(y < one["y"] + one["h"], "they overlap")
        self.assertTrue(await self.js(shown(x, y, "'guide.md'")))
        await self.browser.click(self.tab, one["x"] + 200, one["y"] + 60)
        self.assertTrue(await self.js(shown(x, y, "'one.txt'")))
        await self.browser.click(self.tab, guide["x"] + 60, guide["y"] + guide["h"] - 30)
        self.assertTrue(await self.js(shown(x, y, "'guide.md'")))
        # Into the tabs of another pane. The empty pane is gone, and the others stay.
        await self.drag(await self.spot(self.tab_of("guide.md")), await self.spot(self.tab_of("one.txt"), 0.9), let_go=False)
        self.assertIn("add it to these tabs", await self.js("document.querySelector('.ghost').innerText"))
        self.assertTrue(await self.js(f"!{self.pane_of('one.txt', '.slot')}.hidden && document.querySelector('.landing').hidden"))
        await self.let_go(await self.spot(self.tab_of("one.txt"), 0.9))
        self.assertEqual((await self.js(self.PANES), await self.box("one.txt")), ([["export.ts*"], ["one.txt", "guide.md*"]], one))
        # The menu does it without a mouse, to where there is room.
        await self.pane_menu("one.txt", "Move tab to its own pane")
        self.assertEqual(await self.js(self.PANES), [["export.ts*"], ["one.txt*"], ["guide.md*"]])
        await self.pane_menu("one.txt", "Join panes")
        self.assertEqual((await self.js(self.PANES), await self.js(self.FORM)), ([["export.ts", "one.txt", "guide.md*"]], "stack"))

    async def test_tools_and_windows_keep_their_place(self) -> None:
        await self.begin("one.txt")
        crew = "document.querySelector('.tooling [aria-label=Crew]').click()"
        await self.js(crew)
        left, top, width, height = await self.js(self.WORK)
        await self.drag(await self.spot(self.tab_of("Crew")), (left + width * 0.6, top + height * 0.45))
        place = await self.box("Crew")
        await self.js(crew)
        self.assertEqual(await self.js(self.PANES), [["one.txt*"]])
        await self.js(crew)
        self.assertEqual((await self.js(self.PANES), await self.box("Crew")), ([["one.txt*"], ["Crew*"]], place))
        # A file joins the files. Something new gets a pane where there is room, or joins the one in front.
        await self.js("document.querySelector('.tooling [aria-label=Flow]').click()")
        self.assertIn("Flow*", sum(await self.js(self.PANES), []))
        await self.js("document.querySelector('.tooling [aria-label=Flow]').click()")
        # Out to a window of its own, and back to the same place.
        x, _ = start = await self.spot(self.tab_of("Crew"))
        await self.drag(start, (x, -30))
        others = lambda: [page for space in self.browser.spaces.values() for page in space.pages if page is not self.tab and page.open]  # noqa: E731
        await self.wait_for(others, 10)
        await self.until(f"{self.PANES}.length === 1")
        # Only a window that has loaded says that it closes.
        for _ in range(200):
            try:
                if await self.browser._evaluate(others()[-1], f"{self.PANES}.flat().includes('Crew*')"):
                    break
            except browser.BrowserError:
                pass  # It is still loading.
            await asyncio.sleep(0.05)
        await self.browser.cdp.send("Page.close", {}, others()[-1].session)
        await self.until(f"{self.PANES}.length === 2", 12)
        self.assertEqual(await self.box("Crew"), place)

    async def test_opened_while_the_canvas_is_hidden(self) -> None:
        await self.begin("one.txt")
        await self.drag(await self.spot(self.pane_of("one.txt", ".mover")), await self.spot("document.querySelector('.work')", 0.05, 0.3))
        await self.manage("Settings")
        self.assertFalse(await self.js("!!document.querySelector('.work[data-form]').offsetParent"))
        await self.js("document.querySelector('.tooling [aria-label=Crew]').click()")
        await self.until(f"{self.PANES}.flat().includes('Crew*')")
        crew = await self.box("Crew")
        self.assertTrue(crew["w"] >= 280 and crew["h"] >= 160, crew)
        await self.wait_for(lambda: any("crew" in pane["tabs"] for pane in self.saved()))  # The server took it.
        # A frame in a pane keeps its presses to itself. The pane still comes to the front.
        await self.js(f"(() => {{ const f = document.createElement('iframe'); f.srcdoc = '<p>Text'; f.style.flex = 1; {self.pane_of('one.txt', '.panel')}.firstChild.prepend(f); }})()")
        await self.js("document.querySelector('.tooling [aria-label=Crew]').focus()")
        z = f"Number({self.tab_of('one.txt')}.closest('.pane').style.zIndex)"
        await self.pane_menu("Crew", "Move tab to its own pane") if len(await self.js(self.PANES)) == 1 else await self.js(f"{self.tab_of('Crew')}.focus()")
        before = await self.js(z)
        await self.browser.click(self.tab, *await self.spot("document.querySelector('.panel iframe')", 0.05, 0.2))
        await self.until(f"{z} > {before}")

    async def test_three_that_fill_and_a_phone(self) -> None:
        await self.begin("one.txt", "guide.md", "export.ts")
        left, top, width, height = await self.js(self.WORK)
        await self.drag(await self.spot(self.tab_of("one.txt")), (left + width * 0.55, top + height * 0.2))
        await self.drag(await self.spot(self.tab_of("guide.md")), (left + width * 0.5, top + height * 0.6))
        await self.wait_for(lambda: len(self.saved()) == 3)
        # On a phone there is no canvas: they are below each other, and nothing is too wide. The places are kept.
        await self.size(390)
        await self.until(f"{self.FORM} === 'column'")
        self.assertTrue(await self.js("document.documentElement.scrollWidth <= innerWidth"))
        self.assertEqual(await self.js("[...document.querySelectorAll('.pane')].map(e => document.querySelector('.work').clientWidth - e.offsetWidth)"), [0, 0, 0])
        self.assertEqual(await self.js("[...document.querySelectorAll('.mover, .size')].filter(e => e.offsetParent).map(e => e.className)"), [])
        await self.size(1440)
        await self.until(f"{self.FORM} === 'free'")
        # Tidied up, all three share the space.
        await self.pane_menu("one.txt", "Tidy up")
        self.assertEqual(await self.js(self.FORM), "tiled")
        boxes = [await self.box(name) for name in ("export.ts", "one.txt", "guide.md")]
        self.assertGreater(sum(box["w"] * box["h"] for box in boxes), width * height * 0.7)
        # A new arrangement can start from there. Only the one that is dragged leaves its place.
        await self.drag(await self.spot(self.pane_of("guide.md", ".mover")), (left + width * 0.6, top + height * 0.3))
        self.assertEqual(await self.js(self.FORM), "free")
        self.assertLess(abs((await self.box("export.ts"))["x"] - boxes[0]["x"]), 10)


# Only what is new here runs again, not the tests of the page itself.
for _name in dir(PageTests):
    if _name.startswith("test_"):
        setattr(CanvasTests, _name, None)
del PageTests


if __name__ == "__main__":
    unittest.main()
