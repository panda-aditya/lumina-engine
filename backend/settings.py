"""
settings.py

Backend configuration, read once from the environment (and a local `.env`
file, see `.env.example`). Keys are server-side only: requests can't
supply them.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


def _flag(value: str | None, default: bool) -> bool:
    if value is None or not value.strip():
        return default
    lowered = value.strip().lower()
    if lowered in _TRUE:
        return True
    if lowered in _FALSE:
        return False
    raise ValueError(f"Expected a boolean (on/off), got {value!r}")


def _clock_time(value: str) -> time:
    hours, minutes = value.strip().split(":")
    return time(int(hours), int(minutes))


@dataclass(frozen=True)
class Settings:
    alpha_vantage_api_key: str = ""
    fred_api_key: str = ""
    sec_user_agent: str = "Lumina-Engine contact@example.com"
    frontend_origins: tuple[str, ...] = ("http://localhost:3000", "http://127.0.0.1:3000")
    db_path: Path = field(default_factory=lambda: BACKEND_DIR / "data" / "lumina.db")
    universe_path: Path = field(default_factory=lambda: BACKEND_DIR / "universe.txt")
    scheduler_enabled: bool = False
    """Run the daily ingestion job inside the API process."""
    ingest_at_utc: time = time(22, 30)
    """When the daily job runs: after the US close, once Alpha Vantage has
    the day's closing prices."""
    refresh_on_request: bool = True
    """Whether a request may refresh *stale* stored data from a vendor.
    Data that is missing entirely is always fetched once (write-through).
    Defaults to on without the scheduler and off with it, so a scheduled
    deployment makes no vendor calls for data it already holds."""
    alpha_vantage_daily_limit: int = 25

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        if env is None:
            load_dotenv()  # populates os.environ from a local .env file; no-op if absent
            env = os.environ
        scheduler = _flag(env.get("LUMINA_SCHEDULER"), False)
        origins = tuple(
            o.strip()
            for o in env.get("FRONTEND_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")
            if o.strip()
        )
        return cls(
            alpha_vantage_api_key=env.get("ALPHA_VANTAGE_API_KEY", "").strip(),
            fred_api_key=env.get("FRED_API_KEY", "").strip(),
            sec_user_agent=env.get("SEC_USER_AGENT", "").strip() or cls.sec_user_agent,
            frontend_origins=origins,
            db_path=Path(env["LUMINA_DB_PATH"]) if env.get("LUMINA_DB_PATH") else BACKEND_DIR / "data" / "lumina.db",
            universe_path=(
                Path(env["LUMINA_UNIVERSE_PATH"]) if env.get("LUMINA_UNIVERSE_PATH") else BACKEND_DIR / "universe.txt"
            ),
            scheduler_enabled=scheduler,
            ingest_at_utc=_clock_time(env.get("LUMINA_INGEST_AT_UTC", "22:30")),
            refresh_on_request=_flag(env.get("LUMINA_REFRESH_ON_REQUEST"), not scheduler),
            alpha_vantage_daily_limit=int(env.get("ALPHA_VANTAGE_DAILY_LIMIT", "25")),
        )
