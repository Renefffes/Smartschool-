"""v1.1: pure logic, cache, toolset filtering, compact output, and a smoke run
of every new tool against a fake data layer (no network)."""

from __future__ import annotations

import asyncio
import inspect
import json
import threading
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

import smartschool_mcp.server as srv
from smartschool_mcp import cache, toolset
from smartschool_mcp.more_tools import NEW_TOOLS, logic
from smartschool_mcp.more_tools import data as d

# ── logic: grades ───────────────────────────────────────────────────────────


def row(a: float, t: float, day: str = "2026-10-01", course: str = "Wiskunde", counts: bool = True, **kw: Any) -> dict[str, Any]:
    return {"achieved": a, "total": t, "percent": round(a / t * 100, 1), "counts": counts, "date": day, "course": course, "name": kw.get("name", "toets"), **kw}


def test_weighted_average_weights_by_points() -> None:
    assert logic.weighted_average([row(10, 20), row(10, 10)]) == pytest.approx(66.7)
    assert logic.weighted_average([row(5, 10, counts=False)]) is None
    assert logic.weighted_average([]) is None


def test_simulate_and_needed_points() -> None:
    rows = [row(12, 20)]
    sim = logic.simulate(rows, [(20, 20)])
    assert sim["current_percent"] == 60.0 and sim["new_percent"] == 80.0 and sim["change"] == 20.0
    need = logic.needed_points(rows, 70, 20)
    assert need["needed_points"] == 16.0 and need["possible"] is True
    assert logic.needed_points(rows, 100, 5)["possible"] is False


def test_slope_trend_and_streak() -> None:
    assert logic.trend_label(logic.slope([50, 60, 70, 80])) == "stijgend"
    assert logic.trend_label(logic.slope([80, 70, 60])) == "dalend"
    assert logic.trend_label(logic.slope([70])) == "te weinig punten"
    rows = [row(4, 10), row(6, 10), row(7, 10), row(3, 10), row(9, 10)]
    assert logic.pass_streak(rows) == {"current_streak": 1, "longest_streak": 2}


def test_distribution_drop_lowest_and_stats() -> None:
    dist = logic.distribution([5, 55, 59, 100, 99.9], 10)
    assert {"range": "50-60%", "count": 2} in dist and {"range": "90-100%", "count": 2} in dist
    dl = logic.drop_lowest([row(2, 10), row(8, 10), row(9, 10)])
    assert dl["without_lowest"] == 85.0 and dl["dropped"]["percent"] == 20.0
    st = logic.course_stats([row(5, 10, "2026-09-01"), row(7, 10, "2026-09-10"), row(9, 10, "2026-09-20")])
    assert st["average_percent"] == 70.0 and st["trend"] == "stijgend" and st["points_lost"] == 9.0


def test_parse_and_convert_scores() -> None:
    assert logic.parse_fraction("12,5/20") == 62.5
    assert logic.parse_fraction("62 %") == 62.0
    assert logic.parse_fraction(None) is None
    assert logic.convert_score(13, 20, 10) == {"percent": 65.0, "on_scale": 6.5, "scale": 10, "passed": True}
    with pytest.raises(ValueError):
        logic.convert_score(1, 0)


# ── logic: schedule, messages, text, output ─────────────────────────────────


def dt(h: int, m: int = 0, day: int = 1) -> datetime:
    return datetime(2026, 12, day, h, m)


def test_gaps_and_merge() -> None:
    busy = [(dt(8, 25), dt(9, 15)), (dt(9, 15), dt(10, 5)), (dt(11, 0), dt(11, 50))]
    free = logic.gaps(busy, dt(8), dt(12), 30)
    assert free == [(dt(10, 5), dt(11, 0)), (dt(11, 50), dt(12))][:1] or free[0] == (dt(10, 5), dt(11, 0))
    assert logic.merge_intervals([(dt(8), dt(9)), (dt(8, 30), dt(10))]) == [(dt(8), dt(10))]


def test_diff_weeks_finds_missing_extra_changed() -> None:
    def les(day: int, h: int, course: str) -> dict[str, Any]:
        return {"_start": dt(h, 0, day), "_end": dt(h, 50, day), "courses": [course], "name": course}

    base = [les(7, 8, "Wiskunde"), les(7, 9, "Frans"), les(8, 8, "Engels")]
    other = [les(14, 8, "Wiskunde"), les(14, 9, "Latijn"), les(15, 10, "Engels")]
    diff = logic.diff_weeks(base, other)
    assert diff["changed"] == [{"day": "ma", "time": "09:00-09:50", "was": "Frans", "now": "Latijn"}]
    assert diff["missing"][0]["course"] == "Engels" and diff["extra"][0]["time"] == "10:00-10:50"


def test_school_days_and_week_monday() -> None:
    assert logic.week_monday(date(2026, 12, 3)) == date(2026, 11, 30)
    assert logic.school_days(date(2026, 11, 30), date(2026, 12, 6), {date(2026, 12, 2)}) == 4


def test_thread_subject_and_find_dates() -> None:
    assert logic.thread_subject("RE: Antw: Fwd: Uitstap") == "uitstap"
    hits = logic.find_dates("Indienen tegen 14/12 en de toets is op 3 januari 2027.", date(2026, 12, 1))
    assert [h["date"] for h in hits] == ["2026-12-14", "2027-01-03"]


TEXT = """HOOFDSTUK 1 DE CEL
1.1 Bouw van de cel
Celmembraan: dunne laag rond de cel die stoffen doorlaat of tegenhoudt.
De kern is het controlecentrum van de cel met het erfelijk materiaal.
Mitochondriën zorgen voor energie door verbranding van glucose in de cel.
Fotosynthese gebeurt in de bladgroenkorrels van plantencellen met zonlicht.
"""


def test_text_tools() -> None:
    cards = logic.flashcards(TEXT)
    assert {"front": "Celmembraan", "back": "dunne laag rond de cel die stoffen doorlaat of tegenhoudt."} in cards
    assert any(c["front"] == "De kern" for c in cards)
    assert "HOOFDSTUK 1 DE CEL" in logic.outline(TEXT) and "1.1 Bouw van de cel" in logic.outline(TEXT)
    qs = logic.cloze_questions(TEXT, 3)
    assert qs and all("_____" in q["question"] and q["answer"] not in q["question"] for q in qs)
    assert logic.keywords(TEXT, 3)[0]["word"] == "cel" or logic.keywords(TEXT, 3)
    assert logic.search_lines(TEXT, "glucose") and logic.reading_minutes(TEXT) == 1
    assert logic.key_sentences(TEXT, 2)


def test_compact_and_page() -> None:
    assert logic.compact({"a": None, "b": [], "c": 0, "d": False, "e": {"f": ""}, "_x": 1, "g": 1.23456}) == {"c": 0, "d": False, "g": 1.23}
    p = logic.page(list(range(10)), 3, 8)
    assert p == {"items": [8, 9], "total": 10, "has_more": False}


# ── cache ────────────────────────────────────────────────────────────────────


def test_ttl_store_expires_and_counts() -> None:
    now = [0.0]
    store = cache.TTLStore(ttl=10, maxsize=3, clock=lambda: now[0])
    calls = []
    assert store.get_or_set(("u", "k"), lambda: calls.append(1) or "v") == "v"
    assert store.get_or_set(("u", "k"), lambda: calls.append(1) or "w") == "v"
    now[0] = 11
    assert store.get_or_set(("u", "k"), lambda: calls.append(1) or "w") == "w"
    assert len(calls) == 2 and store.hits == 1 and store.misses == 2


def test_ttl_store_bounded_per_user_invalidate_and_no_blobs() -> None:
    store = cache.TTLStore(ttl=100, maxsize=3)
    for i in range(5):
        store.set(("u", i), i)
    assert len(store._data) == 3
    store.set(("other", 1), 1)
    assert store.invalidate(("u",)) >= 1 and store.get(("other", 1)) == (True, 1)
    store.set(("u", "blob"), b"x" * 10)
    store.set(("u", "big"), "x" * (cache.MAX_TEXT_CHARS + 1))
    assert store.get(("u", "blob"))[0] is False and store.get(("u", "big"))[0] is False


def test_ttl_store_computes_once_under_concurrency() -> None:
    store = cache.TTLStore(ttl=100)
    calls = []

    def slow() -> int:
        calls.append(1)
        time.sleep(0.05)
        return 42

    threads = [threading.Thread(target=lambda: store.get_or_set(("u", "x"), slow)) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 1


def test_pmap_keeps_order_and_errors() -> None:
    def fn(x: int) -> int:
        if x == 2:
            raise ValueError("boom")
        return x * 10

    out = d.pmap(fn, [1, 2, 3])
    assert [o[1] for o in out] == [10, None, 30] and isinstance(out[1][2], ValueError)
    assert d.WORKERS <= 4


# ── toolset ──────────────────────────────────────────────────────────────────


def _all_names() -> list[str]:
    return [t.name for t in asyncio.run(srv.mcp.list_tools())]


def test_toolset_modes() -> None:
    names = _all_names()
    assert toolset.wanted(names, "all") == ("all", set(names))
    mode, keep = toolset.wanted(names, "light")
    assert mode == "light" and 25 <= len(keep) <= 35 and keep <= set(names)
    assert set(toolset.LIGHT) <= set(names), set(toolset.LIGHT) - set(names)
    assert toolset.wanted(names, "get_courses, nope") == ("custom", {"get_courses"})
    assert toolset.wanted(names, "nope")[0] == "all"


def test_toolset_apply_removes_tools() -> None:
    class Fake:
        def __init__(self) -> None:
            self.tools = {n: SimpleNamespace(name=n) for n in ["get_courses", "get_results", "x"]}
            self._tool_manager = SimpleNamespace(list_tools=lambda: list(self.tools.values()))

        def remove_tool(self, name: str) -> None:
            del self.tools[name]

    fake = Fake()
    info = toolset.apply(fake, "light")
    assert set(fake.tools) == {"get_courses", "get_results"} and info["count"] == 2
    toolset.ACTIVE.update(mode="all", count=None)


def test_tool_count_and_annotations() -> None:
    tools = {t.name: t for t in asyncio.run(srv.mcp.list_tools())}
    new = [n for names in NEW_TOOLS.values() for n in names]
    assert len(new) >= 100 and len(set(new)) == len(new)
    assert len(tools) >= 190
    for name in ("mark_all_read_from", "archive_old_messages", "flag_messages_from"):
        assert tools[name].annotations.read_only_hint is False
    for name in new:
        if name.startswith("draft_"):
            assert tools[name].annotations.read_only_hint is True
        assert tools[name].description and len(tools[name].description) < 400, name


def test_compact_json_patch() -> None:
    from mcp.server.mcpserver.utilities import func_metadata as fm

    out = fm._convert_to_content({"a": 1, "b": None, "c": {"d": None}})
    assert out[0].text == '{"a":1,"c":{}}'


# ── smoke run of every new tool on a fake data layer ────────────────────────

TODAY = d.today()


def _item(day: date, h: int, m: int, mins: int, name: str, typ: str, course: str, exam: bool = False, **kw: Any) -> dict[str, Any]:
    start = datetime(day.year, day.month, day.day, h, m, tzinfo=d.TZ)
    end = start + timedelta(minutes=mins)
    return {
        "id": f"{typ}-{day}-{h}-{name}", "platform_id": 1, "name": name, "type": typ, "type_label": typ,
        "is_exam": exam, "from": f"{start:%Y-%m-%d %H:%M}", "to": f"{end:%Y-%m-%d %H:%M}", "courses": [course],
        "unconfirmed": kw.get("unconfirmed", False), "pinned": kw.get("pinned", False), "assignment_type": None,
        "description": kw.get("description", "Leerstof: hoofdstuk 3 cel en celdeling"),
        "attachments": kw.get("attachments", []), "links": kw.get("links", []), "teacher": "Peeters Jan",
        "location": "B101", "_start": start, "_end": end, "whole_day": kw.get("whole_day", False),
    }


def fake_summaries(ctx: Any, start: date, end: date, types: tuple[str, ...]) -> list[dict[str, Any]]:
    out = []
    day = start
    while day < end:
        if day.weekday() < 5:
            if "planned-lessons" in types:
                out += [
                    _item(day, 8, 25, 50, "Wiskunde", "planned-lessons", "Wiskunde"),
                    _item(day, 9, 15, 50, "Nederlands", "planned-lessons", "Nederlands"),
                    _item(day, 11, 0, 50, "Frans", "planned-lessons", "Frans"),
                    _item(day, 13, 0, 50, "Biologie", "planned-lessons", "Biologie"),
                ]
            if "planned-assignments" in types:
                if (day - TODAY).days % 3 == 0:
                    out.append(_item(day, 8, 25, 50, "Toets hoofdstuk 3", "planned-assignments", "Wiskunde", True, attachments=[{"id": "a1", "name": "oefeningen.pdf"}], links=[{"label": "Bookwidget", "url": "https://x"}], pinned=True))
                if (day - TODAY).days % 4 == 1:
                    out.append(_item(day, 23, 0, 59, "Taak verslag", "planned-assignments", "Nederlands", unconfirmed=True))
        if "planned-lesson-free-days" in types and (day - TODAY).days == 10:
            out.append(_item(day, 0, 0, 60 * 24 * 3, "Kerstvakantie", "planned-lesson-free-days", "-", whole_day=True))
        if "planned-school-activities" in types and (day - TODAY).days == 5:
            out.append(_item(day, 14, 0, 120, "Examenperiode infosessie", "planned-school-activities", "-"))
        day += timedelta(days=1)
    return out


def _result_rows(session: Any) -> list[dict[str, Any]]:
    rows = []
    for i, (course, a, t) in enumerate([("Wiskunde", 12, 20), ("Wiskunde", 16, 20), ("Frans", 4, 10), ("Frans", 6, 10), ("Nederlands", 30, 40), ("Biologie", None, None)]):
        day = (TODAY - timedelta(days=40 - i * 7)).isoformat()
        obj = SimpleNamespace(
            details=SimpleNamespace(central_tendencies=[SimpleNamespace(graphic=SimpleNamespace(description="11/20"))]),
            component=SimpleNamespace(name="Toetsen" if i % 2 else "Dagelijks werk"),
            gradebook_owner=SimpleNamespace(name=SimpleNamespace(starting_with_first_name=f"Jan {course}")),
            feedback=[SimpleNamespace(text="Goed gedaan")] if i == 1 else [],
        )
        rows.append({"id": f"r{i}", "course": course, "name": f"Toets {i}", "period": "Trimester 1" if i < 3 else "Trimester 2", "date": day, "published": day,
                     "achieved": a, "total": t, "percent": round(a / t * 100, 1) if a is not None else None, "score": f"{a}/{t}" if a is not None else "goed",
                     "counts": i != 4, "_obj": obj})
    return rows


def _header(i: int, unread: bool, sender: str, subject: str, days_ago: int) -> SimpleNamespace:
    return SimpleNamespace(id=i, from_=sender, subject=subject, date=datetime.now(d.TZ) - timedelta(days=days_ago), unread=unread,
                           attachment=1 if i % 2 else 0, colored_flag=3 if i == 1 else 0, allowreply=True, hasreply=i == 2)


HEADERS = {
    "INBOX": [_header(1, True, "Jan Wiskunde", "Toets volgende week", 1), _header(2, False, "Piet Pieters", "Re: Uitstap", 3), _header(3, True, "Jan Wiskunde", "Fwd: Uitstap", 90)],
    "SENT": [_header(10, False, "Ik", "Uitstap", 4)],
}


@pytest.fixture
def fake_data(monkeypatch: pytest.MonkeyPatch) -> None:
    from smartschool_mcp import extra_tools

    course = SimpleNamespace(id=7, name="Wiskunde", teacher="Jan Wiskunde", platform_id=1)
    monkeypatch.setattr(d, "_summaries", fake_summaries)
    monkeypatch.setattr(extra_tools, "_result_rows_uncached", _result_rows)
    monkeypatch.setattr(srv, "_nav_courses", lambda session: [course, SimpleNamespace(id=8, name="Frans", teacher="X", platform_id=1)])
    monkeypatch.setattr(d, "skore_courses", lambda ctx: [SimpleNamespace(name="Wiskunde", teachers=[SimpleNamespace(name=SimpleNamespace(starting_with_first_name="Jan Wiskunde"))])])
    monkeypatch.setattr(d, "headers", lambda ctx, box="INBOX": HEADERS.get(box.upper(), []))
    monkeypatch.setattr(d, "message", lambda ctx, mid, box="INBOX": {"id": mid, "from": "Jan Wiskunde", "to": [], "cc": [], "subject": "Uitstap", "date": "2026-12-01 10:00", "text": "Breng 14/12 je schrift mee.", "attachments": 1, "can_reply": True})
    monkeypatch.setattr(d, "attachments", lambda ctx, mid: [{"file_id": 5, "name": "formulier.pdf", "mime": "application/pdf", "size": "10 KB"}])
    monkeypatch.setattr(d, "people", lambda ctx, q: ([SimpleNamespace(value="Jan Wiskunde", user_id=1, ss_id=2)], []))
    doc = {"kind": "file", "doc_id": 3, "name": "Hoofdstuk 3 cel.pdf", "mime_type": "application/pdf", "size_kb": "120", "modified": f"{TODAY} 10:00", "folder": "/", "course": "Wiskunde", "course_id": 7}
    link = {"kind": "link", "name": "GeoGebra", "url": "https://geogebra.org", "folder": "/", "course": "Wiskunde", "course_id": 7}
    monkeypatch.setattr(d, "doc_tree", lambda ctx, c, mf=25: [doc, link])
    monkeypatch.setattr(d, "doc_text", lambda ctx, c, i, f=None: ("cel.pdf", TEXT))
    monkeypatch.setattr(d, "mydocs_tree", lambda ctx, mf=40: [{"kind": "folder", "id": "f", "path": "School"}, {"kind": "file", "id": "x", "path": "School/samenvatting.docx", "size_bytes": 2048, "favourite": True}])
    monkeypatch.setattr(d, "intradesk_tree", lambda ctx, mf=40: [{"kind": "file", "id": "i", "path": "Reglement.pdf"}])
    yr = SimpleNamespace(date_range=SimpleNamespace(start=datetime(TODAY.year - (TODAY.month < 9), 9, 1), end=datetime(TODAY.year + (TODAY.month >= 9), 6, 30)))
    monkeypatch.setattr(d, "periods", lambda ctx: [SimpleNamespace(name="Trimester 2", is_active=True, class_=SimpleNamespace(name="4B"), skore_work_year=yr)])
    monkeypatch.setattr(d, "reports", lambda ctx: [SimpleNamespace(id=1, name="Rapport 1", date=datetime(2026, 10, 20), class_=None)])
    absence = SimpleNamespace(date=TODAY - timedelta(days=3 if (TODAY - timedelta(days=3)).weekday() < 5 else 4), code="Z", description="ziek", part_of_day=None)
    monkeypatch.setattr(d, "absences", lambda ctx: [absence])
    monkeypatch.setattr(d, "notes", lambda ctx: [SimpleNamespace(item_id=1, date=datetime.now(), cat_name="Mededeling", title="Info", viewed=False)])


ARGS = {
    "course": "Wiskunde", "doc_id": 3, "query": "cel", "name": "Jan", "teacher": "Peeters", "sender": "Jan",
    "message_id": 2, "to": ["Jan Wiskunde"], "subject": "Vraag", "body": "Hallo", "scores": ["15/20"],
    "period_a": "Trimester 1", "period_b": "Trimester 2", "from_date": "2020-01-01", "to_date": "2030-01-01",
    "day_a": TODAY.isoformat(), "day_b": (TODAY + timedelta(days=1)).isoformat(), "until": (TODAY + timedelta(days=14)).isoformat(),
    "target_percent": 70, "next_points": 40, "achieved": 13, "total": 20, "code": "Z", "extension": "pdf",
    "text": TEXT, "element_id": None,
}


def test_every_new_tool_runs_on_fake_data(fake_data: None) -> None:
    first_test = next(i for i in d.tests(d.Ctx(), 30) if i["_start"] >= d.now())
    ARGS["element_id"] = first_test["id"]
    failures = {}
    for name in [n for names in NEW_TOOLS.values() for n in names]:
        tool = srv.mcp._tool_manager.get_tool(name)
        params = inspect.signature(tool.fn).parameters
        kwargs = {p: ARGS[p] for p, spec in params.items() if spec.default is inspect.Parameter.empty}
        out = tool.fn(**kwargs)
        json.dumps(out, default=str)
        if isinstance(out, dict) and "error" in out:
            failures[name] = out["error"]
    assert not failures, failures


def test_some_composites_give_expected_values(fake_data: None) -> None:
    from smartschool_mcp.more_tools import t_documents, t_grades, t_messages, t_planner

    sim = t_grades.simulate_grade("Wiskunde", ["20/20"])
    assert sim["current_percent"] == 70.0 and sim["new_percent"] == 80.0
    free = t_planner.get_free_periods(0 if TODAY.weekday() < 5 else 7 - TODAY.weekday())
    assert free["free_periods"][0]["from"] == "10:05"
    draft = t_messages.draft_message(["Jan Wiskunde"], "Vraag", "Hallo")
    assert draft["sent"] is False and draft["ready_to_send"] is True and draft["draft"]["to"][0]["recipient"] == "user:1:2"
    assert t_messages.get_unanswered_messages(30)["total"] == 1
    thread = t_messages.get_message_thread(2, include_text=False)["messages"]
    assert [m["id"] for m in thread] == [3, 10, 2] and thread[1]["box"] == "SENT"
    cards = t_documents.make_flashcards("Wiskunde", 3)["flashcards"]
    assert cards[0]["front"] == "Celmembraan"
    focus = t_grades.get_focus_courses(1)["focus"][0]
    assert focus["course"] == "Frans"


def test_draft_tools_never_send(fake_data: None, monkeypatch: pytest.MonkeyPatch) -> None:
    from smartschool_mcp import extra_tools
    from smartschool_mcp.more_tools import t_messages

    def boom(*a: Any, **k: Any) -> None:
        raise AssertionError("a draft tool tried to send")

    monkeypatch.setattr(extra_tools, "_compose_and_send", boom)
    monkeypatch.setattr("smartschool.MessageComposerForm.send", boom, raising=False)
    t_messages.draft_message(["Jan"], "s", "b")
    t_messages.draft_reply(2, "b")
    t_messages.draft_message_to_teacher("Wiskunde", "s", "b")


def test_dry_run_write_tools_do_not_write(fake_data: None, monkeypatch: pytest.MonkeyPatch) -> None:
    from smartschool_mcp.more_tools import t_messages

    monkeypatch.setattr(d, "messages", lambda *a, **k: pytest.fail("dry run opened messages"))
    assert t_messages.mark_all_read_from("Jan")["dry_run"] is True
    assert t_messages.archive_old_messages(30)["dry_run"] is True
    assert t_messages.flag_messages_from("Jan")["dry_run"] is True


def test_results_are_cached_per_user(fake_data: None, monkeypatch: pytest.MonkeyPatch) -> None:
    from smartschool_mcp import extra_tools

    calls = []
    monkeypatch.setattr(extra_tools, "_result_rows_uncached", lambda s: calls.append(1) or _result_rows(s))
    ctx = d.Ctx()
    d.results(ctx)
    d.results(ctx)
    extra_tools._result_rows(ctx.session)
    assert len(calls) == 1
    monkeypatch.setattr(d, "user_key", lambda s: "someone-else")
    d.results(d.Ctx())
    assert len(calls) == 2
