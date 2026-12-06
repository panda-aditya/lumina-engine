"""
api/deps.py

What the routers share: the settings, the process-wide data service and
the scheduler. Routers call these through the module (`deps.settings`,
`deps.load_external_data(...)`), so tests can replace them.
"""

from __future__ import annotations

import threading

from data_service import DataService, ExternalData
from jobs.ingest import Providers, default_tickers, run_ingestion
from jobs.scheduler import DailyScheduler
from settings import Settings
from store.repository import Repository

settings = Settings.from_env()

_data_service: DataService | None = None
_data_service_lock = threading.Lock()
scheduler: DailyScheduler | None = None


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


def resolve_cik(ticker: str) -> str | None:
    return get_data_service().resolve_cik(ticker)


def load_external_data(ticker: str, cik: str, market_key: str | None = None) -> ExternalData:
    return get_data_service().load(ticker, cik, market_key)
