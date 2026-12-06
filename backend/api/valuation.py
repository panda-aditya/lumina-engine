"""
api/valuation.py

The valuation endpoint: resolve the ticker, load its data from the store,
run the model.
"""

from __future__ import annotations

import logging
import re
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Path

from api import deps
from http_utils import describe_error
from schemas import ValuationRequest, ValuationResponse
from valuation_service import ValuationInputError, build_valuation

logger = logging.getLogger("lumina")
# A visitor's own Alpha Vantage key (see compute_valuation).
MARKET_KEY_HEADER = "X-Alpha-Vantage-Key"
MARKET_KEY_PATTERN = re.compile(r"[A-Za-z0-9]{8,64}")

router = APIRouter(prefix="/api")


@router.post("/valuation/{ticker}", response_model=ValuationResponse)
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
        cik = request.cik.zfill(10) if request.cik else deps.resolve_cik(ticker)
    except Exception as exc:  # noqa: BLE001 - provider failures are handled inside; this is the unexpected case
        logger.error("Unexpected error resolving %s: %s", ticker, describe_error(exc))
        raise HTTPException(status_code=502, detail="Failed to fetch external data. Try again shortly.") from None
    if not cik:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown ticker '{ticker}'. Check the symbol, or pass its SEC CIK in the request as 'cik'.",
        )

    try:
        data = deps.load_external_data(ticker, cik, market_key=market_key)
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
            erp=data.erp,
        )
    except ValuationInputError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
