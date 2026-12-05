"""Shared fixtures: recorded SEC filings and synthetic market data."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from api_clients import MarketSnapshot
from sec_parser import FinancialHistory, parse_company_facts

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "companyfacts"

APPLE, MICROSOFT, DATADOG, WALMART, NVIDIA = (
    "0000320193",
    "0000789019",
    "0001561550",
    "0000104169",
    "0001045810",
)


def load_companyfacts(cik: str) -> dict:
    with gzip.open(FIXTURE_DIR / f"CIK{cik}.json.gz", "rt", encoding="utf-8") as fh:
        return json.load(fh)


def load_history(cik: str) -> FinancialHistory:
    history = parse_company_facts(load_companyfacts(cik))
    assert history is not None
    return history


def market_snapshot(price: float, shares: float, beta: float = 1.0, is_demo: bool = False) -> MarketSnapshot:
    return MarketSnapshot(
        price=price,
        market_cap=price * shares,
        shares_outstanding=shares,
        beta=beta,
        is_demo_data=is_demo,
        price_as_of_date="2026-12-04",
        demo_reason="no_api_key" if is_demo else None,
    )


@pytest.fixture
def apple() -> FinancialHistory:
    return load_history(APPLE)
