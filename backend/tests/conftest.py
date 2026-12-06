"""Shared fixtures: recorded SEC filings, synthetic market data, a temporary
data store and fake providers (no network anywhere in the test suite)."""

from __future__ import annotations

import gzip
import json
import os
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

# Anything that imports main gets a throwaway database and no scheduler,
# whatever the developer's .env says.
os.environ["LUMINA_DB_PATH"] = str(Path(tempfile.mkdtemp(prefix="lumina-test-")) / "lumina.db")
os.environ["LUMINA_SCHEDULER"] = "off"

from models import MarketSnapshot  # noqa: E402
from providers.alphavantage import MarketQuote  # noqa: E402
from providers.base import ProviderError  # noqa: E402
from sec_parser import FinancialHistory, parse_company_facts  # noqa: E402
from store.repository import Repository  # noqa: E402

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "companyfacts"

APPLE, MICROSOFT, DATADOG, WALMART, NVIDIA = (
    "0000320193",
    "0000789019",
    "0001561550",
    "0000104169",
    "0001045810",
)
TICKERS = {"AAPL": APPLE, "MSFT": MICROSOFT, "DDOG": DATADOG, "WMT": WALMART, "NVDA": NVIDIA}


def load_companyfacts(cik: str) -> dict:
    with gzip.open(FIXTURE_DIR / f"CIK{cik}.json.gz", "rt", encoding="utf-8") as fh:
        return json.load(fh)


def load_history(cik: str) -> FinancialHistory:
    history = parse_company_facts(load_companyfacts(cik))
    assert history is not None
    return history


def market_snapshot(price: float, shares: float, beta: float = 1.0, is_demo: bool = False) -> MarketSnapshot:
    return MarketSnapshot(
        price=price,
        market_cap=price * shares,
        shares_outstanding=shares,
        beta=beta,
        is_demo_data=is_demo,
        price_as_of_date="2026-12-04",
        demo_reason="no_api_key" if is_demo else None,
    )


@pytest.fixture
def apple() -> FinancialHistory:
    return load_history(APPLE)


@pytest.fixture
def repo(tmp_path: Path) -> Repository:
    return Repository(tmp_path / "store.db")


class Clock:
    """A settable 'now' for both wall-clock (datetime) and monotonic time."""

    def __init__(self, start: datetime = datetime(2026, 12, 4, 23, 0, tzinfo=UTC)) -> None:
        self.now = start
        self.mono = 0.0

    def __call__(self) -> datetime:
        return self.now

    def monotonic(self) -> float:
        return self.mono

    def advance(self, **delta: float) -> None:
        from datetime import timedelta

        step = timedelta(**delta)
        self.now += step
        self.mono += step.total_seconds()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@dataclass
class FakeSEC:
    calls: list[str] = field(default_factory=list)
    fail: ProviderError | None = None

    def ticker_map(self) -> dict[str, tuple[str, str]]:
        self.calls.append("ticker_map")
        if self.fail:
            raise self.fail
        return {t: (cik, f"{t} Inc.") for t, cik in TICKERS.items()}

    def company_facts(self, cik: str) -> dict:
        self.calls.append(cik)
        if self.fail:
            raise self.fail
        return load_companyfacts(cik)


MARKET = {
    "AAPL": (230.0, 14.7e9, 1.2),
    "MSFT": (480.0, 7.43e9, 0.9),
    "DDOG": (140.0, 3.5e8, 1.1),
    "WMT": (100.0, 7.97e9, 0.6),
    "NVDA": (180.0, 24.3e9, 1.8),
}


@dataclass
class FakeMarket:
    calls: list[str] = field(default_factory=list)
    fail: ProviderError | None = None
    configured: bool = True

    def market_quote(self, ticker: str) -> MarketQuote:
        self.calls.append(ticker)
        if self.fail:
            raise self.fail
        price, shares, beta = MARKET[ticker]
        return MarketQuote(price, "2026-12-04", price * shares, shares, beta)


@dataclass
class FakeFRED:
    calls: list[tuple[str, str | None]] = field(default_factory=list)
    fail: ProviderError | None = None
    configured: bool = True

    def observations(self, series_id: str, start: str | None = None) -> list[tuple[str, float]]:
        self.calls.append((series_id, start))
        if self.fail:
            raise self.fail
        return [("2026-12-02", 4.18), ("2026-12-03", 4.21)]


@dataclass
class FakeProviders:
    sec: FakeSEC = field(default_factory=FakeSEC)
    market: FakeMarket = field(default_factory=FakeMarket)
    fred: FakeFRED = field(default_factory=FakeFRED)
    damodaran: Any = None  # no implied ERP unless a test supplies one (see test_erp.py)

    def total_calls(self) -> int:
        extra = len(self.damodaran.calls) if self.damodaran is not None else 0
        return len(self.sec.calls) + len(self.market.calls) + len(self.fred.calls) + extra


@pytest.fixture
def providers() -> FakeProviders:
    return FakeProviders()
