"""Flows: saved ways of working. Which agent does what, in which order, and where work goes back.

This module only decides. It starts no agents and saves nothing: agents.py does that, with the same jobs as for any
other request, so that stopping, questions, restarts and signed-out providers work the same way in a flow.

A flow is {id, name, steps}. A step is one of
- {id, name, agent, does}, with wait: it needs the user's OK before the flow goes on, list: its result is a list of
  such things, back: the earlier step it can send work back to, and browser: False to keep the browser from it.
- {id, each, steps, rounds}: its steps are repeated for each thing of the list. After so many rounds back, the user decides.
The last step belongs to the master, which sums up.

A run is a copy of the flow with where it is: at (a step's id, or nothing once it has ended), item (which thing of the
list), items, by (who works on this item), goal, n (the number of the user's message), left (steps that were left out),
done (it reached its end) and results, each with the file it is in. A flow that is changed meanwhile doesn't change its runs.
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
STEER_RE = re.compile(r"(?m)^[\s*_`#>]*FLOW[*_`]*:?[*_`]*[ \t]*((?i:go on|again|skip item|skip|stop))\b[*_`]*[ \t]*[:.,-]?[ \t]*(.*)$")

GO_ON, TRY_AGAIN, ACCEPT, PASSED, SEND_BACK, AS_ONE = "Go on", "Try again", "Accept it as it is", "It passed", "Send it back", "Make it one ticket"

# Agents the ready-made flow needs that the default team doesn't have.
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

READY = [
    {
        "id": "build",
        "name": "Build a feature",
        "about": "From a rough idea to tested code, ticket by ticket",
        "project": True,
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
                "id": "build", "each": "ticket", "rounds": 3,
                "steps": [
                    {"id": "code", "name": "Code", "agent": "implementer", "does": "Build this ticket, and nothing of the others. Run its tests."},
                    {"id": "review", "name": "Review", "agent": "reviewer", "back": "code", "browser": False, "does": "Review what was changed for this ticket."},
                    {"id": "test", "name": "Test", "agent": "tester", "back": "code", "does": "Test this ticket the way a user would, against its acceptance criteria, and check that what it touches still works."},
                ],
            },
            {"id": "sum", "name": "Sum up", "agent": MASTER, "does": "Tell the user what was built and what is left."},
        ],
    }
]


def all_flows() -> list[dict[str, Any]]:
    return copy.deepcopy(READY)


def find(flow_id: str) -> dict[str, Any] | None:
    return next((flow for flow in all_flows() if flow["id"] == flow_id), None)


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


def begin(flow: dict[str, Any], n: int, goal: str) -> dict[str, Any]:
    return {**copy.deepcopy(flow), "at": flat(flow)[0]["id"], "item": 0, "items": [], "by": {}, "n": n, "goal": goal, "results": [], "left": [], "again": 0, "remark": "", "returned": "", "held": None}


def running(loop: dict[str, Any] | None) -> bool:
    """Whether the flow still decides what comes next. The master's last step is an ordinary turn of the master."""
    run = (loop or {}).get("flow")
    return bool(run and run["at"] and step_of(run)["agent"] != MASTER)


def this_item(run: dict[str, Any]) -> dict[str, Any] | None:
    return run["items"][run["item"]] if step_of(run).get("part") and run["items"] else None


# --- what a result means -------------------------------------------------------


def items_in(text: str) -> list[dict[str, Any]]:
    out = []
    for line in ITEM_RE.findall(text or ""):
        title, _, about = line.partition(" | ")
        title = title.strip(" *_`<>")
        if title and title.lower() not in {"title", "short title", "a short title"}:
            out.append({"title": title[:200], "about": about.strip(" *_`"), "state": "open", "rounds": 0})
    return out


def verdict(text: str) -> str:
    found = VERDICT_RE.findall(text or "")
    return found[-1].lower().replace(" ", "_") if found else ""


def judge(run: dict[str, Any], result: str) -> dict[str, Any]:
    """What follows from an agent's result: {go: next, back, again or ask}. An unclear one never counts as passed."""
    step = step_of(run)
    thing = step.get("list") or (part_of(run, step) or {}).get("each") or ""
    skip = [f"Skip this {thing}"] if step.get("part") else []
    if step.get("list"):
        items = items_in(result)
        if not items:
            if not run["again"]:
                return {"go": "again", "why": f"Your reply had no list. {list_rule(thing)} Reply with the list only."}
            return {"go": "ask", "kind": "list", "question": f"\"{step['name']}\" gave no list of {thing}s, also when asked again. What now?", "options": [TRY_AGAIN, AS_ONE]}
        if step.get("wait"):
            return {"go": "ask", "kind": "ok", "question": ok_question(step), "options": [GO_ON], "items": items}
        return {"go": "next", "items": items}
    if step.get("back"):
        status, back = verdict(result), step_of(run, step["back"])["name"]
        if status == "fix_requested":
            item, most = this_item(run) or {}, (part_of(run, step) or {}).get("rounds") or 0
            if most and item.get("rounds", 0) >= most + item.get("more", 0):
                return {"go": "ask", "kind": "rounds", "question": f"\"{step['name']}\" sent this back again, after {item['rounds']} rounds. What now?", "options": [TRY_AGAIN, ACCEPT, *skip]}
            return {"go": "back"}
        if status == "blocked":
            return {"go": "ask", "kind": "blocked", "question": f"\"{step['name']}\" can't go on. What now?", "options": [TRY_AGAIN, ACCEPT, *skip]}
        if not status:
            if not run["again"]:
                return {"go": "again", "why": f"Your reply doesn't say whether it passed. {verdict_rule(back)} Reply with your report and that line."}
            return {"go": "ask", "kind": "unclear", "question": f"\"{step['name']}\" doesn't say whether it passed, also when asked again. What do you think?", "options": [PASSED, SEND_BACK, *skip]}
    if step.get("wait"):
        return {"go": "ask", "kind": "ok", "question": ok_question(step), "options": [GO_ON]}
    return {"go": "next"}


def ok_question(step: dict[str, Any]) -> str:
    return f"The step \"{step['name']}\" is done. Go on with this, or write what to change?"


def as_planned(job: dict[str, Any]) -> dict[str, Any] | None:
    """What "go on" means for a step that waits for the user's decision. Nothing for one that isn't finished."""
    if job.get("made"):
        return job["made"]
    return {"ok": {"go": "next", **({"items": job["items"]} if job.get("items") else {})}, "rounds": {"go": "back", "more": True}}.get(job.get("decide") or "")


def decided(run: dict[str, Any], job: dict[str, Any], text: str) -> dict[str, Any]:
    """What the user's answer to a question of the flow means. Anything that is not one of the options is a remark."""
    kind = job["decide"]
    chosen = next((option for option in job["options"] if option.casefold() == text.strip().rstrip(".!").casefold()), "")
    if kind == "ok" and text.strip().rstrip(".!").casefold() in {"ok", "okay", "yes", "go", "go on", "looks good"}:
        chosen = GO_ON
    if chosen.startswith("Skip this"):
        return {"go": "skip item"}
    if chosen in {GO_ON, PASSED}:
        return {"go": "next", **({"items": job["items"]} if job.get("items") else {})}
    if chosen == ACCEPT:
        return {"go": "next", "accepted": True}
    if chosen == AS_ONE:
        return {"go": "next", "items": [{"title": "All of it", "about": "Everything in the spec", "state": "open", "rounds": 0}]}
    if chosen == SEND_BACK:
        return {"go": "back"}
    if kind == "rounds":
        return {"go": "back", "more": True, "remark": "" if chosen else text}
    return {"go": "again", "remark": "" if chosen else text}


# --- where it goes ----------------------------------------------------------------


def move(run: dict[str, Any], made: dict[str, Any]) -> dict[str, Any]:
    """The run after a step, for what judge or decided said about it. The caller saves it together with the next job."""
    run = {**copy.deepcopy(run), "held": None}
    step, item, go = step_of(run), this_item(run), made["go"]
    order = flat(run)
    if go == "begin":
        return run
    if go == "again" and made.get("why"):
        run["again"] += 1
        return run
    # What the user adds is meant for the next one to work.
    run["remark"] = made.get("remark") or ""
    if go == "again":
        run["again"] = 0
        return run
    run["again"], run["returned"] = 0, ""
    if go == "back":
        if item:
            item["rounds"] += 1
            item["left"] = []  # it all happens again
            if made.get("more"):
                item["more"] = item.get("more", 0) + (part_of(run, step) or {}).get("rounds", 0)
        run.update(at=step["back"], returned=step["id"])
        return run
    if "items" in made:
        run["items"], run["item"] = made["items"], 0
    elif step.get("list") and go == "skip":
        run["items"], run["item"] = [], 0
    if item and made.get("accepted"):
        item["accepted"] = True
    if go == "skip":
        (item or run).setdefault("left", []).append(step["name"])
    inner = [one for one in order if one.get("part") == step.get("part")] if step.get("part") else []
    # Without its first step there is nothing to review or test.
    if go == "skip" and inner and step["id"] == inner[0]["id"]:
        go = "skip item"
    if inner and (go == "skip item" or step["id"] == inner[-1]["id"]):
        item["state"] = "skipped" if go == "skip item" else "done"
        run["by"] = {}
        if run["item"] + 1 < len(run["items"]):
            run["item"] += 1
            run["at"] = inner[0]["id"]
            return run
        after = order[order.index(inner[-1]) + 1 :]
    else:
        after = order[order.index(step) + 1 :]
    # A repeated part without anything to repeat is left out.
    run["at"] = next((one["id"] for one in after if run["items"] or not one.get("part")), "")
    if run["at"] and step_of(run).get("part") and not inner:
        run["item"] = 0
    return run


def fresh(run: dict[str, Any]) -> bool:
    """Whether the step begins without the memory of earlier ones. Within a ticket, its agents remember it."""
    step = step_of(run)
    return bool(step.get("part")) and step["id"] not in run["by"]


# --- what the agents are told -----------------------------------------------------


def list_rule(thing: str) -> str:
    return f"End your reply with one line for each {thing}, in order, written as ITEM: a short title | the file it is written in, or one sentence about it."


def verdict_rule(back: str) -> str:
    return f"End your reply with a line of its own: STATUS: passed, or STATUS: fix_requested if {back} has to do it again, with what is wrong above it, or STATUS: blocked if you could not check it."


def text_of(folder: str, one: dict[str, Any]) -> str:
    try:
        return (Path(folder) / one["file"]).read_text(encoding="utf-8")
    except OSError:
        return ""


def cut(text: str, folder: str = "") -> str:
    text = (text or "").strip()
    return text if len(text) <= PASTED else f"{text[:PASTED].rstrip()}\n[… the rest is in the file{f' in {folder}' if folder else ''}]"


def label(run: dict[str, Any]) -> str:
    """What the chat shows as the task."""
    step, item = step_of(run), this_item(run)
    if not item:
        return step["name"]
    return f"{step['name']}, {part_of(run, step)['each']} {run['item'] + 1} of {len(run['items'])}: {item['title']}"


def task(run: dict[str, Any], folder: str, changes: str = "") -> str:
    """The full message for the step's agent."""
    step, item = step_of(run), this_item(run)
    parts = [
        f"You do the step \"{step['name']}\" of the flow \"{run['name']}\". stationcrew gives your result to whoever comes next, so do only this step and don't plan the others.",
        f"Your step:\n{step['does']}",
        f"What the user asked for, in their own words:\n{run['goal']}",
    ]
    here = [one for one in run["results"] if not one["item"] or (item and one["item"] == run["item"] + 1)]
    last = here[-1] if here else None
    # What the user said OK to, in its last version.
    for one in {one["step"]: one for one in here if step_of(run, one["step"]).get("wait") and one["step"] != step["id"]}.values():
        if one is not last:
            parts.append(f"{step_of(run, one['step'])['name']}, which the user said OK to:\n{cut(text_of(folder, one), folder)}")
    if item:
        parts.append(f"The {part_of(run, step)['each']}, number {run['item'] + 1} of {len(run['items'])}:\n{item['title']}\n{item['about']}".strip())
    sent = run.get("returned") and next((one for one in reversed(here) if one["step"] == run["returned"]), None)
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


def how_it_ended(item: dict[str, Any]) -> str:
    if item["state"] != "done":
        return "left out" if item["state"] == "skipped" else "not done"
    return "done" + (f", without {' and '.join(item['left'])}" if item.get("left") else "") + (", but the user accepted it with open findings" if item.get("accepted") else "")


def summary(run: dict[str, Any], folder: str) -> str:
    """The master's last step."""
    lines = [
        f"The flow \"{run['name']}\" has reached its last step, and that is yours: {step_of(run)['does']}",
        f"What the user asked for:\n{run['goal']}",
    ]
    if run["items"]:
        thing = next(step["each"] for step in run["steps"] if step.get("each"))
        lines.append(f"The {thing}s:\n" + "\n".join(f"{n}. {one['title']}: {how_it_ended(one)}" for n, one in enumerate(run["items"], 1)))
    if run["left"]:
        lines.append(f"Left out: {', '.join(run['left'])}.")
    if run["results"]:
        lines.append(f"All results are files in {folder}: {', '.join(one['file'] for one in run['results'])}. Read what you need, above all what was found last for each.")
        lines.append(f"The last result:\n{cut(text_of(folder, run['results'][-1]), folder)}")
    if run["remark"]:
        lines.append(f"The user adds:\n{run['remark']}")
    lines.append("Reply DONE: and what the user should know: what works now, what is left or was left out, and how to try it. Don't start new work.")
    return "\n\n".join(lines)


def place(run: dict[str, Any]) -> str:
    item = this_item(run)
    return f"\"{step_of(run)['name']}\"" + (f" of {part_of(run, step_of(run))['each']} {run['item'] + 1} of {len(run['items'])}, {item['title']}" if item else "")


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


def changes_text(before: dict[str, str], after: dict[str, str]) -> str:
    """Tells an agent how to see what a ticket changed."""
    known = [(folder, tree, after[folder]) for folder, tree in before.items() if tree and after.get(folder)]
    changed = [(folder, old, new) for folder, old, new in known if old != new]
    if not known:
        return ""
    if not changed:
        return "Since this ticket began, no file of the project has changed."
    return "What changed since this ticket began, also uncommitted and new files. The user's branch may hold other work, so look only at this:\n" + "\n".join(
        f"git -C \"{folder}\" diff {old} {new}" for folder, old, new in changed
    )


def files_text(files: list[str] | None) -> str:
    """The same without git, as far as the agents' logs show it."""
    return f"Files that were changed for this ticket: {', '.join(files)}. The project has no git, so read them whole." if files else ""


# --- what the page shows ------------------------------------------------------------------


def shown(run: dict[str, Any], active: bool) -> dict[str, Any]:
    """A run as the page needs it: the steps, and how far it is. Results are in the chat's events already."""
    keep = ("id", "name", "agent", "does", "wait", "list", "back", "browser")
    brief = lambda step: {key: step[key] for key in keep if key in step}  # noqa: E731
    return {
        "id": run["id"], "name": run["name"], "n": run["n"], "at": run["at"], "item": run["item"], "active": active, "done": bool(run.get("done")),
        "items": [{"title": item["title"], "state": item["state"], "accepted": bool(item.get("accepted")), "left": item.get("left") or []} for item in run["items"]],
        "left": run["left"],
        "steps": [{"id": step["id"], "each": step["each"], "rounds": step.get("rounds") or 0, "steps": [brief(one) for one in step["steps"]]} if step.get("each") else brief(step) for step in run["steps"]],
    }


def offered(live: set[str], removed: set[str]) -> list[dict[str, Any]]:
    """The flows the user can start: what they do, how many runs they need, and which agents are new or were removed."""
    out = []
    for flow in all_flows():
        steps = flat(flow)
        out.append({
            "id": flow["id"], "name": flow["name"], "about": flow.get("about") or "", "project": bool(flow.get("project")),
            "runs": sum(1 for step in steps if not step.get("part")), "each": sum(1 for step in steps if step.get("part")),
            "thing": next((step["each"] for step in flow["steps"] if step.get("each")), ""),
            "steps": [step["name"] for step in steps],
            "new": [name for name in agents_of(flow) if name not in live | removed],
            "removed": [{"agent": name, "steps": [step["name"] for step in steps if step["agent"] == name]} for name in agents_of(flow) if name in removed and name not in live],
        })
    return out
