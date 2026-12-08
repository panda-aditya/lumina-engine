"""The static site's build keeps a published snapshot it can't rebuild now,
but only a real company's that still matches the response schema."""

from __future__ import annotations

import copy
from typing import Any

import pytest
import requests

from data_service import DataService
from providers.base import RATE_LIMITED, ProviderError
from scripts.build_snapshots import build, previous_snapshot, published_market, snapshot, value_now
from store.repository import Repository
from tests.conftest import APPLE, Clock, FakeProviders

URL = "https://example.github.io/site/snapshots"


class Answer:
    def __init__(self, status: int, body: Any) -> None:
        self.status_code, self._body = status, body

    def json(self) -> Any:
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


@pytest.fixture
def published(repo: Repository, providers: FakeProviders, clock: Clock) -> dict[str, Any]:
    service = DataService(repo, providers, refresh_on_request=False, now=clock, clock=clock.monotonic)
    return snapshot("AAPL", service.load("AAPL", APPLE))


def fetch(answer: Answer | Exception, seen: list[str] | None = None):
    def get(url: str, timeout: float) -> Answer:
        if seen is not None:
            seen.append(url)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return get


def test_a_published_snapshot_is_kept(published) -> None:
    seen: list[str] = []
    assert previous_snapshot(URL + "/", "AAPL", get=fetch(Answer(200, published), seen)) == published
    assert seen == [f"{URL}/AAPL.json"]


@pytest.mark.parametrize(
    "answer",
    [Answer(404, None), Answer(200, ValueError("not JSON")), requests.ConnectionError("down"), Answer(200, [])],
)
def test_nothing_is_kept_without_a_published_snapshot(answer) -> None:
    assert previous_snapshot(URL, "AAPL", get=fetch(answer)) is None


def test_demo_data_an_old_schema_or_another_ticker_is_not_kept(published) -> None:
    demo = copy.deepcopy(published)
    demo["apply"]["demo_mode"]["market_data"] = True
    old_schema = copy.deepcopy(published)
    del old_schema["inform"]["market_signals"]
    assert previous_snapshot(URL, "AAPL", get=fetch(Answer(200, demo))) is None
    assert previous_snapshot(URL, "AAPL", get=fetch(Answer(200, old_schema))) is None
    assert previous_snapshot(URL, "MSFT", get=fetch(Answer(200, published))) is None


def test_build_values_now_else_values_again_at_the_published_price() -> None:
    fresh, again = {"apply": {"price_as_of_date": "2026-12-07"}}, {"apply": {"price_as_of_date": "2026-12-04"}}
    seen: list[tuple[str, object]] = []

    def value(ticker: str, market: object) -> dict | None:
        seen.append((ticker, market))
        if ticker == "AAPL":
            return fresh
        return again if market == "MSFT's published snapshot" else None

    snapshots, kept = build(
        ["AAPL", "MSFT", "NVDA"],
        value=value,
        previous=lambda t: {"MSFT": "MSFT's published snapshot"}.get(t),
    )
    assert snapshots == {"AAPL": fresh, "MSFT": again}
    assert kept == ["MSFT"]
    assert seen == [("AAPL", None), ("MSFT", None), ("MSFT", "MSFT's published snapshot"), ("NVDA", None)]
    assert build(["MSFT"], value=lambda t, m: None) == ({}, [])


def test_a_kept_price_is_valued_with_todays_model(published, tmp_path, clock: Clock) -> None:
    """With no price today, the published snapshot gives its price, date
    and measured beta, and the valuation is redone with today's filings and
    model, so a model change reaches every company."""
    apply = published["apply"]
    market = published_market(published)
    assert (market.price, market.price_as_of_date, market.beta) == (
        apply["company_current_price"],
        apply["price_as_of_date"],
        apply["wacc"]["reported_beta"],
    )
    assert not market.is_demo_data and not market.beta_is_default

    offline = FakeProviders()
    offline.market.fail = ProviderError(RATE_LIMITED, "alpha_vantage: 25 requests per day")
    service = DataService(
        Repository(tmp_path / "fresh.db"), offline, refresh_on_request=True, now=clock, clock=clock.monotonic
    )
    assert value_now(service, "AAPL") is None
    old = copy.deepcopy(published)
    for mode in old.values():
        mode["company_current_price"], mode["base_case_value_per_share"] = 200.0, -1.0  # an older model's value
    again = value_now(service, "AAPL", old)
    assert again is not None
    for mode in ("apply", "inform"):
        assert again[mode]["company_current_price"] == 200.0
        assert again[mode]["price_as_of_date"] == apply["price_as_of_date"]
        assert again[mode]["demo_mode"]["market_data"] is False
    # Valued again: the same as today's model gives at $200 (only the debt weight moves with the price).
    assert again["apply"]["base_case_value_per_share"] == pytest.approx(apply["base_case_value_per_share"], rel=0.05)
