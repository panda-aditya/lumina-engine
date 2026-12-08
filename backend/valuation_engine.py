"""
valuation_engine.py

Annual free-cash-flow DCF, fully vectorized: one implementation serves the
base case (a single scenario), the Monte Carlo simulation (thousands of
scenarios), the sensitivity grid and the reverse-DCF solvers, so there is
no second copy of the math to drift out of sync.

Pipeline, per scenario:

1. Revenue grows from the last reported fiscal year at `near_term_growth`
   in year 1, fading linearly to `terminal_growth` by the final explicit
   year.
2. FCF margin moves linearly from the company's current FCF margin to
   `target_margin` over the explicit window.
3. FCF is discounted at WACC using the mid-year convention; a Gordon-growth
   terminal value is added at the end of the window. Its cash flow is the
   final year's, plus the reinvestment that growth at the terminal rate no
   longer needs (the value-driver formula, `terminal_release`): today's
   free cash flow is net of spending that funds today's growth, and holding
   that spending forever while growth slows to the terminal rate would count
   it twice.
4. Enterprise value is bridged to equity value (+ cash and marketable
   securities, - debt, - minority interest) and divided by diluted shares.

Company-specific inputs come from the company's own filings: the growth
anchor is a recency-weighted average of its reported YoY growth, and the
current FCF margin is measured from reported cash flows. The defaults built
on them (what similar companies went on to do) come from base_rates.py;
see `valuation_service.model_defaults`.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from financial_models import DEFAULT_TAX_RATE
from sec_parser import FinancialHistory

# Exit-multiple cross-check: a documented, stated assumption (no free API
# provides live peer multiples), used only to triangulate against the
# Gordon-growth terminal value.
DEFAULT_EV_REVENUE_EXIT_MULTIPLE = 6.0

# Recency weighting for the growth anchor: each older year's growth rate
# gets this fraction of the next year's weight. Revenue growth mean-reverts
# strongly (Chan, Karceski & Lakonishok, 2003), so the most recent years
# carry most of the information about the next one.
GROWTH_ANCHOR_DECAY = 0.5
GROWTH_ANCHOR_BOUNDS = (-0.30, 0.80)
DEFAULT_GROWTH_ANCHOR = 0.10

ArrayLike = float | np.ndarray


# ---------------------------------------------------------------------------
# Company-specific anchors from reported history
# ---------------------------------------------------------------------------


def compute_historical_revenue_cagr(revenue_history: Sequence[float]) -> float:
    """Point-to-point revenue CAGR over the available history (reported for
    context; the projection uses `compute_growth_anchor`). Clipped to
    [-30%, +80%]; 10% if fewer than two usable points."""
    usable = [r for r in revenue_history if r and r > 0]
    if len(usable) < 2:
        return DEFAULT_GROWTH_ANCHOR
    cagr = (usable[-1] / usable[0]) ** (1 / (len(usable) - 1)) - 1
    return float(np.clip(cagr, *GROWTH_ANCHOR_BOUNDS))


def yoy_growth_rates(revenue_history: Sequence[float]) -> list[float]:
    """Year-over-year growth rates between consecutive positive revenues."""
    pairs = zip(revenue_history, revenue_history[1:], strict=False)
    return [b / a - 1 for a, b in pairs if a and a > 0 and b and b > 0]


def compute_growth_anchor(revenue_history: Sequence[float], decay: float = GROWTH_ANCHOR_DECAY) -> float:
    """Recency-weighted average of YoY revenue growth (geometric, so a +50%
    and a -33% year cancel out), used as the default near-term growth.

    A point-to-point CAGR anchors a decelerating company near its old
    growth rate: Datadog-shaped history (67%, 71%, 63%, 27%, 26%) has a
    ~49% CAGR but a recency-weighted anchor of ~35%, closer to where the
    business actually is now.
    """
    rates = yoy_growth_rates(revenue_history)
    if not rates:
        return DEFAULT_GROWTH_ANCHOR
    logs = np.log1p(np.array(rates))
    weights = decay ** np.arange(len(rates))[::-1]  # most recent year gets weight 1
    anchor = math.expm1(float(np.dot(weights, logs) / weights.sum()))
    return float(np.clip(anchor, *GROWTH_ANCHOR_BOUNDS))


def compute_growth_volatility(revenue_history: Sequence[float]) -> float:
    """Standard deviation of the company's own YoY growth — the Monte Carlo
    spread for near-term growth. Clipped to [3%, 20%]; 8% with fewer than
    three growth observations."""
    rates = yoy_growth_rates(revenue_history)
    if len(rates) < 3:
        return 0.08
    return float(np.clip(np.std(rates, ddof=1), 0.03, 0.20))


def compute_margin_volatility(margins: Sequence[float | None]) -> float:
    """Sample std. dev. of the company's historical FCF margins, clipped to
    [1, 8] points; 3 points with fewer than three observations. Used as the
    base spread of the Monte Carlo target-margin draw, so a thin-margin
    retailer and a volatile chipmaker don't get the same uncertainty."""
    observed = [m for m in margins if m is not None]
    if len(observed) < 3:
        return 0.03
    return float(np.clip(np.std(observed, ddof=1), 0.01, 0.08))


@dataclass(frozen=True)
class FCFProfile:
    """The company's historical free cash flow, as margins of revenue."""

    fcf: list[float | None]
    margins: list[float | None]
    current_margin: float | None
    basis: str
    """How FCF was measured for the latest year: "cfo_capex_sbc" (operating
    cash flow - capex - stock-based compensation), "cfo_capex" (SBC not
    deducted), "nopat_proxy" (operating income after tax, when cash flows
    aren't reported) or "unavailable"."""
    nopat_margin: float | None = None
    """After-tax operating income over revenue, revenue-weighted over the
    same years as `current_margin` (operating income is after stock-based
    compensation, as FCF is by default; with SBC not deducted it is added
    back). None without operating income for those years."""
    reinvestment: float = 0.0
    """`nopat_margin - current_margin` when positive and the company is
    growing: the share of revenue it spends on growth (capex beyond
    depreciation, working capital, acquisitions). 0 otherwise."""
    reinvestment_growth: float = 0.0
    """The annual revenue growth over the same years, which that spending
    funded; 0 when `reinvestment` is 0."""


def compute_fcf_profile(
    history: FinancialHistory,
    treat_sbc_as_expense: bool = True,
    tax_rate: float = DEFAULT_TAX_RATE,
    lookback_years: int = 3,
) -> FCFProfile:
    """Free cash flow per year from reported cash flows.

    Stock-based compensation is deducted by default: it is a real cost to
    shareholders, paid in dilution instead of cash, and since the model
    divides by today's diluted share count (it doesn't project future
    dilution), not deducting it would count that cost nowhere.

    The current margin is revenue-weighted over the last `lookback_years`
    with data, smoothing single-year working-capital swings.
    """
    fcf: list[float | None] = []
    bases: list[str] = []
    for i in range(len(history.fiscal_years)):
        cfo, capex, sbc = history.operating_cash_flow[i], history.capex[i], history.stock_based_comp[i]
        op_income = history.operating_income[i]
        if cfo is not None and capex is not None:
            deduct_sbc = treat_sbc_as_expense and sbc is not None
            fcf.append(cfo - capex - (sbc if deduct_sbc and sbc is not None else 0.0))
            bases.append("cfo_capex_sbc" if deduct_sbc else "cfo_capex")
        elif op_income is not None:
            fcf.append(op_income * (1 - tax_rate))
            bases.append("nopat_proxy")
        else:
            fcf.append(None)
            bases.append("unavailable")

    margins = [f / r if f is not None and r else None for f, r in zip(fcf, history.revenue, strict=True)]
    window = [i for i, (f, r) in enumerate(zip(fcf, history.revenue, strict=True)) if f is not None and r][
        -lookback_years:
    ]
    current = sum(fcf[i] or 0.0 for i in window) / sum(history.revenue[i] for i in window) if window else None
    if current is not None:
        current = float(np.clip(current, -0.60, 0.70))
    nopat, reinvestment, growth = _reinvestment(history, window, current, treat_sbc_as_expense, tax_rate)
    return FCFProfile(
        fcf=fcf,
        margins=margins,
        current_margin=current,
        basis=bases[-1] if bases else "unavailable",
        nopat_margin=nopat,
        reinvestment=reinvestment,
        reinvestment_growth=growth,
    )


def _reinvestment(
    history: FinancialHistory,
    window: Sequence[int],
    current_margin: float | None,
    treat_sbc_as_expense: bool,
    tax_rate: float,
) -> tuple[float | None, float, float]:
    """(NOPAT margin, reinvestment, the growth it funded) over the years in
    `window` (see `FCFProfile`). No reinvestment is measured for a company
    that isn't profitable, isn't growing, or whose free cash flow already
    exceeds its after-tax operating income."""
    income = history.operating_income
    if current_margin is None or not window or any(i >= len(income) or income[i] is None for i in window):
        return None, 0.0, 0.0
    revenue = sum(history.revenue[i] for i in window)
    nopat = 0.0
    for i in window:
        ebit = income[i] or 0.0
        nopat += ebit * (1 - tax_rate) if ebit > 0 else ebit  # no tax on a loss
        sbc = history.stock_based_comp[i] if i < len(history.stock_based_comp) else None
        if not treat_sbc_as_expense and sbc:
            nopat += sbc  # FCF doesn't deduct it either
    nopat_margin = float(np.clip(nopat / revenue, -0.60, 0.70))
    first, last = window[0], window[-1]
    years = history.fiscal_years
    if first == 0 or history.revenue[first - 1] <= 0 or years[last] <= years[first - 1]:
        return nopat_margin, 0.0, 0.0
    growth = (history.revenue[last] / history.revenue[first - 1]) ** (1 / (years[last] - years[first - 1])) - 1
    reinvestment = nopat_margin - current_margin
    if nopat_margin <= 0 or reinvestment <= 0 or growth <= 0:
        return nopat_margin, 0.0, 0.0
    return nopat_margin, float(reinvestment), float(growth)


def default_target_margin(current_margin: float | None, base_rate_margin: float) -> tuple[float, str]:
    """(target margin, source) used when the user hasn't set one.

    Holds the company's current FCF margin when it is positive ("hold
    today's economics"; in the backtest this was close to unbiased).
    Otherwise it is `base_rate_margin`: the median margin five years later
    of companies of the same size and current margin
    (`BaseRateTable.expected_margin`), labelled as such so the UI can say so.
    """
    if current_margin is None or current_margin <= 0:
        return base_rate_margin, "base_rate"
    return current_margin, "current"


def compute_adaptive_projection_years(growth_anchor: float, requested_years: int | None = None) -> int:
    """Explicit forecast length. A company still growing fast needs a longer
    runway before the terminal value's assumption of steady, modest growth
    becomes reasonable: 10 years at >= 30% growth, 7 at >= 15%, else 5.
    An explicit request always wins."""
    if requested_years:
        return int(requested_years)
    if growth_anchor >= 0.30:
        return 10
    if growth_anchor >= 0.15:
        return 7
    return 5


# ---------------------------------------------------------------------------
# The vectorized DCF
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CompanyInputs:
    """The facts about the company that every scenario shares."""

    base_revenue: float
    """Last reported fiscal-year revenue (year 0)."""
    starting_margin: float
    """Current FCF margin; the margin path starts here."""
    net_cash: float
    """Cash and marketable securities - debt - minority interest."""
    shares: float
    """Diluted shares outstanding."""
    reinvestment: float = 0.0
    """`FCFProfile.reinvestment`: today's spending on growth, as a share of revenue."""
    reinvestment_growth: float = 0.0
    """`FCFProfile.reinvestment_growth`: the growth that spending funded."""


def terminal_release(company: CompanyInputs, terminal_growth: ArrayLike) -> np.ndarray:
    """Margin points added to the final year's FCF margin in the terminal
    value (the value-driver formula, in its sales-to-capital form).

    Today's FCF is net of `reinvestment`, which funded growth of
    `reinvestment_growth`. Keeping the company's revenue gained per dollar
    reinvested, growth at the terminal rate needs only
    `reinvestment x terminal / reinvestment_growth`; the rest is free cash
    flow. Equivalently, the terminal cash flow is NOPAT x (1 - g / RONIC)
    with the return on new capital the company has been earning."""
    g = np.atleast_1d(np.asarray(terminal_growth, dtype=float))
    if company.reinvestment <= 0 or company.reinvestment_growth <= 0:
        return np.zeros_like(g)
    return company.reinvestment * np.clip(1.0 - g / company.reinvestment_growth, 0.0, 1.0)


@dataclass
class DCFOutputs:
    """Per-scenario DCF results; every array has a leading scenario axis."""

    revenue: np.ndarray  # (T, N)
    growth: np.ndarray  # (T, N)
    margins: np.ndarray  # (T, N)
    fcf: np.ndarray  # (T, N)
    discount_factors: np.ndarray  # (T, N), mid-year
    pv_fcf: np.ndarray  # (T,)
    terminal_margin: np.ndarray  # (T,): the final year's margin plus `terminal_release`
    terminal_value: np.ndarray  # (T,)
    pv_terminal: np.ndarray  # (T,)
    enterprise_value: np.ndarray  # (T,)
    equity_value: np.ndarray  # (T,)
    value_per_share: np.ndarray  # (T,)


def run_dcf(
    company: CompanyInputs,
    near_term_growth: ArrayLike,
    target_margin: ArrayLike,
    terminal_growth: ArrayLike,
    wacc: ArrayLike,
    years: int,
) -> DCFOutputs:
    """Values every scenario at once. Scenario inputs may be scalars or 1-D
    arrays of a common length T; scalars are broadcast.

    Scenarios where WACC <= terminal growth have no finite Gordon terminal
    value and come back as NaN.
    """
    if years < 1:
        raise ValueError("years must be >= 1")
    g0, m_target, g_term, w = np.broadcast_arrays(
        *(np.atleast_1d(np.asarray(x, dtype=float)) for x in (near_term_growth, target_margin, terminal_growth, wacc))
    )
    t = np.arange(1, years + 1, dtype=float)

    fade = (t - 1) / (years - 1) if years > 1 else np.zeros(1)
    growth = g0[:, None] + (g_term - g0)[:, None] * fade[None, :]
    revenue = company.base_revenue * np.cumprod(1.0 + growth, axis=1)

    margins = company.starting_margin + (m_target - company.starting_margin)[:, None] * (t / years)[None, :]
    fcf = revenue * margins

    discount_factors = (1.0 + w)[:, None] ** -(t - 0.5)[None, :]
    pv_fcf = (fcf * discount_factors).sum(axis=1)

    terminal_margin = margins[:, -1] + terminal_release(company, g_term)
    with np.errstate(divide="ignore", invalid="ignore"):
        terminal_value = np.where(w > g_term, revenue[:, -1] * terminal_margin * (1.0 + g_term) / (w - g_term), np.nan)
    pv_terminal = terminal_value * (1.0 + w) ** -years

    enterprise_value = pv_fcf + pv_terminal
    equity_value = enterprise_value + company.net_cash
    value_per_share = equity_value / company.shares if company.shares else np.full_like(equity_value, np.nan)

    return DCFOutputs(
        revenue=revenue,
        growth=growth,
        margins=margins,
        fcf=fcf,
        discount_factors=discount_factors,
        pv_fcf=pv_fcf,
        terminal_margin=terminal_margin,
        terminal_value=terminal_value,
        pv_terminal=pv_terminal,
        enterprise_value=enterprise_value,
        equity_value=equity_value,
        value_per_share=value_per_share,
    )


def exit_multiple_value_per_share(
    company: CompanyInputs, outputs: DCFOutputs, wacc: ArrayLike, years: int, ev_revenue_multiple: float
) -> np.ndarray:
    """Cross-check: replaces the Gordon terminal value with an EV/Revenue
    exit multiple applied to final-year revenue, discounted the same way."""
    w = np.atleast_1d(np.asarray(wacc, dtype=float))
    pv_exit = outputs.revenue[:, -1] * ev_revenue_multiple * (1.0 + w) ** -years
    equity = outputs.pv_fcf + pv_exit + company.net_cash
    return equity / company.shares if company.shares else np.full_like(equity, np.nan)


def value_per_share(
    company: CompanyInputs,
    near_term_growth: float,
    target_margin: float,
    terminal_growth: float,
    wacc: float,
    years: int,
) -> float:
    """Scalar convenience wrapper around `run_dcf` for a single scenario."""
    return float(run_dcf(company, near_term_growth, target_margin, terminal_growth, wacc, years).value_per_share[0])


# ---------------------------------------------------------------------------
# Reverse DCF ("expectations investing")
# ---------------------------------------------------------------------------

IMPLIED_GROWTH_BOUNDS = (-0.50, 1.50)


def solve_implied_near_term_growth(
    company: CompanyInputs,
    price: float,
    target_margin: float,
    terminal_growth: float,
    wacc: float,
    years: int,
    tolerance: float = 1e-6,
    max_iterations: int = 200,
) -> float | None:
    """The year-1 revenue growth rate at which the model's value per share
    equals `price`, holding margin, terminal growth, WACC and horizon fixed.

    This compares like with like: a near-term growth rate the market
    implies, next to the company's own recent growth. (Solving for the
    *terminal* rate instead, as an earlier version did, produced a perpetual
    rate that is almost always far below any growth company's history — so
    nearly every stock looked "conservatively priced".)

    Uses bracketed bisection on the sign of value - price, so it works
    whether value rises with growth (positive margins) or falls with it
    (a business that loses more as it grows). Returns None when no rate in
    [-50%, +150%] reproduces the price.
    """
    if not price or price <= 0:
        return None

    def gap(g: float) -> float:
        return value_per_share(company, g, target_margin, terminal_growth, wacc, years) - price

    lo, hi = IMPLIED_GROWTH_BOUNDS
    f_lo, f_hi = gap(lo), gap(hi)
    if not (np.isfinite(f_lo) and np.isfinite(f_hi)) or f_lo * f_hi > 0:
        return None
    for _ in range(max_iterations):
        mid = (lo + hi) / 2
        f_mid = gap(mid)
        if abs(hi - lo) < tolerance or f_mid == 0:
            return mid
        if f_lo * f_mid < 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2


def solve_implied_target_margin(
    company: CompanyInputs,
    price: float,
    near_term_growth: float,
    terminal_growth: float,
    wacc: float,
    years: int,
) -> float | None:
    """The steady-state FCF margin at which value per share equals `price`,
    holding growth, terminal growth, WACC and horizon fixed.

    Value is exactly linear in the target margin (every year's FCF and the
    terminal value are), so two evaluations give the answer in closed form.
    Returns None when the implied margin is outside [-100%, +100%] or growth
    is too low for margin to matter.
    """
    if not price or price <= 0:
        return None
    v0 = value_per_share(company, near_term_growth, 0.0, terminal_growth, wacc, years)
    v1 = value_per_share(company, near_term_growth, 1.0, terminal_growth, wacc, years)
    slope = v1 - v0
    if not (np.isfinite(v0) and np.isfinite(v1)) or slope <= 0:
        return None
    implied = (price - v0) / slope
    return float(implied) if -1.0 <= implied <= 1.0 else None


# ---------------------------------------------------------------------------
# Local sensitivities (for the frontend's instant preview)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Sensitivities:
    """d(value per share)/d(input), per 1.0 of the input (e.g. per 100
    percentage points), by central finite differences around the base case."""

    near_term_growth: float
    target_margin: float
    terminal_growth: float


def compute_sensitivities(
    company: CompanyInputs,
    near_term_growth: float,
    target_margin: float,
    terminal_growth: float,
    wacc: float,
    years: int,
) -> Sensitivities:
    def central(dx: float, field: str) -> float:
        kwargs = dict(near_term_growth=near_term_growth, target_margin=target_margin, terminal_growth=terminal_growth)
        up, down = dict(kwargs), dict(kwargs)
        up[field] += dx
        down[field] -= dx
        if field == "terminal_growth" and up[field] >= wacc:
            # Stay clear of the Gordon singularity: one-sided difference.
            up[field] = kwargs[field]
            dx_up = 0.0
        else:
            dx_up = dx
        v_up = value_per_share(company, wacc=wacc, years=years, **up)
        v_down = value_per_share(company, wacc=wacc, years=years, **down)
        return float((v_up - v_down) / (dx_up + dx))

    return Sensitivities(
        near_term_growth=central(0.01, "near_term_growth"),
        target_margin=central(0.01, "target_margin"),
        terminal_growth=central(0.0025, "terminal_growth"),
    )
