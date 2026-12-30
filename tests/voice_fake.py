"""Stands in for voice_worker.py in tests. It answers how high the tone was that it heard, so a test sees that the sound arrived whole."""

import array
import json
import struct
import sys
import time


def say(**message: object) -> None:
    print(json.dumps(message), flush=True)


def tone(sound: array.array) -> str:
    ups = [at for at, (a, b) in enumerate(zip(sound, sound[1:])) if a < 0 <= b]
    waves = sorted(b - a for a, b in zip(ups, ups[1:]))  # The usual one counts: a slow computer adds silence.
    return f"{round(16000 / waves[len(waves) // 2], -2) if waves else 0:.0f} hertz."


time.sleep(0.2)
say(ready=True)
turn, sound, said = 0, array.array("h"), 0
while len(head := sys.stdin.buffer.read(5)) == 5:
    kind, size = head[:1], struct.unpack("<I", head[1:])[0]
    data = sys.stdin.buffer.read(size)
    if kind == b"S":
        turn, sound, said = turn + 1, array.array("h"), 0
    elif kind == b"A":
        if data == b"crash!":
            sys.exit("it broke")
        sound.frombytes(data)
        if len(sound) >= 8000 and not said:
            said = 1
            say(turn=turn, text=tone(sound))
    elif kind == b"F":
        time.sleep(0.3)
        say(turn=turn, text="The end.")
        say(turn=turn, done=True)
