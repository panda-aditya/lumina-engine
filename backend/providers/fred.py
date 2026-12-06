"""
providers/fred.py

FRED time series: the 10-year Treasury yield `DGS10` and the market-regime
series in `sentiment.MACRO_SERIES` (credit spread, VIX, yield curve).

With a free key (https://fred.stlouisfed.org/docs/api/api_key.html) it uses
the FRED API; without one it reads the same series from FRED's public
CSV download, which needs no key.
"""

from __future__ import annotations

from typing import Any

from providers.base import INVALID_RESPONSE, HttpProvider, ProviderError


class FREDProvider(HttpProvider):
    name = "fred"
    BASE_URL = "https://api.stlouisfed.org/fred/series/observations"
    CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"

    def __init__(self, api_key: str, **kwargs: Any) -> None:
        kwargs.setdefault("min_interval", 0.5)  # FRED allows 120 requests/minute
        super().__init__(**kwargs)
        self._api_key = api_key

    @property
    def configured(self) -> bool:
        return True  # the public CSV needs no key

    def observations(self, series_id: str, start: str | None = None) -> list[tuple[str, float]]:
        """(date, value) pairs in date order, in the series' own units
        (DGS10 is in percent). Missing days, which FRED marks ".", are
        skipped."""
        if not self._api_key:
            return self._public_csv(series_id, start)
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

    def _public_csv(self, series_id: str, start: str | None) -> list[tuple[str, float]]:
        params: dict[str, Any] = {"id": series_id}
        if start:
            params["cosd"] = start
        text = self.get_bytes(self.CSV_URL, params).decode("utf-8", errors="replace")
        lines = text.strip().splitlines()
        if not lines or "," not in lines[0] or lines[0].lstrip().startswith("<"):
            raise ProviderError(INVALID_RESPONSE, f"fred: no CSV for {series_id}")
        out: list[tuple[str, float]] = []
        for line in lines[1:]:
            day, _, value = line.partition(",")
            try:
                out.append((day.strip(), float(value)))
            except ValueError:
                continue  # missing days are empty or "."
        return out
