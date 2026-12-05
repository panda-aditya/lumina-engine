"""S2: API keys never reach logs or error messages."""

from __future__ import annotations

import logging

import pytest
import requests

from http_utils import describe_error, redact
from providers.alphavantage import AlphaVantageProvider
from providers.base import ProviderError
from providers.fred import FREDProvider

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


def test_provider_failures_are_redacted(caplog) -> None:
    def failing_get(*args, **kwargs):
        raise requests.ConnectionError(f"Max retries exceeded with url: {URL}")

    av = AlphaVantageProvider("SECRET123", http_get=failing_get, sleep=lambda s: None, min_interval=0)
    fred = FREDProvider("FREDSECRET", http_get=failing_get, sleep=lambda s: None, min_interval=0)
    errors = []
    with caplog.at_level(logging.INFO, logger="providers"):
        for call in (lambda: av.market_quote("MSFT"), lambda: fred.observations("DGS10")):
            with pytest.raises(ProviderError) as info:
                call()
            errors.append(str(info.value))
    assert all(info for info in errors)
    assert caplog.records  # the retries were logged ...
    for text in [caplog.text, *errors]:  # ... without the keys
        assert "SECRET123" not in text and "FREDSECRET" not in text


def test_provider_error_messages_are_redacted() -> None:
    assert "SECRET123" not in str(ProviderError("request_failed", f"failed: {URL}"))


def test_logging_filter_redacts_formatted_arguments(caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="providers"):
        logging.getLogger("providers").warning("failed: %s", URL)
    assert "SECRET123" not in caplog.text
