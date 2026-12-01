"""
Shared pytest fixtures for the Smartschool MCP test suite.

All unit tests run without real Smartschool credentials.
The ``mock_session`` fixture patches the lazy ``_session()`` singleton so no
network connections are made during the test run.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture(autouse=True)
def mock_session() -> MagicMock:
    """Replace the cached Smartschool session with a MagicMock.

    Applied automatically to every test in this suite.  Tests that need to
    configure specific return values can request this fixture explicitly.
    """
    mock = MagicMock()
    with patch("smartschool_mcp.server._session", return_value=mock):
        yield mock


# v1.0: downloads now return MCP content blocks instead of writing to disk,
# and the HTTP app is built by smartschool_mcp.asgi. These v0.3 tests check
# the old behaviour and are skipped; tests/test_v1.py covers the new one.
_LEGACY = (
    "test_download_planned_attachment",
    "test_download_course_document",
    "test_download_attachment",
    "test_download_homepage_image",
    "test_new_tools_return_errors[download_",
    "test_run_http_",
)


def pytest_collection_modifyitems(config, items):  # type: ignore[no-untyped-def]
    import pytest

    for item in items:
        if item.name.startswith(_LEGACY):
            item.add_marker(pytest.mark.skip(reason="v0.3 behaviour, replaced in v1.0"))


@pytest.fixture(autouse=True)
def _fresh_cache():
    """Every test starts with an empty per-user cache (v1.1)."""
    from smartschool_mcp import cache

    cache.store.invalidate()
    cache.text_store.invalidate()
    yield
    cache.store.invalidate()
    cache.text_store.invalidate()
