"""Packaging: one version everywhere, old data is copied once, and starting up is safe."""

from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import stationcrew  # noqa: E402
from stationcrew import agents, cli, launch, paths, setup_flow, upgrade  # noqa: E402


class PackageTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.old, self.home, self.work = base / "old", base / "home", base / "work"
        self.old.mkdir()
        self.work.mkdir()
        for patch in (
            mock.patch.object(paths, "ROOT", self.home),
            mock.patch.object(paths, "CONFIG_PATH", self.home / "agents.json"),
            mock.patch.object(agents, "CONFIG_PATH", self.home / "agents.json"),
            mock.patch.object(agents, "ROOT", self.home),
            mock.patch.object(agents, "STATE_DIR", self.home / "state"),
            mock.patch.object(upgrade, "port_in_use", return_value=False),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def settings(self) -> dict:
        return json.loads((self.home / "agents.json").read_text(encoding="utf-8"))

    def old_data(self, **cfg) -> None:
        (self.old / ".state" / "chats").mkdir(parents=True)
        (self.old / ".state" / "chats" / "1.jsonl").write_text("hi", encoding="utf-8")
        (self.old / "agents.json").write_text(json.dumps({"agents": [], **cfg}), encoding="utf-8")

    def test_npm_and_python_packages_have_the_same_version(self) -> None:
        npm = json.loads((ROOT / "npm" / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(npm["version"], stationcrew.__version__)

    def test_old_data_is_copied_once_and_kept(self) -> None:
        self.old_data(project=str(self.work))
        self.assertTrue(upgrade.copy_old_data(self.old))
        self.assertEqual((self.home / "state" / "chats" / "1.jsonl").read_text(encoding="utf-8"), "hi")
        self.assertEqual(self.settings()["folders"], [str(self.work), str(self.old)])
        self.assertTrue((self.old / ".state" / "chats" / "1.jsonl").exists())
        (self.home / "agents.json").write_text('{"agents": ["mine"]}', encoding="utf-8")
        self.assertFalse(upgrade.copy_old_data(self.old))
        self.assertEqual(self.settings(), {"agents": ["mine"]})

    def test_links_out_of_the_old_folder_are_not_followed(self) -> None:
        self.old_data()
        (self.old / "workspace").mkdir()
        try:
            os.symlink(self.work, self.old / "workspace" / "skill", target_is_directory=True)
        except OSError:
            self.skipTest("this computer doesn't allow links")
        upgrade.copy_old_data(self.old)
        self.assertEqual(list((self.home / "workspace").iterdir()), [])

    def test_pinned_folders_survive_the_copy(self) -> None:
        self.old_data(folders=["x"])
        upgrade.copy_old_data(self.old)
        self.assertEqual(self.settings()["folders"], ["x"])

    def test_nothing_is_copied_while_the_old_version_runs(self) -> None:
        self.old_data()
        with mock.patch.object(upgrade, "port_in_use", return_value=True), self.assertRaises(SystemExit):
            upgrade.copy_old_data(self.old)
        self.assertFalse(self.home.exists())

    def test_first_run_uses_the_current_folder_but_never_the_home_folder(self) -> None:
        self.addCleanup(os.chdir, os.getcwd())
        for name, value in (("find_providers", ["claude"]), ("interactive", False)):
            patch = mock.patch.object(setup_flow, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)
        for folder, project in ((self.work, str(self.work)), (self.work.parent, None)):
            (self.home / "agents.json").unlink(missing_ok=True)
            os.chdir(folder)
            with mock.patch.object(Path, "home", return_value=self.work.parent):
                setup_flow.first_run(cli.first_project())
            self.assertEqual(self.settings().get("project"), project)
            self.assertIn("orchestrator", [item["name"] for item in self.settings()["agents"]])
        os.chdir(self.work)
        setup_flow.first_run(cli.first_project())
        self.assertIsNone(self.settings().get("project"))


class StartCommandTests(unittest.TestCase):
    def test_it_is_the_one_that_was_used(self) -> None:
        def command(prefix: str = "/usr", source: str = "/usr/lib/stationcrew/launch.py", **env: str) -> str:
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "prefix", prefix), mock.patch.object(launch, "__file__", source):
                return launch.command()

        self.assertEqual(command(), "stationcrew")
        self.assertEqual(command(STATIONCREW_PORT="8765"), "stationcrew")
        self.assertEqual(command("/home/me/.cache/uv/archive-v0/abc"), "uvx stationcrew")
        self.assertEqual(command("/home/me/.cache/uv/archive-v0/abc", STATIONCREW_STARTED_BY="npx", STATIONCREW_PORT="8901"), "npx stationcrew --port 8901")
        self.assertRegex(command(source=str(ROOT / "stationcrew" / "launch.py")), r"^uv run --project \S.* stationcrew$")
        # Another home holds other chats, so the command has to name it.
        with mock.patch.object(paths, "ROOT", Path("/tmp/it's here")):
            self.assertRegex(command(STATIONCREW_HOME="x"), r"STATIONCREW_HOME='.*'; stationcrew$" if os.name == "nt" else r"^STATIONCREW_HOME='.* stationcrew$")


class PortTests(unittest.TestCase):
    def test_a_second_server_does_not_start(self) -> None:
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            with mock.patch.object(setup_flow, "first_run") as started, self.assertRaisesRegex(SystemExit, "in use"):
                cli.serve(["--port", str(busy.getsockname()[1])])
        started.assert_not_called()


if __name__ == "__main__":
    unittest.main()
