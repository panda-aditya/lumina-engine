"""
scripts/build_snapshots.py

Precomputes valuations for the static site (the GitHub Pages build of the
frontend, which has no backend). For each ticker it runs the same data
path and model as the API, at default assumptions, in both market-signal
modes, and writes frontend/public/snapshots/{TICKER}.json plus an
index.json listing what was built.

Data: SEC (no key), FRED's public CSV (no key) and Alpha Vantage for the
price and beta (ALPHA_VANTAGE_API_KEY; the free tier allows 25 calls a
day, about 20 tickers). A ticker whose price can't be had now (e.g. the
day's calls are used up) keeps the price, its date and the beta of the
snapshot the site already publishes, when --previous (or
PREVIOUS_SNAPSHOTS_URL) gives the site's snapshots URL and that snapshot
still matches the response schema, and is valued again with today's
filings and model; otherwise it is left out, never published with demo
data. With --demo (or
when no ticker could be built) the fictional demo company is published as
DEMO, clearly flagged as demo data in the app.

Usage (from backend/):
    python -m scripts.build_snapshots AAPL MSFT NVDA
    python -m scripts.build_snapshots --previous https://USER.github.io/REPO/snapshots
    python -m scripts.build_snapshots --demo        # the demo company only (CI)
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import requests
from pydantic import ValidationError

from data_service import DataService, ExternalData
from demo_data import DEMO_RISK_FREE_RATE, demo_financial_history, demo_market_snapshot
from jobs.ingest import Providers
from models import MarketSnapshot
from schemas import ValuationRequest, ValuationResponse
from sentiment import SENTIMENT_MODES
from settings import BACKEND_DIR, Settings
from store.repository import Repository
from valuation_service import ValuationInputError, build_valuation

logger = logging.getLogger("build_snapshots")

OUT_DIR = BACKEND_DIR.parent / "frontend" / "public" / "snapshots"
DEFAULT_TICKERS = ("AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "COST", "DDOG", "SNOW", "UBER", "NKE")
DEMO_TICKER = "DEMO"


def snapshot(ticker: str, data: ExternalData) -> dict[str, object]:
    """Both market-signal modes, keyed by mode."""
    return {
        mode: build_valuation(
            ticker,
            data.financials,
            data.market,
            data.risk_free_rate,
            data.risk_free_rate_is_demo,
            ValuationRequest(sentiment_mode=mode),
            regime=data.regime,
            erp=data.erp,
        ).model_dump(mode="json")
        for mode in SENTIMENT_MODES
    }


def demo_data() -> ExternalData:
    return ExternalData(
        demo_financial_history(reason="no_usable_facts"), demo_market_snapshot(), DEMO_RISK_FREE_RATE, True
    )


Snapshot = dict[str, Any]


def previous_snapshot(base_url: str, ticker: str, get: Callable[..., Any] = requests.get) -> Snapshot | None:
    """The snapshot the site publishes for `ticker` now, if it is a real
    company's (not demo data) and still matches the response schema."""
    try:
        response = get(f"{base_url.rstrip('/')}/{ticker}.json", timeout=30)
        body = response.json() if response.status_code == 200 else None
    except (requests.RequestException, ValueError):
        return None
    if not isinstance(body, dict) or set(body) != set(SENTIMENT_MODES):
        return None
    try:
        parsed = [ValuationResponse.model_validate(body[mode]) for mode in SENTIMENT_MODES]
    except ValidationError:
        return None
    if any(p.ticker != ticker or p.demo_mode.financials or p.demo_mode.market_data for p in parsed):
        return None
    return body


def published_market(body: Snapshot) -> MarketSnapshot:
    """The market data a published snapshot was valued with: the price, the
    trading day it is from and the measured beta (before adjusting)."""
    published = ValuationResponse.model_validate(body["apply"])
    from_market = published.pipeline.shares_source == "market_data"
    return MarketSnapshot(
        price=published.company_current_price,
        market_cap=0.0,
        shares_outstanding=published.pipeline.diluted_shares if from_market else 0.0,
        beta=published.wacc.reported_beta,
        is_demo_data=False,
        price_as_of_date=published.price_as_of_date,
        beta_is_default=any(w.startswith("No beta could be measured") for w in published.data_warnings),
    )


def build(
    tickers: Sequence[str],
    value: Callable[[str, Snapshot | None], Snapshot | None],
    previous: Callable[[str], Snapshot | None] | None = None,
) -> tuple[dict[str, Snapshot], list[str]]:
    """ticker -> snapshot, valued with today's price or else with the price
    the published site has (`value(ticker, published snapshot)`), and the
    tickers whose price was kept. Either way it is valued with today's
    filings and model."""
    snapshots: dict[str, Snapshot] = {}
    kept: list[str] = []
    for ticker in tickers:
        body = value(ticker, None)
        if body is None and previous is not None:
            old = previous(ticker)
            body = value(ticker, old) if old is not None else None
            if body is not None:
                kept.append(ticker)
                as_of = body["apply"]["price_as_of_date"]
                logger.warning("%s: kept the published price, from %s, and valued it again", ticker, as_of)
        if body is not None:
            snapshots[ticker] = body
    return snapshots, kept


def value_now(service: DataService, ticker: str, published: Snapshot | None = None) -> Snapshot | None:
    """Both modes valued with live data now, or None (with the reason
    logged). With `published`, the site's snapshot for the ticker, its
    market data is used if no live price can be had."""
    cik = service.resolve_cik(ticker)
    if not cik:
        logger.warning("%s: unknown ticker", ticker)
        return None
    data = service.load(ticker, cik)
    if data.financials.is_demo_data:
        logger.warning("%s: no live filings (%s)", ticker, data.financials.demo_reason)
        return None
    if data.market.is_demo_data and published is not None:
        data = replace(data, market=published_market(published))
    elif data.market.is_demo_data:
        logger.warning("%s: no live price (%s)", ticker, data.market.demo_reason)
        return None
    try:
        body = snapshot(ticker, data)
    except ValuationInputError as exc:
        logger.warning("%s: %s", ticker, exc)
        return None
    market = data.market
    logger.info(
        "%s: built (price %.2f from %s, beta %.2f%s)",
        ticker,
        market.price,
        market.price_as_of_date,
        market.beta,
        ", a default" if market.beta_is_default else "",
    )
    return body


def write(out_dir: Path, ticker: str, body: dict[str, object]) -> None:
    (out_dir / f"{ticker}.json").write_text(json.dumps(body, separators=(",", ":")))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.build_snapshots", description=__doc__)
    parser.add_argument("tickers", nargs="*", help=f"Tickers (default: {' '.join(DEFAULT_TICKERS)})")
    parser.add_argument("--out", type=Path, default=OUT_DIR, help=f"Output directory (default {OUT_DIR})")
    parser.add_argument("--demo", action="store_true", help="Build only the demo company")
    parser.add_argument(
        "--previous",
        default=os.environ.get("PREVIOUS_SNAPSHOTS_URL") or None,
        help="The published site's snapshots URL, to keep a snapshot that can't be rebuilt now",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    args.out.mkdir(parents=True, exist_ok=True)
    for old in args.out.glob("*.json"):
        old.unlink()

    built: list[str] = []
    kept: list[str] = []
    if not args.demo:
        settings = Settings.from_env()
        if not settings.alpha_vantage_api_key:
            logger.warning("ALPHA_VANTAGE_API_KEY isn't set: no live prices, so no live snapshots")
        previous = (lambda t: previous_snapshot(args.previous, t)) if args.previous else None
        with tempfile.TemporaryDirectory() as tmp:
            repo = Repository(Path(tmp) / "snapshots.db")
            service = DataService(repo, Providers.from_settings(settings, repo), refresh_on_request=True)
            tickers = [t.upper() for t in (args.tickers or DEFAULT_TICKERS)]
            snapshots, kept = build(tickers, lambda t, m: value_now(service, t, m), previous)
        for ticker, body in snapshots.items():
            write(args.out, ticker, body)
            built.append(ticker)

    if not args.demo and os.environ.get("GITHUB_ACTIONS") == "true":
        # Annotations on the workflow run, so a partial or demo-only site
        # doesn't look like a fully successful build.
        if not built:
            print(
                "::warning::No ticker could be valued with live data, so the site shows only the demo company. "
                "The build log says why for each ticker."
            )
        elif kept:
            print(
                f"::warning::No price today, so the site values these at their published prices: {', '.join(kept)}. "
                "The build log says why."
            )
    if args.demo or not built:
        write(args.out, DEMO_TICKER, snapshot(DEMO_TICKER, demo_data()))
        built.append(DEMO_TICKER)
    index = {"generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "tickers": built}
    (args.out / "index.json").write_text(json.dumps(index, indent=1) + "\n")
    print(json.dumps(index))
    return 0


if __name__ == "__main__":
    sys.exit(main())
