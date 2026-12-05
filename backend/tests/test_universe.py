"""The evaluation universe rule: 2018 revenue >= $1B, US, non-financial,
domestic operating companies, a seeded random sample."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from evaluation.universe import (
    exclusion_reason,
    load_universe,
    revenue_candidates,
    select_universe,
    write_universe,
)
from providers.base import ProviderError
from sec_parser import revenue_first_filed
from tests.conftest import APPLE, load_companyfacts


def row(cik: int, val: float, loc: str = "US-CA", name: str = "Co", end: str = "2018-12-31") -> dict[str, Any]:
    return {"cik": cik, "entityName": name, "loc": loc, "end": end, "val": val, "accn": "x"}


def submissions(
    sic: str = "3571",
    state: str = "CA",
    forms: tuple[str, ...] = ("10-K", "10-Q", "8-K"),
    entity_type: str | None = "operating",
    tickers: tuple[str, ...] = ("CO",),
) -> dict[str, Any]:
    return {
        "name": "Company Inc.",
        "sic": sic,
        "sicDescription": "Electronic Computers",
        "entityType": entity_type,
        "tickers": list(tickers),
        "addresses": {"business": {"stateOrCountry": state}},
        "filings": {"recent": {"form": list(forms)}},
    }


class FakeSEC:
    def __init__(self, frames: dict[str, list[dict]], subs: dict[str, dict]) -> None:
        self.frames = frames
        self.subs = subs
        self.submission_calls: list[str] = []

    def frame(self, tag: str, period: str, unit: str = "USD", taxonomy: str = "us-gaap") -> list[dict]:
        assert period == "CY2018"
        if tag not in self.frames:
            raise ProviderError("not_found", "no frame")
        return self.frames[tag]

    def submissions(self, cik: str) -> dict:
        self.submission_calls.append(cik)
        if cik not in self.subs:
            raise ProviderError("not_found", "no submissions")
        return self.subs[cik]


def test_candidates_take_the_largest_revenue_tag_per_filer() -> None:
    frames = {
        "Revenues": [row(1, 2e9), row(2, 5e8), row(3, "bad")],
        "RevenueFromContractWithCustomerExcludingAssessedTax": [row(1, 3e9), row(2, 1.5e9)],
    }
    candidates = revenue_candidates(frames)
    assert [(c.cik, c.revenue, c.tag) for c in candidates] == [
        ("0000000001", 3e9, "RevenueFromContractWithCustomerExcludingAssessedTax"),
        ("0000000002", 1.5e9, "RevenueFromContractWithCustomerExcludingAssessedTax"),
    ]


@pytest.mark.parametrize(
    ("record", "reason"),
    [
        (submissions(), None),
        (submissions(entity_type=None), None),
        (submissions(entity_type="other"), "not_operating_company"),
        (submissions(state="E9"), "not_us"),
        (submissions(sic=""), "no_sic_code"),
        (submissions(sic="6022"), "financial"),
        (submissions(sic="6798"), "financial"),
        (submissions(sic="5812"), None),
        (submissions(forms=("20-F", "6-K")), "foreign_filer"),
        (submissions(forms=("10-K", "20-F")), "foreign_filer"),
        (submissions(forms=("8-K", "S-4")), "no_10k_10q"),
    ],
)
def test_exclusion_rules(record: dict, reason: str | None) -> None:
    assert exclusion_reason(record) == reason


def test_selection_is_a_seeded_sample_that_keeps_delisted_companies(tmp_path: Path) -> None:
    frames = {"Revenues": [row(i, 1e9 + i) for i in range(1, 41)] + [row(99, 5e9, loc="CA-ON")]}
    subs = {str(i).zfill(10): submissions() for i in range(1, 41)}
    subs["0000000003"] = submissions(sic="6021")  # a bank
    subs["0000000004"] = submissions(tickers=())  # delisted since: still in
    del subs["0000000005"]  # submissions unavailable
    sec = FakeSEC(frames, subs)

    members, log = select_universe(sec, size=10, seed=7)
    again, _ = select_universe(FakeSEC(frames, subs), size=10, seed=7)
    other, _ = select_universe(FakeSEC(frames, subs), size=10, seed=8)

    assert len(members) == 10 and members == again and members != other
    assert [m.cik for m in members] == sorted(m.cik for m in members)
    assert "0000000003" not in {m.cik for m in members}
    assert "0000000099" not in sec.submission_calls  # a non-US frame location is excluded without a request
    assert log.candidates == 41
    assert log.selected == 10
    assert log.examined == 10 + sum(log.excluded.values())

    full, full_log = select_universe(FakeSEC(frames, subs), size=100, seed=7)
    assert len(full) == 38  # 40 US filers less the bank and the one without a submissions record
    assert full_log.excluded == {"financial": 1, "submissions_unavailable": 1, "not_us": 1}
    assert next(m for m in full if m.cik == "0000000004").tickers == ""

    csv_path, json_path = tmp_path / "u.csv", tmp_path / "u.json"
    write_universe(full, full_log, csv_path, json_path)
    assert load_universe(csv_path) == full


def test_other_provider_failures_stop_the_selection() -> None:
    class Down(FakeSEC):
        def frame(self, *args: Any, **kwargs: Any) -> list[dict]:
            raise ProviderError("rate_limited", "slow down")

    with pytest.raises(ProviderError):
        select_universe(Down({}, {}))


def test_revenue_first_filed_is_the_10k_where_the_year_was_current() -> None:
    first = revenue_first_filed(load_companyfacts(APPLE))
    assert first["2018-09-29"] == "2018-11-05"
    assert first["2024-09-28"] == "2024-11-01"  # not the later 10-Ks that repeat it as a comparative
