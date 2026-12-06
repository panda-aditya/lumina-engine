"""
providers/alphavantage.py

Alpha Vantage market data: the price (GLOBAL_QUOTE), plus market cap,
shares outstanding and beta (OVERVIEW) when the key's plan includes them.
A price-like field in OVERVIEW (e.g. a moving average) is not today's
price, so the price always comes from GLOBAL_QUOTE when it answers.

A free key gets "This is a premium endpoint" from OVERVIEW. After that
answer the provider stops asking for it, and the valuation uses the latest
filing's share count and a beta of 1.0 (with a data note).

The free tier allows 25 calls a day and one a second, so every call goes
through a daily quota that the data store persists across restarts, and
calls are spaced 1.5 s apart.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from providers.base import INVALID_RESPONSE, NO_API_KEY, RATE_LIMITED, HttpProvider, ProviderError

CALLS_PER_QUOTE = 2

PREMIUM = "premium_endpoint"
"""ProviderError reason: the endpoint needs a paid plan."""

BURST_WAIT = 2.0
"""Seconds to wait after a "more than one call a second" answer before
asking once more."""


@dataclass(frozen=True)
class MarketQuote:
    price: float
    price_as_of: str | None
    """Trading day of the price (YYYY-MM-DD); None when derived from
    market cap / shares."""
    market_cap: float
    shares_outstanding: float
    beta: float | None


class AlphaVantageProvider(HttpProvider):
    name = "alpha_vantage"
    BASE_URL = "https://www.alphavantage.co/query"

    def __init__(self, api_key: str, quota: Callable[[], bool] | None = None, **kwargs: Any) -> None:
        """`quota()` is called before each request and returns False when
        today's budget is spent."""
        kwargs.setdefault("min_interval", 1.5)
        super().__init__(**kwargs)
        self._api_key = api_key
        self._quota = quota
        self._overview_available = True

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    def _query(self, function: str, symbol: str) -> dict[str, Any]:
        if not self._api_key:
            raise ProviderError(NO_API_KEY, "alpha_vantage: no API key configured")
        for attempt in range(2):
            if self._quota is not None and not self._quota():
                raise ProviderError(RATE_LIMITED, "alpha_vantage: daily call budget used")
            data = self.get_json(self.BASE_URL, {"function": function, "symbol": symbol, "apikey": self._api_key})
            if not isinstance(data, dict):
                raise ProviderError(INVALID_RESPONSE, f"alpha_vantage: {function} returned {type(data).__name__}")
            note = data.get("Note") or data.get("Information")
            if not note:
                break
            lowered = str(note).lower()
            if "per second" in lowered and attempt == 0:
                self._sleep(BURST_WAIT)  # a burst, not the daily limit: ask once more
                continue
            if "premium" in lowered:
                raise ProviderError(PREMIUM, f"alpha_vantage: {function}: {note}")
            limited = "rate limit" in lowered or "per day" in lowered or "frequency" in lowered
            raise ProviderError(RATE_LIMITED if limited else INVALID_RESPONSE, f"alpha_vantage: {note}")
        if "Error Message" in data:
            raise ProviderError(INVALID_RESPONSE, f"alpha_vantage: {data['Error Message']}")
        return data

    def market_quote(self, ticker: str) -> MarketQuote:
        quote_error: ProviderError | None = None
        try:
            quote = self._query("GLOBAL_QUOTE", ticker).get("Global Quote") or {}
        except ProviderError as exc:
            if exc.reason not in (INVALID_RESPONSE, PREMIUM):
                raise  # no key, the daily limit, or no answer: OVERVIEW would fail the same way
            quote, quote_error = {}, exc
        price = _number(quote.get("05. price"))
        price_as_of = quote.get("07. latest trading day") if price is not None else None

        market_cap = shares = 0.0
        beta: float | None = None
        if self._overview_available:
            try:
                overview = self._query("OVERVIEW", ticker)
            except ProviderError as exc:
                if exc.reason == PREMIUM:
                    self._overview_available = False  # not on this key's plan: don't spend calls on it again
                if price is None:
                    raise quote_error or exc from None
            else:
                market_cap = _number(overview.get("MarketCapitalization")) or 0.0
                shares = _number(overview.get("SharesOutstanding")) or 0.0
                beta = _number(overview.get("Beta"))

        if price is None:
            if not (market_cap and shares):
                raise quote_error or ProviderError(INVALID_RESPONSE, f"alpha_vantage: no price for {ticker}")
            price = market_cap / shares  # undated
        return MarketQuote(price, price_as_of, market_cap, shares, beta)


def _number(value: Any) -> float | None:
    if value in (None, "", "None", "-"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
