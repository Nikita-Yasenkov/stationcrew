"""Turns speech into text, in a program of its own: a crash here never reaches the agents, and its memory is free again when it ends.

Started by voice.py as: python -I voice_worker.py <library folder> <model folder> <pauses model>

It reads frames from stdin: one letter, the length as four bytes, then the data.
  S  a new recording starts, and whatever was still waiting is dropped
  A  sound: 16-bit numbers, 16000 a second, one channel
  F  the recording is over
  X  the recording is thrown away
It writes one JSON object per line. "turn" counts the recordings, so that late answers can be told apart.
"""

from __future__ import annotations

import array
import json
import os
import queue
import struct
import sys
import threading
import traceback

RATE = 16000
QUIET_SECONDS = 60  # without a word for this long, the page stops listening


def main() -> None:
    library, model, pauses = sys.argv[1:4]
    # The library may print things of its own. They must not end up between the answers.
    out = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    os.dup2(2, 1)
    inbox: queue.Queue[tuple[str, int, bytes]] = queue.Queue()
    current = [0]

    def say(**message: object) -> None:
        out.write(json.dumps(message) + "\n")
        out.flush()

    def read() -> None:
        turn, stdin = 0, sys.stdin.buffer
        while len(head := stdin.read(5)) == 5:
            kind, size = head[:1].decode("ascii"), struct.unpack("<I", head[1:])[0]
            data = stdin.read(size)
            if kind == "S":
                turn += 1
                current[0] = turn
            elif kind == "X":
                current[0] = 0
            inbox.put((kind, turn, data))
        os._exit(0)  # stationcrew has ended, or wants this to end

    # Reading goes on while the model loads and while it works, so nothing that was said is lost.
    threading.Thread(target=read, daemon=True).start()

    sys.path.insert(0, library)
    import sherpa_onnx

    recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=os.path.join(model, "encoder.int4.onnx"),
        decoder=os.path.join(model, "decoder.int8.onnx"),
        joiner=os.path.join(model, "joiner.int8.onnx"),
        tokens=os.path.join(model, "tokens.txt"),
        model_type="nemo_transducer",
        num_threads=min(4, max(1, (os.cpu_count() or 2) // 2)),
    )
    config = sherpa_onnx.VadModelConfig()
    config.silero_vad.model = pauses
    config.sample_rate = RATE
    window = config.silero_vad.window_size
    pause = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=100)
    say(ready=True)

    waiting = array.array("f")
    silent = 0

    def write(turn: int) -> None:
        while not pause.empty():
            samples = pause.front.samples
            pause.pop()
            if current[0] != turn:
                continue
            stream = recognizer.create_stream()
            stream.accept_waveform(RATE, samples)
            recognizer.decode_stream(stream)
            text = stream.result.text.strip()
            if text and current[0] == turn:
                say(turn=turn, text=text)

    while True:
        kind, turn, data = inbox.get()
        if turn != current[0]:
            continue
        if kind == "S":
            pause.reset()
            while not pause.empty():
                pause.pop()
            waiting, silent = array.array("f"), 0
        elif kind == "A":
            sound = array.array("h")
            sound.frombytes(data[: len(data) // 2 * 2])
            waiting.extend(value / 32768 for value in sound)
            while len(waiting) >= window:
                pause.accept_waveform(waiting[:window])
                del waiting[:window]
                silent = 0 if pause.is_speech_detected() else silent + window
                if silent // window == QUIET_SECONDS * RATE // window:
                    say(turn=turn, quiet=True)
                write(turn)
        elif kind == "F":
            # The model for pauses wants whole windows, and a little silence shows it that a word is over.
            waiting.extend([0.0] * (window * 4 - len(waiting) % window))
            while len(waiting) >= window:
                pause.accept_waveform(waiting[:window])
                del waiting[:window]
            pause.flush()
            write(turn)
            say(turn=turn, done=True)


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        # An ordinary end would wait for the thread that still reads.
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
