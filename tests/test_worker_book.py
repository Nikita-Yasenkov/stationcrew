"""Scheduled workers: their times are right in every time zone and at every change of the clock, and only what the user switched on runs."""

from __future__ import annotations

import copy
import json
import os
import random
import subprocess
import sys
import unittest
from datetime import date, datetime, timedelta, timezone, tzinfo
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stationcrew import flow_book, worker_book  # noqa: E402

SEED = int(os.environ.get("WORKER_SEED") or 7)
MANY = int(os.environ.get("WORKER_MANY") or 150)
WEEKDAYS = list(worker_book.DAYS[:5])


class Zone(tzinfo):
    """A made-up time zone: its first offset in minutes, and when the clock was changed, in UTC. Windows brings no named ones for Python."""

    def __init__(self, first: int, *changes: tuple[str, int]) -> None:
        self.first = timedelta(minutes=first)
        self.changes = [(datetime.fromisoformat(when), timedelta(minutes=offset)) for when, offset in changes]

    def utcoffset(self, when: datetime | None) -> timedelta:
        wall, now = when.replace(tzinfo=None, fold=0), self.first
        for change, offset in self.changes:
            if wall >= change + (min if when.fold else max)(now, offset):
                now = offset
        return now

    def fromutc(self, when: datetime) -> datetime:
        utc, before, now = when.replace(tzinfo=None), self.first, self.first
        for change, offset in self.changes:
            if utc >= change:
                before, now = now, offset
        wall = utc + now
        twice = any(change <= utc < change + (before - now) for change, offset in self.changes if offset == now and before > now)
        return wall.replace(tzinfo=self, fold=int(twice))

    def dst(self, when: datetime | None) -> None:
        return None  # strftime asks for it


UTC = timezone.utc
CHICAGO = Zone(-360, ("2027-03-14T08:00", -300), ("2027-11-07T07:00", -360))
BERLIN = Zone(60, ("2027-03-28T01:00", 120), ("2027-10-31T01:00", 60))
SAMOA = Zone(-600, ("2011-12-30T10:00", 840))  # 30 December 2011 didn't exist there


def at(text: str, zone: tzinfo = UTC, fold: int = 0) -> float:
    return datetime.fromisoformat(text).replace(tzinfo=zone, fold=fold).timestamp()


def clock(when: float, zone: tzinfo = UTC) -> str:
    return f"{datetime.fromtimestamp(when, zone):%Y-%m-%d %H:%M}"


def plan(*times: str, days: list[str] | None = None, date: str = "") -> dict:
    return {"name": "x", "flow": None, "task": "x", "days": [] if date else days or list(worker_book.DAYS), "times": sorted(times), "date": date, "tell": "always"}


NOW = at("2026-12-30 10:00")  # a Wednesday
MAIL = {"name": "Morning mail", "task": "Sort today's mail.", "days": WEEKDAYS, "times": ["08:00"], "tell": "news"}


def check(data: object, now: float = NOW, flows: dict | None = None, **more: object) -> dict:
    return worker_book.check(data, now, flows or {}, zone=UTC, **more)


def wrong(data: object, **more: object) -> str:
    try:
        check(data, **more)
    except worker_book.WorkerError as exc:
        return str(exc)
    raise AssertionError(f"nothing was wrong with {data}")


class CalendarTests(unittest.TestCase):
    def coming(self, worker: dict, now: str, count: int = 3, zone: tzinfo = UTC) -> list[str]:
        return [slot.name for slot in worker_book.coming(worker, at(now, zone), count, zone)]

    def due(self, worker: dict, since: str, now: str, zone: tzinfo = UTC) -> list[tuple[str, str]]:
        return [(slot.name, slot.skip) for slot in worker_book.due(worker, at(since, zone), at(since, zone), at(now, zone), set(), zone)]

    def test_what_comes_next(self) -> None:
        self.assertEqual(self.coming(plan("08:00", days=WEEKDAYS), "2026-12-30 10:00"), ["2026-12-31 08:00", "2027-01-01 08:00", "2027-01-04 08:00"])
        self.assertEqual(self.coming(plan("08:00", "17:30"), "2026-12-31 08:00"), ["2026-12-31 17:30", "2027-01-01 08:00", "2027-01-01 17:30"])  # one that is now isn't next
        self.assertEqual(self.coming(plan("00:00", days=["mon"]), "2026-12-30 10:00", 5), ["2027-01-04 00:00", "2027-01-11 00:00", "2027-01-18 00:00", "2027-01-25 00:00", "2027-02-01 00:00"])
        self.assertEqual(self.coming(plan("08:00", days=["tue"]), "2028-02-25 10:00", 2), ["2028-02-29 08:00", "2028-03-07 08:00"])
        once = plan("02:00", "04:00", date="2027-01-05")
        self.assertEqual(self.coming(once, "2026-12-30 10:00"), ["2027-01-05 02:00", "2027-01-05 04:00"])
        self.assertEqual(self.coming(once, "2027-01-05 03:00"), ["2027-01-05 04:00"])
        self.assertEqual(self.coming(once, "2027-01-05 04:00"), [])

    def test_what_is_due(self) -> None:
        daily = plan("08:00", "12:00", "16:00")
        self.assertEqual(self.due(daily, "2026-12-30 08:00", "2026-12-30 11:59"), [])
        self.assertEqual(self.due(daily, "2026-12-30 08:00", "2026-12-30 12:00"), [("2026-12-30 12:00", "")])
        # Several were missed: one start makes up for them, and those of other days are over.
        self.assertEqual(self.due(daily, "2026-12-29 12:00", "2026-12-30 13:00"), [("2026-12-29 16:00", "day"), ("2026-12-30 08:00", "later"), ("2026-12-30 12:00", "")])
        # Friday's isn't made up on Saturday.
        self.assertEqual(self.due(plan("08:00", days=WEEKDAYS), "2026-12-31 08:00", "2027-01-02 09:00"), [("2027-01-01 08:00", "day")])
        # The day is over at midnight, even if that is only ten minutes later.
        late = plan("23:50")
        self.assertEqual(self.due(late, "2026-12-30 23:50", "2026-12-31 23:59"), [("2026-12-31 23:50", "")])
        self.assertEqual(self.due(late, "2026-12-30 23:50", "2027-01-01 00:00"), [("2026-12-31 23:50", "day")])
        self.assertEqual(self.due(plan("00:00"), "2026-12-31 00:00", "2027-01-01 00:00"), [("2027-01-01 00:00", "")])
        # Two weeks away, and a clock that was set back.
        self.assertEqual([skip for _, skip in self.due(plan("08:00"), "2026-12-16 08:00", "2026-12-30 09:00")], ["day"] * 13 + [""])
        self.assertEqual(self.due(daily, "2026-12-30 08:00", "2026-12-20 09:00"), [])

    def test_the_clock_goes_forward(self) -> None:
        for zone, day in ((CHICAGO, "2027-03-14"), (BERLIN, "2027-03-28")):
            worker = plan("02:30", "03:00", "08:00")
            found = worker_book.slots(worker, at(f"{day} 00:00", zone), at(f"{day} 23:00", zone), zone)
            self.assertEqual([(slot.name[11:], clock(slot.at, zone)[11:]) for slot in found], [("03:00", "03:00"), ("02:30", "03:30"), ("08:00", "08:00")])
            self.assertEqual(self.due(plan("02:30"), f"{day} 00:00", f"{day} 03:29", zone), [])
            self.assertEqual(self.due(plan("02:30"), f"{day} 00:00", f"{day} 03:30", zone), [(f"{day} 02:30", "")])

    def test_the_clock_goes_back(self) -> None:
        for zone, day, twice in ((CHICAGO, "2027-11-07", "01:30"), (BERLIN, "2027-10-31", "02:30")):
            first, second = at(f"{day} {twice}", zone), at(f"{day} {twice}", zone, fold=1)
            self.assertEqual((second - first, clock(first, zone), clock(second, zone)), (3600, f"{day} {twice}", f"{day} {twice}"))
            worker = plan(twice)
            self.assertEqual([slot.at for slot in worker_book.slots(worker, at(f"{day} 00:00", zone), at(f"{day} 23:00", zone), zone)], [first])
            self.assertEqual(worker_book.due(worker, at(f"{day} 00:00", zone), first, second, {f"{day} {twice}"}, zone), [])

    def test_a_day_that_does_not_exist(self) -> None:
        since = at("2011-12-29 18:00", SAMOA)
        found = worker_book.due(plan("08:00", "18:00"), since, since, at("2011-12-31 20:00", SAMOA), set(), SAMOA)
        self.assertEqual([(slot.name, slot.skip) for slot in found if not slot.skip], [("2011-12-31 18:00", "")])
        self.assertEqual({slot.name: slot.skip for slot in found if slot.skip}, {"2011-12-30 08:00": "day", "2011-12-30 18:00": "day", "2011-12-31 08:00": "later"})

    def test_switching_on_begins_now(self) -> None:
        worker, nine = plan("08:00", "12:00"), at("2026-12-30 09:00")
        self.assertEqual(worker_book.due(worker, nine, nine, at("2026-12-30 11:00"), set(), UTC), [])
        self.assertEqual([slot.name for slot in worker_book.due(worker, nine, nine, at("2026-12-30 13:00"), set(), UTC)], ["2026-12-30 12:00"])

    def test_a_flight(self) -> None:
        begin = at("2026-12-20 12:00")

        def due(worker: dict, settled: float, now: float, zone: tzinfo, *days: str) -> list[tuple[str, str]]:
            known = {f"{day} {time}" for day in days for time in ("08:00", "12:00")}
            return [(slot.name, slot.skip) for slot in worker_book.due(worker, begin, settled, now, known, zone)]

        # To the west it is 8:00 again on the same day. That one was already.
        berlin, chicago = at("2026-12-30 08:00", BERLIN), at("2026-12-30 08:00", CHICAGO)
        self.assertEqual(due(plan("08:00"), berlin, chicago, CHICAGO, "2026-12-29", "2026-12-30"), [])
        self.assertEqual(due(plan("08:00"), berlin, chicago + 86400, CHICAGO, "2026-12-29", "2026-12-30"), [("2026-12-31 08:00", "")])
        # To the east the clock jumps over 8:00. It is still that day, so it is made up.
        self.assertEqual(due(plan("08:00"), at("2026-12-29 08:00", CHICAGO), at("2026-12-30 06:00", CHICAGO), BERLIN, "2026-12-28", "2026-12-29"), [("2026-12-30 08:00", "")])
        # The 8:00 of Chicago is later than the 12:00 of Berlin, which nobody has dealt with.
        known = {"2026-12-29 08:00", "2026-12-29 12:00", "2026-12-30 08:00"}
        found = worker_book.due(plan("08:00", "12:00"), begin, chicago, at("2026-12-30 18:00", BERLIN), known, BERLIN)
        self.assertEqual([(slot.name, slot.skip) for slot in found], [("2026-12-30 12:00", "")])

    def test_every_slot_in_every_zone(self) -> None:
        """Against another way to find them: look at the clock every minute, and note what it shows for the first time."""
        dice = random.Random(SEED)
        for n in range(MANY):
            with self.subTest(seed=SEED, n=n):
                offsets = [dice.randrange(-720, 841, 15)]
                start, changes = datetime(2027, dice.randint(1, 12), dice.randint(1, 28)), []
                for hours in sorted(dice.sample(range(30, 130), dice.randint(0, 2))):
                    if not changes or hours - changes[-1][2] > 26:
                        offsets.append(offsets[-1] + dice.choice([-60, 60, -30, 30, 120, -120]))
                        changes.append(((start + timedelta(hours=hours)).isoformat(), offsets[-1], hours))
                zone = Zone(offsets[0], *[(when, offset) for when, offset, _ in changes])
                times = {f"{dice.randrange(24):02}:{dice.choice([0, 15, 30, 45]):02}" for _ in range(dice.randint(1, 6))}
                worker = plan(*times, days=[day for day in worker_book.DAYS if dice.random() < 0.7] or ["sun"])
                begin = start.replace(tzinfo=UTC).timestamp()
                shown: dict[str, float] = {}
                before = datetime.fromtimestamp(begin, zone).replace(tzinfo=None, fold=0)
                for minute in range(1, 7 * 24 * 60 + 1):
                    now = begin + minute * 60
                    wall = datetime.fromtimestamp(now, zone).replace(tzinfo=None, fold=0)
                    left_out = wall - before > timedelta(minutes=1)
                    for late in range(int((wall - before).total_seconds()) // 60 - 1, -1, -1) if left_out else [0]:
                        missing = wall - timedelta(minutes=late)
                        name = f"{missing:%Y-%m-%d %H:%M}"
                        if name[11:] in times and worker_book.DAYS[missing.weekday()] in worker["days"]:
                            # What the clock leaves out comes later by as much as it jumps.
                            jump = int((wall - before).total_seconds()) // 60 - 1
                            shown.setdefault(name, now + (jump - late) * 60 if left_out and late else now)
                    before = wall
                end = begin + 7 * 24 * 3600
                found = {slot.name: slot.at for slot in worker_book.slots(worker, begin, end, zone)}
                self.assertEqual(found, {name: when for name, when in shown.items() if when <= end})

    def test_looking_at_any_moment(self) -> None:
        """Asleep, off, or awake: every slot is dealt with once, at most one starts at a time, and only on its own day."""
        dice = random.Random(SEED + 1)
        for n in range(MANY):
            with self.subTest(seed=SEED, n=n):
                zone = dice.choice([CHICAGO, BERLIN, UTC])
                worker = plan(*{f"{dice.randrange(24):02}:{dice.randrange(60):02}" for _ in range(dice.randint(1, 5))}, days=[day for day in worker_book.DAYS if dice.random() < 0.7] or ["mon"])
                begin = settled = now = at(dice.choice(["2027-03-10 12:00", "2027-10-28 12:00", "2027-11-04 12:00", "2026-12-29 12:00"]), zone)
                seen: list[str] = []
                while now < begin + 9 * 86400:
                    now += dice.choice([20, 20, 600, 3600, 30000, 100000, 300000]) * dice.random()
                    if dice.random() < 0.1:
                        zone = dice.choice([CHICAGO, BERLIN, UTC])
                    found = worker_book.due(worker, begin, settled, now, set(seen), zone)
                    starts = [slot for slot in found if not slot.skip]
                    self.assertLessEqual(len(starts), 1)
                    self.assertTrue(all(slot.name[:10] == clock(now, zone)[:10] and slot is found[-1] and slot.at <= now for slot in starts))
                    self.assertTrue(all(worker_book.DAYS[date.fromisoformat(slot.name[:10]).weekday()] in worker["days"] for slot in found))
                    seen += [slot.name for slot in found]
                    settled = max(settled, found[-1].at) if found else settled
                self.assertEqual(len(seen), len(set(seen)))
                # Nothing is left out on the days that lie wholly in between, wherever the computer went.
                first, last = date.fromisoformat(clock(begin, zone)[:10]) + timedelta(days=2), date.fromisoformat(clock(now, zone)[:10]) - timedelta(days=2)
                for day in (first + timedelta(days=n) for n in range((last - first).days + 1)):
                    if worker_book.DAYS[day.weekday()] in worker["days"]:
                        self.assertLessEqual({f"{day} {time}" for time in worker["times"]}, set(seen))

    def test_two_at_the_same_minute(self) -> None:
        make = lambda days="", day="", *times: {"days": days.split(), "date": day, "times": list(times)}  # noqa: E731
        for one, other, expected in (
            (make("mon tue", "", "08:00", "17:00"), make("tue wed", "", "17:00"), True), (make("mon tue", "", "08:00"), make("tue wed", "", "08:01"), False), (make("mon", "", "08:00"), make("tue", "", "08:00"), False),
            (make("wed", "", "08:00"), make("", "2026-12-30", "08:00"), True), (make("thu", "", "08:00"), make("", "2026-12-30", "08:00"), False),
            (make("", "2026-12-30", "08:00"), make("", "2026-12-30", "08:00"), True), (make("", "2026-12-23", "08:00"), make("", "2026-12-30", "08:00"), False),
        ):
            self.assertEqual((worker_book.together(one, other), worker_book.together(other, one)), (expected, expected), (one, other))

    def test_the_computers_own_zone(self) -> None:
        """Without a zone the computer's counts, also after it was changed. In a process of its own, because the zone belongs to all of it."""
        code = """
import os, sys
sys.path.insert(0, sys.argv[1])
from datetime import datetime
from stationcrew import worker_book as book
worker = {"date": "", "days": list(book.DAYS), "times": ["01:30", "02:30", "08:00"]}
def show(day):
    begin = datetime.fromisoformat(f"{day} 00:00").timestamp()
    print(*[int(slot.at - begin) // 60 for slot in book.slots(worker, begin, begin + 86000)])
noon = lambda day: datetime.fromisoformat(f"{day} 12:00").astimezone().utcoffset()
# Windows takes the days when the clock changes from its own settings, whatever TZ says. GitHub's computers have none.
changes = os.name != "nt" or noon("2027-03-13") != noon("2027-03-14")
os.environ["TZ"] = "CST6CDT" if os.name == "nt" else "CST6CDT,M3.2.0/2,M11.1.0/2"
book.fresh_zone()
show("2027-01-10")
print(changes)
if changes:
    show("2027-03-14")
    show("2027-11-07")
now = 1798650000.0
print(datetime.fromtimestamp(now))
os.environ["TZ"] = "TST-9"
book.fresh_zone()
print(datetime.fromtimestamp(now), book.coming(worker, now, 1)[0].name)
"""
        done = subprocess.run([sys.executable, "-c", code, str(ROOT)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        winter, changes, *days, before, after = done.stdout.splitlines()
        self.assertEqual((winter, before, after), ("90 150 480", "2026-12-30 11:00:00", "2026-12-31 02:00:00 2026-12-31 02:30"))
        if sys.platform != "win32":
            self.assertEqual(changes, "True")
        # In spring, 2:30 is 3:30, and both 8:00 are an hour nearer to midnight. In autumn, 1:30 is the first of two.
        self.assertEqual(days, ["90 150 420", "90 210 540"] if changes == "True" else [])


class WordsTests(unittest.TestCase):
    def test_a_schedule_in_words(self) -> None:
        for worker, says in (
            (plan("08:00", days=WEEKDAYS), "Every weekday at 8:00"), (plan("08:00", "12:00", "17:30"), "Every day at 8:00, 12:00 and 17:30"),
            (plan("00:05", days=["sat", "sun"]), "Every Saturday and Sunday at 0:05"), (plan("10:00", days=["fri"]), "Every Friday at 10:00"),
            (plan("02:00", date="2027-01-05"), "Once, on Tuesday 5 January 2027, at 2:00"),
        ):
            self.assertEqual(worker_book.schedule_text(worker), says)
        self.assertEqual((worker_book.slot_text("2026-12-31 08:00"), worker_book.day_text("2027-01-01 17:30")), ("Thu 31 Dec, 8:00", "Fri 1 Jan"))


class WritingTests(unittest.TestCase):
    def test_what_is_written_comes_back(self) -> None:
        for data in (MAIL, {"name": "Tonight", "task": "Build it.", "times": ["02:00"], "date": "2026-12-31", "tell": "always"}, {**MAIL, "task": "An idea", "flow": "build"}):
            worker = check(data, project="C:/shop")
            self.assertEqual(worker_book.write(worker), data)
            self.assertEqual(check(json.loads(json.dumps(worker_book.write(worker))), project="C:/shop"), worker)

    def test_other_ways_to_write_it(self) -> None:
        worker = check({"name": " Morning \n mail ", "task": "Sort.\nThen list.", "days": ["Friday", "MON", "wed"], "times": ["17:30", "8:00"]})
        self.assertEqual((worker["name"], worker["task"], worker["days"], worker["times"], worker["tell"]), ("Morning mail", "Sort.\nThen list.", ["mon", "wed", "fri"], ["08:00", "17:30"], "always"))
        worker = check({**MAIL, "id": "morning-mail", "days": "mon", "times": "8:00"})
        self.assertEqual((worker["days"], worker["times"], "id" in worker), (["mon"], ["08:00"], False))

    def test_everything_that_is_wrong_is_said_at_once(self) -> None:
        said = wrong({"name": "", "every": 5, "days": ["someday"], "times": ["25:00"], "tell": "never"})
        self.assertEqual(len(said.splitlines()), 6, said)
        for part in ('I don\'t know "every"', '"name" is missing', "needs a job", '"someday" is no day', '"25:00" is no time', '"tell" can be always or news'):
            self.assertIn(part, said)

    def test_what_is_wrong(self) -> None:
        once = {"name": "x", "task": "x", "times": ["09:00"]}
        for data, says in (
            ({**once}, 'needs "days", or a "date"'), ({**once, "days": []}, "list of short texts"), ({**once, "days": ["mon"], "date": "2027-01-05"}, "not both"),
            ({"name": "x", "task": "x", "days": ["mon"]}, '"times" is missing'), ({**once, "days": ["mon"], "times": []}, "list of short texts"), ({**once, "days": ["mon"], "times": [8]}, "list of short texts"),
            *(({**once, "days": ["mon"], "times": [time]}, "is no time") for time in ("8", "8:0", "24:00", "8:60", "08:00:00", "8 am", "-1:00", "٠٨:٠٠")),
            ({**once, "days": ["mon"], "times": [f"{n // 60:02}:{n % 60:02}" for n in range(25)]}, "24 times a day at most"),
            *(({**once, "date": day}, "is no date") for day in ("tomorrow", "2027-02-30", "2027-1-5", "20270105", "2027-W01-1", "05.01.2027")),
            ({**once, "date": "2026-12-29"}, "2026-12-29 is over. Today is 2026-12-30"), ({**once, "date": "0001-01-01"}, "is over"), ({**once, "date": "9999-12-31"}, "too far away"),
            ({**once, "date": "2026-12-30"}, "2026-12-30 at 9:00 is over"), ({**MAIL, "task": " "}, '"task" has to be a text'), ({**MAIL, "task": 5}, '"task" has to be a text'),
        ):
            self.assertIn(says, wrong(data), data)
        self.assertEqual(check({**once, "date": "2026-12-30", "times": ["09:00", "11:00"]})["times"], ["09:00", "11:00"])  # one is still to come
        for data in ([], "x", None, 3):
            self.assertIn("one JSON object", wrong(data))

    def test_a_flow_as_the_job(self) -> None:
        book: dict = {}
        flow = flow_book.save(book, flow_book.check({"name": "Tidy", "ask": "Which folder?", "steps": [{"name": "Tidy", "agent": "planner", "does": "Tidy up."}]}, {"planner"}))
        data = {**MAIL, "flow": "tidy", "task": "Downloads"}
        self.assertIn("no flow with the id other. There are tidy, build", wrong({**data, "flow": "other"}, flows=book))
        self.assertIn('"Which folder?"', wrong({key: value for key, value in data.items() if key != "task"}, flows=book))
        self.assertIn("so the worker needs one, too", wrong({**data, "flow": "build"}, flows=book))
        worker = check(data, flows=book)
        self.assertEqual(worker["flow"], flow)
        # The worker has its own copy, also when only its time is changed later.
        flow_book.rename(book, "tidy", "Tidy up")
        self.assertEqual((worker["flow"]["name"], worker["flow"]["version"]), ("Tidy", 1))
        self.assertEqual(check({**data, "times": ["09:00"]}, flows=book, kept=worker["flow"])["flow"], flow)
        self.assertEqual(check(data, flows=book)["flow"]["version"], 2)
        flow_book.remove(book, "tidy")
        self.assertEqual(check(data, flows=book, kept=worker["flow"])["flow"], flow)

    def test_nonsense_is_never_an_error_of_ours(self) -> None:
        dice = random.Random(SEED)
        odd = [None, "", " ", 0, -1, True, [], {}, [None], [[]], {"a": 1}, "mon", ["mon", "mon"], "08:00", "2027-01-05", "build", "x" * 300, 1e400]
        for _ in range(MANY * 10):
            data = copy.deepcopy(MAIL)
            for _ in range(dice.randint(1, 4)):
                data[dice.choice([*worker_book.WORKER_KEYS, "odd"])] = copy.deepcopy(dice.choice(odd))
            try:
                worker = check(data, project=dice.choice([None, "C:/shop"]))
            except worker_book.WorkerError as exc:
                self.assertTrue(str(exc))
                continue
            self.assertEqual(check(worker_book.write(worker), project="C:/shop"), {**worker, "project": "C:/shop"})
            self.assertTrue(worker_book.schedule_text(worker) and worker_book.coming(worker, NOW, zone=UTC))


class BookTests(unittest.TestCase):
    def setUp(self) -> None:
        self.book: dict = {}
        self.mail = check(MAIL)
        self.later = check({**MAIL, "times": ["09:00"]})

    def test_only_the_user_switches_on(self) -> None:
        made = worker_book.save(self.book, self.mail)
        self.assertEqual(made, {"id": "morning-mail", "on": False, "since": 0.0, "off": "", "live": None, "draft": self.mail})
        on = worker_book.turn_on(self.book, "morning-mail", NOW, UTC)
        self.assertEqual(on, {"id": "morning-mail", "on": True, "since": NOW, "off": "", "live": self.mail, "draft": None})
        # A change waits, and the worker goes on as before.
        changed = worker_book.save(self.book, self.later, "morning-mail")
        self.assertEqual((changed["on"], changed["since"], changed["live"], changed["draft"]), (True, NOW, self.mail, self.later))
        self.assertEqual(worker_book.drop_draft(self.book, "morning-mail")["draft"], None)
        worker_book.save(self.book, self.later, "morning-mail")
        self.assertEqual(worker_book.turn_on(self.book, "morning-mail", NOW, UTC)["live"], self.later)
        # The user's own change on the page is a press, too, but doesn't switch on what is off.
        pressed = worker_book.save(self.book, self.mail, "morning-mail", by_user=True, now=NOW + 60)
        self.assertEqual((pressed["live"], pressed["since"]), (self.mail, NOW + 60))
        worker_book.turn_off(self.book, "morning-mail")
        off = worker_book.save(self.book, self.later, "morning-mail", by_user=True, now=NOW + 90)
        self.assertEqual((off["on"], off["since"], off["live"], off["draft"]), (False, NOW + 60, self.mail, self.later))

    def test_why_it_is_off_and_since_when_it_is_on(self) -> None:
        worker_book.save(self.book, self.mail)
        worker_book.turn_on(self.book, "morning-mail", NOW, UTC)
        self.assertEqual(worker_book.begin_again(self.book, "morning-mail", NOW - 60)["since"], NOW - 60)
        off = worker_book.turn_off(self.book, "morning-mail", "failed")
        self.assertEqual((off["on"], off["off"]), (False, "failed"))
        on = worker_book.turn_on(self.book, "morning-mail", NOW, UTC)
        self.assertEqual((on["on"], on["off"], on["since"]), (True, "", NOW))
        self.assertEqual(worker_book.turn_off(self.book, "morning-mail")["off"], "")  # that was the user

    def test_a_time_that_is_over_cannot_be_switched_on(self) -> None:
        worker_book.save(self.book, check({"name": "Tonight", "task": "x", "times": ["02:00"], "date": "2026-12-31"}))
        with self.assertRaisesRegex(worker_book.WorkerError, "is over"):
            worker_book.turn_on(self.book, "tonight", at("2026-12-31 02:00"), UTC)
        self.assertFalse(worker_book.find(self.book, "tonight")["on"])

    def test_deleting_and_bringing_back(self) -> None:
        worker_book.save(self.book, self.mail)
        worker_book.turn_on(self.book, "morning-mail", NOW, UTC)
        worker_book.remove(self.book, "morning-mail")
        self.assertEqual((worker_book.all_workers(self.book), worker_book.removed(self.book)), ([], [{"id": "morning-mail", "name": "Morning mail"}]))
        for work in (worker_book.turn_off, worker_book.remove, worker_book.drop_draft, lambda book, one: worker_book.begin_again(book, one, NOW)):
            with self.assertRaisesRegex(worker_book.WorkerError, "no longer exists"):
                work(self.book, "morning-mail")
        with self.assertRaisesRegex(worker_book.WorkerError, "no longer exists"):
            worker_book.turn_on(self.book, "morning-mail", NOW, UTC)
        self.assertEqual(worker_book.save(self.book, self.mail)["id"], "morning-mail-2")
        with self.assertRaisesRegex(worker_book.WorkerError, "already is a worker"):
            worker_book.restore(self.book, "morning-mail")
        worker_book.remove(self.book, "morning-mail-2")
        back = worker_book.restore(self.book, "morning-mail")
        self.assertEqual((back["on"], back["live"]), (False, self.mail))  # what was deleted never starts by itself again
        with self.assertRaisesRegex(worker_book.WorkerError, "no longer exists"):
            worker_book.restore(self.book, "morning-mail")

    def test_names(self) -> None:
        worker_book.save(self.book, self.mail)
        with self.assertRaisesRegex(worker_book.WorkerError, "already is a worker"):
            worker_book.save(self.book, {**self.mail, "name": "morning MAIL"})
        self.assertEqual(worker_book.save(self.book, {**self.mail, "name": "Evening mail"})["id"], "evening-mail")
        with self.assertRaisesRegex(worker_book.WorkerError, "already is a worker"):
            worker_book.save(self.book, self.mail, "evening-mail")
        worker_book.save(self.book, self.later, "morning-mail")  # its own name is no clash
        with self.assertRaisesRegex(worker_book.WorkerError, "no longer exists"):
            worker_book.save(self.book, self.mail, "nobody")

    def test_what_is_given_out_is_a_copy(self) -> None:
        worker_book.save(self.book, self.mail)["draft"]["days"].clear()
        worker_book.find(self.book, "morning-mail")["draft"]["times"].clear()
        self.mail["days"] = []
        self.assertEqual((self.book["morning-mail"]["draft"]["days"], self.book["morning-mail"]["draft"]["times"]), (WEEKDAYS, ["08:00"]))
        self.assertEqual(json.loads(json.dumps(self.book)), self.book)


if __name__ == "__main__":
    unittest.main()
