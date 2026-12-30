"""The rota: starts the shifts of the scheduled workers in worker_book.py, and keeps what became of them.

A shift is a chat. Such a chat says in "worker" and "slot" whose shift it is, and that is the proof that it started: it is
looked up before a start, so a crash in between can't start a shift twice, and none is noted that never began.

state/shifts.json has for each worker: settled, see worker_book.due, and its last shifts, the oldest first. Each has a slot, at
(when it was due), a state, and why: for skipped ones a word from worker_book.due or "busy", for failed ones a text. over
means that the next shift can start. It stays like that, also when the user goes on in the chat of an old shift.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import IO, Any

from . import agents, chats, flow_book, flows, team, worker_book
from .views import write_json

log = logging.getLogger(__name__)
LOOK_SECONDS = 20
KEPT = 200  # shifts of each worker. worker_book.due needs those of the last days.
BAD = 3  # failed shifts in a row, until the worker is switched off
ARCHIVE = timedelta(days=30)
TOLD = 12 * 3600  # how long a skipped shift is news
JUST_NOW = 60
LATE = 180  # without a look, until the page says so
DAY = 86400
GOING = {"works", "waits"}
ENDED = {"finished": "done", "stopped": "stopped", "interrupted": "cut"}  # why a request ended, see agents.stop_loop
# Re-entrant. It is taken before the locks in agents.py, never after them.
LOCK = threading.RLock()


def _path() -> Path:
    return team.STATE_DIR / "shifts.json"


def _load() -> dict[str, dict[str, Any]]:
    try:
        found = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}  # Without it, workers go on from the moment they were switched on. Their chats still prove what has started.
    return found if isinstance(found, dict) else {}


def book() -> dict[str, Any]:
    return agents.load_config().get("workers") or {}


def change(work: Any, *args: Any, **more: Any) -> Any:
    """Change the book of workers with one of the functions in worker_book.py."""
    with agents.CONFIG_LOCK:
        cfg = agents.load_config()
        out = work(cfg.setdefault("workers", {}), *args, **more)
        agents.save_config(cfg)
    return out


# --- what became of a shift ---------------------------------------------------------


def outcome(chat: dict[str, Any], loop: dict[str, Any] | None) -> str:
    """What a shift's chat is at now. chat: as in agents.list_chats. loop: the last request in it."""
    state = _at(chat, loop)
    return "stopped" if state == "waits" and chat.get("archived") else state  # Who puts a question away won't answer it.


def _at(chat: dict[str, Any], loop: dict[str, Any] | None) -> str:
    if not loop:
        return "failed"  # it never got to work
    if loop.get("active"):
        held = [job["state"] for job in chat.get("jobs") or []]
        if chat.get("working") or not held:
            return "works"
        if {"asking", "sign"} & set(held):
            return "waits"
        return "failed" if "failed" in held else "cut" if any(job.get("restarted") for job in chat["jobs"]) else "stopped"
    if loop["status"] in {"done", "ask"}:
        return "done" if loop["status"] == "done" else "waits"
    return ENDED.get(chat.get("last_outcome") or "", "failed") if chat.get("last_kind") == "stopped" else "failed"


def _refresh(state: dict[str, dict[str, Any]]) -> None:
    """Look again at every shift that isn't done."""
    open_ones = [shift for one in state.values() for shift in one["shifts"] if shift.get("chat") and shift["state"] != "done"]
    if not open_ones:
        return
    with agents.CHAT_LOCK:  # so that no message is on its way just now
        found = {chat["id"]: chat for chat in agents.list_chats()}
        loops = {loop["chat"]: loop for loop in agents.read_loops() if loop.get("chat")}
    for shift in open_ones:
        if chat := found.get(shift["chat"]):
            shift["state"] = outcome(chat, loops.get(shift["chat"]))
            if shift["state"] == "failed":
                shift["why"] = shift["why"] or (chat["last_text"] if chat.get("last_kind") == "stopped" else "")
        else:
            shift.update(chat="", state="stopped" if shift["state"] in GOING else shift["state"])  # the user deleted it
        shift["over"] = shift["over"] or shift["state"] not in GOING


def _failing(one: dict[str, Any], since: float) -> int:
    """How many of the last shifts failed in a row. Those the user started, stopped or that a restart cut off don't count."""
    count = 0
    for shift in reversed(one["shifts"]):
        if shift["at"] < since or shift["state"] == "done":
            break
        count += shift["state"] == "failed" and not shift.get("hand")
    return count


# --- the rota -----------------------------------------------------------------------


class Rota:
    def __init__(self) -> None:
        self.now, self.zone = time.time, None  # tests have a clock of their own
        self.looked = 0.0  # when it last looked, for the user to see that it does
        self.events: list[dict[str, Any]] = []  # what no chat shows, see news()
        self.lock: IO[bytes] | None = None
        self.ended, self.wake = False, threading.Event()
        self.thread: threading.Thread | None = None

    # Two stationcrews can use the same home, with different ports. Only the one that holds this lock starts shifts. The
    # system takes it back when the program ends, however it ends.

    def hold(self) -> bool:
        if self.lock:
            return True
        path = team.STATE_DIR / "shifts.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        file = path.open("ab")
        try:
            if os.name == "nt":
                import msvcrt

                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            file.close()
            return False
        self.lock = file
        return True

    def release(self) -> None:
        if self.lock:
            self.lock.close()
            self.lock = None

    def round(self) -> None:
        """Start what is due, and note what isn't started."""
        with LOCK:
            if not self.hold():
                return
            worker_book.fresh_zone()
            now, state = self.now(), _load()
            before = copy.deepcopy(state)
            _refresh(state)
            for worker_id in [worker["id"] for worker in worker_book.all_workers(book())]:
                # Read again, because to start the one before can take a while, and the user may have switched this one off.
                worker = worker_book.find(book(), worker_id)
                try:
                    if worker and worker["on"]:
                        self._look(worker, state, now)
                except worker_book.WorkerError:
                    pass  # It was deleted this very moment.
                except Exception:
                    log.exception("Looking after the worker %s failed. It is tried again.", worker_id)
            if state != before:
                write_json(_path(), state)
            if state:
                self._archive(now)
            self.looked = now

    def _look(self, worker: dict[str, Any], state: dict[str, dict[str, Any]], now: float) -> None:
        since = worker["since"]
        if since > now + DAY:  # The clock was wrong when it was switched on.
            since = change(worker_book.begin_again, worker["id"], now)["since"]
        one = state.setdefault(worker["id"], {"settled": since, "shifts": []})
        if one["settled"] > now + DAY:
            one["settled"] = now
        if _failing(one, since) >= BAD:
            change(worker_book.turn_off, worker["id"], "failed")
            self._tell(worker["id"], "failed", now)
            return
        missed = []
        for slot in worker_book.due(worker["live"], since, one["settled"], now, {shift["slot"] for shift in one["shifts"]}, self.zone):
            why = slot.skip or ("busy" if any(not shift["over"] for shift in one["shifts"]) else "")
            if why:
                self._note(one, slot.name, slot.at, "skipped", why=why)
                if why == "day":
                    missed.append(slot.name)
                elif why == "busy":
                    self._tell(worker["id"], "busy", now, slot.name, chat=next(shift["chat"] for shift in one["shifts"] if not shift["over"]))
            else:
                self._start(worker["id"], worker["live"], one, slot.name, slot.at)
            one["settled"] = max(one["settled"], slot.at)
        if missed:
            self._tell(worker["id"], "missed", now, missed[-1], n=len(missed))
        if not worker_book.coming(worker["live"], now, zone=self.zone):
            change(worker_book.turn_off, worker["id"], "over")

    def _tell(self, worker_id: str, what: str, now: float, slot: str = "", **more: Any) -> None:
        # Another thread reads it, so it gets a new list.
        self.events = [*(event for event in self.events if now - event["at"] < TOLD), {"worker": worker_id, "what": what, "slot": slot, "at": now, "chat": "", "n": 1, **more}]

    def _note(self, one: dict[str, Any], slot: str, at: float, state: str, **more: Any) -> dict[str, Any]:
        shift = {"slot": slot, "at": at, "state": state, "over": state not in GOING, "why": "", "chat": "", **more}
        one["shifts"] = [*one["shifts"], shift][-KEPT:]
        return shift

    def _start(self, worker_id: str, form: dict[str, Any], one: dict[str, Any], slot: str, at: float, **more: Any) -> dict[str, Any]:
        def chat_of() -> str:
            return next((chat["id"] for chat in chats.list_chats() if (chat.get("worker"), chat.get("slot")) == (worker_id, slot)), "")

        failed, chat = "", chat_of()
        if not chat:
            several = len(form["times"]) > 1 or more.get("hand")
            shift = {
                "worker": worker_id, "slot": slot, "flow": copy.deepcopy(form["flow"]), "text": _text(form["name"], one, slot, bool(more.get("hand"))),
                "title": f"{form['name']} · {(worker_book.slot_text if several else worker_book.day_text)(slot)}",
            }
            try:
                agents.send_chat(None, form["task"], form["project"], group=form["group"], shift=shift)
            except Exception as exc:  # Whatever it is, the other workers still have their shifts, and this one isn't tried again at every look.
                if not isinstance(exc, (agents.AgentError, chats.ChatError)):
                    log.exception("A shift of %s could not start.", worker_id)
                failed = str(exc) or type(exc).__name__
            chat = chat_of()
        return self._note(one, slot, at, "works" if chat else "failed", why=failed, chat=chat, **more)

    def _archive(self, now: float) -> None:
        """Shifts that ended long ago leave the chat list. Nothing is deleted."""
        limit = datetime.fromtimestamp(now, timezone.utc) - ARCHIVE
        old = {chat["id"] for chat in chats.list_chats() if chat.get("worker") and not chat.get("archived") and datetime.fromisoformat(chat["updated"]) < limit}
        if not old:
            return
        loops = {loop["chat"]: loop for loop in agents.read_loops() if loop.get("chat")}
        for chat in agents.list_chats():
            if chat["id"] in old and outcome(chat, loops.get(chat["id"])) not in GOING:
                chats.update_chat(chat["id"], archived=True)

    def start_now(self, worker_id: str, draft: bool = False, seen: str | None = None) -> str:
        """The user starts a shift. draft: with the change that waits, or to try a worker that was never on. seen: see worker_book.same. Returns the chat."""
        with LOCK:
            if not self.hold():
                raise worker_book.WorkerError("Another stationcrew on this computer looks after the workers. Start the shift there.")
            worker, state = worker_book.find(book(), worker_id), _load()
            if not worker:
                raise worker_book.WorkerError("This worker no longer exists.")
            form = worker["draft"] or worker["live"] if draft else worker["live"]
            if not form:
                raise worker_book.WorkerError("This worker was never switched on.")
            worker_book.same(form, seen)
            _refresh(state)
            now = self.now()
            one = state.setdefault(worker_id, {"settled": now, "shifts": []})
            if any(not shift["over"] for shift in one["shifts"]):
                raise worker_book.WorkerError("Its last shift is still going on, or waits for you.")
            # The seconds keep it apart from the slots of the schedule.
            shift = self._start(worker_id, form, one, f"{datetime.fromtimestamp(now, self.zone):%Y-%m-%d %H:%M:%S}", now, hand=True)
            write_json(_path(), state)
        if not shift["chat"]:
            raise worker_book.WorkerError(shift["why"])
        return shift["chat"]

    # --- as a thread ---

    def _run(self) -> None:
        while not self.ended:
            try:
                self.round()
            except Exception:
                log.exception("Looking after the workers failed. It is tried again.")
            self.wake.wait(LOOK_SECONDS)
            self.wake.clear()

    def begin(self) -> None:
        self.ended = False
        self.thread = threading.Thread(target=self._run, name="rota", daemon=True)
        self.thread.start()

    def end(self) -> None:
        self.ended = True
        self.wake.set()
        if self.thread:
            self.thread.join(20)
            self.thread = None
        self.release()


rota = Rota()


def _text(name: str, one: dict[str, Any], slot: str, by_hand: bool) -> str:
    """What the agents are told besides their task. The chat doesn't show it."""
    how = "The user started it by hand." if by_hand else "It started by itself, and nobody is watching. Ask only if you can't go on without an answer, because no further shift starts until it is given."
    ends = {"done": "done", "failed": "failed", "stopped": "stopped by the user", "cut": "cut off by a restart"}
    last = next((shift for shift in reversed(one["shifts"]) if shift["state"] in ends), None)
    before = f"The last shift was that of {last['slot'][:16]}, and it ended like this: {ends[last['state']]}." if last else "It is the first shift."
    return f"stationcrew adds: this is the shift of {slot[:16]} of the scheduled worker \"{name}\". {how} {before}"


# --- for the page -------------------------------------------------------------------


def _shown(shift: dict[str, Any]) -> dict[str, Any]:
    return {**shift, "text": worker_book.slot_text(shift["slot"][:16])}


def _place(form: dict[str, Any]) -> tuple[str, str]:
    """The name and the folder of its project. A project that the user deleted has no folder."""
    if not form["group"]:
        return (Path(form["project"]).name or form["project"], form["project"]) if form["project"] else ("", "")
    found = agents.find_project(agents.load_config(), form["group"])
    return (found["name"], found["folders"][0]["path"]) if found else (Path(form["project"]).name, "")


def _card(form: dict[str, Any], now: float, zone: Any, others: list[dict[str, Any]]) -> dict[str, Any]:
    """A worker as the page shows it, with what the user should know before they switch it on. others: the workers that are on."""
    live, flow, (place, folder) = {agent["name"]: agent for agent in agents.presets()}, form["flow"], _place(form)
    same = os.path.normcase(folder)
    seen = {**flows.offered([flow], set(live), set(agents.team_agents()) - set(live))[0], "version": flow["version"]} if flow else None
    crew = [agent for agent in live.values() if agents.is_orchestrator(agent) or (flow and agent["name"] in flows.agents_of(flow))]
    return {
        **form, "flow": seen, "mark": worker_book.mark(form), "place": place, "schedule": worker_book.schedule_text(form),
        "next": [worker_book.slot_text(slot.name) for slot in worker_book.coming(form, now, zone=zone)],
        # At least, as a flow says it. In a week, or altogether if it works on one date only.
        "runs": max(1, seen["runs"] if seen else 1) * len(form["times"]) * (len(form["days"]) or 1),
        "waits": [step["name"] for step in flows.flat(flow) if step.get("wait")] if flow else [],
        "gone": bool(form["project"]) and not (folder and Path(folder).is_dir()),
        "full": agents.full_access(), "providers": sorted({agent["runtime"] for agent in crew} | ({agents.default_provider()} if seen and seen["new"] else set())),
        "beside": [other["name"] for other in others if same and os.path.normcase(_place(other)[1]) == same and worker_book.together(form, other)],
    }


def _summary(worker: dict[str, Any], one: dict[str, Any], now: float, zone: Any) -> dict[str, Any]:
    form = worker["live"] or worker["draft"]
    coming = worker_book.coming(form, now, zone=zone)
    return {
        **{key: worker[key] for key in ("id", "on", "off")}, "changed": bool(worker["live"] and worker["draft"]),
        "fresh": not worker["live"],  # it was never on
        "mark": worker_book.mark(worker["draft"] or worker["live"]),  # of what would be switched on
        "name": form["name"], "flow": form["flow"] and form["flow"]["name"], "flow_id": form["flow"] and form["flow"]["id"],
        "project": form["project"], "group": form["group"], "place": _place(form)[0],
        "schedule": worker_book.schedule_text(form), "next": [worker_book.slot_text(slot.name) for slot in coming], "due": coming[0].at if coming else None,
        "last": _shown(one["shifts"][-1]) if one["shifts"] else None, "waits": any(shift["state"] == "waits" for shift in one["shifts"]),
    }


def overview() -> dict[str, Any]:
    with LOCK:
        kept, state = book(), _load()
        _refresh(state)
    now = rota.now()
    return {
        "workers": [_summary(worker, state.get(worker["id"]) or {"shifts": []}, now, rota.zone) for worker in worker_book.all_workers(kept)],
        "removed": worker_book.removed(kept),
        "rota": {"here": bool(rota.lock), "looked": rota.looked, "late": bool(rota.lock and rota.looked) and now - rota.looked > LATE},
    }


def detail(worker_id: str) -> dict[str, Any]:
    with LOCK:
        kept, state = book(), _load()
        _refresh(state)
    worker = worker_book.find(kept, worker_id)
    if not worker:
        raise worker_book.WorkerError("This worker no longer exists.")
    one, flow, now = state.get(worker_id) or {"shifts": []}, ((worker["draft"] or worker["live"])["flow"] or {}), rota.now()
    newest = flow_book.find(agents.flows_book(), flow["id"]) if flow else None
    others = [other["live"] for other in worker_book.all_workers(kept) if other["on"] and other["id"] != worker_id]
    return {
        **_summary(worker, one, now, rota.zone), **{key: worker[key] and _card(worker[key], now, rota.zone, others) for key in ("live", "draft")},
        "shifts": [_shown(shift) for shift in reversed(one["shifts"])],
        "newer": bool(newest and newest["version"] != flow["version"]),  # its flow was changed since
    }


def troubled() -> list[dict[str, str]]:
    """The workers that were switched off because they failed. They need the user until they are switched on or off again."""
    return [{"id": worker["id"], "name": (worker["live"] or worker["draft"])["name"]} for worker in worker_book.all_workers(book()) if worker["off"] == "failed"]


def news() -> list[dict[str, Any]]:
    """What happened to workers that no chat shows, for the user's other devices. See notices.py. new: just now."""
    now, out, events = rota.now(), [], rota.events
    known = {worker["id"]: worker for worker in worker_book.all_workers(book())}
    for worker_id, worker in known.items():
        if worker["off"] == "failed":
            at = max((event["at"] for event in events if (event["worker"], event["what"]) == (worker_id, "failed")), default=0)
            out.append({"worker": worker_id, "key": f"failed:{worker['since']}", "text": f"Switched off, because {BAD} shifts in a row failed.", "needed": True, "chat": "", "new": now - at < JUST_NOW})
    for event in events:
        if event["what"] == "failed" or event["worker"] not in known or now - event["at"] >= TOLD:
            continue
        when = worker_book.slot_text(event["slot"])
        text = (
            f"The shift of {when} didn't start, because the one before isn't over yet." if event["what"] == "busy"
            else f"Missed the shift of {when}." if event["n"] == 1 else f"Missed {event['n']} shifts, the last one on {when}."
        )
        out.append({"worker": event["worker"], "key": f"{event['what']}:{event['slot']}", "text": text, "needed": False, "chat": event["chat"], "new": now - event["at"] < JUST_NOW})
    return [{**item, "title": (known[item["worker"]]["live"] or known[item["worker"]]["draft"])["name"]} for item in out]


def _checked(data: Any, project: str | None, group: str, old: dict[str, Any] | None, fresh: bool) -> dict[str, Any]:
    """What was written, in the form that is kept. fresh: take the flow as it is now, not the worker's copy of it."""
    if group:
        project = agents.main_folder(group)
    folder = str(agents.check_folder(project)) if project else None
    kept = None if fresh or not old else (old["draft"] or old["live"])["flow"]  # as on the page, where a change that waits comes first
    return worker_book.check(data, rota.now(), agents.flows_book(), folder, group, kept, rota.zone)


def save(data: Any, project: str | None, group: str, worker_id: str = "", fresh: bool = False, seen: str | None = None, version: int | None = None) -> dict[str, Any]:
    """What the user wrote on the page. seen: what they changed, see worker_book.same. version: with fresh, the one of the flow that they saw."""
    old = worker_book.find(book(), worker_id) if worker_id else None
    if old:
        worker_book.same(old["draft"] or old["live"], seen)
    form = _checked(data, project, group, old, fresh)
    if fresh and form["flow"] and version not in (None, form["flow"]["version"]):
        raise worker_book.WorkerError(f"The flow {form['flow']['name']} was changed just now. Look at it again first.")
    return detail(change(worker_book.save, form, worker_id, by_user=True, now=rota.now())["id"])


# --- by talking ---------------------------------------------------------------------


def _here(chat_id: str) -> tuple[str | None, str]:
    """The project of this chat, and its id if it has several folders."""
    chat = chats.get_chat(chat_id)
    return chat.get("project"), chat["group"] if agents.find_project(agents.load_config(), chat.get("group")) else ""


def _job(form: dict[str, Any]) -> str:
    return f"the flow {form['flow']['id']}" if form["flow"] else "a task"


def guide(chat_id: str, worker_id: str = "") -> str:
    """The master's WORKERS: how to write one, and which there are."""
    now, (project, group), kept = datetime.fromtimestamp(rota.now(), rota.zone), _here(chat_id), book()
    here, workers = _place({"project": project, "group": group})[0], worker_book.all_workers(kept)
    out = [worker_book.GUIDE, f"On the user's computer it is {worker_book.DAY_NAMES[now.weekday()]}, {now:%Y-%m-%d %H:%M}. This chat {f'works in the project {here}' if here else 'has no project'}."]
    out.append("The saved flows: " + ("; ".join(f"{flow['id']} ({flow['name']}{', needs a project' if flow.get('project') else ''})" for flow in flow_book.all_flows(agents.flows_book())) or "none") + ".")
    if one := worker_book.find(kept, worker_id) if worker_id else None:
        form = one["draft"] or one["live"]
        state = "off" if not one["on"] else "on, and this change to it waits for the user" if one["draft"] else "on"
        written = {"id": worker_id, **{key: value for key, value in worker_book.write(form).items() if key != "tell"}}
        out.append(f"The worker {form['name']} is {state}. It works in {_place(form)[0] or 'no project'}. This is how it is written:\n{json.dumps(written, indent=1, ensure_ascii=False)}")
        return "\n\n".join(out)
    if worker_id:
        out.append(f"There is no worker with the id {worker_id}.")
    rows = [(one, one["live"] or one["draft"]) for one in workers]
    out.append("The workers so far:\n" + ("\n".join(
        f"- {one['id']}: {form['name']}, {'on' if one['on'] else 'off'}{', a change waits for the user' if one['live'] and one['draft'] else ''}. {worker_book.schedule_text(form)}, {_job(form)}, {_place(form)[0] or 'no project'}." for one, form in rows
    ) or "none"))
    return "\n\n".join(out)


def prepare(chat_id: str, text: str) -> str:
    """The master's SAVEWORKER. Nothing it writes ever starts by itself before the user has pressed. The chat shows it as a card."""
    try:
        data = flow_book.read(text, "worker")
        worker_id, place, fresh = (data.pop(key, None) for key in ("id", "place", "new_flow"))
        old = worker_book.find(book(), str(worker_id)) if worker_id else None
        if worker_id and not old:
            raise worker_book.WorkerError(f"There is no worker with the id {worker_id}. Leave \"id\" out for a new one.")
        if place not in (None, "", "here", "none"):
            raise worker_book.WorkerError("\"place\" can be \"here\", for the project of this chat, or \"none\".")
        if fresh not in (None, True, False):
            raise worker_book.WorkerError("\"new_flow\" can be true or false.")
        before = old and (old["draft"] or old["live"])
        where = (None, "") if place == "none" else _here(chat_id) if place == "here" or not before else (before["project"], before["group"])
        if before:
            data.setdefault("tell", before["tell"])
        # A worker that was never on has no flow yet that the user has pressed on.
        form = _checked(data, *where, old, bool(fresh) or not (old and old["live"]))
        if old and old["live"] == form:
            if old["draft"]:
                change(worker_book.drop_draft, old["id"])
            return f"The worker {form['name']} is like that already{', so the change that waited is dropped' if old['draft'] else ''}. It is {'on' if old['on'] else 'off'}."
        made = change(worker_book.save, form, old["id"] if old else "")
    except (flow_book.FlowError, worker_book.WorkerError, agents.AgentError) as exc:
        return f"The worker was not saved:\n{exc}\n\nPut that right, and send {agents.command_name('saveworker')} again with the whole worker."
    result = f"Prepared {'a change to ' if made['on'] else ''}the worker {form['name']}."
    chats.append_event(chat_id, "note", "master", result, worker={"id": made["id"], "name": form["name"]})
    times = " · ".join(worker_book.slot_text(slot.name) for slot in worker_book.coming(form, rota.now(), zone=rota.zone))
    waits = (
        "It is on, and goes on as before until the user accepts the change. They see what would be different on a card above your answer, with the button Use the change"
        if made["on"] else "It is off. Only the user can switch it on, and they see it as a card above your answer, with the button Switch on"
    )
    return (
        f"{result} Its id is {made['id']}. {worker_book.schedule_text(form)}. The next times would be {times}. {waits}. So don't repeat all of it. "
        "Tell them in a sentence or two what it does and when, what you assumed, and that they have to press that button."
    )


def keeping(flow: dict[str, Any]) -> str:
    """For the master, who has changed this flow: which workers still have it as it was."""
    forms = [(one["id"], one["draft"] or one["live"]) for one in worker_book.all_workers(book())]
    if not (old := [f"{form['name']} ({worker_id})" for worker_id, form in forms if form["flow"] and form["flow"]["id"] == flow["id"] and form["flow"]["version"] != flow["version"]]):
        return ""
    return (
        f" These scheduled workers use this flow, and keep it as it was: {', '.join(old)}. If the user wants the change there, too, look at each with "
        f"{agents.command_name('workers')} and its id, and send it again with {agents.command_name('saveworker')} and \"new_flow\": true. Otherwise tell them."
    )


def flow_is_gone(flow_id: str) -> None:
    """The user deleted a flow, so the workers that use it stop."""
    for worker in worker_book.all_workers(book()):
        if worker["on"] and (worker["live"]["flow"] or {}).get("id") == flow_id:
            change(worker_book.turn_off, worker["id"], "flow")
