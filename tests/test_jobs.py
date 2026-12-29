"""One record per agent: every result and message counts once, late ones are dropped, and no request hangs."""

from __future__ import annotations

import json
import os
import random
import re
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import agents  # noqa: E402
from stationcrew import chats  # noqa: E402
import test_loops  # noqa: E402

STEPS = int(os.environ.get("JOB_STEPS") or 150)
SEED = int(os.environ.get("JOB_SEED") or 7)

# Stands in for a provider: the master hands on what it was told, and the researcher answers.
PROVIDER = r"""
import json, re, sys, time
name, diary = sys.argv[1:]
text = sys.stdin.read()
said = text.rsplit("User message:", 1)[-1].strip()
def note(what):
    with open(diary, "a") as fh: fh.write(json.dumps([name, what, time.time()]) + "\n")
note("start")
if name.startswith("master"):
    answer = "DONE: " + said if "RESULT from" in said else "HANDOFF researcher\nTASK: " + said
else:
    print(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Thinking about " + said}]}}), flush=True)
    for _ in range(200 if "slow" in said else 0):
        note("alive")
        time.sleep(0.05)
    answer = "Answer to " + said
print(json.dumps({"type": "result", "result": answer}), flush=True)
"""


class JobTests(unittest.TestCase):
    _start_agent = test_loops.LoopTests._start_agent
    wait_turns = test_loops.LoopTests.wait_turns
    tearDown = test_loops.LoopTests.tearDown

    def setUp(self) -> None:
        test_loops.LoopTests.setUp(self)
        agents.WORKERS.clear()
        self.addCleanup(agents.WORKERS.clear)

    def _run_turn(self, name: str, prompt: str) -> None:
        """Starts like a real turn, but ends only when end() is called."""
        run = agents.TURN.run
        if not agents.is_current(name, run):
            return
        with self.guard:
            self.turns.append((name, prompt))
            self.open.append((name, run))

    def end(self, turn: tuple[str, str], text: str, failed: bool) -> None:
        """What run_turn does when the process has ended. The turn may have been stopped long ago."""
        name, run = turn
        with agents.lock_for(name):
            state = agents.read_state(name)
            if not agents.is_run(state, run):
                return
            state.update(status="dead" if failed else "idle", last_reply=text, last_error="limit" if failed else None)
            agents.write_state(name, state)
        agents.continue_loop(name, run=run)

    def settle(self) -> None:
        """Wait until every started worker is done. Finishing one can start the next."""
        while workers := [worker for worker in agents.WORKERS.values() if worker.is_alive()]:
            for worker in workers:
                worker.join(timeout=10)
                self.assertFalse(worker.is_alive(), "a turn hangs")

    def test_random_steps_lose_nothing_and_never_hang(self) -> None:
        self.guard, self.open = threading.Lock(), []
        agents.create_agent("tester", "claude", "tester")
        agents.create_agent("implementer", "claude", "implementer")
        dice, count = random.Random(SEED), 0
        self.addCleanup(setattr, agents, "stop_agent", agents.stop_agent)
        agents.stop_agent = lambda name: None  # there is no process
        chat = agents.send_chat(None, "say-0.")["id"]
        self.settle()

        def answer(turn: tuple[str, str], number: int) -> tuple[str, bool]:
            failed = dice.random() < 0.15
            if not turn[0].startswith("master"):
                return f"found-{number}. {dice.choice(['', '', 'STATUS: fix_requested', 'STATUS: fix_done', 'STATUS: passed'])}", failed
            many = "\n\n".join(f"HANDOFF researcher\nTASK: Look {n}" for n in range(dice.randint(2, 4)))
            one = f"HANDOFF {dice.choice(['tester', 'implementer', 'researcher', 'nobody'])}\nTASK: Do it"
            return dice.choice([many, many, one, one, "UPDATE tester\nROLE: tester", "DONE: Fine.", "ASK: Which?\nOPTION: A", "Plain answer"]), failed

        for _ in range(STEPS):
            actions = []
            for _ in range(dice.choice([1, 1, 2, 3])):  # Several things can happen at the same moment.
                count += 1
                what = dice.random()
                if what < 0.70 and self.open:
                    turn = self.open.pop(dice.randrange(len(self.open)))
                    actions.append((self.end, (turn, *answer(turn, count))))
                elif what < 0.92:
                    actions.append((agents.send_chat, (chat, f"say-{count}.")))
                elif what < 0.97:
                    actions.append((agents.stop_chat, (chat,)))
                elif not actions:
                    self.open.clear()  # The processes' output went to the old server.
                    agents.resume_loop()
            workers = [threading.Thread(target=target, args=args) for target, args in actions]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(timeout=20)
                self.assertFalse(worker.is_alive(), "a step hangs")
            self.settle()
            loop = agents.chat_loop(chat)
            if loop:
                waiting = agents.waiting_names(loop)
                self.assertTrue(waiting, f"nobody works on the request: {loop}")
                for name in waiting:
                    self.assertTrue(any(who == name and agents.is_current(name, run) for who, run in self.open), f"{name} never started: {loop}")

        events = chats.read_events(chat)
        told = "\n".join(prompt for name, prompt in self.turns if name.startswith("master"))
        stops = [event["n"] for event in events if event["kind"] == "stopped"]
        results = [re.search(r"found-\d+\.", event["text"])[0] for event in events if event["kind"] == "result"]
        self.assertEqual(len(results), len(set(results)))
        open_now = agents.chat_loop(chat)
        for event in events:
            mark = re.search(r"(found|say)-\d+\.", event["text"]) if event["kind"] in {"result", "user"} else None
            if not mark:
                continue
            seen = told.count(mark[0])
            if event["kind"] == "user":
                self.assertLessEqual(seen, 1, mark[0])
            if not seen and "STATUS: fix_" not in event["text"]:  # A fix cycle passes results on without the master.
                self.assertTrue(open_now or any(n > event["n"] for n in stops), f"{mark[0]} was lost")

    def test_a_message_as_the_master_answers_is_not_lost(self) -> None:
        self.guard, self.open = threading.Lock(), []
        chat = agents.send_chat(None, "Go")["id"]
        self.settle()
        parse = agents.commands.parse_chat_reply

        def slow(text: str):
            agents.send_chat(chat, "One more thing")  # arrives after the answer was taken
            return parse(text)

        with mock.patch.object(agents.commands, "parse_chat_reply", side_effect=slow):
            self.end(self.open.pop(), "DONE: Finished.", False)
        self.settle()
        self.assertEqual([event["text"] for event in chats.read_events(chat)], ["Go", "One more thing", "Finished."])
        self.assertEqual(len(self.turns), 2)
        self.assertIn("One more thing", self.turns[-1][1])
        self.assertIsNotNone(agents.chat_loop(chat))

    def test_a_late_result_of_a_stopped_run_changes_nothing(self) -> None:
        self.guard, self.open = threading.Lock(), []
        self.addCleanup(setattr, agents, "stop_agent", agents.stop_agent)
        agents.stop_agent = lambda name: None
        chat = agents.send_chat(None, "Go")["id"]
        self.settle()
        late = []
        for _ in range(2):
            self.end(self.open.pop(), "HANDOFF researcher\nTASK: Look", False)
            self.settle()
            late.append(self.open.pop())
            if len(late) == 1:
                agents.stop_chat(chat)
                agents.send_chat(chat, "Again")
                self.settle()
        name, run = late[0]
        before = chats.read_events(chat)
        self.end(late[0], "Too late", False)
        self.assertIsNone(agents.read_state(name)["last_reply"])
        agents.continue_loop(name, run=run)
        agents.stop_loop_if_waiting(name, "stopped", run)
        self.assertEqual(chats.read_events(chat), before)
        self.end(late[1], "In time", False)
        self.settle()
        self.assertEqual(chats.read_events(chat)[-1]["text"], "In time")

    def test_reading_while_another_thread_saves(self) -> None:
        agents.start_loop("orchestrator", "Go")
        loop, done = agents.read_loop(), threading.Event()

        def save() -> None:
            while not done.is_set():
                agents.write_loops([loop])

        writer = threading.Thread(target=save)
        writer.start()
        try:
            self.assertTrue(all(agents.read_loops() for _ in range(300)))
        finally:
            done.set()
            writer.join()

    def test_a_saved_request_from_the_version_before_ends_cleanly(self) -> None:
        self.guard, self.open = threading.Lock(), []
        chat = agents.send_chat(None, "Go")["id"]
        self.settle()
        name = agents.add_chat_member(chat, "researcher", "claude", preset="researcher")
        loop = agents.chat_loop(chat)
        del loop["jobs"], loop["run"]
        agents.save_loop({**loop, "waiting_on": None, "batch": {name: None}})
        self.assertEqual(agents.chat_detail(chat)["chat"]["working"]["who"], "master")
        agents.resume_loop()
        self.assertIsNone(agents.chat_loop(chat))
        self.assertEqual(chats.get_chat(chat)["last_outcome"], "interrupted")

    def test_a_new_run_waits_for_the_old_process_and_ignores_its_output(self) -> None:
        agents.run_turn = self._orig["run_turn"]
        diary = self.root / "diary.txt"
        self.addCleanup(setattr, agents, "build_command", agents.build_command)
        agents.build_command = lambda agent, prompt, session: [sys.executable, "-c", PROVIDER, agent["name"], str(diary)]
        end_process = agents.end_process

        def closes_slowly(pid: int) -> None:
            threading.Timer(1.5, end_process, args=(pid,)).start()

        def notes(who: str) -> list[tuple[str, float]]:
            lines = diary.read_text().splitlines() if diary.exists() else []
            return [(what, at) for name, what, at in map(json.loads, lines) if name.startswith(who)]

        def wait(done) -> None:
            until = time.monotonic() + 30
            while not done():
                self.assertLess(time.monotonic(), until, "took too long")
                time.sleep(0.05)

        with mock.patch.object(agents, "end_process", side_effect=closes_slowly):
            chat = agents.send_chat(None, "slow")["id"]
            wait(lambda: ("alive" in [what for what, _ in notes("researcher")]))
            agents.stop_chat(chat)
            agents.send_chat(chat, "quick")
            wait(lambda: not agents.chat_loop(chat))
        for worker in list(agents.WORKERS.values()):
            worker.join(timeout=10)
        begun = [at for what, at in notes("researcher") if what == "start"]
        self.assertEqual(len(begun), 2)
        self.assertLess(max(at for what, at in notes("researcher") if what == "alive"), begun[1])
        events = [(event["kind"], event["text"]) for event in chats.read_events(chat)]
        self.assertEqual([text for kind, text in events if kind == "result"], ["Answer to quick"])
        self.assertIn("Answer to quick", events[-1][1])
        self.assertEqual(agents.read_state(f"researcher-c{chat}")["status"], "idle")
        self.assertEqual(agents.PROCS, {})


if __name__ == "__main__":
    unittest.main()
