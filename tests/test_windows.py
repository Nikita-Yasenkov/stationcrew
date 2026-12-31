"""Tabs and chats in windows of their own, in a real browser."""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from stationcrew import browser, chats, server, shifts, terminals, views  # noqa: E402
from test_workspace import PageTests  # noqa: E402


class WindowTests(PageTests):
    TABS = "[...document.querySelectorAll('.tab')].filter(e => e.offsetParent).map(e => e.childNodes[1].textContent)"
    TEXT = "document.querySelector('.cm-content')?.innerText"
    LIST = "Object.values(JSON.parse(localStorage.getItem('stationcrew.windows') || '{}'))"
    SCREEN = "[...document.querySelectorAll('.screen')].find(e => e.offsetParent)?.querySelector('.xterm-rows')?.innerText.replaceAll('\\xa0', ' ')"

    async def begin(self) -> Path:
        root = self.shop()
        await self.size(1440)
        await self.open("1")
        return root

    async def open_file(self, name: str) -> None:
        """Through the search, so that it gets a tab of its own."""
        await self.browser.press(self.tab, "Control+k")
        await self.until("document.querySelector('.pal input')")
        await self.type(name)
        await self.until(f"[...document.querySelectorAll('.pal [role=option]')].some(e => e.innerText.includes({json.dumps(name)}) && e.querySelector('[href$=file-code]'))")
        await self.js(f"[...document.querySelectorAll('.pal [role=option]')].find(e => e.innerText.includes({json.dumps(name)}) && e.querySelector('[href$=file-code]')).click()")
        await self.until(f"{self.TABS}.includes({json.dumps(name)})")

    async def press_on(self, code: str, page: browser.Page | None = None) -> None:
        """A real press, which lets a page open a window."""
        page = page or self.tab
        box = await self.browser._evaluate(page, f"(b => [b.left + b.width / 2, b.top + b.height / 2])({code}.getBoundingClientRect())")
        await self.browser.click(page, *box)

    async def pick(self, label: str, page: browser.Page | None = None) -> None:
        """An item in the menu of the pane on top."""
        page = page or self.tab
        await self.press_on("document.querySelector('.pane .acts > :last-child')", page)
        item = f"[...document.querySelectorAll('[role=menu] button')].find(e => e.innerText.trim() === {json.dumps(label)})"
        await self.see(page, item)
        await self.press_on(item, page)

    async def see(self, page: browser.Page, code: str, seconds: float = 10) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                if await self.browser._evaluate(page, f"!!({code})"):
                    return
            except browser.BrowserError:
                pass  # It is still loading.
            await asyncio.sleep(0.05)
        self.fail(f"never true: {code}\n{await self.browser._evaluate(page, 'location.href + document.body.innerText')}")

    def others(self) -> list[browser.Page]:
        return [page for space in self.browser.spaces.values() for page in space.pages if page is not self.tab and page.open]

    async def other(self, before: int = 0) -> browser.Page:
        await self.wait_for(lambda: len(self.others()) > before, 10)
        page = self.others()[-1]
        await self.see(page, "document.querySelector('.top .tb')")
        return page

    async def in_window(self, page: browser.Page, code: str) -> Any:
        return await self.browser._evaluate(page, code)

    async def shut(self, page: browser.Page) -> None:
        await self.browser.cdp.send("Page.close", {}, page.session)

    async def test_a_file_with_unsaved_text(self) -> None:
        root = await self.begin()
        for name in ("one.txt", "guide.md", "export.ts"):
            await self.open_file(name)
        await self.js("[...document.querySelectorAll('.tab')].find(e => e.innerText.includes('one.txt')).click()")
        await self.until(f"{self.TEXT}?.includes('One')")
        await self.js("document.querySelector('.cm-content').focus()")
        await self.browser.press(self.tab, "Control+Home")
        await self.type("Mine ")
        # Moved right after typing, before anything was sent.
        await self.pick("Open in its own window")
        page = await self.other()
        await self.see(page, f"{self.TEXT}?.includes('Mine One')")
        await self.until(f"{self.TABS}.length === 2")
        self.assertEqual(await self.js(self.TABS), ["guide.md", "export.ts"])
        self.assertEqual(await self.in_window(page, self.TABS), ["one.txt"])
        # Only the tab, with a name for the window that says what it is. The address has no token.
        await self.see(page, "document.title.startsWith('one.txt – CSV export')")
        self.assertEqual(await self.in_window(page, "[...document.querySelectorAll('.chats, .comp, .log')].filter(e => e.offsetParent).length"), 0)
        self.assertRegex(await self.in_window(page, "location.pathname + location.search + location.hash"), r"^/#/window/\w+$")
        # The chat is one press away, with a message box of the normal height, and so is the way back.
        chat = "document.querySelector('.top [aria-label=Chat]')"
        await self.in_window(page, f"{chat}.click()")
        await self.see(page, "document.querySelector('.comp textarea').offsetHeight > 18 && !document.querySelector('.work').offsetParent")
        await self.in_window(page, f"{chat}.click()")
        await self.see(page, "document.querySelector('.work').offsetParent && !document.querySelector('.comp').offsetParent")
        # The theme is the same everywhere at once.
        await self.js("localStorage.setItem('stationcrew.theme', '\"dark\"')")
        await self.see(page, "document.documentElement.dataset.theme === 'dark'")
        # Opening the file again from the main window shows no second one.
        await self.browser.press(self.tab, "Control+k")
        await self.until("document.querySelector('.pal input')")
        await self.type("one.txt")
        await self.until("document.querySelector('.pal [role=option] [href$=file-code]')")
        await self.press_on("document.querySelector('.pal [role=option] [href$=file-code]').closest('[role=option]')")
        await asyncio.sleep(1)
        self.assertEqual((await self.js(self.TABS), len(self.others())), (["guide.md", "export.ts"], 1))
        await self.in_window(page, "document.querySelector('.cm-content').focus()")
        await self.browser.press(page, "Control+Home")
        await self.browser.cdp.send("Input.insertText", {"text": "Still "}, page.session)
        await self.press_on("[...document.querySelectorAll('.top .tb')].at(-1)", page)
        await self.wait_for(lambda: not self.others())
        # Back between the others, with all of the text, and Ctrl+S still saves it.
        await self.until(f"{self.TEXT}?.includes('Still Mine One')")
        self.assertEqual(await self.js(self.TABS), ["one.txt", "guide.md", "export.ts"])
        self.assertEqual(await self.js(self.LIST), [])
        await self.js("document.querySelector('.cm-content').focus()")
        await self.browser.press(self.tab, "Control+s")
        await self.wait_for(lambda: (root / "one.txt").read_text(encoding="utf-8").startswith("Still Mine One"))
        await self.wait_for(lambda: [pane["tabs"] for pane in views.load()["1"]["layout"]["panes"]] == [["file:one.txt", "file:docs/guide.md", "file:src/export.ts"]])

    async def test_a_terminal_goes_on_in_its_window(self) -> None:
        await self.begin()
        await self.shell()
        await self.open_file("one.txt")
        await self.browser.press(self.tab, "Control+j")
        await self.until(f"{self.SCREEN}?.trim()", 20)
        await self.type("echo he''llo")
        await self.browser.press(self.tab, "Enter")
        await self.until(f"{self.SCREEN}.includes('hello')", 20)
        await self.press_on("document.querySelector('.pane ~ .pane .acts > :last-child')")
        await self.until("document.querySelector('[role=menu]')")
        await self.press_on("[...document.querySelectorAll('[role=menu] button')].find(e => e.innerText.trim() === 'Open in its own window')")
        page = await self.other()
        await self.see(page, f"{self.SCREEN}?.includes('hello')", 20)
        await self.until(f"{self.TABS}.length === 1 && !document.querySelector('.pane ~ .pane')")
        # One window at a time has it, and the shell is the same one.
        terminal = next(iter(server.app.state.terminals.all.values()))
        await self.wait_for(lambda: len(terminal.viewers) == 1)
        await self.press_on("document.querySelector('.screen')", page)
        await self.browser.cdp.send("Input.insertText", {"text": "echo in''side"}, page.session)
        await self.browser.press(page, "Enter")
        await self.see(page, f"{self.SCREEN}.includes('inside')")
        # The key for terminals goes to the window, and starts no second shell.
        await self.browser.press(self.tab, "Control+j")
        await asyncio.sleep(1)
        self.assertEqual((await self.js(self.TABS), len(server.app.state.terminals.all)), (["one.txt"], 1))
        # Closing the window the usual way gives the terminal back, in the lower pane, still running.
        await self.shut(page)
        await self.until(f"{self.SCREEN}?.includes('inside')")
        self.assertEqual(await self.js("[...document.querySelectorAll('.pane')].filter(e => e.offsetParent).length"), 2)
        self.assertEqual((terminal.code, len(server.app.state.terminals.all)), (None, 1))

    async def test_windows_open_again_after_a_restart(self) -> None:
        await self.begin()
        await self.open_file("one.txt")
        await self.pick("Open in its own window")
        page = await self.other()
        # The main window is reloaded: the other one stays, and nothing is asked.
        await self.browser.navigate(self.tab, "about:blank")
        await self.browser.navigate(self.tab, f"{self.address}#/chat/1")
        await self.until("document.querySelector('.top [aria-label=Windows]')?.offsetParent")
        await asyncio.sleep(2)
        self.assertTrue(await self.js("document.querySelector('.notice').hidden"))
        self.assertEqual(len(self.others()), 1)
        # Everything is closed, the main window first. The next time, one press opens it again.
        await self.browser.navigate(self.tab, "about:blank")
        await self.shut(page)
        await self.wait_for(lambda: not self.others())
        await self.browser.navigate(self.tab, f"{self.address}#/chat/1")
        await self.until("document.querySelector('.notice')?.innerText.includes('One window was open last time.')")
        await self.press_on("[...document.querySelectorAll('.notice .tb')].find(e => e.innerText === 'Open again')")
        page = await self.other()
        await self.see(page, f"{self.TABS}.includes('one.txt')")
        await self.until("document.querySelector('.notice').hidden")
        # Or the tabs come back here instead.
        await self.browser.navigate(self.tab, "about:blank")
        await self.shut(page)
        await self.wait_for(lambda: not self.others())
        await self.browser.navigate(self.tab, f"{self.address}#/chat/1")
        await self.until("!document.querySelector('.notice').hidden")
        await self.press_on("[...document.querySelectorAll('.notice .tb')].find(e => e.innerText === 'Put back')")
        await self.until(f"{self.TABS}.includes('one.txt') && document.querySelector('.notice').hidden")

    async def test_a_window_the_browser_blocks(self) -> None:
        await self.begin()
        await self.open_file("one.txt")
        world = "window.open = ((old) => () => { window.open = old; return null; })(window.open)"
        await self.browser.cdp.send("Runtime.evaluate", {"expression": world}, self.tab.session)
        await self.pick("Open in its own window")
        await self.until("[...document.querySelectorAll('.toast')].some(e => e.innerText.includes('Your browser blocked the window'))")
        self.assertEqual((await self.js(self.TABS), await self.js(self.LIST)), (["one.txt"], []))
        await self.press_on("[...document.querySelectorAll('.toast .tb')].find(e => e.innerText === 'Open')")
        page = await self.other()
        await self.see(page, f"{self.TABS}.includes('one.txt')")
        await self.until(f"!{self.TABS}.length")

    async def test_dragging_a_tab_out(self) -> None:
        await self.begin()
        for name in ("one.txt", "guide.md"):
            await self.open_file(name)
        x, y = await self.js("(b => [b.left + 20, b.top + 10])(document.querySelector('.tab').getBoundingClientRect())")

        async def drag(*to: float) -> None:
            await self.browser.mouse(self.tab, "mousePressed", x, y, button="left", buttons=1, clickCount=1)
            for part in (0.3, 0.6, 1):
                await self.browser.mouse(self.tab, "mouseMoved", x + (to[0] - x) * part, y + (to[1] - y) * part, button="left", buttons=1)

        # Let go over the chat, or given up with Escape, nothing happens.
        over = await self.js("(b => [b.left + 100, b.top + 200])(document.querySelector('.chat').getBoundingClientRect())")
        await drag(*over)
        self.assertIn("or outside this window", await self.js("document.querySelector('.ghost').innerText"))
        await self.browser.mouse(self.tab, "mouseReleased", *over, button="left", clickCount=1)
        await drag(x, -30)
        await self.browser.press(self.tab, "Escape")
        await self.browser.mouse(self.tab, "mouseReleased", x, -30, button="left", clickCount=1)
        await asyncio.sleep(0.3)
        self.assertEqual((await self.js("!!document.querySelector('.ghost')"), await self.js(self.TABS), len(self.others())), (False, ["one.txt", "guide.md"], 0))
        await drag(x, -30)
        await self.browser.mouse(self.tab, "mouseReleased", x, -30, button="left", clickCount=1)
        page = await self.other()
        await self.see(page, f"{self.TABS}.includes('one.txt')")
        self.assertEqual(await self.js(self.TABS), ["guide.md"])
        # The last tab is closed in the window: it goes, and the tab doesn't come back.
        await self.in_window(page, "document.querySelector('.tx').click()")
        await self.wait_for(lambda: not self.others())
        await asyncio.sleep(1)
        self.assertEqual((await self.js(self.TABS), await self.js(self.LIST)), (["guide.md"], []))

    async def test_a_chat_in_its_own_window(self) -> None:
        await self.begin()
        await self.press_on("document.querySelectorAll('.top .pick')[1]")
        await self.until("document.querySelector('[role=menu]')")
        await self.press_on("[...document.querySelectorAll('[role=menu] button')].find(e => e.innerText.trim() === 'Open in its own window')")
        page = await self.other()
        await self.see(page, "document.querySelector('.log')?.innerText.includes('Please start.')")
        self.assertFalse(await self.in_window(page, "!!document.querySelector('.chats').offsetParent"))
        # What is typed here is there too, in both directions, and so is the answer.
        await self.in_window(page, "document.querySelector('.comp textarea').focus()")
        await self.browser.cdp.send("Input.insertText", {"text": "Add a header"}, page.session)
        await self.until("document.querySelector('.comp textarea').value === 'Add a header'")
        await self.js("document.querySelector('.comp textarea').focus()")
        await self.type(" row")
        await self.see(page, "document.querySelector('.comp textarea').value === 'Add a header row'")
        await self.in_window(page, "document.querySelector('.comp textarea').focus()")
        await self.browser.press(page, "Enter")
        await self.wait_for(lambda: self.sent == [("1", "Add a header row")])
        await self.until("document.querySelector('.log').innerText.includes('Add a header row') && !document.querySelector('.comp textarea').value")
        # Another chat opens in the main window, and this one stays with its own.
        await self.in_window(page, "location.hash = '#/chat/3'")
        await self.until("location.hash === '#/chat/3'")
        await self.see(page, "location.hash.startsWith('#/window/') && document.title.includes('CSV export')")
        # When the chat is deleted, its window closes.
        chats.delete_chat("1")
        await self.wait_for(lambda: not self.others(), 12)
        await self.until(f"!{self.LIST}.length")


    async def test_a_worker_in_the_chat_of_a_window(self) -> None:
        await self.begin()
        made = shifts.save({"name": "Mail", "task": "Sort it.", "days": ["mon"], "times": ["08:00"]}, None, "")
        chats.append_event("1", "note", "master", "Prepared the worker Mail.", worker={"id": made["id"], "name": "Mail"})
        await self.press_on("document.querySelectorAll('.top .pick')[1]")
        item = "[...document.querySelectorAll('[role=menu] button')].find(e => e.innerText.trim() === 'Open in its own window')"
        await self.until(item)
        await self.press_on(item)
        page = await self.other()
        buttons = "[...document.querySelectorAll('.worker-card > .row button')].map(e => e.innerText.trim()).join()"
        await self.see(page, f"{buttons} === 'Switch on,Try it now,Show the worker'")  # there is no form in this window
        press = "[...document.querySelectorAll('.worker-card button')].find(e => e.innerText.trim() === '{}')"
        await self.press_on(press.format("Switch on"), page)
        await self.see(page, f"{buttons} === 'Show the worker'")
        self.assertTrue(shifts.book()["mail"]["on"])
        # Its page is in the main window.
        await self.press_on(press.format("Show the worker"), page)
        await self.until("document.querySelector('.manage h1')?.innerText === 'Mail' && document.querySelector('.worker > .facts')")
        self.assertTrue(await self.in_window(page, "location.hash.startsWith('#/window/') && !!document.querySelector('.worker-card')"))

    async def shell(self) -> None:
        shell = [shutil.which("powershell"), "-NoLogo", "-NoProfile"] if sys.platform == "win32" else ["/bin/sh"]
        patch = mock.patch.object(terminals, "shell", return_value=shell)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(server.app.state.terminals.stop)

    async def test_several_tabs_in_one_window(self) -> None:
        await self.begin()
        await self.shell()
        for name in ("one.txt", "guide.md"):
            await self.open_file(name)
        await self.pick("Open in its own window")
        page = await self.other()
        await self.see(page, f"{self.TABS}.includes('guide.md')")
        # Shortcuts work here too. What the main window has open moves over instead of opening twice.
        await self.browser.press(page, "Control+k")
        await self.see(page, "document.querySelector('.pal input')")
        await self.browser.cdp.send("Input.insertText", {"text": "one.txt"}, page.session)
        found = "document.querySelector('.pal [role=option] [href$=file-code]')?.closest('[role=option]')"
        await self.see(page, found)
        await self.in_window(page, f"{found}.click()")
        await self.see(page, f"{self.TABS}.length === 2")
        await self.until(f"!{self.TABS}.length")
        await self.browser.press(page, "Control+j")
        await self.see(page, f"{self.TABS}.includes('Terminal')")
        await self.see(page, f"{self.SCREEN}?.trim()", 20)
        self.assertEqual(await self.in_window(page, self.TABS), ["guide.md", "one.txt", "Terminal"])
        # From the menu of a tab, everything goes back. Each to its own place.
        await self.pick("Put back", page)
        await self.wait_for(lambda: not self.others())
        await self.until(f"{self.TABS}.length === 3")
        self.assertEqual(await self.js(self.TABS), ["one.txt", "guide.md", "Terminal"])
        # The files above, the terminal below, and no space between them.
        self.assertEqual(await self.js("(all => [...document.querySelectorAll('.pane')].map(e => [e.offsetLeft, e.offsetWidth === all.clientWidth, Math.round(e.offsetTop * 100 / all.clientHeight), Math.round(e.offsetHeight * 100 / all.clientHeight)]))(document.querySelector('.work'))"), [[0, True, 0, 65], [0, True, 65, 35]])

    async def test_closing_a_terminal_in_its_window(self) -> None:
        await self.begin()
        await self.shell()
        await self.browser.press(self.tab, "Control+j")
        await self.until(f"{self.SCREEN}?.trim()", 20)
        await self.pick("Open in its own window")
        page = await self.other()
        await self.see(page, f"{self.SCREEN}?.trim()", 20)
        await self.in_window(page, "document.querySelector('.tx').click()")
        await self.wait_for(lambda: not self.others())
        # The way back is in the main window.
        await self.until("[...document.querySelectorAll('.toast .tb')].some(e => e.innerText === 'Undo')")
        await self.js("[...document.querySelectorAll('.toast .tb')].find(e => e.innerText === 'Undo').click()")
        await self.until(f"{self.TABS}.includes('Terminal') && {self.SCREEN}?.trim()")
        self.assertEqual(len(server.app.state.terminals.listed()), 1)

    async def test_a_window_of_a_new_chat(self) -> None:
        root = await self.begin()
        self.default = str(root)
        await self.js("location.hash = '#/new'")
        await self.until("document.querySelector('.project').innerText.includes('my shop') && !document.querySelector('[aria-current]')")
        await self.open_file("one.txt")
        await self.pick("Open in its own window")
        page = await self.other()
        await self.see(page, "document.title.startsWith('one.txt – New chat')")
        # Once the message is sent, the window belongs to that chat.
        await self.js("document.querySelector('.comp textarea').focus()")
        await self.type("Tidy up")
        await self.browser.press(self.tab, "Enter")
        await self.see(page, "document.title.startsWith('one.txt – Tidy up')")
        number = await self.js("location.hash.split('/').at(-1)")
        self.assertEqual(await self.js(f"{self.LIST}[0].chat"), number)
        # In another project, its files would be other files. So the tab comes back first.
        chats.update_chat(number, project=str(self.home))
        await self.wait_for(lambda: not self.others(), 12)
        await self.until(f"!{self.LIST}.length")

    async def test_a_browser_tab_the_user_opened(self) -> None:
        await self.begin()
        address, shared = self.colored(), server.app.state.browser
        pages = lambda: [page for space in shared.spaces.values() for page in space.pages]  # noqa: E731
        await self.js("document.querySelector('.tooling [aria-label=Browser]').click()")
        await self.until(f"{self.TABS}.join() === 'Browser'")
        await self.js("[...document.querySelectorAll('.own [aria-label=\"New browser tab\"]')].find(e => e.offsetParent).click()")
        await self.type(f"{address}/one")
        await self.browser.press(self.tab, "Enter")
        await self.until(f"{self.TABS}.join() === 'Browser,one'", 20)
        before = pages()
        # It goes on in a window, and the Browser button still opens the other one here.
        await self.pick("Open in its own window")
        window = await self.other()
        await self.see(window, f"{self.TABS}.join() === 'one' && document.querySelector('canvas')?.getAttribute('aria-label') === 'Page: one'")
        await self.until(f"{self.TABS}.join() === 'Browser'")
        self.assertEqual((pages(), len(before)), (before, 1))
        await asyncio.sleep(0.6)  # the arrangement is saved
        await self.reload()
        await self.until(f"{self.TABS}.join() === 'Browser'")
        # Closing it closes its page and the window. Undo is in the main one, and opens it there.
        await self.press_on("document.querySelector('.tx')", window)
        await self.wait_for(lambda: not self.others() and not pages())
        await self.until("document.querySelector('.toast')?.innerText.includes('Closed one')")
        await self.js("document.querySelector('.toast button').click()")
        await self.until(f"{self.TABS}.join() === 'Browser,one'")
        await self.paint(red=True)

    async def test_the_shared_browser_and_the_team(self) -> None:
        await self.begin()
        for label in ("Browser", "Team activity"):
            if not await self.js(f"!!document.querySelector('.tooling [aria-label={json.dumps(label)}]')"):
                label = await self.js("document.querySelectorAll('.tooling button')[4].getAttribute('aria-label')")
            await self.js(f"document.querySelector('.tooling [aria-label={json.dumps(label)}]').click()")
            await self.until(f"{self.TABS}.length === 1")
            name = (await self.js(self.TABS))[0]
            await self.pick("Open in its own window")
            page = await self.other()
            await self.see(page, f"{self.TABS}[0] === {json.dumps(name)}")
            await self.until(f"!{self.TABS}.length")
            if name == "Browser":
                await self.press_on(f"document.querySelector('.tooling [aria-label={json.dumps(label)}]')")
                await asyncio.sleep(1)
                self.assertEqual((await self.js(self.TABS), len(self.others())), ([], 1))
            else:
                # An agent's work opens in the same window.
                await self.in_window(page, "[...document.querySelectorAll('.work button')].find(e => e.offsetParent && !e.disabled && e.classList.contains('open')).click()")
                await self.see(page, f"{self.TABS}.length === 2")
            await self.press_on("[...document.querySelectorAll('.top .tb')].at(-1)", page)
            await self.wait_for(lambda: not self.others())
            await self.until(f"{self.TABS}.includes({json.dumps(name)})")
            await self.js("[...document.querySelectorAll('.tx')].filter(e => e.offsetParent).forEach(e => e.click())")
            await self.until(f"!{self.TABS}.length")

    async def test_opening_several_again_one_press_each(self) -> None:
        await self.begin()
        for before, name in enumerate(("one.txt", "guide.md")):
            await self.open_file(name)
            await self.pick("Open in its own window")
            await self.other(before)
        await self.browser.navigate(self.tab, "about:blank")
        for page in self.others():
            await self.shut(page)
        await self.wait_for(lambda: not self.others())
        await self.browser.navigate(self.tab, f"{self.address}#/chat/1")
        await self.until("document.querySelector('.notice')?.innerText.includes('2 windows were open last time.')")
        again = "[...document.querySelectorAll('.notice .tb')].find(e => e.innerText === 'Open again')"
        await self.press_on(again)
        # Browsers open one for each press, unless the user allows more.
        await self.other()
        if len(self.others()) < 2:
            await self.until("document.querySelector('.notice').innerText.includes('One window was open')")
            await self.press_on(again)
        await self.wait_for(lambda: len(self.others()) == 2)
        await self.until("document.querySelector('.notice').hidden")
        # All of them at once, from the menu in the top bar.
        await self.press_on("document.querySelector('.top [aria-label=Windows]')")
        await self.until("document.querySelector('[role=menu]')")
        self.assertEqual(await self.js("[...document.querySelectorAll('[role=menu] button')].map(e => e.innerText.trim())"), ["one.txt – CSV export", "guide.md – CSV export", "Put all back"])
        await self.menu("Put all back")
        await self.wait_for(lambda: not self.others())
        await self.until(f"{self.TABS}.length === 2")
    @unittest.skipUnless(sys.platform == "win32", "Only Windows ignores case in paths.")
    async def test_a_folder_written_in_another_way(self) -> None:
        await self.shops()
        chats.update_chat("1", project=str(self.home / "WEB"))
        await self.open("1")
        await self.press_on("document.querySelectorAll('.top .pick')[1]")
        await self.until("document.querySelector('[role=menu]')")
        await self.press_on("[...document.querySelectorAll('[role=menu] button')].find(e => e.innerText.trim() === 'Open in its own window')")
        page = await self.other()
        await self.see(page, "document.querySelector('.log')?.innerText.includes('Please start.')")
        await asyncio.sleep(3)
        self.assertEqual(len(self.others()), 1)


# Only what is new here runs again, not the tests of the page itself.
for _name in dir(PageTests):
    if _name.startswith("test_"):
        setattr(WindowTests, _name, None)
del PageTests


if __name__ == "__main__":
    unittest.main()
