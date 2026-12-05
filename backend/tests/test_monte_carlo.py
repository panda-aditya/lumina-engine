"""Monte Carlo distribution: determinism, centring and the C8 bias fix."""

from __future__ import annotations

import numpy as np
import pytest

from financial_models import calculate_wacc
from monte_carlo import DiscountRateSpec, MonteCarloSimulator, UncertaintySpec, margin_uncertainty
from valuation_engine import CompanyInputs, value_per_share

COMPANY = CompanyInputs(base_revenue=1_000.0, starting_margin=0.15, net_cash=100.0, shares=100.0)
DISCOUNT = DiscountRateSpec(
    risk_free_rate=0.042, equity_risk_premium=0.055, debt_weight=0.1, cost_of_debt=0.057, tax_rate=0.21
)
BETA = 1.1


def _simulator(years: int = 5) -> MonteCarloSimulator:
    return MonteCarloSimulator(COMPANY, DISCOUNT, beta=BETA, years=years)


def _base_wacc() -> float:
    return calculate_wacc(0.042, BETA, 0.055, debt_weight=0.1, cost_of_debt=0.057, tax_rate=0.21).wacc


def test_seeded_runs_are_reproducible_and_ordered() -> None:
    spec = UncertaintySpec(growth_sd=0.08, margin_sd=0.03)
    a = _simulator().run(2_000, 0.1, 0.2, 0.025, spec)
    b = _simulator().run(2_000, 0.1, 0.2, 0.025, spec)
    assert np.array_equal(a.value_per_share, b.value_per_share)
    values = [a.percentiles[k] for k in ("P10", "P25", "P50", "P75", "P90")]
    assert values == sorted(values)
    assert a.n_valid == 2_000


def test_median_tracks_the_base_case() -> None:
    spec = UncertaintySpec(growth_sd=0.05, margin_sd=0.02)
    result = _simulator().run(10_000, 0.1, 0.2, 0.025, spec)
    base = value_per_share(COMPANY, 0.1, 0.2, 0.025, _base_wacc(), 5)
    assert result.percentiles["P50"] == pytest.approx(base, rel=0.05)


def test_c8_no_upward_bias_at_zero_terminal_growth() -> None:
    """Only terminal growth is random here. Value is monotonic in it, so the
    median must equal the base case if draws are centred and unclipped
    (the old engine clipped draws at >= 0.5%, inflating the median)."""
    spec = UncertaintySpec(growth_sd=0.0, margin_sd=0.0, beta_sd=0.0, terminal_growth_sd=0.005)
    result = _simulator().run(20_000, 0.1, 0.2, 0.0, spec)
    base = value_per_share(COMPANY, 0.1, 0.2, 0.0, _base_wacc(), 5)
    assert result.percentiles["P50"] == pytest.approx(base, rel=0.005)


def test_more_growth_uncertainty_widens_the_distribution() -> None:
    narrow = _simulator().run(5_000, 0.2, 0.2, 0.025, UncertaintySpec(growth_sd=0.03, margin_sd=0.02))
    wide = _simulator().run(5_000, 0.2, 0.2, 0.025, UncertaintySpec(growth_sd=0.15, margin_sd=0.02))
    spread = lambda r: r.percentiles["P90"] - r.percentiles["P10"]  # noqa: E731
    assert spread(wide) > 1.5 * spread(narrow)


def test_margin_uncertainty_grows_with_the_distance_travelled() -> None:
    assert margin_uncertainty(0.2, 0.2, 0.02) == pytest.approx(0.02)
    assert margin_uncertainty(0.05, 0.25, 0.02) == pytest.approx(0.07)
