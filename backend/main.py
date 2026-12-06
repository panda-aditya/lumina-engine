"""
main.py

FastAPI application for the Lumina Engine valuation API.

Requests read financials, market data and the risk-free rate from the
point-in-time store (data_service.py), so a valuation normally makes no
vendor call; ingestion jobs (jobs/ingest.py) keep the store fresh, either
from cron or from the in-process scheduler (LUMINA_SCHEDULER=on).

The endpoints are in api/: status.py (health, configuration, data status)
and valuation.py. Server keys come only from the backend's environment
(settings.py); a visitor's own Alpha Vantage key can be sent for one
request (api/valuation.py).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api import deps, status, valuation
from http_utils import install_redaction
from jobs.scheduler import DailyScheduler

install_redaction("lumina")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    if deps.settings.scheduler_enabled:
        deps.scheduler = DailyScheduler(deps.run_scheduled_ingestion, deps.settings.ingest_at_utc)
        deps.scheduler.start()
    try:
        yield
    finally:
        if deps.scheduler is not None:
            deps.scheduler.stop()
            deps.scheduler = None


app = FastAPI(title="Lumina Engine valuation API", version="2.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(deps.settings.frontend_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", valuation.MARKET_KEY_HEADER],
)
app.include_router(status.router)
app.include_router(valuation.router)
