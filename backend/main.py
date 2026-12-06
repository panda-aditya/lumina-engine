"""
main.py

FastAPI application for the Lumina Engine valuation API.

Requests read financials, market data and the risk-free rate from the
point-in-time store (data_service.py), so a valuation normally makes no
vendor call; ingestion jobs (jobs/ingest.py) keep the store fresh, either
from cron or from the in-process scheduler (LUMINA_SCHEDULER=on).

API keys come only from the backend's environment (settings.py). Requests
can't supply keys.
"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException, Path
from fastapi.middleware.cors import CORSMiddleware

from data_service import RISK_FREE_SERIES, DataService, ExternalData
from http_utils import describe_error, install_redaction
from jobs.ingest import ALPHA_VANTAGE, Providers, default_tickers, run_ingestion, utcnow
from jobs.scheduler import DailyScheduler
from schemas import ConfigStatus, DataStatus, IngestionRunInfo, ValuationRequest, ValuationResponse
from settings import Settings
from store.repository import Repository, to_iso
from valuation_service import ValuationInputError, build_valuation

logger = logging.getLogger("lumina")
# A visitor's own Alpha Vantage key (see compute_valuation).
MARKET_KEY_HEADER = "X-Alpha-Vantage-Key"
MARKET_KEY_PATTERN = re.compile(r"[A-Za-z0-9]{8,64}")
install_redaction("lumina")

settings = Settings.from_env()

_data_service: DataService | None = None
_data_service_lock = threading.Lock()
_scheduler: DailyScheduler | None = None


def get_data_service() -> DataService:
    """The process-wide data service, created on first use (so importing
    this module never touches the database)."""
    global _data_service
    with _data_service_lock:
        if _data_service is None:
            repo = Repository(settings.db_path)
            _data_service = DataService(
                repo, Providers.from_settings(settings, repo), refresh_on_request=settings.refresh_on_request
            )
        return _data_service


def run_scheduled_ingestion() -> None:
    service = get_data_service()
    repo = service.repo
    run_ingestion(repo, service.providers, default_tickers(settings, repo), ciks=repo.stored_ciks())


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    global _scheduler
    if settings.scheduler_enabled:
        _scheduler = DailyScheduler(run_scheduled_ingestion, settings.ingest_at_utc)
        _scheduler.start()
    try:
        yield
    finally:
        if _scheduler is not None:
            _scheduler.stop()
            _scheduler = None


app = FastAPI(title="Lumina Engine valuation API", version="2.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.frontend_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", MARKET_KEY_HEADER],
)


def resolve_cik(ticker: str) -> str | None:
    return get_data_service().resolve_cik(ticker)


def load_external_data(ticker: str, cik: str, market_key: str | None = None) -> ExternalData:
    return get_data_service().load(ticker, cik, market_key)


@app.get("/api/health")
def health() -> dict:
    """Basic liveness check."""
    return {"status": "ok"}


@app.get("/api/config", response_model=ConfigStatus)
def config_status() -> ConfigStatus:
    """Whether live-data API keys are configured in the backend's
    environment. Booleans only; key values are never returned."""
    return ConfigStatus(
        alpha_vantage_configured=bool(settings.alpha_vantage_api_key), fred_configured=bool(settings.fred_api_key)
    )


@app.get("/api/data/status", response_model=DataStatus)
def data_status() -> DataStatus:
    """What the data store holds, recent ingestion runs and today's
    Alpha Vantage call count."""
    repo = get_data_service().repo
    risk_free = repo.latest_observation(RISK_FREE_SERIES)
    next_run = _scheduler.next_run if _scheduler is not None else None
    return DataStatus(
        scheduler_enabled=settings.scheduler_enabled,
        next_scheduled_run=to_iso(next_run) if next_run else None,
        refresh_on_request=settings.refresh_on_request,
        counts=repo.counts(),
        risk_free_rate_date=risk_free.date if risk_free else None,
        alpha_vantage_calls_today=repo.calls_on(ALPHA_VANTAGE, utcnow().date()),
        alpha_vantage_daily_limit=settings.alpha_vantage_daily_limit,
        recent_runs=[
            IngestionRunInfo(
                job=run.job,
                status=run.status,
                started_at=to_iso(run.started_at),
                finished_at=to_iso(run.finished_at) if run.finished_at else None,
                items_ok=run.items_ok,
                items_failed=run.items_failed,
                detail=run.detail,
            )
            for run in repo.recent_runs(12)
        ],
    )


@app.post("/api/valuation/{ticker}", response_model=ValuationResponse)
def compute_valuation(
    ticker: Annotated[str, Path(pattern=r"^[A-Za-z0-9.\-]{1,10}$")],
    request: ValuationRequest,
    market_key: Annotated[
        str | None,
        Header(
            alias=MARKET_KEY_HEADER,
            description=(
                "Optional: the caller's own free Alpha Vantage key, for when this server has none (or its daily "
                "budget is spent). Used for this request only; never stored or logged."
            ),
        ),
    ] = None,
) -> ValuationResponse:
    """Computes (or recomputes) the valuation for a ticker. Called on load
    and on every (debounced) assumption change; data comes from the store,
    so repeat calls only re-run the model."""
    ticker = ticker.upper()
    if market_key is not None and not MARKET_KEY_PATTERN.fullmatch(market_key):
        # Checked here rather than by a header pattern, whose error would echo the value back.
        raise HTTPException(status_code=422, detail=f"The {MARKET_KEY_HEADER} header isn't a valid key.")

    try:
        cik = request.cik.zfill(10) if request.cik else resolve_cik(ticker)
    except Exception as exc:  # noqa: BLE001 - provider failures are handled inside; this is the unexpected case
        logger.error("Unexpected error resolving %s: %s", ticker, describe_error(exc))
        raise HTTPException(status_code=502, detail="Failed to fetch external data. Try again shortly.") from None
    if not cik:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown ticker '{ticker}'. Check the symbol, or pass its SEC CIK in the request as 'cik'.",
        )

    try:
        data = load_external_data(ticker, cik, market_key=market_key)
    except Exception as exc:  # noqa: BLE001 - provider failures fall back on their own; this is the unexpected case
        logger.error("Unexpected error loading data for %s (CIK %s): %s", ticker, cik, describe_error(exc))
        raise HTTPException(status_code=502, detail="Failed to fetch external data. Try again shortly.") from None

    try:
        return build_valuation(
            ticker,
            data.financials,
            data.market,
            data.risk_free_rate,
            data.risk_free_rate_is_demo,
            request,
            regime=data.regime,
        )
    except ValuationInputError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
