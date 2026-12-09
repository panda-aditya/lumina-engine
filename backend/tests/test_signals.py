"""The signals tested after Phase 4 (short interest, news tone, spread
measures) and the Phase 5 return model: their data fetchers, features and
tests. The committed results say none of them is used; these tests check
that the machinery measuring that is right."""

from __future__ import annotations

import gzip
import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from evaluation import returns as ret
from evaluation.signals import (
    Row,
    compare_growth,
    compare_market_growth,
    compare_spread,
    insider_activity_at,
    news_tone_at,
    short_interest_at,
)
from jobs.base_rates import Observation
from jobs.sentiment_data import (
    SHARES_TAG,
    fetch_news_tone,
    fetch_public_float,
    fetch_short_interest,
    load_news_tone,
    load_public_float,
    load_short_interest,
    month_end_short_interest,
    news_companies,
    news_company_list,
    news_query,
    parse_tone_timeline,
    short_interest_months,
)
from providers.base import ProviderError

RESULTS = Path(__file__).resolve().parent.parent / "evaluation" / "results"


# --- Short interest ------------------------------------------------------------------------------


def test_month_end_keeps_each_symbols_latest_settlement() -> None:
    def row(symbol: str | None, settled: str, short: float, adv: float | None = None) -> dict[str, Any]:
        out = {"symbolCode": symbol, "settlementDate": settled, "currentShortPositionQuantity": short}
        return out if adv is None else out | {"averageDailyVolumeQuantity": adv}

    rows = [
        row("ABC", "2024-05-15", 1, 9),
        row("ABC", "2024-05-31", 50, 10),
        row("XYZ", "2024-05-31", 7),
        row(None, "2024-05-31", 7),
    ]
    assert month_end_short_interest(rows) == {"ABC": ["2024-05-31", 50.0, 10.0], "XYZ": ["2024-05-31", 7.0, 0.0]}


def test_short_interest_months_wait_for_publication() -> None:
    from datetime import date

    assert short_interest_months(date(2018, 2, 20))[-1] == (2018, 1)
    assert short_interest_months(date(2018, 2, 10))[-1] == (2017, 12)


def test_fetch_short_interest_pages_and_caches(tmp_path) -> None:
    calls: list[dict[str, Any]] = []

    def post(url: str, body: dict[str, Any]) -> list[dict[str, Any]]:
        calls.append(body)
        rows = [
            {"symbolCode": f"S{i}", "settlementDate": "2024-05-31", "currentShortPositionQuantity": i,
             "averageDailyVolumeQuantity": 2}
            for i in range(body["offset"], min(body["offset"] + body["limit"], 5))
        ]  # fmt: skip
        return rows

    assert fetch_short_interest(tmp_path, [(2024, 5)], post=post, page=2)["fetched"] == 1
    assert [c["offset"] for c in calls] == [0, 2, 4]
    window = {"startDate": "2024-05-24", "endDate": "2024-05-31", "fieldName": "settlementDate"}
    assert calls[0]["dateRangeFilters"][0] == window
    assert fetch_short_interest(tmp_path, [(2024, 5)], post=post)["cached"] == 1
    assert load_short_interest(tmp_path)["S3"] == [("2024-05-31", 3.0, 2.0)]

    def failing(url: str, body: dict[str, Any]) -> list[dict[str, Any]]:
        raise ProviderError("request_failed", "finra: no response")

    assert fetch_short_interest(tmp_path, [(2024, 6)], post=failing)["failed"] == 1


def test_days_to_cover_uses_a_recent_settlement_only() -> None:
    rows = [("2024-05-31", 300.0, 100.0), ("2024-12-31", 9000.0, 100.0)]
    assert short_interest_at(rows, "2024-06-30") == pytest.approx(math.log1p(3.0))
    assert short_interest_at(rows, "2024-09-30") is None  # 122 days stale
    assert short_interest_at(rows, "2025-01-15") == pytest.approx(math.log1p(30.0))  # capped
    assert short_interest_at(rows, "2024-01-01") is None


# --- News tone -----------------------------------------------------------------------------------


def test_news_query_strips_legal_suffixes() -> None:
    assert news_query("APPLE INC.") == '"Apple"'
    assert news_query("Johnson & Johnson") == '"Johnson & Johnson"'
    assert news_query("Walmart Inc.") == '"Walmart"'
    assert news_query("AES CORP") is None  # too short to search for


def test_tone_timeline_drops_days_without_news() -> None:
    points = [{"date": "20240102T000000Z", "value": -1.5}, {"date": "20240103T000000Z", "value": 0}]
    data = {"timeline": [{"data": points}]}
    assert parse_tone_timeline(data) == [("2024-01-02", -1.5)]
    assert parse_tone_timeline("not json") == []


def test_fetch_news_tone_resumes_and_skips(tmp_path) -> None:
    path = tmp_path / "news.json.gz"
    queries: list[str] = []

    def get(query: str, start: str, end: str, attempts: int = 4) -> Any:
        queries.append(query)
        if "Broken" in query:
            raise ProviderError("rate_limited", "gdelt: no answer")
        return {"timeline": [{"data": [{"date": "20240102T000000Z", "value": 2.0}]}]}

    companies = {"1": "Apple Inc.", "2": "Broken Widgets Corp", "3": "AES CORP"}
    assert fetch_news_tone(path, companies, get=get, end="20170301000000") == {
        "fetched": 1, "cached": 0, "skipped": 1, "failed": 1
    }  # fmt: skip
    assert fetch_news_tone(path, {"1": "Apple Inc."}, get=get)["cached"] == 1
    assert queries == ['"Apple"', '"Broken Widgets"']
    assert load_news_tone(path) == {"1": [("2024-01-02", 2.0)]}


def test_news_tone_splits_a_range_gdelt_refuses(tmp_path) -> None:
    # GDELT refuses more than about a year of a much-reported name; each half is asked for instead.
    calls: list[tuple[str, str, int]] = []

    def get(query: str, start: str, end: str, attempts: int = 4) -> Any:
        calls.append((start, end, attempts))
        days = (datetime.strptime(end, "%Y%m%d%H%M%S") - datetime.strptime(start, "%Y%m%d%H%M%S")).days
        if days > 400:
            raise ProviderError("rate_limited", "gdelt: no answer")
        points = [{"date": start[:8] + "T000000Z", "value": 1.0}, {"date": end[:8] + "T000000Z", "value": 3.0}]
        return {"timeline": [{"data": points}]}

    path = tmp_path / "news.json.gz"
    counts = fetch_news_tone(path, {"1": "Apple Inc."}, get=get, end="20200101000000")
    assert counts["fetched"] == 1
    assert calls[0] == ("20170101000000", "20200101000000", 1)  # a splittable range is not retried
    tone = load_news_tone(path)["1"]
    dates = [d for d, _ in tone]
    assert dates == sorted(set(dates))  # the halves' shared days appear once
    assert dates[0] == "2017-01-01" and dates[-1] == "2020-01-01"
    assert all(a for _, _, a in calls)


def test_news_tone_gives_up_on_a_short_range_gdelt_refuses(tmp_path) -> None:
    calls: list[int] = []

    def get(query: str, start: str, end: str, attempts: int = 4) -> Any:
        calls.append(attempts)
        raise ProviderError("rate_limited", "gdelt: no answer")

    counts = fetch_news_tone(tmp_path / "n.json.gz", {"1": "Apple Inc."}, get=get, end="20170301000000")
    assert counts["failed"] == 1 and calls == [4]


def write_frame(directory: Path, name: str, rows: list[dict[str, Any]]) -> None:
    with gzip.open(directory / f"{name}.json.gz", "wt", encoding="utf-8") as f:
        json.dump(rows, f)


def test_news_companies_rank_on_believable_floats(tmp_path) -> None:
    revenue = [
        {"cik": 1, "entityName": "Big Co", "val": 4e11},
        {"cik": 2, "entityName": "Car Wash Co", "val": 9e8},  # floats reported 1,000 times too large
        {"cik": 3, "entityName": "Mid Co", "val": 5e10},
        {"cik": 4, "entityName": "Typo Co", "val": 6e9},  # one float a million times too large
        {"cik": 5, "entityName": "Old Co", "val": 1e12},  # no float since 2016
    ]
    write_frame(tmp_path, "Revenues_CY2023", revenue)
    floats = {
        2015: [(5, 9e11)],
        2021: [(1, 2e12), (2, 1.4e12), (3, 3e11), (4, 4e15), (6, 9e12)],  # 6 has no revenue, so no name
        2022: [(1, 2.4e12), (2, 9e11), (3, 2e11), (4, 5e9)],
        2023: [(1, 3e12), (2, 8e11), (3, 2.5e11), (4, 6e9)],
    }
    for year, rows in floats.items():
        dated = [{"cik": c, "end": f"{year}-06-30", "val": v, "accn": f"{c}-{year}"} for c, v in rows]
        write_frame(tmp_path, f"EntityPublicFloat_CY{year}Q2I", dated)

    assert list(news_companies(tmp_path, 10).items()) == [("1", "Big Co"), ("3", "Mid Co"), ("4", "Typo Co")]
    assert news_companies(tmp_path, 1) == {"1": "Big Co"}


def test_news_company_list_reads_the_committed_list_and_rebuilds_on_request(tmp_path) -> None:
    listed = tmp_path / "news_companies.json"
    listed.write_text(json.dumps({"9": "Nine Co", "8": "Eight Co", "7": "Seven Co"}), encoding="utf-8")
    assert list(news_company_list(tmp_path, listed, 2)) == ["9", "8"]

    with pytest.raises(SystemExit, match="No SEC frames"):
        news_company_list(tmp_path, listed, 2, rebuild=True)

    write_frame(tmp_path, "Revenues_CY2023", [{"cik": 1, "entityName": "Big Co", "val": 4e11}])
    write_frame(tmp_path, "EntityPublicFloat_CY2023Q2I", [{"cik": 1, "end": "2023-06-30", "val": 3e12}])
    assert news_company_list(tmp_path, listed, 2, rebuild=True) == {"1": "Big Co"}
    assert json.loads(listed.read_text(encoding="utf-8")) == {"1": "Big Co"}


def test_news_tone_needs_a_month_of_coverage() -> None:
    days = [(f"2024-{m:02d}-{d:02d}", 1.0 if m < 10 else 3.0) for m in range(1, 13) for d in (5, 10, 15, 20, 25)]
    mean, change, sd = news_tone_at(days, "2024-12-31") or (0, 0, 0)
    assert change == pytest.approx(2.0) and sd > 0 and 1.0 < mean < 3.0
    assert news_tone_at(days[:10], "2024-12-31") is None


# --- Spread inputs and the rolling comparisons -------------------------------------------------


def test_insider_activity_counts_the_twelve_filing_months_to_the_year_end() -> None:
    months = {"2023-12": [0, 0, 1, 1], "2024-06": [0, 0, 2, 0], "2024-12": [0, 0, 0, 3], "2025-01": [0, 0, 9, 9]}
    assert insider_activity_at(months, "2024-12-31") == pytest.approx(math.log1p(5))


def panel_rows(signal_strength: float, years: range = range(2012, 2022)) -> list[Row]:
    """Synthetic company-years whose growth is partly `signal_strength` x a
    feature the base line doesn't see."""
    rng = np.random.default_rng(3)
    rows = []
    for year in years:
        for i in range(500):
            revenue = [2e8, 6e8, 3e9, 2e10][i % 4]
            anchor, signal, multiple = rng.normal(0.05, 0.1), rng.normal(), rng.normal()
            outcome = 0.02 + 0.5 * anchor + 0.01 * multiple + signal_strength * signal + rng.normal(0, 0.1)
            obs = Observation(year, year + 1, revenue, anchor, 0.1, outcome, cik=str(i), end=f"{year}-12-31")
            rows.append(Row(obs, {"multiple": multiple, "signal": signal, "noise": rng.normal()}))
    return rows


def test_a_real_signal_passes_and_noise_does_not() -> None:
    rows = panel_rows(0.05)
    assert compare_growth(rows, ("signal",), range(2014, 2021))["passes"]
    assert not compare_growth(rows, ("noise",), range(2014, 2021))["passes"]


def test_a_spread_input_passes_only_if_it_predicts_the_miss_size() -> None:
    rng = np.random.default_rng(5)
    rows = panel_rows(0.0)
    for r in rows:  # misses twice as wide where "wide" is set
        wide = float(rng.random() < 0.5)
        r.features["wide"] = wide
        r.obs = Observation(**{**r.obs.__dict__, "outcome": r.obs.outcome + wide * rng.normal(0, 0.2)})
    result = compare_spread(rows, ("wide",), range(2014, 2021))
    assert result["passes"] and abs(result["coverage"]["candidate"] - 0.8) < 0.03
    assert not compare_spread(rows, ("noise",), range(2014, 2021))["passes"]


def market_observations(effect: float, years: range = range(2010, 2022)) -> list[Observation]:
    """Synthetic company-years whose next-year growth rises `effect` per
    unit of market multiple; every fifth has no multiple."""
    rng = np.random.default_rng(7)
    out = []
    for year in years:
        for i in range(400):
            anchor, multiple = rng.normal(0.05, 0.1), rng.normal()
            outcome = 0.02 + 0.4 * anchor + effect * multiple + rng.normal(0, 0.1)
            out.append(
                Observation(
                    year,
                    year + 1,
                    [2e8, 6e8, 3e9, 2e10][i % 4],
                    anchor,
                    0.1,
                    outcome,
                    cik=str(i),
                    multiple=None if i % 5 == 0 else multiple,
                )
            )
    return out


def test_the_market_multiple_test_compares_the_apps_two_growth_lines() -> None:
    result = compare_market_growth(market_observations(0.03), range(2014, 2021))
    assert result["passes"] and result["years_better"] == "7 of 7"
    assert result["observations"] == 7 * 320 and result["coverage"] == pytest.approx(0.8)
    assert not compare_market_growth(market_observations(0.0), range(2014, 2021))["passes"]


def test_committed_results_adopt_nothing() -> None:
    signals = json.loads((RESULTS / "signals.json").read_text())
    passing = {
        (group, name) for group in ("growth", "spread") for name, item in signals[group].items() if item["passes"]
    }
    # Insider activity meets the rolling-origin bar for the growth range only just (a fifth
    # year won by 0.008 points), and hasn't been through the app's backtest, so it isn't
    # used (docs/sentiment.md, G).
    assert passing == {("spread", "insider_activity")}
    insider = signals["spread"]["insider_activity"]
    assert insider["years_better"] == "5 of 8"
    assert insider["pooled_pinball_pp"]["base"] - insider["pooled_pinball_pp"]["candidate"] < 0.02
    # The market multiple, already used for growth, still earns its place; not for margins.
    market = signals["market_multiple"]
    assert market["growth"]["passes"] and market["growth"]["years_better"] == "8 of 8"
    assert not market["fcf_margin_5y"]["passes"]
    returns = json.loads((RESULTS / "returns.json").read_text())
    assert returns["models"]["all"]["brier_skill_vs_coin"] < 0.005


# --- The Phase 5 return proxy ------------------------------------------------------------------


def test_dei_frames_are_cached_by_tag(tmp_path) -> None:
    class FakeSEC:
        def frame(self, tag: str, period: str, unit: str = "USD", taxonomy: str = "us-gaap") -> list[dict[str, Any]]:
            assert (tag, unit, taxonomy) == (SHARES_TAG, "shares", "dei")
            return [{"cik": 7, "end": "2024-07-25", "val": 1000, "accn": "a"}]

    assert fetch_public_float(FakeSEC(), tmp_path, [2024], tag=SHARES_TAG, unit="shares")["fetched"] == 4
    assert load_public_float(tmp_path, SHARES_TAG) == {"7": [("2024-07-25", 1000.0, "a")]}
    assert load_public_float(tmp_path) == {}


def test_float_returns_are_per_share_and_skip_splits() -> None:
    floats = {2020: 100.0, 2021: 150.0, 2022: 300.0, 2023: 330.0}
    shares = [
        ("2020-07-25", 10.0, ""),
        ("2021-07-25", 10.0, ""),
        ("2022-07-25", 20.0, ""),  # a 2-for-1 split
        ("2023-08-01", 20.2, ""),
    ]
    out = ret.float_returns(floats, shares)
    assert out[2020] == pytest.approx(math.log(1.5))
    assert 2021 not in out  # the share count doubled
    assert out[2022] == pytest.approx(math.log(1.1) - math.log(1.01))
    assert ret.shares_near(shares, "2024-06-30") is None


def test_june_floats_and_insider_ratio() -> None:
    rows = [("2023-06-30", 1.0, ""), ("2023-12-31", 2.0, ""), ("2024-06-28", 3.0, "")]
    assert ret.june_floats(rows) == {2023: 1.0, 2024: 3.0}
    months = {"2023-06": [0, 0, 5, 0], "2023-07": [0, 0, 3, 1], "2024-06": [0, 0, 0, 2], "2024-07": [0, 0, 9, 9]}
    assert ret.insider_ratio(months, 2024) == pytest.approx((3 - 3) / 6)
    assert ret.insider_ratio({}, 2024) == 0.0


def test_logistic_fit_recovers_a_known_slope() -> None:
    rng = np.random.default_rng(11)
    x = rng.uniform(-0.5, 0.5, (20000, 1))
    y = (rng.random(20000) < 1 / (1 + np.exp(-(0.2 + 2.0 * x[:, 0])))).astype(float)
    b = ret.fit_logistic(x, y, l2=0.0)
    assert b == pytest.approx([0.2, 2.0], abs=0.1)


def test_walk_forward_finds_skill_only_where_there_is_some() -> None:
    rng = np.random.default_rng(13)
    rows = []
    for year in range(ret.FIRST_YEAR, ret.LAST_YEAR + 1):
        for i in range(300):
            signal, noise = rng.normal(), rng.normal()
            rows.append(ret.Row(str(i), year, 0.05 * signal + rng.normal(0, 0.1), {"value": signal, "momentum": noise}))
    ret.rank_within_years(rows)
    skilled = ret.walk_forward(rows, ("value",), ret.FIRST_TEST_YEAR)
    unskilled = ret.walk_forward(rows, ("momentum",), ret.FIRST_TEST_YEAR)
    assert skilled["mean_ic"] > 0.3 and skilled["brier_skill_vs_coin"] > 0.05
    assert abs(unskilled["mean_ic"]) < 0.05 and unskilled["brier_skill_vs_coin"] < 0.01


def test_gzip_round_trip_of_cached_short_interest(tmp_path) -> None:
    with gzip.open(tmp_path / "2024-05.json.gz", "wt") as f:
        json.dump({"ABC": ["2024-05-31", 5.0, 1.0]}, f)
    assert load_short_interest(tmp_path) == {"ABC": [("2024-05-31", 5.0, 1.0)]}
