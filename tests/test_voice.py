from __future__ import annotations

import array
import asyncio
import functools
import hashlib
import http.server
import io
import math
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from typing import Any
from unittest import mock

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from stationcrew import agents, security, server, voice  # noqa: E402
from test_workspace import use_home  # noqa: E402

FAKE = Path(__file__).with_name("voice_fake.py")


def tone(hertz: int, seconds: float) -> bytes:
    return array.array("h", (int(9000 * math.sin(2 * math.pi * hertz * i / 16000)) for i in range(int(16000 * seconds)))).tobytes()


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_: Any) -> None:
        pass


class VoiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        use_home(self, self.tmp / "home")
        self.assertTrue(voice.VOICE.is_relative_to(self.tmp))
        voice._error = ""
        self.addCleanup(voice.close)

    # ---------- the download ----------

    def shop(self) -> None:
        """A small download server with files like the real ones."""
        folder = self.tmp / "shop"
        folder.mkdir()

        def wheel(name: str, files: dict[str, str]) -> None:
            with zipfile.ZipFile(folder / name, "w") as pack:
                for path, text in files.items():
                    pack.writestr(path, text)

        wheel("library.whl", {"sherpa_onnx/__init__.py": "x", "sherpa_onnx/lib/a.pyd": "x", "sherpa_onnx.libs/c.so": "x", "sherpa_onnx-2.dist-info/licenses/LICENSE": "x", "../evil.py": "x", "sherpa_onnx/../../evil.py": "x"})
        wheel("core.whl", {"sherpa_onnx/lib/b.dll": "x", "sherpa_onnx/lib/b.lib": "x", "sherpa_onnx/include/c.h": "x", "sherpa_onnx_core-2.data/data/Scripts/b.dll": "x"})
        with tarfile.open(folder / "model.tar.bz2", "w:bz2") as pack:
            for name in [f"model/{leaf}" for leaf in voice.MODEL_FILES] + ["model/test_wavs/tokens.txt", "../tokens.txt/x"]:
                item = tarfile.TarInfo(name)
                item.size = 4
                pack.addfile(item, io.BytesIO(b"good" if name.count("/") == 1 else b"evil"))
        (folder / "pauses.onnx").write_bytes(b"pauses")
        web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(folder)))
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)

        def pin(name: str) -> dict[str, Any]:
            data = (folder / name).read_bytes()
            return {"url": f"http://127.0.0.1:{web.server_port}/{name}", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}

        self.pins = {"version": "2", "library": {"here-cp3": pin("library.whl")}, "core": {"here": pin("core.whl")}, "model": pin("model.tar.bz2"), "pauses": pin("pauses.onnx")}
        for patch in (mock.patch.object(voice, "PINS", self.pins), mock.patch.object(voice, "system", return_value="here"), mock.patch.object(voice, "python_tag", return_value="cp3")):
            patch.start()
            self.addCleanup(patch.stop)

    def settled(self) -> dict[str, Any]:
        end = time.monotonic() + 15
        while (now := voice.status())["state"] == "loading":
            self.assertLess(time.monotonic(), end)
            time.sleep(0.02)
        return now

    def test_downloading_and_deleting(self) -> None:
        self.shop()
        before = voice.status()
        self.assertEqual((before["state"], before["on"], before["used"]), ("off", True, 0))
        self.assertEqual(before["size"], sum(pin["size"] for pin in (self.pins["library"]["here-cp3"], self.pins["core"]["here"], self.pins["model"], self.pins["pauses"])))
        self.assertFalse(voice.VOICE.exists(), "nothing happens before the user asks")
        (voice.VOICE / "engine-1-old").mkdir(parents=True)
        (voice.VOICE / "coming-old").mkdir()
        voice.install()
        after = self.settled()
        self.assertEqual((after["state"], after["error"], after["size"]), ("ready", "", 0))
        self.assertGreater(after["used"], 0)
        found = {path.relative_to(voice.VOICE).as_posix() for path in voice.VOICE.rglob("*") if path.is_file()}
        engine, model = "engine-2-here-cp3", f"model-{self.pins['model']['sha256'][:12]}"
        self.assertEqual(found, {
            f"{engine}/sherpa_onnx/__init__.py", f"{engine}/sherpa_onnx/lib/a.pyd", f"{engine}/sherpa_onnx.libs/c.so", f"{engine}/sherpa_onnx/lib/b.dll", f"{engine}/sherpa_onnx-2.dist-info/licenses/LICENSE",
            *(f"{model}/{leaf}" for leaf in voice.MODEL_FILES), f"pauses-{self.pins['pauses']['sha256'][:12]}/silero_vad.onnx",
        })
        self.assertEqual((voice.VOICE / model / "tokens.txt").read_bytes(), b"good")
        self.assertEqual(list(self.tmp.rglob("evil.py")), [])
        # A new version of one part leaves the others alone.
        self.pins["version"] = "3"
        self.assertEqual(voice.status()["size"], self.pins["library"]["here-cp3"]["size"] + self.pins["core"]["here"]["size"])
        voice.install()
        self.assertEqual(self.settled()["state"], "ready")
        self.assertEqual(sorted(path.name.split("-")[0:2] for path in voice.VOICE.iterdir())[0], ["engine", "3"])
        voice.remove()
        self.assertFalse(voice.VOICE.exists())
        self.assertEqual(voice.status()["state"], "off")

    def test_downloads_that_go_wrong(self) -> None:
        self.shop()
        good = dict(self.pins["pauses"])
        for change, error in (({"sha256": "0" * 64}, "damaged"), ({"size": 2}, "damaged"), ({"size": 99}, "net"), ({"url": good["url"] + "x"}, "server"), ({"url": "http://127.0.0.1:1/x"}, "net")):
            with self.subTest(error=error, change=change), self.assertNoLogs("stationcrew.voice", "ERROR"):
                self.pins["pauses"] = {**good, **change}
                voice.install()
                now = self.settled()
                self.assertEqual((now["state"], now["error"]), ("off", error))
                self.assertEqual([path.name for path in voice.VOICE.iterdir() if path.name.startswith(("coming", "pauses"))], [])
        self.pins["pauses"] = good
        with mock.patch.object(voice.shutil, "disk_usage", return_value=mock.Mock(free=1000)):
            voice.install()
            self.assertEqual(self.settled()["error"], "space")
        # What arrived whole is kept, so trying again only gets the rest.
        self.assertEqual(voice.status()["size"], good["size"])
        voice.install()
        self.assertEqual(self.settled()["state"], "ready")

    def test_stopping_a_download(self) -> None:
        self.shop()
        started, go = threading.Event(), threading.Event()

        def slow(pin: dict[str, Any], file: Path, job: voice.Install) -> None:
            started.set()
            go.wait(10)
            job.check()

        with mock.patch.object(voice, "_download", side_effect=slow):
            voice.install()
            self.assertTrue(started.wait(10))
            self.assertEqual(voice.status()["state"], "loading")
            threading.Timer(0.2, go.set).start()
            voice.cancel()
        now = voice.status()
        self.assertEqual((now["state"], now["error"]), ("off", ""))
        self.assertEqual(list(voice.VOICE.iterdir()), [])

    def test_systems_without_the_library(self) -> None:
        for name, machine, libc, place in (
            ("win-amd64", "AMD64", "", "win-x64"), ("win-arm64", "ARM64", "", "win-arm64"), ("win32", "AMD64", "", ""),
            ("macosx-11.0-arm64", "arm64", "", "mac-arm64"), ("macosx-10.13-universal2", "x86_64", "", "mac-x64"),
            ("linux-x86_64", "x86_64", "glibc", "linux-x64"), ("linux-aarch64", "aarch64", "glibc", "linux-arm64"), ("linux-x86_64", "x86_64", "", ""), ("linux-armv7l", "armv7l", "glibc", ""),
        ):
            with self.subTest(name=name, libc=libc), mock.patch.object(voice.sysconfig, "get_platform", return_value=name), mock.patch.object(voice.platform, "machine", return_value=machine), mock.patch.object(voice.platform, "libc_ver", return_value=(libc, "")):
                self.assertEqual(voice.system(), place)
                self.assertEqual(voice.unsupported() == "system", not place)
        with mock.patch.object(voice, "system", return_value="win-x64"), mock.patch.object(voice, "python_tag", return_value="cp399"):
            self.assertEqual(voice.status()["why"], "python")
            with self.assertRaises(voice.VoiceError):
                voice.install()

    def test_every_system_has_all_files(self) -> None:
        self.assertEqual(set(voice.PINS["library"]), {f"{place}-cp3{minor}" for place in voice.PINS["core"] for minor in (11, 12, 13, 14)})
        for pin in [*voice.PINS["library"].values(), *voice.PINS["core"].values(), voice.PINS["model"], voice.PINS["pauses"]]:
            self.assertRegex(pin["url"], r"^https://(files\.pythonhosted\.org|github\.com/k2-fsa/sherpa-onnx)/")
            self.assertRegex(pin["sha256"], r"^[0-9a-f]{64}$")
            self.assertGreater(pin["size"], 0)

    # ---------- listening ----------

    def fake(self) -> None:
        voice.VOICE.mkdir()
        for patch in (mock.patch.object(voice, "missing", return_value={}), mock.patch.object(voice, "unsupported", return_value=""), mock.patch.object(voice, "command", return_value=[sys.executable, "-I", str(FAKE)])):
            patch.start()
            self.addCleanup(patch.stop)

    async def heard(self, ear: voice.Ear) -> dict[str, Any]:
        return await asyncio.wait_for(ear.heard.get(), 10)

    async def test_what_was_said_comes_back(self) -> None:
        self.fake()
        ear = voice.Ear()
        await asyncio.to_thread(ear.start)
        ear.sound(tone(500, 0.6))
        ear.finish()
        self.assertEqual([await self.heard(ear) for _ in range(4)], [{"ready": True}, {"text": "500 hertz."}, {"text": "The end."}, {"done": True}])
        ear.close()
        # The next one doesn't wait for the model again.
        process = voice._worker.process
        ear = voice.Ear()
        await asyncio.to_thread(ear.start)
        self.assertEqual(await self.heard(ear), {"ready": True})
        self.assertIs(voice._worker.process, process)
        # Another window takes over, and nothing of the first reaches it.
        ear.sound(tone(500, 0.6))
        other = voice.Ear()
        await asyncio.to_thread(other.start)
        ear.sound(tone(500, 0.6))
        ear.finish()
        while "error" not in (last := await self.heard(ear)):
            pass
        self.assertEqual(last, {"error": "taken"})
        ear.close()
        other.sound(tone(800, 0.6))
        other.finish()
        self.assertEqual([await self.heard(other) for _ in range(4)], [{"ready": True}, {"text": "800 hertz."}, {"text": "The end."}, {"done": True}])
        # Nobody talks any more, so the program ends.
        with mock.patch.object(voice, "IDLE_SECONDS", 0.1):
            other.close()
        self.assertIsNotNone(await asyncio.to_thread(process.wait, 10))
        self.assertIsNone(voice._worker)

    async def test_the_program_breaks(self) -> None:
        self.fake()
        ear = voice.Ear()
        await asyncio.to_thread(ear.start)
        with self.assertLogs("stationcrew.voice", "WARNING") as logs:
            ear.sound(b"crash!")
            while "error" not in (last := await self.heard(ear)):
                pass
        self.assertEqual(last, {"error": "crash"})
        self.assertIn("it broke", logs.output[0])
        ear.close()
        ear = voice.Ear()
        await asyncio.to_thread(ear.start)
        self.assertEqual(await self.heard(ear), {"ready": True})
        # Switched off while it listens.
        await asyncio.to_thread(voice.set_on, False)
        self.assertEqual(await self.heard(ear), {"error": "off"})
        self.assertIs(agents.load_config()["voice"], False)
        ear.close()

    async def test_nothing_to_listen_with(self) -> None:
        with mock.patch.object(voice, "missing", return_value={"model": ()}), self.assertRaisesRegex(voice.VoiceError, "off"):
            voice.Ear().start()

    def test_only_our_own_page_may_talk(self) -> None:
        self.fake()
        host = "127.0.0.1:8765"
        client = TestClient(server.app, base_url=f"http://{host}")
        self.assertEqual(client.get("/api/voice").status_code, 401)
        cookies = {"cookie": f"{security.COOKIE}={security.token()}"}
        for headers in ({}, {"origin": f"http://{host}"}, {**cookies, "origin": "http://evil.example"}, cookies):
            with self.subTest(headers=list(headers)), self.assertRaises(WebSocketDisconnect), client.websocket_connect("/api/voice/listen", headers={"host": host, **headers}) as socket:
                socket.receive_json()
        self.assertIsNone(voice._worker)
        with client.websocket_connect("/api/voice/listen", headers={"host": host, "origin": f"http://{host}", **cookies}) as socket:
            self.assertEqual(socket.receive_json(), {"ready": True})
            socket.send_bytes(tone(500, 0.6))
            socket.send_text("finish")
            self.assertEqual([socket.receive_json() for _ in range(3)], [{"text": "500 hertz."}, {"text": "The end."}, {"done": True}])


if __name__ == "__main__":
    unittest.main()
