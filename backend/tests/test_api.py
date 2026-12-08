"""
API endpoint tests, with vendor data replaced by recorded SEC filings and
synthetic market data (no network).
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

import main
from api import deps
from base_rates import load_base_rates, market_multiple
from data_service import ExternalData
from demo_data import demo_financial_history, demo_market_snapshot
from schemas import ValuationRequest
from tests.conftest import MARKET, MICROSOFT, NVIDIA, TICKERS, load_history, market_snapshot

# MARKET is synthetic but realistically scaled: (price, shares outstanding, beta).


@pytest.fixture
def client(monkeypatch) -> TestClient:
    def fake_load(ticker: str, cik: str, market_key: str | None = None) -> ExternalData:
        price, shares, beta = MARKET[ticker]
        return ExternalData(load_history(cik), market_snapshot(price, shares, beta), 0.042, False)

    monkeypatch.setattr(deps, "load_external_data", fake_load)
    monkeypatch.setattr(deps, "resolve_cik", lambda t: TICKERS.get(t.upper()))
    return TestClient(main.app)


@pytest.mark.parametrize("ticker", list(TICKERS))
def test_valuation_for_real_filings(client: TestClient, ticker: str) -> None:
    response = client.post(f"/api/valuation/{ticker}", json={})
    assert response.status_code == 200
    body = response.json()
    price = MARKET[ticker][0]

    # C7: the margin of safety is measured from the headline (base case) value.
    assert body["implied_margin_of_safety"] == pytest.approx((body["base_case_value_per_share"] - price) / price)

    # C3: enterprise value is bridged to equity with the filing's balance sheet.
    p = body["pipeline"]
    assert p["equity_value"] == pytest.approx(
        p["enterprise_value"] + p["cash_and_investments"] - p["total_debt"] - p["minority_interest"]
    )
    assert p["enterprise_value"] == pytest.approx(p["pv_fcf"] + p["pv_terminal"])
    assert body["base_case_value_per_share"] == pytest.approx(p["equity_value"] / p["diluted_shares"])
    assert p["shares_source"] == "sec_diluted"

    # Market EV uses debt and cash too, not just market cap.
    expected_ev = price * p["diluted_shares"] + p["total_debt"] + p["minority_interest"] - p["cash_and_investments"]
    assert body["cross_check"]["current_market_enterprise_value"] == pytest.approx(expected_ev)

    # Defaults: the base rate for the company's size, recent growth and market multiple (its 10-K
    # reports a public float), and its own margin; all reported.
    a, d, signals = body["assumptions"], body["company_defaults"], body["market_signals"]
    revenue = body["historical_financials"]["revenue"][-1]
    table = load_base_rates().latest()
    multiple = market_multiple(signals["public_float"], revenue)
    assert multiple is not None and signals["applied"] and signals["mode"] == "apply"
    assert signals["float_to_revenue"] == pytest.approx(signals["public_float"] / revenue, rel=1e-3)
    assert d["near_term_growth"] == pytest.approx(
        table.expected_growth(body["metrics"]["growth_anchor"], revenue, multiple)
    )
    assert signals["growth_with_market"] == pytest.approx(d["near_term_growth"])
    assert signals["growth_without_market"] == pytest.approx(
        table.expected_growth(body["metrics"]["growth_anchor"], revenue)
    )
    assert a["near_term_growth"] == pytest.approx(d["near_term_growth"])
    assert a["near_term_growth_source"] == "base_rate"
    assert a["target_fcf_margin"] == pytest.approx(d["target_fcf_margin"])

    percentiles = [pt["value_per_share"] for pt in body["fan_chart"]]
    assert [pt["percentile"] for pt in body["fan_chart"]] == ["P10", "P25", "P50", "P75", "P90"]
    assert percentiles == sorted(percentiles)
    assert body["monte_carlo"]["n_valid"] == body["monte_carlo"]["n_trials"] == 5000
    assert len(body["trajectory"]) == len(body["historical_financials"]["revenue"]) + a["projection_years"]
    assert body["sensitivity_grid"]


def test_apple_golden_valuation(client: TestClient) -> None:
    """End-to-end regression for one company. If a deliberate model change
    moves these numbers, update them and say why in the CHANGELOG."""
    body = client.post("/api/valuation/AAPL", json={}).json()
    assert body["company_name"] == "Apple Inc."
    assert body["metrics"]["fcf_basis"] == "cfo_capex_sbc"
    # FY2024-26 free cash flow / revenue, from the 10-K cash flow statements.
    assert body["metrics"]["current_fcf_margin"] == pytest.approx(305_290 / 1_286_030, rel=1e-9)
    assert body["metrics"]["growth_anchor"] == pytest.approx(0.0960, abs=1e-4)
    # The base rate for a company of Apple's size growing ~9.6% recently and valued by the market at
    # 7.6x revenue (public float $3.65T at 2026-03-27; base_rates.json, as of FY2025). Without the
    # market multiple it would be 4.38%.
    signals = body["market_signals"]
    assert (signals["public_float"], signals["public_float_as_of"]) == (3_647_099_000_000, "2026-03-27")
    assert signals["growth_without_market"] == pytest.approx(0.0438, abs=1e-4)
    assert body["assumptions"]["near_term_growth"] == pytest.approx(0.0632, abs=1e-4)
    assert body["assumptions"]["projection_years"] == 5
    assert body["wacc"]["debt_weight"] == pytest.approx(80.111e9 / (80.111e9 + 230.0 * 14_720_306_000))
    # The terminal value adds back the 1.7% of revenue Apple spends on growth beyond what growth at
    # 2.5% needs (its after-tax operating margin is 25.5%, its FCF margin 23.7%).
    assert body["pipeline"]["terminal_fcf_margin"] == pytest.approx(0.2490, abs=1e-4)
    assert body["base_case_value_per_share"] == pytest.approx(119.85, abs=0.01)

    # In "inform" mode the market multiple is reported but changes nothing.
    inform = client.post("/api/valuation/AAPL", json={"sentiment_mode": "inform"}).json()
    assert inform["market_signals"]["applied"] is False
    assert inform["assumptions"]["near_term_growth"] == pytest.approx(0.0438, abs=1e-4)
    assert inform["base_case_value_per_share"] == pytest.approx(114.94, abs=0.01)
    # At $230 the price implies revenue growth averaging 11.9% a year for ten years; the model assumes 3.4%.
    expectations = body["market_expectations"]
    assert expectations["window_years"] == 10
    assert expectations["implied_near_term_growth"] == pytest.approx(0.2167, abs=1e-4)
    assert expectations["implied_revenue_growth"] == pytest.approx(0.1192, abs=1e-4)
    assert expectations["model_revenue_growth"] == pytest.approx(0.0345, abs=1e-4)


def test_c4_target_margin_below_current_lowers_the_value(client: TestClient) -> None:
    default = client.post("/api/valuation/MSFT", json={}).json()
    current = default["metrics"]["current_fcf_margin"]
    lower = client.post("/api/valuation/MSFT", json={"target_fcf_margin": current - 0.10}).json()
    assert lower["assumptions"]["target_fcf_margin_source"] == "user"
    assert lower["base_case_value_per_share"] < default["base_case_value_per_share"]


def test_c6_implied_growth_reproduces_the_price(client: TestClient) -> None:
    body = client.post("/api/valuation/DDOG", json={}).json()
    implied = body["market_expectations"]["implied_near_term_growth"]
    window = body["market_expectations"]["window_years"]
    assert implied is not None
    at_implied = client.post(
        "/api/valuation/DDOG", json={"near_term_growth": implied, "projection_years": window}
    ).json()
    assert at_implied["base_case_value_per_share"] == pytest.approx(MARKET["DDOG"][0], rel=1e-4)


def test_the_discount_rate_uses_the_adjusted_beta(client: TestClient) -> None:
    """Blume's adjustment: 0.67 x the measured 1.2 + 0.33 = 1.134."""
    wacc = client.post("/api/valuation/AAPL", json={}).json()["wacc"]
    assert (wacc["reported_beta"], wacc["beta"]) == pytest.approx((1.2, 1.134))
    assert wacc["cost_of_equity"] == pytest.approx(wacc["risk_free_rate"] + 1.134 * wacc["equity_risk_premium"])


def test_a_value_below_zero_is_shown_as_zero_with_a_note(client: TestClient) -> None:
    body = client.post("/api/valuation/DDOG", json={"target_fcf_margin": -0.40}).json()
    assert body["pipeline"]["equity_value"] < 0
    assert body["base_case_value_per_share"] == 0.0
    assert body["implied_margin_of_safety"] == pytest.approx(-1.0)
    assert all(p["value_per_share"] >= 0 for p in body["fan_chart"])
    assert all(p["value_per_share"] >= 0 for p in body["sensitivity_grid"])
    assert any("can't be worth less than zero" in w for w in body["data_warnings"])


def test_sensitivities_predict_a_small_slider_move(client: TestClient) -> None:
    base = client.post("/api/valuation/WMT", json={}).json()
    moved = client.post(
        "/api/valuation/WMT", json={"target_fcf_margin": base["assumptions"]["target_fcf_margin"] + 0.01}
    ).json()
    predicted = base["base_case_value_per_share"] + base["sensitivities"]["target_fcf_margin"] * 0.01
    assert moved["base_case_value_per_share"] == pytest.approx(predicted, rel=1e-6)


def test_sbc_toggle(client: TestClient) -> None:
    with_sbc = client.post("/api/valuation/DDOG", json={}).json()
    without = client.post("/api/valuation/DDOG", json={"treat_sbc_as_expense": False}).json()
    assert without["metrics"]["fcf_basis"] == "cfo_capex"
    assert without["metrics"]["current_fcf_margin"] > with_sbc["metrics"]["current_fcf_margin"] + 0.15


def test_s3_request_cannot_supply_api_keys() -> None:
    assert not {"alpha_vantage_key", "fred_api_key", "sec_user_agent"} & set(ValuationRequest.model_fields)
    request = ValuationRequest.model_validate({"alpha_vantage_key": "abc"})
    assert not hasattr(request, "alpha_vantage_key")


def test_s4_upstream_errors_are_not_echoed(monkeypatch) -> None:
    def boom(ticker, cik, **_):
        raise RuntimeError("https://www.alphavantage.co/query?apikey=SECRET123 exploded")

    monkeypatch.setattr(deps, "load_external_data", boom)
    monkeypatch.setattr(deps, "resolve_cik", lambda t: MICROSOFT)
    response = TestClient(main.app).post("/api/valuation/MSFT", json={})
    assert response.status_code == 502
    assert "SECRET123" not in response.text and "exploded" not in response.text


def test_unknown_ticker_is_404(client: TestClient) -> None:
    response = client.post("/api/valuation/ZZZZ", json={})
    assert response.status_code == 404
    assert "ZZZZ" in response.json()["detail"]


@pytest.mark.parametrize("ticker", ["bad$tick", "WAYTOOLONGTICKER"])
def test_ticker_format_is_validated(client: TestClient, ticker: str) -> None:
    assert client.post(f"/api/valuation/{ticker}", json={}).status_code == 422


def test_terminal_growth_too_close_to_wacc_is_422(client: TestClient, monkeypatch) -> None:
    assert client.post("/api/valuation/WMT", json={"terminal_growth": 0.05}).status_code == 200  # WACC ~7.3%
    # A measured beta of -0.1 adjusts to 0.26, bounded at 0.3: WACC is ~5.8%, less than one point above 5%.
    monkeypatch.setattr(
        deps,
        "load_external_data",
        lambda t, c, **_: ExternalData(load_history(c), market_snapshot(100.0, 7.97e9, -0.1), 0.042, False),
    )
    response = client.post("/api/valuation/WMT", json={"terminal_growth": 0.05})
    assert response.status_code == 422
    assert "below WACC" in response.json()["detail"]


def test_mixed_demo_and_live_sources_switch_to_matched_demo(monkeypatch) -> None:
    monkeypatch.setattr(
        deps,
        "load_external_data",
        lambda t, c, **_: ExternalData(load_history(c), market_snapshot(1.0, 1.0, is_demo=True), 0.042, True),
    )
    monkeypatch.setattr(deps, "resolve_cik", lambda t: MICROSOFT)
    body = TestClient(main.app).post("/api/valuation/MSFT", json={}).json()
    demo = body["demo_mode"]
    assert demo["financials"] and demo["market_data"]
    assert demo["financials_reason"] == demo["market_data_reason"] == "no_api_key"
    assert body["company_name"] == demo_financial_history().company_name
    assert body["company_current_price"] == demo_market_snapshot().price


def test_share_count_after_a_split_uses_market_data(monkeypatch) -> None:
    history = load_history(NVIDIA)
    monkeypatch.setattr(
        deps,
        "load_external_data",
        lambda t, c, **_: ExternalData(history, market_snapshot(18.0, history.diluted_shares * 10, 1.8), 0.042, False),
    )
    monkeypatch.setattr(deps, "resolve_cik", lambda t: NVIDIA)
    body = TestClient(main.app).post("/api/valuation/NVDA", json={}).json()
    assert body["pipeline"]["shares_source"] == "market_data"
    assert body["pipeline"]["diluted_shares"] == pytest.approx(history.diluted_shares * 10)
    assert any("split" in w for w in body["data_warnings"])


def test_config_reports_booleans_only(monkeypatch) -> None:
    monkeypatch.setattr(deps, "settings", replace(deps.settings, alpha_vantage_api_key="SECRET123", fred_api_key=""))
    response = TestClient(main.app).get("/api/config")
    assert response.json() == {"alpha_vantage_configured": True, "fred_configured": False}
    assert "SECRET123" not in response.text
    assert "SECRET123" not in response.text


# --- Phase 1: the request path reads from the store -------------------------


@pytest.fixture
def stored_service(monkeypatch, repo, providers, clock):
    """main's data service over a store the ingestion job has populated."""
    from data_service import DataService
    from jobs.ingest import run_ingestion

    run_ingestion(repo, providers, list(TICKERS), now=clock)
    service = DataService(repo, providers, refresh_on_request=False, now=clock, clock=clock.monotonic)
    monkeypatch.setattr(deps, "_data_service", service)
    providers.sec.calls.clear()
    providers.market.calls.clear()
    providers.fred.calls.clear()
    return service


def test_requests_make_no_vendor_calls_and_are_fast(stored_service, providers) -> None:
    import statistics
    import time

    client = TestClient(main.app)
    timings = []
    for i in range(40):
        ticker = list(TICKERS)[i % len(TICKERS)]
        start = time.perf_counter()
        response = client.post(f"/api/valuation/{ticker}", json={"terminal_growth": 0.02 + (i % 3) * 0.002})
        timings.append(time.perf_counter() - start)
        assert response.status_code == 200
        assert not response.json()["demo_mode"]["market_data"]
    assert providers.total_calls() == 0
    assert statistics.median(timings) < 0.05  # Phase 1 exit criterion: p50 < 50 ms


def test_stored_valuation_matches_the_direct_one(stored_service) -> None:
    from valuation_service import build_valuation

    body = TestClient(main.app).post("/api/valuation/AAPL", json={}).json()
    price, shares, beta = MARKET["AAPL"]
    direct = build_valuation(
        "AAPL", load_history(TICKERS["AAPL"]), market_snapshot(price, shares, beta), 0.0421, False, ValuationRequest()
    )
    assert body["wacc"]["risk_free_rate"] == pytest.approx(0.0421)  # latest stored DGS10 (4.21%)
    assert body["base_case_value_per_share"] == pytest.approx(direct.base_case_value_per_share, rel=1e-12)
    assert body["fan_chart"] == [p.model_dump() for p in direct.fan_chart]


def test_data_status_reports_the_store(stored_service) -> None:
    body = TestClient(main.app).get("/api/data/status").json()
    assert body["counts"]["companies"] == len(TICKERS)
    assert body["counts"]["market_snapshots"] == len(TICKERS)
    assert body["risk_free_rate_date"] == "2026-12-03"
    assert {run["job"] for run in body["recent_runs"]} == {"ticker_map", "sec", "market", "macro"}
    assert all(run["status"] == "ok" for run in body["recent_runs"])
