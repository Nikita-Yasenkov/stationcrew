from __future__ import annotations

import importlib.util
import json
import logging
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from stationcrew import agents, blanks, chats, envfile, files, runs, security, server, terminals, variables  # noqa: E402
from test_workspace import PageTests, use_home  # noqa: E402

VALUE = "zq-7788-top-secret"
# Stands in for a provider: it saves its environment and its input, and says a value that it should have kept to itself.
AGENT = """
import json, os, sys
open("seen.json", "w").write(json.dumps([dict(os.environ), sys.stdin.read() if sys.argv[1] == "claude" else sys.argv[2]]))
print("plain " + os.environ["DATABASE_URL"], flush=True)
text = "DONE: The value is " + os.environ["DATABASE_URL"] + " and in JSON " + json.dumps({"a": os.environ["DATABASE_URL"]})
item = {"type": "item.completed", "item": {"type": "agent_message", "text": text}} if sys.argv[1] == "codex" else {"type": "result", "result": text}
print(json.dumps(item), flush=True)
"""


def names(id: str) -> dict[str, Any]:
    return next(item for item in variables.status()["variables"] if item["id"] == id)


class VariableTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        use_home(self, self.tmp / "home")
        for patch in (mock.patch.object(blanks, "_values", {}), mock.patch.object(blanks, "_marks", []), mock.patch.object(variables, "MISSING", set()), mock.patch.object(Path, "home", return_value=self.tmp / "user")):
            patch.start()
            self.addCleanup(patch.stop)
        self.assertTrue(variables.FILE.is_relative_to(self.tmp))
        for name in ("shop", "docs"):
            (self.tmp / name).mkdir()
        self.shop, self.docs = str(self.tmp / "shop"), str(self.tmp / "docs")

    def on_disk(self, value: str = VALUE) -> list[str]:
        return [path.name for path in self.tmp.rglob("*") if path.is_file() and value.encode() in path.read_bytes()]

    def refused(self, text: str, work: Any, *args: Any) -> None:
        with self.assertRaisesRegex(variables.VariableError, text) as caught:
            work(*args)
        self.assertNotIn(VALUE, str(caught.exception))

    def test_a_value_is_only_in_the_password_store(self) -> None:
        id = variables.add("DATABASE_URL", VALUE, True, [], ["terminals", "agents"])
        self.assertEqual(list(self.passwords.values()), [VALUE])
        self.assertEqual(self.on_disk(), [])
        self.assertEqual(names(id), {"id": id, "name": "DATABASE_URL", "everywhere": True, "places": [], "uses": ["agents", "terminals"], "hide": True, "file": False, "missing": False})
        variables.replace(id, "\ufeffanother")
        self.assertEqual(list(self.passwords.values()), ["another"])  # the old one is gone
        variables.remove(id)
        self.assertEqual((dict(self.passwords), variables.status()["variables"]), ({}, []))

    def test_long_values_come_back_whole(self) -> None:
        value = "é🙂\n" * 3000
        with mock.patch.object(variables, "PIECE", 600):
            id = variables.add("LONG", value, True, [], [])
        self.assertEqual(len(self.passwords), 15)
        self.assertLessEqual(max(len(piece.encode("utf-16")) for piece in self.passwords.values()), 2560)
        item = agents.load_config()["variables"][0]
        self.assertEqual(variables._get("LONG", item), value)
        variables.replace(id, "short")
        self.assertEqual(list(self.passwords.values()), ["short"])

    def test_a_store_that_fails_leaves_nothing_behind(self) -> None:
        with mock.patch.object(type(self.passwords), "set_password", side_effect=OSError(f"no {VALUE}")), self.assertLogs(variables.log, logging.WARNING) as logs:
            self.refused("didn’t save", variables.add, "ONE", VALUE, True, [], [])
        self.assertNotIn(VALUE, "".join(logs.output))
        with mock.patch.object(type(self.passwords), "get_password", return_value="other"):
            self.refused("changed the value", variables.add, "ONE", VALUE, True, [], [])
        self.assertEqual((dict(self.passwords), variables.status()["variables"]), ({}, []))
        id = variables.add("ONE", VALUE, True, [], [])
        with mock.patch.object(type(self.passwords), "delete_password", side_effect=OSError), self.assertLogs(variables.log, logging.WARNING):
            self.refused("didn’t delete", variables.remove, id)
        self.assertEqual(names(id)["name"], "ONE")  # still there, so it stays in the list
        self.passwords.clear()  # deleted by hand in the system's own program
        variables.remove(id)
        self.assertEqual(variables.status()["variables"], [])

    def test_without_a_store_only_an_accepted_file(self) -> None:
        self.passwords = None
        self.refused("nothing was saved", variables.add, "ONE", VALUE, True, [], [])
        self.assertEqual((variables.status()["store"], variables.status()["file"], self.on_disk()), ("", False, []))
        variables.accept_file()
        id = variables.add("ONE", VALUE, True, [], [])
        self.assertTrue(names(id)["file"])
        self.assertEqual(self.on_disk(), ["variables.json"])
        if os.name != "nt":
            self.assertEqual(variables.FILE.stat().st_mode & 0o777, 0o600)
        variables.replace(id, "another")
        self.assertEqual(self.on_disk(), [])
        variables.remove(id)
        self.assertFalse(variables.FILE.exists())

    def test_names_values_and_places_that_are_refused(self) -> None:
        for name in ("Path", "LD_PRELOAD", "node_options", "STATIONCREW_HOME", "BASH_FUNC_x"):
            self.refused("how programs start", variables.add, name, VALUE, True, [], [])
        for name in ("", "1A", "A-B", "A=B", "É", "A\n"[:1] + " B", "A" * 101):
            self.refused("Use only letters", variables.add, name, VALUE, True, [], [])
        for value in ("a\0b", "\ud800"):
            self.refused("can’t hold", variables.add, "ONE", value, True, [], [])
        self.refused("Enter a value", variables.add, "ONE", "", True, [], [])
        self.refused("up to 20,000", variables.add, "ONE", VALUE * 2000, True, [], [])
        self.refused("at least one project", variables.add, "ONE", VALUE, False, [], [])
        for place in ("project:gone", str(self.tmp / "gone")):
            self.refused("no longer exists", variables.add, "ONE", VALUE, False, [place], [])
        self.assertEqual(dict(self.passwords), {})

    def test_one_value_for_a_name_in_each_place(self) -> None:
        variables.add("ONE", "all", True, [], [])
        shop = variables.add("ONE", "shop", False, [self.shop], [])
        self.refused("already exists", variables.add, "ONE", VALUE, True, [], [])
        self.refused("already exists", variables.add, "ONE", VALUE, False, [self.docs, self.shop], [])
        docs = variables.add("ONE", "docs", False, [self.docs], [])
        self.refused("already exists", variables.change, docs, False, [self.docs, self.shop], [])
        self.refused("already exists", variables.change, docs, True, [], [])
        if os.name == "nt":
            self.refused("already exists", variables.add, "one", VALUE, True, [], [])
        self.assertEqual(sorted(self.passwords.values()), ["all", "docs", "shop"])
        Path(self.shop).rmdir()
        variables.change(shop, False, [self.shop], ["agents"])  # a folder that is missing for now can stay
        self.assertEqual((names(shop)["places"], names(shop)["uses"]), ([self.shop], ["agents"]))

    def test_projects_that_change_take_their_variables_along(self) -> None:
        one = variables.add("ONE", "1", False, [self.shop], [])
        both = variables.add("BOTH", "2", False, [self.shop, self.docs], [])
        project = agents.save_project("", "Shop", [{"path": self.shop}], self.shop)["id"]
        key = f"project:{project}"
        self.assertEqual((names(one)["places"], names(both)["places"]), ([key], [self.docs, key]))
        self.assertEqual(variables.only_for(key), [one])
        taken = variables.add("ONE", "3", False, [self.shop], [])
        agents.remove_project(project)
        # The folder had its own value for this name. No variable ever counts in more places than the user chose.
        self.assertEqual((names(taken)["places"], names(one)["places"], names(one)["everywhere"]), ([self.shop], [], False))
        self.assertEqual(names(both)["places"], [self.docs, self.shop])

    # ---------- giving them out ----------

    def test_a_projects_own_value_wins(self) -> None:
        for value, everywhere, places in (("shop", False, [self.shop]), ("all", True, [])):
            variables.add("ONE", value, everywhere, places, ["agents"])
        variables.add("TWO", "2", True, [], ["terminals"])
        self.assertEqual(variables.given("agents", self.shop), ({"ONE": "shop"}, []))
        self.assertEqual(variables.given("agents", self.docs), ({"ONE": "all"}, []))
        self.assertEqual(variables.given("terminals", ""), ({"TWO": "2"}, []))
        merged = variables.merge({"One": "started with", "KEEP": "1"}, {"ONE": "saved"})
        self.assertEqual(merged, {"KEEP": "1", "ONE": "saved", **({} if os.name == "nt" else {"One": "started with"})})
        project = agents.save_project("", "Both", [{"path": self.shop}, {"path": self.docs}])["id"]
        self.assertEqual(variables.given("agents", f"project:{project}")[0], {"ONE": "all"})

    def test_blanking(self) -> None:
        value = 'pa"ss\\word-é\\'
        blanks.add("1", "k1", "ODD", value)
        blanks.add("2", "k2", "KEY", "-----BEGIN-----\nabcdefghijklmnopqrstuvwxyz\n-----END-----")
        blanks.add("3", "k3", "LONGER", VALUE + "-more")
        blanks.add("4", "k4", "SHORTER", VALUE)
        blanks.add("5", "k5", "TINY", "true")
        for ascii in (True, False):
            once = json.dumps({"text": f"it is {value}"}, ensure_ascii=ascii)
            twice = json.dumps({"text": once}, ensure_ascii=ascii)
            self.assertEqual(json.loads(blanks.blank(once)), {"text": "it is [hidden: ODD]"})
            self.assertEqual(json.loads(json.loads(blanks.blank(twice))["text"]), {"text": "it is [hidden: ODD]"})
        self.assertEqual(blanks.blank(f"{VALUE}-more, {VALUE}, true"), "[hidden: LONGER], [hidden: SHORTER], true")
        self.assertEqual(blanks.blank("1: -----BEGIN-----\r\n2: abcdefghijklmnopqrstuvwxyz"), "1: -----BEGIN-----\r\n2: [hidden: KEY]")
        blanks.forget("4")
        self.assertEqual(blanks.blank(VALUE), VALUE)

    def test_an_agent_gets_them_and_what_it_says_is_blanked(self) -> None:
        self.addCleanup(lambda: [agents.stop_agent(name) for name in list(agents.PROCS)])
        variables.add("DATABASE_URL", VALUE, False, [self.shop], ["agents"])
        variables.add("OTHER_URL", "other-project", False, [self.docs], ["agents"])
        for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CODEX_API_KEY", "CURSOR_API_KEY"):
            variables.add(name, f"fake-{name}", True, [], ["agents"])
        with mock.patch.object(agents, "which_runtime", return_value="x"), mock.patch.object(agents, "build_command", side_effect=lambda agent, prompt, session: [sys.executable, "-c", AGENT, agent["runtime"], prompt]), mock.patch.dict(os.environ, {"DATABASE_URL": "started-with"}):
            for own, runtime in (("ANTHROPIC_API_KEY", "claude"), ("CODEX_API_KEY", "codex"), ("CURSOR_API_KEY", "cursor")):
                chat = agents.send_chat(None, f"Use {VALUE}", self.shop, {"master": {"runtime": runtime}})["id"]
                end = time.monotonic() + 30
                while agents.chat_loop(chat) and time.monotonic() < end:
                    time.sleep(0.05)
                for worker in list(agents.WORKERS.values()):
                    worker.join(10)
                env, prompt = json.loads((Path(self.shop) / "seen.json").read_text())
                if file := re.search(r"message are in the file (.+?TASK\.md)", prompt):  # too long for a command
                    prompt = Path(file[1]).read_text(encoding="utf-8")
                self.assertEqual((env["DATABASE_URL"], env["OPENAI_API_KEY"]), (VALUE, "fake-OPENAI_API_KEY"))
                self.assertNotIn(own, env)
                self.assertNotIn("OTHER_URL", env)
                self.assertNotIn(VALUE, prompt)
                self.assertIn("Use [hidden: DATABASE_URL]", prompt)
                self.assertRegex(prompt, r"your commands have them: [^.]*DATABASE_URL")
                if runtime == "claude":
                    self.assertEqual(env["STATIONCREW_GIVE_ANTHROPIC_API_KEY"], "fake-ANTHROPIC_API_KEY")
                    self.assertIn('export ANTHROPIC_API_KEY="$STATIONCREW_GIVE_ANTHROPIC_API_KEY"\n', Path(env["CLAUDE_ENV_FILE"]).read_text())
                else:
                    self.assertIn(f"saved {own}, but you can't get that one", prompt)
                events = chats.read_events(chat)
                self.assertEqual(events[0]["text"], "Use [hidden: DATABASE_URL]")
                self.assertEqual(events[-1]["text"], 'The value is [hidden: DATABASE_URL] and in JSON {"a": "[hidden: DATABASE_URL]"}')
                self.assertIn("plain [hidden: DATABASE_URL]", str(runs.read(chat, "master")["steps"]))
        self.assertEqual([name for name in self.on_disk() if name != "seen.json"], [])
        self.assertEqual([name for name in self.on_disk("fake-") if name != "seen.json"], [])

    def test_a_value_that_is_gone(self) -> None:
        id = variables.add("DATABASE_URL", VALUE, True, [], ["agents"])
        self.passwords.clear()
        self.assertEqual(variables.given("agents", ""), ({}, ["DATABASE_URL"]))
        self.assertTrue(names(id)["missing"])
        chat = chats.create_chat("Hello", None)["id"]
        for _ in range(2):  # said once in a chat
            agents.tell_lost({"name": "master", "alias": "master", "chat": chat}, ["DATABASE_URL"])
        self.assertEqual(len([event for event in chats.read_events(chat) if "couldn’t be read" in event["text"]]), 1)
        variables.replace(id, "new")
        self.assertFalse(names(id)["missing"])

    def test_values_are_hidden_again_after_a_restart(self) -> None:
        shown = variables.add("SHOWN", "shown-in-chats", True, [], ["agents"], hide=False)
        variables.add("HIDDEN", VALUE, True, [], [])
        blanks._values.clear()
        variables.begin()
        end = time.monotonic() + 5
        while not blanks._values and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual(blanks.blank(f"{VALUE} shown-in-chats"), "[hidden: HIDDEN] shown-in-chats")
        variables.change(shown, True, [], ["agents"], hide=True)
        self.assertEqual(blanks.blank("shown-in-chats"), "[hidden: SHOWN]")

    def test_terminals_get_theirs(self) -> None:
        project = agents.save_project("", "Shop", [{"path": self.shop}, {"path": self.docs}])["id"]
        variables.add("DATABASE_URL", VALUE, False, [f"project:{project}"], ["terminals"])
        shared = mock.Mock(path=lambda id: self.tmp / f"{id}.json")
        for group, place in ((project, f"project:{project}"), ("", self.docs), ("gone", self.docs)):
            terminal = terminals.Terminal(shared, self.docs, 1, group=group)
            with mock.patch.object(terminals, "_Windows" if terminals.WINDOWS else "_Unix", side_effect=OSError) as started, self.assertRaises(terminals.TerminalError):
                terminal.start()
            self.assertEqual(started.call_args.args[3], place)
        self.assertEqual(terminals.environment(f"project:{project}")["DATABASE_URL"], VALUE)
        self.assertNotEqual(terminals.environment(self.docs).get("DATABASE_URL"), VALUE)
        terminal._add(f"$ echo {VALUE}")
        terminal.save()
        self.assertEqual(self.on_disk(), [])

    def test_answers_never_hold_a_value(self) -> None:
        client = TestClient(server.app, base_url="http://127.0.0.1:8765", raise_server_exceptions=False)
        client.cookies.set(security.COOKIE, security.token())
        good = {"name": "ONE", "value": VALUE, "everywhere": True, "uses": ["agents"]}
        id = client.post("/api/variables", json=good).json()["id"]
        answers = [client.get("/api/variables"), client.get("/api/settings"), client.post("/api/variables", json=good), client.post(f"/api/variables/{id}/value", json={"value": VALUE})]
        folder = self.tmp / "shop"
        (folder / ".env").write_text(f"KEY={VALUE}\n{VALUE}\n", encoding="utf-8")
        place = f"project:{agents.save_project('', 'Shop', [{'path': str(folder)}])['id']}"
        path = client.get("/api/variables/env", params={"place": place}).json()["files"][0]["path"]
        answers += [client.post("/api/variables/env", json={"place": place, "path": path}), client.post("/api/variables/env/save", json={"place": place, "path": path, "names": ["KEY", "NO"], "uses": ["agents"]})]
        self.assertEqual((answers[-2].json()["wrong"], answers[-1].json()["saved"]), ([2], ["KEY"]))
        client.delete(f"/api/variables/{next(item['id'] for item in variables.status()['variables'] if item['name'] == 'KEY')}")
        (folder / ".env").unlink()
        for wrong in ({"value": VALUE}, {**good, "value": [VALUE]}, {**good, "uses": [VALUE]}, {**good, "name": VALUE}, {**good, "name": VALUE * 50}, [VALUE], VALUE):
            answers.append(client.post("/api/variables", json=wrong))
            self.assertIn(answers[-1].status_code, (400, 422), wrong)
        answers.append(client.post("/api/variables", content=f'{{"value": "{VALUE}', headers={"content-type": "application/json"}))
        with mock.patch.object(agents, "save_config", side_effect=RuntimeError(VALUE)):
            answers.append(client.post("/api/variables", json={**good, "name": "TWO"}))
        for answer in answers:
            self.assertNotIn(VALUE, answer.text)
        self.assertEqual(list(self.passwords.values()), [VALUE])
        self.assertEqual(self.on_disk(), [])
        self.assertNotIn(VALUE, repr(server.VariableBody(**good)))
        self.assertEqual(client.delete(f"/api/variables/{id}").status_code, 200)

    def test_reading_an_env_file(self) -> None:
        text = (
            "# top\r\nA=1\r\nexport B = two words  # note\nC=\"line one\nline \\\"two\\\"\\tx\" # end\nD='it\\n#s'\nE=\nF= # nothing\nG=#fff\nH=a#b\n"
            "I=\"open\nJ=3\nnonsense here\nK=`a'b\"c`\nA=2\nN=\"x\" junk\n  P=C:\\new\nQ=\"last\""
        )
        found, wrong = envfile.parse(text)
        self.assertEqual(found, {"A": "2", "B": "two words", "C": 'line one\nline "two"\tx', "D": "it\\n#s", "E": "", "F": "", "G": "#fff", "H": "a#b", "J": "3", "K": "a'b\"c", "P": "C:\\new", "Q": "last"})
        self.assertEqual(wrong, [11, 13, 16])
        # A key pasted without quotes: no part of it may pass for a name.
        for key in ("KEY=-----BEGIN-----\nMIIabc\nqrsTUV==\n-----END-----\nNEXT=1", 'KEY="-----BEGIN-----\nqrsTUV=\nNEXT=1'):
            found, wrong = envfile.parse(key)
            self.assertEqual(list(found)[-1], "NEXT")
            self.assertNotIn("qrsTUV", found)
        started = time.monotonic()
        envfile.parse('A="' + "x\\" * 400_000 + "\n" * 90_000)
        self.assertLess(time.monotonic() - started, 5)

    def test_bringing_in_an_env_file(self) -> None:
        shop, docs = Path(self.shop), Path(self.docs)
        id = agents.save_project("", "Web shop", [{"path": self.shop}, {"path": self.docs}])["id"]
        place, other = f"project:{id}", f"project:{agents.save_project('', 'Other', [{'path': str(self.tmp / 'shop')}])['id']}"
        text = f"DATABASE_URL={VALUE}\nNODE_ENV=development\nPATH=/x\nEMPTY=\nSHARED=mine-{VALUE}\nBOTH=a${{NODE_ENV}}\nLONG={'x' * 20_001}\n".encode()
        (shop / ".env").write_bytes(text)
        for name in (".env.example", ".envrc", "x.env", ".environment"):
            (shop / name).write_text(f"A={VALUE}", encoding="utf-8")
        (docs / ".env.local").write_bytes("\ufeffWIDE=ü\r\n".encode("utf-16-le"))  # as Windows PowerShell writes it
        (docs / ".env.d").mkdir()
        self.assertEqual([item["name"] for item in envfile.listed(place)], ["shop/.env", "docs/.env.local"])
        env, wide = (item["path"] for item in envfile.listed(place))
        self.assertEqual(envfile.look(place, wide)["names"], [{"name": "WIDE", "state": "new", "why": "", "hide": True, "refers": False}])
        # One name is shared with another project, one is saved for this one alone.
        shared, mine = variables.add("SHARED", "theirs", False, [place, other], ["terminals"]), variables.add("NODE_ENV", "test", False, [place], ["terminals"])
        seen = {item["name"]: item for item in envfile.look(place, env)["names"]}
        self.assertEqual({name: item["state"] for name, item in seen.items()}, {"DATABASE_URL": "new", "NODE_ENV": "saved", "PATH": "refused", "EMPTY": "empty", "SHARED": "saved", "BOTH": "new", "LONG": "refused"})
        self.assertEqual([name for name, item in seen.items() if not item["hide"]], ["NODE_ENV"])
        self.assertEqual([name for name, item in seen.items() if item["refers"]], ["BOTH"])
        self.assertNotIn(VALUE, json.dumps(seen))
        got = envfile.bring(place, env, ["DATABASE_URL", "NODE_ENV", "SHARED", "PATH", "EMPTY", "GONE", "DATABASE_URL"], ["agents"])
        self.assertEqual(got["saved"], ["DATABASE_URL", "NODE_ENV", "SHARED"])
        self.assertEqual([item["name"] for item in got["failed"]], ["PATH", "EMPTY", "GONE"])
        self.assertNotIn(VALUE, json.dumps(got))
        self.assertEqual(variables.given("agents", place)[0], {"DATABASE_URL": VALUE, "SHARED": f"mine-{VALUE}"})
        self.assertEqual(variables.given("terminals", place)[0], {"NODE_ENV": "development"})  # replaced, still for terminals
        self.assertEqual(variables.given("terminals", other)[0], {"SHARED": "theirs"})
        self.assertEqual((names(shared)["places"], names(mine)["places"]), ([other], [place]))
        self.assertEqual((shop / ".env").read_bytes(), text)
        # When the store fails, the shared one stays as it was.
        agents.pin_folder(self.docs, True)
        (shop / ".env").write_text("SHARED=again", encoding="utf-8")
        variables.change(shared, False, [other, self.docs], ["agents"])
        with mock.patch.object(variables, "store", side_effect=lambda: None):
            self.assertEqual(envfile.bring(self.docs, wide, ["WIDE"], [])["saved"], [])
            (docs / ".env").write_text("SHARED=again", encoding="utf-8")
            self.assertIn("no password store", envfile.bring(self.docs, str((docs / ".env").resolve()), ["SHARED"], [])["failed"][0]["why"])
        self.assertEqual(names(shared)["places"], [other, self.docs])

    def test_env_files_that_are_refused(self) -> None:
        agents.pin_folder(self.shop, True)
        place, outside = self.shop, self.tmp / "secret.txt"
        outside.write_text(f"A={VALUE}", encoding="utf-8")
        for path in (str(outside), str(self.tmp / "shop" / ".." / "secret.txt"), "", ".env", str(self.tmp / "shop" / ".env")):
            self.refused("no longer there", envfile.look, place, path)
        with self.assertRaises(files.FileError):
            envfile.listed(str(self.tmp))
        self.refused("no longer exists", envfile.listed, "project:none")
        file = Path(self.shop) / ".env"
        for raw, why in ((b"A=\xff\xfe" + VALUE.encode(), "plain text"), (b"A\0=" + VALUE.encode(), "plain text"), (b"A=" + b"x" * 1_000_001, "too large")):
            file.write_bytes(raw)
            self.refused(why, envfile.look, place, str(file))
        file.unlink()
        try:
            file.symlink_to(outside)
        except OSError:
            return  # Windows allows links only to some users
        self.assertEqual(envfile.listed(place), [])

    def test_only_the_systems_own_store_is_chosen(self) -> None:
        with mock.patch.dict(os.environ, {"PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring"}):
            spec = importlib.util.spec_from_file_location("stationcrew.variables_again", variables.__file__)
            fresh = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(fresh)
            chosen = fresh.store()  # looks only, saves nothing
        if sys.platform == "win32":
            self.assertEqual((type(chosen).__name__, chosen.persist), ("WinVaultKeyring", 2))
        elif sys.platform == "darwin":
            self.assertEqual(type(chosen).__module__, "keyring.backends.macOS")
        else:
            self.assertIn(getattr(type(chosen), "__module__", ""), ("builtins", "keyring.backends.SecretService", "keyring.backends.kwallet"))


class VariablePageTests(PageTests):
    async def open_page(self) -> None:
        await self.manage("Connections", "Variables")
        await self.until("document.querySelector('.manage .page').childElementCount")

    async def test_add_change_replace_and_delete(self) -> None:
        folder = self.home / "shop"
        folder.mkdir()
        project = agents.save_project("", "Web shop", [{"path": str(folder)}])["id"]
        await self.open_page()
        self.assertIn("No variables here", await self.js("document.querySelector('.manage').innerText"))
        await self.press("Add variable")
        await self.fill("Name", "DATABASE_URL")
        await self.fill("Value", VALUE)
        await self.js("(() => { const s = document.querySelector('.manage select'); s.value = 'some'; s.dispatchEvent(new Event('change', { bubbles: true })); })()")
        await self.press("Save")
        await self.until(f"{self.ALERT} && document.querySelector('.manage [role=alert]').innerText === 'Choose at least one project.'")
        await self.js(f"document.querySelector('.manage [value=\"project:{project}\"]').click()")
        await self.press("Save")
        await self.until(f"{self.LINES}.join() === 'DATABASE_URL'")
        self.assertIn("Web shop · Agents, Terminals", await self.js("document.querySelector('.manage .li').innerText"))
        # Replace it.
        await self.press("More for DATABASE_URL")
        await self.menu("Replace value")
        await self.until("document.activeElement.matches('dialog input[type=password]')")
        await self.type("new-" + VALUE)
        await self.press("Save", "dialog")
        await self.until("document.body.innerText.includes('Replaced DATABASE_URL')")
        self.assertEqual(list(self.passwords.values()), ["new-" + VALUE])
        # Change who gets it. The value has no field here.
        await self.js("document.querySelector('.manage .li .open').click()")
        await self.until("document.querySelector('.manage h1').innerText === 'DATABASE_URL'")
        self.assertEqual(await self.js("document.querySelectorAll('.manage [type=password]').length"), 0)
        await self.js("document.querySelector('.manage [value=terminals]').click()")
        await self.press("Save")
        await self.until("document.querySelector('.manage .li')?.innerText.includes('Web shop · Agents')")
        self.assertEqual(variables.status()["variables"][0]["uses"], ["agents"])
        kept = await self.js("JSON.stringify([{ ...localStorage }, { ...sessionStorage }]) + document.documentElement.outerHTML")
        self.assertNotIn(VALUE, kept)
        await self.press("More for DATABASE_URL")
        await self.menu("Delete variable")
        await self.until("document.querySelector('dialog')?.innerText.includes('It’s saved for: Web shop.')")
        await self.press("Delete variable", "dialog")
        await self.until("document.querySelector('.manage').innerText.includes('No variables here')")
        self.assertEqual(dict(self.passwords), {})

    async def test_importing_an_env_file(self) -> None:
        folder, other = self.home / "shop", self.home / "site"
        for one in (folder, other):
            one.mkdir()
        agents.save_project("", "Web shop", [{"path": str(folder)}])
        agents.save_project("", "Site", [{"path": str(other)}])
        (folder / ".env").write_text(f"DATABASE_URL={VALUE}\nNODE_ENV=development\nPATH=/x\nOPENAI_API_KEY=k-{VALUE}\noops\n", encoding="utf-8")
        await self.open_page()
        await self.press("Import .env")
        choose = lambda n, text: f"(() => {{ const s = document.querySelectorAll('.manage select')[{n}]; s.value = [...s.options].find(o => o.text === '{text}').value; s.dispatchEvent(new Event('change', {{ bubbles: true }})); }})()"  # noqa: E731
        await self.js(choose(0, "Site"))
        await self.until("document.querySelector('.manage').innerText.includes('There is no .env file')")
        await self.js(choose(0, "Web shop"))
        await self.until("document.querySelectorAll('.manage select')[1].options.length === 2")
        self.assertEqual(await self.js("document.querySelectorAll('.manage .tick').length"), 0)  # nothing is read yet
        await self.js(choose(1, ".env"))
        await self.until("document.querySelectorAll('.manage .tick').length === 4")
        self.assertEqual(await self.js("[...document.querySelectorAll('.manage .tick input')].map(e => [e.value, e.checked, e.disabled].join()).join(' ')"), "DATABASE_URL,true,false NODE_ENV,true,false PATH,false,true OPENAI_API_KEY,true,false")
        text = await self.js("document.querySelector('.manage').innerText")
        for part in ("Looks harmless", "changes how programs start", "These lines couldn’t be read: 5.", "still holds the values"):
            self.assertIn(part, text)
        # None, then two of them.
        await self.js("[...document.querySelectorAll('.manage label')].find(e => e.innerText.trim() === 'All').querySelector('input').click()")
        await self.press("Save")
        await self.until(f"{self.ALERT} === 'Choose at least one variable.'")
        for name in ("DATABASE_URL", "NODE_ENV"):
            await self.js(f"document.querySelector('.manage .tick [value={name}]').click()")
        self.assertTrue(await self.js("[...document.querySelectorAll('.manage label')].find(e => e.innerText.trim() === 'All').querySelector('input').indeterminate"))
        for width in (320, 1200):
            await self.size(width)
            self.assertTrue(await self.js("(e => e.scrollWidth <= e.clientWidth)(document.querySelector('.manage .form'))"), width)
            self.assertTrue(await self.js("[...document.querySelectorAll('.manage .tick')].every((e, i, all) => !i || all[i - 1].getBoundingClientRect().bottom <= e.getBoundingClientRect().top && all[i - 1].scrollHeight <= all[i - 1].clientHeight)"), width)
        await self.press("Save")
        await self.until(f"{self.LINES}.join() === 'DATABASE_URL,NODE_ENV'")
        self.assertIn("Saved 2 variables", await self.js("document.body.innerText"))
        self.assertEqual({item["name"]: (item["hide"], item["uses"]) for item in variables.status()["variables"]}, {"DATABASE_URL": (True, ["agents", "terminals"]), "NODE_ENV": (False, ["agents", "terminals"])})
        kept = await self.js("JSON.stringify([{ ...localStorage }, { ...sessionStorage }]) + document.documentElement.outerHTML")
        self.assertNotIn(VALUE, kept)
        # One that fails is named, and the others are saved.
        await self.press("Import .env")
        await self.js(choose(0, "Web shop"))
        await self.until("document.querySelectorAll('.manage select')[1].options.length === 2")
        await self.js(choose(1, ".env"))
        await self.until("document.querySelectorAll('.manage .tick').length === 4")
        self.assertIn("Already saved for this project", await self.js("document.querySelector('.manage').innerText"))
        await self.js("document.querySelector('.manage .tick [value=DATABASE_URL]').click()")
        (folder / ".env").write_text("OPENAI_API_KEY=again\n", encoding="utf-8")
        await self.press("Save")
        await self.until(f"{self.ALERT}.includes('Saved: OPENAI_API_KEY. Not saved: DATABASE_URL: It’s no longer in the file.')")

    async def test_a_key_file_keeps_its_lines(self) -> None:
        await self.open_page()
        await self.press("Add variable")
        await self.fill("Name", "ANTHROPIC_API_KEY")
        await self.js("(() => { const data = new DataTransfer(); data.setData('text/plain', 'BEGIN\\r\\nabc\\r\\nEND\\r\\n'); document.querySelector('.manage [type=password]').dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true })); })()")
        await self.until("document.querySelector('.manage').innerText.includes('3 lines pasted')")
        self.assertEqual(await self.js("getComputedStyle(document.querySelector('.manage textarea')).webkitTextSecurity"), "disc")
        self.assertIn("Claude Code itself keeps using your subscription", await self.js("document.querySelector('.manage').innerText"))
        await self.press("Save")
        await self.until(f"{self.LINES}.join() === 'ANTHROPIC_API_KEY'")
        self.assertEqual(list(self.passwords.values()), ["BEGIN\nabc\nEND\n"])

    async def test_without_a_password_store(self) -> None:
        self.passwords = None
        await self.open_page()
        self.assertFalse(await self.js("[...document.querySelectorAll('.manage button')].some(e => e.innerText.trim() === 'Add variable')"))
        await self.press("Use a plain file")
        await self.until("document.querySelector('dialog')?.innerText.includes('not encrypted')")
        await self.press("Use a plain file", "dialog")
        await self.until("document.querySelector('.manage .short')")
        variables.add("LONG_" * 15, VALUE, True, [], [])
        await self.size(390)
        await self.until("document.querySelector('.manage .li')?.innerText.includes('In a plain file')")
        self.assertTrue(await self.js("(e => e.scrollWidth <= e.clientWidth)(document.querySelector('.manage .page'))"))
        await self.press("Add variable")
        await self.until("document.querySelector('.manage [type=password]')")

    async def test_removing_a_project_offers_its_variables(self) -> None:
        folder = self.home / "shop"
        folder.mkdir()
        for delete in (False, True):
            project = agents.save_project("", "Web shop", [{"path": str(folder)}])["id"]
            id = variables.add("KEY" if delete else "KEPT", VALUE, False, [f"project:{project}"], [])
            self.chats = [{**self.chats[0], "group": project, "project": str(folder)}, *self.chats[1:]]
            await self.browser.navigate(self.tab, "about:blank")
            await self.browser.navigate(self.tab, f"{self.address}#/chat/1")
            await self.until("document.querySelector('.pick')?.innerText.includes('Web shop')")
            await self.js("document.querySelector('.pick').click()")
            await self.menu("Add or change folders in Web shop")
            await self.until("document.querySelector('dialog .parts')")
            await self.press("Remove project", "dialog")
            await self.until("document.querySelector('dialog')?.innerText.includes('These variables were only for this project')")
            await self.press("Remove project and variables" if delete else "Keep variables", "dialog")
            await self.wait_for(lambda: not agents.load_config()["projects"])
            left = {item["id"]: item["places"] for item in variables.status()["variables"]}
            self.assertEqual(left.get(id), None if delete else [str(folder)])
        self.assertEqual(len(self.passwords), 1)


# Only what is new here runs again, not the tests of the page itself.
for _name in dir(PageTests):
    if _name.startswith("test_"):
        setattr(VariablePageTests, _name, None)
del PageTests


if __name__ == "__main__":
    unittest.main()
