"""
base_rates.py

Base rates: what companies like this one actually did next, measured on
every US SEC filer with at least $100M of revenue since 2009. They set the
model's default near-term growth and target FCF margin and the Monte Carlo
spreads for both, in place of the company's own recent history taken at
face value.

Why: revenue growth mean-reverts strongly (Chan, Karceski & Lakonishok,
2003). In the backtest (docs/evaluation-baseline.md), using a company's
recent growth as next year's growth did worse than assuming no growth at
all. Next year's growth is predicted much better from how companies of
the same size and recent growth actually grew the following year.

The tables are fitted by `jobs/base_rates.py` and stored in
`base_rates.json`, one per as-of year. Each one is fitted only on
outcomes known by the end of that fiscal year, so the backtest can give a
past forecast the table it would have had then. The app uses the latest.

Market channel: when the company's public float is known, next year's
growth also depends on how the market valued it (public float / revenue,
`market_multiple`). Across all filers, adding it lowered the out-of-sample
growth error in every year tested (docs/sentiment.md), so the tables carry
a second growth line per size bucket with the multiple as an input. Its
5-year margin and the market-regime series (credit spread, VIX, yield
curve) did not help and aren't used. Many filers report the float a
thousand or a million times too large, so a float above $10 trillion, or
above 300 times the company's largest revenue (`believable_float`),
counts as no float at all, in the fit and in the app.

Each prediction is a median (half of similar companies did better, half
worse). Each spread is a standard deviation: the 80th percentile of the
absolute miss of that median, divided by 1.2816, so that a normal draw
puts 80% of outcomes inside P10-P90 if the past repeats.
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

BASE_RATES_PATH = Path(__file__).resolve().parent / "base_rates.json"

# Revenue boundaries of the size buckets ($250M, $1B, $10B): each bucket
# has its own growth and margin lines.
SIZE_EDGES = (2.5e8, 1e9, 1e10)
MIN_REVENUE = 1e8
"""The reference class: company-years with at least this much revenue (and a
US business address, `jobs/base_rates.py`)."""
# The standard normal's 90th percentile: P10-P90 is +/- this many standard
# deviations around the median.
Z80 = 1.2815515655446004
# The market multiple (log of public float / revenue) is clipped to about
# 0.05x - 55x revenue, so a tiny float or tiny revenue can't dominate.
MULTIPLE_CLIP = (-3.0, 4.0)
FLOAT_CEILING = 1e13
"""No company has had a public float of ten trillion dollars."""
MAX_FLOAT_TO_REVENUE = 300.0
"""Above this many times the company's largest annual revenue, a reported
public float is taken as a scaling mistake."""
# Floors on the spreads, so no company gets a near-certain draw.
MIN_GROWTH_SD = 0.02
MIN_MARGIN_SD = 0.01


def size_bucket(revenue: float) -> int:
    """0 (< $250M) to 3 (>= $10B)."""
    return sum(revenue >= edge for edge in SIZE_EDGES)


def log_size(revenue: float) -> float:
    """log10 of revenue in $B, clipped to [-1, 2] ($100M to $100B)."""
    return min(max(math.log10(max(revenue, 1.0) / 1e9), -1.0), 2.0)


def believable_float(public_float: float, largest_revenue: float) -> bool:
    """Whether a reported public float can be a valuation rather than a
    scaling mistake. Many filers report the float a thousand or a million
    times too large, some for years running, so a float above
    FLOAT_CEILING, or above MAX_FLOAT_TO_REVENUE times the largest annual
    revenue the company has reported, is not believed.

    It is checked against the largest revenue, not this year's, so a company
    whose revenue fell keeps its float. In the reference class every float
    this rejects is a scaling mistake (docs/sentiment.md). A company with
    little revenue (an early-stage biotech) can have a real float this far
    above its revenue, which the rule can't tell apart."""
    return public_float <= min(FLOAT_CEILING, MAX_FLOAT_TO_REVENUE * largest_revenue)


def market_multiple(public_float: float | None, revenue: float, largest_revenue: float | None = None) -> float | None:
    """log(public float / revenue), clipped to MULTIPLE_CLIP. None without a
    public float, or with one that isn't believable (`believable_float`,
    against `largest_revenue`: the largest annual revenue in the company's
    history, `revenue` if not given)."""
    if not public_float or public_float <= 0 or revenue <= 0:
        return None
    if not believable_float(public_float, max(revenue, largest_revenue or 0.0)):
        return None
    return min(max(math.log(public_float / revenue), MULTIPLE_CLIP[0]), MULTIPLE_CLIP[1])


def _dot(coef: Sequence[float], features: Sequence[float]) -> float:
    return sum(c * x for c, x in zip(coef, features, strict=True))


def growth_scale_features(anchor: float, volatility: float, revenue: float) -> tuple[float, ...]:
    """Inputs of the growth-spread line: a constant, the company's own
    growth volatility, how far its recent growth is from zero, and size."""
    return (1.0, volatility, abs(anchor), log_size(revenue))


def margin_scale_features(current_margin: float, volatility: float, revenue: float) -> tuple[float, ...]:
    """Inputs of the margin-spread line: a constant, the company's own
    margin volatility, how far its margin is from breakeven, and size."""
    return (1.0, volatility, abs(current_margin), log_size(revenue))


def margin_line_features(current_margin: float) -> tuple[float, ...]:
    """Positive and negative margins revert at different speeds: a
    cash-burning company's margin moves most of the way to breakeven within
    five years, a profitable company's stays close to where it is."""
    return (1.0, max(current_margin, 0.0), min(current_margin, 0.0))


@dataclass(frozen=True)
class BaseRateTable:
    as_of: int
    """The last fiscal year whose outcomes the table was fitted on."""
    growth: tuple[tuple[float, float], ...]
    """Per size bucket: (intercept, slope) of next year's median growth
    against the growth anchor (`valuation_engine.compute_growth_anchor`)."""
    growth_scale: tuple[float, ...]
    """Coefficients of the 80th percentile of the absolute growth miss, on
    `growth_scale_features`."""
    margin: tuple[tuple[float, float, float], ...]
    """Per size bucket: coefficients of the median FCF margin five years on
    (3-year revenue-weighted, as `compute_fcf_profile` measures today's),
    on `margin_line_features`."""
    margin_scale: tuple[float, ...]
    """Coefficients of the 80th percentile of the absolute margin miss, on
    `margin_scale_features`."""
    observations: dict[str, int]
    """How many company-years each part was fitted on."""
    growth_market: tuple[tuple[float, float, float], ...] | None = None
    """Per size bucket: (intercept, anchor slope, multiple slope) of next
    year's median growth when the market multiple is known."""

    def expected_growth(self, anchor: float, revenue: float, multiple: float | None = None) -> float:
        """Median next-year revenue growth of companies with this growth
        anchor and revenue (and market multiple, when given)."""
        if multiple is not None and self.growth_market is not None:
            intercept, slope, market = self.growth_market[size_bucket(revenue)]
            return intercept + slope * anchor + market * multiple
        intercept, slope = self.growth[size_bucket(revenue)]
        return intercept + slope * anchor

    def growth_sd(self, anchor: float, volatility: float, revenue: float) -> float:
        q80 = _dot(self.growth_scale, growth_scale_features(anchor, volatility, revenue))
        return max(q80 / Z80, MIN_GROWTH_SD)

    def expected_margin(self, current_margin: float, revenue: float) -> float:
        """Median FCF margin five years later of companies with this
        current margin and revenue."""
        return _dot(self.margin[size_bucket(revenue)], margin_line_features(current_margin))

    def margin_sd(self, current_margin: float, volatility: float, revenue: float) -> float:
        q80 = _dot(self.margin_scale, margin_scale_features(current_margin, volatility, revenue))
        return max(q80 / Z80, MIN_MARGIN_SD)

    def to_json(self) -> dict[str, Any]:
        return {
            "as_of": self.as_of,
            "growth": [list(row) for row in self.growth],
            "growth_scale": list(self.growth_scale),
            "margin": [list(row) for row in self.margin],
            "margin_scale": list(self.margin_scale),
            "observations": self.observations,
            **({"growth_market": [list(row) for row in self.growth_market]} if self.growth_market else {}),
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> BaseRateTable:
        return cls(
            as_of=int(data["as_of"]),
            growth=tuple((float(a), float(b)) for a, b in data["growth"]),
            growth_scale=tuple(float(c) for c in data["growth_scale"]),
            margin=tuple((float(a), float(b), float(c)) for a, b, c in data["margin"]),
            margin_scale=tuple(float(c) for c in data["margin_scale"]),
            observations={str(k): int(v) for k, v in data["observations"].items()},
            growth_market=(
                tuple((float(a), float(b), float(c)) for a, b, c in data["growth_market"])
                if data.get("growth_market")
                else None
            ),
        )


@dataclass(frozen=True)
class BaseRates:
    tables: tuple[BaseRateTable, ...]
    """Sorted by as_of."""

    def latest(self) -> BaseRateTable:
        return self.tables[-1]

    def as_of(self, fiscal_year: int) -> BaseRateTable:
        """The table fitted on outcomes up to `fiscal_year`; the earliest
        table is never fitted on data from after its year, so a request
        before it is an error rather than a silent look-ahead."""
        usable = [t for t in self.tables if t.as_of <= fiscal_year]
        if not usable:
            raise LookupError(f"no base-rate table as of fiscal year {fiscal_year}")
        return usable[-1]


@lru_cache(maxsize=4)
def load_base_rates(path: Path = BASE_RATES_PATH) -> BaseRates:
    data = json.loads(path.read_text())
    tables = sorted((BaseRateTable.from_json(t) for t in data["tables"]), key=lambda t: t.as_of)
    if not tables:
        raise ValueError(f"{path} has no base-rate tables")
    return BaseRates(tables=tuple(tables))
