"""Flows: saved ways of working. Which agent does what, in which order, and where work goes back.

This module only decides. It starts no agents and saves nothing: agents.py does that, with the same jobs as for any
other request, so that stopping, questions, restarts and signed-out providers work the same way in a flow.
How flows are written, checked and kept is in flow_book.py.

A flow is {id, name, steps}, with project: it works on a project's files. A step is one of
- {id, name, agent, does}, with wait: it needs the user's OK before the flow goes on, when: it is only done if an earlier
  step chose one of these, browser: False to keep the browser from it, and at most one of
  list: its result is a list of such things,
  back: the earlier step it can send work back to, with rounds: after so many times the user decides, 0 for never,
  choices: it decides between these.
- {id, each, steps}: its steps are repeated for each thing of the last list of that kind. It can have when too.
The last step belongs to the master, which sums up.

A run is a copy of the flow with where it is: at (a step's id, or nothing once it has ended), item (which thing of the
list), lists (the things for each repeated part), by (who does which step), goal, ending (what else the master is told with
its last step), n (the number of the event it began with), done (it reached its end) and results, each with the file it is
in. What belongs to one thing of a list is kept there, and otherwise in the run: rounds (how often work went back to a
step), choices, left (steps that were left out), accepted (steps whose findings the user accepted), before (the project's
files when a step began that others check) and files (what each step changed, for a project without git). A flow that is
changed meanwhile doesn't change its runs.
"""

from __future__ import annotations

import copy
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

MASTER = "master"
PASTED = 6000  # characters of an earlier result that are given to the next agent. All of it is in a file.
GIT_SECONDS = 30
VERDICT_RE = re.compile(r"(?im)^[\s*_`>#-]*STATUS[*_`]*[ \t]*:[*_`]*[ \t]*[*_`]*(passed|fix[_ ]requested|blocked)\b")
ITEM_RE = re.compile(r"(?m)^[\s*_`>-]*ITEM[*_`]*:[*_`]*[ \t]*(.+?)[ \t]*$")
CHOICE_RE = re.compile(r"(?m)^[\s*_`>#-]*CHOICE[*_`]*[ \t]*:[*_`]*[ \t]*(.+?)[ \t]*$")
STEER_RE = re.compile(r"(?m)^[\s*_`#>]*FLOW[*_`]*:?[*_`]*[ \t]*((?i:go on|again|skip item|skip|stop))\b[*_`]*[ \t]*[:.,-]?[ \t]*(.*)$")

GO_ON, TRY_AGAIN, ACCEPT, PASSED, SEND_BACK, AS_ONE, NONE = "Go on", "Try again", "Accept it as it is", "It passed", "Send it back", "Treat it all as one", "There are none"

# Agents the example needs that the default team doesn't have.
AGENTS = {
    "refiner": {
        "role": "prompt refiner",
        "instructions": (
            "You turn a rough idea into a clear request that other agents can work from. Look at the project first, so that you use its words and know what exists. "
            "Say what should be built and why, for whom, what belongs to it and what doesn't, and how to tell that it works. Keep everything the user said, and don't add wishes of your own. "
            "List what you assumed. Ask the user only what would change the result and what you can't find out yourself. Do not research, plan or write code."
        ),
    },
    "reviewer": {
        "role": "code reviewer",
        "instructions": (
            "You review code changes. Read the ticket, the spec and every changed line, and the code around it. Look for wrong behavior, missing cases, broken neighbors, security problems, "
            "missing tests, and rules of the project that were not followed. Report only what matters, each with its file and line, what goes wrong, and when. Matters of taste don't send work back. "
            "Do not change any files."
        ),
    },
}

# An example to start from. The user can change, copy or delete it like any other flow.
READY = [
    {
        "id": "build",
        "name": "Build a feature",
        "about": "From a rough idea to tested code, ticket by ticket",
        "ask": "Describe your idea. It can be rough",
        "project": True,
        "agents": AGENTS,
        "steps": [
            {
                "id": "refine", "name": "Refine", "agent": "refiner", "wait": True, "browser": False,
                "does": "Turn the user's rough idea into a clear, complete request that the next agents can work from. Your whole reply is that request: no introduction, and no questions at the end.",
            },
            {"id": "research", "name": "Research", "agent": "researcher", "does": "Find out what is needed to build this well: what the project already has, the options, the limits and the risks. Recommend one way."},
            {
                "id": "spec", "name": "Write the spec", "agent": "planner", "wait": True, "browser": False,
                "does": "Write the spec: what is built, how it behaves, also in the unusual cases, and how it fits into the code. Save it as a file with your notes, and reply with the spec itself. Do not split it into tickets yet.",
            },
            {
                "id": "tickets", "name": "Split into tickets", "agent": "planner", "list": "ticket", "browser": False,
                "does": "Split the spec into small tickets, in the order they are built. Each can be coded, reviewed and tested on its own, and leaves the project working. Write each one down with its goal, scope, files, acceptance criteria and tests.",
            },
            {
                "id": "each-ticket", "each": "ticket",
                "steps": [
                    {"id": "code", "name": "Code", "agent": "implementer", "does": "Build this ticket, and nothing of the others. Run its tests."},
                    {"id": "review", "name": "Review", "agent": "reviewer", "back": "code", "rounds": 3, "browser": False, "does": "Review what was changed for this ticket."},
                    {"id": "test", "name": "Test", "agent": "tester", "back": "code", "rounds": 3, "does": "Test this ticket the way a user would, against its acceptance criteria, and check that what it touches still works."},
                ],
            },
            {"id": "sum", "name": "Sum up", "agent": MASTER, "does": "Tell the user what was built and what is left."},
        ],
    }
]


def flat(flow: dict[str, Any]) -> list[dict[str, Any]]:
    """Every step in order. Those that are repeated name their part in "part"."""
    out = []
    for step in flow["steps"]:
        out += [{**inner, "part": step["id"]} for inner in step["steps"]] if step.get("each") else [step]
    return out


def agents_of(flow: dict[str, Any]) -> list[str]:
    return list(dict.fromkeys(step["agent"] for step in flat(flow) if step["agent"] != MASTER))


def step_of(run: dict[str, Any], step_id: str = "") -> dict[str, Any]:
    return next(step for step in flat(run) if step["id"] == (step_id or run["at"]))


def part_of(run: dict[str, Any], step: dict[str, Any]) -> dict[str, Any] | None:
    return next((item for item in run["steps"] if item["id"] == step.get("part")), None)


def parts_for(flow: dict[str, Any], step_id: str) -> list[str]:
    """The repeated parts that go through this step's list: those after it, up to the next list of the same kind."""
    last: dict[str, str] = {}
    out = []
    for step in flow["steps"]:
        if step.get("list"):
            last[step["list"]] = step["id"]
        elif step.get("each") and last.get(step["each"]) == step_id:
            out.append(step["id"])
    return out


def begin(flow: dict[str, Any], n: int, goal: str, ending: str = "") -> dict[str, Any]:
    """ending: what the master is told with its last step, besides the usual."""
    kept = {key: copy.deepcopy(flow[key]) for key in ("id", "name", "project", "steps") if key in flow}
    return {
        **kept, "at": flat(flow)[0]["id"], "item": 0, "lists": {}, "by": {}, "n": n, "goal": goal, "results": [], "again": 0, "remark": "", "returned": "", "held": None,
        "ending": ending, **blank_notes(),
    }


def blank_notes() -> dict[str, Any]:
    """What is kept for each thing of a list, and once for everything outside of lists."""
    return {"rounds": {}, "choices": {}, "left": [], "accepted": [], "before": {}, "files": {}}


def running(loop: dict[str, Any] | None) -> bool:
    """Whether the flow still decides what comes next. The master's last step is an ordinary turn of the master."""
    run = (loop or {}).get("flow")
    return bool(run and run["at"] and step_of(run)["agent"] != MASTER)


def this_item(run: dict[str, Any]) -> dict[str, Any] | None:
    items = run["lists"].get(step_of(run).get("part") or "")
    return items[run["item"]] if items else None


def notes(run: dict[str, Any]) -> dict[str, Any]:
    """Where what happens at this step is kept: in its thing of the list, or in the run."""
    return this_item(run) or run


def new_item(title: str, about: str) -> dict[str, Any]:
    return {"title": title[:200], "about": about, "state": "open", **blank_notes()}


# --- what a result means -------------------------------------------------------


def items_in(text: str) -> list[dict[str, Any]] | None:
    """The list in a result. It can be empty, if the agent says so. Nothing if there is no list."""
    out, found = [], ITEM_RE.findall(text or "")
    for line in found:
        title, _, about = line.partition(" | ")
        title = title.strip(" *_`<>")
        if title and title.lower() not in {"title", "short title", "a short title"}:
            out.append(new_item(title, about.strip(" *_`")))
    if len(out) == 1 and out[0]["title"].lower().rstrip(".") in {"none", "nothing"}:
        return []
    return out or None


def verdict(text: str) -> str:
    found = VERDICT_RE.findall(text or "")
    return found[-1].lower().replace(" ", "_") if found else ""


def choice_in(text: str, choices: list[str]) -> str:
    found = CHOICE_RE.findall(text or "")
    said = found[-1].strip(" *_`<>\".").casefold() if found else ""
    return next((choice for choice in choices if choice.casefold() == said), "")


def judge(run: dict[str, Any], result: str) -> dict[str, Any]:
    """What follows from an agent's result: {go: next, back, again or ask}. An unclear one never counts as passed."""
    step, name = step_of(run), step_of(run)["name"]
    skip = [f"Skip this {part_of(run, step)['each']}"] if step.get("part") else []
    gives: dict[str, Any] = {}
    if thing := step.get("list"):
        items = items_in(result)
        if items is None:
            if not run["again"]:
                return {"go": "again", "why": f"Your reply had no list. {list_rule(thing)} Reply with the list only."}
            return {"go": "ask", "kind": "list", "question": f"\"{name}\" gave no list of {many(thing)}, also when asked again. What now?", "options": [TRY_AGAIN, AS_ONE, NONE]}
        gives = {"items": items}
    if choices := step.get("choices"):
        choice = choice_in(result, choices)
        if not choice:
            if not run["again"]:
                return {"go": "again", "why": f"Your reply doesn't say what you chose. {choice_rule(choices)} Reply with your report and that line."}
            return {"go": "ask", "kind": "choice", "question": f"\"{name}\" doesn't say what it chose, also when asked again. What is it?", "options": [*choices, *skip]}
        gives = {"choice": choice}
    if step.get("back"):
        status, target = verdict(result), step_of(run, step["back"])
        if status == "fix_requested":
            most, did = step.get("rounds") or 0, notes(run)["rounds"].get(target["id"], 0)
            if most and did >= most:
                return {"go": "ask", "kind": "rounds", "question": f"\"{name}\" sent this back again, after {did} {'round' if did == 1 else 'rounds'}. What now?", "options": [TRY_AGAIN, ACCEPT, *skip]}
            return {"go": "back"}
        if status == "blocked":
            return {"go": "ask", "kind": "blocked", "question": f"\"{name}\" can't go on. What now?", "options": [TRY_AGAIN, ACCEPT, *skip]}
        if not status:
            if not run["again"]:
                return {"go": "again", "why": f"Your reply doesn't say whether it passed. {verdict_rule(target['name'])} Reply with your report and that line."}
            return {"go": "ask", "kind": "unclear", "question": f"\"{name}\" doesn't say whether it passed, also when asked again. What do you think?", "options": [PASSED, SEND_BACK, *skip]}
    if step.get("wait"):
        chose = f" It chose \"{gives['choice']}\"." if gives.get("choice") else ""
        others = [choice for choice in step.get("choices") or [] if choice != gives["choice"]]
        return {"go": "ask", "kind": "ok", "question": f"The step \"{name}\" is done.{chose} Go on with this, or write what to change?", "options": [GO_ON, *others], "gives": gives}
    return {"go": "next", **gives}


def as_planned(job: dict[str, Any]) -> dict[str, Any] | None:
    """What "go on" means for a step that waits for the user's decision. Nothing for one that isn't finished."""
    if job.get("made"):
        return job["made"]
    return {"ok": {"go": "next", **(job.get("gives") or {})}, "rounds": {"go": "back", "more": True}}.get(job.get("decide") or "")


def decided(run: dict[str, Any], job: dict[str, Any], text: str) -> dict[str, Any]:
    """What the user's answer to a question of the flow means. Anything that is not one of the options is a remark."""
    kind, said = job["decide"], text.strip().rstrip(".!").casefold()
    chosen = next((option for option in job["options"] if option.casefold() == said), "")
    if kind == "ok" and not chosen and said in {"ok", "okay", "yes", "go", "go on", "looks good"}:
        chosen = GO_ON
    if chosen and chosen in (step_of(run).get("choices") or []):
        return {"go": "next", "choice": chosen}
    if chosen.startswith("Skip this"):
        return {"go": "skip item"}
    if chosen in {GO_ON, PASSED}:
        return {"go": "next", **(job.get("gives") or {})}
    if chosen == ACCEPT:
        return {"go": "next", "accepted": True}
    if chosen == AS_ONE:
        return {"go": "next", "items": [new_item("All of it", "Everything in the results so far")]}
    if chosen == NONE:
        return {"go": "next", "items": []}
    if chosen == SEND_BACK:
        return {"go": "back"}
    if kind == "rounds":
        return {"go": "back", "more": True, "remark": "" if chosen else text}
    return {"go": "again", "remark": "" if chosen else text}


# --- where it goes ----------------------------------------------------------------


def move(run: dict[str, Any], made: dict[str, Any]) -> dict[str, Any]:
    """The run after a step, for what judge or decided said about it. The caller saves it together with the next job."""
    run = {**copy.deepcopy(run), "held": None}
    step, kept, go = step_of(run), notes(run), made["go"]
    if go == "begin":
        return run
    if go == "again" and made.get("why"):
        run["again"] += 1
        return run
    # What the user adds is meant for the next one to work.
    run["remark"] = made.get("remark") or ""
    run["again"] = 0
    if go == "again":
        return run
    run["returned"] = ""
    if go == "back":
        go_back(run, step, kept, bool(made.get("more")))
        return run
    if step.get("list"):
        for part in parts_for(run, step["id"]):
            run["lists"][part] = copy.deepcopy(made.get("items") or [])
    if step.get("choices"):
        # Without a choice, none of the steps that depend on it is done.
        kept["choices"][step["id"]] = made.get("choice") or ""
    if made.get("accepted"):
        kept["accepted"].append(step["name"])
    if go == "skip":
        kept["left"].append(step["name"])
    # Without the step that others check, there is nothing to check.
    over = go == "skip item" or (go == "skip" and any(one.get("back") == step["id"] for one in flat(run) if step.get("part") and one.get("part") == step["part"]))
    go_on(run, step, over)
    return run


def go_back(run: dict[str, Any], step: dict[str, Any], kept: dict[str, Any], more: bool) -> None:
    order = flat(run)
    target = step["back"]
    begin = next(n for n, one in enumerate(order) if one["id"] == target)
    # From there on, everything happens again.
    again = {one["id"]: one["name"] for one in order[begin:]}
    kept["rounds"] = {key: n for key, n in kept["rounds"].items() if key not in again or key == target}
    kept["rounds"][target] = 1 if more else kept["rounds"].get(target, 0) + 1
    kept["choices"] = {key: choice for key, choice in kept["choices"].items() if key not in again}
    for key in ("left", "accepted"):
        kept[key] = [name for name in kept[key] if name not in again.values()]
    # Those who check it see everything that was changed since it began for the first time.
    kept["before"] = {key: trees for key, trees in kept["before"].items() if key not in again or key == target}
    # So do the repeated parts from there on, and a list that is made again isn't known yet.
    for part in run["steps"]:
        if part.get("each") and part["steps"][0]["id"] in again and not step.get("part"):
            given = next((one["id"] for one in run["steps"] if one.get("list") and part["id"] in parts_for(run, one["id"])), "")
            run["lists"][part["id"]] = [] if given in again else [new_item(item["title"], item["about"]) for item in run["lists"].get(part["id"]) or []]
    # The step itself can be one that wasn't needed. Then it goes to what was done instead of it.
    find(run, begin, step.get("part") or "")
    run["returned"] = step["id"]


def go_on(run: dict[str, Any], step: dict[str, Any], over: bool) -> None:
    """To the next step that is needed. over: the rest of this thing of the list is left out."""
    order, part = flat(run), step.get("part") or ""
    if over:
        run["lists"][part][run["item"]]["state"] = "skipped"
        find(run, max(n for n, one in enumerate(order) if one.get("part") == part) + 1, part)
    else:
        find(run, next(n for n, one in enumerate(order) if one["id"] == step["id"]) + 1, part)


def find(run: dict[str, Any], at: int, part: str) -> None:
    """Set the run to the first step from there on that is needed. part: the repeated part it is in."""
    order = flat(run)
    while at < len(order):
        one = order[at]
        if part and one.get("part") != part:
            # That was all for this thing. The next one starts without the memory of it.
            if next_item(run, part):
                at = next(n for n, other in enumerate(order) if other.get("part") == part)
                continue
            part = ""
        if one.get("part") and not part:
            if not enter(run, one["part"]):
                at = max(n for n, other in enumerate(order) if other.get("part") == one["part"]) + 1
                continue
            part = one["part"]
        if needed(run, one, part):
            run["at"] = one["id"]
            return
        at += 1
    run["at"] = ""


def enter(run: dict[str, Any], part: str) -> bool:
    """Begin a repeated part. False if there is nothing to repeat it for."""
    items = run["lists"].get(part) or []
    if not items or not needed(run, next(step for step in run["steps"] if step["id"] == part), ""):
        run["lists"][part] = [{**item, "state": "skipped"} for item in items]
        return False
    # Something before it can have been done again, and then all of this is too.
    run["lists"][part] = [new_item(item["title"], item["about"]) for item in items]
    run["item"] = 0
    forget_agents(run, part)
    return True


def next_item(run: dict[str, Any], part: str) -> bool:
    items = run["lists"][part]
    if items[run["item"]]["state"] == "open":
        items[run["item"]]["state"] = "done"
    forget_agents(run, part)
    if run["item"] + 1 >= len(items):
        return False
    run["item"] += 1
    return True


def forget_agents(run: dict[str, Any], part: str) -> None:
    inner = {step["id"] for step in flat(run) if step.get("part") == part}
    run["by"] = {step: name for step, name in run["by"].items() if step not in inner}


def decider(flow: dict[str, Any], step: dict[str, Any]) -> dict[str, Any] | None:
    """The step whose choice this one depends on: the last before it that can choose this."""
    order = flat(flow)
    end = next(n for n, one in enumerate(order) if one["id"] == step["id"] or one.get("part") == step["id"])
    before = [one for one in order[:end] if not one.get("part") or one["part"] == step.get("part")]
    return next((one for one in reversed(before) if set(step["when"]) <= set(one.get("choices") or [])), None)


def needed(run: dict[str, Any], step: dict[str, Any], part: str) -> bool:
    if not step.get("when"):
        return True
    one = decider(run, step)
    kept = run["lists"][part][run["item"]] if one and one.get("part") else run
    return bool(one) and kept["choices"].get(one["id"]) in step["when"]


def fresh(run: dict[str, Any]) -> bool:
    """Whether the step begins without the memory of earlier ones. For one thing of a list, its agents remember it."""
    step = step_of(run)
    return bool(step.get("part")) and step["id"] not in run["by"]


# --- what the agents are told -----------------------------------------------------


def many(thing: str) -> str:
    """More than one of them, for lists the user made up, such as email, box or city."""
    if re.search(r"[^aeiou]y$", thing):
        return thing[:-1] + "ies"
    return thing + ("es" if re.search(r"(s|x|z|ch|sh)$", thing) else "s")


def list_rule(thing: str) -> str:
    return (
        f"End your reply with one line for each {thing}, in order, written as ITEM: a short title | the file it is written in, or one sentence about it. "
        f"If there are no {many(thing)}, end it with ITEM: none."
    )


def choice_rule(choices: list[str]) -> str:
    return f"End your reply with a line of its own: CHOICE: and exactly one of these: {', '.join(choices)}."


def verdict_rule(back: str) -> str:
    return f"End your reply with a line of its own: STATUS: passed, or STATUS: fix_requested if {back} has to do it again, with what is wrong above it, or STATUS: blocked if you could not check it."


def text_of(folder: str, one: dict[str, Any]) -> str:
    try:
        return (Path(folder) / one["file"]).read_text(encoding="utf-8")
    except OSError:
        return ""


def cut(text: str, folder: str = "", most: int = PASTED) -> str:
    text = (text or "").strip()
    return text if len(text) <= most else f"{text[:most].rstrip()}\n[… the rest is in the file{f' in {folder}' if folder else ''}]"


def count(run: dict[str, Any]) -> str:
    """Such as "ticket 2 of 3" for a step that is repeated."""
    step = step_of(run)
    return f"{part_of(run, step)['each']} {run['item'] + 1} of {len(run['lists'][step['part']])}"


def label(run: dict[str, Any]) -> str:
    """What the chat shows as the task."""
    item = this_item(run)
    return step_of(run)["name"] + (f", {count(run)}: {item['title']}" if item else "")


def wish(run: dict[str, Any]) -> str:
    return f"What the user asked for, in their own words:\n{run['goal']}" if run["goal"] else "The user started this flow without adding anything."


def since_list(run: dict[str, Any], part: str) -> tuple[list[str], int]:
    """The parts that are repeated for the same list as this one, and the number of the first result after that list was made."""
    giver = next(step["id"] for step in run["steps"] if step.get("list") and part in parts_for(run, step["id"]))
    return parts_for(run, giver), max((n + 1 for n, one in enumerate(run["results"]) if one["step"] == giver), default=0)


def results_here(run: dict[str, Any]) -> list[dict[str, Any]]:
    """The results that matter at this step: all from outside of lists, and those about the same thing of the list."""
    part = step_of(run).get("part") or ""
    same, first = since_list(run, part) if part else ([], 0)
    return [one for n, one in enumerate(run["results"]) if not one["item"] or (one["item"] == run["item"] + 1 and n >= first and step_of(run, one["step"])["part"] in same)]


def came_out(run: dict[str, Any], part: dict[str, Any], folder: str, most: int = 0) -> str:
    """How it ended for each thing of a list, with most characters of the last result for each."""
    items, first = run["lists"].get(part["id"]) or [], since_list(run, part["id"])[1]
    lines = []
    for n, item in enumerate(items, 1):
        last = next((one for one in reversed(run["results"][first:]) if one["item"] == n and step_of(run, one["step"]).get("part") == part["id"]), None)
        lines.append(f"{n}. {item['title']}: {how_it_ended(run, item)}")
        if last and most:
            lines.append(f"{cut(text_of(folder, last), folder, most)}\n(from {last['file']})\n")
    return "\n".join(lines).strip() or f"There were no {many(part['each'])}."


def task(run: dict[str, Any], folder: str, changes: str = "") -> str:
    """The full message for the step's agent."""
    step, item, here = step_of(run), this_item(run), results_here(run)
    parts = [
        f"You do the step \"{step['name']}\" of the flow \"{run['name']}\". stationcrew gives your result to whoever comes next, so do only this step and don't plan the others.",
        f"Your step:\n{step['does']}",
        wish(run),
    ]
    sent = run.get("returned") and next((one for one in reversed(here) if one["step"] == run["returned"]), None)
    last = next((one for one in reversed(here) if one["step"] != step["id"]), None)
    # What the user said OK to, in its last version.
    for one in {one["step"]: one for one in here if step_of(run, one["step"]).get("wait") and one["step"] != step["id"]}.values():
        if one is not last and one is not sent:
            parts.append(f"{step_of(run, one['step'])['name']}, which the user said OK to:\n{cut(text_of(folder, one), folder)}")
    # What was done for a list since the last result from outside of it.
    after = run["results"][run["results"].index(last) + 1 :] if last else run["results"]
    for part in [] if item else run["steps"][: next(n for n, one in enumerate(run["steps"]) if one["id"] == step["id"])]:
        if part.get("each") and (run["lists"].get(part["id"]) == [] or any(step_of(run, one["step"]).get("part") == part["id"] for one in after)):
            each = max(400, 2 * PASTED // max(1, len(run["lists"][part["id"]])))
            parts.append(f"What came out for each {part['each']}:\n{came_out(run, part, folder, each)}")
    if item:
        parts.append(f"The {part_of(run, step)['each']}, number {run['item'] + 1} of {len(run['lists'][step['part']])}:\n{item['title']}\n{item['about']}".strip())
    if sent:
        parts.append(f"{step_of(run, run['returned'])['name']} sent it back to you. Fix what it found, and say what you changed:\n{cut(text_of(folder, sent), folder)}")
    elif last:
        parts.append(f"The result of the step before, {step_of(run, last['step'])['name']}:\n{cut(text_of(folder, last), folder)}")
    if here:
        names = ", ".join(one["file"] for one in here)
        parts.append(f"All results so far are files in {folder}: {names}. Read those you need.")
    if changes:
        parts.append(changes)
    if run["remark"]:
        parts.append(f"The user adds this, and it counts more than anything above:\n{run['remark']}")
    if step.get("list"):
        parts.append(list_rule(step["list"]))
    if step.get("choices"):
        parts.append(choice_rule(step["choices"]))
    if step.get("back"):
        parts.append(verdict_rule(step_of(run, step["back"])["name"]))
    return "\n\n".join(parts)


def once_more(run: dict[str, Any], why: str, whole: str) -> str:
    """For the agent that has just done the step and does it again."""
    if why:
        return why
    if run["remark"]:
        return f"The user read your result and wants something changed:\n{run['remark']}\n\nDo your step again with that, and reply with the complete new result.\n\nYour step was:\n{whole}"
    return f"Do your step again, and check what is already done.\n\n{whole}"


def how_it_ended(run: dict[str, Any], kept: dict[str, Any]) -> str:
    """In words, for one thing of a list."""
    if kept["state"] != "done":
        return "left out" if kept["state"] == "skipped" else "not done"
    return "done" + "".join(f", {text}" for text in remarks(run, kept))


def remarks(run: dict[str, Any], kept: dict[str, Any]) -> list[str]:
    """What the user should be told about it: what was decided, left out, or accepted although it wasn't right."""
    chose = [f"{step_of(run, step)['name']} chose \"{choice}\"" for step, choice in kept["choices"].items() if choice]
    left = [f"without {' and '.join(kept['left'])}"] if kept["left"] else []
    return [*chose, *left, *([f"but the user accepted it with open findings from {' and '.join(dict.fromkeys(kept['accepted']))}"] if kept["accepted"] else [])]


def summary(run: dict[str, Any], folder: str) -> str:
    """The master's last step."""
    lines = [f"The flow \"{run['name']}\" has reached its last step, and that is yours: {step_of(run)['does']}", wish(run)]
    for part in run["steps"]:
        if part.get("each"):
            lines.append(f"The {many(part['each'])}:\n{came_out(run, part, folder)}")
    if told := remarks(run, run):
        lines.append(f"Outside of lists: {', '.join(told)}." if run["lists"] else f"On the way: {', '.join(told)}.")
    if run["results"]:
        lines.append(f"All results are files in {folder}: {', '.join(one['file'] for one in run['results'])}. Read what you need, above all what was found last for each.")
        lines.append(f"The last result:\n{cut(text_of(folder, run['results'][-1]), folder)}")
    if run["remark"]:
        lines.append(f"The user adds:\n{run['remark']}")
    lines.append("Reply DONE: and what the user should know: what came out, what is left or was left out, and how to use or try it. Don't start new work.")
    if run.get("ending"):
        lines.append(run["ending"])
    return "\n\n".join(lines)


def place(run: dict[str, Any]) -> str:
    item = this_item(run)
    return f"\"{step_of(run)['name']}\"" + (f" of {count(run)}, {item['title']}" if item else "")


def coming(run: dict[str, Any]) -> dict[str, Any] | None:
    """The run at its next step, if the one it is at is done already and only the user's message was read first."""
    return move(run, run["held"]) if (run.get("held") or {}).get("go") == "next" else None


def steer_text(run: dict[str, Any], message: str, results: str) -> str:
    """What the master is told when the user writes while a flow runs."""
    after = coming(run)
    here = after or run
    where = f"The flow is at the step {place(run)}."
    if after:
        where = f"The step {place(run)} is done. {f'{place(after)} comes next' if running({'flow': after}) else 'Only your summary is left'}."
    skip = f"FLOW: skip (leaves out {place(here)})\n" if running({"flow": here}) else ""
    if this_item(here):
        thing = part_of(here, step_of(here))["each"]
        skip += f"FLOW: skip item (leaves out what is left of {thing} {here['item'] + 1})\n"
    return (
        f"The user wrote this while the flow \"{run['name']}\" runs:\n{message}\n\n"
        f"{where} {results}\n\n"
        "stationcrew goes from step to step by itself, so don't hand off anything now. First answer the user if they asked something. That text is shown to them. "
        "Then end with exactly one of these lines:\n"
        "FLOW: go on (a remark for the next agent can follow)\n"
        f"FLOW: again (does {place(run)} again; say what to change)\n"
        f"{skip}"
        "FLOW: stop (ends the flow; only if the user wants that)"
    )


def paused_text(run: dict[str, Any]) -> str:
    """What the master is told with an ordinary message while a flow is stopped. The message can be about anything."""
    item = f"\nFLOW: skip item (leaves out what is left of {part_of(run, step_of(run))['each']} {run['item'] + 1})" if this_item(run) else ""
    return (
        f"stationcrew adds: the flow \"{run['name']}\" in this chat was stopped at the step {place(run)} and is not finished. "
        "Only if this message is about going on with it, reply with one of these lines, and don't hand off its steps yourself:\n"
        "FLOW: go on (what the user wants different can follow, for the next agent)\n"
        f"FLOW: skip (goes on without {place(run)}){item}\n"
        "FLOW: stop (gives the flow up)\n"
        "Treat any other message as always."
    )


def steer(run: dict[str, Any], what: str) -> list[dict[str, Any]]:
    """What the master's answer means, as the moves to make one after the other."""
    held, after = run.get("held"), coming(run)
    if what in {"skip", "skip item"} and (not after or running({"flow": after})):
        return [*([held] if after else []), {"go": "skip item" if what == "skip item" and this_item(after or run) else "skip"}]
    return [{"go": "again"} if what == "again" or not held else held]


def steered(text: str) -> tuple[str, str, str]:
    """The master's answer to that: (what the user reads, what happens, the remark). Without a FLOW: line, the flow goes on."""
    match = next(iter(STEER_RE.finditer(text or "")), None)
    said = (text[: match.start()] if match else text or "").strip()
    said = re.sub(r"^[\s*_`]*DONE[*_`]*:[*_`]*\s*", "", said).strip()
    if not match:
        return said, "go on", ""
    what = match[1].lower()
    return said, what, f"{match[2]}\n{text[match.end():]}".strip()


# --- what changed ---------------------------------------------------------------------


def snapshot(folder: str) -> str:
    """The files of a git project as they are now, also uncommitted and new ones, as the name of a git tree. Empty without git.

    It uses an index of its own, so the user's branch, index and files stay as they are.
    """
    if not Path(folder).is_dir() or not shutil.which("git"):
        return ""
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}

    def git(*args: str, **env: str) -> str:
        done = subprocess.run(
            ["git", "-C", folder, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=GIT_SECONDS,
            stdin=subprocess.DEVNULL, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", **env}, **flags,
        )
        if done.returncode:
            raise OSError(done.stderr.strip()[-300:])
        return done.stdout.strip()

    try:
        with tempfile.TemporaryDirectory(prefix="stationcrew-", ignore_cleanup_errors=True) as tmp:
            own, used = Path(tmp) / "index", Path(git("rev-parse", "--path-format=absolute", "--git-path", "index"))
            if used.exists():
                shutil.copyfile(used, own)  # it knows which files are unchanged, which saves reading them all
            git("add", "-A", "--", ".", GIT_INDEX_FILE=str(own))
            return git("write-tree", GIT_INDEX_FILE=str(own))
    except (OSError, subprocess.SubprocessError):
        return ""


def changes_text(before: dict[str, str], after: dict[str, str], since: str) -> str:
    """Tells an agent how to see what was changed since a step began."""
    known = [(folder, tree, after[folder]) for folder, tree in before.items() if tree and after.get(folder)]
    changed = [(folder, old, new) for folder, old, new in known if old != new]
    if not known:
        return ""
    if not changed:
        return f"Since {since} began, no file of the project has changed."
    return f"What changed since {since} began, also uncommitted and new files. The user's branch may hold other work, so look only at this:\n" + "\n".join(
        f"git -C \"{folder}\" diff {old} {new}" for folder, old, new in changed
    )


def files_text(files: list[str] | None, since: str) -> str:
    """The same without git, as far as the agents' logs show it."""
    return f"Files that were changed since {since} began: {', '.join(files)}. The project has no git, so read them whole." if files else ""


def to_watch(run: dict[str, Any]) -> list[str]:
    """The steps that a later one checks, and that begin now or were not needed: the project's files should be noted for them."""
    order, here = flat(run), step_of(run)
    at = {step["id"]: n for n, step in enumerate(order)}
    kept = notes(run)["before"]
    return [
        step["back"] for step in order
        if step.get("back") and step.get("part") == here.get("part") and at[step["back"]] <= at[here["id"]] <= at[step["id"]] and step["back"] not in kept
    ]


def changed(run: dict[str, Any], now: dict[str, str]) -> str:
    """What the step has to check in the project, if it checks something. now: the project's files."""
    step, kept = step_of(run), notes(run)
    if not step.get("back"):
        return ""
    since, order = f"\"{step_of(run, step['back'])['name']}\"" + (f" of this {part_of(run, step)['each']}" if step.get("part") else ""), [one["id"] for one in flat(run)]
    files = sorted({file for one in order[order.index(step["back"]) : order.index(step["id"])] for file in kept["files"].get(one) or []})
    return changes_text(kept["before"].get(step["back"]) or {}, now, since) or files_text(files, since)


# --- what the page shows ------------------------------------------------------------------


KEEP = ("id", "name", "agent", "does", "wait", "list", "back", "rounds", "choices", "when", "browser")


def brief(flow: dict[str, Any]) -> list[dict[str, Any]]:
    """The steps as the page draws them."""
    one = lambda step: {**{key: step[key] for key in KEEP if key in step}, **({"many": many(step["list"])} if step.get("list") else {})}  # noqa: E731
    return [{key: step[key] for key in ("id", "each", "when") if key in step} | {"steps": [one(inner) for inner in step["steps"]]} if step.get("each") else one(step) for step in flow["steps"]]


def not_needed(run: dict[str, Any], steps: list[dict[str, Any]], kept: dict[str, Any], known: list[str]) -> list[str]:
    """The steps that a choice left out. known: those outside of this part."""
    out: list[str] = []
    for step in steps:
        one = decider(run, step) if step.get("when") else None
        where = kept if one and one.get("part") else run
        if one and (one["id"] in where["choices"] or one["id"] in [*out, *known]) and where["choices"].get(one["id"]) not in step["when"]:
            out.append(step["id"])
    return out


def shown(run: dict[str, Any], active: bool) -> dict[str, Any]:
    """A run as the page needs it: the steps, and how far it is. Results are in the chat's events already."""
    steps = brief(run)
    told = lambda kept, own, known: {"left": kept["left"], "accepted": kept["accepted"], "choices": kept["choices"], "off": not_needed(run, own, kept, known)}  # noqa: E731
    whole = told(run, run["steps"], [])
    for step in steps:
        if step.get("each"):
            own = [one for one in flat(run) if one.get("part") == step["id"]]
            step["items"] = [{"title": item["title"], "state": item["state"], **told(item, own, whole["off"])} for item in run["lists"].get(step["id"]) or []]
    return {
        "id": run["id"], "name": run["name"], "n": run["n"], "at": run["at"], "item": run["item"], "active": active, "done": bool(run.get("done")),
        **whole, "steps": steps,
    }


def offered(flows: list[dict[str, Any]], live: set[str], removed: set[str]) -> list[dict[str, Any]]:
    """The flows the user can start: what they do, how many runs they need, and which agents are new or were removed."""
    out = []
    for flow in flows:
        steps = flat(flow)
        out.append({
            "id": flow["id"], "name": flow["name"], "about": flow.get("about") or "", "ask": flow.get("ask") or "", "project": bool(flow.get("project")),
            # at least: a step that depends on a choice may not be needed
            "runs": sum(1 for step in steps if not step.get("part") and not step.get("when")),
            "parts": [{"each": step["each"], "n": sum(1 for one in step["steps"] if not one.get("when"))} for step in flow["steps"] if step.get("each") and not step.get("when")],
            "steps": brief(flow),
            "new": [name for name in agents_of(flow) if name not in live | removed],
            "removed": [{"agent": name, "steps": [step["name"] for step in steps if step["agent"] == name]} for name in agents_of(flow) if name in removed and name not in live],
        })
    return out
