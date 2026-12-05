"""
record_sec_fixtures.py

Records trimmed copies of SEC EDGAR `companyfacts` documents for the
golden-file tests in tests/test_sec_parser.py.

Only the tags sec_parser.py reads are kept, and only rows from 10-K/10-Q
filings for periods ending on or after --since, so each fixture is a small
gzip file instead of several MB of JSON. Re-run this when the parser starts
reading a new tag, then update the expected values in the tests from the
companies' 10-K filings.

Usage (from backend/):
    SEC_USER_AGENT="YourApp you@example.com" python scripts/record_sec_fixtures.py AAPL MSFT
    python scripts/record_sec_fixtures.py --from-dir /path/to/raw/json CIK0000320193
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sec_parser  # noqa: E402

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "companyfacts"
TICKER_MAP_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"


def _wanted_tags() -> set[str]:
    tags: set[str] = set()
    for name in dir(sec_parser):
        value = getattr(sec_parser, name)
        if name.isupper() and isinstance(value, tuple):
            for item in value:
                tags.update(item if isinstance(item, tuple) else (item,))
    return tags


def trim(data: dict, since: str) -> dict:
    wanted = _wanted_tags()
    out = {"cik": data.get("cik"), "entityName": data.get("entityName"), "facts": {}}
    for namespace, tags in data.get("facts", {}).items():
        for tag, body in tags.items():
            if namespace == "us-gaap" and tag not in wanted:
                continue
            if namespace == "dei" and tag != "EntityCommonStockSharesOutstanding":
                continue
            if namespace not in ("us-gaap", "dei"):
                continue
            units = {}
            for unit, rows in body.get("units", {}).items():
                kept = [r for r in rows if r.get("end", "") >= since and r.get("form") in sec_parser.PERIODIC_FORMS]
                if kept:
                    units[unit] = kept
            if units:
                out["facts"].setdefault(namespace, {})[tag] = {"units": units}
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("symbols", nargs="+", help="Tickers (fetched live) or CIK########## names (with --from-dir)")
    parser.add_argument("--from-dir", help="Read raw companyfacts JSON files from this directory instead of SEC")
    parser.add_argument("--since", default="2018-01-01", help="Drop rows for periods ending before this date")
    args = parser.parse_args()

    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": os.environ.get("SEC_USER_AGENT", "Lumina-Engine contact@example.com")}
    ticker_map = None

    for symbol in args.symbols:
        if args.from_dir:
            name = symbol if symbol.startswith("CIK") else f"CIK{symbol}"
            data = json.loads(Path(args.from_dir, f"{name}.json").read_text())
        else:
            if ticker_map is None:
                raw = requests.get(TICKER_MAP_URL, headers=headers, timeout=20).json()
                ticker_map = {e["ticker"].upper(): str(e["cik_str"]).zfill(10) for e in raw.values()}
            cik = ticker_map[symbol.upper()]
            resp = requests.get(FACTS_URL.format(cik=cik), headers=headers, timeout=30)
            resp.raise_for_status()
            data = resp.json()
        trimmed = trim(data, args.since)
        cik = str(trimmed["cik"]).zfill(10)
        path = FIXTURE_DIR / f"CIK{cik}.json.gz"
        with gzip.open(path, "wt", encoding="utf-8") as fh:
            json.dump(trimmed, fh, separators=(",", ":"))
        print(f"{trimmed['entityName']}: {path.name} ({path.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
