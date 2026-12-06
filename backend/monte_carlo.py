"""
monte_carlo.py

Monte Carlo simulation of value per share. Draws scenarios for the inputs
that actually drive a DCF and values all of them at once with
`valuation_engine.run_dcf` — the same function the base case uses — so the
distribution and the headline number can't disagree about the math.

Randomized per trial:
- near-term revenue growth, with the spread of what companies of the same
  size, recent growth and growth volatility actually did next year
  (`BaseRateTable.growth_sd`);
- the steady-state FCF margin, with the spread of where companies of the
  same size, margin and margin volatility were five years later
  (`BaseRateTable.margin_sd`), widened when a user-set target is far from
  the default;
- beta (and through CAPM, WACC);
- terminal growth.

Not yet modelled: correlation between growth and margin, and
sentiment-driven dispersion (roadmap channel C).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from financial_models import calculate_wacc_vectorized
from valuation_engine import CompanyInputs, run_dcf

PERCENTILES = (10, 25, 50, 75, 90)


@dataclass(frozen=True)
class UncertaintySpec:
    """Standard deviations of the randomized inputs (absolute, in decimal units)."""

    growth_sd: float
    margin_sd: float
    beta_sd: float = 0.15
    terminal_growth_sd: float = 0.005


def margin_uncertainty(default_margin: float, target_margin: float, base_sd: float) -> float:
    """Spread of the target-margin draw: the base-rate spread around the
    default target (`BaseRateTable.margin_sd`) plus a quarter of the
    distance a user-set target is from that default, since a target the
    company's peers rarely reached is more uncertain, not less."""
    return base_sd + 0.25 * abs(target_margin - default_margin)


@dataclass(frozen=True)
class DiscountRateSpec:
    """Everything needed to turn a beta draw into a WACC draw."""

    risk_free_rate: float
    equity_risk_premium: float
    debt_weight: float
    cost_of_debt: float
    tax_rate: float


@dataclass
class Scenarios:
    """One draw of every randomized input; each array has shape (n_trials,)."""

    growth: np.ndarray
    margin: np.ndarray
    beta: np.ndarray
    wacc: np.ndarray
    terminal: np.ndarray


@dataclass
class MonteCarloResult:
    value_per_share: np.ndarray  # (n_trials,), NaN where the terminal value is undefined
    percentiles: dict[str, float]  # "P10".."P90" over valid trials
    n_valid: int


class MonteCarloSimulator:
    def __init__(self, company: CompanyInputs, discount: DiscountRateSpec, beta: float, years: int) -> None:
        self.company = company
        self.discount = discount
        self.beta = beta
        self.years = years

    def draw(
        self,
        n_trials: int,
        near_term_growth: float,
        target_margin: float,
        terminal_growth: float,
        uncertainty: UncertaintySpec,
        seed: int | None = 42,
    ) -> Scenarios:
        """The randomized inputs of `n_trials` scenarios (what `run` values).
        The backtest (evaluation/backtest.py) uses the same draws to score
        the revenue and margin paths they imply."""
        rng = np.random.default_rng(seed)

        growth = rng.normal(near_term_growth, uncertainty.growth_sd, n_trials).clip(-0.5, 1.5)
        margin = rng.normal(target_margin, uncertainty.margin_sd, n_trials).clip(-0.6, 0.8)
        beta = rng.normal(self.beta, uncertainty.beta_sd, n_trials).clip(0.3, 3.0)
        wacc = calculate_wacc_vectorized(
            self.discount.risk_free_rate,
            beta,
            self.discount.equity_risk_premium,
            debt_weight=self.discount.debt_weight,
            cost_of_debt=self.discount.cost_of_debt,
            tax_rate=self.discount.tax_rate,
        )
        # Symmetric draws around the centre; only kept clear of the Gordon
        # singularity (WACC - g must stay positive) and of deep deflation.
        terminal = rng.normal(terminal_growth, uncertainty.terminal_growth_sd, n_trials)
        terminal = np.clip(terminal, -0.02, wacc - 0.01)
        return Scenarios(growth=growth, margin=margin, beta=beta, wacc=wacc, terminal=terminal)

    def run(
        self,
        n_trials: int,
        near_term_growth: float,
        target_margin: float,
        terminal_growth: float,
        uncertainty: UncertaintySpec,
        seed: int | None = 42,
    ) -> MonteCarloResult:
        """Runs `n_trials` scenarios centred on the given base-case inputs.
        The default fixed seed keeps the distribution stable while a slider
        is dragged; pass None for a fresh draw."""
        s = self.draw(n_trials, near_term_growth, target_margin, terminal_growth, uncertainty, seed)
        values = run_dcf(self.company, s.growth, s.margin, s.terminal, s.wacc, self.years).value_per_share
        valid = values[np.isfinite(values)]
        if valid.size:
            percentiles = {f"P{p}": float(np.percentile(valid, p)) for p in PERCENTILES}
        else:
            percentiles = {f"P{p}": float("nan") for p in PERCENTILES}
        return MonteCarloResult(value_per_share=values, percentiles=percentiles, n_valid=int(valid.size))
