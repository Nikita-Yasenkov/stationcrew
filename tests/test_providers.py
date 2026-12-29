"""Provider checks: what each status means, and that nothing about the account gets out."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import agents  # noqa: E402
from stationcrew import providers  # noqa: E402
from stationcrew import team  # noqa: E402


class ProviderTests(unittest.TestCase):
    def check(self, provider: str, code: int = 0, out: str = "", err: str = "") -> dict:
        done = subprocess.CompletedProcess([], code, out, err)
        with mock.patch.object(agents, "which_runtime", return_value="tool"), mock.patch.object(providers.subprocess, "run", return_value=done):
            return providers.check(provider)

    def test_signed_in_or_not(self) -> None:
        for provider, code, out, err, state, known in (
            ("claude", 0, '{"loggedIn": true, "email": "me@example.com"}', "", "ready", True),
            ("claude", 1, '{"loggedIn": false}', "", "sign", True),
            ("cursor", 0, '{"isAuthenticated": true, "userInfo": {"email": "me@example.com"}}', "", "ready", True),
            ("cursor", 0, '{"isAuthenticated": false}', "", "sign", True),
            ("codex", 0, "", "Logged in using ChatGPT me@example.com", "ready", True),
            ("codex", 1, "", "WARNING: something else\nNot logged in\n", "sign", True),
            # An unclear answer never claims the user is signed out.
            ("codex", 1, "", "Error loading configuration", "ready", False),
            ("claude", 1, "unknown command", "", "ready", False),
            ("claude", 0, "[]", "", "ready", False),
            ("cursor", 0, '{"isAuthenticated": "yes"}', "", "ready", False),
        ):
            with self.subTest(provider=provider, out=out or err):
                got = self.check(provider, code, out, err)
                self.assertEqual((got["state"], got["known"]), (state, known))
                self.assertNotIn("example.com", json.dumps(got))

    def test_a_provider_that_hangs_or_is_missing(self) -> None:
        with mock.patch.object(agents, "which_runtime", return_value="tool"), mock.patch.object(providers.subprocess, "run", side_effect=subprocess.TimeoutExpired("tool", 20)):
            self.assertEqual([(item["state"], item["known"]) for item in providers.check_all()], [("ready", False)] * 3)
        with mock.patch.object(agents, "which_runtime", side_effect=agents.AgentError("not found")), mock.patch.object(providers.subprocess, "run") as run:
            self.assertEqual({item["state"] for item in providers.check_all()}, {"none"})
        run.assert_not_called()
        with self.assertRaises(agents.AgentError):
            providers.check("other")

    def test_install_commands_fit_the_system(self) -> None:
        for system, claude, codex in (("win32", "irm ", ""), ("darwin", "curl ", "curl "), ("linux", "curl ", "curl ")):
            with self.subTest(system=system), mock.patch.object(providers.sys, "platform", system), mock.patch.object(agents, "which_runtime", side_effect=agents.AgentError("no")):
                got = {item["id"]: item for item in providers.check_all()}
                self.assertTrue(got["claude"]["install"].startswith(claude))
                self.assertEqual(got["codex"]["install"][:5], codex)
                self.assertEqual(got["cursor"]["install"], "")
                self.assertTrue(all(item["link"].startswith("https://") for item in got.values()))

    def test_signing_in(self) -> None:
        with mock.patch.object(agents, "which_runtime", return_value="C:\\my tools\\claude.cmd"), mock.patch.object(providers.subprocess, "Popen") as opened, mock.patch.object(providers.subprocess, "CREATE_NEW_CONSOLE", 16, create=True):
            with mock.patch.object(providers.os, "name", "posix"):
                self.assertEqual(providers.sign_in("cursor"), {"opened": False, "command": "agent login"})
            opened.assert_not_called()
            with mock.patch.object(providers.os, "name", "nt"):
                self.assertEqual(providers.sign_in("claude"), {"opened": True, "command": "claude auth login"})
            self.assertEqual(opened.call_args.args[0], 'cmd /k ""C:\\my tools\\claude.cmd" auth login"')


class MemoryTests(unittest.TestCase):
    def test_long_memory_is_whole_for_editing_and_short_for_agents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(team, "append_timeline"):
            text = "a" * 5000 + " end"
            team.write_memory(text, tmp)
            self.assertEqual(team.whole_memory(tmp), text)
            self.assertEqual(len(team.read_memory(tmp)), team.MEMORY_LIMIT)


if __name__ == "__main__":
    unittest.main()
