"""Reading an agent's full run, and keeping what the page saves for each chat."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from stationcrew import agents, chats, commands, runs, security, server, views  # noqa: E402
from tests.test_workspace import use_home  # noqa: E402


class RunTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        use_home(self, Path(tmp.name) / "home")
        self.chat = chats.create_chat("Build", None)["id"]
        self.name = agents.add_chat_member(self.chat, "tester", "claude", role="tester")

    def log(self, *lines: str) -> None:
        for line in lines:
            agents.append_log(self.name, f"[10:20:30] {line}")

    def steps(self, after: int = 0) -> list[tuple[str, str]]:
        return [(item["kind"], item["text"]) for item in runs.read(self.chat, "tester", after)["steps"]]

    def test_a_log_becomes_steps(self) -> None:
        self.log("START x", "session abc", "YOU: Test it\n[ ] all browsers\n\nThoroughly", f"{self.name}: On it", "tool: Bash: npm test", "HANDOFF x", "ERROR: broke", "EXIT 1", "npm warn", "DONE", "KILLED pid=3")
        self.assertEqual(self.steps(), [
            ("task", "Test it\n[ ] all browsers\n\nThoroughly"), ("say", "On it"), ("tool", "Bash: npm test"), ("error", "broke"), ("error", "EXIT 1"),
            ("note", "npm warn"), ("done", ""), ("stopped", ""),
        ])

    def test_only_new_steps_are_read(self) -> None:
        self.log("YOU: One")
        first = runs.read(self.chat, "tester")
        self.assertEqual(runs.read(self.chat, "tester", first["next"]), {"steps": [], "next": first["next"]})
        self.log(f"{self.name}: Two\u2028still two")
        self.assertEqual(self.steps(first["next"]), [("say", "Two\u2028still two")])
        with agents.log_path(self.name).open("a", encoding="utf-8") as fh:
            fh.write("a late line\n[10:20:31] half")
        self.assertEqual(self.steps(first["next"])[-1], ("say", "Two\u2028still two\na late line"))
        self.assertEqual(self.steps(10**9)[0], ("task", "One"))
        self.assertEqual(runs.read(self.chat, "nobody"), {"steps": [], "next": 0})

    def test_every_provider_says_which_tool_it_used(self) -> None:
        def used(runtime: str, event: dict) -> list[str]:
            with mock.patch.object(agents, "append_log") as log:
                agents.handle_event("x", runtime, event, {})
            return [call.args[1].split("] ", 1)[1] for call in log.call_args_list]

        content = [{"type": "text", "text": "Hi"}, {"type": "tool_use", "name": "Bash", "input": {"command": "npm\n test", "description": "d"}}, {"type": "tool_use", "name": "mcp__browser__click", "input": {}}]
        self.assertEqual(used("claude", {"type": "assistant", "message": {"content": content}}), ["x: Hi", "tool: Bash: npm test", "tool: browser click"])
        call = {"readToolCall": {"args": {"path": "a.py", "limit": 3}}, "toolCallId": "1"}
        self.assertEqual(used("cursor", {"type": "tool_call", "subtype": "started", "tool_call": call}), ["tool: Read: a.py"])
        self.assertEqual(used("cursor", {"type": "tool_call", "subtype": "completed", "tool_call": call}), [])
        done = lambda **item: {"type": "item.completed", "item": item}
        self.assertEqual(used("codex", done(type="command_execution", command="ls")), ["tool: Shell: ls"])
        self.assertEqual(used("codex", done(type="file_change", changes=[{"path": "a"}, {"path": "b"}])), ["tool: Edit: a, b"])
        self.assertEqual(used("codex", done(type="mcp_tool_call", server="browser", tool="open", arguments={"url": "http://x"})), ["tool: browser open: http://x"])

    def test_older_cursor_lines_stay_readable(self) -> None:
        old = 'tool: {"readToolCall": {"args": {"path": "C:\\\\work\\\\a.py", "limit": 40}}, "hookAddit'
        self.log(old, old, 'tool: {"awaitToolCall": {"args": {"taskId": "5"')
        self.assertEqual(self.steps(), [("tool", "Read: C:\\work\\a.py"), ("tool", "Await")])

    def test_a_cursor_reply_is_only_its_last_message(self) -> None:
        said = lambda text: {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}  # noqa: E731
        first, last = "I'll read the file first.", "HANDOFF tester\nTASK: Check it"
        for runtime, events, reply in (
            ("cursor", [said(first), said(last), {"type": "result", "result": first + last}], last),
            ("cursor", [{"type": "result", "result": last}], last),
            ("cursor", [said(first), {"type": "result", "result": "Something else"}], "Something else"),
            ("claude", [said(first), said(last), {"type": "result", "result": last}], last),
        ):
            state: dict = {}
            with mock.patch.object(agents, "append_log"):
                for event in events:
                    agents.handle_event("x", runtime, event, state)
            self.assertEqual(state["last_reply"], reply)
        self.assertEqual(commands.parse_chat_reply(last)["agent"], "tester")

    def test_layouts_and_drafts_are_kept_until_the_chat_is_deleted(self) -> None:
        client = TestClient(server.app, base_url="http://127.0.0.1:8765")
        client.get("/workspace", params={"token": security.token()})
        send = lambda number, body: client.post(f"/api/views/{number}", json=body, headers={"Origin": "http://127.0.0.1:8765"}).status_code
        layout = {"wide": True, "panes": [{"tabs": ["crew", "run:tester"], "on": 1}], "root": "/work/shop"}
        self.assertEqual(send(self.chat, {"layout": layout}), 200)
        self.assertEqual(send(self.chat, {"draft": "Half"}), 200)
        self.assertEqual(send("new", {"draft": "Other"}), 200)
        self.assertIn(send("99", {"draft": "x"}), {400, 404})
        self.assertEqual(send(self.chat, {"layout": {"panes": [{"tabs": []}] * 51}}), 422)
        self.assertEqual(send(self.chat, {"layout": {"panes": [{"tabs": ["crew"], "box": {"x": -1, "y": 0, "w": 300, "h": 200}}]}}), 422)
        self.assertEqual(client.get("/api/views").json()["views"], {self.chat: {"layout": layout, "draft": "Half"}, "new": {"draft": "Other"}})
        self.assertEqual(send(self.chat, {"layout": {"panes": [{"tabs": ["crew"], "tile": {"x": 0, "y": 0, "w": 12001, "h": 12000}}]}}), 422)
        # Panes keep their places, side by side or floating.
        beside = {"wide": False, "panes": [{"tabs": [name], "on": 0, "tile": {"x": 6000 * i, "y": 0, "w": 6000, "h": 12000}} for i, name in enumerate(("crew", "flow"))]}
        self.assertEqual(send(self.chat, {"layout": beside}), 200)
        self.assertEqual(views.load()[self.chat]["layout"], beside)
        placed = {"wide": False, "free": True, "panes": [{"tabs": [name], "on": 0, "box": {"x": 8 + 300 * i, "y": 8, "w": 290, "h": 200, "z": i + 1}} for i, name in enumerate(("crew", "flow", "web"))]}
        self.assertEqual(send(self.chat, {"layout": placed}), 200)
        self.assertEqual(views.load()[self.chat]["layout"], placed)
        agents.delete_chat(self.chat)
        self.assertEqual(views.load(), {"new": {"draft": "Other"}})
        views._path().write_text("{broken", encoding="utf-8")
        self.assertEqual(views.load(), {})


if __name__ == "__main__":
    unittest.main()
