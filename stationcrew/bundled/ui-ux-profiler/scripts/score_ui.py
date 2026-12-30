#!/usr/bin/env python3
"""Score a UI/UX audit with the ui-ux-profiler rubric (see references/rubric.md).

Input is JSON, from a file path or stdin ("-" or no path):

    {"label": "before",
     "ratings": {"task_completion": 3, "accessibility": "unknown", ...}}

Each rating is an integer 0-4, or "unknown" (null also means unknown).
Keys may be snake_case ("visual_hierarchy") or display names ("Visual hierarchy").
A category left out is treated as unknown and listed as such.

Convention (same as the rubric):
  points      = weight * rating / 4 for each rated category
  raw         = sum of points, out of 100; unknowns add 0
  coverage    = sum of the weights of rated categories, as a percent of 100
  score       = raw / coverage * 100, i.e. the score over the rated categories
                normalized to 100 (none when nothing is rated)
The headline is `score`, always printed together with `coverage` and `raw`.

Pass two files to compare them (first = before, second = after).
Exit codes: 0 ok, 2 invalid input.
Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any

# key -> (display name, weight). Weights sum to 100.
CATEGORIES: dict[str, tuple[str, int]] = {
    "task_completion": ("Task completion", 20),
    "accessibility": ("Accessibility", 20),
    "visual_hierarchy": ("Visual hierarchy", 15),
    "consistency": ("Consistency", 10),
    "controls_and_icon_usage": ("Controls and icon usage", 10),
    "system_feedback": ("System feedback", 10),
    "responsiveness": ("Responsiveness", 10),
    "workflow_efficiency": ("Workflow efficiency", 5),
}
MAX_RATING = 4
TOP_LEVEL_KEYS = {"label", "ratings", "notes"}
UNKNOWN = "unknown"


class ScoreError(ValueError):
    """Invalid input. The message is shown to the user as-is."""


def _key(name: str) -> str:
    """'Controls and icon usage', 'controls-and-icon-usage' -> 'controls_and_icon_usage'."""
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def parse_ratings(data: Any, source: str = "input") -> dict[str, Any]:
    """Validate one ratings document. Returns {"label", "ratings": {key: int|None}, "missing"}."""
    if not isinstance(data, dict):
        raise ScoreError(f"{source}: top level must be a JSON object with a \"ratings\" object.")
    extra = sorted(set(data) - TOP_LEVEL_KEYS)
    if extra:
        raise ScoreError(f"{source}: unexpected top-level key(s): {', '.join(extra)}. Allowed: label, ratings, notes.")
    raw = data.get("ratings")
    if not isinstance(raw, dict):
        raise ScoreError(f"{source}: \"ratings\" must be a JSON object.")
    label = data.get("label", "")
    if not isinstance(label, str):
        raise ScoreError(f"{source}: \"label\" must be a string.")

    ratings: dict[str, int | None] = {}
    seen_as: dict[str, str] = {}
    for name, value in raw.items():
        key = _key(str(name))
        if key not in CATEGORIES:
            valid = ", ".join(CATEGORIES)
            raise ScoreError(f"{source}: unknown category {name!r}. Valid categories: {valid}.")
        if key in ratings:
            raise ScoreError(f"{source}: category {CATEGORIES[key][0]!r} given twice ({seen_as[key]!r} and {name!r}).")
        seen_as[key] = str(name)
        if value is None or (isinstance(value, str) and value.strip().lower() == UNKNOWN):
            ratings[key] = None
        elif isinstance(value, bool) or not isinstance(value, int):
            raise ScoreError(f"{source}: rating for {name!r} must be an integer 0-{MAX_RATING} or \"unknown\", got {value!r}.")
        elif not 0 <= value <= MAX_RATING:
            raise ScoreError(f"{source}: rating for {name!r} must be between 0 and {MAX_RATING}, got {value}.")
        else:
            ratings[key] = value
    missing = [key for key in CATEGORIES if key not in ratings]
    for key in missing:
        ratings[key] = None
    return {"label": label, "ratings": ratings, "missing": missing}


def score(parsed: dict[str, Any]) -> dict[str, Any]:
    """Apply the rubric math to validated ratings."""
    rows = []
    raw_points = 0.0
    rated_weight = 0
    for key, (display, weight) in CATEGORIES.items():
        rating = parsed["ratings"][key]
        points = None if rating is None else weight * rating / MAX_RATING
        if points is not None:
            raw_points += points
            rated_weight += weight
        rows.append({"key": key, "category": display, "weight": weight, "rating": rating, "points": points})
    normalized = raw_points / rated_weight * 100 if rated_weight else None
    return {
        "label": parsed["label"],
        "score": None if normalized is None else round(normalized, 1),
        "raw_points": round(raw_points, 2),
        "coverage": rated_weight,
        "unknown": [row["key"] for row in rows if row["rating"] is None],
        "missing": parsed["missing"],
        "categories": rows,
    }


def compare(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    def diff(a: float | None, b: float | None) -> float | None:
        return None if a is None or b is None else round(b - a, 2)

    rows = []
    for old, new in zip(before["categories"], after["categories"]):
        rows.append({
            "key": old["key"], "category": old["category"], "weight": old["weight"],
            "before": old["rating"], "after": new["rating"],
            "rating_delta": diff(old["rating"], new["rating"]),
            "points_delta": diff(old["points"], new["points"]),
        })
    same = [r["key"] for r in rows if (r["before"] is None) == (r["after"] is None)]
    return {
        "before": before,
        "after": after,
        "delta": {
            "score": diff(before["score"], after["score"]),
            "raw_points": diff(before["raw_points"], after["raw_points"]),
            "coverage": after["coverage"] - before["coverage"],
        },
        "like_for_like": len(same) == len(rows),
        "categories": rows,
    }


def load(path: str) -> Any:
    source = "stdin" if path == "-" else path
    try:
        text = sys.stdin.read() if path == "-" else open(path, encoding="utf-8-sig").read()
    except OSError as exc:
        raise ScoreError(f"{source}: cannot read file ({exc.strerror}).") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ScoreError(f"{source}: invalid JSON ({exc.msg} at line {exc.lineno}, column {exc.colno}).") from exc


def _fmt(value: float | int | None, signed: bool = False) -> str:
    if value is None:
        return "unknown"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return f"{value:+g}" if signed else f"{value:g}"


def headline(result: dict[str, Any]) -> str:
    name = f"[{result['label']}] " if result["label"] else ""
    shown = "n/a (nothing rated)" if result["score"] is None else f"{_fmt(result['score'])}/100"
    return f"{name}Score {shown} | coverage {result['coverage']}% | raw {_fmt(result['raw_points'])}/100"


def table(result: dict[str, Any]) -> str:
    lines = [headline(result), "", f"{'Category':<26}{'Weight':>7}{'Rating':>9}{'Points':>9}", "-" * 51]
    for row in result["categories"]:
        rating = "unknown" if row["rating"] is None else f"{row['rating']}/4"
        lines.append(f"{row['category']:<26}{row['weight']:>7}{rating:>9}{_fmt(row['points']):>9}")
    lines.append("-" * 51)
    lines.append(f"{'Raw total':<26}{100:>7}{'':>9}{_fmt(result['raw_points']):>9}")
    if result["unknown"]:
        names = ", ".join(CATEGORIES[k][0] for k in result["unknown"])
        lines.append(f"\nUnknown (not counted in score, 0 in raw): {names}")
    if result["missing"]:
        names = ", ".join(CATEGORIES[k][0] for k in result["missing"])
        lines.append(f"Not provided in input (treated as unknown): {names}")
    return "\n".join(lines)


def delta_table(result: dict[str, Any]) -> str:
    d = result["delta"]
    lines = [
        "Before: " + headline(result["before"]),
        "After:  " + headline(result["after"]),
        f"Delta:  score {_fmt(d['score'], True)} | coverage {d['coverage']:+d} pts | raw {_fmt(d['raw_points'], True)}",
        "",
        f"{'Category':<26}{'Weight':>7}{'Before':>9}{'After':>9}{'Points':>9}",
        "-" * 60,
    ]
    for row in result["categories"]:
        b = "unknown" if row["before"] is None else f"{row['before']}/4"
        a = "unknown" if row["after"] is None else f"{row['after']}/4"
        p = "n/a" if row["points_delta"] is None else _fmt(row["points_delta"], True)
        lines.append(f"{row['category']:<26}{row['weight']:>7}{b:>9}{a:>9}{p:>9}")
    if not result["like_for_like"]:
        lines.append("\nWarning: before and after rate different categories, so the score delta is not like-for-like."
                     " Compare raw points and per-category rows too.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="score_ui.py",
        description="Score a UI/UX audit (ui-ux-profiler rubric). Ratings are 0-4 or \"unknown\" per category.",
        epilog="Categories (weight): " + ", ".join(f"{k} ({w})" for k, (_, w) in CATEGORIES.items())
        + ". Score = points over rated categories normalized to 100; coverage = weight share rated;"
        " raw = points out of 100 with unknowns as 0. Exit code 2 on invalid input.",
    )
    parser.add_argument("files", nargs="*", metavar="FILE",
                        help="ratings JSON; '-' or none reads stdin; give two files (before, after) to show the delta")
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    args = parser.parse_args(argv)
    if len(args.files) > 2:
        parser.error("give at most two files (before and after)")
    paths = args.files or ["-"]
    if paths.count("-") > 1:
        parser.error("stdin ('-') can be used for only one input")
    try:
        results = [score(parse_ratings(load(p), "stdin" if p == "-" else p)) for p in paths]
    except ScoreError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if len(results) == 2:
        out = compare(*results)
        print(json.dumps(out, indent=2) if args.json else delta_table(out))
    else:
        print(json.dumps(results[0], indent=2) if args.json else table(results[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
