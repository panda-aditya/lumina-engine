"""Ingestion jobs: freshness, quota-aware market refresh, run records, scheduling."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, time

import pytest

from jobs.ingest import MACRO_SERIES, load_universe, run_ingestion
from jobs.scheduler import DailyScheduler, next_run_after
from providers.base import ProviderError
from store.repository import Repository
from tests.conftest import APPLE, TICKERS, Clock, FakeProviders


def statuses(results) -> dict[str, str]:
    return {r.job: r.status for r in results}


def test_first_run_populates_the_store(repo: Repository, providers: FakeProviders, clock: Clock) -> None:
    results = run_ingestion(repo, providers, list(TICKERS), now=clock)
    assert statuses(results) == {"ticker_map": "ok", "sec": "ok", "market": "ok", "macro": "ok"}
    assert repo.counts()["companies"] == len(TICKERS)
    assert repo.counts()["market_snapshots"] == len(TICKERS)
    assert repo.latest_observation("DGS10").value == 4.21
    # Full history the first time: the risk-free rate and the market-regime series.
    assert providers.fred.calls == [(series, "2000-01-01") for series in MACRO_SERIES]
    assert {r.job for r in repo.recent_runs()} == {"ticker_map", "sec", "market", "macro"}


def test_fresh_data_is_skipped_and_force_overrides(repo: Repository, providers: FakeProviders, clock: Clock) -> None:
    run_ingestion(repo, providers, list(TICKERS), now=clock)
    before = providers.total_calls()

    clock.advance(hours=1)
    results = run_ingestion(repo, providers, list(TICKERS), now=clock)
    assert providers.total_calls() == before
    assert all(r.ok == 0 and r.skipped > 0 for r in results)

    run_ingestion(repo, providers, ["AAPL"], now=clock, force=True, only=["market"])
    assert providers.market.calls[-1] == "AAPL"


def test_next_day_refreshes_everything(repo: Repository, providers: FakeProviders, clock: Clock) -> None:
    run_ingestion(repo, providers, list(TICKERS), now=clock)
    clock.advance(days=1)
    results = run_ingestion(repo, providers, list(TICKERS), now=clock)
    assert all(r.ok > 0 for r in results)
    # Macro refreshes are incremental, with a few days of overlap.
    assert ("DGS10", "2026-11-23") in providers.fred.calls


def test_market_refresh_stops_when_the_budget_is_spent(
    repo: Repository, providers: FakeProviders, clock: Clock
) -> None:
    class Budget:
        """Two quotes' worth of budget, then rate limited."""

        def __init__(self, inner) -> None:
            self.inner, self.left, self.calls = inner, 2, []

        def market_quote(self, ticker):
            self.calls.append(ticker)
            if not self.left:
                raise ProviderError("rate_limited", "daily budget used")
            self.left -= 1
            return self.inner.market_quote(ticker)

    providers.market = Budget(providers.market)
    (market,) = run_ingestion(repo, providers, list(TICKERS), now=clock, only=["market"])
    assert (market.status, market.ok, market.skipped) == ("ok", 2, 3)
    assert "rate_limited" in market.note
    assert len(providers.market.calls) == 3  # stopped at the first refusal

    # The next run starts with the tickers that were never fetched.
    clock.advance(hours=1)
    providers.market.left = 3
    run_ingestion(repo, providers, list(TICKERS), now=clock, only=["market"])
    assert set(providers.market.calls[3:]) == set(TICKERS) - set(providers.market.calls[:2])


def test_missing_keys_skip_instead_of_failing(repo: Repository, providers: FakeProviders, clock: Clock) -> None:
    providers.market.fail = ProviderError("no_api_key")
    providers.fred.fail = ProviderError("no_api_key")
    results = {r.job: r for r in run_ingestion(repo, providers, list(TICKERS), now=clock)}
    assert results["market"].status == "ok" and results["market"].skipped == len(TICKERS)
    assert results["macro"].status == "ok" and "no_api_key" in results["macro"].note
    assert len(providers.market.calls) == 1


def test_failures_are_recorded_per_item(repo: Repository, providers: FakeProviders, clock: Clock) -> None:
    results = run_ingestion(repo, providers, ["AAPL", "NOTREAL"], now=clock, only=["sec"])
    sec = next(r for r in results if r.job == "sec")
    assert (sec.status, sec.ok, sec.failed) == ("partial", 1, 1)
    run = next(r for r in repo.recent_runs() if r.job == "sec")
    assert run.status == "partial" and "NOTREAL" in run.detail


def test_sec_outage_fails_the_job_but_not_the_run(repo: Repository, providers: FakeProviders, clock: Clock) -> None:
    providers.sec.fail = ProviderError("request_failed", "sec: HTTP 503 after 3 attempts")
    results = statuses(run_ingestion(repo, providers, ["AAPL", "MSFT"], now=clock))
    # Without a ticker map, the built-in fallback still resolves common tickers.
    assert results == {"ticker_map": "failed", "sec": "failed", "market": "ok", "macro": "ok"}
    assert repo.company(APPLE) is None


def test_unknown_source_is_rejected(repo: Repository, providers: FakeProviders) -> None:
    with pytest.raises(ValueError):
        run_ingestion(repo, providers, ["AAPL"], only=["prices"])


def test_universe_file_format(tmp_path) -> None:
    path = tmp_path / "universe.txt"
    path.write_text("# comment\naapl\n\nMSFT  # Microsoft\nAAPL\n")
    assert load_universe(path) == ["AAPL", "MSFT"]
    assert load_universe(tmp_path / "missing.txt") == []


def test_next_run_after() -> None:
    at = time(22, 30)
    assert next_run_after(datetime(2026, 12, 5, 20, 0, tzinfo=UTC), at) == datetime(2026, 12, 5, 22, 30, tzinfo=UTC)
    assert next_run_after(datetime(2026, 12, 5, 22, 30, tzinfo=UTC), at) == datetime(2026, 12, 6, 22, 30, tzinfo=UTC)


def wait_for(condition, timeout: float = 2.0) -> bool:
    import time as _time

    deadline = _time.monotonic() + timeout
    while _time.monotonic() < deadline:
        if condition():
            return True
        _time.sleep(0.01)
    return False


def test_scheduler_runs_at_start_then_waits_for_the_daily_slot() -> None:
    ran = threading.Event()
    now = datetime(2026, 12, 5, 20, 0, tzinfo=UTC)
    scheduler = DailyScheduler(ran.set, time(22, 30), now=lambda: now)
    scheduler.start()
    try:
        assert ran.wait(2)
        assert wait_for(lambda: scheduler.next_run is not None)
        assert scheduler.next_run == datetime(2026, 12, 5, 22, 30, tzinfo=UTC)
    finally:
        scheduler.stop()


def test_scheduler_survives_a_failing_job() -> None:
    calls = []

    def job():
        calls.append(1)
        raise RuntimeError("boom")

    scheduler = DailyScheduler(job, time(22, 30))
    scheduler.start()
    try:
        assert wait_for(lambda: calls and scheduler.next_run is not None)  # still scheduled after the failure
    finally:
        scheduler.stop()
    assert calls == [1]


def test_stored_companies_are_refreshed_by_cik(repo: Repository, providers: FakeProviders, clock: Clock) -> None:
    run_ingestion(repo, providers, ["AAPL", "MSFT"], now=clock, only=["sec"])
    assert repo.stored_ciks() == sorted([TICKERS["AAPL"], TICKERS["MSFT"]])
    clock.advance(days=1)
    providers.sec.calls.clear()
    results = run_ingestion(repo, providers, ["AAPL"], ciks=repo.stored_ciks(), now=clock, only=["sec"])
    assert sorted(c for c in providers.sec.calls if c != "ticker_map") == sorted([TICKERS["AAPL"], TICKERS["MSFT"]])
    assert next(r for r in results if r.job == "sec").ok == 2  # AAPL counted once, not twice
