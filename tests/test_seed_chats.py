"""tools/seed_chats.py: test chats for the chat list, stored as the app stores them."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "seed_chats.py"


def seed(home: Path) -> subprocess.CompletedProcess[str]:
    # Its own process: stationcrew finds its home when it is imported, and this one's belongs to the other tests.
    return subprocess.run([sys.executable, str(SCRIPT), str(home)], capture_output=True, text=True, timeout=60, cwd=ROOT)


class SeedTests(unittest.TestCase):
    def test_an_empty_home_gets_a_project_and_chats_without_one(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder, "home")
            done = seed(home)
            self.assertEqual(done.returncode, 0, done.stderr)
            saved = sorted(json.loads((home / "state" / "chats.json").read_text(encoding="utf-8"))["chats"], key=lambda chat: chat["updated"], reverse=True)
            project = str(home.resolve() / "projects" / "shop")
            # Newest first, and each with a message and a reply that was read.
            self.assertEqual([(chat["title"], chat["project"]) for chat in saved], [("Loose chat 2", None), ("Loose chat 1", None), *((f"Shop chat {n}", project) for n in range(5, 0, -1))])
            self.assertTrue(all((chat["count"], chat["unread"], chat["last_kind"]) == (2, 0, "reply") for chat in saved))
            self.assertEqual(len((home / "state" / "chats" / "1.jsonl").read_text(encoding="utf-8").splitlines()), 2)
            self.assertTrue(Path(project).is_dir())
            # Never twice into the same home.
            again = seed(home)
            self.assertNotEqual(again.returncode, 0)
            self.assertIn("already has chats", again.stderr)


if __name__ == "__main__":
    unittest.main()
