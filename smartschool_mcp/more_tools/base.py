"""Registration helpers shared by the v1.1 tool modules."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from mcp.types import ToolAnnotations

from smartschool_mcp.more_tools import logic
from smartschool_mcp.more_tools.data import Ctx
from smartschool_mcp.server import mcp

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
LOCAL = ToolAnnotations(readOnlyHint=True, openWorldHint=False)  # pure computation
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)
DANGER = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=True)

F = TypeVar("F", bound=Callable[..., Any])

# Names of the tools added in v1.1, by category (used by the README and tests).
NEW_TOOLS: dict[str, list[str]] = {}


def tool(category: str, annotations: ToolAnnotations = READ) -> Callable[[F], F]:
    def register(fn: F) -> F:
        NEW_TOOLS.setdefault(category, []).append(fn.__name__)
        # Unstructured: the result goes out once, as compact JSON text,
        # instead of twice (text + structuredContent).
        mcp.tool(annotations=annotations, structured_output=False)(fn)
        return fn

    return register


def run(what: str, body: Callable[[Ctx], Any]) -> dict[str, Any]:
    """Run *body* with this call's session; compact output, errors as data."""
    try:
        out = body(Ctx())
        return logic.compact(out) if isinstance(out, dict) else {"result": logic.compact(out)}
    except Exception as e:  # noqa: BLE001 - tools return errors, never raise
        return {"error": f"{what}: {e!s}"}


def pure(what: str, body: Callable[[], Any]) -> dict[str, Any]:
    """Like :func:`run` for tools that need no Smartschool session."""
    try:
        out = body()
        return logic.compact(out) if isinstance(out, dict) else {"result": logic.compact(out)}
    except Exception as e:  # noqa: BLE001
        return {"error": f"{what}: {e!s}"}
