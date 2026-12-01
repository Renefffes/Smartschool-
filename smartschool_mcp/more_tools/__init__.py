"""Smartschool MCP v1.1 tools (registered on import).

Modules:
  logic        pure helpers (grade math, schedule gaps, text tools)
  data         cached, parallel Smartschool reads
  t_planner    day/week overviews and timetable analysis
  t_tasks      homework, tests, deadlines, study planning
  t_grades     grade analysis and simulations
  t_messages   message analysis, threads, drafts (never sent), bulk actions
  t_documents  document trees, study material from documents
  t_overview   absences/LVS, dashboards, cache and toolset info
"""

from smartschool_mcp.more_tools import (  # noqa: F401
    t_documents,
    t_grades,
    t_messages,
    t_overview,
    t_planner,
    t_tasks,
)
from smartschool_mcp.more_tools.base import NEW_TOOLS  # noqa: F401
