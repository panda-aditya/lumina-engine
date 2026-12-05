"""
cache.py

A small, bounded, thread-safe TTL cache for external data.

FastAPI runs sync endpoints in a thread pool, so two requests for the same
ticker can arrive together; `get_or_load` makes the second wait for the
first's fetch instead of calling the vendor twice. The TTL is chosen per
value, so a demo fallback can be kept for seconds while live data is kept
for minutes or hours.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Hashable
from typing import Generic, TypeVar

T = TypeVar("T")


class TTLCache(Generic[T]):
    def __init__(self, max_entries: int = 256, clock: Callable[[], float] = time.monotonic) -> None:
        self._max_entries = max_entries
        self._clock = clock
        self._entries: OrderedDict[Hashable, tuple[float, T]] = OrderedDict()  # key -> (expires_at, value)
        self._lock = threading.Lock()
        self._key_locks: dict[Hashable, threading.Lock] = {}

    def _fresh(self, key: Hashable) -> tuple[bool, T | None]:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return False, None
            expires_at, value = entry
            if self._clock() >= expires_at:
                del self._entries[key]
                return False, None
            self._entries.move_to_end(key)
            return True, value

    def get_or_load(self, key: Hashable, loader: Callable[[], T], ttl_for: Callable[[T], float]) -> T:
        """Returns the cached value for `key`, or calls `loader()` and caches
        its result for `ttl_for(result)` seconds (not at all if <= 0)."""
        hit, value = self._fresh(key)
        if hit:
            return value  # type: ignore[return-value]

        with self._lock:
            key_lock = self._key_locks.setdefault(key, threading.Lock())
        try:
            with key_lock:
                hit, value = self._fresh(key)  # loaded by another thread while we waited
                if hit:
                    return value  # type: ignore[return-value]
                loaded = loader()
                ttl = ttl_for(loaded)
                if ttl > 0:
                    with self._lock:
                        self._entries[key] = (self._clock() + ttl, loaded)
                        self._entries.move_to_end(key)
                        while len(self._entries) > self._max_entries:
                            self._entries.popitem(last=False)
                return loaded
        finally:
            with self._lock:
                if self._key_locks.get(key) is key_lock and not key_lock.locked():
                    del self._key_locks[key]

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)
