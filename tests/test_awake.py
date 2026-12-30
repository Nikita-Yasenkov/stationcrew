"""Keeping the computer awake: when, and that it ends again."""

from __future__ import annotations

import ctypes
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from stationcrew import agents, awake, outside, shifts  # noqa: E402
from test_workspace import use_home  # noqa: E402

WAITS = [sys.executable, "-c", "import sys; sys.stdin.read()"]


class AwakeTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        use_home(self, Path(tmp.name).resolve() / "home")
        self.awake, self.now, self.working = awake.Awake(), 1000.0, False
        self.chat, self.next = {}, 9 * 3600.0  # what the working chat is, and how long until the next shift
        for patch in (mock.patch.object(awake, "awake", self.awake), mock.patch.object(awake.time, "monotonic", side_effect=lambda: self.now),
                      mock.patch.object(agents, "list_chats", side_effect=lambda: [{"working": None}, {"working": {"who": "master"} if self.working else None, **self.chat}]),
                      mock.patch.object(shifts.rota, "soon", side_effect=lambda seconds: self.next <= seconds)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.awake.release)

    def test_when_it_is_wanted(self) -> None:
        self.working = True
        self.assertFalse(self.awake.wanted())  # off until the user turns it on
        awake.set_mode("work")
        self.assertTrue(self.awake.wanted())
        self.working = False
        self.now += awake.REST_SECONDS - 1
        self.assertTrue(self.awake.wanted())
        self.now += 2
        self.assertFalse(self.awake.wanted())
        outside._save({**outside._load(), "on": True})
        self.assertFalse(self.awake.wanted())
        awake.set_mode("devices")
        self.assertTrue(self.awake.wanted())
        outside._save({**outside._load(), "on": False})
        self.assertFalse(self.awake.wanted())
        self.assertRaises(agents.AgentError, awake.set_mode, "always")
        agents.save_config({**agents.load_config(), "awake": ["?"]})
        self.assertEqual(awake.mode(), "never")

    def test_for_the_shifts_of_workers(self) -> None:
        wanted = self.awake.wanted
        self.next = 1.0
        self.assertFalse(wanted())  # off until the user turns it on
        awake.set_for_shifts("before")
        self.assertTrue(wanted())
        self.next, self.now = 8 * 3600 + 1.0, self.now + awake.REST_SECONDS
        self.assertFalse(wanted())
        self.next -= 1
        self.assertTrue(wanted())
        # The shift is due: until its chat works, and then until it is done.
        self.next, self.now = 24 * 3600.0, self.now + awake.REST_SECONDS - 1
        self.assertTrue(wanted())
        self.working, self.chat, self.now = True, {"worker": "mail"}, self.now + 3600
        self.assertTrue(wanted())
        self.chat, self.now = {}, self.now + awake.REST_SECONDS
        self.assertFalse(wanted())  # any other chat has a choice of its own
        awake.set_mode("work")
        self.assertTrue(wanted())
        awake.set_mode("never")
        self.working, self.now = False, self.now + awake.REST_SECONDS
        awake.set_for_shifts("always")
        self.assertTrue(wanted())
        self.next, self.now = float("nan"), self.now + awake.REST_SECONDS  # no worker is on
        self.assertFalse(wanted())
        self.assertRaises(agents.AgentError, awake.set_for_shifts, "work")
        for wrong in ("work", ["?"], 8):
            agents.save_config({**agents.load_config(), "awake_shifts": wrong})
            self.assertEqual(awake.for_shifts(), "never")

    def test_a_program_holds_it_on_other_systems(self) -> None:
        awake.set_mode("work")
        self.working = True
        with mock.patch.object(awake.sys, "platform", "linux"):
            self.assertIn("systemd-inhibit", awake._command())
            with mock.patch.object(awake, "_command", return_value=WAITS):
                self.awake.round()
                held = self.awake.process
                self.assertEqual((self.awake.held, held.poll()), (True, None))
                self.awake.round()
                self.assertIs(self.awake.process, held)
                self.working = False
                self.now += awake.REST_SECONDS + 1
                self.awake.round()
                self.assertEqual((self.awake.held, held.returncode), (False, 0))
            # Refused, or not there: the page says so, and it is not asked for all the time.
            self.working = True
            with mock.patch.object(awake, "_command", return_value=[sys.executable, "-c", "raise SystemExit(1)"]):
                self.awake.round()
                self.awake.process.wait(20)
                self.awake.round()
            self.assertEqual(self.awake.status(), {"mode": "work", "shifts": "never", "held": False, "problem": "failed"})
            with mock.patch.object(awake, "_command", return_value=["no-such-program-here"]) as command:
                self.awake.round()
                command.assert_not_called()
                self.now += awake.AGAIN_SECONDS
                self.awake.round()
                command.assert_called_once()
            self.assertEqual(self.awake.status()["problem"], "missing")

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_windows_is_told(self) -> None:
        def told() -> int:
            """What this thread asked Windows for."""
            before = ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(awake.CONTINUOUS)) & 0xFFFFFFFF
            ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(before))
            return before

        awake.set_mode("work")
        self.working = True
        self.awake.round()
        self.assertEqual((self.awake.held, told()), (True, awake.CONTINUOUS | awake.SYSTEM_REQUIRED))
        self.awake.release()
        self.assertEqual((self.awake.held, told()), (False, awake.CONTINUOUS))

    def test_the_setting_counts_at_once_and_the_end_lets_go(self) -> None:
        self.working = True
        with mock.patch.object(awake.Awake, "hold", lambda one: setattr(one, "held", True)):
            self.awake.begin()
            try:
                awake.set_mode("work")
                end = time.perf_counter() + 5
                while not self.awake.held and time.perf_counter() < end:
                    time.sleep(0.01)
                self.assertTrue(self.awake.held)
            finally:
                self.awake.end()
        self.assertEqual((self.awake.held, self.awake.thread), (False, None))


if __name__ == "__main__":
    unittest.main()
