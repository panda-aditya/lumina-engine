"""
jobs/base_rates.py

Fits the base-rate tables in base_rates.json (see base_rates.py) from SEC
XBRL frames: one value per filer per calendar year, for each revenue,
operating cash flow, capex and stock-based compensation tag the parser
reads, from 2009 (when XBRL filing began) to the present.

Usage (from backend/, venv active):
    python -m jobs.base_rates --fetch     # download missing frames, then fit
    python -m jobs.base_rates             # fit from the frames already downloaded

Frames are cached in data/frames/ (about 15 MB, roughly 250 requests).
Re-run it once a year with --fetch --refresh to add a table for the year
just completed; every earlier table stays as it was fitted.

Reference class: every company with a US business address (frame `loc`
US-xx) and at least $100M of revenue in the year a prediction is made
from. Two limits, both documented in docs/evaluation-baseline.md:
- frames hold each value as last reported, so a restated figure replaces
  the original (the evaluation companies' own forecasts and outcomes stay
  as first published);
- frames carry no industry code, so banks, insurers and REITs are not
  excluded here, unlike in the evaluation universe.
"""

from __future__ import annotations

import argparse
import gzip
import json
import logging
import sys
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from base_rates import (
    BASE_RATES_PATH,
    MIN_REVENUE,
    SIZE_EDGES,
    BaseRateTable,
    growth_scale_features,
    margin_line_features,
    margin_scale_features,
    market_multiple,
    size_bucket,
)
from evaluation.backtest import EXTREME_GROWTH, fiscal_year_of
from jobs.sentiment_data import fetch_public_float, load_public_float
from sec_parser import (
    _STRUCTURAL_BREAK_RATIO,
    CAPEX,
    DEFAULT_MAX_HISTORY_YEARS,
    OPERATING_CASH_FLOW,
    PUBLIC_FLOAT_MAX_AGE_DAYS,
    REVENUE_FALLBACK,
    REVENUE_PRIMARY,
    STOCK_BASED_COMP,
)
from settings import BACKEND_DIR
from valuation_engine import compute_growth_anchor, compute_growth_volatility, compute_margin_volatility

logger = logging.getLogger("jobs.base_rates")

FRAMES_DIR = BACKEND_DIR / "data" / "frames"
FIRST_YEAR = 2009
FRAME_TAGS = REVENUE_PRIMARY + REVENUE_FALLBACK + OPERATING_CASH_FLOW + CAPEX + STOCK_BASED_COMP

MARGIN_HORIZON = 5
"""Years ahead of the margin outcome: the 3-year revenue-weighted margin
ending this many years after the origin, measured as `compute_fcf_profile`
measures today's."""
MARGIN_LOOKBACK = 3
MARGIN_CLIP = (-0.60, 0.70)  # as compute_fcf_profile clips the current margin
FIRST_TABLE = 2017
"""The first as-of year: the backtest's earliest origins (FY2018) use it."""
MIN_BUCKET_OBSERVATIONS = 100
QUANTILE_ITERATIONS = 200


# --- Frames ----------------------------------------------------------------------------------


def frame_path(cache_dir: Path, tag: str, year: int) -> Path:
    return cache_dir / f"{tag}_CY{year}.json.gz"


def fetch_frames(sec: Any, cache_dir: Path, years: Iterable[int], *, refresh: bool = False) -> dict[str, int]:
    """Downloads each tag's frame for each year into `cache_dir`. A 404
    means the tag didn't exist that year (the ASC 606 revenue tags start
    in 2014), and is cached as empty; other failures are not cached, so the
    next run retries them."""
    from providers.base import NOT_FOUND, ProviderError

    cache_dir.mkdir(parents=True, exist_ok=True)
    outcome = {"fetched": 0, "cached": 0, "absent": 0, "failed": 0}
    for year in years:
        for tag in FRAME_TAGS:
            path = frame_path(cache_dir, tag, year)
            if path.exists() and not refresh:
                outcome["cached"] += 1
                continue
            try:
                rows = sec.frame(tag, f"CY{year}")
                outcome["fetched"] += 1
            except ProviderError as exc:
                if exc.reason != NOT_FOUND:
                    logger.warning("%s CY%d: %s", tag, year, exc)
                    outcome["failed"] += 1
                    continue
                rows = []
                outcome["absent"] += 1
            with gzip.open(path, "wt", encoding="utf-8") as f:
                json.dump(rows, f)
    return outcome


def load_frames(cache_dir: Path) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """(tag, rows) for every cached frame of a tag in FRAME_TAGS."""
    for path in sorted(cache_dir.glob("*_CY*.json.gz")):
        tag = path.name.split("_CY")[0]
        if tag in FRAME_TAGS:
            with gzip.open(path, "rt", encoding="utf-8") as f:
                yield tag, json.load(f)


# --- Panel -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class YearFacts:
    end: str
    us: bool
    revenue: float
    cfo: float | None = None
    capex: float | None = None
    sbc: float | None = None

    @property
    def fcf(self) -> float | None:
        """Operating cash flow - capex - stock-based compensation, as
        `compute_fcf_profile` measures it (SBC deducted when reported)."""
        if self.cfo is None or self.capex is None:
            return None
        return self.cfo - self.capex - (self.sbc or 0.0)

    @property
    def margin(self) -> float | None:
        fcf = self.fcf
        return None if fcf is None else float(np.clip(fcf / self.revenue, *MARGIN_CLIP))


Panel = dict[str, dict[int, YearFacts]]
"""CIK -> fiscal year -> facts."""


def _by_priority(rows: list[tuple[int, str, str, float, str]]) -> dict[tuple[str, str], tuple[float, str]]:
    """(cik, end) -> (value, loc) of the highest-priority tag; rows are
    (priority, cik, end, value, loc)."""
    out: dict[tuple[str, str], tuple[float, str]] = {}
    for _, cik, end, val, loc in sorted(rows, key=lambda r: r[0]):
        out.setdefault((cik, end), (val, loc))
    return out


def build_panel(frames: Iterable[tuple[str, list[dict[str, Any]]]]) -> Panel:
    """Annual facts per company and fiscal year, chosen as the parser
    chooses them: the largest primary revenue tag, fallback revenue tags
    only where no primary tag has a value, and the first cash-flow tag in
    priority order. When two periods fall in one fiscal year (a change of
    fiscal year end), the later one is kept."""
    primary: dict[tuple[str, str], tuple[float, str]] = {}
    fallback: list[tuple[int, str, str, float, str]] = []
    cash: dict[str, list[tuple[int, str, str, float, str]]] = {"cfo": [], "capex": [], "sbc": []}
    measures = {"cfo": OPERATING_CASH_FLOW, "capex": CAPEX, "sbc": STOCK_BASED_COMP}

    for tag, rows in frames:
        for row in rows:
            try:
                cik, end, val = str(row["cik"]), str(row["end"]), float(row["val"])
            except (KeyError, TypeError, ValueError):
                continue
            loc = str(row.get("loc") or "")
            if tag in REVENUE_PRIMARY:
                if val > 0 and val > primary.get((cik, end), (0.0, ""))[0]:
                    primary[(cik, end)] = (val, loc)
            elif tag in REVENUE_FALLBACK:
                if val > 0:
                    fallback.append((REVENUE_FALLBACK.index(tag), cik, end, val, loc))
            else:
                for name, tags in measures.items():
                    if tag in tags:
                        cash[name].append((tags.index(tag), cik, end, val, loc))

    revenue = _by_priority(fallback)
    revenue.update(primary)
    flows = {name: _by_priority(rows) for name, rows in cash.items()}

    panel: Panel = {}
    for (cik, end), (val, loc) in sorted(revenue.items()):
        fy = fiscal_year_of(end)
        current = panel.setdefault(cik, {}).get(fy)
        if current is not None and current.end > end:
            continue

        def flow(name: str, key: tuple[str, str] = (cik, end)) -> float | None:
            hit = flows[name].get(key)
            return hit[0] if hit else None

        panel[cik][fy] = YearFacts(
            end=end,
            us=loc.startswith("US-"),
            revenue=val,
            cfo=flow("cfo"),
            capex=flow("capex"),
            sbc=flow("sbc"),
        )
    return panel


# --- Observations ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Observation:
    fiscal_year: int
    """The origin: the year the prediction is made from."""
    outcome_year: int
    """The last fiscal year the outcome needs; the observation is usable
    in tables as of this year or later."""
    revenue: float
    predictor: float
    """The growth anchor (growth) or current FCF margin (margin)."""
    volatility: float
    outcome: float
    cik: str = ""
    end: str = ""
    """The origin's fiscal year end."""
    multiple: float | None = None
    """The market multiple at the origin (`base_rates.market_multiple`),
    when the 10-K reported a believable public float."""
    largest_revenue: float = 0.0
    """The largest revenue in the history up to the origin (as the app sees
    it), which a public float is checked against (`base_rates.believable_float`)."""


def history_years(years: dict[int, YearFacts], origin: int) -> list[int]:
    """The consecutive fiscal years ending at `origin` the parser would
    keep: at most DEFAULT_MAX_HISTORY_YEARS, cut at a gap or at a revenue
    change of 3x or more (a change of reporting scope)."""
    kept = [origin]
    while len(kept) < DEFAULT_MAX_HISTORY_YEARS and kept[0] - 1 in years:
        ratio = years[kept[0]].revenue / years[kept[0] - 1].revenue
        if not 1 / _STRUCTURAL_BREAK_RATIO < ratio < _STRUCTURAL_BREAK_RATIO:
            break
        kept.insert(0, kept[0] - 1)
    return kept


def _weighted_margin(facts: Sequence[YearFacts]) -> float | None:
    usable = [(f.fcf, f.revenue) for f in facts if f.fcf is not None][-MARGIN_LOOKBACK:]
    if not usable:
        return None
    return float(np.clip(sum(x for x, _ in usable) / sum(r for _, r in usable), *MARGIN_CLIP))


def observations(panel: Panel) -> tuple[list[Observation], list[Observation]]:
    """(growth, margin) observations of the reference class.

    Growth: next year's revenue growth against the growth anchor of the
    history up to the origin. Moves beyond +/-100% are left out, as the
    backtest leaves them out (almost always a change of reporting scope).

    Margin: the 3-year revenue-weighted FCF margin ending MARGIN_HORIZON
    years later, against today's (measured the same way)."""
    growth: list[Observation] = []
    margin: list[Observation] = []
    for cik, years in panel.items():
        for origin, facts in years.items():
            if not facts.us or facts.revenue < MIN_REVENUE:
                continue
            kept = history_years(years, origin)
            revenue = [years[y].revenue for y in kept]
            nxt = years.get(origin + 1)
            if len(kept) >= 2 and nxt is not None and abs(nxt.revenue / facts.revenue - 1) <= EXTREME_GROWTH:
                growth.append(
                    Observation(
                        fiscal_year=origin,
                        outcome_year=origin + 1,
                        revenue=facts.revenue,
                        predictor=compute_growth_anchor(revenue),
                        volatility=compute_growth_volatility(revenue),
                        outcome=nxt.revenue / facts.revenue - 1,
                        cik=cik,
                        end=facts.end,
                        largest_revenue=max(revenue),
                    )
                )
            current = _weighted_margin([years[y] for y in kept])
            end = origin + MARGIN_HORIZON
            later = [years[y] for y in range(end - MARGIN_LOOKBACK + 1, end + 1) if y in years]
            future = _weighted_margin(later) if end in years and years[end].fcf is not None else None
            if facts.fcf is not None and current is not None and future is not None:
                margin.append(
                    Observation(
                        fiscal_year=origin,
                        outcome_year=end,
                        revenue=facts.revenue,
                        predictor=current,
                        volatility=compute_margin_volatility([years[y].margin for y in kept]),
                        outcome=future,
                        cik=cik,
                        end=facts.end,
                        largest_revenue=max(revenue),
                    )
                )
    key = lambda o: (o.fiscal_year, o.revenue, o.predictor, o.outcome)
    return sorted(growth, key=key), sorted(margin, key=key)


def public_float_at(rows: Sequence[tuple[str, float, str]], end: str) -> float | None:
    """The public float reported with the fiscal year ending `end`, chosen
    as `sec_parser` chooses it; `rows` are (as-of date, value, accession)
    in date order."""
    earliest = (date.fromisoformat(end) - timedelta(days=PUBLIC_FLOAT_MAX_AGE_DAYS)).isoformat()
    hits = [val for day, val, _ in rows if earliest < day <= end]
    return hits[-1] if hits else None


def attach_multiples(
    obs: Sequence[Observation], public_float: dict[str, list[tuple[str, float, str]]]
) -> list[Observation]:
    """Each observation's market multiple, from the public float reported
    with its origin year. A float that isn't believable against the
    company's history up to the origin (a scaling mistake) leaves it None,
    as the app leaves it None."""
    out = []
    for o in obs:
        pf = public_float_at(public_float.get(o.cik, ()), o.end)
        out.append(replace(o, multiple=market_multiple(pf, o.revenue, o.largest_revenue)) if pf else o)
    return out


# --- Fitting ---------------------------------------------------------------------------------


def quantile_regression(x: np.ndarray, y: np.ndarray, q: float, iterations: int = QUANTILE_ITERATIONS) -> np.ndarray:
    """Coefficients b minimizing the pinball loss of y - x @ b at quantile
    `q` (q = 0.5 is median regression), by iteratively reweighted least
    squares: each point is weighted by q / |residual| above the line and
    (1 - q) / |residual| below it."""
    b = np.linalg.lstsq(x, y, rcond=None)[0]
    for _ in range(iterations):
        r = y - x @ b
        w = np.where(r >= 0, q, 1 - q) / np.maximum(np.abs(r), 1e-4)
        sw = np.sqrt(w)
        b = np.linalg.lstsq(x * sw[:, None], y * sw, rcond=None)[0]
    return b


def _fit_lines(obs: Sequence[Observation], line_features: Any) -> tuple[list[tuple[float, ...]], np.ndarray]:
    """Median lines per size bucket, and every observation's miss."""
    lines: list[tuple[float, ...]] = []
    misses = np.empty(len(obs))
    for bucket in range(len(SIZE_EDGES) + 1):
        idx = [i for i, o in enumerate(obs) if size_bucket(o.revenue) == bucket]
        if len(idx) < MIN_BUCKET_OBSERVATIONS:
            raise ValueError(f"size bucket {bucket} has {len(idx)} observations (< {MIN_BUCKET_OBSERVATIONS})")
        x = np.array([line_features(obs[i].predictor) for i in idx])
        y = np.array([obs[i].outcome for i in idx])
        coef = quantile_regression(x, y, 0.5)
        lines.append(tuple(float(c) for c in coef))
        misses[idx] = y - x @ coef
    return lines, misses


def _fit_scale(obs: Sequence[Observation], misses: np.ndarray, scale_features: Any) -> tuple[float, ...]:
    x = np.array([scale_features(o.predictor, o.volatility, o.revenue) for o in obs])
    return tuple(float(c) for c in quantile_regression(x, np.abs(misses), 0.8))


def _fit_market_lines(obs: Sequence[Observation]) -> tuple[tuple[float, float, float], ...] | None:
    """Median growth lines on (1, anchor, market multiple) per size bucket,
    from the observations with a multiple; None if a bucket has too few."""
    with_multiple = [o for o in obs if o.multiple is not None]
    lines = []
    for bucket in range(len(SIZE_EDGES) + 1):
        rows = [o for o in with_multiple if size_bucket(o.revenue) == bucket]
        if len(rows) < MIN_BUCKET_OBSERVATIONS:
            return None
        x = np.array([(1.0, o.predictor, o.multiple) for o in rows])
        coef = quantile_regression(x, np.array([o.outcome for o in rows]), 0.5)
        lines.append((round(float(coef[0]), 6), round(float(coef[1]), 6), round(float(coef[2]), 6)))
    return tuple(lines)


def fit_table(growth: Sequence[Observation], margin: Sequence[Observation], as_of: int) -> BaseRateTable:
    """The table fitted on observations whose outcome was known by the end
    of fiscal year `as_of`."""
    g = [o for o in growth if o.outcome_year <= as_of]
    m = [o for o in margin if o.outcome_year <= as_of]
    growth_lines, growth_misses = _fit_lines(g, lambda a: (1.0, a))
    margin_lines, margin_misses = _fit_lines(m, margin_line_features)
    market_lines = _fit_market_lines(g)
    return BaseRateTable(
        as_of=as_of,
        growth=tuple((round(a, 6), round(b, 6)) for a, b in growth_lines),
        growth_scale=tuple(round(c, 6) for c in _fit_scale(g, growth_misses, growth_scale_features)),
        margin=tuple((round(a, 6), round(b, 6), round(c, 6)) for a, b, c in margin_lines),
        margin_scale=tuple(round(c, 6) for c in _fit_scale(m, margin_misses, margin_scale_features)),
        observations={
            "growth": len(g),
            "margin": len(m),
            **({"growth_market": sum(o.multiple is not None for o in g)} if market_lines else {}),
        },
        growth_market=market_lines,
    )


def last_complete_year(today: date) -> int:
    """The latest fiscal year whose filings are all in: a fiscal year can
    end as late as May 31 of the next calendar year (fiscal_year_of), and
    10-Ks are due within 90 days of the year end."""
    year = today.year - 1
    while date(year + 1, 5, 31).toordinal() + 100 > today.toordinal():
        year -= 1
    return year


@dataclass
class FitResult:
    tables: list[BaseRateTable]
    counts: dict[str, int] = field(default_factory=dict)


def fit_all(
    panel: Panel, last_year: int, public_float: dict[str, list[tuple[str, float, str]]] | None = None
) -> FitResult:
    growth, margin = observations(panel)
    if public_float:
        growth = attach_multiples(growth, public_float)
    tables = [fit_table(growth, margin, y) for y in range(FIRST_TABLE, last_year + 1)]
    return FitResult(
        tables=tables,
        counts={"companies": len(panel), "growth_observations": len(growth), "margin_observations": len(margin)},
    )


def write_base_rates(result: FitResult, path: Path, first_frame: int, last_frame: int) -> None:
    payload = {
        "description": (
            "Base rates fitted by `python -m jobs.base_rates` from SEC XBRL frames "
            f"CY{first_frame}-CY{last_frame}; see base_rates.py. One table per as-of fiscal year, "
            "each fitted only on outcomes known by the end of that year."
        ),
        "reference_class": {
            "location": "US business address",
            "min_revenue": MIN_REVENUE,
            "margin_horizon_years": MARGIN_HORIZON,
        },
        "size_edges": list(SIZE_EDGES),
        "counts": result.counts,
        "tables": [t.to_json() for t in result.tables],
    }
    path.write_text(json.dumps(payload, indent=1) + "\n")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m jobs.base_rates", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--fetch", action="store_true", help="Download frames not yet cached")
    parser.add_argument("--refresh", action="store_true", help="With --fetch: download every frame again")
    parser.add_argument("--frames", type=Path, default=FRAMES_DIR, help=f"Frame cache (default {FRAMES_DIR})")
    parser.add_argument("--out", type=Path, default=BASE_RATES_PATH, help=f"Output (default {BASE_RATES_PATH})")
    parser.add_argument("--last-year", type=int, help="Last as-of fiscal year (default: the last complete one)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    last_year = args.last_year or last_complete_year(date.today())
    last_frame = last_year + 1  # a fiscal year's periods can fall in the next calendar year's frame
    if args.fetch:
        from providers.sec import SECProvider
        from settings import Settings

        sec = SECProvider(Settings.from_env().sec_user_agent)
        outcome = fetch_frames(sec, args.frames, range(FIRST_YEAR, last_frame + 1), refresh=args.refresh)
        logger.info("Frames: %s", outcome)
        floats = fetch_public_float(sec, args.frames, range(FIRST_YEAR, last_frame + 1), refresh=args.refresh)
        logger.info("Public float frames: %s", floats)

    panel = build_panel(load_frames(args.frames))
    if not panel:
        logger.error("No frames in %s; run with --fetch first", args.frames)
        return 1
    result = fit_all(panel, last_year, load_public_float(args.frames))
    write_base_rates(result, args.out, FIRST_YEAR, last_frame)
    latest = result.tables[-1]
    logger.info(
        "Wrote %d tables (as of %d-%d) to %s: %s", len(result.tables), FIRST_TABLE, last_year, args.out, result.counts
    )
    logger.info("Latest growth lines (intercept, slope) by size: %s", latest.growth)
    return 0


if __name__ == "__main__":
    sys.exit(main())
