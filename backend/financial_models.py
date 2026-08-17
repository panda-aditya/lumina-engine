"""
financial_models.py

Capital Asset Pricing Model (CAPM) and Weighted Average Cost of Capital
(WACC) calculations, replacing a fixed discount-rate assumption with one
derived from a live risk-free rate (FRED) and company beta (Alpha Vantage).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# Equity Risk Premium (ERP): the excess return equity investors demand over
# the risk-free rate. Unlike the risk-free rate, there is no free real-time
# API for this figure — it's slow-moving and debated (Damodaran's implied
# ERP estimates typically range ~4.0%-5.5%). We use 5.5% as a documented,
# conservative-to-moderate assumption rather than pretending to fetch it live.
DEFAULT_EQUITY_RISK_PREMIUM = 0.055

# Most high-growth public SaaS companies carry minimal-to-no interest-bearing
# debt, financing growth through equity and cash flow instead. Modeling
# capital structure precisely requires balance-sheet fields beyond what
# Alpha Vantage's OVERVIEW endpoint exposes, so we default to a small,
# documented debt weight rather than either ignoring it or guessing a
# company-specific figure we can't verify.
DEFAULT_DEBT_WEIGHT = 0.05
DEFAULT_COST_OF_DEBT = 0.06     # pre-tax
DEFAULT_TAX_RATE = 0.21         # US federal statutory rate


@dataclass
class WACCResult:
    """Container for a WACC calculation and every input that produced it.

    Returning the full breakdown (not just the final number) lets the
    frontend's MetricsGrid display the CAPM components transparently.
    """

    wacc: float
    cost_of_equity: float
    cost_of_debt_after_tax: float
    risk_free_rate: float
    beta: float
    equity_risk_premium: float
    debt_weight: float
    equity_weight: float


def calculate_cost_of_equity(
    risk_free_rate: float, beta: float, equity_risk_premium: float = DEFAULT_EQUITY_RISK_PREMIUM
) -> float:
    """CAPM cost of equity: r_f + beta * ERP."""
    return risk_free_rate + beta * equity_risk_premium


def calculate_wacc(
    risk_free_rate: float,
    beta: float,
    equity_risk_premium: float = DEFAULT_EQUITY_RISK_PREMIUM,
    debt_weight: float = DEFAULT_DEBT_WEIGHT,
    cost_of_debt: float = DEFAULT_COST_OF_DEBT,
    tax_rate: float = DEFAULT_TAX_RATE,
) -> WACCResult:
    """Computes WACC dynamically via CAPM, replacing a fixed discount-rate assumption.

    WACC = E/V * cost_of_equity + D/V * cost_of_debt * (1 - tax_rate)

    Args:
        risk_free_rate: Decimal risk-free rate (e.g. 0.042), sourced from FRED's DGS10.
        beta: Equity beta, sourced from Alpha Vantage's OVERVIEW endpoint.
        equity_risk_premium: Assumed equity risk premium (see module docstring).
        debt_weight: D/V, fraction of capital structure financed by debt.
        cost_of_debt: Pre-tax cost of debt.
        tax_rate: Marginal tax rate, applied to shield the after-tax cost of debt.

    Returns:
        A WACCResult with the blended rate and every intermediate input.
    """
    equity_weight = 1.0 - debt_weight
    cost_of_equity = calculate_cost_of_equity(risk_free_rate, beta, equity_risk_premium)
    cost_of_debt_after_tax = cost_of_debt * (1 - tax_rate)

    wacc = equity_weight * cost_of_equity + debt_weight * cost_of_debt_after_tax

    return WACCResult(
        wacc=wacc,
        cost_of_equity=cost_of_equity,
        cost_of_debt_after_tax=cost_of_debt_after_tax,
        risk_free_rate=risk_free_rate,
        beta=beta,
        equity_risk_premium=equity_risk_premium,
        debt_weight=debt_weight,
        equity_weight=equity_weight,
    )


def calculate_wacc_vectorized(
    risk_free_rate: float,
    beta: np.ndarray,
    equity_risk_premium: float = DEFAULT_EQUITY_RISK_PREMIUM,
    debt_weight: float = DEFAULT_DEBT_WEIGHT,
    cost_of_debt: float = DEFAULT_COST_OF_DEBT,
    tax_rate: float = DEFAULT_TAX_RATE,
) -> np.ndarray:
    """Vectorized form of `calculate_wacc()` for an array of beta draws.

    Used by the Monte Carlo simulator so that WACC uncertainty is derived
    from randomized beta via the same CAPM formula as the point estimate,
    computed for every trial simultaneously instead of via a per-trial loop.
    """
    equity_weight = 1.0 - debt_weight
    cost_of_equity = risk_free_rate + beta * equity_risk_premium
    cost_of_debt_after_tax = cost_of_debt * (1 - tax_rate)
    return equity_weight * cost_of_equity + debt_weight * cost_of_debt_after_tax
