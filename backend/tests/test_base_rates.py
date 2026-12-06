"""Base rates: the committed tables are sane and point-in-time, and the job
that fits them reads SEC frames the way the parser reads filings."""

from __future__ import annotations

import gzip
import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import numpy as np
import pytest

from base_rates import MIN_GROWTH_SD, BaseRates, load_base_rates, log_size, size_bucket
from jobs.base_rates import (
    FIRST_TABLE,
    Observation,
    build_panel,
    fetch_frames,
    fit_table,
    frame_path,
    history_years,
    last_complete_year,
    load_frames,
    observations,
    quantile_regression,
)
from providers.base import NOT_FOUND, REQUEST_FAILED, ProviderError
from schemas import ValuationRequest
from tests.conftest import DATADOG, load_history, market_snapshot
from valuation_service import build_valuation

# --- The committed tables ---------------------------------------------------------------------


def test_size_buckets_and_log_size() -> None:
    assert [size_bucket(r) for r in (5e7, 2.5e8, 9.9e8, 1e9, 5e10)] == [0, 1, 1, 2, 3]
    assert log_size(1e9) == 0.0
    assert (log_size(1e6), log_size(1e13)) == (-1.0, 2.0)


def test_committed_tables_cover_every_backtest_origin() -> None:
    rates = load_base_rates()
    years = [t.as_of for t in rates.tables]
    assert years[0] == FIRST_TABLE
    assert years == list(range(years[0], years[-1] + 1))
    assert rates.as_of(2030) is rates.latest()
    assert rates.as_of(2019).as_of == 2019
    with pytest.raises(LookupError):
        rates.as_of(FIRST_TABLE - 1)


@pytest.mark.parametrize("year", [2017, 2021, 2025])
def test_committed_tables_are_plausible(year: int) -> None:
    t = load_base_rates().as_of(year)
    for intercept, slope in t.growth:
        assert 0.0 < intercept < 0.06  # companies with no recent growth grow a little
        assert 0.1 < slope < 0.6  # most of an unusual growth rate doesn't persist
    # Larger companies revert harder.
    assert [slope for _, slope in t.growth] == sorted((slope for _, slope in t.growth), reverse=True)

    big = 3e9
    assert t.expected_growth(0.40, big) < 0.40 / 2
    assert t.growth_sd(0.05, 0.15, big) > t.growth_sd(0.05, 0.03, big) >= MIN_GROWTH_SD
    assert t.growth_sd(0.50, 0.08, big) > t.growth_sd(0.05, 0.08, big)

    # Margins persist; a large cash-burning company is near breakeven five years on, not at 15%.
    # (For large companies how deep the burn is barely predicts the outcome, so the
    # negative side isn't required to be monotonic.)
    assert t.expected_margin(0.25, big) == pytest.approx(0.25, abs=0.06)
    for revenue in (2e8, big, 5e10):
        assert all(-0.15 < t.expected_margin(m, revenue) < 0.06 for m in (-0.3, -0.1, -0.02))
        margins = [t.expected_margin(m, revenue) for m in np.linspace(0.0, 0.4, 9)]
        assert margins == sorted(margins)


def test_tables_round_trip_through_json() -> None:
    t = load_base_rates().latest()
    assert type(t).from_json(json.loads(json.dumps(t.to_json()))) == t


# --- In the app ---------------------------------------------------------------------------


def test_a_company_that_isnt_fcf_positive_gets_the_base_rate_margin() -> None:
    history = load_history(DATADOG)
    n = len(history.revenue)
    burning = replace(history, operating_cash_flow=[-0.1 * r for r in history.revenue], capex=[0.0] * n)
    response = build_valuation("DDOG", burning, market_snapshot(120.0, 3.5e8), 0.042, False, ValuationRequest())

    table = load_base_rates().latest()
    expected = table.expected_margin(response.metrics.current_fcf_margin, history.revenue[-1])
    assert response.assumptions.target_fcf_margin_source == "base_rate"
    assert response.assumptions.target_fcf_margin == pytest.approx(expected)
    assert response.company_defaults.target_fcf_margin_source == "base_rate"
    assert any("isn't FCF-positive" in w and "median five years later" in w for w in response.data_warnings)


# --- Fitting ------------------------------------------------------------------------------


def row(cik: int, end: str, val: float, loc: str = "US-CA") -> dict:
    return {"cik": cik, "end": end, "val": val, "loc": loc, "entityName": f"Co {cik}", "accn": "x"}


def test_panel_picks_values_as_the_parser_does() -> None:
    panel = build_panel(
        [
            ("Revenues", [row(1, "2019-12-31", 120.0), row(2, "2020-06-30", 50.0, loc="GB")]),
            ("RevenueFromContractWithCustomerExcludingAssessedTax", [row(1, "2019-12-31", 100.0)]),
            ("SalesRevenueGoodsNet", [row(1, "2019-12-31", 999.0), row(1, "2018-12-31", 90.0)]),
            ("NetCashProvidedByUsedInOperatingActivitiesContinuingOperations", [row(1, "2019-12-31", 1.0)]),
            ("NetCashProvidedByUsedInOperatingActivities", [row(1, "2019-12-31", 30.0)]),
            ("PaymentsToAcquirePropertyPlantAndEquipment", [row(1, "2019-12-31", 10.0)]),
            ("ShareBasedCompensation", [row(1, "2019-12-31", 5.0)]),
        ]
    )
    co = panel["1"]
    assert co[2019].revenue == 120.0  # the largest primary tag wins over a fallback
    assert co[2018].revenue == 90.0  # a fallback tag fills a year the primary tags miss
    assert co[2019].cfo == 30.0  # cash-flow tags in priority order
    assert co[2019].fcf == pytest.approx(30.0 - 10.0 - 5.0)
    assert co[2018].fcf is None
    assert panel["2"][2020].us is False  # June year ends belong to that calendar year


def panel_of(revenue: dict[int, float]) -> dict:
    return build_panel([("Revenues", [row(1, f"{y}-12-31", v) for y, v in revenue.items()])])


def years_of(revenue: dict[int, float]) -> dict:
    return panel_of(revenue)["1"]


def test_history_stops_at_a_gap_or_a_scope_change() -> None:
    years = years_of({2012: 100.0, 2013: 400.0, 2014: 420.0, 2016: 450.0, 2017: 460.0})
    assert history_years(years, 2014) == [2013, 2014]  # 100 -> 400 is a change of scope
    assert history_years(years, 2017) == [2016, 2017]  # 2015 is missing
    long = years_of({y: 100.0 + y for y in range(2009, 2020)})
    assert history_years(long, 2019) == list(range(2014, 2020))  # at most six years


def test_observations() -> None:
    revenue = {2010: 1e9, 2011: 1.1e9, 2012: 1.21e9, 2013: 3.0e9}
    growth, _ = observations(panel_of(revenue))
    by_origin = {o.fiscal_year: o for o in growth}
    assert by_origin[2011].outcome == pytest.approx(0.10)
    assert by_origin[2011].predictor == pytest.approx(0.10)  # the growth anchor
    assert by_origin[2011].outcome_year == 2012
    assert 2012 not in by_origin  # +148% next year: a change of scope, left out
    assert 2010 not in by_origin  # one year of history

    def cash_flows(cfo_share: float) -> list[tuple[str, list[dict]]]:
        years = range(2010, 2018)
        return [
            ("Revenues", [row(1, f"{y}-12-31", 1e9) for y in years]),
            ("NetCashProvidedByUsedInOperatingActivities", [row(1, f"{y}-12-31", cfo_share * 1e9) for y in years]),
            ("PaymentsToAcquirePropertyPlantAndEquipment", [row(1, f"{y}-12-31", 0.0) for y in years]),
        ]

    _, margin = observations(build_panel(cash_flows(0.2)))
    first = margin[0]
    assert (first.fiscal_year, first.outcome_year) == (2010, 2015)
    assert first.predictor == pytest.approx(0.2) and first.outcome == pytest.approx(0.2)
    assert [o.fiscal_year for o in margin] == [2010, 2011, 2012]  # five years of outcomes needed
    assert observations(build_panel(cash_flows(0.2)[:1]))[1] == []  # no cash flows, no margin


def test_quantile_regression() -> None:
    rng = np.random.default_rng(0)
    y = rng.normal(size=2001)
    ones = np.ones((y.size, 1))
    assert quantile_regression(ones, y, 0.5)[0] == pytest.approx(np.median(y), abs=1e-3)
    assert quantile_regression(ones, y, 0.8)[0] == pytest.approx(np.quantile(y, 0.8), abs=1e-2)
    x = np.column_stack([np.ones(200), np.linspace(0, 1, 200)])
    assert quantile_regression(x, 1 + 2 * x[:, 1], 0.5) == pytest.approx([1.0, 2.0], abs=1e-4)


def synthetic(n: int, outcome_year: int, outcome: float) -> list[Observation]:
    rng = np.random.default_rng(outcome_year)
    return [
        Observation(
            fiscal_year=outcome_year - 1,
            outcome_year=outcome_year,
            revenue=float(rev),
            predictor=float(p),
            volatility=0.05,
            outcome=outcome + 0.3 * float(p) + float(e),
        )
        for rev, p, e in zip(
            10 ** rng.uniform(8, 11, n), rng.uniform(-0.1, 0.4, n), rng.normal(0, 0.05, n), strict=True
        )
    ]


def test_a_table_never_sees_outcomes_after_its_year() -> None:
    known = synthetic(2000, 2017, 0.03)
    later = synthetic(2000, 2018, 0.50)  # a wildly different later year
    t2017 = fit_table(known, known, 2017)
    assert fit_table(known + later, known + later, 2017) == t2017
    assert fit_table(known + later, known + later, 2018).growth != t2017.growth
    assert t2017.observations == {"growth": 2000, "margin": 2000}
    intercept, slope = t2017.growth[2]
    assert (intercept, slope) == pytest.approx((0.03, 0.3), abs=0.01)
    assert BaseRates((t2017,)).as_of(2017) is t2017


def test_last_complete_year() -> None:
    assert last_complete_year(date(2026, 12, 6)) == 2025
    assert last_complete_year(date(2026, 9, 1)) == 2024  # FY2025 10-Ks can still be on the way


class FakeSEC:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def frame(self, tag: str, period: str) -> list[dict]:
        self.calls.append((tag, period))
        if tag == "SalesRevenueNet":
            raise ProviderError(NOT_FOUND, "sec: HTTP 404")
        if tag == "Revenues" and period == "CY2020":
            raise ProviderError(REQUEST_FAILED, "sec: HTTP 503 after 3 attempts")
        return [row(1, f"{period[2:]}-12-31", 1e9)]


def test_fetch_caches_frames_and_retries_failures(tmp_path: Path) -> None:
    sec = FakeSEC()
    first = fetch_frames(sec, tmp_path, [2019, 2020])
    assert first["absent"] == 2 and first["failed"] == 1
    with gzip.open(frame_path(tmp_path, "SalesRevenueNet", 2019), "rt") as f:
        assert json.load(f) == []  # the tag didn't exist: cached as empty
    assert not frame_path(tmp_path, "Revenues", 2020).exists()  # a failure isn't cached

    sec.calls.clear()
    second = fetch_frames(sec, tmp_path, [2019, 2020])
    assert sec.calls == [("Revenues", "CY2020")]
    assert second["failed"] == 1
    assert {tag for tag, _ in load_frames(tmp_path)} >= {"Revenues", "SalesRevenueNet"}
