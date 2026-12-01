"""v1.1 tools: grade analysis, simulations and comparisons."""

from __future__ import annotations

import contextlib
from collections import defaultdict
from datetime import timedelta
from typing import Any

from smartschool_mcp.more_tools import data as d
from smartschool_mcp.more_tools import logic
from smartschool_mcp.more_tools.base import LOCAL, pure, run, tool

CAT = "Punten"


def _rows(ctx: d.Ctx, course: str | None = None, period: str | None = None) -> list[dict[str, Any]]:
    rows = d.results(ctx)
    if course:
        rows = [r for r in rows if d.course_matches(r["course"], course)]
    if period:
        rows = [r for r in rows if period.lower() in (r["period"] or "").lower()]
    return rows


def _num(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in rows if r["percent"] is not None]


@tool(CAT)
def get_grade_trend(course: str | None = None) -> dict[str, Any]:
    """Grade trend per course (or one course): slope in %-points per result, stijgend/dalend/stabiel, last 5 scores."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        out = []
        for c, rs in sorted(logic.group_by(_num(_rows(ctx, course)), "course").items()):
            rs = sorted(rs, key=lambda r: r["date"] or "")
            s = logic.slope([r["percent"] for r in rs])
            out.append({"course": c, "results": len(rs), "average": logic.weighted_average(rs), "slope": s, "trend": logic.trend_label(s), "last": [r["percent"] for r in rs[-5:]]})
        return {"courses": out}

    return run("Puntentrend mislukt", body)


def _parse_scores(scores: list[str]) -> list[tuple[float, float]]:
    out = []
    for s in scores:
        parts = str(s).replace(",", ".").split("/")
        if len(parts) != 2:
            raise ValueError(f"Gebruik 'behaald/max', bv. '14/20' (kreeg {s!r})")
        out.append((float(parts[0]), float(parts[1])))
    return out


@tool(CAT)
def simulate_grade(course: str, scores: list[str]) -> dict[str, Any]:
    """What-if: your course average after extra scores, e.g. scores=["14/20", "8/10"]."""
    return run("Simulatie mislukt", lambda ctx: {"course": course, "added": scores, **logic.simulate(_rows(ctx, course), _parse_scores(scores))})


@tool(CAT)
def get_focus_courses(n: int = 3) -> dict[str, Any]:
    """Courses that need attention most: lowest average, falling trend, recent fails."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        out = []
        for c, rs in logic.group_by(_num(_rows(ctx)), "course").items():
            st = logic.course_stats(rs)
            recent = sorted(rs, key=lambda r: r["date"] or "")[-3:]
            fails = sum(1 for r in recent if r["percent"] < 50)
            score = (100 - (st["average_percent"] or 100)) + max(0.0, -(st["slope"] or 0)) * 5 + fails * 10
            out.append({"course": c, "average": st["average_percent"], "trend": st["trend"], "recent_fails": fails, "attention": round(score, 1)})
        return {"focus": sorted(out, key=lambda x: -x["attention"])[:n]}

    return run("Focusvakken mislukt", body)


@tool(CAT)
def get_best_results(n: int = 5, course: str | None = None) -> dict[str, Any]:
    """Your N best results (by %), optionally for one course."""
    return run("Beste punten mislukt", lambda ctx: {"results": [d.result_view(r) for r in sorted(_num(_rows(ctx, course)), key=lambda r: -r["percent"])[:n]]})


@tool(CAT)
def get_worst_results(n: int = 5, course: str | None = None) -> dict[str, Any]:
    """Your N weakest results (by %), optionally for one course."""
    return run("Slechtste punten mislukt", lambda ctx: {"results": [d.result_view(r) for r in sorted(_num(_rows(ctx, course)), key=lambda r: r["percent"])[:n]]})


@tool(CAT)
def get_grade_distribution(bucket: int = 10, course: str | None = None) -> dict[str, Any]:
    """How your scores are spread over % ranges (default per 10%)."""
    return run("Puntenverdeling mislukt", lambda ctx: {"distribution": logic.distribution([r["percent"] for r in _num(_rows(ctx, course))], bucket)})


@tool(CAT)
def compare_periods(period_a: str, period_b: str) -> dict[str, Any]:
    """Course averages of two periods side by side (partial names, e.g. 'trimester 1' vs 'trimester 2')."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        a = logic.group_by(_rows(ctx, period=period_a), "course")
        b = logic.group_by(_rows(ctx, period=period_b), "course")
        out = []
        for c in sorted(set(a) | set(b)):
            va, vb = logic.weighted_average(a.get(c, [])), logic.weighted_average(b.get(c, []))
            out.append({"course": c, "a": va, "b": vb, "change": round(vb - va, 1) if va is not None and vb is not None else None})
        return {"period_a": period_a, "period_b": period_b, "overall_a": logic.weighted_average(sum(a.values(), [])), "overall_b": logic.weighted_average(sum(b.values(), [])), "courses": out}

    return run("Periodes vergelijken mislukt", body)


@tool(CAT)
def get_course_grade_report(course: str) -> dict[str, Any]:
    """Full grade report of one course: average, median, trend, best/worst, points lost, all results."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        rows = _rows(ctx, course)
        return {"course": course, **logic.course_stats(rows), "results": [d.result_view(r) for r in rows[:40]]}

    return run("Vakrapport mislukt", body)


@tool(CAT)
def get_results_by_teacher() -> dict[str, Any]:
    """Per teacher: number of results and your average with them."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        groups = logic.group_by(_rows(ctx), "teacher")
        return {"teachers": sorted(({"teacher": t, "results": len(rs), "average": logic.weighted_average(rs), "courses": sorted({r["course"] for r in rs})} for t, rs in groups.items()), key=lambda x: x["teacher"])}

    return run("Punten per leerkracht mislukt", body)


@tool(CAT)
def get_results_in_range(from_date: str, to_date: str) -> dict[str, Any]:
    """Results dated between two days (YYYY-MM-DD) and their average."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        rows = [r for r in _rows(ctx) if from_date <= (r["date"] or "") <= to_date]
        return {"from": from_date, "to": to_date, "average": logic.weighted_average(rows), "results": [d.result_view(r) for r in rows]}

    return run("Punten in periode mislukt", body)


@tool(CAT)
def get_text_results() -> dict[str, Any]:
    """Evaluations without points (text or icon, e.g. 'goed', 'onvoldoende')."""
    return run("Evaluaties zonder punten mislukt", lambda ctx: {"results": [d.result_view(r) for r in _rows(ctx) if r["percent"] is None][:50]})


@tool(CAT)
def get_non_counting_results() -> dict[str, Any]:
    """Results that do not count for the average (telt niet mee)."""
    return run("Niet-meetellende punten mislukt", lambda ctx: {"results": [d.result_view(r) for r in _rows(ctx) if r["counts"] is False]})


@tool(CAT)
def get_results_with_feedback(limit: int = 20) -> dict[str, Any]:
    """Results where the teacher wrote feedback, newest first."""
    return run("Feedback ophalen mislukt", lambda ctx: {"results": [{**d.result_view(r), "feedback": logic.short(r.get("feedback"), 400)} for r in _rows(ctx) if r.get("feedback")][:limit]})


@tool(CAT)
def get_pass_streak(threshold: float = 50) -> dict[str, Any]:
    """Current and longest streak of results at or above a threshold (default 50%)."""
    return run("Reeks mislukt", lambda ctx: {"threshold": threshold, **logic.pass_streak(sorted(_num(_rows(ctx)), key=lambda r: r["date"] or ""), threshold)})


@tool(CAT)
def calculate_target_overall(target_percent: float, next_points: float) -> dict[str, Any]:
    """Score needed over the next `next_points` points (all courses together) to reach an overall target %."""
    return run("Doel berekenen mislukt", lambda ctx: {"current_percent": logic.weighted_average(_rows(ctx)), "target_percent": target_percent, **logic.needed_points(_rows(ctx), target_percent, next_points)})


@tool(CAT)
def get_class_average_gaps(limit: int = 20, course: str | None = None) -> dict[str, Any]:
    """Your score minus the class average for recent results (fetched in parallel), plus mean gap per course."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        rows = _num(_rows(ctx, course))[: max(1, min(limit, 40))]
        avgs = d.class_averages(ctx, rows)
        out = []
        for r in rows:
            ca = avgs.get(str(r["id"]))
            out.append({"course": r["course"], "name": r["name"], "date": r["date"], "you": r["percent"], "class": ca, "gap": round(r["percent"] - ca, 1) if ca is not None else None})
        per: dict[str, list[float]] = defaultdict(list)
        for o in out:
            if o["gap"] is not None:
                per[o["course"]].append(o["gap"])
        return {"results": out, "mean_gap_per_course": {c: logic.plain_average(v) for c, v in per.items()}}

    return run("Klasgemiddelde vergelijken mislukt", body)


@tool(CAT)
def get_monthly_averages() -> dict[str, Any]:
    """Average % per month (by result date)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in _rows(ctx):
            if r["date"]:
                groups[r["date"][:7]].append(r)
        return {"months": [{"month": m, "average": logic.weighted_average(rs), "results": len(rs)} for m, rs in sorted(groups.items())]}

    return run("Maandgemiddelden mislukt", body)


@tool(CAT)
def get_report_card_preview() -> dict[str, Any]:
    """Rapport-preview: per course the average of every period, plus the overall average."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        rows = _rows(ctx)
        periods = sorted({r["period"] or "-" for r in rows})
        out = []
        for c, rs in sorted(logic.group_by(rows, "course").items()):
            per = logic.group_by(rs, "period")
            out.append({"course": c, **{p: logic.weighted_average(per.get(p, [])) for p in periods}, "total": logic.weighted_average(rs)})
        return {"periods": periods, "courses": out, "overall": logic.weighted_average(rows), "note": "Puntengewogen schatting; je school kan andere gewichten gebruiken."}

    return run("Rapport-preview mislukt", body)


@tool(CAT, annotations=LOCAL)
def convert_score(achieved: float, total: float, scale: float = 20) -> dict[str, Any]:
    """Convert a score: 13.5/20 -> % and on another scale (e.g. /10). Pure calculation."""
    return pure("Omrekenen mislukt", lambda: logic.convert_score(achieved, total, scale))


@tool(CAT)
def get_result_count_per_course() -> dict[str, Any]:
    """How many results each course has so far (with and without points)."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        groups = logic.group_by(_rows(ctx), "course")
        return {"courses": [{"course": c, "results": len(rs), "with_points": len(_num(rs))} for c, rs in sorted(groups.items())]}

    return run("Punten tellen mislukt", body)


@tool(CAT)
def get_latest_result_per_course() -> dict[str, Any]:
    """The most recent result of every course."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        out = []
        for _c, rs in sorted(logic.group_by(_rows(ctx), "course").items()):
            out.append(d.result_view(max(rs, key=lambda r: r["date"] or "")))
        return {"results": out}

    return run("Laatste punten mislukt", body)


@tool(CAT)
def get_grade_change_since(days: int = 14) -> dict[str, Any]:
    """How each course average changed through the results of the last N days."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        cutoff = (d.today() - timedelta(days=days)).isoformat()
        out = []
        for c, rs in sorted(logic.group_by(_rows(ctx), "course").items()):
            old = [r for r in rs if (r["date"] or "") < cutoff]
            new = [r for r in rs if (r["date"] or "") >= cutoff]
            if not _num(new):
                continue
            a, b = logic.weighted_average(old), logic.weighted_average(rs)
            out.append({"course": c, "before": a, "now": b, "change": round(b - a, 1) if a is not None and b is not None else None, "new_results": len(new)})
        return {"days": days, "courses": out}

    return run("Puntenverandering mislukt", body)


@tool(CAT)
def simulate_drop_lowest(course: str) -> dict[str, Any]:
    """Course average if your lowest result were left out."""
    return run("Simulatie mislukt", lambda ctx: {"course": course, **logic.drop_lowest(_rows(ctx, course))})


@tool(CAT)
def get_points_lost_per_course() -> dict[str, Any]:
    """Where you lost the most points (max minus achieved), per course."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        out = []
        for c, rs in logic.group_by(logic.usable(_rows(ctx)), "course").items():
            out.append({"course": c, "points_lost": round(sum(r["total"] - r["achieved"] for r in rs), 1), "points_possible": round(sum(r["total"] for r in rs), 1)})
        return {"courses": sorted(out, key=lambda x: -x["points_lost"])}

    return run("Verloren punten mislukt", body)


@tool(CAT)
def get_component_averages(course: str | None = None) -> dict[str, Any]:
    """Average per evaluation component (e.g. dagelijks werk, toetsen) within each course."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for r in _rows(ctx, course):
            comp = None
            with contextlib.suppress(AttributeError):
                comp = r["_obj"].component.name if r["_obj"].component else None
            groups[(r["course"], comp or "-")].append(r)
        return {"components": [{"course": c, "component": k, "average": logic.weighted_average(rs), "results": len(rs)} for (c, k), rs in sorted(groups.items())]}

    return run("Gemiddelden per component mislukt", body)


@tool(CAT)
def get_current_period_results() -> dict[str, Any]:
    """Results and course averages of the active period only."""
    def body(ctx: d.Ctx) -> dict[str, Any]:
        active = next((p for p in d.periods(ctx) if p.is_active), None)
        name = active.name if active else None
        rows = [r for r in _rows(ctx) if not name or r["period"] == name]
        return {"period": name, "overall": logic.weighted_average(rows), "courses": [{"course": c, "average": logic.weighted_average(rs), "results": len(rs)} for c, rs in sorted(logic.group_by(rows, "course").items())]}

    return run("Punten van deze periode mislukt", body)

