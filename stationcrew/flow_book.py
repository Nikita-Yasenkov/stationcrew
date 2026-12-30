"""The book of flows: how they are written down, checked and kept.

An agent writes a flow as JSON, see GUIDE. check() turns that into the form flows.py works with, or says in plain words
what is wrong, so that the agent can put it right. write() is the way back.

The book is part of the settings: {id: {flow, past, version, removed}}. past holds what the flow was before each change.
flows.READY are examples that everyone has, until the book has one of its own with the same id. This module changes only
the book it is given; agents.py loads and saves it.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from . import flows

AGENT_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
PAST = 30  # how many earlier versions are kept for undo
FLOW_KEYS = ("id", "name", "about", "ask", "project", "agents", "steps")
STEP_KEYS = ("name", "agent", "does", "wait", "list", "back", "rounds", "choices", "when", "browser")
PART_KEYS = ("each", "steps", "when")
ROUNDS = 3
# What the user can press in any case, see flows.judge.
TAKEN = {option.casefold() for option in (flows.GO_ON, flows.TRY_AGAIN, flows.ACCEPT, flows.PASSED, flows.SEND_BACK, flows.AS_ONE, flows.NONE)}

EXAMPLE = {
    "name": "Answer support mail",
    "about": "Sorts today's mail and drafts the answers",
    "ask": "Anything to look out for today?",
    "agents": {"mail-clerk": {"role": "mail clerk", "instructions": "You read and sort mail. You never send or delete anything yourself."}},
    "steps": [
        {"name": "Collect", "agent": "mail-clerk", "does": "Find today's unread support mail.", "list": "email"},
        {"each": "email", "steps": [
            {"name": "Sort", "agent": "mail-clerk", "does": "Read this email and decide what it needs.", "choices": ["needs an answer", "for later"]},
            {"name": "Draft", "agent": "planner", "does": "Write a draft of the answer.", "when": ["needs an answer"], "browser": False},
            {"name": "Check", "agent": "researcher", "does": "Check the facts in the draft.", "when": ["needs an answer"], "back": "Draft", "rounds": 2},
        ]},
        {"name": "Digest", "agent": "mail-clerk", "does": "List all drafts, and what is for later.", "wait": True},
        {"name": "Sum up", "agent": "master", "does": "Tell the user what is ready to send."},
    ],
}

GUIDE = f"""A flow is a saved way of working for any kind of task, not only for code. stationcrew goes through its steps by itself and starts the agent of each one. You write it as one JSON object:

{json.dumps(EXAMPLE, indent=1, ensure_ascii=False)}

The flow:
- name: short. about: one short line on what comes out of it. ask: what the user should type to start it, as a short prompt; leave it out if the flow needs nothing from them.
- project: true only if the steps work on the files of a project.
- agents: only agents that are not on the team yet, with their role and instructions. They join the team when the flow is first used. Keep their instructions general, and put what is special about this flow in the steps.
- id: only to change a flow that exists. Without it, a new one is added.

A step has a name, an agent, and does: what the agent has to do, written so that it can work from that text, what the user asked for and the results of the earlier steps, which stationcrew gives it. Each step has one clear result. It can also have:
- wait: true if the user has to read the result and say OK before the flow goes on. Use it before anything that can't be undone, such as sending, deleting, paying or publishing, and where a wrong turn would cost a lot of work.
- list: if its result is a list, one word for one thing in it, such as "ticket" or "email". A later {{"each": "ticket", "steps": [...]}} is then repeated for each of them, one after the other.
- back: the name of an earlier step that it checks. If something is wrong, the work goes back to that step. rounds: after how many times the user decides ({ROUNDS} if you leave it out, 0 for no limit).
- choices: if it decides what happens next, the answers it can choose from. Later steps, or repeated parts, with when: [...] are only done if one of those was chosen.
- browser: false if it doesn't need the web browser.
A step can have only one of list, back and choices. back stays within the same repeated part. The last step belongs to "master", who tells the user what came out.

A flow doesn't say when it starts. If the user wants it to start by itself at set times, save the flow first, and then make a scheduled worker for it, see WORKERS.

Not possible yet: steps at the same time, lists inside of a repeated part, and other flows as a step. Don't pretend otherwise: tell the user if they ask for it, and offer the nearest thing that works."""


class FlowError(Exception):
    """What is wrong with a flow, in words for whoever wrote it."""


# --- reading what an agent wrote ----------------------------------------------------


def read(text: str, what: str = "flow") -> dict[str, Any]:
    """The JSON object in a reply, with or without a code block around it."""
    start = (text or "").find("{")
    if start < 0:
        raise FlowError(f"There was no JSON object. Put the {what}, from {{ to }}, on the lines after the command.")
    try:
        data, _ = json.JSONDecoder(strict=False).raw_decode(text[start:])
    except json.JSONDecodeError as exc:
        line = text[start:].splitlines()[exc.lineno - 1].strip()[:120] if text[start:].splitlines()[exc.lineno - 1 : exc.lineno] else ""
        raise FlowError(f"That is not valid JSON: {exc.msg} in line {exc.lineno}{f', which is: {line}' if line else ''}") from exc
    return data


def slug(text: str, taken: set[str]) -> str:
    """A short id for a name, for files and links."""
    base = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:32].strip("-") or "step"
    out, n = base, 2
    while out in taken:
        out, n = f"{base}-{n}", n + 1
    taken.add(out)
    return out


class Check:
    """Goes through what was written once, and notes everything that is wrong with it."""

    def __init__(self) -> None:
        self.wrong: list[str] = []

    def keys(self, data: dict[str, Any], known: tuple[str, ...], where: str) -> None:
        if odd := [str(key) for key in data if key not in known]:
            self.wrong.append(f"{where}: I don't know {', '.join(json.dumps(key) for key in odd)}. It can have: {', '.join(known)}.")

    def text(self, data: dict[str, Any], key: str, where: str, most: int, needed: bool = False, line: bool = True) -> str:
        value = data.get(key)
        if value is None or value == "":
            if needed:
                self.wrong.append(f"{where}: \"{key}\" is missing.")
            return ""
        if not isinstance(value, str) or not value.strip():
            self.wrong.append(f"{where}: \"{key}\" has to be a text.")
            return ""
        value = " ".join(value.split()) if line else value.strip()
        if len(value) > most:
            self.wrong.append(f"{where}: \"{key}\" is longer than {most} characters.")
        return value

    def flag(self, data: dict[str, Any], key: str, where: str, usual: bool = False) -> bool:
        value = data.get(key)
        if value is None:
            return usual
        if not isinstance(value, bool):
            self.wrong.append(f"{where}: \"{key}\" has to be true or false.")
            return usual
        return value

    def words(self, data: dict[str, Any], key: str, where: str) -> list[str]:
        value = data.get(key)
        if value is None:
            return []
        value = [value] if isinstance(value, str) else value
        if not isinstance(value, list) or not value or not all(isinstance(one, str) and one.strip() for one in value):
            self.wrong.append(f"{where}: \"{key}\" has to be a list of short texts.")
            return []
        value = [" ".join(one.split()).rstrip(".") for one in value]
        if len({one.casefold() for one in value}) < len(value):
            self.wrong.append(f"{where}: \"{key}\" has the same text twice.")
        if long := next((one for one in value if len(one) > 60), ""):
            self.wrong.append(f"{where}: \"{key}\" has a text longer than 60 characters: {long[:60]}")
        return value

    def step(self, data: Any, where: str, inside: bool) -> dict[str, Any]:
        if not isinstance(data, dict):
            self.wrong.append(f"{where}: a step has to be an object.")
            return {}
        if name := self.text(data, "name", where, 60, True):
            where = f"The step \"{name}\""
        self.keys(data, STEP_KEYS, where)
        agent = self.text(data, "agent", where, 32, True).lower()
        out: dict[str, Any] = {"name": name, "agent": flows.MASTER if agent == "orchestrator" else agent, "does": self.text(data, "does", where, 20000, True, line=False)}
        if self.flag(data, "wait", where):
            out["wait"] = True
        if thing := self.text(data, "list", where, 40):
            out["list"] = thing
            if inside:
                self.wrong.append(f"{where}: a list inside of a repeated part doesn't work yet.")
        if back := self.text(data, "back", where, 60):
            out.update(back=back, rounds=ROUNDS)
        if data.get("rounds") is not None:
            if isinstance(data["rounds"], bool) or not isinstance(data["rounds"], int) or data["rounds"] < 0:
                self.wrong.append(f"{where}: \"rounds\" has to be a whole number, 0 for no limit.")
            elif not back:
                self.wrong.append(f"{where}: \"rounds\" only makes sense together with \"back\".")
            else:
                out["rounds"] = data["rounds"]
        if choices := self.words(data, "choices", where):
            out["choices"] = choices
            if len(choices) < 2:
                self.wrong.append(f"{where}: \"choices\" needs at least two.")
            if odd := [one for one in choices if one.casefold() in TAKEN or one.casefold().startswith("skip this")]:
                self.wrong.append(f"{where}: \"{odd[0]}\" already is a button of stationcrew. Name that choice differently.")
        if when := self.words(data, "when", where):
            out["when"] = when
        if not self.flag(data, "browser", where, True):
            out["browser"] = False
        if len(own := [key for key in ("list", "back", "choices") if key in out]) > 1:
            self.wrong.append(f"{where} can have only one of {' and '.join(own)}. Make it two steps.")
        if out["agent"] == flows.MASTER:
            if inside:
                self.wrong.append(f"{where}: only the last step of the flow belongs to master. Choose another agent.")
            elif odd := [key for key in ("wait", "list", "back", "choices", "when", "browser") if key in out]:
                self.wrong.append(f"{where}: master only sums up, so it can't have \"{odd[0]}\".")
        return out


def check(data: Any, team: set[str], gone: set[str] = frozenset()) -> dict[str, Any]:
    """The flow in the form flows.py works with. team: the agents a step can name without bringing them along. gone: those the user removed."""
    it = Check()
    if not isinstance(data, dict):
        raise FlowError("The flow has to be one JSON object.")
    it.keys(data, FLOW_KEYS, "The flow")
    out: dict[str, Any] = {key: text for key, most in (("name", 60), ("about", 200), ("ask", 200)) if (text := it.text(data, key, "The flow", most, key == "name"))}
    if it.flag(data, "project", "The flow"):
        out["project"] = True
    ids: set[str] = set()
    steps: list[dict[str, Any]] = []
    given = data.get("steps")
    if not isinstance(given, list) or not given:
        it.wrong.append("The flow: \"steps\" has to be a list with at least one step.")
        given = []
    for n, one in enumerate(given, 1):
        if isinstance(one, dict) and "each" in one:
            where = f"The repeated part, number {n}"
            if thing := it.text(one, "each", where, 40, True):
                where = f"The part for each {thing}"
            it.keys(one, PART_KEYS, where)
            inner = one.get("steps")
            if not isinstance(inner, list) or not inner:
                it.wrong.append(f"{where}: \"steps\" has to be a list with at least one step.")
                inner = []
            if any(isinstance(step, dict) and "each" in step for step in inner):
                it.wrong.append(f"{where}: a repeated part inside of another one doesn't work yet.")
                inner = []
            part = {"id": slug(f"each-{thing}", ids), "each": thing, "steps": [it.step(step, f"{where}, step {m}", True) for m, step in enumerate(inner, 1)]}
            if when := it.words(one, "when", where):
                part["when"] = when
            if thing and not any(step.get("list") == thing for step in steps):
                it.wrong.append(f"{where}: an earlier step has to have \"list\": {json.dumps(thing, ensure_ascii=False)}.")
            steps.append(part)
        else:
            steps.append(it.step(one, f"Step {n}", False))
    order = [step for one in steps for step in (one["steps"] if "each" in one else [one]) if step.get("name")]
    if twice := [step["name"] for n, step in enumerate(order) if step["name"].casefold() in {other["name"].casefold() for other in order[:n]}]:
        it.wrong.append(f"Two steps are called \"{twice[0]}\". Give each a name of its own.")
    for step in order:
        step["id"] = slug(step["name"], ids)
    if len(sums := [step for step in steps if step.get("agent") == flows.MASTER and step.get("name")]) > 1 or (sums and sums[0] is not steps[-1]):
        it.wrong.append(f"The step \"{sums[0]['name']}\": only the last step of the flow belongs to master. Choose another agent.")
    if order and all(step["agent"] == flows.MASTER for step in order):
        it.wrong.append("The flow needs at least one step for another agent than master.")
    if not sums:
        # Somebody has to tell the user what came out.
        steps.append({"id": slug("sum-up", ids), "name": _free("Sum up", order), "agent": flows.MASTER, "does": "Tell the user what came out, and what is left to do."})
    if not it.wrong:
        out["steps"] = steps
        _links(out, it)
    _agents(data.get("agents"), out, order, team, gone, it)
    if it.wrong:
        raise FlowError("\n".join(f"- {line}" for line in it.wrong))
    return out


def _free(name: str, steps: list[dict[str, Any]]) -> str:
    taken, n = {step["name"].casefold() for step in steps}, 1
    while (f"{name} {n}" if n > 1 else name).casefold() in taken:
        n += 1
    return f"{name} {n}" if n > 1 else name


def _links(flow: dict[str, Any], it: Check) -> None:
    """Where steps point to others: the names become ids, and each has to point to one that comes before it."""
    order = flows.flat(flow)
    own = {step["id"]: step for one in flow["steps"] for step in (one["steps"] if one.get("each") else [one])}
    for n, step in enumerate(order):
        where = f"The step \"{step['name']}\""
        if step.get("back"):
            target = next((one for one in order[:n] if one["name"].casefold() == step["back"].casefold()), None)
            if not target:
                it.wrong.append(f"{where}: \"back\" has to name an earlier step, and \"{step['back']}\" isn't one.")
            elif target.get("part") != step.get("part"):
                it.wrong.append(f"{where}: \"back\" can't lead {'out of' if step.get('part') else 'into'} a repeated part, and \"{target['name']}\" is {'outside of it' if step.get('part') else 'in one'}.")
            else:
                own[step["id"]]["back"] = target["id"]
        if step.get("when"):
            _reach(flow, step, where, it)
    for part in flow["steps"]:
        if part.get("each") and part.get("when"):
            _reach(flow, part, f"The part for each {part['each']}", it)


def _reach(flow: dict[str, Any], step: dict[str, Any], where: str, it: Check) -> None:
    one = flows.decider(flow, step)
    if not one:
        it.wrong.append(f"{where}: \"when\" needs an earlier step that can choose {' or '.join(json.dumps(word, ensure_ascii=False) for word in step['when'])}, in exactly these words.")


def _agents(given: Any, out: dict[str, Any], order: list[dict[str, Any]], team: set[str], gone: set[str], it: Check) -> None:
    if given is not None and not isinstance(given, dict):
        it.wrong.append("The flow: \"agents\" has to be an object, with a role and instructions for each name.")
        return
    used, brought = {step["agent"] for step in order}, {}
    for name, about in (given or {}).items():
        where = f"The agent \"{name}\""
        if not AGENT_RE.match(name) or name in {flows.MASTER, "orchestrator"}:
            it.wrong.append(f"{where}: its name has to be another short one, of small letters, digits and hyphens.")
        elif not isinstance(about, dict):
            it.wrong.append(f"{where} needs a role and instructions.")
        else:
            it.keys(about, ("role", "instructions"), where)
            role = it.text(about, "role", where, 100, True)
            if "orchestrator" in role.lower():
                it.wrong.append(f"{where}: a chat has one master, so its role can't be that.")
            brought[name] = {"role": role, "instructions": it.text(about, "instructions", where, 20000, True, line=False)}
            if name in gone:
                it.wrong.append(f"{where}: the user removed one with this name. Choose another name.")
            if name not in used:
                it.wrong.append(f"{where} does no step. Leave it out, or give it one.")
    for step in order:
        if step["agent"] and step["agent"] not in team | set(brought) | {flows.MASTER}:
            it.wrong.append(f"The step \"{step['name']}\": there is no agent \"{step['agent']}\". Use one of {', '.join(sorted(team))}, or describe it under \"agents\".")
    if brought:
        out["agents"] = brought


def write(flow: dict[str, Any]) -> dict[str, Any]:
    """The flow the way an agent writes it."""
    names = {step["id"]: step["name"] for step in flows.flat(flow)}

    def one(step: dict[str, Any]) -> dict[str, Any]:
        out = {key: step[key] for key in STEP_KEYS if key in step}
        return {**out, "back": names[step["back"]]} if step.get("back") else out

    steps = [{"each": step["each"], **({"when": step["when"]} if step.get("when") else {}), "steps": [one(inner) for inner in step["steps"]]} if step.get("each") else one(step) for step in flow["steps"]]
    return {**{key: copy.deepcopy(flow[key]) for key in FLOW_KEYS if key in flow and key != "steps"}, "steps": steps}


def text(flow: dict[str, Any]) -> str:
    return json.dumps(write(flow), indent=1, ensure_ascii=False)


# --- keeping them -------------------------------------------------------------------


def all_flows(book: dict[str, Any]) -> list[dict[str, Any]]:
    """Every flow that can be started: the user's own first, then the examples."""
    own = [{**one["flow"], "id": key, "version": one["version"]} for key, one in book.items() if not one.get("removed")]
    return copy.deepcopy([*own, *({**flow, "version": 0} for flow in flows.READY if flow["id"] not in book)])


def removed(book: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"id": key, "name": one["flow"]["name"]} for key, one in book.items() if one.get("removed")]


def find(book: dict[str, Any], flow_id: str) -> dict[str, Any] | None:
    return next((flow for flow in all_flows(book) if flow["id"] == flow_id), None)


def _must(book: dict[str, Any], flow_id: str) -> dict[str, Any]:
    flow = find(book, flow_id)
    if not flow:
        raise FlowError("This flow no longer exists.")
    return flow


def _bare(flow: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in flow.items() if key not in {"id", "version"}}


def _name_free(book: dict[str, Any], name: str, but: str = "") -> bool:
    return not any(flow["name"].casefold() == name.casefold() and flow["id"] != but for flow in all_flows(book))


def save(book: dict[str, Any], flow: dict[str, Any], flow_id: str = "") -> dict[str, Any]:
    """Add a checked flow, or change the one with this id. Returns it with its id and version."""
    before = _must(book, flow_id) if flow_id else None
    if not _name_free(book, flow["name"], flow_id):
        raise FlowError(f"There already is a flow called \"{flow['name']}\". {'Choose another name.' if flow_id else 'To change it, write its id. For a new one, choose another name.'}")
    if not before:
        flow_id = slug(flow["name"], {*book, *(one["id"] for one in flows.READY)})
        book[flow_id] = {"flow": _bare(flow), "past": [], "version": 1}
    else:
        one = book.setdefault(flow_id, {"flow": _bare(before), "past": [], "version": 0})
        one["past"] = [*one["past"], one["flow"]][-PAST:]
        one.update(flow=_bare(flow), version=one["version"] + 1)
    return _must(book, flow_id)


def rename(book: dict[str, Any], flow_id: str, name: str) -> dict[str, Any]:
    name = " ".join(name.split())
    if not name or len(name) > 60:
        raise FlowError("The name needs 1 to 60 characters.")
    return save(book, {**_must(book, flow_id), "name": name}, flow_id)


def copied(book: dict[str, Any], flow_id: str) -> dict[str, Any]:
    flow, n = _must(book, flow_id), 2
    while not _name_free(book, name := f"{flow['name'][:54]} ({n})"):
        n += 1
    return save(book, {**flow, "name": name})


def can_undo(book: dict[str, Any], flow_id: str) -> bool:
    return bool((book.get(flow_id) or {}).get("past"))


def undo(book: dict[str, Any], flow_id: str, version: int | None = None) -> dict[str, Any] | None:
    """Take back the last change, or, for a flow that is new, the flow itself. version: only if this is still the last one."""
    flow = _must(book, flow_id)
    if flow_id not in book:
        raise FlowError("There is nothing to undo.")
    if version is not None and version != flow["version"]:
        raise FlowError("This flow was changed again since then.")
    one = book[flow_id]
    if not one["past"]:
        return remove(book, flow_id)
    if not _name_free(book, one["past"][-1]["name"], flow_id):
        raise FlowError(f"Another flow is called \"{one['past'][-1]['name']}\" now. Rename that one first.")
    one.update(flow=one["past"][-1], past=one["past"][:-1], version=one["version"] + 1)
    return _must(book, flow_id)


def remove(book: dict[str, Any], flow_id: str) -> None:
    flow = _must(book, flow_id)
    book.setdefault(flow_id, {"flow": _bare(flow), "past": [], "version": 1})["removed"] = True


def restore(book: dict[str, Any], flow_id: str) -> dict[str, Any]:
    if not (book.get(flow_id) or {}).get("removed"):
        raise FlowError("This flow no longer exists.")
    if not _name_free(book, book[flow_id]["flow"]["name"], flow_id):
        raise FlowError(f"Another flow is called \"{book[flow_id]['flow']['name']}\" now. Rename that one first.")
    book[flow_id].pop("removed")
    return _must(book, flow_id)
