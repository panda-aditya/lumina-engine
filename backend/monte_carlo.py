"""
monte_carlo.py

Vectorized Monte Carlo simulation of intrinsic value under uncertainty in
NRR (via gross churn/expansion), growth, beta-driven WACC, and terminal
growth.

The simulation is fully vectorized with NumPy — a month-by-month recurrence
computed as array operations across all trials simultaneously, rather than
a Python loop per trial — so thousands of trials run in milliseconds. This
mirrors `valuation_engine.MRRProjectionEngine.project()` exactly (same
historical-CAGR-anchored, NRR-scaled, fade-toward-terminal-growth logic);
see `_vectorized_mrr_projection` and `test_valuation.py` for a test
asserting the two agree.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np

from financial_models import DEFAULT_EQUITY_RISK_PREMIUM, calculate_wacc_vectorized
from valuation_engine import SaaSMetrics


@dataclass
class MonteCarloResult:
    """Output of a Monte Carlo run."""

    value_per_share: np.ndarray  # shape (n_trials,)
    percentiles: dict[str, float]  # P10..P90 of value_per_share


def _vectorized_mrr_projection(
    starting_mrr: float,
    historical_growth_annual: float,
    nrr_draws: np.ndarray,  # shape (T,)
    terminal_growth_annual: np.ndarray,  # shape (T,)
    months: int,
) -> np.ndarray:
    """Vectorized, fade-aware revenue projection across all trials simultaneously.

    Mirrors `MRRProjectionEngine.project()` exactly: the starting growth
    rate is the company's own historical revenue CAGR (a single fixed
    value — real, reported history isn't something Monte Carlo should
    randomize), scaled per-trial by that trial's own randomized NRR, then
    linearly faded toward each trial's own randomized terminal growth rate
    by the end of the horizon.

    Computed as a recurrence — `revenue_t = revenue_(t-1) * (1 + g_t)` —
    via a month-by-month loop, with every step vectorized across all T
    trials at once via NumPy arrays. The loop itself is only `months`
    iterations (60 for a 5-year horizon), each a vectorized operation
    across thousands of trials, so it remains fast enough for real-time
    recalculation.

    Args:
        starting_mrr: MRR of the pre-existing book of business at month 0
            (same across all trials — this is known, reported data).
        historical_growth_annual: The company's own historical revenue
            CAGR (same across all trials — see the docstring above).
        nrr_draws: Per-trial randomized NRR, shape (T,), scaling the
            historical growth anchor multiplicatively.
        terminal_growth_annual: Per-trial terminal growth rate (the fade
            target), shape (T,).
        months: Number of months to project.

    Returns:
        total_mrr array of shape (T, months).
    """
    trials = nrr_draws.shape[0]

    g_start_annual = np.clip(historical_growth_annual * nrr_draws, -0.35, 1.00)
    g_start_monthly = (1 + g_start_annual) ** (1 / 12) - 1  # (T,)
    g_end_monthly = (1 + terminal_growth_annual) ** (1 / 12) - 1  # (T,)

    total_mrr = np.zeros((trials, months))
    total_mrr[:, 0] = starting_mrr
    revenue = np.full(trials, starting_mrr)

    for t in range(1, months):
        fade_progress = t / (months - 1) if months > 1 else 1.0
        g_t = g_start_monthly + (g_end_monthly - g_start_monthly) * fade_progress
        revenue = revenue * (1 + g_t)
        total_mrr[:, t] = revenue

    return total_mrr


def _vectorized_dcf(
    total_mrr: np.ndarray,  # (T, months)
    shares_outstanding: float,
    target_fcf_margin: float,
    wacc: np.ndarray,  # (T,)
    terminal_growth: np.ndarray,  # (T,)
    starting_fcf_margin: Optional[float] = None,
) -> np.ndarray:
    """Vectorized DCF: annual revenue -> FCF -> PV -> terminal value -> value/share, per trial.

    Mirrors `DCFValuationModel` exactly (same margin ramp, same terminal
    value formula) but operates on arrays of shape (T, ...) instead of a
    single scenario. `starting_fcf_margin` should be the company's own
    current operating margin (see `compute_current_operating_margin()`)
    when available — see `DCFValuationModel.__init__` for why this matters.
    """
    trials, months = total_mrr.shape
    n_years = months // 12

    year_end_idx = np.arange(11, n_years * 12, 12)  # 11, 23, 35, ... (0-indexed month of each fiscal year-end)
    annual_arr = total_mrr[:, year_end_idx] * 12  # (T, n_years)

    start_margin = starting_fcf_margin if starting_fcf_margin is not None else max(target_fcf_margin - 0.20, -0.05)
    margins = np.linspace(start_margin, target_fcf_margin, n_years)  # (n_years,)
    fcf = annual_arr * margins.reshape(1, n_years)  # (T, n_years)

    years = np.arange(1, n_years + 1).reshape(1, n_years)
    discount_factors = 1.0 / (1.0 + wacc.reshape(trials, 1)) ** years  # (T, n_years)
    pv_fcf = (fcf * discount_factors).sum(axis=1)  # (T,)

    terminal_fcf = fcf[:, -1] * (1 + terminal_growth)
    with np.errstate(divide="ignore", invalid="ignore"):
        terminal_value = np.where(
            wacc > terminal_growth,
            terminal_fcf / (wacc - terminal_growth),
            np.nan,
        )
    pv_terminal = terminal_value * discount_factors[:, -1]

    enterprise_value = pv_fcf + pv_terminal
    if shares_outstanding:
        value_per_share = enterprise_value / shares_outstanding
    else:
        value_per_share = np.full(trials, np.nan)
    return value_per_share


class MonteCarloSimulator:
    """Runs a vectorized Monte Carlo simulation over key valuation uncertainties."""

    def __init__(
        self,
        base_saas: SaaSMetrics,
        starting_mrr: float,
        shares_outstanding: float,
        beta: float,
        risk_free_rate: float,
        historical_growth_annual: float,
        months: int = 60,
        starting_fcf_margin: Optional[float] = None,
    ) -> None:
        """
        Args:
            base_saas: Central-case SaaS metrics (the sliders' current values).
            starting_mrr: MRR of the pre-existing book of business at month 0.
            shares_outstanding: Diluted shares outstanding.
            beta: Central-case equity beta (Monte Carlo randomizes around this).
            risk_free_rate: Current risk-free rate (FRED DGS10), held fixed
                across trials — only beta is randomized for WACC uncertainty.
            historical_growth_annual: The company's own historical revenue
                CAGR — held fixed across trials (it's reported history, not
                an uncertain forward assumption); only the NRR scaling
                factor and terminal growth are randomized around it.
            months: Projection horizon in months.
            starting_fcf_margin: The company's own current operating margin
                (see `compute_current_operating_margin()`), held fixed
                across trials for the same reason as historical_growth_annual
                — it's reported history, not a modeled uncertainty.
        """
        self.base_saas = base_saas
        self.starting_mrr = starting_mrr
        self.shares_outstanding = shares_outstanding
        self.beta = beta
        self.risk_free_rate = risk_free_rate
        self.historical_growth_annual = historical_growth_annual
        self.months = months
        self.starting_fcf_margin = starting_fcf_margin

    def run(
        self,
        n_trials: int,
        target_fcf_margin: float,
        terminal_growth_center: float,
        seed: Optional[int] = 42,
    ) -> MonteCarloResult:
        """Runs `n_trials` simulations, randomizing churn/expansion (which
        scales the historical growth anchor), beta (and therefore WACC via
        CAPM), and terminal growth.

        Args:
            n_trials: Number of Monte Carlo trials.
            target_fcf_margin: Central-case FCF margin (held fixed across
                trials — it is a slider-controlled scenario input, not a
                modeled uncertainty).
            terminal_growth_center: Central-case terminal growth rate, around
                which trials are randomized. Also the rate each trial's own
                projection fades toward — see `_vectorized_mrr_projection`.
            seed: Random seed for reproducibility. Pass None for a fresh
                draw each call.

        Returns:
            A MonteCarloResult with the full per-trial value_per_share array
            and headline percentiles (P10, P25, P50, P75, P90).
        """
        rng = np.random.default_rng(seed)

        churn_draws = rng.normal(self.base_saas.gross_logo_churn_annual, 0.02, n_trials).clip(0.01, 0.35)
        expansion_draws = rng.normal(self.base_saas.expansion_revenue_annual, 0.05, n_trials).clip(0.0, 0.5)
        nrr_draws = (1.0 - churn_draws + expansion_draws).clip(0.6, 1.4)

        beta_draws = rng.normal(self.beta, 0.15, n_trials).clip(0.4, 2.5)
        wacc_draws = calculate_wacc_vectorized(self.risk_free_rate, beta_draws, DEFAULT_EQUITY_RISK_PREMIUM)

        g_draws = rng.normal(terminal_growth_center, 0.008, n_trials).clip(0.005, 0.05)

        total_mrr = _vectorized_mrr_projection(
            self.starting_mrr, self.historical_growth_annual, nrr_draws, g_draws, self.months
        )
        value_per_share = _vectorized_dcf(
            total_mrr,
            self.shares_outstanding,
            target_fcf_margin,
            wacc_draws,
            g_draws,
            starting_fcf_margin=self.starting_fcf_margin,
        )

        valid = value_per_share[~np.isnan(value_per_share)]
        if valid.size:
            percentiles = {f"P{p}": float(np.percentile(valid, p)) for p in (10, 25, 50, 75, 90)}
        else:
            percentiles = {f"P{p}": float("nan") for p in (10, 25, 50, 75, 90)}

        return MonteCarloResult(value_per_share=value_per_share, percentiles=percentiles)
