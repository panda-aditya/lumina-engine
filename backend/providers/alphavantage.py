"""
providers/alphavantage.py

Alpha Vantage market data. For each ticker:

1. TIME_SERIES_MONTHLY_ADJUSTED: the latest close (when it is from the
   last few days) and the beta, the slope of the stock's monthly returns
   on the S&P 500's (SPY, fetched once a day) over the last five years.
2. GLOBAL_QUOTE, for the price when the monthly series has no recent close.
3. OVERVIEW (market cap, shares outstanding, beta), only while no beta has
   been measured; a free key gets "This is a premium endpoint" from it.

An endpoint that answers "premium endpoint" isn't asked again by this
provider. Without a beta the valuation uses 1.0, and without a market share
count the latest filing's, each with a data note.

The free tier allows 25 calls a day and one a second, so every call goes
through a daily quota that the data store persists across restarts, and
calls are spaced 1.5 s apart. With the monthly series a ticker costs one
call, plus one a day for SPY.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import numpy as np

from providers.base import INVALID_RESPONSE, NO_API_KEY, RATE_LIMITED, HttpProvider, ProviderError

PREMIUM = "premium_endpoint"
"""ProviderError reason: the endpoint needs a paid plan."""

BURST_WAIT = 2.0
"""Seconds to wait after a "more than one call a second" answer before
asking once more."""

MARKET_PROXY = "SPY"
BETA_MONTHS = 60
MIN_BETA_MONTHS = 36
MONTHLY_PRICE_MAX_AGE = timedelta(days=5)
"""The monthly series' latest close is used as the price when it is at
most this old (a weekend plus a holiday); otherwise GLOBAL_QUOTE is asked."""

MonthlyClose = tuple[str, float, float]
"""(trading day YYYY-MM-DD, close, adjusted close)"""


@dataclass(frozen=True)
class MarketQuote:
    price: float
    price_as_of: str | None
    """Trading day of the price (YYYY-MM-DD); None when derived from
    market cap / shares."""
    market_cap: float
    shares_outstanding: float
    beta: float | None


def monthly_returns(closes: Sequence[MonthlyClose]) -> dict[str, float]:
    """YYYY-MM -> return over that month, from adjusted closes (dividends
    and splits included), for consecutive months only. The latest month is
    left out: it is normally still in progress."""
    by_month = {day[:7]: adjusted for day, _, adjusted in sorted(closes) if adjusted > 0}
    months = sorted(by_month)[:-1]
    out = {}
    for previous, current in zip(months, months[1:], strict=False):
        year, month = int(previous[:4]), int(previous[5:7])
        following = f"{year + month // 12:04d}-{month % 12 + 1:02d}"
        if current == following:
            out[current] = by_month[current] / by_month[previous] - 1.0
    return out


def monthly_beta(stock: Sequence[MonthlyClose], market: Sequence[MonthlyClose]) -> float | None:
    """The slope of the stock's monthly returns on the market's over the
    last BETA_MONTHS months both have; None with fewer than
    MIN_BETA_MONTHS (a recent listing)."""
    stock_returns, market_returns = monthly_returns(stock), monthly_returns(market)
    months = sorted(set(stock_returns) & set(market_returns))[-BETA_MONTHS:]
    if len(months) < MIN_BETA_MONTHS:
        return None
    s = np.array([stock_returns[m] for m in months])
    m = np.array([market_returns[m] for m in months])
    variance = float(np.var(m))
    if variance <= 0.0:
        return None
    return float(np.mean((s - s.mean()) * (m - m.mean())) / variance)


class AlphaVantageProvider(HttpProvider):
    name = "alpha_vantage"
    BASE_URL = "https://www.alphavantage.co/query"

    def __init__(
        self,
        api_key: str,
        quota: Callable[[], bool] | None = None,
        *,
        monthly: bool = True,
        today: Callable[[], date] | None = None,
        **kwargs: Any,
    ) -> None:
        """`quota()` is called before each request and returns False when
        today's budget is spent. `monthly=False` skips the monthly series
        (price from GLOBAL_QUOTE, beta from OVERVIEW)."""
        kwargs.setdefault("min_interval", 1.5)
        super().__init__(**kwargs)
        self._api_key = api_key
        self._quota = quota
        self._monthly_available = monthly
        self._overview_available = True
        self._today = today or (lambda: datetime.now(UTC).date())
        self._market: tuple[date, list[MonthlyClose]] | None = None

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
            # Every one of these notes advertises the "premium plans", so the
            # limits are recognised first.
            if any(word in lowered for word in ("rate limit", "per day", "per second", "frequency")):
                raise ProviderError(RATE_LIMITED, f"alpha_vantage: {note}")
            if "premium endpoint" in lowered:
                raise ProviderError(PREMIUM, f"alpha_vantage: {function}: {note}")
            raise ProviderError(INVALID_RESPONSE, f"alpha_vantage: {note}")
        if "Error Message" in data:
            raise ProviderError(INVALID_RESPONSE, f"alpha_vantage: {data['Error Message']}")
        return data

    def monthly_closes(self, symbol: str) -> list[MonthlyClose]:
        """The monthly series, oldest first."""
        data = self._query("TIME_SERIES_MONTHLY_ADJUSTED", symbol)
        series = data.get("Monthly Adjusted Time Series")
        if not isinstance(series, dict) or not series:
            raise ProviderError(INVALID_RESPONSE, f"alpha_vantage: no monthly series for {symbol}")
        rows = []
        for day, row in series.items():
            close = _number(row.get("4. close")) if isinstance(row, dict) else None
            adjusted = _number(row.get("5. adjusted close")) if isinstance(row, dict) else None
            if close and adjusted and close > 0 and adjusted > 0:
                rows.append((str(day), close, adjusted))
        if not rows:
            raise ProviderError(INVALID_RESPONSE, f"alpha_vantage: no usable monthly closes for {symbol}")
        return sorted(rows)

    def _market_closes(self) -> list[MonthlyClose] | None:
        """SPY's monthly series, fetched at most once a day; None when it
        can't be had (the price is still usable without a beta)."""
        today = self._today()
        if self._market is None or self._market[0] != today:
            try:
                self._market = (today, self.monthly_closes(MARKET_PROXY))
            except ProviderError:
                return None
        return self._market[1]

    def _monthly(self, ticker: str) -> list[MonthlyClose]:
        """The ticker's monthly series, or [] when this key can't have it."""
        if not self._monthly_available:
            return []
        try:
            return self.monthly_closes(ticker)
        except ProviderError as exc:
            if exc.reason == PREMIUM:
                self._monthly_available = False  # not on this key's plan: don't spend calls on it again
            elif exc.reason in (NO_API_KEY, RATE_LIMITED):
                raise  # GLOBAL_QUOTE would fail the same way
            return []

    def market_quote(self, ticker: str) -> MarketQuote:
        price: float | None = None
        price_as_of: str | None = None
        beta: float | None = None
        history = self._monthly(ticker)
        if history:
            day, close, _ = history[-1]
            if self._today() - date.fromisoformat(day) <= MONTHLY_PRICE_MAX_AGE:
                price, price_as_of = close, day
            market = self._market_closes()
            beta = monthly_beta(history, market) if market else None

        quote_error: ProviderError | None = None
        if price is None:
            try:
                quote = self._query("GLOBAL_QUOTE", ticker).get("Global Quote") or {}
            except ProviderError as exc:
                if exc.reason not in (INVALID_RESPONSE, PREMIUM):
                    raise  # no key, the daily limit, or no answer: OVERVIEW would fail the same way
                quote, quote_error = {}, exc
            price = _number(quote.get("05. price"))
            price_as_of = quote.get("07. latest trading day") if price is not None else None

        market_cap = shares = 0.0
        if self._overview_available and (beta is None or price is None):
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
                beta = beta if beta is not None else _number(overview.get("Beta"))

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
