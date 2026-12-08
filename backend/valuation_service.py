"""
valuation_service.py

Turns fetched data (financial history, market snapshot, risk-free rate)
plus a request's assumptions into a `ValuationResponse`. There is no I/O
here: data_service.py supplies the data, and tests drive this module
directly with recorded SEC filings.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from base_rates import FLOAT_CEILING, MIN_REVENUE, BaseRateTable, load_base_rates, market_multiple
from demo_data import demo_financial_history, demo_market_snapshot
from erp import ErpEstimate
from financial_models import (
    DEFAULT_DEBT_WEIGHT,
    DEFAULT_EQUITY_RISK_PREMIUM,
    DEFAULT_TAX_RATE,
    calculate_wacc,
    market_debt_weight,
    pre_tax_cost_of_debt,
)
from models import FinancialHistory, MarketSnapshot
from monte_carlo import DiscountRateSpec, MonteCarloSimulator, UncertaintySpec, margin_uncertainty
from schemas import (
    AppliedAssumptions,
    CompanyDefaults,
    CompanyMetrics,
    DemoModeFlags,
    EquityRiskPremium,
    FanChartPoint,
    HistoricalFinancials,
    MarketExpectations,
    MarketSignals,
    MonteCarloSummary,
    PipelineBreakdown,
    RegimeReading,
    Sensitivities,
    SensitivityPoint,
    TrajectoryPoint,
    ValuationCrossCheck,
    ValuationRequest,
    ValuationResponse,
    WACCBreakdown,
)
from sentiment import REGIME_SERIES, RegimeValue, regime_reading
from valuation_engine import (
    DEFAULT_EV_REVENUE_EXIT_MULTIPLE,
    CompanyInputs,
    FCFProfile,
    compute_adaptive_projection_years,
    compute_fcf_profile,
    compute_growth_anchor,
    compute_growth_volatility,
    compute_historical_revenue_cagr,
    compute_margin_volatility,
    compute_sensitivities,
    default_target_margin,
    exit_multiple_value_per_share,
    run_dcf,
    solve_implied_near_term_growth,
    solve_implied_target_margin,
    value_per_share,
    yoy_growth_rates,
)

# Measured betas drift toward the market's 1.0 over time, and the ones far
# from it are partly measurement noise, so the discount rate uses Blume's
# adjusted beta, 0.67 x measured + 0.33 (the weights Bloomberg and
# Value Line publish). The measured value is kept for display.
BETA_SHRINK = 0.67
# Betas outside this band (thin trading, negative betas) give discount
# rates no DCF should use.
BETA_BOUNDS = (0.3, 3.0)
# The Gordon terminal value needs WACC comfortably above terminal growth.
MIN_WACC_TERMINAL_SPREAD = 0.01
# Market share count vs. SEC share count outside this band suggests a
# split since the latest filing.
SHARE_MISMATCH_BAND = (0.6, 1.67)
# What the price implies is solved on a forecast at least this long.
IMPLIED_WINDOW_YEARS = 10


@dataclass(frozen=True)
class ModelDefaults:
    """What the model assumes for a company when the user sets nothing,
    and the Monte Carlo spreads. Shared by the app and the backtest
    (evaluation/backtest.py), so the backtest scores exactly what the app
    shows."""

    growth_anchor: float
    """The company's recency-weighted recent growth (`compute_growth_anchor`)."""
    near_term_growth: float
    """Next year's growth: the median for companies of the same size and
    recent growth (`BaseRateTable.expected_growth`)."""
    target_margin: float
    target_margin_source: str
    """"current" (today's FCF margin, held) or "base_rate" (the company
    isn't FCF-positive)."""
    projection_years: int
    """From the recent growth (`compute_adaptive_projection_years`); basing
    it on `near_term_growth` instead made no difference in the backtest."""
    growth_sd: float
    margin_sd: float
    """Around `target_margin`; `margin_uncertainty` widens it for a
    user-set target."""
    growth_without_market: float = 0.0
    """The base-rate growth from size and recent growth alone."""
    growth_with_market: float | None = None
    """The base-rate growth also conditioned on the market multiple (None
    without a believable public float)."""
    market_applied: bool = False
    float_ignored: bool = False
    """A public float was reported but isn't believable
    (`base_rates.believable_float`: most likely a scaling mistake), so the
    market multiple isn't used."""


def model_defaults(
    revenue: list[float],
    profile: FCFProfile,
    table: BaseRateTable,
    public_float: float | None = None,
    sentiment_mode: str = "apply",
) -> ModelDefaults:
    """`public_float`: from the latest 10-K. With `sentiment_mode`
    "apply", the market multiple it implies sets the near-term growth. A
    float more than MAX_FLOAT_TO_REVENUE times the largest revenue in
    `revenue` (or above FLOAT_CEILING) is taken as a scaling mistake and
    not used."""
    anchor = compute_growth_anchor(revenue)
    size = revenue[-1]
    multiple = market_multiple(public_float, size, max(revenue))
    without_market = table.expected_growth(anchor, size)
    with_market = (
        table.expected_growth(anchor, size, multiple)
        if multiple is not None and table.growth_market is not None
        else None
    )
    applied = sentiment_mode == "apply" and with_market is not None
    growth = with_market if applied and with_market is not None else without_market
    current = profile.current_margin
    reference_margin = current if current is not None else 0.0  # no cash-flow history: treat as breakeven
    target, source = default_target_margin(current, table.expected_margin(reference_margin, size))
    return ModelDefaults(
        growth_anchor=anchor,
        near_term_growth=growth,
        target_margin=target,
        target_margin_source=source,
        projection_years=compute_adaptive_projection_years(anchor),
        growth_sd=table.growth_sd(anchor, compute_growth_volatility(revenue), size),
        margin_sd=table.margin_sd(reference_margin, compute_margin_volatility(profile.margins), size),
        growth_without_market=without_market,
        growth_with_market=with_market,
        market_applied=applied,
        float_ignored=public_float is not None and public_float > 0 and size > 0 and multiple is None,
    )


def ignored_float_note(public_float: float, as_of: str | None, largest_revenue: float) -> str:
    """The data note for a public float `model_defaults` didn't believe.
    Among companies with at least MIN_REVENUE of revenue, such a float is a
    scaling mistake; a company with less can have a real one."""
    dated = f" as of {as_of}" if as_of else ""
    if public_float > FLOAT_CEILING:
        why = f"more than ${FLOAT_CEILING / 1e12:,.0f} trillion"
    else:
        why = f"{public_float / largest_revenue:,.0f} times the company's largest annual revenue"
    if public_float <= FLOAT_CEILING and largest_revenue < MIN_REVENUE:
        cause = (
            "With so little revenue the float may be real, but a multiple that high can't be told apart from a "
            "scaling mistake in the filing (a value reported a thousand or a million times too large)"
        )
    else:
        cause = (
            "That is most likely a scaling mistake in the filing (a value reported a thousand or a million times "
            "too large)"
        )
    return (
        f"The latest 10-K reports a public float of {_usd(public_float)}{dated}, {why}. {cause}, so the market "
        "multiple isn't used: default near-term growth comes from size and recent growth only."
    )


def _usd(value: float) -> str:
    if value >= 1e12:
        return f"${value / 1e12:,.2f} trillion"
    if value >= 1e9:
        return f"${value / 1e9:,.2f} billion"
    return f"${value / 1e6:,.0f} million"


def market_signals(
    financials: FinancialHistory,
    defaults: ModelDefaults,
    mode: str,
    regime: Sequence[RegimeValue],
    erp: ErpEstimate | None = None,
) -> MarketSignals:
    readings = []
    for value in regime:
        spec = next((s for s in REGIME_SERIES if s[0] == value.series), None)
        if spec is None:
            continue
        pct, reading = regime_reading(value.series, value.value, value.history)
        readings.append(
            RegimeReading(
                series=value.series,
                label=spec[1],
                unit=spec[2],
                value=value.value,
                as_of=value.as_of,
                percentile=None if pct is None else round(pct, 3),
                reading=reading,
            )
        )
    revenue = financials.revenue[-1]
    has_float = financials.public_float is not None and financials.public_float > 0
    return MarketSignals(
        mode="inform" if mode == "inform" else "apply",
        public_float=financials.public_float if has_float else None,
        public_float_as_of=financials.public_float_as_of if has_float else None,
        float_to_revenue=round(financials.public_float / revenue, 3) if has_float and financials.public_float else None,
        growth_without_market=defaults.growth_without_market,
        growth_with_market=defaults.growth_with_market,
        applied=defaults.market_applied,
        float_ignored=defaults.float_ignored,
        equity_risk_premium=EquityRiskPremium(
            constant=DEFAULT_EQUITY_RISK_PREMIUM,
            published=erp.published if erp else None,
            published_as_of=erp.published_as_of if erp else None,
            nowcast=erp.value if erp else None,
            as_of=erp.as_of if erp else None,
            applied=erp is not None and mode != "inform",
        ),
        regime=readings,
    )


class ValuationInputError(ValueError):
    """The inputs can't produce a meaningful valuation (HTTP 422)."""


@dataclass(frozen=True)
class ResolvedShares:
    shares: float
    source: str
    as_of: str | None


def reconcile_sources(financials: FinancialHistory, market: MarketSnapshot) -> tuple[FinancialHistory, MarketSnapshot]:
    """If exactly one source fell back to demo data, switches both to the
    matched demo company. Mixing one company's real filings with another
    (fictional) company's price and share count produces nonsense — this
    is how an earlier version valued MSFT at $18,000 a share. The reason
    that triggered the switch is carried over to both flags."""
    if financials.is_demo_data == market.is_demo_data:
        return financials, market
    reason = financials.demo_reason if financials.is_demo_data else market.demo_reason
    return (
        demo_financial_history(reason=reason or "fetch_failed"),
        demo_market_snapshot(reason=reason or "no_api_key"),
    )


def resolve_shares(financials: FinancialHistory, market: MarketSnapshot, warnings: list[str]) -> ResolvedShares:
    """Diluted shares from the latest filing, unless the market's current
    count disagrees by more than a split-sized factor."""
    sec = financials.diluted_shares
    sec_source = financials.shares_source or "sec_diluted"
    mkt = market.shares_outstanding if market.shares_outstanding and market.shares_outstanding > 0 else None

    if sec and mkt and not market.is_demo_data:
        ratio = mkt / sec
        if not (SHARE_MISMATCH_BAND[0] <= ratio <= SHARE_MISMATCH_BAND[1]):
            warnings.append(
                f"The market's share count ({mkt:,.0f}) differs from the latest filing's ({sec:,.0f}) by "
                f"{ratio:.2f}x — likely a stock split since that filing; the market's count is used."
            )
            return ResolvedShares(mkt, "market_data", market.price_as_of_date)
    if sec:
        return ResolvedShares(sec, sec_source, financials.shares_as_of)
    if mkt:
        warnings.append("No diluted share count in SEC filings; the market data's basic share count is used.")
        return ResolvedShares(mkt, "market_data", market.price_as_of_date)
    raise ValuationInputError("No share count is available for this company.")


def _finite(value: float, fallback: float = 0.0) -> float:
    value = float(value)
    return value if math.isfinite(value) else fallback


def adjusted_beta(measured: float) -> float:
    """Blume's adjustment: two-thirds of the measured beta, one third of the
    market's 1.0. A beta of 1.0 is unchanged."""
    return BETA_SHRINK * measured + (1.0 - BETA_SHRINK)


def _signed_billions(value: float) -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value) / 1e9:,.1f}B"


def _average_growth(final_revenue: float, base_revenue: float, years: int) -> float:
    """Average annual growth from `base_revenue` to `final_revenue` over `years`."""
    if base_revenue <= 0 or final_revenue <= 0 or years <= 0:
        return 0.0
    return float((final_revenue / base_revenue) ** (1.0 / years) - 1.0)


def _sensitivity_grid(
    company: CompanyInputs,
    near_term_growth: float,
    target_margin: float,
    center_wacc: float,
    center_terminal: float,
    years: int,
) -> list[SensitivityPoint]:
    """Value per share over WACC ± 2 points x terminal growth ± 1 point,
    every cell from one vectorized DCF run. Cells where WACC isn't at least
    MIN_WACC_TERMINAL_SPREAD above terminal growth are omitted."""
    waccs = center_wacc + np.linspace(-0.02, 0.02, 5)
    terminals = center_terminal + np.linspace(-0.01, 0.01, 5)
    w, g = (a.ravel() for a in np.meshgrid(waccs, terminals))
    keep = (w - g >= MIN_WACC_TERMINAL_SPREAD) & (w > 0.0)
    w, g = w[keep], g[keep]
    if w.size == 0:
        return []
    values = run_dcf(company, near_term_growth, target_margin, g, w, years).value_per_share
    return [
        SensitivityPoint(wacc=float(wi), terminal_growth=float(gi), value_per_share=max(float(v), 0.0))
        for wi, gi, v in zip(w, g, values, strict=True)
        if math.isfinite(v)
    ]


def build_valuation(
    ticker: str,
    financials: FinancialHistory,
    market: MarketSnapshot,
    risk_free_rate: float,
    risk_free_rate_is_demo: bool,
    request: ValuationRequest,
    regime: Sequence[RegimeValue] = (),
    erp: ErpEstimate | None = None,
) -> ValuationResponse:
    """Runs the full valuation. Raises `ValuationInputError` when the data
    can't support one. `regime`: the latest market-regime readings, shown
    for context. `erp`: the market's implied equity risk premium, used in
    "apply" mode (the constant otherwise, or without one)."""
    financials, market = reconcile_sources(financials, market)
    warnings = list(financials.warnings)
    if market.stale_reason and not market.is_demo_data:
        dated = f"from {market.price_as_of_date}" if market.price_as_of_date else "the last stored value"
        warnings.append(f"Market data couldn't be refreshed ({market.stale_reason}); the price is {dated}.")

    if not financials.revenue or financials.revenue[-1] <= 0:
        raise ValuationInputError("No usable revenue data is available for this company.")
    if not market.price or market.price <= 0:
        raise ValuationInputError("No usable market price is available for this ticker.")

    shares = resolve_shares(financials, market, warnings)
    balance = financials.balance_sheet
    cash = balance.cash_and_investments if balance else 0.0
    debt = balance.total_debt if balance else 0.0
    minority = balance.minority_interest if balance else 0.0

    # --- Company-specific defaults -----------------------------------------
    revenue = financials.revenue
    profile = compute_fcf_profile(financials, treat_sbc_as_expense=request.treat_sbc_as_expense)
    defaults = model_defaults(
        revenue, profile, load_base_rates().latest(), financials.public_float, request.sentiment_mode
    )
    growth_anchor = defaults.growth_anchor

    near_term_growth = request.near_term_growth if request.near_term_growth is not None else defaults.near_term_growth
    target_margin = request.target_fcf_margin if request.target_fcf_margin is not None else defaults.target_margin
    years = request.projection_years or defaults.projection_years
    terminal_growth = request.terminal_growth

    if request.target_fcf_margin is None and defaults.target_margin_source == "base_rate":
        warnings.append(
            "This company isn't FCF-positive, so the target FCF margin defaults to "
            f"{defaults.target_margin:.1%}: the median five years later for companies of its size and margin. "
            "Set it explicitly to reflect your view."
        )
    if defaults.float_ignored and financials.public_float is not None:
        warnings.append(ignored_float_note(financials.public_float, financials.public_float_as_of, max(revenue)))
    if profile.basis == "nopat_proxy":
        warnings.append("Cash flows aren't reported; free cash flow is approximated by after-tax operating income.")

    if profile.current_margin is not None:
        starting_margin = profile.current_margin
    else:
        starting_margin = target_margin
        warnings.append("No usable cash-flow history: the margin path starts at the target margin.")

    # --- Discount rate -----------------------------------------------------
    adjusted = adjusted_beta(market.beta)
    beta = float(np.clip(adjusted, *BETA_BOUNDS))
    if market.beta_is_default and not market.is_demo_data:
        warnings.append(
            "No beta could be measured for this company (it needs three years of monthly prices, and the "
            "market-data provider may not supply them), so 1.0, the market average, is used for the discount rate."
        )
    if beta != adjusted:
        warnings.append(
            f"The adjusted beta {adjusted:.2f} (measured {market.beta:.2f}) is outside "
            f"[{BETA_BOUNDS[0]}, {BETA_BOUNDS[1]}]; {beta:.2f} is used for the discount rate."
        )
    equity_market_value = market.price * shares.shares
    debt_weight = market_debt_weight(equity_market_value, debt) if balance else DEFAULT_DEBT_WEIGHT
    cost_of_debt = pre_tax_cost_of_debt(risk_free_rate)
    erp_applied = erp is not None and request.sentiment_mode != "inform"
    equity_risk_premium = erp.value if erp is not None and erp_applied else DEFAULT_EQUITY_RISK_PREMIUM
    wacc = calculate_wacc(
        risk_free_rate,
        beta,
        equity_risk_premium,
        debt_weight=debt_weight,
        cost_of_debt=cost_of_debt,
        tax_rate=DEFAULT_TAX_RATE,
    )
    if wacc.wacc - terminal_growth < MIN_WACC_TERMINAL_SPREAD:
        raise ValuationInputError(
            f"Terminal growth ({terminal_growth:.2%}) must be at least {MIN_WACC_TERMINAL_SPREAD:.0%} below "
            f"WACC ({wacc.wacc:.2%})."
        )

    # --- Base case -----------------------------------------------------------
    company = CompanyInputs(
        base_revenue=revenue[-1],
        starting_margin=starting_margin,
        net_cash=cash - debt - minority,
        shares=shares.shares,
        reinvestment=profile.reinvestment,
        reinvestment_growth=profile.reinvestment_growth,
    )
    base = run_dcf(company, near_term_growth, target_margin, terminal_growth, wacc.wacc, years)
    equity_value = float(base.equity_value[0])
    # A share can't be worth less than nothing: every value per share shown is floored at 0.
    base_value = max(float(base.value_per_share[0]), 0.0)
    if equity_value < 0:
        warnings.append(
            f"At these assumptions the company's projected free cash flows, net of its debt, are worth less than "
            f"nothing ({_signed_billions(equity_value)}). A share can't be worth less than zero, so $0 is shown. "
            "What the market is pricing in shows the growth or margin the price needs."
        )
    exit_value = max(
        float(exit_multiple_value_per_share(company, base, wacc.wacc, years, DEFAULT_EV_REVENUE_EXIT_MULTIPLE)[0]),
        0.0,
    )
    enterprise_value = float(base.enterprise_value[0])
    pv_terminal = float(base.pv_terminal[0])

    # --- Monte Carlo -------------------------------------------------------
    uncertainty = UncertaintySpec(
        growth_sd=defaults.growth_sd,
        margin_sd=margin_uncertainty(defaults.target_margin, target_margin, defaults.margin_sd),
    )
    simulator = MonteCarloSimulator(
        company,
        DiscountRateSpec(
            risk_free_rate=risk_free_rate,
            equity_risk_premium=equity_risk_premium,
            debt_weight=debt_weight,
            cost_of_debt=cost_of_debt,
            tax_rate=DEFAULT_TAX_RATE,
        ),
        beta=beta,
        years=years,
    )
    mc = simulator.run(request.n_trials, near_term_growth, target_margin, terminal_growth, uncertainty)

    # --- Reverse DCF and local sensitivities -------------------------------
    window = max(years, IMPLIED_WINDOW_YEARS)
    implied_growth = solve_implied_near_term_growth(
        company, market.price, target_margin, terminal_growth, wacc.wacc, window
    )
    implied_margin = solve_implied_target_margin(
        company, market.price, near_term_growth, terminal_growth, wacc.wacc, window
    )
    implied_revenue_growth = (
        _average_growth(
            float(run_dcf(company, implied_growth, target_margin, terminal_growth, wacc.wacc, window).revenue[0, -1]),
            revenue[-1],
            window,
        )
        if implied_growth is not None
        else None
    )
    model_revenue_growth = _average_growth(
        float(base.revenue[0, -1]) * (1.0 + terminal_growth) ** (window - years), revenue[-1], window
    )
    sens = compute_sensitivities(company, near_term_growth, target_margin, terminal_growth, wacc.wacc, years)
    # d(WACC)/d(ERP) = beta x the equity weight; WACC moves are central-differenced like the sliders.
    wacc_step = 0.0025
    wacc_slope = (
        value_per_share(company, near_term_growth, target_margin, terminal_growth, wacc.wacc + wacc_step, years)
        - value_per_share(company, near_term_growth, target_margin, terminal_growth, wacc.wacc - wacc_step, years)
    ) / (2 * wacc_step)

    # --- Presentation ------------------------------------------------------
    market_ev = equity_market_value + debt + minority - cash
    growth_rates = yoy_growth_rates(revenue)
    recent_growth = growth_rates[-1] if growth_rates else None
    rule_of_40 = (
        (recent_growth + profile.current_margin) * 100
        if recent_growth is not None and profile.current_margin is not None
        else None
    )
    base_year = financials.fiscal_years[-1]

    trajectory = [
        TrajectoryPoint(year_label=str(fy), revenue=rev, free_cash_flow=fcf, is_projected=False)
        for fy, rev, fcf in zip(financials.fiscal_years, revenue, profile.fcf, strict=True)
    ]
    trajectory += [
        TrajectoryPoint(
            year_label=f"{base_year + t + 1}E",
            revenue=float(base.revenue[0, t]),
            free_cash_flow=float(base.fcf[0, t]),
            is_projected=True,
        )
        for t in range(years)
    ]

    return ValuationResponse(
        ticker=ticker,
        company_name=financials.company_name,
        company_current_price=market.price,
        price_as_of_date=market.price_as_of_date,
        demo_mode=DemoModeFlags(
            financials=financials.is_demo_data,
            market_data=market.is_demo_data,
            risk_free_rate=risk_free_rate_is_demo,
            market_data_reason=market.demo_reason,
            financials_reason=financials.demo_reason,
        ),
        assumptions=AppliedAssumptions(
            near_term_growth=near_term_growth,
            near_term_growth_source="user" if request.near_term_growth is not None else "base_rate",
            target_fcf_margin=target_margin,
            target_fcf_margin_source="user" if request.target_fcf_margin is not None else defaults.target_margin_source,
            terminal_growth=terminal_growth,
            projection_years=years,
            projection_years_source="user" if request.projection_years else "adaptive",
            treat_sbc_as_expense=request.treat_sbc_as_expense,
            n_trials=request.n_trials,
        ),
        company_defaults=CompanyDefaults(
            near_term_growth=defaults.near_term_growth,
            target_fcf_margin=defaults.target_margin,
            target_fcf_margin_source=defaults.target_margin_source,
            projection_years=defaults.projection_years,
        ),
        wacc=WACCBreakdown(
            wacc=wacc.wacc,
            cost_of_equity=wacc.cost_of_equity,
            cost_of_debt_pre_tax=cost_of_debt,
            cost_of_debt_after_tax=wacc.cost_of_debt_after_tax,
            risk_free_rate=wacc.risk_free_rate,
            beta=beta,
            reported_beta=market.beta,
            equity_risk_premium=wacc.equity_risk_premium,
            debt_weight=wacc.debt_weight,
            equity_weight=wacc.equity_weight,
        ),
        metrics=CompanyMetrics(
            recent_revenue_growth=recent_growth,
            historical_revenue_cagr=compute_historical_revenue_cagr(revenue),
            growth_anchor=growth_anchor,
            growth_volatility=compute_growth_volatility(revenue),
            current_fcf_margin=profile.current_margin,
            fcf_basis=profile.basis,
            rule_of_40=rule_of_40,
        ),
        base_case_value_per_share=base_value,
        implied_margin_of_safety=(base_value - market.price) / market.price,
        fan_chart=[
            FanChartPoint(percentile=k, value_per_share=max(_finite(v, base_value), 0.0))
            for k, v in mc.percentiles.items()
        ],
        monte_carlo=MonteCarloSummary(
            n_trials=request.n_trials,
            n_valid=mc.n_valid,
            growth_sd=uncertainty.growth_sd,
            margin_sd=uncertainty.margin_sd,
            beta_sd=uncertainty.beta_sd,
            terminal_growth_sd=uncertainty.terminal_growth_sd,
        ),
        pipeline=PipelineBreakdown(
            base_revenue=revenue[-1],
            base_fiscal_year=base_year,
            final_year_revenue=float(base.revenue[0, -1]),
            starting_fcf_margin=starting_margin,
            final_year_fcf=float(base.fcf[0, -1]),
            projection_years=years,
            pv_fcf=float(base.pv_fcf[0]),
            terminal_fcf_margin=float(base.terminal_margin[0]),
            reinvestment=company.reinvestment,
            reinvestment_growth=company.reinvestment_growth,
            terminal_value=float(base.terminal_value[0]),
            pv_terminal=pv_terminal,
            terminal_value_share=_finite(pv_terminal / enterprise_value) if enterprise_value else 0.0,
            enterprise_value=enterprise_value,
            cash_and_investments=cash,
            total_debt=debt,
            minority_interest=minority,
            balance_sheet_as_of=balance.as_of if balance else None,
            equity_value=equity_value,
            diluted_shares=shares.shares,
            shares_source=shares.source,
            shares_as_of=shares.as_of,
        ),
        cross_check=ValuationCrossCheck(
            gordon_growth_value_per_share=base_value,
            exit_multiple_value_per_share=exit_value,
            exit_multiple_assumed=DEFAULT_EV_REVENUE_EXIT_MULTIPLE,
            current_market_enterprise_value=market_ev,
            current_market_ev_revenue_multiple=market_ev / revenue[-1],
        ),
        market_expectations=MarketExpectations(
            window_years=window,
            implied_near_term_growth=implied_growth,
            implied_revenue_growth=implied_revenue_growth,
            model_revenue_growth=model_revenue_growth,
            implied_target_margin=implied_margin,
        ),
        historical_financials=HistoricalFinancials(
            fiscal_years=financials.fiscal_years,
            period_ends=financials.period_ends,
            revenue=revenue,
            operating_income=financials.operating_income,
            free_cash_flow=profile.fcf,
            fcf_margin=profile.margins,
            historical_revenue_cagr=compute_historical_revenue_cagr(revenue),
        ),
        trajectory=trajectory,
        sensitivity_grid=_sensitivity_grid(company, near_term_growth, target_margin, wacc.wacc, terminal_growth, years),
        sensitivities=Sensitivities(
            near_term_growth=sens.near_term_growth,
            target_fcf_margin=sens.target_margin,
            terminal_growth=sens.terminal_growth,
            equity_risk_premium=wacc_slope * beta * wacc.equity_weight,
        ),
        market_signals=market_signals(financials, defaults, request.sentiment_mode, regime, erp),
        data_warnings=warnings,
    )
