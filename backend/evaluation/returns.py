"""
evaluation/returns.py

Roadmap Phase 5: can free, point-in-time data say which stocks will beat
the median stock over the next 12 months?

No free, scriptable source of daily prices covers hundreds of companies
with delisted ones included, so the return is measured from SEC's own
data. Every 10-K reports the market value of the non-affiliate shares
(`dei:EntityPublicFloat`) as of the end of the second fiscal quarter, and
every 10-K and 10-Q cover page reports the shares outstanding
(`dei:EntityCommonStockSharesOutstanding`). For December fiscal years the
float is dated June 30, so the change in float per share from one June 30
to the next is a price return, for thousands of companies a year:

    return(t) = log(float(t+1) / float(t)) - log(shares(t+1) / shares(t))

It leaves out dividends, and moves when insiders' holdings change. A
company whose share count changed by more than 40% (a split, a merger)
is left out that year, and one that stopped filing (acquired, delisted)
has no return, so the sample leans toward survivors.

Each June 30 (t = 2011 to 2024), the inputs are what was public by then:

- value: the float a year earlier / revenue (the app's market multiple);
- momentum: the return from June t-2 to June t-1 (the latest one the
  filings show; a return over the last 12 months needs prices);
- growth: the last fiscal year's revenue growth;
- margin: the last fiscal year's FCF margin;
- size: log of the float a year earlier;
- insider: the net purchase ratio of open-market Form 4 trades over the
  12 months to June 30 (as in docs/sentiment.md);
- short interest (2018 on): log(1 + days to cover) at the end of May.

Each is ranked across the year's companies (-0.5 to 0.5). A logistic
regression fitted on the years before predicts the probability of beating
the year's median return. Scores: rank correlation of that probability
with the return (information coefficient), the gap in mean log return
between the top and bottom fifths, the Brier score (0.25 for a coin flip; lower is
better), and calibration by decile.

Usage (from backend/, after python -m jobs.sentiment_data):
    python -m evaluation.returns              # writes evaluation/results/returns.json
"""

from __future__ import annotations

import argparse
import json
import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

from evaluation.signals import short_interest_at, ticker_map
from jobs.base_rates import FRAMES_DIR, MIN_REVENUE, Panel, build_panel, load_frames
from jobs.sentiment_data import (
    INSIDER_DIR,
    SHARES_TAG,
    SHORT_INTEREST_DIR,
    load_insider,
    load_public_float,
    load_short_interest,
)

logger = logging.getLogger("evaluation.returns")

BACKEND_DIR = Path(__file__).resolve().parent.parent
RESULTS_PATH = BACKEND_DIR / "evaluation" / "results" / "returns.json"
FIRST_YEAR, LAST_YEAR = 2011, 2024
FIRST_TEST_YEAR = 2014
MAX_SHARE_CHANGE = math.log(1.4)
MAX_RETURN = math.log(10.0)
SHARES_WINDOW = (-30, 100)
"""Cover-page share counts dated this many days around June 30."""
L2 = 1e-2

FEATURES = ("value", "momentum", "growth", "margin", "size", "insider")
MODELS: dict[str, tuple[tuple[str, ...], int]] = {
    "value": (("value",), FIRST_TEST_YEAR),
    "momentum": (("momentum",), FIRST_TEST_YEAR),
    "all": (FEATURES, FIRST_TEST_YEAR),
    "all_with_short_interest": ((*FEATURES, "short"), 2020),
    "all_without_short_interest_2020_on": (FEATURES, 2020),
}


# --- Returns and inputs ------------------------------------------------------------------------


def june_floats(rows: Sequence[tuple[str, float, str]]) -> dict[int, float]:
    """Year -> public float dated June 24-30 (the second quarter end of a
    December fiscal year)."""
    return {int(d[:4]): v for d, v, _ in rows if "06-24" <= d[5:] <= "06-30"}


def shares_near(rows: Sequence[tuple[str, float, str]], day: str) -> float | None:
    """The cover-page share count dated closest to `day` within SHARES_WINDOW."""
    target = date.fromisoformat(day)
    best: tuple[int, float] | None = None
    for d, v, _ in rows:
        gap = (date.fromisoformat(d) - target).days
        if SHARES_WINDOW[0] <= gap <= SHARES_WINDOW[1] and v > 0 and (best is None or abs(gap) < best[0]):
            best = (abs(gap), v)
    return best[1] if best else None


def float_returns(floats: Mapping[int, float], shares: Sequence[tuple[str, float, str]]) -> dict[int, float]:
    """Year t -> log return per share from June 30 of t to June 30 of t+1."""
    out: dict[int, float] = {}
    for year, value in floats.items():
        nxt = floats.get(year + 1)
        if nxt is None:
            continue
        s0, s1 = shares_near(shares, f"{year}-06-30"), shares_near(shares, f"{year + 1}-06-30")
        if s0 is None or s1 is None:
            continue
        share_change = math.log(s1 / s0)
        ret = math.log(nxt / value) - share_change
        if abs(share_change) <= MAX_SHARE_CHANGE and abs(ret) <= MAX_RETURN:
            out[year] = ret
    return out


def insider_ratio(months: Mapping[str, Sequence[float]], year: int) -> float:
    """(purchase filings - sale filings) / both, July of year-1 to June of year; 0 without trades."""
    cells = [c for m, c in months.items() if f"{year - 1}-07" <= m <= f"{year}-06"]
    buys, sells = sum(c[2] for c in cells), sum(c[3] for c in cells)
    return (buys - sells) / (buys + sells) if buys + sells else 0.0


@dataclass
class Row:
    cik: str
    year: int
    ret: float
    raw: dict[str, float] = field(default_factory=dict)
    x: dict[str, float] = field(default_factory=dict)
    """Inputs ranked within the year, -0.5 to 0.5."""


def build_rows(
    panel: Panel,
    public_float: Mapping[str, Sequence[tuple[str, float, str]]],
    shares: Mapping[str, Sequence[tuple[str, float, str]]],
    insider: Mapping[str, Mapping[str, Sequence[float]]],
    short_interest: Mapping[str, Sequence[tuple[str, float, float]]] | None = None,
    tickers: Mapping[str, Sequence[str]] | None = None,
) -> list[Row]:
    rows: list[Row] = []
    for cik, pf_rows in public_float.items():
        years = panel.get(cik)
        floats = june_floats(pf_rows)
        if not years or len(floats) < 3:
            continue
        returns = float_returns(floats, shares.get(cik, ()))
        for year in range(FIRST_YEAR, LAST_YEAR + 1):
            last, before = years.get(year - 1), years.get(year - 2)
            if year not in returns or year - 2 not in returns or year - 1 not in floats or last is None:
                continue
            if not last.us or last.revenue < MIN_REVENUE or not last.end.endswith("12-31") and last.end[5:7] != "12":
                continue
            raw = {
                "value": math.log(floats[year - 1] / last.revenue),
                "momentum": returns[year - 2],
                "size": math.log(floats[year - 1]),
                "insider": insider_ratio(insider.get(cik, {}), year),
            }
            if before is not None:
                raw["growth"] = float(np.clip(last.revenue / before.revenue - 1, -0.5, 1.0))
            if last.margin is not None:
                raw["margin"] = last.margin
            if short_interest is not None and tickers is not None and year >= 2018:
                for ticker in tickers.get(cik, ()):
                    si = short_interest_at(short_interest.get(ticker, ()), f"{year}-05-31")
                    if si is not None:
                        raw["short"] = si
                        break
            rows.append(Row(cik, year, returns[year], raw))
    rank_within_years(rows)
    return rows


def rank_within_years(rows: Sequence[Row]) -> None:
    """Each input's percentile rank among the year's companies, minus 0.5;
    0 (the middle) where a company lacks it."""
    names = {n for r in rows for n in r.raw}
    for year in {r.year for r in rows}:
        group = [r for r in rows if r.year == year]
        for name in names:
            have = [r for r in group if name in r.raw]
            if len(have) < 2:
                continue
            order = np.argsort(np.argsort([r.raw[name] for r in have], kind="stable"), kind="stable")
            for r, rank in zip(have, order, strict=True):
                r.x[name] = float(rank) / (len(have) - 1) - 0.5
        for r in group:
            for name in names:
                r.x.setdefault(name, 0.0)


# --- Model and scores --------------------------------------------------------------------------


def fit_logistic(x: np.ndarray, y: np.ndarray, l2: float = L2, iterations: int = 50) -> np.ndarray:
    """Coefficients (intercept first) by Newton's method, with a small
    ridge penalty on the slopes."""
    design = np.column_stack([np.ones(len(x)), x])
    b = np.zeros(design.shape[1])
    penalty = np.full(design.shape[1], l2 * len(x))
    penalty[0] = 0.0
    for _ in range(iterations):
        p = 1.0 / (1.0 + np.exp(-design @ b))
        gradient = design.T @ (p - y) + penalty * b
        hessian = design.T @ (design * (p * (1 - p))[:, None]) + np.diag(penalty)
        step = np.linalg.solve(hessian, gradient)
        b -= step
        if np.max(np.abs(step)) < 1e-8:
            break
    return b


def predict(b: np.ndarray, x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-(b[0] + x @ b[1:])))


def spearman(a: np.ndarray, b: np.ndarray) -> float:
    ra, rb = np.argsort(np.argsort(a)), np.argsort(np.argsort(b))
    return float(np.corrcoef(ra, rb)[0, 1])


def labels(rows: Sequence[Row]) -> np.ndarray:
    """1 where the return beat the year's median."""
    medians = {y: float(np.median([r.ret for r in rows if r.year == y])) for y in {r.year for r in rows}}
    return np.array([float(r.ret > medians[r.year]) for r in rows])


def walk_forward(rows: Sequence[Row], inputs: Sequence[str], first_test: int) -> dict[str, Any]:
    usable = [r for r in rows if r.year >= (2018 if "short" in inputs else FIRST_YEAR)]
    y_all = labels(usable)
    by_year: dict[str, dict[str, float]] = {}
    p_all: list[float] = []
    y_out: list[float] = []
    coef = np.zeros(len(inputs) + 1)
    for year in range(first_test, LAST_YEAR + 1):
        train = [i for i, r in enumerate(usable) if r.year < year]
        test = [i for i, r in enumerate(usable) if r.year == year]
        if not train or len(test) < 50:
            continue
        x = np.array([[usable[i].x[n] for n in inputs] for i in range(len(usable))])
        coef = fit_logistic(x[train], y_all[train])
        p = predict(coef, x[test])
        ret = np.array([usable[i].ret for i in test])
        top, bottom = p >= np.quantile(p, 0.8), p <= np.quantile(p, 0.2)
        by_year[str(year)] = {
            "companies": len(test),
            "ic": round(spearman(p, ret), 4),
            "top_minus_bottom_pp": round(float(ret[top].mean() - ret[bottom].mean()) * 100, 2),
            "brier": round(float(np.mean((p - y_all[test]) ** 2)), 5),
        }
        p_all.extend(p)
        y_out.extend(y_all[test])
    p_arr, y_arr = np.array(p_all), np.array(y_out)
    ics = [v["ic"] for v in by_year.values()]
    brier = float(np.mean((p_arr - y_arr) ** 2)) if len(p_arr) else float("nan")
    deciles = np.quantile(p_arr, np.linspace(0, 1, 11)) if len(p_arr) else np.array([])
    reliability = []
    for lo, hi in zip(deciles[:-1], deciles[1:], strict=True):
        mask = (p_arr >= lo) & (p_arr <= hi)
        if mask.any():
            reliability.append([round(float(p_arr[mask].mean()), 3), round(float(y_arr[mask].mean()), 3)])
    return {
        "inputs": list(inputs),
        "test_years": f"{first_test}-{LAST_YEAR}",
        "predictions": len(p_arr),
        "mean_ic": round(float(np.mean(ics)), 4) if ics else None,
        "years_ic_positive": f"{sum(ic > 0 for ic in ics)} of {len(ics)}",
        "mean_top_minus_bottom_pp": round(float(np.mean([v["top_minus_bottom_pp"] for v in by_year.values()])), 2)
        if by_year
        else None,
        "brier": round(brier, 5),
        "brier_skill_vs_coin": round(1 - brier / 0.25, 5),
        "reliability_mean_p_vs_rate": reliability,
        "coefficients_last_fit": dict(zip(("intercept", *inputs), (round(float(c), 4) for c in coef), strict=True)),
        "by_year": by_year,
    }


def factor_ics(rows: Sequence[Row], names: Sequence[str]) -> dict[str, dict[str, Any]]:
    """Each input's own rank correlation with the next 12 months' return,
    year by year: which way it pointed, and how steadily."""
    out = {}
    for name in names:
        ics = {}
        for year in range(FIRST_YEAR, LAST_YEAR + 1):
            have = [r for r in rows if r.year == year and name in r.raw]
            if len(have) >= 50:
                feature, ret = np.array([r.raw[name] for r in have]), np.array([r.ret for r in have])
                ics[str(year)] = round(spearman(feature, ret), 3)
        if ics:
            out[name] = {
                "mean": round(float(np.mean(list(ics.values()))), 4),
                "years_positive": f"{sum(v > 0 for v in ics.values())} of {len(ics)}",
                "by_year": ics,
            }
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evaluation.returns", description=__doc__)
    parser.add_argument("--out", type=Path, default=RESULTS_PATH)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    panel = build_panel(load_frames(FRAMES_DIR))
    rows = build_rows(
        panel,
        load_public_float(FRAMES_DIR),
        load_public_float(FRAMES_DIR, SHARES_TAG),
        load_insider(INSIDER_DIR),
        load_short_interest(SHORT_INTEREST_DIR),
        ticker_map(),
    )
    per_year = {str(y): sum(r.year == y for r in rows) for y in range(FIRST_YEAR, LAST_YEAR + 1)}
    logger.info("Company-years: %d; by year: %s", len(rows), per_year)
    result: dict[str, Any] = {
        "description": "Walk-forward test of a 12-month outperformance model on a return measured from SEC "
        "public float and shares outstanding. Written by python -m evaluation.returns.",
        "company_years": len(rows),
        "by_year": per_year,
        "median_return_pct": {
            str(y): round(float(np.expm1(np.median([r.ret for r in rows if r.year == y]))) * 100, 1)
            for y in range(FIRST_YEAR, LAST_YEAR + 1)
            if any(r.year == y for r in rows)
        },
        "factor_ic": factor_ics(rows, (*FEATURES, "short")),
        "models": {},
    }
    for name, item in result["factor_ic"].items():
        logger.info("factor %s: mean IC %s (%s positive)", name, item["mean"], item["years_positive"])
    for name, (inputs, first_test) in MODELS.items():
        result["models"][name] = walk_forward(rows, inputs, first_test)
        m = result["models"][name]
        logger.info(
            "%s: IC %s (%s), top-bottom %s pp, Brier %s (skill %s)",
            name,
            m["mean_ic"],
            m["years_ic_positive"],
            m["mean_top_minus_bottom_pp"],
            m["brier"],
            m["brier_skill_vs_coin"],
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w") as f:
        json.dump(result, f, indent=1)
        f.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
