"""
sentiment.py

Market sentiment in the valuation: what the market itself says about the
company and about the economy, next to what the filings say.

Two kinds of signal, treated differently because only one passed its test
(docs/sentiment.md):

- The market multiple (public float / revenue, from the latest 10-K). A
  company the market values highly relative to its sales tends to grow
  faster next year than its size and recent growth alone suggest. Adding
  it to the base rates lowered the out-of-sample growth error in every
  year from 2017 to 2024, so in "apply" mode it moves the default
  near-term growth (base_rates.BaseRateTable.growth_market).
- The market regime (credit spread, VIX, yield curve, from FRED). Shown
  for context only: added to the growth model they made out-of-sample
  forecasts worse, so they never change the valuation.

Insider trading (SEC Form 4 open-market purchases and sales) was tested
too and helped by only 0.03 points of growth error; it isn't shown.
"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass

# FRED series of the market regime: (series id, label, unit, low reading,
# high reading). The readings name where today's value falls in the
# series' history since 2009: in its bottom or top fifth, or between.
REGIME_SERIES: tuple[tuple[str, str, str, str, str], ...] = (
    ("BAA10Y", "Corporate credit spread (Baa over 10-year Treasury)", "pp", "tight", "wide"),
    ("VIXCLS", "Expected stock-market volatility (VIX)", "index", "calm", "fearful"),
    ("T10Y2Y", "Yield curve (10-year minus 2-year Treasury)", "pp", "flat or inverted", "steep"),
)
REGIME_HISTORY_START = "2009-01-01"
REGIME_TAIL = 0.20

SENTIMENT_MODES = ("apply", "inform")


@dataclass(frozen=True)
class RegimeValue:
    series: str
    value: float
    as_of: str
    history: Sequence[float]
    """Every daily value since REGIME_HISTORY_START, sorted."""


def percentile(value: float, sorted_history: Sequence[float]) -> float | None:
    """Share of the history below `value` (0-1)."""
    if not sorted_history:
        return None
    return bisect_left(sorted_history, value) / len(sorted_history)


def regime_reading(series: str, value: float, sorted_history: Sequence[float]) -> tuple[float | None, str]:
    """(percentile, reading) for a regime series' latest value."""
    spec = next(s for s in REGIME_SERIES if s[0] == series)
    p = percentile(value, sorted_history)
    if series == "T10Y2Y" and value < 0:
        return p, "inverted"
    if p is None:
        return None, "no history"
    if p < REGIME_TAIL:
        return p, spec[3]
    if p > 1 - REGIME_TAIL:
        return p, spec[4]
    return p, "normal"
