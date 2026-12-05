"""
providers/alphavantage.py

Alpha Vantage market data: price (GLOBAL_QUOTE) plus market cap, shares
outstanding and beta (OVERVIEW). Two endpoints are needed because a
price-like field in OVERVIEW (e.g. a moving average) is not today's price.

The free tier allows 25 calls a day, and a quote costs two, so every call
goes through a daily quota that the data store persists across restarts.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from providers.base import INVALID_RESPONSE, NO_API_KEY, RATE_LIMITED, HttpProvider, ProviderError

CALLS_PER_QUOTE = 2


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
        kwargs.setdefault("min_interval", 1.0)
        super().__init__(**kwargs)
        self._api_key = api_key
        self._quota = quota

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    def _query(self, function: str, symbol: str) -> dict[str, Any]:
        if not self._api_key:
            raise ProviderError(NO_API_KEY, "alpha_vantage: no API key configured")
        if self._quota is not None and not self._quota():
            raise ProviderError(RATE_LIMITED, "alpha_vantage: daily call budget used")
        data = self.get_json(self.BASE_URL, {"function": function, "symbol": symbol, "apikey": self._api_key})
        if not isinstance(data, dict):
            raise ProviderError(INVALID_RESPONSE, f"alpha_vantage: {function} returned {type(data).__name__}")
        note = data.get("Note") or data.get("Information")
        if note:
            lowered = str(note).lower()
            limited = "rate limit" in lowered or "per day" in lowered or "frequency" in lowered
            raise ProviderError(RATE_LIMITED if limited else INVALID_RESPONSE, f"alpha_vantage: {note}")
        if "Error Message" in data:
            raise ProviderError(INVALID_RESPONSE, f"alpha_vantage: {data['Error Message']}")
        return data

    def market_quote(self, ticker: str) -> MarketQuote:
        overview = self._query("OVERVIEW", ticker)
        try:
            market_cap = float(overview["MarketCapitalization"])
            shares = float(overview.get("SharesOutstanding") or 0)
        except (KeyError, TypeError, ValueError):
            raise ProviderError(INVALID_RESPONSE, f"alpha_vantage: OVERVIEW for {ticker} has no market cap") from None
        beta = _number(overview.get("Beta"))

        price: float | None = None
        price_as_of: str | None = None
        try:
            quote = self._query("GLOBAL_QUOTE", ticker).get("Global Quote") or {}
            price = _number(quote.get("05. price"))
            price_as_of = quote.get("07. latest trading day") if price is not None else None
        except ProviderError as exc:
            if exc.reason == NO_API_KEY:
                raise
            # The overview still gives a usable (undated) price.
        if price is None:
            if not shares:
                raise ProviderError(INVALID_RESPONSE, f"alpha_vantage: no price for {ticker}")
            price = market_cap / shares
        return MarketQuote(price, price_as_of, market_cap, shares, beta)


def _number(value: Any) -> float | None:
    if value in (None, "", "None", "-"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
