"""Answers read aloud, in a real browser whose voices are replaced by a list of what they would have said."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import test_dictation  # noqa: E402
from stationcrew import agents, chats  # noqa: E402

VOICES = """(() => {
  const voices = [['Anna', 'de-DE', true], ['Cloud', 'en-US', false], ['Mary', 'en-US', true], ['Tom', 'en_GB', true]].map(([name, lang, localService]) => ({ name, lang, localService }));
  window.said = [];
  window.waiting = [];
  window.SpeechSynthesisUtterance = class extends EventTarget { constructor(text) { super(); this.text = text; } };
  speechSynthesis.getVoices = () => voices;
  speechSynthesis.speak = (part) => { said.push(part.voice.name + ': ' + part.text); waiting.push(part); };
  speechSynthesis.cancel = () => { for (const part of waiting.splice(0)) part.dispatchEvent(new Event('error')); };
  window.finish = () => { while (waiting.length) waiting.shift().dispatchEvent(new Event('end')); };
  speechSynthesis.dispatchEvent(new Event('voiceschanged'));
})(); 1"""


class AloudTests(test_dictation.DictationTests):
    BAR = "document.querySelector('.aloud')"

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await self.page(VOICES)

    async def said(self) -> list[str]:
        return await self.page("said.splice(0)")

    async def way(self, name: str) -> None:
        await self.js(f"localStorage.setItem('stationcrew.aloud', {json.dumps(json.dumps(name))})")

    def answer(self, number: str, text: str, kind: str = "reply", who: str = "master") -> None:
        self.working.pop(number, None)
        chats.append_event(number, kind, who, text)

    async def test_only_answers_to_what_was_spoken(self) -> None:
        await self.way("spoken")
        await self.open("3")
        await self.js(f"{self.BOX}.focus()")
        await self.type("Typed")
        await self.browser.press(self.tab, "Enter")
        await self.wait_for(lambda: len(self.sent) == 1)
        self.answer("3", "Not read.")
        await self.until("document.querySelector('.log').innerText.includes('Not read.')")
        self.assertEqual(await self.said(), [])
        await self.tap(self.MIC)
        await self.until(f"{self.BOX}.value.includes('hertz')")
        await self.browser.press(self.tab, "Enter")
        await self.until(f"!({self.ON})")
        await self.browser.press(self.tab, "Enter")
        await self.wait_for(lambda: len(self.sent) == 2)
        # Even when another chat is open by then.
        await self.open("5")
        self.answer("3", "Done. It **works** now.")
        await self.until(f"!{self.BAR}.hidden")
        self.assertEqual(await self.said(), ["Mary: In the chat Docs:", "Mary: Done.", "Mary: It works now."])
        await self.page("finish()")
        await self.until(f"{self.BAR}.hidden")

    async def test_an_old_answer_that_the_list_of_chats_had_not_counted(self) -> None:
        """The page asks for the list first and for the open chat second, so it can show an answer that the list doesn't have."""
        late, come, real = ["Not read."], threading.Event(), agents.list_chats
        self.addCleanup(come.set)

        def look() -> list[dict[str, Any]]:
            if self.sent and not late:
                come.wait(20)  # As on a slow computer, the next look comes only after the spoken message.
            found = real()
            if self.sent and late:
                self.answer("3", late.pop())
            return found

        await self.way("spoken")
        await self.open("3")
        with mock.patch.object(agents, "list_chats", side_effect=look):
            await self.js(f"{self.BOX}.focus()")
            await self.type("Typed")
            await self.browser.press(self.tab, "Enter")
            await self.until("document.querySelector('.log').innerText.includes('Not read.')")
            await self.tap(self.MIC)
            await self.until(f"{self.BOX}.value.includes('hertz')")
            await self.browser.press(self.tab, "Enter")
            await self.until(f"!({self.ON})")
            await self.browser.press(self.tab, "Enter")
            await self.wait_for(lambda: len(self.sent) == 2)
            await asyncio.sleep(0.3)  # The page has to hear that it was sent.
            come.set()
            await self.until("document.querySelector('.log').innerText.includes('hertz')")
            self.answer("3", "Read this.")
            await self.until(f"!{self.BAR}.hidden && document.querySelector('.log').innerText.includes('Read this.')")
        self.assertEqual(await self.said(), ["Mary: Read this."])

    async def test_nothing_is_read_twice(self) -> None:
        looks, real = [], agents.list_chats

        def look() -> list[dict[str, Any]]:
            if not looks:
                self.answer("3", "One.")
            found = real()
            if not looks:
                self.answer("3", "Two.")
            looks.append(1)
            return found

        await self.way("always")
        await self.open("3")
        with mock.patch.object(agents, "list_chats", side_effect=look):
            await self.until("document.querySelector('.log').innerText.includes('Two.')")
            now = len(looks)
            await self.wait_for(lambda: len(looks) > now + 2)
        self.assertEqual(await self.said(), ["Mary: One.", "Mary: Two."])

    async def test_always_until_a_key_is_pressed(self) -> None:
        await self.way("always")
        await self.open("3")
        self.answer("3", "First.")
        await self.until(f"!{self.BAR}.hidden")
        await self.browser.press(self.tab, "a")
        await self.until(f"{self.BAR}.hidden && {self.BOX}.value === 'a'")
        self.assertEqual(await self.js(f"{self.BAR}.textContent"), "Reading aloudStop")
        self.assertEqual(await self.page("waiting.length"), 0)
        await self.said()
        # Never while the microphone is on: it would hear it.
        await self.tap(self.MIC)
        await self.until(self.ON)
        self.answer("3", "Second.")
        await self.until("document.querySelector('.log').innerText.includes('Second.')")
        self.assertEqual(await self.said(), [])
        await self.browser.press(self.tab, "Escape")
        await self.until(f"!({self.ON})")
        self.answer("3", "Which one?", "ask")
        await self.until(f"!{self.BAR}.hidden")
        self.assertEqual(await self.said(), ["Mary: Master asks:", "Mary: Which one?"])
        await self.tap(f"{self.BAR}.querySelector('button')")
        await self.until(f"{self.BAR}.hidden")
        self.ask("3", "Delete it?", "Yes", "No")
        await self.until(f"!{self.BAR}.hidden")
        self.assertEqual(await self.said(), ["Mary: Master asks:", "Mary: Delete it?", "Mary: The answers are:", "Mary: 1: Yes.", "Mary: 2: No."])

    async def test_the_words(self) -> None:
        async def words(text: str) -> list[str]:
            return await self.page(f"import('/static/app/aloud.js').then((all) => all.wordsOf({json.dumps(text)}))")

        self.assertEqual(await words("# Result\n\nI changed `src/app/main.py` and [the docs](https://a.dev/x). See https://a.dev/long/link now"), ["Result.", "I changed main.py and the docs.", "See a link now."])
        self.assertEqual(await words("Run:\n\n```sh\nrm -rf x\n```\n\n```\ny\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |"), ["Run:", "There is code in the chat.", "There is a table in the chat."])
        self.assertEqual(await words("- one\n- two\n  - three\n\n1. x\n2. y\n3. z\n4. a\n5. b\n6. c"), ["one.", "two.", "three.", "There is a list with 6 points in the chat."])
        self.assertEqual(await words("- [x] Tests\n- [ ] Docs"), ["Tests.", "Docs."])
        long = await words("This is a sentence that goes on for a while. " + "Another one follows here, number 1.5 of many. " * 60)
        self.assertEqual(long[-1], "The rest is in the chat.")
        self.assertLess(sum(map(len, long)), 1000)
        self.assertEqual(await words(""), [])

    async def test_code_blocks_have_a_copy_button(self) -> None:
        await self.open("3")
        code = "echo " + "long " * 80 + "\nls <dir>\n"
        self.answer("3", f"Run:\n\n```sh\n{code}```\n\n| a | b |\n|---|---|\n| 1 | 2 |")
        block, button = "document.querySelector('.log .md .code')", "document.querySelector('.log .md .code > .ib')"
        await self.until(button)
        # Only code gets one, and its label is not in the message's text.
        self.assertEqual(await self.js("document.querySelectorAll('.log .md .ib').length"), 1)
        self.assertEqual(await self.js(f"{button}.ariaLabel"), "Copy code")
        self.assertNotIn("Copy", await self.js("document.querySelector('.log .md').textContent"))
        self.assertEqual(await self.js(f"getComputedStyle({button}).userSelect"), "none")
        # It can be seen without pointing at it, on top of the code.
        self.assertGreater(await self.js(f"+getComputedStyle({button}).opacity"), 0.4)
        self.assertTrue(await self.js(f"(r => document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)?.closest('button') === {button})({button}.getBoundingClientRect())"))
        # It stays in the corner while the code scrolls sideways.
        corner = f"Math.round({block}.getBoundingClientRect().right - {button}.getBoundingClientRect().right)"
        before = await self.js(corner)
        await self.js(f"{block}.querySelector('.wide').scrollLeft = 300")
        self.assertGreater(await self.js(f"{block}.querySelector('.wide').scrollLeft"), 0)
        self.assertEqual(await self.js(corner), before)
        await self.page("navigator.clipboard.writeText = async (text) => { window.copied = text; }; 1")
        await self.tap(button)
        await self.until(f"{self.TOAST}.includes('Copied')")
        self.assertEqual(await self.page("window.copied"), code)
        await self.page("navigator.clipboard.writeText = async () => { throw new Error('no'); }; 1")
        await self.tap(button)
        await self.until(f"{self.TOAST}.includes('Select the text to copy it')")

    async def test_choosing_in_settings(self) -> None:
        await self.manage("Settings", "Voice")
        chosen = "document.querySelector('.manage .seg [aria-pressed=true]').innerText.trim()"
        await self.until("document.querySelector('.manage .seg')")
        self.assertEqual(await self.js(chosen), "Never")
        # Voices that send the text away, or speak another language, are not offered.
        self.assertEqual(await self.js("[...document.querySelectorAll('.manage option')].map(e => e.value)"), ["Mary", "Tom"])
        await self.js("(() => { const e = document.querySelector('.manage select'); e.value = 'Tom'; e.dispatchEvent(new Event('change', { bubbles: true })); })()")
        await self.press("Always")
        self.assertEqual(await self.said(), ["Tom: This is how your answers will sound."])
        await self.page("finish()")
        await self.until(f"{self.BAR}.hidden")
        self.answer("3", "Hello.")
        await self.until(f"!{self.BAR}.hidden")
        self.assertEqual((await self.said())[-1], "Tom: Hello.")
        await self.page("speechSynthesis.getVoices = () => []; speechSynthesis.dispatchEvent(new Event('voiceschanged')); 1")
        await self.until("document.querySelector('.manage').innerText.includes('has no English voice') && !document.querySelector('.manage .seg')")


def load_tests(loader: unittest.TestLoader, _: unittest.TestSuite, __: str) -> unittest.TestSuite:
    """Only the tests of this file, not those it is built on."""
    return unittest.TestSuite(AloudTests(name) for name in vars(AloudTests) if name.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
