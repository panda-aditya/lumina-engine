"""S2: API keys never reach logs or error messages."""

from __future__ import annotations

import logging

import requests

import api_clients
from http_utils import describe_error, redact

URL = "https://www.alphavantage.co/query?function=OVERVIEW&symbol=MSFT&apikey=SECRET123"


def test_redact_masks_key_parameters() -> None:
    text = f"GET {URL} and https://api.stlouisfed.org/fred?series_id=DGS10&api_key=FREDSECRET&file_type=json"
    redacted = redact(text)
    assert "SECRET123" not in redacted and "FREDSECRET" not in redacted
    assert "apikey=***" in redacted and "api_key=***" in redacted
    assert "symbol=MSFT" in redacted


def test_describe_error_redacts_and_names_the_exception() -> None:
    message = describe_error(requests.ConnectionError(f"Max retries exceeded with url: {URL}"))
    assert message.startswith("ConnectionError: ")
    assert "SECRET123" not in message


def test_client_failure_logs_are_redacted(monkeypatch, caplog) -> None:
    def failing_get(*args, **kwargs):
        raise requests.ConnectionError(f"Max retries exceeded with url: {URL}")

    monkeypatch.setattr(api_clients.requests, "get", failing_get)
    with caplog.at_level(logging.WARNING, logger="api_clients"):
        snapshot = api_clients.AlphaVantageClient("SECRET123").get_market_snapshot("MSFT")
        rate, is_demo = api_clients.FREDClient("FREDSECRET").get_risk_free_rate()
    assert snapshot.is_demo_data and snapshot.demo_reason == "request_failed"
    assert is_demo and rate == api_clients.FREDClient.DEMO_RISK_FREE_RATE
    assert caplog.records
    assert "SECRET123" not in caplog.text and "FREDSECRET" not in caplog.text


def test_logging_filter_redacts_formatted_arguments(caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="api_clients"):
        logging.getLogger("api_clients").warning("failed: %s", URL)
    assert "SECRET123" not in caplog.text
