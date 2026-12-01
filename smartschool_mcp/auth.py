"""Stateless OAuth 2.1 provider for Smartschool MCP universal mode.

Every OAuth artefact (registered client, pending login, authorization code,
access token, refresh token) is a sealed token (see ``crypto.py``). The
server keeps **no** state, so it works on serverless hosts (Vercel free
tier) and survives restarts: no more reconnecting every day.

Lifetimes (override with env vars):
  ACCESS_TOKEN_TTL_DAYS   default 30
  REFRESH_TOKEN_TTL_DAYS  default 365
The MCP client silently refreshes, so in practice you log in once. You only
have to log in again when you change your Smartschool password or when the
server's MCP_SECRET_KEY changes.
"""

from __future__ import annotations

import html
import logging
import os
import re
import secrets
import time
from typing import Any
from urllib.parse import urlparse

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from smartschool import AppCredentials
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Route

from smartschool_mcp import crypto
from smartschool_mcp.guard import (
    MEMORY_MAX_FAILURES,
    memory_failures,
    memory_lockout_active,
    memory_last_step,
    memory_lockout_message,
    memory_same_password_message,
    memory_verification_message,
)
from smartschool_mcp.settings import SettingsError, verification_answer

_logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Hostname validation
# ---------------------------------------------------------------------------

_HOSTNAME_RE = re.compile(
    r"^(?:[a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,}$"
)


def _parse_csv_env(name: str) -> set[str]:
    return {
        entry.strip().lower()
        for entry in os.environ.get(name, "").split(",")
        if entry.strip()
    }


_ALLOWED_HOSTS = _parse_csv_env("SMARTSCHOOL_ALLOWED_HOSTS")
_ALLOWED_SUFFIXES = _parse_csv_env("SMARTSCHOOL_ALLOWED_SUFFIXES") or {
    ".smartschool.be"
}


def _registered_domain(host: str) -> str:
    parts = host.lower().split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 else host.lower()


def _matches_suffix(host: str, suffix: str) -> bool:
    normalized = suffix.lower().strip()
    if not normalized:
        return False
    if normalized.startswith("."):
        return host == normalized[1:] or host.endswith(normalized)
    return host == normalized or host.endswith(f".{normalized}")


def _is_trusted_school_host(host: str) -> bool:
    lower_host = host.lower()
    if _ALLOWED_HOSTS and (
        lower_host in _ALLOWED_HOSTS or _registered_domain(lower_host) in _ALLOWED_HOSTS
    ):
        return True
    return any(_matches_suffix(lower_host, suffix) for suffix in _ALLOWED_SUFFIXES)


def _validate_school_url(raw: str) -> str | None:
    """Bare ``hostname`` of a trusted school, or ``None``.

    ``mijnschool`` becomes ``mijnschool.smartschool.be``.
    """
    text = re.sub(r"\s+", "", raw or "").lower()
    if text and "." not in text and "/" not in text and ":" not in text:
        text += ".smartschool.be"
    candidate = text if "://" in text else f"https://{text}"
    try:
        parsed = urlparse(candidate)
        host = parsed.hostname or ""
        port = parsed.port
    except Exception:
        return None
    if not host or not _HOSTNAME_RE.match(host) or not _is_trusted_school_host(host):
        return None
    return f"{host}:{port}" if port else host


# ---------------------------------------------------------------------------
# Credentials inside tokens
# ---------------------------------------------------------------------------


def creds_to_dict(creds: AppCredentials) -> dict[str, str]:
    return {
        "u": creds.username,
        "p": creds.password,
        "h": creds.main_url,
        "m": creds.mfa or "",
    }


def creds_from_dict(data: dict[str, Any] | None) -> AppCredentials | None:
    if not data:
        return None
    try:
        return AppCredentials(
            username=data["u"], password=data["p"], main_url=data["h"], mfa=data.get("m", "")
        )
    except Exception:
        return None


class SmartschoolAuthCode(AuthorizationCode):
    creds: dict[str, str]


class SmartschoolAccessToken(AccessToken):
    creds: dict[str, str]


class SmartschoolRefreshToken(RefreshToken):
    creds: dict[str, str]


def _days_env(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, default)))
    except ValueError:
        return default


_AUTH_CODE_TTL = 600
_PENDING_AUTH_TTL = 20 * 60
_ACCESS_TOKEN_TTL = _days_env("ACCESS_TOKEN_TTL_DAYS", 30) * 86400
_REFRESH_TOKEN_TTL = _days_env("REFRESH_TOKEN_TTL_DAYS", 365) * 86400


# ---------------------------------------------------------------------------
# OAuth provider (stateless)
# ---------------------------------------------------------------------------


class SmartschoolOAuthProvider(
    OAuthAuthorizationServerProvider[
        SmartschoolAuthCode, SmartschoolRefreshToken, SmartschoolAccessToken
    ]
):
    def __init__(self, issuer_url: str) -> None:
        self.issuer_url = str(issuer_url).rstrip("/")

    # -- Clients: the client_id itself carries the registration -------------

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        data = crypto.unseal("client", client_id)
        if data is None:
            return None
        data.pop("_expires_at", None)
        try:
            return OAuthClientInformationFull(client_id=client_id, **data)
        except Exception:
            return None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        data = client_info.model_dump(mode="json", exclude={"client_id"}, exclude_none=True)
        # The SDK returns this same object to the client, so the stateless id
        # is what the client stores.
        client_info.client_id = crypto.seal("client", data)

    # -- Authorization ------------------------------------------------------

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        pending = crypto.seal(
            "pending",
            {"params": params.model_dump(mode="json"), "client_id": client.client_id},
            _PENDING_AUTH_TTL,
        )
        return f"{self.issuer_url}/smartschool-login?pending={pending}"

    def open_pending(self, pending: str) -> tuple[AuthorizationParams, str] | None:
        data = crypto.unseal("pending", pending)
        if not data:
            return None
        try:
            return AuthorizationParams(**data["params"]), str(data["client_id"])
        except Exception:
            return None

    def issue_code(
        self, params: AuthorizationParams, client_id: str, creds: AppCredentials
    ) -> str:
        return crypto.seal(
            "code",
            {
                "client_id": client_id,
                "scopes": params.scopes or [],
                "code_challenge": params.code_challenge,
                "redirect_uri": str(params.redirect_uri),
                "explicit": params.redirect_uri_provided_explicitly,
                "resource": params.resource,
                "nonce": secrets.token_hex(8),
                "creds": creds_to_dict(creds),
            },
            _AUTH_CODE_TTL,
        )

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> SmartschoolAuthCode | None:
        data = crypto.unseal("code", authorization_code)
        if not data or data.get("client_id") != client.client_id:
            return None
        return SmartschoolAuthCode(
            code=authorization_code,
            scopes=data.get("scopes") or [],
            expires_at=float(data.get("_expires_at") or time.time()),
            client_id=data["client_id"],
            code_challenge=data["code_challenge"],
            redirect_uri=data["redirect_uri"],
            redirect_uri_provided_explicitly=bool(data.get("explicit")),
            resource=data.get("resource"),
            creds=data["creds"],
        )

    def _issue_tokens(
        self, client_id: str, scopes: list[str], creds: dict[str, str], resource: Any
    ) -> OAuthToken:
        body = {"client_id": client_id, "scopes": scopes, "creds": creds, "resource": resource}
        access = crypto.seal("access", body, _ACCESS_TOKEN_TTL)
        refresh = crypto.seal("refresh", body, _REFRESH_TOKEN_TTL)
        return OAuthToken(
            access_token=access,
            token_type="Bearer",
            expires_in=_ACCESS_TOKEN_TTL,
            scope=" ".join(scopes) if scopes else None,
            refresh_token=refresh,
        )

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: SmartschoolAuthCode
    ) -> OAuthToken:
        if authorization_code.client_id != client.client_id:
            raise ValueError("Invalid authorization code")
        return self._issue_tokens(
            client.client_id or "",
            authorization_code.scopes,
            authorization_code.creds,
            authorization_code.resource,
        )

    # -- Access tokens ------------------------------------------------------

    async def load_access_token(self, token: str) -> SmartschoolAccessToken | None:
        data = crypto.unseal("access", token)
        if not data:
            return None
        return SmartschoolAccessToken(
            token=token,
            client_id=data.get("client_id", ""),
            scopes=data.get("scopes") or [],
            expires_at=data.get("_expires_at"),
            resource=data.get("resource"),
            creds=data["creds"],
        )

    # -- Refresh tokens -----------------------------------------------------

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> SmartschoolRefreshToken | None:
        data = crypto.unseal("refresh", refresh_token)
        if not data or data.get("client_id") != client.client_id:
            return None
        return SmartschoolRefreshToken(
            token=refresh_token,
            client_id=data["client_id"],
            scopes=data.get("scopes") or [],
            expires_at=data.get("_expires_at"),
            resource=data.get("resource"),
            creds=data["creds"],
        )

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: SmartschoolRefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        return self._issue_tokens(
            client.client_id or "",
            scopes or refresh_token.scopes,
            refresh_token.creds,
            refresh_token.resource,
        )

    async def revoke_token(
        self, token: SmartschoolAccessToken | SmartschoolRefreshToken
    ) -> None:
        # Stateless tokens cannot be revoked one by one; rotate MCP_SECRET_KEY
        # to sign everybody out.
        return None


def get_credentials_from_token(access_token: Any) -> AppCredentials | None:
    """Credentials carried by the current request's access token."""
    return creds_from_dict(getattr(access_token, "creds", None))


# ---------------------------------------------------------------------------
# Login page
# ---------------------------------------------------------------------------

_LOGIN_FORM_HTML = """\
<!DOCTYPE html>
<html lang="nl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Inloggen · Smartschool MCP</title>
<link rel="icon" href="/favicon.ico">
<link rel="apple-touch-icon" href="/static/icon-192.png">
<style>
  :root { --o1:#ff7a10; --o2:#ee0a00; --ink:#1f2328; --mut:#6b7280; --line:#e5e7eb; }
  *,*::before,*::after { box-sizing:border-box; }
  html,body { height:100%; }
  body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Inter,sans-serif;
    color:var(--ink); background:radial-gradient(1200px 600px at 10% -10%,#ffe3cc 0,transparent 60%),
    radial-gradient(900px 500px at 110% 110%,#ffd6d1 0,transparent 55%),#fafafa;
    display:flex; align-items:center; justify-content:center; padding:24px; }
  .card { width:100%; max-width:420px; background:#fff; border-radius:20px; padding:32px 28px 24px;
    box-shadow:0 20px 50px -20px rgba(238,10,0,.25),0 2px 8px rgba(0,0,0,.06); }
  .brand { display:flex; align-items:center; gap:12px; margin-bottom:20px; }
  .brand img { width:48px; height:48px; border-radius:12px; }
  .brand b { font-size:1.15rem; letter-spacing:.2px; } .brand span { display:block; color:var(--mut); font-size:.85rem; }
  h1 { font-size:1.35rem; margin:0 0 6px; } p.sub { margin:0 0 22px; color:var(--mut); font-size:.92rem; line-height:1.4; }
  label { display:block; font-weight:600; font-size:.84rem; margin:0 0 6px; }
  .field { position:relative; margin-bottom:16px; }
  input { width:100%; padding:12px 14px; border:1.5px solid var(--line); border-radius:12px; font-size:1rem;
    background:#fff; transition:border-color .15s, box-shadow .15s; }
  input:focus { outline:none; border-color:var(--o1); box-shadow:0 0 0 4px rgba(255,122,16,.15); }
  .suffix { position:absolute; right:14px; top:37px; color:var(--mut); font-size:.9rem; pointer-events:none; }
  .eye { position:absolute; right:8px; top:31px; border:0; background:none; cursor:pointer; padding:6px 8px;
    color:var(--mut); font-size:.85rem; border-radius:8px; } .eye:hover { background:#f3f4f6; }
  .hint { color:var(--mut); font-size:.78rem; margin-top:6px; }
  button.go { width:100%; padding:13px; border:0; border-radius:12px; color:#fff; font-weight:700; font-size:1rem;
    background:linear-gradient(135deg,var(--o1),var(--o2)); cursor:pointer; display:flex; gap:10px;
    align-items:center; justify-content:center; transition:transform .05s, filter .15s; }
  button.go:hover { filter:brightness(1.05); } button.go:active { transform:translateY(1px); }
  button.go[disabled] { filter:grayscale(.3) brightness(.95); cursor:wait; }
  .spin { width:18px; height:18px; border:2.5px solid rgba(255,255,255,.5); border-top-color:#fff; border-radius:50%;
    animation:r .8s linear infinite; display:none; } button.go[disabled] .spin { display:inline-block; }
  @keyframes r { to { transform:rotate(360deg); } }
  .error { background:#fef2f2; border:1px solid #fecaca; color:#991b1b; border-radius:12px; padding:12px 14px;
    margin-bottom:16px; font-size:.9rem; }
  .row { display:flex; align-items:center; gap:8px; margin:-4px 0 18px; font-size:.88rem; color:var(--mut); }
  .row input { width:auto; }
  .foot { margin-top:18px; font-size:.76rem; color:var(--mut); line-height:1.45; text-align:center; }
  .lock { display:inline-flex; gap:6px; align-items:center; }
</style>
</head>
<body>
<main class="card">
  <div class="brand"><img src="/static/icon-128.png" alt="Smartschool">
    <div><b>Smartschool MCP</b><span>Verbind je AI met Smartschool</span></div></div>
  <h1>Inloggen</h1>
  <p class="sub">Log één keer in met je Smartschool-account. Daarna blijft de verbinding
  maanden actief; opnieuw inloggen is pas nodig als je je wachtwoord wijzigt.</p>
  {error_html}
  <form method="POST" action="/smartschool-login" id="f" autocomplete="on">
    <input type="hidden" name="pending" value="{pending_id}">
    <div class="field">
      <label for="school">School</label>
      <input type="text" id="school" name="school" placeholder="mijnschool" value="{school_value}"
             autocapitalize="off" spellcheck="false" required style="padding-right:150px">
      <span class="suffix" id="sfx">.smartschool.be</span>
    </div>
    <div class="field">
      <label for="username">Gebruikersnaam</label>
      <input type="text" id="username" name="username" autocomplete="username"
             autocapitalize="off" spellcheck="false" value="{username_value}" required>
    </div>
    <div class="field">
      <label for="password">Wachtwoord</label>
      <input type="password" id="password" name="password" autocomplete="current-password" required
             style="padding-right:70px">
      <button type="button" class="eye" id="eye" aria-label="Toon wachtwoord">toon</button>
    </div>
    <div class="field">
      <label for="mfa">Geboortedatum <span style="font-weight:400;color:var(--mut)">(als je school dat vraagt)</span></label>
      <input type="text" id="mfa" name="mfa" placeholder="dd-mm-jjjj" inputmode="numeric" value="{mfa_value}">
      <div class="hint">Bij een ouderaccount: de geboortedatum van je kind. Gebruik je 2FA, plak dan je 2FA-sleutel.</div>
    </div>
    <label class="row"><input type="checkbox" id="remember" checked> Onthoud school en gebruikersnaam op dit toestel</label>
    <button class="go" type="submit" id="go"><span class="spin"></span><span id="gotxt">Verbinden</span></button>
  </form>
  <p class="foot"><span class="lock">🔒 Je wachtwoord wordt versleuteld (AES-256) en nergens leesbaar opgeslagen.</span><br>
  Onofficiële tool, niet verbonden aan Smartschool.</p>
</main>
<script>
(function(){
  var s=document.getElementById('school'), u=document.getElementById('username'),
      r=document.getElementById('remember'), sfx=document.getElementById('sfx');
  function upd(){ sfx.style.display = s.value.indexOf('.')>=0 ? 'none' : 'block'; }
  try { if(!s.value) s.value=localStorage.getItem('ssmcp_school')||'';
        if(!u.value) u.value=localStorage.getItem('ssmcp_user')||''; } catch(e){}
  upd(); s.addEventListener('input', upd);
  (s.value ? (u.value ? document.getElementById('password') : u) : s).focus();
  document.getElementById('eye').onclick=function(){ var p=document.getElementById('password');
    var show=p.type==='password'; p.type=show?'text':'password'; this.textContent=show?'verberg':'toon'; };
  var m=document.getElementById('mfa');
  m.addEventListener('input',function(){ var v=m.value;
    if(/^[0-9]{3,8}$/.test(v.replace(/-/g,''))&&!/[a-z]/i.test(v)){ var d=v.replace(/[^0-9]/g,'');
      m.value=d.slice(0,2)+(d.length>2?'-'+d.slice(2,4):'')+(d.length>4?'-'+d.slice(4,8):''); } });
  document.getElementById('f').addEventListener('submit',function(){
    try { if(r.checked){ localStorage.setItem('ssmcp_school',s.value); localStorage.setItem('ssmcp_user',u.value);}
          else { localStorage.removeItem('ssmcp_school'); localStorage.removeItem('ssmcp_user'); } } catch(e){}
    var b=document.getElementById('go'); b.disabled=true; document.getElementById('gotxt').textContent='Verbinden met Smartschool…'; });
})();
</script>
</body>
</html>
"""

_SIMPLE_PAGE = """<!DOCTYPE html><html lang="nl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Smartschool MCP</title>
<link rel="icon" href="/favicon.ico"><style>body{font-family:system-ui,sans-serif;display:flex;
align-items:center;justify-content:center;min-height:100vh;margin:0;background:#fafafa}
.c{max-width:420px;background:#fff;padding:28px;border-radius:18px;box-shadow:0 10px 30px rgba(0,0,0,.08);
text-align:center}img{width:56px;border-radius:14px}</style></head><body><div class="c">
<img src="/static/icon-128.png" alt=""><h2>{title}</h2><p>{text}</p></div></body></html>"""


def simple_page(title: str, text: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        _SIMPLE_PAGE.replace("{title}", html.escape(title)).replace("{text}", html.escape(text)),
        status_code=status,
    )


def _render_login_form(
    pending_id: str, *, error: str = "", school: str = "", username: str = "", mfa: str = ""
) -> HTMLResponse:
    error_html = f'<div class="error">{html.escape(error)}</div>' if error else ""
    page = (
        _LOGIN_FORM_HTML.replace("{error_html}", error_html)
        .replace("{pending_id}", html.escape(pending_id))
        .replace("{school_value}", html.escape(school or ""))
        .replace("{username_value}", html.escape(username or ""))
        .replace("{mfa_value}", html.escape(mfa or ""))
    )
    return HTMLResponse(page, headers={"Cache-Control": "no-store"})


def login_routes(provider: SmartschoolOAuthProvider) -> list[Route]:
    async def login_handler(request: Request) -> Response:
        if request.method == "GET":
            return await _handle_login_get(request, provider)
        return await _handle_login_post(request, provider)

    return [Route("/smartschool-login", endpoint=login_handler, methods=["GET", "POST"])]


async def _handle_login_get(request: Request, provider: SmartschoolOAuthProvider) -> Response:
    pending_id = request.query_params.get("pending", "")
    if not pending_id or provider.open_pending(pending_id) is None:
        return simple_page(
            "Link verlopen",
            "Deze inloglink is verlopen. Start het verbinden opnieuw vanuit je AI-app.",
            400,
        )
    return _render_login_form(pending_id)


def _try_login(creds: AppCredentials) -> Any:
    """Log in once (blocking). Returns the live session; raises on failure."""
    from smartschool_mcp.guard import MemoryGuardedSession
    from smartschool_mcp.server import _ensure_live_session, remember_session

    session = MemoryGuardedSession(creds)
    _ensure_live_session(session, force=True)
    remember_session(creds, session)  # the first tool call reuses this login
    return session


async def _handle_login_post(request: Request, provider: SmartschoolOAuthProvider) -> Response:
    import anyio

    form = await request.form()
    pending_id = str(form.get("pending", ""))
    school_raw = str(form.get("school", "")).strip()
    username = str(form.get("username", "")).strip()
    password = str(form.get("password", ""))
    mfa = str(form.get("mfa", "")).strip()

    opened = provider.open_pending(pending_id)
    if opened is None:
        return simple_page(
            "Sessie verlopen",
            "Het inlogvenster stond te lang open. Start het verbinden opnieuw vanuit je AI-app.",
            400,
        )
    params, client_id = opened

    def again(error: str) -> HTMLResponse:
        return _render_login_form(
            pending_id, error=error, school=school_raw, username=username, mfa=mfa
        )

    school = _validate_school_url(school_raw)
    if not school:
        return again("Onbekend schooladres. Vul bv. 'mijnschool' of 'mijnschool.smartschool.be' in.")
    if not username or not password:
        return again("Gebruikersnaam en wachtwoord zijn verplicht.")
    if memory_failures(username, school) >= MEMORY_MAX_FAILURES:
        return again(memory_lockout_message())
    if memory_lockout_active(username, school, password):
        return again(memory_same_password_message())

    # The library needs a non-empty value; "-" is only ever sent when the
    # school actually asks for a birth date (and then fails visibly).
    answer = "-"
    if mfa:
        try:
            answer = verification_answer(mfa)
        except SettingsError:
            return again("Geboortedatum moet dd-mm-jjjj zijn (of plak je 2FA-sleutel).")

    creds = AppCredentials(username=username, password=password, main_url=school, mfa=answer)
    try:
        await anyio.to_thread.run_sync(_try_login, creds)
    except Exception as exc:
        _logger.info("Smartschool login failed for school=%s: %s", school, type(exc).__name__)
        failures = memory_failures(username, school)
        if failures >= MEMORY_MAX_FAILURES:
            return again(memory_lockout_message())
        reason = str(exc).lower()
        if "2fa" in reason:
            return again(
                "Je account gebruikt tweestapsverificatie (2FA). Plak je 2FA-sleutel "
                "in het veld voor de geboortedatum."
            )
        if failures and memory_last_step(username, school) == "verification":
            return again(memory_verification_message())
        if failures:
            left = MEMORY_MAX_FAILURES - failures
            return again(
                f"Smartschool weigert dit wachtwoord. Je kan het nog {left} keer proberen, "
                "daarna moet je 15 minuten wachten."
            )
        return again(
            "Inloggen mislukt. Controleer school, gebruikersnaam en wachtwoord"
            + ("" if mfa else ", en vul je geboortedatum in als je school die vraagt")
            + "."
        )

    code = provider.issue_code(params, client_id, creds)
    redirect_url = construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)
    return RedirectResponse(url=redirect_url, status_code=302)
