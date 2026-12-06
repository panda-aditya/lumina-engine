"""
data_service.py

The API's read path: a valuation's financials, market data and risk-free
rate, served from the point-in-time store (store/repository.py).

- Data the store holds is served from it: no vendor call.
- Data the store has never held (a ticker nobody has looked up yet) is
  fetched once and stored (write-through).
- Stale data is refreshed during a request only if `refresh_on_request` is
  set: the default without the scheduler, off when the scheduler keeps the
  store fresh.
- A failed refresh leaves the stored data in place and the response says
  so. Demo data is used only when nothing was ever stored and the fetch
  fails.

Failed vendor attempts are remembered for `FAILURE_BACKOFF` seconds, so a
burst of slider changes doesn't hammer a vendor that is down or out of
quota. Parsed financial histories are cached in memory, keyed by when the
company's facts were fetched, so a warm request does no parsing.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from cache import TTLCache
from demo_data import DEMO_RISK_FREE_RATE, demo_financial_history, demo_market_snapshot
from erp import ERP_SERIES, NOWCAST_SERIES, ErpEstimate, load_nowcast, nowcast
from http_utils import install_redaction
from jobs.ingest import (
    MACRO_MAX_AGE,
    MARKET_MAX_AGE,
    SEC_MAX_AGE,
    TICKER_MAP_MAX_AGE,
    Providers,
    is_stale,
    refresh_company,
    refresh_erp,
    refresh_macro,
    refresh_market,
    refresh_ticker_map,
    resolve_cik,
    utcnow,
)
from models import FinancialHistory, MarketSnapshot
from providers.alphavantage import AlphaVantageProvider
from providers.base import NO_API_KEY, NOT_FOUND, ProviderError
from sec_parser import parse_company_facts
from sentiment import REGIME_HISTORY_START, REGIME_SERIES, RegimeValue
from store.repository import Repository

logger = logging.getLogger("data_service")
install_redaction("data_service")

RISK_FREE_SERIES = "DGS10"
FAILURE_BACKOFF = 30.0
PARSED_TTL = 6 * 60 * 60


@dataclass
class ExternalData:
    financials: FinancialHistory
    market: MarketSnapshot
    risk_free_rate: float
    risk_free_rate_is_demo: bool
    regime: tuple[RegimeValue, ...] = ()
    erp: ErpEstimate | None = None


class DataService:
    def __init__(
        self,
        repo: Repository,
        providers: Providers,
        *,
        refresh_on_request: bool,
        now: Callable[[], datetime] = utcnow,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.repo = repo
        self.providers = providers
        self.refresh_on_request = refresh_on_request
        self._now = now
        self._failures: TTLCache[str | None] = TTLCache(max_entries=1024, clock=clock)
        self._parsed: TTLCache[FinancialHistory | None] = TTLCache(max_entries=256, clock=clock)
        self._executor = ThreadPoolExecutor(max_workers=8, thread_name_prefix="data")

    # -- refresh policy ------------------------------------------------------

    def _needs_fetch(self, fetched_at: datetime | None, max_age: timedelta) -> bool:
        if fetched_at is None:
            return True  # never stored: always fetched once
        return self.refresh_on_request and is_stale(fetched_at, max_age, self._now())

    def _attempt(self, key: str, needed: Callable[[], bool], refresh: Callable[[], object]) -> str | None:
        """Runs `refresh` if it's still needed and no attempt failed in the
        last FAILURE_BACKOFF seconds. Returns None on success (or when no
        longer needed), else the failure reason. Concurrent requests for
        the same key share one attempt."""

        def attempt() -> str | None:
            if not needed():
                return None  # another request refreshed it while this one waited
            try:
                refresh()
                return None
            except ProviderError as exc:
                logger.warning("Refreshing %s failed: %s", key, exc)
                return exc.reason

        return self._failures.get_or_load(key, attempt, lambda reason: FAILURE_BACKOFF if reason else 0)

    @staticmethod
    def _configured(provider: object) -> bool:
        return bool(getattr(provider, "configured", True))

    # -- sources ---------------------------------------------------------------

    def resolve_cik(self, ticker: str) -> str | None:
        ticker = ticker.upper()
        cik = self.repo.cik_for(ticker)
        if cik is None:
            # Unknown ticker: refresh the map if it's missing or (when allowed) old.
            self._attempt(
                "ticker_map",
                lambda: self._needs_fetch(self.repo.ticker_map_fetched_at(), TICKER_MAP_MAX_AGE),
                lambda: refresh_ticker_map(self.repo, self.providers.sec, self._now()),
            )
            cik = resolve_cik(self.repo, ticker)
        return cik

    def financials(self, cik: str) -> FinancialHistory:
        cik = cik.zfill(10)

        def needed() -> bool:
            record = self.repo.company(cik)
            return self._needs_fetch(record.facts_fetched_at if record else None, SEC_MAX_AGE)

        reason = None
        if needed():
            reason = self._attempt(
                f"sec:{cik}", needed, lambda: refresh_company(self.repo, self.providers.sec, cik, self._now())
            )
        record = self.repo.company(cik)
        if record is None:
            # SEC answers 404 for filers with no XBRL financial data.
            return demo_financial_history(reason="no_usable_facts" if reason == NOT_FOUND else "fetch_failed")
        history = self._parsed.get_or_load(
            (cik, record.facts_fetched_at), lambda: self._parse(cik), lambda h: PARSED_TTL if h else 0
        )
        if history is None or not history.revenue:
            return demo_financial_history(reason="no_usable_facts")
        return history

    def financials_as_of(self, cik: str, as_of: date) -> FinancialHistory | None:
        """What the filings said on `as_of` (only facts filed by then), from
        the store alone. For backtests; never calls a vendor."""
        data = self.repo.company_facts(cik, as_of=as_of)
        return parse_company_facts(data) if data else None

    def _parse(self, cik: str) -> FinancialHistory | None:
        data = self.repo.company_facts(cik)
        history = parse_company_facts(data) if data else None
        if history is not None:
            for warning in history.warnings:
                logger.info("CIK %s: %s", cik, warning)
        return history

    def market(self, ticker: str, market_key: str | None = None) -> MarketSnapshot:
        """`market_key`: a visitor's own Alpha Vantage key, used for this
        call only (it isn't stored, logged or counted against the server's
        daily budget). The quote it fetches is stored like any other."""
        ticker = ticker.upper()
        provider = AlphaVantageProvider(market_key) if market_key else self.providers.market

        def needed() -> bool:
            snapshot = self.repo.latest_market_snapshot(ticker)
            return self._needs_fetch(snapshot.fetched_at if snapshot else None, MARKET_MAX_AGE)

        reason = None
        if needed():
            if not self._configured(provider):
                reason = NO_API_KEY  # don't attempt (or log) a call that can't succeed
            else:
                reason = self._attempt(
                    f"market:{ticker}:{'visitor' if market_key else 'server'}",
                    needed,
                    lambda: refresh_market(self.repo, provider, ticker, self._now()),
                )
        snapshot = self.repo.latest_market_snapshot(ticker)
        if snapshot is None:
            return demo_market_snapshot(reason="invalid_response" if reason in (None, NOT_FOUND) else reason)
        shares = snapshot.shares_outstanding or 0.0
        return MarketSnapshot(
            price=snapshot.price,
            market_cap=snapshot.market_cap if snapshot.market_cap else snapshot.price * shares,
            shares_outstanding=shares,
            beta=snapshot.beta if snapshot.beta is not None else 1.0,
            beta_is_default=snapshot.beta is None,
            is_demo_data=False,
            price_as_of_date=snapshot.price_as_of,
            stale_reason=reason,
        )

    def risk_free_rate(self) -> tuple[float, bool]:
        """(rate as a decimal, is_demo)."""

        def needed() -> bool:
            return self._needs_fetch(self.repo.series_fetched_at(RISK_FREE_SERIES), MACRO_MAX_AGE)

        if needed() and self._configured(self.providers.fred):
            self._attempt(
                f"macro:{RISK_FREE_SERIES}",
                needed,
                lambda: refresh_macro(self.repo, self.providers.fred, RISK_FREE_SERIES, self._now()),
            )
        observation = self.repo.latest_observation(RISK_FREE_SERIES)
        if observation is None:
            return DEMO_RISK_FREE_RATE, True
        return round(observation.value / 100.0, 5), False  # DGS10 is in percent

    def market_regime(self) -> tuple[RegimeValue, ...]:
        """The latest credit spread, VIX and yield curve with their history
        since 2009 (context for the reader; they don't change the model)."""
        out = []
        for series_id, *_ in REGIME_SERIES:

            def needed(sid: str = series_id) -> bool:
                return self._needs_fetch(self.repo.series_fetched_at(sid), MACRO_MAX_AGE)

            if needed() and self._configured(self.providers.fred):

                def refresh(sid: str = series_id) -> int:
                    return refresh_macro(self.repo, self.providers.fred, sid, self._now())

                self._attempt(f"macro:{series_id}", needed, refresh)
            history = self.repo.observation_history(series_id, REGIME_HISTORY_START)
            if history:
                day, value = history[-1]
                out.append(RegimeValue(series_id, value, day, sorted(v for _, v in history)))
        return tuple(out)

    def equity_risk_premium(self) -> ErpEstimate | None:
        """Damodaran's latest implied ERP, moved by the changes since it was
        published in the series `erp.NOWCAST_SERIES` (which `market_regime`
        and `risk_free_rate` keep fresh). None when none is stored."""
        damodaran = self.providers.damodaran

        def needed() -> bool:
            return self._needs_fetch(self.repo.series_fetched_at(ERP_SERIES), MACRO_MAX_AGE)

        if damodaran is not None and needed():
            self._attempt(f"macro:{ERP_SERIES}", needed, lambda: refresh_erp(self.repo, damodaran, self._now()))
        published = self.repo.latest_observation(ERP_SERIES)
        if published is None:
            return None
        at_publication, latest = {}, {}
        for series_id in NOWCAST_SERIES:
            before = self.repo.observation_on(series_id, published.date)
            current = self.repo.latest_observation(series_id)
            if before is not None and current is not None:
                at_publication[series_id] = before
                latest[series_id] = (current.date, current.value)
        return nowcast(
            published.value, published.date, at_publication, latest, load_nowcast(), today=self._now().date()
        )

    def load(self, ticker: str, cik: str, market_key: str | None = None) -> ExternalData:
        """All sources, concurrently (only first-time fetches are slow)."""
        financials = self._executor.submit(self.financials, cik)
        market = self._executor.submit(self.market, ticker, market_key)
        regime = self._executor.submit(self.market_regime)
        rate, rate_is_demo = self.risk_free_rate()
        regime_values = regime.result()
        return ExternalData(
            financials.result(), market.result(), rate, rate_is_demo, regime_values, self.equity_risk_premium()
        )
