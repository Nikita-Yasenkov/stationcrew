"""One record per agent: every result and message counts once, late ones are dropped, and no request hangs."""

from __future__ import annotations

import json
import os
import random
import re
import subprocess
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

HANGS = r"""
import json, subprocess, sys, time
name, mode = sys.argv[1:]
text = sys.stdin.read()
def out(**e): print(json.dumps(e), flush=True)
out(type="assistant", message={"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "npm test"}}]})
if "no sign of life" in text or mode == "fine":
    out(type="result", result="DONE: went on" if name.startswith("master") else "Went on")
elif mode == "leaves":  # a program it started keeps the output open
    out(type="result", result="DONE: ready")
    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(15)"], stdin=subprocess.DEVNULL, cwd=sys.prefix)
elif mode == "busy":
    for n in range(30):
        time.sleep(0.1); out(type="assistant", message={"content": [{"type": "text", "text": "Still at it"}]})
    out(type="result", result="DONE: slow but fine")
elif name.startswith("master") and mode == "job":
    out(type="result", result="DONE: ok" if "RESULT from" in text else "HANDOFF researcher\nTASK: Look")
else:
    time.sleep(60)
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

    def may_be_late(self, act, *args) -> None:
        """The random steps also press buttons that no longer fit."""
        try:
            act(*args)
        except agents.AgentError:
            pass

    def begin(self, reply: str) -> str:
        """A chat whose master has just given out work."""
        self.guard, self.open = threading.Lock(), []
        self.stopped: list[str] = []
        self.addCleanup(setattr, agents, "stop_agent", agents.stop_agent)
        agents.stop_agent = self.stopped.append
        chat = agents.send_chat(None, "Go")["id"]
        self.settle()
        self.end(self.open.pop(), reply, False)
        self.settle()
        return chat

    def turn(self, alias: str) -> tuple[str, str]:
        """Take the newest open turn of an agent."""
        found = next(turn for turn in reversed(self.open) if turn[0].startswith(f"{alias}-c"))
        self.open.remove(found)
        return found

    def last(self) -> tuple[str, str]:
        self.settle()
        return self.turns[-1]

    THREE = "\n\n".join(f"HANDOFF researcher\nTASK: Part {n}" for n in (1, 2, 3))

    def test_one_agent_stops_and_goes_on_while_the_others_work(self) -> None:
        chat = self.begin(self.THREE)
        old = self.turn("researcher-2")
        state = agents.read_state(old[0])
        agents.write_state(old[0], {**state, "last_reply": "Half of it"})
        agents.stop_job(chat, "researcher-2")
        detail = agents.chat_detail(chat)["chat"]
        self.assertEqual([item["who"] for item in detail["working"]["all"]], ["researcher", "researcher-3"])
        self.assertEqual(detail["jobs"], [{"who": "researcher-2", "state": "stopped", "restarted": False}])
        self.assertEqual(chats.read_events(chat)[-1]["outcome"], "stopped")
        with self.assertRaisesRegex(agents.AgentError, "moved on"):
            agents.stop_job(chat, "researcher-2")
        for alias in ("researcher", "researcher-3"):
            self.end(self.turn(alias), f"{alias} is done", False)
        self.settle()
        # Nobody works, and the master is not woken before the user decides.
        self.assertEqual(self.open, [])
        self.assertIsNone(agents.chat_detail(chat)["chat"]["working"])
        agents.resume_job(chat, "researcher-2")
        name, prompt = self.last()
        self.assertTrue(name.startswith("researcher-2"))
        self.assertIn("Part 2", prompt)
        self.assertIn("already done", prompt)
        self.end(old, "Late", False)
        self.end(self.turn("researcher-2"), "Second half", False)
        name, prompt = self.last()
        self.assertTrue(name.startswith("master"))
        for part in ("researcher is done", "researcher-3 is done", "Second half", "All 3"):
            self.assertIn(part, prompt)
        self.assertNotIn("Late", prompt)

    def test_a_task_can_be_given_away_or_left_out(self) -> None:
        agents.create_agent("implementer", "claude", "implementer", parallel=False)
        agents.create_agent("planner", "claude", "planner")
        chat = self.begin(self.THREE)
        self.end(self.turn("researcher"), "Got this far", True)
        with self.assertRaisesRegex(agents.AgentError, "same time"):
            agents.give_job(chat, "researcher", "implementer")
        with self.assertRaisesRegex(agents.AgentError, "already has"):
            agents.give_job(chat, "researcher", "researcher")
        self.assertEqual(agents.give_job(chat, "researcher", "planner"), "planner")
        name, prompt = self.last()
        self.assertTrue(name.startswith("planner"))
        for part in ("Part 1", "Got this far", "half changed"):
            self.assertIn(part, prompt)
        agents.stop_job(chat, "researcher-3")
        self.end(self.turn("planner"), "Finished it", False)
        self.end(self.turn("researcher-2"), "Fine", False)
        with self.assertRaises(agents.AgentError):
            agents.skip_job(chat, "researcher-2")
        agents.skip_job(chat, "researcher-3")
        name, prompt = self.last()
        self.assertTrue(name.startswith("master"))
        for part in ("after researcher did not finish it", "Finished it", "go on without this result", "Part 3"):
            self.assertIn(part, prompt)
        self.assertEqual([event["text"] for event in chats.read_events(chat) if event["kind"] == "note"], ["You gave researcher's task to planner.", "The team goes on without researcher-3."])

    def test_a_message_reaches_the_master_when_everyone_left_is_stopped(self) -> None:
        chat = self.begin("HANDOFF researcher\nTASK: Look around")
        agents.stop_job(chat, "researcher")
        agents.send_chat(chat, "Forget that")
        name, prompt = self.last()
        self.assertTrue(name.startswith("master"))
        self.assertIn("Forget that", prompt)
        self.assertIn("Look around", prompt)
        with self.assertRaises(agents.AgentError):
            agents.resume_job(chat, "researcher")

    def test_a_restart_keeps_the_request_and_starts_nobody(self) -> None:
        chat = self.begin(self.THREE)
        self.end(self.turn("researcher"), "Done before", False)
        agents.stop_job(chat, "researcher-2")
        self.open.clear()
        before = len(self.turns)
        for _ in range(2):  # and once more
            agents.resume_loop()
        self.settle()
        self.assertEqual(len(self.turns), before)
        detail = agents.chat_detail(chat)["chat"]
        self.assertEqual([(item["who"], item["restarted"]) for item in detail["jobs"]], [("researcher-2", False), ("researcher-3", True)])
        self.assertEqual(detail["last_outcome"], "interrupted")
        for alias in ("researcher-2", "researcher-3"):
            agents.resume_job(chat, alias)
            self.settle()
            self.end(self.turn(alias), f"{alias} later", False)
        prompt = self.last()[1]
        for part in ("Done before", "researcher-2 later", "researcher-3 later"):
            self.assertIn(part, prompt)

    def test_a_process_left_from_before_a_restart_is_ended_and_no_other(self) -> None:
        chat = self.begin("HANDOFF researcher\nTASK: Look")
        name = f"researcher-c{chat}"
        for made, ended in (("someone else", False), (None, True)):
            group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
            proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], **group)
            try:
                real = agents.process_made(proc.pid)
                self.assertTrue(real)
                self.assertEqual(real, agents.process_made(proc.pid))
                agents.write_state(name, {**agents.read_state(name), "status": "busy", "pid": proc.pid, "pid_made": made or real})
                agents.resume_loop()
                if ended:
                    proc.wait(timeout=10)
                    self.assertIsNone(agents.process_made(proc.pid))
                else:
                    time.sleep(0.5)
                    self.assertIsNone(proc.poll())
            finally:
                proc.kill()
                proc.wait()

    def hanging(self, mode: str, seconds: float = 1.0) -> str:
        """Start a chat with real processes that hang in the given way."""
        agents.run_turn = self._orig["run_turn"]
        for name, value in (("LOOK_SECONDS", 0.2), ("SILENT_SECONDS", seconds), ("build_command", lambda agent, prompt, session: [sys.executable, "-c", HANGS, agent["name"], mode])):
            patch = mock.patch.object(agents, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.end_all)
        return agents.send_chat(None, "Go")["id"]

    def end_all(self) -> None:
        """A failed test must not leave agents behind for the next one."""
        for name in list(agents.PROCS):
            agents.stop_agent(name)
        for worker in list(agents.WORKERS.values()):
            worker.join(timeout=10)

    def wait(self, done, seconds: float = 20):
        until = time.monotonic() + seconds
        while not (got := done()):
            self.assertLess(time.monotonic(), until, "took too long")
            time.sleep(0.05)
        return got

    def silent(self, chat: str) -> list[dict]:
        working = agents.chat_detail(chat)["chat"]["working"]
        return [item for item in (working or {}).get("all", []) if item.get("silent")]

    def finished(self, chat: str) -> str:
        self.wait(lambda: not agents.chat_loop(chat))
        for worker in list(agents.WORKERS.values()):
            worker.join(timeout=10)
        self.assertEqual((agents.PROCS, agents.LIFE), ({}, {}))
        return chats.read_events(chat)[-1]["text"]

    def test_a_silent_agent_is_noticed_and_restarted(self) -> None:
        chat = self.hanging("job")
        found = self.wait(lambda: self.silent(chat))
        self.assertEqual([(item["who"], item["doing"]) for item in found], [("researcher", "Bash: npm test")])
        agents.keep_waiting(chat, "researcher")
        self.assertEqual(self.silent(chat), [])
        self.wait(lambda: self.silent(chat))
        agents.sign_of_life(f"researcher-c{chat}")  # the browser tools do this
        self.assertEqual(self.silent(chat), [])
        self.wait(lambda: self.silent(chat))
        agents.restart_agent(chat, "researcher")
        self.assertEqual(self.finished(chat), "ok")
        self.assertEqual([event["text"] for event in chats.read_events(chat) if event["kind"] == "result"], ["researcher was stopped.", "Went on"])

    def test_a_silent_master_is_restarted(self) -> None:
        chat = self.hanging("hang")
        self.assertEqual([item["who"] for item in self.wait(lambda: self.silent(chat))], ["master"])
        agents.restart_agent(chat, "master")
        self.assertEqual(self.finished(chat), "went on")

    def test_the_end_of_a_stopped_run_does_not_hurt_the_next_one(self) -> None:
        """The old process can end at the very moment the agent starts again."""
        chat = self.hanging("job")
        self.wait(lambda: self.silent(chat))
        old, real = agents.WORKERS[f"researcher-c{chat}"], agents.start_agent

        def start(name: str, **more) -> None:
            real(name, **more)
            old.join(timeout=10)  # its end is written down between the start and the new run

        with mock.patch.object(agents, "start_agent", start), mock.patch.object(agents, "stop_agent", self.stop_quietly):
            agents.restart_agent(chat, "researcher")
        self.finished(chat)
        self.assertEqual([event["text"] for event in chats.read_events(chat) if event["kind"] == "result"][-1], "Went on")

    def stop_quietly(self, name: str) -> None:
        """Marks the agent as stopped, and ends the process only when the agent starts again."""
        proc = agents.PROCS.pop(name)
        with agents.lock_for(name):
            state = agents.read_state(name)
            state.update(status="stopped", pid=None, busy_since=None)
            agents.write_state(name, state)
        threading.Timer(0.3, agents.end_process, (proc.pid,)).start()

    def test_a_silent_agents_task_can_be_given_away(self) -> None:
        agents.create_agent("planner", "claude", "planner")
        chat = self.hanging("job")
        self.wait(lambda: self.silent(chat))
        agents.give_job(chat, "researcher", "planner")
        self.assertEqual([item["who"] for item in self.wait(lambda: self.silent(chat))], ["planner"])
        agents.stop_chat(chat)
        self.assertEqual(self.finished(chat), "You stopped this.")

    def test_silent_agents_restart_by_themselves_only_when_switched_on_and_once(self) -> None:
        agents.set_restart_silent(True)
        chat = self.hanging("job")
        self.assertEqual(self.finished(chat), "ok")
        self.assertTrue(any("was restarted" in event["text"] for event in chats.read_events(chat) if event["kind"] == "note"))
        # One that hangs again is left to the user.
        with mock.patch.object(agents, "HUNG", "Go on."):
            again = agents.send_chat(None, "Go")["id"]
            self.wait(lambda: any(event["kind"] == "note" for event in chats.read_events(again)))
            self.wait(lambda: self.silent(again))
            time.sleep(1.5)
            self.assertEqual(sum(event["kind"] == "note" for event in chats.read_events(again)), 1)
            agents.stop_chat(again)
        self.finished(again)

    def test_a_long_run_that_still_works_is_not_flagged(self) -> None:
        chat = self.hanging("busy")
        seen = []
        while agents.chat_loop(chat):
            seen += self.silent(chat)
            time.sleep(0.05)
        self.assertEqual((seen, self.finished(chat)), ([], "slow but fine"))

    def test_a_program_the_agent_left_running_does_not_hold_the_chat(self) -> None:
        started = time.monotonic()
        chat = self.hanging("leaves", 60)
        self.assertEqual(self.finished(chat), "ready")
        self.assertLess(time.monotonic() - started, 10)

    def test_time_asleep_does_not_count(self) -> None:
        life = {"run": None, "silent": 0.0}
        agents.count_silence("researcher", life, time.monotonic() - 8 * 3600)
        self.assertLessEqual(life["silent"], agents.LOOK_SECONDS * 2)

    def test_the_card_can_name_the_files_an_agent_edited(self) -> None:
        chat = self.begin("HANDOFF researcher\nTASK: Look")
        name = f"researcher-c{chat}"
        inside = agents.require_agent(name)["cwd"] / "src" / "a b.ts"
        for line in ("YOU: before", "tool: Edit: old.py", "YOU: Look", "tool: Read: seen.py", f"tool: Write: {inside}", "tool: Edit: one.py, two.py", "tool: Edit: one.py"):
            agents.append_log(name, f"[10:20:30] {line}")
        self.end(self.turn("researcher"), "", True)
        self.assertEqual(next(event for event in chats.read_events(chat) if event["kind"] == "result")["files"], [os.path.join("src", "a b.ts"), "one.py", "two.py"])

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
                jobs = (agents.chat_loop(chat) or {}).get("jobs") or {}
                if what < 0.30 and jobs:
                    alias = agents.require_agent(dice.choice(list(jobs)))["alias"]
                    actions.append(dice.choice([
                        (self.may_be_late, (agents.stop_job, chat, alias)), (self.may_be_late, (agents.resume_job, chat, alias)), (self.may_be_late, (agents.skip_job, chat, alias)),
                        (self.may_be_late, (agents.give_job, chat, alias, dice.choice(["researcher", "tester", "implementer"]))),
                    ]))
                elif what < 0.75 and self.open:
                    turn = self.open.pop(dice.randrange(len(self.open)))
                    actions.append((self.end, (turn, *answer(turn, count))))
                elif what < 0.92:
                    actions.append((agents.send_chat, (chat, f"say-{count}.")))
                elif what < 0.95:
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
                stopped = [job for job in (loop["jobs"] or {}).values() if job["state"] == "stopped"]
                self.assertTrue(waiting or stopped, f"nobody works on the request: {loop}")
                for name in waiting:
                    self.assertTrue(any(who == name and agents.is_current(name, run) for who, run in self.open), f"{name} never started: {loop}")

        events = chats.read_events(chat)
        told = "\n".join(prompt for name, prompt in self.turns if name.startswith("master"))
        # A failed result also counts when it was handed to whoever tried again.
        handed = "\n".join(prompt for name, prompt in self.turns if not name.startswith("master"))
        stops = [event["n"] for event in events if event["kind"] == "stopped"]
        results = [re.search(r"found-\d+\.", event["text"])[0] for event in events if event["kind"] == "result" and event["outcome"] in {"finished", "failed"}]
        self.assertEqual(len(results), len(set(results)))
        open_now = agents.chat_loop(chat)
        for event in events:
            mark = re.search(r"(found|say)-\d+\.", event["text"]) if event["kind"] in {"result", "user"} else None
            if not mark:
                continue
            seen = told.count(mark[0])
            if event["kind"] == "user":
                self.assertLessEqual(seen, 1, mark[0])
            if not seen and mark[0] not in handed:  # A fix cycle passes results on without the master.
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
