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
