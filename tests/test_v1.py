"""v1.0: stateless OAuth (survives restarts) and files delivered to the agent."""

import base64
import hashlib
import io
import secrets
import zipfile
from urllib.parse import parse_qs, urlparse

import pytest

pytest.importorskip("httpx")


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("MCP_SECRET_KEY", "test-secret-key-1234567890-abcdefghijkl")
    monkeypatch.setenv("MCP_ISSUER_URL", "https://x.vercel.app")


def test_seal_roundtrip_and_tamper():
    from smartschool_mcp import crypto

    tok = crypto.seal("a", {"x": 1}, 60)
    assert crypto.unseal("a", tok)["x"] == 1
    assert crypto.unseal("b", tok) is None
    assert crypto.unseal("a", tok[:-2] + "AA") is None


def test_full_oauth_flow_survives_cold_start(monkeypatch):
    import asyncio

    from starlette.testclient import TestClient

    import smartschool_mcp.auth as auth
    from smartschool_mcp import asgi

    monkeypatch.setattr(auth, "_try_login", lambda creds: None)
    asgi._built = None
    c = TestClient(asgi.build_app(universal=True), base_url="https://x.vercel.app")
    reg = c.post("/register", json={"redirect_uris": ["https://claude.ai/cb"], "token_endpoint_auth_method": "none"})
    cid = reg.json()["client_id"]
    ver = secrets.token_urlsafe(40)
    chal = base64.urlsafe_b64encode(hashlib.sha256(ver.encode()).digest()).rstrip(b"=").decode()
    r = c.get("/authorize", params=dict(response_type="code", client_id=cid, redirect_uri="https://claude.ai/cb",
              code_challenge=chal, code_challenge_method="S256", state="s"), follow_redirects=False)
    pending = parse_qs(urlparse(r.headers["location"]).query)["pending"][0]
    ok = c.post("/smartschool-login", data=dict(pending=pending, school="mijnschool", username="jan",
                password="pw", mfa="12-05-2006"), follow_redirects=False)
    code = parse_qs(urlparse(ok.headers["location"]).query)["code"][0]
    tok = c.post("/token", data=dict(grant_type="authorization_code", code=code, redirect_uri="https://claude.ai/cb",
                 client_id=cid, code_verifier=ver)).json()
    fresh = auth.SmartschoolOAuthProvider("https://x.vercel.app")  # "cold start"
    at = asyncio.run(fresh.load_access_token(tok["access_token"]))
    assert at.creds["h"] == "mijnschool.smartschool.be"
    assert c.post("/token", data=dict(grant_type="refresh_token", refresh_token=tok["refresh_token"], client_id=cid)).status_code == 200


def test_docx_text_is_given_to_agent():
    from smartschool_mcp import files

    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as zz:
        zz.writestr("word/document.xml", '<d xmlns:w="w"><w:p><w:t>Leerstof H3</w:t></w:p></d>')
    out = files.deliver(z.getvalue(), "x.docx", source={"t": "msg", "file": 1}, creds=None)
    assert "Leerstof H3" in out[1].text
    assert "download_url" in out[0].text
