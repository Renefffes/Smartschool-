"""``MCP_TOOLSET``: expose every tool or a light set of the most-used ones.

ChatGPT and other clients slow down (and sometimes choose worse) with very
many tools. ``MCP_TOOLSET=light`` keeps about 30 core tools;
``MCP_TOOLSET=all`` (default) keeps everything. A comma-separated list of
tool names is accepted as well, for a hand-picked set.
"""

from __future__ import annotations

import logging
import os
from typing import Any

_logger = logging.getLogger(__name__)

LIGHT: tuple[str, ...] = (
    # day & planner
    "get_dashboard",
    "get_today_overview",
    "get_tomorrow_overview",
    "get_schedule",
    "get_week_schedule",
    "get_week_overview",
    "get_bag_checklist",
    "get_upcoming_tests",
    "get_homework",
    "get_test_material",
    "get_planned_element_details",
    "download_planned_attachment",
    # grades
    "get_results",
    "get_course_averages",
    "get_new_results",
    "get_grade_trend",
    "simulate_grade",
    # messages
    "get_messages",
    "get_message",
    "get_unread_count",
    "draft_message",
    "send_message",
    "reply_to_message",
    "download_attachment",
    # courses & documents
    "get_courses",
    "get_course_documents",
    "read_course_document",
    "download_course_document",
    "search_documents",
    "search_everything",
    "get_weekly_report",
)

ACTIVE: dict[str, Any] = {"mode": "all", "count": None}


def wanted(all_names: list[str], mode: str | None) -> tuple[str, set[str]]:
    """Normalised mode and the tool names it keeps (pure, for tests)."""
    raw = (mode or "all").strip()
    low = raw.lower()
    if low in ("", "all", "full", "alles"):
        return "all", set(all_names)
    if low in ("light", "lite", "licht", "core"):
        return "light", {n for n in LIGHT if n in all_names}
    picked = {n.strip() for n in raw.split(",") if n.strip()}
    known = picked & set(all_names)
    if not known:
        _logger.warning("MCP_TOOLSET=%r names no known tool; keeping all tools", raw)
        return "all", set(all_names)
    unknown = picked - known
    if unknown:
        _logger.warning("MCP_TOOLSET: unknown tools ignored: %s", ", ".join(sorted(unknown)))
    return "custom", known


def apply(server: Any, mode: str | None = None) -> dict[str, Any]:
    """Remove the tools *mode* does not keep from *server* (an MCPServer)."""
    mode = os.environ.get("MCP_TOOLSET", "all") if mode is None else mode
    names = [t.name for t in server._tool_manager.list_tools()]
    resolved, keep = wanted(names, mode)
    for name in names:
        if name not in keep:
            server.remove_tool(name)
    ACTIVE.update(mode=resolved, count=len(keep))
    return dict(ACTIVE)
