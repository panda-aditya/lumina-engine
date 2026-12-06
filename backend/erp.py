"""
erp.py

The equity risk premium (roadmap channel A): the market's own price of
risk, instead of a fixed 5.5%.

Aswath Damodaran publishes the implied equity risk premium of the S&P 500
at the start of every month: the return that equates the index to its
expected cash flows, minus the 10-year Treasury yield (the same risk-free
rate the app uses). Between his updates, the app moves the latest
published value by what has changed since: the corporate credit spread,
the 10-year yield and the VIX. The coefficients are fitted on his history
by `python -m evaluation.erp` and committed in `erp_nowcast.json`, with the
out-of-sample test that justified them (docs/sentiment.md).

In "inform" mode, or when no published premium is stored, the valuation
uses DEFAULT_EQUITY_RISK_PREMIUM and reports the market's figure beside it.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

ERP_SERIES = "ERP_IMPLIED"
"""Store series id of Damodaran's monthly implied ERP, in percent like DGS10."""
NOWCAST_SERIES = ("BAA10Y", "DGS10", "VIXCLS")
ERP_BOUNDS = (0.02, 0.09)
MAX_PUBLISHED_AGE_DAYS = 100
"""A published premium older than this (his updates stopped) isn't used."""
NOWCAST_PATH = Path(__file__).resolve().with_name("erp_nowcast.json")


@dataclass(frozen=True)
class ErpEstimate:
    """The implied premium as published, and as moved to `as_of`. Decimals."""

    published: float
    published_as_of: str
    value: float
    as_of: str
    changes: dict[str, float]
    """Series -> change since the publication date, in the series' units."""


@lru_cache(maxsize=4)
def load_nowcast(path: Path = NOWCAST_PATH) -> dict[str, float]:
    """Series -> percentage points of premium per unit change of the series."""
    with path.open() as f:
        return {str(k): float(v) for k, v in json.load(f)["coefficients"].items()}


def nowcast(
    published_pct: float,
    published_as_of: str,
    at_publication: Mapping[str, float],
    latest: Mapping[str, tuple[str, float]],
    coefficients: Mapping[str, float],
    today: date | None = None,
) -> ErpEstimate | None:
    """The published premium (percent) plus each series' change since it
    was published times its coefficient. A series missing at either end
    contributes nothing. None when the published value is too old."""
    today = today or date.today()
    if (today - date.fromisoformat(published_as_of)).days > MAX_PUBLISHED_AGE_DAYS:
        return None
    pct, as_of, changes = published_pct, published_as_of, {}
    for series, coefficient in coefficients.items():
        if series not in at_publication or series not in latest:
            continue
        day, value = latest[series]
        change = value - at_publication[series]
        changes[series] = round(change, 4)
        pct += coefficient * change
        as_of = max(as_of, day)
    value = min(max(pct / 100.0, ERP_BOUNDS[0]), ERP_BOUNDS[1])
    return ErpEstimate(round(published_pct / 100.0, 5), published_as_of, round(value, 5), as_of, changes)
