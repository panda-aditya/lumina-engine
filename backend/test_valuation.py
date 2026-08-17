"""
test_valuation.py

Unit tests verifying the mathematical accuracy of the core valuation
primitives: cohort decay, CAPM-derived WACC, and — critically — that the
vectorized Monte Carlo MRR projection (a closed-form optimization added for
real-time performance) produces the same numbers as the original,
easy-to-verify loop-based engine.
"""

import numpy as np
import pytest

from financial_models import calculate_cost_of_equity, calculate_wacc, calculate_wacc_vectorized
from monte_carlo import _vectorized_mrr_projection
from valuation_engine import (
    CohortDecayModel,
    DCFValuationModel,
    MRRProjectionEngine,
    SaaSMetrics,
    compute_adaptive_projection_months,
    compute_current_operating_margin,
    compute_effective_target_margin,
    compute_historical_revenue_cagr,
    solve_implied_terminal_growth,
)


def test_cohort_decay_curve_matches_closed_form():
    """CohortDecayModel.decay_curve should equal initial_mrr * r^t exactly, for every t."""
    initial_mrr = 100_000.0
    monthly_retention = 1.008  # slightly net-expansionary, e.g. ~110% annual NRR
    months = 24

    model = CohortDecayModel(monthly_retention)
    curve = model.decay_curve(initial_mrr, months)

    expected = np.array([initial_mrr * (monthly_retention**t) for t in range(months)])

    assert curve.shape == (months,)
    np.testing.assert_allclose(curve, expected, rtol=1e-10)
    # Sanity: with retention > 1, the curve should be strictly increasing.
    assert np.all(np.diff(curve) > 0)


def test_cohort_decay_with_churn_shrinks_over_time():
    """With retention < 1 (net churn exceeding expansion), MRR should strictly
    decrease and fall well below its initial value by month 36."""
    initial_mrr = 50_000.0
    monthly_retention = 0.97  # net-churning cohort

    model = CohortDecayModel(monthly_retention)
    curve = model.decay_curve(initial_mrr, months=36)

    assert curve[0] == pytest.approx(initial_mrr)
    assert np.all(np.diff(curve) < 0)
    assert curve[-1] < curve[0] * 0.5


def test_capm_wacc_reacts_correctly_to_beta_and_risk_free_rate():
    """WACC should increase monotonically with both beta and the risk-free
    rate, and the cost-of-equity component should match the CAPM formula exactly."""
    risk_free_rate = 0.04
    erp = 0.055

    low_beta_result = calculate_wacc(risk_free_rate, beta=0.8, equity_risk_premium=erp)
    high_beta_result = calculate_wacc(risk_free_rate, beta=1.5, equity_risk_premium=erp)
    assert high_beta_result.wacc > low_beta_result.wacc

    expected_cost_of_equity = risk_free_rate + 1.2 * erp
    assert calculate_cost_of_equity(risk_free_rate, beta=1.2, equity_risk_premium=erp) == pytest.approx(
        expected_cost_of_equity
    )

    higher_rf_result = calculate_wacc(0.06, beta=1.2, equity_risk_premium=erp)
    baseline_result = calculate_wacc(0.04, beta=1.2, equity_risk_premium=erp)
    assert higher_rf_result.wacc > baseline_result.wacc


def test_wacc_blends_equity_and_debt_correctly():
    """With a known debt weight, WACC should be a simple weighted blend of
    cost of equity and after-tax cost of debt — verify the arithmetic directly."""
    risk_free_rate = 0.04
    beta = 1.0
    erp = 0.055
    debt_weight = 0.10
    cost_of_debt = 0.06
    tax_rate = 0.21

    result = calculate_wacc(
        risk_free_rate,
        beta,
        equity_risk_premium=erp,
        debt_weight=debt_weight,
        cost_of_debt=cost_of_debt,
        tax_rate=tax_rate,
    )

    expected_cost_of_equity = risk_free_rate + beta * erp
    expected_cost_of_debt_after_tax = cost_of_debt * (1 - tax_rate)
    expected_wacc = (1 - debt_weight) * expected_cost_of_equity + debt_weight * expected_cost_of_debt_after_tax

    assert result.wacc == pytest.approx(expected_wacc)


def test_wacc_vectorized_matches_scalar_calculate_wacc():
    """The vectorized WACC helper (used per-trial in Monte Carlo) must agree
    with the scalar CAPM formula for every beta in a batch — a mismatch here
    would silently corrupt every Monte Carlo trial's discount rate."""
    risk_free_rate = 0.042
    betas = np.array([0.5, 0.9, 1.0, 1.3, 2.0])

    vectorized = calculate_wacc_vectorized(risk_free_rate, betas)
    scalar = np.array([calculate_wacc(risk_free_rate, b).wacc for b in betas])

    np.testing.assert_allclose(vectorized, scalar, rtol=1e-12)


def test_exit_multiple_cross_check_matches_manual_calculation():
    """The exit-multiple terminal value method should equal a manually
    computed PV of FCF plus a manually discounted exit enterprise value —
    verify the two independent terminal-value methods actually agree on
    what they share (PV of FCF) and diverge only in the terminal piece."""
    saas = SaaSMetrics(gross_logo_churn_annual=0.07, expansion_revenue_annual=0.17, new_logo_growth_rate_annual=0.18)
    starting_mrr = 20_000_000.0
    months = 60
    shares_outstanding = 300_000_000.0
    wacc = 0.10
    exit_multiple = 6.0

    cohort_model = CohortDecayModel(saas.monthly_retention)
    engine = MRRProjectionEngine(cohort_model, saas, starting_mrr)
    mrr_df = engine.project(months)

    dcf = DCFValuationModel(wacc=wacc, terminal_growth=0.03, target_fcf_margin=0.25)
    value_per_share = dcf.value_with_exit_multiple(mrr_df, shares_outstanding, exit_multiple)

    annual = dcf.project_annual_fcf(mrr_df)
    discount_factors = 1 / (1 + wacc) ** annual["year"]
    expected_pv_fcf = (annual["fcf"] * discount_factors).sum()
    expected_exit_ev = annual["revenue"].iloc[-1] * exit_multiple
    expected_pv_exit = expected_exit_ev * discount_factors.iloc[-1]
    expected_value_per_share = (expected_pv_fcf + expected_pv_exit) / shares_outstanding

    assert value_per_share == pytest.approx(expected_value_per_share, rel=1e-9)
    assert value_per_share > 0


def test_vectorized_mrr_projection_matches_loop_based_engine():
    """The vectorized MRR projection (built for Monte Carlo performance)
    must produce the same trajectory as the original loop-based
    MRRProjectionEngine for the same single scenario, including the
    historical-CAGR anchoring and fade-toward-terminal-growth behavior —
    otherwise the optimization would silently change the model's output."""
    saas = SaaSMetrics(
        gross_logo_churn_annual=0.07,
        expansion_revenue_annual=0.17,
        new_logo_growth_rate_annual=0.18,
    )
    starting_mrr = 50_000_000.0
    months = 36
    terminal_growth = 0.03
    historical_growth = 0.22

    cohort_model = CohortDecayModel(saas.monthly_retention)
    engine = MRRProjectionEngine(cohort_model, saas, starting_mrr)
    loop_based = engine.project(
        months, terminal_growth_annual=terminal_growth, historical_growth_annual=historical_growth
    )["total_mrr"].to_numpy()

    vectorized = _vectorized_mrr_projection(
        starting_mrr,
        historical_growth_annual=historical_growth,
        nrr_draws=np.array([saas.net_revenue_retention]),
        terminal_growth_annual=np.array([terminal_growth]),
        months=months,
    )[0]

    np.testing.assert_allclose(vectorized, loop_based, rtol=1e-8)


def test_growth_and_retention_fade_toward_terminal_rate_prevents_runaway_valuations():
    """Regression test for a real overvaluation bug: holding new-logo growth
    and NRR-driven retention constant for the full 5-year horizon produced
    a ~51% implied CAGR (and a 2x-overvalued real-world test case,
    $783.74/share implied vs. an actual price of $393.82) for a company
    already at mega-cap revenue scale. Growth must decelerate toward the
    terminal rate rather than compounding at its initial rate indefinitely."""
    saas = SaaSMetrics(gross_logo_churn_annual=0.07, expansion_revenue_annual=0.17, new_logo_growth_rate_annual=0.18)
    starting_mrr = 23_480_000_000.0  # mega-cap scale, matching the reported bug's real inputs

    cohort_model = CohortDecayModel(saas.monthly_retention)
    engine = MRRProjectionEngine(cohort_model, saas, starting_mrr)
    df = engine.project(60, terminal_growth_annual=0.03)

    implied_cagr = (df.iloc[-1]["arr"] / df.iloc[0]["arr"]) ** (1 / 5) - 1

    # A defensible range for a mega-cap company modeled with a healthy
    # (18%/year) new-logo growth assumption: comfortably above the 3%
    # terminal rate (the explicit forecast should show real growth), but
    # nowhere near the ~51% CAGR the unfaded model produced.
    assert 0.05 < implied_cagr < 0.25


def test_mismatched_real_and_demo_sources_are_forced_into_consistent_demo():
    """Regression test for a real bug: SEC EDGAR succeeding with a large
    company's real revenue while Alpha Vantage falls back to its small,
    generic demo share count/price produced a nonsensical ~$18,000/share
    valuation in manual testing (a real company's enterprise value divided
    by a completely different, much smaller company's share count).

    The endpoint must never let one live data source combine with a
    mismatched demo source — it should force both into the same matched
    demo scenario instead, and report both as demo honestly."""
    from unittest.mock import patch

    from fastapi.testclient import TestClient

    import main
    from api_clients import FinancialHistory, MarketSnapshot

    large_real_financials = FinancialHistory(
        fiscal_years=[2021, 2022, 2023, 2024, 2025],
        revenue=[168_088_000_000, 198_270_000_000, 211_915_000_000, 245_122_000_000, 281_000_000_000],
        r_and_d=[20_716_000_000] * 5,
        sga=[25_000_000_000] * 5,
        cost_of_revenue=[62_650_000_000] * 5,
        is_demo_data=False,
    )
    small_company_demo_market = MarketSnapshot(
        price=118.50, market_cap=39_500_000_000, shares_outstanding=333_000_000, beta=1.15, is_demo_data=True
    )

    with patch.object(
        main,
        "_get_external_data",
        return_value={
            "financials": large_real_financials,
            "market": small_company_demo_market,
            "risk_free_rate": 0.042,
            "risk_free_rate_is_demo": True,
        },
    ):
        client = TestClient(main.app)
        payload = {"target_fcf_margin": 0.25, "gross_churn_annual": 0.07, "terminal_growth": 0.03, "n_trials": 500}
        response = client.post("/api/valuation/MSFT", json=payload)

    assert response.status_code == 200
    body = response.json()

    # Both sources must be reported as demo -- never a silent real+demo blend.
    assert body["demo_mode"]["financials"] is True
    assert body["demo_mode"]["market_data"] is True

    # The resulting value/share must land in a sane range implied by the
    # demo scenario's own fundamentals (EV/Revenue in a normal ~2x-25x band
    # for a public SaaS comp, now including the extended-horizon effect for
    # genuinely high-growth companies), not the ~$18,000+/share figure the
    # unguarded mismatch produced, nor anywhere near it.
    assert 10 < body["base_case_value_per_share"] < 250


def test_market_snapshot_captures_price_as_of_date():
    """Regression/documentation test for a real user report: a live price
    that didn't match the actual current market price turned out to be
    Alpha Vantage's GLOBAL_QUOTE reflecting a several-days-stale trading
    day, not a bug in the valuation math. The '07. latest trading day'
    field must be captured and threaded through so that gap is visible
    to the user instead of silently presented as instantaneous."""
    from unittest.mock import Mock, patch

    from api_clients import AlphaVantageClient

    overview_resp = Mock()
    overview_resp.raise_for_status = lambda: None
    overview_resp.json.return_value = {
        "MarketCapitalization": "2950000000000",
        "SharesOutstanding": "7430000000",
        "Beta": "1.13",
    }
    quote_resp = Mock()
    quote_resp.raise_for_status = lambda: None
    quote_resp.json.return_value = {
        "Global Quote": {"05. price": "384.9300", "07. latest trading day": "2026-07-10"}
    }

    def fake_get(url, params=None, timeout=None):
        return overview_resp if params.get("function") == "OVERVIEW" else quote_resp

    client = AlphaVantageClient("fake-key")
    with patch("api_clients.requests.get", side_effect=fake_get):
        snapshot = client.get_market_snapshot("MSFT")

    assert snapshot.price == pytest.approx(384.93)
    assert snapshot.price_as_of_date == "2026-07-10"
    assert snapshot.is_demo_data is False


def test_rate_limited_alpha_vantage_response_is_diagnosed_correctly():
    """Regression test for the actual bug reported after a real key was
    added: Alpha Vantage's free-tier rate limit was hit, but the response
    looked identical to 'no key configured' — a $118.50 demo price shown
    for a real ticker with no explanation of why. The rate-limit response
    must be distinguished from a missing key, using Alpha Vantage's own
    documented response shape."""
    from unittest.mock import Mock, patch

    from api_clients import AlphaVantageClient

    rate_limited_resp = Mock()
    rate_limited_resp.raise_for_status = lambda: None
    rate_limited_resp.json.return_value = {
        "Information": (
            "Thank you for using Alpha Vantage! Our standard API call frequency "
            "is 25 requests per day. Please visit https://www.alphavantage.co/premium/ "
            "if you would like to target a higher API call frequency."
        )
    }

    client = AlphaVantageClient("a-real-key-that-hit-its-limit")
    with patch("api_clients.requests.get", return_value=rate_limited_resp):
        snapshot = client.get_market_snapshot("TSLA")

    assert snapshot.is_demo_data is True
    assert snapshot.demo_reason == "rate_limited"  # not "no_api_key" -- a key IS configured


def test_consistency_guard_preserves_the_real_demo_reason():
    """When the consistency guard forces both sources into matched demo
    data, the reported reason must reflect what actually happened (e.g.
    a rate limit), not a generic default that would misleadingly suggest
    no key was ever configured."""
    from unittest.mock import patch

    from fastapi.testclient import TestClient

    import main
    from api_clients import FinancialHistory, MarketSnapshot

    real_financials = FinancialHistory(
        fiscal_years=[2021, 2022, 2023, 2024, 2025],
        revenue=[53_800_000_000, 81_500_000_000, 96_800_000_000, 97_700_000_000, 100_000_000_000],
        r_and_d=[2_600_000_000] * 5,
        sga=[4_500_000_000] * 5,
        cost_of_revenue=[40_000_000_000] * 5,
        is_demo_data=False,
    )
    rate_limited_market = MarketSnapshot(
        price=118.50,
        market_cap=39_500_000_000,
        shares_outstanding=333_000_000,
        beta=1.15,
        is_demo_data=True,
        demo_reason="rate_limited",
    )

    with patch.object(
        main,
        "_get_external_data",
        return_value={
            "financials": real_financials,
            "market": rate_limited_market,
            "risk_free_rate": 0.042,
            "risk_free_rate_is_demo": False,
        },
    ):
        client = TestClient(main.app)
        payload = {
            "cik": "0001318605",  # explicit, so this test doesn't depend on TSLA being in the small fallback map
            "target_fcf_margin": 0.25,
            "gross_churn_annual": 0.07,
            "terminal_growth": 0.03,
            "n_trials": 500,
        }
        response = client.post("/api/valuation/TSLA", json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["demo_mode"]["financials"] is True
    assert body["demo_mode"]["market_data"] is True
    assert body["demo_mode"]["market_data_reason"] == "rate_limited"


def test_compute_historical_revenue_cagr_matches_manual_calculation():
    """Direct unit test of the historical CAGR calculation this whole fix
    depends on — the standard (end/start)^(1/years) - 1 formula."""
    from valuation_engine import compute_historical_revenue_cagr

    revenue = [100.0, 110.0, 121.0]  # exactly 10% CAGR: 100 -> 110 -> 121
    cagr = compute_historical_revenue_cagr(revenue)
    assert cagr == pytest.approx(0.10, abs=1e-6)

    # Insufficient history falls back to a modest default rather than erroring
    assert compute_historical_revenue_cagr([100.0]) == 0.10
    assert compute_historical_revenue_cagr([]) == 0.10

    # An extreme single-year anomaly is clipped, not taken at face value
    assert compute_historical_revenue_cagr([10.0, 1000.0]) <= 0.80


def test_different_companies_get_different_growth_trajectories():
    """Regression test for the actual reported bug: a fixed generic growth
    assumption made every company converge to nearly the same blended
    growth rate regardless of its real profile (varying the input from 5%
    to 50% moved the output by only ~4 points), and separately, a company
    already at scale (MSFT) and a genuine high-growth SaaS company (DDOG)
    ended up with the SAME output growth rate despite wildly different
    real histories. Anchoring on each company's own historical revenue
    CAGR must make a fast-growing company project meaningfully faster
    growth than a mature, decelerating one."""
    ddog_shaped_revenue = [362_300_000, 603_500_000, 1_029_000_000, 1_675_100_000, 2_128_400_000, 2_684_000_000]
    msft_shaped_revenue = [168_088_000_000, 198_270_000_000, 211_915_000_000, 245_122_000_000, 281_000_000_000]

    ddog_cagr = compute_historical_revenue_cagr(ddog_shaped_revenue)
    msft_cagr = compute_historical_revenue_cagr(msft_shaped_revenue)

    # The historical anchors themselves must differ substantially --
    # DDOG's real historical growth is far faster than MSFT's.
    assert ddog_cagr > msft_cagr + 0.15

    saas = SaaSMetrics(gross_logo_churn_annual=0.07, expansion_revenue_annual=0.17)

    ddog_engine = MRRProjectionEngine(
        CohortDecayModel(saas.monthly_retention), saas, ddog_shaped_revenue[-1] / 12
    )
    ddog_df = ddog_engine.project(60, terminal_growth_annual=0.03, historical_growth_annual=ddog_cagr)
    ddog_implied_cagr = (ddog_df.iloc[-1]["arr"] / ddog_df.iloc[0]["arr"]) ** (1 / 5) - 1

    msft_engine = MRRProjectionEngine(
        CohortDecayModel(saas.monthly_retention), saas, msft_shaped_revenue[-1] / 12
    )
    msft_df = msft_engine.project(60, terminal_growth_annual=0.03, historical_growth_annual=msft_cagr)
    msft_implied_cagr = (msft_df.iloc[-1]["arr"] / msft_df.iloc[0]["arr"]) ** (1 / 5) - 1

    # The two companies' PROJECTED growth (not just their historical input)
    # must meaningfully diverge -- this is the actual bug: previously both
    # converged to ~12.5% regardless of input.
    assert ddog_implied_cagr > msft_implied_cagr + 0.10
    # And both should land in independently defensible ranges.
    assert 0.15 < ddog_implied_cagr < 0.45
    assert 0.03 < msft_implied_cagr < 0.20


def test_cross_check_reports_actual_current_market_multiple():
    """The response must surface the company's real current EV/Revenue
    (computed directly from its actual price and shares outstanding, not
    a model output) alongside the generic exit-multiple assumption --
    otherwise a stock trading far above or below the generic 6x comp
    assumption looks like a model bug rather than a documented,
    interpretable gap between a generic assumption and this specific
    stock's actual market pricing."""
    from unittest.mock import patch

    from fastapi.testclient import TestClient

    import main
    from api_clients import FinancialHistory, MarketSnapshot

    financials = FinancialHistory(
        fiscal_years=[2023, 2024, 2025],
        revenue=[1_000_000_000, 2_000_000_000, 2_684_000_000],
        r_and_d=[0] * 3,
        sga=[0] * 3,
        cost_of_revenue=[0] * 3,
        is_demo_data=False,
    )
    price, shares = 278.34, 350_000_000
    market = MarketSnapshot(price=price, market_cap=price * shares, shares_outstanding=shares, beta=1.54, is_demo_data=False)

    with patch.object(
        main,
        "_get_external_data",
        return_value={
            "financials": financials,
            "market": market,
            "risk_free_rate": 0.042,
            "risk_free_rate_is_demo": False,
        },
    ):
        client = TestClient(main.app)
        response = client.post(
            "/api/valuation/DDOG",
            json={"target_fcf_margin": 0.25, "gross_churn_annual": 0.07, "terminal_growth": 0.03, "n_trials": 500},
        )

    expected_multiple = (price * shares) / financials.revenue[-1]
    assert response.status_code == 200
    assert response.json()["cross_check"]["current_market_ev_revenue_multiple"] == pytest.approx(
        expected_multiple, rel=1e-9
    )


def test_sec_data_cleaning_truncates_a_full_run_of_bad_early_years():
    """Regression test for a real bug: near-zero-looking early revenue
    years (a visible artifact in the Revenue Trajectory chart) inflated
    historical CAGR to implausible levels (43%+ for a mega-cap). The bug
    behind a *pointwise* fix attempt was also caught and is tested here:
    checking only immediate neighbors let a run of several consecutively
    bad early years mostly survive, since each was only mildly different
    from the next bad one -- only the single point right before the jump
    to good data got flagged. This test specifically has FOUR consecutive
    bad years to catch a regression back to that narrower fix."""
    from unittest.mock import Mock, patch

    from api_clients import SECEdgarClient

    fake_facts = {
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            {"form": "10-K", "fp": "FY", "fy": 2010, "val": 2_000_000_000},
                            {"form": "10-K", "fp": "FY", "fy": 2018, "val": 3_000_000_000},
                            {"form": "10-K", "fp": "FY", "fy": 2019, "val": 4_000_000_000},
                            {"form": "10-K", "fp": "FY", "fy": 2020, "val": 5_000_000_000},
                        ]
                    }
                },
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {
                        "USD": [
                            {"form": "10-K", "fp": "FY", "fy": 2021, "val": 168_088_000_000},
                            {"form": "10-K", "fp": "FY", "fy": 2022, "val": 198_270_000_000},
                            {"form": "10-K", "fp": "FY", "fy": 2023, "val": 211_915_000_000},
                            {"form": "10-K", "fp": "FY", "fy": 2024, "val": 245_122_000_000},
                            {"form": "10-K", "fp": "FY", "fy": 2025, "val": 281_000_000_000},
                        ]
                    }
                },
            }
        }
    }

    mock_resp = Mock()
    mock_resp.raise_for_status = lambda: None
    mock_resp.json.return_value = fake_facts

    client = SECEdgarClient("test test@example.com")
    with patch("api_clients.requests.get", return_value=mock_resp):
        result = client.get_financial_history("0001234567")

    # ALL four bad early years must be gone, not just the last one before
    # the jump -- this is exactly what the pointwise approach got wrong.
    assert result.fiscal_years == [2021, 2022, 2023, 2024, 2025]
    assert min(result.revenue) > 100_000_000_000

    cagr = compute_historical_revenue_cagr(result.revenue)
    assert 0.05 < cagr < 0.25  # realistic for this trajectory, not the 80%+ the bad data produced


def test_compute_current_operating_margin_matches_manual_calculation():
    """Direct unit test of the operating-margin proxy this fix depends on."""
    margin = compute_current_operating_margin(
        revenue=1000.0, cost_of_revenue=400.0, sga=150.0, r_and_d=100.0
    )
    assert margin == pytest.approx((1000.0 - 400.0 - 150.0 - 100.0) / 1000.0)

    # Missing/zero revenue can't produce a margin
    assert compute_current_operating_margin(revenue=0.0, cost_of_revenue=0, sga=0, r_and_d=0) is None

    # Extreme inputs are clipped, not taken at face value
    assert compute_current_operating_margin(revenue=100.0, cost_of_revenue=-500.0, sga=0, r_and_d=0) <= 0.60


def test_effective_target_margin_never_forces_a_profitable_company_to_decline():
    """Regression test for a real bug found while fixing the first one:
    anchoring the margin RAMP'S START in real data (compute_current_operating_margin)
    is only half the fix -- if the ramp's END (target) stays at a generic
    default that happens to sit BELOW an already-highly-profitable
    company's current margin, the model ends up assuming margins DECLINE
    over 5 years, which is backwards for a stable, mature, high-margin
    business. The effective target must never go below current margin."""
    # A company already far more profitable than the generic 25% default
    # (e.g. a mature, dominant tech company) must not be modeled as if its
    # margins will compress toward that lower generic number.
    effective = compute_effective_target_margin(target_fcf_margin=0.25, current_operating_margin=0.47)
    assert effective == pytest.approx(0.47)

    # A company LESS profitable than the target should still ramp UP toward
    # the user's stated target, exactly as before -- the floor only
    # prevents unintended decline, it doesn't cap genuine improvement.
    effective_low_margin = compute_effective_target_margin(target_fcf_margin=0.25, current_operating_margin=0.05)
    assert effective_low_margin == pytest.approx(0.25)

    # No current-margin data available falls back to the raw target, exactly as before.
    assert compute_effective_target_margin(target_fcf_margin=0.25, current_operating_margin=None) == pytest.approx(0.25)


def test_margin_floor_meaningfully_raises_value_for_a_highly_profitable_company():
    """End-to-end regression test for the actual reported bug: a real,
    highly-profitable mega-cap (current margin far above the generic 25%
    default) showed as ~51% overvalued by the market even after the
    growth-anchoring fix, because the margin ramp was still assuming
    profitability would DECLINE toward the generic target. Verifies the
    fix meaningfully closes that gap for a realistic mega-cap scenario."""
    from unittest.mock import patch

    from fastapi.testclient import TestClient

    import main
    from api_clients import FinancialHistory, MarketSnapshot

    revenue = [168_088_000_000, 198_270_000_000, 211_915_000_000, 245_122_000_000, 281_000_000_000]
    cost_of_revenue = [52_232_000_000, 62_650_000_000, 65_863_000_000, 74_114_000_000, 85_000_000_000]
    sga = [25_000_000_000, 27_000_000_000, 28_000_000_000, 30_000_000_000, 32_000_000_000]
    r_and_d = [20_716_000_000, 24_512_000_000, 27_195_000_000, 29_510_000_000, 32_000_000_000]

    financials = FinancialHistory(
        fiscal_years=[2021, 2022, 2023, 2024, 2025],
        revenue=revenue,
        r_and_d=r_and_d,
        sga=sga,
        cost_of_revenue=cost_of_revenue,
        is_demo_data=False,
    )
    price, shares = 402.29, 7_430_000_000
    market = MarketSnapshot(price=price, market_cap=price * shares, shares_outstanding=shares, beta=1.13, is_demo_data=False)

    with patch.object(
        main,
        "_get_external_data",
        return_value={
            "financials": financials,
            "market": market,
            "risk_free_rate": 0.042,
            "risk_free_rate_is_demo": False,
        },
    ):
        client = TestClient(main.app)
        response = client.post(
            "/api/valuation/MSFT",
            json={"target_fcf_margin": 0.25, "gross_churn_annual": 0.07, "terminal_growth": 0.03, "n_trials": 2000},
        )

    assert response.status_code == 200
    body = response.json()
    # Before this fix: -51.2% margin of safety. After: should be a much
    # smaller, more defensible gap -- not perfect market agreement (that's
    # not the goal), but nowhere near the pre-fix magnitude.
    assert body["implied_margin_of_safety"] > -0.30


def test_adaptive_projection_months_extends_for_high_growth_companies():
    """Regression test for a real, well-known DCF limitation: a standard
    5-year-explicit + Gordon-terminal DCF structurally implies a terminal
    trading multiple (~2.6x EV/Revenue under typical assumptions) far below
    how genuine growth/quality companies actually trade (verified: even the
    generic 6x exit-multiple cross-check is more than double that). A
    company still compounding at a high historical rate needs a longer
    explicit window to capture more of its value transparently rather than
    crushing it all into an overly-short terminal assumption."""
    from valuation_engine import compute_adaptive_projection_months

    # Slow-growth / mature company: no extension needed
    assert compute_adaptive_projection_months(historical_growth_annual=0.08, requested_months=60) == 60
    # Moderate growth: extended to 7 years
    assert compute_adaptive_projection_months(historical_growth_annual=0.18, requested_months=60) == 84
    # Genuine high growth: extended to 10 years
    assert compute_adaptive_projection_months(historical_growth_annual=0.45, requested_months=60) == 120
    # Never shortens a longer explicit request
    assert compute_adaptive_projection_months(historical_growth_annual=0.05, requested_months=120) == 120


def test_extended_horizon_meaningfully_raises_value_for_high_growth_company():
    """Verifies the adaptive horizon actually closes real value gap for a
    genuine high-growth company, not just in theory -- a 10-year window
    should show meaningfully more captured value than the standard 5-year
    window for the same company."""
    saas = SaaSMetrics(gross_logo_churn_annual=0.07, expansion_revenue_annual=0.17)
    starting_mrr = 285_600_000.0
    historical_cagr = 0.415
    wacc, terminal_growth, margin = 0.1277, 0.03, 0.25

    engine = MRRProjectionEngine(CohortDecayModel(saas.monthly_retention), saas, starting_mrr)
    dcf = DCFValuationModel(wacc=wacc, terminal_growth=terminal_growth, target_fcf_margin=margin)

    five_year_df = engine.project(60, terminal_growth_annual=terminal_growth, historical_growth_annual=historical_cagr)
    five_year_value = dcf.value(five_year_df, 330_000_000).value_per_share

    ten_year_df = engine.project(120, terminal_growth_annual=terminal_growth, historical_growth_annual=historical_cagr)
    ten_year_value = dcf.value(ten_year_df, 330_000_000).value_per_share

    assert ten_year_value > five_year_value * 1.5


def test_reverse_dcf_solves_for_a_price_it_can_reach():
    """Direct test of the reverse-DCF (expectations investing) solver: for
    a target price reachable within the search band, the solved growth
    rate must actually reproduce that price when plugged back in."""
    saas = SaaSMetrics(gross_logo_churn_annual=0.07, expansion_revenue_annual=0.17)
    starting_mrr = 285_600_000.0
    historical_cagr = 0.30
    wacc, margin, shares = 0.12, 0.25, 330_000_000.0

    engine = MRRProjectionEngine(CohortDecayModel(saas.monthly_retention), saas, starting_mrr)

    # First compute what a known, reachable growth rate implies, then solve
    # backward for it and confirm we recover (approximately) the same rate.
    known_g = 0.06
    known_df = engine.project(60, terminal_growth_annual=known_g, historical_growth_annual=historical_cagr)
    known_dcf = DCFValuationModel(wacc=wacc, terminal_growth=known_g, target_fcf_margin=margin)
    target_price = known_dcf.value(known_df, shares).value_per_share

    solved_g = solve_implied_terminal_growth(
        mrr_engine=engine,
        projection_months=60,
        historical_growth_annual=historical_cagr,
        wacc=wacc,
        target_fcf_margin=margin,
        starting_fcf_margin=None,
        shares_outstanding=shares,
        target_price=target_price,
    )

    assert solved_g is not None
    assert solved_g == pytest.approx(known_g, abs=0.002)


def test_reverse_dcf_returns_none_for_unreachable_price():
    """An implausibly high target price (requiring growth at or above WACC,
    where Gordon growth diverges to infinity) must return None rather than
    a nonsensical or infinite result."""
    saas = SaaSMetrics(gross_logo_churn_annual=0.07, expansion_revenue_annual=0.17)
    engine = MRRProjectionEngine(CohortDecayModel(saas.monthly_retention), saas, 285_600_000.0)

    result = solve_implied_terminal_growth(
        mrr_engine=engine,
        projection_months=60,
        historical_growth_annual=0.20,
        wacc=0.10,
        target_fcf_margin=0.25,
        starting_fcf_margin=None,
        shares_outstanding=330_000_000.0,
        target_price=1_000_000.0,  # absurdly high, unreachable
    )
    assert result is None
