"""
jobs/sentiment_data.py

Downloads the free market-sentiment data the sentiment channels are
measured on, and caches it under data/ (not committed; the fitted results
are). Every source is free and needs no key:

- Public float (`dei:EntityPublicFloat`): the market value of the shares
  held by non-affiliates, which every 10-K reports as of the end of the
  second fiscal quarter. Taken from SEC XBRL frames, one file per calendar
  quarter. It is what the market was paying for the company, known from
  the 10-K's filing date: the point-in-time market valuation.
- Insider trades: SEC's quarterly Form 3/4/5 datasets. Only open-market
  purchases (code P) and sales (code S) on original Form 4s are kept,
  summed per issuer and filing month (an insider trade is public when the
  Form 4 is filed, within two business days).
- Market regime: FRED daily series (credit spread, VIX, yield curve),
  from FRED's public CSV.

Usage (from backend/):

    python -m jobs.sentiment_data              # fetch whatever is missing
    python -m jobs.sentiment_data --only float # one source
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import logging
import zipfile
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any

from providers.base import NOT_FOUND, ProviderError

logger = logging.getLogger("jobs.sentiment_data")

BACKEND_DIR = Path(__file__).resolve().parent.parent
INSIDER_DIR = BACKEND_DIR / "data" / "insider"
MACRO_PATH = BACKEND_DIR / "data" / "macro.json.gz"

FIRST_YEAR = 2009
FLOAT_TAG = "EntityPublicFloat"
INSIDER_URL = (
    "https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/{year}q{quarter}_form345.zip"
)
# FRED series of the market regime: BAA corporate bond spread over the
# 10-year Treasury, the VIX, and the 10-year minus 2-year Treasury spread.
MACRO_SERIES = ("BAA10Y", "VIXCLS", "T10Y2Y")

csv.field_size_limit(10_000_000)


# --- Public float ------------------------------------------------------------------------------


def float_path(cache_dir: Path, year: int, quarter: int) -> Path:
    return cache_dir / f"{FLOAT_TAG}_CY{year}Q{quarter}I.json.gz"


def fetch_public_float(sec: Any, cache_dir: Path, years: Iterable[int], *, refresh: bool = False) -> dict[str, int]:
    """Cache the public-float frame of every calendar quarter (a 10-K
    reports it as of its own second fiscal quarter, which can fall in any
    calendar quarter)."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    counts = {"fetched": 0, "cached": 0, "absent": 0, "failed": 0}
    for year in years:
        for quarter in range(1, 5):
            path = float_path(cache_dir, year, quarter)
            if path.exists() and not refresh:
                counts["cached"] += 1
                continue
            try:
                rows = sec.frame(FLOAT_TAG, f"CY{year}Q{quarter}I", taxonomy="dei")
                counts["fetched"] += 1
            except ProviderError as exc:
                if exc.reason != NOT_FOUND:
                    logger.warning("public float CY%dQ%d: %s", year, quarter, exc)
                    counts["failed"] += 1
                    continue
                rows, counts["absent"] = [], counts["absent"] + 1
            with gzip.open(path, "wt", encoding="utf-8") as f:
                json.dump(rows, f)
    return counts


def load_public_float(cache_dir: Path) -> dict[str, list[tuple[str, float, str]]]:
    """CIK -> [(as-of date, public float, accession number)], by date. The
    accession number is the 10-K that reported it."""
    out: dict[str, set[tuple[str, float, str]]] = defaultdict(set)
    for path in sorted(cache_dir.glob(f"{FLOAT_TAG}_CY*.json.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for row in json.load(f):
                try:
                    val = float(row["val"])
                    if val > 0:
                        out[str(row["cik"])].add((str(row["end"]), val, str(row.get("accn") or "")))
                except (KeyError, TypeError, ValueError):
                    continue
    return {cik: sorted(rows) for cik, rows in out.items()}


# --- Insider trades ----------------------------------------------------------------------------

InsiderMonths = dict[str, dict[str, list[float]]]
"""Issuer CIK -> filing month ("YYYY-MM") -> [purchase value, sale value,
purchase filings, sale filings]."""


def insider_path(cache_dir: Path, year: int, quarter: int) -> Path:
    return cache_dir / f"{year}q{quarter}.json.gz"


def _tsv(archive: zipfile.ZipFile, name: str) -> Iterator[dict[str, str]]:
    with archive.open(name) as raw:
        yield from csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8", errors="replace"), delimiter="\t")


def _month(filing_date: str) -> str | None:
    try:
        return datetime.strptime(filing_date.strip(), "%d-%b-%Y").strftime("%Y-%m")
    except ValueError:
        return None


def aggregate_insider_zip(data: bytes) -> InsiderMonths:
    """Open-market purchases and sales on original Form 4s, per issuer and
    filing month. Values are shares x price per share; a filing counts
    once per side however many lines it has."""
    archive = zipfile.ZipFile(io.BytesIO(data))
    filings: dict[str, tuple[str, str]] = {}
    for row in _tsv(archive, "SUBMISSION.tsv"):
        month = _month(row.get("FILING_DATE", ""))
        cik = (row.get("ISSUERCIK") or "").strip().lstrip("0")
        if row.get("DOCUMENT_TYPE", "").strip() == "4" and month and cik:
            filings[row["ACCESSION_NUMBER"]] = (cik, month)

    out: InsiderMonths = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0, 0.0, 0.0]))
    seen: set[tuple[str, int]] = set()
    for row in _tsv(archive, "NONDERIV_TRANS.tsv"):
        code = (row.get("TRANS_CODE") or "").strip()
        accession = row.get("ACCESSION_NUMBER", "")
        if code not in ("P", "S") or accession not in filings:
            continue
        side = 0 if code == "P" else 1
        cik, month = filings[accession]
        try:
            value = float(row.get("TRANS_SHARES") or 0) * float(row.get("TRANS_PRICEPERSHARE") or 0)
        except ValueError:
            value = 0.0
        cell = out[cik][month]
        cell[side] += max(value, 0.0)
        if (accession, side) not in seen:
            seen.add((accession, side))
            cell[2 + side] += 1
    return {cik: dict(months) for cik, months in out.items()}


def quarters_through(today: date) -> list[tuple[int, int]]:
    """Every calendar quarter from FIRST_YEAR whose dataset should be out
    (SEC posts a quarter a few weeks after it ends)."""
    last = (today.year, (today.month - 1) // 3)  # the last finished quarter
    if last[1] == 0:
        last = (today.year - 1, 4)
    return [(y, q) for y in range(FIRST_YEAR, last[0] + 1) for q in range(1, 5) if (y, q) <= last]


def fetch_insider(sec: Any, cache_dir: Path, quarters: Iterable[tuple[int, int]]) -> dict[str, int]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    counts = {"fetched": 0, "cached": 0, "absent": 0, "failed": 0}
    for year, quarter in quarters:
        path = insider_path(cache_dir, year, quarter)
        if path.exists():
            counts["cached"] += 1
            continue
        try:
            data = sec.get_bytes(INSIDER_URL.format(year=year, quarter=quarter))
            months = aggregate_insider_zip(data)
        except ProviderError as exc:
            key = "absent" if exc.reason == NOT_FOUND else "failed"
            counts[key] += 1
            logger.warning("insider %dq%d: %s", year, quarter, exc)
            continue
        except (zipfile.BadZipFile, KeyError) as exc:
            counts["failed"] += 1
            logger.warning("insider %dq%d: unreadable dataset (%s)", year, quarter, exc)
            continue
        with gzip.open(path, "wt", encoding="utf-8") as f:
            json.dump(months, f)
        counts["fetched"] += 1
        logger.info("insider %dq%d: %d issuers", year, quarter, len(months))
    return counts


def load_insider(cache_dir: Path) -> InsiderMonths:
    out: InsiderMonths = defaultdict(dict)
    for path in sorted(cache_dir.glob("*q*.json.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for cik, months in json.load(f).items():
                for month, cell in months.items():
                    prior = out[cik].get(month)
                    out[cik][month] = [a + b for a, b in zip(prior, cell, strict=True)] if prior else cell
    return dict(out)


# --- Market regime -----------------------------------------------------------------------------


def fetch_macro(fred: Any, path: Path) -> dict[str, int]:
    series = {sid: fred.observations(sid, start=f"{FIRST_YEAR - 1}-01-01") for sid in MACRO_SERIES}
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(series, f)
    return {sid: len(rows) for sid, rows in series.items()}


def load_macro(path: Path) -> dict[str, list[tuple[str, float]]]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return {sid: [(d, float(v)) for d, v in rows] for sid, rows in json.load(f).items()}


# --- CLI ---------------------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jobs.sentiment_data", description=__doc__)
    parser.add_argument("--only", choices=("float", "insider", "macro"), help="fetch one source")
    parser.add_argument("--refresh", action="store_true", help="re-download public-float frames")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    from jobs.base_rates import FRAMES_DIR
    from providers.fred import FREDProvider
    from providers.sec import SECProvider
    from settings import Settings

    settings = Settings.from_env()
    sec = SECProvider(settings.sec_user_agent, timeout=120.0)
    today = date.today()
    if args.only in (None, "macro"):
        print("macro:", fetch_macro(FREDProvider(settings.fred_api_key), MACRO_PATH))
    if args.only in (None, "float"):
        print(
            "public float:",
            fetch_public_float(sec, FRAMES_DIR, range(FIRST_YEAR, today.year + 1), refresh=args.refresh),
        )
    if args.only in (None, "insider"):
        print("insider:", fetch_insider(sec, INSIDER_DIR, quarters_through(today)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
