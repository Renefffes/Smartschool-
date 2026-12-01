"""v1.1 tools: absences/LVS, periods, dashboards, reports, cache and toolset."""

from __future__ import annotations

import contextlib
from collections import Counter
from datetime import date, timedelta
from typing import Any

from mcp.types import ToolAnnotations

from smartschool_mcp import cache
from smartschool_mcp.more_tools import data as d
from smartschool_mcp.more_tools import logic
from smartschool_mcp.more_tools.base import LOCAL, run, tool

CAT_LVS = "Afwezigheden, LVS & rapporten"
CAT_OV = "Overzichten"
CAT_SYS = "Systeem"
SERVER_STATE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)


def _absence_view(a: Any) -> dict[str, Any]:
    return {"date": a.date.isoformat(), "day": d.DAYS[a.date.weekday()], "code": a.code, "reason": a.description, "part": str(a.part_of_day.value) if a.part_of_day else None}


@tool(CAT_LVS)
def get_recent_absences(days: int = 30) -> dict[str, Any]:
    """Absences of the last N days."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        cutoff = d.today() - timedelta(days=days)
        rows = [_absence_view(a) for a in d.absences(ctx) if a.date >= cutoff]
        return {"days": days, "absences": rows, "total": len(rows)}

    return run("Recente afwezigheden mislukt", body)


@tool(CAT_LVS)
def get_absences_by_code(code: str) -> dict[str, Any]:
    """Absences with one code or reason (matches code or description, e.g. 'Z' or 'ziek')."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        q = code.lower()
        rows = [_absence_view(a) for a in d.absences(ctx) if q == (a.code or "").lower() or q in (a.description or "").lower()]
        return {"code": code, "absences": rows, "total": len(rows)}

    return run("Afwezigheden per code mislukt", body)


def _absent_lessons(ctx: d.Ctx, since: str | None) -> list[tuple[Any, list[dict[str, Any]]]]:
    start = date.fromisoformat(since) if since else d.today() - timedelta(days=30)
    absences = [a for a in d.absences(ctx) if start <= a.date <= d.today()]
    if not absences:
        return []
    lessons = d.real_lessons(d.lessons(ctx, min(a.date for a in absences), d.today() + timedelta(days=1)))
    out = []
    for a in absences:
        day = [i for i in lessons if i["_start"].date() == a.date]
        part = a.part_of_day.value if a.part_of_day else None
        if part == "VM":
            day = [i for i in day if i["_start"].hour < 12]
        elif part == "NM":
            day = [i for i in day if i["_start"].hour >= 12]
        out.append((a, day))
    return out


@tool(CAT_LVS)
def get_missed_lessons(since: str | None = None) -> dict[str, Any]:
    """Lessons you missed through absences (default last 30 days; since=YYYY-MM-DD), per course."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        rows = _absent_lessons(ctx, since)
        per = Counter(", ".join(i["courses"]) or i["name"] for _a, day in rows for i in day)
        return {"per_course": dict(per.most_common()), "days": [{**_absence_view(a), "lessons": [d.lesson_view(i)["course"] for i in day]} for a, day in rows]}

    return run("Gemiste lessen mislukt", body)


@tool(CAT_LVS)
def get_missed_tests(since: str | None = None) -> dict[str, Any]:
    """Tests that fell on your absence days (to catch up). since=YYYY-MM-DD, default 30 days."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        rows = _absent_lessons(ctx, since)
        if not rows:
            return {"missed_tests": []}
        back = (d.today() - min(a.date for a, _ in rows)).days
        dates = {a.date for a, _ in rows}
        tests = [t for t in d.tests(ctx, 0, back) if t["_start"].date() in dates]
        return {"missed_tests": [d.item_view(t, 0) for t in tests]}

    return run("Gemiste toetsen mislukt", body)


@tool(CAT_LVS)
def get_notes_by_category() -> dict[str, Any]:
    """Student-file notes (LVS) counted per category, with the latest date of each."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        per: dict[str, dict[str, Any]] = {}
        for n in d.notes(ctx):
            e = per.setdefault(n.cat_name or "-", {"category": n.cat_name or "-", "count": 0, "latest": None})
            e["count"] += 1
            e["latest"] = max(e["latest"] or "", n.date.strftime("%Y-%m-%d"))
        return {"categories": sorted(per.values(), key=lambda x: -x["count"])}

    return run("Notities per categorie mislukt", body)


@tool(CAT_LVS)
def get_unviewed_notes() -> dict[str, Any]:
    """Student-file notes (LVS) you have not viewed yet."""
    return run("Ongelezen notities mislukt", lambda ctx: {"notes": [{"id": n.item_id, "date": n.date.strftime("%Y-%m-%d"), "category": n.cat_name, "title": n.title} for n in d.notes(ctx) if not n.viewed]})


@tool(CAT_LVS)
def get_current_period() -> dict[str, Any]:
    """The active period (trimester/semester), your class and the school-year dates."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        active = next((p for p in d.periods(ctx) if p.is_active), None)
        if not active:
            return {"message": "Geen actieve periode"}
        yr = active.skore_work_year.date_range
        return {"period": active.name, "class": active.class_.name if active.class_ else None, "school_year": f"{yr.start:%Y-%m-%d} – {yr.end:%Y-%m-%d}"}

    return run("Huidige periode mislukt", body)


@tool(CAT_LVS)
def get_latest_report() -> dict[str, Any]:
    """The newest report card (rapport) with its id for download_report."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        reps = sorted(d.reports(ctx), key=lambda r: r.date, reverse=True)
        if not reps:
            return {"message": "Nog geen rapporten"}
        r = reps[0]
        return {"id": r.id, "name": r.name, "date": r.date.strftime("%Y-%m-%d"), "class": r.class_.name if r.class_ else None, "total_reports": len(reps)}

    return run("Laatste rapport mislukt", body)


@tool(CAT_LVS)
def get_school_year_progress() -> dict[str, Any]:
    """How far the school year is (% of days passed) and days to go."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        active = next((p for p in d.periods(ctx) if p.is_active), None)
        if not active:
            return {"message": "Geen actieve periode"}
        yr = active.skore_work_year.date_range
        start, end = yr.start.date(), yr.end.date()
        total = max(1, (end - start).days)
        done = min(total, max(0, (d.today() - start).days))
        return {"start": start.isoformat(), "end": end.isoformat(), "percent_done": round(done / total * 100, 1), "days_left": total - done}

    return run("Schooljaarvoortgang mislukt", body)


# ── Overviews ──────────────────────────────────────────────────────────────


def _safe(fn: Any, default: Any = None) -> Any:
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 - a dashboard part may fail on its own
        return {"error": str(e)} if default is None else default


@tool(CAT_OV)
def get_teacher_overview(name: str) -> dict[str, Any]:
    """One teacher (partial name): courses, your next lessons with them, your results and their recent messages."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        q = name.lower()
        courses = [c for c, ts in d.teachers_by_course(ctx).items() if any(q in t.lower() for t in ts)]
        lessons = [i for i in d.real_lessons(d.lessons(ctx, d.today(), d.today() + timedelta(days=7))) if q in (i.get("teacher") or "").lower()]
        rows = [r for r in d.results(ctx) if q in (r.get("teacher") or "").lower()]
        msgs = [h for h in d.headers(ctx) if q in (h.from_ or "").lower()]
        return {"teacher": name, "courses": courses, "next_lessons": [{"date": f"{i['_start']:%Y-%m-%d}", **d.lesson_view(i)} for i in lessons[:5]], "results": len(rows), "average_with_teacher": logic.weighted_average(rows), "recent_messages": [d.header_view(h) for h in msgs[:5]]}

    return run("Leerkrachtoverzicht mislukt", body)


@tool(CAT_OV)
def get_weekly_report(week_offset: int = 0) -> dict[str, Any]:
    """Weekrapport for one week: lessons, tests, tasks, new results with average, messages, absences."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        monday = logic.week_monday(d.today(), week_offset)
        sunday = monday + timedelta(days=6)
        back, ahead = max(0, (d.today() - monday).days), max(0, (sunday - d.today()).days)
        within = lambda i: monday <= i["_start"].date() <= sunday  # noqa: E731
        lessons = d.real_lessons(d.lessons(ctx, monday, sunday + timedelta(days=1)))
        res = [r for r in d.results(ctx) if monday.isoformat() <= (r["published"] or r["date"] or "") <= sunday.isoformat()]
        msgs = [h for h in d.headers(ctx) if d.header_date(h) and monday <= d.header_date(h).date() <= sunday]
        return {
            "week_start": monday.isoformat(),
            "lessons": len(lessons),
            "tests": [d.item_view(i, 0) for i in d.tests(ctx, ahead, back) if within(i)],
            "tasks": [d.item_view(i, 0) for i in d.tasks(ctx, ahead, back) if within(i)],
            "results": [d.result_view(r) for r in res],
            "results_average": logic.weighted_average(res),
            "messages": len(msgs), "unread": sum(1 for h in msgs if h.unread),
            "absences": _safe(lambda: [_absence_view(a) for a in d.absences(ctx) if monday <= a.date <= sunday], []),
        }

    return run("Weekrapport mislukt", body)


@tool(CAT_OV)
def get_dashboard() -> dict[str, Any]:
    """Tiny dashboard: unread messages, next lesson, next test, next deadline, latest result, overall average."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        t = d.now()
        nxt = next((i for i in d.real_lessons(d.lessons(ctx, d.today(), d.today() + timedelta(days=7))) if i["_end"] > t), None)
        test = next((i for i in d.tests(ctx, 30) if i["_start"] >= t), None)
        task = next((i for i in d.tasks(ctx, 30) if i["_start"] >= t), None)
        rows = _safe(lambda: d.results(ctx), [])
        return {
            "now": f"{t:%Y-%m-%d %H:%M}",
            "unread": _safe(lambda: sum(1 for h in d.headers(ctx) if h.unread)),
            "next_lesson": {"date": f"{nxt['_start']:%Y-%m-%d}", **d.lesson_view(nxt)} if nxt else None,
            "next_test": d.item_view(test, 0) if test else None,
            "next_deadline": d.item_view(task, 0) if task else None,
            "latest_result": d.result_view(rows[0]) if rows else None,
            "overall_average": logic.weighted_average(rows),
        }

    return run("Dashboard mislukt", body)


@tool(CAT_OV)
def get_evening_check() -> dict[str, Any]:
    """Avondcheck: tests and tasks for the next school day, bag list, unread teacher messages, tests within 3 days."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        from smartschool_mcp.more_tools.t_planner import _day_bundle, _next_school_day

        nxt, lessons = _next_school_day(ctx, d.today())
        bundle = _day_bundle(ctx, nxt) if nxt else {}
        teachers = {n.lower() for ns in d.teachers_by_course(ctx).values() for n in ns}
        unread = [d.header_view(h) for h in d.headers(ctx) if h.unread and any(t in (h.from_ or "").lower() or (h.from_ or "").lower() in t for t in teachers)]
        soon = [d.item_view(i, 0) for i in d.tests(ctx, 3) if i["_start"].date() > (nxt or d.today())]
        return {
            "next_school_day": nxt.isoformat() if nxt else None,
            "pack": sorted({", ".join(i["courses"]) or i["name"] for i in lessons}),
            "starts": bundle.get("first_lesson"),
            "tests": bundle.get("tests"), "tasks_due": bundle.get("tasks_due"),
            "tests_soon": soon, "unread_from_teachers": unread[:10],
        }

    return run("Avondcheck mislukt", body)


@tool(CAT_OV)
def get_what_changed_since(days: int = 3) -> dict[str, Any]:
    """What is new in the last N days: results, messages, course documents, notes, absences."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        cutoff = d.today() - timedelta(days=days)
        iso = cutoff.isoformat()
        entries, _f = _safe(lambda: d.all_docs(ctx), ([], []))
        return {
            "since": iso,
            "results": [d.result_view(r) for r in _safe(lambda: d.results(ctx), []) if (r["published"] or r["date"] or "") >= iso],
            "messages": [d.header_view(h) for h in _safe(lambda: d.headers(ctx), []) if d.header_date(h) and d.header_date(h).date() >= cutoff][:20],
            "documents": [{"course": e["course"], "name": e["name"], "doc_id": e.get("doc_id")} for e in entries if e.get("kind") == "file" and str(e.get("modified") or "")[:10] >= iso][:30],
            "notes": [{"date": n.date.strftime("%Y-%m-%d"), "category": n.cat_name, "title": n.title} for n in _safe(lambda: d.notes(ctx), []) if n.date.date() >= cutoff],
            "absences": [_absence_view(a) for a in _safe(lambda: d.absences(ctx), []) if a.date >= cutoff],
        }

    return run("Wijzigingen ophalen mislukt", body)


@tool(CAT_OV)
def get_course_dashboard(course: str) -> dict[str, Any]:
    """One course on one screen: average and trend, next lessons, tests, homework, newest documents, teacher."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        c = d.find_course(ctx, course)
        rows = [r for r in d.results(ctx) if d.course_matches(r["course"], c.name) or d.course_matches(c.name, r["course"])]
        match = lambda i: any(d.course_matches(x, c.name) or d.course_matches(c.name, x) for x in i["courses"])  # noqa: E731
        lessons = [i for i in d.real_lessons(d.lessons(ctx, d.today(), d.today() + timedelta(days=14))) if match(i) and i["_end"] > d.now()]
        docs = sorted((e for e in _safe(lambda: d.doc_tree(ctx, c, 15), []) if e.get("kind") == "file"), key=lambda e: str(e.get("modified")), reverse=True)
        return {
            "course": c.name, "course_id": c.id, "teacher": c.teacher,
            "grades": logic.course_stats(rows),
            "latest_results": [d.result_view(r) for r in rows[:3]],
            "next_lessons": [f"{i['_start']:%Y-%m-%d %H:%M}" for i in lessons[:3]],
            "tests": [d.item_view(i, 120) for i in d.tests(ctx, 30) if match(i)],
            "homework": [d.item_view(i, 120) for i in d.tasks(ctx, 14) if match(i)],
            "newest_documents": [{"name": e["name"], "doc_id": e.get("doc_id"), "modified": str(e.get("modified"))[:10]} for e in docs[:5]],
        }

    return run("Vakdashboard mislukt", body)


# ── System ─────────────────────────────────────────────────────────────────


@tool(CAT_SYS, annotations=SERVER_STATE)
def clear_cache() -> dict[str, Any]:
    """Forget cached Smartschool data for your account (5-min cache) so the next call reads fresh data."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        return {"cleared_entries": cache.invalidate_user(ctx.user)}

    return run("Cache wissen mislukt", body)


@tool(CAT_SYS, annotations=LOCAL)
def get_cache_status() -> dict[str, Any]:
    """Cache settings and how many entries are kept for your account."""
    return run("Cachestatus mislukt", lambda ctx: {**cache.store.stats((ctx.user,)), "max_entries_server": cache.store.maxsize, "workers": d.WORKERS})


@tool(CAT_SYS, annotations=LOCAL)
def get_toolset_info() -> dict[str, Any]:
    """Which tool set this server exposes (MCP_TOOLSET: all or light) and how many tools."""
    from smartschool_mcp import toolset

    info: dict[str, Any] = {"toolset": toolset.ACTIVE.get("mode"), "tools": toolset.ACTIVE.get("count")}
    with contextlib.suppress(Exception):
        from smartschool_mcp import __version__

        info["version"] = __version__
    return info
