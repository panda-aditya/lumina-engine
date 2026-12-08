"""The market calibration check (evaluation/calibration.py): which market
value it compares with, and how it summarizes the ratios."""

from __future__ import annotations

import numpy as np
import pytest

import valuation_engine
from evaluation.calibration import Point, market_value_after, summarize, without_release
from valuation_engine import CompanyInputs

FLOATS = [
    ("2024-03-29", 5e9, "10-K"),  # 89 days after the year end: too early (the FY 2023 10-K's own float)
    ("2024-06-28", 9e13, "10-K"),  # $90 trillion: a scaling mistake
    ("2024-06-30", 6e9, "10-K"),
    ("2024-12-31", 7e9, "10-K"),  # a year later: the next year's
]


def test_the_market_value_is_the_first_believable_float_about_six_months_on() -> None:
    assert market_value_after(FLOATS, "2023-12-31", revenue=2e9) == ("2024-06-30", 6e9)
    # Above 300x the largest revenue, a float is a scaling mistake too.
    assert market_value_after(FLOATS, "2023-12-31", revenue=1e7) is None
    assert market_value_after(FLOATS, "2021-12-31", revenue=2e9) is None


def test_summary_reports_the_median_ratio_the_aggregate_and_the_buckets() -> None:
    points = [
        Point("1", 2022, "2023-06-30", 100.0, 50.0),
        Point("1", 2023, "2024-06-30", 100.0, 120.0, reinvestment=0.03),
        Point("2", 2023, "2024-06-30", 300.0, 300.0, reinvestment=0.12),
    ]
    summary = summarize(points)
    assert (summary["n"], summary["companies"]) == (3, 2)
    assert summary["median"] == 1.0
    assert summary["aggregate"] == pytest.approx(470 / 500, abs=1e-3)
    assert summary["share_below_half"] == 0.0 and summary["share_within_half_to_double"] == 1.0
    assert summary["by_fiscal_year"] == {"2022": {"n": 1, "median": 0.5}, "2023": {"n": 2, "median": 1.1}}
    assert summary["by_reinvestment"] == {
        "none": {"n": 1, "median": 0.5},
        "2-5%": {"n": 1, "median": 1.2},
        ">10%": {"n": 1, "median": 1.0},
    }
    assert summarize([]) == {"n": 0}


def test_without_release_is_the_model_before_the_terminal_release() -> None:
    company = CompanyInputs(1_000.0, 0.06, 0.0, 100.0, reinvestment=0.10, reinvestment_growth=0.20)
    assert valuation_engine.terminal_release(company, 0.025)[0] > 0
    with without_release():
        assert valuation_engine.terminal_release(company, np.array([0.025, 0.03])).tolist() == [0.0, 0.0]
    assert valuation_engine.terminal_release(company, 0.025)[0] > 0
