"""One Chrome for all page tests, because starting one takes longer than most of them.

Each test gets an empty profile of its own in it, so nothing it stores reaches the next test.
"""

from __future__ import annotations

import asyncio
import atexit
import contextlib
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from stationcrew import agents, browser

# A computer without a mouse, such as GitHub's with Linux, would get the page as phones do.
MOUSE = "--blink-settings=primaryHoverType=2,availableHoverTypes=2,primaryPointerType=4,availablePointerTypes=4"
browser.START_LOOKS = 400  # A busy computer can need longer to start Chrome than a user would wait.
_popen = subprocess.Popen
_chrome: browser.Browser | None = None


def delete(folder: Path) -> None:
    """Chrome and shells hold on to their files after they end, on a busy computer for many seconds."""
    end_by = time.monotonic() + 60
    while folder.exists() and time.monotonic() < end_by:
        shutil.rmtree(folder, ignore_errors=True)
        time.sleep(0.1)
    if folder.exists():
        shutil.rmtree(folder)


def folder(test: unittest.TestCase) -> Path:
    """An empty folder for this test."""
    made = Path(tempfile.mkdtemp()).resolve()  # Some systems have two names for it, and the app uses this one.
    test.addCleanup(delete, made)
    return made


def own_chrome(test: Any) -> Any:
    """For a test that needs a normal profile. The shared Chrome's are like incognito windows."""
    test.own_chrome = True
    return test


def _with_a_mouse(command: Any, *args: Any, **more: Any) -> subprocess.Popen[Any]:
    return _popen([*command, MOUSE] if "--headless=new" in command else command, *args, **more)


async def start(own: browser.Browser, home: Path) -> None:
    """Start a Chrome the way the app does, with its profile in this folder."""
    with mock.patch.object(agents, "STATE_DIR", home), mock.patch.object(subprocess, "Popen", _with_a_mouse):
        try:
            await own._connect()
        except (browser.BrowserError, subprocess.TimeoutExpired):  # A busy computer can need longer than a user would wait.
            await own._connect()


async def _attach(page_browser: PageBrowser) -> browser.Cdp:
    """Connect to the shared Chrome. Starts it for the first test, and again if a test made it crash."""
    global _chrome
    if _chrome:
        for _ in range(3):
            if cdp := await page_browser._attach(_chrome.profile / "DevToolsActivePort"):
                return cdp
            await asyncio.sleep(0.2)
        await asyncio.to_thread(end)
    _chrome = browser.Browser()
    await start(_chrome, Path(tempfile.mkdtemp(prefix="stationcrew-test-chrome-")))
    # Every test has an event loop of its own, and this connection ends with it. Chrome stays.
    _chrome.reaper.cancel()
    await _chrome.cdp.ws.close()
    _chrome.reaper = _chrome.cdp = None
    cdp = await page_browser._attach(_chrome.profile / "DevToolsActivePort")
    if not cdp:
        raise browser.BrowserError("The Chrome for the tests did not answer.")
    return cdp


async def _quit(own: browser.Browser) -> None:
    if cdp := await own._attach(own.profile / "DevToolsActivePort"):
        await own._quit(cdp)


@atexit.register
def end() -> None:
    """Close the shared Chrome and delete its folder."""
    global _chrome
    own, _chrome = _chrome, None
    if not own:
        return
    try:
        asyncio.run(_quit(own))  # A Chrome that is killed holds on to its files for longer.
        own.proc.wait(10)
    except (OSError, subprocess.TimeoutExpired):
        pass
    browser._end_tree(own.proc)
    own.job.close()
    browser._end_holding(own.profile)
    with contextlib.suppress(OSError):
        delete(own.profile.parent)


class PageBrowser(browser.Browser):
    """The app's browser class for one test: its own profile in the shared Chrome."""

    context = ""

    async def _connect(self) -> browser.Cdp:
        async with self.starting:
            if not self.cdp or not self.cdp.open:
                cdp = await _attach(self)
                await cdp.send("Target.setDiscoverTargets", {"discover": True})
                self.context = (await cdp.send("Target.createBrowserContext", {"disposeOnDetach": True}))["browserContextId"]
                await cdp.send("Browser.setDownloadBehavior", {"behavior": "deny", "browserContextId": self.context})
                self.cdp, self.user_agent = cdp, _chrome.user_agent
            return self.cdp

    async def new_page(self, space: browser.Space, own: str = "") -> browser.Page:
        cdp = await self._connect()
        target = (await cdp.send("Target.createTarget", {"url": "about:blank", "newWindow": True, "browserContextId": self.context}))["targetId"]
        return await self._add_page(space, target, own=own)

    async def stop(self) -> None:
        cdp, self.cdp = self.cdp, None
        self._forget()
        if not cdp:
            return
        try:
            await cdp.send("Target.disposeBrowserContext", {"browserContextId": self.context})
        except browser.BrowserError:
            await asyncio.to_thread(end)  # It hangs or is gone. The next test starts another.
        await cdp.ws.close()
