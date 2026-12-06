"""The equity risk premium (channel A): Damodaran's implied ERP, its
nowcast, the fitted coefficients, and how the valuation uses it."""

from __future__ import annotations

import io
import json
from dataclasses import dataclass, field
from datetime import date, datetime

import numpy as np
import openpyxl
import pytest

from erp import ERP_BOUNDS, ERP_SERIES, NOWCAST_PATH, ErpEstimate, load_nowcast, nowcast
from evaluation.erp import evaluate
from financial_models import DEFAULT_EQUITY_RISK_PREMIUM
from jobs.ingest import run_ingestion
from providers.base import ProviderError
from providers.damodaran import parse_implied_erp
from schemas import ValuationRequest
from tests.conftest import APPLE, load_history, market_snapshot
from tests.test_data_service import service
from valuation_service import build_valuation


def workbook(rows: list[list[object]], sheet: str = "Historical ERP") -> bytes:
    book = openpyxl.Workbook()
    ws = book.active
    ws.title = sheet
    for row in rows:
        ws.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


HEADER = ["Start of month", "S&P 500", "T.Bond Rate", "ERP (T12m)", "ERP (Smoothed)"]


def test_parses_the_headline_column_by_its_header() -> None:
    data = workbook(
        [
            ["Implied ERP by month"],
            HEADER,
            [datetime(2026, 10, 1), 7652, 0.0529, 0.037, 0.0567],
            [datetime(2026, 11, 1), 7580, 0.0494, 0.0379, 0.0581],
            ["Note: from September 2008", None, None, None, None],
            [datetime(2026, 12, 1), 7345, 0.0496, None, 0.0608],  # not filled in yet
        ]
    )
    assert parse_implied_erp(data) == [("2026-10-01", 3.7), ("2026-11-01", 3.79)]


def test_a_workbook_without_the_column_is_an_invalid_response() -> None:
    with pytest.raises(ProviderError):
        parse_implied_erp(workbook([["Start of month", "Something else"], [datetime(2026, 1, 1), 1.0]]))
    with pytest.raises(ProviderError):
        parse_implied_erp(b"not a workbook")


# --- The nowcast -------------------------------------------------------------------------------

COEFFICIENTS = {"BAA10Y": 0.3, "DGS10": 0.01, "VIXCLS": 0.025}


def test_nowcast_adds_each_change_times_its_coefficient() -> None:
    estimate = nowcast(
        4.0,
        "2026-11-01",
        {"BAA10Y": 1.5, "DGS10": 4.9, "VIXCLS": 16.0},
        {"BAA10Y": ("2026-12-03", 2.0), "DGS10": ("2026-12-03", 5.1), "VIXCLS": ("2026-12-04", 24.0)},
        COEFFICIENTS,
        today=date(2026, 12, 6),
    )
    assert estimate is not None
    assert estimate.value == pytest.approx((4.0 + 0.3 * 0.5 + 0.01 * 0.2 + 0.025 * 8.0) / 100)
    assert (estimate.published, estimate.published_as_of, estimate.as_of) == (0.04, "2026-11-01", "2026-12-04")
    assert estimate.changes == {"BAA10Y": 0.5, "DGS10": 0.2, "VIXCLS": 8.0}


def test_nowcast_skips_missing_series_clips_and_expires() -> None:
    only_vix = nowcast(4.0, "2026-12-01", {"VIXCLS": 20.0}, {"VIXCLS": ("2026-12-03", 22.0)}, COEFFICIENTS)
    assert only_vix is not None and only_vix.value == pytest.approx(0.0405) and set(only_vix.changes) == {"VIXCLS"}
    crash = nowcast(8.5, "2026-12-01", {"VIXCLS": 20.0}, {"VIXCLS": ("2026-12-03", 80.0)}, COEFFICIENTS)
    assert crash is not None and crash.value == ERP_BOUNDS[1]
    stale = nowcast(4.0, "2026-06-01", {}, {}, COEFFICIENTS, today=date(2026, 12, 6))
    assert stale is None


def test_the_committed_nowcast_beat_the_last_published_value() -> None:
    fitted = json.loads(NOWCAST_PATH.read_text())
    mae = fitted["mae_pp"]
    assert mae["nowcast"] < mae["last_published"] < mae["spread_mapping"] < mae["constant"]
    assert fitted["nowcast_better_years"] > fitted["years"] / 2
    coefficients = load_nowcast()
    assert coefficients["BAA10Y"] > 0 and coefficients["VIXCLS"] > 0  # more fear, higher premium


def test_the_evaluation_scores_only_what_was_known() -> None:
    # A premium that moves with the credit spread one-for-one: the nowcast
    # learns that from the months before and beats the last published value.
    rng = np.random.default_rng(7)
    months = [f"{y}-{m:02d}-01" for y in range(2008, 2016) for m in range(1, 13)]
    spread = np.cumsum(rng.normal(0, 0.2, len(months))) + 3.0
    erp = [(d, 5.0 + (s - 3.0)) for d, s in zip(months, spread, strict=True)]
    flat = [(d, 1.0) for d in months]
    series = {"BAA10Y": list(zip(months, spread.tolist(), strict=True)), "DGS10": flat, "VIXCLS": flat}
    result = evaluate(erp, series)
    assert result["mae_pp"]["nowcast"] < 0.01 < result["mae_pp"]["last_published"]
    assert result["coefficients"]["BAA10Y"] == pytest.approx(1.0, abs=1e-6)


# --- In the data service and the valuation ------------------------------------------------------


@dataclass
class FakeDamodaran:
    calls: list[str] = field(default_factory=list)
    configured: bool = True

    def implied_erp(self) -> list[tuple[str, float]]:
        self.calls.append("erp")
        return [("2026-11-01", 3.79), ("2026-12-01", 3.97)]


def test_ingestion_stores_the_premium_and_the_service_nowcasts_it(repo, providers, clock) -> None:
    providers.damodaran = FakeDamodaran()
    run_ingestion(repo, providers, ["AAPL"], now=clock)
    assert providers.damodaran.calls == ["erp"]
    stored = repo.latest_observation(ERP_SERIES)
    assert stored is not None and (stored.date, stored.value, stored.available_at) == ("2026-12-01", 3.97, "2026-12-04")
    # FakeFRED's series all read 4.18 then 4.21 (2026-12-02, 2026-12-03): none existed on 2026-12-01.
    repo.upsert_observations("BAA10Y", [("2026-11-28", 4.0)], source="fred", fetched_at=clock.now)
    estimate = service(repo, providers, clock, refresh=False).equity_risk_premium()
    assert estimate is not None and estimate.published == 0.0397
    assert estimate.changes == {"BAA10Y": pytest.approx(0.21)}
    assert estimate.value == pytest.approx((3.97 + load_nowcast()["BAA10Y"] * 0.21) / 100, abs=1e-5)


def test_without_a_stored_premium_there_is_no_estimate(repo, providers, clock) -> None:
    assert service(repo, providers, clock, refresh=False).equity_risk_premium() is None


ERP = ErpEstimate(0.04, "2026-12-01", 0.041, "2026-12-04", {"BAA10Y": 0.1})


def valuation(mode: str, erp: ErpEstimate | None):  # noqa: ANN201 - a ValuationResponse
    request = ValuationRequest(sentiment_mode=mode)
    return build_valuation("AAPL", load_history(APPLE), market_snapshot(230.0, 15e9), 0.042, False, request, erp=erp)


def test_apply_mode_discounts_at_the_market_premium() -> None:
    applied, inform, without = valuation("apply", ERP), valuation("inform", ERP), valuation("apply", None)
    assert applied.wacc.equity_risk_premium == 0.041
    assert inform.wacc.equity_risk_premium == without.wacc.equity_risk_premium == DEFAULT_EQUITY_RISK_PREMIUM
    signal = applied.market_signals.equity_risk_premium
    assert (signal.published, signal.nowcast, signal.constant, signal.applied) == (0.04, 0.041, 0.055, True)
    assert not inform.market_signals.equity_risk_premium.applied
    assert inform.market_signals.equity_risk_premium.nowcast == 0.041  # reported, not used
    assert without.market_signals.equity_risk_premium.published is None
    # A lower premium raises the value; locally, as the reported sensitivity says.
    assert applied.base_case_value_per_share > without.base_case_value_per_share
    near = ErpEstimate(0.04, "2026-12-01", 0.0415, "2026-12-04", {})
    change = valuation("apply", near).base_case_value_per_share - applied.base_case_value_per_share
    slope = applied.sensitivities.equity_risk_premium
    assert slope < 0
    assert change == pytest.approx(slope * 0.0005, rel=0.02)
