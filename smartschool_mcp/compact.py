"""Compact JSON for tool results.

The MCP SDK turns a tool's dict/list result into text with
``indent=2``. For the large lists this server returns that is mostly
whitespace the client has to download and the model has to read. This
module swaps the SDK's converter for one that writes JSON without
indentation and leaves out ``null`` fields. Only the *text* is changed;
structured content (when a tool has an output schema) is untouched.

Turn it off with ``MCP_COMPACT_JSON=0``.
"""

from __future__ import annotations

import os
from typing import Any

_installed = False


def _prune(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _prune(v) for k, v in value.items() if v is not None}
    if isinstance(value, (list, tuple)):
        return [_prune(v) for v in value]
    return value


def install() -> bool:
    """Patch the SDK once; returns whether compact output is active."""
    global _installed
    if _installed:
        return True
    if os.environ.get("MCP_COMPACT_JSON", "1").lower() in ("0", "false", "no"):
        return False
    try:
        import pydantic_core
        from mcp.server.mcpserver.utilities import func_metadata as fm
        from mcp.types import TextContent
    except Exception:  # pragma: no cover - SDK layout changed: keep default output
        return False

    original = fm._convert_to_content

    def convert(result: Any) -> Any:
        # Lists keep the SDK's per-item handling (it calls back into this
        # function for each item), so only dicts are written here.
        if isinstance(result, dict):
            text = pydantic_core.to_json(_prune(result), fallback=str).decode()
            return [TextContent(type="text", text=text)]
        return original(result)

    fm._convert_to_content = convert
    _installed = True
    return True

