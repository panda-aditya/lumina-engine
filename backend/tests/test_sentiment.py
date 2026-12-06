"""Market sentiment: the public float and market multiple, the market
growth lines, regime readings, the free-data jobs, and a visitor's own
market-data key."""

from __future__ import annotations

import io
import logging
import math
import zipfile
from dataclasses import replace
from datetime import date

import pytest
from fastapi.testclient import TestClient

import data_service
import main
from api import deps
from base_rates import MULTIPLE_CLIP, load_base_rates, market_multiple
from data_service import ExternalData
from jobs.base_rates import Observation, attach_multiples, fit_table, public_float_at
from jobs.ingest import run_ingestion
from jobs.sentiment_data import aggregate_insider_zip, quarters_through
from schemas import ValuationRequest
from sec_parser import parse_company_facts
from sentiment import percentile, regime_reading
from tests.conftest import APPLE, DATADOG, load_history, market_snapshot
from tests.test_base_rates import synthetic
from tests.test_data_service import service
from valuation_service import build_valuation

# --- Public float and the market multiple ------------------------------------------------------


def test_market_multiple() -> None:
    assert market_multiple(None, 1e9) is None
    assert market_multiple(0.0, 1e9) is None
    assert market_multiple(5e9, 1e9) == pytest.approx(math.log(5))
    assert market_multiple(1e15, 1e9) == MULTIPLE_CLIP[1]
    assert market_multiple(1.0, 1e9) == MULTIPLE_CLIP[0]


def facts_with_float(rows: list[tuple[str, float, str]]) -> dict:
    revenue = [
        {
            "start": f"{y}-01-01",
            "end": f"{y}-12-31",
            "val": 1e9 * (1 + 0.1 * (y - 2019)),
            "form": "10-K",
            "filed": f"{y + 1}-02-15",
            "fy": y + 1,
            "fp": "FY",
        }
        for y in range(2019, 2025)
    ]
    public_float = [{"end": end, "val": val, "form": "10-K", "filed": filed} for end, val, filed in rows]
    return {
        "entityName": "Co",
        "facts": {
            "us-gaap": {"Revenues": {"units": {"USD": revenue}}},
            "dei": {"EntityPublicFloat": {"units": {"USD": public_float}}},
        },
    }


def test_parser_takes_the_public_float_reported_with_the_latest_year() -> None:
    history = parse_company_facts(
        facts_with_float(
            [("2023-06-30", 4e9, "2024-02-15"), ("2024-06-28", 6e9, "2025-02-15"), ("2025-06-30", 9e9, "2026-02-15")]
        )
    )
    assert history is not None and history.period_ends[-1] == "2024-12-31"
    # 2025-06-30 belongs to the next fiscal year; 2023-06-30 to the one before.
    assert (history.public_float, history.public_float_as_of) == (6e9, "2024-06-28")

    stale = parse_company_facts(facts_with_float([("2023-06-30", 4e9, "2024-02-15")]))
    assert stale is not None and stale.public_float is None  # 18 months old: not this year's


def test_the_backtest_panel_matches_floats_as_the_parser_does() -> None:
    rows = [("2023-06-30", 4e9, "a"), ("2024-06-28", 6e9, "b"), ("2025-06-30", 9e9, "c")]
    assert public_float_at(rows, "2024-12-31") == 6e9
    assert public_float_at(rows, "2022-12-31") is None
    obs = [Observation(2024, 2025, 2e9, 0.1, 0.05, 0.08, cik="1", end="2024-12-31")]
    assert attach_multiples(obs, {"1": rows})[0].multiple == pytest.approx(math.log(3))
    assert attach_multiples(obs, {})[0].multiple is None


def test_market_lines_are_fitted_only_with_enough_multiples() -> None:
    plain = synthetic(2000, 2017, 0.03)
    assert fit_table(plain, plain, 2017).growth_market is None
    # Growth rises with the multiple: the market line finds it.
    with_multiple = [replace(o, multiple=o.outcome - 0.03 - 0.3 * o.predictor) for o in plain]
    table = fit_table(with_multiple, with_multiple, 2017)
    assert table.growth_market is not None
    intercept, slope, market = table.growth_market[2]
    assert (intercept, slope, market) == pytest.approx((0.03, 0.3, 1.0), abs=0.02)
    assert table.observations["growth_market"] == 2000
    assert table.expected_growth(0.1, 3e9, multiple=0.05) == pytest.approx(0.03 + 0.03 + 0.05, abs=0.01)
    assert table.expected_growth(0.1, 3e9) == table.expected_growth(0.1, 3e9, multiple=None)


def test_committed_tables_say_a_richer_valuation_means_faster_growth() -> None:
    for year in (2017, 2021, 2025):
        table = load_base_rates().as_of(year)
        assert table.growth_market is not None
        assert all(0.0 < market < 0.05 for _, _, market in table.growth_market)


# --- In the app ------------------------------------------------------------------------------


def test_inform_mode_reports_the_market_multiple_but_changes_nothing() -> None:
    history = load_history(DATADOG)
    applied = build_valuation("DDOG", history, market_snapshot(120.0, 3.5e8), 0.042, False, ValuationRequest())
    inform = build_valuation(
        "DDOG", history, market_snapshot(120.0, 3.5e8), 0.042, False, ValuationRequest(sentiment_mode="inform")
    )
    signals = inform.market_signals
    assert signals.mode == "inform" and not signals.applied
    assert inform.assumptions.near_term_growth == pytest.approx(signals.growth_without_market)
    assert applied.assumptions.near_term_growth == pytest.approx(signals.growth_with_market)
    assert signals.growth_with_market != pytest.approx(signals.growth_without_market)


def test_without_a_public_float_growth_uses_size_and_recent_growth() -> None:
    history = replace(load_history(APPLE), public_float=None, public_float_as_of=None)
    response = build_valuation("AAPL", history, market_snapshot(230.0, 15e9), 0.042, False, ValuationRequest())
    signals = response.market_signals
    assert signals.public_float is None and signals.growth_with_market is None and not signals.applied
    assert response.assumptions.near_term_growth == pytest.approx(signals.growth_without_market)


# --- Market regime -----------------------------------------------------------------------------


def test_regime_readings() -> None:
    history = sorted(float(v) for v in range(1, 101))
    assert percentile(50.5, history) == 0.5
    assert regime_reading("VIXCLS", 10.0, history) == (0.09, "calm")
    assert regime_reading("VIXCLS", 95.0, history)[1] == "fearful"
    assert regime_reading("BAA10Y", 50.0, history)[1] == "normal"
    assert regime_reading("T10Y2Y", -0.3, history)[1] == "inverted"
    assert regime_reading("BAA10Y", 2.0, [])[1] == "no history"


def test_regime_is_reported_for_context() -> None:
    regime = (data_service.RegimeValue("VIXCLS", 30.0, "2026-12-04", [10.0, 15.0, 20.0, 25.0, 40.0]),)
    response = build_valuation(
        "AAPL", load_history(APPLE), market_snapshot(230.0, 15e9), 0.042, False, ValuationRequest(), regime=regime
    )
    (reading,) = response.market_signals.regime
    assert (reading.series, reading.value, reading.as_of, reading.percentile) == ("VIXCLS", 30.0, "2026-12-04", 0.8)


# --- Free-data jobs ----------------------------------------------------------------------------


def insider_zip(submissions: list[list[str]], trades: list[list[str]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr(
            "SUBMISSION.tsv",
            "ACCESSION_NUMBER\tFILING_DATE\tDOCUMENT_TYPE\tISSUERCIK\n"
            + "".join("\t".join(r) + "\n" for r in submissions),
        )
        z.writestr(
            "NONDERIV_TRANS.tsv",
            "ACCESSION_NUMBER\tTRANS_CODE\tTRANS_SHARES\tTRANS_PRICEPERSHARE\n"
            + "".join("\t".join(r) + "\n" for r in trades),
        )
    return buffer.getvalue()


def test_insider_trades_are_open_market_form_4s_by_filing_month() -> None:
    data = insider_zip(
        [
            ["a1", "31-JAN-2019", "4", "0000320193"],
            ["a2", "05-FEB-2019", "4", "0000320193"],
            ["a3", "05-FEB-2019", "4/A", "0000320193"],  # amendments would double count
        ],
        [
            ["a1", "P", "100", "10.0"],
            ["a1", "P", "50", "10.0"],  # one filing, two lines: one purchase filing
            ["a1", "M", "999", "1.0"],  # option exercise: not an open-market trade
            ["a2", "S", "10", "20.0"],
            ["a3", "S", "10", "20.0"],
        ],
    )
    assert aggregate_insider_zip(data) == {
        "320193": {"2019-01": [1500.0, 0.0, 1.0, 0.0], "2019-02": [0.0, 200.0, 0.0, 1.0]}
    }


def test_insider_quarters() -> None:
    quarters = quarters_through(date(2026, 12, 6))
    assert quarters[0] == (2009, 1) and quarters[-1] == (2026, 3)
    assert quarters_through(date(2026, 2, 1))[-1] == (2025, 4)


# --- A visitor's own market-data key -----------------------------------------------------------


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch) -> list:
    calls: list = []

    def fake_load(ticker: str, cik: str, market_key: str | None = None) -> ExternalData:
        calls.append(market_key)
        return ExternalData(load_history(cik), market_snapshot(230.0, 15e9), 0.042, False)

    monkeypatch.setattr(deps, "load_external_data", fake_load)
    monkeypatch.setattr(deps, "resolve_cik", lambda t: APPLE)
    return calls


def test_a_visitor_key_is_passed_for_the_request_only(captured: list) -> None:
    client = TestClient(main.app)
    assert client.post("/api/valuation/AAPL", json={}).status_code == 200
    assert (
        client.post("/api/valuation/AAPL", json={}, headers={"X-Alpha-Vantage-Key": "DEMOKEY12345"}).status_code == 200
    )
    assert captured == [None, "DEMOKEY12345"]
    # Anything that isn't a plain key is rejected before it's used.
    bad = client.post("/api/valuation/AAPL", json={}, headers={"X-Alpha-Vantage-Key": "x&apikey=1"})
    assert bad.status_code == 422 and "x&apikey" not in bad.text


def test_cors_allows_the_key_header() -> None:
    client = TestClient(main.app)
    origin = next(iter(deps.settings.frontend_origins))
    preflight = client.options(
        "/api/valuation/AAPL",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-alpha-vantage-key",
        },
    )
    assert preflight.status_code == 200
    assert "x-alpha-vantage-key" in preflight.headers["access-control-allow-headers"].lower()


def test_the_data_service_uses_the_visitor_key_without_storing_it(monkeypatch, repo, providers, clock, caplog) -> None:
    run_ingestion(repo, providers, ["AAPL"], now=clock)

    built: list[str] = []

    class VisitorProvider:
        def __init__(self, key: str) -> None:
            built.append(key)
            self.configured = True

        def market_quote(self, ticker: str):  # noqa: ANN201 - mirrors the real provider
            return providers.market.market_quote(ticker)

    monkeypatch.setattr(data_service, "AlphaVantageProvider", VisitorProvider)
    providers.market.configured = False  # the server has no key of its own
    svc = service(repo, providers, clock, refresh=True)
    clock.advance(days=1)
    with caplog.at_level(logging.DEBUG):
        snapshot = svc.market("AAPL", market_key="VISITORKEY123")
    assert built == ["VISITORKEY123"]
    assert not snapshot.is_demo_data
    assert "VISITORKEY123" not in caplog.text
    assert "VISITORKEY123" not in str(svc.repo.counts())
