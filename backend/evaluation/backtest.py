"""
evaluation/backtest.py

Point-in-time backtest of the model's revenue-growth and FCF-margin
forecasts over the fixed evaluation universe (evaluation/universe.py).

For each company, and each fiscal year t from its 2018 fiscal year on:

1. **Origin.** The forecast is made on the day FY t's revenue was first
   filed (its 10-K), from only the facts filed by that day: the store's
   as-of view (store/repository.py), parsed exactly as the app parses it.
2. **Forecast.** The app's own defaults (`valuation_service.model_defaults`)
   with the base-rate table as of fiscal year t-1 (base_rates.py: fitted
   only on outcomes known by then): near-term growth, the adaptive
   projection length, the target margin, the default terminal growth, and
   the app's Monte Carlo draws (`MonteCarloSimulator.draw`: same trial
   count, same seed) for the P10/P50/P90 of annualized revenue growth and
   of the FCF margin 1-5 years out. Revenue and margins don't depend on the
   discount rate, so no market data is needed.
3. **Realized.** Each later year as first published: year k's growth is
   k's revenue over k-1's, both from k's own 10-K, so a prior year that was
   later restated (a divestiture, an accounting change) is compared on the
   same basis; multi-year growth chains these. The FCF margin is the one in
   year k's 10-K.
4. **Baselines.** Naive forecasts a model should beat: last year's growth
   held flat, the historical CAGR, the growth anchor without the fade, zero
   growth, and last year's FCF margin.

Usage (from backend/):
    python -m evaluation.backtest --fetch    # fetch companyfacts for the universe into the eval DB, then run
    python -m evaluation.backtest            # run from what's stored
    python -m evaluation.backtest --half dev # one fixed half of the universe (dev or confirm)
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import logging
import math
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, fields
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

from base_rates import BaseRates, BaseRateTable, load_base_rates
from demo_data import DEMO_RISK_FREE_RATE
from evaluation.universe import UNIVERSE_CSV, UniverseMember, load_universe
from financial_models import (
    DEFAULT_DEBT_WEIGHT,
    DEFAULT_EQUITY_RISK_PREMIUM,
    DEFAULT_TAX_RATE,
    pre_tax_cost_of_debt,
)
from monte_carlo import DiscountRateSpec, MonteCarloSimulator, UncertaintySpec, margin_uncertainty
from schemas import ValuationRequest
from sec_parser import FinancialHistory, parse_company_facts, revenue_first_filed
from store.repository import Repository, to_iso
from valuation_engine import CompanyInputs, compute_fcf_profile, compute_historical_revenue_cagr, run_dcf
from valuation_service import model_defaults

logger = logging.getLogger("evaluation.backtest")

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB = BACKEND_DIR / "data" / "evaluation.db"
RESULTS_DIR = Path(__file__).resolve().parent / "results"

_APP_DEFAULTS = ValuationRequest()
TERMINAL_GROWTH = _APP_DEFAULTS.terminal_growth
N_TRIALS = _APP_DEFAULTS.n_trials
TREAT_SBC_AS_EXPENSE = _APP_DEFAULTS.treat_sbc_as_expense
SEED = 42  # MonteCarloSimulator's default: the distribution the app shows

HORIZONS = (1, 2, 3, 4, 5)
REPORTED_HORIZONS = (1, 3, 5)
QUANTITIES = ("revenue_growth", "fcf_margin")
BASELINES = {
    "revenue_growth": ("base_rate_only", "last_year", "historical_cagr", "anchor_flat", "zero"),
    "fcf_margin": ("last_year",),
}
INTERVAL_ALPHA = 0.2  # P10-P90 is a central 80% interval
EXTREME_GROWTH = 1.0  # a realized year-over-year move beyond +/-100%

# Revenue and margins don't depend on the discount rate; it only bounds the
# terminal-growth draw (WACC - 1 point), which a typical WACC never reaches.
BACKTEST_DISCOUNT = DiscountRateSpec(
    risk_free_rate=DEMO_RISK_FREE_RATE,
    equity_risk_premium=DEFAULT_EQUITY_RISK_PREMIUM,
    debt_weight=DEFAULT_DEBT_WEIGHT,
    cost_of_debt=pre_tax_cost_of_debt(DEMO_RISK_FREE_RATE),
    tax_rate=DEFAULT_TAX_RATE,
)
BACKTEST_WACC = 0.09

GROWTH_BUCKETS = (
    ("<5%", -math.inf, 0.05),
    ("5-15%", 0.05, 0.15),
    ("15-30%", 0.15, 0.30),
    (">=30%", 0.30, math.inf),
)
# Consecutive fiscal years: 52/53-week years and small year-end shifts.
_ANNUAL_GAP_DAYS = (330, 400)

HALF_SEED = 2026
HALVES = ("dev", "confirm")


def universe_half(members: Sequence[UniverseMember], half: str) -> list[UniverseMember]:
    """One of two fixed, seeded halves of the universe. A model change is
    developed on "dev"; "confirm" is run once at the end, to check the
    choices made while looking at dev results carry over."""
    if half not in HALVES:
        raise ValueError(f"half must be one of {HALVES}")
    ordered = sorted(members, key=lambda m: m.cik)
    order = np.random.default_rng(HALF_SEED).permutation(len(ordered))
    picked = order[: len(ordered) // 2] if half == "dev" else order[len(ordered) // 2 :]
    return [ordered[i] for i in sorted(picked)]


# --- Vintages: each fiscal year as first published ------------------------------


@dataclass(frozen=True)
class Vintage:
    """A company's financials on the day one fiscal year's 10-K revenue was
    first filed, from the facts filed by that day."""

    period_end: str
    filed: str
    history: FinancialHistory
    prior_end: str | None
    """The previous fiscal year's end in this filing, if it is one year earlier."""
    growth: float | None
    """This year's revenue growth over the prior year, both as published in this filing."""
    fcf_margin: float | None
    """This year's FCF margin as published in this filing."""

    @property
    def fiscal_year(self) -> int:
        return fiscal_year_of(self.period_end)


def fiscal_year_of(period_end: str) -> int:
    """The calendar year in which most of a fiscal year falls (the Compustat
    convention): a year ending in June-December is that year, one ending in
    January-May the year before. Taken from the date, not the filer's own
    label, so every company's years line up."""
    end = date.fromisoformat(period_end)
    return end.year if end.month >= 6 else end.year - 1


def _vintage(period_end: str, filed: str, history: FinancialHistory) -> Vintage:
    ends, revenue = history.period_ends, history.revenue
    prior_end = growth = None
    if len(ends) >= 2:
        gap = (date.fromisoformat(ends[-1]) - date.fromisoformat(ends[-2])).days
        if _ANNUAL_GAP_DAYS[0] <= gap <= _ANNUAL_GAP_DAYS[1]:
            prior_end, growth = ends[-2], revenue[-1] / revenue[-2] - 1
    margin = compute_fcf_profile(history, treat_sbc_as_expense=TREAT_SBC_AS_EXPENSE).margins[-1]
    return Vintage(period_end, filed, history, prior_end, growth, margin)


def load_vintages(repo: Repository, cik: str, first_period_end: str) -> tuple[list[Vintage], Counter[str]]:
    """Every fiscal year ending on or after `first_period_end`, each parsed
    from only the facts filed by the day its revenue was first filed."""
    skipped: Counter[str] = Counter()
    full = repo.company_facts(cik)
    if full is None:
        skipped["company_not_stored"] += 1
        return [], skipped
    vintages: list[Vintage] = []
    for end, filed in sorted(revenue_first_filed(full).items()):
        if end < first_period_end:
            continue
        data = repo.company_facts(cik, as_of=date.fromisoformat(filed))
        history = parse_company_facts(data) if data else None
        if history is None or history.period_ends[-1] != end:
            # The year wasn't the latest one when first filed (e.g. it was
            # first tagged as a comparative in a later 10-K): no clean origin.
            skipped["year_not_current_when_filed"] += 1
            continue
        vintages.append(_vintage(end, filed, history))
    return vintages, skipped


# --- The model's forecast at an origin ---------------------------------------------


@dataclass(frozen=True)
class Forecast:
    growth_anchor: float
    projection_years: int
    starting_margin: float
    target_margin: float
    base_rate_margin: bool
    """True when the company isn't FCF-positive and the target margin is the
    base rate (`valuation_engine.default_target_margin`)."""
    growth_sd: float
    margin_sd: float
    growth: np.ndarray
    """(H,) base case: annualized revenue growth from the origin to each horizon."""
    growth_base_rate_only: np.ndarray
    """(H,) the same without the market multiple (equal to `growth` when
    the company had no public float)."""
    market_applied: bool
    margin: np.ndarray
    """(H,) base case: the FCF margin in each horizon's year."""
    growth_quantiles: np.ndarray
    """(3, H): P10, P50, P90 of annualized growth over the Monte Carlo trials."""
    margin_quantiles: np.ndarray
    """(3, H): P10, P50, P90 of the margin."""


def forecast(
    history: FinancialHistory,
    table: BaseRateTable,
    max_horizon: int = max(HORIZONS),
    n_trials: int = N_TRIALS,
    sentiment_mode: str = "apply",
) -> Forecast:
    """What the app would have shown for this history with default
    assumptions and this base-rate table (see valuation_service.build_valuation)."""
    revenue = history.revenue
    profile = compute_fcf_profile(history, treat_sbc_as_expense=TREAT_SBC_AS_EXPENSE)
    defaults = model_defaults(revenue, profile, table, history.public_float, sentiment_mode)
    growth, target, years = defaults.near_term_growth, defaults.target_margin, defaults.projection_years
    start = profile.current_margin if profile.current_margin is not None else target
    if years < max_horizon:
        raise ValueError(f"projection window ({years} years) is shorter than the horizon ({max_horizon})")
    uncertainty = UncertaintySpec(
        growth_sd=defaults.growth_sd, margin_sd=margin_uncertainty(target, target, defaults.margin_sd)
    )
    company = CompanyInputs(base_revenue=revenue[-1], starting_margin=start, net_cash=0.0, shares=1.0)
    base = run_dcf(company, growth, target, TERMINAL_GROWTH, BACKTEST_WACC, years)
    draws = MonteCarloSimulator(company, BACKTEST_DISCOUNT, beta=1.0, years=years).draw(
        n_trials, growth, target, TERMINAL_GROWTH, uncertainty, seed=SEED
    )
    paths = run_dcf(company, draws.growth, draws.margin, draws.terminal, draws.wacc, years)
    without_market = (
        run_dcf(company, defaults.growth_without_market, target, TERMINAL_GROWTH, BACKTEST_WACC, years)
        if defaults.market_applied
        else base
    )

    h = np.arange(1, max_horizon + 1, dtype=float)

    def annualized(revenue_paths: np.ndarray) -> np.ndarray:
        return (revenue_paths[:, :max_horizon] / company.base_revenue) ** (1.0 / h) - 1.0

    return Forecast(
        growth_anchor=defaults.growth_anchor,
        projection_years=years,
        starting_margin=start,
        target_margin=target,
        base_rate_margin=defaults.target_margin_source == "base_rate",
        growth_sd=uncertainty.growth_sd,
        margin_sd=uncertainty.margin_sd,
        growth=annualized(base.revenue)[0],
        growth_base_rate_only=annualized(without_market.revenue)[0],
        market_applied=defaults.market_applied,
        margin=base.margins[0, :max_horizon],
        growth_quantiles=np.percentile(annualized(paths.revenue), [10, 50, 90], axis=0),
        margin_quantiles=np.percentile(paths.margins[:, :max_horizon], [10, 50, 90], axis=0),
    )


# --- Observations ------------------------------------------------------------------------


@dataclass(frozen=True)
class Observation:
    cik: str
    company: str
    listed: bool
    """Whether the company still had a ticker when the universe was drawn."""
    origin_end: str
    origin_filed: str
    origin_fy: int
    growth_anchor: float
    base_rate_margin: bool
    """Whether the model's target margin was the base rate (not FCF-positive)."""
    market_applied: bool
    """Whether the market multiple set the near-term growth (the 10-K
    reported a public float)."""
    quantity: str
    """"revenue_growth" (annualized from the origin to the horizon) or
    "fcf_margin" (in the horizon's year)."""
    horizon: int
    realized: float
    model: float
    p10: float
    p50: float
    p90: float
    base_rate_only: float | None = None
    last_year: float | None = None
    historical_cagr: float | None = None
    anchor_flat: float | None = None
    zero: float | None = None


def realized_from(vintages: Sequence[Vintage], i: int, max_horizon: int) -> list[tuple[int, float, float | None]]:
    """(horizon, annualized growth, margin) for each later consecutive year
    after origin `i`, as first published; stops at the first gap."""
    out = []
    factor = 1.0
    for h in range(1, max_horizon + 1):
        j = i + h
        if j >= len(vintages) or vintages[j].prior_end != vintages[j - 1].period_end:
            break
        factor *= 1.0 + vintages[j].growth  # type: ignore[operator]  # set whenever prior_end is
        out.append((h, factor ** (1.0 / h) - 1.0, vintages[j].fcf_margin))
    return out


def origin_observations(
    member: UniverseMember,
    vintages: Sequence[Vintage],
    i: int,
    horizons: Sequence[int],
    n_trials: int,
    base_rates: BaseRates,
) -> list[Observation]:
    origin = vintages[i]
    realized = [r for r in realized_from(vintages, i, max(horizons)) if r[0] in horizons]
    if not realized:
        return []
    fc = forecast(origin.history, base_rates.as_of(origin.fiscal_year - 1), max(horizons), n_trials)
    common: dict[str, Any] = {
        "cik": member.cik,
        "company": member.name,
        "listed": bool(member.tickers),
        "origin_end": origin.period_end,
        "origin_filed": origin.filed,
        "origin_fy": origin.fiscal_year,
        "growth_anchor": fc.growth_anchor,
        "base_rate_margin": fc.base_rate_margin,
        "market_applied": fc.market_applied,
    }
    historical_cagr = compute_historical_revenue_cagr(origin.history.revenue)
    out = []
    for h, growth, margin in realized:
        k = h - 1
        out.append(
            Observation(
                **common,
                quantity="revenue_growth",
                horizon=h,
                realized=growth,
                model=float(fc.growth[k]),
                p10=float(fc.growth_quantiles[0, k]),
                p50=float(fc.growth_quantiles[1, k]),
                p90=float(fc.growth_quantiles[2, k]),
                base_rate_only=float(fc.growth_base_rate_only[k]),
                last_year=origin.growth,
                historical_cagr=historical_cagr,
                anchor_flat=fc.growth_anchor,
                zero=0.0,
            )
        )
        if margin is not None:
            out.append(
                Observation(
                    **common,
                    quantity="fcf_margin",
                    horizon=h,
                    realized=margin,
                    model=float(fc.margin[k]),
                    p10=float(fc.margin_quantiles[0, k]),
                    p50=float(fc.margin_quantiles[1, k]),
                    p90=float(fc.margin_quantiles[2, k]),
                    last_year=origin.fcf_margin,
                )
            )
    return out


@dataclass
class BacktestRun:
    observations: list[Observation]
    coverage: dict[str, Any]


def run_backtest(
    repo: Repository,
    members: Sequence[UniverseMember],
    *,
    horizons: Sequence[int] = HORIZONS,
    n_trials: int = N_TRIALS,
    base_rates: BaseRates | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> BacktestRun:
    base_rates = base_rates or load_base_rates()
    observations: list[Observation] = []
    skipped: Counter[str] = Counter()
    filers_by_year: Counter[int] = Counter()
    origins_by_year: Counter[int] = Counter()
    companies_with_data = companies_with_origins = entered_late = 0
    fetched = []
    for n, member in enumerate(members, 1):
        record = repo.company(member.cik)
        if record is not None:
            fetched.append(record.facts_fetched_at)
        vintages, why = load_vintages(repo, member.cik, member.period_end)
        skipped.update(why)
        if vintages:
            companies_with_data += 1
            # IPOs and spin-offs: SEC's 2018 frame includes revenue they reported in later filings.
            entered_late += vintages[0].period_end != member.period_end
        filers_by_year.update(v.fiscal_year for v in vintages)
        produced = False
        for i, origin in enumerate(vintages):
            if len(origin.history.revenue) < 2:
                skipped["origin_history_under_2_years"] += 1
                continue
            rows = origin_observations(member, vintages, i, horizons, n_trials, base_rates)
            if not rows:
                skipped["origin_nothing_realized_yet"] += 1
                continue
            produced = True
            origins_by_year[origin.fiscal_year] += 1
            observations.extend(rows)
        companies_with_origins += produced
        if progress:
            progress(n, len(members))

    one_year = [o.realized for o in observations if o.quantity == "revenue_growth" and o.horizon == 1]
    coverage = {
        "companies": len(members),
        "companies_with_data": companies_with_data,
        "companies_with_origins": companies_with_origins,
        "companies_first_filing_after_2018": entered_late,
        "origins": sum(origins_by_year.values()),
        "origins_by_fiscal_year": dict(sorted(origins_by_year.items())),
        "annual_filers_by_fiscal_year": dict(sorted(filers_by_year.items())),
        "observations": {
            f"{q}_h{h}": sum(1 for o in observations if o.quantity == q and o.horizon == h)
            for q in QUANTITIES
            for h in horizons
        },
        "skipped": dict(sorted(skipped.items())),
        "extreme_one_year_moves": sum(1 for g in one_year if abs(g) > EXTREME_GROWTH),
        "facts_fetched": [to_iso(min(fetched)), to_iso(max(fetched))] if fetched else None,
        "settings": {
            "n_trials": n_trials,
            "seed": SEED,
            "terminal_growth": TERMINAL_GROWTH,
            "treat_sbc_as_expense": TREAT_SBC_AS_EXPENSE,
            "horizons": list(horizons),
            "base_rate_tables": [t.as_of for t in base_rates.tables],
        },
    }
    return BacktestRun(observations, coverage)


# --- Scoring --------------------------------------------------------------------------------


def point_metrics(predicted: np.ndarray, realized: np.ndarray) -> dict[str, float]:
    """Errors are predicted - realized (positive bias = forecasts too high)."""
    err = np.asarray(predicted, dtype=float) - np.asarray(realized, dtype=float)
    return {
        "mae": float(np.mean(np.abs(err))),
        "median_ae": float(np.median(np.abs(err))),
        "rmse": float(np.sqrt(np.mean(err**2))),
        "bias": float(np.mean(err)),
    }


def interval_metrics(
    p10: np.ndarray, p50: np.ndarray, p90: np.ndarray, realized: np.ndarray, alpha: float = INTERVAL_ALPHA
) -> dict[str, float]:
    """Calibration of the P10-P90 interval: a well-calibrated forecast has
    10% of outcomes below P10, 50% below P50, 10% above P90. The interval
    score (Gneiting & Raftery, 2007) rewards narrow intervals and penalizes
    misses by 2/alpha times the distance outside; lower is better."""
    lo, mid, hi, y = (np.asarray(a, dtype=float) for a in (p10, p50, p90, realized))
    below, above = y < lo, y > hi
    score = (hi - lo) + (2 / alpha) * (lo - y) * below + (2 / alpha) * (y - hi) * above
    return {
        "inside_p10_p90": float(np.mean(~below & ~above)),
        "below_p10": float(np.mean(below)),
        "below_p50": float(np.mean(y < mid)),
        "above_p90": float(np.mean(above)),
        "mean_width": float(np.mean(hi - lo)),
        "interval_score": float(np.mean(score)),
    }


def rank_correlation(x: np.ndarray, y: np.ndarray) -> float | None:
    """Spearman rank correlation (None for fewer than 3 points)."""
    if len(x) < 3:
        return None
    rx, ry = np.argsort(np.argsort(x)), np.argsort(np.argsort(y))
    return float(np.corrcoef(rx, ry)[0, 1])


def growth_bucket(anchor: float) -> str:
    return next(name for name, lo, hi in GROWTH_BUCKETS if lo <= anchor < hi)


def _slices(observations: Sequence[Observation]) -> Iterable[tuple[str, list[Observation]]]:
    yield "all", list(observations)
    for name, _, _ in GROWTH_BUCKETS:
        yield f"anchor {name}", [o for o in observations if growth_bucket(o.growth_anchor) == name]
    for fy in sorted({o.origin_fy for o in observations}):
        yield f"origin FY{fy}", [o for o in observations if o.origin_fy == fy]
    yield "own margin target", [o for o in observations if not o.base_rate_margin]
    yield "base-rate margin target", [o for o in observations if o.base_rate_margin]
    yield "market multiple applied", [o for o in observations if o.market_applied]
    yield "no public float", [o for o in observations if not o.market_applied]
    yield "still listed", [o for o in observations if o.listed]
    yield "no longer listed", [o for o in observations if not o.listed]


def summarize(observations: Sequence[Observation], horizons: Sequence[int] = HORIZONS) -> list[dict[str, Any]]:
    """Accuracy and calibration per quantity, horizon and slice, with each
    baseline scored on the observations it has a value for."""
    records = []
    for quantity in QUANTITIES:
        for h in horizons:
            rows = [o for o in observations if o.quantity == quantity and o.horizon == h]
            for slice_name, subset in _slices(rows):
                if not subset:
                    continue
                y = np.array([o.realized for o in subset])
                model = np.array([o.model for o in subset])
                baselines = {}
                for name in BASELINES[quantity]:
                    have = [k for k, o in enumerate(subset) if getattr(o, name) is not None]
                    if not have:
                        continue
                    pred = np.array([getattr(subset[k], name) for k in have])
                    scored = point_metrics(pred, y[have])
                    model_mae = point_metrics(model[have], y[have])["mae"]
                    scored["n"] = len(have)
                    scored["model_mae_same_rows"] = model_mae
                    scored["skill"] = 1.0 - model_mae / scored["mae"] if scored["mae"] else 0.0
                    baselines[name] = scored
                records.append(
                    {
                        "quantity": quantity,
                        "horizon": h,
                        "slice": slice_name,
                        "n": len(subset),
                        "companies": len({o.cik for o in subset}),
                        "model": point_metrics(model, y),
                        "interval": interval_metrics(
                            np.array([o.p10 for o in subset]),
                            np.array([o.p50 for o in subset]),
                            np.array([o.p90 for o in subset]),
                            y,
                        ),
                        "baselines": baselines,
                        # Does past growth at least rank companies' future growth?
                        "anchor_rank_correlation": rank_correlation(np.array([o.growth_anchor for o in subset]), y),
                    }
                )
    return records


# --- Output ------------------------------------------------------------------------------------

_OBS_COLUMNS = [f.name for f in fields(Observation)]


def write_observations(observations: Iterable[Observation], path: Path) -> None:
    """Gzipped CSV, byte-for-byte reproducible (no timestamp in the header)."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=_OBS_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for o in observations:
        row = asdict(o)
        writer.writerow({k: (f"{v:.6g}" if isinstance(v, float) else v) for k, v in row.items()})
    with path.open("wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
        gz.write(buffer.getvalue().encode())


METHOD_NAMES = {
    "revenue_growth": {
        "model": "Model (app defaults)",
        "base_rate_only": "Model without the market multiple",
        "last_year": "Last year's growth",
        "historical_cagr": "Historical CAGR",
        "anchor_flat": "Growth anchor, no fade",
        "zero": "Zero growth",
    },
    "fcf_margin": {"model": "Model (app defaults)", "last_year": "Last year's margin"},
}
# The baseline shown beside the model in the breakdown tables.
BREAKDOWN_BASELINE = {"revenue_growth": "zero", "fcf_margin": "last_year"}


def _pp(x: float | None) -> str:
    return "-" if x is None else f"{x * 100:.1f}"


def _share(x: float) -> str:
    return f"{x:.0%}"


def render_summary(run: BacktestRun, records: Sequence[dict[str, Any]]) -> str:
    """Markdown tables of the results. Errors, biases and widths are in
    percentage points."""
    cov = run.coverage
    by_key = {(r["quantity"], r["horizon"], r["slice"]): r for r in records}
    skipped = ", ".join(f"{reason.replace('_', ' ')} {n}" for reason, n in cov["skipped"].items())
    lines = [
        "# Backtest summary",
        "",
        "Generated by `python -m evaluation.backtest`. See [docs/evaluation-baseline.md]"
        "(../../../docs/evaluation-baseline.md) for the method and how to read these tables.",
        "Errors, biases and widths are in percentage points; bias is forecast minus realized.",
        "",
        "## Coverage",
        "",
        f"- Companies: {cov['companies']} in the universe, {cov['companies_with_data']} with usable filings, "
        f"{cov['companies_with_origins']} with at least one scored forecast. "
        f"{cov['companies_first_filing_after_2018']} filed their first 10-K after their 2018 fiscal year "
        "(IPOs and spin-offs) and enter at that 10-K.",
        f"- Forecast origins scored: {cov['origins']}. One-year revenue moves beyond +/-100%: "
        f"{cov['extreme_one_year_moves']}.",
        f"- Not scored: {skipped or 'none'}.",
        f"- Filings fetched: {' to '.join(cov['facts_fetched'] or ['-'])}.",
        "",
        "| Fiscal year | Companies with a 10-K | Origins scored |",
        "|---|---:|---:|",
    ]
    for fy, n in cov["annual_filers_by_fiscal_year"].items():
        lines.append(f"| {fy} | {n} | {cov['origins_by_fiscal_year'].get(fy, 0)} |")

    for quantity, title in (
        ("revenue_growth", "Revenue growth (annualized from the origin to the horizon)"),
        ("fcf_margin", "FCF margin (in the horizon's year)"),
    ):
        names = METHOD_NAMES[quantity]
        horizons = sorted(h for q, h, sl in by_key if q == quantity and sl == "all")
        if not horizons:
            continue
        lines += ["", f"## {title}", "", "### Accuracy: mean / median absolute error", ""]
        lines += ["| Forecast | " + " | ".join(f"h={h}" for h in horizons) + " |", "|---" * (len(horizons) + 1) + "|"]
        for method, label in names.items():
            cells = []
            for h in horizons:
                r = by_key.get((quantity, h, "all"))
                m = (r["model"] if method == "model" else r["baselines"].get(method)) if r else None
                cells.append(f"{_pp(m['mae'])} / {_pp(m['median_ae'])}" if m else "-")
            lines.append(f"| {label} | " + " | ".join(cells) + " |")
        lines.append("| Observations | " + " | ".join(str(by_key[(quantity, h, "all")]["n"]) for h in horizons) + " |")

        lines += [
            "",
            "### Calibration of the model's P10-P90 band",
            "",
            "| h | n | Bias | Inside P10-P90 (target 80%) | Below P10 (10%) | Below P50 (50%) | Above P90 (10%) "
            "| Mean width | Interval score |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for h in horizons:
            r = by_key[(quantity, h, "all")]
            iv = r["interval"]
            lines.append(
                f"| {h} | {r['n']} | {_pp(r['model']['bias'])} | {_share(iv['inside_p10_p90'])} | "
                f"{_share(iv['below_p10'])} | {_share(iv['below_p50'])} | {_share(iv['above_p90'])} | "
                f"{_pp(iv['mean_width'])} | {_pp(iv['interval_score'])} |"
            )

        baseline = BREAKDOWN_BASELINE[quantity]
        rank_col = quantity == "revenue_growth"
        head = (
            f"| Slice | h | n | MAE | Median AE | Bias | {names[baseline]} MAE | Inside P10-P90 | Below P10 | "
            "Above P90 |" + (" Rank corr. |" if rank_col else "")
        )
        for heading, prefixes, hs in (
            ("By growth anchor at the origin", ("anchor",), (1, 3)),
            ("By origin fiscal year", ("origin",), (1,)),
            ("Companies still listed vs. no longer listed", ("still", "no longer"), (1, 3)),
            (
                "Own margin vs. the base-rate target (not FCF-positive)",
                ("own margin", "base-rate margin"),
                (1, 3, 5),
            ),
        ):
            if quantity != "fcf_margin" and heading.startswith("Own margin"):
                continue
            lines += ["", f"### {heading}", "", head, "|---|---:" + "|---:" * (head.count("|") - 3) + "|"]
            for r in records:
                if r["quantity"] != quantity or r["horizon"] not in hs or not r["slice"].startswith(prefixes):
                    continue
                m, iv, b = r["model"], r["interval"], r["baselines"].get(baseline)
                corr = r["anchor_rank_correlation"]
                lines.append(
                    f"| {r['slice']} | {r['horizon']} | {r['n']} | {_pp(m['mae'])} | {_pp(m['median_ae'])} | "
                    f"{_pp(m['bias'])} | {_pp(b['mae'] if b else None)} | {_share(iv['inside_p10_p90'])} | "
                    f"{_share(iv['below_p10'])} | {_share(iv['above_p90'])} |"
                    + (f" {'-' if corr is None else f'{corr:+.2f}'} |" if rank_col else "")
                )
    return "\n".join(lines) + "\n"


def write_results(run: BacktestRun, records: Sequence[dict[str, Any]], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    write_observations(run.observations, out_dir / "observations.csv.gz")
    (out_dir / "summary.json").write_text(json.dumps({"coverage": run.coverage, "results": records}, indent=1) + "\n")
    (out_dir / "summary.md").write_text(render_summary(run, records))


# --- Fetching -------------------------------------------------------------------------------


def fetch_facts(repo: Repository, sec: Any, members: Sequence[UniverseMember], *, refresh: bool = False) -> Counter:
    """Stores each member's companyfacts (all of its filings; the backtest
    reads them as of each origin). Already-stored companies are skipped
    unless `refresh`."""
    from jobs.ingest import refresh_company, utcnow
    from providers.base import ProviderError

    outcome: Counter[str] = Counter()
    for n, member in enumerate(members, 1):
        if not refresh and repo.company(member.cik) is not None:
            outcome["already_stored"] += 1
            continue
        try:
            refresh_company(repo, sec, member.cik, utcnow())
            outcome["fetched"] += 1
        except ProviderError as exc:
            logger.warning("CIK %s (%s): %s", member.cik, member.name, exc)
            outcome[exc.reason] += 1
        if n % 25 == 0:
            logger.info("Fetched %d/%d", n, len(members))
    return outcome


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="python -m evaluation.backtest", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--fetch", action="store_true", help="Fetch companyfacts for companies not yet stored")
    parser.add_argument("--refresh", action="store_true", help="With --fetch: re-fetch every company")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help=f"Evaluation database (default {DEFAULT_DB})")
    parser.add_argument("--universe", type=Path, default=UNIVERSE_CSV, help="Universe CSV")
    parser.add_argument("--limit", type=int, help="Only the first N companies (a quick check)")
    parser.add_argument("--half", choices=HALVES, help="Only one fixed half of the universe")
    parser.add_argument("--trials", type=int, default=N_TRIALS, help=f"Monte Carlo trials (default {N_TRIALS})")
    parser.add_argument("--out", type=Path, default=RESULTS_DIR, help=f"Results directory (default {RESULTS_DIR})")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    members = load_universe(args.universe)
    if args.half:
        members = universe_half(members, args.half)
    members = members[: args.limit]
    args.db.parent.mkdir(parents=True, exist_ok=True)
    repo = Repository(args.db)
    if args.fetch:
        from providers.sec import SECProvider
        from settings import Settings

        outcome = fetch_facts(repo, SECProvider(Settings.from_env().sec_user_agent), members, refresh=args.refresh)
        logger.info("Fetch: %s", dict(outcome))

    def progress(n: int, total: int) -> None:
        if n % 50 == 0 or n == total:
            logger.info("Backtested %d/%d companies", n, total)

    run = run_backtest(repo, members, n_trials=args.trials, progress=progress)
    records = summarize(run.observations)
    write_results(run, records, args.out)
    print(render_summary(run, records))
    return 0


if __name__ == "__main__":
    sys.exit(main())
