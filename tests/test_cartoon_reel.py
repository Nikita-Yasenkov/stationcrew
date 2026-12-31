"""The cartoon-reel skill: it says what is missing, never shows a key, pays for nothing twice, finds a voice, draws on this computer, and makes a film."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "stationcrew" / "bundled" / "cartoon-reel" / "scripts" / "reel.mjs"
FAKES = ROOT / "tests" / "fakes" / "reel_services.mjs"
CARD = "GPU-small, NVIDIA GeForce GTX 1050, 4096, 4000\nGPU-big, NVIDIA GeForce RTX 3090, 24576, {}\n"
KEYS = {"GEMINI_API_KEY": "fake-google-key", "ELEVENLABS_API_KEY": "fake-eleven-key"}
REEL = {
    "language": "ru",
    "look": "A cutscene from 2003.",
    "cast": {"tolik": "a man in a tracksuit", "car": "an old car"},
    "voice": {"id": "v2"},
    "pixels": 3,
    "shots": [
        {"say": "Это Прио́рович. У него машина.", "show": "he stands by the car", "with": ["tolik", "car"], "pause": 0.5},
        {"say": "[sighs] Машина — стоит.", "show": "the car alone", "with": ["car"], "move": "left"},
    ],
}


def works(program: str) -> bool:
    return bool(shutil.which(program)) and subprocess.run([program, "-version" if program.startswith("ff") else "--version"], capture_output=True).returncode == 0


def can_draw_captions() -> bool:
    return works("ffmpeg") and works("ffprobe") and " subtitles " in subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True).stdout


@unittest.skipUnless(works("node"), "needs Node.js")
class ReelTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name) / "мой reel"  # paths like this one have broken FFmpeg filters before
        self.work.mkdir()
        self.log = Path(tmp.name) / "sent.jsonl"
        self.log.touch()
        self.models = Path(tmp.name) / "models"  # never the real folder, where the model may be
        self.write(REEL)

    def write(self, reel: dict) -> None:
        (self.work / "reel.json").write_text(json.dumps(reel, ensure_ascii=False), encoding="utf-8")

    def run_it(self, *args: str, keys: dict[str, str] = KEYS, **more: str) -> tuple[int, str]:
        env = {name: value for name, value in os.environ.items() if name.upper() not in {"GEMINI_API_KEY", "GOOGLE_API_KEY", "ELEVENLABS_API_KEY"}}
        done = subprocess.run(["node", "--import", FAKES.as_uri(), str(SCRIPT), *args], capture_output=True, text=True, encoding="utf-8", env={**env, **keys, "REEL_LOG": str(self.log), "HF_HUB_CACHE": str(self.models), **more})
        self.assertNotIn("    at ", done.stderr, done.stderr)
        for key in keys.values():
            self.assertNotIn(key, done.stdout + done.stderr)
        return done.returncode, done.stdout

    def sent(self) -> list[dict]:
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def test_check_names_each_missing_key_and_where_to_get_it(self) -> None:
        code, out = self.run_it("check", keys={"ELEVENLABS_API_KEY": "fake-eleven-key"})
        self.assertEqual(code, 1)
        self.assertRegex(out, r"MISSING KEY: GEMINI_API_KEY.*https://aistudio\.google\.com/apikey.*billing")
        self.assertIn("ELEVENLABS_API_KEY is accepted", out)

    def test_a_refused_key_is_named_but_not_shown(self) -> None:
        code, out = self.run_it("check", keys={"GEMINI_API_KEY": "fake-google-key", "ELEVENLABS_API_KEY": "wrong-secret"})
        self.assertEqual(code, 1)
        self.assertIn("KEY REFUSED: ELEVENLABS_API_KEY", out)

    def test_without_a_key_nothing_is_sent(self) -> None:
        for args in (("draw", str(self.work)), ("draw", str(self.work), "cast"), ("voices", "ru")):
            code, out = self.run_it(*args, keys={})
            self.assertEqual((code, "MISSING KEY" in out), (1, True), out)
        self.assertEqual(self.sent(), [])

    def test_mistakes_in_the_reel_are_all_named_before_anything_is_paid_for(self) -> None:
        self.write({"look": "x", "shots": [{"say": "[sighs]", "show": "x"}, {"say": "Да.", "with": ["nobody"], "move": "spin"}]})
        code, out = self.run_it("draw", str(self.work))
        self.assertEqual(code, 1)
        for part in ("Shot 1 has nothing", "Shot 2 needs `show`", '"nobody"', "`move` can be"):
            self.assertIn(part, out)
        self.assertEqual(self.sent(), [])

    def test_the_limit_stops_before_paying(self) -> None:
        self.write({**REEL, "limit": {"pictures": 1}})
        code, out = self.run_it("draw", str(self.work))
        self.assertEqual((code, "STOPPED BY THE LIMIT" in out, self.sent()), (1, True, []))

    def clip(self, *args: str) -> str:
        file = self.work / "Лёха, clip.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=s=64x64:d=12", *args, "-metadata", "title=Secret title", str(file)], check=True)
        return str(file)

    @unittest.skipUnless(works("ffmpeg") and works("ffprobe"), "needs FFmpeg")
    def test_finds_voices_like_the_one_in_a_clip(self) -> None:
        before = set(Path(tempfile.gettempdir()).glob("reel-match-*"))
        code, out = self.run_it("match", self.clip("-f", "lavfi", "-i", "sine=d=12"), "ru", "2", "8", keys={"ELEVENLABS_API_KEY": "fake-eleven-key"})
        self.assertEqual(code, 0, out)
        (sent,) = self.sent()
        self.assertEqual((sent["url"], sent["type"], sent["name"], sent["title"], sent["top_k"]), ("https://api.elevenlabs.io/v1/similar-voices", "form", "voice.mp3", False, "100"))
        self.assertAlmostEqual(sent["seconds"], 6, delta=0.2)  # only the piece that was asked for
        closest, russian = out.split("Further down the list")
        self.assertRegex(closest, r"Alike 1 \(en, male\)\n  id s1  listen: https://example\.com/s1\.mp3  costs 2 times as much")
        self.assertRegex(closest, r"Alike 2 \(ru, male\)\n.*already in the user's voices")
        self.assertIn("Alike 8", russian)
        self.assertNotIn("Alike 7", out)
        self.assertEqual(set(Path(tempfile.gettempdir()).glob("reel-match-*")), before)

    @unittest.skipUnless(works("ffmpeg") and works("ffprobe"), "needs FFmpeg")
    def test_a_clip_that_cannot_be_compared_is_not_sent(self) -> None:
        loud, link = self.clip("-f", "lavfi", "-i", "sine=d=12"), "https://example.com/reel.mp4"
        for args, why in (((link, "ru"), "not a link"), ((str(self.work / "gone.mp4"), "ru"), "There is no"), ((loud, "ru", "2", "4"), "3 to 60 seconds"), ((loud, "ru", "x"), "3 to 60 seconds"), ((loud, "ru", "11"), "seconds of sound"), ((loud, "ru", "50"), "seconds of sound")):
            code, out = self.run_it("match", *args)
            self.assertEqual((code, why in out), (1, True), out)
        self.assertIn("MISSING KEY: ELEVENLABS_API_KEY", self.run_it("match", loud, "ru", keys={})[1])
        self.assertEqual(self.run_it("match", loud)[0], 2)
        self.assertIn("That piece is silent", self.run_it("match", self.clip("-f", "lavfi", "-i", "anullsrc=d=12"), "ru")[1])
        self.assertIn("This file has no sound", self.run_it("match", self.clip(), "ru")[1])
        self.assertEqual(self.sent(), [])

    def test_drawing_on_this_computer_says_what_is_missing(self) -> None:
        self.write({**REEL, "draws": "local"})
        for why, more in (("nvidia-smi found none here", {}), ("GTX 1050 with 4 GB", {"REEL_CARDS": CARD.splitlines()[0]}), ("THE CARD IS BUSY: NVIDIA GeForce RTX 3090 has 5 GB free", {"REEL_CARDS": CARD.format(5000)}), ("NOT SET UP", {"REEL_CARDS": CARD.format(23000)})):
            for args in (("draw", str(self.work)), ("check", "local")):
                code, out = self.run_it(*args, **more)
                self.assertEqual((code, why in out), (1, True), out)
        self.assertEqual([item for item in self.sent() if "uv" in item or "input" in item], [])
        # The model is there, but uv has none of the programs, for example because its cache was cleared.
        self.assertEqual(self.run_it("download", REEL_CARDS=CARD.format(5000))[0], 0)  # a busy card doesn't matter for this
        code, out = self.run_it("draw", str(self.work), REEL_CARDS=CARD.format(23000), REEL_UV="empty")
        self.assertEqual((code, "NOT SET UP" in out), (1, True), out)

    @unittest.skipUnless(works("ffmpeg"), "needs FFmpeg")
    def test_draws_on_this_computer_without_google_and_for_free(self) -> None:
        self.write({**REEL, "draws": "local", "limit": {"pictures": 0}})
        work, here = str(self.work), {"keys": {"ELEVENLABS_API_KEY": "fake-eleven-key"}, "REEL_CARDS": CARD.format(23000)}
        self.assertEqual(self.run_it("download", **here)[0], 0)
        code, out = self.run_it("check", "local", **here)
        self.assertEqual((code, "RTX 3090 can draw" in out, "GEMINI" in out), (0, True, False), out)
        self.assertRegex(self.run_it("cost", work, **here)[1], r"characters of speech, about \$0\.01\. This computer draws the pictures free of charge, 4 pictures")
        # The memory runs out after the first of the two characters. It is kept, and the next run draws the rest.
        code, out = self.run_it("draw", work, REEL_UV="full", **here)
        self.assertEqual((code, "THE CARD IS FULL" in out), (1, True), out)
        code, out = self.run_it("draw", work, **here)
        self.assertEqual((code, "In reading order: shot 1, shot 2." in out), (0, True), out)
        tasks = [item for item in self.sent() if "uv" in item]
        self.assertEqual([(task["do"], len(task.get("jobs", []))) for task in tasks], [("download", 0), ("check", 0), ("draw", 2), ("draw", 1), ("draw", 2)])
        self.assertEqual(["--offline" in task["uv"] for task in tasks], [False, True, True, True, True])  # only `download` may use the network
        self.assertEqual(({name for task in tasks for name in task["secrets"]}, {task["card"] for task in tasks[1:]}), (set(), {"GPU-big"}))
        shots = tasks[-1]["jobs"]
        self.assertEqual([(len(job["references"]), job["width"], job["height"]) for job in shots], [(2, 768, 1360), (1, 768, 1360)])
        self.assertNotEqual(shots[0]["seed"], shots[1]["seed"])
        self.assertFalse((self.work / "spent.json").exists())
        self.assertFalse([item for item in self.sent() if "google" in item.get("url", "")])
        # Everything is drawn, so a free card isn't needed any more.
        self.assertEqual(self.run_it("draw", work, keys={})[0], 0)
        # Another take that stays in panels is kept, and named.
        self.write({**REEL, "draws": "local", "shots": [{**REEL["shots"][0], "take": 2}, REEL["shots"][1]]})
        code, out = self.run_it("draw", work, REEL_UV="panels", **here)
        self.assertEqual((code, out.count("STILL IN PANELS"), "shot 1: 1 s. STILL" in out), (0, 1, True), out)

    @unittest.skipUnless(can_draw_captions(), "needs FFmpeg with libass")
    def test_makes_a_film_and_pays_for_nothing_twice(self) -> None:
        work, film = str(self.work), self.work / "out" / "film.mp4"
        self.assertIn("4 pictures (2 of them for the cast)", self.run_it("cost", work)[1])
        for args in (("draw", work, "cast"), ("draw", work), ("build", work, str(film))):
            code, out = self.run_it(*args)
            self.assertEqual(code, 0, out)
        sent = self.sent()
        self.assertEqual([len([part for part in item["input"] if part["type"] == "image"]) for item in sent[:4]].count(0), 2)
        self.assertEqual(sorted(len([part for part in item["input"] if part["type"] == "image"]) for item in sent[2:4]), [1, 2])
        self.assertEqual({(item["model"], item["store"]) for item in sent[:4]}, {("gemini-nano-banana-3", False)})
        self.assertEqual((sent[4]["model_id"], sent[4]["language_code"], len(sent)), ("eleven_v4", "ru", 5))
        shown = [line.rsplit(",,", 1)[1] for line in (self.work / "captions.ass").read_text(encoding="utf-8").splitlines() if line.startswith("Dialogue")]
        self.assertEqual(shown, ["Это Приорович.", "У него машина.", "Машина —", "стоит."])
        found = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(film)], capture_output=True, text=True).stdout)["streams"]
        picture, sound = (next(item for item in found if item["codec_type"] == kind) for kind in ("video", "audio"))
        self.assertEqual((picture["width"], picture["height"]), (1080, 1920))
        self.assertAlmostEqual(float(picture["duration"]), float(sound["duration"]), delta=0.1)

        # A new camera move or pause is free, and so is running everything again.
        self.write({**REEL, "shots": [{**REEL["shots"][0], "move": "down", "pause": 1}, REEL["shots"][1]]})
        for args in (("draw", work), ("build", work, str(film))):
            self.assertEqual(self.run_it(*args)[0], 0)
        self.assertEqual(len(self.sent()), 5)
        # Another take is one new picture.
        self.write({**REEL, "shots": [REEL["shots"][0], {**REEL["shots"][1], "take": 2}]})
        self.assertEqual(self.run_it("draw", work)[0], 0)
        self.assertEqual(len(self.sent()), 6)

    @unittest.skipUnless(can_draw_captions(), "needs FFmpeg with libass")
    def test_a_refused_scene_does_not_lose_the_others(self) -> None:
        self.write({**REEL, "shots": [REEL["shots"][0], {**REEL["shots"][1], "show": "something forbidden"}]})
        code, out = self.run_it("draw", str(self.work))
        self.assertEqual(code, 1)
        self.assertIn("shot 2: Google drew no picture. I can't draw that.", out)
        self.assertIn("In reading order: shot 1.", out)
        self.assertIn("Not drawn yet: shot 2", self.run_it("build", str(self.work), str(self.work / "film.mp4"))[1])


if __name__ == "__main__":
    unittest.main()
