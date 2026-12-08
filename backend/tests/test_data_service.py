"""The request path's data policy: store first, write-through for missing
data, refresh only when allowed, stale-but-real over demo."""

from __future__ import annotations

from datetime import date

import pytest

from data_service import FAILURE_BACKOFF, DataService
from demo_data import DEMO_RISK_FREE_RATE
from jobs.ingest import run_ingestion
from providers.alphavantage import MarketQuote
from providers.base import ProviderError
from schemas import ValuationRequest
from store.repository import Repository
from tests.conftest import APPLE, MICROSOFT, TICKERS, Clock, FakeProviders, load_history
from valuation_service import build_valuation


def service(repo: Repository, providers: FakeProviders, clock: Clock, refresh: bool) -> DataService:
    return DataService(repo, providers, refresh_on_request=refresh, now=clock, clock=clock.monotonic)


@pytest.fixture
def ingested(repo: Repository, providers: FakeProviders, clock: Clock) -> Repository:
    run_ingestion(repo, providers, list(TICKERS), now=clock)
    providers.sec.calls.clear()
    providers.market.calls.clear()
    providers.fred.calls.clear()
    return repo


@pytest.mark.parametrize("refresh", [False, True])
def test_fresh_store_serves_without_vendor_calls(ingested, providers, clock, refresh) -> None:
    data = service(ingested, providers, clock, refresh).load("AAPL", APPLE)
    assert providers.total_calls() == 0
    assert data.financials == load_history(APPLE)
    assert (data.market.price, data.market.is_demo_data, data.market.price_as_of_date) == (230.0, False, "2026-12-04")
    assert (data.risk_free_rate, data.risk_free_rate_is_demo) == (0.0421, False)


def test_missing_data_is_fetched_once_and_stored(repo, providers, clock) -> None:
    svc = service(repo, providers, clock, refresh=False)  # even with request refreshes off
    assert svc.resolve_cik("msft") == MICROSOFT
    first = svc.load("MSFT", MICROSOFT)
    assert not first.financials.is_demo_data and not first.market.is_demo_data
    calls = providers.total_calls()

    clock.advance(days=3)  # stale now, but refreshes are the scheduler's job
    svc.load("MSFT", MICROSOFT)
    assert providers.total_calls() == calls
    assert repo.tracked_tickers() == ["MSFT"]  # so the scheduled job keeps it fresh from now on


def test_stale_data_is_refreshed_when_allowed(ingested, providers, clock) -> None:
    svc = service(ingested, providers, clock, refresh=True)
    clock.advance(days=1)
    svc.load("AAPL", APPLE)
    assert providers.sec.calls == [APPLE]
    assert providers.market.calls == ["AAPL"]
    # The risk-free rate and the market-regime series (fetched concurrently, so in any order).
    assert sorted(providers.fred.calls) == sorted((s, "2026-11-23") for s in ("BAA10Y", "VIXCLS", "T10Y2Y", "DGS10"))


def test_failed_refresh_keeps_real_data_and_says_so(ingested, providers, clock) -> None:
    svc = service(ingested, providers, clock, refresh=True)
    clock.advance(days=1)
    providers.market.fail = ProviderError("rate_limited", "daily budget used")
    data = svc.load("AAPL", APPLE)
    assert not data.market.is_demo_data
    assert data.market.stale_reason == "rate_limited"

    response = build_valuation("AAPL", data.financials, data.market, data.risk_free_rate, False, ValuationRequest())
    assert not response.demo_mode.market_data
    assert any("couldn't be refreshed (rate_limited)" in w and "2026-12-04" in w for w in response.data_warnings)


def test_a_quote_without_overview_uses_the_filing_and_a_noted_beta(repo, providers, clock, monkeypatch) -> None:
    """A free Alpha Vantage key prices the stock but gets no overview: no
    beta, no market cap, no share count."""
    monkeypatch.setattr(
        providers.market, "market_quote", lambda ticker: MarketQuote(230.0, "2026-12-04", 0.0, 0.0, None)
    )
    data = service(repo, providers, clock, refresh=False).load("AAPL", APPLE)
    assert (data.market.price, data.market.beta, data.market.beta_is_default) == (230.0, 1.0, True)

    response = build_valuation("AAPL", data.financials, data.market, data.risk_free_rate, False, ValuationRequest())
    assert not response.demo_mode.market_data
    assert response.wacc.reported_beta == 1.0
    assert response.pipeline.shares_source.startswith("sec")
    assert any("No beta could be measured" in w for w in response.data_warnings)


def test_nothing_stored_and_fetch_fails_falls_back_to_demo(repo, providers, clock) -> None:
    providers.market.fail = ProviderError("no_api_key")
    providers.fred.fail = ProviderError("no_api_key")
    svc = service(repo, providers, clock, refresh=True)
    data = svc.load("AAPL", APPLE)
    assert not data.financials.is_demo_data  # SEC needs no key
    assert data.market.is_demo_data and data.market.demo_reason == "no_api_key"
    assert (data.risk_free_rate, data.risk_free_rate_is_demo) == (DEMO_RISK_FREE_RATE, True)


def test_sec_without_xbrl_is_no_usable_facts(repo, providers, clock) -> None:
    providers.sec.fail = ProviderError("not_found", "sec: HTTP 404")
    history = service(repo, providers, clock, refresh=True).financials("0000000001")
    assert history.is_demo_data and history.demo_reason == "no_usable_facts"


def test_failures_back_off_before_retrying(repo, providers, clock) -> None:
    providers.market.fail = ProviderError("request_failed")
    svc = service(repo, providers, clock, refresh=True)
    for _ in range(5):  # a burst of slider changes
        svc.market("AAPL")
    assert providers.market.calls == ["AAPL"]

    clock.advance(seconds=FAILURE_BACKOFF + 1)
    providers.market.fail = None
    assert not svc.market("AAPL").is_demo_data
    assert providers.market.calls == ["AAPL", "AAPL"]


def test_parsed_histories_are_cached_until_new_facts_arrive(ingested, providers, clock, monkeypatch) -> None:
    import data_service

    parses = []
    real_parse = data_service.parse_company_facts
    monkeypatch.setattr(data_service, "parse_company_facts", lambda d: parses.append(1) or real_parse(d))
    svc = service(ingested, providers, clock, refresh=True)
    for _ in range(3):
        svc.financials(APPLE)
    assert len(parses) == 1

    clock.advance(days=1)  # stale: refreshed, so parsed again
    svc.financials(APPLE)
    assert len(parses) == 2


def test_unknown_ticker_refreshes_an_old_map_only_when_allowed(ingested, providers, clock) -> None:
    clock.advance(days=2)
    assert service(ingested, providers, clock, refresh=False).resolve_cik("ZZZZ") is None
    assert providers.sec.calls == []
    assert service(ingested, providers, clock, refresh=True).resolve_cik("ZZZZ") is None
    assert providers.sec.calls == ["ticker_map"]


def test_financials_as_of_never_calls_a_vendor(ingested, providers, clock) -> None:
    svc = service(ingested, providers, clock, refresh=True)
    history = svc.financials_as_of(APPLE, date(2025, 10, 30))
    assert history.period_ends[-1] == "2024-09-28"
    assert svc.financials_as_of("0000000001", date(2025, 1, 1)) is None
    assert providers.total_calls() == 0


def test_unconfigured_providers_are_not_called(repo, providers, clock) -> None:
    providers.market.configured = False
    providers.fred.configured = False
    svc = service(repo, providers, clock, refresh=True)
    data = svc.load("AAPL", APPLE)
    assert data.market.is_demo_data and data.market.demo_reason == "no_api_key"
    assert data.risk_free_rate_is_demo
    assert providers.market.calls == [] and providers.fred.calls == []
