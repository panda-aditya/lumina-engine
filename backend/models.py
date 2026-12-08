"""
models.py

Data types shared by the data layer and the valuation service. Financial
history types live in sec_parser.py (they are what the parser produces)
and are re-exported here so callers have one import location.
"""

from __future__ import annotations

from dataclasses import dataclass

from sec_parser import BalanceSheet, FinancialHistory

__all__ = ["BalanceSheet", "FinancialHistory", "MarketSnapshot"]


@dataclass
class MarketSnapshot:
    """Current market data for a ticker."""

    price: float
    market_cap: float
    shares_outstanding: float
    beta: float
    is_demo_data: bool
    price_as_of_date: str | None = None
    """The trading day the price reflects (YYYY-MM-DD). Alpha Vantage's
    GLOBAL_QUOTE is a daily-close endpoint, not an intraday feed, so this
    tells the user how current the price is. None when the price was
    derived from market cap / shares, or for demo data."""
    demo_reason: str | None = None
    """Why is_demo_data is True: "no_api_key", "rate_limited",
    "invalid_response" or "request_failed". None when live."""
    stale_reason: str | None = None
    """Set when this is stored (real) data that a refresh just failed to
    update, e.g. "rate_limited". The valuation reports it as a data note."""
    beta_is_default: bool = False
    """True when no beta could be measured (under three years of monthly
    prices, or none from the provider) and 1.0 stands in for it. Reported as
    a data note."""
