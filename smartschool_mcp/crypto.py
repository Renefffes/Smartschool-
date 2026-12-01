"""Sealed (encrypted + signed) tokens, so the server needs no database.

Why this exists
---------------
The original universal mode kept OAuth clients, tokens and the Smartschool
credentials in RAM (TTL caches of 1 hour / 24 hours). On a serverless host
such as Vercel every cold start wipes RAM, so users had to reconnect almost
every day. Here every piece of state travels *inside* the token itself,
encrypted with AES-256-GCM under ``MCP_SECRET_KEY``. Any instance, warm or
cold, can open the token again: nothing is lost on a restart.

Rotate ``MCP_SECRET_KEY`` to log every connected client out at once.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import secrets
import time
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_logger = logging.getLogger(__name__)

_PREFIX = "ss1."
_ephemeral_secret: str | None = None


class SecretKeyMissing(RuntimeError):
    """``MCP_SECRET_KEY`` is not configured."""


def _secret() -> str:
    global _ephemeral_secret
    value = os.environ.get("MCP_SECRET_KEY", "").strip()
    if value:
        if len(value) < 32:
            _logger.warning("MCP_SECRET_KEY is short; use at least 32 random characters")
        return value
    if os.environ.get("VERCEL") or os.environ.get("MCP_REQUIRE_SECRET"):
        raise SecretKeyMissing(
            "MCP_SECRET_KEY is not set. Add it in Vercel -> Settings -> "
            "Environment Variables (a long random string), then redeploy."
        )
    # Local development only: tokens die with the process.
    if _ephemeral_secret is None:
        _ephemeral_secret = secrets.token_urlsafe(48)
        _logger.warning(
            "MCP_SECRET_KEY not set: using a temporary key, every restart "
            "will require a new login"
        )
    return _ephemeral_secret


def _key() -> bytes:
    return hashlib.sha256(("smartschool-mcp:" + _secret()).encode()).digest()


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def seal(kind: str, payload: dict[str, Any], ttl_seconds: int | None = None) -> str:
    """Encrypt *payload* into an opaque URL-safe token of type *kind*."""
    body = dict(payload)
    if ttl_seconds is not None:
        body["_exp"] = int(time.time()) + int(ttl_seconds)
    raw = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode()
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(_key()).encrypt(nonce, raw, kind.encode())
    return _PREFIX + _b64e(nonce + ciphertext)


def unseal(kind: str, token: str | None) -> dict[str, Any] | None:
    """Open a token made by :func:`seal`; ``None`` if forged, wrong kind or expired."""
    if not token or not token.startswith(_PREFIX):
        return None
    try:
        blob = _b64d(token[len(_PREFIX) :])
        raw = AESGCM(_key()).decrypt(blob[:12], blob[12:], kind.encode())
        body: dict[str, Any] = json.loads(raw)
    except SecretKeyMissing:
        raise
    except Exception:
        return None
    exp = body.pop("_exp", None)
    if exp is not None and exp < time.time():
        return None
    body["_expires_at"] = exp
    return body


def fingerprint(*parts: str) -> str:
    """A short, non-reversible id for cache keys (never contains a password)."""
    return hashlib.sha256("\x00".join(parts).encode()).hexdigest()[:32]
