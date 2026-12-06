"""
sec_parser.py

Turns SEC EDGAR's XBRL `companyfacts` JSON into clean annual financials and
the latest balance sheet. Pure functions over the parsed JSON — no network —
so every rule here is testable against recorded real filings
(see tests/fixtures/).

Rules, each of which fixes a real failure seen on live data:

1. **Annual figures are keyed by the period they describe, not by the
   filing.** Every 10-K restates the prior two years and many include
   quarterly breakdowns, all tagged with the *filing's* fiscal year (`fy`).
   Keying by `fy` let a 3-month Q4 row overwrite the annual figure (Apple's
   "FY2020 revenue" parsed as its Q4 figure, $64.7B; Microsoft's as $38.0B).
   Here only rows whose period spans ~1 year are used, grouped by period end
   date, and the most recently filed (i.e. restated) value wins.

2. **Tags are chosen per period from ordered candidates.** Filers switch
   tags over time (Nvidia moved revenue from
   RevenueFromContractWithCustomerExcludingAssessedTax to Revenues in 2022,
   and capex to PaymentsToAcquireProductiveAssets after 2020), and different
   filers use different tags for the same concept (Apple and Microsoft
   report CostOfGoodsAndServicesSold, not CostOfRevenue).

3. **Missing is missing, never zero.** A concept with no usable tag is
   `None`, and downstream code decides what to do — rather than silently
   computing a 60% "operating margin" from a cost of revenue read as $0.

4. **The balance sheet is read at a single date.** Cash, debt and minority
   interest are all taken at the latest balance-sheet date. Taking "the
   latest value of each tag" independently mixes in stale numbers from tags
   a filer stopped using years ago (Microsoft's ShortTermBorrowings was last
   reported in 2018).

5. **Fiscal-year labels count back from the latest year.** A row's `fy` is
   the fiscal year of the filing it came from, so a year first reported only
   as a comparative in a later 10-K (the year before an IPO: the S-1 isn't a
   10-K) carries that later year's `fy`. Only the latest period's `fy` is
   used, since its first filing is the 10-K for that year; each earlier year
   is labelled by the whole years between its period end and the latest.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

ANNUAL_FORMS = frozenset({"10-K", "10-K/A", "10-KT", "10-KT/A"})
PERIODIC_FORMS = ANNUAL_FORMS | frozenset({"10-Q", "10-Q/A"})

# 52/53-week fiscal years span 364 or 371 days; this band admits those and
# rejects quarters (~91 days), half-years and 9-month YTD figures.
_MIN_ANNUAL_DAYS, _MAX_ANNUAL_DAYS = 350, 380

# How many of the most recent fiscal years to keep. Recent history is both
# more reliable (older XBRL tagging is thinner) and more relevant to a
# forward projection.
DEFAULT_MAX_HISTORY_YEARS = 6

# Backstop: a year-over-year revenue jump this large is almost certainly a
# change of reporting scope rather than real growth. History is truncated
# there and a warning is surfaced (rule 1 removed the common cause; this
# guards against rarer scope changes).
_STRUCTURAL_BREAK_RATIO = 3.0

# --- Tag candidates (order = priority) --------------------------------------

# RegulatedAndUnregulatedOperatingRevenue is total operating revenue for
# utilities that split regulated and unregulated operations (Xcel Energy has
# used only it since 2019; found by the backtest, docs/evaluation-baseline.md).
REVENUE_PRIMARY = (
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet",
    "RegulatedAndUnregulatedOperatingRevenue",
)
REVENUE_FALLBACK = (
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueGoodsNet",
    "SalesRevenueServicesNet",
)
OPERATING_INCOME = ("OperatingIncomeLoss",)
COST_OF_REVENUE = ("CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold", "CostOfServices")
SGA = ("SellingGeneralAndAdministrativeExpense",)
SELLING_AND_MARKETING = ("SellingAndMarketingExpense",)
GENERAL_AND_ADMIN = ("GeneralAndAdministrativeExpense",)
RESEARCH_AND_DEVELOPMENT = (
    "ResearchAndDevelopmentExpense",
    "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost",
)
OPERATING_CASH_FLOW = (
    "NetCashProvidedByUsedInOperatingActivities",
    "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
)
CAPEX = ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets")
CAPITALIZED_SOFTWARE = ("PaymentsToDevelopSoftware",)
STOCK_BASED_COMP = ("ShareBasedCompensation", "AllocatedShareBasedCompensationExpense")
DILUTED_SHARES = ("WeightedAverageNumberOfDilutedSharesOutstanding",)

BALANCE_SHEET_ANCHOR = ("Assets", "CashAndCashEquivalentsAtCarryingValue")
CASH = (
    "CashAndCashEquivalentsAtCarryingValue",
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    "Cash",
)
SHORT_TERM_INVESTMENTS = (
    "MarketableSecuritiesCurrent",
    "ShortTermInvestments",
    "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
    "DebtSecuritiesCurrent",
)
CASH_AND_SHORT_TERM_COMBINED = ("CashCashEquivalentsAndShortTermInvestments",)
LONG_TERM_INVESTMENTS = ("MarketableSecuritiesNoncurrent", "AvailableForSaleSecuritiesDebtSecuritiesNoncurrent")
# Debt, tried as tiers: the first tier with any value at the balance-sheet
# date is used, so the same borrowing is never counted twice.
DEBT_TIERS: tuple[tuple[str, ...], ...] = (
    ("LongTermDebt",),
    ("LongTermDebtNoncurrent", "LongTermDebtCurrent"),
    ("LongTermDebtAndCapitalLeaseObligations", "LongTermDebtAndCapitalLeaseObligationsCurrent"),
    ("ConvertibleNotesPayable",),
    (
        "ConvertibleLongTermNotesPayable",
        "ConvertibleDebtNoncurrent",
        "ConvertibleNotesPayableCurrent",
        "ConvertibleDebtCurrent",
    ),
)
SHORT_TERM_DEBT = ("ShortTermBorrowings", "CommercialPaper")  # added on top of the chosen tier
MINORITY_INTEREST = ("MinorityInterest",)

# A cover-page share count this far from the latest diluted weighted
# average implies a stock split or a large issuance after that period.
_SHARE_MISMATCH_BAND = (0.6, 1.67)

COVER_PAGE_SHARES = "EntityCommonStockSharesOutstanding"  # dei namespace
# The market value of shares held by non-affiliates, which a 10-K reports
# as of the end of its second fiscal quarter (dei namespace): the market's
# point-in-time valuation of the company (see base_rates.market_multiple).
PUBLIC_FLOAT = "EntityPublicFloat"
# A public float more than this many days before the latest fiscal year end
# belongs to an earlier 10-K.
PUBLIC_FLOAT_MAX_AGE_DAYS = 400

# Every us-gaap tag the parser reads. The data store and the test fixtures
# keep only these (plus the dei cover-page share count), which cuts a
# companyfacts document from several MB to a few hundred KB.
PARSER_TAGS: frozenset[str] = frozenset(
    tag
    for group in (
        REVENUE_PRIMARY,
        REVENUE_FALLBACK,
        OPERATING_INCOME,
        COST_OF_REVENUE,
        SGA,
        SELLING_AND_MARKETING,
        GENERAL_AND_ADMIN,
        RESEARCH_AND_DEVELOPMENT,
        OPERATING_CASH_FLOW,
        CAPEX,
        CAPITALIZED_SOFTWARE,
        STOCK_BASED_COMP,
        DILUTED_SHARES,
        BALANCE_SHEET_ANCHOR,
        CASH,
        SHORT_TERM_INVESTMENTS,
        CASH_AND_SHORT_TERM_COMBINED,
        LONG_TERM_INVESTMENTS,
        *DEBT_TIERS,
        SHORT_TERM_DEBT,
        MINORITY_INTEREST,
    )
    for tag in group
)


def trim_company_facts(data: dict[str, Any], since: str | None = None) -> dict[str, Any]:
    """Keeps only the facts the parser reads: PARSER_TAGS and the dei
    cover-page share count and public float, from 10-K/10-Q filings, for periods ending on or
    after `since` (all periods if None). The result is still a valid
    companyfacts document."""
    out: dict[str, Any] = {"cik": data.get("cik"), "entityName": data.get("entityName"), "facts": {}}
    wanted = {"us-gaap": PARSER_TAGS, "dei": frozenset({COVER_PAGE_SHARES, PUBLIC_FLOAT})}
    for namespace, tags in (data.get("facts") or {}).items():
        if namespace not in wanted:
            continue
        for tag, body in tags.items():
            if tag not in wanted[namespace]:
                continue
            units = {}
            for unit, rows in (body.get("units") or {}).items():
                kept = [
                    r for r in rows if r.get("form") in PERIODIC_FORMS and (since is None or r.get("end", "") >= since)
                ]
                if kept:
                    units[unit] = kept
            if units:
                out["facts"].setdefault(namespace, {})[tag] = {"units": units}
    return out


# --- Data classes ------------------------------------------------------------


@dataclass
class BalanceSheet:
    """Latest balance sheet items needed to bridge enterprise value to equity value."""

    as_of: str
    cash_and_investments: float
    total_debt: float
    minority_interest: float = 0.0

    @property
    def net_cash(self) -> float:
        return self.cash_and_investments - self.total_debt - self.minority_interest


@dataclass
class FinancialHistory:
    """Annual financial history (oldest first) plus the latest balance sheet
    and share count. Lists are aligned with `fiscal_years`; any value may be
    None when the filer doesn't report a usable tag for that year."""

    fiscal_years: list[int]
    revenue: list[float]
    is_demo_data: bool
    period_ends: list[str] = field(default_factory=list)
    operating_income: list[float | None] = field(default_factory=list)
    operating_cash_flow: list[float | None] = field(default_factory=list)
    capex: list[float | None] = field(default_factory=list)
    stock_based_comp: list[float | None] = field(default_factory=list)
    balance_sheet: BalanceSheet | None = None
    diluted_shares: float | None = None
    shares_as_of: str | None = None
    shares_source: str | None = None
    """"sec_diluted" (weighted-average diluted shares from the latest
    10-K/10-Q) or "sec_cover_page" (dei:EntityCommonStockSharesOutstanding,
    used after a likely split or when no diluted count is reported)."""
    public_float: float | None = None
    """dei:EntityPublicFloat from the latest fiscal year's 10-K (USD)."""
    public_float_as_of: str | None = None
    company_name: str | None = None
    warnings: list[str] = field(default_factory=list)
    demo_reason: str | None = None
    """Why is_demo_data is True: "fetch_failed" or "no_usable_facts" (or a
    reason propagated by the consistency guard). None when live."""

    def __post_init__(self) -> None:
        n = len(self.fiscal_years)
        for name in ("operating_income", "operating_cash_flow", "capex", "stock_based_comp"):
            values = getattr(self, name)
            if not values:
                setattr(self, name, [None] * n)
            elif len(values) != n:
                raise ValueError(f"{name} has {len(values)} values for {n} fiscal years")


@dataclass(frozen=True)
class _AnnualValue:
    value: float
    first_filed: str
    fiscal_year: int | None


# --- Low-level fact access ---------------------------------------------------


def _parse_date(text: str) -> date:
    return date.fromisoformat(text)


def _rows(facts: dict[str, Any], tag: str, unit: str = "USD", namespace: str = "us-gaap") -> list[dict[str, Any]]:
    return facts.get(namespace, {}).get(tag, {}).get("units", {}).get(unit, [])


def _annual_values(facts: dict[str, Any], tag: str, unit: str = "USD") -> dict[str, _AnnualValue]:
    """Annual-duration values of one tag from 10-K filings, keyed by period
    end date. For each period the most recently filed value wins (so later
    restatements are respected), while `first_filed` and `fiscal_year` come
    from the original filing — the one in which the period was current."""
    by_end: dict[str, list[dict[str, Any]]] = {}
    for row in _rows(facts, tag, unit):
        start, end = row.get("start"), row.get("end")
        if row.get("form") not in ANNUAL_FORMS or not start or not end or row.get("val") is None:
            continue
        days = (_parse_date(end) - _parse_date(start)).days
        if _MIN_ANNUAL_DAYS <= days <= _MAX_ANNUAL_DAYS:
            by_end.setdefault(end, []).append(row)

    out: dict[str, _AnnualValue] = {}
    for end, rows in by_end.items():
        latest = max(rows, key=lambda r: r.get("filed", ""))
        original = min(rows, key=lambda r: r.get("filed", ""))
        out[end] = _AnnualValue(
            value=float(latest["val"]),
            first_filed=original.get("filed", ""),
            fiscal_year=original.get("fy"),
        )
    return out


def _first_available(facts: dict[str, Any], tags: Iterable[str]) -> dict[str, float]:
    """Per period end, the value of the highest-priority tag that has one."""
    out: dict[str, float] = {}
    for tag in tags:
        for end, av in _annual_values(facts, tag).items():
            out.setdefault(end, av.value)
    return out


def _instant_value(facts: dict[str, Any], tag: str, as_of: str, unit: str = "USD") -> float | None:
    """Value of a point-in-time (balance sheet) tag at exactly `as_of`, from
    10-K/10-Q filings, latest filing winning."""
    hits = [
        r
        for r in _rows(facts, tag, unit)
        if r.get("end") == as_of and not r.get("start") and r.get("form") in PERIODIC_FORMS and r.get("val") is not None
    ]
    if not hits:
        return None
    return float(max(hits, key=lambda r: r.get("filed", ""))["val"])


def _first_instant(facts: dict[str, Any], tags: Iterable[str], as_of: str) -> float | None:
    for tag in tags:
        value = _instant_value(facts, tag, as_of)
        if value is not None:
            return value
    return None


# --- Concepts ----------------------------------------------------------------


def _revenue_by_end(facts: dict[str, Any]) -> dict[str, _AnnualValue]:
    """Total revenue per period. Among the primary revenue tags the largest
    value wins, because filers that report several (e.g. Walmart's
    `Revenues` including membership income vs. contract revenue) use the
    broadest one for total revenue; fallback tags only fill periods the
    primary tags don't cover."""
    candidates: dict[str, list[_AnnualValue]] = {}
    for tag in REVENUE_PRIMARY:
        for end, av in _annual_values(facts, tag).items():
            if av.value > 0:
                candidates.setdefault(end, []).append(av)

    out: dict[str, _AnnualValue] = {}
    for end, values in candidates.items():
        original = min(values, key=lambda v: v.first_filed)  # the filing where this period was current
        out[end] = _AnnualValue(max(v.value for v in values), original.first_filed, original.fiscal_year)
    for tag in REVENUE_FALLBACK:
        for end, av in _annual_values(facts, tag).items():
            if av.value > 0:
                out.setdefault(end, av)
    return out


def _operating_income_by_end(facts: dict[str, Any], revenue: dict[str, float]) -> dict[str, float]:
    """OperatingIncomeLoss where reported; otherwise computed from cost
    components, but only when the components needed are all present."""
    reported = _first_available(facts, OPERATING_INCOME)
    cost = _first_available(facts, COST_OF_REVENUE)
    sga = _first_available(facts, SGA)
    s_and_m = _first_available(facts, SELLING_AND_MARKETING)
    g_and_a = _first_available(facts, GENERAL_AND_ADMIN)
    r_and_d = _first_available(facts, RESEARCH_AND_DEVELOPMENT)

    out = dict(reported)
    for end, rev in revenue.items():
        if end in out or end not in cost:
            continue
        if end in sga:
            overhead = sga[end]
        elif end in s_and_m and end in g_and_a:
            overhead = s_and_m[end] + g_and_a[end]
        else:
            continue
        out[end] = rev - cost[end] - overhead - r_and_d.get(end, 0.0)
    return out


def _capex_by_end(facts: dict[str, Any]) -> dict[str, float]:
    """Capital expenditure as a positive number. Capitalized software is
    added when the filer reports it separately from PP&E purchases."""
    ppe = _annual_values(facts, CAPEX[0])
    productive = _annual_values(facts, CAPEX[1])
    software = _first_available(facts, CAPITALIZED_SOFTWARE)
    out: dict[str, float] = {}
    for end, av in ppe.items():
        out[end] = abs(av.value) + abs(software.get(end, 0.0))
    for end, av in productive.items():
        out.setdefault(end, abs(av.value))  # already includes all productive assets
    return out


def _latest_balance_sheet(facts: dict[str, Any]) -> BalanceSheet | None:
    anchor_dates = [
        r["end"]
        for tag in BALANCE_SHEET_ANCHOR
        for r in _rows(facts, tag)
        if r.get("end") and not r.get("start") and r.get("form") in PERIODIC_FORMS
    ]
    if not anchor_dates:
        return None
    as_of = max(anchor_dates)

    cash = _first_instant(facts, CASH, as_of)
    short_term = _first_instant(facts, SHORT_TERM_INVESTMENTS, as_of)
    if cash is None and short_term is None:
        combined = _first_instant(facts, CASH_AND_SHORT_TERM_COMBINED, as_of)
        cash = combined
    long_term = _first_instant(facts, LONG_TERM_INVESTMENTS, as_of)
    if cash is None and short_term is None and long_term is None:
        return None
    cash_and_investments = (cash or 0.0) + (short_term or 0.0) + (long_term or 0.0)

    debt = 0.0
    for tier in DEBT_TIERS:
        values = [v for v in (_instant_value(facts, tag, as_of) for tag in tier) if v is not None]
        if values:
            debt = sum(values)
            break
    debt += sum(v for v in (_instant_value(facts, tag, as_of) for tag in SHORT_TERM_DEBT) if v is not None)

    minority = _first_instant(facts, MINORITY_INTEREST, as_of) or 0.0
    return BalanceSheet(
        as_of=as_of, cash_and_investments=cash_and_investments, total_debt=debt, minority_interest=minority
    )


def _latest_diluted_shares(facts: dict[str, Any]) -> tuple[float | None, str | None]:
    """Most recent diluted weighted-average share count, preferring the
    shortest (most current) period among those ending on the latest date."""
    rows = [
        r
        for tag in DILUTED_SHARES
        for r in _rows(facts, tag, unit="shares")
        if r.get("start") and r.get("end") and r.get("form") in PERIODIC_FORMS and r.get("val")
    ]
    if not rows:
        return None, None
    latest_end = max(r["end"] for r in rows)
    candidates = [r for r in rows if r["end"] == latest_end]
    best = min(
        candidates,
        key=lambda r: ((_parse_date(r["end"]) - _parse_date(r["start"])).days, r.get("filed") or ""),
    )
    return float(best["val"]), latest_end


def _latest_cover_page_shares(facts: dict[str, Any]) -> tuple[float | None, str | None]:
    rows = _rows(facts, COVER_PAGE_SHARES, unit="shares", namespace="dei")
    rows = [r for r in rows if r.get("val")]
    if not rows:
        return None, None
    latest = max(rows, key=lambda r: (r.get("end", ""), r.get("filed", "")))
    return float(latest["val"]), latest.get("end")


def _public_float(facts: dict[str, Any], latest_end: str) -> tuple[float | None, str | None]:
    """The public float reported with the latest fiscal year: the latest
    value dated within PUBLIC_FLOAT_MAX_AGE_DAYS before its end."""
    earliest = (_parse_date(latest_end) - timedelta(days=PUBLIC_FLOAT_MAX_AGE_DAYS)).isoformat()
    rows = [
        r
        for r in _rows(facts, PUBLIC_FLOAT, namespace="dei")
        if r.get("val") and float(r["val"]) > 0 and earliest < str(r.get("end", "")) <= latest_end
    ]
    if not rows:
        return None, None
    latest = max(rows, key=lambda r: (r.get("end", ""), r.get("filed", "")))
    return float(latest["val"]), str(latest["end"])


def revenue_first_filed(data: dict[str, Any]) -> dict[str, str]:
    """Period end -> the date that fiscal year's revenue was first filed
    (normally the 10-K where it was the current year), under any revenue
    tag: a filer that switched tags (e.g. at ASC 606 adoption) reported the
    year first under its old tag. This is when the year became public: a
    backtest forecasting from that year must use only facts filed on or
    before this date."""
    facts = data.get("facts", {})
    first: dict[str, str] = {}
    for tag in REVENUE_PRIMARY + REVENUE_FALLBACK:
        for end, av in _annual_values(facts, tag).items():
            if av.value > 0 and av.first_filed and (end not in first or av.first_filed < first[end]):
                first[end] = av.first_filed
    return {end: first[end] for end in _revenue_by_end(facts) if end in first}


# --- Entry point -------------------------------------------------------------


def _fiscal_year_label(end: str, latest_end: str, latest_fy: int | None) -> int:
    """The fiscal-year label of the period ending `end`, counted back from
    the latest period. The latest period's `fy` comes from the 10-K where it
    was the current year, so it follows the company's own convention (a
    year ending in January can be labelled either year). Earlier periods'
    own `fy` can't be trusted: a year before an IPO is first reported as a
    comparative in a later 10-K, and carries that 10-K's `fy`. A missing or
    implausible `fy` falls back to the period's calendar year."""
    latest_year = _parse_date(latest_end).year
    anchor = latest_fy if latest_fy is not None and abs(latest_fy - latest_year) <= 1 else latest_year
    return int(anchor) - round((_parse_date(latest_end) - _parse_date(end)).days / 365.25)


def parse_company_facts(data: dict[str, Any], max_years: int = DEFAULT_MAX_HISTORY_YEARS) -> FinancialHistory | None:
    """Parses a `companyfacts` JSON document. Returns None when there is no
    usable annual revenue history at all."""
    facts = data.get("facts", {})
    warnings: list[str] = []

    revenue = _revenue_by_end(facts)
    if not revenue:
        return None

    ends = sorted(revenue)
    # Drop any period ending suspiciously soon after the previous one (e.g. a
    # fiscal-year-end change), keeping the later, current-basis period.
    cleaned: list[str] = []
    for end in ends:
        if cleaned and (_parse_date(end) - _parse_date(cleaned[-1])).days < 300:
            cleaned[-1] = end
        else:
            cleaned.append(end)
    ends = cleaned

    # Walk back from the most recent year, keeping at most `max_years` and
    # stopping at a structural break (backstop for rare scope changes).
    kept = [ends[-1]]
    for end in reversed(ends[:-1]):
        if len(kept) >= max_years:
            break
        newer = revenue[kept[-1]].value
        if newer / revenue[end].value > _STRUCTURAL_BREAK_RATIO:
            year = _fiscal_year_label(end, ends[-1], revenue[ends[-1]].fiscal_year)
            warnings.append(
                f"Revenue history truncated before FY{year}: a {newer / revenue[end].value:.1f}x jump to the next "
                "year looks like a change in reporting scope rather than growth."
            )
            break
        kept.append(end)
    ends = sorted(kept)

    labels = [_fiscal_year_label(end, ends[-1], revenue[ends[-1]].fiscal_year) for end in ends]

    revenue_values = {end: revenue[end].value for end in ends}
    operating_income = _operating_income_by_end(facts, revenue_values)
    cfo = _first_available(facts, OPERATING_CASH_FLOW)
    capex = _capex_by_end(facts)
    sbc = _first_available(facts, STOCK_BASED_COMP)

    latest = ends[-1]
    if latest not in operating_income:
        warnings.append("Operating income isn't reported in a usable form for the latest year.")
    if latest in cfo and latest not in capex:
        warnings.append("Capital expenditure isn't reported for the latest year; free cash flow can't be computed.")
    if latest in cfo and latest in capex and latest not in sbc:
        warnings.append("Stock-based compensation isn't reported; free cash flow is not reduced by it.")

    diluted, diluted_as_of = _latest_diluted_shares(facts)
    cover, cover_as_of = _latest_cover_page_shares(facts)
    shares, shares_as_of, shares_source = diluted, diluted_as_of, "sec_diluted" if diluted else None
    # A filer with several share classes reports the cover-page count per
    # class (dimensional, so not in companyfacts); its last plain count can
    # be years old (Nike: 2015). Only a count newer than the diluted one can
    # reveal a split since.
    if diluted and cover and diluted_as_of and cover_as_of and cover_as_of > diluted_as_of:
        ratio = cover / diluted
        if not (_SHARE_MISMATCH_BAND[0] <= ratio <= _SHARE_MISMATCH_BAND[1]):
            shares, shares_as_of, shares_source = cover, cover_as_of, "sec_cover_page"
            warnings.append(
                f"Latest diluted share count ({diluted:,.0f}) differs from the cover-page count ({cover:,.0f}) by "
                f"{ratio:.2f}x — likely a stock split; the more recent cover-page count is used."
            )
    elif cover and not diluted:
        shares, shares_as_of, shares_source = cover, cover_as_of, "sec_cover_page"

    public_float, public_float_as_of = _public_float(facts, latest)

    balance_sheet = _latest_balance_sheet(facts)
    if balance_sheet is None:
        warnings.append("No usable balance sheet found; cash and debt are treated as zero.")

    return FinancialHistory(
        fiscal_years=labels,
        revenue=[revenue_values[e] for e in ends],
        is_demo_data=False,
        period_ends=list(ends),
        operating_income=[operating_income.get(e) for e in ends],
        operating_cash_flow=[cfo.get(e) for e in ends],
        capex=[capex.get(e) for e in ends],
        stock_based_comp=[abs(sbc[e]) if e in sbc else None for e in ends],
        balance_sheet=balance_sheet,
        diluted_shares=shares,
        shares_as_of=shares_as_of,
        shares_source=shares_source,
        public_float=public_float,
        public_float_as_of=public_float_as_of,
        company_name=data.get("entityName"),
        warnings=warnings,
    )
