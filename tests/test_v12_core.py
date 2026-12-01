"""v1.2: a small core toolset for tiny servers (Render free, Northflank sandbox)."""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

import smartschool_mcp.server as srv
from smartschool_mcp import cache, core_tools, descriptions

CORE = {
    # courses, results
    "get_courses", "get_results", "get_periods", "get_reports",
    # planner, tests, exams
    "get_schedule", "get_week_schedule", "get_future_tasks", "get_planned_elements",
    "get_planned_element_details", "download_planned_attachment", "get_upcoming_tests",
    "get_homework", "get_exam_schedule",
    # messages
    "get_messages", "get_message", "get_unread_count", "get_attachments",
    "download_attachment", "mark_messages_read", "send_message", "reply_to_message",
    # documents
    "get_course_documents", "search_documents", "read_course_document",
    "download_course_document", "get_learning_paths", "get_learning_path",
    # school, LVS, children
    "get_homepage_blocks", "download_homepage_image", "get_student_support_links",
    "get_student_notes", "get_student_absences", "get_children", "switch_child",
}


def _tools():
    return asyncio.run(srv.mcp.list_tools())


def test_only_the_core_tools_are_registered():
    names = {t.name for t in _tools()}
    assert names == CORE
    assert 25 <= len(names) <= 35


def test_composite_tool_packages_are_gone():
    assert "smartschool_mcp.more_tools" not in sys.modules
    assert "smartschool_mcp.extra_tools" not in sys.modules
    with pytest.raises(ImportError):
        importlib.import_module("smartschool_mcp.more_tools")


def test_every_tool_has_a_short_description():
    assert set(descriptions.SHORT) == CORE
    for tool in _tools():
        assert tool.description == descriptions.SHORT[tool.name]
        assert len(tool.description) <= 200, tool.name


def test_tools_list_payload_is_small():
    payload = [t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in _tools()]
    assert len(json.dumps(payload, separators=(",", ":"))) < 25_000


def test_manifest_lists_the_core_tools():
    from pathlib import Path

    manifest = json.loads((Path(__file__).parents[1] / "manifest.json").read_text(encoding="utf-8"))
    assert {t["name"] for t in manifest["tools"]} == CORE


def test_small_defaults(monkeypatch):
    monkeypatch.delenv("MCP_CACHE_MAX_ENTRIES", raising=False)
    monkeypatch.delenv("MCP_WORKERS", raising=False)
    fresh = importlib.reload(cache)
    try:
        assert fresh.MAX_ENTRIES == 100
        assert fresh.WORKERS == 2
        assert fresh.store.maxsize == 100
    finally:
        importlib.reload(cache)


def test_cache_stays_bounded():
    store = cache.TTLStore(ttl=60, maxsize=5)
    for i in range(20):
        store.set(("u", i), i)
    assert len(store._data) <= 5


def test_pmap_keeps_order_and_reports_errors():
    def fn(x):
        if x == 2:
            raise ValueError("boom")
        return x * 10

    out = cache.pmap(fn, [1, 2, 3])
    assert [o[0] for o in out] == [1, 2, 3]
    assert out[0][1] == 10 and out[2][1] == 30
    assert isinstance(out[1][2], ValueError)


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, False),
        ({"MCP_ISSUER_URL": "https://x.code.run"}, True),
        ({"RENDER": "true"}, True),
        ({"VERCEL": "1"}, True),
        ({"MCP_UNIVERSAL": "1"}, True),
        ({"MCP_ISSUER_URL": "https://x.code.run", "MCP_UNIVERSAL": "0"}, False),
    ],
)
def test_universal_mode_from_env(monkeypatch, env, expected):
    from smartschool_mcp import asgi

    for key in ("MCP_ISSUER_URL", "RENDER", "VERCEL", "MCP_UNIVERSAL"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert asgi.universal_from_env() is expected


def _item(name, day, is_exam=True, type_="planned-assignments", courses=("Wiskunde",)):
    start = datetime(2026, 12, 1, 8, 25) + timedelta(days=day)
    return {
        "id": f"id-{name}-{day}", "name": name, "type": type_, "is_exam": is_exam,
        "courses": list(courses), "_start": start, "_end": start + timedelta(minutes=50),
        "whole_day": False, "description": "hoofdstuk 3",
    }


def test_exam_schedule_groups_tests_per_day(monkeypatch):
    items = [
        _item("Examenperiode", 3, is_exam=False, type_="planned-school-activities"),
        _item("Examen wiskunde", 4),
        _item("Examen wiskunde", 4),  # duplicate (lesson + assignment)
        _item("Toets Frans", 5, courses=("Frans",)),
        _item("Huiswerk", 5, is_exam=False),
    ]
    monkeypatch.setattr(core_tools, "_session", lambda: object())
    monkeypatch.setattr(core_tools, "_planner_items", lambda *a, **k: items)
    out = core_tools.get_exam_schedule(30)
    assert out["exam_periods"][0]["name"] == "Examenperiode"
    assert out["total_tests"] == 2
    assert list(out["per_day"]) == ["2026-12-05", "2026-12-06"]


def test_exam_schedule_reports_errors(monkeypatch):
    monkeypatch.setattr(core_tools, "_session", lambda: (_ for _ in ()).throw(RuntimeError("down")))
    assert "error" in core_tools.get_exam_schedule()


def test_search_documents_scans_courses(monkeypatch):
    courses = [SimpleNamespace(id=1, name="Wiskunde"), SimpleNamespace(id=2, name="Frans")]
    docs = {
        1: [{"name": "Oefeningen breuken.pdf", "course": "Wiskunde"}],
        2: [{"name": "Vocabulaire.docx", "course": "Frans"}],
    }
    monkeypatch.setattr(core_tools, "_session", lambda: SimpleNamespace(authenticated_user=None))
    monkeypatch.setattr(core_tools, "_nav_courses", lambda s: courses)
    monkeypatch.setattr(core_tools, "_walk_documents", lambda s, c: iter(docs[c.id]))
    out = core_tools.search_documents("breuken")
    assert out["total"] == 1
    assert out["results"][0]["course"] == "Wiskunde"
