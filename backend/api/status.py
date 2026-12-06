"""
api/status.py

Health, configuration and data-store status endpoints.
"""

from __future__ import annotations

from fastapi import APIRouter

from api import deps
from data_service import RISK_FREE_SERIES
from jobs.ingest import ALPHA_VANTAGE, utcnow
from schemas import ConfigStatus, DataStatus, IngestionRunInfo
from store.repository import to_iso

router = APIRouter(prefix="/api")


@router.get("/health")
def health() -> dict:
    """Basic liveness check."""
    return {"status": "ok"}


@router.get("/config", response_model=ConfigStatus)
def config_status() -> ConfigStatus:
    """Whether live-data API keys are configured in the backend's
    environment. Booleans only; key values are never returned."""
    return ConfigStatus(
        alpha_vantage_configured=bool(deps.settings.alpha_vantage_api_key),
        fred_configured=bool(deps.settings.fred_api_key),
    )


@router.get("/data/status", response_model=DataStatus)
def data_status() -> DataStatus:
    """What the data store holds, recent ingestion runs and today's
    Alpha Vantage call count."""
    settings = deps.settings
    repo = deps.get_data_service().repo
    risk_free = repo.latest_observation(RISK_FREE_SERIES)
    next_run = deps.scheduler.next_run if deps.scheduler is not None else None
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
