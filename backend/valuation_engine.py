"""
valuation_engine.py

Core valuation logic: cohort-level MRR decay, aggregate MRR trajectory
projection, and DCF valuation. Refactored from the original notebook
prototype into typed, independently testable classes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

# Exit-multiple cross-check assumption: approximate median EV/NTM-Revenue
# multiple observed across public growth-stage B2B SaaS comps in recent
# periods. Like the equity risk premium in financial_models.py, this is a
# documented, stated assumption — no free API provides live peer trading
# multiples — used only to triangulate against the Gordon-growth terminal
# value, not as a precise fitted figure.
DEFAULT_EV_REVENUE_EXIT_MULTIPLE = 6.0

# New-logo injection rate: RETIRED. An earlier version of this engine
# modeled growth as a SaaS-specific "new customer cohort injection" stream
# on top of NRR-driven retention decay, calibrated with a fixed constant
# (0.06, later 0.005) applied uniformly to every company regardless of its
# actual growth profile. That approach failed in two directions once
# tested against real companies: it produced a ~51% five-year CAGR for a
# mega-cap (economically implausible for any large, mature business), and
# separately, when recalibrated conservatively enough to fix that, it
# produced an 87% *undervaluation* for a genuine high-growth SaaS company
# (Datadog) — because a single fixed constant cannot simultaneously be
# right for a decelerating mega-cap and an accelerating growth-stage
# company. Verified empirically: varying the growth input from 5% to 50%
# moved the model's blended output by only ~4 percentage points — the
# growth engine was barely responsive to the very assumption it was meant
# to represent.
#
# Replaced with `compute_historical_revenue_cagr()`: the growth engine now
# anchors on each company's own reported multi-year revenue history
# (already fetched from SEC EDGAR for every ticker) instead of a generic
# constant. This is also what generalizes the model beyond SaaS — a
# historical-CAGR anchor is meaningful for any public company, not just
# ones with MRR/cohort dynamics.


def compute_historical_revenue_cagr(revenue_history: list[float]) -> float:
    """Computes a company's own historical revenue CAGR from multi-year
    reported figures, used to anchor the growth assumption in real,
    company-specific data instead of a generic default.

    This is the mechanism that makes the projection engine work for any
    public company (not just SaaS) and makes its growth assumption
    actually track how fast a specific company has grown historically,
    rather than applying the same constant to a mega-cap and a
    hyper-growth startup alike.

    Args:
        revenue_history: Chronologically-ordered annual revenue figures
            (oldest first), e.g. `FinancialHistory.revenue`.

    Returns:
        Annualized CAGR over the available history, clipped to a
        [-30%, +80%] band so a single anomalous year (a COVID-era swing,
        a major acquisition, a reporting change) can't distort the entire
        forward projection. Falls back to a modest 10% default if fewer
        than two usable data points are available.
    """
    usable = [r for r in revenue_history if r and r > 0]
    if len(usable) < 2:
        return 0.10
    years_elapsed = len(usable) - 1
    cagr = (usable[-1] / usable[0]) ** (1 / years_elapsed) - 1
    return max(min(cagr, 0.80), -0.30)


def compute_current_operating_margin(
    revenue: float, cost_of_revenue: float, sga: float, r_and_d: float
) -> Optional[float]:
    """Computes a proxy for the company's current operating/FCF margin from
    its own most recently reported financials, used to anchor the DCF's
    margin ramp in reality instead of assuming every company starts well
    below its target margin.

    This mirrors `compute_historical_revenue_cagr()`'s philosophy applied to
    profitability: the margin ramp previously always started at
    `target_fcf_margin - 20 points` regardless of company, which is a
    reasonable approximation for an early-stage company still burning cash
    to scale, but structurally wrong for an already-highly-profitable
    mature company (Apple or Microsoft don't need to "ramp up" to a 25%
    margin over five years — they're already there today). Anchoring the
    ramp's starting point in the company's actual reported margin fixes
    that for any company, not just SaaS names.

    Args:
        revenue: Most recent fiscal year revenue.
        cost_of_revenue: Most recent fiscal year cost of revenue.
        sga: Most recent fiscal year SG&A expense.
        r_and_d: Most recent fiscal year R&D expense.

    Returns:
        An operating-margin proxy, clipped to a [-0.50, 0.60] band to avoid
        a single noisy or incomplete reporting year distorting the ramp.
        Returns None if revenue is zero/missing (can't compute a margin).
    """
    if not revenue or revenue <= 0:
        return None
    margin = (revenue - cost_of_revenue - sga - r_and_d) / revenue
    return max(min(margin, 0.60), -0.50)


def compute_effective_target_margin(target_fcf_margin: float, current_operating_margin: Optional[float]) -> float:
    """Applies the current-margin floor: the FCF margin ramp's target
    should never force an already-profitable company to assume its own
    margins *decline* just because a generic slider default happens to sit
    below where the company already is.

    Treats `target_fcf_margin` as a floor rather than a hard endpoint: if
    the company's real current margin is already higher, that becomes the
    effective target instead (i.e. "hold at today's margin," not "decay
    toward a generic number"). Dragging the slider above current margin
    still works exactly as stated — this only prevents an unintended,
    unchosen decline for companies already performing better than the
    slider's default.

    Args:
        target_fcf_margin: The user's slider value.
        current_operating_margin: The company's own current margin (see
            `compute_current_operating_margin()`), or None if unavailable.

    Returns:
        The margin the ramp should actually target.
    """
    if current_operating_margin is None:
        return target_fcf_margin
    return max(target_fcf_margin, current_operating_margin)


def compute_adaptive_projection_months(historical_growth_annual: float, requested_months: int) -> int:
    """Extends the explicit projection horizon for genuinely high-growth
    companies, as a floor on top of whatever was requested.

    A standard 5-year-explicit-plus-Gordon-terminal DCF structurally
    implies a low terminal trading multiple (verified: ~2.6x EV/Revenue
    under typical assumptions, versus the 6x-30x+ range real growth/quality
    companies actually trade at) because it assumes an abrupt deceleration
    to a modest perpetual growth rate right after the explicit window ends.
    For a company still compounding at a high historical rate, 5 years is
    too short a runway to capture much of its real value transparently as
    discounted explicit cash flow — extending the window lets more of that
    value show up as visible, auditable cash flow instead of being
    compressed into a single terminal-value formula forced to assume
    deceleration happens sooner than a fast-growing company's own history
    suggests is likely.

    This does not fully close the gap to market price for very
    high-multiple growth stocks on its own (that gap reflects a deeper,
    well-known limitation of vanilla DCF for such names — see the
    `solve_implied_terminal_growth` reverse-DCF technique for how
    professional growth investors actually handle this), but it is a real,
    defensible improvement independent of that.

    Args:
        historical_growth_annual: The company's own historical revenue CAGR.
        requested_months: The caller's requested projection horizon.

    Returns:
        The greater of `requested_months` and a growth-scaled minimum —
        120 months (10 years) for CAGR >= 30%, 84 months (7 years) for
        CAGR >= 15%, otherwise the standard 60 months (5 years).
    """
    if historical_growth_annual >= 0.30:
        minimum = 120
    elif historical_growth_annual >= 0.15:
        minimum = 84
    else:
        minimum = 60
    return max(requested_months, minimum)


def solve_implied_terminal_growth(
    mrr_engine: "MRRProjectionEngine",
    projection_months: int,
    historical_growth_annual: float,
    wacc: float,
    target_fcf_margin: float,
    starting_fcf_margin: Optional[float],
    shares_outstanding: float,
    target_price: float,
    max_iterations: int = 60,
) -> Optional[float]:
    """Reverse DCF: solves for the terminal growth rate that makes the
    model's value per share equal the current market price, holding every
    other assumption (WACC, margin, near-term growth) at its center-case
    value.

    This is the standard "expectations investing" technique professional
    growth investors use specifically because vanilla DCF systematically
    disagrees with market price for high-multiple growth/quality stocks —
    rather than asking "what is this stock worth" (a question a 5-10 year
    DCF answers only approximately for such names), it asks "what would I
    need to believe for the current price to make sense," which is a
    question ANY listed company's price can be reverse-engineered against,
    regardless of sector. The output is directly interpretable: compare the
    implied rate to the company's own historical growth and to peers, and
    judge for yourself whether the market's implicit assumption is
    reasonable — that judgment is the actual investment decision, not a
    single DCF point estimate.

    Uses bisection since value-per-share is monotonically increasing in the
    terminal growth rate (holding WACC fixed) — a larger perpetual growth
    assumption always raises the Gordon-growth terminal value.

    Args:
        mrr_engine: The MRRProjectionEngine for this company (reprojected
            at each candidate growth rate, since terminal growth is also
            the fade target the revenue trajectory converges toward).
        projection_months: The projection horizon to use.
        historical_growth_annual: The company's own historical revenue CAGR.
        wacc: The discount rate, held fixed.
        target_fcf_margin: The effective margin target, held fixed.
        starting_fcf_margin: The margin ramp's starting point, held fixed.
        shares_outstanding: Diluted shares outstanding.
        target_price: The price to solve for (typically current market price).
        max_iterations: Bisection iteration cap.

    Returns:
        The implied terminal growth rate, or None if no solution exists in
        a sane [-0.05, wacc - 0.001] search band (e.g. the target price is
        implausibly high even at growth rates approaching WACC, where the
        Gordon-growth formula diverges).
    """
    lower, upper = -0.05, wacc - 0.001
    if upper <= lower:
        return None

    def value_at(g: float) -> float:
        mrr_df = mrr_engine.project(projection_months, terminal_growth_annual=g, historical_growth_annual=historical_growth_annual)
        dcf_model = DCFValuationModel(
            wacc=wacc, terminal_growth=g, target_fcf_margin=target_fcf_margin, starting_fcf_margin=starting_fcf_margin
        )
        return dcf_model.value(mrr_df, shares_outstanding).value_per_share

    value_at_lower, value_at_upper = value_at(lower), value_at(upper)
    if not (value_at_lower <= target_price <= value_at_upper):
        return None  # target price is outside what's reachable in this band

    for _ in range(max_iterations):
        mid = (lower + upper) / 2
        value_at_mid = value_at(mid)
        if abs(value_at_mid - target_price) < 0.01:
            return mid
        if value_at_mid < target_price:
            lower = mid
        else:
            upper = mid
    return (lower + upper) / 2


# How the NRR signal (from the Gross Churn Rate / expansion sliders)
# scales the historical-CAGR growth anchor: multiplicatively, not
# additively. At the default 110% NRR, growth is nudged up 10% from the
# historical baseline; at a lower, higher-churn NRR, growth scales down
# proportionally. This ties the one growth-relevant slider actually
# exposed in the UI (Gross Churn Rate) to a visible, meaningful change in
# the projection, without needing a second "growth override" input. See
# `MRRProjectionEngine.project()` for the actual application of this.


@dataclass
class SaaSMetrics:
    """Manually-calibrated SaaS unit economics.

    NRR/gross churn/CAC are not exposed by any free structured financial
    API — SEC EDGAR's XBRL tags don't cover them, and neither does Alpha
    Vantage. They're disclosed in prose inside 10-K MD&A sections and
    investor letters. This class is the documented, explicit ingestion
    point for those researched inputs (or, in the web app, the values
    the ControlPanel sliders set).
    """

    gross_logo_churn_annual: float = 0.07
    expansion_revenue_annual: float = 0.17
    cac: float = 14_000.0
    arpu_annual: float = 38_000.0
    new_logo_growth_rate_annual: float = 0.18
    gross_margin: float = 0.80

    @property
    def net_revenue_retention(self) -> float:
        """Annual NRR implied by gross logo churn net of expansion revenue."""
        return max(1.0 - self.gross_logo_churn_annual + self.expansion_revenue_annual, 0.5)

    @property
    def monthly_retention(self) -> float:
        """Effective monthly MRR retention rate implied by annual NRR."""
        return self.net_revenue_retention ** (1 / 12)

    @property
    def monthly_new_logo_growth(self) -> float:
        """Effective monthly new-logo bookings growth rate implied by the annual rate."""
        return (1 + self.new_logo_growth_rate_annual) ** (1 / 12) - 1

    @property
    def cac_payback_months(self) -> float:
        """Months to recover CAC from gross-margin-adjusted ARPU."""
        monthly_arpu = self.arpu_annual / 12
        return self.cac / (monthly_arpu * self.gross_margin)


class CohortDecayModel:
    """Projects a single monthly cohort's MRR decay/growth over time.

    Each cohort's MRR evolves as MRR_t = MRR_0 * r^t, where r is the
    effective monthly retention rate implied by NRR. r > 1 represents net
    expansion outpacing churn; r < 1 represents net contraction.
    """

    def __init__(self, monthly_retention: float) -> None:
        """
        Args:
            monthly_retention: Effective monthly retention rate, r.
        """
        self.r = monthly_retention

    def decay_curve(self, initial_mrr: float, months: int) -> np.ndarray:
        """Returns the MRR contributed by a single cohort over `months` periods.

        Args:
            initial_mrr: The cohort's MRR in its first month.
            months: Number of months to project.

        Returns:
            A NumPy array of shape (months,) where element t equals
            initial_mrr * r^t.
        """
        t = np.arange(months)
        return initial_mrr * (self.r**t)


class MRRProjectionEngine:
    """Aggregates all live cohorts into a full monthly MRR trajectory."""

    def __init__(self, cohort_model: CohortDecayModel, saas_metrics: SaaSMetrics, starting_mrr: float) -> None:
        """
        Args:
            cohort_model: The CohortDecayModel driving each cohort's decay curve.
            saas_metrics: Calibrated SaaS unit economics (drives new-logo growth).
            starting_mrr: MRR of the pre-existing book of business at month 0.
        """
        self.cohort_model = cohort_model
        self.saas = saas_metrics
        self.starting_mrr = starting_mrr

    def project(
        self,
        months: int,
        terminal_growth_annual: float = 0.03,
        historical_growth_annual: Optional[float] = None,
    ) -> pd.DataFrame:
        """Projects total revenue/MRR month by month for `months` periods.

        The starting growth rate is anchored in the company's own
        historical revenue CAGR (see `compute_historical_revenue_cagr()`)
        rather than a generic assumption applied uniformly to every
        company — this is what lets a genuine high-growth SaaS company
        and a decelerating mega-cap each get a growth trajectory that
        actually reflects their own history, and what generalizes this
        engine beyond SaaS to any public company with reported financials.

        The NRR implied by the churn/expansion inputs scales that
        historical anchor multiplicatively (higher retention/expansion =
        modestly faster growth than the historical baseline; higher churn
        = modestly slower), and the resulting rate linearly fades toward
        `terminal_growth_annual` over the projection horizon — so the
        explicit forecast smoothly converges into exactly the growth rate
        the DCF's own terminal-value formula assumes happens forever after
        that point, rather than holding an elevated rate constant for the
        full window (which, verified empirically during development,
        produces implausible multi-year CAGRs regardless of company size).

        Args:
            months: Number of months to project.
            terminal_growth_annual: The long-run annual growth rate the
                projection fades toward by the end of the horizon — should
                match the DCF's own terminal growth assumption.
            historical_growth_annual: The company's own historical revenue
                CAGR (from `compute_historical_revenue_cagr()`). Falls back
                to `self.saas.new_logo_growth_rate_annual` if not provided
                (e.g. insufficient financial history).

        Returns:
            A DataFrame with columns: month, total_mrr, new_mrr (the
            month-over-month dollar change, not a cohort-specific figure),
            and arr.
        """
        nrr = self.saas.net_revenue_retention
        base_growth_annual = (
            historical_growth_annual if historical_growth_annual is not None else self.saas.new_logo_growth_rate_annual
        )
        g_start_annual = max(min(base_growth_annual * nrr, 1.00), -0.35)

        g_start_monthly = (1 + g_start_annual) ** (1 / 12) - 1
        g_end_monthly = (1 + terminal_growth_annual) ** (1 / 12) - 1

        total_mrr = np.zeros(months)
        total_mrr[0] = self.starting_mrr
        revenue = self.starting_mrr

        for t in range(1, months):
            fade_progress = t / (months - 1) if months > 1 else 1.0
            g_t = g_start_monthly + (g_end_monthly - g_start_monthly) * fade_progress
            revenue = revenue * (1 + g_t)
            total_mrr[t] = revenue

        incremental = np.diff(total_mrr, prepend=self.starting_mrr)
        incremental[0] = 0.0

        df = pd.DataFrame(
            {
                "month": np.arange(1, months + 1),
                "total_mrr": total_mrr,
                "new_mrr": incremental,
            }
        )
        df["arr"] = df["total_mrr"] * 12
        return df


@dataclass
class DCFResult:
    """Output of a single DCF valuation run."""

    pv_fcf: float
    pv_terminal: float
    enterprise_value: float
    value_per_share: float
    annual_projection: pd.DataFrame


class DCFValuationModel:
    """5-year DCF with Gordon-growth terminal value, driven by an MRR trajectory."""

    def __init__(
        self, wacc: float, terminal_growth: float, target_fcf_margin: float, starting_fcf_margin: Optional[float] = None
    ) -> None:
        """
        Args:
            wacc: Discount rate (decimal), typically CAPM-derived.
            terminal_growth: Perpetuity growth rate for the terminal value.
            target_fcf_margin: Steady-state free cash flow margin assumption
                the ramp reaches by the end of the projection horizon.
            starting_fcf_margin: The margin the ramp starts from in year 1.
                Should be the company's own current operating margin (see
                `compute_current_operating_margin()`) when available — an
                already-profitable mature company shouldn't be modeled as
                if it starts 20 points below its target and has to "ramp
                up" to it. Falls back to `target_fcf_margin - 0.20` if not
                provided (the previous behavior, appropriate when no real
                margin data is available).
        """
        self.wacc = wacc
        self.g = terminal_growth
        self.target_fcf_margin = target_fcf_margin
        self.starting_fcf_margin = starting_fcf_margin

    def project_annual_fcf(self, mrr_df: pd.DataFrame) -> pd.DataFrame:
        """Converts a monthly MRR trajectory into annual revenue and FCF.

        FCF margin ramps linearly from `starting_fcf_margin` (the
        company's own current margin, when available) toward
        `target_fcf_margin` over the projection horizon.
        """
        annual = mrr_df.groupby((mrr_df["month"] - 1) // 12).agg(arr_end=("arr", "last")).reset_index(drop=True)
        annual["revenue"] = annual["arr_end"]

        n_years = len(annual)
        start_margin = (
            self.starting_fcf_margin if self.starting_fcf_margin is not None else max(self.target_fcf_margin - 0.20, -0.05)
        )
        margins = np.linspace(start_margin, self.target_fcf_margin, n_years)
        annual["fcf_margin"] = margins
        annual["fcf"] = annual["revenue"] * annual["fcf_margin"]
        annual["year"] = np.arange(1, n_years + 1)
        return annual[["year", "revenue", "fcf_margin", "fcf"]]

    def value(
        self,
        mrr_df: pd.DataFrame,
        shares_outstanding: float,
        wacc: Optional[float] = None,
        terminal_growth: Optional[float] = None,
    ) -> DCFResult:
        """Discounts projected FCF plus terminal value to a per-share intrinsic value.

        Args:
            mrr_df: Output of `MRRProjectionEngine.project()`.
            shares_outstanding: Diluted shares outstanding.
            wacc: Optional override of the instance's discount rate (used by
                the Monte Carlo simulator's scenario runs).
            terminal_growth: Optional override of the instance's terminal
                growth rate.

        Returns:
            A DCFResult with enterprise value, per-share value, and the
            underlying annual projection.
        """
        wacc = self.wacc if wacc is None else wacc
        g = self.g if terminal_growth is None else terminal_growth

        annual = self.project_annual_fcf(mrr_df)
        discount_factors = 1 / (1 + wacc) ** annual["year"]
        pv_fcf = float((annual["fcf"] * discount_factors).sum())

        terminal_fcf = annual["fcf"].iloc[-1] * (1 + g)
        terminal_value = terminal_fcf / (wacc - g) if wacc > g else float("nan")
        pv_terminal = float(terminal_value * discount_factors.iloc[-1])

        enterprise_value = pv_fcf + pv_terminal
        value_per_share = enterprise_value / shares_outstanding if shares_outstanding else float("nan")

        return DCFResult(
            pv_fcf=pv_fcf,
            pv_terminal=pv_terminal,
            enterprise_value=enterprise_value,
            value_per_share=value_per_share,
            annual_projection=annual,
        )

    def value_with_exit_multiple(
        self,
        mrr_df: pd.DataFrame,
        shares_outstanding: float,
        ev_revenue_exit_multiple: float,
        wacc: Optional[float] = None,
    ) -> float:
        """Cross-checks the Gordon-growth terminal value against an independent
        exit-multiple method: instead of assuming a perpetuity growth rate,
        this applies an EV/Revenue multiple to Year-5 revenue as the terminal
        value, discounted the same way as the Gordon-growth case.

        Relying on a single terminal-value formula is a known DCF failure
        mode — Gordon growth is highly sensitive to the (wacc - g) spread,
        while an exit multiple grounds the terminal value in how the market
        actually prices comparable companies. Triangulating between the two
        is standard practice, not a refinement; this method exists so the
        API can report both rather than presenting one number as certain.

        Args:
            mrr_df: Output of `MRRProjectionEngine.project()`.
            shares_outstanding: Diluted shares outstanding.
            ev_revenue_exit_multiple: Assumed EV/Revenue multiple applied to
                Year-5 revenue. This is a documented assumption (see
                `DEFAULT_EV_REVENUE_EXIT_MULTIPLE` in this module), not a
                fetched figure — no free API provides live peer multiples.
            wacc: Optional override of the instance's discount rate.

        Returns:
            Value per share under the exit-multiple terminal value method.
        """
        wacc = self.wacc if wacc is None else wacc
        annual = self.project_annual_fcf(mrr_df)
        discount_factors = 1 / (1 + wacc) ** annual["year"]
        pv_fcf = float((annual["fcf"] * discount_factors).sum())

        final_year_revenue = float(annual["revenue"].iloc[-1])
        exit_enterprise_value = final_year_revenue * ev_revenue_exit_multiple
        pv_exit = float(exit_enterprise_value * discount_factors.iloc[-1])

        enterprise_value = pv_fcf + pv_exit
        return enterprise_value / shares_outstanding if shares_outstanding else float("nan")
