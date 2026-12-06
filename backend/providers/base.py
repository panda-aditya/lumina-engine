"""
providers/base.py

The one interface every external data source goes through: rate limiting,
retry with backoff, a typed failure with a stable reason code, and API-key
redaction. Providers return real data or raise `ProviderError`; deciding
what to do on failure (serve stored data, fall back to demo data) is the
caller's job.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any

import requests

from http_utils import describe_error, install_redaction, redact

logger = logging.getLogger("providers")
install_redaction("providers", "urllib3", "requests")

# Stable failure codes. The frontend shows a message per code.
NO_API_KEY = "no_api_key"
RATE_LIMITED = "rate_limited"
NOT_FOUND = "not_found"
INVALID_RESPONSE = "invalid_response"
REQUEST_FAILED = "request_failed"

RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})
MAX_RETRY_AFTER_SECONDS = 30.0


class ProviderError(Exception):
    """A provider call failed. `reason` is one of the codes above; the
    message is redacted, so it is safe to log."""

    def __init__(self, reason: str, message: str = "") -> None:
        self.reason = reason
        super().__init__(redact(message or reason))


class RateLimiter:
    """Spaces calls at least `min_interval` seconds apart, across threads."""

    def __init__(
        self,
        min_interval: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._min_interval = min_interval
        self._clock = clock
        self._sleep = sleep
        self._next_allowed = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        if self._min_interval <= 0:
            return
        with self._lock:
            delay = self._next_allowed - self._clock()
            if delay > 0:
                self._sleep(delay)
            self._next_allowed = max(self._clock(), self._next_allowed) + self._min_interval


HttpGet = Callable[..., requests.Response]


class HttpProvider:
    """Base class: JSON GET with rate limiting and retries.

    Retries connection errors, timeouts, 429 and 5xx responses with
    exponential backoff (honouring a numeric Retry-After header). Other 4xx
    responses fail immediately.
    """

    name = "provider"

    def __init__(
        self,
        *,
        headers: Mapping[str, str] | None = None,
        min_interval: float = 0.0,
        max_attempts: int = 3,
        backoff: float = 1.0,
        timeout: float = 20.0,
        http_get: HttpGet | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._headers = dict(headers or {})
        self._limiter = RateLimiter(min_interval, sleep=sleep)
        self._max_attempts = max_attempts
        self._backoff = backoff
        self._timeout = timeout
        self._http_get = http_get or requests.get
        self._sleep = sleep

    def get_json(self, url: str, params: Mapping[str, Any] | None = None) -> Any:
        response = self._get(url, params)
        try:
            return response.json()
        except ValueError:
            raise ProviderError(INVALID_RESPONSE, f"{self.name}: response is not JSON") from None

    def get_bytes(self, url: str, params: Mapping[str, Any] | None = None) -> bytes:
        """The raw body (a CSV or zip file), with the same retries."""
        return self._get(url, params).content

    def _get(self, url: str, params: Mapping[str, Any] | None) -> requests.Response:
        last_failure = ""
        last_status: int | None = None
        for attempt in range(1, self._max_attempts + 1):
            self._limiter.wait()
            retry_after: float | None = None
            try:
                response = self._http_get(url, params=params, headers=self._headers, timeout=self._timeout)
            except (requests.ConnectionError, requests.Timeout) as exc:
                last_failure, last_status = describe_error(exc), None
            else:
                status = response.status_code
                if status == 404:
                    raise ProviderError(NOT_FOUND, f"{self.name}: HTTP 404")
                if status in RETRYABLE_STATUSES:
                    last_failure, last_status = f"HTTP {status}", status
                    retry_after = _retry_after_seconds(response)
                elif status >= 400:
                    raise ProviderError(REQUEST_FAILED, f"{self.name}: HTTP {status}")
                else:
                    return response
            if attempt < self._max_attempts:
                delay = retry_after if retry_after is not None else self._backoff * 2 ** (attempt - 1)
                logger.info("%s: %s (attempt %d/%d), retrying", self.name, last_failure, attempt, self._max_attempts)
                self._sleep(delay)
        reason = RATE_LIMITED if last_status == 429 else REQUEST_FAILED
        raise ProviderError(reason, f"{self.name}: {last_failure} after {self._max_attempts} attempts")


def _retry_after_seconds(response: requests.Response) -> float | None:
    value = response.headers.get("Retry-After") if response.headers else None
    try:
        return min(float(value), MAX_RETRY_AFTER_SECONDS) if value is not None else None
    except ValueError:
        return None  # an HTTP-date; fall back to exponential backoff
