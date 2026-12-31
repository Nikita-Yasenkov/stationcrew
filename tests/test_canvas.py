"""Panes side by side, or floating on a canvas: dragged, resized, joined and kept, in a real browser."""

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


class PaneTests(PageTests):
    # What is in each pane, with * for the tab on top.
    PANES = "[...document.querySelectorAll('.pane')].filter(e => e.offsetParent).map(e => [...e.querySelectorAll('.tab')].map(b => b.childNodes[1].textContent + (b.ariaSelected === 'true' ? '*' : '')))"
    # The work side starts where the chat ends.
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

    async def back_from_window(self, name: str, left: int) -> None:
        """Closes the window that a tab was dragged out to, when so many panes are left here."""
        others = lambda: [page for space in self.browser.spaces.values() for page in space.pages if page is not self.tab and page.open]  # noqa: E731
        await self.wait_for(others, 10)
        await self.until(f"{self.PANES}.length === {left}")
        # Only a window that has loaded says that it closes.
        for _ in range(200):
            try:
                if await self.browser._evaluate(others()[-1], f"{self.PANES}.flat().includes({json.dumps(name + '*')})"):
                    break
            except browser.BrowserError:
                pass  # It is still loading.
            await asyncio.sleep(0.05)
        await self.browser.cdp.send("Page.close", {}, others()[-1].session)
        await self.until(f"{self.PANES}.length === {left + 1}", 12)

    async def let_go(self, at: tuple[float, float]) -> None:
        await self.browser.mouse(self.tab, "mouseReleased", *at, button="left", clickCount=1)
        await asyncio.sleep(0.1)  # Right after that, a press still counts as part of the dragging.

    async def pane_menu(self, name: str, label: str) -> None:
        await self.js(f"{self.pane_of(name, '.acts > :last-child')}.click()")
        await self.menu(label)

    async def arrange(self, label: str) -> None:
        """From the menu with ready-made arrangements, at the top right."""
        await self.js("[...document.querySelectorAll('.pane [aria-label=\"Arrange panes\"]')].find(e => e.offsetParent).click()")
        await self.menu(label)

    def saved(self) -> list[dict[str, Any]]:
        return views.load().get("1", {}).get("layout", {}).get("panes", [])

    async def reload(self) -> None:
        """The page again, in a browser that knows nothing."""
        await self.browser.navigate(self.tab, "about:blank")
        await self.browser.cdp.send("Storage.clearDataForOrigin", {"origin": self.address.rsplit("/", 1)[0], "storageTypes": "local_storage"}, self.tab.session)
        await self.browser.navigate(self.tab, f"{self.address}#/chat/1")


class TileTests(PaneTests):
    CREW = "document.querySelector('.tooling [aria-label=Crew]').click()"

    async def at(self, x: float, y: float) -> tuple[float, float]:
        """A place on the work side, in parts of it."""
        return await self.spot("document.querySelector('.work')", x, y)

    async def tiles(self) -> dict[str, list[float]]:
        """Where each pane is, in hundredths of the work side, by the tab on top. Fails when they leave a space or overlap."""
        found = await self.js("""(() => {
            const all = document.querySelector('.work').getBoundingClientRect();
            return [...document.querySelectorAll('.pane')].map(e => { const b = e.getBoundingClientRect(); return [e.querySelector('.tab[aria-selected=true]').childNodes[1].textContent, (b.left - all.left) / all.width, (b.top - all.top) / all.height, b.width / all.width, b.height / all.height]; });
        })()""")
        self.assertAlmostEqual(sum(w * h for _, _, _, w, h in found), 1, delta=0.002)
        for n, (_, x, y, w, h) in enumerate(found):
            for _, x2, y2, w2, h2 in found[:n]:
                self.assertFalse(min(x + w, x2 + w2) - max(x, x2) > 0.001 and min(y + h, y2 + h2) - max(y, y2) > 0.001, found)
        return {name: [round(value * 100) for value in place] for name, *place in found}

    async def test_the_tiles_always_cover_everything(self) -> None:
        # Many changes one after another, without the page around it. The numbers only look random, so it is the same every time.
        await self.js("""(async () => {
            const { FULL, tiled, covers, put, leaveOut, moveBeside, placeNow, comeBack, lines, limits, moveLine } = await import('/static/app/tiles.js');
            const sides = ['left', 'right', 'above', 'below'], places = panes => panes.map(p => p.tile);
            let seed = 7, steps = 0;
            const any = n => { seed = (seed * 1103515245 + 12345) % 2147483648; return Math.floor(seed / 2147483648 * n); };
            for (let run = 0; run < 400; run++) {
                let panes = tiled([{ tabs: ['0'], on: 0 }]);
                for (let step = 1; step <= 20; step++) {
                    const i = any(panes.length), before = JSON.stringify(panes), kind = panes.length < 2 ? 0 : any(4);
                    if (kind === 0 && panes.length < 9) { const made = { tabs: [`${step}`], on: 0, tile: {} }; put(places(panes), made.tile, any(4) ? panes[i].tile : null, sides[any(4)]); panes.push(made); }
                    else if (kind === 1) { const k = any(panes.length); if (k !== i) moveBeside(panes, panes[i], any(4) ? panes[k] : null, sides[any(4)]); }
                    else if (kind === 2) {
                        const gone = panes[i], was = placeNow(panes, gone), left = leaveOut(panes, p => p === gone || p.tabs[0] === gone.tabs[0]);
                        if (!covers(places(left))) return `closed ${i}: ${before}`;
                        if (any(2)) { const made = { tabs: gone.tabs, on: 0 }; comeBack(left, made, was); left.splice(i, 0, made); if (JSON.stringify(places(left)) !== JSON.stringify(places(panes))) return `not back ${i}: ${before}`; }
                        panes = left;
                    } else { const all = lines(places(panes), !!any(2)), line = all[any(all.length)]; if (line) { const [low, high] = limits(places(panes), line, 300); moveLine(places(panes), line, low + any(high - low + 1)).forEach((tile, j) => { panes[j].tile = tile; }); } }
                    if (!covers(places(panes))) return `${kind} ${i}: ${before} -> ${JSON.stringify(panes)}`;
                    steps += 1;
                }
            }
            return steps;
        })().then(got => { window.tried = got; }, error => { window.tried = String(error); })""")
        await self.until("window.tried", 30)
        self.assertEqual(await self.js("window.tried"), 8000)

    async def test_dragging_tabs_into_a_grid(self) -> None:
        await self.begin("one.txt", "guide.md", "export.ts")
        self.assertEqual((await self.js(self.FORM), await self.js(f"{self.pane_of('one.txt', '.mover')}.offsetParent")), ("tiled", None))
        to = await self.at(0.9, 0.5)
        await self.drag(await self.spot(self.tab_of("export.ts")), to, let_go=False)
        # The outline is where it will be.
        self.assertIn("Let go to put it here", await self.js("document.querySelector('.ghost').innerText"))
        outline = await self.js("(b => ({x: b.left, y: b.top, w: b.width, h: b.height}))(document.querySelector('.landing').getBoundingClientRect())")
        await self.let_go(to)
        self.assertEqual(await self.box("export.ts"), outline)
        self.assertEqual(await self.tiles(), {"guide.md": [0, 0, 50, 100], "export.ts": [50, 0, 50, 100]})
        await self.drag(await self.spot(self.tab_of("guide.md")), await self.at(0.25, 0.9))
        await self.js(self.CREW)
        await self.drag(await self.spot(self.tab_of("Crew")), await self.at(0.75, 0.9))
        two = {"one.txt": [0, 0, 50, 50], "export.ts": [50, 0, 50, 50], "guide.md": [0, 50, 50, 50], "Crew": [50, 50, 50, 50]}
        self.assertEqual(await self.tiles(), two)
        # The same after a restart.
        await self.wait_for(lambda: len(self.saved()) == 4 and all(pane.get("tile") for pane in self.saved()))
        await self.reload()
        await self.until(f"{self.PANES}.length === 4")
        self.assertEqual(await self.tiles(), two)
        # At the edge of the work side it gets the whole side, and halves become thirds. Then that column is split: 3 x 2.
        await self.js("document.querySelector('.tooling [aria-label=Flow]').click()")
        await self.drag(await self.spot(self.tab_of("Flow")), await self.at(0.99, 0.3))
        self.assertEqual((await self.tiles())["Flow"], [67, 0, 33, 100])
        await self.js("document.querySelector('.tooling [aria-label=Browser]').click()")
        await self.until(f"{self.PANES}.flat().includes('Browser*')")
        await self.painted()  # A new tab scrolls into view when the page draws.
        await self.drag(await self.spot(self.tab_of("Browser")), await self.at(0.83, 0.9))
        self.assertEqual(sorted((await self.tiles()).values()), [[0, 0, 33, 50], [0, 50, 33, 50], [33, 0, 33, 50], [33, 50, 33, 50], [67, 0, 33, 50], [67, 50, 33, 50]])

    async def test_ready_made_arrangements(self) -> None:
        await self.begin("one.txt", "guide.md")
        await self.js("[...document.querySelectorAll('[aria-label=\"Arrange panes\"]')].find(e => e.offsetParent).click()")
        self.assertEqual(await self.js("[...document.querySelectorAll('[role=menu] button')].map(e => [e.innerText.trim(), e.disabled])"), [
            ["Side by side", False], ["One above the other", False], ["Three side by side (needs 3 tabs)", True], ["2 × 2 (needs 3 tabs)", True], ["3 × 2 (needs 4 tabs)", True], ["Let panes float", False]])
        await self.menu("Side by side")
        self.assertEqual(await self.tiles(), {"one.txt": [0, 0, 50, 100], "guide.md": [50, 0, 50, 100]})
        await self.arrange("One above the other")
        self.assertEqual(await self.tiles(), {"one.txt": [0, 0, 100, 50], "guide.md": [0, 50, 100, 50]})
        await self.js(self.CREW)
        # Three in a grid of four: the last one is as wide as both. Five in a grid of six work the same way.
        await self.arrange("2 × 2")
        self.assertEqual(sorted((await self.tiles()).values()), [[0, 0, 50, 50], [0, 50, 100, 50], [50, 0, 50, 50]])
        await self.arrange("Side by side")
        self.assertEqual([len(pane) for pane in await self.js(self.PANES)], [1, 2])
        await self.tiles()
        # One tab of a pane, from its menu.
        name = next(tab.strip("*") for pane in await self.js(self.PANES) if len(pane) == 2 for tab in pane if tab.endswith("*"))
        await self.pane_menu(name, "Move tab to a pane on the right")
        self.assertEqual(sorted((await self.tiles()).values()), [[0, 0, 33, 100], [33, 0, 33, 100], [67, 0, 33, 100]])
        await self.pane_menu(name, "Join panes")
        self.assertEqual(list((await self.tiles()).values()), [[0, 0, 100, 100]])

    async def test_moving_whole_panes(self) -> None:
        await self.begin("one.txt", "guide.md", "export.ts")
        await self.arrange("Three side by side")
        # In the middle of another one they trade places, near a side it goes beside it, and Escape gives up.
        mover = self.pane_of("one.txt", ".mover")
        await self.drag(await self.spot(mover), await self.at(0.83, 0.5), let_go=False)
        self.assertIn("swap the two panes", await self.js("document.querySelector('.ghost').innerText"))
        await self.browser.press(self.tab, "Escape")
        await self.let_go(await self.at(0.83, 0.5))
        self.assertEqual((await self.tiles())["one.txt"], [0, 0, 33, 100])
        await self.drag(await self.spot(mover), await self.at(0.83, 0.5))
        self.assertEqual(await self.tiles(), {"export.ts": [0, 0, 33, 100], "guide.md": [33, 0, 33, 100], "one.txt": [67, 0, 33, 100]})
        await self.drag(await self.spot(mover), await self.at(0.5, 0.95))
        self.assertEqual(await self.tiles(), {"export.ts": [0, 0, 50, 100], "guide.md": [50, 0, 50, 50], "one.txt": [50, 50, 50, 50]})
        # The keyboard does the same: to the neighbour's place, or to the whole side when there is none.
        await self.js(f"{mover}.focus()")
        await self.browser.press(self.tab, "ArrowUp")
        self.assertEqual((await self.tiles())["one.txt"], [50, 0, 50, 50])
        await self.browser.press(self.tab, "ArrowUp")
        self.assertEqual((await self.tiles())["one.txt"], [0, 0, 100, 50])
        self.assertTrue(await self.js(f"document.activeElement === {mover}"))
        before = await self.box("one.txt")
        await self.browser.press(self.tab, "Shift+ArrowDown")
        self.assertAlmostEqual((await self.box("one.txt"))["h"], before["h"] + 20, delta=0.2)
        # On the tabs of another one, all of its tabs go there.
        await self.drag(await self.spot(mover), await self.spot(self.tab_of("guide.md"), 0.9))
        self.assertEqual(sorted(len(pane) for pane in await self.js(self.PANES)), [1, 2])
        await self.tiles()

    async def test_the_lines_between_them(self) -> None:
        await self.begin("one.txt", "guide.md", "export.ts")
        await self.js(self.CREW)
        await self.arrange("2 × 2")
        left, top, width, height = await self.js(self.WORK)
        grid = await self.tiles()
        a, b, c, d = grid
        self.assertEqual(await self.js("document.querySelectorAll('.seam').length"), 2)
        # A line that goes all the way through moves as one, and Escape gives up.
        middle = await self.at(0.5, 0.25)
        await self.drag(middle, (middle[0] + 100, middle[1]), let_go=False)
        self.assertNotEqual(await self.tiles(), grid)
        await self.browser.press(self.tab, "Escape")
        await self.let_go(middle)
        self.assertEqual(await self.tiles(), grid)
        await self.drag(middle, (middle[0] + 100, middle[1]))
        wide = round(50 + 10000 / width)
        self.assertEqual({key: place[2] for key, place in (await self.tiles()).items()}, {key: wide if place[0] == 0 else 100 - wide for key, place in grid.items()})
        # Close to the middle it goes exactly there. No pane gets too small to use.
        await self.drag((middle[0] + 100, middle[1]), (middle[0] + 5, middle[1]))
        self.assertEqual(await self.tiles(), grid)
        await self.drag(middle, (left + width + 200, middle[1]))
        self.assertAlmostEqual(min([(await self.box(name))["w"] for name in grid]), 160, delta=1)
        await self.drag((left + width - 160, middle[1]), middle)
        self.assertEqual(await self.tiles(), grid)
        # With Shift only this part of the line moves.
        await self.browser.mouse(self.tab, "mousePressed", *middle, button="left", buttons=1, clickCount=1, modifiers=8)
        for step in (30, 100):
            await self.browser.mouse(self.tab, "mouseMoved", middle[0] + step, middle[1], button="left", buttons=1, modifiers=8)
        await self.let_go((middle[0] + 100, middle[1]))
        self.assertEqual(sorted(place[2] for place in (await self.tiles()).values()), sorted([wide, 100 - wide, 50, 50]))
        # The keyboard, and what a screen reader hears.
        await self.js("[...document.querySelectorAll('.seam')].find(e => e.ariaOrientation === 'horizontal').focus()")
        await self.browser.press(self.tab, "ArrowDown")
        self.assertEqual(await self.js("[document.activeElement.className, document.activeElement.ariaValueNow]"), ["seam", str(round(50 + 2000 / height))])
        await self.tiles()

    async def test_tools_and_windows_keep_their_place(self) -> None:
        await self.begin("one.txt", "guide.md")
        await self.js(self.CREW)
        await self.arrange("Three side by side")
        await self.drag(await self.at(1 / 3, 0.5), await self.at(0.45, 0.5))
        place = await self.tiles()
        await self.js(self.CREW)
        self.assertEqual(len(await self.tiles()), 2)
        await self.js(self.CREW)
        self.assertEqual(await self.tiles(), place)
        # Out to a window of its own, and back to the same place.
        x, _ = start = await self.spot(self.tab_of("Crew"))
        await self.drag(start, (x, -30))
        await self.back_from_window("Crew", 2)
        self.assertEqual(await self.tiles(), place)

    async def test_what_floated_before_is_side_by_side_now(self) -> None:
        # Until floating became a choice, dragging a tab made every pane float.
        boxes = {"file:one.txt": (400, 20), "file:docs/guide.md": (8, 30), "crew": (30, 420)}
        self.shop()
        views.save("1", layout={"wide": False, "panes": [{"tabs": [tab], "on": 0, "box": {"x": x, "y": y, "w": 350, "h": 300, "z": n + 1}} for n, (tab, (x, y)) in enumerate(boxes.items())]})
        await self.size(1440)
        await self.reload()
        await self.until(f"{self.PANES}.length === 3")
        self.assertEqual((await self.js(self.FORM), await self.tiles()), ("tiled", {"one.txt": [50, 0, 50, 50], "guide.md": [0, 0, 50, 50], "Crew": [0, 50, 100, 50]}))


class CanvasTests(PaneTests):
    """The panes only float when the user asks for it."""

    async def float(self, *names: str) -> None:
        await self.begin(*names)
        await self.arrange("Let panes float")
        self.assertEqual(await self.js(self.FORM), "free")

    async def test_a_tab_goes_where_it_is_let_go(self) -> None:
        await self.float("one.txt", "guide.md")
        self.assertEqual(await self.js(self.PANES), [["one.txt", "guide.md*"]])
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
        # It is under the pointer and on the screen.
        self.assertTrue(guide["x"] < to[0] < guide["x"] + guide["w"] and guide["y"] < to[1] < guide["y"] + 38)
        self.assertLessEqual((guide["x"] + guide["w"], guide["y"] + guide["h"]), (left + width, top + height))
        self.assertTrue(await self.js("(e => e.scrollWidth === e.clientWidth && e.scrollHeight === e.clientHeight)(document.querySelector('.work'))"))
        # The same after a restart, in a browser that knows nothing.
        await self.wait_for(lambda: len(self.saved()) == 2 and all(pane.get("box") for pane in self.saved()))
        await self.reload()
        await self.until(f"{self.PANES}.length === 2")
        self.assertEqual((await self.box("guide.md"), await self.box("one.txt")), (guide, one))
        # Side by side again, which can be undone.
        await self.pane_menu("one.txt", "Stop floating")
        self.assertEqual(await self.js(self.FORM), "tiled")
        self.assertEqual((await self.box("one.txt"))["w"] + (await self.box("guide.md"))["w"], width)
        await self.js("[...document.querySelectorAll('.toast button')].find(e => e.innerText === 'Undo').click()")
        self.assertEqual((await self.box("guide.md"), await self.box("one.txt")), (guide, one))

    async def test_moving_and_resizing(self) -> None:
        await self.float("one.txt", "guide.md")
        left, top, width, height = await self.js(self.WORK)
        # Escape gives up, and the pane is where it was.
        mover = self.pane_of("guide.md", ".mover")
        start, first = await self.spot(mover), await self.box("guide.md")
        self.assertLess(first["w"], width * 0.7)
        await self.drag(start, (start[0] + 90, start[1] + 70), let_go=False)
        self.assertNotEqual(await self.box("guide.md"), first)
        await self.browser.press(self.tab, "Escape")
        await self.let_go(start)
        self.assertEqual(await self.box("guide.md"), first)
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
        await self.float("one.txt", "guide.md", "export.ts")
        # They don't all fit here, and the newest comes into view one frame later. So wait for that, and then show the first.
        await self.painted()
        await self.js("document.querySelector('.pane [role=tablist]').scrollLeft = 0")
        # Another order among its own tabs.
        await self.drag(await self.spot(self.tab_of("export.ts")), await self.spot(self.tab_of("one.txt"), 0.1))
        self.assertEqual((await self.js(self.PANES), await self.js(self.FORM)), ([["export.ts*", "one.txt", "guide.md"]], "free"))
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
        self.assertEqual((await self.js(self.PANES), await self.js(self.FORM)), ([["export.ts", "one.txt", "guide.md*"]], "free"))

    async def test_tools_and_windows_keep_their_place(self) -> None:
        await self.begin("one.txt")
        crew = "document.querySelector('.tooling [aria-label=Crew]').click()"
        await self.js(crew)
        await self.arrange("Let panes float")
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
        await self.back_from_window("Crew", 1)
        self.assertEqual(await self.box("Crew"), place)

    async def test_opened_while_the_canvas_is_hidden(self) -> None:
        await self.float("one.txt", "guide.md")
        await self.drag(await self.spot(self.pane_of("one.txt", ".mover")), await self.spot("document.querySelector('.work')", 0.05, 0.3))
        await self.manage("Settings")
        self.assertFalse(await self.js("!!document.querySelector('.work[data-form]').offsetParent"))
        await self.js("document.querySelector('.tooling [aria-label=Crew]').click()")
        await self.until(f"{self.PANES}.flat().includes('Crew*')")
        crew = await self.box("Crew")
        self.assertTrue(crew["w"] >= 280 and crew["h"] >= 160, crew)
        await self.wait_for(lambda: any("crew" in pane["tabs"] for pane in self.saved()))  # The server took it.
        # A frame in a pane keeps its presses to itself. The pane still comes to the front.
        await self.js(f"(() => {{ const f = document.createElement('iframe'); f.srcdoc = '<p>Text'; f.style.flex = 1; [...{self.pane_of('one.txt', '.panel')}.children].find(e => !e.hidden).prepend(f); }})()")
        await self.js("document.querySelector('.tooling [aria-label=Crew]').focus()")
        z = f"Number({self.tab_of('one.txt')}.closest('.pane').style.zIndex)"
        await self.pane_menu("Crew", "Move tab to its own pane") if len(await self.js(self.PANES)) == 1 else await self.js(f"{self.tab_of('Crew')}.focus()")
        before = await self.js(z)
        await self.browser.click(self.tab, *await self.spot("document.querySelector('.panel iframe')", 0.05, 0.2))
        await self.until(f"{z} > {before}")

    async def test_three_on_a_phone(self) -> None:
        await self.float("one.txt", "guide.md", "export.ts")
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
        # Side by side, all three share the space.
        await self.pane_menu("one.txt", "Stop floating")
        self.assertEqual(await self.js(self.FORM), "tiled")
        boxes = [await self.box(name) for name in ("export.ts", "one.txt", "guide.md")]
        self.assertAlmostEqual(sum(box["w"] * box["h"] for box in boxes), width * height, delta=5)
        # Those that are side by side are below each other on a phone too.
        await self.size(390)
        await self.until(f"{self.FORM} === 'column'")
        self.assertEqual(await self.js("[...document.querySelectorAll('.pane')].map(e => document.querySelector('.work').clientWidth - e.offsetWidth)"), [0, 0, 0])
        self.assertEqual(await self.js("[...document.querySelectorAll('.mover, .size, .seam')].filter(e => e.offsetParent).length"), 0)


# Only what is new here runs again, not the tests of the page itself.
for _name in dir(PageTests):
    if _name.startswith("test_"):
        setattr(PaneTests, _name, None)
del PageTests, PaneTests


if __name__ == "__main__":
    unittest.main()
