"""v1.1 tools: day and week overviews, timetable analysis, free time."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any

from smartschool_mcp.more_tools import data as d
from smartschool_mcp.more_tools import logic
from smartschool_mcp.more_tools.base import run, tool

CAT = "Dag, week & rooster"


def _day(day: str | None, date_offset: int) -> date:
    return date.fromisoformat(day) if day else d.today() + timedelta(days=date_offset)


def _day_lessons(ctx: d.Ctx, target: date) -> list[dict[str, Any]]:
    return d.real_lessons(d.lessons(ctx, target, target + timedelta(days=1)))


def _next_school_day(ctx: d.Ctx, after: date, horizon: int = 21) -> tuple[date | None, list[dict[str, Any]]]:
    items = d.real_lessons(d.lessons(ctx, after + timedelta(days=1), after + timedelta(days=horizon + 1)))
    if not items:
        return None, []
    first = items[0]["_start"].date()
    return first, [i for i in items if i["_start"].date() == first]


def _day_bundle(ctx: d.Ctx, target: date) -> dict[str, Any]:
    lessons = _day_lessons(ctx, target)
    other = [i for i in d.upcoming(ctx, max(0, (target - d.today()).days) + 1, back=max(0, (d.today() - target).days)) if i["_start"].date() == target]
    tests = [i for i in d.tests(ctx, max(0, (target - d.today()).days), back=max(0, (d.today() - target).days)) if i["_start"].date() == target]
    return {
        "date": target.isoformat(),
        "day": d.DAYS[target.weekday()],
        "lessons": [d.lesson_view(i) for i in lessons],
        "first_lesson": f"{lessons[0]['_start']:%H:%M}" if lessons else None,
        "last_lesson_ends": f"{lessons[-1]['_end']:%H:%M}" if lessons else None,
        "tests": [d.item_view(i) for i in tests],
        "tasks_due": [d.item_view(i) for i in other if i["type"] in d.TASK_TYPES],
        "events": [d.item_view(i) for i in other if i["type"] in d.EVENT_TYPES],
        "day_off": [i["name"] for i in other if i["type"] in d.FREE_TYPES],
    }


@tool(CAT)
def get_tomorrow_overview() -> dict[str, Any]:
    """Next school day at a glance: lessons with times/rooms, tests, tasks due, events. Skips weekends/holidays."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        nxt, _ = _next_school_day(ctx, d.today())
        return _day_bundle(ctx, nxt or d.today() + timedelta(days=1))

    return run("Overzicht morgen mislukt", body)


@tool(CAT)
def get_day_overview(day: str | None = None, date_offset: int = 0) -> dict[str, Any]:
    """Everything on one day: lessons, tests, tasks due, events. day=YYYY-MM-DD or date_offset (0=today)."""
    return run("Dagoverzicht mislukt", lambda ctx: _day_bundle(ctx, _day(day, date_offset)))


@tool(CAT)
def get_bag_checklist(date_offset: int = 1) -> dict[str, Any]:
    """Boekentas-checklist for a day (default tomorrow): each course once, plus what tests/tasks need."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        target = d.today() + timedelta(days=date_offset)
        lessons = _day_lessons(ctx, target)
        if not lessons and date_offset == 1:
            nxt, lessons = _next_school_day(ctx, d.today())
            target = nxt or target
        bundle = _day_bundle(ctx, target)
        courses: dict[str, dict[str, Any]] = {}
        for lesson in lessons:
            name = ", ".join(lesson["courses"]) or lesson["name"]
            entry = courses.setdefault(name, {"course": name, "hours": 0, "notes": []})
            entry["hours"] += 1
            if lesson.get("description"):
                entry["notes"].append(logic.short(lesson["description"], 120))
        for t in bundle["tests"]:
            courses.setdefault(t.get("course") or t["name"], {"course": t.get("course") or t["name"], "hours": 0, "notes": []})["notes"].append(f"TOETS: {t['name']}")
        for t in bundle["tasks_due"]:
            courses.setdefault(t.get("course") or t["name"], {"course": t.get("course") or t["name"], "hours": 0, "notes": []})["notes"].append(f"Taak afgeven: {t['name']}")
        return {"date": target.isoformat(), "day": d.DAYS[target.weekday()], "pack": list(courses.values()), "starts": bundle["first_lesson"]}

    return run("Boekentas-checklist mislukt", body)


@tool(CAT)
def get_next_school_day() -> dict[str, Any]:
    """Date of the next day with lessons and its first/last hour."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        nxt, lessons = _next_school_day(ctx, d.today())
        if not nxt:
            return {"message": "Geen lessen gevonden in de komende 3 weken"}
        return {"date": nxt.isoformat(), "day": d.DAYS[nxt.weekday()], "days_from_now": (nxt - d.today()).days, "lessons": len(lessons), "first": f"{lessons[0]['_start']:%H:%M}", "last_ends": f"{lessons[-1]['_end']:%H:%M}"}

    return run("Volgende schooldag mislukt", body)


@tool(CAT)
def get_free_periods(date_offset: int = 0) -> dict[str, Any]:
    """Tussenuren: gaps of 15+ minutes between lessons on a day (0=today)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        target = d.today() + timedelta(days=date_offset)
        lessons = _day_lessons(ctx, target)
        if not lessons:
            return {"date": target.isoformat(), "message": "Geen lessen"}
        busy = [(i["_start"], i["_end"]) for i in lessons]
        free = logic.gaps(busy, lessons[0]["_start"], lessons[-1]["_end"], 15)
        return {"date": target.isoformat(), "free_periods": [{"from": f"{a:%H:%M}", "to": f"{b:%H:%M}", "minutes": logic.minutes(a, b)} for a, b in free]}

    return run("Tussenuren mislukt", body)


def _week(ctx: d.Ctx, offset: int) -> tuple[date, list[dict[str, Any]]]:
    monday = logic.week_monday(d.today(), offset)
    return monday, d.real_lessons(d.lessons(ctx, monday, monday + timedelta(days=7)))


def _weeks(ctx: d.Ctx, offsets: list[int]) -> list[tuple[date, list[dict[str, Any]]]]:
    out = []
    for _o, week, err in d.pmap(lambda o: _week(ctx, o), offsets):
        if err is not None:
            raise err
        out.append(week)
    return out


def _past_off(ctx: d.Ctx, start: date) -> set[date]:
    """Days off between *start* and today (the cached free-day list only looks ahead)."""
    if start >= d.today():
        return set()
    out: set[date] = set()
    for f in d.planner(ctx, start, d.today() + timedelta(days=1), d.FREE_TYPES):
        x = f["_start"].date()
        while x <= f["_end"].date():
            out.add(x)
            x += timedelta(days=1)
    return out


@tool(CAT)
def get_schedule_changes(week_offset: int = 0) -> dict[str, Any]:
    """Probable roosterwijzigingen: lessons missing, extra or changed versus the week before (derived by comparison)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        (m0, before), (m1, this) = _weeks(ctx, [week_offset - 1, week_offset])
        off = d.off_dates(ctx) | _past_off(ctx, m0)
        skip = {n for n in range(7) if m0 + timedelta(days=n) in off or m1 + timedelta(days=n) in off}
        before = [i for i in before if i["_start"].weekday() not in skip]
        this = [i for i in this if i["_start"].weekday() not in skip]
        diff = logic.diff_weeks(before, this)
        return {"week_start": m1.isoformat(), "compared_with": m0.isoformat(), **diff, "note": "Afgeleid uit het verschil met vorige week, geen officiële lijst."}

    return run("Roosterwijzigingen mislukt", body)


@tool(CAT)
def get_school_day_times(week_offset: int = 0) -> dict[str, Any]:
    """Per day of a week: first lesson, end of the last lesson and number of lessons."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        monday, lessons = _week(ctx, week_offset)
        per: dict[date, list[dict[str, Any]]] = defaultdict(list)
        for i in lessons:
            per[i["_start"].date()].append(i)
        return {"week_start": monday.isoformat(), "days": [{"date": k.isoformat(), "day": d.DAYS[k.weekday()], "start": f"{v[0]['_start']:%H:%M}", "end": f"{v[-1]['_end']:%H:%M}", "lessons": len(v)} for k, v in sorted(per.items())]}

    return run("Schooltijden mislukt", body)


@tool(CAT)
def get_week_overview(week_offset: int = 0) -> dict[str, Any]:
    """Compact week: per day the number of lessons, tests, tasks and events. 0=this week."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        monday, lessons = _week(ctx, week_offset)
        sunday = monday + timedelta(days=6)
        back = max(0, (d.today() - monday).days)
        ahead = max(0, (sunday - d.today()).days)
        other = [i for i in d.upcoming(ctx, ahead, back) if monday <= i["_start"].date() <= sunday]
        tests = [i for i in d.tests(ctx, ahead, back) if monday <= i["_start"].date() <= sunday]
        days = []
        for n in range(7):
            day = monday + timedelta(days=n)
            les = [i for i in lessons if i["_start"].date() == day]
            entry = {
                "date": day.isoformat(), "day": d.DAYS[n], "lessons": len(les),
                "tests": [f"{', '.join(t['courses'])}: {t['name']}" for t in tests if t["_start"].date() == day],
                "tasks": [f"{', '.join(t['courses'])}: {t['name']}" for t in other if t["_start"].date() == day and t["type"] in d.TASK_TYPES],
                "events": [t["name"] for t in other if t["_start"].date() == day and t["type"] in d.EVENT_TYPES + d.FREE_TYPES],
            }
            if les or entry["tests"] or entry["tasks"] or entry["events"]:
                days.append(entry)
        return {"week_start": monday.isoformat(), "days": days}

    return run("Weekoverzicht mislukt", body)


def _per_course(lessons: list[dict[str, Any]]) -> Counter[str]:
    return Counter(", ".join(i["courses"]) or i["name"] for i in lessons)


@tool(CAT)
def compare_weeks(week_a: int = 0, week_b: int = 1) -> dict[str, Any]:
    """Compare two weeks (offsets): lessons per course, tests and difference."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        (ma, la), (mb, lb) = _weeks(ctx, [week_a, week_b])
        ca, cb = _per_course(la), _per_course(lb)
        return {
            "week_a": ma.isoformat(), "week_b": mb.isoformat(),
            "lessons_a": len(la), "lessons_b": len(lb),
            "tests_a": sum(1 for i in la if i["is_exam"]), "tests_b": sum(1 for i in lb if i["is_exam"]),
            "per_course": [{"course": c, "a": ca[c], "b": cb[c]} for c in sorted(set(ca) | set(cb)) if ca[c] != cb[c]],
        }

    return run("Weken vergelijken mislukt", body)


@tool(CAT)
def compare_days(day_a: str, day_b: str) -> dict[str, Any]:
    """Compare the timetable of two dates (YYYY-MM-DD): courses only in one, start/end times."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        a, b = date.fromisoformat(day_a), date.fromisoformat(day_b)
        la, lb = _day_lessons(ctx, a), _day_lessons(ctx, b)
        ca, cb = set(_per_course(la)), set(_per_course(lb))
        return {
            "a": {"date": day_a, "lessons": len(la), "start": f"{la[0]['_start']:%H:%M}" if la else None, "end": f"{la[-1]['_end']:%H:%M}" if la else None},
            "b": {"date": day_b, "lessons": len(lb), "start": f"{lb[0]['_start']:%H:%M}" if lb else None, "end": f"{lb[-1]['_end']:%H:%M}" if lb else None},
            "only_a": sorted(ca - cb), "only_b": sorted(cb - ca), "both": sorted(ca & cb),
        }

    return run("Dagen vergelijken mislukt", body)


@tool(CAT)
def get_lessons_per_course(week_offset: int = 0) -> dict[str, Any]:
    """Number of lessons and minutes per course in a week."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        monday, lessons = _week(ctx, week_offset)
        mins: Counter[str] = Counter()
        for i in lessons:
            mins[", ".join(i["courses"]) or i["name"]] += logic.minutes(i["_start"], i["_end"])
        counts = _per_course(lessons)
        return {"week_start": monday.isoformat(), "courses": [{"course": c, "lessons": n, "minutes": mins[c]} for c, n in counts.most_common()], "total_lessons": len(lessons)}

    return run("Lessen per vak mislukt", body)


@tool(CAT)
def get_course_schedule(course: str, days: int = 14) -> dict[str, Any]:
    """When a course is on the timetable in the next N days (partial name, e.g. 'wisk')."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        items = [i for i in d.real_lessons(d.lessons(ctx, d.today(), d.today() + timedelta(days=days))) if any(d.course_matches(c, course) for c in i["courses"])]
        return {"course": course, "lessons": [{"date": f"{i['_start']:%Y-%m-%d}", "day": d.DAYS[i['_start'].weekday()], **d.lesson_view(i)} for i in items], "total": len(items)}

    return run("Vakrooster mislukt", body)


@tool(CAT)
def get_next_lesson_of_course(course: str) -> dict[str, Any]:
    """The next lesson of one course, with days/hours until it starts."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        t = d.now()
        items = [i for i in d.real_lessons(d.lessons(ctx, d.today(), d.today() + timedelta(days=21))) if i["_start"] > t and any(d.course_matches(c, course) for c in i["courses"])]
        if not items:
            return {"course": course, "message": "Geen les gevonden in de komende 3 weken"}
        i = items[0]
        return {"course": course, "date": f"{i['_start']:%Y-%m-%d}", "day": d.DAYS[i['_start'].weekday()], **d.lesson_view(i), "hours_until": round((i["_start"] - t).total_seconds() / 3600, 1)}

    return run("Volgende les mislukt", body)


@tool(CAT)
def get_teacher_schedule(teacher: str, days: int = 7) -> dict[str, Any]:
    """Your lessons with one teacher (partial name) in the next N days."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        q = teacher.lower()
        items = [i for i in d.real_lessons(d.lessons(ctx, d.today(), d.today() + timedelta(days=days))) if q in (i.get("teacher") or "").lower()]
        return {"teacher": teacher, "lessons": [{"date": f"{i['_start']:%Y-%m-%d}", **d.lesson_view(i)} for i in items], "total": len(items)}

    return run("Rooster per leerkracht mislukt", body)


@tool(CAT)
def get_rooms_overview(week_offset: int = 0) -> dict[str, Any]:
    """Which classrooms you are in this week and for which courses."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        monday, lessons = _week(ctx, week_offset)
        rooms: dict[str, Counter[str]] = defaultdict(Counter)
        for i in lessons:
            rooms[i.get("location") or "?"][", ".join(i["courses"]) or i["name"]] += 1
        return {"week_start": monday.isoformat(), "rooms": [{"room": r, "lessons": sum(c.values()), "courses": dict(c)} for r, c in sorted(rooms.items(), key=lambda kv: -sum(kv[1].values()))]}

    return run("Lokalenoverzicht mislukt", body)


@tool(CAT)
def find_free_slots(days: int = 7, min_minutes: int = 45, from_hour: int = 8, to_hour: int = 21, include_weekend: bool = True) -> dict[str, Any]:
    """Free time blocks (no lessons, tests, activities) per day between from_hour and to_hour, e.g. to plan study time."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        days_ = min(max(days, 1), 21)
        lessons = d.real_lessons(d.lessons(ctx, d.today(), d.today() + timedelta(days=days_)))
        events = [i for i in d.upcoming(ctx, days_) if i["type"] in d.EVENT_TYPES and not i.get("whole_day")]
        busy = [(i["_start"], i["_end"]) for i in lessons + events]
        out, t = [], d.now()
        for n in range(days_):
            day = d.today() + timedelta(days=n)
            if day.weekday() >= 5 and not include_weekend:
                continue
            ws = datetime.combine(day, time(from_hour), tzinfo=d.TZ)
            we = datetime.combine(day, time(min(to_hour, 23), 59 if to_hour >= 24 else 0), tzinfo=d.TZ)
            ws = max(ws, t) if n == 0 else ws
            if ws >= we:
                continue
            free = logic.gaps(busy, ws, we, min_minutes)
            if free:
                out.append({"date": day.isoformat(), "day": d.DAYS[day.weekday()], "free": [f"{a:%H:%M}-{b:%H:%M} ({logic.minutes(a, b)} min)" for a, b in free], "total_minutes": sum(logic.minutes(a, b) for a, b in free)})
        return {"slots": out}

    return run("Vrije momenten zoeken mislukt", body)


@tool(CAT)
def get_next_holiday() -> dict[str, Any]:
    """Next day off / holiday and how many days and school days until it starts."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        upcoming = [f for f in d.free_days(ctx) if f["_start"].date() > d.today()]
        if not upcoming:
            return {"message": "Geen vrije dagen gevonden in de planner (200 dagen)"}
        f = upcoming[0]
        start = f["_start"].date()
        return {"name": f["name"], "from": start.isoformat(), "to": f"{f['_end']:%Y-%m-%d}", "days_until": (start - d.today()).days, "school_days_until": logic.school_days(d.today() + timedelta(days=1), start - timedelta(days=1), d.off_dates(ctx))}

    return run("Volgende vakantie mislukt", body)


@tool(CAT)
def get_school_days_left() -> dict[str, Any]:
    """School days left until the end of the school year (weekdays minus days off in the planner)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        active = next((p for p in d.periods(ctx) if p.is_active), None)
        end = active.skore_work_year.date_range.end.date() if active else date(d.today().year + (d.today().month >= 7), 6, 30)
        off = d.off_dates(ctx, min(366, max(1, (end - d.today()).days + 1)))
        return {"school_year_end": end.isoformat(), "calendar_days_left": (end - d.today()).days, "school_days_left": logic.school_days(d.today(), end, off), "days_off_counted": len([x for x in off if x <= end])}

    return run("Schooldagen tellen mislukt", body)


@tool(CAT)
def get_past_week_review() -> dict[str, Any]:
    """Last week in review: lessons, tests taken, tasks handed in, results published."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        monday = logic.week_monday(d.today(), -1)
        sunday = monday + timedelta(days=6)
        back = (d.today() - monday).days
        _m, lessons = _week(ctx, -1)
        tests = [i for i in d.tests(ctx, 0, back) if monday <= i["_start"].date() <= sunday]
        tasks = [i for i in d.tasks(ctx, 0, back) if monday <= i["_start"].date() <= sunday]
        results = [r for r in d.results(ctx) if monday.isoformat() <= (r["published"] or r["date"] or "") <= sunday.isoformat()]
        return {"week_start": monday.isoformat(), "lessons": len(lessons), "tests": [d.item_view(i, 0) for i in tests], "tasks": [d.item_view(i, 0) for i in tasks], "results": [d.result_view(r) for r in results], "average_new_results": logic.weighted_average(results)}

    return run("Weekterugblik mislukt", body)


@tool(CAT)
def get_weekend_tasks() -> dict[str, Any]:
    """Tests and tasks for the coming Monday-Tuesday: what to do this weekend."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        monday = logic.week_monday(d.today(), 1)
        until = monday + timedelta(days=1)
        ahead = (until - d.today()).days
        items = [i for i in d.tests(ctx, ahead) + d.tasks(ctx, ahead) if monday <= i["_start"].date() <= until]
        return {"for": f"{monday.isoformat()} – {until.isoformat()}", "items": [d.item_view(i) for i in sorted(items, key=lambda x: x["_start"])]}

    return run("Weekendtaken mislukt", body)


@tool(CAT)
def get_exam_schedule(days: int = 60) -> dict[str, Any]:
    """Examenrooster: exam-period events and every test in the next N days, per day."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        tests = d.tests(ctx, days)
        periods = [i for i in d.upcoming(ctx, days) if i["type"] in d.EVENT_TYPES and "exam" in i["name"].lower()]
        per: dict[str, list[str]] = defaultdict(list)
        for t in tests:
            per[f"{t['_start']:%Y-%m-%d} {d.DAYS[t['_start'].weekday()]}"].append(f"{t['_start']:%H:%M} {', '.join(t['courses'])}: {t['name']}")
        return {"exam_periods": [{"name": p["name"], "from": f"{p['_start']:%Y-%m-%d}", "to": f"{p['_end']:%Y-%m-%d}"} for p in periods], "per_day": dict(per), "total_tests": len(tests)}

    return run("Examenrooster mislukt", body)


@tool(CAT)
def get_planner_statistics(days: int = 30) -> dict[str, Any]:
    """Counts of planner items in the next N days per type and per course."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        items = d.upcoming(ctx, days)
        tests = d.tests(ctx, days)
        per_course = Counter(c for i in items + tests for c in i["courses"])
        return {"days": days, "by_type": dict(Counter(i["type_label"] for i in items)), "tests": len(tests), "by_course": dict(per_course.most_common())}

    return run("Plannerstatistiek mislukt", body)


@tool(CAT)
def get_planner_attachments(days: int = 30, back: int = 7) -> dict[str, Any]:
    """Planner items (tests, tasks) that carry attachments, with attachment ids for download_planned_attachment."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        items = [i for i in d.upcoming(ctx, days, back) + d.tests(ctx, days, back) if i.get("attachments")]
        seen, out = set(), []
        for i in items:
            if i["id"] not in seen:
                seen.add(i["id"])
                out.append({"element_id": i["id"], "type": i["type"], "date": f"{i['_start']:%Y-%m-%d}", "course": ", ".join(i["courses"]), "name": i["name"], "attachments": i["attachments"]})
        return {"items": out, "total": len(out)}

    return run("Plannerbijlagen mislukt", body)


@tool(CAT)
def get_planner_links(days: int = 30, back: int = 7) -> dict[str, Any]:
    """All web links (Bookwidgets, sites, course documents) in planner items of a date window."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        items = d.upcoming(ctx, days, back) + d.tests(ctx, days, back)
        seen, out = set(), []
        for i in items:
            for lk in i.get("links") or []:
                key = (lk.get("url"), lk.get("label"))
                if key not in seen:
                    seen.add(key)
                    out.append({"date": f"{i['_start']:%Y-%m-%d}", "course": ", ".join(i["courses"]), "item": i["name"], **lk})
        return {"links": out[:80], "total": len(out)}

    return run("Plannerlinks mislukt", body)


@tool(CAT)
def get_unconfirmed_items(days: int = 30) -> dict[str, Any]:
    """Planner items still marked unconfirmed (onder voorbehoud)."""
    return run("Onbevestigde items mislukt", lambda ctx: {"items": [d.item_view(i) for i in d.upcoming(ctx, days) + d.tests(ctx, days) if i.get("unconfirmed")]})


@tool(CAT)
def get_pinned_items(days: int = 60) -> dict[str, Any]:
    """Planner items you pinned (vastgepind)."""
    return run("Vastgepinde items mislukt", lambda ctx: {"items": [d.item_view(i) for i in d.upcoming(ctx, days) if i.get("pinned")]})


@tool(CAT)
def count_lessons_until(course: str, until: str) -> dict[str, Any]:
    """How many lessons of a course are left before a date (YYYY-MM-DD), e.g. before a test."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        end = date.fromisoformat(until)
        items = [i for i in d.real_lessons(d.lessons(ctx, d.today(), end)) if i["_start"] > d.now() and any(d.course_matches(c, course) for c in i["courses"])]
        return {"course": course, "until": until, "lessons_left": len(items), "dates": sorted({f"{i['_start']:%Y-%m-%d}" for i in items})}

    return run("Lessen tellen mislukt", body)
