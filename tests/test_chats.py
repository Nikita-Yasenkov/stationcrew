"""Chats: separate sessions, replies in the right chat, unread counts, and recovery."""

from __future__ import annotations

import sys
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import agents  # noqa: E402
from stationcrew import chats  # noqa: E402
from stationcrew import commands  # noqa: E402
from stationcrew import import_goals  # noqa: E402
from stationcrew import team  # noqa: E402
import test_loops  # noqa: E402

RUN_TURN = agents.run_turn  # The real one: most tests replace it.


class ChatTests(unittest.TestCase):
    _start_agent = test_loops.LoopTests._start_agent
    _run_turn = test_loops.LoopTests._run_turn
    wait_turns = test_loops.LoopTests.wait_turns
    tearDown = test_loops.LoopTests.tearDown

    def setUp(self) -> None:
        test_loops.LoopTests.setUp(self)
        agents.WORKERS.clear()
        # The fake turns use this process's pid, so a real stop would kill the test run.
        self.stopped: list[str] = []
        original = agents.stop_agent
        agents.stop_agent = self.stopped.append
        self.addCleanup(setattr, agents, "stop_agent", original)

    def reply(self, name: str, text: str, status: str = "idle", error: str | None = None) -> None:
        self.wait_turns()
        state = agents.read_state(name)
        self.assertEqual(state["status"], "busy", name)
        state.update(status=status, last_reply=text, last_error=error)
        agents.write_state(name, state)
        agents.continue_loop(name)
        self.wait_turns()

    def kinds(self, chat_id: str) -> list[tuple[str, str]]:
        return [(item["kind"], item["who"]) for item in chats.read_events(chat_id)]

    def test_agent_results_land_in_their_own_chat_as_unread(self) -> None:
        one = agents.send_chat(None, "Build login")["id"]
        two = agents.send_chat(None, "Add settings")["id"]
        self.reply(f"master-c{one}", "HANDOFF researcher\nTASK: Look at login\nDone means tested")
        self.reply(f"master-c{two}", "HANDOFF researcher: Look at settings")
        self.assertEqual(self.turns[-1][0], f"researcher-c{two}")
        self.reply(f"researcher-c{one}", "Login findings")
        self.reply(f"master-c{one}", "DONE: All set.\n\n1. First\nMemory: 4GB")
        self.assertEqual(
            self.kinds(one),
            [("user", "you"), ("handoff", "researcher"), ("result", "researcher"), ("reply", "master")],
        )
        events = chats.read_events(one)
        self.assertEqual(events[1]["text"], "Look at login\nDone means tested")
        self.assertEqual(events[-1]["text"], "All set.\n\n1. First\nMemory: 4GB")
        self.assertEqual(team.read_memory(), "")
        self.assertEqual(chats.get_chat(one)["unread"], 2)
        self.assertEqual(self.kinds(two), [("user", "you"), ("handoff", "researcher")])
        self.assertEqual(chats.mark_read(one, 3)["unread"], 1)
        self.assertEqual(chats.mark_read(one, 99)["unread"], 0)

    def test_follow_up_uses_same_master_and_plain_answers_work(self) -> None:
        chat = agents.send_chat(None, "Hello")["id"]
        self.reply(f"master-c{chat}", "Hi! Ask me anything.")
        agents.send_chat(chat, "Stop calling me that. What is this repo?")
        self.wait_turns()
        self.assertEqual([name for name, _ in self.turns], [f"master-c{chat}"] * 2)
        self.assertEqual(self.kinds(chat), [("user", "you"), ("reply", "master"), ("user", "you")])

    def test_message_during_a_turn_keeps_result_and_both_messages(self) -> None:
        chat = agents.send_chat(None, "Build login")["id"]
        self.reply(f"master-c{chat}", "HANDOFF researcher\nTASK: Look")
        agents.send_chat(chat, "Use OAuth")
        agents.send_chat(chat, "And keep it small")
        self.reply(f"researcher-c{chat}", "Found it")
        name, prompt = self.turns[-1]
        self.assertEqual(name, f"master-c{chat}")
        for part in ("Use OAuth", "And keep it small", "Found it"):
            self.assertIn(part, prompt)
        self.assertIn(("result", "researcher"), self.kinds(chat))
        self.assertEqual(len(agents.active_loops()), 1)

    def test_presets_stay_clean_and_edits_reach_existing_chats(self) -> None:
        chat = agents.send_chat(None, "Build login")["id"]
        self.reply(f"master-c{chat}", "CREATE designer\nRUNTIME: claude\nROLE: designer\nINSTRUCTIONS: Draw.")
        self.reply(f"master-c{chat}", "HANDOFF researcher\nTASK: Look")
        self.assertEqual([item["name"] for item in agents.presets()], ["orchestrator", "researcher", "designer"])
        self.assertEqual({item["name"] for item in agents.list_snapshots()}, {"orchestrator", "researcher", "designer"})
        agents.save_preset("researcher", "claude", "researcher", "New rules.")
        self.assertEqual(agents.require_agent(f"researcher-c{chat}")["instructions"], "New rules.")

    def test_an_agent_the_master_creates_is_on_the_agents_page_and_in_every_chat(self) -> None:
        create = "CREATE designer\nRUNTIME: claude\nROLE: UI designer\nINSTRUCTIONS: Draw."
        one = agents.send_chat(None, "Make a designer")["id"]
        self.reply(f"master-c{one}", create)
        self.assertIn("Every chat can use it", self.turns[-1][1])
        self.assertIn("designer", [item["name"] for item in agents.presets()])
        two = agents.send_chat(None, "Draw a page")["id"]
        self.reply(f"master-c{two}", "HANDOFF designer\nTASK: Draw")
        self.assertEqual(self.turns[-1][0], f"designer-c{two}")
        self.assertEqual(agents.require_agent(f"designer-c{two}")["instructions"], "Draw.")
        # Creating it again must not overwrite an agent the user removed.
        agents.set_killed("designer", True)
        three = agents.send_chat(None, "Another")["id"]
        self.reply(f"master-c{three}", create.replace("Draw.", "Other."))
        self.assertIn("removed an agent called designer", self.turns[-1][1])
        self.assertEqual(agents.require_agent("designer")["instructions"], "Draw.")

    def test_models_come_from_the_chat_then_the_agent_then_the_cli(self) -> None:
        agents.save_preset("orchestrator", "claude", "orchestrator", "Hand out work.", "sonnet")
        one = agents.send_chat(None, "Hi", models={"researcher": "haiku"})["id"]
        two = agents.send_chat(None, "Hi")["id"]
        model = lambda name: agents.model_for(agents.require_agent(name))
        self.assertEqual(model(f"master-c{one}"), "sonnet")
        agents.set_chat_models(one, {"master": "claude-opus-5-5"})
        self.assertEqual((model(f"master-c{one}"), model(f"master-c{two}")), ("claude-opus-5-5", "sonnet"))
        self.reply(f"master-c{one}", "HANDOFF researcher\nTASK: Look")
        self.assertEqual(model(f"researcher-c{one}"), "haiku")
        agents.set_chat_models(one, {"master": ""})
        self.assertEqual(model(f"master-c{one}"), "sonnet")
        # Saving without a model keeps it; moving to another CLI drops it.
        agents.save_preset("orchestrator", "claude", "orchestrator", "New.")
        self.assertEqual(agents.require_agent("orchestrator")["model"], "sonnet")
        agents.save_preset("orchestrator", "codex", "orchestrator", "New.")
        self.assertEqual(agents.require_agent("orchestrator")["model"], "")
        self.assertEqual(model(f"master-c{two}"), "")
        for bad in ("a & calc", "--help", 'x" y', "%PATH%"):
            with self.assertRaises(agents.AgentError):
                agents.set_chat_models(one, {"master": bad})
        with self.assertRaises(agents.AgentError):
            agents.set_chat_models(one, {"nobody": "opus"})

    def test_a_chat_can_move_an_agent_to_another_app(self) -> None:
        chat = agents.send_chat(None, "Hi", models={"master": {"runtime": "cursor", "model": "gpt-5.3-codex"}, "researcher": "haiku"})["id"]
        master = lambda: agents.require_agent(f"master-c{chat}")
        runs = lambda: (agents.with_model(master())["runtime"], agents.with_model(master())["model"])
        self.assertEqual(runs(), ("cursor", "gpt-5.3-codex"))
        agents.set_chat_models(chat, {"master": {"runtime": "cursor", "model": ""}})
        self.assertEqual(runs(), ("cursor", ""))
        agents.set_chat_models(chat, {"master": {"runtime": "claude", "model": ""}})
        self.assertEqual(runs(), ("claude", ""))
        self.assertEqual(list(agents.chats.get_chat(chat)["models"]), ["researcher"])
        with self.assertRaises(agents.AgentError):
            agents.set_chat_models(chat, {"master": {"runtime": "other", "model": "x"}})
        with mock.patch.object(agents, "which_runtime", side_effect=agents.AgentError("not found")), self.assertRaises(agents.AgentError):
            agents.set_chat_models(chat, {"master": {"runtime": "codex", "model": "x"}})
        self.assertEqual(runs(), ("claude", ""))

    def test_a_session_is_never_resumed_in_another_app(self) -> None:
        agent = {"runtime": "claude"}
        old = {"session_id": "s1"}  # saved before session_runtime existed
        self.assertEqual(agents.session_for(agent, old, "claude"), ("s1", False))
        self.assertEqual(agents.session_for(agent, old, "cursor"), (None, True))
        moved = {"session_id": "s2", "session_runtime": "cursor"}
        self.assertEqual(agents.session_for(agent, moved, "cursor"), ("s2", False))
        self.assertEqual(agents.session_for(agent, moved, "claude"), (None, True))
        # The first turn after the move failed before it had a session: still catch up.
        self.assertEqual(agents.session_for(agent, {"session_id": None, "switched": True}, "cursor"), (None, True))
        self.assertEqual(agents.session_for(agent, {}, "claude"), (None, False))
        chat = agents.send_chat(None, "Hi")["id"]
        member = agents.require_agent(f"master-c{chat}")
        self.assertIn("Read its history first", agents.role_prompt({**member, "switched": True}, "x"))
        self.assertNotIn("Read its history first", agents.role_prompt(member, "x"))

    def test_every_cli_gets_the_model_before_the_prompt(self) -> None:
        for runtime in ("claude", "codex", "cursor"):
            agent = {"runtime": runtime, "cwd": self.root, "model": "some-model"}
            cmd = agents.build_command(agent, "prompt", "session")
            self.assertEqual(cmd[cmd.index("--model") + 1], "some-model")
            self.assertLess(cmd.index("--model"), cmd.index("session"))
            self.assertNotIn("--model", agents.build_command({**agent, "model": ""}, "prompt", None))

    def test_effort_reaches_claude_and_codex(self) -> None:
        for runtime, part in (("claude", ["--effort", "high"]), ("codex", ["-c", "model_reasoning_effort=high"])):
            agent = {"runtime": runtime, "cwd": self.root, "effort": "high"}
            cmd = agents.build_command(agent, "prompt", "session")
            self.assertEqual(cmd[cmd.index(part[1]) - 1 : cmd.index(part[1]) + 1], part)
            self.assertLess(cmd.index(part[1]), cmd.index("session"))
            self.assertNotIn(part[1], agents.build_command({**agent, "effort": ""}, "prompt", None))

    def test_a_chat_can_choose_its_own_effort(self) -> None:
        agents.save_preset("researcher", "claude", "researcher", "", model="haiku", effort="low")
        chat = agents.send_chat(None, "Hi", models={"researcher": {"runtime": "claude", "model": "", "effort": "max"}})["id"]
        name = agents.add_chat_member(chat, "researcher", "claude", preset="researcher")
        now = agents.with_model(agents.require_agent(name))
        self.assertEqual((now["model"], now["effort"]), ("haiku", "max"))  # The usual model stays.
        agents.set_chat_models(chat, {"researcher": {"model": ""}})
        self.assertEqual(agents.with_model(agents.require_agent(name))["effort"], "low")
        agents.set_chat_models(chat, {"researcher": {"runtime": "cursor", "model": ""}})
        self.assertEqual(agents.with_model(agents.require_agent(name))["effort"], "")
        for bad in ({"effort": "huge"}, {"effort": "x&calc"}, {"runtime": "cursor", "effort": "high"}, {"runtime": "codex", "effort": "a b"}):
            with self.assertRaises(agents.AgentError, msg=bad):
                agents.set_chat_models(chat, {"researcher": bad})

    PAIR = "HANDOFF researcher\nTASK: Question A\n\nHANDOFF researcher\nTASK: Question B"

    def test_agents_run_at_the_same_time_and_the_master_waits_for_all(self) -> None:
        chat = agents.send_chat(None, "Compare", models={"researcher": "haiku"})["id"]
        self.reply(f"master-c{chat}", self.PAIR)
        one, two = f"researcher-c{chat}", f"researcher-2-c{chat}"
        self.assertEqual({name: prompt for name, prompt in self.turns[1:]}, {one: "Question A", two: "Question B"})
        self.assertEqual([item["who"] for item in agents.chat_detail(chat)["chat"]["working"]["all"]], ["researcher", "researcher-2"])
        copy = agents.require_agent(two)
        self.assertEqual((copy["role"], copy["instructions"], agents.model_for(copy)), ("researcher", "Research.", "haiku"))
        self.assertIn("same time", agents.role_prompt(copy, "x"))
        self.reply(two, "Answer B")
        self.assertEqual(len(self.turns), 3)  # the master is still waiting
        self.assertEqual(self.kinds(chat)[-1], ("result", "researcher-2"))
        self.reply(one, "Partial", status="dead", error="limit reached")
        name, prompt = self.turns[-1]
        self.assertEqual(name, f"master-c{chat}")
        for part in ("RESULT from researcher:\nresearcher failed: limit reached", "RESULT from researcher-2:\nAnswer B", "All 2"):
            self.assertIn(part, prompt)
        self.assertEqual(len(self.turns), 4)
        # The copies are used again, not multiplied.
        self.reply(f"master-c{chat}", self.PAIR)
        self.assertEqual(len(agents.chat_members(chat)), 3)
        self.assertEqual([item["name"] for item in agents.presets()], ["orchestrator", "researcher"])

    def test_a_batch_with_an_agent_that_must_work_alone_starts_nobody(self) -> None:
        agents.create_agent("implementer", "claude", "implementer", parallel=False)
        chat = agents.send_chat(None, "Build")["id"]
        mixed = "HANDOFF researcher\nTASK: Look\nHANDOFF implementer\nTASK: Fix"
        self.reply(f"master-c{chat}", mixed)
        self.assertEqual(self.turns[-1][0], f"master-c{chat}")
        self.assertIn("No agent was started. implementer can't", self.turns[-1][1])
        self.assertEqual(len(agents.chat_members(chat)), 1)
        agents.save_preset("implementer", "claude", "implementer", "", parallel=True)
        self.reply(f"master-c{chat}", mixed)
        self.assertEqual({name for name, _ in self.turns[-2:]}, {f"researcher-c{chat}", f"implementer-c{chat}"})

    def test_as_many_copies_of_an_agent_as_there_are_tasks(self) -> None:
        old = f"First plan. {agents.ONE_AT_A_TIME} Then check."
        agents.save_preset("orchestrator", "claude", "orchestrator", old)
        agents.create_agent("implementer", "claude", "implementer")
        chat = agents.send_chat(None, "Build")["id"]
        master = agents.require_agent(f"master-c{chat}")
        self.assertEqual(master["instructions"], f"First plan. {agents.ALL_AT_ONCE} Then check.")
        self.assertIn("there is no limit", agents.role_prompt(master, "x"))
        self.reply(f"master-c{chat}", "\n\n".join(f"HANDOFF implementer\nTASK: Ticket {n}" for n in range(12)))
        self.assertEqual(sorted(prompt for _, prompt in self.turns[1:]), sorted(f"Ticket {n}" for n in range(12)))
        self.assertEqual(len({name for name, _ in self.turns[1:]}), 12)

    def test_stop_and_messages_during_a_batch(self) -> None:
        chat = agents.send_chat(None, "Compare")["id"]
        one, two = f"researcher-c{chat}", f"researcher-2-c{chat}"
        self.reply(f"master-c{chat}", self.PAIR)
        agents.send_chat(chat, "Also check C")
        self.reply(one, "Answer A")
        self.assertEqual(len(self.turns), 3)
        self.reply(two, "Answer B")
        for part in ("Also check C", "Answer A", "Answer B"):
            self.assertIn(part, self.turns[-1][1])
        self.assertEqual(len(self.turns), 4)
        self.reply(f"master-c{chat}", self.PAIR)
        agents.stop_chat(chat)
        self.assertEqual(set(self.stopped), {one, two})
        self.assertIsNone(agents.chat_loop(chat))
        self.reply(one, "Too late")
        self.assertEqual(self.kinds(chat)[-1], ("stopped", "controller"))

    def test_agents_finishing_at_the_same_moment_wake_the_master_once(self) -> None:
        for _ in range(5):
            chat = agents.send_chat(None, "Compare")["id"]
            self.reply(f"master-c{chat}", self.PAIR)
            names = [f"researcher-c{chat}", f"researcher-2-c{chat}"]
            for name in names:
                state = agents.read_state(name)
                state.update(status="idle", last_reply="ok")
                agents.write_state(name, state)
            before = len(self.turns)
            workers = [threading.Thread(target=agents.continue_loop, args=(name,)) for name in names]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join()
            self.wait_turns()
            self.assertEqual([name for name, _ in self.turns[before:]], [f"master-c{chat}"])
            self.reply(f"master-c{chat}", "DONE: ok")

    def test_master_cannot_kill_presets_or_stop_other_chats(self) -> None:
        one = agents.send_chat(None, "One")["id"]
        two = agents.send_chat(None, "Two")["id"]
        self.reply(f"master-c{one}", "KILL researcher")
        self.reply(f"master-c{one}", "STOP")
        self.assertFalse(agents.require_agent("researcher")["killed"])
        self.assertIsNotNone(agents.chat_loop(one))
        agents.stop_chat(one)
        self.assertEqual(self.stopped, [f"master-c{one}"])
        self.assertIsNone(agents.chat_loop(one))
        self.assertIsNotNone(agents.chat_loop(two))

    def test_failures_are_shown_and_the_chat_can_continue(self) -> None:
        chat = agents.send_chat(None, "Go")["id"]
        self.reply(f"master-c{chat}", "HANDOFF nobody\nTASK: x")
        self.assertIn("no agent called nobody", self.turns[-1][1])
        self.reply(f"master-c{chat}", "", status="dead", error="rate limit")
        last = chats.read_events(chat)[-1]
        self.assertEqual(last["kind"], "stopped")
        self.assertIn("rate limit", last["text"])
        agents.send_chat(chat, "Try again")
        self.assertIsNotNone(agents.chat_loop(chat))

        def boom(name: str, prompt: str) -> None:
            raise OSError("cannot launch")

        self.reply(f"master-c{chat}", "DONE: ok")
        agents.run_turn = boom
        agents.send_chat(chat, "Again")
        self.wait_turns()
        self.assertIn("cannot launch", chats.read_events(chat)[-1]["text"])
        self.assertIsNone(agents.chat_loop(chat))

    def test_restart_ends_the_turn(self) -> None:
        chat = agents.send_chat(None, "Go")["id"]
        self.wait_turns()
        agents.resume_loop()
        self.assertEqual(self.kinds(chat)[-1], ("stopped", "controller"))
        self.assertEqual(chats.get_chat(chat)["last_outcome"], "interrupted")

    def test_nothing_limits_chats_agents_or_handoffs(self) -> None:
        ids = [agents.send_chat(None, f"Goal {number}")["id"] for number in range(6)]
        self.assertEqual(len(agents.active_loops()), 6)
        chat = ids[0]
        self.reply(f"master-c{chat}", "\n\n".join(f"HANDOFF researcher\nTASK: Question {number}" for number in range(6)))
        team_now = [item["who"] for item in agents.chat_detail(chat)["chat"]["working"]["all"]]
        self.assertEqual(len(team_now), 6)
        for alias in team_now:
            self.reply(f"{alias}-c{chat}", "ok")
        agents.save_loop({**agents.chat_loop(chat), "hops": 500})
        self.reply(f"master-c{chat}", "HANDOFF researcher\nTASK: One more")
        self.assertEqual(self.turns[-1], (f"researcher-c{chat}", "One more"))

    def test_events_say_how_each_run_ended(self) -> None:
        chat = agents.send_chat(None, "Compare")["id"]
        one, two = f"researcher-c{chat}", f"researcher-2-c{chat}"
        self.reply(f"master-c{chat}", self.PAIR)
        self.reply(one, "Fine")
        self.reply(two, "", status="dead", error="limit reached")
        self.reply(f"master-c{chat}", "HANDOFF researcher\nTASK: Again")
        self.reply(one, "", status="dead", error="crashed")
        self.reply(f"master-c{chat}", "HANDOFF researcher\nTASK: Again")
        agents.stop_chat(chat)
        ends = [item.get("outcome") for item in chats.read_events(chat) if item["kind"] in {"result", "stopped"}]
        self.assertEqual(ends, ["finished", "failed", "failed", "stopped"])
        self.assertEqual(agents.list_chats()[0]["last_outcome"], "stopped")

    def test_a_question_carries_its_options(self) -> None:
        chat = agents.send_chat(None, "Export")["id"]
        self.reply(f"master-c{chat}", "ASK: Include **refunds**?\n\nOPTION: Yes\n- **OPTION:** No, leave them out\nOPTION: Yes")
        event = chats.read_events(chat)[-1]
        self.assertEqual((event["kind"], event["question"], event["options"]), ("ask", "Include **refunds**?", ["Yes", "No, leave them out"]))
        self.assertEqual(event["text"], "Include **refunds**?\n\n- Yes\n- No, leave them out")
        item = agents.list_chats()[0]
        self.assertEqual((item["last_text"], item["question"]), ("Include **refunds**?", {"text": event["question"], "options": event["options"]}))
        agents.send_chat(chat, "Yes")
        self.assertIsNone(agents.list_chats()[0]["question"])
        self.reply(f"master-c{chat}", "ASK: Which option: A or B?")
        self.assertEqual(agents.list_chats()[0]["question"], {"text": "Which option: A or B?", "options": []})

    def test_options_become_buttons_without_the_ask_marker(self) -> None:
        for n, answer in enumerate(("{}", "DONE: {}", "ASK: {}")):
            chat = agents.send_chat(None, "Fix the tests")["id"]
            self.reply(f"master-c{chat}", answer.format("I'd do both.\n\nOPTION: Pin the versions\n2. OPTION B: Only fix the tests"))
            event = chats.read_events(chat)[-1]
            self.assertEqual((event["kind"], event["question"], event["options"]), ("ask", "I'd do both.", ["Pin the versions", "Only fix the tests"]), n)
        # An example in a code block is not a question.
        chat = agents.send_chat(None, "How do I ask?")["id"]
        self.reply(f"master-c{chat}", "Write:\n```\nOPTION: Yes\n```")
        self.assertEqual((chats.read_events(chat)[-1]["kind"], chats.read_events(chat)[-1]["text"]), ("reply", "Write:\n```\nOPTION: Yes\n```"))

    def test_deleting_a_chat_removes_its_traces_and_keeps_its_number(self) -> None:
        keep = agents.send_chat(None, "Keep me")["id"]
        chat = agents.send_chat(None, "Secret plan")["id"]
        self.reply(f"master-c{chat}", "HANDOFF researcher\nTASK: Secret task")
        for name in (f"researcher-c{chat}", f"master-c{keep}"):
            agents.append_log(name, f"[{agents.now_iso()}] YOU: words of {name}")
        agents.delete_chat(chat)
        self.assertEqual(self.stopped, [f"researcher-c{chat}"])
        self.assertEqual([item["id"] for item in agents.list_chats()], [keep])
        self.assertEqual(set(agents.agent_configs()), {"orchestrator", "researcher", f"master-c{keep}"})
        left = "".join(path.read_text(encoding="utf-8") for path in agents.STATE_DIR.rglob("*") if path.is_file())
        self.assertNotIn("Secret", left)
        self.assertNotIn(f"-c{chat}", left)
        self.assertIn(f"words of master-c{keep}", left)
        self.assertEqual(int(agents.send_chat(None, "Next")["id"]), int(chat) + 1)
        with self.assertRaises(chats.ChatError):
            agents.delete_chat(chat)

    def test_chat_keeps_the_folder_it_started_in(self) -> None:
        chat = agents.send_chat(None, "Go")["id"]
        self.reply(f"master-c{chat}", "DONE: ok")
        other = self.root / "other"
        other.mkdir()
        agents.set_project(other)
        self.assertEqual(agents.require_agent(f"master-c{chat}")["cwd"], self.project.resolve())
        self.assertFalse((other / ".stationcrew").exists())

    def test_import_past_goals_once_and_let_the_master_read_them(self) -> None:
        for kind, who, text, at in [
            ("loop", "orchestrator", "LOOP started: Is it Django?", "23:59:50"),
            ("handoff", "orchestrator", "HANDOFF researcher: Look", "23:59:55"),
            ("handoff", "researcher", "HANDOFF from orchestrator: Look", "23:59:55"),
            ("result", "orchestrator", "RESULT from researcher: RESULT: Yes", "00:00:10"),
            ("reply", "orchestrator", "DONE: Yes.\n\n- Version 5", "00:00:20"),
            ("loop", "orchestrator", "LOOP done: Yes.", "00:00:20"),
            ("loop", "orchestrator", "LOOP started: Still going", "00:01:00"),
        ]:
            team.append_timeline(kind, who, text, at)
        agents.save_loop({**agents.default_loop(), "id": "1", "active": True, "orchestrator": "orchestrator", "waiting_on": "researcher"})
        added = import_goals.import_goals()
        self.assertEqual([item["title"] for item in added], ["Is it Django?"])
        self.assertEqual(import_goals.import_goals(), [])
        chat = added[0]
        self.assertLess(chat["created"], chat["updated"])
        self.assertEqual(
            self.kinds(chat["id"]),
            [("user", "you"), ("handoff", "researcher"), ("result", "researcher"), ("reply", "master")],
        )
        self.assertEqual(chats.read_events(chat["id"])[-1]["text"], "Yes.\n\n- Version 5")
        self.assertEqual(chats.get_chat(chat["id"])["unread"], 0)
        agents.send_chat(chat["id"], "Which version?")
        prompt = agents.role_prompt(agents.require_agent(f"master-c{chat['id']}"), "Which version?")
        self.assertIn("read its history", prompt)

    def test_resuming_from_the_command_line_waits_for_the_agents(self) -> None:
        """The command is a program of its own. When it ends, the turns it started would end with it."""
        chat = agents.send_chat(None, "Build login")["id"]
        agents.main(["pause"])
        self.reply(f"master-c{chat}", "HANDOFF researcher: Look at login")
        self.assertEqual(agents.active_loops()[0]["status"], "paused")
        done: list[str] = []

        def turn(name: str, prompt: str) -> None:
            time.sleep(0.2)
            done.append(name)
            if name.startswith("researcher"):
                agents.send_message(f"master-c{chat}", "Findings", source="loop", run=agents.new_run())  # the next one starts from the first

        with mock.patch.object(agents, "guarded_turn", side_effect=lambda name, prompt, *_: turn(name, prompt)):
            agents.main(["resume"])
        self.assertEqual(done, [f"researcher-c{chat}", f"master-c{chat}"])

    def test_new_chats_start_in_the_folder_chosen_last(self) -> None:
        one, two, three = (self.root / name for name in ("one", "two", "three"))
        for folder in (one, two, three):
            folder.mkdir()
        chat = agents.send_chat(None, "Hi", str(one))["id"]
        self.reply(f"master-c{chat}", "DONE: Hello")
        agents.set_project(two)  # the command line
        self.assertEqual(agents.default_folder(), str(two.resolve()))
        agents.set_default_folder(str(three))  # the new chat screen
        self.assertEqual(agents.default_folder(), str(three.resolve()))
        agents.move_chat(chat, str(two))  # an existing chat
        self.assertEqual(agents.default_folder(), str(two.resolve()))

    def test_switching_a_chat_folder_moves_only_that_chat(self) -> None:
        other = self.root / "other"
        other.mkdir()
        agents.pin_folder(str(other), True)
        one = agents.send_chat(None, "One")["id"]
        two = agents.send_chat(None, "Two", str(other))["id"]
        with self.assertRaisesRegex(agents.AgentError, "working"):
            agents.move_chat(one, str(other))
        self.reply(f"master-c{one}", "DONE: ok")
        self.reply(f"master-c{two}", "DONE: ok")
        master = agents.require_agent(f"master-c{one}")
        self.assertNotIn("read its history", agents.role_prompt(master, "x"))
        agents.move_chat(one, str(other))
        self.assertEqual(agents.move_chat(one, str(other))["count"], 3)
        master = agents.require_agent(f"master-c{one}")
        self.assertEqual(master["cwd"], other.resolve())
        self.assertIn("read its history", agents.role_prompt(master, "x"))
        self.assertEqual(chats.get_chat(one)["unread"], 1)
        agents.move_chat(two, str(self.project))
        self.assertEqual(agents.require_agent(f"master-c{one}")["cwd"], other.resolve())
        self.assertEqual(agents.current_project(), self.project.resolve())
        listed = agents.list_folders()["folders"]
        self.assertEqual({Path(item["path"]).name for item in listed if item["pinned"]}, {"other", "project"})
        (self.root / "third").mkdir()
        self.assertIn("third", [Path(path).name for path in agents.list_folders()["nearby"]])
        agents.pin_folder(str(self.root), False)
        self.assertNotIn(self.root.name, [Path(item["path"]).name for item in agents.list_folders()["folders"]])
        # A folder chosen for new chats counts before its first chat.
        agents.set_default_folder(str(self.root / "third"))
        self.assertEqual(agents.known_folder(str((self.root / "third").resolve())), str((self.root / "third").resolve()))
        for bad in (str(self.root / "nope"), "relative"):
            with self.assertRaises(agents.AgentError):
                agents.move_chat(one, bad)
        with self.assertRaises(agents.AgentError):
            agents.known_folder(str(self.root))

    def folders(self, *names: str) -> list[dict[str, str]]:
        for name in names:
            (self.root / name).mkdir(exist_ok=True)
        return [{"path": str((self.root / name).resolve()), "note": f"the {name}"} for name in names]

    def test_a_folder_becomes_a_project_with_several_and_back(self) -> None:
        web, api, shared = self.folders("web", "api", "shared")
        one = agents.send_chat(None, "One", web["path"])["id"]
        self.reply(f"master-c{one}", "DONE: ok")
        other = agents.send_chat(None, "Other", api["path"])["id"]
        self.reply(f"master-c{other}", "DONE: ok")
        agents.set_default_folder(web["path"])
        agents.pin_folder(web["path"], True)
        made = agents.save_project("", " My  shop ", [web, api], web["path"])
        self.assertEqual((made["name"], len(made["folders"])), ("My shop", 2))
        # Its chats come along without starting over, and new ones start there. Chats elsewhere stay.
        chat = chats.get_chat(one)
        self.assertEqual((chat["group"], chat["project"], chat.get("moved")), (made["id"], web["path"], None))
        self.assertFalse(chats.get_chat(other).get("group"))
        self.assertEqual((agents.default_folder(), agents.default_group()), (web["path"], made["id"]))
        listed = {Path(item["path"]).name: item for item in agents.list_folders()["folders"]}
        self.assertTrue(listed["web"]["part"])
        self.assertFalse(listed["web"]["pinned"])
        self.assertFalse(listed["api"]["part"])  # still used on its own
        # Agents hear about every folder, and are given access to those that are there.
        prompt = agents.role_prompt(agents.require_agent(f"master-c{one}"), "x")
        for part in (f"web (the web): {web['path']}", f"api (the api): {api['path']}", "AGENTS.md"):
            self.assertIn(part, prompt)
        self.assertNotIn("several folders", agents.role_prompt(agents.require_agent(f"master-c{other}"), "x"))
        # Another main folder: not while a chat works, and then its agents start over there.
        agents.send_chat(one, "Again")
        agents.save_project(made["id"], "Shop", [web, api, shared])
        with self.assertRaisesRegex(agents.AgentError, "is working"):
            agents.save_project(made["id"], "Shop", [api, web])
        self.reply(f"master-c{one}", "DONE: ok")
        agents.save_project(made["id"], "Shop", [api, web])
        self.assertEqual(str(agents.require_agent(f"master-c{one}")["cwd"]), api["path"])
        self.assertTrue(chats.get_chat(one)["moved"])
        # Into a project, and out of it into the same folder on its own.
        agents.move_chat(other, "", made["id"])
        self.assertEqual(chats.get_chat(other)["group"], made["id"])
        agents.move_chat(other, api["path"])
        self.assertEqual(chats.get_chat(other)["group"], "")
        # With one folder it stays a project. Removing it leaves its chats in the main folder.
        self.assertEqual(agents.save_project(made["id"], "Shop", [web])["id"], made["id"])
        self.assertIn("About this project's folder: the web.", agents.role_prompt(agents.require_agent(f"master-c{one}"), "x"))
        agents.set_default_folder("", made["id"])
        self.assertEqual(agents.remove_project(made["id"]), web["path"])
        self.assertEqual((agents.list_projects(), agents.default_folder(), agents.default_group()), ([], web["path"], ""))
        self.assertEqual((chats.get_chat(one)["group"], chats.get_chat(one)["project"]), ("", web["path"]))
        with self.assertRaisesRegex(agents.AgentError, "no longer exists"):
            agents.save_project(made["id"], "Shop", [web, api])
        with self.assertRaisesRegex(agents.AgentError, "no longer exists"):
            agents.remove_project(made["id"])

    def test_a_new_project_from_nothing(self) -> None:
        web, api = self.folders("web", "api")
        old = agents.send_chat(None, "Old", web["path"])["id"]
        made = agents.save_project("", "Shop", [web])
        self.assertEqual((made["name"], [item["path"] for item in made["folders"]]), ("Shop", [web["path"]]))
        self.assertFalse(chats.get_chat(old).get("group"))  # chats it already had stay on their own
        agents.set_default_folder("", made["id"])
        self.assertEqual((agents.default_folder(), agents.default_group()), (web["path"], made["id"]))
        chat = agents.send_chat(None, "New", None, None, made["id"])["id"]
        self.assertEqual((chats.get_chat(chat)["group"], chats.get_chat(chat)["project"]), (made["id"], web["path"]))
        self.assertEqual(agents.save_project("", "", [api])["name"], "api")

    def test_each_task_has_its_folder_and_the_right_memory(self) -> None:
        web, api, shared = self.folders("web", "api", "shared")
        made = agents.save_project("", "Shop", [web, api, shared], web["path"])
        team.write_memory("Prices are in euros.", group=made["id"])
        team.write_memory("The page uses Svelte.", web["path"])
        team.write_memory("The server uses Go.", api["path"])
        chat = agents.send_chat(None, "Raise the price", None, None, made["id"])["id"]
        master = agents.require_agent(f"master-c{chat}")
        prompt = agents.role_prompt(master, "x")
        for part in ("right before TASK:", "Project memory: Prices are in euros.", "Memory of the folder web: The page uses Svelte."):
            self.assertIn(part, prompt)
        self.assertNotIn("Go.", prompt)
        # An unknown folder starts nobody, and the master is told which ones there are.
        self.reply(master["name"], "HANDOFF researcher\nFOLDER: apy\nTASK: Look")
        self.assertIn("There is no folder called apy in this project. Its folders are: web, api, shared.", self.turns[-1][1])
        self.assertNotIn("handoff", [kind for kind, _ in self.kinds(chat)])
        # Two agents at the same time, each with its own folder. One names it last, one by its path.
        self.reply(master["name"], f"HANDOFF researcher\nFOLDER: `API`\nTASK: Change the server\n\nHANDOFF researcher\nTASK: Change the page\nwith care\nFOLDER: {web['path']}\n\nHANDOFF researcher\nTASK: Compare both")
        events = [item for item in chats.read_events(chat) if item["kind"] == "handoff"]
        self.assertEqual([(item["text"], item.get("folder")) for item in events], [("Change the server", "api"), ("Change the page\nwith care", "web"), ("Compare both", None)])
        first, second, third = (agents.role_prompt(agents.require_agent(f"{name}-c{chat}"), "x") for name in ("researcher", "researcher-2", "researcher-3"))
        self.assertIn(f"But your task is in api, so work in {api['path']}.", first)
        self.assertIn("Memory of the folder api: The server uses Go.", first)
        self.assertNotIn("Svelte", first)
        self.assertIn("Your task is there.", second)
        self.assertIn("Svelte", second)
        self.assertNotIn("your task is", third.lower())
        # Memory is binding, and nothing is said about it when there is none.
        self.assertIn("Follow every rule in them", first)
        self.assertLess(first.index("The server uses Go."), first.index("Follow every rule in them"))
        for text in (first, second, third):
            self.assertIn("Prices are in euros.", text)
        # Whoever takes the task over keeps its folder, also when it is started again.
        taker = agents.give_job(chat, "researcher", "researcher-3")
        self.wait_turns()
        self.assertIn("The server uses Go.", agents.role_prompt(agents.require_agent(f"{taker}-c{chat}"), "x"))
        self.assertEqual(chats.read_events(chat)[-1].get("folder"), "api")
        # A folder taken out meanwhile no longer counts, and the agent works on.
        agents.save_project(made["id"], "Shop", [web, shared])
        self.assertNotIn("Go.", agents.role_prompt(agents.require_agent(f"{taker}-c{chat}"), "x"))
        # Reading another folder's memory makes no team folder in it.
        self.assertFalse((Path(shared["path"]) / ".stationcrew").exists())

    def test_the_master_keeps_two_kinds_of_memory(self) -> None:
        web, api = self.folders("web", "api")
        made = agents.save_project("", "Shop", [web], web["path"])
        chat = agents.send_chat(None, "Remember", None, None, made["id"])["id"]
        name = f"master-c{chat}"
        self.reply(name, "MEMORY\nTEXT: For the shop\nand all of it")
        self.assertIn("Project memory is saved.", self.turns[-1][1])
        self.reply(name, "MEMORY\nFOLDER: web\nTEXT: For the page")
        self.assertIn("The memory of the folder web is saved.", self.turns[-1][1])
        self.assertEqual((team.read_memory(group=made["id"]), team.read_memory(web["path"])), ("For the shop\nand all of it", "For the page"))
        self.reply(name, "MEMORY\nFOLDER: web")
        self.assertIn("For the page", self.turns[-1][1])
        self.reply(name, "MEMORY\nFOLDER: nope\nTEXT: Lost?")
        self.assertIn("no folder called nope", self.turns[-1][1])
        self.reply(name, "MEMORY")
        self.assertIn("For the shop", self.turns[-1][1])
        # In a plain folder nothing changes.
        plain = agents.send_chat(None, "Remember", api["path"])["id"]
        self.assertNotIn("Follow every rule", agents.role_prompt(agents.require_agent(f"master-c{plain}"), "x"))
        self.assertNotIn("FOLDER:", agents.role_prompt(agents.require_agent(f"master-c{plain}"), "x"))
        self.reply(f"master-c{plain}", "MEMORY\nTEXT: Only here")
        self.assertIn("Team memory is saved.", self.turns[-1][1])
        self.assertEqual(team.read_memory(api["path"]), "Only here")

    def test_folders_that_can_not_be_in_a_project(self) -> None:
        web, api = self.folders("web", "api")
        (self.root / "web" / "inner").mkdir()
        inner = {"path": str(self.root / "web" / "inner")}
        for folders, says in (([web, web], "already in"), ([web, inner], "is inside web"), ([inner, web], "is inside web"), ([web, {"path": str(self.root / "nope")}], "does not exist"), ([], "at least one")):
            with self.assertRaisesRegex(agents.AgentError, says):
                agents.save_project("", "Shop", folders, web["path"])
        # The same folder can be in two projects.
        agents.save_project("", "A", [web, api], web["path"])
        agents.save_project("", "B", [api, web], api["path"])
        self.assertEqual([item["name"] for item in agents.list_projects()], ["A", "B"])

    def test_a_missing_folder_does_not_stop_the_others(self) -> None:
        web, api = self.folders("web", "api")
        made = agents.save_project("", "Shop", [web, api], web["path"])
        chat = agents.send_chat(None, "Hi", None, None, made["id"])
        self.reply(f"master-c{chat['id']}", "DONE: ok")
        (self.root / "api").rename(self.root / "api-new")
        self.assertEqual([item["exists"] for item in agents.chat_folders(chats.get_chat(chat["id"]))], [True, False])
        self.assertIn("Missing at the moment, so leave them alone: api", agents.role_prompt(agents.require_agent(f"master-c{chat['id']}"), "x"))
        agents.save_project(made["id"], "Shop 2", [web, api])  # it can stay in the list
        agents.send_chat(chat["id"], "Go on")
        self.reply(f"master-c{chat['id']}", "DONE: ok")
        # Without the main folder nothing can start. The message is not lost in the chat.
        (self.root / "web").rename(self.root / "web-new")
        count = chats.get_chat(chat["id"])["count"]
        with self.assertRaisesRegex(agents.AgentError, "folder is missing"):
            agents.send_chat(chat["id"], "And now?")
        self.assertEqual(chats.get_chat(chat["id"])["count"], count)

    def test_a_chat_works_in_the_folder_the_user_chose(self) -> None:
        web, api, shared = self.folders("web", "api", "shared")
        made = agents.save_project("", "Shop", [web, api, shared])
        team.write_memory("The page uses Svelte.", web["path"])
        team.write_memory("The server uses Go.", api["path"])
        chat = agents.send_chat(None, "Raise the price", None, None, made["id"], focus=api["path"])["id"]
        self.assertEqual((chats.get_chat(chat)["project"], chats.get_chat(chat)["focus"]), (web["path"], api["path"]))
        master = agents.require_agent(f"master-c{chat}")
        self.assertEqual(str(master["cwd"]), api["path"])
        self.assertEqual(agents.other_folders(chats.get_chat(chat)), [web["path"], shared["path"]])
        prompt = agents.role_prompt(master, "x")
        for part in (f"Work in folder: {api['path']}.", f"all of them: api (the api): {api['path']}; web", "The user chose api for this chat: do the work there", "so every task is in that folder", "Go."):
            self.assertIn(part, prompt)
        self.assertNotIn("Svelte", prompt)
        # Its other agents start there too, unless their task is elsewhere: then they aren't told to stay.
        self.reply(master["name"], "HANDOFF researcher\nTASK: Look\n\nHANDOFF researcher\nFOLDER: web\nTASK: Change the page")
        first, second = (agents.require_agent(f"{name}-c{chat}") for name in ("researcher", "researcher-2"))
        self.assertEqual({str(first["cwd"]), str(second["cwd"])}, {api["path"]})
        self.assertIn("The user chose api", agents.role_prompt(first, "x"))
        self.assertNotIn("The user chose api", agents.role_prompt(second, "x"))
        self.assertIn(f"But your task is in web, so work in {web['path']}.", agents.role_prompt(second, "x"))
        # The program really starts there, and may write in the others.
        started = []

        def popen(cmd: list[str], **more: Any) -> Any:
            started.append((more["cwd"], [cmd[n + 1] for n, part in enumerate(cmd) if part == "--add-dir"]))
            raise OSError("not started")

        with mock.patch.object(agents, "which_runtime", side_effect=lambda runtime: runtime), mock.patch.object(agents.subprocess, "Popen", side_effect=popen), self.assertRaisesRegex(OSError, "not started"):
            RUN_TURN(first["name"], "Look")
        self.assertEqual((started[0][0], started[0][1][:2]), (api["path"], [web["path"], shared["path"]]))

    def test_another_folder_for_a_chat_that_exists(self) -> None:
        web, api = self.folders("web", "api")
        made = agents.save_project("", "Shop", [web, api])
        chat = agents.send_chat(None, "Hi", None, None, made["id"])["id"]
        name = f"master-c{chat}"
        self.assertNotIn("The user chose", agents.role_prompt(agents.require_agent(name), "x"))
        with self.assertRaisesRegex(agents.AgentError, "is working"):
            agents.focus_chat(chat, api["path"])
        self.reply(name, "DONE: ok")
        # The main folder is where its agents are already, so they go on. In another one they start over and read the chat.
        agents.focus_chat(chat, web["path"])
        self.assertFalse(chats.get_chat(chat).get("moved"))
        self.assertIn("The user chose web", agents.role_prompt(agents.require_agent(name), "x"))
        agents.focus_chat(chat, api["path"])
        self.assertEqual((str(agents.require_agent(name)["cwd"]), chats.get_chat(chat)["moved"]), (api["path"], True))
        count = chats.get_chat(chat)["count"]
        agents.focus_chat(chat, api["path"])  # nothing new, so nothing is said
        self.assertEqual((chats.get_chat(chat)["count"], chats.read_events(chat)[-1]["text"]), (count, "Now working in api"))
        agents.focus_chat(chat, "")
        self.assertEqual((str(agents.require_agent(name)["cwd"]), chats.read_events(chat)[-1]["text"]), (web["path"], "Now working in all folders of the project"))
        with self.assertRaisesRegex(agents.AgentError, "no longer in this project"):
            agents.focus_chat(chat, str(self.root))
        with self.assertRaisesRegex(agents.AgentError, "no longer in this project"):
            agents.send_chat(None, "Hi", None, None, made["id"], focus=str(self.root))
        # A chosen folder that is gone is said before the message is taken.
        agents.focus_chat(chat, api["path"])
        (self.root / "api").rename(self.root / "api-new")
        with self.assertRaisesRegex(agents.AgentError, "works in is missing"):
            agents.send_chat(chat, "And now?")
        agents.focus_chat(chat, "")
        with self.assertRaisesRegex(agents.AgentError, "missing at the moment"):
            agents.focus_chat(chat, api["path"])

    def test_the_chosen_folder_when_the_project_changes(self) -> None:
        web, api, shared = self.folders("web", "api", "shared")
        made = agents.save_project("", "Shop", [web, api, shared])
        chat = agents.send_chat(None, "Hi", None, None, made["id"], focus=api["path"])["id"]
        name, cwd = f"master-c{chat}", lambda: str(agents.require_agent(f"master-c{chat}")["cwd"])
        with self.assertRaisesRegex(agents.AgentError, "is working in api"):
            agents.save_project(made["id"], "Shop", [web, shared])
        with self.assertRaisesRegex(agents.AgentError, "is working in api"):
            agents.remove_project(made["id"])
        self.assertEqual(len(agents.list_projects()), 1)
        self.reply(name, "DONE: ok")
        # Another main folder doesn't move its agents.
        agents.save_project(made["id"], "Shop", [shared, web, api])
        self.assertEqual((chats.get_chat(chat)["project"], chats.get_chat(chat).get("moved"), cwd()), (shared["path"], None, api["path"]))
        self.assertNotIn("note", [kind for kind, _ in self.kinds(chat)])
        # Without its folder it goes on in the main one, and says so.
        agents.save_project(made["id"], "Shop", [shared, web])
        self.assertEqual((chats.get_chat(chat)["focus"], chats.get_chat(chat)["moved"], cwd()), ("", True, shared["path"]))
        self.assertEqual(chats.read_events(chat)[-1]["text"], f"Now working in {shared['path']}")
        # The same when the project is removed, or the chat moves to another one.
        agents.focus_chat(chat, web["path"])
        agents.remove_project(made["id"])
        self.assertEqual((chats.get_chat(chat)["focus"], chats.get_chat(chat)["group"], cwd()), ("", "", shared["path"]))
        again = agents.save_project("", "Shop", [web, api])
        agents.move_chat(chat, "", again["id"])
        agents.focus_chat(chat, api["path"])
        agents.move_chat(chat, shared["path"])
        self.assertEqual((chats.get_chat(chat)["focus"], cwd()), ("", shared["path"]))

    def test_each_provider_is_given_the_further_folders(self) -> None:
        with mock.patch.object(agents, "which_runtime", side_effect=lambda runtime: runtime):
            for runtime in ("claude", "codex", "cursor"):
                agent = {"runtime": runtime, "cwd": "main", "further": ["C:\\two words", "/three"]}
                for session in (None, "s"):
                    cmd = agents.build_command(agent, "the prompt", session)
                    at = cmd.index("--add-dir")
                    self.assertEqual(cmd[at : at + 4], ["--add-dir", "C:\\two words", "--add-dir", "/three"])
                    # Claude reads words as folders up to the next option. Codex only knows the option before "resume".
                    if runtime == "claude":
                        self.assertTrue(cmd[at + 4].startswith("-"), cmd)
                    if runtime == "codex" and session:
                        self.assertLess(at, cmd.index("resume"))
                self.assertNotIn("--add-dir", agents.build_command({**agent, "further": []}, "the prompt", None))

    def test_a_master_with_everything_in_a_file_still_knows_its_job(self) -> None:
        web, api = self.folders("web", "api")
        made = agents.save_project("", "Shop", [web, api], web["path"])
        chat = agents.send_chat(None, "Change both", None, None, made["id"])["id"]
        name = f"master-c{chat}"
        self.assertNotIn("Folders with a memory", agents.role_prompt(agents.require_agent(name), "x"))
        team.write_memory("Prices without a currency.", api["path"])
        self.assertIn("Folders with a memory: api.", agents.role_prompt(agents.require_agent(name), "x"))
        # Even its instructions alone don't fit in a command.
        team.write_memory("Long. " * 2000, group=made["id"])
        cfg = agents.load_config()
        next(item for item in cfg["agents"] if item["name"] == name)["runtime"] = "cursor"
        agents.save_config(cfg)
        started = []

        def popen(cmd: list[str], **_: Any) -> Any:
            started.append(" ".join(cmd))
            raise OSError("not started")

        with mock.patch.object(agents, "which_runtime", side_effect=lambda runtime: runtime), mock.patch.object(agents.subprocess, "Popen", side_effect=popen), self.assertRaisesRegex(OSError, "not started"):
            RUN_TURN(name, "Change both")
        self.assertEqual(len(started), 1)
        self.assertLess(len(started[0]), agents.COMMAND_LIMIT)
        for part in ("TASK.md", "HANDOFF", "DONE:", "never start subagents"):
            self.assertIn(part, started[0])

    def test_parse_chat_reply(self) -> None:
        parse = commands.parse_chat_reply
        self.assertIsNone(parse("Memory usage is fine.\nStop here if happy."))
        self.assertEqual(parse("Notes first.\n**DONE:** Yes")["text"], "Notes first.\n\nYes")
        self.assertEqual(parse("HANDOFF researcher\nTASK: a\nb")["task"], "a\nb")
        self.assertEqual(parse("MEMORY\nTEXT: keep it short")["text"], "keep it short")


if __name__ == "__main__":
    unittest.main()
