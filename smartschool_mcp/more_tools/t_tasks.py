"""v1.1 tools: homework, tests, deadlines and study planning."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any

from smartschool_mcp.more_tools import data as d
from smartschool_mcp.more_tools import logic
from smartschool_mcp.more_tools.base import run, tool

CAT = "Taken & toetsen"


def _group(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    per: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for i in items:
        per[", ".join(i["courses"]) or "-"].append(d.item_view(i, 120))
    return [{"course": c, "items": v} for c, v in sorted(per.items())]


@tool(CAT)
def get_homework_by_course(days: int = 14) -> dict[str, Any]:
    """Assignments and to-dos of the next N days grouped per course."""
    return run("Taken per vak mislukt", lambda ctx: {"days": days, "courses": _group(d.tasks(ctx, days))})


@tool(CAT)
def get_tests_by_course(days: int = 30) -> dict[str, Any]:
    """Upcoming tests of the next N days grouped per course."""
    return run("Toetsen per vak mislukt", lambda ctx: {"days": days, "courses": _group(d.tests(ctx, days))})


@tool(CAT)
def get_test_material(course: str | None = None, days: int = 30) -> dict[str, Any]:
    """Leerstof for upcoming tests (optionally one course): full description, attachments, links."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        items = [i for i in d.tests(ctx, days) if not course or any(d.course_matches(c, course) for c in i["courses"])]
        return {"tests": [{**d.item_view(i, 800), "attachments": i.get("attachments"), "links": i.get("links")} for i in items[:15]], "total": len(items), "tip": "Bijlagen: download_planned_attachment(element_id=id, attachment_id)."}

    return run("Leerstof ophalen mislukt", body)


@tool(CAT)
def get_past_deadlines(days: int = 14) -> dict[str, Any]:
    """Tasks whose deadline passed in the last N days (check you handed them in)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        t = d.now()
        items = [i for i in d.tasks(ctx, 0, days) if i["_start"] < t]
        return {"days": days, "items": [d.item_view(i, 80) for i in reversed(items)]}

    return run("Verstreken deadlines mislukt", body)


def _countdown(i: dict[str, Any]) -> dict[str, Any]:
    delta = i["_start"] - d.now()
    hours = delta.total_seconds() / 3600
    return {**d.item_view(i, 0), "days_left": (i["_start"].date() - d.today()).days, "hours_left": round(hours, 1)}


@tool(CAT)
def get_deadline_countdown(days: int = 21) -> dict[str, Any]:
    """Every test and task of the next N days with days/hours left, soonest first."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        items = sorted((i for i in d.tests(ctx, days) + d.tasks(ctx, days) if i["_start"] >= d.now()), key=lambda i: i["_start"])
        return {"items": [_countdown(i) for i in items]}

    return run("Aftelling mislukt", body)


@tool(CAT)
def get_next_test() -> dict[str, Any]:
    """The very next test with countdown and leerstof."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        items = [i for i in d.tests(ctx, 60) if i["_start"] >= d.now() or i["_start"].date() == d.today()]
        return {**_countdown(items[0]), "info": items[0].get("description")} if items else {"message": "Geen toetsen in de komende 60 dagen"}

    return run("Volgende toets mislukt", body)


@tool(CAT)
def get_next_deadline() -> dict[str, Any]:
    """The very next task deadline with countdown."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        items = [i for i in d.tasks(ctx, 60) if i["_start"] >= d.now()]
        return {**_countdown(items[0]), "info": items[0].get("description")} if items else {"message": "Geen taken in de komende 60 dagen"}

    return run("Volgende deadline mislukt", body)


def _load(ctx: d.Ctx, days: int) -> dict[date, dict[str, int]]:
    per: dict[date, dict[str, int]] = defaultdict(lambda: {"tests": 0, "tasks": 0})
    for i in d.tests(ctx, days):
        per[i["_start"].date()]["tests"] += 1
    for i in d.tasks(ctx, days):
        per[i["_start"].date()]["tasks"] += 1
    return per


@tool(CAT)
def get_busy_days(days: int = 21) -> dict[str, Any]:
    """Busiest days ahead, scored tests×3 + tasks."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        per = _load(ctx, days)
        ranked = sorted(per.items(), key=lambda kv: -logic.load_score(kv[1]["tests"], kv[1]["tasks"]))
        return {"days": [{"date": k.isoformat(), "day": d.DAYS[k.weekday()], **v, "score": logic.load_score(v["tests"], v["tasks"])} for k, v in ranked[:10]]}

    return run("Drukke dagen mislukt", body)


@tool(CAT)
def get_workload_per_week(weeks: int = 4) -> dict[str, Any]:
    """Tests and tasks per week for the coming weeks."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        per = _load(ctx, weeks * 7)
        out: dict[str, dict[str, int]] = {}
        for k, v in sorted(per.items()):
            wk = logic.week_monday(k).isoformat()
            e = out.setdefault(wk, {"tests": 0, "tasks": 0})
            e["tests"] += v["tests"]
            e["tasks"] += v["tasks"]
        return {"weeks": [{"week_start": k, **v, "score": logic.load_score(v["tests"], v["tasks"])} for k, v in out.items()]}

    return run("Werkdruk per week mislukt", body)


@tool(CAT)
def estimate_study_time(days: int = 14) -> dict[str, Any]:
    """Rough study-time estimate per test/task (heuristic on leerstof length and attachments)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        items = d.tests(ctx, days) + d.tasks(ctx, days)
        rows = [{**d.item_view(i, 0), "minutes": logic.study_minutes(i.get("description") or "", len(i.get("attachments") or []), i["is_exam"])} for i in items]
        return {"items": sorted(rows, key=lambda r: r["date"]), "total_minutes": sum(r["minutes"] for r in rows), "note": "Schatting; pas aan naar hoe snel jij leert."}

    return run("Studietijd schatten mislukt", body)


@tool(CAT)
def get_test_count_per_course(days_back: int = 60, days_ahead: int = 60) -> dict[str, Any]:
    """Number of tests per course in a window (past and coming)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        items = d.tests(ctx, days_ahead, days_back)
        past = Counter(c for i in items if i["_start"].date() < d.today() for c in i["courses"])
        coming = Counter(c for i in items if i["_start"].date() >= d.today() for c in i["courses"])
        return {"courses": [{"course": c, "past": past[c], "coming": coming[c]} for c in sorted(set(past) | set(coming))]}

    return run("Toetsen tellen mislukt", body)


def _in_week(ctx: d.Ctx, offset: int, kind: str) -> dict[str, Any]:
    monday = logic.week_monday(d.today(), offset)
    sunday = monday + timedelta(days=6)
    back = max(0, (d.today() - monday).days)
    ahead = max(0, (sunday - d.today()).days)
    src = d.tests(ctx, ahead, back) if kind == "tests" else d.tasks(ctx, ahead, back)
    return {"week_start": monday.isoformat(), kind: [d.item_view(i, 150) for i in src if monday <= i["_start"].date() <= sunday]}


@tool(CAT)
def get_tests_in_week(week_offset: int = 0) -> dict[str, Any]:
    """Tests of one week (0=this week, 1=next, -1=last)."""
    return run("Toetsen van de week mislukt", lambda ctx: _in_week(ctx, week_offset, "tests"))


@tool(CAT)
def get_tasks_in_week(week_offset: int = 0) -> dict[str, Any]:
    """Tasks/to-dos of one week (0=this week, 1=next, -1=last)."""
    return run("Taken van de week mislukt", lambda ctx: _in_week(ctx, week_offset, "tasks"))


@tool(CAT)
def get_quiet_days(days: int = 14) -> dict[str, Any]:
    """School days without tests or deadlines (good for catching up)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        per = _load(ctx, days)
        off = d.off_dates(ctx)
        out = []
        for n in range(1, days + 1):
            x = d.today() + timedelta(days=n)
            if x.weekday() < 5 and x not in off and x not in per:
                out.append(f"{x.isoformat()} {d.DAYS[x.weekday()]}")
        return {"quiet_days": out}

    return run("Rustige dagen mislukt", body)


@tool(CAT)
def plan_homework_sessions(days: int = 7, minutes_per_day: int = 60) -> dict[str, Any]:
    """Spread the homework of the next N days over the evenings before each deadline."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        plan: dict[str, list[dict[str, Any]]] = defaultdict(list)
        load: Counter[str] = Counter()
        for i in (x for x in d.tasks(ctx, days) if x["_start"] > d.now()):
            due = i["_start"].date()
            need = logic.study_minutes(i.get("description") or "", len(i.get("attachments") or []), False)
            options = [d.today() + timedelta(days=n) for n in range(0, max(1, (due - d.today()).days))] or [d.today()]
            label = f"{', '.join(i['courses'])}: {i['name']} (tegen {due.isoformat()})"
            while need > 0:
                day = min(options, key=lambda x: (load[x.isoformat()] >= minutes_per_day, load[x.isoformat()], x))
                chunk = min(need, max(15, minutes_per_day - load[day.isoformat()]))
                plan[day.isoformat()].append({"task": label, "minutes": chunk})
                load[day.isoformat()] += chunk
                need -= chunk
        return {"plan": [{"date": k, "minutes": load[k], "sessions": v} for k, v in sorted(plan.items())]}

    return run("Huiswerkplanning mislukt", body)


@tool(CAT)
def get_test_conflicts(days: int = 30) -> dict[str, Any]:
    """Days with two or more tests."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        per: dict[str, list[str]] = defaultdict(list)
        for t in d.tests(ctx, days):
            per[t["_start"].date().isoformat()].append(f"{', '.join(t['courses'])}: {t['name']}")
        return {"conflicts": [{"date": k, "tests": v} for k, v in sorted(per.items()) if len(v) > 1]}

    return run("Toetsconflicten mislukt", body)


@tool(CAT)
def get_study_priorities(days: int = 21) -> dict[str, Any]:
    """Which upcoming tests need most attention: soon + weak course average rank highest."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        rows = d.results(ctx)
        out = []
        for t in d.tests(ctx, days):
            course_rows = [r for r in rows if any(d.course_matches(r["course"], c) for c in t["courses"])]
            avg = logic.weighted_average(course_rows)
            left = max(0, (t["_start"].date() - d.today()).days)
            score = (100 - (avg if avg is not None else 65)) + max(0, 21 - left) * 2
            out.append({**d.item_view(t, 0), "days_left": left, "course_average": avg, "priority": round(score)})
        return {"priorities": sorted(out, key=lambda x: -x["priority"])}

    return run("Prioriteiten mislukt", body)


@tool(CAT)
def get_tests_with_lessons_left(days: int = 21) -> dict[str, Any]:
    """For each upcoming test: how many lessons of that course are still before it."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        tests = d.tests(ctx, days)
        lessons = d.real_lessons(d.lessons(ctx, d.today(), d.today() + timedelta(days=days + 1)))
        t0 = d.now()
        out = []
        for t in tests:
            n = sum(1 for lsn in lessons if t0 < lsn["_start"] < t["_start"] and set(lsn["courses"]) & set(t["courses"]) and not lsn["is_exam"])
            out.append({**d.item_view(t, 0), "lessons_before": n})
        return {"tests": out}

    return run("Lessen voor toets mislukt", body)
