"""Tests for score_ui.py. Run: python -m unittest discover -s scripts -v (from the skill folder)."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import score_ui  # noqa: E402

KEYS = list(score_ui.CATEGORIES)
# Hand-checked: 20*3/4=15, 20*2/4=10, 15*4/4=15, 10*1/4=2.5, 10*3/4=7.5, 10*0/4=0, 10*2/4=5, 5*4/4=5 -> 60
MIXED = {"task_completion": 3, "accessibility": 2, "visual_hierarchy": 4, "consistency": 1,
         "controls_and_icon_usage": 3, "system_feedback": 0, "responsiveness": 2, "workflow_efficiency": 4}


def run(data: dict) -> dict:
    return score_ui.score(score_ui.parse_ratings(data))


def cli(*args: str, stdin: str | None = None) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    old_stdin = sys.stdin
    if stdin is not None:
        sys.stdin = io.StringIO(stdin)
    try:
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = score_ui.main(list(args))
            except SystemExit as exc:  # argparse
                code = exc.code
    finally:
        sys.stdin = old_stdin
    return code, out.getvalue(), err.getvalue()


class Scoring(unittest.TestCase):
    def test_weights_sum_to_100(self):
        self.assertEqual(sum(w for _, w in score_ui.CATEGORIES.values()), 100)

    def test_all_fours_is_100(self):
        r = run({"ratings": {k: 4 for k in KEYS}})
        self.assertEqual((r["score"], r["raw_points"], r["coverage"]), (100.0, 100.0, 100))

    def test_all_zeros_is_0(self):
        r = run({"ratings": {k: 0 for k in KEYS}})
        self.assertEqual((r["score"], r["raw_points"], r["coverage"]), (0.0, 0.0, 100))

    def test_mixed_hand_checked(self):
        r = run({"ratings": MIXED})
        self.assertEqual(r["raw_points"], 60.0)
        self.assertEqual(r["score"], 60.0)
        points = {row["key"]: row["points"] for row in r["categories"]}
        self.assertEqual(points["consistency"], 2.5)
        self.assertEqual(points["controls_and_icon_usage"], 7.5)

    def test_unknowns_and_coverage(self):
        # rated: TC 4 (20), VH 2 (7.5), C 4 (10), SF 3 (7.5), WE 1 (1.25) -> raw 46.25 over weight 60
        r = run({"ratings": {"task_completion": 4, "accessibility": "unknown", "visual_hierarchy": 2,
                             "consistency": 4, "controls_and_icon_usage": None, "system_feedback": 3,
                             "responsiveness": "UNKNOWN", "workflow_efficiency": 1}})
        self.assertEqual(r["coverage"], 60)
        self.assertEqual(r["raw_points"], 46.25)
        self.assertEqual(r["score"], 77.1)  # 46.25 / 60 * 100 = 77.083
        self.assertEqual(r["unknown"], ["accessibility", "controls_and_icon_usage", "responsiveness"])
        self.assertEqual(r["missing"], [])

    def test_missing_categories_are_unknown_and_listed(self):
        r = run({"ratings": {"accessibility": 4}})
        self.assertEqual((r["coverage"], r["raw_points"], r["score"]), (20, 20.0, 100.0))
        self.assertEqual(len(r["missing"]), 7)

    def test_nothing_rated_has_no_score(self):
        r = run({"ratings": {k: "unknown" for k in KEYS}})
        self.assertIsNone(r["score"])
        self.assertEqual((r["coverage"], r["raw_points"]), (0, 0.0))

    def test_display_names_accepted(self):
        data = {"ratings": {score_ui.CATEGORIES[k][0]: v for k, v in MIXED.items()}}
        self.assertEqual(run(data)["raw_points"], 60.0)
        self.assertEqual(run({"ratings": {"Controls-and-Icon-Usage": 4}})["raw_points"], 10.0)


class Validation(unittest.TestCase):
    def bad(self, data, fragment):
        with self.assertRaises(score_ui.ScoreError) as ctx:
            score_ui.parse_ratings(data)
        self.assertIn(fragment, str(ctx.exception))

    def test_unknown_category(self):
        self.bad({"ratings": {"prettiness": 3}}, "unknown category 'prettiness'")

    def test_out_of_range(self):
        self.bad({"ratings": {"accessibility": 5}}, "between 0 and 4")
        self.bad({"ratings": {"accessibility": -1}}, "between 0 and 4")

    def test_non_integer(self):
        for value in (2.5, 3.0, "3", True, [], "maybe"):
            self.bad({"ratings": {"accessibility": value}}, "must be an integer")

    def test_duplicate_category(self):
        self.bad({"ratings": {"accessibility": 3, "Accessibility": 2}}, "given twice")

    def test_shape_errors(self):
        self.bad([], "top level must be a JSON object")
        self.bad({"ratings": [1, 2]}, "\"ratings\" must be a JSON object")
        self.bad({"rating": {}}, "unexpected top-level key")
        self.bad({"ratings": {}, "label": 3}, "\"label\" must be a string")

    def test_cli_errors_exit_nonzero(self):
        code, out, err = cli(stdin='{"ratings": {"accessibility": 7}}')
        self.assertEqual(code, 2)
        self.assertIn("between 0 and 4", err)
        self.assertEqual(out, "")
        code, _, err = cli(stdin="{not json")
        self.assertEqual(code, 2)
        self.assertIn("invalid JSON", err)
        code, _, err = cli("does-not-exist.json")
        self.assertEqual(code, 2)
        self.assertIn("cannot read file", err)


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, name, data):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        return path

    def test_table_from_stdin(self):
        code, out, _ = cli(stdin=json.dumps({"label": "before", "ratings": MIXED}))
        self.assertEqual(code, 0)
        self.assertIn("[before] Score 60/100 | coverage 100% | raw 60/100", out)
        self.assertIn("Controls and icon usage", out)

    def test_json_output(self):
        path = self.write("a.json", {"ratings": {"accessibility": "unknown", "task_completion": 2}})
        code, out, _ = cli("--json", path)
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual((data["coverage"], data["raw_points"], data["score"]), (20, 10.0, 50.0))

    def test_before_after_delta(self):
        after = dict(MIXED, accessibility=4, consistency=3)  # +10 and +5 points
        b = self.write("before.json", {"label": "before", "ratings": MIXED})
        a = self.write("after.json", {"label": "after", "ratings": after})
        code, out, _ = cli("--json", b, a)
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["delta"], {"score": 15.0, "raw_points": 15.0, "coverage": 0})
        self.assertTrue(data["like_for_like"])
        rows = {r["key"]: r for r in data["categories"]}
        self.assertEqual(rows["accessibility"]["rating_delta"], 2)
        self.assertEqual(rows["accessibility"]["points_delta"], 10.0)
        code, out, _ = cli(b, a)
        self.assertIn("Delta:  score +15 | coverage +0 pts | raw +15", out)

    def test_delta_with_changed_coverage_warns(self):
        b = self.write("b.json", {"ratings": dict(MIXED, accessibility="unknown")})
        a = self.write("a.json", {"ratings": MIXED})
        code, out, _ = cli("--json", b, a)
        data = json.loads(out)
        self.assertEqual(data["delta"]["coverage"], 20)
        self.assertFalse(data["like_for_like"])
        self.assertIsNone(data["categories"][1]["points_delta"])
        _, out, _ = cli(b, a)
        self.assertIn("not like-for-like", out)

    def test_too_many_files(self):
        p = self.write("x.json", {"ratings": {}})
        code, _, _ = cli(p, p, p)
        self.assertEqual(code, 2)

    def test_help_subprocess(self):
        proc = subprocess.run([sys.executable, str(HERE / "score_ui.py"), "--help"],
                              capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("--json", proc.stdout)


if __name__ == "__main__":
    unittest.main()
