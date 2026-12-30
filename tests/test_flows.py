"""Flows: stationcrew goes from step to step, never skips one by itself, and an unclear answer never counts as passed."""

from __future__ import annotations

import json
import os
import random
import re
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import agents, browser, chats, flow_book, flows  # noqa: E402
import test_jobs  # noqa: E402

STEPS = int(os.environ.get("FLOW_STEPS") or 260)
SEED = int(os.environ.get("FLOW_SEED") or 5)
TICKETS = "Here they are.\nITEM: Data for a month | tickets/1.md\n- ITEM: **The file** | tickets/2.md"
PASSED, BACK = "Fine.\n\n**STATUS: passed**", "December lands in January.\nSTATUS: fix_requested"
MAIL = {
    "name": "Answer mail", "about": "Drafts for today's mail",
    "agents": {"clerk": {"role": "mail clerk", "instructions": "You sort mail."}},
    "steps": [
        {"name": "Collect", "agent": "clerk", "does": "Find today's mail.", "list": "email"},
        {"each": "email", "steps": [
            {"name": "Sort", "agent": "clerk", "does": "Decide.", "choices": ["answer", "later"]},
            {"name": "Draft", "agent": "researcher", "does": "Write it.", "when": ["answer"]},
        ]},
        {"name": "Digest", "agent": "clerk", "does": "List all drafts.", "wait": True},
    ],
}
SAVE = "Here it is.\n\nSAVEFLOW\n```json\n" + json.dumps(MAIL, indent=1) + "\n```"


class FlowTests(unittest.TestCase):
    _start_agent = test_jobs.JobTests._start_agent
    wait_turns = test_jobs.JobTests.wait_turns
    tearDown = test_jobs.JobTests.tearDown
    _run_turn = test_jobs.JobTests._run_turn
    end = test_jobs.JobTests.end
    settle = test_jobs.JobTests.settle
    may_be_late = test_jobs.JobTests.may_be_late
    turn = test_jobs.JobTests.turn
    last = test_jobs.JobTests.last
    next_sign = staticmethod(lambda name: "")

    def setUp(self) -> None:
        test_jobs.JobTests.setUp(self)
        self.guard, self.open, self.stopped = threading.Lock(), [], []
        self.addCleanup(setattr, agents, "stop_agent", agents.stop_agent)
        agents.stop_agent = self.stopped.append
        watch = mock.patch.object(agents, "watch_sign_ins")
        watch.start()
        self.addCleanup(watch.stop)

    def start(self) -> str:
        chat = agents.send_chat(None, "invoices as pdf, somehow", str(self.project), flow="build")["id"]
        self.settle()
        return chat

    def say(self, alias: str, text: str, failed: bool = False) -> None:
        self.settle()
        self.end(self.turn(alias), text, failed)
        self.settle()

    def asked(self, chat: str) -> dict:
        jobs = agents.chat_detail(chat)["chat"]["jobs"]
        self.assertEqual([job["state"] for job in jobs], ["asking"], jobs)
        return jobs[0]

    def answer(self, chat: str, text: str) -> None:
        job = self.asked(chat)
        agents.answer_job(chat, job["who"], text, job["asked"])
        self.settle()

    def to_tickets(self) -> str:
        """A flow that has its tickets, with the coder at the first one."""
        chat = self.start()
        self.say("refiner", "Export invoices as PDF, one file per month.")
        self.answer(chat, "Go on")
        self.say("researcher", "The small library is enough.")
        self.say("planner", "# Spec\nOne file per month.")
        self.answer(chat, "ok")
        self.say("planner", TICKETS)
        return chat

    def things(self, chat: str) -> list[dict]:
        return next(step["items"] for step in agents.chat_detail(chat)["flows"][0]["steps"] if step.get("each"))

    def path(self, chat: str) -> list[str]:
        """The steps that were started, such as "code 2"."""
        return [" ".join(str(part) for part in (event["step"], event.get("item"), event.get("again") and "again", event.get("returned") and "back") if part)
                for event in chats.read_events(chat) if event["kind"] == "handoff"]

    def test_a_whole_flow(self) -> None:
        self.assertEqual([agent["name"] for agent in agents.presets()], ["orchestrator", "researcher"])
        self.assertEqual(agents.offered_flows()[0]["new"], ["refiner", "planner", "implementer", "reviewer", "tester"])
        chat = self.start()
        # The agents that were missing are on the team now.
        self.assertEqual({agent["name"] for agent in agents.presets()}, {"orchestrator", "researcher", "refiner", "planner", "implementer", "reviewer", "tester"})
        name, prompt = self.turns[-1]
        self.assertTrue(name.startswith("refiner"))
        self.assertIn("invoices as pdf, somehow", prompt)
        self.say("refiner", "Export invoices as PDF, one file per month.")
        self.assertEqual(self.open, [])  # nobody goes on before the user said OK
        job = self.asked(chat)
        self.assertIn("one file per month", job["text"])
        self.assertEqual(job["options"], ["Go on"])
        self.answer(chat, "Two files per month")
        name, prompt = self.last()
        self.assertTrue(name.startswith("refiner"))
        self.assertIn("Two files per month", prompt)
        self.say("refiner", "Export invoices as PDF, two files per month.")
        self.answer(chat, "go on")
        name, prompt = self.last()
        self.assertTrue(name.startswith("researcher"))
        self.assertIn("two files per month", prompt)
        self.assertNotIn("one file per month", prompt)
        self.assertNotIn("The user adds this", prompt)
        self.say("researcher", "The small library is enough.")
        self.assertIn("The small library is enough.", self.last()[1])
        self.assertIn("Refine, which the user said OK to:\nExport invoices as PDF, two files per month.", self.last()[1])
        self.say("planner", "# Spec\nTwo files.")
        self.answer(chat, "Go on")
        self.say("planner", TICKETS)
        name, prompt = self.last()
        self.assertTrue(name.startswith("implementer"))
        self.assertIn("number 1 of 2:\nData for a month\ntickets/1.md", prompt)
        self.assertIn("# Spec", prompt)
        self.assertEqual([(item["title"], item["state"]) for item in self.things(chat)], [("Data for a month", "open"), ("The file", "open")])
        self.say("implementer", "Written.")
        self.say("reviewer", BACK)
        name, prompt = self.last()
        self.assertTrue(name.startswith("implementer"))
        self.assertIn("Review sent it back to you", prompt)
        self.assertIn("December lands in January.", prompt)
        self.say("implementer", "Fixed.")
        self.say("reviewer", PASSED)
        self.say("tester", PASSED)
        self.assertIn("number 2 of 2:\nThe file", self.last()[1])
        self.assertNotIn("December", self.last()[1])  # the next ticket starts clean
        for who, text in (("implementer", "Written."), ("reviewer", PASSED), ("tester", PASSED)):
            self.say(who, text)
        name, prompt = self.last()
        self.assertTrue(name.startswith("master"))
        self.assertIn("1. Data for a month: done\n2. The file: done", prompt)
        self.say("master", "DONE: It works.")
        detail = agents.chat_detail(chat)
        self.assertEqual((detail["events"][-1]["kind"], detail["events"][-1]["text"]), ("reply", "It works."))
        self.assertEqual((detail["flows"][0]["at"], detail["flows"][0]["active"], detail["flows"][0]["n"]), ("", False, 1))
        self.assertIsNone(detail["chat"]["working"])
        self.assertEqual(self.path(chat), [
            "refine", "refine again", "research", "spec", "tickets", "code 1", "review 1", "code 1 back", "review 1", "test 1", "code 2", "review 2", "test 2",
        ])
        # Everything it found is in files.
        folder = next(path for path in self.project.rglob("*-research.md")).parent
        self.assertEqual(len(list(folder.glob("*.md"))), 13)
        self.assertEqual(self.open, [])

    def test_an_unclear_verdict_never_passes(self) -> None:
        chat = self.to_tickets()
        self.say("implementer", "Written.")
        self.say("reviewer", "Looks good to me.")
        self.assertIn("doesn't say whether it passed", self.last()[1])
        self.say("reviewer", "As I said, it is good.")
        self.assertEqual(self.asked(chat)["options"], ["It passed", "Send it back", "Skip this ticket"])
        self.answer(chat, "Send it back")
        self.assertTrue(self.last()[0].startswith("implementer"))
        self.say("implementer", "Fixed.")
        self.say("reviewer", "STATUS: blocked")
        self.answer(chat, "Look at the file on the desktop")
        name, prompt = self.last()
        self.assertTrue(name.startswith("reviewer"))
        self.assertIn("Look at the file on the desktop", prompt)
        self.say("reviewer", PASSED)
        self.assertTrue(self.last()[0].startswith("tester"))

    def test_after_three_rounds_the_user_decides(self) -> None:
        chat = self.to_tickets()
        for _ in range(3):
            self.say("implementer", "Written.")
            self.say("reviewer", BACK)
        self.say("implementer", "Written.")
        self.say("reviewer", BACK)
        job = self.asked(chat)
        self.assertIn("after 3 rounds", job["text"])
        self.assertIn("December lands in January.", job["text"])
        self.answer(chat, "Try again")
        self.say("implementer", "Written.")
        self.say("reviewer", BACK)  # not asked again at once
        self.say("implementer", "Written.")
        self.say("reviewer", PASSED)
        self.say("tester", BACK)
        self.say("implementer", "Written.")
        self.say("reviewer", BACK)
        self.answer(chat, "Accept it as it is")
        self.assertTrue(self.last()[0].startswith("tester"))
        self.say("tester", PASSED)
        self.say("implementer", "Written.")
        self.say("reviewer", "STATUS: blocked")
        self.answer(chat, "Skip this ticket")
        name, prompt = self.last()
        self.assertTrue(name.startswith("master"))
        self.assertIn("1. Data for a month: done, but the user accepted it with open findings from Review\n2. The file: left out", prompt)

    def test_a_planner_without_a_list(self) -> None:
        chat = self.start()
        self.say("refiner", "Clear.")
        self.answer(chat, "Go on")
        self.say("researcher", "Found.")
        self.say("planner", "Spec.")
        self.answer(chat, "Go on")
        self.say("planner", "First the data, then the file.")
        self.assertIn("had no list", self.last()[1])
        self.say("planner", "ITEM: a short title | the file it is written in")
        self.assertEqual(self.asked(chat)["options"], ["Try again", "Treat it all as one", "There are none"])
        self.answer(chat, "Treat it all as one")
        self.assertIn("number 1 of 1:\nAll of it", self.last()[1])

    def test_writing_while_it_runs(self) -> None:
        chat = self.to_tickets()
        agents.send_chat(chat, "How far are you? And use tabs.")
        self.settle()
        self.assertEqual(len(self.open), 1)  # the coder finishes first
        self.say("implementer", "Written.")
        name, prompt = self.last()
        self.assertTrue(name.startswith("master"))
        self.assertIn("How far are you? And use tabs.", prompt)
        self.assertIn('The step "Code" of ticket 1 of 2, Data for a month is done. "Review" of ticket 1 of 2, Data for a month comes next.', prompt)
        self.say("master", "At the first of two tickets.\n\nFLOW: go on. Check that tabs are used.")
        self.assertEqual([(event["kind"], event["text"], event.get("going")) for event in chats.read_events(chat)][-2], ("reply", "At the first of two tickets.", True))
        name, prompt = self.last()
        self.assertTrue(name.startswith("reviewer"))
        self.assertIn("Check that tabs are used.", prompt)
        # While the user is asked, a message works too, and "go on" means what the button does.
        self.say("reviewer", PASSED)
        self.say("tester", "STATUS: blocked")
        agents.send_chat(chat, "Start the server first")
        self.settle()
        self.say("master", "FLOW: again\nStart the server with npm start.")
        name, prompt = self.last()
        self.assertTrue(name.startswith("tester"))
        self.assertIn("npm start", prompt)
        agents.send_chat(chat, "Never mind this ticket")
        self.say("tester", BACK)
        self.say("master", "FLOW: skip item")
        self.assertIn("number 2 of 2", self.last()[1])
        agents.send_chat(chat, "Stop all that")
        self.say("implementer", "Written.")
        self.say("master", "Stopped. The first ticket is half done.\nFLOW: stop")
        self.assertEqual(self.open, [])
        self.assertIsNone(agents.chat_loop(chat))
        self.assertEqual(chats.get_chat(chat)["last_text"], "Stopped. The first ticket is half done.")
        # It has ended, so the next message is an ordinary request.
        agents.send_chat(chat, "Thanks")
        self.assertTrue(self.last()[1].startswith("Thanks"))

    def test_leaving_out_what_comes_next(self) -> None:
        chat = self.to_tickets()
        self.say("implementer", "Written.")
        agents.send_chat(chat, "No need to test this one")
        self.say("reviewer", PASSED)
        self.assertIn('FLOW: skip (leaves out "Test" of ticket 1 of 2', self.last()[1])
        self.say("master", "FLOW: skip")
        self.assertIn("number 2 of 2", self.last()[1])
        self.assertEqual([(item["state"], item["left"]) for item in self.things(chat)], [("done", ["Test"]), ("open", [])])
        self.say("implementer", "Written.")
        self.say("reviewer", PASSED)
        agents.send_chat(chat, "Is it done?")
        self.say("tester", PASSED)
        self.assertIn("Only your summary is left", self.last()[1])
        self.assertNotIn("FLOW: skip", self.last()[1])
        self.say("master", "Nearly.\nFLOW: skip")
        self.assertIn("1. Data for a month: done, without Test\n2. The file: done", self.last()[1])
        # The next one is asked about another ticket, not the one that is done already.
        chat = self.to_tickets()
        self.say("implementer", "Written.")
        self.say("reviewer", PASSED)
        agents.send_chat(chat, "Leave out the second")
        self.say("tester", PASSED)
        self.say("master", "FLOW: skip item")
        self.assertIn("1. Data for a month: done\n2. The file: left out", self.last()[1])

    def test_the_master_asks_back(self) -> None:
        chat = self.to_tickets()
        agents.send_chat(chat, "Leave some out")
        self.say("implementer", "Written.")
        self.say("master", "ASK: Which ones?\nOPTION: The second")
        self.assertIsNone(agents.chat_loop(chat))
        agents.send_chat(chat, "The second")
        name, prompt = self.last()
        self.assertTrue(name.startswith("master"))
        self.assertIn("The second", prompt)
        self.assertIn("FLOW: go on", prompt)
        self.say("master", "FLOW: go on")
        self.assertTrue(self.last()[0].startswith("reviewer"))
        self.assertEqual(len(agents.chat_detail(chat)["flows"]), 1)

    def test_stopping_and_going_on(self) -> None:
        chat = self.to_tickets()
        self.say("implementer", "Written.")
        old = self.turn("reviewer")
        agents.stop_chat(chat)
        self.end(old, PASSED, False)  # too late
        self.settle()
        self.assertEqual(self.open, [])
        self.assertFalse(agents.chat_detail(chat)["flows"][0]["active"])
        agents.send_chat(chat, "Go on", again=True)
        name, prompt = self.last()
        self.assertTrue(name.startswith("reviewer"))
        self.assertIn("already done", prompt)
        self.say("reviewer", PASSED)
        self.assertTrue(self.last()[0].startswith("tester"))
        self.assertEqual(self.path(chat)[-2:], ["review 1 again", "test 1"])
        self.assertEqual([(flow["n"], flow["active"]) for flow in agents.chat_detail(chat)["flows"]], [(1, True)])

    def test_writing_after_a_stop(self) -> None:
        chat = self.to_tickets()
        self.say("implementer", "Written.")
        agents.stop_chat(chat)
        self.open.clear()
        # Something else first. The flow stays where it is.
        agents.send_chat(chat, "What is a PDF?")
        self.assertIn('was stopped at the step "Review" of ticket 1 of 2, Data for a month', self.last()[1])
        self.say("master", "A kind of file.")
        self.assertEqual(self.open, [])
        agents.send_chat(chat, "ok go on, but use tabs")
        self.say("master", "Sure.\nFLOW: go on\nCheck that tabs are used.")
        name, prompt = self.last()
        self.assertTrue(name.startswith("reviewer"))
        self.assertIn("Check that tabs are used.", prompt)
        self.assertEqual(self.path(chat)[-1], "review 1 again")
        self.assertEqual([(flow["n"], flow["at"], flow["active"]) for flow in agents.chat_detail(chat)["flows"]], [(1, "review", True)])
        agents.stop_chat(chat)
        agents.send_chat(chat, "Forget it")
        self.say("master", "Fine.\nFLOW: stop")
        agents.send_chat(chat, "Hi")
        self.assertEqual(self.last()[1].strip(), "Hi")
        self.assertIsNone(agents.open_flow(chat))

    def test_a_restart_at_every_step(self) -> None:
        chat = self.start()
        answers = iter([
            ("refiner", "Clear.", "Go on"), ("researcher", "Found.", ""), ("planner", "Spec.", "Go on"), ("planner", TICKETS, ""), ("implementer", "Written.", ""), ("reviewer", BACK, ""),
            ("implementer", "Fixed.", ""), ("reviewer", PASSED, ""), ("tester", PASSED, ""), ("implementer", "Written.", ""), ("reviewer", PASSED, ""), ("tester", PASSED, ""),
        ])
        for who, text, said in answers:
            self.open.clear()
            agents.resume_loop()
            self.assertEqual(self.open, [])  # nobody starts by itself
            self.assertEqual([(job["who"], job["state"]) for job in agents.chat_detail(chat)["chat"]["jobs"]], [(who, "stopped")])
            agents.resume_job(chat, who)
            self.settle()
            self.say(who, text)
            if said:
                agents.resume_loop()
                self.answer(chat, said)
        self.assertTrue(self.last()[0].startswith("master"))
        self.open.clear()
        agents.resume_loop()
        self.assertEqual(chats.get_chat(chat)["last_outcome"], "interrupted")
        self.assertEqual(len([step for step in self.path(chat) if not step.endswith("again")]), 12)

    def test_a_failed_step_waits_for_the_user(self) -> None:
        chat = self.to_tickets()
        self.say("implementer", "", True)
        self.assertEqual(self.open, [])
        self.assertEqual([(job["who"], job["state"]) for job in agents.chat_detail(chat)["chat"]["jobs"]], [("implementer", "failed")])
        agents.resume_job(chat, "implementer")
        self.say("implementer", "", True)
        self.assertEqual(agents.give_job(chat, "implementer", "researcher"), "researcher")
        self.settle()
        self.say("researcher", "Written by me.")
        self.say("reviewer", BACK)
        # Whoever took the ticket over goes on with it.
        self.assertTrue(self.last()[0].startswith("researcher"))
        self.say("researcher", "", True)
        agents.skip_job(chat, "researcher")
        name, prompt = self.last()
        self.assertTrue(name.startswith("implementer"))
        self.assertIn("number 2 of 2", prompt)
        self.assertEqual([item["state"] for item in self.things(chat)], ["skipped", "open"])

    def test_an_agent_asks_something_of_its_own(self) -> None:
        chat = self.to_tickets()
        self.say("implementer", "ASK: Which format?\nOPTION: A4")
        self.assertNotIn("decide", self.asked(chat))
        self.answer(chat, "A4")
        self.assertIn("Their answer:\nA4", self.last()[1])
        self.say("implementer", "Written.")
        self.assertTrue(self.last()[0].startswith("reviewer"))

    def test_what_is_in_the_way_of_a_start(self) -> None:
        with self.assertRaisesRegex(agents.AgentError, "Pick one first"), mock.patch.object(agents, "default_folder", return_value=None):
            agents.send_chat(None, "Go", flow="build")
        with self.assertRaisesRegex(agents.AgentError, "no longer exists"):
            agents.send_chat(None, "Go", str(self.project), flow="nothing")
        self.assertEqual(chats.list_chats(), [])
        agents.remove_preset("researcher", True)
        self.assertEqual(agents.offered_flows()[0]["removed"], [{"agent": "researcher", "steps": ["Research"]}])
        with self.assertRaisesRegex(agents.AgentError, "researcher isn't on your team"):
            agents.send_chat(None, "Go", str(self.project), flow="build")
        chat = agents.send_chat(None, "Go", str(self.project), flow="build", instead={"researcher": "planner"})["id"]
        self.settle()
        with self.assertRaisesRegex(agents.AgentError, "still at work"):
            agents.send_chat(chat, "Go", flow="build")
        self.say("refiner", "Clear.")
        self.answer(chat, "Go on")
        self.assertTrue(self.last()[0].startswith("planner"))

    def test_a_flow_that_an_agent_wrote(self) -> None:
        chat = agents.send_chat(None, "Answer my mail every morning", str(self.project), make="new")["id"]
        name, prompt = self.last()
        self.assertTrue(name.startswith("master"))
        for part in ("Answer my mail every morning", "wants a new flow", '"steps": [', "researcher (", "implementer (", "- build: Build a feature"):
            self.assertIn(part, prompt)
        self.say("master", SAVE.replace('"clerk"', '"nobody"', 2).replace("Decide.", ""))
        prompt = self.last()[1]
        self.assertIn('The step "Sort": there is no agent "clerk"', prompt)
        self.assertIn('The step "Sort": "does" is missing.', prompt)
        self.assertIn("SAVEFLOW", prompt.splitlines()[-1])
        self.assertEqual([flow["id"] for flow in agents.offered_flows()], ["build"])
        self.say("master", SAVE)
        self.assertIn("Its id is answer-mail", self.last()[1])
        event = next(event for event in chats.read_events(chat) if event.get("plan"))
        self.assertEqual((event["who"], event["text"], event["plan"]["id"], event["plan"]["version"]), ("master", "Saved the flow Answer mail.", "answer-mail", 1))
        self.assertEqual([step.get("name") or step["each"] for step in event["plan"]["steps"]], ["Collect", "email", "Digest", "Sum up"])
        self.say("master", "DONE: It drafts answers.")
        self.assertEqual(chats.read_events(chat)[0]["makes"], "")
        offer = agents.offered_flows()[0]
        self.assertEqual((offer["id"], offer["new"], offer["runs"], offer["parts"], offer["example"], offer["undo"]), ("answer-mail", ["clerk"], 3, [{"each": "email", "n": 1}], False, False))  # a draft only for some
        # It asks for nothing, so it can start without a word, in any folder.
        chat = agents.send_chat(None, "", str(self.project), flow="answer-mail")["id"]
        self.settle()
        self.assertEqual(chats.get_chat(chat)["title"], "Answer mail")
        self.assertIn("clerk", {agent["name"] for agent in agents.presets()})
        self.assertIn("started this flow without adding anything", self.last()[1])
        self.assertIn("If there are no emails, end it with ITEM: none.", self.last()[1])
        self.say("clerk", "ITEM: Invoice | from Ann\nITEM: Party | from Bob\nITEM: Offer | from Cy")
        self.assertIn("number 1 of 3:\nInvoice\nfrom Ann", self.last()[1])
        self.assertIn("CHOICE: and exactly one of these: answer, later.", self.last()[1])
        self.say("clerk", "CHOICE: Later.")
        self.assertIn("number 2 of 3", self.last()[1])
        self.assertNotIn("Later", self.last()[1])
        self.say("clerk", "It is an invitation.")
        self.assertIn("doesn't say what you chose", self.last()[1])
        self.say("clerk", "CHOICE: maybe")
        job = self.asked(chat)
        self.assertEqual(job["options"], ["answer", "later", "Skip this email"])
        self.answer(chat, "answer")
        self.assertTrue(self.last()[0].startswith("researcher"))
        self.say("researcher", "Dear Bob, I will come.")
        agents.send_chat(chat, "Leave out the offer")
        self.say("clerk", "CHOICE: answer")
        self.assertIn('"Draft" of email 3 of 3, Offer comes next', self.last()[1])
        self.say("master", "FLOW: skip item")
        name, prompt = self.last()
        self.assertTrue(name.startswith("clerk"))
        self.assertIn("What came out for each email:\n1. Invoice: done, Sort chose \"later\"\nCHOICE: Later.", prompt)
        self.assertIn("2. Party: done, Sort chose \"answer\"\nDear Bob, I will come.", prompt)
        self.assertIn("3. Offer: left out", prompt)
        self.say("clerk", "One draft.")
        self.answer(chat, "Go on")
        self.assertIn("The emails:\n1. Invoice: done", self.last()[1])
        self.say("master", "DONE: One draft is ready.")
        run = agents.chat_detail(chat)["flows"][0]
        self.assertEqual([(item["state"], item["off"]) for item in run["steps"][1]["items"]], [("done", ["draft"]), ("done", []), ("skipped", [])])
        self.assertTrue(run["done"])

    def test_the_master_starts_and_changes_a_flow(self) -> None:
        agents.change_flows(flow_book.save, flow_book.check(MAIL, {"researcher"}))
        chat = agents.send_chat(None, "Do my mail. Only from Ann", str(self.project))["id"]
        self.assertIn("STARTFLOW <id>", agents.role_prompt(agents.require_agent(self.last()[0]), "x"))
        self.say("master", "STARTFLOW nothing\nTASK: Go")
        self.assertIn("The flow was not started. This flow no longer exists.", self.last()[1])
        self.say("master", "FLOWS")
        self.assertIn("- answer-mail: Answer mail. Drafts for today's mail", self.last()[1])
        self.say("master", "STARTFLOW answer-mail\nTASK: Only the mail from Ann")
        name, prompt = self.last()
        self.assertTrue(name.startswith("clerk"))
        self.assertIn("in their own words:\nOnly the mail from Ann", prompt)
        note = next(event for event in chats.read_events(chat) if event.get("flow"))
        self.assertEqual((note["kind"], note["flow"], note["task"]), ("note", "Answer mail", "Only the mail from Ann"))
        self.assertEqual([flow["n"] for flow in agents.chat_detail(chat)["flows"]], [note["n"]])
        with self.assertRaisesRegex(agents.AgentError, "Change the flow when it is done"):
            agents.send_chat(chat, "No digest", make="answer-mail")
        # A change is for the next time. This one goes on as it began.
        agents.change_flows(flow_book.save, flow_book.check({**MAIL, "steps": MAIL["steps"][:1]}, {"researcher"}), "answer-mail")
        self.say("clerk", "ITEM: none")
        self.assertIn("There were no emails", self.last()[1])
        self.say("clerk", "Nothing.")
        self.answer(chat, "Go on")
        self.say("master", "DONE: No mail from Ann.")
        self.assertIsNone(agents.chat_loop(chat))
        agents.send_chat(chat, "No digest, please", make="answer-mail")
        prompt = self.last()[1]
        self.assertIn("wants to change the saved flow Answer mail", prompt)
        self.assertIn('"id": "answer-mail"', prompt)
        self.assertEqual(chats.read_events(chat)[-1]["makes"], "Answer mail")
        self.say("master", "SAVEFLOW\n" + json.dumps({"id": "gone", **MAIL}))
        self.assertIn("There is no flow with the id gone", self.last()[1])
        self.say("master", "SAVEFLOW\n" + json.dumps({"id": "answer-mail", **MAIL, "name": "Mail"}))
        self.assertIn("Changed the flow Mail.", self.last()[1])
        self.assertEqual([(flow["name"], flow["version"], flow["undo"]) for flow in agents.offered_flows()][0], ("Mail", 3, True))
        with self.assertRaisesRegex(agents.AgentError, "changed again"):
            agents.change_flows(flow_book.undo, "answer-mail", 2)
        self.assertEqual(agents.change_flows(flow_book.undo, "answer-mail", 3)["name"], "Answer mail")

    def test_a_message_is_needed_if_the_flow_asks_for_one(self) -> None:
        for more in ({"flow": "build"}, {"make": "new"}, {"make": "build"}, {}):
            with self.assertRaisesRegex(agents.AgentError, "message is empty"):
                agents.send_chat(None, " ", str(self.project), **more)
        with self.assertRaisesRegex(agents.AgentError, "no longer exists"):
            agents.send_chat(None, "x", str(self.project), make="nothing")
        self.assertEqual(chats.list_chats(), [])

    def test_what_is_checked_outside_of_a_list(self) -> None:
        flow = flow_book.check({"name": "Write", "project": True, "steps": [
            {"name": "Look", "agent": "researcher", "does": "x"}, {"name": "Write", "agent": "implementer", "does": "x"}, {"name": "Check", "agent": "researcher", "does": "x", "back": "Write", "rounds": 1},
        ]}, {"researcher", "implementer"})
        agents.change_flows(flow_book.save, flow)
        subprocess.run(["git", "-C", str(self.project), "init", "-q"], check=True)
        chat = agents.send_chat(None, "Go", str(self.project), flow="write")["id"]
        self.settle()
        (self.project / "looked.txt").write_text("x", encoding="utf-8")
        self.say("researcher", "Found.")
        for n in (1, 2):
            (self.project / f"new{n}.txt").write_text("x", encoding="utf-8")
            self.say("implementer", "Written.")
            old, new = re.search(r'since "Write" began.*diff ([0-9a-f]{40,}) ([0-9a-f]{40,})', self.last()[1], re.S).groups()
            files = subprocess.run(["git", "-C", str(self.project), "diff", "--name-only", old, new], capture_output=True, text=True, check=True).stdout.split()
            self.assertEqual([file for file in files if not file.startswith(".stationcrew")], ["new1.txt", "new2.txt"][:n])
            self.say("researcher", BACK)
        self.assertIn("after 1 round.", self.asked(chat)["text"])

    def test_only_steps_with_a_browser_get_one(self) -> None:
        chat = self.start()
        with mock.patch.object(browser, "_keep"):
            for alias, has in (("refiner", False), ("researcher", True)):
                given = {}

                def look(agent: dict, prompt: str) -> str:
                    given.update(prompt=self.told(agent, prompt), args=browser.launch_args(agent))
                    raise RuntimeError("far enough")

                self.told = agents.role_prompt
                name, run = self.turn(alias)
                # The run is taken away again: later tests in this thread would count as stopped.
                with mock.patch.object(agents.TURN, "run", run, create=True), mock.patch.object(agents, "role_prompt", side_effect=look), self.assertRaisesRegex(RuntimeError, "far enough"):
                    self._orig["run_turn"](name, "Go")
                self.assertEqual((bool(given["args"]), "web browser that the user watches" in given["prompt"]), (has, has), alias)
                self.assertNotIn("orchestrator can use", given["prompt"])
                self.open.append((name, run))
                self.say(alias, "Clear.")
                if alias == "refiner":
                    self.answer(chat, "Go on")

    def test_the_reviewer_sees_only_this_ticket(self) -> None:
        def git(*args: str) -> str:
            return subprocess.run(["git", "-C", str(self.project), *args], capture_output=True, text=True, check=True).stdout

        git("init", "-q")
        (self.project / ".gitignore").write_text("*.log\n.stationcrew/\n", encoding="utf-8")
        (self.project / "old.txt").write_text("one\n", encoding="utf-8")
        git("add", "old.txt")
        (self.project / "old.txt").write_text("one\ntwo, not saved yet\n", encoding="utf-8")
        before = git("status", "--porcelain=v2", "--branch")
        self.to_tickets()
        self.assertEqual(git("status", "--porcelain=v2", "--branch"), before)  # the user's own work is as it was
        (self.project / "new.txt").write_text("from the ticket\n", encoding="utf-8")
        (self.project / "noise.log").write_text("noise\n", encoding="utf-8")
        self.say("implementer", "Written.")
        name, prompt = self.last()
        self.assertTrue(name.startswith("reviewer"))
        old, new = re.search(r"diff ([0-9a-f]{40,}) ([0-9a-f]{40,})", prompt).groups()
        diff = git("diff", old, new)
        self.assertIn("+from the ticket", diff)
        for other in ("two, not saved yet", "noise"):
            self.assertNotIn(other, diff)
        self.assertEqual(git("diff", "--cached", "--name-only").split(), ["old.txt"])

    def test_without_git_the_reviewer_gets_the_files(self) -> None:
        self.to_tickets()
        with mock.patch.object(agents, "edited_files", side_effect=[["a.py"], []]):
            self.say("implementer", "Written.")
            self.assertIn('Files that were changed since "Code" of this ticket began: a.py.', self.last()[1])
            self.say("reviewer", BACK)
        with mock.patch.object(agents, "edited_files", return_value=["b.py", "a.py"]):
            self.say("implementer", "Fixed.")
        self.assertIn('Files that were changed since "Code" of this ticket began: a.py, b.py.', self.last()[1])

    def test_random_steps_never_skip_one_and_never_hang(self) -> None:
        dice, count = random.Random(SEED), 0
        self.next_sign = lambda name: dice.choice(["", "claude"])
        chat = self.start()

        def reply(name: str) -> str:
            if name.startswith("master"):
                return dice.choice([*["FLOW: go on", "Sure.\nFLOW: go on with care"] * 3, "FLOW: again", "FLOW: skip", "FLOW: skip item", "Fine.", "DONE: Fine.", "ASK: What?", "HANDOFF tester\nTASK: x", *(["FLOW: stop"] if dice.random() < 0.1 else [])])
            if name.startswith("planner"):
                return dice.choice([TICKETS] * 8 + ["Here is the spec.", "ASK: What?"])
            return dice.choice([*[PASSED] * 8, BACK, BACK, "STATUS: blocked", "Nothing", "ASK: Which?\nOPTION: A"])

        for _ in range(STEPS):
            actions = []
            for _ in range(dice.choice([1, 1, 2])):
                count += 1
                what, loop = dice.random(), agents.chat_loop(chat) or {}
                jobs = loop.get("jobs") or {}
                if self.open and what < 0.55:
                    turn = self.open.pop(dice.randrange(len(self.open)))
                    actions.append((self.end, (turn, reply(turn[0]), dice.random() < 0.08)))
                elif jobs and what < 0.85:
                    name, job = next(iter(jobs.items()))
                    alias = agents.require_agent(name)["alias"]
                    actions.append(dice.choice([
                        *[(self.may_be_late, (agents.answer_job, chat, alias, dice.choice([*(job.get("options") or []), "Do it better"]), job.get("asked") or 0))] * 4,
                        (self.may_be_late, (agents.resume_job, chat, alias)), (self.may_be_late, (agents.resume_job, chat, alias)), (self.may_be_late, (agents.stop_job, chat, alias)),
                        (self.may_be_late, (agents.skip_job, chat, alias)), (self.may_be_late, (agents.give_job, chat, alias, dice.choice(["researcher", "tester"]))),
                    ]))
                elif what < 0.88:
                    actions.append((agents.send_chat, (chat, f"say-{count}.")))
                elif what < 0.92:
                    actions.append((agents.go_on_signed_in, ({"claude"},)))
                elif what < 0.93:
                    actions.append((agents.stop_chat, (chat,)))
                elif not actions:
                    self.open.clear()
                    agents.resume_loop()
            workers = [threading.Thread(target=target, args=args) for target, args in actions]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(timeout=20)
                self.assertFalse(worker.is_alive(), "a step hangs")
            self.settle()
            loop = agents.chat_loop(chat)
            if not loop:
                self.open.clear()
                if agents.open_flow(chat):
                    agents.send_chat(chat, "Go on", again=dice.random() < 0.6)
                else:
                    agents.send_chat(chat, "Next", flow="build")
                self.settle()
                loop = agents.chat_loop(chat)
                self.assertTrue(loop and flows.running(loop) or loop, "it did not start")
            if loop.get("signed_out"):
                continue
            states = [job["state"] for job in (loop["jobs"] or {}).values()]
            waiting = agents.waiting_names(loop)
            self.assertTrue(waiting or set(states) & (agents.HELD | {"failed"}), f"nobody works on it: {states} {loop['flow'] and loop['flow']['at']}")
            for name in waiting:
                self.assertTrue(any(who == name and agents.is_current(name, run) for who, run in self.open), f"{name} never started: {loop}")
            self.assertLessEqual(len(waiting), 1)
        self.assertGreater(self.look_back(chat), 0)

    def look_back(self, chat: str) -> int:
        """Every ticket that counts as done was coded, and passed its review and its test after that, unless the user decided otherwise."""
        events, seen = chats.read_events(chat), 0
        starts = [event["n"] for event in events if event.get("flow")] + [10**9]
        runs = {loop["flow"]["n"]: loop["flow"] for loop in agents.read_loops() if loop.get("flow")}
        for start, stop in zip(starts, starts[1:]):
            mine, run = [event for event in events if start <= event["n"] < stop], runs[start]
            # When it is over or stopped, the master can still hand something on, as in any request.
            steps = [event for event in mine if event["kind"] == "handoff" and event.get("step")]
            order = [(event.get("item", 0) if event["step"] in {"code", "review", "test"} else {"refine": -4, "research": -3, "spec": -2, "tickets": -1}[event["step"]]) for event in steps]
            self.assertEqual(order, sorted(order), "a step came too early or too late")
            for number, item in enumerate(run["lists"].get("each-ticket") or [], 1):
                if item["state"] != "done" or item["accepted"]:
                    continue
                fine = set()
                for event in mine:
                    if event.get("item") != number:
                        continue
                    if event["kind"] == "handoff":
                        fine = set() if event["step"] == "code" else fine - {event["step"]}
                    elif event["kind"] == "result" and event["outcome"] == "finished" and flows.verdict(event["text"]) == "passed" or event["kind"] == "answer" and event["text"] == flows.PASSED:
                        fine.add(event["step"])
                fine.discard("code")
                # What was left out is said, never hidden.
                names = {"Review": "review", "Test": "test"}
                self.assertEqual({"review", "test"} - fine, {names[name] for name in item.get("left") or []}, (number, start, item))
                seen += not item.get("left")
        return seen

    def test_random_agents_alone_never_leave_a_step_out(self) -> None:
        """Without anybody else deciding, the only way through a ticket is code, a passed review and a passed test."""
        dice = random.Random(SEED)
        for _ in range(6):
            many = dice.randint(1, 5)
            run, path = flows.begin(flows.READY[0], 1, "Go"), []
            said = {"refine": "x", "research": "x", "spec": "x", "tickets": "\n".join(f"ITEM: {n}" for n in range(many))}
            while flows.running({"flow": run}):
                step, item = run["at"], run["item"] + 1 if flows.this_item(run) else 0
                text = said.get(step) or ("Written." if step == "code" else dice.choice([PASSED, PASSED, BACK, "Nothing"]))
                made = flows.judge(run, text)
                path.append((item, step, flows.verdict(text)))
                if made["go"] == "ask":
                    made = {"go": "next"} if made["kind"] == "ok" else {"go": "back", "more": True}
                run = flows.move(run, made)
            for item in range(1, many + 1):
                mine = [(step, verdict) for number, step, verdict in path if number == item]
                self.assertEqual(mine[0][0], "code")
                self.assertEqual(mine[-1], ("test", "passed"))
                last = max(n for n, one in enumerate(mine) if one[0] == "code")
                self.assertIn(("review", "passed"), mine[last:])
            self.assertEqual([item for item, *_ in path if item], sorted(item for item, *_ in path if item))
            self.assertEqual([item["state"] for item in run["lists"]["each-ticket"]], ["done"] * many)


if __name__ == "__main__":
    unittest.main()
