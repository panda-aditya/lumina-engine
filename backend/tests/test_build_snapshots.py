"""The static site's build keeps a published snapshot it can't rebuild now,
but only a real company's that still matches the response schema."""

from __future__ import annotations

import copy
from typing import Any

import pytest
import requests

from data_service import DataService
from scripts.build_snapshots import build, previous_snapshot, snapshot
from store.repository import Repository
from tests.conftest import APPLE, Clock, FakeProviders

URL = "https://example.github.io/site/snapshots"


class Answer:
    def __init__(self, status: int, body: Any) -> None:
        self.status_code, self._body = status, body

    def json(self) -> Any:
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


@pytest.fixture
def published(repo: Repository, providers: FakeProviders, clock: Clock) -> dict[str, Any]:
    service = DataService(repo, providers, refresh_on_request=False, now=clock, clock=clock.monotonic)
    return snapshot("AAPL", service.load("AAPL", APPLE))


def fetch(answer: Answer | Exception, seen: list[str] | None = None):
    def get(url: str, timeout: float) -> Answer:
        if seen is not None:
            seen.append(url)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return get


def test_a_published_snapshot_is_kept(published) -> None:
    seen: list[str] = []
    assert previous_snapshot(URL + "/", "AAPL", get=fetch(Answer(200, published), seen)) == published
    assert seen == [f"{URL}/AAPL.json"]


@pytest.mark.parametrize(
    "answer",
    [Answer(404, None), Answer(200, ValueError("not JSON")), requests.ConnectionError("down"), Answer(200, [])],
)
def test_nothing_is_kept_without_a_published_snapshot(answer) -> None:
    assert previous_snapshot(URL, "AAPL", get=fetch(answer)) is None


def test_demo_data_an_old_schema_or_another_ticker_is_not_kept(published) -> None:
    demo = copy.deepcopy(published)
    demo["apply"]["demo_mode"]["market_data"] = True
    old_schema = copy.deepcopy(published)
    del old_schema["inform"]["market_signals"]
    assert previous_snapshot(URL, "AAPL", get=fetch(Answer(200, demo))) is None
    assert previous_snapshot(URL, "AAPL", get=fetch(Answer(200, old_schema))) is None
    assert previous_snapshot(URL, "MSFT", get=fetch(Answer(200, published))) is None


def test_build_values_now_else_keeps_the_published_snapshot() -> None:
    fresh, old = {"apply": {"price_as_of_date": "2026-12-07"}}, {"apply": {"price_as_of_date": "2026-12-04"}}
    snapshots, kept = build(
        ["AAPL", "MSFT", "NVDA"],
        value=lambda t: fresh if t == "AAPL" else None,
        previous=lambda t: old if t == "MSFT" else None,
    )
    assert snapshots == {"AAPL": fresh, "MSFT": old}
    assert kept == ["MSFT"]
    assert build(["MSFT"], value=lambda t: None) == ({}, [])
