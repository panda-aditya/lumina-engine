"""
api_clients.py

External data clients: SEC EDGAR (financials, balance sheet, shares), Alpha
Vantage (price, market cap, beta), FRED (risk-free rate) and SEC's
ticker -> CIK map.

Each client fetches from a live source and falls back to documented,
clearly-flagged synthetic data if the live call fails (missing key, rate
limit, network error, bad ticker/CIK). Every fallback carries an
`is_demo_data` flag and a specific reason, so the frontend can say *why*
it's showing demo data instead of silently showing wrong numbers.

Failures are logged through `http_utils.describe_error()`, which redacts
API keys: `requests` exceptions embed the full URL, query string included.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import requests

from http_utils import describe_error, install_redaction
from sec_parser import BalanceSheet, FinancialHistory, parse_company_facts

logger = logging.getLogger("api_clients")
install_redaction("api_clients", "urllib3", "requests")

__all__ = [
    "AlphaVantageClient",
    "BalanceSheet",
    "FREDClient",
    "FinancialHistory",
    "MarketSnapshot",
    "SECEdgarClient",
    "TickerCIKClient",
]


# ---------------------------------------------------------------------------
# SEC EDGAR
# ---------------------------------------------------------------------------


class SECEdgarClient:
    """Client for SEC EDGAR's free XBRL `companyfacts` API (no key required).
    Parsing rules live in sec_parser.py."""

    BASE_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"

    def __init__(self, user_agent: str) -> None:
        """
        Args:
            user_agent: SEC requires a descriptive User-Agent header
                identifying the requester (e.g. "AppName contact@email.com").
                Requests without one are frequently rejected.
        """
        self._headers = {"User-Agent": user_agent}

    def get_financial_history(self, cik: str) -> FinancialHistory:
        """Fetches and parses a filer's financials, falling back to
        `demo_financial_history()` if the request fails or the filer has no
        usable annual revenue facts."""
        url = self.BASE_URL.format(cik=cik.zfill(10))
        try:
            resp = requests.get(url, headers=self._headers, timeout=20)
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:  # noqa: BLE001 - broad on purpose, see fallback contract above
            logger.warning("SEC EDGAR fetch failed for CIK %s: %s", cik, describe_error(exc))
            return self.demo_financial_history(reason="fetch_failed")

        history = parse_company_facts(data)
        if history is None or not history.revenue:
            logger.warning("SEC EDGAR returned no usable annual revenue for CIK %s", cik)
            return self.demo_financial_history(reason="no_usable_facts")
        for warning in history.warnings:
            logger.info("CIK %s: %s", cik, warning)
        return history

    @staticmethod
    def demo_financial_history(reason: str = "fetch_failed") -> FinancialHistory:
        """Synthetic financials shaped like a mid-growth public SaaS company,
        scaled to match `AlphaVantageClient.demo_market_snapshot()` so the
        two demo sources always describe the same (fictional) company."""
        revenue = [362.3e6, 603.5e6, 1_029.0e6, 1_675.1e6, 2_128.4e6, 2_684.0e6]
        op_margin = [-0.02, -0.01, -0.02, -0.03, -0.01, 0.02]
        cfo_margin = [0.15, 0.18, 0.25, 0.25, 0.31, 0.32]
        sbc_ratio = [0.12, 0.13, 0.16, 0.21, 0.22, 0.21]
        return FinancialHistory(
            fiscal_years=list(range(2020, 2026)),
            revenue=revenue,
            is_demo_data=True,
            period_ends=[f"{y}-12-31" for y in range(2020, 2026)],
            operating_income=[r * m for r, m in zip(revenue, op_margin, strict=True)],
            operating_cash_flow=[r * m for r, m in zip(revenue, cfo_margin, strict=True)],
            capex=[r * 0.04 for r in revenue],
            stock_based_comp=[r * s for r, s in zip(revenue, sbc_ratio, strict=True)],
            balance_sheet=BalanceSheet(as_of="2025-12-31", cash_and_investments=3.2e9, total_debt=0.75e9),
            diluted_shares=333_000_000,
            shares_as_of="2025-12-31",
            shares_source="sec_diluted",
            company_name="Demo SaaS Co.",
            demo_reason=reason,
        )


# ---------------------------------------------------------------------------
# Alpha Vantage
# ---------------------------------------------------------------------------


@dataclass
class MarketSnapshot:
    """Current market data for a ticker."""

    price: float
    market_cap: float
    shares_outstanding: float
    beta: float
    is_demo_data: bool
    price_as_of_date: str | None = None
    """The trading day the price reflects (YYYY-MM-DD), from Alpha
    Vantage's '07. latest trading day' field. GLOBAL_QUOTE is a daily-close
    endpoint, not an intraday feed — this date tells the user how current
    the price actually is. None when derived from market_cap/shares or when
    using demo data."""
    demo_reason: str | None = None
    """Why is_demo_data is True: "no_api_key", "rate_limited",
    "invalid_response" or "request_failed". None when live."""


class AlphaVantageClient:
    """Client for Alpha Vantage market data.

    Two endpoints are combined because Alpha Vantage splits live price
    (`GLOBAL_QUOTE`) from fundamentals (`OVERVIEW`) — pulling a price-like
    field out of `OVERVIEW` (e.g. a moving average) silently returns a
    stale/wrong number, not today's price.
    """

    BASE_URL = "https://www.alphavantage.co/query"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    def get_live_price(self, ticker: str) -> tuple[float | None, str | None]:
        """Returns (price, as_of_date) from GLOBAL_QUOTE — the latest trading
        day's close, not a real-time tick."""
        if not self._api_key:
            return None, None
        try:
            resp = requests.get(
                self.BASE_URL,
                params={"function": "GLOBAL_QUOTE", "symbol": ticker, "apikey": self._api_key},
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
            quote = data.get("Global Quote", {})
            price_str = quote.get("05. price")
            as_of_date = quote.get("07. latest trading day")
            if not price_str:
                note = data.get("Note") or data.get("Information")
                if note:
                    logger.warning("Alpha Vantage GLOBAL_QUOTE returned no quote: %s", note)
                return None, None
            return float(price_str), as_of_date
        except Exception as exc:  # noqa: BLE001
            logger.warning("Alpha Vantage GLOBAL_QUOTE fetch failed: %s", describe_error(exc))
            return None, None

    def get_market_snapshot(self, ticker: str) -> MarketSnapshot:
        """Fetches market cap, shares outstanding, beta (OVERVIEW) and live
        price (GLOBAL_QUOTE), falling back to `demo_market_snapshot()` with a
        specific `demo_reason` if anything required is missing."""
        if not self._api_key:
            return self.demo_market_snapshot(reason="no_api_key")

        try:
            resp = requests.get(
                self.BASE_URL,
                params={"function": "OVERVIEW", "symbol": ticker, "apikey": self._api_key},
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, dict) or "MarketCapitalization" not in data:
                note = (data.get("Note") or data.get("Information")) if isinstance(data, dict) else None
                if note:
                    logger.warning("Alpha Vantage OVERVIEW call failed: %s", note)
                    lowered = note.lower()
                    reason = "rate_limited" if "frequency" in lowered or "per day" in lowered else "invalid_response"
                else:
                    reason = "invalid_response"
                return self.demo_market_snapshot(reason=reason)

            market_cap = float(data["MarketCapitalization"])
            shares = float(data.get("SharesOutstanding", 0) or 0)
            beta_raw = data.get("Beta")
            beta = float(beta_raw) if beta_raw not in (None, "", "None", "-") else 1.0

            price, price_as_of_date = self.get_live_price(ticker)
            if price is None:
                # Derived from market cap / shares: not tied to a specific
                # trading day, so no as-of date.
                price = market_cap / shares if shares else None
                price_as_of_date = None
            if price is None:
                return self.demo_market_snapshot(reason="invalid_response")

            return MarketSnapshot(
                price=price,
                market_cap=market_cap,
                shares_outstanding=shares,
                beta=beta,
                is_demo_data=False,
                price_as_of_date=price_as_of_date,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Alpha Vantage fetch failed: %s", describe_error(exc))
            return self.demo_market_snapshot(reason="request_failed")

    @staticmethod
    def demo_market_snapshot(reason: str = "no_api_key") -> MarketSnapshot:
        return MarketSnapshot(
            price=118.50,
            market_cap=118.50 * 333_000_000,
            shares_outstanding=333_000_000,
            beta=1.15,
            is_demo_data=True,
            demo_reason=reason,
        )


# ---------------------------------------------------------------------------
# FRED (risk-free rate)
# ---------------------------------------------------------------------------


class FREDClient:
    """Client for FRED. Pulls the 10-Year Treasury Constant Maturity Rate
    (series `DGS10`), used as the risk-free rate in CAPM. Requires a free
    key from https://fred.stlouisfed.org/docs/api/api_key.html."""

    BASE_URL = "https://api.stlouisfed.org/fred/series/observations"
    SERIES_ID = "DGS10"
    DEMO_RISK_FREE_RATE = 0.042  # ~ a typical recent 10Y yield, used when no key / call fails

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    def get_risk_free_rate(self) -> tuple[float, bool]:
        """Returns (risk_free_rate, is_demo_data). The rate is a decimal
        (0.042 = 4.2%) from the most recent non-missing DGS10 observation —
        FRED marks missing days (holidays/weekends) with the string "."."""
        if not self._api_key:
            return self.DEMO_RISK_FREE_RATE, True

        try:
            resp = requests.get(
                self.BASE_URL,
                params={
                    "series_id": self.SERIES_ID,
                    "api_key": self._api_key,
                    "file_type": "json",
                    "sort_order": "desc",
                    "limit": 10,
                },
                timeout=15,
            )
            resp.raise_for_status()
            for obs in resp.json().get("observations", []):
                value = obs.get("value")
                if value and value != ".":
                    return round(float(value) / 100.0, 5), False
            logger.warning("FRED returned no usable DGS10 observations.")
            return self.DEMO_RISK_FREE_RATE, True
        except Exception as exc:  # noqa: BLE001
            logger.warning("FRED fetch failed: %s", describe_error(exc))
            return self.DEMO_RISK_FREE_RATE, True


# ---------------------------------------------------------------------------
# Ticker -> CIK resolution
# ---------------------------------------------------------------------------


class TickerCIKClient:
    """Resolves a stock ticker (e.g. "DDOG") to the 10-digit SEC CIK that
    EDGAR's XBRL API requires.

    Backed by SEC's own ticker-mapping file, cached in-process for 24 hours.
    """

    MAPPING_URL = "https://www.sec.gov/files/company_tickers.json"
    _CACHE_TTL_SECONDS = 24 * 60 * 60

    # Best-effort emergency fallback, used only if the live SEC mapping file
    # is unreachable, so a transient failure doesn't block a few common tickers.
    _FALLBACK_MAP = {
        "DDOG": "0001561550",
        "CRM": "0001108524",
        "MSFT": "0000789019",
        "AAPL": "0000320193",
        "NVDA": "0001045810",
        "WMT": "0000104169",
    }

    def __init__(self, user_agent: str) -> None:
        self._headers = {"User-Agent": user_agent}
        self._cache: dict[str, str] | None = None
        self._cached_at: float = 0.0

    def _load_mapping(self) -> dict[str, str]:
        now = time.time()
        if self._cache is not None and (now - self._cached_at) < self._CACHE_TTL_SECONDS:
            return self._cache

        try:
            resp = requests.get(self.MAPPING_URL, headers=self._headers, timeout=20)
            resp.raise_for_status()
            raw = resp.json()
            # Shaped {"0": {"cik_str": 320193, "ticker": "AAPL", ...}, ...}
            mapping = {entry["ticker"].upper(): str(entry["cik_str"]).zfill(10) for entry in raw.values()}
            if not mapping:
                raise ValueError("SEC mapping file parsed to zero entries")
            self._cache = mapping
            self._cached_at = now
            return mapping
        except Exception as exc:  # noqa: BLE001
            logger.warning("SEC ticker->CIK mapping fetch failed (%s); using fallback map.", describe_error(exc))
            return self._FALLBACK_MAP

    def get_cik(self, ticker: str) -> str | None:
        """Zero-padded 10-digit CIK for a ticker, or None if unresolvable."""
        return self._load_mapping().get(ticker.upper())
