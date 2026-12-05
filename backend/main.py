"""
main.py

FastAPI application for the Lumina Engine valuation API.

External data (SEC EDGAR financials, Alpha Vantage market data, FRED
risk-free rate) is fetched in parallel and cached per source, so a slider
change re-runs only the vectorized valuation (valuation_service.py), not
the slow, rate-limited vendor calls. Demo fallbacks are cached for only a
few seconds, so a transient failure doesn't stick.

API keys come only from the backend's environment (a `.env` file, see
`.env.example`, or real environment variables). Requests can't supply
keys: a per-request key would let one caller's bad key poison the shared
cache for everyone.
"""

from __future__ import annotations

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Annotated

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Path
from fastapi.middleware.cors import CORSMiddleware

from api_clients import (
    AlphaVantageClient,
    FinancialHistory,
    FREDClient,
    MarketSnapshot,
    SECEdgarClient,
    TickerCIKClient,
)
from cache import TTLCache
from http_utils import describe_error
from schemas import ConfigStatus, ValuationRequest, ValuationResponse
from valuation_service import ValuationInputError, build_valuation

load_dotenv()  # populates os.environ from a local .env file if present; no-op otherwise

logger = logging.getLogger("lumina")

ALPHA_VANTAGE_API_KEY = os.environ.get("ALPHA_VANTAGE_API_KEY", "")
FRED_API_KEY = os.environ.get("FRED_API_KEY", "")
SEC_USER_AGENT = os.environ.get("SEC_USER_AGENT", "Lumina-Engine contact@example.com")

# Comma-separated list of frontend origins allowed to call the API.
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("FRONTEND_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")
    if origin.strip()
]

# Cache lifetimes, in seconds. Filings change a few times a year; prices
# daily (the free Alpha Vantage tier serves the latest close); the 10-year
# yield daily. Demo fallbacks are kept just long enough to absorb a burst
# of slider changes.
SEC_TTL = 6 * 60 * 60
MARKET_TTL = 5 * 60
RISK_FREE_TTL = 60 * 60
FALLBACK_TTL = 30

app = FastAPI(title="Lumina Engine valuation API", version="2.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

_ticker_cik_client = TickerCIKClient(user_agent=SEC_USER_AGENT)
_financials_cache: TTLCache[FinancialHistory] = TTLCache()
_market_cache: TTLCache[MarketSnapshot] = TTLCache()
_risk_free_cache: TTLCache[tuple[float, bool]] = TTLCache(max_entries=1)
_executor = ThreadPoolExecutor(max_workers=8, thread_name_prefix="vendor")


@dataclass
class ExternalData:
    financials: FinancialHistory
    market: MarketSnapshot
    risk_free_rate: float
    risk_free_rate_is_demo: bool


def _load_financials(cik: str) -> FinancialHistory:
    return _financials_cache.get_or_load(
        cik,
        lambda: SECEdgarClient(SEC_USER_AGENT).get_financial_history(cik),
        lambda f: FALLBACK_TTL if f.is_demo_data else SEC_TTL,
    )


def _load_market(ticker: str) -> MarketSnapshot:
    return _market_cache.get_or_load(
        ticker,
        lambda: AlphaVantageClient(ALPHA_VANTAGE_API_KEY).get_market_snapshot(ticker),
        lambda m: FALLBACK_TTL if m.is_demo_data else MARKET_TTL,
    )


def _load_risk_free_rate() -> tuple[float, bool]:
    return _risk_free_cache.get_or_load(
        "DGS10",
        lambda: FREDClient(FRED_API_KEY).get_risk_free_rate(),
        lambda r: FALLBACK_TTL if r[1] else RISK_FREE_TTL,
    )


def load_external_data(ticker: str, cik: str) -> ExternalData:
    """Fetches (or reads from cache) all three sources concurrently."""
    financials = _executor.submit(_load_financials, cik)
    market = _executor.submit(_load_market, ticker)
    risk_free = _executor.submit(_load_risk_free_rate)
    rate, rate_is_demo = risk_free.result()
    return ExternalData(financials.result(), market.result(), rate, rate_is_demo)


@app.get("/api/health")
def health() -> dict:
    """Basic liveness check."""
    return {"status": "ok"}


@app.get("/api/config", response_model=ConfigStatus)
def config_status() -> ConfigStatus:
    """Whether live-data API keys are configured in the backend's
    environment. Booleans only; key values are never returned."""
    return ConfigStatus(alpha_vantage_configured=bool(ALPHA_VANTAGE_API_KEY), fred_configured=bool(FRED_API_KEY))


@app.post("/api/valuation/{ticker}", response_model=ValuationResponse)
def compute_valuation(
    ticker: Annotated[str, Path(pattern=r"^[A-Za-z0-9.\-]{1,10}$")],
    request: ValuationRequest,
) -> ValuationResponse:
    """Computes (or recomputes) the valuation for a ticker. Called on load
    and on every (debounced) assumption change; external data is cached,
    so repeat calls only re-run the model."""
    ticker = ticker.upper()

    cik = request.cik.zfill(10) if request.cik else _ticker_cik_client.get_cik(ticker)
    if not cik:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown ticker '{ticker}'. Check the symbol, or pass its SEC CIK in the request as 'cik'.",
        )

    try:
        data = load_external_data(ticker, cik)
    except Exception as exc:  # noqa: BLE001 - clients fall back on their own; this is the unexpected case
        logger.error("Unexpected error loading data for %s (CIK %s): %s", ticker, cik, describe_error(exc))
        raise HTTPException(status_code=502, detail="Failed to fetch external data. Try again shortly.") from None

    try:
        return build_valuation(
            ticker, data.financials, data.market, data.risk_free_rate, data.risk_free_rate_is_demo, request
        )
    except ValuationInputError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
