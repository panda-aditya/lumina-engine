"""
evaluation/calibration.py

Does the model value companies at about what the market does, on average?

The discount rate uses the market's own implied equity risk premium
(Damodaran's, the return that makes the S&P 500's price equal the value of
its expected cash flows). A model consistent with that premium should value
a broad set of companies near their market value on average. Single
companies may differ by a lot (that disagreement is the point of the tool),
but a median far from 1 means the model's other assumptions (growth,
margins, the terminal value) are systematically harsher or kinder than the
market's.

For each evaluation company (evaluation/universe.py) and each fiscal year t
from its 2018 fiscal year on:

1. **Market value.** The public float on the cover of the FY t+1 10-K: the
   market value of the shares held by non-affiliates at the end of FY t+1's
   second quarter, about six months after FY t ends.
2. **The model's value on that date.** The app's own valuation
   (`valuation_service.build_valuation`) with default assumptions, from the
   FY t 10-K as first filed (it must have been filed by that date), the
   10-year Treasury yield on that date and Damodaran's implied premium
   published that month. Beta is 1.0 for every company: no free source has
   their price histories.
3. **The ratio** of the model's equity value to the market value.

The public float leaves out shares held by insiders and parent companies,
so it understates the market value, and the ratio overstates the model's
value by that much (by 11% for a company whose insiders hold 10%).

Usage (from backend/; needs the evaluation DB and the SEC frames, see
evaluation/backtest.py and jobs/base_rates.py):

    python -m evaluation.calibration
"""

from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock

import numpy as np

import valuation_engine
from base_rates import BaseRates, believable_float, load_base_rates
from erp import ErpEstimate
from evaluation.backtest import DEFAULT_DB, RESULTS_DIR, Vintage, load_vintages
from evaluation.erp import value_on
from evaluation.universe import UniverseMember, load_universe
from jobs.base_rates import FRAMES_DIR
from jobs.sentiment_data import load_public_float
from models import MarketSnapshot
from schemas import ValuationRequest
from store.repository import Repository
from valuation_engine import compute_fcf_profile
from valuation_service import ValuationInputError, build_valuation

logger = logging.getLogger("evaluation.calibration")

FLOAT_WINDOW = (timedelta(days=120), timedelta(days=260))
"""The market value used for FY t: a float dated this long after FY t ends
(FY t+1's second quarter)."""
REQUEST = ValuationRequest(n_trials=100)  # the base case doesn't depend on the trial count
REINVESTMENT_BUCKETS = (
    ("none", -1.0, 0.0),
    ("0-2%", 0.0, 0.02),
    ("2-5%", 0.02, 0.05),
    ("5-10%", 0.05, 0.10),
    (">10%", 0.10, 9.0),
)
Rows = Sequence[tuple[str, float]]


@dataclass(frozen=True)
class Point:
    cik: str
    fiscal_year: int
    float_date: str
    public_float: float
    model_value: float
    """The model's equity value (enterprise value + net cash), floored at 0."""
    reinvestment: float = 0.0
    """`FCFProfile.reinvestment`: the share of revenue spent on growth."""

    @property
    def ratio(self) -> float:
        return self.model_value / self.public_float


def market_value_after(
    floats: Sequence[tuple[str, float, str]], period_end: str, revenue: float
) -> tuple[str, float] | None:
    """The first float dated within `FLOAT_WINDOW` after `period_end` that is
    believable against `revenue`, the largest the company has reported
    (`base_rates.believable_float`)."""
    end = date.fromisoformat(period_end)
    lo, hi = (end + d for d in FLOAT_WINDOW)
    for day, value, _ in floats:
        if lo <= date.fromisoformat(day) <= hi and value > 0 and believable_float(value, revenue):
            return day, value
    return None


def model_value(vintage: Vintage, on: str, public_float: float, risk_free: float, erp: float) -> float | None:
    """The app's equity value for `vintage` on day `on`, priced so that its
    market value is `public_float` (which sets the debt weight)."""
    history = vintage.history
    shares = history.diluted_shares
    if not shares or shares <= 0:
        return None
    market = MarketSnapshot(
        price=public_float / shares, market_cap=public_float, shares_outstanding=0.0, beta=1.0, is_demo_data=False
    )
    estimate = ErpEstimate(published=erp, published_as_of=on, value=erp, as_of=on, changes={})
    try:
        result = build_valuation("", history, market, risk_free, False, REQUEST, erp=estimate)
    except ValuationInputError:
        return None
    return max(result.pipeline.equity_value, 0.0)


def collect(
    repo: Repository,
    members: Sequence[UniverseMember],
    floats: dict[str, list[tuple[str, float, str]]],
    treasury: Rows,
    premium: Rows,
    base_rates: BaseRates,
) -> list[Point]:
    points: list[Point] = []
    for member in members:
        vintages, _ = load_vintages(repo, member.cik, member.period_end)
        company_floats = floats.get(str(int(member.cik)), [])
        for vintage in vintages:
            if len(vintage.history.revenue) < 2:
                continue
            found = market_value_after(company_floats, vintage.period_end, max(vintage.history.revenue))
            if found is None or found[0] < vintage.filed:
                continue
            day, value = found
            month = day[:8] + "01"
            with mock.patch("valuation_service.load_base_rates", return_value=_Latest(base_rates, vintage)):
                equity = model_value(vintage, day, value, value_on(treasury, day) / 100, value_on(premium, month) / 100)
            if equity is not None:
                reinvestment = compute_fcf_profile(vintage.history).reinvestment
                points.append(Point(str(int(member.cik)), vintage.fiscal_year, day, value, equity, reinvestment))
    return points


class _Latest:
    """Stands in for BaseRates so that build_valuation uses the table as of
    FY t-1, as the backtest does."""

    def __init__(self, base_rates: BaseRates, vintage: Vintage) -> None:
        self._table = base_rates.as_of(vintage.fiscal_year - 1)

    def latest(self) -> Any:
        return self._table


@contextmanager
def without_release() -> Iterator[None]:
    """The model before the terminal value released growth reinvestment."""
    with mock.patch.object(valuation_engine, "terminal_release", lambda company, g: np.zeros_like(np.atleast_1d(g))):
        yield


def summarize(points: Sequence[Point]) -> dict[str, Any]:
    if not points:
        return {"n": 0}
    ratios = np.array([p.ratio for p in points])
    by_year: dict[str, Any] = {}
    for year in sorted({p.fiscal_year for p in points}):
        r = np.array([p.ratio for p in points if p.fiscal_year == year])
        by_year[str(year)] = {"n": int(r.size), "median": round(float(np.median(r)), 3)}
    by_reinvestment: dict[str, Any] = {}
    for name, lo, hi in REINVESTMENT_BUCKETS:
        r = np.array([p.ratio for p in points if lo < p.reinvestment <= hi or (name == "none" and p.reinvestment <= 0)])
        if r.size:
            by_reinvestment[name] = {"n": int(r.size), "median": round(float(np.median(r)), 3)}
    return {
        "n": int(ratios.size),
        "companies": len({p.cik for p in points}),
        "median": round(float(np.median(ratios)), 3),
        "quartiles": [round(float(q), 3) for q in np.percentile(ratios, [25, 75])],
        "share_within_half_to_double": round(float(np.mean((ratios >= 0.5) & (ratios <= 2.0))), 3),
        "share_below_half": round(float(np.mean(ratios < 0.5)), 3),
        "aggregate": round(float(sum(p.model_value for p in points) / sum(p.public_float for p in points)), 3),
        "by_fiscal_year": by_year,
        "by_reinvestment": by_reinvestment,
    }


def run(
    repo: Repository,
    members: Sequence[UniverseMember],
    floats: dict[str, list[tuple[str, float, str]]],
    treasury: Rows,
    premium: Rows,
    base_rates: BaseRates | None = None,
    variants: dict[str, Callable[[], Any]] | None = None,
) -> dict[str, Any]:
    base_rates = base_rates or load_base_rates()
    variants = variants or {"without_release": without_release, "with_release": _nothing}
    out: dict[str, Any] = {}
    for name, context in variants.items():
        with context():
            out[name] = summarize(collect(repo, members, floats, treasury, premium, base_rates))
    return out


@contextmanager
def _nothing() -> Iterator[None]:
    yield


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evaluation.calibration", description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--out", type=Path, default=RESULTS_DIR / "calibration.json")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)

    from providers.damodaran import DamodaranProvider
    from providers.fred import FREDProvider

    treasury = FREDProvider("").observations("DGS10", start="2017-01-01")
    premium = DamodaranProvider().implied_erp()
    floats = load_public_float(FRAMES_DIR)
    if not floats:
        raise SystemExit(f"No public-float frames in {FRAMES_DIR}: run python -m jobs.base_rates --fetch first")
    result = run(Repository(args.db), load_universe(), floats, treasury, premium)
    report = {
        "description": (
            "Model equity value / public float, at each evaluation company's float date after each fiscal year "
            "(default assumptions, beta 1.0), without and with the terminal value's release of growth "
            "reinvestment. by_reinvestment: by the share of revenue the company was spending on growth. "
            "Written by python -m evaluation.calibration."
        ),
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%d"),
        **result,
    }
    args.out.write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps({k: {m: v.get(m) for m in ("n", "median", "aggregate")} for k, v in result.items()}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
