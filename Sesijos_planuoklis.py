"""Sesijos planuoklis | LIK IPTF

Veikia vietoje. Pirmą kartą programa nuskaito kolegijos „EduPage“ lenteles,
išsaugo kopiją jūsų kompiuteryje ir atveria sąsają naršyklėje. Jei duomenys
pasikeitė, spauskite „Atnaujinti iš „EduPage““. Šiame faile tvarkaraščio nėra.

Paleidimas sistemoje „Windows“ su „Python“ 3.10+ ir „Edge“ arba „Chrome“
    py -m pip install playwright pypdf
    py Sesijos_planuoklis.py

Jeigu nėra „Edge“ arba „Chrome“, papildomai vykdykite
    py -m playwright install chromium

Paskelbti egzaminai – lyginkite oficialias datas su siūlomomis.
Sesijos planavimas – nagrinėkite galimus egzaminus pagal paskaitų dalykus.
Programa nekeičia kolegijos tvarkaraščio. Sprendimus turi patvirtinti kolegija.
"""
from __future__ import annotations


# planner.py
"""Exam timetabling with hard resource constraints and local search (stdlib)."""

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, time, timedelta
import hashlib


DEFAULT_SLOTS = (
    ("08:00", "09:30"),
    ("12:00", "13:30"),
    ("15:30", "17:00"),
)


def _minute(value):
    try:
        parsed = time.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError(f"Neteisingas paros laikas: {value!r}.") from None
    if parsed.second or parsed.microsecond or parsed.tzinfo:
        raise ValueError(f"Laikas turi būti nurodytas valandomis ir minutėmis: {value}.")
    return parsed.hour * 60 + parsed.minute


def _date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError(f"Neteisinga data: {value!r}.") from None


def _positive(value, label):
    try:
        number = int(value)
    except (ValueError, TypeError):
        number = 0
    if number < 1 or str(number) != str(value).strip():
        raise ValueError(f"{label} turi būti teigiamas sveikasis skaičius.")
    return number


def _clean(value):
    return " ".join(str(value or "").split())


def _lesson_names(lesson, kind):
    """Prefer explicit lists for team teaching and lessons using several rooms."""
    plural = "teachers" if kind == "teacher" else "rooms"
    values = lesson.get(plural)
    if not isinstance(values, (list, tuple)) or not values:
        values = [lesson.get(kind)]
    names = {_clean(v) for v in values if isinstance(v, str) and _clean(v)}
    if kind == "room":
        placeholders = {"-", "–", "—", "nuotoliu", "nuotolinis", "nuotolinis mokymas",
                        "nuotolinė paskaita", "online", "remote"}
        names = {name for name in names if name.casefold() not in placeholders}
    return names


def _exam_id(group, subject):
    return hashlib.sha256(f"{group}\0{subject.casefold()}".encode()).hexdigest()[:20]


def _schedule_index(timetable):
    return {item["id"]: item for item in timetable.get("schedules", [])}


def study_timetable(timetable, study_kind):
    """Select a cohort; preserve the historical full-time experiment's room pool."""
    if study_kind == "all":
        return timetable
    schedules = _schedule_index(timetable)
    if study_kind not in {"regular", "part_time"}:
        raise ValueError("Neatpažinta studijų forma.")
    if not schedules and study_kind == "regular":
        return timetable  # Snapshots created before the first part-time import.
    selected = {i: s for i, s in schedules.items() if s["kind"] == study_kind}
    lessons = [row for row in timetable["lessons"] if row.get("schedule_id") in selected]
    included = {group for s in selected.values() for group in s.get("groups", [])}
    included.update(row["group"] for row in lessons)
    groups = [g for g in timetable["groups"] if g in included]
    if study_kind == "part_time" and selected:
        # Candidates come from the consultations; rooms and occupied time slots
        # are shared by both study forms and by existing assessment events.
        return {**timetable, "groups": groups, "candidate_schedule_ids": list(selected)}
    return {**timetable, "groups": groups, "schedules": list(selected.values()), "lessons": lessons}


def _class_blocks(lessons, dates, slots, anchor, schedules):
    monday = _date(anchor) if anchor else None
    if monday and monday.weekday() != 0:
        raise ValueError("A savaitės pradžia turi būti pirmadienis.")
    by_day = defaultdict(list)
    if monday:
        for day_value in dates:
            day = _date(day_value)
            week = "AB"[((day - monday).days // 7) % 2]
            by_day[week, day.weekday()].append(day_value)
    date_set = set(dates)
    windows = [(_minute(slot["start"]), _minute(slot["end"])) for slot in slots]
    blocks = set()
    for lesson in lessons:
        try:
            start, end = _minute(lesson["start"]), _minute(lesson["end"])
        except (KeyError, ValueError, TypeError):
            raise ValueError("Užsiėmimo diena ar laikas neatpažinti. Patikrinkite šaltinį.") from None
        if start >= end:
            raise ValueError("Neteisinga užsiėmimo trukmė.")
        source = schedules.get(lesson.get("schedule_id"), {})
        if schedules and not source:
            raise ValueError("Užsiėmimas nesusietas su paskelbtu tvarkaraščiu.")
        if lesson.get("date"):
            exact = _date(lesson["date"]).isoformat()
            matching_dates = (exact,) if exact in date_set else ()
        elif source.get("kind", "regular") != "regular":
            raise ValueError("Datuotam užsiėmimui būtina konkreti kalendoriaus data.")
        else:
            if not monday:
                raise ValueError("Pasikartojančioms paskaitoms pasirinkite A savaitės pirmadienį.")
            week, weekday = _clean(lesson.get("week")).upper(), lesson.get("day")
            try:
                weekday = int(weekday)
            except (TypeError, ValueError):
                raise ValueError("Neatpažinta paskaitos savaitės diena.") from None
            if week not in ("A", "B") or weekday not in range(7):
                raise ValueError("Neteisinga paskaitos savaitė arba diena.")
            matching_dates = by_day[week, weekday]
        resources = [("group", _clean(lesson.get("group")))]
        for kind in ("teacher", "room"):
            resources.extend((kind, name) for name in _lesson_names(lesson, kind))
        for day in matching_dates:
            if source.get("valid_from") and day < source["valid_from"]:
                continue
            if source.get("valid_to") and day > source["valid_to"]:
                continue
            for slot, (left, right) in enumerate(windows):
                if left < end and start < right:
                    blocks.update((day, slot, kind, name) for kind, name in resources if name)
    return [{"date": d, "slot": s, "kind": k, "name": n} for d, s, k, n in sorted(blocks)]


def _rest_days(value):
    try:
        number = int(value)
    except (ValueError, TypeError, OverflowError):
        number = -1
    if not 0 <= number <= 90 or str(number) != str(value).strip():
        raise ValueError("Poilsio dienų skaičius turi būti sveikasis skaičius nuo 0 iki 90.")
    return number


def session_dates(start_date, days=10, end_date=None):
    """Return eligible weekdays up to the inclusive deadline, or by legacy count."""
    day = _date(start_date)
    deadline = _date(end_date) if end_date is not None else None
    if deadline is not None:
        if deadline < day:
            raise ValueError("Sesijos pabaiga negali būti ankstesnė už pradžią.")
    else:
        days = _positive(days, "Darbo dienų skaičius")
        if days > 90:
            raise ValueError("Vienoje sesijoje pasirinkite iki 90 darbo dienų.")
    dates = []
    while True:
        if day.weekday() < 5:
            dates.append(day.isoformat())
            if len(dates) > 90:
                raise ValueError("Vienoje sesijoje pasirinkite iki 90 darbo dienų.")
        if day == deadline or (deadline is None and len(dates) == days):
            break
        if day == date.max:
            raise ValueError("Nurodykite ankstesnę sesijos pradžią.")
        day += timedelta(days=1)
    if not dates:
        raise ValueError("Pasirinktu laikotarpiu nėra darbo dienų. Įtraukite bent vieną dieną nuo pirmadienio iki penktadienio.")
    return dates


def make_session(timetable, start_date, days=10, selected_groups=None, *,
                 include_classes=False, a_week_start=None, end_date=None, min_rest_days=0):
    """Create editable assumptions; room capacities and exam sizes are illustrative."""
    dates = session_dates(start_date, days, end_date)
    rest = _rest_days(min_rest_days)
    lessons = timetable.get("lessons", [])
    schedules = _schedule_index(timetable)
    candidate_sources = set(timetable.get("candidate_schedule_ids", schedules))
    groups = set(timetable.get("groups", [])) if selected_groups is None else set(selected_groups)
    subjects = {}
    rooms = set()
    for lesson in lessons:
        rooms.update(_lesson_names(lesson, "room"))
        source = schedules.get(lesson.get("schedule_id"), {})
        if schedules and not source:
            raise ValueError("Užsiėmimas nesusietas su paskelbtu tvarkaraščiu.")
        # A published assessment is an existing event, not another course to examine.
        if source and (source["kind"] not in {"regular", "part_time"} or
                       lesson["schedule_id"] not in candidate_sources):
            continue
        group, subject = _clean(lesson.get("group")), _clean(lesson.get("subject"))
        if group not in groups or not subject:
            continue
        key = (group, subject.casefold())
        if key not in subjects:
            subjects[key] = (subject, set())
        subjects[key][1].update(_lesson_names(lesson, "teacher"))
    exams = []
    for (group, _), (subject, teachers) in sorted(subjects.items()):
        exams.append({"id": _exam_id(group, subject), "group": group, "subject": subject,
                      "teachers": sorted(teachers), "size": 25, "duration": 90, "hard": False})
    slots = [{"start": start, "end": end} for start, end in DEFAULT_SLOTS]
    class_blocks = _class_blocks(lessons, dates, slots, a_week_start, schedules) if include_classes else []
    return {"dates": dates, "slots": slots, "exams": exams,
            "start_date": _date(start_date).isoformat(),
            "end_date": _date(end_date).isoformat() if end_date is not None else dates[-1],
            "min_rest_days": rest,
            "rooms": [{"name": name, "capacity": 30} for name in sorted(rooms)],
            "blocks": [], "class_blocks": class_blocks, "max_per_day": 1,
            "include_classes": bool(include_classes), "a_week_start": a_week_start}


@dataclass(frozen=True)
class Exam:
    id: str
    group: str
    subject: str
    teachers: tuple
    size: int
    duration: int
    hard: bool

    @property
    def resources(self):
        return (("group", self.group),) + tuple(("teacher", x) for x in self.teachers)


class Problem:
    def __init__(self, config):
        self.dates = list(config.get("dates", []))
        if not self.dates or len(self.dates) > 90 or sorted(set(self.dates)) != self.dates:
            raise ValueError("Reikia 1–90 unikalių sesijos datų chronologine tvarka.")
        calendar = [_date(d) for d in self.dates]
        if any(d.weekday() >= 5 for d in calendar):
            raise ValueError("Egzaminų datas rinkitės nuo pirmadienio iki penktadienio.")
        if any(d.isoformat() != s for d, s in zip(calendar, self.dates)):
            raise ValueError("Sesijos datas nurodykite formatu MMMM-MM-DD.")
        if calendar[0] < _date(config.get("start_date", self.dates[0])):
            raise ValueError("Egzamino data negali būti ankstesnė už sesijos pradžią.")
        if calendar[-1] > _date(config.get("end_date", self.dates[-1])):
            raise ValueError("Egzamino data negali būti vėlesnė už sesijos pabaigą.")
        self.days = [d.toordinal() for d in calendar]
        self.rest = _rest_days(config.get("min_rest_days", 0))
        # Saturdays, Sundays and blocked days count as rest even when no exam is offered.
        self.exclusions = {day: {other for other in self.days if abs(day - other) <= self.rest}
                           for day in self.days} if self.rest else {}
        self.slots = list(config.get("slots", []))
        if not self.slots or len(self.slots) > 24:
            raise ValueError("Nurodykite 1–24 egzaminų laikus per dieną.")
        self.starts = [_minute(s.get("start")) for s in self.slots]
        ends = [_minute(s.get("end")) for s in self.slots]
        self.lengths = [end - start for start, end in zip(self.starts, ends)]
        if min(self.lengths) <= 0 or any(b > a for b, a in zip(ends, self.starts[1:])):
            raise ValueError("Laiko intervalai turi eiti iš eilės ir nesikirsti.")
        self.periods = len(self.slots)
        self.max_per_day = _positive(config.get("max_per_day", 1), "Didžiausias egzaminų skaičius per dieną")
        self.rooms = {}
        for item in config.get("rooms", []):
            name = _clean(item.get("name"))
            if not name or name in self.rooms:
                raise ValueError("Auditorijų pavadinimai turi būti unikalūs ir netušti.")
            self.rooms[name] = _positive(item.get("capacity"), f"Auditorijos {name} talpa")
        self.exams = {}
        for item in config.get("exams", []):
            if item.get("enabled") is False:
                continue
            eid, group, subject = (_clean(item.get(k)) for k in ("id", "group", "subject"))
            if not all((eid, group, subject)) or eid in self.exams:
                raise ValueError("Kiekvienam egzaminui reikia unikalaus ID, grupės ir dalyko.")
            teachers = item.get("teachers", [])
            if not isinstance(teachers, list):
                raise ValueError(f"Egzaminuotojus pateikite sąrašu: {subject}.")
            self.exams[eid] = Exam(eid, group, subject,
                                   tuple(sorted({_clean(x) for x in teachers if _clean(x)})),
                                   _positive(item.get("size"), "Studentų skaičius"),
                                   _positive(item.get("duration"), "Egzamino trukmė"),
                                   bool(item.get("hard", False)))
        count = len(self.dates) * self.periods
        self.blocks = [set() for _ in range(count)]
        date_index = {d: i for i, d in enumerate(self.dates)}
        for block in list(config.get("blocks", [])) + list(config.get("class_blocks", [])):
            kind, name, day = block.get("kind"), _clean(block.get("name")), block.get("date")
            if kind not in ("teacher", "room", "group") or not name or day not in date_index:
                raise ValueError("Užimtumui nurodykite išteklių, jo rūšį ir galiojančią sesijos datą.")
            number = block.get("slot")
            if number is not None and (type(number) is not int or number not in range(self.periods)):
                raise ValueError("Neteisingas užimtumo laiko intervalas.")
            for s in range(self.periods) if number is None else [number]:
                self.blocks[date_index[day] * self.periods + s].add((kind, name))
        self.previous = {}
        for row in config.get("previous", []):
            s, day = row.get("slot"), date_index.get(row.get("date"))
            if row.get("id") in self.exams and day is not None and type(s) is int and s in range(self.periods):
                self.previous[row["id"]] = (day * self.periods + s, row.get("room"))
        ordered_rooms = sorted(self.rooms, key=lambda n: (self.rooms[n], n))
        self.eligible_rooms = {size: [n for n in ordered_rooms if self.rooms[n] >= size]
                               for size in {e.size for e in self.exams.values()}}
        self.windows = {}
        for e in self.exams.values():
            resources = e.resources
            rooms = self.eligible_rooms[e.size]
            self.windows[e.id] = [
                i for i, blocked in enumerate(self.blocks)
                if e.teachers and e.duration <= self.lengths[i % self.periods]
                and all(r not in blocked for r in resources)
                and any(("room", room) not in blocked for room in rooms)
            ]


class Allocation:
    def __init__(self, problem):
        self.p = problem
        self.occupied = [blocked.copy() for blocked in problem.blocks]
        self.days = defaultdict(Counter)
        self.hard_days = defaultdict(Counter)
        self.where = {}

    def assign(self, exam, where):
        moment, room = where
        self.where[exam.id] = where
        self.occupied[moment].update(exam.resources)
        self.occupied[moment].add(("room", room))
        day = self.p.days[moment // self.p.periods]
        self.days[exam.group][day] += 1
        if exam.hard:
            self.hard_days[exam.group][day] += 1

    def remove(self, exam):
        moment, room = self.where.pop(exam.id)
        self.occupied[moment].difference_update(exam.resources)
        self.occupied[moment].remove(("room", room))
        day = self.p.days[moment // self.p.periods]
        for counter in [self.days[exam.group]] + ([self.hard_days[exam.group]] if exam.hard else []):
            counter[day] -= 1
            if counter[day] == 0:
                del counter[day]

    def _rest_options(self, group_days, spread):
        """Count dates left for this group on each side of a proposed exam."""
        remaining = set(self.p.days)
        for occupied in group_days:
            remaining.difference_update(self.p.exclusions[occupied])
        if not spread:
            return dict.fromkeys(remaining, 0)
        # Greedy earliest/latest starts give the maximum count for equal gaps.
        # Avoid placing an early exam where it would split a tight date range.
        candidates = sorted(remaining)
        before, after = [], []
        for day in candidates:
            if not before or day - before[-1] > self.p.rest:
                before.append(day)
        for day in reversed(candidates):
            if not after or after[-1] - day > self.p.rest:
                after.append(day)
        after.reverse()
        return {day: bisect_left(before, day - self.p.rest) + len(after) - bisect_right(after, day + self.p.rest)
                for day in candidates}

    def choose(self, exam, spread, current=None):
        group_days = self.days[exam.group]
        hard_days = self.hard_days[exam.group]
        preferred = self.p.previous.get(exam.id)
        resources = exam.resources
        best, best_score = None, None
        day_scores = {}
        options = self._rest_options(group_days, spread) if self.p.rest else None
        if options is not None and not options:
            return None
        for moment in self.p.windows[exam.id]:
            day = self.p.days[moment // self.p.periods]
            if options is not None and day not in options:
                continue
            if group_days[day] >= self.p.max_per_day:
                continue
            used = self.occupied[moment]
            if any(resource in used for resource in resources):
                continue
            room = None
            for prior in (preferred, current):
                if (spread and prior and moment == prior[0] and prior[1] in self.p.rooms
                        and self.p.rooms[prior[1]] >= exam.size and ("room", prior[1]) not in used):
                    room = prior[1]
                    break
            if room is None:
                room = next((r for r in self.p.eligible_rooms[exam.size] if ("room", r) not in used), None)
            if room is None:
                continue
            placement = (moment, room)
            if not spread:
                return placement
            if day not in day_scores:
                hard_near = hard_days[day - 1] + hard_days[day + 1] if exam.hard else 0
                near = group_days[day - 1] + group_days[day + 1]
                closest = min((abs(day - other) for other in group_days), default=0)
                day_scores[day] = (-(options[day] if options else 0), group_days[day], hard_near, near, -closest)
            score = (preferred is not None and placement != preferred,
                     day_scores[day], current is not None and placement != current, moment)
            if best_score is None or score < best_score:
                best, best_score = placement, score
        return best

    def group_sequences(self):
        """Only groups with two or more hard exams can contain a risky pair."""
        groups = {g: [] for g, counts in self.hard_days.items() if sum(counts.values()) >= 2}
        if groups:
            for eid in self.where:
                exam = self.p.exams[eid]
                if exam.group in groups:
                    groups[exam.group].append(exam)
            for exams in groups.values():
                exams.sort(key=lambda exam: self.where[exam.id][0])
        return groups

    def hard_sequence_pairs(self):
        return [{"group": group, "first_id": a.id, "second_id": b.id}
                for group, exams in sorted(self.group_sequences().items())
                for a, b in zip(exams, exams[1:]) if a.hard and b.hard]

    def _room_for_swap(self, exam, moment, vacated):
        # Both swapped exams belong to the same group. The two positions
        # retain their dates and times, so group load and rest cannot change.
        if moment not in self.p.windows[exam.id]:
            return None
        used = self.occupied[moment] - set(vacated.resources)
        if any(resource in used for resource in exam.resources):
            return None
        old_room = self.where[vacated.id][1]
        if self.p.rooms[old_room] >= exam.size:
            return old_room
        return next((r for r in self.p.eligible_rooms[exam.size] if ("room", r) not in used), None)

    def separate_hard_exams(self):
        """Improve chronological order without discarding or adding any exams."""
        for exams in self.group_sequences().values():
            # Each accepted exchange strictly reduces the number of hard pairs.
            while True:
                indices = [i for i in range(len(exams)-1) if exams[i].hard and exams[i+1].hard]
                if not indices:
                    break
                ordinary = [i for i,e in enumerate(exams) if not e.hard]
                if not ordinary:
                    break
                best = None
                for i in sorted({k for idx in indices for k in (idx,idx+1)}):
                    heavy = exams[i]
                    old_a = self.where[heavy.id]
                    for j in ordinary:
                        light = exams[j]
                        # Only edges touching the exchanged positions can change.
                        edges = {k for k in (i-1, i, j-1, j) if 0 <= k < len(exams)-1}
                        before = sum(exams[k].hard and exams[k+1].hard for k in edges)
                        exams[i], exams[j] = light, heavy
                        after = sum(exams[k].hard and exams[k+1].hard for k in edges)
                        exams[i], exams[j] = heavy, light
                        if after >= before:
                            continue
                        old_b = self.where[light.id]
                        new_a = (old_b[0], self._room_for_swap(heavy, old_b[0], light))
                        new_b = (old_a[0], self._room_for_swap(light, old_a[0], heavy))
                        if new_a[1] is None or new_b[1] is None:
                            continue
                        # Prefer the smallest number of changes on a reschedule.
                        prev = self.p.previous
                        changes = (int(prev.get(heavy.id) == old_a) + int(prev.get(light.id) == old_b)
                                   - int(prev.get(heavy.id) == new_a) - int(prev.get(light.id) == new_b))
                        days = self.hard_days[heavy.group]
                        da, db = (self.p.days[pos[0] // self.p.periods] for pos in (old_a,old_b))
                        delta = (days[db-1] + days[db+1] - (abs(da-db) == 1)
                                 - days[da-1] - days[da+1])
                        score = (after-before, changes, delta, abs(i-j), i, j)
                        if best is None or score < best[0]:
                            best = (score, new_a, new_b)
                if best is None:
                    break
                score, new_a, new_b = best
                i,j = score[-2:]
                heavy, light = exams[i], exams[j]
                self.remove(heavy)
                self.remove(light)
                self.assign(heavy,new_a)
                self.assign(light,new_b)
                exams[i], exams[j] = light, heavy

    def metrics(self):
        same = consecutive = hard = 0
        minimum = None
        for counter in self.days.values():
            for day, n in counter.items():
                same += n * (n - 1) // 2
                consecutive += n * counter[day + 1]
            dates = sorted(counter)
            gaps = [b - a for a, b in zip(dates, dates[1:])]
            if any(n > 1 for n in counter.values()):
                gaps.append(0)
            if gaps:
                minimum = min(gaps) if minimum is None else min(minimum, min(gaps))
        for counter in self.hard_days.values():
            hard += sum(n * counter[day + 1] for day, n in counter.items())
        return {"scheduled": len(self.where), "unscheduled": len(self.p.exams) - len(self.where),
                "consecutive_pairs": consecutive, "same_day_pairs": same,
                "hard_sequence_pairs": len(self.hard_sequence_pairs()),
                "hard_consecutive_pairs": hard, "min_gap_days": minimum, "conflicts": 0,
                "min_rest_days": None if minimum is None else max(0, minimum - 1),
                "changed_exams": sum(self.where.get(eid) != pos for eid, pos in self.p.previous.items())}

    def rank(self):
        m = self.metrics()
        return (m["unscheduled"], m["changed_exams"], m["same_day_pairs"],
                m["hard_consecutive_pairs"], m["consecutive_pairs"], -(m["min_gap_days"] or 0))

    def result(self):
        scheduled, unscheduled = [], []
        audit = [blocked.copy() for blocked in self.p.blocks]
        group_dates = defaultdict(Counter)
        conflicts = 0
        for exam in self.p.exams.values():
            row = {"id": exam.id, "group": exam.group, "subject": exam.subject,
                   "teachers": list(exam.teachers), "hard": exam.hard}
            if exam.id not in self.where:
                row["reason"] = self.unscheduled_reason(exam)
                unscheduled.append(row)
                continue
            when, room = self.where[exam.id]
            day, slot = divmod(when, self.p.periods)
            ordinal = self.p.days[day]
            taken = group_dates[exam.group]
            if (taken[ordinal] >= self.p.max_per_day or
                    (self.p.rest and not self.p.exclusions[ordinal].isdisjoint(taken))):
                raise RuntimeError("Nesilaikoma poilsio dienų arba grupės egzaminų per dieną ribos.")
            taken[ordinal] += 1
            resources = set(exam.resources) | {("room", room)}
            conflicts += len(audit[when] & resources)
            audit[when].update(resources)
            end = self.p.starts[slot] + exam.duration
            row.update(date=self.p.dates[day], slot=slot, start=self.p.slots[slot]["start"],
                       end=f"{end // 60:02d}:{end % 60:02d}", room=room)
            scheduled.append(row)
        metrics = self.metrics()
        metrics["conflicts"] = conflicts
        if conflicts:
            raise RuntimeError("Tvarkaraščio patikra aptiko išteklių sutapimą.")
        scheduled.sort(key=lambda r: (r["date"], r["slot"], r["group"], r["subject"]))
        return {"scheduled": scheduled, "unscheduled": unscheduled, "metrics": metrics,
                "hard_sequence_pairs": self.hard_sequence_pairs()}

    def unscheduled_reason(self, exam):
        if not exam.teachers:
            return "Nenurodytas egzaminuotojas."
        if not self.p.eligible_rooms[exam.size]:
            return f"Nėra tinkamos talpos auditorijos ({exam.size} vietų)."
        if exam.duration > max(self.p.lengths):
            return "Egzaminas ilgesnis už visus pasiūlytus laiko intervalus."
        if not self.p.windows[exam.id]:
            return "Visus tinkamus laikus uždaro grupės, dėstytojo arba auditorijų užimtumas."
        if self.p.rest:
            free = self._rest_options(self.days[exam.group], False)
            if not any(self.p.days[i // self.p.periods] in free for i in self.p.windows[exam.id]):
                return (f"Iki sesijos pabaigos neliko tinkamos datos, išlaikant grupės poilsio "
                        f"tarpą ({self.p.rest} d.).")
            return "Laikantis poilsio tarpo neliko laisvo dėstytojo, grupės ir auditorijos laiko."
        return "Taikant grupės dienos limitą ir išteklių užimtumą laisvo derinio nerasta."


def _build(problem, order, spread, keep_previous=False):
    state = Allocation(problem)
    if keep_previous:
        for exam in order:
            prior = problem.previous.get(exam.id)
            if prior and state.choose(exam, True) == prior:
                state.assign(exam, prior)
    for exam in order:
        if exam.id in state.where:
            continue
        place = state.choose(exam, spread)
        if place:
            state.assign(exam, place)
    return state


def swap_rooms(config, scheduled, first_id, second_id):
    """Exchange rooms at fixed exam times and return a freshly audited plan."""
    if not isinstance(config, dict) or not isinstance(scheduled, list):
        raise ValueError("Auditorijoms sukeisti reikia sudaryto egzaminų plano.")
    if not all(isinstance(eid, str) and eid for eid in (first_id, second_id)) or first_id == second_id:
        raise ValueError("Pasirinkite du skirtingus suplanuotus egzaminus.")

    problem = Problem(config)
    positions = {}
    date_index = {day: index for index, day in enumerate(problem.dates)}
    for row in scheduled:
        if not isinstance(row, dict):
            raise ValueError("Neatpažintas suplanuoto egzamino įrašas.")
        eid, date_value, slot, room = (row.get(key) for key in ("id", "date", "slot", "room"))
        if eid not in problem.exams or eid in positions:
            raise ValueError("Plane yra nežinomas arba pasikartojantis egzaminas.")
        if date_value not in date_index or type(slot) is not int or slot not in range(problem.periods):
            raise ValueError("Egzamino laikas nesutampa su sesijos laikais.")
        if room not in problem.rooms:
            raise ValueError("Egzamino auditorijos nėra sesijos auditorijų sąraše.")
        positions[eid] = (date_index[date_value] * problem.periods + slot, room)

    if first_id not in positions or second_id not in positions:
        raise ValueError("Abu egzaminai turi būti suplanuoti pasirinktame variante.")
    first_time, first_room = positions[first_id]
    second_time, second_room = positions[second_id]
    if first_room == second_room:
        raise ValueError("Abu egzaminai jau vyksta toje pačioje auditorijoje.")
    positions[first_id] = (first_time, second_room)
    positions[second_id] = (second_time, first_room)

    # Check the final placements together so simultaneous exams can exchange rooms.
    allocation = Allocation(problem)
    for eid, (moment, room) in positions.items():
        exam = problem.exams[eid]
        day, slot = divmod(moment, problem.periods)
        used = allocation.occupied[moment]
        if problem.rooms[room] < exam.size:
            raise ValueError(f"Auditorijoje {room} yra {problem.rooms[room]} vietų, "
                             f"o grupei {exam.group} reikia {exam.size}.")
        if ("room", room) in used:
            raise ValueError(f"Auditorija {room} užimta {problem.dates[day]} "
                             f"{problem.slots[slot]['start']} val.")
        if problem.rest and not problem.exclusions[problem.days[day]].isdisjoint(allocation.days[exam.group]):
            raise ValueError(f"Grupės {exam.group} plane neišlaikytas reikiamas poilsio dienų skaičius.")
        if (moment not in problem.windows[eid] or any(r in used for r in exam.resources)
                or allocation.days[exam.group][problem.days[day]] >= problem.max_per_day):
            raise ValueError(f"Egzaminas „{exam.subject}“ nesuderinamas su sesijos apribojimais.")
        allocation.assign(exam, (moment, room))
    return allocation.result()


def solve(config, *, improve_order=True):
    """Compare first-fit with constraint ordering, spread scoring and local moves."""
    p = Problem(config)
    exams = list(p.exams.values())
    baseline = _build(p, exams, False)
    baseline_result = baseline.result()
    workload = Counter(t for exam in exams for t in exam.teachers)
    constrained = sorted(exams, key=lambda e: (len(p.windows[e.id]),
                         -sum(workload[t] for t in e.teachers), -e.size, not e.hard, e.group, e.subject))
    spread = _build(p, constrained, True, keep_previous=bool(p.previous))
    alternative = _build(p, exams, True, keep_previous=bool(p.previous))
    best = min((spread, alternative, baseline), key=lambda x: x.rank())
    best_rank = best.rank()
    best_result = best.result()
    # Save the best verified pass: an individual move need not improve the whole timetable.
    for order in (constrained, reversed(constrained)):
        changed = False
        for exam in order:
            previous = best.where.get(exam.id)
            if previous:
                best.remove(exam)
            chosen = best.choose(exam, True, previous)
            if chosen:
                best.assign(exam, chosen)
            changed |= previous != chosen
        if best.rank() < best_rank:
            best_rank = best.rank()
            best_result = best.result()
        if not changed:
            break
    if improve_order and best_result["hard_sequence_pairs"]:
        # Reconstruct the verified best pass, not necessarily the last one.
        state = Allocation(p)
        day_index = {day: i for i,day in enumerate(p.dates)}
        for row in best_result["scheduled"]:
            moment = day_index[row["date"]] * p.periods + row["slot"]
            state.assign(p.exams[row["id"]], (moment,row["room"]))
        state.separate_hard_exams()
        best_result = state.result()
    return {"baseline": baseline_result, "improved": best_result}


# alternatives.py
"""Try alternative policies on copies, without moving the session deadline."""
from datetime import date, timedelta
from time import monotonic



def solve_with_options(config, snapshot):
    plans = solve(config)
    current = plans["improved"]
    options = current["suggestions"] = []
    if not current["unscheduled"]:
        return plans
    # Advice is optional; bound the number and duration of extra searches.
    until = monotonic() + 4.0
    base = len(current["scheduled"])
    rest = int(config.get("min_rest_days", 0))
    daily = int(config.get("max_per_day", 1))
    dates = config["dates"]
    deadline = config.get("end_date") or dates[-1]

    def attempt(change):
        if monotonic() >= until:
            return None
        candidate = {**config, **change}
        run = solve(candidate)["improved"]
        count = len(run["scheduled"])
        if count <= base or run["metrics"]["conflicts"]:
            return None
        return {"changes": change, "scheduled": count, "unscheduled": len(run["unscheduled"]),
                "same_day_pairs": run["metrics"]["same_day_pairs"], "end_date": deadline}

    # Extend only the beginning. Keep every manual block, exam edit and room.
    # Existing class blocks stay intact, only new dates need to be imported.
    earlier = []
    start = date.fromisoformat(dates[0])
    best = None
    source = None
    for extra in (1, 2, 5, 10, 20):
        if len(dates) + extra > 90 or monotonic() >= until:
            break
        try:
            while len(earlier) < extra:
                start -= timedelta(days=1)
                if start.weekday() < 5:
                    earlier.insert(0, start.isoformat())
            change = {"start_date": earlier[0], "dates": earlier + dates}
            if config.get("include_classes"):
                if source is None:
                    source = snapshot()
                if not source.get("lessons"):
                    break
                blocks = _class_blocks(source["lessons"], earlier, config["slots"],
                                       config.get("a_week_start"), _schedule_index(source))
                change["class_blocks"] = blocks + config.get("class_blocks", [])
        except (OverflowError, ValueError, KeyError, TypeError):
            break
        option = attempt(change)
        if option and (not best or option["scheduled"] > best["scheduled"]):
            best = option
            if not best["unscheduled"]:
                break
    if best:
        options.append(best)

    if rest:
        best = None
        for reduced in dict.fromkeys((rest - 1, rest // 2, 0)):
            option = attempt({"min_rest_days": reduced, "max_per_day": 1})
            if option and (not best or option["scheduled"] > best["scheduled"]):
                best = option
                if not best["unscheduled"]:
                    break
        if best:
            options.append(best)
    if daily < len(config["slots"]) and not rest:
        option = attempt({"max_per_day": daily + 1})
        if option:
            options.append(option)
    options.sort(key=lambda item: item["unscheduled"])
    return plans


# published.py
"""Local what-if planning. Preserve every published exam row, including subgroups."""
from collections import Counter, defaultdict
from datetime import date
import re


def _minutes(value):
    h, m = map(int, value.split(":"))
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError("Netinkamas paskelbtas laikas.")
    return h * 60 + m


def _time(m):
    return f"{m // 60:02d}:{m % 60:02d}"


def _day(s):
    return date.fromisoformat(s).toordinal()


def _iso(n):
    return date.fromordinal(n).isoformat()


def _norm(s):
    return ' '.join((s or '').casefold().split())


def _resources(row):
    teachers = row.get("teachers") or (row.get("teacher") or '').split(' / ')
    resources = {("teacher", _norm(t)) for t in teachers if _norm(t)}
    room = _norm(row.get("room"))
    if room and room != "nuotoliu":
        resources.add(("room", room))
    resources.add(("group", row["group"]))
    return resources


def _pairs(days):
    return sum(day + 1 in days for day in days)


def optimize_published(snapshot, group=None):
    """Minimise adjacent exam days under observed occupancy. Never write to the source."""
    src = snapshot["lessons"]
    all_exams = [i for i, x in enumerate(src) if x.get("date") and x.get("activity_type") == "exam"]
    groups = sorted({src[i]["group"] for i in all_exams})
    if group and group not in groups:
        raise ValueError("Šiai grupei pasirinktoje kopijoje nepaskelbta egzaminų su datomis.")
    selected = {group} if group else set(groups)
    view = [i for i in all_exams if src[i]["group"] in selected]
    blank = dict(rows=0, group_days=0, consecutive_pairs=0)
    if not view:
        return dict(groups=groups, group=group or None, rows=[], before=blank, after=blank,
                    changed_rows=0, new_conflicts=0, reason="Šioje kopijoje nėra paskelbtų egzaminų su datomis.")
    exam_ids = set(all_exams)
    entries = {i:x for i,x in enumerate(src) if x.get("date")}
    orig = {i:(_day(x["date"]), _minutes(x["start"]), _minutes(x["end"])) for i,x in entries.items()}
    if any(b<=a for _,a,b in orig.values()):
        raise ValueError("Nepavyko patvirtinti egzamino trukmės.")
    pos = orig.copy()
    resources = {i:_resources(x) for i,x in entries.items()}
    # A weekly lesson with no confirmed calendar date must not be silently ignored.
    weekly = defaultdict(list)
    for x in src:
        if not x.get('date') and x.get('day') is not None:
            for r in _resources(x):
                weekly[int(x['day']),r].append((_minutes(x['start']),_minutes(x['end'])))
    occupied = defaultdict(dict)
    exams_by_group = defaultdict(Counter)
    subjects = defaultdict(set)
    days = defaultdict(set)
    slots = set()
    for i,x in entries.items():
        d,s,e = pos[i]
        g=x["group"]
        days[g].add(d)
        if e-s==90 and 480<=s<=1050:
            slots.add((s,e))
        subjects[g,_norm(x["subject"])].add(i)
        if i in exam_ids:
            exams_by_group[g][d]+=1
        for r in resources[i]:
            occupied[d,r][i]=(s,e)
    def summary():
        return dict(rows=len(view), group_days=sum(len(exams_by_group[g]) for g in selected),
                    consecutive_pairs=sum(_pairs(exams_by_group[g]) for g in selected))
    before = summary()
    # Bundle subgroups on the same day and simultaneous shared resources.
    parent = {i:i for i in all_exams}
    def find(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    seen={}
    for i in all_exams:
        x=src[i]
        d,s,e=orig[i]
        keys=[(d,x["group"],_norm(x["subject"]))]
        keys.extend((d,s,e,r) for r in resources[i])
        for k in keys:
            parent[find(i)]=find(seen.setdefault(k,i))
    bundles=defaultdict(list)
    for i in all_exams:
        bundles[find(i)].append(i)
    bounds={g:(min(exams_by_group[g]),max(exams_by_group[g])) for g in groups}
    candidates=[]
    for batch in bundles.values():
        members=set(batch)
        involved={src[i]["group"] for i in batch}
        if not involved<=selected:
            continue
        if any(not any(r[0]=="teacher" for r in resources[i]) or
               (not src[i].get("room") and not src[i].get("remote")) or
               re.search(r'consult|konsult',src[i].get("activity_label") or '',re.I)
               for i in batch):
            continue
        d0,s0,e0=orig[batch[0]]
        allowed=set.intersection(*(days[g] for g in involved))
        allowed={day for day in allowed if date.fromordinal(day).weekday()<5
                 and all(bounds[g][0]<=day<=bounds[g][1] for g in involved)}
        if not allowed:continue
        # Keep split sittings at their published hours. Other 90-minute exams
        # can use observed daytime slots while keeping their original durations.
        offsets={0}
        if len({orig[i][1:] for i in batch})==1 and e0-s0==90:
            offsets.update(s-s0 for s,e in slots)
        candidates.append((members,involved,allowed,offsets,d0))
    def feasible(members,day,offset):
        for i in members:
            x=src[i]
            was,a,b=orig[i]
            a+=offset
            b+=offset
            for r in resources[i]:
                for j,(s,e) in occupied.get((day,r),{}).items():
                    if j not in members and a<e and s<b:
                        return False
                for s,e in weekly.get((date.fromordinal(day).weekday(),r),()):
                    if a<e and s<b:return False
            # Keep each exam on its original side of lessons, consultations and
            # other sittings of the same subject, including repeated exams.
            for j in subjects[x["group"],_norm(x["subject"])]-members:
                dj,sj,ej=pos[j]
                if (orig[j][0],orig[j][2]) <= (was,orig[i][1]) and (dj,ej)>(day,a):return False
                if (orig[j][0],orig[j][1]) >= (was,orig[i][2]) and (dj,sj)<(day,b):return False
        return True
    # Greedy local improvement. Never stack two different days, postpone the
    # last exam, split a shared sitting or worsen another group's pair count.
    def key(c):
        return (-sum(_pairs(exams_by_group[g]) for g in c[1]),len(c[2]),min(c[0]))
    pending=sorted(candidates,key=key)
    for _ in range(3):
        keep=[]
        for c in pending:
            members,involved,allowed,offsets,original=c
            best=None
            counts=Counter(src[i]["group"] for i in members)
            for day in sorted(allowed-{original}):
                if any(day in exams_by_group[g] for g in involved):continue
                gains=[]
                for g in involved:
                    current=exams_by_group[g]
                    changed=set(current)
                    if counts[g]==current[original]:changed.remove(original)
                    changed.add(day)
                    gains.append(_pairs(current)-_pairs(changed))
                if min(gains)<0 or not sum(gains):continue
                for offset in sorted(offsets,key=lambda t:(abs(t),t)):
                    rank=(-sum(gains),offset!=0,abs(day-original),abs(offset),day,offset)
                    if best is not None and best<=rank:continue
                    if feasible(members,day,offset):best=rank
            if best is None:
                keep.append(c)
                continue
            day,offset=best[-2:]
            for i in members:
                g=src[i]["group"]
                d,s,e=pos[i]
                pos[i]=(day,s+offset,e+offset)
                for r in resources[i]:
                    del occupied[d,r][i]
                    occupied[day,r][i]=(s+offset,e+offset)
                exams_by_group[g][d]-=1
                if not exams_by_group[g][d]:del exams_by_group[g][d]
                exams_by_group[g][day]+=1
        if len(keep)==len(pending):break
        pending=keep
    # Independent resource audit. Some published rows are joint exams or
    # parallel subgroups, so only *new* overlapping pairs count as violations.
    def overlaps(positions):
        calendar=defaultdict(list)
        pairs=set()
        for i,(day,a,b) in positions.items():
            for r in resources[i]:
                for j,s,e in calendar[day,r]:
                    if s<b and a<e:pairs.add((j,i,r))
                calendar[day,r].append((i,a,b))
        return pairs
    new_conflicts=len(overlaps(pos)-overlaps(orig))
    after=summary()
    if new_conflicts or after["consecutive_pairs"]>before["consecutive_pairs"]:
        raise ValueError("Pasiūlymas neatitiko užimtumo patikros. Paliktas paskelbtas tvarkaraštis.")
    rows=[]
    for i in sorted(view,key=lambda i:(src[i]["group"],orig[i],i)):
        d,s,e=pos[i]
        x=src[i]
        row={k:x.get(k) or "" for k in ("group","subject","teacher","room","subgroup","start","end","date")}
        row.update(remote=bool(x.get("remote")),proposed_date=_iso(d),proposed_start=_time(s),
                   proposed_end=_time(e),changed=orig[i]!=pos[i])
        rows.append(row)
    changed=sum(x["changed"] for x in rows)
    return dict(groups=groups,group=group or None,rows=rows,before=before,after=after,
                changed_rows=changed,new_conflicts=new_conflicts,
                reason="" if changed else "Pagal paskelbtą užimtumą geresnio varianto nerasta.")


# catalog.py
"""Merge the public IPTF annual group lists with the detailed EduPage timetable."""

import io
import re
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen


INDEX = "https://www.lik.tech/mano-ktk/studentams/aktuali-informacija"
FORMS = {"nuolatinių": "regular", "ištęstinių": "part_time", "trumpųjų": "short"}
GROUP = r"(?=[A-Z]+-)[A-Z]{1,6}(?:-[A-Z]{1,6})*-?\d+(?:/\d+)?"
GROUP_CELL = re.compile(rf"^\s*({GROUP}\*?(?:\s*[,;]\s*{GROUP}\*?)*)(?=\s{{2,}}|$)")


class CalendarLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.href = None
        self.label = []
        self.entries = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href = dict(attrs).get("href", "")
            self.label = []

    def handle_data(self, data):
        if self.href:
            self.label.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.href:
            label = " ".join("".join(self.label).split())
            match = re.fullmatch(r"IPTF\s+(\w+)\s+studijų\s+grafikas\s+(20\d\d)\s*[-–]\s*(?:20)?\d\d\s*m\.?\s*m\.?", label, re.I)
            url = urljoin(INDEX, self.href)
            if match and match[1].lower() in FORMS and urlsplit(url).hostname in ("www.lik.tech","lik.tech"):
                self.entries.append({"study_form": FORMS[match[1].lower()], "year": int(match[2]),
                                     "title": label, "url": url})
            self.href = None


def calendar_sources(html):
    links = CalendarLinks()
    links.feed(html)
    today = date.today()
    academic_year = today.year if today.month >= 9 else today.year - 1
    sources = [entry for entry in links.entries if entry["year"] == academic_year]
    if len(sources) != 3 or {s["study_form"] for s in sources} != set(FORMS.values()):
        raise ValueError(f"Nepavyko atpažinti trijų {academic_year}–{academic_year+1} m. IPTF studijų grafikų.")
    return sources


def listed_groups(pdf):
    from pypdf import PdfReader
    lines = []
    for page in PdfReader(io.BytesIO(pdf)).pages:
        lines.extend(page.extract_text(extraction_mode="layout").splitlines())
    inside = False
    groups = []
    for line in lines:
        first = line.lstrip().casefold()
        if first.startswith("academic group"):
            inside = True
        elif first.startswith(("mokslo savait", "žymėjimai", "pastaba/", "studijų proceso organizator")):
            inside = False
        elif inside:
            match = GROUP_CELL.match(line)
            if match:
                for code in re.split(r"\s*[,;]\s*", match[1]):
                    groups.append({"group": code.rstrip("*"), "preliminary": code.endswith("*")})
    if not groups or len({g["group"] for g in groups}) != len(groups):
        raise ValueError("Nepavyko vienareikšmiškai nuskaityti akademinių grupių stulpelio.")
    return groups


def download(url):
    request = Request(url, headers={"User-Agent": "LIK-timetable-study/1.0"})
    with urlopen(request, timeout=16) as response:
        return response.read()


def fetch_catalog():
    sources = calendar_sources(download(INDEX).decode("utf-8-sig"))
    for source in sources:
        source["entries"] = listed_groups(download(source["url"]))
    return sources


def group_key(group):
    # Published variants include UATE-5/U-ATE-5 and U-ATE6/U-ATE-6.
    # Keep subgroup suffixes so SI-6 and SI-6/1 remain distinct.
    return group.upper().replace("–", "-").replace("-", "").strip()


def attach_catalog(snapshot, sources):
    names = {}
    def canonical(code):
        return names.setdefault(group_key(code), code)

    for code in snapshot["groups"]:
        canonical(code)
    for schedule in snapshot.get("schedules", []):
        for field in ("groups","empty_groups"):
            if field in schedule:
                schedule[field] = list(dict.fromkeys(canonical(g) for g in schedule[field]))
    for row in snapshot["lessons"]:
        row["group"] = canonical(row["group"])
    listed = []
    for source in sources:
        for entry in source["entries"]:
            listed.append({**entry, "group": canonical(entry["group"]), "source_group": entry["group"],
                           "study_form": source["study_form"]})
    snapshot["catalog_sources"] = sources
    snapshot["catalog"] = listed
    snapshot["catalog_groups"] = list(dict.fromkeys(e["group"] for e in listed))
    snapshot["groups"] = list(names.values())
    published = {row["group"] for row in snapshot["lessons"]}
    snapshot["empty_groups"] = [g for g in snapshot["groups"] if g not in published]
    return snapshot


# importer.py
"""Import the published LIK timetable using its group menu and rendered SVG.

The HTML being read is exactly the schedule a visitor sees. No account, API
token or individual PDF export is needed. A changed grid layout aborts the
import instead of publishing an incomplete refresh.
"""


import re
from pathlib import Path
from time import monotonic


SOURCE = "https://lik.edupage.org/timetable/"


def _teacher_text(text):
    """Repair the š/Š encoding artifact in this publisher's teacher labels."""
    if "\ufffd" not in text:
        return text
    text = re.sub(r"(?<=[šŠ])\ufffd+|\ufffd+(?=[šŠ])", "", text)
    text = re.sub(r"(?<!\w)\ufffd+", "Š", text)
    text = re.sub(r"\ufffd+", "š", text)
    return text


def repair_cached_teacher_names(snapshot):
    """Use the same labels for filtering, display and shared-teacher conflicts."""
    for row in snapshot["lessons"]:
        if isinstance(row.get("teacher"), str):
            row["teacher"] = _teacher_text(row["teacher"])
        if isinstance(row.get("teachers"), list):
            row["teachers"] = [_teacher_text(t) for t in row["teachers"]]
    warnings = snapshot.get("warnings", [])
    for index, warning in enumerate(warnings):
        if re.fullmatch(r"Šaltinio tekste yra neįskaitomų simbolių: \d+ užsiėmimų\.", warning):
            damaged = _damaged_warning(snapshot["lessons"])
            if damaged:
                warnings[index] = damaged
            else:
                del warnings[index]
            break
    return snapshot


def _damaged_warning(rows):
    count = sum(any("\ufffd" in row.get(k, "") for k in ("teacher", "subject", "room"))
                for row in rows)
    return f"Šaltinio tekste yra neįskaitomų simbolių: {count} užsiėmimų." if count else ""


def _launch(chromium, error_type):
    failures = []
    for channel in ("msedge", "chrome", None):
        try:
            return chromium.launch(channel=channel, headless=True, timeout=16000)
        except error_type as exc:
            failures.append(str(exc).splitlines()[0])
    raise RuntimeError("Nepavyko paleisti naršyklės. Įdiekite Microsoft Edge, "
                       "Google Chrome arba vykdykite python -m playwright install chromium. "
                       + " / ".join(failures))


def prepare_iptf(data):
    """Reject partial reads before saving. Keep every published group, even empty tables."""
    if not data.get("ok") or data.get("partial") or data.get("failed_titles"):
        failed = ", ".join(data.get("failed_titles") or [])
        raise ValueError("Nepavyko patikrinti visų IPTF lentelių. " + (failed or data.get("error", "")))
    if not data.get("updated_at") or not data.get("lessons") or not data.get("schedules"):
        raise ValueError("IPTF tvarkaraštyje nerasta užsiėmimų.")
    sources = {s["id"]: s for s in data["schedules"]}
    groups = list(dict.fromkeys(g for s in sources.values() for g in s["groups"]))
    # Published exams can appear beside lectures in a part-time grid. Retain
    # their date and occupied resources without generating duplicate candidates.
    assessments = {}
    for row in data["lessons"]:
        source = sources.get(row["schedule_id"])
        if not source or row["group"] not in source["groups"]:
            raise ValueError("Nepavyko patvirtinti tvarkaraščio grupės.")
        if source["kind"] == "part_time" and row.get("activity_type") in {"exam", "defence"}:
            extra = assessments.setdefault(source["id"], dict(source, kind="assessments",
                title=source["title"] + " · Paskelbti egzaminai", id=source["id"] + "-exam", groups=[]))
            row["schedule_id"] = extra["id"]
            if row["group"] not in extra["groups"]:
                extra["groups"].append(row["group"])
    data["schedules"].extend(assessments.values())
    populated = {(r["schedule_id"], r["group"]) for r in data["lessons"]}
    active = {g for _, g in populated}
    issues = []
    for source in data["schedules"]:
        source["empty_groups"] = [g for g in source["groups"] if (source["id"],g) not in populated]
        if source["empty_groups"]:
            issues.append("Paskelbtos tuščios lentelės ("+source["title"]+"): "+", ".join(source["empty_groups"]))
    if damaged := _damaged_warning(data["lessons"]):
        issues.append(damaged)
    return dict(source=SOURCE, updated_at=data["updated_at"], groups=groups,
                schedules=data["schedules"], lessons=data["lessons"],
                empty_groups=[g for g in groups if g not in active], warnings=issues)


def fetch_timetable(progress=None):
    """Read only the IPTF publications in an isolated browser, when explicitly requested."""
    from playwright.sync_api import Error, sync_playwright
    report = progress or (lambda message: None)
    report("Skaitomi IPTF tvarkaraščiai…")
    with sync_playwright() as pw:
        browser = _launch(pw.chromium, Error)
        page = browser.new_page(locale="lt-LT", viewport={"width": 1600, "height": 1200})
        # EduPage animates its menus. On a locked desktop Edge may never deliver
        # a frame, although the isolated reader's JavaScript timers still work.
        frames_available = page.evaluate("""() => new Promise(resolve => {
            requestAnimationFrame(() => resolve(true));
            setTimeout(() => resolve(false), 350);
        })""")
        if not frames_available:
            page.add_init_script("""
                window.requestAnimationFrame = fn => setTimeout(() => fn(performance.now()), 20);
                window.cancelAnimationFrame = id => clearTimeout(id);
            """)
        page.goto(SOURCE, wait_until="domcontentloaded", timeout=60000)
        page.evaluate(RESOURCES["edupage.js"])
        deadline = monotonic() + 540
        while monotonic() < deadline:
            value = page.evaluate("window.__likResult || window.__likProgress || null")
            if isinstance(value, dict):
                return prepare_iptf(value)
            if value:
                report(str(value))
            page.wait_for_timeout(350)
        raise TimeoutError("Per nustatytą laiką nepavyko nuskaityti visų IPTF lentelių.")


# app.py
"""Sesijos planuoklis. Vietinis IPTF tvarkaraščių ir egzaminų planavimo serveris."""

import argparse
import json
import os
import sys
import tempfile
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit




STATE_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "SesijosPlanuoklis" / "data"
STATIC_FILES = {
    "/": ("index.html", "text/html"),
    "/static/app.js": ("app.js", "text/javascript"),
    "/static/style.css": ("style.css", "text/css"),
}
MAX_BODY = 24 * 1024 * 1024


def read_snapshot(path):
    with path.open(encoding="utf-8-sig") as file:
        snapshot = json.load(file)
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("groups"), list) or not isinstance(snapshot.get("lessons"), list):
        raise ValueError("Netinkamas išsaugoto tvarkaraščio formatas.")
    return repair_cached_teacher_names(snapshot)


def save_snapshot(path, snapshot):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            json.dump(snapshot, file, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            file.flush()
            os.fsync(file.fileno())
        except BaseException:
            file.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class TimetableStore:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.status = {"running": False, "version": 0, "message": "", "error": ""}
        self.latest = None
        if path.is_file():
            try:
                existing = read_snapshot(path)
                if not all(existing.get(k) for k in ("updated_at", "groups", "lessons", "schedules")):
                    raise ValueError("Įrašytas tvarkaraštis nepilnas.")
                self.latest = existing
            except (ValueError, KeyError, TypeError, OSError, AttributeError) as exc:
                self.status["error"] = f"Nepavyko atverti įrašyto tvarkaraščio. {exc}"

    def snapshot(self, source="auto", stamp=None, describe=False):
        with self.lock:
            if source not in ("auto", "latest"):
                raise ValueError("Nežinomas duomenų šaltinis.")
            selected = self.latest or {"source": SOURCE, "updated_at": None, "groups": [], "lessons": [], "schedules": []}
            if stamp and selected.get("updated_at") != stamp:
                raise ValueError("Tvarkaraštis pakeistas kitame lange. Iš naujo atverkite planuoklį.")
            if describe:
                return dict(selected, _source="latest", _has_latest=self.latest is not None,
                            _running=self.status["running"], _version=self.status["version"])
            return selected

    def progress(self, message):
        with self.lock:
            self.status["message"] = str(message)

    def current_status(self):
        with self.lock:
            return dict(self.status, has_latest=self.latest is not None)

    def start_refresh(self):
        with self.lock:
            if not self.status["running"]:
                self.status.update(running=True, error="", message="Jungiamasi prie „EduPage“…")
                threading.Thread(target=self.refresh, daemon=True).start()
            return dict(self.status, has_latest=self.latest is not None)

    def refresh(self):
        try:
            fresh = fetch_timetable(progress=self.progress)
            if not fresh.get("groups") or not fresh.get("lessons"):
                raise ValueError("Šaltinis negrąžino užsiėmimų. Pabandykite vėliau.")
            self.progress("Tikrinami IPTF metiniai studijų grafikai…")
            try:
                sources = fetch_catalog()
            except Exception:
                sources = self.snapshot().get("catalog_sources") or []
                note = ("Naudojamas anksčiau įrašytas metinis grupių sąrašas." if sources
                        else "Rodomos tik „EduPage“ paskelbtos grupės.")
                fresh.setdefault("warnings", []).append("Metinių grafikų atnaujinti nepavyko. " + note)
            attach_catalog(fresh, sources)
            try:
                save_snapshot(self.path, fresh)
            except OSError:
                fresh.setdefault("warnings", []).append("Tvarkaraštis pasiekiamas tik šiame lange. Vietinės kopijos įrašyti nepavyko.")
            with self.lock:
                self.latest = fresh
                self.status.update(running=False, version=self.status["version"] + 1,
                                   message="Tvarkaraštis atnaujintas.", error="")
        except Exception as exc:
            with self.lock:
                self.status.update(running=False, message="Atnaujinti nepavyko.", error=str(exc))


class AppServer(ThreadingHTTPServer):
    daemon_threads = True


class Handler(BaseHTTPRequestHandler):
    def send_body(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def json_reply(self, value, status=200):
        self.send_body(status, json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode(), "application/json")

    def local_request(self):
        port = self.server.server_port
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        host = self.headers.get("Host", "").lower()
        origin = self.headers.get("Origin")
        if host not in allowed or (origin and origin != f"http://{host}"):
            self.json_reply({"error": "Naudokite programos vietinį adresą."}, 403)
            return False
        return True

    def do_GET(self):
        if not self.local_request():
            return
        path = urlsplit(self.path).path
        if path in STATIC_FILES:
            filename, kind = STATIC_FILES[path]
            self.send_body(200, RESOURCES[filename].encode("utf-8"), kind)
        elif path == "/api/timetable":
            query = parse_qs(urlsplit(self.path).query)
            try:
                self.json_reply(self.server.store.snapshot(query.get("source", ["auto"])[0],
                                                           describe="source" in query))
            except ValueError as exc:
                self.json_reply({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        elif path == "/api/status":
            self.json_reply(self.server.store.current_status())
        elif path == "/healthz":
            self.json_reply({"ready": True})
        elif path == "/favicon.ico":
            self.send_body(204, b"", "image/x-icon")
        else:
            self.json_reply({"error": "Šis adresas nerastas."}, 404)

    def payload(self):
        size = int(self.headers.get("Content-Length", 0))
        if not 0 <= size <= MAX_BODY:
            raise ValueError("Pateikta per daug duomenų.")
        if size and self.headers.get_content_type() != "application/json":
            raise ValueError("Duomenis pateikite JSON formatu.")
        value = json.loads(self.rfile.read(size)) if size else {}
        if not isinstance(value, dict):
            raise ValueError("Tikimasi duomenų objekto.")
        return value

    def do_POST(self):
        if not self.local_request():
            return
        try:
            path = urlsplit(self.path).path
            data = self.payload()
            query = parse_qs(urlsplit(self.path).query)
            def selected_snapshot():
                return self.server.store.snapshot(query.get("source", ["auto"])[0],
                                                  query.get("stamp", [None])[0])
            if path == "/api/refresh":
                self.json_reply(self.server.store.start_refresh(), HTTPStatus.ACCEPTED)
            elif path == "/api/published":
                group = data.get("group")
                if group is not None and (not isinstance(group, str) or not group.strip()):
                    raise ValueError("Pasirinkite grupę iš sąrašo.")
                self.json_reply(optimize_published(selected_snapshot(), group))
            elif path == "/api/session":
                selected = data.get("groups")
                if selected is not None and (not isinstance(selected, list) or not all(isinstance(s, str) for s in selected)):
                    raise ValueError("Pasirinkite grupes iš tvarkaraščio sąrašo.")
                if selected == []:
                    raise ValueError("Pasirinkite bent vieną grupę.")
                cached = selected_snapshot()
                if not cached["lessons"]:
                    raise ValueError("Pirmiausia atnaujinkite paskaitų tvarkaraštį.")
                result = make_session(cached, data["start_date"], data.get("days", 10), selected,
                                      end_date=data.get("end_date"),
                                      min_rest_days=data.get("min_rest_days", 0),
                                      include_classes=bool(data.get("include_classes", False)),
                                      a_week_start=data.get("a_week_start") or None)
                self.json_reply(result)
            elif path == "/api/solve":
                self.json_reply(solve_with_options(data, selected_snapshot))
            elif path == "/api/swap-rooms":
                self.json_reply(swap_rooms(data.get("config"), data.get("scheduled"),
                                           data.get("first_id"), data.get("second_id")))
            else:
                self.json_reply({"error": "Šis veiksmas nerastas."}, 404)
        except (ValueError, TypeError, KeyError, IndexError, OverflowError) as exc:
            self.json_reply({"error": str(exc) or "Patikrinkite pateiktus duomenis."}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self.log_error("Planavimo klaida: %r", exc)
            self.json_reply({"error": "Nepavyko apdoroti duomenų. Patikrinkite programos langą."}, 500)

    def log_request(self, code="-", size="-"):
        if isinstance(code, int) and code >= 400:
            super().log_request(code, size)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0, help="Vietinis HTTP prievadas (0 – laisvas)")
    parser.add_argument("--no-browser", action="store_true", help="Neatverti naršyklės")
    parser.add_argument("--state-dir", type=Path, default=STATE_DIR, help="Atsisiųstų duomenų aplankas")
    args = parser.parse_args()
    with AppServer(("127.0.0.1", args.port), Handler) as server:
        server.store = TimetableStore(args.state_dir / "timetable.json")
        if not server.store.current_status()["has_latest"]:
            server.store.start_refresh()
        address = f"http://127.0.0.1:{server.server_port}/"
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(errors="replace")
        print(f"Sesijos planuoklis   {address}\nUždarykite šį langą arba spauskite Ctrl+C, kad išjungtumėte programą.", flush=True)
        if not args.no_browser:
            threading.Timer(0.35, webbrowser.open, args=(address,)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


# Naršyklės sąsaja ir viešo tvarkaraščio nuskaitymas.
RESOURCES = {

    "index.html": r"""<!doctype html>
<html lang="lt">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="theme-color" content="#153f3d">
  <title>Sesijos planuoklis</title>
  <link rel="stylesheet" href="/static/style.css">
  <script defer src="/static/app.js"></script>
</head>
<body>
  <a class="skip" href="#main">Pereiti prie turinio</a>
  <div class="shell">
    <aside class="rail">
      <div class="brand"><span class="brand-mark" aria-hidden="true"><i></i><i></i><i></i></span><strong>Sesijos <br>planuoklis</strong></div>
      <nav class="navigation" aria-label="Pagrindinis meniu">
        <button data-nav="schedule" class="nav-button active" aria-current="page"><span class="nav-icon" aria-hidden="true">▦</span>Tvarkaraščiai</button>
        <button data-nav="published" class="nav-button"><span class="nav-icon" aria-hidden="true">▣</span>Paskelbti egzaminai</button>
        <button data-nav="plan" class="nav-button"><span class="nav-icon" aria-hidden="true">▤</span>Sesijos planavimas</button>
        <button data-nav="result" class="nav-button"><span class="nav-icon" aria-hidden="true">▥</span>Rezultatai</button>
      </nav>
      <div class="rail-foot">
        <span class="small-caps">Duomenų šaltinis</span>
        <a href="https://lik.edupage.org/timetable/" target="_blank" rel="noopener noreferrer">Kolegijos „EduPage“ <span aria-hidden="true">↗</span></a>
        <span id="update-time">Tikrinami duomenys…</span>
      </div>
    </aside>
    <main id="main" class="main" tabindex="-1">
      <div class="org-line"><span class="org-rule"></span>Lietuvos inžinerijos kolegija</div>
      <div id="dataset"></div>
      <div id="feedback" aria-live="polite"></div>
      <div id="screen"><h1>Tvarkaraščiai</h1><p>Kraunami duomenys…</p></div>
    </main>
  </div>
  <noscript>Programėlei reikia įjungto „JavaScript“.</noscript>
</body>
</html>
""",

    "style.css": r""":root {
  --ink: #172e2c;
  --muted: #526461;
  --deep: #164a44;
  --panel: #fff;
  --border: #d7dfd9;
  --pale: #f3f5ef;
  --lime: #d7ed9f;
  --shadow: 0 2px 6px rgba(27,52,43,.035);
  color-scheme: light;
  font: 15px/1.48 Inter, "Segoe UI", Arial, sans-serif;
  color: var(--ink);
  background: #f7f8f3;
}
* {box-sizing:border-box}
body {margin:0}
button, input, select {font:inherit}
button, select, summary, input[type=checkbox] {cursor:pointer}
button {border:0}
a {color:var(--deep)}
button:focus-visible, a:focus-visible, input:focus-visible, select:focus-visible, summary:focus-visible {outline:3px solid #49879b;outline-offset:3px}
button:disabled, input:disabled, select:disabled {opacity:.55;cursor:not-allowed}
.skip {position:fixed;left:8px;top:-80px;background:white;padding:8px;z-index:20}
.skip:focus {top:8px}
.shell {display:grid;grid-template-columns:216px minmax(0,1fr);min-height:100vh}
.rail {background:#143c39;color:#e5eee2;position:sticky;top:0;height:100dvh;display:flex;flex-direction:column;padding:36px 17px 24px}
.brand {display:flex;align-items:center;gap:12px;padding:0 12px 37px;border-bottom:1px solid #40625b}
.brand strong {font-size:23px;line-height:1.04;letter-spacing:-.7px;font-weight:650}
.brand-mark {position:relative;display:grid;gap:3px;grid-template-columns:repeat(3,5px);align-items:end;justify-content:center;width:39px;height:40px;border-radius:10px;color:var(--lime);background:#28544e;padding:9px 5px}
.brand-mark i {display:block;background:currentColor;border-radius:1px;height:12px}
.brand-mark i:nth-child(2){height:21px}
.brand-mark i:nth-child(3){height:16px}
.navigation {display:grid;gap:6px;padding-top:26px}
.nav-button {display:flex;gap:12px;align-items:center;text-align:left;background:transparent;color:#d4e4dc;padding:11px 12px;border-radius:7px;line-height:1.2;font-size:14px;font-weight:600;min-height:42px}
.nav-button:hover {background:#214b44}
.nav-button.active {background:#d9eda9;color:#1b3d34}
.nav-icon {width:17px;font-size:20px;line-height:1;font-family:"Segoe UI Symbol",sans-serif;font-weight:400}
.rail-foot {margin-top:auto;border-top:1px solid #40625b;padding:18px 10px 0;display:grid;gap:7px}
.small-caps {font-size:10px;letter-spacing:1px;text-transform:uppercase;font-weight:750}
.rail-foot .small-caps {color:#b4c8ba}
.rail-foot a {color:#eef2df;text-decoration:none;font-size:14px;font-weight:600}
.rail-foot a span {color:var(--lime);margin-left:3px}
#update-time {font-size:11px;line-height:1.5;color:#c6d9cd}
.main {min-width:0;padding:31px clamp(22px,3.8vw,66px) 48px;outline:none}
.org-line {display:flex;align-items:center;gap:8px;color:#597169;font-size:12px;font-weight:600;margin-bottom:16px}
.org-rule {width:20px;height:2px;background:#839c77}
.heading {display:flex;align-items:flex-end;justify-content:space-between;gap:20px;margin-bottom:23px}
h1,h2,h3,p {margin:0}
h1 {font-size:clamp(34px,3.2vw,48px);font-weight:620;letter-spacing:-2px;line-height:1.08}
h2 {font-size:21px;font-weight:650;line-height:1.23;letter-spacing:-.6px}
h3 {font-size:16px;line-height:1.3}
.subtitle {max-width:780px;font-size:14px;color:var(--muted);margin-top:8px;line-height:1.45}
.actions {display:flex;align-items:center;flex-wrap:wrap;gap:8px}
.btn {display:inline-flex;align-items:center;justify-content:center;gap:8px;padding:9px 14px;min-height:39px;border-radius:6px;border:1px solid #c5d0c8;background:#fff;color:var(--ink);font-weight:620;font-size:13px;white-space:nowrap;line-height:1.3}
.btn:hover {background:#f0f3eb;border-color:#a8b8b1}
.btn.primary {color:white;background:var(--deep);border-color:var(--deep)}
.btn.primary:hover {background:#0d3935}
.btn.subtle {padding:4px 0;background:none;border:0;min-height:30px;color:var(--deep)}
.btn .glyph {font-size:17px;font-family:"Segoe UI Symbol",sans-serif;line-height:1}
.notice {display:flex;align-items:center;gap:9px;background:#e8f1d8;color:#26442f;padding:10px 13px;border:1px solid #cfdfbd;border-radius:6px;margin:0 0 16px;font-size:13px}
.notice.error {background:#fff0eb;border-color:#e4b7a9;color:#783328}
.notice button {background:transparent;color:inherit;margin-left:auto;padding:2px 6px;font-size:18px}
.metrics {display:grid;grid-template-columns:repeat(3,minmax(0,1fr));margin:0 0 20px;background:#fff;border:1px solid var(--border);border-radius:11px;box-shadow:var(--shadow);overflow:hidden}
.metric {position:relative;padding:15px 20px 17px}
.metric+.metric {border-left:1px solid var(--border)}
.metric .value {display:block;font-size:33px;line-height:1.12;font-weight:600;font-variant-numeric:tabular-nums;letter-spacing:-1.6px;margin:4px 0 0}
.metric .label {color:var(--muted);font-size:12px;font-weight:620}
.panel {background:white;border:1px solid var(--border);border-radius:11px;box-shadow:var(--shadow);overflow:hidden;margin-bottom:16px}
.panel-pad {padding:20px}
.panel-title {display:flex;align-items:flex-start;justify-content:space-between;gap:15px;flex-wrap:wrap;margin-bottom:13px}
.panel-title p, .helper {color:var(--muted);font-size:13px;line-height:1.45}
.panel-title p {margin-top:5px}
.controls {display:flex;align-items:flex-end;flex-wrap:wrap;gap:12px;padding:18px 20px;border-bottom:1px solid var(--border)}
.field {display:flex;flex-direction:column;gap:5px;font-size:12px;font-weight:620;min-width:0}
.field input, .field select, .data-table input[type=text], .data-table input[type=number], .filter-input {width:100%;height:37px;padding:7px 10px;background:white;border:1px solid #c3cdc5;border-radius:5px;color:var(--ink);font-size:13px;font-weight:450}
.field select {min-width:112px}
.field select.wide {min-width:min(220px,100%)}
.controls .field {flex:0 1 159px}
.controls .entity-field {flex-basis:220px}
.controls .segment {margin-left:auto}
.segment {display:inline-flex;gap:2px;background:#eff2ed;border:1px solid #dfe5df;border-radius:7px;padding:3px}
.segment button {border-radius:4px;background:transparent;color:#52645d;padding:7px 12px;line-height:1.3;font-size:13px;font-weight:600}
.segment button[aria-pressed=true] {background:white;color:var(--deep);box-shadow:0 1px 3px #253c381d}
.legend-header {padding:15px 20px 12px;display:flex;gap:12px;align-items:center;justify-content:space-between}
.legend-header span {color:var(--muted);font-size:12px}
.calendar-scroll,.table-wrap {overflow:auto}
.calendar {width:100%;border-collapse:collapse;table-layout:fixed;min-width:675px;font-size:12px}
.calendar th {background:#f6f7f1;color:#58665d;text-align:left;font-size:12px;font-weight:650;padding:9px 8px;border-top:1px solid var(--border);border-bottom:1px solid var(--border)}
.calendar .time-col {width:89px;padding-left:17px}
.calendar td {vertical-align:top;border-bottom:1px solid #e2e8e1;border-right:1px solid #e2e8e1;padding:4px;height:56px}
.calendar tr:last-child td {border-bottom:0}
.calendar td:last-child {border-right:0}
.calendar td.time {padding:10px 6px 6px 16px;font-size:12px;line-height:1.3;color:#314c43;font-variant-numeric:tabular-nums}
.time span {display:block;font-size:10px;color:var(--muted)}
.lesson {padding:5px 7px;border-radius:4px;border-left:3px solid var(--color,#6e9281);background:var(--fill,#edf4e9);margin-bottom:3px}
.lesson:last-child {margin:0}
.lesson strong {font-weight:650;display:block;font-size:12px;line-height:1.26;overflow-wrap:anywhere}
.lesson small {color:#42554e;display:block;font-size:10.5px;line-height:1.3;margin-top:3px;overflow-wrap:anywhere}
.empty {text-align:center;padding:35px 20px}
.empty h2 {margin-bottom:7px}
.empty p {color:var(--muted);margin:0 auto 15px;max-width:560px;font-size:14px}
.filters {display:flex;gap:15px;align-items:flex-end;flex-wrap:wrap;margin:12px 0}
.period-fields .field {flex:1 1 160px;min-width:0}
#period-hint {color:var(--deep);font-weight:600;margin:0 0 5px}
#period-hint.period-error {color:#a23826}
#rest-help,#daily-hint {margin:5px 0 12px}
.deadline-result {border-left:4px solid #348469}
.deadline-result.incomplete {border-left-color:#b57928}
.deadline-result h3 {font-size:15px;margin:18px 0 4px}
.deadline-result p {margin:5px 0 0}
.deadline-options {list-style:none;margin:10px 0 0;padding:0}
.deadline-options li {display:flex;align-items:center;gap:10px 20px;flex-wrap:wrap;border-top:1px solid var(--border);padding:12px 0;font-size:14px}
.deadline-options li:last-child {padding-bottom:0}
.deadline-options li div {flex:1 1 280px}
.deadline-options li span {font-weight:650;color:var(--deep);font-variant-numeric:tabular-nums}
.deadline-options .btn {white-space:normal;max-width:100%}
.staff-warning {display:block;margin:4px 0 0;color:#804405;font-size:12px;line-height:1.4;white-space:normal;overflow-wrap:anywhere}
.staff-warning b {font:700 15px "Segoe UI Symbol",sans-serif;color:#955408}
.staff-note {max-width:275px}
.data-table input[aria-describedby]:has(+ .staff-note .staff-warning) {border-color:#ab721e;background:#fff9e9}
.lesson .staff-warning {font-size:11px}
.legend-header + .staff-warning {padding:0 16px 12px}
.check {display:inline-flex;align-items:center;gap:8px;font-size:13px}
input[type=checkbox] {accent-color:#216653;width:16px;height:16px;flex-shrink:0}
.check input {margin:0}
.group-top {display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:14px 0 10px}
.group-top .filter-input {width:210px}
.group-grid {display:grid;grid-template-columns:repeat(auto-fill,minmax(104px,1fr));gap:7px;max-height:210px;overflow:auto;padding:4px}
.group-grid label {border:1px solid #d7dfd7;border-radius:5px;padding:7px 8px;background:#f9faf7;cursor:pointer}
.group-grid label:has(input:checked) {background:#e8f1de;border-color:#bad0b2}
.inline {display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.bottom-actions {display:flex;justify-content:flex-end;gap:9px;flex-wrap:wrap;margin-top:15px}
details {border:1px solid var(--border);border-radius:7px;background:#fff;margin-top:12px}
summary {padding:11px 13px;font-size:14px;font-weight:620}
details .detail {padding:0 13px 13px}
.chip {padding:3px 8px;background:#eaf1de;color:#37573c;border-radius:5px;font-size:11px;white-space:nowrap}
.data-table {width:100%;border-collapse:collapse;font-size:13px;min-width:540px}
.data-table th {text-align:left;background:#f3f5ef;font-size:12px;font-weight:620;color:#53645b}
.data-table td,.data-table th {padding:8px 10px;border-bottom:1px solid #e3e9e1;vertical-align:middle}
.data-table tbody tr:last-child td {border-bottom:0}
.data-table input[type=number] {width:66px;height:31px}
.data-table input[type=text] {min-width:115px;height:31px}
.data-table .num {text-align:right;font-variant-numeric:tabular-nums}
.data-table .strong {color:#1f5a41;background:#f0f6e8;font-weight:650}
.data-table tr.disabled {color:#78877b}
.check-list {display:grid;gap:6px}
.tag-row {display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-top:9px}
.block {display:inline-flex;align-items:center;gap:6px;border:1px solid #dce5d8;border-radius:5px;font-size:12px;padding:4px 8px;background:#f5f7f1}
.block button {background:transparent;color:#5a645d;line-height:1.2;padding:1px;font-size:16px}
.split {display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,.85fr);gap:16px;margin-bottom:16px}
.split .panel {margin:0}
.panel-pad .table-wrap {margin-top:12px}
.dot {display:inline-block;width:7px;height:7px;border-radius:100%;background:#80a559}
.result-bar {display:flex;align-items:flex-end;gap:12px;flex-wrap:wrap;padding:16px 20px;border-bottom:1px solid var(--border)}
.result-bar .field {min-width:125px}
.result-bar .btn {margin-left:auto}
.data-table td.sequence-issue {min-width:190px;background:#fff7e6;box-shadow:inset 3px 0 #b57928}
.room-swap,.swap-unavailable {padding:14px 20px;border-bottom:1px solid var(--border)}
.swap-fields {display:grid;grid-template-columns:repeat(2,minmax(0,1fr)) auto;gap:12px;align-items:end;margin-top:8px}
.swap-fields select {min-width:0}
.swap-unavailable,.swap-feedback {font-size:13px;color:var(--muted)}
.swap-feedback:not(:empty) {margin-top:8px;color:var(--deep)}
.swap-feedback.error {color:#783328}
.scrolly {max-height:430px;overflow:auto}
.scrolly thead th {position:sticky;top:0;z-index:1}
.caption {font-size:12px;color:var(--muted)}
.metric-note,.source-caption,.row-sub {display:block;color:var(--muted);font-size:12px;line-height:1.4}
.metric-note,.source-caption {margin-top:4px}
.row-sub {font-size:11px;margin-top:3px}
.controls .source-field {flex:1 1 235px;max-width:435px}
.controls .source-field select {min-width:0}
.no-wrap {white-space:nowrap}
.dated-tools {display:flex;gap:12px;flex-wrap:wrap;padding:6px 20px 14px}
@media(max-width:980px) {
  .shell {grid-template-columns:186px minmax(0,1fr)}
  .rail {padding-left:12px;padding-right:12px}
  .main {padding:25px 20px 40px}
  .heading {align-items:flex-start;flex-wrap:wrap;gap:13px}
  .split {grid-template-columns:1fr}
}
@media(max-width:720px) {
  .shell {display:block}
  .rail {position:static;height:auto;padding:10px 14px 9px;gap:7px}
  .brand {padding:0;border:0;gap:8px}
  .brand strong {font-size:17px}.brand strong br {display:none}.brand strong br:after {content:" "}
  .brand-mark {width:24px;height:25px;padding:4px;grid-template-columns:repeat(3,3px);gap:2px;border-radius:5px}
  .brand-mark i {height:8px}.brand-mark i:nth-child(2){height:16px}.brand-mark i:nth-child(3){height:12px}
  .navigation {display:flex;gap:4px;flex-wrap:wrap;padding:0}
  .nav-button {font-size:12px;min-height:34px;padding:7px 9px;gap:6px}
  .nav-icon {width:14px;font-size:16px}
  .rail-foot {display:none}
  .main {padding:18px 12px 32px}
  .org-line {font-size:11px;margin-bottom:12px}
  .heading {margin-bottom:16px}
  .metric {padding:10px 12px 13px}.metric .value {font-size:27px}
  .controls,.panel-pad {padding:13px}
  .controls .field,.controls .entity-field {flex:1 1 110px}
  .controls .segment {margin-left:0}
  .legend-header {padding:12px 13px}
  .result-bar {padding:13px}.result-bar .btn {margin-left:0}
  .room-swap,.swap-unavailable {padding:13px}
  .swap-fields {grid-template-columns:1fr}
  .swap-fields .btn {justify-self:start}
}
@media(prefers-reduced-motion:no-preference){.btn,.nav-button {transition:background .12s,border-color .12s}}


.dataset {display:flex;align-items:center;justify-content:space-between;gap:8px 18px;flex-wrap:wrap;margin:0 0 18px;padding:12px 16px;border:1px solid #d5e0c3;border-radius:9px;background:#f0f5e6;color:#274938}
.dataset.latest {background:#e8f4f3;border-color:#c5dedb}
.dataset strong {font-size:14px}
.dataset small {display:block;color:var(--muted);font-size:13px}
.dataset .btn {max-width:100%;white-space:normal}

.coverage {margin:-5px 0 16px;font-size:13px;color:var(--muted)}
.coverage strong {color:var(--ink);font-weight:620}
.entry-total {display:block;padding:0 20px 10px;color:var(--muted);font-size:13px}
.legend-header>div {min-width:0;overflow-wrap:anywhere}
.legend-header>span {flex:0 1 190px;text-align:right}
.group-grid label:has(input:disabled) {color:var(--muted);cursor:default;background:#f4f4f2}
@media(max-width:720px) {
  .legend-header {flex-wrap:wrap}
  .legend-header>span {flex:auto;text-align:left}
  .controls .source-field {flex-basis:100%;min-width:0}
}

.rail {overflow:auto}
.nav-button {overflow-wrap:anywhere}
.nav-button .nav-icon {flex-shrink:0}
.legend-header [data-action=to-published] {margin-top:10px;max-width:100%;white-space:normal}
.proposal-note,.published-reason {padding:12px 16px;border:1px solid #e8d8ae;background:#fff9e9;color:#69491c;font-size:14px;border-radius:8px;margin-bottom:16px}
.published-actions .field {flex:0 1 270px;max-width:100%}
.published-actions .btn {padding:11px 16px;white-space:normal}
.published-actions .helper,.published-summary .helper,.published-table-top .helper {margin-top:8px}
.published-summary {margin:20px 0}
.published-summary .metrics {margin:12px 0}
.published-summary .published-reason {margin-top:12px}
.published-table-top {padding:18px 20px 14px}
.published-table-top .filters {align-items:center;margin-top:12px}
.published-table-top .btn {margin-left:auto}
.published-table .scrolly {max-height:62vh}
.published-table .data-table {min-width:655px}
.published-time {font-variant-numeric:tabular-nums;white-space:nowrap}
.published-time time,.published-time span {display:block}
.published-time time {font-weight:620}
.proposed-row {background:#f1f8eb}
.proposed-row td:nth-child(4),.proposed-row td:nth-child(4) small {color:#185740;font-weight:650}
@media(max-width:720px){
  .published-summary .metrics {grid-template-columns:1fr}
  .published-summary .metric {display:grid;grid-template-columns:1fr auto;align-items:center;gap:0 10px}
  .published-summary .metric .value {grid-column:2;grid-row:1/3;font-size:24px}
  .published-summary .metric+.metric {border:0;border-top:1px solid var(--border)}
  .published-actions .field,.published-actions .btn {flex:1 1 100%;width:100%}
  .published-table-top {padding:13px}
  .published-table-top .btn {margin-left:0}
}

.live-load p {max-width:65ch;color:var(--muted);margin:10px 0 18px}
.live-load progress {accent-color:var(--deep);width:min(420px,100%);height:12px}
.notice {overflow-wrap:anywhere}
""",

    "app.js": r""""use strict";
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const unique = xs => [...new Set(xs.filter(Boolean))].sort((a,b) => a.localeCompare(b,"lt",{numeric:true}));
const dayNames = ["Pirmadienis","Antradienis","Trečiadienis","Ketvirtadienis","Penktadienis","Šeštadienis","Sekmadienis"];
const entityNames = {group:"Grupė", teacher:"Dėstytojas", room:"Auditorija"};
const cohortNames = {regular:"Nuolatinės studijos",part_time:"Ištęstinės studijos",short:"Trumposios studijos"};
const publicationKinds = {regular:"Reguliarus tvarkaraštis",part_time:"Ištęstinių studijų užsiėmimai",assessments:"Egzaminai ir konsultacijos"};
const palette = [["#7eaf96","#edf5ef"],["#a295c4","#f1edf7"],["#c69b69","#faf1e6"],["#6b9cad","#eaf3f6"],["#b6ad61","#f5f4e3"]];
const standardTimes = [["08:00","09:30"],["09:40","11:10"],["12:00","13:30"],["13:45","15:15"],["15:30","17:00"],["17:15","18:45"],["19:00","20:30"]];
const state = {
  page:"schedule", data:{groups:[],lessons:[]}, selected:new Set(), initialized:false, groupsQuery:"",
  by:"group", entity:"", week:"A", loading:false, refreshing:false, refreshPending:false, version:null,
  examGroups:[], publishedExams:[], publishedGroup:"", publishedResult:null, publishedFilter:"", publishedChanges:false, publishedBusy:false,
  session:null, result:null, sessionStage:"selection", examQuery:"", resultGroup:"", resultWeek:"", resultVariant:"improved",
  startDate:"", endDate:"", days:10, endFixed:false, restDays:0, includeClasses:false, aWeekStart:"", busy:false, notice:"", lastConfig:null,
  activeGroups:new Set(), eligibleGroups:new Set(), publications:[], forms:new Map(), preliminary:new Set(), publication:"", consultationDate:"", activityType:""
};
const screen = $("#screen");
function button(label, action, primary=false, extras="") {
  return `<button type="button" class="btn${primary?" primary":""}" data-action="${action}" ${extras}>${label}</button>`;
}
function options(values, selected="") {
  return values.map(v=>`<option value="${esc(v)}"${v===selected?" selected":""}>${esc(v)}</option>`).join("");
}
function dateISO(d) {
  return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;
}
function dateShort(iso) {
  const d = new Date(`${iso}T12:00:00`);
  if(!Number.isFinite(d.getTime())) return String(iso||"");
  return d.toLocaleDateString("lt-LT",{month:"short",day:"numeric",weekday:"short"});
}
function nextMonday(){
  const d = new Date(); d.setDate(d.getDate()+((8-d.getDay())%7||7)); return dateISO(d);
}
state.startDate=nextMonday();
function workdayEnd(start,n){
  if(!start||!Number.isInteger(n)||n<1||n>90)return "";
  const d=new Date(start+"T12:00:00");
  if(!Number.isFinite(+d))return "";
  for(;;d.setDate(d.getDate()+1)){
    if(d.getDay()%6!==0&&--n===0)return dateISO(d);
  }
}
state.endDate=workdayEnd(state.startDate,state.days);
function syncPeriod(field){
  const first=$("#start-date"),last=$("#end-date"),days=$("#days");
  if(!first)return;
  const hint=$("#period-hint");
  if(field==="end-date")state.endFixed=true;
  if(field==="days")state.endFixed=false;
  state.startDate=first.value;
  last.min=first.value;
  if(field==="days"||(field==="start-date"&&!state.endFixed)){
    last.value=workdayEnd(first.value,days.valueAsNumber);
  }
  state.endDate=last.value;
  const d=new Date(first.value+"T12:00:00"),end=new Date(last.value+"T12:00:00");
  let n=0,final="";
  for(;d<=end&&n<=90;d.setDate(d.getDate()+1)){
    if(d.getDay()%6!==0){n++;final=dateISO(d);}
  }
  if(field!=="days"&&(field!=="start-date"||state.endFixed))days.value=n||"";
  state.days=Number(days.value);
  const error=!first.value||!last.value?"Įrašyk abi datas arba nuo 1 iki 90 darbo dienų.":
    end<new Date(first.value+"T12:00:00")?"Pabaiga negali būti ankstesnė už pradžią.":
    !n?"Pasirink bent vieną darbo dieną.":n>90?"Sesijai galima skirti iki 90 darbo dienų.":"";
  last.setCustomValidity(error);
  hint.classList.toggle("period-error",!!error);
  hint.textContent=error||"Paskutinė galima egzamino diena – "+final+" ("+dateShort(final)+").";
}
function restInput(n){
  return `<label class="field">Mažiausiai poilsio dienų<input id="rest-days" type="number" required min="0" max="90" step="1" aria-describedby="rest-help" value="${esc(n??0)}"></label>`;
}
const restHelp='<p class="helper" id="rest-help">Skaičiuojamos visos laisvos dienos tarp tos pačios grupės egzaminų, įskaitant savaitgalius. Pasirinkus 1, po pirmadienio egzamino kitas galimas trečiadienį. 0 reiškia, kad tarpas neprivalomas.</p>';
async function request(path, body) {
  if(path==="/api/session"||path==="/api/solve"||path==="/api/published"){
    const query=new URLSearchParams({source:state.data._source||"auto", stamp:state.data.updated_at||""});
    path+="?"+query;
  }
  const response = await fetch(path,{method:body===undefined?"GET":"POST",headers:body===undefined?{}:{"Content-Type":"application/json"},body:body===undefined?undefined:JSON.stringify(body),cache:"no-store"});
  let content = {};
  try {content = await response.json();} catch(err){throw new Error(`Tarnyba grąžino nesuprantamą atsakymą (HTTP ${response.status}).`);}
  if(!response.ok) throw new Error(content.error||content.message||`Užklausa nepavyko (HTTP ${response.status}).`);
  return content;
}
function notify(text, error=false) {
  state.notice=text;
  $("#feedback").innerHTML=text?`<div class="notice${error?" error":""}" role="${error?"alert":"status"}">${esc(text)}<button type="button" aria-label="Uždaryti pranešimą" data-action="dismiss">×</button></div>`:"";
}
// Flag possible spelling differences, never merge staff or rewrite a source name.
let staff=[],staffWarnings=new Map();
function nameParts(label){
  const value=label.trim().normalize("NFC");
  const match=value.match(/^(.+?)\s+((?:\p{L}\.?\s*){1,3})$/u);
  const fold=s=>s.toLocaleLowerCase("lt").normalize("NFD").replace(/\p{M}/gu,"").replace(/[.\s’-]/g,"");
  return {label,surname:fold(match?.[1]||value),initial:fold(match?.[2]||"")};
}
function nearSpelling(a,b){
  if(a===b)return true;
  if(Math.min(a.length,b.length)<4||Math.abs(a.length-b.length)>1)return false;
  if(a.length>b.length)return nearSpelling(b,a);
  let i=0;
  while(i<a.length&&a[i]===b[i])i++;
  if(a.length!==b.length)return a.slice(i)===b.slice(i+1);
  return a.slice(i+1)===b.slice(i+1)||
    (a[i]===b[i+1]&&a[i+1]===b[i]&&a.slice(i+2)===b.slice(i+2));
}
function checkName(label,listed=false){
  if(!listed&&staffWarnings.has(label))return staffWarnings.get(label);
  const n=nameParts(label);
  const match=staff.filter(v=>v.label!==label&&v.initial&&
    ((!n.initial||n.initial===v.initial)?nearSpelling(n.surname,v.surname):
      !listed&&n.surname===v.surname));
  if(match.length)return "Patikrink „"+label+"“. Panašus įrašas tvarkaraštyje – "+match.slice(0,3).map(x=>x.label).join(", ")+".";
  if(/[�\d?]/u.test(label))return "Patikrink įrašą „"+label+"“. Galbūt sugadintos raidės.";
  if(!n.initial)return "Prie „"+label+"“ nėra vardo inicialo.";
  return listed?"":"„"+label+"“ nėra įkeltame dėstytojų sąraše. Patikrink rašybą.";
}
function staffMessage(names){
  return names?.length?names.map(name=>checkName(name)).filter(Boolean).join(" "):"Nenurodytas dėstytojas.";
}
function warningMarkup(message){
  return message?'<span class="staff-warning"><b aria-hidden="true">⚠</b> '+esc(message)+'</span>':"";
}
function staffText(names){
  return esc(names.join(", ")||"Nenurodyta")+warningMarkup(staffMessage(names));
}
function refreshExamWarnings(typing=false){
  const flagged=$$('#exam-rows tr[data-warn="1"]').length;
  $("#warn-count").textContent="Tik su įspėjimais ("+flagged+")";
  const box=$("#warn-only");
  if(!flagged&&!typing)box.checked=false;
  box.disabled=!flagged&&!box.checked;
  if(!typing)filterExams();
}
function editStaff(el){
  const i=Number(el.dataset.exam),exam=state.session.exams[i];
  const names=unique(el.value.split(";").map(t=>t.trim()));
  const message=staffMessage(names),row=el.closest("tr");
  $("#staff-"+i).innerHTML=warningMarkup(message);
  row.dataset.warn=message?"1":"0";
  row.dataset.search=[exam.group,exam.subject,...names].join(" ").toLocaleLowerCase("lt");
  exam.teachers=names;
  refreshExamWarnings(true);
}
function teachersOf(l) {return Array.isArray(l.teachers) ? l.teachers : l.teacher ? [l.teacher] : [];}
function roomsOf(l) {return Array.isArray(l.rooms) ? l.rooms : l.room ? [l.room] : [];}
function matchesEntity(l) {
  if(state.by==="group")return l.group===state.entity;
  return (state.by==="teacher"?teachersOf(l):roomsOf(l)).includes(state.entity);
}
function publicationId(l){return l.schedule_id||"regular";}
function availablePublications(){
  const found=new Set(state.data.lessons.filter(matchesEntity).map(publicationId));
  if(found.size)return state.publications.filter(p=>found.has(p.id));
  return state.by==="group"?state.publications.filter(p=>p.groups.includes(state.entity)):[];
}
function rangeLabel(p){
  if(p.valid_from&&p.valid_to)return p.valid_from===p.valid_to?p.valid_from:`${p.valid_from} – ${p.valid_to}`;
  if(p.valid_from)return `nuo ${p.valid_from}`;
  return p.valid_to?`iki ${p.valid_to}`:"";
}
function publicationName(p){
  if(p.kind==="assessments"&&p.id.endsWith("-exam"))return "Paskelbti egzaminai ir gynimai";
  return publicationKinds[p.kind]||p.title||"Užsiėmimai";
}
function needsWeek(){
  return state.data.lessons.some(l=>!l.date&&state.recurring.has(publicationId(l)));
}
function coverage(){
  const planned=state.eligibleGroups.size,viewOnly=state.activeGroups.size-planned;
  const noRegular=!state.hasRegular;
  const explanation=noRegular?"Reguliariųjų paskaitų tvarkaraščio šioje kopijoje nėra. ":"";
  const details=viewOnly?" Grupių tik su atsiskaitymų ir konsultacijų įrašais – "+viewOnly+".":"";
  const groupInfo=planned?"Grupių su dalykais bandomajai sesijai – "+planned+".":"Šioje kopijoje nėra paskaitų dalykų bandomajai sesijai.";
  return explanation+groupInfo+details;
}
function selectedPublication(choices){
  return choices.find(p=>p.id===state.publication)||choices.find(p=>p.kind==="regular")||choices[0];
}
function cohortGroups(kind){
  const fallback=new Set(state.publications.filter(p=>p.kind===kind).flatMap(p=>p.groups));
  return new Set([...state.eligibleGroups].filter(g=>state.forms.has(g)?state.forms.get(g)===kind:fallback.has(g)));
}
function entityValues(kind) {
  if(kind==="group") return state.data.groups;
  return unique(state.data.lessons.flatMap(l=>kind==="teacher"?teachersOf(l):roomsOf(l)));
}
function entityOptions(){
  const values=entityValues(state.by);
  if(state.by==="teacher")return values.map(v=>`<option value="${esc(v)}"${v===state.entity?" selected":""}>${checkName(v)?"⚠ ":""}${esc(v)}</option>`).join("");
  if(state.by!=="group")return options(values,state.entity);
  const groupOption=g=>`<option value="${esc(g)}"${g===state.entity?" selected":""}>${esc(g)}${state.activeGroups.has(g)?"":" – laikai nepaskelbti"}</option>`;
  if(!state.forms.size)return values.map(groupOption).join("");
  return [...Object.entries(cohortNames),["","Kitos grupės"]].map(([key,title])=>{
    const groups=values.filter(g=>(cohortNames[state.forms.get(g)]?state.forms.get(g):"")===key);
    return groups.length?`<optgroup label="${esc(title)}">${groups.map(groupOption).join("")}</optgroup>`:"";
  }).join("");
}
function sourceTimestamp(t){
  if(!t) return "";
  const d=new Date(t);
  return Number.isFinite(d.getTime())?d.toLocaleString("lt-LT",{dateStyle:"short",timeStyle:"short"}):String(t);
}
function sourceBanner(){
  const stamp=sourceTimestamp(state.data.updated_at);
  const warnings=(state.data.warnings||[]).filter(w=>/Metinių grafikų atnaujinti nepavyko|Vietinės kopijos įrašyti nepavyko/i.test(w));
  $("#dataset").innerHTML=stamp?`<div class="dataset latest"><div><strong>„EduPage“ tvarkaraštis · ${esc(stamp)}</strong><small>Rodomi paskutinį kartą gauti duomenys. Patikrink konkretaus tvarkaraščio galiojimo laikotarpį.</small>${warnings.map(w=>`<small>${esc(w)}</small>`).join("")}</div></div>`:"";
}
function firstLoad(){
  const loading=state.refreshing||state.refreshPending;
  const title=loading?"Gaunami kolegijos tvarkaraščiai":"Tvarkaraščių gauti nepavyko";
  const tip=loading?"Pirmą kartą programa nuskaito „EduPage“ lenteles. Tai gali užtrukti kelias minutes. Palik programos langą atidarytą.":"Patikrink interneto ryšį ir ar įdiegta „Microsoft Edge“ arba „Google Chrome“. Kai ryšys veiks, bandyk dar kartą.";
  return heading("Tvarkaraščiai","Lietuvos inžinerijos kolegijos IPTF")+`<section class="panel panel-pad live-load" aria-busy="${loading}">
    <h2>${title}</h2><p>${tip}</p>
    ${loading?'<progress aria-label="Skaitomi tvarkaraščiai"></progress>':button("Bandyti dar kartą","refresh",true)}
  </section>`;
}
function setData(data){
  const catalog=data.catalog||[];
  state.forms=new Map(catalog.filter(entry=>entry.group&&entry.study_form).map(entry=>[entry.group,entry.study_form]));
  state.preliminary=new Set(catalog.filter(entry=>entry.preliminary).map(entry=>entry.group));
  const listed=[...(data.groups||[]),...(data.catalog_groups||[]),...catalog.map(entry=>entry.group),...(data.schedules||[]).flatMap(p=>p.groups||[])];
  state.data={...data,groups:unique(listed.map(g=>typeof g==="string"?g:g?.name)),lessons:data.lessons||[]};
  staff=entityValues("teacher").map(nameParts);
  staffWarnings=new Map(staff.map(n=>[n.label,checkName(n.label,true)]));
  const groups=state.data.groups;
  state.publications=(data.schedules?.length?data.schedules:[{id:"regular",title:"Reguliarus tvarkaraštis",kind:"regular",groups}]).map(p=>({...p,groups:p.groups||[]}));
  state.activeGroups=new Set(state.data.lessons.map(l=>l.group));
  state.publishedExams=state.data.lessons.filter(l=>l.activity_type==="exam"&&l.date);
  state.examGroups=unique(state.publishedExams.map(l=>l.group));
  state.publishedGroups=new Set(state.publications.flatMap(p=>p.groups));
  state.recurring=new Set(state.publications.filter(p=>p.kind==="regular").map(p=>p.id));
  state.hasRegular=state.data.lessons.some(l=>state.recurring.has(publicationId(l)));
  const teaching=new Set(state.publications.filter(p=>p.kind==="regular"||p.kind==="part_time").map(p=>p.id));
  state.eligibleGroups=new Set(state.data.lessons.filter(l=>teaching.has(publicationId(l))).map(l=>l.group));
  if(!state.initialized&&!state.hasRegular){
    const dates=state.data.lessons.filter(l=>teaching.has(publicationId(l))).map(l=>l.date).filter(Boolean).sort();
    if(dates.length){
      const first=dates[0],last=dates.at(-1),start=new Date(first+"T12:00:00"),until=new Date(last+"T12:00:00");
      let workdays=0;
      for(let d=start;d<=until&&workdays<=90;d.setDate(d.getDate()+1))if(d.getDay()%6!==0)workdays++;
      if(workdays&&workdays<=90){state.startDate=first;state.endDate=last;state.days=workdays;}
    }
  }
  if(!state.initialized && groups.length){state.selected=new Set(state.eligibleGroups);state.initialized=true;}
  else state.selected=new Set([...state.selected].filter(g=>state.eligibleGroups.has(g)));
  const choices=entityValues(state.by);
  if(!choices.includes(state.entity)) state.entity=choices.find(g=>state.activeGroups.has(g))||choices[0]||"";
  const updated=sourceTimestamp(data.updated_at);
  state.version=data._version??state.version;
  sourceBanner();
  $("#update-time").textContent=updated?`Atnaujinta ${updated}`:"Duomenys dar neįkelti";
}
function navigate(page){
  state.page=page;
  for(const el of $$("[data-nav]")){
    const active=el.dataset.nav===page;
    el.classList.toggle("active",active);
    if(active) el.setAttribute("aria-current","page");else el.removeAttribute("aria-current");
  }
  render();
  window.scrollTo({top:0});
  $("#main").focus({preventScroll:true});
}
const draftKey=()=>"sesijos-planuoklis-live-v1-"+state.data._source;
const draftFields=["page","publishedGroup","by","entity","week","publication","consultationDate","activityType","startDate","days","endDate","endFixed","restDays","includeClasses","aWeekStart","sessionStage","session","result","lastConfig","resultVariant","resultGroup","resultWeek"];
function saveDraft(){
  if(!state.data.groups.length)return;
  try{
    const snapshot=Object.fromEntries(draftFields.map(k=>[k,state[k]]));
    snapshot.selected=[...state.selected];
    snapshot.updatedAt=state.data.updated_at;
    sessionStorage.setItem(draftKey(),JSON.stringify(snapshot));
  }catch(err){
    try {sessionStorage.removeItem(draftKey());}catch(storageError){}
    if(document.visibilityState==="visible")notify("Naršyklė negalėjo įsiminti šio plano. Rezultatus išsaugok CSV formatu.",true);
  }
}
function migrateDraftTeachers(draft){
  const known=new Set(entityValues("teacher"));
  function correct(name){
    if(typeof name!=="string"||!name.includes("�"))return name;
    const candidate=name.replace(/([šŠ])�/g,"$1").replace(/�([šŠ])/g,"$1").replaceAll("�","š");
    const possibilities=[candidate];
    if(name.startsWith("�"))possibilities.push(candidate[0].toLocaleUpperCase("lt")+candidate.slice(1));
    const matches=[...new Set(possibilities)].filter(value=>known.has(value));
    return matches.length===1?matches[0]:name;
  }
  function updateRows(rows){
    let changed=false;
    for(const row of rows||[]){
      if(Array.isArray(row.teachers)){
        const teachers=row.teachers.map(correct);
        if(teachers.some((t,i)=>t!==row.teachers[i])){row.teachers=[...new Set(teachers)];changed=true;}
      }
      if(row.kind==="teacher"&&correct(row.name)!==row.name){row.name=correct(row.name);changed=true;}
    }
    return changed;
  }
  function updateConfig(config){
    if(!config)return false;
    return [config.exams,config.blocks,config.class_blocks,config.previous].map(updateRows).some(Boolean);
  }
  if(draft.by==="teacher")draft.entity=correct(draft.entity);
  updateConfig(draft.session);
  const configChanged=updateConfig(draft.lastConfig);
  let resultChanged=false;
  for(const plan of [draft.result?.baseline,draft.result?.improved]){
    if(plan&&[plan.scheduled,plan.unscheduled].map(updateRows).some(Boolean))resultChanged=true;
  }
  return Boolean(draft.lastConfig&&draft.result&&(configChanged||resultChanged));
}
async function restoreDraft(){
  try{
    const draft=JSON.parse(sessionStorage.getItem(draftKey())||"null");
    if(!draft||draft.updatedAt!==state.data.updated_at||!Array.isArray(draft.selected))return;
    const recalculate=migrateDraftTeachers(draft);
    for(const k of draftFields)if(k in draft)state[k]=draft[k];
    if(!("endDate" in draft))state.endDate=workdayEnd(state.startDate,state.days);
    state.selected=new Set(draft.selected.filter(g=>state.eligibleGroups.has(g)));
    if(!["schedule","published","plan","result"].includes(state.page))state.page="schedule";
    if(recalculate){
      try {state.result=await request("/api/solve",state.lastConfig);}
      catch(err){
        state.result=null;
        if(state.page==="result"){state.page="plan";state.sessionStage="edit";state.session??=state.lastConfig;}
        notify("Atkurti planavimo nustatymai. Perskaičiuok tvarkaraštį su patikslintomis dėstytojų pavardėmis.",true);
      }
      saveDraft();
    }
  }catch(err){/* A disabled or full browser store does not prevent planning. */}
}
window.addEventListener("pagehide",saveDraft);
function heading(title,sub,actions=""){
  return `<div class="heading"><div><h1>${esc(title)}</h1>${sub?`<p class="subtitle">${esc(sub)}</p>`:""}</div><div class="actions">${actions}</div></div>`;
}
function metric(value,label,note=""){return `<div class="metric"><span class="label">${esc(label)}</span><strong class="value">${esc(value)}</strong>${note?`<span class="metric-note">${esc(note)}</span>`:""}</div>`;}
function empty(title,body,action=""){return `<section class="panel empty"><h2>${esc(title)}</h2><p>${esc(body)}</p>${action}</section>`;}
function syncButton(){
  return button(`<span class="glyph" aria-hidden="true">↻</span>${state.refreshing?"Atnaujinama…":"Atnaujinti iš „EduPage“"}`,"refresh",false,state.refreshing?"disabled":"");
}
function askForData(){return empty("Tvarkaraščių dar nėra","Atsisiųsk paskelbtų grupių tvarkaraščius iš kolegijos „EduPage“.",syncButton());}
function getLessonColor(subject) {
  let hash=0; for(const c of subject) hash=(hash*31+c.charCodeAt(0))|0;
  return palette[Math.abs(hash)%palette.length];
}
function lessonCard(l){
  const [color,fill]=getLessonColor(l.subject||"");
  const extra=[];
  if(state.by!=="group")extra.push(l.group);
  if(l.subgroup)extra.push(l.subgroup);
  if(state.by!=="teacher")extra.push(...teachersOf(l));
  if(state.by!=="room" && roomsOf(l).length)extra.push(roomsOf(l).join(", "));
  if(l.remote)extra.push("Nuotoliu");
  return `<div class="lesson" style="--color:${color};--fill:${fill}"><strong>${esc(l.subject)}</strong>${extra.length?`<small>${esc(extra.filter(Boolean).join(" · "))}</small>`:""}${state.by!=="teacher"&&teachersOf(l).length?warningMarkup(staffMessage(teachersOf(l))):""}</div>`;
}
function calendar(published){
  const lessons=published.filter(l=>l.week===state.week);
  const cols=new Map(), slots=new Map();
  const days=dayNames.slice(0,lessons.reduce((n,l)=>Math.max(n,Number(l.day)+1),5));
  for(const l of lessons){
    const timeKey=`${l.start}|${l.end}`;
    const key=`${l.day}|${timeKey}`;
    if(!cols.has(key))cols.set(key,[]);
    cols.get(key).push(l);
    slots.set(timeKey,[l.start,l.end]);
  }
  const regular=new Map(standardTimes.map(t=>[t.join("|"),t]));
  if([...slots.keys()].every(k=>regular.has(k)))for(const [k,v] of regular)slots.set(k,v);
  const rows=[...slots].sort(([a],[b])=>a.localeCompare(b)).map(([k,[start,end]])=>`<tr><td class="time">${esc(start)}<span>${esc(end)}</span></td>${days.map((_,d)=>`<td>${(cols.get(`${d}|${k}`)||[]).map(lessonCard).join("")}</td>`).join("")}</tr>`).join("");
  return `<div class="calendar-scroll"><table class="calendar" aria-label="${esc(state.entity)} – ${state.week} savaitės tvarkaraštis"><thead><tr><th class="time-col" scope="col">Laikas</th>${days.map(d=>`<th scope="col">${d}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div>`;
}
function datedLessons(entries,publication){
  const dates=unique(entries.map(l=>l.date));
  const filter=dates.includes(state.consultationDate)?state.consultationDate:"";
  const assessment=publication.kind==="assessments";
  const types=unique(entries.map(l=>l.activity_label||l.subgroup||"Nenurodyta"));
  const type=assessment&&types.includes(state.activityType)?state.activityType:"";
  const ordered=entries.filter(l=>(!filter||l.date===filter)&&(!type||(l.activity_label||l.subgroup||"Nenurodyta")===type)).sort((a,b)=>
    String(a.date||"").localeCompare(String(b.date||""))||a.start.localeCompare(b.start)||a.group.localeCompare(b.group,"lt",{numeric:true})||a.subject.localeCompare(b.subject,"lt"));
  return `<div class="dated-tools"><label class="field">Užsiėmimų data<select id="consultation-date"><option value="">Visos datos</option>${options(dates,filter)}</select></label>
  ${assessment?`<label class="field">Veikla<select id="activity-type"><option value="">Visos veiklos</option>${options(types,type)}</select></label>`:""}</div>
  <span class="entry-total">Rodoma ${ordered.length} iš ${entries.length}</span><div class="table-wrap scrolly"><table class="data-table"><thead><tr><th>Data ir savaitės diena</th><th>Laikas</th><th>Grupė</th><th>Dalykas</th>${assessment?"<th>Veikla</th>":""}<th>Dėstytojai</th><th>Vieta</th></tr></thead><tbody>
  ${ordered.map(l=>`<tr><td class="no-wrap">${esc(l.date||"Data nenurodyta")}${dayNames[l.day]?`<small class="row-sub">${dayNames[l.day]}</small>`:""}</td><td class="no-wrap">${esc(l.start)}–${esc(l.end)}</td><td>${esc(l.group)}${l.subgroup&&!assessment?`<small class="row-sub">${esc(l.subgroup)}</small>`:""}</td><td>${esc(l.subject)}</td>${assessment?`<td>${esc(l.activity_label||l.subgroup||"Nenurodyta")}</td>`:""}<td>${staffText(teachersOf(l))}</td><td>${esc(l.remote?"Nuotoliu":roomsOf(l).join(", ")||"Nenurodyta")}</td></tr>`).join("")||`<tr><td colspan="${assessment?7:6}">Šiam filtrui įrašų nėra.</td></tr>`}</tbody></table></div>`;
}
function schedule(){
  const data=state.data;
  const header=heading("Tvarkaraščiai","Peržiūrėk grupių, dėstytojų ir auditorijų užimtumą.",syncButton()+button("Planuoti sesiją →","to-plan",true,!data.lessons.length?"disabled":""));
  if(!data.groups.length) return header+empty("Tvarkaraščių dar nėra","Paspausk „Atnaujinti iš EduPage“, kad programa pati surastų paskelbtas grupes ir jų tvarkaraščius.");
  const publications=availablePublications(), active=selectedPublication(publications);
  const dated=active&&(active.kind!=="regular"||active.precise_dates===true);
  const entries=active?data.lessons.filter(l=>matchesEntity(l)&&publicationId(l)===active.id):[];
  const sourceTitle=active?.title||publicationKinds[active?.kind]||"Paskelbtas tvarkaraštis";
  const latest=data._source==="latest";
  const published=state.publishedGroups.size;
  const summary=latest?`<div class="coverage"><strong>„EduPage“ grupių skaičius – ${published}. Užsiėmimų įrašų – ${data.lessons.length}.</strong> ${esc(coverage())}</div>`:"";
  const readOnly=state.by==="group"&&state.activeGroups.has(state.entity)&&!state.eligibleGroups.has(state.entity);
  const canCompare=state.by==="group"&&state.examGroups.includes(state.entity);
  const note=readOnly?`<p class="source-caption">Šiai grupei paskelbtos tik atsiskaitymų ir konsultacijų datos. Naujų egzaminų sąrašui trūksta paskaitų duomenų.</p>`:"";
  const form=state.by==="group"?cohortNames[state.forms.get(state.entity)]:"";
  const preliminary=state.by==="group"&&state.preliminary.has(state.entity)?"Preliminari grupė":"";
  const weeks=new Set(entries.map(l=>l.week));
  if(!dated&&weeks.size&&!weeks.has(state.week))state.week=weeks.has("A")?"A":"B";
  const emptyText=state.by!=="group"?"Šiam pasirinkimui paskelbtų užsiėmimų nerasta.":active
    ?`„EduPage“ sąraše yra grupė ${state.entity}, bet jos dalykai ir užsiėmimų laikai šiame šaltinyje nepaskelbti.`
    :`${state.entity} nurodyta metiniame IPTF studijų grafike. „EduPage“ šiai grupei nepaskelbė išsamaus užsiėmimų tvarkaraščio.`;
  return header+`<div class="metrics">${metric(data.groups.length,"Grupės registre",`Su užsiėmimais – ${state.activeGroups.size}`)}${metric(entityValues("teacher").length,"Dėstytojai")}${metric(entityValues("room").length,"Auditorijos")}</div>
    ${summary}<section class="panel"><div class="controls"><label class="field">Rodyti pagal<select id="by">${Object.entries(entityNames).map(([k,v])=>`<option value="${k}"${state.by===k?" selected":""}>${{group:"Grupę",teacher:"Dėstytoją",room:"Auditoriją"}[k]}</option>`).join("")}</select></label>
    <label class="field entity-field">${entityNames[state.by]}<select id="entity" class="wide">${entityOptions()}</select></label>
    ${publications.length>1?`<label class="field source-field">Publikuotas tvarkaraštis<select id="publication">${publications.map(p=>`<option value="${esc(p.id)}"${active?.id===p.id?" selected":""} title="${esc(p.title)}">${esc(publicationName(p))}${rangeLabel(p)?" · "+esc(rangeLabel(p)):""}</option>`).join("")}</select></label>`:""}
    ${entries.length&&!dated?`<div class="segment" role="group" aria-label="Savaitė">${["A","B"].map(v=>`<button data-week="${v}" aria-pressed="${v===state.week}"${weeks.has(v)?"":" disabled"}>${v} savaitė</button>`).join("")}</div>`:""}</div>
    <div class="legend-header"><div><h2>${esc(state.entity||"Tvarkaraštis")}</h2><p class="source-caption">${[form,preliminary,active&&sourceTitle,active&&rangeLabel(active)].filter(Boolean).map(esc).join(" · ")}</p>${note}${canCompare?button("Palyginti paskelbtų egzaminų laikus →","to-published",false):""}</div>
    ${entries.length?`<span>${esc(dated?publicationName(active):state.week+" savaitė")}</span>`:""}</div>
    ${state.by==="teacher"&&state.entity?warningMarkup(checkName(state.entity)):""}
    ${entries.length?(dated?datedLessons(entries,active):calendar(entries)):`<div class="empty"><p>${esc(emptyText)}</p></div>`}</section>`;
}
// Published exam comparisons are kept separate from the editable course-based plan.
function choosePublished(group){
  state.publishedGroup=state.examGroups.includes(group)?group:"";
  state.publishedFilter="";
  state.publishedChanges=false;
  state.publishedResult=null;
}
function publishedRows(){
  const result=state.publishedResult;
  const group=result?state.publishedFilter:state.publishedGroup;
  return (result?.rows||state.publishedExams)
    .filter(r=>(!group||r.group===group)&&(!state.publishedChanges||r.changed))
    .sort((a,b)=>a.date.localeCompare(b.date)||a.start.localeCompare(b.start)||a.group.localeCompare(b.group,"lt")||a.subject.localeCompare(b.subject,"lt"));
}
function publishedLocation(row){
  return row.remote?"Nuotoliu":row.room||"Nenurodyta";
}
function publishedMoment(date,start,end){
  return `<time datetime="${esc(date)}">${esc(date)}</time><span>${esc(start)}–${esc(end)}</span>`;
}
function publishedSummary(result){
  const before=result.before,after=result.after;
  const comparison=before.consecutive_pairs+' → '+after.consecutive_pairs;
  const scope=result.group?"Grupė "+result.group:"Visos grupės";
  return `<section class="published-summary" aria-labelledby="comparison-title">
    <h2 tabindex="-1" id="comparison-title">${esc(scope)} · palyginimas</h2>
    <div class="metrics">
      ${metric(comparison,"Gretimų dienų poros","Paskelbta → siūloma")}
      ${metric(result.changed_rows,"Siūlomi keisti įrašai",`Iš viso egzaminų įrašų – ${before.rows}`)}
      ${metric(result.new_conflicts,"Nauji sutapimai","Pagal žinomą užimtumą")}
    </div>
    <p class="helper">Skaičiuojama po vieną porą, kai ta pati grupė laiko egzaminus dvi gretimas kalendorines dienas. Egzaminų skaičius per dieną porų skaičiaus nekeičia.</p>
    <p class="helper">${result.new_conflicts===0?"Papildomų sutapimų turimuose duomenyse nerasta. ":""}Prieš taikant pakeitimus reikėtų patvirtinti dėstytojų ir auditorijų užimtumą.</p>
    ${result.reason?`<p class="published-reason">${esc(result.reason)}</p>`:result.changed_rows?"":'<p class="published-reason">Pagal šiuos apribojimus geresnio varianto nerasta. Siūlomas laikas sutampa su paskelbtu.</p>'}
  </section>`;
}
function publishedPage(){
  const result=state.publishedResult;
  const busy=state.publishedBusy;
  const title=heading("Paskelbti egzaminai","Palygink „EduPage“ paskelbtus laikus ir patikrink, ar galima sumažinti egzaminų gretimomis dienomis.");
  const reminder=`<div class="proposal-note"><strong>Pasiūlymas yra bandomasis.</strong> Oficialus tvarkaraštis lieka nepakeistas. Laiką pasitikrink kolegijos „EduPage“.</div>`;
  if(!state.examGroups.length)return title+reminder+empty("Nėra paskelbtų egzaminų su datomis",result?.reason||"Skiltyje „Tvarkaraščiai“ galima iš naujo gauti duomenis iš „EduPage“.",button("Atverti tvarkaraščius","back-to-schedule",true));
  const optionsList=`<option value="">Visos grupės (${state.examGroups.length})</option>${options(state.examGroups,state.publishedGroup)}`;
  const busyAttr=busy?"disabled":"";
  const controls=`<section class="panel panel-pad published-actions" aria-label="Paskelbtų egzaminų palyginimas">
    <div class="filters">
      <label class="field">Kam siūlyti pakeitimus?<select id="published-group" ${busyAttr}>${optionsList}</select></label>
      ${button(busy?"Skaičiuojama…":"Optimizuoti paskelbtus egzaminus","compare-published",true,busyAttr)}
    </div>
    <p class="helper">Jei keli variantai vienodai sumažina gretimų dienų porų skaičių, pirmenybė teikiama tam pačiam laikui kitą dieną. Galima siūlyti ir kitą paskelbtą 90 min. laiką. Dalykas, trukmė, dėstytojas ir vieta išlieka tie patys. Atsižvelgiama į susietus egzaminus ir pogrupius.</p>
  </section>`;
  const rows=publishedRows();
  const canFilter=result&&!result.group&&Array.isArray(result.groups)&&result.groups.length>1;
  const groupFilter=canFilter?`<label class="field">Rodyti grupę<select id="published-filter"><option value="">Visos grupės</option>${options(result.groups,state.publishedFilter)}</select></label>`:"";
  const onlyChanged=result?`<label class="check"><input type="checkbox" id="published-changes"${state.publishedChanges?" checked":""}${result.changed_rows?"":" disabled"}>Tik siūlomi pakeitimai</label>`:"";
  const explanation=canFilter?'<p class="helper">Filtras keičia lentelės ir CSV turinį. Suvestinė viršuje apima visas kartu vertintas grupes.</p>':"";
  const lines=rows.map(r=>`<tr${r.changed?' class="proposed-row"':""}>
    <td class="no-wrap">${esc(r.group)}</td>
    <td>${esc(r.subject)}${r.subgroup?`<small class="row-sub">${esc(r.subgroup)}</small>`:""}</td>
    <td class="published-time">${publishedMoment(r.date,r.start,r.end)}</td>
    ${result?`<td class="published-time">${publishedMoment(r.proposed_date||r.date,r.proposed_start||r.start,r.proposed_end||r.end)}<small class="row-sub">${r.changed?"Siūloma keisti":"Be pakeitimų"}</small></td>`:""}
    <td>${esc(r.teacher||"Nenurodyta")}</td><td>${esc(publishedLocation(r))}</td>
  </tr>`).join("");
  const table=`<section class="panel published-table" aria-labelledby="published-title">
    <div class="published-table-top">
      <h2 id="published-title">${result?"Paskelbtas ir siūlomas laikas":"Paskelbtas laikas"}</h2>
      <div class="filters">${groupFilter}${onlyChanged}<span class="caption">Rodoma įrašų – ${rows.length}</span>
        ${button("Išsaugoti CSV","export-published",false,rows.length&&!busy?"":"disabled")}</div>${explanation}
    </div>
    <div class="table-wrap scrolly" role="region" aria-label="Egzaminų lentelė" tabindex="0">
      <table class="data-table"><thead><tr><th scope="col">Grupė</th><th scope="col">Dalykas ir veikla</th><th scope="col">Paskelbta</th>${result?'<th scope="col">Siūloma</th>':""}<th scope="col">Dėstytojas</th><th scope="col">Vieta</th></tr></thead>
      <tbody>${lines||`<tr><td colspan="${result?6:5}">Šiam pasirinkimui įrašų nėra.</td></tr>`}</tbody></table>
    </div>
  </section>`;
  return title+reminder+controls+(result?publishedSummary(result):"")+table;
}
async function comparePublished(){
  if(state.publishedBusy||!state.examGroups.length)return;
  state.publishedBusy=true;
  const group=state.publishedGroup;
  render();
  notify("Tikrinamos paskelbtų egzaminų datos ir užimtumas…");
  let error="";
  try{
    const result=await request("/api/published",group?{group}:{});
    state.publishedResult=result;
    state.publishedFilter="";
    state.publishedChanges=false;
  }catch(err){
    error=err.message;
  }finally{
    state.publishedBusy=false;
    if(state.page==="published"){
      render();
      notify(error||"",!!error);
      if(!error)$("#comparison-title")?.focus({preventScroll:true});
    }
  }
}
function exportPublished(){
  const result=state.publishedResult;
  const rows=publishedRows();
  if(!rows.length)return;
  const headers=["Grupė","Dalykas","Veikla arba pogrupis","Paskelbta data","Paskelbta pradžia","Paskelbta pabaiga"];
  if(result)headers.push("Siūloma data (bandomoji)","Siūloma pradžia","Siūloma pabaiga","Siūloma keisti");
  headers.push("Dėstytojas","Vieta","Duomenų kopija");
  if(result)headers.push("Vertintos grupės");
  const values=rows.map(r=>{
    const row=[r.group,r.subject,r.subgroup,r.date,r.start,r.end];
    if(result)row.push(r.proposed_date||r.date,r.proposed_start||r.start,r.proposed_end||r.end,r.changed?"Taip":"Ne");
    row.push(r.teacher,publishedLocation(r),state.data.updated_at);
    if(result)row.push(result.group||"Visos grupės");
    return row;
  });
  saveCsv([headers,...values],result?"egzaminu-pasiulymas.csv":"paskelbti-egzaminai.csv");
}

function groupGrid(){
  const q=state.groupsQuery.toLocaleLowerCase("lt");
  const groups=state.data.groups.filter(g=>g.toLocaleLowerCase("lt").includes(q)).sort((a,b)=>Number(state.eligibleGroups.has(b))-Number(state.eligibleGroups.has(a)));
  return groups.length ? groups.map(g=>`<label class="check"${state.eligibleGroups.has(g)?"":' title="Paskaitų ar ištęstinių studijų dalykai nepaskelbti"'}><input type="checkbox" data-group="${esc(g)}"${state.selected.has(g)?" checked":""}${state.eligibleGroups.has(g)?"":" disabled"}>${esc(g)}</label>`).join("") : `<span class="caption">Grupių nerasta.</span>`;
}
function selectionPage(){
  const headingText=heading("Sesijos planavimas","Bandomajai sesijai programa sudaro egzaminų sąrašą pagal paskaitų dalykus. Paskelbtas datas gali palyginti skiltyje „Paskelbti egzaminai“.");
  if(!state.data.lessons.length)return headingText+askForData();
  return headingText+`<form id="selection-form">
    <section class="panel panel-pad"><div class="panel-title"><div><h2>Sesijos laikotarpis</h2><p>Pasirink pabaigos datą arba įrašyk darbo dienų skaičių. Egzaminai vyksta pirmadieniais–penktadieniais iki nurodytos datos imtinai.</p></div></div>
    <div class="filters period-fields"><label class="field">Pirma sesijos diena<input id="start-date" type="date" required value="${esc(state.startDate)}"></label>
    <label class="field">Paskutinė sesijos diena<input id="end-date" type="date" required aria-describedby="period-hint" value="${esc(state.endDate)}"></label>
    <label class="field">Darbo dienų skaičius<input id="days" type="number" min="1" max="90" required value="${esc(state.days)}"></label>${restInput(state.restDays)}</div>
    <p class="helper" id="period-hint" aria-live="polite"></p>${restHelp}
    <label class="check"><input id="include-classes" type="checkbox"${state.includeClasses?" checked":""}>Atsižvelgti į paskelbtų užsiėmimų užimtumą</label>
    <div id="anchor-field"${state.includeClasses&&needsWeek()?"":" hidden"}><div class="filters"><label class="field">Žinomas A savaitės pirmadienis<input type="date" id="a-week-start" value="${esc(state.aWeekStart)}"${state.includeClasses&&needsWeek()?" required":""}></label></div>
    <p class="helper">A savaitės pradžia taikoma reguliariajam tvarkaraščiui. Kiti užsiėmimai priskiriami jų paskelbtoms datoms.</p></div>${needsWeek()?"":'<p class="helper">Tikslios datos žinomos. Pažymėjus šį laukelį programa įvertins paskaitų, egzaminų ir konsultacijų laikus.</p>'}</section>
    <section class="panel panel-pad"><div class="panel-title"><div><h2>Grupės</h2><p>${esc(coverage())}</p><p>Kiekvienam pasirinktos grupės dalykui numatomas vienas egzaminas. Sąrašą galėsi redaguoti.</p></div><span class="chip" id="selected-count">Pasirinkta: ${state.selected.size}</span></div>
    <div class="group-top"><input class="filter-input" id="group-search" type="search" aria-label="Ieškoti grupės" placeholder="Ieškoti grupės" value="${esc(state.groupsQuery)}">
    <button class="btn subtle" type="button" data-action="all-groups">Pasirinkti visas</button>
    ${state.publications.some(p=>p.kind==="part_time")||state.forms.size?Object.entries(cohortNames).filter(([id])=>cohortGroups(id).size).map(([id,label])=>`<button class="btn subtle" type="button" data-cohort="${id}">${label}</button>`).join(""):""}
    <button class="btn subtle" type="button" data-action="no-groups">Išvalyti</button></div>
    <div class="group-grid" id="groups-grid">${groupGrid()}</div></section>
    <div class="bottom-actions"><button type="submit" class="btn primary" id="prepare-button"${!state.selected.size||state.busy?" disabled":""}>${state.busy?"Ruošiama…":"Paruošti egzaminų sąrašą →"}</button></div></form>`;
}
function filterExams(){
  const q=state.examQuery.toLocaleLowerCase("lt");
  const only=$("#warn-only")?.checked;
  for(const row of $$("#exam-rows tr")) row.hidden=!row.dataset.search?.includes(q)||(only&&row.dataset.warn!=="1");
}
function examEditor(cfg){
  const n=cfg.exams.filter(e=>e.enabled!==false).length;
  return `<section class="panel panel-pad"><div class="panel-title"><div><h2>Egzaminai</h2>
  <p>Patvirtink, kuriuos dalykus įtraukti į bandomąją egzaminų sesiją. Sunkumo žymą skirk pagal turimą informaciją.</p></div><span id="exam-count" class="chip">Įtraukti: ${n} / ${cfg.exams.length}</span></div>
  <div class="group-top"><input class="filter-input" id="exam-search" type="search" aria-label="Ieškoti egzamino, grupės arba dėstytojo" placeholder="Grupė, dalykas, pavardė" value="${esc(state.examQuery)}">
    <label class="check"><input id="warn-only" type="checkbox"><span id="warn-count">Tik su įspėjimais</span></label></div>
  <p class="helper">⚠ Pažymėtas pavardes patikrink pagal tvarkaraštį. Skirtingai parašytus dėstytojus programa planuoja atskirai.</p>
  <div class="table-wrap scrolly"><table class="data-table"><thead><tr><th>Įtraukti</th><th>Grupė</th><th>Dalykas</th><th>Dėstytojai</th><th>Studentai</th><th>Min.</th><th>Sunkus</th></tr></thead><tbody id="exam-rows">
  ${cfg.exams.map((e,i)=>{const search=`${e.group} ${e.subject} ${(e.teachers||[]).join(" ")}`.toLocaleLowerCase("lt");return `<tr${e.enabled===false?' class="disabled"':""}${search.includes(state.examQuery.toLocaleLowerCase("lt"))?"":" hidden"} data-search="${esc(search)}">
  <td><input aria-label="Įtraukti ${esc(e.group)} ${esc(e.subject)}" type="checkbox" data-exam="${i}" data-key="enabled"${e.enabled!==false?" checked":""}></td>
  <td>${esc(e.group)}</td><td>${esc(e.subject)}</td><td><input aria-label="Egzaminuotojai, atskirti kabliataškiais" type="text" data-exam="${i}" data-key="teachers" aria-describedby="staff-${i}" value="${esc((e.teachers||[]).join("; "))}"><div class="staff-note" id="staff-${i}" aria-live="polite">${warningMarkup(staffMessage(e.teachers))}</div></td>
  <td><input aria-label="Studentų skaičius" type="number" min="1" step="1" data-exam="${i}" data-key="size" value="${esc(e.size)}"></td>
  <td><input aria-label="Egzamino trukmė minutėmis" type="number" min="1" step="1" data-exam="${i}" data-key="duration" value="${esc(e.duration)}"></td>
  <td><input aria-label="Pažymėti kaip sunkų" type="checkbox" data-exam="${i}" data-key="hard"${e.hard?" checked":""}></td></tr>`;}).join("")}</tbody></table></div></section>`;
}
function blockOptions(kind,cfg){
  if(kind==="room")return unique(cfg.rooms.map(r=>r.name));
  if(kind==="teacher")return unique(cfg.exams.flatMap(e=>e.teachers||[]));
  return unique(cfg.exams.map(e=>e.group));
}
function blocksList(){
  return (state.session.blocks||[]).map((b,i)=>`<span class="block">${esc(entityNames[b.kind])}: ${esc(b.name)} · ${esc(dateShort(b.date))} · ${b.slot==null?"visa diena":esc(state.session.slots[b.slot]?.start||"")}<button type="button" aria-label="Pašalinti apribojimą" data-remove-block="${i}">×</button></span>`).join("");
}
function settingsEditor(cfg){
  return `<section class="panel panel-pad"><h2>Planavimo sąlygos</h2>
    <p class="helper">Studentų skaičius, auditorijų talpa ir egzamino trukmė yra bandomosios reikšmės. Jas galima pakeisti. Keli dėstytojai, priskirti tam pačiam egzaminui, užimami kartu.</p>
    <div class="filters"><label class="field">Grupės egzaminų per dieną riba<input type="number" required min="1" max="${cfg.slots.length}" value="${esc(cfg.max_per_day)}" id="per-day"${cfg.min_rest_days>0?" disabled":""}></label>${restInput(cfg.min_rest_days)}</div>
    ${restHelp}<p id="daily-hint" class="helper"${cfg.min_rest_days>0?"":" hidden"}>Kai poilsis privalomas, grupė gali laikyti tik vieną egzaminą per dieną.</p>
    <details><summary>Auditorijos ir jų talpa (${cfg.rooms.length})</summary><div class="detail">
    <div class="table-wrap scrolly"><table class="data-table"><thead><tr><th>Auditorija</th><th>Vietų skaičius</th></tr></thead><tbody>
    ${cfg.rooms.map((r,i)=>`<tr><td>${esc(r.name)}</td><td><input type="number" min="1" step="1" aria-label="Auditorijos ${esc(r.name)} talpa" data-room-index="${i}" value="${esc(r.capacity)}"></td></tr>`).join("")}
    </tbody></table></div></div></details>
    <details><summary>Grupių, dėstytojų ir auditorijų užimtumas</summary><div class="detail">
    <p class="helper">Pridėk laiką, kuriuo egzaminas negali vykti.</p>
    <div class="filters"><label class="field">Tipas<select id="block-kind">${Object.entries(entityNames).map(([k,v])=>`<option value="${k}">${v}</option>`).join("")}</select></label>
    <label class="field">Pavadinimas<select id="block-name">${options(blockOptions("group",cfg))}</select></label>
    <label class="field">Data<select id="block-date">${options(cfg.dates)}</select></label>
    <label class="field">Laikas<select id="block-slot"><option value="">Visa diena</option>${cfg.slots.map((s,i)=>`<option value="${i}">${esc(s.start)}–${esc(s.end)}</option>`).join("")}</select></label>
    ${button("Pridėti","add-block")}</div><div class="tag-row" id="blocks-list">${blocksList()}</div>
    ${cfg.class_blocks?.length?`<p class="caption">Iš paskelbtų užsiėmimų įtraukta užimtumo įrašų – ${cfg.class_blocks.length}.</p>`:""}</div></details></section>`;
}
function editPage(){
  const cfg=state.session;
  return heading("Sesijos planavimas",`${cfg.dates[0]} – ${cfg.dates.at(-1)} · ${unique(cfg.exams.map(e=>e.group)).length} grupės`,button("Keisti grupes ir datas","reselect"))+
  `<form id="editor-form">`+examEditor(cfg)+settingsEditor(cfg)+`<div class="bottom-actions"><button class="btn primary" type="submit"${state.busy?" disabled":""}>${state.busy?"Skaičiuojama…":"Sudaryti tvarkaraštį →"}</button></div></form>`;
}
function comparison(){
  const ms=[["Suplanuoti egzaminai","scheduled"],["Nesuplanuoti egzaminai","unscheduled"],["Grupės egzaminų poros gretimomis dienomis","consecutive_pairs"],["Grupės egzaminų poros tą pačią dieną","same_day_pairs"],["Sunkių egzaminų poros gretimomis dienomis","hard_consecutive_pairs"],["Trumpiausias tarpas tarp egzaminų (d.)","min_gap_days"],["Sutapimai","conflicts"]];
  ms.push(["Mažiausiai laisvų dienų tarp egzaminų","min_rest_days"]);
  ms.splice(4,0,["Sunkūs egzaminai iš eilės (poros)","hard_sequence_pairs"]);
  if(state.lastConfig?.previous?.length)ms.push(["Perkelti arba iš plano pašalinti egzaminai","changed_exams"]);
  const {baseline,improved}=state.result;
  return `<section class="panel panel-pad"><div class="panel-title"><div><h2>Metodų palyginimas</h2><p>Abu metodai išbandyti su tomis pačiomis sąlygomis.</p></div></div><div class="table-wrap">
  <table class="data-table"><thead><tr><th>Rodiklis</th><th class="num">Pirmas tinkamas laikas</th><th class="num">Optimizuotas</th></tr></thead><tbody>
  ${ms.map(([label,k])=>`<tr><td>${label}</td><td class="num">${esc(baseline.metrics[k]??"—")}</td><td class="num strong">${esc(improved.metrics[k]??"—")}</td></tr>`).join("")}</tbody></table></div>
  <p class="helper">Du sunkūs egzaminai eina iš eilės, jei tarp jų grupė nelaiko kito egzamino. Laisvos dienos šios poros neišskiria. Gretimomis dienomis laikomi egzaminai, kurių datos skiriasi viena kalendorine diena.</p></section>`;
}
function sequenceWarnings(plan){
  const exams=new Map(plan.scheduled.map(row=>[row.id,row]));
  const warnings=new Map();
  function mark(id,other,order){
    if(!warnings.has(id))warnings.set(id,[]);
    warnings.get(id).push(`${order} sunkus egzaminas – ${other.subject} (${other.date} ${other.start}).`);
  }
  for(const {first_id,second_id} of plan.hard_sequence_pairs||[]){
    const first=exams.get(first_id),second=exams.get(second_id);
    if(!first||!second)continue;
    mark(first_id,second,"Kitas");
    mark(second_id,first,"Ankstesnis");
  }
  return warnings;
}
function subjectCell(row,warnings){
  const messages=warnings.get(row.id);
  if(messages)return `<td class="sequence-issue">${esc(row.subject)}${warningMarkup("Sunkūs egzaminai iš eilės. "+messages.join(" "))}</td>`;
  return `<td>${esc(row.subject)}${row.hard?'<span class="row-sub">Sunkus egzaminas</span>':""}</td>`;
}
function weekKey(iso){
  const d=new Date(`${iso}T12:00:00`); d.setDate(d.getDate()-((d.getDay()+6)%7));return dateISO(d);
}
function resultRows(){
  const variant=state.result[state.resultVariant];
  return variant.scheduled.filter(r=>(!state.resultGroup||r.group===state.resultGroup)&&(!state.resultWeek||weekKey(r.date)===state.resultWeek))
    .sort((a,b)=>a.date.localeCompare(b.date)||a.start.localeCompare(b.start)||a.group.localeCompare(b.group,"lt"));
}
function swapOptions(exams){
  return exams.map(exam=>{
    const label=`${exam.group} · aud. ${exam.room} · ${exam.subject} · ${exam.date} ${exam.start}–${exam.end}`;
    return `<option value="${esc(exam.id)}">${esc(label)}</option>`;
  }).join("");
}
function roomSwapForm(rows,scheduled){
  if(!rows.length)return "";
  if(new Set(scheduled.map(exam=>exam.room)).size<2){
    return '<p class="swap-unavailable">Auditorijoms sukeisti reikia dviejų egzaminų skirtingose auditorijose.</p>';
  }
  const secondLabel=state.resultGroup||state.resultWeek?"Antras egzaminas (visas planas)":"Antras egzaminas";
  return `<form id="room-swap-form" class="room-swap" aria-labelledby="room-swap-title">
    <h3 id="room-swap-title">Auditorijų sukeitimas</h3>
    <div class="swap-fields">
      <label class="field">Pirmas egzaminas<select id="room-swap-first" required><option value="">Pasirink egzaminą</option>${swapOptions(rows)}</select></label>
      <label class="field">${secondLabel}<select id="room-swap-second" required disabled><option value="">Pasirink egzaminą</option></select></label>
      <button type="submit" class="btn primary" disabled>Sukeisti auditorijas</button>
    </div><div class="swap-feedback" aria-live="polite"></div></form>`;
}
function updateRoomSwap(form,firstChanged){
  const first=$("#room-swap-first",form), second=$("#room-swap-second",form);
  if(firstChanged){
    const scheduled=state.result[state.resultVariant].scheduled;
    const current=scheduled.find(exam=>exam.id===first.value);
    const choices=current?scheduled.filter(exam=>exam.room!==current.room):[];
    const previous=second.value;
    second.innerHTML='<option value="">Pasirink egzaminą</option>'+swapOptions(choices);
    if(choices.some(exam=>exam.id===previous))second.value=previous;
    second.disabled=!choices.length;
  }
  $("button[type=submit]",form).disabled=state.busy||!first.value||!second.value;
  $(".swap-feedback",form).textContent="";
}
function periodResult(){
  const cfg=state.lastConfig,plan=state.result.improved;
  const total=plan.scheduled.length+plan.unscheduled.length;
  const options=plan.suggestions||[];
  const end=cfg.end_date||cfg.dates.at(-1);
  const rows=options.map((item,i)=>{
    const c=item.changes;
    const label=c.start_date?"Pradėti anksčiau – "+c.start_date:
      c.min_rest_days!==undefined?"Mažiausiai poilsio dienų – "+c.min_rest_days:
      "Leisti iki "+c.max_per_day+" egzaminų grupei per dieną";
    const note=c.start_date?"Patikrink naujų dienų užimtumą.":
      c.min_rest_days!==undefined?"Lieka vieno egzamino per dieną riba.":
      "Egzaminų poros tą pačią dieną – "+item.same_day_pairs+".";
    return `<li><div><strong>${esc(label)}</strong><p class="helper">${esc(note)}</p></div>
      <span>${esc(item.scheduled)} iš ${total}</span>
      ${button("Taikyti ir perskaičiuoti","apply-option",false,`data-index="${i}" aria-label="${esc(label)}. Taikyti ir perskaičiuoti"`)}</li>`;
  }).join("");
  return `<section class="panel panel-pad deadline-result${plan.unscheduled.length?" incomplete":""}">
    <h2>Iki ${esc(end)} suplanuota ${plan.scheduled.length} iš ${total} egzaminų</h2>
    <p class="helper">Optimizuotas grafikas visoms pasirinktoms grupėms. Pradžia – ${esc(cfg.start_date||cfg.dates[0])}. Mažiausiai poilsio dienų – ${esc(cfg.min_rest_days??0)}.</p>
    ${rows?`<h3>Kaip sutalpinti daugiau egzaminų iki tos pačios datos?</h3><ul class="deadline-options">${rows}</ul>`:
      plan.unscheduled.length?'<p class="helper">Geresnio varianto tarp patikrintų sąlygų nerasta. Priežastis rasi lentelėje „Nesuplanuoti egzaminai“.</p>':""}</section>`;
}
async function applyOption(index){
  if(state.busy)return;
  const item=state.result?.improved?.suggestions?.[index];
  if(!item)return;
  const cfg=structuredClone({...state.lastConfig,...item.changes});
  state.busy=true;setResultControlsDisabled(true);notify("Perskaičiuojamas pasirinktas variantas…");
  try{
    const result=await request("/api/solve",cfg);
    state.session=cfg;state.lastConfig=structuredClone(cfg);state.result=result;
    state.resultGroup="";state.resultWeek="";state.resultVariant="improved";
    syncSelection(cfg);state.sessionStage="edit";notify("");navigate("result");saveDraft();
  }catch(error){notify(error.message,true);}
  finally{state.busy=false;render();}
}
function syncSelection(cfg){
  state.startDate=cfg.start_date||cfg.dates[0];state.endDate=cfg.end_date||cfg.dates.at(-1);
  state.days=cfg.dates.length;state.endFixed=true;state.restDays=cfg.min_rest_days??0;
  state.includeClasses=!!cfg.include_classes;state.aWeekStart=cfg.a_week_start||"";
  state.selected=new Set(cfg.exams.map(e=>e.group));
}
function resultPage(){
  const header=heading("Rezultatai","Palygink metodus ir peržiūrėk suplanuotus egzaminus.",state.result?button("Keisti sąlygas","to-edit"):"");
  if(!state.result)return header+empty("Tvarkaraštis dar nesudarytas","Pasirink grupes ir sesijos datas. Sudarius tvarkaraštį čia matysi abiejų metodų rezultatus.",button("Planuoti sesiją →","to-plan",true));
  const variant=state.result[state.resultVariant];
  const rows=resultRows();
  const remaining=variant.unscheduled.filter(r=>!state.resultGroup || r.group===state.resultGroup);
  const warnings=sequenceWarnings(variant);
  const grp=unique(state.lastConfig.exams.map(e=>e.group));
  const weeks=unique(state.lastConfig.dates.map(weekKey));
  return header+periodResult()+comparison()+`<section class="panel"><div class="legend-header"><h2>Egzaminų tvarkaraštis</h2><span>${rows.length} įraš.</span></div><div class="result-bar">
  <label class="field">Metodas<select id="variant"><option value="improved"${state.resultVariant==="improved"?" selected":""}>Optimizuotas</option><option value="baseline"${state.resultVariant==="baseline"?" selected":""}>Pirmas tinkamas laikas</option></select></label>
  <label class="field">Grupė<select id="result-group"><option value="">Visos grupės</option>${options(grp,state.resultGroup)}</select></label>
  <label class="field">Savaitė<select id="result-week"><option value="">Visos savaitės</option>${weeks.map(w=>`<option value="${w}"${state.resultWeek===w?" selected":""}>Nuo ${esc(w)}</option>`).join("")}</select></label>
  ${button("Atsisiųsti CSV ↓","csv",false,!rows.length?"disabled":"")}</div>${roomSwapForm(rows,variant.scheduled)}<div class="table-wrap scrolly"><table class="data-table"><thead><tr><th>Data</th><th>Laikas</th><th>Grupė</th><th>Dalykas</th><th>Dėstytojai</th><th>Auditorija</th></tr></thead><tbody>
  ${rows.map(r=>`<tr><td>${esc(dateShort(r.date))}</td><td>${esc(r.start)}–${esc(r.end)}</td><td>${esc(r.group)}</td>${subjectCell(r,warnings)}<td>${staffText(r.teachers||[])}</td><td>${esc(r.room)}</td></tr>`).join("")||'<tr><td colspan="6">Šiam pasirinkimui suplanuotų egzaminų nėra.</td></tr>'}</tbody></table></div></section>
  ${remaining.length?`<section class="panel panel-pad"><h2>Nesuplanuoti egzaminai (${remaining.length})</h2><div class="table-wrap"><table class="data-table"><thead><tr><th>Grupė</th><th>Dalykas</th><th>Priežastis</th></tr></thead><tbody>${remaining.map(r=>`<tr><td>${esc(r.group)}</td><td>${esc(r.subject)}</td><td>${esc(r.reason)}</td></tr>`).join("")}</tbody></table></div></section>`:""}`;
}

/* UI actions and server communication */
function render(){
  if(state.data._source)sourceBanner();
  const show=!state.data.lessons.length?firstLoad:state.page==="schedule"?schedule:state.page==="published"?publishedPage:state.page==="result"?resultPage:state.sessionStage==="edit"&&state.session?editPage:selectionPage;
  screen.innerHTML=show();
  if($("#selection-form"))syncPeriod();
  if($("#exam-rows")){
    for(const row of $$("#exam-rows tr"))row.dataset.warn=row.querySelector(".staff-warning")?"1":"0";
    refreshExamWarnings();
  }
  if(state.page==="result"&&state.busy)setResultControlsDisabled(true);
  document.title=`${$("h1",screen)?.textContent||""} · Sesijos planuoklis`;
}
function setResultControlsDisabled(disabled){
  for(const control of $$("#variant,#result-group,#result-week,[data-action=to-edit],[data-action=apply-option],#room-swap-form select,#room-swap-form button",screen))control.disabled=disabled;
}
function refreshIndicator(){
  if(!state.data.lessons.length){render();return;}
  for(const el of $$('[data-action="refresh"]')) {
    el.disabled=state.refreshing;
    el.innerHTML=`<span class="glyph" aria-hidden="true">↻</span>${state.refreshing?"Atnaujinama…":"Atnaujinti iš „EduPage“"}`;
  }
}
async function statusTick(){
  const pendingAtStart=state.refreshPending;
  const status=await request("/api/status");
  if(!pendingAtStart&&state.refreshPending)return;
  const empty=!state.data.lessons.length;
  const changed=state.version!==null && status.version!==state.version;
  const wasRunning=state.refreshing;
  state.refreshing=!!status.running;
  if(status.running){
    if(!wasRunning)refreshIndicator();
    notify(status.message||"Skaitomi „EduPage“ tvarkaraščiai…");
    return;
  }
  if(changed||(empty&&status.has_latest)){
    // Use this page's fresh data directly. Never trigger a second import.
    if(empty){
      const data=await request("/api/timetable?source=latest");
      if(!data.lessons?.length)throw new Error("Nėra užsiėmimų duomenų.");
      state.refreshPending=false;
      setData(data);
      navigate(state.page);
      notify("Tvarkaraščiai gauti. Dabar gali peržiūrėti paskelbtus užsiėmimus.");
    }else{
      saveDraft();
      location.replace(state.page==="published"?"/?page=published":"/");
    }
    return;
  }
  const done=state.refreshPending||wasRunning;
  state.refreshPending=false;
  state.version=status.version;
  if(done||empty&&status.error&&!state.notice){
    refreshIndicator();
    if(status.error)notify(status.error.split("\n")[0]+(empty?"":" Išliko paskutinis sėkmingai gautas tvarkaraštis."),true);
  }
}
let ticking=false;
async function poll(){
  if(ticking || (document.hidden&&!state.refreshing))return;
  ticking=true;
  try {await statusTick();}
  catch(err){
    if(state.refreshing||!state.data.lessons.length){
      state.refreshing=false;state.refreshPending=false;refreshIndicator();
      notify(`Nepavyko patikrinti atnaujinimo. ${err.message}`,true);
    }
  }finally{ticking=false;}
}
async function refresh(){
  if(state.refreshing||state.refreshPending||state.busy)return;
  state.refreshing=true;refreshIndicator();
  notify("Jungiamasi prie kolegijos „EduPage“…");
  try {await request("/api/refresh",{});state.refreshPending=true;await poll();}
  catch(err){state.refreshing=false;state.refreshPending=false;refreshIndicator();notify(err.message,true);}
}
function syncGroups(){
  const n=state.selected.size;
  $("#selected-count").textContent=`Pasirinkta: ${n}`;
  $("#prepare-button").disabled=!n||state.busy;
}
async function prepare(){
  if(state.busy||!state.selected.size)return;
  const anchor=needsWeek()?$("#a-week-start").value:null;
  if(state.includeClasses&&needsWeek()&&new Date(`${anchor}T12:00:00`).getDay()!==1){notify("A savaitės pradžia turi būti pirmadienis.",true);return;}
  state.busy=true;render();notify("Ruošiamas pasirinktų grupių egzaminų sąrašas…");
  try {
    const cfg=await request("/api/session",{start_date:state.startDate,end_date:state.endDate,min_rest_days:state.restDays,groups:[...state.selected],include_classes:state.includeClasses,a_week_start:state.includeClasses?anchor:null});
    state.session=cfg;state.sessionStage="edit";state.examQuery="";notify("");navigate("plan");
  } catch(err){notify(err.message,true);}
  finally {state.busy=false;render();}
}
async function solve(){
  if(state.busy)return;
  if(!state.session.exams.some(e=>e.enabled!==false)){notify("Pasirink bent vieną egzaminą.",true);return;}
  state.busy=true;render();notify("Lyginami du egzaminų planavimo būdai…");
  try {
    const cfg=state.session;
    const comparison=await request("/api/solve",cfg);
    state.result=comparison;state.lastConfig=structuredClone(cfg);state.resultGroup="";state.resultWeek="";state.resultVariant="improved";notify("");navigate("result");saveDraft();
  } catch(err){notify(err.message,true);}
  finally {state.busy=false;render();}
}
function exportCSV(){
  const rows=resultRows();
  const values=[["Data","Pradžia","Pabaiga","Grupė","Dalykas","Dėstytojai","Auditorija"],...rows.map(r=>[r.date,r.start,r.end,r.group,r.subject,(r.teachers||[]).join(", "),r.room])];
  saveCsv(values,`egzaminai-${state.resultVariant==="baseline"?"bazinis":"optimizuotas"}.csv`);
}
function saveCsv(values,filename){
  const csv=values.map(row=>row.map(v=>{
    const s=String(v??"");const safe=/^[\s]*[=+\-@\t\r]/.test(s)?"'"+s:s;
    return `"${safe.replaceAll('"','""')}"`;
  }).join(";")).join("\r\n");
  const url=URL.createObjectURL(new Blob(["\ufeff"+csv],{type:"text/csv;charset=utf-8"}));
  const link=document.createElement("a");link.href=url;link.download=filename;link.click();
  setTimeout(()=>URL.revokeObjectURL(url),2000);
}
async function swapRooms(form){
  if(state.busy)return;
  const first=$("#room-swap-first",form), second=$("#room-swap-second",form);
  if(!first.value||!second.value)return;
  const result=state.result, variant=state.resultVariant;
  const payload={config:state.lastConfig,scheduled:result[variant].scheduled,first_id:first.value,second_id:second.value};
  state.busy=true;
  setResultControlsDisabled(true);
  let feedback=$(".swap-feedback",form);
  feedback.classList.remove("error");
  feedback.textContent="Tikrinamos auditorijos…";
  let message, failed=false;
  try{
    const updated=await request("/api/swap-rooms",payload);
    if(result!==state.result)return;
    updated.suggestions=result[variant].suggestions;
    result[variant]=updated;
    saveDraft();
    const summary=[payload.first_id,payload.second_id].map(id=>{
      const exam=updated.scheduled.find(row=>row.id===id);
      return `${exam.group} (${exam.subject}) – aud. ${exam.room}`;
    });
    message=`Auditorijos sukeistos. ${summary.join(". ")}.`;
  }catch(err){
    failed=true;
    message=err.message;
  }finally{state.busy=false;}
  if(state.page!=="result")return;
  if(failed&&form.isConnected){
    setResultControlsDisabled(false);
  }else{
    render();
    feedback=$(".swap-feedback",screen);
  }
  if(feedback&&variant===state.resultVariant){
    feedback.classList.toggle("error",failed);
    feedback.textContent=message;
  }
}
function addBlock(){
  const kind=$("#block-kind").value, name=$("#block-name").value, date=$("#block-date").value, raw=$("#block-slot").value;
  if(!name||!date){notify("Pasirink apribojimo objektą ir datą.",true);return;}
  const entry={kind,name,date,slot:raw===""?null:Number(raw)};
  const list=state.session.blocks;
  if(!list.some(b=>Object.keys(entry).every(k=>b[k]===entry[k])))list.push(entry);
  $("#blocks-list").innerHTML=blocksList();
}
document.addEventListener("click",event=>{
  const el=event.target.closest("button");if(!el || el.disabled)return;
  if(el.dataset.nav){if(state.page==="published"&&state.publishedBusy)notify("");navigate(el.dataset.nav);return;}
  if(el.dataset.cohort){state.selected=cohortGroups(el.dataset.cohort);state.groupsQuery="";$("#group-search").value="";$("#groups-grid").innerHTML=groupGrid();syncGroups();return;}
  if(el.dataset.week){state.week=el.dataset.week;render();return;}
  if(el.dataset.removeBlock!==undefined){state.session.blocks.splice(+el.dataset.removeBlock,1);$("#blocks-list").innerHTML=blocksList();return;}
  switch(el.dataset.action){
    case "refresh":refresh();break;
    case "back-to-schedule":navigate("schedule");break;
    case "to-published":
      if(!state.publishedBusy)choosePublished(state.entity);
      navigate("published");break;
    case "compare-published":comparePublished();break;
    case "export-published":exportPublished();break;
    case "to-plan": navigate("plan");break;
    case "to-edit":
      if(state.busy)return;
      if(state.lastConfig){state.session=structuredClone(state.lastConfig);state.session.previous=structuredClone(state.result[state.resultVariant].scheduled);}
      state.sessionStage="edit";navigate("plan");break;
    case "apply-option":applyOption(Number(el.dataset.index));break;
    case "reselect":syncSelection(state.session);state.sessionStage="selection";navigate("plan");break;
    case "all-groups":state.selected=new Set(state.eligibleGroups);$("#groups-grid").innerHTML=groupGrid();syncGroups();break;
    case "no-groups":state.selected.clear();$("#groups-grid").innerHTML=groupGrid();syncGroups();break;
    case "add-block":addBlock();break;
    case "csv":exportCSV();break;
    case "dismiss":notify("");break;
  }
});
document.addEventListener("input",event=>{
  const el=event.target;
  if(el.dataset.key==="teachers")editStaff(el);
  if(["start-date","end-date","days"].includes(el.id))syncPeriod(el.id);
  if(el.id==="rest-days"){
    state.restDays=Number(el.value);
    const limit=$("#per-day");
    if(limit){
      state.session.min_rest_days=state.restDays;
      limit.disabled=state.restDays>0;
      $("#daily-hint").hidden=!limit.disabled;
      if(limit.disabled){limit.value=1;state.session.max_per_day=1;}
    }
  }
  if(el.id==="group-search"){state.groupsQuery=el.value;$("#groups-grid").innerHTML=groupGrid();}
  if(el.id==="exam-search"){state.examQuery=el.value;filterExams();}
});
document.addEventListener("change",event=>{
  const el=event.target;
  if(el.id==="published-group"){choosePublished(el.value);render();$("#published-group")?.focus();return;}
  if(el.id==="published-filter"){state.publishedFilter=el.value;render();$("#published-filter")?.focus();return;}
  if(el.id==="published-changes"){state.publishedChanges=el.checked;render();$("#published-changes")?.focus();return;}
  if(el.id==="warn-only"){filterExams();return;}
  if(el.id==="by"){state.publication="";state.by=el.value;state.entity=entityValues(state.by)[0]||"";state.consultationDate="";state.activityType="";render();return;}
  if(el.id==="entity"){state.publication="";state.entity=el.value;state.consultationDate="";state.activityType="";render();return;}
  if(el.id==="publication"){state.publication=el.value;state.consultationDate="";state.activityType="";render();return;}
  if(el.id==="consultation-date"){state.consultationDate=el.value;render();return;}
  if(el.id==="activity-type"){state.activityType=el.value;render();return;}
  if(el.dataset.group!==undefined){if(el.checked)state.selected.add(el.dataset.group);else state.selected.delete(el.dataset.group);syncGroups();return;}
  if(el.dataset.exam!==undefined){
    const exam=state.session.exams[+el.dataset.exam];const k=el.dataset.key;
    if(k==="enabled"||k==="hard")exam[k]=el.checked;
    else if(k==="teachers"){editStaff(el);refreshExamWarnings();}
    else exam[k]=Number(el.value);
    if(k==="enabled"){
      el.closest("tr").classList.toggle("disabled",!el.checked);
      $("#exam-count").textContent=`Įtraukti: ${state.session.exams.filter(e=>e.enabled!==false).length} / ${state.session.exams.length}`;
    }
    return;
  }
  if(el.dataset.roomIndex!==undefined){state.session.rooms[+el.dataset.roomIndex].capacity=Number(el.value);return;}
  switch(el.id){
    case "room-swap-first":case "room-swap-second":updateRoomSwap(el.form,el.id==="room-swap-first");break;
    case "per-day":state.session.max_per_day=Number(el.value);break;
    case "a-week-start":state.aWeekStart=el.value;break;
    case "include-classes":state.includeClasses=el.checked;$("#anchor-field").hidden=!el.checked||!needsWeek();$("#a-week-start").required=el.checked&&needsWeek();break;
    case "block-kind":$("#block-name").innerHTML=options(blockOptions(el.value,state.session));break;
    case "variant":state.resultVariant=el.value;render();break;
    case "result-group":state.resultGroup=el.value;render();break;
    case "result-week":state.resultWeek=el.value;render();break;
  }
});
document.addEventListener("submit",event=>{
  if(event.target.id==="room-swap-form"){event.preventDefault();swapRooms(event.target);}
  if(event.target.id==="selection-form"){event.preventDefault();prepare();}
  if(event.target.id==="editor-form"){event.preventDefault();solve();}
});
async function initialize(){
  try{
    const data=await request("/api/timetable?source=latest");
    state.refreshing=!!data._running;
    setData(data);
    await restoreDraft();
    if(new URLSearchParams(location.search).get("page")==="published")state.page="published";
    if(!state.examGroups.includes(state.publishedGroup))state.publishedGroup="";
  }
  catch(err){notify(`Nepavyko atverti tvarkaraščių. ${err.message}`,true);}
  navigate(state.page);
  await poll();
  setInterval(poll,1800);
}
initialize();
""",

    "edupage.js": r"""(function readIptfTimetables() {
  // Run only in the isolated public timetable browser. No bridge or private data.
  const clean = t => String(t||'').replace(/\s+/g,' ').trim();
  const key = x => clean(x).replace(/[–—]/g,'-').toUpperCase();
  const list = (q,root=document) => Array.from(root.querySelectorAll(q));
  const show = el => el.getClientRects().length && getComputedStyle(el).visibility!=='hidden';
  const sleep = n => new Promise(r=>setTimeout(r,n));
  const until = async (fn,label,ms=8000) => {
    let end=Date.now()+ms;
    while (Date.now()<end) {const v=fn(); if(v)return v; await sleep(90);}
    throw new Error(label);
  };
  const anchor='2026-08-31',last='2027-09-04',DAY=86400000;
const iso=t=>new Date(t).toISOString().slice(0,10);
const fail=()=>{throw new Error('„EduPage“ lentelės patikrinti nepavyko.');};
function dates(s){
  if(!s.precise_dates)return null;
  const a=s.valid_from,b=s.valid_to;
  if(!a||!b||a<anchor||b>last||a>b)throw Error('Nepatvirtintas A/B savaičių kalendorius.');
  const utcDay=value=>Date.UTC(...value.split("-").map((n,i)=>Number(n)-(i===1?1:0)));
  const slots={};
  for(let t=Math.max(utcDay(anchor),utcDay(a));t<=Math.min(utcDay(b),utcDay(last));t+=DAY){
    const n=(t-utcDay(anchor))/DAY, id='AB'[Math.floor(n/7)%2]+n%7;
    (slots[id]||(slots[id]=[])).push(iso(t));
  }
  return slots;
}
const compare=(a,b)=>a<b?-1:a>b?1:0;
const checked=(x,limit=400)=>{if(typeof x!=='string'||x.length>limit||/[<>\u0000-\u001f]/.test(x))fail();return x.trim();};
function teacherName(s){
  if(!s.includes('\ufffd'))return s;
  return s.replace(/([šŠ])\ufffd+|\ufffd+(?=[šŠ])/g,'$1').replace(/(^|\s)\ufffd+/g,'$1Š').replace(/\ufffd+/g,'š');
}
function parseGrid(grid,group,source){
  if(!Array.isArray(grid.labels)||!Array.isArray(grid.cells)||grid.cells.length>900||grid.labels.length>5000)fail();
  const labels=grid.labels.map(x=>checked(x,1500));
  if(!labels.some(t=>key(t)===key(group)))fail();
  const remoteDefault=labels.some(t=>/pask\. vyksta nuotoliu|lecture will be held remotely/i.test(t));
  const ltDays=['pirmadienis','antradienis','trečiadienis','ketvirtadienis','penktadienis','šeštadienis','sekmadienis'];
  const days=['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'];
  const roles=new Map([['middle central','subject'],['end text-before-edge','subgroup'],['end text-after-edge','teacher'],['start text-before-edge','room']]);
  const weeks=[],weekdays=[],slots=[],cards=[];
  for(const cell of grid.cells){
    if(!Array.isArray(cell)||cell.length!==6)fail();
    const [x,y,w,h,card,fields]=cell;
    if(![x,y,w,h].every(Number.isFinite)||w<=0||h<=0||typeof card!=='boolean'||!Array.isArray(fields)||fields.length>50)fail();
    const texts=fields.map(f=>{if(!Array.isArray(f)||f.length!==3)fail();return checked(f[2]);});
    if(card){cards.push(cell);continue;}
    for(const v of texts){
      const week=v.match(/(?:Week|Savaitė)\s+([AB])\b/i);
      if(week)weeks.push({x,w,week:week[1].toUpperCase()});
      const dow=Math.max(days.indexOf(v.split('/').pop().trim()),ltDays.indexOf(v.split('/')[0].trim().toLowerCase()));
      if(dow!==-1)weekdays.push({y,h,dow});
      const time=v.match(/^((?:[01]?\d|2[0-3]):[0-5]\d)\s*(?:[-–—]|[Tt][Oo]|[Ii][Kk][Ii])\s*((?:[01]?\d|2[0-3]):[0-5]\d)$/);
      if(time){
        const period=Number(texts.find(s=>/^\d{1,2}$/.test(s)));
        const start=time[1].padStart(5,'0'),end=time[2].padStart(5,'0');
        if(!period||start>=end)fail();
        slots.push({x,w,period,start,end});
      }
    }
  }
  if(new Set(weeks.map(s=>s.week)).size!==2||!weekdays.length||!slots.length)fail();
  const rows=[],seen=new Set(),calendar=dates(source);
  for(const [x,y,w,h,,fields] of cards){
    const info={};
    for(const [horizontal,vertical,txt] of fields){
      const role=roles.get(horizontal+' '+vertical);
      if(!role||role in info)fail();
      info[role]=checked(txt);
    }
    const {subject,subgroup='',room=''}=info;
    const teacher=teacherName(info.teacher||''),remote=room.toLowerCase()==='nuotoliu'||(!room&&remoteDefault);
    const mid=y+h/2,weekday=weekdays.find(r=>mid>=r.y&&mid<r.y+r.h);
    const periods=slots.filter(z=>Math.min(x+w,z.x+z.w)-Math.max(x,z.x)>0.1);
    if(!subject||!weekday||!periods.length)fail();
    for(const s of periods){
      const {period,start,end}=s,center=s.x+s.w/2,header=weeks.find(r=>center>=r.x&&center<r.x+r.w);
      if(!header)fail();
      const week=header.week,day=weekday.dow;
      const row={group,week,day,period,start,end,subject,teacher,teachers:teacher.split(' / ').filter(Boolean),room:remote?'':room,remote,subgroup,schedule_id:source.id};
      const id=JSON.stringify(row);
      if(seen.has(id))continue;
      seen.add(id);
      if(source.kind==='assessments'||source.kind==='part_time'){
        row.activity_label=subgroup;
        row.activity_type=/\begzaminas\b|\bexam\b|\begz\.?(?!\w)/i.test(subgroup)?'exam':/\bkonsultacija\b|\bconsultation\b|\b(?:kons|cons)\.?(?!\w)/i.test(subgroup)?'consultation':/\b(gynimas|defen[cs]e)\b/i.test(subgroup)?'defence':'other';
      }
      if(calendar){
        const slotDates=calendar[week+day];
        if(!slotDates?.length)fail();
        for(const date of slotDates)rows.push({...row,date});
      }else rows.push(row);
      if(rows.length>5000)fail();
    }
  }
  return rows.sort((a,b)=>compare(a.week,b.week)||a.day-b.day||a.period-b.period||compare(a.subgroup,b.subgroup));
}

  function readSvg(svg) {
    const labels=list('text',svg).map(e=>clean(e.textContent));
    const cells=[];
    for(const g of list('g',svg)){
      let text=[];
      for(const el of g.children){
        if(el.localName==='text'){
          const t=Array.from(el.querySelectorAll('tspan'));
          text.push([el.getAttribute('text-anchor'),el.getAttribute('dominant-baseline'),
            clean(t.length?t.map(x=>x.textContent).join(' '):el.textContent)]);
          continue;
        }
        if(el.localName==='rect'&&el.getAttribute('fill')==='transparent'){
          const coords=['x','y','width','height'].map(k=>Number(el.getAttribute(k)));
          cells.push([...coords,!!el.querySelector('title'),text]);
        }
        text=[];
      }
    }
    return {labels,cells};
  }
  function menu() {return list('ul.dropDownPanel.asc-context-menu').find(show);}
  const optionText = el=>clean(el.innerText||el.textContent);
  const open = async button=>{
    button.click();
    return await until(()=>{const m=menu();return m&&m.querySelector('li > a')&&m;},'menu');
  };
  async function choose(link){
    link.click();
    await until(()=>!menu(),'hide');
    await sleep(240);
  }
  const button = (re)=>list('span[title]').find(x=>re.test(clean(x.title))&&show(x));
  const versions=()=>button(/^(Reguliarus tvarkaraštis|Regular timetable|Regular schedule)$/i);
  const classes=()=>button(/^(Grupės|Classes|Groups)$/i);
  function sessionRange(title){
    const m=title.match(/\bnuo\s+(20\d\d)-(\d{2})-(\d{2})\s*\(\s*iki\s+(?:(\d{1,2})[.-])?(\d{1,2})\s*d\.?\s*\)/iu);
    if(!m)return null;
    const year=+m[1],month=+m[2],first=+m[3],last=+m[5];
    const endMonth=m[4]?+m[4]:month+(last<first?1:0);
    const date=(y,mo,d)=>{
      const t=new Date(Date.UTC(y,mo-1,d));
      if(t.getUTCDate()!==d||mo<1||mo>12)throw Error('Netinkama sesijos data');
      return t.toISOString().slice(0,10);
    };
    return [date(year,month,first),date(year+(endMonth<month||endMonth===13?1:0),endMonth===13?1:endMonth,last)];
  }
  // Match a publication through the site's own checked menu entry. The caption of
  // the toolbar button is constant even when switching between publications.
  async function confirmPublication(title,occurrence){
    const choices=await open(await until(versions,'toolbar'));
    const selected=choices.querySelector('li.checked > a');
    if(!selected||list('li > a',choices).filter(el=>optionText(el)===title)[occurrence]!==selected)throw Error('Nepatvirtinta pasirinkta publikacija');
  }
  function periodFromGrid(title,labels){
    const text=labels.join(' | ');
    const months=['sausio','vasario','kovo','balandžio','gegužės','birželio','liepos','rugpjūčio','rugsėjo','spalio','lapkričio','gruodžio'];
    function isoDate(year,month,day){
      const dt=new Date(Date.UTC(year,month-1,day));
      if(dt.getUTCMonth()!==month-1||dt.getUTCDate()!==day)throw Error('Netinkama lentelės data');
      return dt.toISOString().slice(0,10);
    }
    const source={id:'iptf:'+title,title,kind:'regular',valid_from:null,valid_to:null,precise_dates:false};
    function interval(a,b,kind,precise){
      if(a>b)throw Error('Netinkama datų seka');
      return {...source,kind,valid_from:a,valid_to:b,precise_dates:precise};
    }
    const exact=text.match(/(\d{1,2})\.\s*(\d{1,2})\.\s*(20\d\d)\s*(?:iki\s*\/\s*to|iki|to|[-–—])\s*(\d{1,2})\.\s*(\d{1,2})\.\s*(20\d\d)/iu);
    const kind=/ištęst|part[- ]time/i.test(title)?'part_time':/egzam|egz\.|exam|konsult|consult/i.test(title)?'assessments':/nuolatin|full[- ]time/i.test(title)?'regular':'other';
    if(exact&&kind!=='regular')return interval(isoDate(+exact[3],+exact[2],+exact[1]),isoDate(+exact[6],+exact[5],+exact[4]),kind,true);
    const named=text.toLowerCase().match(/nuo\s+(\p{L}+)\s+(\d{1,2})\s*d\.?\s+iki\s+(\p{L}+)\s+(\d{1,2})\s*d/iu);
    // The parenthesized menu validity supplies the year, never an exam date on its own.
    const bounds=title.match(/\((\d{1,2})\.\s*(\d{1,2})\.\s*(?:(20\d\d)\s*)?(?:[-–—]|to|iki)\s*(\d{1,2})\.\s*(\d{1,2})\.\s*(20\d\d)\)/iu);
    const academic=text.match(/\b(20\d\d)\s*[-–]\s*(?:20)?(\d\d)\s*m\.m\./i);
    if(named&&kind!=='regular'){
      const first=months.indexOf(named[1])+1,last=months.indexOf(named[3])+1;
      const endYear=bounds?+bounds[6]-(last>+bounds[5]?1:0):academic?+academic[1]+(last<9?1:0):null;
      if(!first||!last||!endYear)throw Error('Nepatvirtinti lentelės datos metai');
      return interval(isoDate(endYear-(first>last?1:0),first,+named[2]),isoDate(endYear,last,+named[4]),kind,true);
    }
    // Date-bearing headings take precedence over a menu's publication window.
    const session=sessionRange(title);
    if(session)return interval(session[0],session[1],kind,true);
    const long=title.match(/(\d{1,2})\.(\d{1,2})\.(20\d\d)\s*(?:[-–—]|to|iki)\s*(\d{1,2})\.(\d{1,2})\.(20\d\d)/iu);
    if(long&&kind!=='regular')return interval(isoDate(+long[3],+long[2],+long[1]),isoDate(+long[6],+long[5],+long[4]),kind,true);
    const short=title.match(/(?:^|[^\d.])(\d{1,2})\.(\d{1,2})\s*(?:[-–—]|to|iki)\s*(\d{1,2})\.(\d{1,2})(?![\d.])/iu);
    if(short&&bounds&&kind!=='regular'){
      const year=+bounds[6]-(+short[3]>+bounds[5]?1:0);
      return interval(isoDate(year-(+short[1]>+short[3]?1:0),+short[1],+short[2]),isoDate(year,+short[3],+short[4]),kind,true);
    }
    if(bounds&&kind!=='assessments'&&kind!=='part_time'){
      const y=+bounds[6],endMonth=+bounds[5];
      let a=isoDate(+bounds[3]||(y-(+bounds[2]>endMonth?1:0)),+bounds[2],+bounds[1]);
      const since=(text+' '+title).match(/(?:nuo\s*\/\s*from|nuo|from)\s+(\d{1,2})\.(\d{1,2})(?![.\d])/iu);
      if(since){
        const date=isoDate(y-(+since[1]>endMonth?1:0),+since[1],+since[2]);
        if(date>a)a=date;
      }
      return interval(a,isoDate(y,endMonth,+bounds[4]),'regular',false);
    }
    if(kind==='regular')return source;
    throw Error('Lentelėje nepavyko patvirtinti laikotarpio');
  }
  async function run(){
    const first=await open(await until(versions,'toolbar',28000));
    const titles=list('li > a',first).map(optionText);
    if(!titles.length)throw Error('Nėra paskelbtų lentelių.');
    const publications=[],lessons=[];
    const failed_titles=[];
    for(const [position,title] of titles.entries()){
      const occurrence=titles.slice(0,position).filter(t=>t===title).length;
      const sourceId=JSON.stringify(['IPTF',title,occurrence]);
      try{
        const popup=menu()||await open(await until(versions,'toolbar'));
        const link=list('li > a',popup).filter(el=>optionText(el)===title)[occurrence];
        if(!link)throw new Error('changed');
        await choose(link);
        await confirmPublication(title,occurrence);

        const groupMenu=await open(await until(classes,'groups'));
        const entries=list('li > a',groupMenu), names=entries.map(optionText);
        const source={id:sourceId,title,kind:'other',groups:names};
        if(!names.length||names.includes('')||new Set(names).size!==names.length)throw Error('groups');
        const publicationRows=[], periods=new Map();
        for(const [groupIndex,name] of names.entries()){
          window.__likProgress='Skaitomas tvarkaraštis '+(position+1)+' iš '+titles.length+'. Grupė '+(groupIndex+1)+' iš '+names.length+' ('+name+').';
          const popup=menu()||await open(await until(classes,'groups'));
          const item=list('li > a',popup).find(el=>optionText(el)===name);
          if(!item)throw Error('group');
          await choose(item);
          const svg=await until(()=>list('svg').find(s=>list('text',s).some(t=>clean(t.textContent)===name)),'grid');
          const grid=readSvg(svg);
          const period=periodFromGrid(title,grid.labels);
          const id=JSON.stringify([sourceId,period.kind,period.valid_from,period.valid_to]);
          if(!periods.has(id))periods.set(id,{...source,...period,id,publication_id:sourceId,groups:[]});
          const dated=periods.get(id);
          dated.groups.push(name);
          publicationRows.push(...parseGrid(grid,name,dated));
        }
        if(menu())await choose(entries[0]);
        if(periods.size)publications.push(...periods.values());else publications.push(source);
        lessons.push(...publicationRows);
      }catch(error){
        failed_titles.push(title);
        const item=menu()?.querySelector("li > a");
        if(item)await choose(item).catch(()=>{});
      }
    }
    if(!publications.length||!lessons.length)throw Error('Nepavyko nuskaityti paskelbtų IPTF lentelių.'); return {ok:true,failed_titles,partial:!!failed_titles.length,schedules:publications,lessons,updated_at:new Date().toISOString()};
  }
  window.__likResult=null;
  run().then(r=>{window.__likResult=r;},e=>{window.__likResult={ok:false,error:String(e.message||'read')};});
  return true;
})

""",

}

if __name__ == "__main__":
    main()
