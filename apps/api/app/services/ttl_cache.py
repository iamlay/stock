from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable

from sqlalchemy.orm import Session


def should_cache_session(session: Session) -> bool:
    """Enable in-process caching on PostgreSQL; bypass on SQLite test DBs."""
    bind = session.get_bind()
    return bind is not None and bind.dialect.name != "sqlite"


class TTLCache[K, V]:
    """Bounded, thread-safe TTL cache with per-key singleflight deduplication."""

    def __init__(self, *, ttl_seconds: float, max_entries: int = 64) -> None:
        self._ttl_seconds = ttl_seconds
        self._max_entries = max(1, max_entries)
        self._lock = threading.Lock()
        self._entries: OrderedDict[K, tuple[float, V]] = OrderedDict()
        self._key_locks: dict[K, threading.Lock] = {}

    def get_or_load(self, key: K, loader: Callable[[], V], *, enabled: bool = True) -> V:
        if not enabled or self._ttl_seconds <= 0:
            return loader()

        now = time.monotonic()
        with self._lock:
            hit = self._entries.get(key)
            if hit is not None and hit[0] > now:
                self._entries.move_to_end(key)
                return hit[1]
            key_lock = self._key_locks.setdefault(key, threading.Lock())

        with key_lock:
            now = time.monotonic()
            with self._lock:
                hit = self._entries.get(key)
                if hit is not None and hit[0] > now:
                    self._entries.move_to_end(key)
                    return hit[1]

            value = loader()
            expires_at = time.monotonic() + self._ttl_seconds
            with self._lock:
                self._entries[key] = (expires_at, value)
                self._entries.move_to_end(key)
                while len(self._entries) > self._max_entries:
                    evicted_key, _ = self._entries.popitem(last=False)
                    self._key_locks.pop(evicted_key, None)
            return value

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._key_locks.clear()
