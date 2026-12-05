"""
providers/sec.py

SEC EDGAR: the ticker -> CIK map, XBRL `companyfacts` documents, XBRL
frames (one value per filer for a period) and filer submissions. No key
is required, but SEC asks for a descriptive User-Agent with a contact
address and allows at most 10 requests per second.
"""

from __future__ import annotations

from typing import Any

from providers.base import INVALID_RESPONSE, HttpProvider, ProviderError


class SECProvider(HttpProvider):
    name = "sec"
    TICKER_MAP_URL = "https://www.sec.gov/files/company_tickers.json"
    FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
    FRAMES_URL = "https://data.sec.gov/api/xbrl/frames/{taxonomy}/{tag}/{unit}/{period}.json"
    SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"

    def __init__(self, user_agent: str, **kwargs: Any) -> None:
        kwargs.setdefault("min_interval", 0.11)  # SEC fair-access limit: 10 requests/second
        super().__init__(headers={"User-Agent": user_agent}, **kwargs)

    def ticker_map(self) -> dict[str, tuple[str, str]]:
        """Ticker -> (10-digit CIK, company name)."""
        raw = self.get_json(self.TICKER_MAP_URL)
        # Shaped {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}, ...}
        try:
            mapping = {
                str(e["ticker"]).upper(): (str(e["cik_str"]).zfill(10), str(e.get("title") or "")) for e in raw.values()
            }
        except (AttributeError, KeyError, TypeError):
            raise ProviderError(INVALID_RESPONSE, "sec: unexpected ticker map format") from None
        if not mapping:
            raise ProviderError(INVALID_RESPONSE, "sec: empty ticker map")
        return mapping

    def frame(self, tag: str, period: str, unit: str = "USD", taxonomy: str = "us-gaap") -> list[dict[str, Any]]:
        """One value of `tag` per filer for a calendar period (e.g. "CY2018"):
        rows of {cik, entityName, loc, start, end, val, accn}."""
        data = self.get_json(self.FRAMES_URL.format(taxonomy=taxonomy, tag=tag, unit=unit, period=period))
        rows = data.get("data") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise ProviderError(INVALID_RESPONSE, f"sec: frame {tag}/{period} has no data")
        return rows

    def submissions(self, cik: str) -> dict[str, Any]:
        """Filer metadata (name, SIC code, addresses, tickers) and recent filings."""
        data = self.get_json(self.SUBMISSIONS_URL.format(cik=cik.zfill(10)))
        if not isinstance(data, dict) or "filings" not in data:
            raise ProviderError(INVALID_RESPONSE, f"sec: submissions for CIK {cik} are malformed")
        return data

    def company_facts(self, cik: str) -> dict[str, Any]:
        """The raw companyfacts document for a filer."""
        data = self.get_json(self.FACTS_URL.format(cik=cik.zfill(10)))
        if not isinstance(data, dict) or not isinstance(data.get("facts"), dict):
            raise ProviderError(INVALID_RESPONSE, f"sec: companyfacts for CIK {cik} has no facts")
        return data
