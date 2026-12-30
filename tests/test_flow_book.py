"""Any flow can be written down: what is wrong is said in words, and what is right runs to its end, whatever its shape."""

from __future__ import annotations

import copy
import json
import os
import random
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import flow_book, flows  # noqa: E402

TEAM = {"planner", "researcher", "implementer", "tester"}
SEED = int(os.environ.get("FLOW_SEED") or 5)
MANY = int(os.environ.get("FLOW_MANY") or 400)


def step(name: str, **more: object) -> dict:
    return {"name": name, "agent": "planner", "does": f"Do {name}.", **more}


def wrong(data: object, **more: object) -> str:
    try:
        flow_book.check(data, TEAM, **more)
    except flow_book.FlowError as exc:
        return str(exc)
    raise AssertionError("nothing was wrong")


class WritingTests(unittest.TestCase):
    def test_what_is_written_comes_back(self) -> None:
        for data in (flow_book.EXAMPLE, *(flow_book.write(flow) for flow in flows.READY)):
            flow = flow_book.check(data, TEAM)
            self.assertEqual(flow_book.check(json.loads(flow_book.text(flow)), TEAM), flow)
        self.assertEqual(flow["agents"], flows.AGENTS)
        self.assertEqual(json.loads(json.dumps(flow_book.write(flow_book.check(flow_book.EXAMPLE, TEAM)))), flow_book.EXAMPLE)

    def test_the_shortest_flow(self) -> None:
        flow = flow_book.check({"name": "Look", "steps": [step("Look")]}, TEAM)
        self.assertEqual([(one["name"], one["agent"]) for one in flows.flat(flow)], [("Look", "planner"), ("Sum up", "master")])
        # A step can already be called that.
        flow = flow_book.check({"name": "Look", "steps": [step("Sum up")]}, TEAM)
        self.assertEqual([(one["name"], one["id"]) for one in flows.flat(flow)], [("Sum up", "sum-up"), ("Sum up 2", "sum-up-2")])

    def test_names_in_other_letters(self) -> None:
        flow = flow_book.check({"name": "Почта", "steps": [step("Собрать", list="письмо"), {"each": "письмо", "steps": [step("Ответить")]}]}, TEAM)
        for one in flows.flat(flow):
            self.assertRegex(one["id"], r"^[a-z0-9-]+$")
        self.assertEqual(flow_book.save(book := {}, flow)["id"], "step")
        self.assertEqual(list(book), ["step"])

    def test_reading_a_reply(self) -> None:
        self.assertEqual(flow_book.read('```json\n{"name": "A }"}\n```\nDone.'), {"name": "A }"})
        self.assertEqual(flow_book.read('{"does": "one\ntwo"}'), {"does": "one\ntwo"})  # a real line break in a text
        for text, says in (("", "no JSON"), ("nothing", "no JSON"), ('{"name": "x",\n "steps": [}', "line 2"), ('{"name": ', "not valid")):
            with self.assertRaisesRegex(flow_book.FlowError, says):
                flow_book.read(text)

    def test_everything_that_is_wrong_is_said_at_once(self) -> None:
        said = wrong({"name": "", "loops": 1, "steps": [step("A", agent="nobody"), step("B", back="Z"), step("C", wait="yes"), "D"]})
        self.assertEqual(len(said.splitlines()), 5, said)
        for part in ('I don\'t know "loops"', '"name" is missing', 'no agent "nobody"', '"wait" has to be true or false', "has to be an object"):
            self.assertIn(part, said)

    def test_what_is_wrong(self) -> None:
        each = lambda *steps, **more: {"each": "ticket", "steps": list(steps), **more}  # noqa: E731
        cases = [
            ([], "at least one step"), ("A", "at least one step"),
            ([step("A"), step("a")], 'Two steps are called "a"'),
            ([{**step("A"), "does": " "}], '"does" has to be a text'),
            ([{**step("A"), "model": "x"}], 'don\'t know "model"'),
            ([step("A", back="A")], "isn't one"), ([step("A", back="B"), step("B")], "isn't one"),
            ([step("A"), step("B", back="A", rounds=-1)], "whole number"), ([step("A"), step("B", back="A", rounds=True)], "whole number"), ([step("A", rounds=2)], 'together with "back"'),
            ([step("A", choices=["x"])], "at least two"), ([step("A", choices=["x", "X"])], "twice"), ([step("A", choices=["x", "Go on"])], "already is a button"), ([step("A", choices=["x", "Skip this one"])], "already is a button"),
            ([step("A", choices=["x", "y" * 61])], "longer than 60"), ([step("A", choices=[1, 2])], "list of short texts"),
            ([step("A", choices=["x", "y"]), step("B", when=["z"])], 'can choose "z"'), ([step("A", when=["x"]), step("B", choices=["x", "y"])], 'can choose "x"'),
            ([step("A", choices=["x", "y"]), step("B", choices=["v", "w"]), step("C", when=["x", "v"])], "can choose"),
            ([each(step("A"))], 'has to have "list": "ticket"'), ([each(step("B")), step("A", list="ticket")], 'has to have "list": "ticket"'),
            ([step("A", list="ticket"), each()], "at least one step"), ([step("A", list="ticket"), each(each(step("B")))], "inside of another one"),
            ([step("A", list="ticket"), each(step("B", list="file"))], "inside of a repeated part"),
            ([step("A", list="ticket"), each(step("B", back="A"))], "outside of it"), ([step("A", list="ticket"), each(step("B")), step("C", back="B")], "is in one"),
            ([step("A", list="ticket"), each(step("B", choices=["x", "y"])), step("C", when=["x"])], "can choose"),
            ([step("A", list="ticket"), each(step("B", choices=["x", "y"]), when=["x"])], "can choose"),
            ([step("A", list="ticket", choices=["x", "y"])], "only one of list and choices"), ([step("A"), step("B", list="ticket", back="A")], "only one of list and back"),
            ([step("A", agent="master"), step("B")], "only the last step"), ([step("A", agent="master")], "at least one step for another agent"),
            ([step("A"), step("B", agent="master", wait=True)], "master only sums up"), ([step("A", list="ticket"), each(step("B", agent="master"))], "only the last step"),
        ]
        for steps, says in cases:
            self.assertIn(says, wrong({"name": "x", "steps": steps}), steps)
        for agents, says in (
            ([], "has to be an object"), ({"Sorter": {"role": "x", "instructions": "x"}}, "small letters"), ({"master": {"role": "x", "instructions": "x"}}, "small letters"),
            ({"sorter": {"role": "x"}}, '"instructions" is missing'), ({"sorter": "sorts"}, "needs a role"), ({"sorter": {"role": "Orchestrator", "instructions": "x"}}, "one master"),
            ({"sorter": {"role": "x", "instructions": "x"}, "idle": {"role": "x", "instructions": "x"}}, "does no step"),
        ):
            self.assertIn(says, wrong({"name": "x", "agents": agents, "steps": [step("A", agent="sorter")]}), agents)
        self.assertIn("removed one", wrong({"name": "x", "agents": {"sorter": {"role": "x", "instructions": "x"}}, "steps": [step("A", agent="sorter")]}, gone={"sorter"}))
        for data in ([], "x", None, 3):
            self.assertIn("one JSON object", wrong(data))

    def test_nonsense_is_never_an_error_of_ours(self) -> None:
        dice = random.Random(SEED)
        odd = [None, "", " ", 0, -1, 2, True, [], {}, [None], [[]], {"a": 1}, "ticket", "Draft", ["for later"], "x" * 300]
        for _ in range(MANY):
            data = copy.deepcopy(flow_book.EXAMPLE)
            for _ in range(dice.randint(1, 3)):
                place = data
                while True:
                    key = dice.choice(list(place) if isinstance(place, dict) else range(len(place)))
                    if isinstance(place[key], (dict, list)) and place[key] and dice.random() < 0.8:
                        place = place[key]
                        continue
                    if isinstance(place, dict) and dice.random() < 0.3:
                        del place[key]
                    else:
                        place[key] = dice.choice(odd)
                    break
                if not data:
                    break
            try:
                flow = flow_book.check(data, TEAM)
            except flow_book.FlowError as exc:
                self.assertTrue(str(exc))
                continue
            self.assertEqual(flow_book.check(flow_book.write(flow), TEAM), flow)


class BookTests(unittest.TestCase):
    def flow(self, name: str = "Mail", *names: str) -> dict:
        return flow_book.check({"name": name, "steps": [step(one) for one in names or ("Read",)]}, TEAM)

    def test_keeping_them(self) -> None:
        book: dict = {}
        self.assertEqual([one["id"] for one in flow_book.all_flows(book)], ["build"])
        flow = flow_book.save(book, self.flow())
        self.assertEqual((flow["id"], flow["version"]), ("mail", 1))
        self.assertEqual([one["id"] for one in flow_book.all_flows(book)], ["mail", "build"])
        with self.assertRaisesRegex(flow_book.FlowError, "already is a flow"):
            flow_book.save(book, self.flow("mail"))
        flow = flow_book.save(book, self.flow("Mail", "Read", "Sort"), "mail")
        self.assertEqual((flow["version"], len(flow["steps"])), (2, 3))
        with self.assertRaisesRegex(flow_book.FlowError, "changed again"):
            flow_book.undo(book, "mail", 1)
        self.assertTrue(flow_book.can_undo(book, "mail"))
        flow = flow_book.undo(book, "mail", 2)
        self.assertEqual((flow["version"], len(flow["steps"])), (3, 2))
        self.assertFalse(flow_book.can_undo(book, "mail"))
        self.assertEqual(flow_book.rename(book, "mail", " My  mail ")["name"], "My mail")
        for name in ("", "x" * 61, "build a Feature"):
            with self.assertRaises(flow_book.FlowError):
                flow_book.rename(book, "mail", name)
        copy1, copy2 = flow_book.copied(book, "mail"), flow_book.copied(book, "mail")
        self.assertEqual([(copy1["id"], copy1["name"]), (copy2["id"], copy2["name"])], [("my-mail-2", "My mail (2)"), ("my-mail-3", "My mail (3)")])
        flow_book.remove(book, "mail")
        self.assertIsNone(flow_book.find(book, "mail"))
        self.assertEqual(flow_book.removed(book), [{"id": "mail", "name": "My mail"}])
        flow_book.save(book, self.flow("My mail"))
        with self.assertRaisesRegex(flow_book.FlowError, "Rename that one"):
            flow_book.restore(book, "mail")
        flow_book.rename(book, next(key for key, one in book.items() if one["flow"]["name"] == "My mail" and not one.get("removed")), "Other")
        self.assertEqual(flow_book.restore(book, "mail")["name"], "My mail")
        for what in (flow_book.undo, flow_book.remove, flow_book.restore, flow_book.copied):
            with self.assertRaisesRegex(flow_book.FlowError, "no longer exists"):
                what(book, "nothing")
        self.assertEqual(json.loads(json.dumps(book)), book)

    def test_an_example_is_a_flow_like_any_other(self) -> None:
        book: dict = {}
        with self.assertRaisesRegex(flow_book.FlowError, "nothing to undo"):
            flow_book.undo(book, "build")
        flow = flow_book.save(book, {**self.flow("Build it my way"), "agents": flows.AGENTS}, "build")
        self.assertEqual((flow["name"], flow["version"]), ("Build it my way", 1))
        self.assertEqual([one["id"] for one in flow_book.all_flows(book)], ["build"])
        self.assertEqual(flow_book.undo(book, "build", 1)["steps"], flows.READY[0]["steps"])
        flow_book.remove(book, "build")
        self.assertEqual(flow_book.all_flows(book), [])
        self.assertEqual(flow_book.restore(book, "build")["name"], "Build a feature")
        self.assertEqual(flows.READY[0]["name"], "Build a feature")

    def test_undoing_a_new_one_takes_it_away(self) -> None:
        book: dict = {}
        flow = flow_book.save(book, self.flow())
        self.assertIsNone(flow_book.undo(book, flow["id"], 1))
        self.assertEqual([one["name"] for one in flow_book.removed(book)], ["Mail"])


class AnyShapeTests(unittest.TestCase):
    """Made-up flows with made-up results. Whatever happens, each needed step was done last in its order, and nothing else."""

    def made_up(self, dice: random.Random) -> dict:
        names, words = iter(f"S{n}" for n in range(1000)), iter(f"w{n}" for n in range(1000))

        def steps(many: int, choices: list[list[str]], lists: list[str] | None) -> list[dict]:
            out: list[dict] = []
            for _ in range(many):
                if lists and dice.random() < 0.4:
                    part = {"each": dice.choice(lists), "steps": steps(dice.randint(1, 4), list(choices), None)}
                    if choices and dice.random() < 0.3:
                        part["when"] = [dice.choice(dice.choice(choices))]
                    out.append(part)
                    continue
                one, earlier = step(next(names)), [other["name"] for other in out if "name" in other]
                what = dice.random()
                if choices and dice.random() < 0.4:
                    one["when"] = dice.sample(given := dice.choice(choices), dice.randint(1, len(given) - 1))
                if what < 0.25 and earlier:
                    one.update(back=dice.choice(earlier), rounds=dice.randint(0, 3))
                elif what < 0.5:
                    one["choices"] = [next(words) for _ in range(dice.randint(2, 3))]
                    choices.append(one["choices"])
                elif what < 0.7 and lists is not None:
                    one["list"] = dice.choice(["ticket", "city"])
                    lists.append(one["list"])
                if dice.random() < 0.2:
                    one["wait"] = True
                out.append(one)
            return out

        return {"id": "made-up", **flow_book.check({"name": "Made up", "steps": steps(dice.randint(1, 7), [], [])}, TEAM)}

    def test_made_up_flows(self) -> None:
        seen = {"back": 0, "off": 0, "items": 0, "again": 0}
        for number in range(MANY):
            with self.subTest(seed=SEED, number=number):
                self.one(random.Random(f"{SEED}-{number}"), seen)
        self.assertTrue(all(seen.values()), seen)

    def one(self, dice: random.Random, seen: dict[str, int]) -> None:
        flow = self.made_up(dice)
        run, done = flows.begin(flow, 1, "Go"), []  # done: (item, step, what it said)
        given: dict[str, int] = {}
        for _ in range(3000):
            if not flows.running({"flow": run}):
                break
            one, item = flows.step_of(run), run["item"] + 1 if flows.this_item(run) else 0
            self.assertIn(one["name"], flows.label(run))
            self.assertTrue(flows.task(run, "nowhere"))
            flows.shown(run, True)
            json.dumps(run)
            if dice.random() < 0.05:
                text = "Nothing that helps."
            elif one.get("list"):
                text = "\n".join(f"ITEM: T{n}" for n in range(dice.randint(0, 3))) or "ITEM: none"
            elif one.get("choices"):
                text = f"CHOICE: {dice.choice(one['choices'])}"
            elif one.get("back"):
                text = dice.choice(["STATUS: passed"] * 4 + ["STATUS: fix_requested", "STATUS: blocked"])
            else:
                text = "Done."
            made, pressed = flows.judge(run, text), ""
            self.assertIsNone(made.get("why") and run["again"] or None)
            if made["go"] == "ask":
                job = {"decide": made["kind"], "options": made["options"], "gives": made.get("gives")}
                made = flows.decided(run, job, pressed := dice.choice([*made["options"], "Do it better"]))
            elif dice.random() < 0.03:
                made = {"go": dice.choice(["skip", "skip item"] if item else ["skip"])}
            run["results"].append({"step": one["id"], "item": item, "file": f"{len(run['results'])}.md"})
            seen["back"] += made["go"] == "back"
            seen["again"] += made["go"] == "again"
            before, run = run, flows.move(run, made)
            if made["go"] in {"next", "skip", "skip item"}:
                done.append((item, one["id"], {**made, "fine": not one.get("back") or made["go"] != "next" or "passed" in text or pressed in {flows.ACCEPT, flows.PASSED}}))
                if one.get("list"):
                    given[one["id"]] = len(made.get("items") or [])
            else:
                self.assertEqual(before["results"], run["results"])
        self.assertFalse(flows.running({"flow": run}), "it never ends")
        self.look_back(flow, run, done, given, seen)
        self.assertIn("reached its last step", flows.summary(run, "nowhere"))

    def look_back(self, flow: dict, run: dict, done: list, given: dict[str, int], seen: dict[str, int]) -> None:
        """What was done last is, in this order, exactly what the last choices ask for. This counts it in another way than flows.py does."""
        place = {one["id"]: n for n, one in enumerate(flows.flat(flow))}
        last: list[tuple[int, str, dict]] = []
        for item, name, made in done:
            # A step that is done again takes back everything from there on, for its own thing of the list.
            part = next(one for one in flows.flat(flow) if one["id"] == name).get("part")
            keep = lambda other: place[other[1]] < place[name] or (part and self.part(flow, other[1]) == part and other[0] != item and other[0] < item)  # noqa: E731
            last = [other for other in last if keep(other)]
            last.append((item, name, made))
        expected: list[tuple[int, str]] = []
        choice: dict[tuple[int, str], str] = {(item, name): made.get("choice") or "" for item, name, made in last}
        skipped = {(item, name) for item, name, made in last if made["go"] == "skip item"}
        left = {(item, name) for item, name, made in last if made["go"] == "skip"}

        def wanted(one: dict, item: int, before: list[dict]) -> bool:
            if not one.get("when"):
                return True
            by = next(other for other in reversed(before) if set(one["when"]) <= set(other.get("choices") or []))
            return choice.get((item if by.get("part") else 0, by["id"]), "") in one["when"]

        outer: list[dict] = []
        many: dict[str, int] = {}
        for one in flow["steps"]:
            if not one.get("each"):
                if one["agent"] != "master" and wanted(one, 0, outer):
                    expected.append((0, one["id"]))
                    if one.get("list"):
                        many[one["list"]] = given[one["id"]]
                elif one.get("list"):
                    many[one["list"]] = 0
                    seen["off"] += 1
                outer.append(one)
                continue
            if not wanted(one, 0, outer):
                seen["off"] += 1
                continue
            for item in range(1, many.get(one["each"], 0) + 1):
                seen["items"] += 1
                inner = [{**other, "part": one["id"]} for other in one["steps"]]
                for n, other in enumerate(inner):
                    if not wanted(other, item, [*outer, *inner[:n]]):
                        continue
                    expected.append((item, other["id"]))
                    if (item, other["id"]) in skipped or ((item, other["id"]) in left and any(later.get("back") == other["id"] for later in inner)):
                        break
        self.assertEqual([(item, name) for item, name, _ in last], expected, (json.dumps(flow_book.write(flow)), [(item, name, made["go"], made.get("choice")) for item, name, made in done]))
        # Nothing that wasn't right counts as passed, unless it was accepted or left out.
        self.assertEqual([name for _, name, made in last if not made["fine"]], [])

    def walk(self, flow: dict, said: list[tuple[str, str]]) -> dict:
        run = flows.begin({"id": "x", **flow_book.check(flow, TEAM)}, 1, "Go")
        for name, text in said:
            self.assertEqual(flows.step_of(run)["name"], name)
            run["results"].append({"step": run["at"], "item": run["item"] + 1 if flows.this_item(run) else 0, "file": "x"})
            made = flows.judge(run, text)
            self.assertIn(made["go"], {"next", "back"})
            run = flows.move(run, made)
        return run

    def test_going_back_forgets_what_was_decided_after_it(self) -> None:
        flow = {"name": "x", "steps": [step("A", choices=["a1", "a2"]), step("B", choices=["b1", "b2"], when=["a1"]), step("C", when=["b1"]), step("D", back="A")]}
        run = self.walk(flow, [("A", "CHOICE: a1"), ("B", "CHOICE: b1"), ("C", "x"), ("D", "STATUS: fix_requested"), ("A", "CHOICE: a2")])
        self.assertEqual(flows.step_of(run)["name"], "D")
        self.assertEqual(flows.shown(run, True)["off"], ["b", "c"])
        run = self.walk(flow, [("A", "CHOICE: a1"), ("B", "CHOICE: b2")])
        self.assertEqual((flows.step_of(run)["name"], flows.shown(run, True)["off"]), ("D", ["c"]))

    def test_a_list_that_is_gone_through_again_begins_anew(self) -> None:
        flow = {"name": "x", "steps": [step("L", list="city"), step("B"), {"each": "city", "steps": [step("P"), step("Q", back="P", rounds=2)]}, step("C", back="B")]}
        said = [("L", "ITEM: Rome"), ("B", "x"), ("P", "x"), ("Q", "STATUS: fix_requested"), ("P", "x"), ("Q", "STATUS: passed")]
        run = self.walk(flow, [*said, ("C", "STATUS: fix_requested"), ("B", "x")])
        self.assertEqual(run["lists"]["each-city"], [flows.new_item("Rome", "")])
        # It says so from the moment it is sent back, not only once the list is reached.
        self.assertEqual(flows.shown(self.walk(flow, [*said, ("C", "STATUS: fix_requested")]), True)["steps"][2]["items"][0]["state"], "open")
        self.assertEqual(self.walk({**flow, "steps": [*flow["steps"][:3], step("C", back="L")]}, [*said, ("C", "STATUS: fix_requested")])["lists"], {"each-city": []})
        run = self.walk(flow, said)
        self.assertEqual((flows.step_of(run)["name"], run["lists"]["each-city"][0]["state"], run["lists"]["each-city"][0]["rounds"]), ("C", "done", {"p": 1}))
        self.assertIn("What came out for each city:\n1. Rome: done", flows.task(run, "nowhere"))
        self.assertIn("The result of the step before, B", flows.task(run, "nowhere"))

    def test_an_empty_list(self) -> None:
        flow = {"name": "x", "steps": [step("L", list="city"), {"each": "city", "steps": [step("P")]}, step("C")]}
        run = self.walk(flow, [("L", "Nothing there.\nITEM: none"), ("C", "x")])
        self.assertEqual(run["at"], "sum-up")
        self.assertIn("There were no cities.", flows.summary(run, "nowhere"))

    @staticmethod
    def part(flow: dict, name: str) -> str | None:
        return next(one for one in flows.flat(flow) if one["id"] == name).get("part")


if __name__ == "__main__":
    unittest.main()
