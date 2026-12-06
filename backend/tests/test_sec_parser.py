"""
SEC companyfacts parsing.

Golden-file tests run the parser on recorded copies of real EDGAR
documents (tests/fixtures/companyfacts, see scripts/record_sec_fixtures.py)
and compare against the figures printed in each company's 10-K. Synthetic
documents cover the edge cases behind audit findings C1 and C2.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from sec_parser import parse_company_facts, revenue_first_filed
from store.repository import Repository
from tests.conftest import APPLE, DATADOG, MICROSOFT, NVIDIA, WALMART, load_companyfacts, load_history

# Revenue per fiscal year, $ millions, as reported in each 10-K.
GOLDEN_REVENUE = {
    APPLE: ([2021, 2022, 2023, 2024, 2025, 2026], [365_817, 394_328, 383_285, 391_035, 416_161, 478_834]),
    MICROSOFT: ([2021, 2022, 2023, 2024, 2025, 2026], [168_088, 198_270, 211_915, 245_122, 281_724, 331_839]),
    DATADOG: ([2020, 2021, 2022, 2023, 2024, 2025], [603.5, 1_028.8, 1_675.1, 2_128.4, 2_684.3, 3_427.2]),
    WALMART: ([2021, 2022, 2023, 2024, 2025, 2026], [559_151, 572_754, 611_289, 648_125, 680_985, 713_163]),
    NVIDIA: ([2021, 2022, 2023, 2024, 2025, 2026], [16_675, 26_914, 26_974, 60_922, 130_497, 215_938]),
}

# One fiscal year per company: operating income, operating cash flow,
# capital expenditure and stock-based compensation, $ millions, from the 10-K.
GOLDEN_CASH_FLOW = {
    APPLE: (2024, 123_216, 118_254, 9_447, 11_688),
    MICROSOFT: (2024, 109_433, 118_548, 44_477, 10_734),
    # Datadog's capex = PP&E purchases + capitalized software development.
    DATADOG: (2024, 54.3, 870.6, 95.5, 570.3),
    WALMART: (2025, 29_348, 36_443, 23_783, 2_769),
    NVIDIA: (2025, 81_453, 64_089, 3_236, 4_737),
}

# Latest balance sheet in each recorded document: cash + marketable
# securities, total debt, minority interest ($ millions); diluted shares (millions).
GOLDEN_BALANCE_SHEET = {
    APPLE: ("2026-09-26", 136_935, 80_111, 0, 14_720.3),
    MICROSOFT: ("2026-09-30", 64_509, 35_481, 0, 7_446.0),
    DATADOG: ("2026-09-30", 5_233.6, 986.6, 0, 375.0),
    WALMART: ("2026-10-31", 13_432, 57_460, 6_245, 7_952.0),
    NVIDIA: ("2026-07-26", 56_586, 33_366, 0, 24_285.0),
}


@pytest.mark.parametrize("cik", list(GOLDEN_REVENUE))
def test_golden_revenue_matches_10k(cik: str) -> None:
    history = load_history(cik)
    years, revenue_m = GOLDEN_REVENUE[cik]
    assert history.fiscal_years == years
    assert [round(r / 1e6, 1) for r in history.revenue] == pytest.approx(revenue_m, abs=0.1)
    assert not history.is_demo_data
    assert history.warnings == []


@pytest.mark.parametrize("cik", list(GOLDEN_CASH_FLOW))
def test_golden_cash_flow_items_match_10k(cik: str) -> None:
    history = load_history(cik)
    year, op_income, cfo, capex, sbc = GOLDEN_CASH_FLOW[cik]
    i = history.fiscal_years.index(year)
    assert history.operating_income[i] / 1e6 == pytest.approx(op_income, abs=0.1)
    assert history.operating_cash_flow[i] / 1e6 == pytest.approx(cfo, abs=0.1)
    assert history.capex[i] / 1e6 == pytest.approx(capex, abs=0.1)
    assert history.stock_based_comp[i] / 1e6 == pytest.approx(sbc, abs=0.1)


@pytest.mark.parametrize("cik", list(GOLDEN_BALANCE_SHEET))
def test_golden_balance_sheet_and_shares(cik: str) -> None:
    history = load_history(cik)
    as_of, cash, debt, minority, shares = GOLDEN_BALANCE_SHEET[cik]
    bs = history.balance_sheet
    assert bs is not None and bs.as_of == as_of
    assert bs.cash_and_investments / 1e6 == pytest.approx(cash, abs=0.1)
    assert bs.total_debt / 1e6 == pytest.approx(debt, abs=0.1)
    assert bs.minority_interest / 1e6 == pytest.approx(minority, abs=0.1)
    assert history.diluted_shares / 1e6 == pytest.approx(shares, abs=0.1)
    assert history.shares_source == "sec_diluted"


@pytest.mark.parametrize("cik", list(GOLDEN_REVENUE))
def test_fixture_parses_like_a_full_document(cik: str) -> None:
    """Margins stay in a sane band: no year's costs silently became zero (C2)."""
    history = load_history(cik)
    for revenue, op_income in zip(history.revenue, history.operating_income, strict=True):
        assert op_income is not None
        assert -0.2 < op_income / revenue < 0.7


# ---------------------------------------------------------------------------
# Synthetic documents
# ---------------------------------------------------------------------------


def _row(val, start, end, filed, fy, form="10-K", fp="FY"):
    row = {"val": val, "end": end, "filed": filed, "fy": fy, "form": form, "fp": fp, "accn": f"acc-{filed}"}
    if start:
        row["start"] = start
    return row


def _doc(**tags) -> dict:
    us_gaap = {tag: {"units": {"USD": rows}} for tag, rows in tags.items()}
    return {"entityName": "Synthetic Co.", "facts": {"us-gaap": us_gaap}}


def _annual(val, year, filed_year=None, fy=None):
    filed_year = filed_year or year + 1
    return _row(val, f"{year}-01-01", f"{year}-12-31", f"{filed_year}-02-15", fy or filed_year - 1)


def _three_year_revenue():
    return [_annual(100.0, 2022), _annual(120.0, 2023), _annual(150.0, 2024)]


@pytest.mark.parametrize("reverse", [False, True])
def test_c1_quarterly_and_comparative_rows_do_not_overwrite_annual_values(reverse: bool) -> None:
    rows = _three_year_revenue() + [
        # A Q4 three-month figure filed on the 10-K with fp=FY.
        _row(42.0, "2024-10-01", "2024-12-31", "2025-02-15", 2024),
        # Next year's 10-K repeats FY2024 as a comparative, under fy=2025.
        _row(150.0, "2024-01-01", "2024-12-31", "2026-02-15", 2025),
        _annual(170.0, 2025),
    ]
    if reverse:
        rows = rows[::-1]
    history = parse_company_facts(_doc(Revenues=rows))
    assert history.fiscal_years == [2022, 2023, 2024, 2025]
    assert history.revenue == [100.0, 120.0, 150.0, 170.0]


def test_c1_restatement_wins_but_year_label_comes_from_original_filing() -> None:
    rows = _three_year_revenue() + [_row(155.0, "2024-01-01", "2024-12-31", "2026-02-15", 2025)]
    history = parse_company_facts(_doc(Revenues=rows))
    assert history.fiscal_years == [2022, 2023, 2024]
    assert history.revenue[-1] == 155.0


def test_years_before_an_ipo_keep_their_own_labels() -> None:
    # A company listed in 2019: its first 10-K (FY2019) is also where FY2017
    # and FY2018 first appear, as comparatives, so they carry fy=2019.
    rows = [
        _row(80.0, "2017-01-01", "2017-12-31", "2020-02-15", 2019),
        _row(100.0, "2018-01-01", "2018-12-31", "2020-02-15", 2019),
        _annual(130.0, 2019),
        _annual(160.0, 2020),
    ]
    history = parse_company_facts(_doc(Revenues=rows))
    assert history.period_ends == ["2017-12-31", "2018-12-31", "2019-12-31", "2020-12-31"]
    assert history.fiscal_years == [2017, 2018, 2019, 2020]


def test_a_backtest_view_labels_pre_ipo_years_by_their_own_year() -> None:
    # As of the first 10-K, before the next one was filed.
    rows = [
        _row(80.0, "2017-01-01", "2017-12-31", "2020-02-15", 2019),
        _row(100.0, "2018-01-01", "2018-12-31", "2020-02-15", 2019),
        _annual(130.0, 2019),
    ]
    assert parse_company_facts(_doc(Revenues=rows)).fiscal_years == [2017, 2018, 2019]


def test_truncation_warning_names_the_dropped_years_own_label() -> None:
    rows = [
        _row(10.0, "2016-01-01", "2016-12-31", "2020-02-15", 2019),  # a 8x jump to FY2017
        _row(80.0, "2017-01-01", "2017-12-31", "2020-02-15", 2019),
        _row(100.0, "2018-01-01", "2018-12-31", "2020-02-15", 2019),
        _annual(130.0, 2019),
    ]
    history = parse_company_facts(_doc(Revenues=rows))
    assert history.fiscal_years == [2017, 2018, 2019]
    assert any("truncated before FY2016" in w for w in history.warnings)


def test_as_of_view_labels_datadogs_pre_ipo_year(repo: Repository) -> None:
    """Datadog listed in September 2019, so its FY2018 revenue was first
    reported as a comparative in the FY2019 10-K (fy=2019). As of the FY2023
    10-K (filed 2024-02-23) the six-year window starts at FY2018."""
    repo.store_company_facts(DATADOG, load_companyfacts(DATADOG), datetime(2026, 12, 4, tzinfo=UTC))
    history = parse_company_facts(repo.company_facts(DATADOG, as_of=date(2024, 2, 23)))
    assert history is not None
    assert history.period_ends == [f"{year}-12-31" for year in range(2018, 2024)]
    assert history.fiscal_years == list(range(2018, 2024))
    assert [round(r / 1e6, 1) for r in history.revenue] == pytest.approx(
        [198.1, 362.8, 603.5, 1_028.8, 1_675.1, 2_128.4], abs=0.1
    )


def test_fiscal_years_ending_in_january_keep_the_companys_convention() -> None:
    # Retailers label the year ending January 2024 "fiscal 2024" (or 2023);
    # the latest 10-K's fy decides, and earlier years count back from it.
    rows = [
        _row(90.0, "2021-02-01", "2022-01-31", "2022-03-20", 2022),
        _row(95.0, "2022-02-01", "2023-01-31", "2023-03-20", 2023),
        _row(99.0, "2023-02-01", "2024-01-31", "2024-03-20", 2024),
    ]
    assert parse_company_facts(_doc(Revenues=rows)).fiscal_years == [2022, 2023, 2024]
    for row in rows:
        row["fy"] -= 1
    assert parse_company_facts(_doc(Revenues=rows)).fiscal_years == [2021, 2022, 2023]


def test_utility_revenue_tag_after_a_switch() -> None:
    # Xcel Energy: Revenues through FY2018, then only RegulatedAndUnregulatedOperatingRevenue.
    doc = _doc(
        Revenues=[_annual(11_537.0, 2018)],
        RegulatedAndUnregulatedOperatingRevenue=[_annual(11_529.0, 2019), _annual(11_526.0, 2020)],
    )
    history = parse_company_facts(doc)
    assert history.period_ends == ["2018-12-31", "2019-12-31", "2020-12-31"]
    assert history.revenue == [11_537.0, 11_529.0, 11_526.0]


def test_revenue_first_filed_spans_a_tag_switch() -> None:
    # FY2018 first reported under a fallback tag; the next 10-K (new revenue
    # standard) repeats it under a primary tag. It became public in 2019.
    doc = _doc(
        SalesRevenueGoodsNet=[_annual(100.0, 2018)],
        RevenueFromContractWithCustomerExcludingAssessedTax=[
            _row(101.0, "2018-01-01", "2018-12-31", "2020-02-15", 2019),
            _annual(110.0, 2019),
        ],
    )
    assert revenue_first_filed(doc) == {"2018-12-31": "2019-02-15", "2019-12-31": "2020-02-15"}


def test_c2_operating_income_from_alternative_cost_tags() -> None:
    years = (2022, 2023, 2024)
    doc = _doc(
        Revenues=_three_year_revenue(),
        CostOfGoodsAndServicesSold=[_annual(40.0, y) for y in years],
        SellingAndMarketingExpense=[_annual(20.0, y) for y in years],
        GeneralAndAdministrativeExpense=[_annual(10.0, y) for y in years],
        ResearchAndDevelopmentExpense=[_annual(5.0, y) for y in years],
    )
    history = parse_company_facts(doc)
    assert history.operating_income == [25.0, 45.0, 75.0]


def test_c2_missing_cost_tags_are_missing_not_zero() -> None:
    doc = _doc(Revenues=_three_year_revenue(), CostOfRevenue=[_annual(40.0, y) for y in (2022, 2023, 2024)])
    history = parse_company_facts(doc)
    # No SG&A (or S&M + G&A): operating income can't be computed, so it is
    # None rather than revenue - cost of revenue.
    assert history.operating_income == [None, None, None]
    assert history.capex == [None, None, None]
    assert any("Operating income" in w for w in history.warnings)


def test_reported_operating_income_is_preferred() -> None:
    doc = _doc(
        Revenues=_three_year_revenue(),
        OperatingIncomeLoss=[_annual(11.0, y) for y in (2022, 2023, 2024)],
        CostOfRevenue=[_annual(40.0, y) for y in (2022, 2023, 2024)],
        SellingGeneralAndAdministrativeExpense=[_annual(10.0, y) for y in (2022, 2023, 2024)],
    )
    assert parse_company_facts(doc).operating_income == [11.0, 11.0, 11.0]


def test_structural_break_truncates_history_with_warning() -> None:
    rows = [_annual(10.0, 2021)] + _three_year_revenue()
    history = parse_company_facts(_doc(Revenues=rows))
    assert history.fiscal_years == [2022, 2023, 2024]
    assert any("truncated" in w for w in history.warnings)


def test_history_is_capped_at_max_years() -> None:
    rows = [_annual(100.0 + y, y) for y in range(2010, 2025)]
    history = parse_company_facts(_doc(Revenues=rows), max_years=4)
    assert history.fiscal_years == [2021, 2022, 2023, 2024]


def test_balance_sheet_bridge_items() -> None:
    def instant(val, end="2024-12-31"):
        return _row(val, None, end, "2025-02-15", 2024)

    doc = _doc(
        Revenues=_three_year_revenue(),
        Assets=[instant(1000.0)],
        CashAndCashEquivalentsAtCarryingValue=[instant(50.0), instant(40.0, "2023-12-31")],
        MarketableSecuritiesCurrent=[instant(30.0)],
        MarketableSecuritiesNoncurrent=[instant(20.0)],
        LongTermDebtNoncurrent=[instant(70.0)],
        LongTermDebtCurrent=[instant(5.0)],
        CommercialPaper=[instant(3.0)],
        MinorityInterest=[instant(2.0)],
    )
    bs = parse_company_facts(doc).balance_sheet
    assert bs.as_of == "2024-12-31"
    assert bs.cash_and_investments == 100.0
    assert bs.total_debt == 78.0
    assert bs.minority_interest == 2.0
    assert bs.net_cash == 20.0


def test_cover_page_shares_used_after_a_split() -> None:
    doc = _doc(Revenues=_three_year_revenue())
    doc["facts"]["us-gaap"]["WeightedAverageNumberOfDilutedSharesOutstanding"] = {
        "units": {"shares": [_row(100.0, "2024-10-01", "2024-12-31", "2025-02-15", 2024)]}
    }
    cover = _row(1000.0, None, "2025-02-01", "2025-02-15", 2024)
    doc["facts"]["dei"] = {"EntityCommonStockSharesOutstanding": {"units": {"shares": [cover]}}}
    history = parse_company_facts(doc)
    assert history.diluted_shares == 1000.0
    assert history.shares_source == "sec_cover_page"
    assert any("split" in w for w in history.warnings)


def test_an_old_cover_page_count_is_not_taken_for_a_split() -> None:
    """Nike's last plain cover-page count is from 2015 (later ones are per
    share class); it must not replace this year's diluted count."""
    doc = _doc(Revenues=_three_year_revenue())
    doc["facts"]["us-gaap"]["WeightedAverageNumberOfDilutedSharesOutstanding"] = {
        "units": {"shares": [_row(1484.2, "2024-01-01", "2024-12-31", "2025-02-15", 2024)]}
    }
    stale = _row(855.4, None, "2015-07-17", "2015-07-23", 2015)
    doc["facts"]["dei"] = {"EntityCommonStockSharesOutstanding": {"units": {"shares": [stale]}}}
    history = parse_company_facts(doc)
    assert (history.diluted_shares, history.shares_source) == (1484.2, "sec_diluted")
    assert not any("split" in w for w in history.warnings)


def test_no_revenue_returns_none() -> None:
    assert parse_company_facts({"facts": {}}) is None


def test_fixtures_only_hold_periodic_filings() -> None:
    data = load_companyfacts(APPLE)
    forms = {r["form"] for tag in data["facts"]["us-gaap"].values() for rows in tag["units"].values() for r in rows}
    assert forms <= {"10-K", "10-K/A", "10-Q", "10-Q/A", "10-KT", "10-KT/A"}
