"""``MCP_TOOLSET``: expose every tool or a light set of the most-used ones.

Since v1.2 the server only has a small core set (34 tools).
``MCP_TOOLSET=light`` trims it further to 15; ``MCP_TOOLSET=all`` (default)
keeps all of them. A comma-separated list of
tool names is accepted as well, for a hand-picked set.
"""

from __future__ import annotations

import logging
import os
from typing import Any

_logger = logging.getLogger(__name__)

LIGHT: tuple[str, ...] = (
    "get_courses",
    "get_results",
    "get_schedule",
    "get_week_schedule",
    "get_planned_elements",
    "get_upcoming_tests",
    "get_homework",
    "get_exam_schedule",
    "get_messages",
    "get_message",
    "send_message",
    "reply_to_message",
    "get_course_documents",
    "search_documents",
    "read_course_document",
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
