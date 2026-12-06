"""Provider contract: retries, typed failures, quotas, response parsing."""

from __future__ import annotations

from typing import Any

import pytest
import requests

from providers.alphavantage import AlphaVantageProvider
from providers.base import HttpProvider, ProviderError, RateLimiter
from providers.fred import FREDProvider
from providers.sec import SECProvider


class FakeResponse:
    def __init__(self, status: int = 200, body: Any = None, headers: dict | None = None, text: bool = False) -> None:
        self.status_code = status
        self._body = body
        self._text = text
        self.headers = headers or {}

    @property
    def content(self) -> bytes:
        return self._body if isinstance(self._body, bytes) else b""

    def json(self) -> Any:
        if self._text:
            raise ValueError("not JSON")
        return self._body


class FakeHttp:
    """Plays back responses (or exceptions) in order and records requests."""

    def __init__(self, *responses: Any) -> None:
        self.responses = list(responses)
        self.requests: list[dict] = []

    def __call__(self, url: str, params=None, headers=None, timeout=None) -> FakeResponse:
        self.requests.append({"url": url, "params": dict(params or {}), "headers": headers})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def provider(http: FakeHttp, sleeps: list[float] | None = None, **kwargs: Any) -> HttpProvider:
    return HttpProvider(http_get=http, sleep=(sleeps.append if sleeps is not None else lambda s: None), **kwargs)


def test_retries_transient_failures_with_backoff() -> None:
    http = FakeHttp(requests.ConnectionError("reset"), FakeResponse(503), FakeResponse(200, {"ok": True}))
    sleeps: list[float] = []
    assert provider(http, sleeps, backoff=1.0).get_json("https://x") == {"ok": True}
    assert len(http.requests) == 3
    assert sleeps == [1.0, 2.0]


def test_honours_retry_after() -> None:
    sleeps: list[float] = []
    http = FakeHttp(FakeResponse(429, headers={"Retry-After": "7"}), FakeResponse(200, []))
    provider(http, sleeps).get_json("https://x")
    assert sleeps == [7.0]


def test_gives_up_with_a_typed_reason() -> None:
    http = FakeHttp(*[FakeResponse(429)] * 3)
    with pytest.raises(ProviderError) as info:
        provider(http, max_attempts=3).get_json("https://x")
    assert info.value.reason == "rate_limited"
    assert len(http.requests) == 3


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (FakeResponse(404), "not_found"),
        (FakeResponse(403), "request_failed"),
        (FakeResponse(200, text=True), "invalid_response"),
    ],
)
def test_permanent_failures_are_not_retried(response: FakeResponse, reason: str) -> None:
    http = FakeHttp(response)
    with pytest.raises(ProviderError) as info:
        provider(http).get_json("https://x")
    assert info.value.reason == reason
    assert len(http.requests) == 1


def test_rate_limiter_spaces_calls() -> None:
    now = [0.0]
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    limiter = RateLimiter(0.5, clock=lambda: now[0], sleep=sleep)
    for _ in range(3):
        limiter.wait()
    assert sleeps == [0.5, 0.5]


# --- SEC ------------------------------------------------------------------------


def test_sec_sends_user_agent_and_parses_ticker_map() -> None:
    http = FakeHttp(FakeResponse(200, {"0": {"cik_str": 320193, "ticker": "aapl", "title": "Apple Inc."}}))
    sec = SECProvider("Lumina-Engine test@example.com", http_get=http, min_interval=0)
    assert sec.ticker_map() == {"AAPL": ("0000320193", "Apple Inc.")}
    assert http.requests[0]["headers"]["User-Agent"] == "Lumina-Engine test@example.com"


def test_sec_company_facts_requires_facts() -> None:
    sec = SECProvider("ua", http_get=FakeHttp(FakeResponse(200, {"cik": 1})), min_interval=0)
    with pytest.raises(ProviderError) as info:
        sec.company_facts("1")
    assert info.value.reason == "invalid_response"


def test_sec_frame_returns_rows_and_builds_the_url() -> None:
    row = {"cik": 320193, "entityName": "Apple Inc.", "loc": "US-CA", "end": "2018-09-29", "val": 2.6e11}
    http = FakeHttp(FakeResponse(200, {"data": [row]}), FakeResponse(200, {"taxonomy": "us-gaap"}))
    sec = SECProvider("ua", http_get=http, min_interval=0)
    assert sec.frame("Revenues", "CY2018") == [row]
    assert http.requests[0]["url"].endswith("/frames/us-gaap/Revenues/USD/CY2018.json")
    with pytest.raises(ProviderError) as info:
        sec.frame("Revenues", "CY2019")
    assert info.value.reason == "invalid_response"


def test_sec_submissions_pads_the_cik_and_requires_filings() -> None:
    http = FakeHttp(FakeResponse(200, {"name": "X", "filings": {}}), FakeResponse(200, {"name": "Y"}))
    sec = SECProvider("ua", http_get=http, min_interval=0)
    assert sec.submissions("1418091")["name"] == "X"
    assert http.requests[0]["url"].endswith("/submissions/CIK0001418091.json")
    with pytest.raises(ProviderError):
        sec.submissions("1")


# --- Alpha Vantage ----------------------------------------------------------------

OVERVIEW = {"MarketCapitalization": "3000000000000", "SharesOutstanding": "15000000000", "Beta": "1.2"}
QUOTE = {"Global Quote": {"05. price": "205.50", "07. latest trading day": "2026-12-04"}}


def alpha_vantage(http: FakeHttp, quota=None, key: str = "KEY") -> AlphaVantageProvider:
    return AlphaVantageProvider(key, quota=quota, http_get=http, sleep=lambda s: None, min_interval=0)


PREMIUM_NOTE = {
    "Information": "Thank you for using Alpha Vantage! This is a premium endpoint. You may subscribe to any of "
    "the premium plans at https://www.alphavantage.co/premium/ to instantly unlock all premium endpoints"
}
BURST_NOTE = {
    "Information": "Thank you for using Alpha Vantage! Please consider spreading out your free API requests more "
    "sparingly (1 request per second). You may subscribe to any of the premium plans at "
    "https://www.alphavantage.co/premium/ to lift the free key rate limit (25 requests per day), raise the "
    "per-second burst limit, and instantly unlock all premium endpoints"
}


def test_alpha_vantage_quote_combines_both_endpoints() -> None:
    http = FakeHttp(FakeResponse(200, QUOTE), FakeResponse(200, OVERVIEW))
    quote = alpha_vantage(http).market_quote("AAPL")
    assert (quote.price, quote.price_as_of, quote.beta) == (205.5, "2026-12-04", 1.2)
    assert quote.shares_outstanding == 15e9
    assert [r["params"]["function"] for r in http.requests] == ["GLOBAL_QUOTE", "OVERVIEW"]


def test_alpha_vantage_derives_an_undated_price_without_a_quote() -> None:
    empty = {"Global Quote": {}}
    quote = alpha_vantage(FakeHttp(FakeResponse(200, empty), FakeResponse(200, OVERVIEW))).market_quote("AAPL")
    assert quote.price == pytest.approx(200.0)
    assert quote.price_as_of is None


def test_alpha_vantage_prices_without_the_premium_overview_and_stops_asking() -> None:
    """A free key: OVERVIEW answers "premium endpoint". The price still comes
    from GLOBAL_QUOTE, and the next quote doesn't spend a call on OVERVIEW."""
    http = FakeHttp(FakeResponse(200, QUOTE), FakeResponse(200, PREMIUM_NOTE), FakeResponse(200, QUOTE))
    provider = alpha_vantage(http)
    first = provider.market_quote("AAPL")
    assert (first.price, first.price_as_of, first.beta, first.shares_outstanding) == (205.5, "2026-12-04", None, 0.0)
    provider.market_quote("MSFT")
    assert [r["params"]["function"] for r in http.requests] == ["GLOBAL_QUOTE", "OVERVIEW", "GLOBAL_QUOTE"]


def test_alpha_vantage_premium_price_endpoint_is_reported() -> None:
    http = FakeHttp(FakeResponse(200, PREMIUM_NOTE), FakeResponse(200, PREMIUM_NOTE))
    with pytest.raises(ProviderError) as info:
        alpha_vantage(http).market_quote("AAPL")
    assert info.value.reason == "premium_endpoint"
    assert "GLOBAL_QUOTE" in str(info.value)


def test_alpha_vantage_waits_and_retries_once_after_a_burst_answer() -> None:
    waits: list[float] = []
    http = FakeHttp(FakeResponse(200, BURST_NOTE), FakeResponse(200, QUOTE), FakeResponse(200, OVERVIEW))
    provider = AlphaVantageProvider("KEY", http_get=http, sleep=waits.append, min_interval=0)
    assert provider.market_quote("AAPL").price == 205.5
    assert waits == [2.0]
    assert [r["params"]["function"] for r in http.requests] == ["GLOBAL_QUOTE", "GLOBAL_QUOTE", "OVERVIEW"]


def test_alpha_vantage_daily_limit_on_the_price_stops_the_quote() -> None:
    limited = {"Information": "Our standard API rate limit is 25 requests per day."}
    http = FakeHttp(FakeResponse(200, limited))
    with pytest.raises(ProviderError) as info:
        alpha_vantage(http).market_quote("AAPL")
    assert info.value.reason == "rate_limited"
    assert len(http.requests) == 1  # OVERVIEW would be refused the same way


def test_alpha_vantage_rate_limit_note_is_typed() -> None:
    limited = {"Note": "Thank you for using Alpha Vantage! Our standard API call frequency is 5 calls per minute."}
    with pytest.raises(ProviderError) as info:
        alpha_vantage(FakeHttp(FakeResponse(200, limited))).market_quote("AAPL")
    assert info.value.reason == "rate_limited"


def test_alpha_vantage_respects_the_daily_quota() -> None:
    http = FakeHttp()
    with pytest.raises(ProviderError) as info:
        alpha_vantage(http, quota=lambda: False).market_quote("AAPL")
    assert info.value.reason == "rate_limited"
    assert http.requests == []  # no call made once the budget is spent


def test_alpha_vantage_without_key_makes_no_call() -> None:
    http = FakeHttp()
    with pytest.raises(ProviderError) as info:
        alpha_vantage(http, key="").market_quote("AAPL")
    assert info.value.reason == "no_api_key"
    assert http.requests == []


def test_alpha_vantage_missing_beta_is_none() -> None:
    overview = {**OVERVIEW, "Beta": "None"}
    quote = alpha_vantage(FakeHttp(FakeResponse(200, QUOTE), FakeResponse(200, overview))).market_quote("AAPL")
    assert quote.beta is None


# --- FRED -------------------------------------------------------------------------


def test_fred_skips_missing_days_and_sends_start() -> None:
    body = {"observations": [{"date": "2026-12-01", "value": "4.20"}, {"date": "2026-12-02", "value": "."}]}
    http = FakeHttp(FakeResponse(200, body))
    fred = FREDProvider("KEY", http_get=http, min_interval=0)
    assert fred.observations("DGS10", start="2026-11-01") == [("2026-12-01", 4.2)]
    assert http.requests[0]["params"]["observation_start"] == "2026-11-01"


def test_fred_without_key_reads_the_public_csv() -> None:
    csv = b"observation_date,DGS10\n2024-01-02,3.95\n2024-01-03,\n2024-01-04,.\n2024-01-05,4.05\n"
    http = FakeHttp(FakeResponse(200, csv))
    fred = FREDProvider("", http_get=http)
    assert fred.configured
    assert fred.observations("DGS10", start="2024-01-01") == [("2024-01-02", 3.95), ("2024-01-05", 4.05)]
    assert http.requests[0]["url"] == FREDProvider.CSV_URL
    assert http.requests[0]["params"] == {"id": "DGS10", "cosd": "2024-01-01"}
    assert "api_key" not in http.requests[0]["params"]


def test_fred_rejects_a_page_that_isnt_csv() -> None:
    http = FakeHttp(FakeResponse(200, b"<!DOCTYPE html><html>challenge</html>"))
    with pytest.raises(ProviderError) as info:
        FREDProvider("", http_get=http).observations("DGS10")
    assert info.value.reason == "invalid_response"
