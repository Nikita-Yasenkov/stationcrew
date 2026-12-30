"""Keeps saved values out of chats, logs and other files. It knows the values only in memory.

Only the value as it is gets recognized, also inside JSON, and the long lines of one with several lines. An agent that
prints it in another form, such as base64, gets it through.
"""

from __future__ import annotations

import json
import threading

SHORTEST = 8  # Shorter ones, such as "true" or "3000", are in too many texts that have nothing to do with them.
LINE = 20
LOCK = threading.Lock()
_values: dict[str, tuple[str, str, str]] = {}  # by key: the variable's id, its name and the value
_marks: list[tuple[str, str]] = []


def _forms(value: str) -> set[str]:
    texts = {value, value.strip()}
    if "\n" in value:
        texts |= {value.replace("\n", "\r\n"), value.strip().replace("\n", "\r\n")}
        texts |= {line.strip() for line in value.splitlines() if len(line.strip()) >= LINE}
    for _ in range(2):  # Text in JSON, and JSON that is a text in JSON.
        texts |= {json.dumps(text, ensure_ascii=ascii)[1:-1] for text in list(texts) for ascii in (True, False)}
    return {text for text in texts if len(text) >= SHORTEST}


def _draw() -> None:
    global _marks
    found = {form: f"[hidden: {name}]" for _, name, value in _values.values() for form in _forms(value)}
    # The longest first, so no part of one is left behind when another one is inside it.
    _marks = sorted(found.items(), key=lambda item: -len(item[0]))


def add(id: str, key: str, name: str, value: str) -> None:
    with LOCK:
        if _values.get(key) != (id, name, value):
            _values[key] = (id, name, value)
            _draw()


def forget(id: str) -> None:
    """The user no longer wants this one hidden. One that was only replaced or deleted stays hidden until stationcrew ends."""
    with LOCK:
        for key in [key for key, item in _values.items() if item[0] == id]:
            del _values[key]
        _draw()


def blank(text: str) -> str:
    for form, mark in _marks:
        if form in text:
            text = text.replace(form, mark)
    return text
