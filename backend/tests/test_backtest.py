"""The backtest: forecasts use only what was filed by the origin date, match
what the app shows, and are scored against each year as first published."""

from __future__ import annotations

import copy
import gzip
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from base_rates import BaseRates, BaseRateTable, load_base_rates
from evaluation.backtest import (
    Observation,
    _vintage,
    fiscal_year_of,
    forecast,
    interval_metrics,
    load_vintages,
    origin_observations,
    point_metrics,
    realized_from,
    render_summary,
    run_backtest,
    summarize,
    write_results,
)
from evaluation.universe import UniverseMember
from schemas import ValuationRequest
from sec_parser import FinancialHistory
from store.repository import Repository
from tests.conftest import APPLE, DATADOG, TICKERS, load_companyfacts, load_history, market_snapshot
from valuation_service import build_valuation

FETCHED = datetime(2026, 12, 4, tzinfo=UTC)
FORECAST_FIELDS = ("growth_anchor", "model", "p10", "p50", "p90", "last_year", "historical_cagr", "anchor_flat")


def member(cik: str, period_end: str = "2018-01-01", tickers: str = "X") -> UniverseMember:
    return UniverseMember(cik, f"CIK {cik}", 3571, "", "CA", 2e9, "Revenues", period_end, tickers)


def stored(tmp_path: Path, *ciks: str, name: str = "eval.db") -> Repository:
    repo = Repository(tmp_path / name)
    for cik in ciks:
        repo.store_company_facts(cik, load_companyfacts(cik), FETCHED)
    return repo


def test_vintages_are_each_year_as_first_published(tmp_path: Path) -> None:
    vintages, skipped = load_vintages(stored(tmp_path, APPLE), APPLE, "2018-01-01")
    assert not skipped
    by_end = {v.period_end: v for v in vintages}
    fy2019 = by_end["2019-09-28"]
    assert fy2019.filed == "2019-10-31"
    assert fy2019.history.period_ends[-1] == "2019-09-28"  # nothing filed later is visible
    assert fy2019.growth == pytest.approx(260_174 / 265_595 - 1, abs=1e-5)  # Apple's FY2019 10-K
    assert all(v.history.period_ends[-1] == v.period_end for v in vintages)


def test_a_year_first_filed_as_a_comparative_is_not_an_origin(tmp_path: Path) -> None:
    # Datadog's FY2018 first appears in its FY2019 10-K (it listed in 2019).
    vintages, skipped = load_vintages(stored(tmp_path, DATADOG), DATADOG, "2018-01-01")
    assert vintages[0].period_end == "2019-12-31"
    assert skipped == {"year_not_current_when_filed": 1}


def test_future_filings_cannot_change_past_forecasts(tmp_path: Path) -> None:
    """Rewrite everything filed after a cutoff: later periods x1.4, restated
    earlier periods x0.9. Forecasts made by the cutoff can't move; what
    they're scored against must."""
    cutoff = "2022-12-31"
    altered = copy.deepcopy(load_companyfacts(APPLE))
    for tags in altered["facts"].values():
        for body in tags.values():
            for rows in body["units"].values():
                for row in rows:
                    if row["filed"] > cutoff:
                        row["val"] = row["val"] * (1.4 if row["end"] > cutoff else 0.9)
    original = stored(tmp_path, APPLE)
    rewritten = Repository(tmp_path / "altered.db")
    rewritten.store_company_facts(APPLE, altered, FETCHED)

    def observations(repo: Repository) -> list[Observation]:
        vintages, _ = load_vintages(repo, APPLE, "2018-01-01")
        rows = []
        for i in range(len(vintages)):
            rows += origin_observations(member(APPLE), vintages, i, (1, 2, 3), 500, load_base_rates())
        return [o for o in rows if o.origin_filed <= cutoff]

    before, after = observations(original), observations(rewritten)
    assert len(before) == len(after) > 10
    for a, b in zip(before, after, strict=True):
        assert [getattr(a, f) for f in FORECAST_FIELDS] == [getattr(b, f) for f in FORECAST_FIELDS]
    assert any(a.realized != b.realized for a, b in zip(before, after, strict=True))


def test_forecast_is_what_the_app_shows() -> None:
    history = load_history(APPLE)
    response = build_valuation("AAPL", history, market_snapshot(230.0, 15e9), 0.042, False, ValuationRequest())
    fc = forecast(history, load_base_rates().latest())
    assert fc.growth_anchor == pytest.approx(response.metrics.growth_anchor)
    assert fc.projection_years == response.assumptions.projection_years
    assert fc.target_margin == pytest.approx(response.assumptions.target_fcf_margin)
    assert fc.growth_sd == pytest.approx(response.monte_carlo.growth_sd)
    assert fc.margin_sd == pytest.approx(response.monte_carlo.margin_sd)

    base = history.revenue[-1]
    projected = [p for p in response.trajectory if p.is_projected]
    for h in (1, 3, 5):
        assert fc.growth[h - 1] == pytest.approx((projected[h - 1].revenue / base) ** (1 / h) - 1)
        assert fc.margin[h - 1] == pytest.approx(projected[h - 1].free_cash_flow / projected[h - 1].revenue)
    assert fc.growth[0] == pytest.approx(response.company_defaults.near_term_growth)  # the fade starts after year 1
    assert np.all(fc.growth_quantiles[0] < fc.growth_quantiles[2])


def history(ends: list[str], revenue: list[float]) -> FinancialHistory:
    return FinancialHistory(
        fiscal_years=[int(e[:4]) for e in ends], revenue=revenue, is_demo_data=False, period_ends=ends
    )


def test_realized_growth_chains_consecutive_years_and_stops_at_a_gap() -> None:
    ends = ["2018-12-31", "2019-12-31", "2020-12-31", "2022-12-31", "2023-12-31"]
    revenue = {"2017-12-31": 90.0, "2018-12-31": 100.0, "2019-12-31": 110.0, "2020-12-31": 132.0}
    revenue |= {"2021-12-31": 140.0, "2022-12-31": 150.0, "2023-12-31": 165.0}
    vintages = []
    for end in ends:
        prior = f"{int(end[:4]) - 1}-12-31"
        vintages.append(
            _vintage(end, f"{int(end[:4]) + 1}-02-20", history([prior, end], [revenue[prior], revenue[end]]))
        )
    realized = realized_from(vintages, 0, 5)
    assert [h for h, _, _ in realized] == [1, 2]  # FY2021's 10-K is missing: no 3-year outcome
    assert realized[0][1] == pytest.approx(0.10)
    assert realized[1][1] == pytest.approx((1.10 * 1.20) ** 0.5 - 1)
    assert realized_from(vintages, 3, 5)[0][1] == pytest.approx(0.10)  # resumes after the gap


def test_fiscal_years_follow_the_period_end() -> None:
    assert fiscal_year_of("2018-09-29") == 2018
    assert fiscal_year_of("2018-06-30") == 2018
    assert fiscal_year_of("2019-01-31") == 2018  # a retailer's year ending in January


def test_metrics() -> None:
    y = np.array([0.0, 0.1, 0.2, 0.5])
    point = point_metrics(np.array([0.1, 0.1, 0.1, 0.1]), y)
    assert point["mae"] == pytest.approx((0.1 + 0 + 0.1 + 0.4) / 4)
    assert point["median_ae"] == pytest.approx(0.1)
    assert point["bias"] == pytest.approx(0.1 - 0.2)

    iv = interval_metrics(np.full(4, 0.05), np.full(4, 0.15), np.full(4, 0.25), y)
    assert (iv["below_p10"], iv["inside_p10_p90"], iv["above_p90"]) == (0.25, 0.5, 0.25)
    assert iv["below_p50"] == 0.5
    # width 0.2 each, plus 2/0.2 = 10x the misses: 0.05 below, 0.25 above
    assert iv["interval_score"] == pytest.approx(0.2 + 10 * (0.05 + 0.25) / 4)


def test_end_to_end_over_the_fixtures(tmp_path: Path) -> None:
    ciks = list(TICKERS.values())
    repo = stored(tmp_path, *ciks)
    members = [member(cik, tickers="" if cik == DATADOG else "X") for cik in ciks]
    run = run_backtest(repo, members, n_trials=300)

    assert run.coverage["companies_with_origins"] == len(ciks)
    assert all(o.origin_filed < "2026-12-05" and o.realized == o.realized for o in run.observations)
    assert run.coverage["observations"]["revenue_growth_h1"] >= run.coverage["observations"]["revenue_growth_h5"] > 0
    records = summarize(run.observations)
    overall = next(
        r for r in records if r["quantity"] == "revenue_growth" and r["horizon"] == 1 and r["slice"] == "all"
    )
    assert overall["n"] == run.coverage["observations"]["revenue_growth_h1"]
    assert set(overall["baselines"]) == {"base_rate_only", "last_year", "historical_cagr", "anchor_flat", "zero"}
    assert any(r["slice"] == "no longer listed" for r in records)
    assert "## Revenue growth" in render_summary(run, records)

    write_results(run, records, tmp_path / "a")
    write_results(run, records, tmp_path / "b")
    assert (tmp_path / "a" / "observations.csv.gz").read_bytes() == (
        tmp_path / "b" / "observations.csv.gz"
    ).read_bytes()
    with gzip.open(tmp_path / "a" / "observations.csv.gz", "rt") as fh:
        assert len(fh.read().splitlines()) == len(run.observations) + 1


def _table(as_of: int, intercept: float) -> BaseRateTable:
    latest = load_base_rates().latest()
    growth = tuple((intercept, slope) for _, slope in latest.growth)
    return BaseRateTable(as_of, growth, latest.growth_scale, latest.margin, latest.margin_scale, {})


def test_each_forecast_uses_the_base_rates_known_before_its_origin(tmp_path: Path) -> None:
    """A forecast from FY t uses the table fitted on outcomes up to t-1,
    never a later one."""
    rates = BaseRates(tables=tuple(_table(year, intercept=year / 1e4) for year in range(2017, 2026)))
    vintages, _ = load_vintages(stored(tmp_path, APPLE), APPLE, "2018-01-01")
    for i, origin in enumerate(vintages):
        rows = origin_observations(member(APPLE), vintages, i, (1,), 200, rates)
        if not rows:
            continue
        table = rates.as_of(origin.fiscal_year - 1)
        assert table.as_of == origin.fiscal_year - 1
        assert rows[0].model == pytest.approx(table.expected_growth(rows[0].growth_anchor, origin.history.revenue[-1]))
