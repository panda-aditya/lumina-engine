"""
financial_models.py

Capital Asset Pricing Model (CAPM) and Weighted Average Cost of Capital
(WACC). The discount rate is derived from a live risk-free rate (FRED), the
company's beta (Alpha Vantage) and its actual capital structure (debt from
its latest SEC balance sheet against its market capitalization), rather
than a fixed assumption.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# Equity Risk Premium: the excess return equity investors demand over the
# risk-free rate. There is no free real-time API for it — it's slow-moving
# and debated (Damodaran's implied-ERP estimates typically range ~4%-6%) —
# so 5.5% is a documented, moderate assumption. A market-regime-driven ERP
# (credit spreads, volatility) is planned; see
# docs/audit-and-sentiment-roadmap.md, channel A.
DEFAULT_EQUITY_RISK_PREMIUM = 0.055

# Pre-tax cost of debt = risk-free rate + this spread. A single
# investment-grade-ish spread is a stated simplification; a company's own
# interest expense / debt or credit rating would be more precise.
DEFAULT_CREDIT_SPREAD = 0.015

DEFAULT_TAX_RATE = 0.21  # US federal statutory rate

# Used only when the capital structure is unknown (no balance sheet).
DEFAULT_DEBT_WEIGHT = 0.05
# Caps the debt weight so a distressed, almost-all-debt capital structure
# can't push WACC toward the after-tax cost of debt.
MAX_DEBT_WEIGHT = 0.60


@dataclass
class WACCResult:
    """A WACC calculation plus every input that produced it, so the
    frontend can show the CAPM components transparently."""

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


def pre_tax_cost_of_debt(risk_free_rate: float, credit_spread: float = DEFAULT_CREDIT_SPREAD) -> float:
    """Pre-tax cost of debt: risk-free rate plus a credit spread."""
    return risk_free_rate + credit_spread


def market_debt_weight(equity_market_value: float, total_debt: float) -> float:
    """D / (D + E) at market value of equity and book value of debt,
    clipped to [0, MAX_DEBT_WEIGHT]. Falls back to DEFAULT_DEBT_WEIGHT when
    either input is unusable."""
    if equity_market_value is None or total_debt is None or equity_market_value <= 0 or total_debt < 0:
        return DEFAULT_DEBT_WEIGHT
    weight = total_debt / (total_debt + equity_market_value)
    return float(min(max(weight, 0.0), MAX_DEBT_WEIGHT))


def calculate_wacc(
    risk_free_rate: float,
    beta: float,
    equity_risk_premium: float = DEFAULT_EQUITY_RISK_PREMIUM,
    debt_weight: float = DEFAULT_DEBT_WEIGHT,
    cost_of_debt: float | None = None,
    tax_rate: float = DEFAULT_TAX_RATE,
) -> WACCResult:
    """WACC = E/V * cost_of_equity + D/V * cost_of_debt * (1 - tax_rate).

    Args:
        risk_free_rate: Decimal risk-free rate (e.g. 0.042), from FRED's DGS10.
        beta: Equity beta, from Alpha Vantage's OVERVIEW endpoint.
        equity_risk_premium: Assumed equity risk premium (see module docstring).
        debt_weight: D/V (see `market_debt_weight`).
        cost_of_debt: Pre-tax cost of debt; defaults to
            `pre_tax_cost_of_debt(risk_free_rate)`.
        tax_rate: Marginal tax rate, applied to the debt tax shield.
    """
    if cost_of_debt is None:
        cost_of_debt = pre_tax_cost_of_debt(risk_free_rate)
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
    cost_of_debt: float | None = None,
    tax_rate: float = DEFAULT_TAX_RATE,
) -> np.ndarray:
    """`calculate_wacc()` for an array of beta draws (Monte Carlo)."""
    if cost_of_debt is None:
        cost_of_debt = pre_tax_cost_of_debt(risk_free_rate)
    cost_of_equity = risk_free_rate + np.asarray(beta, dtype=float) * equity_risk_premium
    return (1.0 - debt_weight) * cost_of_equity + debt_weight * cost_of_debt * (1 - tax_rate)
