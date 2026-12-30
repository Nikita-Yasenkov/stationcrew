"""Writes down what speech recognition hears in the narration. Arguments: model folder, result file, language, sound files."""
import json, os, subprocess, sys

import numpy as np
from faster_whisper import WhisperModel

folder, store, language, *files = sys.argv[1:]
model = WhisperModel("tiny", device="cpu", compute_type="int8", download_root=folder, revision="d90ca5fe260221311c53c58e660288d3deb8d356")
heard = json.load(open(store, encoding="utf-8")) if os.path.exists(store) else {}
for file in files:
    # FFmpeg reads the file, because faster-whisper's own reader breaks with newer versions of PyAV.
    sound = subprocess.run(["ffmpeg", "-v", "error", "-i", file, "-ar", "16000", "-ac", "1", "-f", "f32le", "-"], capture_output=True, check=True).stdout
    parts, _ = model.transcribe(np.frombuffer(sound, np.float32), language=language or None)
    heard[os.path.splitext(file)[0]] = "".join(part.text for part in parts).strip()
with open(store, "w", encoding="utf-8") as out:
    json.dump(heard, out, ensure_ascii=False, indent=1)
