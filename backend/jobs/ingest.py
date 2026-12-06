"""
jobs/ingest.py

Ingestion: vendor data -> point-in-time store. The API reads only from the
store, so this is the only place (besides a first request for data the
store has never held) that calls vendors.

Each source is a separate job, recorded in the `ingestion_runs` table:
- ticker_map: SEC's ticker -> CIK file (daily)
- sec: companyfacts for each ticker's company (daily; new filings add rows)
- market: Alpha Vantage price, market cap, shares and beta. The free tier
  allows 25 calls a day at 2 calls per ticker, so tickers are refreshed
  oldest-first until the day's budget is used.
- macro: FRED series (the 10-year Treasury yield)

Items fetched recently are skipped unless --force is given, so running the
job twice in a row costs nothing.

Usage (from backend/, venv active):
    python -m jobs.ingest                    # universe.txt + tickers already in the store
    python -m jobs.ingest AAPL MSFT          # specific tickers
    python -m jobs.ingest --only sec macro   # specific sources
    python -m jobs.ingest --force            # ignore freshness
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from erp import ERP_SERIES
from http_utils import install_redaction
from providers.alphavantage import AlphaVantageProvider
from providers.base import NO_API_KEY, RATE_LIMITED, ProviderError
from providers.damodaran import DamodaranProvider
from providers.fred import FREDProvider
from providers.sec import SECProvider
from settings import Settings
from store.repository import Repository, StoredSnapshot

logger = logging.getLogger("jobs.ingest")
install_redaction("jobs.ingest")

TICKER_MAP_MAX_AGE = timedelta(hours=24)
# Slightly under a day, so a daily job always refreshes.
SEC_MAX_AGE = timedelta(hours=20)
MARKET_MAX_AGE = timedelta(hours=12)
MACRO_MAX_AGE = timedelta(hours=12)

# FRED series -> publication lag in days (when an observation becomes public).
MACRO_SERIES: dict[str, int] = {"DGS10": 1, "BAA10Y": 1, "VIXCLS": 1, "T10Y2Y": 1}
ERP_LAG_DAYS = 3
MACRO_HISTORY_START = "2000-01-01"
# Re-request a few recent days on each run, in case late values arrive.
MACRO_OVERLAP = timedelta(days=10)

SOURCES = ("sec", "market", "macro")

# Used only if SEC's ticker map has never been fetched, so a first run
# without network access to sec.gov can still resolve common tickers.
FALLBACK_TICKER_MAP: dict[str, tuple[str, str]] = {
    "AAPL": ("0000320193", "Apple Inc."),
    "MSFT": ("0000789019", "Microsoft Corp"),
    "NVDA": ("0001045810", "NVIDIA Corp"),
    "WMT": ("0000104169", "Walmart Inc."),
    "DDOG": ("0001561550", "Datadog, Inc."),
    "CRM": ("0001108524", "Salesforce, Inc."),
}

ALPHA_VANTAGE = "alpha_vantage"


def utcnow() -> datetime:
    return datetime.now(UTC)


def is_stale(fetched_at: datetime | None, max_age: timedelta, now: datetime) -> bool:
    return fetched_at is None or now - fetched_at >= max_age


@dataclass
class Providers:
    sec: SECProvider
    market: AlphaVantageProvider
    fred: FREDProvider
    damodaran: DamodaranProvider | None = None

    @classmethod
    def from_settings(cls, settings: Settings, repo: Repository, now: Callable[[], datetime] = utcnow) -> Providers:
        def alpha_vantage_quota() -> bool:
            return repo.try_consume_call(ALPHA_VANTAGE, now().date(), settings.alpha_vantage_daily_limit)

        return cls(
            sec=SECProvider(settings.sec_user_agent),
            market=AlphaVantageProvider(settings.alpha_vantage_api_key, quota=alpha_vantage_quota),
            fred=FREDProvider(settings.fred_api_key),
            damodaran=DamodaranProvider(),
        )


# --- Single-item refreshes (also used by the request path) -------------------


def refresh_ticker_map(repo: Repository, sec: SECProvider, now: datetime) -> int:
    return repo.replace_ticker_map(sec.ticker_map(), now)


def resolve_cik(repo: Repository, ticker: str) -> str | None:
    cik = repo.cik_for(ticker)
    if cik is None and repo.ticker_map_fetched_at() is None:
        cik = FALLBACK_TICKER_MAP.get(ticker.upper(), (None, None))[0]
    return cik


def refresh_company(repo: Repository, sec: SECProvider, cik: str, now: datetime) -> int:
    """Fetches and stores a company's facts; returns the number of new facts."""
    return repo.store_company_facts(cik, sec.company_facts(cik), now)


def refresh_market(repo: Repository, market: AlphaVantageProvider, ticker: str, now: datetime) -> StoredSnapshot:
    quote = market.market_quote(ticker)
    repo.add_market_snapshot(
        ticker,
        now,
        price=quote.price,
        price_as_of=quote.price_as_of,
        market_cap=quote.market_cap,
        shares_outstanding=quote.shares_outstanding,
        beta=quote.beta,
        source=ALPHA_VANTAGE,
    )
    snapshot = repo.latest_market_snapshot(ticker)
    assert snapshot is not None
    return snapshot


def refresh_macro(repo: Repository, fred: FREDProvider, series_id: str, now: datetime) -> int:
    latest = repo.latest_observation(series_id)
    start = (datetime.fromisoformat(latest.date) - MACRO_OVERLAP).date().isoformat() if latest else MACRO_HISTORY_START
    observations = fred.observations(series_id, start=start)
    return repo.upsert_observations(
        series_id, observations, source="fred", fetched_at=now, publication_lag_days=MACRO_SERIES.get(series_id, 1)
    )


def refresh_erp(repo: Repository, damodaran: DamodaranProvider, now: datetime) -> int:
    """Damodaran's monthly implied ERP; each month's figure is posted in the
    first days of that month."""
    return repo.upsert_observations(
        ERP_SERIES, damodaran.implied_erp(), source="damodaran", fetched_at=now, publication_lag_days=ERP_LAG_DAYS
    )


# --- Jobs ----------------------------------------------------------------------


@dataclass
class JobResult:
    job: str
    ok: int = 0
    failed: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)
    note: str | None = None

    @property
    def status(self) -> str:
        if self.failed and not self.ok:
            return "failed"
        if self.failed:
            return "partial"
        return "ok"

    def fail(self, item: str, exc: Exception) -> None:
        self.failed += 1
        self.errors.append(f"{item}: {exc}")
        logger.warning("%s: %s failed: %s", self.job, item, exc)

    def summary(self) -> str:
        parts = [f"{self.ok} ok", f"{self.failed} failed", f"{self.skipped} skipped"]
        if self.note:
            parts.append(self.note)
        return ", ".join(parts)


def _record(repo: Repository, job: str, now: Callable[[], datetime], run: Callable[[JobResult], None]) -> JobResult:
    result = JobResult(job)
    run_id = repo.start_run(job, now())
    try:
        run(result)
    except Exception as exc:  # noqa: BLE001 - a job must always record how it ended
        result.fail("job", exc)
    detail = "; ".join([*([result.note] if result.note else []), *result.errors[:5]]) or None
    repo.finish_run(run_id, now(), result.status, result.ok, result.failed, detail)
    logger.info("%s: %s", job, result.summary())
    return result


def run_ingestion(
    repo: Repository,
    providers: Providers,
    tickers: Sequence[str],
    *,
    ciks: Sequence[str] = (),
    only: Iterable[str] = SOURCES,
    force: bool = False,
    now: Callable[[], datetime] = utcnow,
) -> list[JobResult]:
    sources = set(only)
    unknown = sources - set(SOURCES)
    if unknown:
        raise ValueError(f"Unknown sources: {sorted(unknown)}")
    tickers = list(dict.fromkeys(t.upper() for t in tickers))
    results: list[JobResult] = []

    if "sec" in sources:

        def ticker_map(result: JobResult) -> None:
            if not force and not is_stale(repo.ticker_map_fetched_at(), TICKER_MAP_MAX_AGE, now()):
                result.skipped += 1
                return
            try:
                result.note = f"{refresh_ticker_map(repo, providers.sec, now())} tickers"
                result.ok += 1
            except ProviderError as exc:
                result.fail("company_tickers.json", exc)

        results.append(_record(repo, "ticker_map", now, ticker_map))

        def companies(result: JobResult) -> None:
            by_cik = {cik.zfill(10): cik.zfill(10) for cik in ciks}  # cik -> label for errors
            for ticker in tickers:
                cik = resolve_cik(repo, ticker)
                if cik is None:
                    result.fail(ticker, ValueError("not in SEC's ticker map"))
                else:
                    by_cik[cik] = ticker
            for cik, ticker in by_cik.items():
                record = repo.company(cik)
                if not force and not is_stale(record.facts_fetched_at if record else None, SEC_MAX_AGE, now()):
                    result.skipped += 1
                    continue
                try:
                    refresh_company(repo, providers.sec, cik, now())
                    result.ok += 1
                except ProviderError as exc:
                    result.fail(ticker, exc)

        results.append(_record(repo, "sec", now, companies))

    if "market" in sources:

        def market(result: JobResult) -> None:
            def age_key(ticker: str) -> datetime:
                snapshot = repo.latest_market_snapshot(ticker)
                return snapshot.fetched_at if snapshot else datetime.min.replace(tzinfo=UTC)

            for i, ticker in enumerate(sorted(tickers, key=age_key)):  # missing and oldest first
                snapshot = repo.latest_market_snapshot(ticker)
                if not force and not is_stale(snapshot.fetched_at if snapshot else None, MARKET_MAX_AGE, now()):
                    result.skipped += 1
                    continue
                try:
                    refresh_market(repo, providers.market, ticker, now())
                    result.ok += 1
                except ProviderError as exc:
                    if exc.reason in (NO_API_KEY, RATE_LIMITED):
                        # Nothing else will succeed today; the rest wait for the next run.
                        remaining = len(tickers) - i
                        result.skipped += remaining
                        result.note = f"stopped: {exc.reason} ({remaining} tickers left)"
                        logger.info("market: %s; %d tickers left for the next run", exc.reason, remaining)
                        return
                    result.fail(ticker, exc)

        results.append(_record(repo, "market", now, market))

    if "macro" in sources:

        def macro(result: JobResult) -> None:
            for series_id in MACRO_SERIES:
                if not force and not is_stale(repo.series_fetched_at(series_id), MACRO_MAX_AGE, now()):
                    result.skipped += 1
                    continue
                try:
                    refresh_macro(repo, providers.fred, series_id, now())
                    result.ok += 1
                except ProviderError as exc:
                    if exc.reason == NO_API_KEY:
                        result.skipped += 1
                        result.note = "stopped: no_api_key"
                        return
                    result.fail(series_id, exc)
            damodaran = providers.damodaran
            if damodaran is not None:
                if not force and not is_stale(repo.series_fetched_at(ERP_SERIES), MACRO_MAX_AGE, now()):
                    result.skipped += 1
                else:
                    try:
                        refresh_erp(repo, damodaran, now())
                        result.ok += 1
                    except ProviderError as exc:
                        result.fail(ERP_SERIES, exc)

        results.append(_record(repo, "macro", now, macro))

    return results


# --- Universe and CLI ------------------------------------------------------------


def load_universe(path: Path) -> list[str]:
    """Tickers from a text file: one per line; blank lines and # comments ignored."""
    if not path.exists():
        return []
    tickers = []
    for line in path.read_text().splitlines():
        ticker = line.split("#", 1)[0].strip().upper()
        if ticker:
            tickers.append(ticker)
    return list(dict.fromkeys(tickers))


def default_tickers(settings: Settings, repo: Repository) -> list[str]:
    """The universe plus every ticker already in the store (e.g. looked up by users)."""
    return list(dict.fromkeys([*load_universe(settings.universe_path), *repo.tracked_tickers()]))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m jobs.ingest", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("tickers", nargs="*", help="Tickers to ingest (default: universe.txt + tracked tickers)")
    parser.add_argument("--only", nargs="+", choices=SOURCES, default=list(SOURCES), help="Sources to ingest")
    parser.add_argument("--force", action="store_true", help="Refresh even if the stored data is recent")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    repo = Repository(settings.db_path)
    providers = Providers.from_settings(settings, repo)
    if args.tickers:
        results = run_ingestion(repo, providers, args.tickers, only=args.only, force=args.force)
    else:  # the universe, plus every ticker and company already in the store
        tickers, ciks = default_tickers(settings, repo), repo.stored_ciks()
        results = run_ingestion(repo, providers, tickers, ciks=ciks, only=args.only, force=args.force)

    print(f"\nStore: {settings.db_path}")
    for result in results:
        print(f"  {result.job:<11} {result.status:<8} {result.summary()}")
    return 1 if any(r.status == "failed" for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
