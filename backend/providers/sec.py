"""
providers/sec.py

SEC EDGAR: the ticker -> CIK map and XBRL `companyfacts` documents. No key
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

    def company_facts(self, cik: str) -> dict[str, Any]:
        """The raw companyfacts document for a filer."""
        data = self.get_json(self.FACTS_URL.format(cik=cik.zfill(10)))
        if not isinstance(data, dict) or not isinstance(data.get("facts"), dict):
            raise ProviderError(INVALID_RESPONSE, f"sec: companyfacts for CIK {cik} has no facts")
        return data
