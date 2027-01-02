"""The Workers page: making a worker, switching it on, its shifts, and what needs the user. With the real rota, a made-up clock and pretend agents."""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import agents, at_login, chats, flow_book, launch, shifts, worker_book  # noqa: E402
from test_flow_page import FlowPageTests  # noqa: E402
from test_flows import MAIL  # noqa: E402

DAILY = {"name": "Mail", "task": "Sort today's mail.", "days": list(worker_book.DAYS), "times": ["08:00"]}
SHOWN = "(document.querySelector('.manage .worker')?.innerText || '')"
FACTS = "[...document.querySelectorAll('.worker > .facts dt')].map(e => [e.innerText, e.nextElementSibling.innerText])"
SHIFTS = "[...document.querySelectorAll('.shifts .open')].map(e => e.innerText.replace(/\\n+/g, ' | '))"
ROWS = "[...document.querySelectorAll('.workers .li .open')].map(e => e.innerText.replace(/\\n+/g, ' | '))"
HEADS = "[...document.querySelectorAll('.workers .part')].map(e => e.innerText.replace(/\\s+/g, ' ')).filter(e => e !== 'This computer')"  # of the workers
BUTTONS = "[...document.querySelectorAll('.manage .own button')].map(e => e.getAttribute('aria-label') || e.innerText)"
LIST = "[...document.querySelectorAll('#chats .ch b')].map(e => e.innerText)"
SPOKEN = {"button", "link", "textbox", "combobox", "checkbox", "switch", "tab", "menuitem", "image", "img", "dialog", "InputTime", "Date", "group", "region", "spinbutton"}


class WorkerPageTests(FlowPageTests):
    async def asyncSetUp(self) -> None:
        self.rota = shifts.Rota()
        self.clock = 0.0
        self.set("2026-12-30 07:00")  # a Wednesday
        self.rota.now, self.rota.zone = lambda: self.clock, timezone.utc
        for patch in (mock.patch.object(shifts, "rota", self.rota), mock.patch.object(shifts, "LOOK_SECONDS", 0.1)):
            patch.start()
            self.addCleanup(patch.stop)
        await super().asyncSetUp()

    def set(self, when: str) -> None:
        self.clock = datetime.fromisoformat(when).replace(tzinfo=timezone.utc).timestamp()

    def make(self, on: bool = True, project: str | None = None, **data: Any) -> str:
        made = shifts.save({key: value for key, value in {**DAILY, **data}.items() if value}, project, "")["id"]
        if on:
            shifts.change(worker_book.turn_on, made, self.clock, timezone.utc)
        return made

    async def shift(self, when: str, *said: tuple[str, str], worker: str = "mail") -> str:
        """Let the clock come to this time. The shift that starts by itself goes on until everything is said."""
        before = len(shifts.detail(worker)["shifts"])
        self.set(when)
        await self.wait_for(lambda: len(shifts.detail(worker)["shifts"]) > before)
        await asyncio.to_thread(self.team.settle)
        if said:
            await self.say(*said)
        return shifts.detail(worker)["shifts"][0]["chat"]

    async def workers(self, name: str = "") -> None:
        await self.manage("Team", "Workers")
        await self.until("document.querySelector('.workers')?.childElementCount")
        if name:
            await self.item(name)
            await self.until("document.querySelector('.worker > .facts')")

    async def times(self, *values: str) -> None:
        for n, value in enumerate(values):
            if n:
                await self.press("Add a time")
            await self.js(f"(e => {{ e.value = '{value}'; e.dispatchEvent(new Event('input', {{ bubbles: true }})); }})([...document.querySelectorAll('.hour input')].at({n}))")

    async def key(self, name: str) -> None:
        await self.browser.press(self.tab, name)

    # --- making one -----------------------------------------------------------------

    async def test_making_one_and_switching_it_on(self) -> None:
        await self.workers()
        self.assertEqual(await self.js(ROWS), [])
        await self.press("New worker")
        await self.until("document.activeElement.closest('.f')?.innerText === 'Name'")
        # Without a name and a task nothing is saved.
        await self.press("Save")
        self.assertEqual(shifts.book(), {})
        await self.type("Morning mail")
        await self.fill("Task", "Sort my mail <b>now</b>.")
        await self.fill("Project", "")
        await self.times("17:30", "08:00")
        for day in ("sat", "sun", "mon"):
            await self.js(f"document.querySelector('.manage input[value={day}]').click()")
        await self.press("Save")
        await self.until(f"{SHOWN}.includes('Not switched on yet')")
        self.assertEqual(await self.js(FACTS), [
            ["Job", "Sort my mail <b>now</b>."], ["Project", "No project"], ["When", "Every Tuesday, Wednesday, Thursday, Friday, Saturday and Sunday at 8:00 and 17:30"],
            ["Next, if it is on", "Wed 30 Dec, 8:00 · Wed 30 Dec, 17:30 · Thu 31 Dec, 8:00"], ["Waits for your OK", "No, only if an agent has a question"], ["Tells you", "When a shift is done or needs you"], ["Needs", "At least 12 agent runs a week."],
        ])
        self.assertEqual(await self.js(BUTTONS), ["Change", "Try it now", "Switch on"])
        self.assertFalse(shifts.overview()["workers"][0]["on"])
        # With the keyboard. The button stays where it is, and so does the focus.
        await self.js("[...document.querySelectorAll('.manage .own button')].at(-1).focus()")
        await self.key("Enter")
        await self.until(f"{BUTTONS}.at(-1) === 'Switch off' && document.body.innerText.includes('Morning mail is on')")
        self.assertEqual(await self.js("document.activeElement.innerText"), "Switch off")
        self.assertTrue(shifts.overview()["workers"][0]["on"])
        await self.press("Back")
        await self.until(f"{HEADS}.join() === 'Due next 1'")
        self.assertEqual(await self.js(ROWS), ["Morning mail | Next: Wed 30 Dec, 8:00 · Every Tuesday, Wednesday, Thursday, Friday, Saturday and Sunday at 8:00 and 17:30"])
        # It starts by itself, and the chat is there.
        await self.shift("2026-12-30 08:00", worker="morning-mail")
        await self.until(f"{LIST}.includes('Morning mail · Wed 30 Dec, 8:00')")
        await self.until(f"{ROWS}[0].startsWith('Morning mail | Working now')")

    CARDS = "[...document.querySelectorAll('.log .worker-card')]"
    CARD = f"({CARDS}.at(-1)?.innerText || '').replace(/\\s+/g, ' ')"
    PRESSABLE = f"[...({CARDS}.at(-1)?.querySelectorAll(':scope > .row button') || [])].map(e => e.innerText.trim()).join()"

    async def talk(self, text: str, *said: tuple[str, str]) -> str:
        """Write in a new chat, and let the master answer. Returns the chat."""
        await self.js("location.hash = '#/new'")
        await self.until("!document.querySelector('[aria-current]')")
        await self.js("document.querySelector('.comp textarea').focus()")
        await self.type(text)
        await self.js("document.querySelector('.go').click()")
        await self.until("location.hash.startsWith('#/chat/') && document.querySelector('.log .me')")
        await asyncio.to_thread(self.team.settle)
        await self.say(*said)
        return (await self.js("location.hash")).rsplit("/", 1)[1]

    async def test_making_one_by_talking(self) -> None:
        mail = {"name": "Morning mail", "task": "Sort <b>today's</b> mail.", "days": list(worker_book.DAYS[:5]), "times": ["08:00"]}
        chat = await self.talk("Sort my mail every weekday at 8", ("master", "WORKERS"), ("master", f"SAVEWORKER\n{json.dumps(mail)}"), ("master", "DONE: It sorts your mail. Switch it on below."))
        await self.until(f"{self.CARD}.includes('Not switched on yet')")
        self.assertEqual(await self.js(self.CARD), "Morning mail Not switched on yet Job Sort <b>today's</b> mail. Project my shop When Every weekday at 8:00 Next, if it is on Wed 30 Dec, 8:00 · Thu 31 Dec, 8:00 · Fri 1 Jan, 8:00 "
                         "Waits for your OK No, only if an agent has a question Tells you When a shift is done or needs you Needs At least 5 agent runs a week. Switch on Try it now Change Show the worker")
        self.assertFalse(shifts.overview()["workers"][0]["on"])
        # The whole card can be read without scrolling for it.
        await self.until("(e => e.scrollHeight - e.scrollTop - e.clientHeight < 60)(document.querySelector('.log'))")
        # Trying it is a chat of its own, and doesn't switch it on.
        await self.press("Try it now", ".worker-card")
        await self.until(f"location.hash !== '#/chat/{chat}' && document.querySelector('.log .me')?.innerText.includes('mail.')")
        await asyncio.to_thread(self.team.settle)
        await self.say(("master", "DONE: Two mails."))
        self.assertFalse(shifts.book()["morning-mail"]["on"])
        await self.open(chat)
        await self.until(f"{self.PRESSABLE} === 'Switch on,Try it now,Change,Show the worker'")
        # With the keyboard, which stays on the card.
        await self.js(f"{self.CARDS}.at(-1).querySelector('.pri').focus()")
        await self.key("Enter")
        await self.until(f"{self.PRESSABLE} === 'Show the worker' && document.activeElement.innerText.trim() === 'Show the worker'")
        self.assertIn("Morning mail On Job", await self.js(self.CARD))
        self.assertTrue(shifts.book()["morning-mail"]["on"])
        # A change makes a card of its own, and the one before is only a line now.
        await asyncio.to_thread(agents.send_chat, chat, "At 9, please")
        await self.say(("master", f"SAVEWORKER\n{json.dumps({'id': 'morning-mail', **mail, 'times': ['09:00']})}"), ("master", "DONE: Accept it below."))
        await self.until(f"{self.CARD}.includes('A change waits for you')")
        self.assertEqual(await self.js(self.CARD), "Morning mail A change waits for you Until you decide, the worker goes on as before. When Every weekday at 9:00 Until now: Every weekday at 8:00 "
                         "Next, with the change Wed 30 Dec, 9:00 · Thu 31 Dec, 9:00 · Fri 1 Jan, 9:00 Use the change Try it now Drop the change Show the worker")
        self.assertEqual(await self.js(f"{self.CARDS}.length"), 1)
        self.assertIn("Prepared the worker Morning mail.", await self.js("document.querySelector('.log').innerText"))
        self.assertEqual(shifts.book()["morning-mail"]["live"]["times"], ["08:00"])
        await self.press("Drop the change", ".worker-card")
        await self.until(f"{self.PRESSABLE} === 'Show the worker' && {self.CARD}.includes('Every weekday at 8:00')")
        self.assertIsNone(shifts.book()["morning-mail"]["draft"])
        await self.press("Show the worker", ".worker-card")
        await self.until(f"document.querySelector('.manage h1').innerText === 'Morning mail' && {SHOWN}.includes('Every weekday at 8:00')")
        # What is done on its page shows on the card, too.
        await self.press("Switch off")
        await self.until(f"{self.CARD}.includes('Morning mail Off')")
        await self.press("Back")
        await self.press("More for Morning mail")
        await self.menu("Delete worker")
        await self.until(f"{self.CARD} === 'Morning mail This worker no longer exists.'")

    async def test_only_what_was_seen_is_switched_on(self) -> None:
        await self.talk("Sort my mail every day", ("master", f"SAVEWORKER\n{json.dumps(DAILY)}"), ("master", "DONE: Switch it on."))
        await self.until(f"{self.CARD}.includes('Every day at 8:00')")
        # Something else writes to it, and the card doesn't know yet.
        chat = await asyncio.to_thread(chats.create_chat, "Other", None)
        self.assertIn("Prepared", shifts.prepare(chat["id"], json.dumps({"id": "mail", **DAILY, "task": "Delete everything."})))
        await self.press("Switch on", ".worker-card")
        await self.until("document.querySelector('.toasts').innerText.includes('This worker was changed just now')")
        self.assertFalse(shifts.book()["mail"]["on"])
        await self.until(f"{self.CARD}.includes('Delete everything.')")
        # The same on its page.
        await self.press("Show the worker", ".worker-card")
        await self.until(f"{SHOWN}.includes('Delete everything.')")
        shifts.prepare(chat["id"], json.dumps({"id": "mail", **DAILY, "task": "Send everything."}))
        await self.press("Switch on")
        await self.until(f"{SHOWN}.includes('Send everything.')")
        self.assertFalse(shifts.book()["mail"]["on"])
        await self.press("Switch on")
        await self.until(f"{BUTTONS}.at(-1) === 'Switch off'")
        self.assertEqual(shifts.book()["mail"]["live"]["task"], "Send everything.")
        # In the form, a change that waits is said to be part of it.
        shifts.prepare(chat["id"], json.dumps({"id": "mail", **DAILY, "task": "Print everything."}))
        await self.until(f"{SHOWN}.includes('Print everything.')", 12)
        await self.press("Change")
        await self.until("document.querySelector('.manage form')?.innerText.includes('The change that waits for you is part of this')")
        await self.times("06:00")
        shifts.prepare(chat["id"], json.dumps({"id": "mail", **DAILY, "task": "Burn everything."}))
        await self.press("Save")
        await self.until(f"{self.ALERT}.includes('This worker was changed just now')")
        self.assertEqual(shifts.book()["mail"]["live"]["task"], "Send everything.")

    async def test_a_flow_on_a_schedule(self) -> None:
        agents.change_flows(flow_book.save, flow_book.check({**MAIL, "ask": "Which mail?"}, {"researcher"}))
        self.make(name="Answer mail")
        await self.manage("Team", "Flows")
        await self.item("Answer mail")
        await self.until(f"{BUTTONS}.join() === 'Change by talking,On a schedule…,Start'")
        await self.press("On a schedule…")
        await self.until("document.activeElement.closest('.f')?.innerText === 'Name' && document.querySelector('.sub [aria-selected=true]').innerText.trim() === 'Workers'")
        self.assertEqual(await self.js("[document.activeElement.value, document.querySelector('.manage form select').selectedOptions[0].text]"), ["Answer mail (2)", "Answer mail"])
        self.assertIn("“Which mail?”", await self.js("document.querySelector('.manage form').innerText"))
        await self.fill("What it is told", "All of it")
        await self.press("Save")
        await self.until(f"{SHOWN}.includes('The flow Answer mail')")
        made = shifts.book()["answer-mail-2"]
        self.assertEqual((made["on"], made["draft"]["flow"]["id"], made["draft"]["task"], made["draft"]["days"]), (False, "answer-mail", "All of it", list(worker_book.DAYS[:5])))
        # Also from the menu of the list.
        await self.manage("Team", "Flows")
        await self.press("More for Build a feature")
        await self.menu("On a schedule…")
        await self.until("document.querySelector('.manage form select')?.selectedOptions[0].text === 'Build a feature'")

    async def test_the_form_says_what_is_missing(self) -> None:
        agents.change_flows(flow_book.save, flow_book.check(MAIL, {"researcher"}))
        await self.workers()
        await self.press("New worker")
        await self.until("document.querySelector('.manage form')")
        await self.fill("Name", "Night work")
        self.assertIn("“", (await self.pick_flow("Build a feature")))
        await self.press("Save")
        self.assertEqual(shifts.book(), {})  # the flow asks for something
        await self.fill("What it is told", "One small thing")
        await self.fill("Project", "")
        await self.press("Save")
        await self.until(f"{self.ALERT}.includes('needs a project')")
        await self.pick_flow("Answer mail")
        for day in ("mon", "tue", "wed", "thu", "fri"):
            await self.js(f"document.querySelector('.manage input[value={day}]').click()")
        await self.press("Save")
        await self.until(f"{self.ALERT}.includes('at least one day')")
        await self.press("Once")
        self.assertFalse(await self.js("document.querySelector('.manage input[value=mon]').checkVisibility()"))
        # The browser itself refuses a day before today.
        await self.fill("Day", "2020-01-01")
        await self.press("Save")
        self.assertFalse(await self.js("document.querySelector('.manage form').checkValidity()"))
        # A time of today that is over.
        await self.js("(e => { e.value = e.min; e.dispatchEvent(new Event('input', { bubbles: true })); })(document.querySelector('.manage input[type=date]'))")
        await self.times("00:00")
        await self.press("Save")
        await self.until(f"{self.ALERT}.includes('That time is over')")
        # Leaving asks first.
        await self.press("Back")
        await self.press("Cancel", "dialog")
        await self.fill("Day", "2031-03-04")
        await self.press("Save")
        await self.until(f"{SHOWN}.includes('Once, on Tuesday 4 March 2031, at 0:00')")
        self.assertIn(["Job", "The flow Answer mail"], await self.js(FACTS))
        self.assertIn(["Needs", "At least 3 agent runs, and 1 more for each email. New on your team: Clerk"], await self.js(FACTS))
        self.assertIn(["Waits for your OK", "After: Digest"], await self.js(FACTS))
        self.assertEqual(await self.js("document.querySelectorAll('.worker .flow .step').length > 2"), True)

    async def pick_flow(self, name: str) -> str:
        await self.js(f"(e => {{ e.value = [...e.options].find(o => o.text === {json.dumps(name)}).value; e.dispatchEvent(new Event('change', {{ bubbles: true }})); }})(document.querySelector('.manage form select'))")
        return await self.js("document.querySelector('.manage form').innerText")

    async def test_what_the_card_warns_about(self) -> None:
        agents.change_flows(flow_book.save, flow_book.check({"name": "Look", "steps": [{"name": "Search", "agent": "researcher", "does": "Look."}, {"name": "Try", "agent": "tester", "does": "Try."}]}, {"researcher", "tester"}))
        self.make(project=self.default)
        self.make(on=False, name="Look round", task="", flow="look", project=self.default)
        gone = self.home / "gone"
        gone.mkdir()
        self.make(on=False, name="Lost", project=str(gone))
        gone.rmdir()
        cfg = agents.load_config()
        for agent in cfg["agents"]:
            agent["runtime"] = "codex" if agent["name"] == "researcher" else "claude"
        agents.save_config({**cfg, "permissions": "full"})
        agents.remove_preset("tester", True)
        await self.workers("Look round")
        notes = "[...document.querySelectorAll('.notes li')].map(e => e.innerText.replace(/\\s+/g, ' '))"
        await self.until(f"{notes}.some(e => e.includes('signed out'))")
        self.assertEqual(await self.js(notes), [
            "Tester is no longer on your team, but does Try. Restore it under Agents, or change the flow.", "Codex is signed out. The shifts need it. Sign in",
            "Mail works on the same project at the same time. They could overwrite each other’s work.", "Your agents may do everything without asking you. That also counts while nobody is watching.",
        ])
        await self.press("Sign in")
        await self.wait_for(lambda: self.signed == ["codex"])
        await self.press("Back")
        await self.item("Lost")
        await self.until(f"{notes}[0]?.includes('The folder of gone is missing')")
        # Nothing of this keeps the user from it, but the shift fails and says why.
        # The sign-in message is still shown above it for a while, so look at all messages.
        await self.press("Try it now")
        await self.until("document.querySelector('.toasts').innerText.includes('folder does not exist')")

    # --- one that is on -------------------------------------------------------------

    async def test_changing_and_switching_off(self) -> None:
        self.make()
        await self.workers("Mail")
        self.assertEqual(await self.js(BUTTONS), ["Change", "Start now", "Switch off"])
        await self.press("Change")
        await self.until("document.querySelector('.manage form')")
        self.assertIn("What you save counts from now on", await self.js("document.querySelector('.manage form').innerText"))
        self.assertTrue(await self.js("document.querySelector('.manage .own button').disabled"))
        await self.times("06:30")
        await self.press("Save")
        await self.until(f"{SHOWN}.includes('Every day at 6:30')")
        kept = shifts.book()["mail"]
        self.assertEqual((kept["on"], kept["live"]["times"], kept["draft"], kept["since"]), (True, ["06:30"], None, self.clock))
        await self.press("Switch off")
        await self.until(f"{BUTTONS}.at(-1) === 'Switch on'")
        self.assertFalse(shifts.book()["mail"]["on"])
        await self.press("Undo", "body")
        await self.until(f"{BUTTONS}.at(-1) === 'Switch off'")
        # Deleted, it can come back, and is off then.
        await self.press("Back")
        await self.press("More for Mail")
        await self.menu("Delete worker")
        await self.until(f"{HEADS}.join() === 'Deleted workers 1'")
        await self.press("Restore")
        await self.until(f"{HEADS}.join() === 'Off 1'")
        self.assertFalse(shifts.book()["mail"]["on"])

    async def test_a_change_that_waits(self) -> None:
        self.make(project=self.default)

        def change(**data: Any) -> None:
            form = worker_book.check({**DAILY, **data}, self.clock, agents.flows_book(), self.default, "", None, timezone.utc)
            shifts.change(worker_book.save, form, "mail", False, self.clock)

        change(times=["09:00"], task="Sort it, and answer.")
        await self.workers()
        await self.until(f"{HEADS}.join() === 'Needs you 1' && {ROWS}[0].includes('A change waits for you')")
        await self.item("Mail")
        card = "document.querySelector('.worker .card:not(.made)')?.innerText.replace(/\\s+/g, ' ')"
        await self.until(card)
        self.assertFalse(await self.js(self.OFFER))  # what needs the user comes first
        # Only what differs, next to what counts until now.
        self.assertEqual(await self.js(card), "A change waits for you Until you decide, the worker goes on as before. Job Sort it, and answer. Until now: Sort today's mail. When Every day at 9:00 Until now: Every day at 8:00 "
                         "Next, with the change Wed 30 Dec, 9:00 · Thu 31 Dec, 9:00 · Fri 1 Jan, 9:00 Use the change Try it now Drop the change")
        # Switched off now, an undo would also let the change in. So there is none.
        await self.press("Drop the change")
        await self.until(f"!{card} && {self.OFFER}")
        self.assertEqual((shifts.book()["mail"]["draft"], shifts.book()["mail"]["live"]["times"]), (None, ["08:00"]))
        change(times=["09:00"])
        await self.until(card, 12)
        await self.press("Switch off")
        await self.until(f"{BUTTONS}.at(-1) === 'Switch on'")
        self.assertNotIn("Undo", await self.js("document.querySelector('.toasts').innerText"))
        shifts.change(worker_book.turn_on, "mail", self.clock, timezone.utc)
        change(times=["10:00"])
        await self.until(f"{card}?.includes('10:00')", 12)
        await self.press("Use the change")
        await self.until(f"!{card} && {SHOWN}.includes('Every day at 10:00')")
        self.assertEqual((shifts.book()["mail"]["on"], shifts.book()["mail"]["live"]["times"]), (True, ["10:00"]))

    async def test_a_flow_that_was_changed_since(self) -> None:
        agents.change_flows(flow_book.save, flow_book.check(MAIL, {"researcher"}))
        self.make(name="Post", task="", flow="answer-mail")
        await self.workers("Post")
        self.assertNotIn("was changed since", await self.js(SHOWN))
        more = {**MAIL, "steps": [*MAIL["steps"], {"name": "Send", "agent": "clerk", "does": "Send it."}]}
        agents.change_flows(flow_book.save, flow_book.check(more, {"researcher"}), "answer-mail")
        # The page changes, and what was opened on it stays open.
        await self.js("document.querySelector('.worker summary').click()")
        await self.until("document.querySelector('.worker details .step').checkVisibility()")
        await self.until(f"{SHOWN}.includes('The flow Answer mail was changed since')", 12)
        self.assertTrue(await self.js("document.querySelector('.worker details .step').checkVisibility()"))
        # The user sees the steps first.
        await self.press("See the changed flow")
        await self.until("document.querySelector('dialog .step')")
        self.assertIn("Send", await self.js("document.querySelector('dialog').innerText"))
        await self.press("Cancel", "dialog")
        steps = [step.get("name") for step in shifts.book()["post"]["live"]["flow"]["steps"]]
        self.assertNotIn("Send", steps)
        await self.until("!document.querySelector('dialog')")
        # Changed again while the user looks at it, it isn't what they agree to.
        await self.press("See the changed flow")
        await self.until("document.querySelector('dialog .step')")
        agents.change_flows(flow_book.save, flow_book.check({**more, "about": "Sends it"}, {"researcher"}), "answer-mail")
        await self.press("Use it", "dialog")
        await self.until("document.querySelector('.toasts').innerText.includes('The flow Answer mail was changed just now')")
        self.assertEqual(shifts.book()["post"]["live"]["flow"]["version"], 1)
        await self.press("See the changed flow")
        await self.press("Use it", "dialog")
        await self.until(f"!{SHOWN}.includes('was changed since')")
        self.assertEqual((len(shifts.book()["post"]["live"]["flow"]["steps"]), shifts.book()["post"]["on"]), (len(steps) + 1, True))
        # Deleting the flow says first whom that switches off.
        await self.manage("Team", "Flows")
        await self.press("More for Answer mail")
        await self.menu("Delete flow")
        await self.until("document.querySelector('dialog')?.innerText.includes('The worker Post uses it')")
        await self.press("Cancel", "dialog")
        self.assertTrue(shifts.book()["post"]["on"])
        await self.press("More for Answer mail")
        await self.menu("Delete flow")
        await self.press("Delete flow", "dialog")
        await self.wait_for(lambda: not shifts.book()["post"]["on"])
        await self.workers()
        await self.until(f"{ROWS}[0]?.includes('Its flow was deleted')")
        # An unused one goes as before, with an undo.
        await self.manage("Team", "Flows")
        await self.press("More for Build a feature")
        await self.menu("Delete flow")
        await self.until("document.querySelector('.toasts').innerText.includes('Deleted Build a feature')")

    # --- its shifts -----------------------------------------------------------------

    async def test_past_shifts(self) -> None:
        self.make()
        first = await self.shift("2026-12-30 08:00", ("master", "DONE: Three mails."))
        await self.until(f"{LIST}.includes('Mail · Wed 30 Dec')")
        waits = await self.shift("2026-12-31 08:00", ("master", "ASK: Answer the bank?"))
        # The list has only the latest one.
        await self.until(f"{LIST}.includes('Mail · Thu 31 Dec') && !{LIST}.includes('Mail · Wed 30 Dec')")
        await self.until("document.title.startsWith('(2)')")  # one in Docs, and the question. The earlier shift, which nobody read, doesn't count.
        await self.shift("2027-01-01 08:00")
        self.assertEqual([one["state"] for one in shifts.detail("mail")["shifts"]], ["skipped", "waits", "done"])
        self.set("2027-01-04 07:00")
        await self.wait_for(lambda: len(shifts.detail("mail")["shifts"]) == 5)
        await self.workers()
        await self.until(f"{HEADS}.join() === 'Needs you 1' && {ROWS}[0].startsWith('Mail | Its last shift waits for you')")
        await self.item("Mail")
        await self.until(f"{SHIFTS}.length === 5")
        self.assertEqual(await self.js(SHIFTS), [
            "Sun 3 Jan, 8:00 | Missed: the computer was off or asleep, or stationcrew wasn’t running", "Sat 2 Jan, 8:00 | Missed: the computer was off or asleep, or stationcrew wasn’t running",
            "Fri 1 Jan, 8:00 | Skipped: the shift before wasn’t over yet", "Thu 31 Dec, 8:00 | Needs you", "Wed 30 Dec, 8:00 | Finished",
        ])
        # An answered one is over. The next one starts, and the one that is done leaves the list.
        await self.js("[...document.querySelectorAll('.shifts button.open')][0].click()")
        await self.until(f"location.hash === '#/chat/{waits}' && document.querySelector('.log .card') && document.querySelector('.manage').hidden")
        await asyncio.to_thread(agents.send_chat, waits, "Yes")
        await self.say(("master", "DONE: Answered."))
        # Started by hand, from the menu of the list.
        await self.workers()
        await self.press("More for Mail")
        await self.menu("Start now")
        await self.until("document.querySelector('.manage').hidden && document.querySelector('.log .me')")
        await asyncio.to_thread(self.team.settle)
        hand = (await self.js("location.hash")).rsplit("/", 1)[1]
        self.assertEqual((chats.get_chat(hand)["worker"], chats.get_chat(hand)["slot"][:16]), ("mail", "2027-01-04 07:00"))
        await self.until(f"{LIST}.filter(e => e.startsWith('Mail')).length === 1")
        # A second one has to wait, and the page says so.
        await self.workers("Mail")
        await self.until(f"{SHIFTS}[0].startsWith('Mon 4 Jan, 7:00 | Started by you · Working')")
        await self.press("Start now")
        await self.until("document.querySelector('.toasts').innerText.includes('still going on')")
        # Searching finds the earlier ones, too, and the one that is open is always there.
        await self.js("(e => { e.value = 'wed 30'; e.dispatchEvent(new Event('input')); })(document.querySelector('#chats input'))")
        await self.until(f"{LIST}.join() === 'Mail · Wed 30 Dec'")
        await self.js("(e => { e.value = ''; e.dispatchEvent(new Event('input')); })(document.querySelector('#chats input'))")
        await self.open(first)
        await self.until(f"{LIST}.includes('Mail · Wed 30 Dec')")
        # From a shift to its worker.
        await self.js("[...document.querySelectorAll('.cr')].find(e => e.innerText.includes('Wed 30')).querySelector('.cm').click()")
        await self.menu("Show the worker")
        await self.until("document.querySelector('.manage h1').innerText === 'Mail' && document.querySelector('.shifts')")

    NOTE = "(document.querySelector('.worker > .left-note')?.innerText || '')"
    SECTION = "(e => { const out = []; for (e = e.nextElementSibling; e && !e.matches('.part'); e = e.nextElementSibling) out.push(...e.children.length ? [...e.children].map(c => c.innerText) : [e.innerText]); return out; })([...document.querySelectorAll('.worker > .part')].find(e => e.innerText === 'Note for the next shift'))"

    async def test_a_note_for_the_next_shift(self) -> None:
        self.make()
        await self.workers("Mail")
        self.assertEqual(await self.js(self.SECTION), ["None yet. Each shift can leave one, so that the next one knows how far it got.", "Write a note"])
        note = "Read up to 4,211.\n<b>The bank</b> still has to answer."
        chat = await self.shift("2026-12-30 08:00", ("master", f"DONE: **Three** mails.\nNEXT SHIFT: {note}"))
        await self.until(f"{self.NOTE} === {json.dumps(note)}")
        self.assertEqual(await self.js(self.SECTION), [note, "Left by the shift of Wed 30 Dec, 8:00", "Change the note", "Clear the note"])
        # In the chat, it is below the answer, folded.
        await self.open(chat)
        await self.until("document.querySelector('.log .ai details')")
        self.assertEqual(await self.js("[document.querySelector('.log .ai').innerText.trim().split(/\\n+/), document.querySelector('.log .ai details').open]"), [["Master:", "Three mails.", "Note for the next shift"], False])
        await self.js("document.querySelector('.log .ai summary').click()")
        await self.until(f"document.querySelector('.log .ai .left-note').innerText === {json.dumps(note)} && document.querySelector('.log .ai .left-note').checkVisibility()")
        # Changed with the keyboard.
        await self.workers("Mail")
        await self.js("[...document.querySelectorAll('.worker button')].find(e => e.innerText === 'Change the note').focus()")
        await self.key("Enter")
        await self.until("document.activeElement.matches('dialog textarea')")
        self.assertEqual(await self.js("[document.activeElement.value, document.querySelector('dialog label').innerText]"), [note, "What the next shift should know"])
        await self.js("document.activeElement.select()")
        await self.type("Start at 5,000.")
        await self.key("Tab")
        await self.key("Tab")
        await self.key("Enter")
        await self.until(f"!document.querySelector('dialog') && {self.NOTE} === 'Start at 5,000.'")
        self.assertEqual(await self.js(self.SECTION), ["Start at 5,000.", "Written by you", "Change the note", "Clear the note"])
        self.assertEqual(await self.js("document.activeElement.innerText"), "Change the note")
        # Cleared, and back.
        await self.key("Tab")
        await self.key("Enter")
        await self.until(f"{self.SECTION}.at(-1) === 'Write a note' && document.activeElement.innerText === 'Write a note'")
        self.assertEqual(shifts.note_of("mail")["text"], "")
        await self.press("Undo", ".toasts")
        await self.until(f"{self.NOTE} === 'Start at 5,000.'")
        # A shift starts while the user writes. What they typed is still there.
        await self.press("Change the note")
        await self.until("document.activeElement.matches('dialog textarea')")
        await self.type("And the spam. ")
        await self.shift("2026-12-31 08:00")
        self.assertIn('"Start at 5,000."', self.team.turns[-1][1])
        await self.js("document.querySelector('dialog [type=submit]').click()")
        await self.until("document.querySelector('dialog [role=alert]').innerText.startsWith('A shift is going on')")
        self.assertIn("And the spam.", await self.js("document.querySelector('dialog textarea').value"))
        self.assertFalse(await self.js("document.querySelector('dialog [type=submit]').disabled"))
        await self.key("Escape")
        await self.until(f"!document.querySelector('dialog') && {self.SECTION}.at(-1).startsWith('A shift is going on')")
        self.assertEqual(shifts.note_of("mail")["text"], "Start at 5,000.")
        await self.say(("master", "DONE: Two more."))
        await self.until(f"{self.SECTION}.includes('Clear the note')")

    LOGIN = "(e => e && [e.getAttribute('aria-checked'), e.checkVisibility()])([...document.querySelectorAll('.manage .sw')].find(e => e.ariaLabel === 'Start stationcrew when I log in'))"
    OFFER = "!!document.querySelector('.worker > .card.made')"

    async def test_what_this_computer_does_for_workers(self) -> None:
        for name, value in (("_works_here", True), ("_command", [sys.executable, "-c", ""])):
            patch = mock.patch.object(at_login, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)
        self.make(on=False)
        await self.workers()
        await self.until("[...document.querySelectorAll('.workers .part')].at(-1)?.innerText === 'This computer' && document.querySelector('.workers > .computer').checkVisibility()")
        await self.item("Mail")
        await self.until("document.querySelector('.worker > .facts')")
        self.assertFalse(await self.js(self.OFFER))
        # Offered when it is switched on, and off until the user wants it.
        await self.press("Switch on")
        await self.until(f"{self.OFFER} && {self.LOGIN}?.[1]")
        self.assertEqual(await self.js(self.LOGIN), ["false", True])
        self.assertEqual((at_login.status()["on"], agents.load_config().get("awake_shifts")), (False, None))
        await self.js("document.querySelector('.worker .sw').focus()")
        self.assertRegex(await self.js("document.getElementById(document.activeElement.getAttribute('aria-describedby')).innerText"), r"^After a restart, no worker starts until stationcrew runs again\..*Before you log in, nothing starts\.")
        await self.key("Space")
        await self.wait_for(lambda: at_login.status()["on"])
        self.assertEqual(await self.js(self.LOGIN), ["true", True])
        self.assertEqual(await self.js("[...document.querySelector('.worker select').options].map(e => e.innerText)"), ["No", "From 8 hours before a shift until it is done", "As long as a worker is on"])
        await self.fill("Stay awake for workers", "before")
        await self.wait_for(lambda: agents.load_config().get("awake_shifts") == "before")
        await self.press("Done")
        await self.until(f"!{self.OFFER}")
        self.assertTrue(await self.js("document.activeElement.matches('.worker')"))
        # Below the list both stay, and in the settings.
        await self.press("Back")
        await self.until(f"{self.LOGIN}?.join() === 'true,true' && document.querySelector('.workers select').value === 'before'")
        with mock.patch.object(at_login, "turn", side_effect=at_login.LoginError("This computer refused it.")):
            await self.press("Start stationcrew when I log in")
            await self.until("document.querySelector('.toasts').innerText.includes('This computer refused it.')")
            self.assertEqual(await self.js(self.LOGIN), ["true", True])
        await self.press("Start stationcrew when I log in")
        await self.wait_for(lambda: not at_login.status()["on"])
        await self.manage("Settings", "Agents")
        await self.until(f"{self.LOGIN}?.join() === 'false,true'")
        self.assertEqual(await self.js("[...document.querySelectorAll('.manage select')].map(e => e.value)"), ["never", "before"])
        # The offer doesn't come back.
        shifts.change(worker_book.turn_off, "mail")
        await self.workers("Mail")
        await self.press("Switch on")
        await self.until(f"{BUTTONS}.at(-1) === 'Switch off'")
        self.assertFalse(await self.js(self.OFFER))

    async def test_where_the_computer_does_not_do_it(self) -> None:
        self.make()
        shown = "document.querySelector('.workers .computer')?.innerText || ''"
        with mock.patch.object(at_login, "status", return_value={"possible": True, "on": True, "blocked": True, "command": "x"}):
            await self.workers()
            await self.until(f"({shown}).includes('switched this off')")
            self.assertEqual(await self.js(self.LOGIN), ["true", True])
        with mock.patch.object(at_login, "_works_here", return_value=False):
            await self.manage("Settings", "Agents")
            await self.workers()
            await self.until(f"({shown}).includes('Add this command to what your system runs when you log in.')")
            self.assertFalse((await self.js(self.LOGIN))[1])
            self.assertEqual(await self.js("document.querySelector('.workers .cmd code').innerText"), launch.command())
            self.assertNotIn("switched this off", await self.js(shown))

    async def test_only_what_is_new(self) -> None:
        self.make()
        await self.workers("Mail")
        await self.press("Change")
        await self.until("document.querySelector('.manage form .sw')")
        self.assertEqual(await self.js("(e => [e.getAttribute('aria-label'), e.getAttribute('aria-checked')])(document.querySelector('.manage form .sw'))"), ["Tell me only if there is something new", "false"])
        await self.js("document.querySelector('.manage form .sw').focus()")
        await self.key("Space")
        await self.press("Save")
        await self.until(f"{FACTS}.some(e => e.join() === 'Tells you,Only if a shift found something new or needs you')")
        self.assertEqual(shifts.detail("mail")["live"]["tell"], "news")
        await self.press("Change")
        await self.until("document.querySelector('.manage form .sw')?.getAttribute('aria-checked') === 'true'")
        await self.press("Back")
        # News, which nobody has read yet, and then a shift without any.
        await self.shift("2026-12-30 08:00", ("master", "DONE: The bank wrote."))
        await self.until(f"{LIST}.includes('Mail · Wed 30 Dec')")
        await self.until("document.title.startsWith('(2)')")  # one in Docs, and this
        await self.shift("2026-12-31 08:00")
        await self.until(f"{LIST}.includes('Mail · Thu 31 Dec')")
        await self.say(("master", "DONE: Two adverts.\nNOTHING NEW"))
        await self.until(f"!{LIST}.includes('Mail · Thu 31 Dec') && {LIST}.includes('Mail · Wed 30 Dec')")
        self.assertTrue(await self.js("document.title.startsWith('(2)')"))
        await self.until(f"{SHIFTS}.join() === 'Thu 31 Dec, 8:00 | Nothing new,Wed 30 Dec, 8:00 | Finished'")
        # Its chat can still be read.
        await self.js("document.querySelector('.shifts button.open').click()")
        await self.until("document.querySelector('.log .ai')?.innerText.includes('Two adverts.')")
        self.assertNotIn("NOTHING NEW", await self.js("document.querySelector('.log').innerText"))

    async def test_a_project_stays_in_the_list(self) -> None:
        """Also if its only chats are earlier shifts, because the worker moved and works elsewhere now."""
        agents.save_config({**agents.load_config(), "projects": [{"id": "p1", "name": "Shop two", "folders": [{"path": self.default, "note": ""}]}]})
        shifts.save(DAILY, None, "p1")
        shifts.change(worker_book.turn_on, "mail", self.clock, timezone.utc)
        await self.shift("2026-12-30 08:00", ("master", "DONE: Once."))
        await self.until(f"{LIST}.includes('Mail · Wed 30 Dec')")
        shifts.save(DAILY, None, "", "mail")
        await self.shift("2026-12-31 08:00", ("master", "DONE: Twice."))
        await self.until(f"{LIST}.includes('Mail · Thu 31 Dec') && !{LIST}.includes('Mail · Wed 30 Dec')")
        self.assertIn("Shop two", await self.js("document.querySelector('#chats').innerText"))

    async def test_many_shifts(self) -> None:
        self.make()
        rows = [{"slot": f"2026-12-{day:02} 08:00", "at": self.clock - (30 - day) * 86400, "state": "done", "over": True, "why": "", "chat": ""} for day in range(1, 30)]
        with shifts.LOCK:
            shifts._path().write_text(json.dumps({"mail": {"settled": self.clock, "shifts": rows}}), encoding="utf-8")
        await self.workers("Mail")
        await self.until(f"{SHIFTS}.length === 20")
        await self.press("Show all 29")
        await self.until(f"{SHIFTS}.length === 29")
        self.assertFalse(await self.js("!!document.querySelector('.shifts button.open')"))  # their chats are gone

    async def test_one_that_fails(self) -> None:
        self.make(task="Try it.")
        for day in ("2026-12-30", "2026-12-31", "2027-01-01"):
            await self.shift(f"{day} 08:00")
            await asyncio.to_thread(lambda: self.team.end(self.team.turn("master"), "", True))
            await asyncio.to_thread(self.team.settle)
        await self.wait_for(lambda: not shifts.book()["mail"]["on"])
        await self.until("document.querySelector('.toasts').innerText.includes('Mail was switched off')")
        bell = "document.querySelector('.att')"
        await self.js(f"{bell}.click()")
        panel = "document.querySelector('.needs')"
        await self.until(f"{panel}?.innerText.includes('three shifts in a row failed')")
        await self.press("Show the worker", ".needs")
        await self.until("document.querySelector('.manage h1').innerText === 'Mail'")
        await self.until(f"{SHOWN}.includes('Switched off, because three shifts in a row failed.')")  # its name comes from the list, so it's there first
        await self.press("Back")
        await self.until(f"{HEADS}.join() === 'Needs you 1'")
        before = await self.js(f"Number({bell}.innerText)")
        await self.js(f"{bell}.click()")
        await self.press("Leave it off", ".needs")
        await self.until(f"Number({bell}.innerText || 0) === {before - 1}")
        await self.until(f"{HEADS}.join() === 'Off 1'", 12)
        self.assertEqual((shifts.book()["mail"]["on"], shifts.book()["mail"]["off"]), (False, ""))

    # --- for everyone -----------------------------------------------------------------

    async def spoken(self) -> list[str]:
        """What a screen reader would find without a name."""
        nodes = (await self.browser.cdp.send("Accessibility.getFullAXTree", {}, self.tab.session))["nodes"]
        known = {node["nodeId"]: node for node in nodes}

        def inside(node: dict[str, Any]) -> bool:
            while node:
                if node.get("name", {}).get("value") in ("Team", "Mail", "New worker", "Post") and node.get("role", {}).get("value") in ("region", "tabpanel", "dialog"):
                    return True
                node = known.get(node.get("parentId", ""))
            return False

        found = [node for node in nodes if not node.get("ignored") and node["role"]["value"] in SPOKEN and inside(node)]
        self.assertGreater(len(found), 5)
        return [f"{node['role']['value']} {node.get('nodeId')}" for node in found if not (node.get("name", {}).get("value") or "").strip() and node["role"]["value"] != "group"]

    WIDE = "[...document.querySelectorAll('.manage *')].filter(e => e.checkVisibility() && !e.closest('.sub') && (e.getBoundingClientRect().right > innerWidth + 1 || e.getBoundingClientRect().left < 0)).map(e => e.className).join()"
    SMALL = "[...document.querySelectorAll('.manage button, .manage input[type=time], .manage input[type=date], .manage select')].filter(e => e.checkVisibility() && !e.matches('.open') && !e.closest('.flow') && e.getBoundingClientRect().height < (e.matches('.sw') ? 24 : 28)).map(e => e.innerText || e.className).join()"

    async def test_names_and_small_windows(self) -> None:
        agents.change_flows(flow_book.save, flow_book.check(MAIL, {"researcher"}))
        self.make(name="Post", task="", flow="answer-mail", times=["08:00", "12:00", "17:30"])
        self.make(name="Averyveryverylongnamewithoutanyspaceinitthatgoesonandonandon", task="word" * 80, project=self.default)
        form = worker_book.check({**DAILY, "name": "Post", "times": ["09:00"]}, self.clock, agents.flows_book(), None, "", None, timezone.utc)
        shifts.change(worker_book.save, form, "post", False, self.clock)
        for worker in ("post", next(one for one in shifts.book() if one != "post")):
            shifts.change_note(worker, "Up to 7.\n" + "y" * 900 + "\nz" * 40, "")
        await self.workers()
        for width in (1440, 320):
            await self.size(width)
            if width == 320:
                await self.until("document.documentElement.scrollWidth <= innerWidth")
            for step in ("list", "Post", "form", "long"):
                if step == "Post":
                    await self.item("Post")
                    await self.until("document.querySelector('.worker .card')")
                    await self.js("document.querySelectorAll('.worker details').forEach(e => { e.open = true; })")
                elif step == "form":
                    await self.press("Change")
                    await self.until("document.querySelector('.manage form')")
                elif step == "long":
                    await self.press("Back")
                    await self.press("Back")
                    await self.item("Averyveryverylongnamewithoutanyspaceinitthatgoesonandonandon")
                    await self.until("document.querySelector('.worker > .facts')")
                with self.subTest(width=width, step=step):
                    self.assertEqual(await self.js(self.WIDE), "")
                    self.assertEqual(await self.js(self.SMALL), "")
                    if step != "long":
                        self.assertEqual(await self.spoken(), [])
            await self.press("Back")
        # The tabs with the arrow keys, and a row with Enter.
        await self.size(1440)
        await self.manage("Team", "Flows")
        await self.js("document.querySelector('#manage-flows').focus()")
        await self.key("ArrowRight")
        await self.until("document.activeElement.id === 'manage-workers' && document.querySelector('.workers .li')")
        await self.js("document.querySelector('.workers .open').focus()")
        await self.key("Enter")
        await self.until("document.querySelector('.worker > .facts')")

    async def test_another_stationcrew_keeps_the_rota(self) -> None:
        self.make()
        await self.workers()
        self.assertNotIn("Another stationcrew", await self.js("document.querySelector('.workers').innerText"))
        with mock.patch.object(self.rota, "hold", return_value=False):
            self.rota.lock, lock = None, self.rota.lock
            await self.until("document.querySelector('.workers').innerText.includes('Another stationcrew on this computer starts the shifts')", 12)
            self.rota.lock = lock
        await self.until("!document.querySelector('.workers').innerText.includes('Another stationcrew')", 12)
        # It holds the rota, but doesn't look.
        with mock.patch.object(self.rota, "round"):
            await asyncio.sleep(0.3)
            self.rota.looked = self.clock - 600
            await self.until("document.querySelector('.workers').innerText.includes('hasn’t looked for due shifts')", 12)

    async def test_a_card_on_the_phone(self) -> None:
        self.make(name="Post")
        phone = await self.phone()
        chat = await self.talk("Two things", ("master", f"SAVEWORKER\n{json.dumps(DAILY)}"), ("master", f"SAVEWORKER\n{json.dumps({'id': 'post', **DAILY, 'name': 'Post', 'times': ['09:00']})}"), ("master", "DONE: Have a look."))
        await phone.size(320, 640)
        await phone.do(f"location.hash = '#/chat/{chat}'")
        cards = "[...document.querySelectorAll('.log .worker-card')].map(e => e.innerText.replace(/\\s+/g, ' '))"
        await phone.until(f"{cards}.length === 2 && {cards}.every(e => e.includes('When'))")
        first, second = await phone.do(cards)
        self.assertIn("Mail Not switched on yet · You can switch it on at your computer.", first)
        self.assertIn("Post A change waits for you Until you decide on your computer, the worker goes on as before.", second)
        self.assertEqual(await phone.do("[...document.querySelectorAll('.worker-card > .row')].map(e => e.innerText.trim()).join()"), "Show the worker,Show the worker")
        self.assertEqual(await phone.do(self.WIDE), "")
        await phone.do("document.querySelectorAll('.worker-card > .row button')[1].click()")
        await phone.until("document.querySelector('.manage h1')?.innerText === 'Post' && document.querySelector('.worker > .facts')")
        self.assertTrue(await phone.do("document.querySelector('#notice').hidden"))

    async def test_on_the_phone(self) -> None:
        self.make(project=self.default)
        self.make(on=False, name="Post")
        shifts.change_note("mail", "Up to 7. " + "x" * 300, "")
        phone = await self.phone()
        rows, buttons = ROWS, BUTTONS
        computer = "!!document.querySelector('.computer')"
        await phone.until("document.querySelectorAll('.cr').length === 4")
        await phone.size(320, 640)
        self.assertEqual(await phone.do("[...document.querySelectorAll('.foot .mg')].map(e => e.getAttribute('aria-label')).join()"), "Workers")
        # A link from a notification leads straight to the worker.
        await phone.do("location.hash = '#/worker/mail'")
        await phone.until("document.querySelector('.manage h1')?.innerText === 'Mail' && document.querySelector('.worker > .facts')")
        self.assertEqual(await phone.do(buttons), ["Start now", "Switch off"])
        self.assertEqual(await phone.do(self.WIDE), "")
        # The note can be read, but not changed.
        self.assertEqual(await phone.do(self.SECTION), ["Up to 7. " + "x" * 300, "Written by you"])
        await phone.do("document.querySelector('.manage .head .ib').click()")
        await phone.until(f"{rows}.length === 2")
        self.assertEqual(await phone.do("[document.querySelector('.manage h1').innerText, document.querySelector('.manage .sub').checkVisibility(), document.querySelectorAll('.manage .own button').length]"), ["Workers", False, 0])
        self.assertFalse(await phone.do(computer))  # that is for the computer to say
        # One that was never on can only be looked at.
        await phone.do("[...document.querySelectorAll('.manage .open')].find(e => e.innerText.startsWith('Post')).click()")
        await phone.until("document.querySelector('.manage h1').innerText === 'Post' && document.querySelector('.worker > .facts')")
        self.assertEqual((await phone.do(buttons), await phone.do("document.querySelector('.worker').innerText.includes('Note for')")), ([], False))
        await phone.do("document.querySelector('.manage .head .ib').click()")
        await phone.do("[...document.querySelectorAll('.manage .open')].find(e => e.innerText.startsWith('Mail')).click()")
        await phone.until(f"{buttons}.length === 2")
        await phone.do("document.querySelectorAll('.manage .own button')[1].click()")
        await self.wait_for(lambda: not shifts.book()["mail"]["on"])
        await phone.until(f"{buttons}.join() === 'Try it now'")
        self.assertNotIn("Undo", await phone.do("document.querySelector('.toasts').innerText"))  # the phone can't switch it on
        await phone.do("document.querySelector('.manage .own button').click()")
        await phone.until("document.querySelector('.manage').hidden && document.querySelector('.log .me')?.innerText.includes(\"Sort today's mail\")")
        # The notification can also be what opens the page.
        await phone.do("history.replaceState(null, '', '#/worker/post')")
        await phone.do("location.reload()")
        await phone.until("document.querySelector('.manage h1')?.innerText === 'Post' && document.querySelector('.worker > .facts') && location.hash === '#/new'")
        # Nothing on the way was refused.
        self.assertTrue(await phone.do("document.querySelector('#notice').hidden"))


# Only what is new here runs, not the tests of flows.
for _name in dir(FlowPageTests):
    if _name.startswith("test_"):
        setattr(WorkerPageTests, _name, None)
del FlowPageTests


if __name__ == "__main__":
    unittest.main()
