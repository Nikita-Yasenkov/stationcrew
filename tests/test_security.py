"""Who may use the local server, what agents may do by default, and first-run setup."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import agents  # noqa: E402
from stationcrew import security  # noqa: E402
from stationcrew import server  # noqa: E402

HERE = "http://127.0.0.1:8765"


class ServerAccessTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        for patch in (
            mock.patch.object(agents, "STATE_DIR", self.state),
            mock.patch.object(agents, "set_restart_silent"),
            mock.patch.object(agents, "load_config", return_value={}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        # Not used as a context manager, so the server's startup work does not run.
        self.client = TestClient(server.app, base_url=HERE, follow_redirects=False)

    def sign_in(self) -> None:
        reply = self.client.get("/", params={"token": security.token()})
        self.assertEqual((reply.status_code, reply.headers["location"]), (303, "/"))
        self.assertIn("httponly", reply.headers["set-cookie"].lower())

    def change(self, **headers: str) -> int:
        return self.client.post("/api/settings/restart_silent", json={"value": True}, headers=headers).status_code

    def test_the_access_link_signs_a_browser_in(self) -> None:
        self.assertEqual(self.client.get("/").status_code, 401)
        self.assertEqual(self.change(), 401)
        agents.set_restart_silent.assert_not_called()
        self.sign_in()
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.change(origin=HERE), 200)

    def test_wrong_or_missing_tokens_are_refused(self) -> None:
        for given in ("", "wrong", "é"):
            self.assertEqual(self.client.get("/", params={"token": given}).status_code, 401)
        self.assertEqual(self.client.get("/api/chats", params={"token": security.token()}).status_code, 401)
        self.assertEqual(self.client.get("/openapi.json").status_code, 401)

    def test_other_websites_are_blocked_even_when_signed_in(self) -> None:
        self.sign_in()
        for origin in ("https://evil.example", "null", "http://127.0.0.1:3000", "http://localhost:8765"):
            self.assertEqual(self.change(origin=origin), 403, origin)
        for site in ("cross-site", "same-site"):
            self.assertEqual(self.client.get("/api/none", headers={"sec-fetch-site": site}).status_code, 403)
        agents.set_restart_silent.assert_not_called()
        # Following a link to the page is fine.
        self.assertEqual(self.client.get("/", headers={"sec-fetch-site": "cross-site"}).status_code, 200)

    def test_a_domain_pointed_at_this_computer_is_blocked(self) -> None:
        self.sign_in()
        for host in ("evil.example:8765", "127.0.0.1.evil.example", "", "[bad"):
            self.assertEqual(self.change(host=host), 403, host)

    def test_web_pages_from_the_users_folders_are_sandboxed(self) -> None:
        folder = self.state / "site"
        (folder / "js").mkdir(parents=True)
        (folder / "index.html").write_text("<title>Shop</title><script type=module src=js/app.js></script>", encoding="utf-8")
        (folder / "js" / "app.js").write_text("fetch('/api/chats')", encoding="utf-8")
        listed = {"folders": [{"path": str(folder)}], "nearby": []}
        with mock.patch.object(agents, "list_folders", return_value=listed):
            # Only the signed-in page may ask for the address.
            self.assertEqual(self.client.get("/api/files/page", params={"root": str(folder), "path": "index.html"}).status_code, 401)
            self.sign_in()
            url = self.client.get("/api/files/page", params={"root": str(folder), "path": "index.html"}).json()["url"]
            self.assertTrue(url.startswith(f"{HERE}/local/"), url)
            self.assertEqual(self.client.get("/api/files/page", params={"root": str(folder), "path": "js/app.js"}).status_code, 400)
            # The Browser pane's Chrome isn't signed in, and the sandbox sends its own files' requests from the origin "null".
            self.client.cookies.clear()
            page = self.client.get(url)
            self.assertEqual((page.status_code, page.headers["content-type"]), (200, "text/html; charset=utf-8"))
            self.assertIn("sandbox allow-scripts", page.headers["content-security-policy"])
            self.assertNotIn("allow-same-origin", page.headers["content-security-policy"])
            script = self.client.get(url.replace("index.html", "js/app.js"), headers={"origin": "null", "sec-fetch-site": "cross-site"})
            self.assertEqual((script.status_code, script.headers["access-control-allow-origin"]), (200, "*"))
            self.assertEqual(self.client.get(url.rsplit("/", 1)[0] + "/").text, page.text)
            # Nothing else: not outside the folder, not with another key, not for another computer's name, and not the API.
            self.assertEqual(self.client.get(url.replace("index.html", "..%2F..%2Ftoken")).status_code, 404)
            self.assertEqual(self.client.get(f"{HERE}/local/{'0' * 32}/index.html").status_code, 404)
            self.assertEqual(self.client.get(url, headers={"host": "evil.example:8765"}).status_code, 403)
            self.assertEqual(self.client.post(url).status_code, 401)
            self.sign_in()
            self.assertEqual(self.client.get("/api/chats", headers={"origin": "null"}).status_code, 403)

    def test_token_is_kept_and_never_empty(self) -> None:
        first = security.token()
        self.assertEqual(security.token(), first)
        (self.state / "token").write_text("", encoding="utf-8")
        self.assertGreater(len(security.token()), 30)


class DefaultsTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / "agents.json"
        for patch in (
            mock.patch.object(agents, "CONFIG_PATH", self.config),
            mock.patch.object(agents, "which_runtime", side_effect=lambda runtime: runtime),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def command(self, runtime: str) -> list[str]:
        return agents.build_command({"runtime": runtime, "cwd": "x"}, "hi", None)

    def test_agents_skip_permission_checks_only_when_asked_to(self) -> None:
        for value in ({}, {"permissions": "auto"}, {"permissions": "typo"}):
            self.config.write_text(json.dumps(value), encoding="utf-8")
            self.assertIn("auto", self.command("claude"))
            self.assertNotIn("bypassPermissions", self.command("claude"))
            self.assertIn("--auto-review", self.command("cursor"))
            self.assertNotIn("--force", self.command("cursor"))
        self.config.write_text('{"permissions": "full"}', encoding="utf-8")
        self.assertIn("bypassPermissions", self.command("claude"))
        self.assertIn("--force", self.command("cursor"))

    def test_first_run_starts_from_the_sample(self) -> None:
        self.assertIn("orchestrator", [item["name"] for item in agents.load_config()["agents"]])
        self.config.write_text('{"agents": []}', encoding="utf-8")
        self.assertEqual(agents.load_config(), {"agents": []})


if __name__ == "__main__":
    unittest.main()
