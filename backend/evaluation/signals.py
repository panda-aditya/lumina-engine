"""
evaluation/signals.py

Rolling-origin tests of the market signals (see docs/sentiment.md):

- **Market multiple** (log of public float / revenue, as
  `base_rates.market_multiple` measures it: floats that are most likely
  scaling mistakes are left out). For next-year growth: the app's two
  growth lines as of each year T, from size and recent growth alone and
  with the multiple, on the companies with a multiple. For the 5-year FCF
  margin: the base-rate margin line with and without the multiple.
- **Short interest** (FINRA, settlements from December 2017): days to
  cover (shares sold short / average daily volume) at the fiscal year end,
  and its change over the year.
- **News tone** (GDELT, from January 2017): the average tone of English
  news naming the company over the 12 months to the fiscal year end, and
  its change (the last 3 months against the 9 before).
- **Channel C**: whether measures of disagreement (how extreme the market
  multiple is, days to cover, insider trading activity, the spread of news
  tone) say how wide the growth range should be.

Growth (channel B): for each year T, the median growth line on (1, growth
anchor, market multiple), the app's line, is fitted on outcomes known by
the end of T, with and without the candidate, on the same companies, and
scored on fiscal year T -> T+1. A candidate passes if it lowers the pooled
mean absolute error and wins most years.

Spread (channel C): the 80th percentile of the absolute miss is fitted on
the app's spread inputs, with and without the candidate, and scored by the
pinball loss at 0.8 (lower is better) and by coverage (should be 80%).

Usage (from backend/, after python -m jobs.sentiment_data):
    python -m evaluation.signals                 # writes evaluation/results/signals.json
"""

from __future__ import annotations

import argparse
import bisect
import gzip
import json
import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from base_rates import SIZE_EDGES, growth_scale_features, margin_line_features, size_bucket
from jobs.base_rates import (
    FRAMES_DIR,
    MIN_BUCKET_OBSERVATIONS,
    Observation,
    _fit_lines,
    _fit_market_lines,
    attach_multiples,
    build_panel,
    load_frames,
    observations,
    quantile_regression,
)
from jobs.sentiment_data import (
    INSIDER_DIR,
    NEWS_PATH,
    SHORT_INTEREST_DIR,
    load_insider,
    load_news_tone,
    load_public_float,
    load_short_interest,
)

logger = logging.getLogger("evaluation.signals")

BACKEND_DIR = Path(__file__).resolve().parent.parent
RESULTS_PATH = BACKEND_DIR / "evaluation" / "results" / "signals.json"
TICKERS_PATH = BACKEND_DIR / "data" / "company_tickers.json.gz"
SETTLEMENT_WINDOW_DAYS = 45
"""Short interest is the latest settlement at most this long before the year end."""
MAX_DAYS_TO_COVER = 30.0
MIN_NEWS_DAYS = 30
"""Days with news in the 12 months to the year end, for a tone to count."""


# --- Features ----------------------------------------------------------------------------------


def _cik(value: str | int) -> str:
    return str(int(value))


def short_interest_at(rows: Sequence[tuple[str, float, float]], end: str) -> float | None:
    """log(1 + days to cover) at the latest settlement within
    SETTLEMENT_WINDOW_DAYS on or before `end`."""
    dates = [d for d, _, _ in rows]
    i = bisect.bisect_right(dates, end) - 1
    if i < 0:
        return None
    settled, short, adv = rows[i]
    if (date.fromisoformat(end) - date.fromisoformat(settled)).days > SETTLEMENT_WINDOW_DAYS or adv <= 0:
        return None
    return math.log1p(min(short / adv, MAX_DAYS_TO_COVER))


def news_tone_at(rows: Sequence[tuple[str, float]], end: str) -> tuple[float, float, float] | None:
    """(mean tone, change, standard deviation) of the daily tone over the
    year to `end`; the change is the last 3 months' mean minus the 9
    months' before."""
    start = (date.fromisoformat(end) - timedelta(days=365)).isoformat()
    split = (date.fromisoformat(end) - timedelta(days=91)).isoformat()
    year = [(d, v) for d, v in rows if start < d <= end]
    if len(year) < MIN_NEWS_DAYS:
        return None
    recent = [v for d, v in year if d > split]
    before = [v for d, v in year if d <= split]
    values = np.array([v for _, v in year])
    change = float(np.mean(recent) - np.mean(before)) if recent and before else 0.0
    return float(values.mean()), change, float(values.std())


def insider_activity_at(months: Mapping[str, Sequence[float]], end: str) -> float:
    """log(1 + open-market purchase and sale filings) in the 12 filing
    months to the year end."""
    last = end[:7]
    first = f"{int(end[:4]) - 1}{end[4:7]}"
    return math.log1p(sum(cell[2] + cell[3] for month, cell in months.items() if first < month <= last))


def ticker_map(path: Path = TICKERS_PATH) -> dict[str, list[str]]:
    """CIK -> its tickers, from SEC's current ticker file (cached)."""
    if not path.exists():
        from providers.sec import SECProvider
        from settings import Settings

        mapping = SECProvider(Settings.from_env().sec_user_agent).ticker_map()
        path.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(path, "wt", encoding="utf-8") as f:
            json.dump({ticker: list(value) for ticker, value in mapping.items()}, f)
    with gzip.open(path, "rt", encoding="utf-8") as f:
        raw = json.load(f)
    out: dict[str, list[str]] = {}
    for ticker, (cik, _) in raw.items():
        out.setdefault(_cik(cik), []).append(ticker)
    return out


@dataclass
class Row:
    obs: Observation
    features: dict[str, float] = field(default_factory=dict)

    def has(self, names: Sequence[str]) -> bool:
        return all(n in self.features for n in names)


def build_rows(
    growth: Sequence[Observation],
    short_interest: Mapping[str, Sequence[tuple[str, float, float]]],
    tickers: Mapping[str, Sequence[str]],
    news: Mapping[str, Sequence[tuple[str, float]]],
    insider: Mapping[str, Mapping[str, Sequence[float]]],
) -> list[Row]:
    rows = []
    for o in growth:
        if o.multiple is None:
            continue
        row = Row(o, {"multiple": o.multiple})
        cik = _cik(o.cik)
        for ticker in tickers.get(cik, ()):
            si = short_interest_at(short_interest.get(ticker, ()), o.end)
            if si is not None:
                year_before = (date.fromisoformat(o.end) - timedelta(days=365)).isoformat()
                row.features["short_dtc"] = si
                prior = short_interest_at(short_interest.get(ticker, ()), year_before)
                if prior is not None:
                    row.features["short_change"] = si - prior
                break
        tone = news_tone_at(news.get(cik, ()), o.end) if cik in news else None
        if tone is not None:
            row.features["news_tone"], row.features["news_tone_change"], row.features["news_tone_sd"] = tone
        if o.end >= "2009-12-31":
            row.features["insider_activity"] = insider_activity_at(insider.get(cik, {}), o.end)
        rows.append(row)
    return rows


# --- The market multiple ----------------------------------------------------------------------


def compare_market_growth(growth: Sequence[Observation], years: Sequence[int]) -> dict[str, Any]:
    """Mean absolute error (points) of next-year growth from the app's two
    lines as of each year T (`jobs.base_rates.fit_table`): size and recent
    growth alone, fitted on every observation, and with the market
    multiple, fitted on those with one. Scored on fiscal year T -> T+1 for
    the companies with a multiple."""
    by_year: dict[str, dict[str, float]] = {}
    errors: dict[str, list[float]] = {"base": [], "candidate": []}
    for year in years:
        train = [o for o in growth if o.outcome_year <= year]
        test = [o for o in growth if o.fiscal_year == year and o.multiple is not None]
        lines, _ = _fit_lines(train, lambda a: (1.0, a))
        market = _fit_market_lines(train)
        if market is None or not test:
            continue
        y = np.array([o.outcome for o in test])
        base = np.abs(y - np.array([np.dot(lines[size_bucket(o.revenue)], (1.0, o.predictor)) for o in test]))
        cand = np.abs(
            y - np.array([np.dot(market[size_bucket(o.revenue)], (1.0, o.predictor, o.multiple or 0.0)) for o in test])
        )
        errors["base"].extend(base)
        errors["candidate"].extend(cand)
        by_year[str(year)] = {
            "companies": len(test),
            "base": round(float(base.mean()) * 100, 2),
            "candidate": round(float(cand.mean()) * 100, 2),
        }
    pooled = {k: round(float(np.mean(v)) * 100, 3) if v else None for k, v in errors.items()}
    wins = sum(v["candidate"] < v["base"] for v in by_year.values())
    return {
        "inputs": ["multiple"],
        "observations": len(errors["base"]),
        "coverage": round(sum(o.multiple is not None for o in growth) / len(growth), 4) if growth else None,
        "pooled_mae_pp": pooled,
        "years_better": f"{wins} of {len(by_year)}",
        "passes": _passes(pooled, wins, len(by_year)),
        "by_year": by_year,
    }


def compare_market_margin(margin: Sequence[Observation], years: Sequence[int]) -> dict[str, Any]:
    """Mean absolute error (points) of the FCF margin five years on, from
    the base-rate margin line (one per size bucket) with and without the
    market multiple, on the company-years with a multiple; also for those
    that aren't FCF-positive (the companies whose default target uses it)."""
    rows = [o for o in margin if o.multiple is not None]

    def predict(train: Sequence[Observation], test: Sequence[Observation], with_multiple: bool) -> np.ndarray:
        def x(o: Observation) -> tuple[float, ...]:
            features = margin_line_features(o.predictor)
            return (*features, float(o.multiple or 0.0)) if with_multiple else features

        out = np.empty(len(test))
        for bucket in range(len(SIZE_EDGES) + 1):
            tr = [o for o in train if size_bucket(o.revenue) == bucket]
            idx = [i for i, o in enumerate(test) if size_bucket(o.revenue) == bucket]
            coef = quantile_regression(np.array([x(o) for o in tr]), np.array([o.outcome for o in tr]), 0.5)
            if idx:
                out[idx] = np.array([x(test[i]) for i in idx]) @ coef
        return out

    errors: dict[str, list[float]] = {"base": [], "candidate": [], "base_negative": [], "candidate_negative": []}
    by_year: dict[str, dict[str, float]] = {}
    for year in years:
        train = [o for o in rows if o.outcome_year <= year]
        test = [o for o in rows if o.fiscal_year == year]
        if not test:
            continue
        y = np.array([o.outcome for o in test])
        base, cand = np.abs(y - predict(train, test, False)), np.abs(y - predict(train, test, True))
        negative = np.array([o.predictor <= 0 for o in test])
        errors["base"].extend(base)
        errors["candidate"].extend(cand)
        errors["base_negative"].extend(base[negative])
        errors["candidate_negative"].extend(cand[negative])
        by_year[str(year)] = {
            "companies": len(test),
            "base": round(float(base.mean()) * 100, 2),
            "candidate": round(float(cand.mean()) * 100, 2),
        }
    pooled = {k: round(float(np.mean(v)) * 100, 3) if v else None for k, v in errors.items()}
    wins = sum(v["candidate"] < v["base"] for v in by_year.values())
    return {
        "inputs": ["multiple"],
        "observations": len(errors["base"]),
        "not_fcf_positive": len(errors["base_negative"]),
        "pooled_mae_pp": pooled,
        "years_better": f"{wins} of {len(by_year)}",
        "passes": _passes({"base": pooled["base"], "candidate": pooled["candidate"]}, wins, len(by_year)),
        "by_year": by_year,
    }


# --- Growth (channel B) ------------------------------------------------------------------------


def _passes(pooled: Mapping[str, float | None], wins: int, years: int) -> bool:
    """Lower pooled error, and better in most years."""
    base, candidate = pooled["base"], pooled["candidate"]
    return base is not None and candidate is not None and candidate < base and wins > years / 2


BASE = ("multiple",)


def _design(rows: Sequence[Row], names: Sequence[str]) -> np.ndarray:
    return np.array([(1.0, r.obs.predictor, *(r.features[n] for n in names)) for r in rows])


def _fit_predict(train: Sequence[Row], test: Sequence[Row], names: Sequence[str], by_bucket: bool) -> np.ndarray:
    """Median-line predictions for `test`: one line per size bucket (as the
    app fits them) or, with too few rows, one line with a bucket intercept."""
    if by_bucket:
        out = np.empty(len(test))
        for bucket in range(len(SIZE_EDGES) + 1):
            tr = [r for r in train if size_bucket(r.obs.revenue) == bucket]
            idx = [i for i, r in enumerate(test) if size_bucket(r.obs.revenue) == bucket]
            coef = quantile_regression(_design(tr, names), np.array([r.obs.outcome for r in tr]), 0.5)
            if idx:
                out[idx] = _design([test[i] for i in idx], names) @ coef
        return out

    def dummies(rows: Sequence[Row]) -> np.ndarray:
        return np.array([[size_bucket(r.obs.revenue) == b for b in range(1, len(SIZE_EDGES) + 1)] for r in rows])

    x_train = np.hstack([_design(train, names), dummies(train)])
    coef = quantile_regression(x_train, np.array([r.obs.outcome for r in train]), 0.5)
    return np.hstack([_design(test, names), dummies(test)]) @ coef


def _buckets_ok(rows: Sequence[Row]) -> bool:
    counts = [sum(size_bucket(r.obs.revenue) == b for r in rows) for b in range(len(SIZE_EDGES) + 1)]
    return min(counts) >= MIN_BUCKET_OBSERVATIONS


def compare_growth(rows: Sequence[Row], candidate: Sequence[str], years: Sequence[int]) -> dict[str, Any]:
    """Mean absolute error (points) of next-year growth, base line against
    base line + `candidate`, on the rows that have every input."""
    usable = [r for r in rows if r.has((*BASE, *candidate))]
    by_year: dict[str, dict[str, float]] = {}
    errors: dict[str, list[float]] = {"base": [], "candidate": []}
    pooled_lines = False
    for year in years:
        train = [r for r in usable if r.obs.outcome_year <= year]
        test = [r for r in usable if r.obs.fiscal_year == year]
        if len(train) < 50 or not test:
            continue
        by_bucket = _buckets_ok(train)
        pooled_lines |= not by_bucket
        y = np.array([r.obs.outcome for r in test])
        base = np.abs(y - _fit_predict(train, test, BASE, by_bucket))
        cand = np.abs(y - _fit_predict(train, test, (*BASE, *candidate), by_bucket))
        errors["base"].extend(base)
        errors["candidate"].extend(cand)
        by_year[str(year)] = {
            "companies": len(test),
            "base": round(float(base.mean()) * 100, 2),
            "candidate": round(float(cand.mean()) * 100, 2),
        }
    pooled = {k: round(float(np.mean(v)) * 100, 3) if v else None for k, v in errors.items()}
    wins = sum(v["candidate"] < v["base"] for v in by_year.values())
    return {
        "inputs": list(candidate),
        "observations": len(errors["base"]),
        "lines": "one per size bucket" if not pooled_lines else "pooled with size intercepts (too few per bucket)",
        "pooled_mae_pp": pooled,
        "years_better": f"{wins} of {len(by_year)}",
        "passes": _passes(pooled, wins, len(by_year)),
        "by_year": by_year,
    }


# --- Spread (channel C) ------------------------------------------------------------------------

SCALE_Q = 0.8


def _pinball(y: np.ndarray, pred: np.ndarray, q: float) -> np.ndarray:
    r = y - pred
    return np.maximum(q * r, (q - 1) * r)


def _scale_design(rows: Sequence[Row], names: Sequence[str], center: Mapping[str, float]) -> np.ndarray:
    return np.array(
        [
            (
                *growth_scale_features(r.obs.predictor, r.obs.volatility, r.obs.revenue),
                *(abs(r.features[n] - center[n]) if n in center else r.features[n] for n in names),
            )
            for r in rows
        ]
    )


def compare_spread(rows: Sequence[Row], candidate: Sequence[str], years: Sequence[int]) -> dict[str, Any]:
    """The 80th-percentile miss, from the app's spread inputs with and
    without `candidate`. "multiple" enters as its distance from the
    training median (how unusual the market's view is)."""
    usable = [r for r in rows if r.has((*BASE, *candidate))]
    by_year: dict[str, dict[str, float]] = {}
    loss: dict[str, list[float]] = {"base": [], "candidate": []}
    covered: dict[str, list[bool]] = {"base": [], "candidate": []}
    for year in years:
        train = [r for r in usable if r.obs.outcome_year <= year]
        test = [r for r in usable if r.obs.fiscal_year == year]
        if len(train) < 50 or not test:
            continue
        by_bucket = _buckets_ok(train)
        miss_train = np.abs(np.array([r.obs.outcome for r in train]) - _fit_predict(train, train, BASE, by_bucket))
        miss_test = np.abs(np.array([r.obs.outcome for r in test]) - _fit_predict(train, test, BASE, by_bucket))
        center = {"multiple": float(np.median([r.features["multiple"] for r in train]))}
        scores = {}
        for name, names in (("base", ()), ("candidate", tuple(candidate))):
            coef = quantile_regression(_scale_design(train, names, center), miss_train, SCALE_Q)
            scale = np.maximum(_scale_design(test, names, center) @ coef, 0.0)
            scores[name] = float(_pinball(miss_test, scale, SCALE_Q).mean())
            loss[name].extend(_pinball(miss_test, scale, SCALE_Q))
            covered[name].extend(miss_test <= scale)
        by_year[str(year)] = {"companies": len(test), **{k: round(v * 100, 3) for k, v in scores.items()}}
    pooled = {k: round(float(np.mean(v)) * 100, 4) if v else None for k, v in loss.items()}
    coverage = {k: round(float(np.mean(v)), 3) if v else None for k, v in covered.items()}
    wins = sum(v["candidate"] < v["base"] for v in by_year.values())
    return {
        "inputs": list(candidate),
        "observations": len(loss["base"]),
        "pooled_pinball_pp": pooled,
        "coverage": coverage,
        "years_better": f"{wins} of {len(by_year)}",
        "passes": _passes(pooled, wins, len(by_year)),
        "by_year": by_year,
    }


# --- Runner ------------------------------------------------------------------------------------

GROWTH_CANDIDATES: dict[str, tuple[tuple[str, ...], range]] = {
    "short_interest": (("short_dtc",), range(2018, 2025)),
    "short_interest_change": (("short_change",), range(2019, 2025)),
    "news_tone": (("news_tone",), range(2018, 2025)),
    "news_tone_change": (("news_tone_change",), range(2018, 2025)),
}
SPREAD_CANDIDATES: dict[str, tuple[tuple[str, ...], range]] = {
    "multiple_extremity": (("multiple",), range(2017, 2025)),
    "insider_activity": (("insider_activity",), range(2017, 2025)),
    "short_interest": (("short_dtc",), range(2018, 2025)),
    "news_tone_dispersion": (("news_tone_sd",), range(2018, 2025)),
}


def run(rows: Sequence[Row]) -> dict[str, Any]:
    """Every candidate whose inputs some rows have (news tone only once
    its data is fetched)."""

    def skip(inputs: Sequence[str]) -> bool:
        return not any(r.has(inputs) for r in rows)

    out: dict[str, Any] = {"growth": {}, "spread": {}}
    for name, (inputs, years) in GROWTH_CANDIDATES.items():
        if not skip(inputs):
            out["growth"][name] = compare_growth(rows, inputs, years)
            logger.info("growth %s: %s", name, {k: out["growth"][name][k] for k in ("pooled_mae_pp", "years_better")})
    for name, (inputs, years) in SPREAD_CANDIDATES.items():
        if not skip(inputs):
            out["spread"][name] = compare_spread(rows, inputs, years)
            logger.info(
                "spread %s: %s",
                name,
                {k: out["spread"][name][k] for k in ("pooled_pinball_pp", "coverage", "years_better")},
            )
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evaluation.signals", description=__doc__)
    parser.add_argument("--out", type=Path, default=RESULTS_PATH)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    growth, margin = observations(build_panel(load_frames(FRAMES_DIR)))
    public_float = load_public_float(FRAMES_DIR)
    growth, margin = attach_multiples(growth, public_float), attach_multiples(margin, public_float)
    market = {
        "growth": compare_market_growth(growth, range(2017, 2025)),
        "fcf_margin_5y": compare_market_margin(margin, range(2017, 2021)),
    }
    for name, result in market.items():
        logger.info("market multiple, %s: %s", name, {k: result[k] for k in ("pooled_mae_pp", "years_better")})
    news = load_news_tone(NEWS_PATH) if NEWS_PATH.exists() else {}
    rows = build_rows(growth, load_short_interest(SHORT_INTEREST_DIR), ticker_map(), news, load_insider(INSIDER_DIR))
    coverage = {
        name: sum(name in r.features for r in rows)
        for name in ("multiple", "short_dtc", "short_change", "news_tone", "insider_activity")
    }
    logger.info("Rows with a market multiple: %d; inputs: %s", len(rows), coverage)
    result = {
        "description": "Rolling-origin tests of the market multiple, short interest, news tone and disagreement "
        "measures. Written by python -m evaluation.signals.",
        "rows_with_inputs": coverage,
        "news_companies": len(news),
        "market_multiple": market,
        **run(rows),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w") as f:
        json.dump(result, f, indent=1)
        f.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
