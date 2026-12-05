"""
providers/fred.py

FRED time series (the 10-year Treasury yield `DGS10` today; credit spreads,
VIX and sentiment series in Phase 3). Requires a free key from
https://fred.stlouisfed.org/docs/api/api_key.html.
"""

from __future__ import annotations

from typing import Any

from providers.base import INVALID_RESPONSE, NO_API_KEY, HttpProvider, ProviderError


class FREDProvider(HttpProvider):
    name = "fred"
    BASE_URL = "https://api.stlouisfed.org/fred/series/observations"

    def __init__(self, api_key: str, **kwargs: Any) -> None:
        kwargs.setdefault("min_interval", 0.5)  # FRED allows 120 requests/minute
        super().__init__(**kwargs)
        self._api_key = api_key

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    def observations(self, series_id: str, start: str | None = None) -> list[tuple[str, float]]:
        """(date, value) pairs in date order, in the series' own units
        (DGS10 is in percent). Missing days, which FRED marks ".", are
        skipped."""
        if not self._api_key:
            raise ProviderError(NO_API_KEY, "fred: no API key configured")
        params: dict[str, Any] = {
            "series_id": series_id,
            "api_key": self._api_key,
            "file_type": "json",
            "sort_order": "asc",
        }
        if start:
            params["observation_start"] = start
        data = self.get_json(self.BASE_URL, params)
        rows = data.get("observations") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise ProviderError(INVALID_RESPONSE, f"fred: no observations for {series_id}")
        out: list[tuple[str, float]] = []
        for row in rows:
            value = row.get("value")
            if value in (None, "", "."):
                continue
            try:
                out.append((str(row["date"]), float(value)))
            except (KeyError, TypeError, ValueError):
                continue
        return out
