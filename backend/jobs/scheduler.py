"""
jobs/scheduler.py

A minimal in-process daily scheduler, so a single `uvicorn` process can keep
its own store fresh (set LUMINA_SCHEDULER=on). For a deployment with
several API workers, run `python -m jobs.ingest` from cron or a platform
scheduler instead, so the job runs once rather than once per worker.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta

logger = logging.getLogger("jobs.scheduler")


def next_run_after(now: datetime, at: time) -> datetime:
    """The next UTC moment at time-of-day `at`, strictly after `now`."""
    now = now.astimezone(UTC)
    candidate = datetime.combine(now.date(), at, tzinfo=UTC)
    return candidate if candidate > now else candidate + timedelta(days=1)


class DailyScheduler:
    def __init__(
        self,
        job: Callable[[], object],
        at: time,
        *,
        run_at_start: bool = True,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Runs `job` every day at `at` (UTC) on a daemon thread. With
        `run_at_start`, it also runs once immediately: the ingestion job
        skips anything fresh, so this only fills gaps."""
        self._job = job
        self._at = at
        self._run_at_start = run_at_start
        self._now = now
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.next_run: datetime | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="ingestion-scheduler", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None

    def _run_safely(self) -> None:
        try:
            self._job()
        except Exception:  # noqa: BLE001 - a failed run must not kill the schedule
            logger.exception("Scheduled ingestion failed")

    def _loop(self) -> None:
        if self._run_at_start and not self._stop.is_set():
            self._run_safely()
        while not self._stop.is_set():
            self.next_run = next_run_after(self._now(), self._at)
            delay = max(0.0, (self.next_run - self._now()).total_seconds())
            logger.info("Next ingestion run at %s", self.next_run.isoformat())
            if self._stop.wait(delay):
                break
            self._run_safely()
