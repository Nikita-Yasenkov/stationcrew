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
from stationcrew import providers  # noqa: E402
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
elif mode == "asks" and not name.startswith("master"):
    out(type="result", result="Used CSV" if "Their answer:\nCSV" in text else "ASK: Which format?\nOPTION: CSV")
elif mode == "signed":  # the file says who is signed out
    import pathlib
    if pathlib.Path(name.split("-")[0] + ".out").exists():
        out(type="result", is_error=True, result="Not logged in"); sys.exit(1)
    out(type="result", result=("DONE: ok" if "RESULT from" in text else "HANDOFF researcher\nTASK: Look") if name.startswith("master") else "Looked")
elif mode == "leaves":  # a program it started keeps the output open
    out(type="result", result="DONE: ready")
    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(15)"], stdin=subprocess.DEVNULL, cwd=sys.prefix)
elif mode == "busy":
    for n in range(30):
        time.sleep(0.1); out(type="assistant", message={"content": [{"type": "text", "text": "Still at it"}]})
    out(type="result", result="DONE: slow but fine")
elif name.startswith("master") and mode in ("job", "asks"):
    out(type="result", result="DONE: ok" if "RESULT from" in text else "HANDOFF researcher\nTASK: Look")
else:
    time.sleep(60)
"""

# Like Claude Code: it stays open while a command it started in the background runs, and then takes one more turn.
LEAVES = r"""
import json, pathlib, subprocess, sys
name, who, first, then, seconds, kind = sys.argv[1:]
text = sys.stdin.read()
def out(**e): print(json.dumps(e), flush=True)
def tasks(*items): out(type="system", subtype="background_tasks_changed", tasks=list(items))
out(type="system", subtype="init", session_id="s1")
if not name.startswith(who):
    out(type="result", result="DONE: ok" if "RESULT from" in text else "HANDOFF researcher\nTASK: Look")
elif "Their answer:" in text:
    out(type="result", result="Used it")
else:
    child = subprocess.Popen([sys.executable, "-c", f"import time; time.sleep({seconds})"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    pathlib.Path(name + ".pid").write_text(str(child.pid))
    if kind != "old": tasks({"task_id": "b1", "task_type": kind, "description": "Start the app server"})
    out(type="result", result=first)
    child.wait()
    if kind != "old": tasks()
    out(type="system", subtype="init", session_id="s1")
    out(type="assistant", message={"content": [{"type": "text", "text": then}]})
    out(type="result", result=then, origin={"kind": "task-notification"})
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
            state.update(status="dead" if failed else "idle", last_reply=text, last_error="limit" if failed else None, signed_out=self.next_sign(name) if failed else "")
            agents.write_state(name, state)
        agents.continue_loop(name, run=run)

    next_sign = staticmethod(lambda name: "")  # the provider that is signed out, for a run that fails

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

    def questions(self, chat: str) -> dict[str, dict]:
        return {job["who"]: job for job in agents.chat_detail(chat)["chat"]["jobs"] if job["state"] == "asking"}

    def test_two_agents_ask_while_a_third_works(self) -> None:
        chat = self.begin(self.THREE)
        self.assertIn("a line that starts with ASK:", agents.role_prompt(agents.require_agent(f"researcher-c{chat}"), "x"))
        self.end(self.turn("researcher"), "I looked around.\n\n**ASK:** Which **format**?\nOPTION: CSV\nOPTION: Excel", False)
        self.end(self.turn("researcher-2"), "Both work.\nOPTION: Fast\nOPTION: Safe", False)  # without the marker
        asked = self.questions(chat)
        self.assertEqual([(who, job["text"], job["options"]) for who, job in asked.items()], [("researcher", "Which **format**?", ["CSV", "Excel"]), ("researcher-2", "Both work.", ["Fast", "Safe"])])
        self.assertEqual([item["who"] for item in agents.chat_detail(chat)["chat"]["working"]["all"]], ["researcher-3"])
        agents.answer_job(chat, "researcher", "CSV", asked["researcher"]["asked"])
        name, prompt = self.last()
        self.assertEqual(name, f"researcher-c{chat}")
        for part in ("Which **format**?", "- Excel", "Their answer:\nCSV", "Part 1"):
            self.assertIn(part, prompt)
        with self.assertRaises(agents.AgentError):  # a second page
            agents.answer_job(chat, "researcher", "Excel", asked["researcher"]["asked"])
        # It asks once more. The answer to its first question no longer counts.
        self.end(self.turn("researcher"), "ASK: Which separator?", False)
        with self.assertRaisesRegex(agents.AgentError, "already answered"):
            agents.answer_job(chat, "researcher", "Excel", asked["researcher"]["asked"])
        self.end(self.turn("researcher-3"), "Done with three", False)
        self.settle()
        self.assertTrue(self.turns[-1][0].startswith("researcher"), "the master waits for the answers")
        # A restart keeps the questions.
        agents.resume_loop()
        self.assertEqual(set(self.questions(chat)), {"researcher", "researcher-2"})
        # Whoever takes over knows what the user already said.
        agents.create_agent("planner", "claude", "planner")
        agents.give_job(chat, "researcher", "planner")
        for part in ("Which **format**?", "CSV", "Which separator?", "Part 1"):
            self.assertIn(part, self.last()[1])
        self.end(self.turn("planner"), "Planned", False)
        agents.answer_job(chat, "researcher-2", "Safe", asked["researcher-2"]["asked"])
        self.settle()
        self.end(self.turn("researcher-2"), "Did it safely", False)
        name, prompt = self.last()
        self.assertTrue(name.startswith("master"))
        for part in ("Planned", "Did it safely", "Done with three"):
            self.assertIn(part, prompt)

    def test_a_question_can_be_left_open(self) -> None:
        # The team goes on without it.
        chat = self.begin("HANDOFF researcher\nTASK: Look around")
        self.end(self.turn("researcher"), "ASK: Where?", False)
        agents.skip_job(chat, "researcher")
        name, prompt = self.last()
        self.assertTrue(name.startswith("master"))
        for part in ("go on without this result", "Look around", "ASK: Where?"):
            self.assertIn(part, prompt)
        # A message to the master is read at once, together with the question.
        self.end(self.turn("master"), "HANDOFF researcher\nTASK: Look again", False)
        self.settle()
        self.end(self.turn("researcher"), "ASK: Where exactly?", False)
        asked = self.questions(chat)["researcher"]["asked"]
        agents.send_chat(chat, "In the garden")
        for part in ("In the garden", "Where exactly?", "Look again"):
            self.assertIn(part, self.last()[1])
        self.assertEqual(self.questions(chat), {})
        with self.assertRaises(agents.AgentError):
            agents.answer_job(chat, "researcher", "Here", asked)

    def test_what_counts_as_a_question(self) -> None:
        find = agents.commands.find_question
        self.assertEqual(find("Some notes\n> **ASK:** Now?\nOr later?"), "Now?\nOr later?")
        for text in ("The master writes ASK: and the question.", "```\nASK: Now?\n```", "`ASK:` is the marker", "Task: done", "ASKED: yes"):
            self.assertEqual(find(text), "", text)
        with mock.patch.object(agents.commands, "ask_name", return_value=""):
            self.assertEqual(find("ASK: Now?"), "")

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

    def test_an_agent_asks_and_goes_on_with_real_processes(self) -> None:
        chat = self.hanging("asks", 60)
        asked = self.wait(lambda: self.questions(chat))["researcher"]
        self.assertEqual((asked["text"], asked["options"], agents.PROCS), ("Which format?", ["CSV"], {}))
        agents.answer_job(chat, "researcher", "CSV", asked["asked"])
        self.assertEqual(self.finished(chat), "ok")
        self.assertEqual([(event["kind"], event["text"]) for event in chats.read_events(chat)][2:5:2], [("ask", "Which format?\n\n- CSV"), ("handoff", "Look")])
        self.assertIn("Used CSV", [event["text"] for event in chats.read_events(chat)])

    def signed(self, out: set[str]) -> None:
        """Providers in the set are signed out."""
        self.out = out
        check = lambda runtime: {"id": runtime, "name": agents.provider_name(runtime), "state": "sign" if runtime in self.out else "ready", "known": True}
        for target, name, value in ((providers, "check", check), (providers, "ANSWERS", {}), (agents, "SIGN_SECONDS", 0.2)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(lambda: [thread.join(timeout=5) for thread in list(agents.SIGN_WATCH)])

    def paused(self, chat: str) -> list[tuple[str, str]]:
        return [(job["who"], job["provider"]) for job in agents.chat_detail(chat)["chat"]["jobs"] if job["state"] == "sign"]

    def test_signed_out_agents_pause_and_go_on_by_themselves(self) -> None:
        self.signed({"claude"})
        flags = [self.root / "project" / f"{who}.out" for who in ("master", "researcher")]
        flags[0].parent.mkdir(exist_ok=True)
        for flag in flags:
            flag.touch()
        with mock.patch.object(agents, "agent_cwd", return_value=flags[0].parent):
            chat = self.hanging("signed", 60)
            # First the master, before anything else happened.
            self.wait(lambda: self.paused(chat) == [("master", "claude")])
            self.assertIsNone(agents.chat_detail(chat)["chat"]["working"])
            agents.resume_loop()  # it survives a restart
            self.assertEqual(self.paused(chat), [("master", "claude")])
            flags[0].unlink()
            self.out.clear()
            self.wait(lambda: not self.paused(chat))
            self.out.add("claude")
            providers.ANSWERS.clear()
            # Then the agent it hands the work to.
            self.wait(lambda: self.paused(chat) == [("researcher", "claude")])
            time.sleep(0.6)
            self.assertEqual(self.paused(chat), [("researcher", "claude")], "still signed out")
            flags[1].unlink()
            self.out.clear()
            self.assertEqual(self.finished(chat), "ok")
        events = chats.read_events(chat)
        self.assertEqual([(event["outcome"], event["text"]) for event in events if event["kind"] == "result"], [("paused", "researcher is paused, because Claude Code is signed out."), ("finished", "Looked")])
        self.assertFalse(any(event["kind"] == "stopped" for event in events))

    def test_another_failure_is_still_a_failure(self) -> None:
        self.signed(set())
        flag = self.root / "project" / "master.out"
        flag.parent.mkdir(exist_ok=True)
        flag.touch()
        with mock.patch.object(agents, "agent_cwd", return_value=flag.parent):
            chat = self.hanging("signed", 60)
            self.assertIn("Not logged in", self.finished(chat))
        self.assertEqual(chats.get_chat(chat)["last_outcome"], "failed")

    def test_another_provider_takes_over_from_a_signed_out_one(self) -> None:
        self.signed({"claude", "cursor"})
        chat = self.begin(self.THREE)

        def fails(alias: str) -> None:
            self.end(self.turn(alias), "", True)

        self.next_sign = lambda name: "claude"
        for alias in ("researcher", "researcher-2"):
            fails(alias)
        self.assertEqual(self.paused(chat), [("researcher", "claude"), ("researcher-2", "claude")])
        self.assertEqual([item["who"] for item in agents.chat_detail(chat)["chat"]["working"]["all"]], ["researcher-3"])
        with self.assertRaisesRegex(agents.AgentError, "Cursor is signed out too"):
            agents.swap_provider(chat, "researcher", "cursor")
        agents.swap_provider(chat, "researcher", "codex")
        self.settle()
        # The copies follow the agent they were made from, so both go on.
        self.assertEqual(self.paused(chat), [])
        self.assertEqual(agents.with_model(agents.require_agent(f"researcher-c{chat}"))["runtime"], "codex")
        for alias in ("researcher", "researcher-2", "researcher-3"):
            self.end(self.turn(alias), f"{alias} did it", False)
        prompt = self.last()[1]
        for part in ("researcher did it", "researcher-2 did it", "researcher-3 did it"):
            self.assertIn(part, prompt)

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

    def leaving(self, who: str, first: str, then: str = "It has ended.", seconds: float = 60, kind: str = "local_bash", left: float = 0.5) -> str:
        """Start a chat in which this agent ends its reply while something it started still runs."""
        folder = self.root / "project"
        folder.mkdir(exist_ok=True)
        command = lambda agent, prompt, session: [sys.executable, "-c", LEAVES, agent["name"], who, first, then, str(seconds), kind]  # noqa: E731
        agents.run_turn = self._orig["run_turn"]
        for name, value in (("LOOK_SECONDS", 0.2), ("LEFT_SECONDS", left), ("build_command", command), ("agent_cwd", lambda *_: folder)):
            patch = mock.patch.object(agents, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.end_all)
        self.began = time.monotonic()
        return agents.send_chat(None, "Go")["id"]

    def still_runs(self, name: str) -> bool:
        return bool(agents.process_made(int((self.root / "project" / f"{name}.pid").read_text())))

    def said(self, chat: str, kind: str) -> list[str]:
        return [event["text"] for event in chats.read_events(chat) if event["kind"] == kind]

    STOPPED = "{} had finished, so stationcrew stopped what it had left running in the background: Start the app server."

    def test_a_server_left_in_the_background_does_not_hold_up_a_finished_agent(self) -> None:
        for report in ("All six checks passed.\n\nSTATUS: passed", "**STATUS: done**\nThe film is ready."):
            with self.subTest(report):
                chat = self.leaving("researcher", report)
                self.assertEqual(self.finished(chat), "ok")
                self.assertLess(time.monotonic() - self.began, 15)
                name = f"researcher-c{chat}"
                self.assertEqual(self.said(chat, "result"), [f"{report}\n\n({self.STOPPED.format('researcher')})"])
                self.assertEqual((agents.read_state(name)["status"], self.said(chat, "note")), ("idle", []))
                self.assertFalse(self.still_runs(name))
                self.assertNotIn("EXIT", agents.log_path(name).read_text(encoding="utf-8"))

    def test_an_agent_that_waits_for_its_command_keeps_its_time(self) -> None:
        for kind in ("local_bash", "old"):  # an old version doesn't say what still runs
            with self.subTest(kind):
                chat = self.leaving("researcher", "The tests are running. I'll report when they finish.", "3 tests fail.\n\nSTATUS: fix_requested", 2, kind)
                self.assertEqual(self.finished(chat), "ok")
                self.assertGreater(time.monotonic() - self.began, 2)
                self.assertEqual(self.said(chat, "result"), ["3 tests fail.\n\nSTATUS: fix_requested"])

    def test_a_late_message_is_added_to_the_report_and_does_not_replace_it(self) -> None:
        # A subagent is always waited for. A command may end by itself in the time it still has.
        for kind, seconds, left in (("local_agent", 2, 0.3), ("local_bash", 1, 10)):
            with self.subTest(kind):
                chat = self.leaving("researcher", "The report.\n\nSTATUS: passed", "The clean-up is done.", seconds, kind, left)
                self.assertEqual(self.finished(chat), "ok")
                self.assertEqual(self.said(chat, "result"), ["The report.\n\nSTATUS: passed\n\nThe clean-up is done."])

    def test_a_server_the_master_left_does_not_hold_up_its_answer(self) -> None:
        chat = self.leaving("master", "DONE: The page works.")
        self.assertEqual(self.finished(chat), "The page works.")
        self.assertLess(time.monotonic() - self.began, 15)
        self.assertEqual(self.said(chat, "note"), [self.STOPPED.format("master")])
        self.assertFalse(self.still_runs(f"master-c{chat}"))

    def test_a_question_is_asked_at_once_although_a_server_still_runs(self) -> None:
        chat = self.leaving("researcher", "ASK: Which port?\nOPTION: 4000")
        asked = self.wait(lambda: self.questions(chat))["researcher"]
        self.assertLess(time.monotonic() - self.began, 15)
        self.assertEqual((asked["text"], asked["options"], self.said(chat, "note")), ("Which port?", ["4000"], [self.STOPPED.format("researcher")]))
        agents.answer_job(chat, "researcher", "4000", asked["asked"])
        self.assertEqual(self.finished(chat), "ok")

    def test_stop_works_while_a_left_command_is_given_time(self) -> None:
        chat = self.leaving("researcher", "STATUS: passed", left=60)
        name = f"researcher-c{chat}"
        self.wait((self.root / "project" / f"{name}.pid").exists)
        self.wait(lambda: agents.read_state(name).get("last_reply") == "STATUS: passed")
        agents.stop_chat(chat)
        self.assertEqual(self.finished(chat), "You stopped this.")
        self.assertEqual(agents.read_state(name)["status"], "stopped")
        self.assertFalse(self.still_runs(name))

    def test_which_words_mean_that_an_agent_has_finished(self) -> None:
        master, tester = ({"name": f"{name}-c1", "alias": name, "role": role, "chat": "1"} for name, role in (("master", "orchestrator"), ("tester", "tester")))
        for agent, text, how in (
            (tester, "Fine.\n\nSTATUS: passed", "report"),
            (tester, "**STATUS:** fix_requested", "report"),
            (tester, "ASK: Which one?", "command"),
            (tester, "The full suite is still running. I'll report when it finishes.", ""),
            (tester, "STATUS: still running", ""),
            (master, "DONE: Fine.", "report"),
            (master, "HANDOFF tester\nTASK: Test it", "command"),
            (master, "FLOW go on", "command"),
            (master, "I'm watching the run, and I'll report when it's done.", ""),
        ):
            self.assertEqual(agents.Ending(agent).finished(text), how, text)
        # A command stays as it is, whatever the master says later, and a new one replaces it.
        ending, state = agents.Ending(master), {}
        for reply, kept in (("HANDOFF tester\nTASK: Test it", "HANDOFF tester\nTASK: Test it"), ("The server has stopped.", "HANDOFF tester\nTASK: Test it"), ("DONE: Not needed.", "DONE: Not needed."), ("One more thing.", "DONE: Not needed.\n\nOne more thing.")):
            state["last_reply"] = reply
            ending.see({"type": "result"}, state)
            self.assertEqual(state["last_reply"], kept)
        # One that says it waits again is waited for, also after an earlier report.
        ending, state = agents.Ending(tester), {"last_reply": "STATUS: passed"}
        ending.see({"type": "system", "subtype": "background_tasks_changed", "tasks": [{"task_type": "local_bash"}]}, state)
        ending.see({"type": "result"}, state)
        self.assertTrue(ending.due)
        ending.see({"type": "system", "subtype": "init"}, state)
        state["last_reply"] = "The second run is still going."
        ending.see({"type": "result"}, state)
        self.assertIsNone(ending.due)

    def test_claude_is_told_how_to_end_with_something_in_the_background(self) -> None:
        chat = self.begin("HANDOFF researcher\nTASK: Look")
        for alias, words in (("master", "without a controller command"), ("researcher", "without a STATUS line")):
            agent = agents.require_agent(f"{alias}-c{chat}")
            self.assertIn(words, agents.role_prompt(agent, "x"))
            self.assertNotIn("in the background", agents.role_prompt({**agent, "runtime": "codex"}, "x"))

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

    def test_the_chat_keeps_who_sent_a_task_back(self) -> None:
        agents.create_agent("tester", "claude", "tester")
        agents.create_agent("implementer", "claude", "implementer")
        chat = self.begin("HANDOFF tester\nTASK: Test it")
        chats.update_chat(chat, models={"implementer": {"runtime": "codex", "model": "", "effort": ""}})
        for who, reply in (("tester", "Broken.\nSTATUS: fix_requested"), ("implementer", "Fixed.\nSTATUS: fix_done")):
            self.end(self.turn(who), reply, False)
            self.settle()
        found = [[event["who"], event["runtime"], event.get("by"), event.get("returned")] for event in chats.read_events(chat) if event["kind"] == "handoff"]
        self.assertEqual(found, [["tester", "claude", None, None], ["implementer", "codex", "tester", True], ["tester", "claude", "implementer", None]])
        # Going on after a stop is marked too, so that it still counts as the same request.
        agents.stop_chat(chat)
        agents.send_chat(chat, "Go on", again=True)
        self.assertEqual([event.get("again") for event in chats.read_events(chat) if event["kind"] == "user"], [None, True])

    def test_random_steps_lose_nothing_and_never_hang(self) -> None:
        self.guard, self.open = threading.Lock(), []
        agents.create_agent("tester", "claude", "tester")
        agents.create_agent("implementer", "claude", "implementer")
        dice, count = random.Random(SEED), 0
        self.addCleanup(setattr, agents, "stop_agent", agents.stop_agent)
        agents.stop_agent = lambda name: None  # there is no process
        self.next_sign = lambda name: dice.choice(["", "claude"])
        watch = mock.patch.object(agents, "watch_sign_ins")
        watch.start()
        self.addCleanup(watch.stop)
        chat = agents.send_chat(None, "say-0.")["id"]
        self.settle()

        def answer(turn: tuple[str, str], number: int) -> tuple[str, bool]:
            failed = dice.random() < 0.15
            if not turn[0].startswith("master"):
                if dice.random() < 0.25:
                    return f"found-{number}.\nASK: Which?\nOPTION: A", failed
                return f"found-{number}.\n{dice.choice(['', '', 'STATUS: fix_requested', 'STATUS: fix_done', 'STATUS: passed'])}", failed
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
                    picked = dice.choice(list(jobs))
                    alias, asked = agents.require_agent(picked)["alias"], jobs[picked].get("asked") or 0
                    actions.append(dice.choice([
                        *[(self.may_be_late, (agents.answer_job, chat, alias, f"told-{count}.", asked))] * (3 if jobs[picked]["state"] == "asking" else 1),
                        (self.may_be_late, (agents.stop_job, chat, alias)), (self.may_be_late, (agents.resume_job, chat, alias)), (self.may_be_late, (agents.skip_job, chat, alias)),
                        (self.may_be_late, (agents.give_job, chat, alias, dice.choice(["researcher", "tester", "implementer"]))),
                    ]))
                elif what < 0.75 and self.open:
                    turn = self.open.pop(dice.randrange(len(self.open)))
                    actions.append((self.end, (turn, *answer(turn, count))))
                elif what < 0.92:
                    actions.append((agents.send_chat, (chat, f"say-{count}.")))
                elif what < 0.935:
                    actions.append((agents.go_on_signed_in, ({"claude"},)))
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
                stopped = [job for job in (loop["jobs"] or {}).values() if job["state"] in agents.HELD]
                if loop.get("signed_out"):
                    continue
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
        for event in events:
            if event["kind"] == "answer":  # reached the agent, exactly once as an answer
                self.assertEqual(handed.count(f"Their answer:\n{event['text']}"), 1, event["text"])
        open_now = agents.chat_loop(chat)
        for event in events:
            mark = re.search(r"(found|say)-\d+\.", event["text"]) if event["kind"] in {"result", "user"} else None
            if not mark:
                continue
            seen = told.count(mark[0])
            if event["kind"] == "user":
                # A master that was signed out is told the same again.
                self.assertLessEqual(sum(prompt.count(mark[0]) for name, prompt in self.turns if name.startswith("master") and agents.RETOLD not in prompt), 1, mark[0])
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
