"""Talking instead of typing, in a real browser. A tone stands in for the voice, and voice_fake.py for the speech recognition."""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from stationcrew import agents, voice  # noqa: E402
from test_workspace import PageTests  # noqa: E402

FAKE = Path(__file__).with_name("voice_fake.py")
MICROPHONE = """navigator.mediaDevices.getUserMedia = async () => {
  if (window.trouble) throw new DOMException('', window.trouble);
  const all = new AudioContext(), tone = new OscillatorNode(all, { frequency: 600 }), out = all.createMediaStreamDestination();
  tone.connect(out);
  tone.start();
  await all.resume();
  window.track = out.stream.getTracks()[0];
  return out.stream;
}; 1"""


class DictationTests(PageTests):
    BOX = "document.querySelector('.comp textarea')"
    MIC = "document.querySelector('.comp .mic')"
    ON = "!document.querySelector('.comp .hearing').hidden"
    TOAST = "[...document.querySelectorAll('.toast .grow')].map(e => e.innerText).join('|')"

    async def asyncSetUp(self) -> None:
        self.lacking: dict[str, Any] = {}
        self.why = ""
        for patch in (
            mock.patch.object(voice, "missing", side_effect=lambda: self.lacking),
            mock.patch.object(voice, "unsupported", side_effect=lambda: self.why),
            mock.patch.object(voice, "command", return_value=[sys.executable, "-I", str(FAKE)]),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        await super().asyncSetUp()
        self.addCleanup(voice.close)
        voice.VOICE.mkdir()
        await self.page(MICROPHONE)
        await self.size(1280)

    async def page(self, code: str) -> Any:
        """Runs in the page's own world, where its scripts see the change."""
        got = await self.browser.cdp.send("Runtime.evaluate", {"expression": code, "awaitPromise": True, "returnByValue": True}, self.tab.session)
        self.assertNotIn("exceptionDetails", got, code)
        return got["result"].get("value")

    async def tap(self, find: str) -> None:
        """A real press: browsers let sound run only after one."""
        await self.until(f"{find}?.offsetParent && !{find}.disabled")
        x, y = await self.js(f"(b => [b.left + b.width / 2, b.top + b.height / 2])({find}.getBoundingClientRect())")
        await self.browser.click(self.tab, x, y)

    async def value(self) -> str:
        return await self.js(f"{self.BOX}.value")

    async def test_talking_into_the_message(self) -> None:
        await self.open("3")
        await self.js(f"{self.BOX}.focus()")
        await self.type("Please check this now")
        await self.js(f"{self.BOX}.setSelectionRange(12, 17)")   # "this " is replaced
        await self.tap(self.MIC)
        await self.until(f"{self.ON} && document.activeElement === {self.BOX}")
        self.assertEqual(await self.js(f"[{self.MIC}.ariaPressed, {self.MIC}.ariaLabel]"), ["true", "Stop listening"])
        await self.until(f"{self.BOX}.value.includes('hertz')")
        self.assertEqual(await self.value(), "Please check 600 hertz. now")
        await self.until("document.querySelector('.level i:nth-child(2)').style.transform !== 'scaleY(0.15)'")
        # Enter only ends it. The last words arrive, the microphone is off, and nothing was sent.
        await self.browser.press(self.tab, "Enter")
        await self.browser.press(self.tab, "Enter")
        self.assertEqual(await self.page("track.readyState"), "ended")
        await self.until(f"!({self.ON})")
        self.assertEqual(await self.value(), "Please check 600 hertz. The end. now")
        self.assertEqual(self.sent, [])
        self.assertEqual(await self.js(f"{self.MIC}.ariaPressed"), "false")
        # The draft has it too, and the next Enter sends it.
        await self.browser.press(self.tab, "Enter")
        await self.wait_for(lambda: self.sent)
        self.assertEqual(self.sent, [("3", "Please check 600 hertz. The end. now")])

    async def test_throwing_it_away(self) -> None:
        await self.open("3")
        await self.js(f"{self.BOX}.focus()")
        await self.type("Keep this.")
        # With the shortcut, from anywhere.
        await self.js("document.activeElement.blur()")
        await self.tap(self.BOX)
        await self.browser.press(self.tab, "Control+Shift+Space")
        await self.until(f"{self.BOX}.value.includes('hertz')")
        await self.browser.press(self.tab, "Escape")
        await self.until(f"!({self.ON})")
        self.assertEqual(await self.value(), "Keep this.")
        self.assertEqual(await self.page("track.readyState"), "ended")
        # What was typed in between stays.
        await self.browser.press(self.tab, "Control+Shift+Space")
        await self.until(f"{self.BOX}.value.includes('hertz')")
        await self.type(" And this.")
        await self.tap("document.querySelector('.hearing button')")
        await self.until(f"!({self.ON})")
        self.assertEqual(await self.value(), "Keep this. And this.")
        await asyncio.sleep(0.6)
        self.assertEqual(await self.value(), "Keep this. And this.")

    async def test_another_chat_and_another_window(self) -> None:
        await self.open("3")
        await self.tap(self.MIC)
        await self.until(f"{self.BOX}.value.includes('hertz')")
        await self.js("location.hash = '#/chat/2'")
        await self.until(f"{self.BOX}.value === '' && !({self.ON})")
        # The last words went to the chat they were meant for.
        await self.open("3")
        self.assertEqual(await self.value(), "600 hertz. The end.")
        await self.tap(self.MIC)
        await self.until(f"{self.BOX}.value.split('hertz').length === 3")
        ear = voice.Ear()
        await asyncio.to_thread(ear.start)
        await self.until(f"!({self.ON}) && {self.TOAST}.includes('another window')")
        self.assertTrue((await self.value()).endswith("600 hertz."))
        await asyncio.to_thread(ear.close)

    async def test_answering_a_question(self) -> None:
        await self.open("2")
        await self.js("[...document.querySelectorAll('.card button')].at(-1).click()")
        field, mic = "document.querySelector('.reply input[type=text]')", "document.querySelector('.reply .mic')"
        await self.tap(mic)
        await self.until(f"{field}.value.includes('hertz')")
        # Esc throws away the words, not the answer.
        await self.browser.press(self.tab, "Escape")
        await self.until(f"{field}.value === '' && document.querySelector('.reply .hearing').hidden")
        await self.browser.press(self.tab, "Control+Shift+Space")
        await self.until(f"{field}.value.includes('hertz')")
        self.assertEqual(await self.value(), "")
        await self.browser.press(self.tab, "Enter")
        await self.until(f"{field}.value === '600 hertz. The end.' && document.querySelector('.reply .hearing').hidden")
        self.assertEqual(self.sent, [])
        await self.browser.press(self.tab, "Enter")
        await self.wait_for(lambda: self.sent)
        self.assertEqual(self.sent, [("2", "600 hertz. The end.")])

    async def test_choosing_an_answer(self) -> None:
        self.ask("1", "Which one?", "Keep `both`", "Delete the old one", "Ask me later")
        await self.open("1")
        chosen = "[...document.querySelectorAll('.card .long')].findIndex(e => e.ariaCurrent === 'true')"
        said, mic = "document.querySelector('.card .hearing .grow').innerText", "document.querySelector('.card .mic')"
        await self.tap(mic)
        await self.until(f"{said}.startsWith('Listening. Say an answer')")

        def say(words: str) -> None:
            voice._worker.ear.hear({"text": words})

        await self.wait_for(lambda: voice._worker and voice._worker.ear)
        # "Send" alone does nothing, and what isn't an answer is shown.
        say("Send it.")
        await self.until(f"{said}.includes('I heard “Send it”')")
        self.assertEqual(await self.js(chosen), -1)
        say("Option two.")
        await self.until(f"{chosen} === 1 && {said}.includes('Chosen: Delete the old one')")
        say("Keep both!")
        await self.until(f"{chosen} === 0")
        self.assertEqual(self.sent, [])
        # Thrown away: nothing is chosen any more.
        before = voice._worker.ear
        await self.browser.press(self.tab, "Escape")
        await self.until(f"{chosen} === -1 && document.querySelector('.card .hearing').hidden")
        await self.browser.press(self.tab, "Control+Shift+Space")   # the microphone has the focus, so it is this one
        await self.until(f"!document.querySelector('.card .hearing').hidden")
        await self.wait_for(lambda: voice._worker.ear not in (None, before))  # the server may still have the one that was thrown away
        say("The third one, please")
        await self.until(f"{chosen} === 2")
        say("Yes, send it.")
        await self.wait_for(lambda: self.sent)
        self.assertEqual(self.sent, [("1", "Ask me later")])

    async def test_which_answer_was_meant(self) -> None:
        options = ["Yes, delete them", "No", "Yes, but keep a copy", "Use port 8080"]
        for words, wanted in (
            ("One.", 0), ("2", 1), ("to", 1), ("Number three.", 2), ("the last", -1), ("I choose the fourth option", 3), ("Five", -1), ("0", -1), ("no", 1), ("No.", 1), ("yes", -1), ("Yes, delete them!", 0),
            ("keep a copy", 2), ("port 8080", 3), ("", -1), ("know", -1), ("I don't know", -1),
        ):
            got = await self.page(f"import('/static/app/dictate.js').then((all) => all.optionOf({json.dumps(words)}, {json.dumps(options)}))")
            self.assertEqual(got, wanted, words)

    async def test_when_it_can_not_listen(self) -> None:
        await self.open("3")
        for trouble, words in (("NotAllowedError", "isn’t allowed"), ("NotFoundError", "No microphone"), ("NotReadableError", "Another program")):
            await self.page(f"window.trouble = '{trouble}'")
            await self.tap(self.MIC)
            await self.until(f"{self.TOAST}.includes({json.dumps(words)}) && !({self.ON})")
        await self.page("window.trouble = ''")
        self.why = "system"
        await self.tap(self.MIC)
        await self.until(f"{self.TOAST}.includes('doesn’t work on this system')")
        self.why = ""
        # The program breaks: what is there stays.
        await self.tap(self.MIC)
        await self.until(f"{self.BOX}.value.includes('hertz')")
        voice._worker.process.kill()
        await self.until(f"{self.TOAST}.includes('stopped working') && !({self.ON})")
        self.assertEqual(await self.value(), "600 hertz.")

    async def test_the_download(self) -> None:
        pins = [{"size": 200_000_000}]
        self.lacking = {"model": (Path("x"), pins)}
        go: list[str] = []

        def work(job: voice.Install) -> None:
            job.got = 50_000_000
            while not go:
                job.check()
                job.stop.wait(0.02)
            if go[0]:
                raise voice.VoiceError(go[0])
            self.lacking = {}

        with mock.patch.object(voice, "_put_in_place", side_effect=work):
            await self.open("3")
            await self.tap(self.MIC)
            await self.until("document.querySelector('dialog[open]')?.innerText.includes('200 MB')")
            self.assertIsNone(voice._install, "nothing is downloaded before the user says so")
            await self.press("Cancel", "dialog")
            await self.until("!document.querySelector('dialog')")
            await self.tap(self.MIC)
            await self.press("Download", "dialog")
            await self.until(f"{self.TOAST}.includes('Downloading')")
            await self.tap(self.MIC)
            await self.until(f"{self.TOAST}.includes('25%')")
            await self.manage("Settings", "Voice")
            await self.until("document.querySelector('.manage progress')?.value === 25 && document.querySelector('.manage').innerText.includes('50 of 200 MB')")
            await self.press("Cancel")
            await self.until("document.querySelector('.manage progress').hidden")
            go.append("space")
            await self.press("Download")
            await self.until("document.querySelector('.manage .bad')?.innerText.includes('disk space')")
            go[0] = ""
            await self.press("Download")
            await self.until("document.querySelector('.manage').innerText.includes('Ready.')")
        await self.press("Delete download")
        with mock.patch.object(voice, "remove", side_effect=lambda: setattr(self, "lacking", {"model": (Path("x"), pins)})):
            await self.press("Delete download", "dialog")
            await self.until("document.querySelector('.manage').innerText.includes('Not downloaded yet')")
        # Switched off, the microphone is gone everywhere.
        await self.js("document.querySelector('.manage .sw').click()")
        await self.wait_for(lambda: agents.load_config().get("voice") is False)
        await self.js("document.querySelector('.manage [aria-label^=Close]').click()")
        await self.until(f"{self.MIC}.hidden")


def load_tests(loader: unittest.TestLoader, _: unittest.TestSuite, __: str) -> unittest.TestSuite:
    """Only the tests of this file, not those it is built on."""
    return unittest.TestSuite(DictationTests(name) for name in vars(DictationTests) if name.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
