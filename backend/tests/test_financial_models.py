"""CAPM and WACC."""

from __future__ import annotations

import numpy as np
import pytest

from financial_models import (
    DEFAULT_DEBT_WEIGHT,
    MAX_DEBT_WEIGHT,
    calculate_cost_of_equity,
    calculate_wacc,
    calculate_wacc_vectorized,
    market_debt_weight,
    pre_tax_cost_of_debt,
)


def test_cost_of_equity_is_capm() -> None:
    assert calculate_cost_of_equity(0.04, 1.2, 0.055) == pytest.approx(0.04 + 1.2 * 0.055)


def test_wacc_formula() -> None:
    result = calculate_wacc(0.04, 1.2, 0.055, debt_weight=0.2, cost_of_debt=0.06, tax_rate=0.25)
    expected = 0.8 * (0.04 + 1.2 * 0.055) + 0.2 * 0.06 * 0.75
    assert result.wacc == pytest.approx(expected)
    assert result.cost_of_debt_after_tax == pytest.approx(0.045)
    assert result.equity_weight == pytest.approx(0.8)


def test_cost_of_debt_defaults_to_risk_free_plus_spread() -> None:
    assert pre_tax_cost_of_debt(0.04) == pytest.approx(0.055)
    default = calculate_wacc(0.04, 1.0, 0.055, debt_weight=0.3)
    explicit = calculate_wacc(0.04, 1.0, 0.055, debt_weight=0.3, cost_of_debt=0.055)
    assert default.wacc == pytest.approx(explicit.wacc)


def test_market_debt_weight() -> None:
    assert market_debt_weight(800.0, 200.0) == pytest.approx(0.2)
    assert market_debt_weight(100.0, 900.0) == MAX_DEBT_WEIGHT
    assert market_debt_weight(0.0, 100.0) == DEFAULT_DEBT_WEIGHT
    assert market_debt_weight(100.0, 0.0) == 0.0


def test_vectorized_wacc_matches_scalar() -> None:
    betas = np.array([0.5, 1.0, 1.7])
    vector = calculate_wacc_vectorized(0.042, betas, 0.055, debt_weight=0.15, cost_of_debt=0.06, tax_rate=0.21)
    scalar = [calculate_wacc(0.042, b, 0.055, debt_weight=0.15, cost_of_debt=0.06, tax_rate=0.21).wacc for b in betas]
    assert vector == pytest.approx(scalar)
