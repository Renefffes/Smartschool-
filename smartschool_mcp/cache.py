"""A small per-user TTL cache for repeated Smartschool reads.

The composite tools (tomorrow overview, weekly report, grade trend, ...)
often need the same data: the course list, the week's timetable, the
results, a course's document tree. Reading them once per ``MCP_CACHE_TTL``
seconds (default 300, ``0`` turns the cache off) makes a second tool call in
the same conversation almost instant.

Keys always start with the user key, so two accounts on one server never
share an entry. Only reads are cached; write tools call :func:`invalidate`.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable, Hashable
from typing import Any, TypeVar

T = TypeVar("T")

DEFAULT_TTL = float(os.environ.get("MCP_CACHE_TTL", "300"))
# Small on purpose: Render's free tier has 512 MB RAM. Entries hold parsed
# metadata (lists of dicts, short text snippets), never raw file bytes.
MAX_ENTRIES = int(os.environ.get("MCP_CACHE_MAX_ENTRIES", "300"))
MAX_TEXT_CHARS = 30_000  # a cached text value longer than this is not kept


class TTLStore:
    """Thread-safe ``key -> value`` store whose entries expire after a TTL.

    ``get_or_set`` computes a missing value once even when several threads
    ask for it at the same time (one lock per key).
    """

    def __init__(
        self,
        ttl: float = DEFAULT_TTL,
        maxsize: int = MAX_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.ttl = ttl
        self.maxsize = maxsize
        self._clock = clock
        self._data: dict[tuple[Hashable, ...], tuple[float, Any]] = {}
        self._lock = threading.Lock()
        self._key_locks: dict[tuple[Hashable, ...], threading.Lock] = {}
        self.hits = 0
        self.misses = 0

    def get(self, key: tuple[Hashable, ...]) -> tuple[bool, Any]:
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return False, None
            if entry[0] <= self._clock():
                del self._data[key]
                return False, None
            return True, entry[1]

    def set(self, key: tuple[Hashable, ...], value: Any, ttl: float | None = None) -> None:
        ttl = self.ttl if ttl is None else ttl
        if ttl <= 0 or isinstance(value, (bytes, bytearray)):
            return
        if isinstance(value, str) and len(value) > MAX_TEXT_CHARS:
            return
        with self._lock:
            if len(self._data) >= self.maxsize:
                self._evict()
            self._data[key] = (self._clock() + ttl, value)

    def _evict(self) -> None:
        now = self._clock()
        for k in [k for k, (exp, _v) in self._data.items() if exp <= now]:
            del self._data[k]
        while len(self._data) >= self.maxsize:
            oldest = min(self._data, key=lambda k: self._data[k][0])
            del self._data[oldest]

    def get_or_set(
        self, key: tuple[Hashable, ...], compute: Callable[[], T], ttl: float | None = None
    ) -> T:
        found, value = self.get(key)
        if found:
            self.hits += 1
            return value  # type: ignore[no-any-return]
        with self._lock:
            key_lock = self._key_locks.setdefault(key, threading.Lock())
        with key_lock:
            found, value = self.get(key)
            if found:
                self.hits += 1
                return value  # type: ignore[no-any-return]
            self.misses += 1
            value = compute()
            self.set(key, value, ttl)
        with self._lock:
            self._key_locks.pop(key, None)
        return value

    def invalidate(self, prefix: tuple[Hashable, ...] = ()) -> int:
        """Drop every entry whose key starts with *prefix* (all when empty)."""
        with self._lock:
            doomed = [k for k in self._data if k[: len(prefix)] == prefix]
            for k in doomed:
                del self._data[k]
            return len(doomed)

    def stats(self, prefix: tuple[Hashable, ...] = ()) -> dict[str, Any]:
        now = self._clock()
        with self._lock:
            live = [
                (k, exp) for k, (exp, _v) in self._data.items()
                if exp > now and k[: len(prefix)] == prefix
            ]
        return {
            "ttl_seconds": self.ttl,
            "entries": len(live),
            "kinds": sorted({str(k[len(prefix)]) for k, _ in live if len(k) > len(prefix)}),
            "hits": self.hits,
            "misses": self.misses,
        }


store = TTLStore()
# Document text (up to 25 000 characters each) gets its own, smaller store so
# a study session cannot fill the main cache: 24 texts are at most ~2.5 MB.
text_store = TTLStore(ttl=1800, maxsize=24)


def invalidate_user(user: str) -> int:
    return store.invalidate((user,)) + text_store.invalidate((user,))
