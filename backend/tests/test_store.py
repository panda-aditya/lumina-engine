"""Point-in-time store: exact round trips, as-of reads, budgets, migrations."""

from __future__ import annotations

import copy
import sqlite3
from datetime import UTC, date, datetime, timedelta

import pytest

from sec_parser import parse_company_facts, trim_company_facts
from store.repository import Repository
from store.schema import MIGRATIONS
from tests.conftest import APPLE, TICKERS, load_companyfacts

NOW = datetime(2026, 12, 5, 22, 30, tzinfo=UTC)


@pytest.mark.parametrize("cik", list(TICKERS.values()))
def test_stored_facts_parse_exactly_like_the_filing(repo: Repository, cik: str) -> None:
    data = load_companyfacts(cik)
    assert repo.store_company_facts(cik, data, NOW) > 0
    assert parse_company_facts(repo.company_facts(cik)) == parse_company_facts(data)


def test_storing_the_same_filing_twice_adds_nothing(repo: Repository) -> None:
    data = load_companyfacts(APPLE)
    first = repo.store_company_facts(APPLE, data, NOW)
    assert repo.store_company_facts(APPLE, data, NOW + timedelta(days=1)) == 0
    record = repo.company(APPLE)
    assert record.n_facts == first
    assert record.facts_fetched_at == NOW + timedelta(days=1)
    assert record.name == "Apple Inc."


def test_as_of_reads_only_what_was_public(repo: Repository) -> None:
    repo.store_company_facts(APPLE, load_companyfacts(APPLE), NOW)
    # Apple's FY2025 10-K (year ended 2025-09-27) was filed on 2025-10-31.
    before = parse_company_facts(repo.company_facts(APPLE, as_of=date(2025, 10, 30)))
    after = parse_company_facts(repo.company_facts(APPLE, as_of=date(2025, 10, 31)))
    assert before.period_ends[-1] == "2024-09-28"
    assert before.balance_sheet.as_of == "2025-06-28"  # the latest 10-Q then
    assert after.period_ends[-1] == "2025-09-27"
    assert after.balance_sheet.as_of == "2025-09-27"
    # Nothing in the as-of document was filed after the as-of date.
    facts = repo.company_facts(APPLE, as_of=date(2025, 10, 30))["facts"]
    filed = [f["filed"] for ns in facts.values() for tag in ns.values() for rows in tag["units"].values() for f in rows]
    assert max(filed) <= "2025-10-30"


def test_restatements_add_rows_and_the_latest_wins(repo: Repository) -> None:
    data = load_companyfacts(APPLE)
    repo.store_company_facts(APPLE, data, NOW)
    original = parse_company_facts(repo.company_facts(APPLE))

    restated = copy.deepcopy(data)
    end = original.period_ends[-1]
    # Restate the latest fiscal year's revenue in every revenue tag that reports it.
    for tag, body in restated["facts"]["us-gaap"].items():
        if tag not in ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"):
            continue
        rows = body["units"]["USD"]
        annual = [r for r in rows if r["end"] == end and r.get("fp") == "FY" and r.get("form") == "10-K"]
        for row in annual:
            rows.append({**row, "val": row["val"] * 1.01, "accn": "0000000000-27-000001", "filed": "2027-01-15"})

    assert repo.store_company_facts(APPLE, restated, NOW + timedelta(days=60)) >= 1
    assert parse_company_facts(repo.company_facts(APPLE)).revenue[-1] == pytest.approx(original.revenue[-1] * 1.01)
    # ... while a backtest as of before the restatement still sees the original.
    as_filed = parse_company_facts(repo.company_facts(APPLE, as_of=date(2027, 1, 14)))
    assert as_filed.revenue[-1] == pytest.approx(original.revenue[-1])


def test_trim_keeps_only_what_the_parser_reads() -> None:
    data = load_companyfacts(APPLE)
    noisy = copy.deepcopy(data)
    noisy["facts"]["us-gaap"]["SomeUnusedTag"] = {"units": {"USD": [{"end": "2025-01-01", "val": 1, "form": "10-K"}]}}
    noisy["facts"]["ifrs-full"] = {"Revenue": {"units": {}}}
    assert trim_company_facts(noisy) == data
    assert trim_company_facts(data, since="2025-01-01") != data


def test_unknown_company_is_none(repo: Repository) -> None:
    assert repo.company("123") is None
    assert repo.company_facts("123") is None


def test_market_snapshots_are_kept_as_history(repo: Repository) -> None:
    for days, price in ((0, 100.0), (1, 101.0)):
        repo.add_market_snapshot(
            "aapl",
            NOW + timedelta(days=days),
            price=price,
            price_as_of=None,
            market_cap=None,
            shares_outstanding=None,
            beta=None,
            source="test",
        )
    assert repo.latest_market_snapshot("AAPL").price == 101.0
    assert repo.latest_market_snapshot("AAPL", as_of=NOW + timedelta(hours=1)).price == 100.0
    assert repo.latest_market_snapshot("AAPL", as_of=NOW - timedelta(hours=1)) is None
    assert repo.tracked_tickers() == ["AAPL"]


def test_macro_observations_respect_publication_lag(repo: Repository) -> None:
    repo.upsert_observations("DGS10", [("2026-12-03", 4.21), ("2026-12-04", 4.25)], source="fred", fetched_at=NOW)
    assert repo.latest_observation("DGS10").value == 4.25
    # The 2026-12-04 close is published on 2026-12-05.
    assert repo.latest_observation("DGS10", as_of=date(2026, 12, 4)).date == "2026-12-03"
    assert repo.latest_observation("DGS10", as_of=date(2026, 12, 5)).date == "2026-12-04"
    # A revised value replaces the old one but keeps its original publication date.
    repo.upsert_observations("DGS10", [("2026-12-04", 4.26)], source="fred", fetched_at=NOW + timedelta(days=3))
    revised = repo.latest_observation("DGS10")
    assert (revised.value, revised.available_at) == (4.26, "2026-12-05")
    assert repo.series_fetched_at("DGS10") == NOW + timedelta(days=3)


def test_call_budget_is_enforced_per_day(repo: Repository) -> None:
    day = date(2026, 12, 5)
    assert [repo.try_consume_call("alpha_vantage", day, 3) for _ in range(4)] == [True, True, True, False]
    assert repo.calls_on("alpha_vantage", day) == 3
    assert repo.try_consume_call("alpha_vantage", day + timedelta(days=1), 3)


def test_ingestion_runs_are_recorded(repo: Repository) -> None:
    run_id = repo.start_run("sec", NOW)
    repo.finish_run(run_id, NOW + timedelta(minutes=2), "partial", 4, 1, "XYZ: not found")
    (run,) = repo.recent_runs()
    assert (run.job, run.status, run.items_ok, run.items_failed, run.detail) == (
        "sec",
        "partial",
        4,
        1,
        "XYZ: not found",
    )


def test_reopening_keeps_data_and_schema_version(tmp_path) -> None:
    path = tmp_path / "store.db"
    Repository(path).replace_ticker_map({"AAPL": (APPLE, "Apple Inc.")}, NOW)
    reopened = Repository(path)
    assert reopened.cik_for("aapl") == APPLE
    assert sqlite3.connect(path).execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)


def test_newer_schema_is_refused(tmp_path) -> None:
    path = tmp_path / "store.db"
    conn = sqlite3.connect(path)
    conn.execute(f"PRAGMA user_version = {len(MIGRATIONS) + 1}")
    conn.close()
    with pytest.raises(RuntimeError, match="newer"):
        Repository(path)
