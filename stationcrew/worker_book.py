"""The book of scheduled workers: what each one does and when, and which of its times are due.

A worker has a job, which is a flow or a task in words, and a schedule: weekdays with times, or one date. check() turns
what an agent or the page wrote into the form that is kept, or says in plain words what is wrong. write() is the way back.

The book is part of the settings: {id: {on, since, off, live, draft, removed}}. live is what the user switched on, with a
copy of the flow as it was then, and since is when. draft is a change that waits for the user. Only what is live ever runs by
itself. off says why stationcrew switched it off: "failed", "over", or "flow", which was deleted.

A time of a worker is called a slot. Its name is the date and time on the user's clock, such as "2026-12-30 08:00", and
makes it unique. This module has no clock: now is always given, in seconds since 1970. zone is only for tests; without
it, the computer's own time zone counts.
"""

from __future__ import annotations

import copy
import ctypes
import hashlib
import json
import re
import sys
import time
from datetime import date, datetime, timedelta, tzinfo
from typing import Any, NamedTuple

from . import flow_book

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
WORKER_KEYS = ("id", "name", "flow", "task", "days", "times", "date", "tell")
TELL = ("always", "news")  # news: the user hears of a shift only if it found something, or needs them
TIME_RE = re.compile(r"([01]?[0-9]|2[0-3]):([0-5][0-9])")
MOST = 24  # times a day. shifts.py keeps 200 shifts, and that has to be enough for APART.
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
APART = 26 * 3600  # seconds between the clocks of two time zones, at most
FARTHEST = 3660  # days. Much later dates are typing errors, and Windows can't convert all of them.

EXAMPLE = {"name": "Morning mail", "task": "Sort today's unread mail, and draft an answer to each one that can't wait. Don't send anything.", "days": ["mon", "tue", "wed", "thu", "fri"], "times": ["08:00"]}

GUIDE = f"""A scheduled worker is a job that stationcrew starts by itself at set times, each time in a new chat. You write it as one JSON object:

{json.dumps(EXAMPLE, indent=1)}

- name: short.
- task or flow: what it does. task is for the master of the new chat, who doesn't know this chat. So write everything into it that is needed to do it. For work with several steps, or where the user has to say OK in between, use flow instead, with the id of a saved flow, see FLOWS. Then task is what the flow is told at each start, and is only needed if the flow asks for something.
- days and times: the days are {', '.join(DAYS)}, and the times have 24 hours, up to {MOST} a day. To work only once, use date instead of days, such as "date": "2027-01-04".
- tell: "news" if the user only wants to hear of shifts that found something, as with "tell me if". The others then go to the archive without a notification. With "always", they hear of every shift, and a new worker does that if you leave it out.
- place: "here" if it should work in the project of this chat, or "none" for no project. Without it, a new worker works here, and one that exists stays where it is. For any other project, the user picks it with Change.
- id: only to change a worker that exists. Then send the whole worker, not only what is different.
- new_flow: true, only to change a worker whose flow was changed since. Without it, the worker keeps the flow as it was when the user switched it on.

Each shift gets a note that the one before left, with how far it got, and leaves one for the next. That works by itself. So the task can say "what is new since the last time", and needs no file to remember it. The user can read and change the note under Team, Workers.

You only prepare. A new worker is off until the user switches it on, and a change to one that is on waits until they accept it. You can't do that for them, and you can't switch a worker off, start it now or delete it. The user switches it on, or accepts the change, on its card in the chat. Everything else is under Team, Workers. Never say that it is running or scheduled already.
If the user left something open, such as the exact time, choose what is likely and tell them. Nobody watches while it works, so the task must not need an answer, and anything that can't be undone, such as sending, deleting, paying or publishing, belongs in a flow with a step that waits for the user, unless they clearly want it without that.

Not possible: starting when something happens, such as a new mail; every second week, once a month, or more than {MOST} times a day; and working while the computer is off or asleep, or while stationcrew isn't running. Don't pretend otherwise: tell the user if they ask for it, and offer the nearest thing that works."""


class WorkerError(Exception):
    """What is wrong with a worker, in words for whoever wrote it."""


class Slot(NamedTuple):
    name: str
    at: float  # when that is, in seconds since 1970
    skip: str = ""  # see due()


# --- the calendar -------------------------------------------------------------------


def fresh_zone() -> None:
    """Notice that the computer is in another time zone now. A running program doesn't by itself."""
    if hasattr(time, "tzset"):
        time.tzset()
    elif sys.platform == "win32":
        ctypes.cdll.ucrtbase._tzset()


def _today(now: float, zone: tzinfo | None) -> date:
    return datetime.fromtimestamp(now, zone).date()


def _on(worker: dict[str, Any], day: date, zone: tzinfo | None) -> list[Slot]:
    """Its slots on this day.

    A time the clock leaves out, when it goes forward, comes as much later as the clock jumps. Of a time that comes twice, the first counts.
    """
    works = str(day) == worker["date"] if worker["date"] else DAYS[day.weekday()] in worker["days"]
    return [Slot(f"{day} {at}", datetime.fromisoformat(f"{day} {at}").replace(tzinfo=zone).timestamp()) for at in worker["times"]] if works else []


def _between(worker: dict[str, Any], days: list[date], after: float, zone: tzinfo | None) -> list[Slot]:
    """In the order they come, which isn't always that of their names: 2:30 can be after 3:00 when the clock goes forward."""
    return sorted((slot for day in days for slot in _on(worker, day, zone) if slot.at > after), key=lambda slot: slot.at)


def slots(worker: dict[str, Any], after: float, until: float, zone: tzinfo | None = None) -> list[Slot]:
    """Its slots later than after, up to and including until."""
    first, last = _today(after, zone), _today(until, zone)
    days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    return [slot for slot in _between(worker, days, after, zone) if slot.at <= until]


def coming(worker: dict[str, Any], now: float, count: int = 3, zone: tzinfo | None = None) -> list[Slot]:
    """The next slots. A worker with a date can have fewer, or none."""
    today = _today(now, zone)
    days = [date.fromisoformat(worker["date"])] if worker["date"] else [today + timedelta(days=n) for n in range(7 * count + 8)]
    return _between(worker, days, now, zone)[:count]


def due(worker: dict[str, Any], since: float, settled: float, now: float, known: set[str], zone: tzinfo | None = None) -> list[Slot]:
    """The slots that nobody has dealt with yet. At most the last of them has to start.

    The others say in skip why they don't: "day", their day is over, or "later", a later one of the same day is due too.

    since: when the user switched the worker on, or changed it. Earlier slots don't count.
    settled: when the last slot was that is dealt with. known: the names of those from the days before, too. They are needed
    when the computer moves to another time zone: to the west a slot comes again, and to the east one can lie before settled.
    """
    found, today = [slot for slot in slots(worker, max(since, settled - APART), now, zone) if slot.name not in known], str(_today(now, zone))
    return [slot._replace(skip="day" if not slot.name.startswith(today) else "later" if n < len(found) else "") for n, slot in enumerate(found, 1)]


def together(one: dict[str, Any], other: dict[str, Any]) -> bool:
    """Whether these two ever start at the same minute."""
    if not set(one["times"]) & set(other["times"]):
        return False
    if one["date"] and other["date"]:
        return one["date"] == other["date"]
    first, second = (set(worker["days"]) or {DAYS[date.fromisoformat(worker["date"]).weekday()]} for worker in (one, other))
    return bool(first & second)


# --- in words -----------------------------------------------------------------------


def _and(words: list[str]) -> str:
    return " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)


def _hour(at: str) -> str:
    return at.removeprefix("0")


def schedule_text(worker: dict[str, Any]) -> str:
    """Such as "Every weekday at 8:00 and 17:30"."""
    times = _and([_hour(at) for at in worker["times"]])
    if worker["date"]:
        day = date.fromisoformat(worker["date"])
        return f"Once, on {DAY_NAMES[day.weekday()]} {day.day} {MONTHS[day.month - 1]} {day.year}, at {times}"
    days = worker["days"]
    which = "day" if len(days) == 7 else "weekday" if days == list(DAYS[:5]) else _and([DAY_NAMES[DAYS.index(day)] for day in days])
    return f"Every {which} at {times}"


def day_text(slot: str) -> str:
    """The day of a slot, such as "Thu 31 Dec"."""
    day = date.fromisoformat(slot[:10])
    return f"{DAY_NAMES[day.weekday()][:3]} {day.day} {MONTHS[day.month - 1][:3]}"


def slot_text(slot: str) -> str:
    return f"{day_text(slot)}, {_hour(slot[11:])}"


# --- reading what was written -------------------------------------------------------


def _days(data: dict[str, Any], it: flow_book.Check) -> list[str]:
    known = {**{day: day for day in DAYS}, **{name.lower(): day for name, day in zip(DAY_NAMES, DAYS)}}
    given = [one.lower() for one in it.words(data, "days", "The worker")]
    if odd := [one for one in given if one not in known]:
        it.wrong.append(f"The worker: \"{odd[0]}\" is no day. \"days\" can have {', '.join(DAYS)}.")
    return sorted({known[one] for one in given if one in known}, key=DAYS.index)


def _times(data: dict[str, Any], it: flow_book.Check) -> list[str]:
    if data.get("times") is None:
        it.wrong.append("The worker: \"times\" is missing, such as [\"08:00\"].")
        return []
    given = it.words(data, "times", "The worker")
    if odd := [one for one in given if not TIME_RE.fullmatch(one)]:
        it.wrong.append(f"The worker: \"{odd[0]}\" is no time. Write it with 24 hours, such as 08:00 or 17:30.")
    if len(given) > MOST:
        it.wrong.append(f"The worker: it can work {MOST} times a day at most.")
    return sorted({one.zfill(5) for one in given if TIME_RE.fullmatch(one)})


def _date(data: dict[str, Any], today: date, it: flow_book.Check) -> str:
    given = it.text(data, "date", "The worker", 40)
    if not given:
        return ""
    try:
        day = date.fromisoformat(given if DATE_RE.fullmatch(given) else "")
    except ValueError:
        it.wrong.append(f"The worker: \"{given}\" is no date. Write it as year, month and day, such as {today}.")
        return ""
    if day < today:
        it.wrong.append(f"The worker: {given} is over. Today is {today}.")
    elif (day - today).days > FARTHEST:
        it.wrong.append(f"The worker: {given} is too far away.")
    return given


def _job(data: dict[str, Any], flows: dict[str, Any], project: str | None, kept: dict[str, Any] | None, it: flow_book.Check) -> dict[str, Any]:
    flow_id, task = it.text(data, "flow", "The worker", 60), it.text(data, "task", "The worker", 20000, line=False)
    if not flow_id:
        if not task and not data.get("flow") and not data.get("task"):
            it.wrong.append("The worker needs a job: \"flow\" with the id of a saved flow, or \"task\" with what has to be done.")
        return {"flow": None, "task": task}
    flow = copy.deepcopy(kept) if kept and kept["id"] == flow_id else flow_book.find(flows, flow_id)
    if not flow:
        it.wrong.append(f"The worker: there is no flow with the id {flow_id}. There are {', '.join(one['id'] for one in flow_book.all_flows(flows)) or 'none'}.")
        return {"flow": None, "task": task}
    if flow.get("ask") and not task:
        it.wrong.append(f"The worker: the flow {flow['name']} asks for something when it starts: \"{flow['ask']}\" Nobody is there to answer, so put what it is told each time into \"task\".")
    if flow.get("project") and not project:
        it.wrong.append(f"The worker: the flow {flow['name']} works on a project, so the worker needs one, too.")
    return {"flow": flow, "task": task}


def check(
    data: Any, now: float, flows: dict[str, Any], project: str | None = None, group: str = "", kept: dict[str, Any] | None = None, zone: tzinfo | None = None
) -> dict[str, Any]:
    """The worker in the form that is kept.

    flows: the book of flows, see flow_book.py. project and group: where it works, as for a chat. The caller has checked them.
    kept: the copy of the flow that the worker has now. It stays as it is, even if the flow was changed since.
    """
    if not isinstance(data, dict):
        raise WorkerError("The worker has to be one JSON object.")
    it = flow_book.Check()
    it.keys(data, WORKER_KEYS, "The worker")
    out = {"name": it.text(data, "name", "The worker", 60, True), **_job(data, flows, project, kept, it), "project": project, "group": group}
    out.update(days=_days(data, it), times=_times(data, it), date=_date(data, _today(now, zone), it))
    if data.get("days") and data.get("date"):
        it.wrong.append("The worker can have \"days\" or a \"date\", not both.")
    elif not data.get("days") and not data.get("date"):
        it.wrong.append("The worker needs \"days\", or a \"date\" if it works only once.")
    out["tell"] = it.text(data, "tell", "The worker", 20) or TELL[0]
    if out["tell"] not in TELL:
        it.wrong.append(f"The worker: \"tell\" can be {' or '.join(TELL)}.")
    if not it.wrong and not coming(out, now, zone=zone):
        it.wrong.append(f"The worker: {out['date']} at {_hour(out['times'][-1])} is over.")
    if it.wrong:
        raise WorkerError("\n".join(f"- {line}" for line in it.wrong))
    return out


def write(worker: dict[str, Any]) -> dict[str, Any]:
    """The worker the way it is written. Where it works is not part of that."""
    out = {key: copy.deepcopy(worker[key]) for key in WORKER_KEYS if worker.get(key)}
    return {**out, "flow": worker["flow"]["id"]} if worker["flow"] else out


def mark(worker: dict[str, Any]) -> str:
    """It tells this worker, with its flow, from any other version of it."""
    return hashlib.sha256(json.dumps(worker, sort_keys=True).encode()).hexdigest()[:16]


def same(worker: dict[str, Any], seen: str | None) -> None:
    """Agents can change what waits at any time. So the page says with each press which version the user had in front of them."""
    if seen is not None and seen != mark(worker):
        raise WorkerError("This worker was changed just now. Look at it again first.")


# --- keeping them -------------------------------------------------------------------


def _view(worker_id: str, one: dict[str, Any]) -> dict[str, Any]:
    return {"id": worker_id, **{key: copy.deepcopy(one[key]) for key in ("on", "since", "off", "live", "draft")}}


def _name(one: dict[str, Any]) -> str:
    return (one["live"] or one["draft"])["name"]


def all_workers(book: dict[str, Any]) -> list[dict[str, Any]]:
    return [_view(key, one) for key, one in book.items() if not one.get("removed")]


def removed(book: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"id": key, "name": _name(one)} for key, one in book.items() if one.get("removed")]


def find(book: dict[str, Any], worker_id: str) -> dict[str, Any] | None:
    return next((worker for worker in all_workers(book) if worker["id"] == worker_id), None)


def _must(book: dict[str, Any], worker_id: str) -> dict[str, Any]:
    one = book.get(worker_id)
    if not one or one.get("removed"):
        raise WorkerError("This worker no longer exists.")
    return one


def _free(book: dict[str, Any], names: set[str], but: str) -> None:
    for worker in all_workers(book):
        if worker["id"] == but:
            continue
        for form in (worker["live"], worker["draft"]):
            if form and form["name"].casefold() in {name.casefold() for name in names}:
                raise WorkerError(f"There already is a worker called \"{form['name']}\". Choose another name, or change that one.")


def save(book: dict[str, Any], worker: dict[str, Any], worker_id: str = "", by_user: bool = False, now: float = 0.0) -> dict[str, Any]:
    """Add a checked worker, or change the one with this id.

    A new one is off. A change to one that is on waits as its draft, unless the user made it on the page: that is their press,
    and it counts from now on.
    """
    if worker_id:
        one = _must(book, worker_id)
    _free(book, {worker["name"]}, worker_id)
    if not worker_id:
        worker_id = flow_book.slug(worker["name"], set(book))
        one = book[worker_id] = {"on": False, "since": 0.0, "off": "", "live": None, "draft": None}
    one.update({"live": copy.deepcopy(worker), "draft": None, "since": now} if by_user and one["on"] else {"draft": copy.deepcopy(worker)})
    return _view(worker_id, one)


def turn_on(book: dict[str, Any], worker_id: str, now: float, zone: tzinfo | None = None, seen: str | None = None) -> dict[str, Any]:
    """Only the user does this. A change that waited counts from now on, also for a worker that is on already. seen: see same()."""
    one = _must(book, worker_id)
    worker = one["draft"] or one["live"]
    same(worker, seen)
    if not coming(worker, now, zone=zone):
        raise WorkerError("The time of this worker is over. Choose another one first.")
    one.update(on=True, since=now, off="", live=worker, draft=None)
    return _view(worker_id, one)


def begin_again(book: dict[str, Any], worker_id: str, now: float) -> dict[str, Any]:
    """Slots count from now on. For a worker that was switched on while the computer's clock was wrong."""
    one = _must(book, worker_id)
    one["since"] = now
    return _view(worker_id, one)


def turn_off(book: dict[str, Any], worker_id: str, why: str = "") -> dict[str, Any]:
    """why: if it wasn't the user."""
    one = _must(book, worker_id)
    one.update(on=False, off=why)
    return _view(worker_id, one)


def drop_draft(book: dict[str, Any], worker_id: str) -> dict[str, Any]:
    """The user doesn't want the change that waits. A worker that was never on has nothing else."""
    one = _must(book, worker_id)
    if not one["live"]:
        raise WorkerError("This worker was never switched on. Delete it if you don't need it.")
    one["draft"] = None
    return _view(worker_id, one)


def remove(book: dict[str, Any], worker_id: str) -> None:
    _must(book, worker_id).update(on=False, removed=True)


def restore(book: dict[str, Any], worker_id: str) -> dict[str, Any]:
    """It comes back switched off."""
    one = book.get(worker_id)
    if not one or not one.get("removed"):
        raise WorkerError("This worker no longer exists.")
    _free(book, {form["name"] for form in (one["live"], one["draft"]) if form}, worker_id)
    del one["removed"]
    return _view(worker_id, one)
