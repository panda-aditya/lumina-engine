"""
scripts/build_snapshots.py

Precomputes valuations for the static site (the GitHub Pages build of the
frontend, which has no backend). For each ticker it runs the same data
path and model as the API, at default assumptions, in both market-signal
modes, and writes frontend/public/snapshots/{TICKER}.json plus an
index.json listing what was built.

Data: SEC (no key), FRED's public CSV (no key) and Alpha Vantage for the
price (ALPHA_VANTAGE_API_KEY; the free tier allows 25 calls a day, about
12 tickers). A ticker whose price can't be fetched is skipped rather than
published with demo data. With --demo (or when no ticker could be built)
the fictional demo company is published as DEMO, clearly flagged as demo
data in the app.

Usage (from backend/):
    python -m scripts.build_snapshots AAPL MSFT NVDA
    python -m scripts.build_snapshots --demo        # the demo company only (CI)
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from data_service import DataService, ExternalData
from demo_data import DEMO_RISK_FREE_RATE, demo_financial_history, demo_market_snapshot
from jobs.ingest import Providers
from schemas import ValuationRequest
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


def write(out_dir: Path, ticker: str, body: dict[str, object]) -> None:
    (out_dir / f"{ticker}.json").write_text(json.dumps(body, separators=(",", ":")))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.build_snapshots", description=__doc__)
    parser.add_argument("tickers", nargs="*", help=f"Tickers (default: {' '.join(DEFAULT_TICKERS)})")
    parser.add_argument("--out", type=Path, default=OUT_DIR, help=f"Output directory (default {OUT_DIR})")
    parser.add_argument("--demo", action="store_true", help="Build only the demo company")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    args.out.mkdir(parents=True, exist_ok=True)
    for old in args.out.glob("*.json"):
        old.unlink()

    built: list[str] = []
    if not args.demo:
        settings = Settings.from_env()
        if not settings.alpha_vantage_api_key:
            logger.warning("ALPHA_VANTAGE_API_KEY isn't set: no live prices, so no live snapshots")
        with tempfile.TemporaryDirectory() as tmp:
            repo = Repository(Path(tmp) / "snapshots.db")
            service = DataService(repo, Providers.from_settings(settings, repo), refresh_on_request=True)
            for ticker in [t.upper() for t in (args.tickers or DEFAULT_TICKERS)]:
                cik = service.resolve_cik(ticker)
                if not cik:
                    logger.warning("%s: unknown ticker, skipped", ticker)
                    continue
                data = service.load(ticker, cik)
                if data.financials.is_demo_data:
                    logger.warning("%s: no live filings (%s), skipped", ticker, data.financials.demo_reason)
                    continue
                if data.market.is_demo_data:
                    logger.warning("%s: no live price (%s), skipped", ticker, data.market.demo_reason)
                    continue
                try:
                    write(args.out, ticker, snapshot(ticker, data))
                except ValuationInputError as exc:
                    logger.warning("%s: %s, skipped", ticker, exc)
                    continue
                built.append(ticker)
                logger.info("%s: built", ticker)

    if not args.demo and not built and os.environ.get("GITHUB_ACTIONS") == "true":
        # An annotation on the workflow run, so a site that fell back to the
        # demo company doesn't look like a successful build.
        print(
            "::warning::No ticker could be valued with live data, so the site shows only the demo company. "
            "The build log says why for each ticker."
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
