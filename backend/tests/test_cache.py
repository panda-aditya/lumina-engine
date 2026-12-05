"""Per-source TTL cache (S3: fallbacks expire fast; no stampedes)."""

from __future__ import annotations

import threading
import time

from cache import TTLCache


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_values_expire_after_their_own_ttl() -> None:
    clock = FakeClock()
    cache: TTLCache[str] = TTLCache(clock=clock)
    calls = []

    def load(value):
        calls.append(value)
        return value

    ttl = lambda v: 30 if v == "demo" else 300  # noqa: E731
    assert cache.get_or_load("a", lambda: load("live"), ttl) == "live"
    assert cache.get_or_load("b", lambda: load("demo"), ttl) == "demo"
    clock.now = 31
    cache.get_or_load("a", lambda: load("live"), ttl)
    cache.get_or_load("b", lambda: load("demo"), ttl)
    assert calls == ["live", "demo", "demo"]


def test_zero_ttl_is_not_cached() -> None:
    cache: TTLCache[int] = TTLCache()
    calls = []
    for _ in range(3):
        cache.get_or_load("k", lambda: calls.append(1) or 1, lambda v: 0)
    assert len(calls) == 3


def test_cache_is_bounded() -> None:
    cache: TTLCache[int] = TTLCache(max_entries=3)
    for i in range(10):
        cache.get_or_load(i, lambda i=i: i, lambda v: 60)
    assert len(cache) == 3


def test_concurrent_requests_share_one_load() -> None:
    cache: TTLCache[str] = TTLCache()
    calls = []

    def slow_load():
        calls.append(1)
        time.sleep(0.05)
        return "value"

    results = []
    threads = [
        threading.Thread(target=lambda: results.append(cache.get_or_load("k", slow_load, lambda v: 60)))
        for _ in range(8)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == ["value"] * 8
    assert len(calls) == 1
