"""Build the HTTP (Streamable HTTP) app, used by app.py (Vercel, Render, Docker) and the CLI."""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import urlparse

from smartschool_mcp.server import mcp
from smartschool_mcp.web import public_url
from smartschool_mcp.web import routes as web_routes

_built: Any = None


def universal_from_env() -> bool:
    """OAuth (multi-user) mode for app.py / uvicorn.

    ``MCP_UNIVERSAL=1/0`` decides when set. Otherwise it is on when
    ``MCP_ISSUER_URL`` is set (any host: Northflank, Docker, a VPS, ...) and on
    Vercel and Render, which are detected by their own variables.
    """
    flag = os.environ.get("MCP_UNIVERSAL", "").strip().lower()
    if flag in ("1", "true", "yes"):
        return True
    if flag in ("0", "false", "no"):
        return False
    return bool(
        os.environ.get("MCP_ISSUER_URL") or os.environ.get("VERCEL") or os.environ.get("RENDER")
    )


def build_app(
    *, universal: bool | None = None, issuer_url: str | None = None, host: str = "0.0.0.0"
) -> Any:
    """The ASGI app. Universal (OAuth, multi-user) mode: see :func:`universal_from_env`."""
    from starlette.middleware.cors import CORSMiddleware

    global _built
    if _built is not None:
        return _built

    if universal is None:
        universal = universal_from_env()
    issuer_url = (issuer_url or public_url() or "").rstrip("/") or None

    transport_security = None
    if universal:
        if not issuer_url:
            raise SystemExit(
                "Universal mode needs MCP_ISSUER_URL (the public https URL of this server)."
            )
        from mcp.server.auth.provider import ProviderTokenVerifier
        from mcp.server.auth.settings import (
            AuthSettings,
            ClientRegistrationOptions,
            RevocationOptions,
        )
        from mcp.server.transport_security import TransportSecuritySettings
        from pydantic import AnyHttpUrl

        from smartschool_mcp.auth import SmartschoolOAuthProvider, login_routes

        provider = SmartschoolOAuthProvider(issuer_url=issuer_url)
        mcp._auth_server_provider = provider
        mcp._token_verifier = ProviderTokenVerifier(provider)  # type: ignore[arg-type]
        mcp.settings.auth = AuthSettings(
            issuer_url=AnyHttpUrl(issuer_url),
            resource_server_url=AnyHttpUrl(issuer_url + "/mcp"),
            client_registration_options=ClientRegistrationOptions(enabled=True),
            revocation_options=RevocationOptions(enabled=True),
        )
        mcp._custom_starlette_routes.extend(login_routes(provider))

        hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*", urlparse(issuer_url).netloc]
        for extra in (
            os.environ.get("VERCEL_URL"),
            os.environ.get("VERCEL_BRANCH_URL"),
            os.environ.get("RENDER_EXTERNAL_HOSTNAME"),
        ):
            if extra:
                hosts.append(extra)
        hosts += [h.strip() for h in os.environ.get("MCP_ALLOWED_HOSTS", "").split(",") if h.strip()]
        transport_security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True, allowed_hosts=hosts
        )

    mcp._custom_starlette_routes.extend(web_routes())

    app: Any = mcp.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=transport_security,
        host=host,
    )

    app = _LazySessionManager(app, mcp.session_manager)

    if not universal and os.environ.get("MCP_API_KEY"):
        from smartschool_mcp.__main__ import _BearerAuthMiddleware

        app = _BearerAuthMiddleware(app, os.environ["MCP_API_KEY"])

    # gzip: tool lists and results are large JSON; text compresses ~5-10x.
    # Starlette never compresses text/event-stream, and bodies under 1 KB
    # are left alone.
    if os.environ.get("MCP_GZIP", "1").lower() not in ("0", "false", "no"):
        from starlette.middleware.gzip import GZipMiddleware

        app = GZipMiddleware(app, minimum_size=1024)

    app = CORSMiddleware(
        app,
        allow_origins=["*"],
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=["Mcp-Session-Id", "WWW-Authenticate"],
    )
    _built = app
    return app


class _LazySessionManager:
    """Start the MCP session manager per request when no ASGI lifespan ran.

    Serverless runtimes do not always send ASGI ``lifespan`` events; without
    them the SDK's session manager never starts ("Task group is not
    initialized"). When the lifespan did run, this is a no-op.
    """

    def __init__(self, app: Any, manager: Any) -> None:
        self.app = app
        self.manager = manager
        self._active = 0

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        import anyio

        m = self.manager
        if scope.get("type") != "http" or (m._task_group is not None and not self._active):
            await self.app(scope, receive, send)
            return
        if m._task_group is not None:  # another lazily-started request is running
            self._active += 1
            try:
                await self.app(scope, receive, send)
            finally:
                self._active -= 1
            return
        async with m.app.lifespan(m.app) as state, anyio.create_task_group() as tg:
            m._task_group, m._lifespan_state = tg, state
            self._active += 1
            try:
                await self.app(scope, receive, send)
            finally:
                self._active -= 1
                if not self._active:
                    m._task_group = None
                    m._lifespan_state = None
