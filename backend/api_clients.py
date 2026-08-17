"""
api_clients.py

External data clients for the SaaS MRR Valuation Modeler backend.

Each client fetches from a live source and falls back to documented,
clearly-flagged synthetic data if the live call fails (missing key, rate
limit, network error, bad ticker/CIK). Every fallback is logged and surfaced
back to the caller (via an `is_demo_data` flag) so the frontend can display
a "demo mode" badge instead of silently showing wrong numbers.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Optional

import requests

logger = logging.getLogger("api_clients")


# ---------------------------------------------------------------------------
# SEC EDGAR
# ---------------------------------------------------------------------------

@dataclass
class FinancialHistory:
    """Annual financial statement history pulled from SEC EDGAR XBRL facts."""

    fiscal_years: list[int]
    revenue: list[float]
    r_and_d: list[float]
    sga: list[float]
    cost_of_revenue: list[float]
    is_demo_data: bool
    demo_reason: Optional[str] = None
    """Why is_demo_data is True, one of: "fetch_failed", "no_usable_facts",
    or None if is_demo_data is False. SEC EDGAR needs no API key, so its
    failure modes are different from Alpha Vantage's (never "no_api_key")."""


class SECEdgarClient:
    """Client for SEC EDGAR's free XBRL `companyfacts` API (no key required)."""

    BASE_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"

    _WANTED_TAGS = {
        "Revenues": "Revenue",
        "RevenueFromContractWithCustomerExcludingAssessedTax": "Revenue",
        "ResearchAndDevelopmentExpense": "R&D",
        "SellingGeneralAndAdministrativeExpense": "SG&A",
        "CostOfRevenue": "CostOfRevenue",
    }

    # How many of the most recent fiscal years to use. SEC's XBRL data
    # quality is materially less reliable further back: early XBRL-mandate
    # years (roughly 2009-2012) often have thinner/inconsistent tagging,
    # and the ASC 606 revenue-recognition standard (effective for fiscal
    # years starting after Dec 15, 2017) caused many filers to switch
    # revenue tags entirely around 2018 -- a company's pre-adoption
    # "Revenues" tag can carry a much narrower scope than its post-adoption
    # "RevenueFromContractWithCustomerExcludingAssessedTax" figure. Limiting
    # to a recent window avoids stitching together numbers that were never
    # meant to be compared, and recent history is also more relevant to a
    # 5-year forward projection than data from 15 years ago regardless.
    _MAX_HISTORY_YEARS = 6

    def __init__(self, user_agent: str) -> None:
        """
        Args:
            user_agent: SEC requires a descriptive User-Agent header
                identifying the requester (e.g. "AppName contact@email.com").
                Requests without one are frequently rejected.
        """
        self._headers = {"User-Agent": user_agent}

    def get_financial_history(self, cik: str) -> FinancialHistory:
        """Fetches annual Revenue, R&D, SG&A, and Cost of Revenue for a CIK.

        Falls back to `_demo_financial_history()` if the request fails or
        the filer has no usable 10-K facts under the tags this client reads.
        """
        url = self.BASE_URL.format(cik=cik.zfill(10))
        try:
            resp = requests.get(url, headers=self._headers, timeout=15)
            resp.raise_for_status()
            facts = resp.json().get("facts", {}).get("us-gaap", {})
        except Exception as exc:  # noqa: BLE001 - broad on purpose, see fallback contract above
            logger.warning("SEC EDGAR fetch failed for CIK %s: %s", cik, exc)
            return self._demo_financial_history(reason="fetch_failed")

        by_year: dict[int, dict[str, float]] = {}
        for tag, label in self._WANTED_TAGS.items():
            for entry in facts.get(tag, {}).get("units", {}).get("USD", []):
                if entry.get("form") == "10-K" and entry.get("fp") == "FY":
                    fy = entry.get("fy")
                    if fy is None:
                        continue
                    by_year.setdefault(fy, {})[label] = entry.get("val")

        if not by_year:
            logger.warning("SEC EDGAR returned no usable facts for CIK %s", cik)
            return self._demo_financial_history(reason="no_usable_facts")

        years = sorted(by_year)
        revenue = [by_year[y].get("Revenue", 0.0) for y in years]

        # Walk backward from the most recent year, truncating history at the
        # first sign of a structural break rather than filtering individual
        # bad points. A real company's revenue essentially never triples+ in
        # a single year, so a cliff of that shape signals a tag-scope or
        # accounting-standard change (e.g. the ASC 606 transition around
        # 2018, which caused many filers to switch revenue tags entirely) --
        # and everything further back from that point is suspect for the
        # same underlying reason, not just the one point adjacent to the
        # cliff. A pointwise check (comparing only immediate neighbors) was
        # tried first and found not to catch a *run* of consecutively bad
        # early years, since each was only mildly different from the next
        # bad one; only the single point right before the jump to good data
        # got flagged. Truncating outward from the most recent reliable
        # point avoids that gap.
        cleaned_years: list[int] = []
        cleaned_revenue: list[float] = []
        last_accepted: Optional[float] = None
        for y, rev in zip(reversed(years), reversed(revenue)):
            if last_accepted is not None and rev > 0 and (last_accepted / rev) > 3.0:
                logger.warning(
                    "Truncating SEC revenue history for CIK %s before FY%s: %.0f is "
                    "implausibly small next to %.0f the following year (%.1fx jump) -- "
                    "likely a tag/scope change rather than a genuine result.",
                    cik,
                    y,
                    rev,
                    last_accepted,
                    last_accepted / rev,
                )
                break
            cleaned_years.append(y)
            cleaned_revenue.append(rev)
            last_accepted = rev

        cleaned_years.reverse()
        cleaned_revenue.reverse()

        # Keep only the most recent N years — more reliable AND more
        # relevant to a forward-looking projection (see _MAX_HISTORY_YEARS).
        if len(cleaned_years) > self._MAX_HISTORY_YEARS:
            cleaned_years = cleaned_years[-self._MAX_HISTORY_YEARS :]
            cleaned_revenue = cleaned_revenue[-self._MAX_HISTORY_YEARS :]

        return FinancialHistory(
            fiscal_years=cleaned_years,
            revenue=cleaned_revenue,
            r_and_d=[by_year[y].get("R&D", 0.0) for y in cleaned_years],
            sga=[by_year[y].get("SG&A", 0.0) for y in cleaned_years],
            cost_of_revenue=[by_year[y].get("CostOfRevenue", 0.0) for y in cleaned_years],
            is_demo_data=False,
        )

    @staticmethod
    def _demo_financial_history(reason: str = "fetch_failed") -> FinancialHistory:
        """Realistic synthetic financials shaped like a mid-growth public SaaS company."""
        years = list(range(2019, 2025))
        return FinancialHistory(
            fiscal_years=years,
            revenue=[362_300_000, 603_500_000, 1_029_000_000, 1_675_100_000, 2_128_400_000, 2_684_000_000],
            r_and_d=[86_100_000, 129_400_000, 220_000_000, 362_000_000, 493_000_000, 610_000_000],
            sga=[190_000_000, 300_000_000, 470_000_000, 690_000_000, 860_000_000, 1_010_000_000],
            cost_of_revenue=[90_600_000, 138_800_000, 226_400_000, 351_800_000, 425_700_000, 520_000_000],
            is_demo_data=True,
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
    price_as_of_date: Optional[str] = None
    """The trading day the price reflects (YYYY-MM-DD), from Alpha
    Vantage's own '07. latest trading day' field. GLOBAL_QUOTE is
    fundamentally a daily-close endpoint, not a true intraday feed — this
    date is what lets the frontend show *how* current the price actually
    is, rather than implying tick-by-tick freshness the free tier doesn't
    provide. None when derived from market_cap/shares (no direct quote
    available) or when using demo data."""
    demo_reason: Optional[str] = None
    """Why is_demo_data is True, one of: "no_api_key", "rate_limited",
    "invalid_response", "request_failed", or None if is_demo_data is False.
    Exists specifically so "demo mode" is never an unexplained black box —
    a rate limit and a missing key look identical to the user otherwise."""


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

    def get_live_price(self, ticker: str) -> tuple[Optional[float], Optional[str]]:
        """Fetches the current/last quoted price via GLOBAL_QUOTE.

        Returns (price, as_of_date). GLOBAL_QUOTE reflects the latest
        *trading day's* close, not a true real-time intraday tick — Alpha
        Vantage's own '07. latest trading day' field says exactly which
        day that is, so callers can surface it instead of implying a
        freshness the free tier doesn't provide.
        """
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
            logger.warning("Alpha Vantage GLOBAL_QUOTE fetch failed: %s", exc)
            return None, None

    def get_market_snapshot(self, ticker: str) -> MarketSnapshot:
        """Fetches market cap, shares outstanding, beta (OVERVIEW) and live price (GLOBAL_QUOTE).

        Falls back to `_demo_market_snapshot()` if no API key is configured
        or any required field is missing — with a `demo_reason` attached so
        "no key configured" and "rate limited" are never indistinguishable
        to the caller.
        """
        if not self._api_key:
            return self._demo_market_snapshot(reason="no_api_key")

        try:
            resp = requests.get(
                self.BASE_URL,
                params={"function": "OVERVIEW", "symbol": ticker, "apikey": self._api_key},
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
            if not data or "MarketCapitalization" not in data:
                note = data.get("Note") or data.get("Information") if isinstance(data, dict) else None
                if note:
                    logger.warning("Alpha Vantage OVERVIEW call failed: %s", note)
                    reason = "rate_limited" if note and "call frequency" in note.lower() else "invalid_response"
                else:
                    reason = "invalid_response"
                return self._demo_market_snapshot(reason=reason)

            market_cap = float(data["MarketCapitalization"])
            shares = float(data.get("SharesOutstanding", 0) or 0)
            beta = float(data.get("Beta", 1.1) or 1.1)

            price, price_as_of_date = self.get_live_price(ticker)
            if price is None:
                # Fell back to deriving price from market cap / shares — this
                # isn't tied to a specific trading day the way GLOBAL_QUOTE
                # is, so no as-of date is attached to it.
                price = market_cap / shares if shares else None
                price_as_of_date = None
            if price is None:
                return self._demo_market_snapshot(reason="invalid_response")

            return MarketSnapshot(
                price=price,
                market_cap=market_cap,
                shares_outstanding=shares,
                beta=beta,
                is_demo_data=False,
                price_as_of_date=price_as_of_date,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Alpha Vantage fetch failed: %s", exc)
            return self._demo_market_snapshot(reason="request_failed")

    @staticmethod
    def _demo_market_snapshot(reason: str = "no_api_key") -> MarketSnapshot:
        return MarketSnapshot(
            price=118.50,
            market_cap=39_500_000_000,
            shares_outstanding=333_000_000,
            beta=1.15,
            is_demo_data=True,
            demo_reason=reason,
        )


# ---------------------------------------------------------------------------
# FRED (risk-free rate)
# ---------------------------------------------------------------------------

class FREDClient:
    """Client for the Federal Reserve Economic Data (FRED) API.

    Pulls the 10-Year Treasury Constant Maturity Rate (series `DGS10`),
    used as the risk-free rate input to CAPM. Requires a free key from
    https://fred.stlouisfed.org/docs/api/api_key.html.
    """

    BASE_URL = "https://api.stlouisfed.org/fred/series/observations"
    SERIES_ID = "DGS10"
    _DEMO_RISK_FREE_RATE = 0.042  # ~ typical recent 10Y yield, used when no key / call fails

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    def get_risk_free_rate(self) -> tuple[float, bool]:
        """Returns (risk_free_rate, is_demo_data).

        `risk_free_rate` is a decimal (e.g. 0.042 for 4.2%), taken from the
        most recent non-missing DGS10 observation. FRED represents missing
        daily observations (holidays/weekends) as the literal string "." —
        this method walks back through recent observations to skip those
        instead of returning garbage.
        """
        if not self._api_key:
            return self._DEMO_RISK_FREE_RATE, True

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
            observations = resp.json().get("observations", [])
            for obs in observations:
                value = obs.get("value")
                if value and value != ".":
                    return round(float(value) / 100.0, 5), False
            logger.warning("FRED returned no usable DGS10 observations.")
            return self._DEMO_RISK_FREE_RATE, True
        except Exception as exc:  # noqa: BLE001
            logger.warning("FRED fetch failed: %s", exc)
            return self._DEMO_RISK_FREE_RATE, True


# ---------------------------------------------------------------------------
# Ticker -> CIK resolution
# ---------------------------------------------------------------------------

class TickerCIKClient:
    """Resolves a stock ticker (e.g. "DDOG") to the 10-digit SEC CIK that
    EDGAR's XBRL API requires, removing the need for the user to look this
    up manually.

    Backed by SEC's own ticker-mapping file, which changes rarely — the
    parsed mapping is cached in-process with a generous TTL rather than
    re-fetched on every request.
    """

    MAPPING_URL = "https://www.sec.gov/files/company_tickers.json"
    _CACHE_TTL_SECONDS = 24 * 60 * 60  # 24 hours

    # Best-effort emergency fallback for a handful of tickers, used only if
    # the live SEC mapping file is unreachable. This is not a substitute for
    # the live fetch — it exists so a transient network failure doesn't
    # fully block resolution for a few common tickers. CIKs below are
    # zero-padded 10-digit SEC identifiers.
    _FALLBACK_MAP = {
        "DDOG": "0001561550",
        "CRM": "0001108524",
        "MSFT": "0000789019",
        "AAPL": "0000320193",
    }

    def __init__(self, user_agent: str) -> None:
        self._headers = {"User-Agent": user_agent}
        self._cache: Optional[dict[str, str]] = None
        self._cached_at: float = 0.0

    def _load_mapping(self) -> dict[str, str]:
        """Returns the full ticker->CIK mapping, fetching and caching it if
        the current cache is missing or stale."""
        now = time.time()
        if self._cache is not None and (now - self._cached_at) < self._CACHE_TTL_SECONDS:
            return self._cache

        try:
            resp = requests.get(self.MAPPING_URL, headers=self._headers, timeout=20)
            resp.raise_for_status()
            raw = resp.json()
            # SEC's file is shaped {"0": {"cik_str": 320193, "ticker": "AAPL", ...}, "1": {...}, ...}
            mapping = {entry["ticker"].upper(): str(entry["cik_str"]).zfill(10) for entry in raw.values()}
            if not mapping:
                raise ValueError("SEC mapping file parsed to zero entries")
            self._cache = mapping
            self._cached_at = now
            return mapping
        except Exception as exc:  # noqa: BLE001
            logger.warning("SEC ticker->CIK mapping fetch failed: %s. Using fallback map.", exc)
            return self._FALLBACK_MAP

    def get_cik(self, ticker: str) -> Optional[str]:
        """Returns the zero-padded 10-digit CIK for a ticker, or None if it
        can't be resolved (caller should fall back to asking the user for a
        manual CIK override)."""
        return self._load_mapping().get(ticker.upper())
