"""
API endpoint tests, with vendor data replaced by recorded SEC filings and
synthetic market data (no network).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import main
from api_clients import AlphaVantageClient, SECEdgarClient
from cache import TTLCache
from schemas import ValuationRequest
from tests.conftest import APPLE, DATADOG, MICROSOFT, NVIDIA, WALMART, load_history, market_snapshot

TICKERS = {"AAPL": APPLE, "MSFT": MICROSOFT, "DDOG": DATADOG, "WMT": WALMART, "NVDA": NVIDIA}
# Synthetic but realistically scaled market data: (price, shares outstanding, beta).
MARKET = {
    "AAPL": (230.0, 14.7e9, 1.2),
    "MSFT": (480.0, 7.43e9, 0.9),
    "DDOG": (140.0, 3.5e8, 1.1),
    "WMT": (100.0, 7.97e9, 0.6),
    "NVDA": (180.0, 24.3e9, 1.8),
}


@pytest.fixture
def client(monkeypatch) -> TestClient:
    def fake_load(ticker: str, cik: str) -> main.ExternalData:
        price, shares, beta = MARKET[ticker]
        return main.ExternalData(load_history(cik), market_snapshot(price, shares, beta), 0.042, False)

    monkeypatch.setattr(main, "load_external_data", fake_load)
    monkeypatch.setattr(main._ticker_cik_client, "get_cik", lambda t: TICKERS.get(t.upper()))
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

    # Defaults come from the company's own history and are reported.
    a, d = body["assumptions"], body["company_defaults"]
    assert a["near_term_growth"] == pytest.approx(d["near_term_growth"])
    assert a["near_term_growth_source"] == "company_history"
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
    assert body["assumptions"]["near_term_growth"] == pytest.approx(0.0960, abs=1e-4)
    assert body["assumptions"]["projection_years"] == 5
    assert body["wacc"]["debt_weight"] == pytest.approx(80.111e9 / (80.111e9 + 230.0 * 14_720_306_000))
    assert body["base_case_value_per_share"] == pytest.approx(119.26, abs=0.01)
    assert body["market_expectations"]["implied_near_term_growth"] == pytest.approx(0.4403, abs=1e-4)


def test_c4_target_margin_below_current_lowers_the_value(client: TestClient) -> None:
    default = client.post("/api/valuation/MSFT", json={}).json()
    current = default["metrics"]["current_fcf_margin"]
    lower = client.post("/api/valuation/MSFT", json={"target_fcf_margin": current - 0.10}).json()
    assert lower["assumptions"]["target_fcf_margin_source"] == "user"
    assert lower["base_case_value_per_share"] < default["base_case_value_per_share"]


def test_c6_implied_growth_reproduces_the_price(client: TestClient) -> None:
    body = client.post("/api/valuation/DDOG", json={}).json()
    implied = body["market_expectations"]["implied_near_term_growth"]
    assert implied is not None
    at_implied = client.post("/api/valuation/DDOG", json={"near_term_growth": implied}).json()
    assert at_implied["base_case_value_per_share"] == pytest.approx(MARKET["DDOG"][0], rel=1e-4)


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


def test_s3_demo_fallbacks_expire_quickly(monkeypatch) -> None:
    calls = []

    class FakeAlphaVantage:
        def __init__(self, key):
            pass

        def get_market_snapshot(self, ticker):
            calls.append(ticker)
            return AlphaVantageClient.demo_market_snapshot(reason="rate_limited")

    now = [0.0]
    monkeypatch.setattr(main, "AlphaVantageClient", FakeAlphaVantage)
    monkeypatch.setattr(main, "_market_cache", TTLCache(clock=lambda: now[0]))
    main._load_market("MSFT")
    main._load_market("MSFT")
    assert len(calls) == 1  # absorbs a burst of slider changes
    now[0] = main.FALLBACK_TTL + 1
    main._load_market("MSFT")
    assert len(calls) == 2  # ... but a failure doesn't stick for long


def test_s4_upstream_errors_are_not_echoed(monkeypatch) -> None:
    def boom(ticker, cik):
        raise RuntimeError("https://www.alphavantage.co/query?apikey=SECRET123 exploded")

    monkeypatch.setattr(main, "load_external_data", boom)
    monkeypatch.setattr(main._ticker_cik_client, "get_cik", lambda t: MICROSOFT)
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
    # With a 0.3 beta, WACC is ~5.8%: less than one point above 5% terminal growth.
    monkeypatch.setattr(
        main,
        "load_external_data",
        lambda t, c: main.ExternalData(load_history(c), market_snapshot(100.0, 7.97e9, 0.3), 0.042, False),
    )
    response = client.post("/api/valuation/WMT", json={"terminal_growth": 0.05})
    assert response.status_code == 422
    assert "below WACC" in response.json()["detail"]


def test_mixed_demo_and_live_sources_switch_to_matched_demo(monkeypatch) -> None:
    monkeypatch.setattr(
        main,
        "load_external_data",
        lambda t, c: main.ExternalData(load_history(c), market_snapshot(1.0, 1.0, is_demo=True), 0.042, True),
    )
    monkeypatch.setattr(main._ticker_cik_client, "get_cik", lambda t: MICROSOFT)
    body = TestClient(main.app).post("/api/valuation/MSFT", json={}).json()
    demo = body["demo_mode"]
    assert demo["financials"] and demo["market_data"]
    assert demo["financials_reason"] == demo["market_data_reason"] == "no_api_key"
    assert body["company_name"] == SECEdgarClient.demo_financial_history().company_name
    assert body["company_current_price"] == AlphaVantageClient.demo_market_snapshot().price


def test_share_count_after_a_split_uses_market_data(monkeypatch) -> None:
    history = load_history(NVIDIA)
    monkeypatch.setattr(
        main,
        "load_external_data",
        lambda t, c: main.ExternalData(history, market_snapshot(18.0, history.diluted_shares * 10, 1.8), 0.042, False),
    )
    monkeypatch.setattr(main._ticker_cik_client, "get_cik", lambda t: NVIDIA)
    body = TestClient(main.app).post("/api/valuation/NVDA", json={}).json()
    assert body["pipeline"]["shares_source"] == "market_data"
    assert body["pipeline"]["diluted_shares"] == pytest.approx(history.diluted_shares * 10)
    assert any("split" in w for w in body["data_warnings"])


def test_config_reports_booleans_only(monkeypatch) -> None:
    monkeypatch.setattr(main, "ALPHA_VANTAGE_API_KEY", "SECRET123")
    response = TestClient(main.app).get("/api/config")
    assert response.json() == {"alpha_vantage_configured": True, "fred_configured": bool(main.FRED_API_KEY)}
    assert "SECRET123" not in response.text
