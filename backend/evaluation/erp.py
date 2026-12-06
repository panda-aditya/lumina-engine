"""
evaluation/erp.py

Fits and tests the equity-risk-premium nowcast (roadmap channel A), and
writes erp_nowcast.json, which the app reads.

The target is Damodaran's implied ERP for the S&P 500, published at the
start of each month. Each candidate predicts month m's premium using only
what was known by then, and is scored by its mean absolute error from
January 2012 (three years of history to fit on first):

- the constant 5.5% the app used before;
- the expanding mean of past premiums;
- the roadmap's mapping: a + lambda x (credit spread - its 10-year median),
  fitted on the months before;
- the last published premium (month m-1);
- the nowcast: the last published premium plus the month's changes in the
  credit spread, the 10-year yield and the VIX, with coefficients fitted
  on the months before (no intercept).

Usage (from backend/):
    python -m evaluation.erp            # fetch, test, rewrite erp_nowcast.json
"""

from __future__ import annotations

import argparse
import bisect
import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

import numpy as np

from erp import NOWCAST_PATH, NOWCAST_SERIES
from financial_models import DEFAULT_EQUITY_RISK_PREMIUM
from providers.damodaran import DamodaranProvider
from providers.fred import FREDProvider

EVAL_START = "2012-01-01"
MEDIAN_WINDOW = 120  # months


def value_on(rows: Sequence[tuple[str, float]], day: str) -> float:
    """The latest observation on or before `day`."""
    dates = [d for d, _ in rows]
    i = bisect.bisect_right(dates, day) - 1
    if i < 0:
        raise ValueError(f"no observation on or before {day}")
    return rows[i][1]


def evaluate(erp: Sequence[tuple[str, float]], series: Mapping[str, Sequence[tuple[str, float]]]) -> dict[str, object]:
    months = [d for d, _ in erp]
    target = np.array([v for _, v in erp])  # percent
    x = {sid: np.array([value_on(series[sid], d) for d in months]) for sid in NOWCAST_SERIES}
    n, start = len(months), next(i for i, d in enumerate(months) if d >= EVAL_START)

    predictions: dict[str, np.ndarray] = {
        "constant": np.full(n, DEFAULT_EQUITY_RISK_PREMIUM * 100),
        "expanding_mean": np.array([target[:i].mean() if i else np.nan for i in range(n)]),
        "last_published": np.r_[np.nan, target[:-1]],
    }
    spread = x["BAA10Y"]
    deviation = np.array([spread[i] - np.median(spread[max(0, i - MEDIAN_WINDOW) : i + 1]) for i in range(n)])
    mapping = np.full(n, np.nan)
    changes = np.column_stack([np.diff(x[sid]) for sid in NOWCAST_SERIES])  # row k: month k -> k+1
    step = np.diff(target)
    nowcast = np.full(n, np.nan)
    coefficients = np.zeros(len(NOWCAST_SERIES))
    for i in range(start, n):
        design = np.column_stack([np.ones(i), deviation[:i]])
        a, lam = np.linalg.lstsq(design, target[:i], rcond=None)[0]
        mapping[i] = a + lam * deviation[i]
        coefficients = np.linalg.lstsq(changes[: i - 1], step[: i - 1], rcond=None)[0]
        nowcast[i] = target[i - 1] + changes[i - 1] @ coefficients
    predictions["spread_mapping"] = mapping
    predictions["nowcast"] = nowcast

    def mae(pred: np.ndarray) -> float:
        return round(float(np.mean(np.abs(pred[start:] - target[start:]))), 3)

    final = np.linalg.lstsq(changes, step, rcond=None)[0]
    by_year: dict[str, dict[str, float]] = {}
    for year in sorted({d[:4] for d in months[start:]}):
        rows = [i for i in range(start, n) if months[i].startswith(year)]
        by_year[year] = {
            name: round(float(np.mean(np.abs(predictions[name][rows] - target[rows]))), 3)
            for name in ("last_published", "nowcast")
        }
    return {
        "fitted_through": months[-1],
        "evaluated_from": months[start],
        "months_evaluated": n - start,
        "coefficients": {sid: round(float(c), 4) for sid, c in zip(NOWCAST_SERIES, final, strict=True)},
        "mae_pp": {name: mae(pred) for name, pred in predictions.items()},
        "nowcast_better_years": sum(v["nowcast"] < v["last_published"] for v in by_year.values()),
        "years": len(by_year),
        "by_year_mae_pp": by_year,
        "latest_published": {"date": months[-1], "erp_pct": float(target[-1])},
        "spread_mapping_lambda": round(float(lam), 3),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evaluation.erp", description=__doc__)
    parser.add_argument("--out", default=str(NOWCAST_PATH), help="where to write the fitted nowcast")
    args = parser.parse_args(argv)

    erp = DamodaranProvider().implied_erp()
    fred = FREDProvider("")
    series = {sid: fred.observations(sid, start="2008-01-01") for sid in NOWCAST_SERIES}
    result = evaluate(erp, series)
    result = {
        "description": (
            "Nowcast of Damodaran's implied ERP: last published value (percent) plus coefficient x change "
            "since its date, for each series. Written by python -m evaluation.erp."
        ),
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%d"),
        **result,
    }
    with open(args.out, "w") as f:
        json.dump(result, f, indent=1)
        f.write("\n")
    print(json.dumps({k: result[k] for k in ("coefficients", "mae_pp", "nowcast_better_years", "years")}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
