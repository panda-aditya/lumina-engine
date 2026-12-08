"""
The DCF engine: checked against an independent loop implementation, plus
one regression test per audit finding it addresses (C3-C6, C10, M1, M2).
"""

from __future__ import annotations

import numpy as np
import pytest

from sec_parser import BalanceSheet, FinancialHistory
from valuation_engine import (
    CompanyInputs,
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
    terminal_release,
    value_per_share,
)

COMPANY = CompanyInputs(base_revenue=1_000.0, starting_margin=0.10, net_cash=200.0, shares=100.0)


def reference_dcf(company, g0, m_target, g_term, wacc, years):
    """Plain-loop DCF written independently of run_dcf."""
    revenue, pv = company.base_revenue, 0.0
    fcf = 0.0
    for t in range(1, years + 1):
        growth = g0 + (g_term - g0) * ((t - 1) / (years - 1) if years > 1 else 0.0)
        revenue *= 1 + growth
        margin = company.starting_margin + (m_target - company.starting_margin) * t / years
        fcf = revenue * margin
        pv += fcf / (1 + wacc) ** (t - 0.5)
    terminal = fcf * (1 + g_term) / (wacc - g_term)
    ev = pv + terminal / (1 + wacc) ** years
    return (ev + company.net_cash) / company.shares


@pytest.mark.parametrize(
    "g0,margin,g_term,wacc,years",
    [
        (0.20, 0.25, 0.025, 0.09, 5),
        (0.05, 0.10, 0.02, 0.08, 7),
        (-0.10, 0.05, 0.0, 0.10, 10),
        (0.6, 0.3, 0.03, 0.12, 3),
    ],
)
def test_run_dcf_matches_reference_loop(g0, margin, g_term, wacc, years) -> None:
    expected = reference_dcf(COMPANY, g0, margin, g_term, wacc, years)
    assert value_per_share(COMPANY, g0, margin, g_term, wacc, years) == pytest.approx(expected, rel=1e-12)


def test_vectorized_scenarios_match_scalar_runs() -> None:
    g = np.array([0.0, 0.1, 0.3])
    m = np.array([0.05, 0.2, 0.35])
    w = np.array([0.08, 0.09, 0.11])
    vector = run_dcf(COMPANY, g, m, 0.025, w, 6).value_per_share
    scalar = [value_per_share(COMPANY, gi, mi, 0.025, wi, 6) for gi, mi, wi in zip(g, m, w, strict=True)]
    assert vector == pytest.approx(scalar, rel=1e-12)


def test_c10_revenue_is_modelled_annually_and_fades_to_terminal_growth() -> None:
    out = run_dcf(COMPANY, 0.30, 0.2, 0.03, 0.09, 5)
    assert out.revenue[0, 0] == pytest.approx(1_300.0)
    assert out.growth[0, 0] == pytest.approx(0.30)
    assert out.growth[0, -1] == pytest.approx(0.03)
    assert out.margins[0, -1] == pytest.approx(0.2)


def test_c3_equity_bridge_adds_net_cash_per_share() -> None:
    no_cash = CompanyInputs(1_000.0, 0.10, 0.0, 100.0)
    levered = CompanyInputs(1_000.0, 0.10, -500.0, 100.0)
    args = (0.1, 0.2, 0.025, 0.09, 5)
    base = value_per_share(no_cash, *args)
    assert value_per_share(COMPANY, *args) - base == pytest.approx(2.0)
    assert value_per_share(levered, *args) - base == pytest.approx(-5.0)
    out = run_dcf(COMPANY, *args)
    assert out.equity_value[0] == pytest.approx(out.enterprise_value[0] + 200.0)


def test_c4_target_margin_below_current_margin_lowers_value() -> None:
    high_margin_company = CompanyInputs(1_000.0, 0.45, 0.0, 100.0)
    values = [value_per_share(high_margin_company, 0.1, m, 0.025, 0.09, 5) for m in (-0.1, 0.1, 0.25, 0.45)]
    assert values == sorted(values)
    assert len(set(np.round(values, 6))) == 4


def test_c5_more_growth_is_worth_more_even_for_a_shrinking_company() -> None:
    shrinking = [1_000.0, 900.0, 820.0, 750.0]
    anchor = compute_growth_anchor(shrinking)
    assert anchor < 0
    values = [value_per_share(COMPANY, g, 0.1, 0.0, 0.09, 5) for g in (anchor - 0.05, anchor, anchor + 0.05)]
    assert values == sorted(values)


def test_terminal_value_undefined_when_wacc_not_above_terminal_growth() -> None:
    out = run_dcf(COMPANY, 0.1, 0.2, np.array([0.02, 0.09, 0.10]), 0.09, 5)
    assert np.isfinite(out.value_per_share[0])
    assert np.isnan(out.value_per_share[1:]).all()


def test_exit_multiple_cross_check() -> None:
    out = run_dcf(COMPANY, 0.1, 0.2, 0.025, 0.09, 5)
    value = exit_multiple_value_per_share(COMPANY, out, 0.09, 5, 6.0)[0]
    expected = (out.pv_fcf[0] + out.revenue[0, -1] * 6.0 / 1.09**5 + 200.0) / 100.0
    assert value == pytest.approx(expected)


# --- Reverse DCF (C6) ------------------------------------------------------


@pytest.mark.parametrize("price", [8.0, 20.0, 60.0])
def test_c6_implied_near_term_growth_reproduces_the_price(price: float) -> None:
    implied = solve_implied_near_term_growth(COMPANY, price, 0.2, 0.025, 0.09, 7)
    assert implied is not None
    assert value_per_share(COMPANY, implied, 0.2, 0.025, 0.09, 7) == pytest.approx(price, rel=1e-5)


def test_c6_implied_growth_equals_assumed_growth_when_price_equals_value() -> None:
    price = value_per_share(COMPANY, 0.18, 0.2, 0.025, 0.09, 7)
    assert solve_implied_near_term_growth(COMPANY, price, 0.2, 0.025, 0.09, 7) == pytest.approx(0.18, abs=1e-5)


def test_implied_growth_none_when_unreachable() -> None:
    assert solve_implied_near_term_growth(COMPANY, 1e9, 0.2, 0.025, 0.09, 7) is None
    assert solve_implied_near_term_growth(COMPANY, 0.0, 0.2, 0.025, 0.09, 7) is None


def test_implied_target_margin_reproduces_the_price() -> None:
    implied = solve_implied_target_margin(COMPANY, 30.0, 0.1, 0.025, 0.09, 5)
    assert implied is not None
    assert value_per_share(COMPANY, 0.1, implied, 0.025, 0.09, 5) == pytest.approx(30.0, rel=1e-9)
    assert solve_implied_target_margin(COMPANY, 1e9, 0.1, 0.025, 0.09, 5) is None


def test_sensitivities_match_finite_differences() -> None:
    args = dict(near_term_growth=0.15, target_margin=0.2, terminal_growth=0.025)
    sens = compute_sensitivities(COMPANY, wacc=0.09, years=7, **args)
    base = value_per_share(COMPANY, wacc=0.09, years=7, **args)
    bumped = value_per_share(COMPANY, 0.15, 0.21, 0.025, 0.09, 7)
    assert sens.target_margin * 0.01 == pytest.approx(bumped - base, rel=1e-9)  # exactly linear in margin
    bumped = value_per_share(COMPANY, 0.151, 0.2, 0.025, 0.09, 7)
    assert sens.near_term_growth * 0.001 == pytest.approx(bumped - base, rel=1e-2)
    assert sens.terminal_growth > 0


# --- Company-specific anchors (M1, M2) ---------------------------------------


def test_m2_growth_anchor_weights_recent_years() -> None:
    decelerating = [100.0, 170.0, 255.0, 344.0, 430.0]  # 70%, 50%, 35%, 25%
    anchor = compute_growth_anchor(decelerating)
    assert compute_historical_revenue_cagr(decelerating) > 0.40
    assert 0.25 < anchor < 0.37


def test_growth_anchor_bounds_and_defaults() -> None:
    assert compute_growth_anchor([100.0]) == pytest.approx(0.10)
    assert compute_growth_anchor([1.0, 10.0, 100.0]) == pytest.approx(0.80)


def test_volatility_floors_and_defaults() -> None:
    assert compute_growth_volatility([100.0, 110.0]) == 0.08
    assert compute_growth_volatility([100.0, 110.0, 121.0, 133.1]) == 0.03
    assert compute_margin_volatility([0.1, None]) == 0.03
    assert compute_margin_volatility([0.0, 0.5, 0.0, 0.5]) == 0.08


def _history(**overrides) -> FinancialHistory:
    fields = dict(
        fiscal_years=[2022, 2023, 2024],
        revenue=[100.0, 120.0, 150.0],
        is_demo_data=False,
        operating_income=[10.0, 12.0, 15.0],
        operating_cash_flow=[20.0, 24.0, 30.0],
        capex=[5.0, 6.0, 7.5],
        stock_based_comp=[3.0, 3.6, 4.5],
        balance_sheet=BalanceSheet("2024-12-31", 50.0, 10.0),
        diluted_shares=10.0,
    )
    fields.update(overrides)
    return FinancialHistory(**fields)


def test_m1_fcf_is_cash_flow_minus_capex_minus_sbc() -> None:
    profile = compute_fcf_profile(_history())
    assert profile.basis == "cfo_capex_sbc"
    assert profile.fcf == pytest.approx([12.0, 14.4, 18.0])
    assert profile.current_margin == pytest.approx(0.12)
    without_sbc = compute_fcf_profile(_history(), treat_sbc_as_expense=False)
    assert without_sbc.basis == "cfo_capex"
    assert without_sbc.current_margin == pytest.approx(0.15)


def test_fcf_falls_back_to_after_tax_operating_income() -> None:
    profile = compute_fcf_profile(_history(operating_cash_flow=[], capex=[]))
    assert profile.basis == "nopat_proxy"
    assert profile.fcf[-1] == pytest.approx(15.0 * 0.79)


def test_fcf_unavailable_when_nothing_is_reported() -> None:
    profile = compute_fcf_profile(_history(operating_cash_flow=[], capex=[], operating_income=[]))
    assert profile.basis == "unavailable"
    assert profile.current_margin is None


def _reinvesting(**overrides) -> FinancialHistory:
    """A 20% operating margin (15.8% after tax), of which a 6% FCF margin
    reaches shareholders: 9.8% of revenue goes back into growth."""
    revenue = [80.0, 100.0, 120.0, 150.0]
    fields = dict(
        fiscal_years=[2021, 2022, 2023, 2024],
        revenue=revenue,
        operating_income=[0.20 * r for r in revenue],
        operating_cash_flow=[0.10 * r for r in revenue],
        capex=[0.03 * r for r in revenue],
        stock_based_comp=[0.01 * r for r in revenue],
    )
    fields.update(overrides)
    return _history(**fields)


def test_reinvestment_is_operating_profit_the_cash_flow_doesnt_show() -> None:
    profile = compute_fcf_profile(_reinvesting())
    assert profile.current_margin == pytest.approx(0.06)
    assert profile.nopat_margin == pytest.approx(0.20 * 0.79)
    assert profile.reinvestment == pytest.approx(0.158 - 0.06)
    assert profile.reinvestment_growth == pytest.approx((150 / 80) ** (1 / 3) - 1)
    # Without deducting stock pay, neither margin deducts it: the reinvestment is the same.
    gross = compute_fcf_profile(_reinvesting(), treat_sbc_as_expense=False)
    assert (gross.current_margin, gross.nopat_margin) == pytest.approx((0.07, 0.168))
    assert gross.reinvestment == pytest.approx(profile.reinvestment)


@pytest.mark.parametrize(
    "overrides",
    [
        {"operating_income": [-5.0, -5.0, -5.0, -5.0]},  # not profitable
        {"revenue": [150.0, 120.0, 100.0, 80.0]},  # shrinking
        {"capex": [0.0, 0.0, 0.0, 0.0], "operating_cash_flow": [0.25 * r for r in (80.0, 100.0, 120.0, 150.0)]},
        {"operating_income": [None, 20.0, 24.0, 30.0], "fiscal_years": [2021, 2022, 2023, 2024]},
    ],
)
def test_no_reinvestment_is_measured_without_profit_growth_or_spending(overrides) -> None:
    profile = compute_fcf_profile(_reinvesting(**overrides))
    if overrides.get("operating_income", [0])[0] is None:
        # Operating income is missing only before the window: it is still measured.
        assert profile.reinvestment > 0
    else:
        assert (profile.reinvestment, profile.reinvestment_growth) == (0.0, 0.0)


def test_terminal_release_scales_todays_reinvestment_with_growth() -> None:
    company = CompanyInputs(1_000.0, 0.06, 0.0, 100.0, reinvestment=0.10, reinvestment_growth=0.20)
    assert terminal_release(company, 0.025)[0] == pytest.approx(0.10 * (1 - 0.025 / 0.20))
    assert terminal_release(company, np.array([0.0, 0.20, 0.30])) == pytest.approx([0.10, 0.0, 0.0])
    assert terminal_release(COMPANY, 0.025)[0] == 0.0  # nothing measured, nothing released


def test_terminal_cash_flow_is_nopat_less_the_reinvestment_terminal_growth_needs() -> None:
    """The value-driver formula: with the margin held at today's, the
    terminal cash flow is NOPAT x (1 - g / RONIC), where RONIC is the return
    on new capital the company has earned (NOPAT margin x revenue growth per
    unit of reinvestment)."""
    profile = compute_fcf_profile(_reinvesting())
    assert profile.current_margin is not None and profile.nopat_margin is not None
    company = CompanyInputs(150.0, profile.current_margin, 0.0, 10.0, profile.reinvestment, profile.reinvestment_growth)
    g, wacc, years = 0.025, 0.09, 5
    out = run_dcf(company, 0.10, profile.current_margin, g, wacc, years)
    ronic = profile.nopat_margin * profile.reinvestment_growth / profile.reinvestment
    assert out.terminal_margin[0] == pytest.approx(profile.nopat_margin * (1 - g / ronic))
    assert out.terminal_value[0] == pytest.approx(out.revenue[0, -1] * (1 + g) * out.terminal_margin[0] / (wacc - g))
    # The explicit years are unchanged: only the terminal value releases the spending.
    plain = run_dcf(CompanyInputs(150.0, profile.current_margin, 0.0, 10.0), 0.10, profile.current_margin, g, wacc, 5)
    assert out.fcf == pytest.approx(plain.fcf)
    assert out.terminal_value[0] > plain.terminal_value[0]


def test_default_target_margin_holds_current_or_uses_the_base_rate() -> None:
    assert default_target_margin(0.22, 0.01) == (0.22, "current")
    assert default_target_margin(-0.05, 0.01) == (0.01, "base_rate")
    assert default_target_margin(None, 0.01) == (0.01, "base_rate")


def test_adaptive_projection_years() -> None:
    assert compute_adaptive_projection_years(0.35) == 10
    assert compute_adaptive_projection_years(0.20) == 7
    assert compute_adaptive_projection_years(0.05) == 5
    assert compute_adaptive_projection_years(0.35, requested_years=4) == 4
