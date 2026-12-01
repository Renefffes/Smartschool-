"""Login lockout guard: a password Smartschool rejected is never posted again.

The ``smartschool`` library retries a failed login up to three times per
session, and this server builds a new session every ``SESSION_TTL_SECONDS``.
With a wrong password that adds up to many failed logins, and Smartschool
locks the account after a few of them.

``GuardedSession`` (single-user / stdio mode) posts a password once. When
Smartschool answers with the login page again, it writes an ``auth_failed``
marker next to the session's cookie cache and refuses every later request
until a person deletes that file.

``MemoryGuardedSession`` (universal / OAuth mode) keeps the lockout in memory
and lets it expire after ``MEMORY_LOCKOUT_SECONDS``. Only the exact password
that was rejected is refused; a different (corrected) password may be tried
right away, up to ``MEMORY_MAX_FAILURES`` rejected passwords per user per
window. After that every login for that user waits, so Smartschool never sees
enough wrong passwords to lock the account. Its login form is public: a file
marker would let anyone lock a user out for good.

Both pin the credential POSTs to the school's own host over https, so a
redirect elsewhere never receives the password.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import threading
from pathlib import Path
from typing import NoReturn
from urllib.parse import urlparse

import requests
from cachetools import TTLCache
from smartschool import Credentials, Smartschool, SmartSchoolAuthenticationError

MEMORY_LOCKOUT_SECONDS = 15 * 60
MEMORY_MAX_FAILURES = 3
_PW_SALT = secrets.token_bytes(32)  # per process; rejected passwords are only kept as HMACs

_logger = logging.getLogger(__name__)

# One credential POST at a time in this process, so two tool calls racing on
# an expired cookie cannot both send a password that turns out to be wrong.
_LOGIN_LOCK = threading.Lock()

# (user, host) -> number of rejected passwords; (user, host, pw_hmac) -> True
_memory_lockouts: TTLCache[tuple[str, ...], int | bool] = TTLCache(
    maxsize=4096, ttl=MEMORY_LOCKOUT_SECONDS
)
_memory_lockouts_lock = threading.Lock()


def _school_host(main_url: str) -> str:
    """Hostname of a ``main_url`` given as ``host``, ``host:port`` or a URL."""
    raw = main_url.strip()
    if "://" in raw:
        return (urlparse(raw).hostname or "").lower()
    return raw.split("/")[0].split(":")[0].lower()


def _path_has(url: str, *segments: str) -> bool:
    parts = set(urlparse(url).path.split("/"))
    return any(segment in parts for segment in segments)


def auth_failed_path(session: Smartschool) -> Path:
    """The lockout marker of *session*, next to its cookie cache."""
    return session.cache_path / "auth_failed"


def _memory_key(username: str, main_url: str) -> tuple[str, str]:
    return username.strip().lower(), _school_host(main_url)


def _password_key(username: str, main_url: str, password: str) -> tuple[str, str, str]:
    digest = hmac.new(_PW_SALT, password.encode("utf-8"), hashlib.sha256).hexdigest()
    return (*_memory_key(username, main_url), digest)


def memory_failures(username: str, main_url: str) -> int:
    with _memory_lockouts_lock:
        return int(_memory_lockouts.get(_memory_key(username, main_url), 0))


def memory_lockout_active(username: str, main_url: str, password: str | None = None) -> bool:
    """True when a login for this user must not be sent to Smartschool now.

    That is when this exact password was already rejected, or when too many
    different passwords were rejected for this user in the window.
    """
    with _memory_lockouts_lock:
        if int(_memory_lockouts.get(_memory_key(username, main_url), 0)) >= MEMORY_MAX_FAILURES:
            return True
        if password is not None:
            return _password_key(username, main_url, password) in _memory_lockouts
        return False


def memory_record_failure(
    username: str, main_url: str, password: str, *, step: str = "password"
) -> None:
    """Count a rejected login. Only a rejected *password* is remembered as wrong;
    a failed birth-date / verification step says nothing about the password."""
    with _memory_lockouts_lock:
        key = _memory_key(username, main_url)
        _memory_lockouts[key] = int(_memory_lockouts.get(key, 0)) + 1
        _memory_lockouts[(*key, "last_step")] = step
        if step == "password":
            _memory_lockouts[_password_key(username, main_url, password)] = True


def memory_last_step(username: str, main_url: str) -> str | None:
    with _memory_lockouts_lock:
        value = _memory_lockouts.get((*_memory_key(username, main_url), "last_step"))
        return value if isinstance(value, str) else None


def memory_verification_message() -> str:
    return (
        "Je wachtwoord is juist, maar Smartschool vraagt ook je geboortedatum en die "
        "ontbreekt of klopt niet. Vul hem in als dd-mm-jjjj."
    )


def memory_lockout_message() -> str:
    minutes = MEMORY_LOCKOUT_SECONDS // 60
    return (
        f"Te veel foute wachtwoorden na elkaar. Wacht {minutes} minuten, "
        "zodat Smartschool je account niet blokkeert."
    )


def memory_same_password_message() -> str:
    return "Dit wachtwoord werd net geweigerd door Smartschool. Controleer het en typ het juiste."


class GuardedSession(Smartschool):
    """A ``Smartschool`` session that posts a rejected password only once."""

    def request(self, method, url, **kwargs):  # type: ignore[no-untyped-def]
        self._refuse_if_blocked()
        return super().request(method, url, **kwargs)

    def _do_login(self, response: requests.Response) -> requests.Response:
        self._assert_credential_target(str(response.url))
        with _LOGIN_LOCK:
            # Another session may have been refused while this one waited.
            self._refuse_if_blocked()
            # A timeout, DNS failure or 5xx says nothing about the password,
            # so a RequestException goes up without locking anyone out.
            # _do_login is private library API, absent from its type stubs.
            posted: requests.Response = super()._do_login(response)  # type: ignore[misc]
            # Staying on /login (including /login?error=1) means the password
            # was rejected; account verification or 2FA come next otherwise.
            if _path_has(str(posted.url), "login"):
                self._block("password", str(posted.url))
        return posted

    def _do_login_verification(self, response: requests.Response) -> requests.Response:
        self._assert_credential_target(str(response.url))
        with _LOGIN_LOCK:
            self._refuse_if_blocked()
            posted: requests.Response = super()._do_login_verification(  # type: ignore[misc]
                response
            )
            if _path_has(str(posted.url), "login", "account-verification"):
                self._block("account verification", str(posted.url))
        return posted

    # -- lockout state: on disk here, in memory for MemoryGuardedSession -----

    def _is_blocked(self) -> bool:
        return auth_failed_path(self).exists()

    def _mark_blocked(self) -> None:
        auth_failed_path(self).write_text("login failed\n", encoding="utf-8")

    def _blocked_message(self) -> str:
        return (
            "Smartschool rejected the login; not retrying, to avoid locking "
            "the account. Fix the credentials, then delete "
            f"{auth_failed_path(self)}"
        )

    # -- helpers ---------------------------------------------------------------

    def _credentials(self) -> Credentials:
        if self.creds is None:
            raise SmartSchoolAuthenticationError("No Smartschool credentials")
        return self.creds

    def _refuse_if_blocked(self) -> None:
        if self._is_blocked():
            raise SmartSchoolAuthenticationError(self._blocked_message())

    def _block(self, step: str, landed_on: str) -> NoReturn:
        # Only the step and the path: no query, username or answer.
        _logger.warning(
            "Smartschool rejected the %s: the response stayed on %s",
            step,
            urlparse(landed_on).path,
        )
        self._mark_blocked()
        raise SmartSchoolAuthenticationError(self._blocked_message())

    def _assert_credential_target(self, url: str) -> None:
        parsed = urlparse(url)
        # After a switch to a child on another school (children.switch), the
        # session points there; the password still belongs to the home school.
        home = self.__dict__.get("_home_host") or self._credentials().main_url
        expected = _school_host(str(home))
        actual = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or actual != expected:
            raise SmartSchoolAuthenticationError(
                "Login stopped: credentials were not posted. "
                f"Host {actual!r} is not {expected!r}."
            )


class MemoryGuardedSession(GuardedSession):
    """``GuardedSession`` for universal mode: the lockout expires on its own."""

    def _is_blocked(self) -> bool:
        creds = self._credentials()
        return memory_lockout_active(creds.username, creds.main_url, creds.password)

    _step = "password"

    def _block(self, step: str, landed_on: str) -> NoReturn:
        self._step = "verification" if step == "account verification" else "password"
        super()._block(step, landed_on)

    def _mark_blocked(self) -> None:
        creds = self._credentials()
        memory_record_failure(creds.username, creds.main_url, creds.password, step=self._step)

    def _blocked_message(self) -> str:
        creds = self._credentials()
        if memory_failures(creds.username, creds.main_url) >= MEMORY_MAX_FAILURES:
            return memory_lockout_message()
        if memory_last_step(creds.username, creds.main_url) == "verification":
            return memory_verification_message()
        return memory_same_password_message()
