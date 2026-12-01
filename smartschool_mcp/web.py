"""Public web routes: home page, logo/icons, health check and file links."""

from __future__ import annotations

import base64
import html
import os
from functools import lru_cache
from pathlib import Path

from mcp.types import Icon
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.routing import Route

STATIC_DIR = Path(__file__).parent / "static"
_ALLOWED_STATIC = {p.name for p in STATIC_DIR.glob("*")} if STATIC_DIR.exists() else set()


def public_url() -> str | None:
    url = os.environ.get("MCP_ISSUER_URL") or os.environ.get("MCP_PUBLIC_URL")
    if not url and os.environ.get("VERCEL_PROJECT_PRODUCTION_URL"):
        url = "https://" + os.environ["VERCEL_PROJECT_PRODUCTION_URL"]
    if not url and os.environ.get("RENDER_EXTERNAL_URL"):
        url = os.environ["RENDER_EXTERNAL_URL"]
    return url.rstrip("/") if url else None


@lru_cache(maxsize=1)
def icons() -> list[Icon]:
    """The Smartschool logo as MCP server icons (data URIs work everywhere)."""
    out: list[Icon] = []
    for size in (48, 128):
        path = STATIC_DIR / f"icon-{size}.png"
        if path.exists():
            data = base64.b64encode(path.read_bytes()).decode()
            out.append(
                Icon(src=f"data:image/png;base64,{data}", mime_type="image/png", sizes=[f"{size}x{size}"])
            )
    base = public_url()
    if base:
        out.append(Icon(src=f"{base}/static/icon-512.png", mime_type="image/png", sizes=["512x512"]))
    return out


_HOME = """<!DOCTYPE html><html lang="nl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Smartschool MCP</title><link rel="icon" href="/favicon.ico">
<style>body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;margin:0;
background:#fafafa;color:#1f2328}.w{max-width:640px;margin:48px auto;padding:0 20px}
.h{display:flex;gap:14px;align-items:center}.h img{width:64px;border-radius:16px}
code{background:#fff3ea;padding:3px 7px;border-radius:6px;word-break:break-all}
.c{background:#fff;border-radius:16px;padding:20px 22px;margin:18px 0;box-shadow:0 4px 18px rgba(0,0,0,.06)}
.ok{color:#15803d}.bad{color:#b91c1c}</style></head><body><div class="w">
<div class="h"><img src="/static/icon-128.png" alt=""><div><h1 style="margin:0">Smartschool MCP</h1>
<div style="color:#6b7280">Verbind Claude, ChatGPT en andere AI-apps met Smartschool</div></div></div>
<div class="c"><b>Server-URL voor je AI-app</b><p><code>{mcp_url}</code></p>
<p>Voeg deze URL toe als <i>custom connector / integration</i>. Je krijgt dan een inlogscherm;
daarna blijft de verbinding maanden werken.</p></div>
<div class="c"><b>Status</b><p>{status}</p><p>Versie {version} · {tools} tools</p></div>
<p style="color:#6b7280;font-size:.85rem">Onofficiële tool, niet verbonden aan Smartschool.</p>
</div></body></html>"""


async def home(request: Request) -> Response:
    from smartschool_mcp import __version__
    from smartschool_mcp.server import mcp

    base = public_url() or str(request.base_url).rstrip("/")
    secret_ok = bool(os.environ.get("MCP_SECRET_KEY"))
    status = (
        '<span class="ok">✔ Klaar voor gebruik</span>'
        if secret_ok
        else '<span class="bad">✘ MCP_SECRET_KEY ontbreekt: stel hem in bij Vercel → Settings → '
        "Environment Variables en redeploy.</span>"
    )
    try:
        tool_count = len(await mcp.list_tools())
    except Exception:
        tool_count = 0
    page = (
        _HOME.replace("{mcp_url}", html.escape(base + "/mcp"))
        .replace("{status}", status)
        .replace("{version}", __version__)
        .replace("{tools}", str(tool_count))
    )
    return HTMLResponse(page)


async def static(request: Request) -> Response:
    name = request.path_params["name"]
    if name not in _ALLOWED_STATIC:
        return Response(status_code=404)
    return FileResponse(STATIC_DIR / name, headers={"Cache-Control": "public, max-age=604800"})


async def favicon(request: Request) -> Response:
    return FileResponse(STATIC_DIR / "favicon.ico", headers={"Cache-Control": "public, max-age=604800"})


async def health(request: Request) -> Response:
    from smartschool_mcp import __version__

    return JSONResponse({"ok": True, "version": __version__, "secret_key": bool(os.environ.get("MCP_SECRET_KEY"))})


async def file_link(request: Request) -> Response:
    """Stream a file again from Smartschool using a sealed one-hour link."""
    import anyio

    from smartschool_mcp import files, sources
    from smartschool_mcp.auth import creds_from_dict, simple_page
    from smartschool_mcp.server import _env_session, _ensure_live_session, _app_session

    data = files.open_link_token(request.path_params["token"])
    if not data:
        return simple_page("Link verlopen", "Deze downloadlink is verlopen of ongeldig. Vraag je AI om het bestand opnieuw te downloaden.", 410)

    creds = creds_from_dict(data.get("creds"))

    def work() -> tuple[str, str | None, bytes]:
        session = _app_session(creds) if creds else _env_session()
        _ensure_live_session(session)
        return sources.fetch(session, data["src"])

    try:
        name, mime, content = await anyio.to_thread.run_sync(work)
    except Exception as exc:
        return simple_page("Download mislukt", f"Smartschool gaf een fout: {exc}", 502)
    mime = files.guess_mime(name, mime)
    inline = mime.startswith("image/") or mime in ("application/pdf", "text/plain")
    safe = name.replace('"', "")
    from urllib.parse import quote

    disp = f"{'inline' if inline else 'attachment'}; filename=\"{safe.encode('ascii', 'ignore').decode() or 'bestand'}\"; filename*=UTF-8''{quote(name)}"
    return Response(content, media_type=mime, headers={"Content-Disposition": disp, "Cache-Control": "private, no-store"})


def routes() -> list[Route]:
    return [
        Route("/", home, methods=["GET"]),
        Route("/health", health, methods=["GET"]),
        Route("/favicon.ico", favicon, methods=["GET"]),
        Route("/icon.png", lambda r: FileResponse(STATIC_DIR / "icon-512.png"), methods=["GET"]),
        Route("/static/{name}", static, methods=["GET"]),
        Route("/files/{token}", file_link, methods=["GET"]),
        Route("/files/{token}/{filename}", file_link, methods=["GET"]),
    ]
