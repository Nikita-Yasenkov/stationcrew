"""Dictation: what the user says becomes text, on this computer.

The library and its model are large, so they are downloaded only when the user asks, into a folder that can be deleted
again. voice_files.json names the exact files and their checksums. The sound goes from the page through this module to
voice_worker.py and is never written to disk or sent anywhere.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import http.client
import json
import logging
import os
import platform
import shutil
import struct
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

from . import agents, paths

log = logging.getLogger(__name__)
VOICE = paths.ROOT / "voice"
PINS: dict[str, Any] = json.loads(Path(__file__).with_name("voice_files.json").read_text(encoding="utf-8"))
WORKER = Path(__file__).with_name("voice_worker.py")
MODEL_FILES = {"encoder.int4.onnx", "encoder.int4.weights", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt", "README.md"}
# What a part takes on the disk while it is unpacked, together with its download.
ROOM = {"engine": 120_000_000, "model": 620_000_000, "pauses": 2_000_000}
IDLE_SECONDS = 300  # the program with the model needs about 1 GB of memory, so it ends when nobody dictates
WANTED = "download"  # in the settings, from setup until the next start
LOCK = threading.Lock()


class VoiceError(Exception):
    """Its text is a code. The page has the words for it."""


class Cancelled(Exception):
    pass


# ---------- what this computer needs ----------


def system() -> str:
    """This computer and its Python, as in voice_files.json. "" when the library has nothing for it."""
    name = sysconfig.get_platform()
    if name in {"win-amd64", "win-arm64"}:
        place = {"win-amd64": "win-x64", "win-arm64": "win-arm64"}[name]
    elif name.startswith("macosx-"):
        place = {"arm64": "mac-arm64", "x86_64": "mac-x64"}.get(platform.machine(), "")
    elif name.startswith("linux-") and platform.libc_ver()[0] == "glibc":
        place = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}.get(name.removeprefix("linux-"), "")
    else:
        place = ""
    return place if place in PINS["core"] else ""


def python_tag() -> str:
    return "" if sysconfig.get_config_var("Py_GIL_DISABLED") else f"cp{sys.version_info.major}{sys.version_info.minor}"


def unsupported() -> str:
    """Why dictation can't work here: "system", "python", or "" when it can."""
    place = system()
    if not place:
        return "system"
    return "" if f"{place}-{python_tag()}" in PINS["library"] else "python"


def parts() -> dict[str, tuple[Path, list[dict[str, Any]]]]:
    """Each part with its folder and downloads. A folder's name changes with its version, and it only exists when it is whole."""
    key = f"{system()}-{python_tag()}"
    return {
        "engine": (VOICE / f"engine-{PINS['version']}-{key}", [PINS["library"][key], PINS["core"][system()]]),
        "model": (VOICE / f"model-{PINS['model']['sha256'][:12]}", [PINS["model"]]),
        "pauses": (VOICE / f"pauses-{PINS['pauses']['sha256'][:12]}", [PINS["pauses"]]),
    }


def missing() -> dict[str, tuple[Path, list[dict[str, Any]]]]:
    return {name: part for name, part in parts().items() if not part[0].is_dir()}


def size() -> int:
    """What is still to be downloaded."""
    return sum(pin["size"] for _, pins in missing().values() for pin in pins)


# ---------- downloading ----------


class Install:
    """One download, in a thread of its own."""

    def __init__(self) -> None:
        self.stop = threading.Event()
        self.got = 0
        self.size = size()
        self.step = "download"
        self.thread = threading.Thread(target=self.run, daemon=True, name="voice-download")

    def check(self) -> None:
        if self.stop.is_set():
            raise Cancelled

    def run(self) -> None:
        global _error, _install
        error = ""
        try:
            _put_in_place(self)
        except Cancelled:
            pass
        except VoiceError as exc:
            error = str(exc)
        except urllib.error.HTTPError as exc:
            exc.close()
            log.warning("Voice download: %s", exc)
            error = "server"
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError) as exc:
            log.warning("Voice download: %s", exc)
            error = "net"
        except (OSError, tarfile.TarError, zipfile.BadZipFile, EOFError) as exc:
            log.warning("Voice download: %s", exc)
            error = "disk"
        except Exception:
            log.exception("Voice download")
            error = "disk"
        with LOCK:
            _error, _install = error, None


_install: Install | None = None
_error = ""


def _put_in_place(job: Install) -> None:
    wanted = missing()
    VOICE.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(VOICE).free < sum(ROOM[name] for name in wanted):
        raise VoiceError("space")
    for left in VOICE.glob("coming-*"):  # from a download that was cut off
        shutil.rmtree(left, ignore_errors=True)
    with tempfile.TemporaryDirectory(prefix="coming-", dir=VOICE, ignore_cleanup_errors=True) as tmp:
        for name, (folder, pins) in wanted.items():
            whole = Path(tmp) / name
            whole.mkdir()
            for number, pin in enumerate(pins):
                file = Path(tmp) / f"{name}-{number}.part"
                job.step = "download"
                _download(pin, file, job)
                job.step = "unpack"
                _unpack(name, file, whole, job.check)
                file.unlink()
            job.check()
            _move(whole, folder)
    keep = {folder for folder, _ in parts().values()}
    for old in VOICE.iterdir():  # versions that were used before
        if old.is_dir() and old not in keep:
            shutil.rmtree(old, ignore_errors=True)


def _move(whole: Path, folder: Path) -> None:
    for _ in range(20):
        try:
            os.replace(whole, folder)
            return
        except PermissionError:  # Windows, while a virus scanner still reads the new files
            time.sleep(0.25)
    os.replace(whole, folder)


def _download(pin: dict[str, Any], file: Path, job: Install) -> None:
    found, size = hashlib.sha256(), 0
    with urllib.request.urlopen(pin["url"], timeout=30) as reply, file.open("wb") as out:
        while data := reply.read(1 << 18):
            job.check()
            size += len(data)
            if size > pin["size"]:
                raise VoiceError("damaged")
            found.update(data)
            out.write(data)
            job.got += len(data)
    if size < pin["size"]:
        raise ConnectionError("the download ended too early")
    if found.hexdigest() != pin["sha256"]:
        raise VoiceError("damaged")


def _copy(source: Any, target: Path, check: Callable[[], None]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("wb") as out:
        while data := source.read(1 << 20):
            check()
            out.write(data)


def _unpack(name: str, file: Path, folder: Path, check: Callable[[], None]) -> None:
    """Takes only what is needed. The names written to disk are checked, though the checksum already vouches for the file."""
    if name == "pauses":
        shutil.copyfile(file, folder / "silero_vad.onnx")
    elif name == "model":
        found = set()
        with tarfile.open(file, "r|bz2") as pack:
            for item in pack:
                check()
                leaf = item.name.rsplit("/", 1)[-1]
                if item.isfile() and item.name.count("/") == 1 and leaf in MODEL_FILES:
                    _copy(pack.extractfile(item), folder / leaf, check)
                    found.add(leaf)
        if found != MODEL_FILES:
            raise VoiceError("damaged")
    else:
        with zipfile.ZipFile(file) as pack:
            for item in pack.infolist():
                steps = item.filename.split("/")
                wanted = steps[0] in {"sherpa_onnx", "sherpa_onnx.libs"} and "include" not in steps and not item.filename.endswith(".lib")
                if item.is_dir() or ".." in steps or not (wanted or steps[0].endswith(".dist-info")):
                    continue
                with pack.open(item) as source:
                    _copy(source, folder.joinpath(*steps), check)


# ---------- for the page ----------


def _used() -> int:
    total = 0
    for path in VOICE.rglob("*") if VOICE.is_dir() else ():
        try:
            total += path.stat().st_size if path.is_file() else 0
        except OSError:
            pass  # deleted this moment
    return total


def status() -> dict[str, Any]:
    on = agents.load_config().get("voice") is not False
    why = unsupported()
    if why:
        return {"state": "unsupported", "why": why, "on": on, "used": _used()}
    with LOCK:
        job, error = _install, _error
    if job:
        return {"state": "loading", "on": on, "size": job.size, "got": job.got, "step": job.step}
    lacking = bool(missing())
    return {"state": "off" if lacking else "ready", "on": on, "size": size(), "error": error if lacking else "", "used": _used()}


def install() -> None:
    global _install, _error
    if why := unsupported():
        raise VoiceError(why)
    with LOCK:
        if _install or not missing():
            return
        _error = ""
        _install = Install()
        _install.thread.start()


def begin() -> None:
    """When stationcrew starts: get what the user asked for in the terminal's setup."""
    with agents.CONFIG_LOCK:
        if agents.load_config().get("voice") != WANTED:
            return
        agents.save_config({**agents.load_config(), "voice": True})
    if not unsupported():
        install()


def cancel(wait: float = 10) -> None:
    global _error
    with LOCK:
        job = _install
        _error = ""
    if job:
        job.stop.set()
        job.thread.join(wait)


def close() -> None:
    """stationcrew ends."""
    cancel(2)
    stop()


def remove() -> None:
    """Delete everything that was downloaded."""
    cancel()
    stop()
    if VOICE.exists():
        shutil.rmtree(VOICE, ignore_errors=True)
    if VOICE.exists():
        raise VoiceError("busy")


def set_on(on: bool) -> None:
    with agents.CONFIG_LOCK:
        cfg = agents.load_config()
        cfg["voice"] = on
        agents.save_config(cfg)
    if not on:
        stop()


# ---------- listening ----------


def command() -> list[str]:
    places = {name: folder for name, (folder, _) in parts().items()}
    # -I: nothing from the user's own Python folders or environment gets into it.
    return [sys.executable, "-I", str(WORKER), str(places["engine"]), str(places["model"]), str(places["pauses"] / "silero_vad.onnx")]


class Worker:
    def __init__(self) -> None:
        self.turn = 0
        self.ear: Ear | None = None
        self.ready = False
        self.writing = threading.Lock()
        self.process = subprocess.Popen(
            command(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=VOICE,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        self.errors = b""
        threading.Thread(target=self._keep_errors, daemon=True).start()
        threading.Thread(target=self._read, daemon=True).start()

    def _keep_errors(self) -> None:
        with self.process.stderr as lines:
            for line in lines:
                self.errors = (self.errors + line)[-4000:]

    def _read(self) -> None:
        with self.process.stdout as lines:
            for line in lines:
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                with LOCK:
                    ear = self.ear
                    self.ready = self.ready or bool(message.get("ready"))
                if ear and message.pop("turn", ear.turn) == ear.turn:
                    ear.hear(message)
        self.process.wait()
        with self.writing, contextlib.suppress(OSError):
            self.process.stdin.close()
        with LOCK:
            ear, self.ear = self.ear, None
        if ear:
            log.warning("The voice program ended (%s): %s", self.process.returncode, self.errors.decode("utf-8", "replace"))
            ear.hear({"error": "crash"})

    def send(self, kind: str, data: bytes = b"") -> None:
        with self.writing:
            try:
                self.process.stdin.write(kind.encode("ascii") + struct.pack("<I", len(data)) + data)
                self.process.stdin.flush()
            except (OSError, ValueError):
                pass  # it has ended, and _read tells the page

    def alive(self) -> bool:
        return self.process.poll() is None

    def end(self) -> None:
        self.process.kill()
        self.process.wait(10)


_worker: Worker | None = None
_idle: threading.Timer | None = None


class Ear:
    """One recording. Its answers arrive in `heard`, in the event loop that made it."""

    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.heard: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.turn = 0
        self.worker: Worker | None = None

    def hear(self, message: dict[str, Any]) -> None:
        try:
            self.loop.call_soon_threadsafe(self.heard.put_nowait, message)
        except RuntimeError:
            pass  # stationcrew is closing

    def start(self) -> None:
        """The last one to start listens. Whoever listened before is told so."""
        global _worker
        with LOCK:
            if _install or unsupported() or missing():
                raise VoiceError("off")
            _rest(False)
            if not _worker or not _worker.alive():
                try:
                    _worker = Worker()
                except OSError as exc:
                    log.warning("The voice program did not start: %s", exc)
                    raise VoiceError("crash") from exc
            worker = _worker
            before, worker.ear = worker.ear, self
            worker.turn += 1
            self.turn, self.worker = worker.turn, worker
            # Inside the lock, so that the turns here and there are counted alike.
            worker.send("S")
            if worker.ready:
                self.hear({"ready": True})
        if before:
            before.hear({"error": "taken"})

    def _mine(self) -> bool:
        return bool(self.worker and self.worker.ear is self)

    def sound(self, data: bytes) -> None:
        if self._mine():
            self.worker.send("A", data)

    def finish(self) -> None:
        if self._mine():
            self.worker.send("F")

    def close(self) -> None:
        """After the last text, or to throw the rest away."""
        with LOCK:
            if self._mine():
                self.worker.send("X")
                self.worker.ear = None
                _rest(True)


def _rest(on: bool) -> None:
    """Start or stop the wait after which the program ends. Call it with LOCK."""
    global _idle
    if _idle:
        _idle.cancel()
        _idle = None
    if on:
        _idle = threading.Timer(IDLE_SECONDS, _tired)
        _idle.daemon = True
        _idle.start()


def _tired() -> None:
    if not (_worker and _worker.ear):
        stop()


def stop() -> None:
    global _worker
    with LOCK:
        _rest(False)
        worker, _worker = _worker, None
        ear = worker and worker.ear
        if worker:
            worker.ear = None
    if ear:
        ear.hear({"error": "off"})
    if worker:
        worker.end()
