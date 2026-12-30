"""Flows in the page: starting one from the message box and following it, with stationcrew's own engine and pretend agents."""

from __future__ import annotations

import asyncio
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import agents, chats  # noqa: E402
import test_jobs  # noqa: E402
import test_loops  # noqa: E402
from test_flows import BACK, PASSED, TICKETS  # noqa: E402
from test_outside import DevicePageTests  # noqa: E402

REAL = {name: getattr(agents, name) for name in ("send_chat", "stop_chat", "chat_status")}


class Team:
    """The pretend agents. A turn ends when say() is called."""

    _start_agent, _run_turn, end, settle, turn = test_loops.LoopTests._start_agent, test_jobs.JobTests._run_turn, test_jobs.JobTests.end, test_jobs.JobTests.settle, test_jobs.JobTests.turn
    next_sign = staticmethod(lambda name: "")

    def __init__(self, test: unittest.TestCase) -> None:
        self.guard, self.open, self.turns, self.assertFalse = threading.Lock(), [], [], test.assertFalse

    def say(self, *said: tuple[str, str]) -> None:
        for alias, text in said:
            self.settle()
            self.end(self.turn(alias), text, False)
            self.settle()


class FlowPageTests(DevicePageTests):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        agents.WORKERS.clear()
        self.team = Team(self)
        self.default = str(self.shop())
        for patch in (
            *(mock.patch.object(agents, name, real) for name, real in REAL.items()),
            mock.patch.object(agents, "run_turn", self.team._run_turn), mock.patch.object(agents, "start_agent", self.team._start_agent),
            mock.patch.object(agents, "stop_agent"), mock.patch.object(agents, "watch_sign_ins"), mock.patch.object(agents, "which_runtime", side_effect=lambda runtime: runtime),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        await self.size(1440, 1000)
        await self.js("location.hash = '#/new'")
        await self.until("location.hash === '#/new' && !document.querySelector('[aria-current]')")

    STEPS = "[...document.querySelectorAll('.flow .step')].map(e => [e.querySelector('b').innerText, e.className.split(' ')[1]].join(' '))"
    THINGS = "[...document.querySelectorAll('.thing')].map(e => e.innerText.replace(/\\s+/g, ' ').trim() + (e.getAttribute('aria-pressed') === 'true' ? '*' : ''))"
    FLOW = "document.querySelector('.comp .tools [aria-label=\"Start a flow\"]')"

    async def pick(self) -> None:
        await self.js(f"{self.FLOW}.click()")
        await self.menu("Build a feature")
        await self.until("document.querySelector('.starts').checkVisibility()")

    async def start(self, text: str = "invoices as pdf, somehow") -> str:
        await self.pick()
        await self.js("document.querySelector('.comp textarea').focus()")
        await self.type(text)
        await self.js("document.querySelector('.go').click()")
        await self.until("document.querySelector('.flow .step')")
        await asyncio.to_thread(self.team.settle)
        return (await self.js("location.hash")).rsplit("/", 1)[1]

    async def say(self, *said: tuple[str, str]) -> None:
        await asyncio.to_thread(self.team.say, *said)

    async def answer(self, chat: str, text: str) -> None:
        job = next(job for job in agents.chat_detail(chat)["chat"]["jobs"] if job["state"] == "asking")
        await asyncio.to_thread(agents.answer_job, chat, job["who"], text, job["asked"])

    async def to_tickets(self, tickets: str = TICKETS) -> str:
        chat = await self.start()
        await self.say(("refiner", "Export invoices as PDF, one file per month."))
        await self.answer(chat, "Go on")
        await self.say(("researcher", "The small library is enough."), ("planner", "# Spec\nOne file per month."))
        await self.answer(chat, "ok")
        await self.say(("planner", tickets))
        return chat

    async def test_starting_a_flow(self) -> None:
        box = "document.querySelector('.comp textarea')"
        self.assertIsNone(await self.js("document.querySelector('.starts').checkVisibility() || null"))
        await self.pick()
        said = await self.js("document.querySelector('.starts').innerText")
        for text in ("Build a feature", "5 agent runs, and 3 more for each ticket", "New on your team: Refiner, Reviewer"):
            self.assertIn(text, said)
        self.assertIn("rough", await self.js(f"{box}.placeholder"))
        # It is kept with the message, and can be left out again.
        await self.js("location.reload()")
        await self.until("document.querySelector('.starts')?.checkVisibility()")
        await self.js("document.querySelector('.starts .ib').click()")
        await self.until("!document.querySelector('.starts').checkVisibility()")
        self.assertNotIn("rough", await self.js(f"{box}.placeholder"))
        self.assertIsNone(await self.js("JSON.parse(localStorage['stationcrew.draftFlows']).new || null"))
        chat = await self.start("invoices <b>as pdf</b>")
        self.assertEqual(chats.read_events(chat)[0]["flow"], "Build a feature")
        self.assertIn("Build a feature", await self.js("document.querySelector('.log .me').innerText"))
        self.assertFalse(await self.js("document.querySelector('.starts').checkVisibility()"))
        self.assertIsNone(await self.js("JSON.parse(localStorage['stationcrew.draftFlows']).new || null"))
        # The whole way is there from the start, and only one flow at a time.
        await self.until(f"{self.STEPS}.join() === 'Refine run,Research todo,Write the spec todo,Split into tickets todo,Code todo,Review todo,Test todo,Sum up todo'")
        self.assertTrue(await self.js(f"{self.FLOW}.disabled"))
        self.assertEqual(await self.js(self.THINGS), [])
        self.assertIn("Then waits for your OK", await self.js("document.querySelector('.flow').innerText"))
        await self.say(("refiner", "One file per month."))
        await self.until("document.querySelector('.log .card')")
        self.assertIn("One file per month.", await self.js("document.querySelector('.log .card').innerText"))
        await self.until(f"{self.STEPS}[0] === 'Refine ask'")
        # A change instead of an OK: the same step again.
        await self.js("document.querySelector('.log .card [aria-label=\"Write an answer\"], .log .card button:last-of-type').click()")
        await self.until("document.querySelector('.log .card input[type=text]')")
        await self.type("Two files")
        await self.js("document.querySelector('.log .card .go').click()")
        await self.until(f"{self.STEPS}[0] === 'Refine run'")
        self.assertIn("Two files", self.team.turns[-1][1])
        await self.say(("refiner", "Two files per month."))
        await self.press("Go on", ".log .card")
        await self.until(f"{self.STEPS}.slice(0, 2).join() === 'Refine ok,Research run'")
        flow = await self.js("document.querySelector('.flow').innerText")
        for text in ("Two files per month.", "You answered: Two files", "You said OK", "Round 2"):
            self.assertIn(text, flow)
        self.assertNotIn("One file per month.", flow)
        # Earlier rounds are inside.
        await self.js("document.querySelector('.did-head').click()")
        self.assertIn("One file per month.", await self.js("document.querySelector('.in-out details').textContent"))

    async def test_the_tickets(self) -> None:
        chat = await self.to_tickets()
        await self.until("document.querySelectorAll('.thing').length === 2")
        self.assertIn("2 tickets", await self.js("document.querySelector('.flow').innerText"))
        await self.say(("implementer", "Written."), ("reviewer", BACK))
        # The review comes again once the code is done.
        await self.until(f"{self.STEPS}.slice(4, 7).join() === 'Code run,Review redo,Test todo'")
        self.assertEqual(await self.js("[...document.querySelectorAll('.goback')].map(e => e.innerText)"), ["1×", ""])
        self.assertIn("sent it back to Code once", await self.js("document.querySelectorAll('.step')[5].textContent"))
        self.assertIn("ticket 1 of 2", await self.js("document.querySelector('.work .note').innerText"))
        # An arrow ends at the code, also when a step between is open.
        await self.js("document.querySelectorAll('.did-head')[5].click()")
        ends = "[...document.querySelectorAll('.goback')].map((e, i) => { const at = e.getBoundingClientRect(), [to, from] = [4, 5 + i].map(n => document.querySelectorAll('.did-box')[n].getBoundingClientRect()); return at.top > to.top && at.top < to.bottom && at.bottom > from.top && at.bottom < from.top + 44; })"
        self.assertEqual(await self.js(ends), [True, True])
        await self.say(("implementer", "Fixed."), ("reviewer", PASSED), ("tester", PASSED), ("implementer", "Written."), ("reviewer", "STATUS: blocked"))
        await self.until(f"{self.THINGS}[1]?.endsWith('Working*')")
        await self.until("[...document.querySelectorAll('.log .card button')].some(e => e.innerText === 'Skip this ticket')")
        # The first one can be looked at meanwhile, and stays chosen when the flow goes on.
        await self.js("document.querySelector('.thing').click()")
        await self.until(f"{self.STEPS}.slice(4, 7).join() === 'Code ok,Review ok,Test ok'")
        await self.press("Skip this ticket", ".log .card")
        await self.until(f"{self.STEPS}.at(-1) === 'Sum up run'")
        self.assertEqual(await self.js(self.THINGS), ["1 Data for a month , Finished*", "2 The file , Left out"])
        await self.say(("master", "DONE: One of two **works**."))
        await self.until(f"{self.STEPS}.at(-1) === 'Sum up ok'")
        flow = await self.js("document.querySelector('.flowing').textContent")
        self.assertIn("One of two works.", flow)
        for mark in ("STATUS", "ITEM:", "**"):
            self.assertNotIn(mark, flow)
        self.assertFalse(await self.js(f"{self.FLOW}.disabled"))
        self.assertIsNone(agents.chat_loop(chat))
        # The next flow gets a picture of its own, also when the master had asked something.
        chats.append_event(chat, "user", "you", "And now?")
        chats.append_event(chat, "ask", "master", "What next?", question="What next?", options=[])
        await asyncio.to_thread(agents.send_chat, chat, "Next idea", flow="build")
        await self.until(f"{self.STEPS}[0] === 'Refine run' && document.querySelector('.about').innerText === 'Next idea'")
        self.assertIn("Build a feature", await self.js("[...document.querySelectorAll('.log .me')].at(-1).innerText"))

    async def test_writing_and_stopping_while_it_runs(self) -> None:
        chat = await self.to_tickets()
        await self.until("document.querySelectorAll('.thing').length === 2")
        await asyncio.to_thread(agents.send_chat, chat, "How far are you?")
        await self.say(("implementer", "Written."))
        await self.until("[...document.querySelectorAll('.step')].some(e => e.innerText.includes('Decides what comes next'))")
        await self.say(("master", "At the first one.\nFLOW: go on"))
        await self.until("document.querySelector('.log').innerText.includes('At the first one.')")
        await self.until("document.querySelector('.step.run b')?.innerText === 'Review'")
        self.assertNotIn("FLOW:", await self.js("document.querySelector('.log').innerText"))
        said = await self.js("document.querySelector('.each').innerText")
        self.assertLess(said.index("You: How far are you?"), said.index("Master: At the first one."))
        # A run that failed can be left out here. In other requests the master decides that.
        with mock.patch.object(self.team, "next_sign", return_value=""):
            await asyncio.to_thread(lambda: (self.team.end(self.team.turn("reviewer"), "", True), self.team.settle()))
        await self.until("document.querySelector('.step.fail b')?.innerText === 'Review'")
        await self.press("Go on without it", ".log .card.fail")
        await self.until("document.querySelector('.step.run b')?.innerText === 'Test'")
        self.assertIn("Left out", await self.js("document.querySelectorAll('.each .step')[1].innerText"))
        await self.js("document.querySelector('.comp .ib.box').click()")
        await self.until("!document.querySelector('.step.run')")
        await self.press("Resume", ".log")
        await self.until("document.querySelector('.step.run b')?.innerText === 'Test'")
        # Writing after a stop works like Resume, if the master understands it so. Then it is still the same picture.
        await self.js("document.querySelector('.comp .ib.box').click()")
        await self.until("!document.querySelector('.step.run')")
        await asyncio.to_thread(agents.send_chat, chat, "go on, but use tabs")
        await self.say(("master", "FLOW: go on. Use tabs."))
        await self.until("document.querySelector('.step.run b')?.innerText === 'Test'")
        self.assertIn("You: go on, but use tabs", await self.js("document.querySelector('.each').innerText"))
        self.assertEqual(await self.js("document.querySelectorAll('.flowing select option').length"), 1)
        self.assertNotIn("FLOW:", await self.js("document.querySelector('.log').innerText"))

    async def test_who_does_the_steps_of_a_removed_agent(self) -> None:
        agents.remove_preset("researcher", True)
        await self.js("location.reload()")
        await self.until("document.querySelector('.comp textarea') && document.querySelectorAll('.cr').length")
        await self.pick()
        self.assertIn("Researcher is no longer on your team. Who does Research?", await self.js("document.querySelector('.starts').innerText"))
        await self.js("document.querySelector('.comp textarea').focus()")
        await self.type("Go")
        await self.js("document.querySelector('.go').click()")
        await self.until("document.querySelector('.starts .wrong')?.innerText.includes('Choose who does the steps of Researcher')")
        self.assertEqual(await self.js("document.activeElement.id"), "swap-researcher")
        self.assertEqual(self.team.turns, [])
        await self.js("(() => { const pick = document.querySelector('.starts select'); pick.value = 'planner'; pick.dispatchEvent(new Event('change')); })()")
        await self.js("document.querySelector('.go').click()")
        await self.until("document.querySelector('.flow .step')")
        self.assertIn("Planner", await self.js("document.querySelectorAll('.step')[1].innerText"))

    async def test_without_a_project(self) -> None:
        self.default = None
        await self.js("location.reload()")
        await self.until("document.querySelector('.comp textarea') && document.querySelectorAll('.cr').length")
        await self.until(f"!{self.FLOW}.disabled")
        await self.js(f"{self.FLOW}.click()")
        await self.until("document.querySelector('[role=menuitemradio]')")
        self.assertEqual(await self.js("(e => [e.disabled, e.title])(document.querySelector('[role=menuitemradio]'))"), [True, "This flow needs a project"])

    async def test_a_flow_from_the_phone(self) -> None:
        phone = await self.phone()
        await phone.do("location.hash = '#/chat/1'")
        await phone.until("document.querySelector('.log')?.childElementCount && !document.querySelector('.comp .tools [aria-label=\"Start a flow\"]').disabled")
        await phone.do("document.querySelector('.comp .tools [aria-label=\"Start a flow\"]').click()")
        await phone.until("document.querySelector('[role=menuitemradio]')")
        await phone.do("document.querySelector('[role=menuitemradio]').click()")
        await phone.until("document.querySelector('.starts').checkVisibility()")
        inside = "[...document.querySelectorAll('.comp *, .flowing *')].filter(e => e.checkVisibility() && (e.getBoundingClientRect().right > innerWidth + 1 || e.getBoundingClientRect().left < 0)).map(e => e.className).join()"
        await phone.size(320, 640)
        self.assertEqual(await phone.do(inside), "")
        await self.write_on(phone, "invoices as pdf")
        await phone.until("document.querySelector('.log').innerText.includes('Refiner')")
        await asyncio.to_thread(self.team.settle)
        await self.say(("refiner", "Clear."))
        await self.answer("1", "Go on")
        await self.say(("researcher", "Found."), ("planner", "Spec."))
        await self.answer("1", "Go on")
        await self.say(("planner", "\n".join(f"ITEM: Ticket with a rather long name, number {n} | t/{n}.md" for n in range(1, 41))))
        for _ in range(20):
            await self.say(("implementer", "Written."), ("reviewer", PASSED), ("tester", PASSED))
        await phone.do("document.querySelector('.tooling button[aria-label=Flow]').click()")
        await phone.until("document.querySelectorAll('.thing').length === 40 && document.querySelector('.thing.run')?.innerText.startsWith('21')")
        for width, height in ((320, 640), (390, 844), (844, 390)):
            await phone.size(width, height)
            self.assertEqual(await phone.do(inside), "", width)
            # The current ticket is in view in the long list.
            self.assertTrue(await phone.do("(() => { const a = document.querySelector('.thing.run').getBoundingClientRect(), b = document.querySelector('.things').getBoundingClientRect(); return a.top >= b.top - 1 && a.bottom <= b.bottom + 1; })()"), width)
            self.assertGreaterEqual(await phone.do("Math.min(...[...document.querySelectorAll('.thing, .did-head')].map(e => e.getBoundingClientRect().height))"), 40)
        # The arrows and icons are pictures, so the words are there too.
        self.assertIn("can use the browser", await phone.do("document.querySelectorAll('.each .step')[0].textContent"))
        self.assertIn("can send it back to Code", await phone.do("document.querySelectorAll('.each .step')[1].textContent"))


# Only what is new here runs, not the tests of the pages themselves.
for _name in dir(DevicePageTests):
    if _name.startswith("test_"):
        setattr(FlowPageTests, _name, None)
del DevicePageTests


if __name__ == "__main__":
    unittest.main()
