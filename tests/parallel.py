"""Runs the tests in several processes at once: uv run python tests/parallel.py [-j 4] [-p "test_chats.py"]

Every process works through small groups of tests and has a Chrome of its own, which its page tests share.
"""

from __future__ import annotations

import argparse
import io
import os
import sys
import time
import unittest
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from multiprocessing import get_context
from pathlib import Path
from typing import Any, Iterator

TESTS = Path(__file__).resolve().parent
GROUP = 5  # Small, so that no process is left with a lot to do at the end.
QUIET_SECONDS = 60


def flat(suite: unittest.TestSuite) -> Iterator[unittest.TestCase]:
    for item in suite:
        yield from flat(item) if isinstance(item, unittest.TestSuite) else [item]


def groups(tests: list[unittest.TestCase]) -> list[list[str]]:
    """Neighbours of one class stay together. Those with a page come first, because they take longest."""
    classes: dict[type, list[str]] = {}
    for test in tests:
        classes.setdefault(type(test), []).append(test.id())
    slow_first = sorted(classes, key=lambda kind: not issubclass(kind, unittest.IsolatedAsyncioTestCase))
    return [classes[kind][at:at + GROUP] for kind in slow_first for at in range(0, len(classes[kind]), GROUP)]


def prepare() -> None:
    for folder in (TESTS.parent, TESTS):
        sys.path.insert(0, str(folder))


def run(names: list[str]) -> dict[str, Any]:
    """In one of the processes. What the tests print is only kept for those that fail."""
    result = unittest.TextTestRunner(stream=io.StringIO(), buffer=True).run(unittest.TestLoader().loadTestsFromNames(names))
    return {
        "ran": result.testsRun, "skipped": [(str(test), why) for test, why in result.skipped],
        "bad": [(kind, str(test), text) for kind, found in (("ERROR", result.errors), ("FAIL", result.failures)) for test, text in found],
    }


def main() -> int:
    ask = argparse.ArgumentParser(description="Runs the tests in several processes at once.")
    ask.add_argument("-j", "--jobs", type=int, default=min(4, os.cpu_count() or 1), help="how many processes; more only help while nothing else runs")
    ask.add_argument("-p", "--pattern", default="test*.py", help="which files")
    given = ask.parse_args()
    sys.stdout.reconfigure(errors="backslashreplace")  # Windows can't print every character that a failed test shows.
    began = time.monotonic()
    prepare()
    loader = unittest.TestLoader()
    tests = list(flat(loader.discover(str(TESTS), pattern=given.pattern)))
    if loader.errors or not tests:
        print("\n".join(loader.errors) or "There are no such tests.")
        return 1

    ran, skipped, bad = 0, [], []
    # "spawn" also on Linux: the processes must not share what this one has imported and opened.
    with ProcessPoolExecutor(given.jobs, mp_context=get_context("spawn"), initializer=prepare) as pool:
        left: dict[Future[dict[str, Any]], list[str]] = {pool.submit(run, names): names for names in groups(tests)}
        while left:
            done, _ = wait(left, timeout=QUIET_SECONDS, return_when=FIRST_COMPLETED)
            if not done:
                print("Still running:", *(names[0] for work, names in left.items() if work.running()), flush=True)
            for work in done:
                names = left.pop(work)
                try:
                    got = work.result()
                except Exception as exc:  # noqa: BLE001 - a process that died must not look like a success
                    got = {"ran": 0, "skipped": [], "bad": [("ERROR", ", ".join(names), f"The process ended before its tests did: {exc!r}")]}
                ran += got["ran"]
                skipped += got["skipped"]
                bad += got["bad"]
                print(f"{time.monotonic() - began:5.0f} s  {len(got['bad']) or 'ok':>2}  {names[0].rsplit('.', 1)[0]} ({got['ran']})", flush=True)

    for kind, test, text in bad:
        print(f"{'=' * 70}\n{kind}: {test}\n{'-' * 70}\n{text}")
    for test, why in skipped:
        print(f"skipped {test}: {why}")
    print(f"\nRan {ran} of {len(tests)} tests in {time.monotonic() - began:.0f} s with {given.jobs} processes, {len(skipped)} skipped.")
    for kind, test, _ in bad:
        print(f"{kind}: {test}")
    print("FAILED" if bad or ran != len(tests) else "OK")
    return 1 if bad or ran != len(tests) else 0


if __name__ == "__main__":
    sys.exit(main())
