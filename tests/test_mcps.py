"""MCP servers: keys stay private, switches reach the CLIs, and config edits never lose anything."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import agent_files  # noqa: E402
from stationcrew import agents  # noqa: E402
from stationcrew import mcps  # noqa: E402
from stationcrew import team  # noqa: E402

CODEX = """# my notes
model = "x"

[mcp_servers.keep] # stays
command = "a"

[mcp_servers.gone]
command = "b"
[mcp_servers.gone.env]
KEY = "v"

[other]
list = [1, 2]
"""


class HomeCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.repo = self.home / "repo"
        self.repo.mkdir()
        self.config = self.home / "agents.json"
        self.config.write_text(json.dumps({"agents": [], "folders": [str(self.repo)]}), encoding="utf-8")
        self.put(".claude.json", {"mcpServers": {"docs": {"url": "https://u:secret1@docs.dev/mcp?key=secret2", "headers": {"A": "secret3"}}}})
        self.put(".cursor/mcp.json", {"other": 1, "mcpServers": {"db": {"command": "npx", "args": ["secret4"]}}})
        (self.home / ".codex").mkdir()
        self.codex = self.home / ".codex" / "config.toml"
        self.codex.write_bytes(CODEX.replace("\n", "\r\n").encode())
        for patch in (
            mock.patch.object(Path, "home", return_value=self.home),
            mock.patch.object(agents, "ROOT", self.home),
            mock.patch.object(agents, "CONFIG_PATH", self.config),
            mock.patch.object(agents, "STATE_DIR", self.home / "state"),
            mock.patch.object(agents, "which_runtime", side_effect=lambda runtime: runtime),
            mock.patch.object(agents, "start_agent"),
            mock.patch.object(team, "STATE_DIR", self.home / "state"),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def put(self, name: str, data: dict) -> None:
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")


class FindAppTests(unittest.TestCase):
    def test_apps_installed_with_fnm_are_found_without_its_terminal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve() / "fnm" / "aliases" / "default"
            folder.mkdir(parents=True)
            windows = os.name == "nt"
            for name in ("claude", "codex"):
                app = folder / (f"{name}.cmd" if windows else name)
                app.write_text("@echo 1.0", encoding="utf-8")
                app.chmod(0o755)
            home = Path(tmp).resolve()
            clean = {"APPDATA": str(home), "LOCALAPPDATA": tmp, "FNM_DIR": "", "PATH": ""} if windows else {"FNM_DIR": str(home / "fnm"), "PATH": ""}
            with mock.patch.dict(agents.os.environ, clean), mock.patch.object(agents, "_runtime_works", return_value=True):
                for runtime in ("claude", "codex"):
                    self.assertEqual(Path(agents.which_runtime(runtime)).parent, folder)


class McpTests(HomeCase):
    def test_lists_every_cli_without_keys(self) -> None:
        self.put("repo/.mcp.json", {"mcpServers": {"team": {"command": "C:\\bin\\srv.exe", "env": {"K": "secret5"}}}})
        text = json.dumps(mcps.catalog())
        self.assertEqual({item["id"] for item in mcps.catalog()}, {"claude:docs", "claude:team", "cursor:db", "codex:keep", "codex:gone"})
        self.assertNotIn("secret", text)

    def test_switched_off_servers_reach_the_launch_command(self) -> None:
        self.assertEqual(mcps.launch_args("claude"), [])
        mcps.set_on("claude:docs", False)
        mcps.set_on("codex:keep", False)
        cmd = agents.build_command({"runtime": "claude", "cwd": "x"}, "", None)
        settings = json.loads(Path(cmd[cmd.index("--settings") + 1]).read_text(encoding="utf-8"))
        self.assertEqual(settings, {"deniedMcpServers": [{"serverName": "docs"}]})
        self.assertIn("mcp_servers.keep.enabled=false", agents.build_command({"runtime": "codex", "cwd": "x"}, "hi", "s"))
        mcps.set_on("claude:docs", True)
        self.assertEqual(mcps.launch_args("claude"), [])

    def test_a_damaged_switch_file_does_not_turn_servers_back_on(self) -> None:
        mcps.set_on("claude:docs", False)
        (self.home / "state" / "mcp.json").write_text("{", encoding="utf-8")
        with self.assertRaises(mcps.McpError):
            agents.build_command({"runtime": "claude", "cwd": "x"}, "", None)

    def test_cursor_switches_once_per_folder_and_stops_if_that_fails(self) -> None:
        mcps.set_on("cursor:db", False)
        with mock.patch.object(mcps, "_cli", side_effect=mcps.McpError("no")), self.assertRaises(mcps.McpError):
            mcps.prepare("cursor", self.repo)
        with mock.patch.object(mcps, "_cli") as cli:
            mcps.prepare("cursor", self.repo)
            mcps.prepare("cursor", self.repo)
            mcps.set_on("cursor:db", True)
            mcps.prepare("cursor", self.repo)
        self.assertEqual([call.args[1] for call in cli.call_args_list], [["disable", "db"], ["enable", "db"]])

    def test_unsafe_names_from_project_files_never_reach_a_command(self) -> None:
        self.put("repo/.cursor/mcp.json", {"mcpServers": {"x&calc": {"command": "a"}}})
        with self.assertRaisesRegex(mcps.McpError, "characters"):
            mcps.set_on("cursor:x&calc", False)

    def test_add_writes_each_config_and_keeps_the_rest(self) -> None:
        with mock.patch.object(mcps, "_cli") as cli:
            done = mcps.add("new", ["claude", "cursor", "codex"], "", 'npx -y "C:\\my docs" --x="a b"', {"KEY": 'va"l\\ue'})
        self.assertEqual(done, {"added": ["claude", "cursor", "codex"], "failed": {}})
        self.assertNotIn("va", " ".join(cli.call_args.args[1]))
        self.assertIn("npx", json.loads(cli.call_args.kwargs["stdin"])["args"] + [json.loads(cli.call_args.kwargs["stdin"])["command"]])
        args = ["-y", "C:\\my docs", "--x=a b"]
        cursor = json.loads((self.home / ".cursor/mcp.json").read_text(encoding="utf-8"))
        self.assertEqual(cursor["mcpServers"]["new"], {"command": "npx", "args": args, "env": {"KEY": 'va"l\\ue'}})
        self.assertEqual((cursor["other"], cursor["mcpServers"]["db"]["args"]), (1, ["secret4"]))
        self.assertTrue(self.codex.read_text(encoding="utf-8").startswith("# my notes"))
        self.assertEqual(mcps._codex_servers()["new"], {"command": "npx", "args": args, "env": {"KEY": 'va"l\\ue'}})
        with self.assertRaisesRegex(mcps.McpError, "already has"):
            mcps.add("NEW", ["cursor"], "https://a.dev", "", {})

    def test_remove_cuts_only_that_codex_server(self) -> None:
        mcps.remove("codex:gone")
        want = CODEX.replace('[mcp_servers.gone]\ncommand = "b"\n[mcp_servers.gone.env]\nKEY = "v"\n\n', "")
        self.assertEqual(self.codex.read_bytes(), want.replace("\n", "\r\n").encode())
        self.assertEqual(len(list((self.home / "state/mcp-backups").iterdir())), 1)

    def test_broken_configs_and_bad_input_change_nothing(self) -> None:
        cursor = self.home / ".cursor/mcp.json"
        cursor.write_text("{oops", encoding="utf-8")
        with self.assertRaisesRegex(mcps.McpError, "left unchanged"):
            mcps.add("new", ["cursor"], "https://a.dev", "", {})
        self.assertEqual(cursor.read_text(encoding="utf-8"), "{oops")
        for url, command in (("", ""), ("https://a.dev", "npx"), ("http://a.dev", ""), ("file:///x", "")):
            with self.assertRaises(mcps.McpError):
                mcps.add("new", ["codex"], url, command, {})
        with self.assertRaises(mcps.McpError):
            mcps.add("a b", ["codex"], "https://a.dev", "", {})

    def test_reads_statuses_without_addresses(self) -> None:
        out = "Checking…\n\ndocs: https://docs.dev/mcp?key=secret - ! Needs authentication\n"
        self.assertEqual(mcps._statuses("claude", out), {"claude:docs": "Needs authentication"})
        self.assertEqual(mcps._statuses("cursor", "db: ready\n"), {"cursor:db": "ready"})


class AgentFileTests(HomeCase):
    def test_imports_agents_once_with_their_limits_and_model(self) -> None:
        folder = self.home / ".claude" / "agents"
        folder.mkdir(parents=True)
        (folder / "a.md").write_text(
            "---\nname: Code Reviewer\ndescription: Reviews code. Use after edits.\ntools: Read, Grep\nmodel: opus\n---\n\nBe strict.\n", encoding="utf-8"
        )
        (folder / "README.md").write_text("Just notes.", encoding="utf-8")
        (self.repo / ".claude" / "agents").mkdir(parents=True)
        (self.repo / ".claude" / "agents" / "helper.md").write_text(
            "---\r\ndescription: >\r\n  Helps with\r\n  things\r\ntools:\r\n  - Read\r\n  - Bash\r\nmodel: inherit\r\n---\r\nHelp.\r\n", encoding="utf-8", newline=""
        )
        found = agent_files.catalog()
        self.assertEqual([(a["name"], a["role"], a["model"]) for a in found], [("code-reviewer", "Reviews code", "opus"), ("helper", "Helps with things", "")])
        ids = [item["id"] for item in found]
        self.assertEqual(agent_files.import_agents(ids), {"added": ["code-reviewer", "helper"], "failed": []})
        saved = agents.team_agents()
        self.assertEqual(saved["code-reviewer"]["instructions"], "Use only these tools: Read, Grep.\n\nBe strict.")
        self.assertIn("Read, Bash", saved["helper"]["instructions"])
        self.assertTrue(saved["code-reviewer"]["parallel"])
        self.assertTrue(all(item["exists"] for item in agent_files.catalog()))
        self.assertEqual(agent_files.import_agents(ids[:1])["added"], [])


if __name__ == "__main__":
    unittest.main()
