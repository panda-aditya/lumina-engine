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
- Short interest: FINRA's consolidated short interest (exchange-listed and
  OTC), from its public API, one month-end settlement date per month. It
  starts with the 2017-12-29 settlement; each is published about eight
  business days after its settlement date.
- News tone: the GDELT Project's average tone of English-language online
  news mentioning a company's name, from its DOC API (2017 onward). GDELT
  asks for at most one request every five seconds.

Usage (from backend/):

    python -m jobs.sentiment_data              # fetch whatever is missing
    python -m jobs.sentiment_data --only float # one source
    python -m jobs.sentiment_data --only news --news-limit 600
"""

from __future__ import annotations

import argparse
import calendar
import csv
import gzip
import io
import json
import logging
import re
import signal
import sys
import time
import zipfile
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import requests

from base_rates import believable_float
from providers.base import NOT_FOUND, ProviderError

logger = logging.getLogger("jobs.sentiment_data")

BACKEND_DIR = Path(__file__).resolve().parent.parent
INSIDER_DIR = BACKEND_DIR / "data" / "insider"
MACRO_PATH = BACKEND_DIR / "data" / "macro.json.gz"
SHORT_INTEREST_DIR = BACKEND_DIR / "data" / "short_interest"
NEWS_PATH = BACKEND_DIR / "data" / "news_tone.json.gz"
NEWS_COMPANIES_PATH = BACKEND_DIR / "evaluation" / "news_companies.json"
"""The companies news tone is fetched for, committed so that a run needs no
SEC frames: CIK -> name, largest public float first."""
NEWS_LIST_SIZE = 600

FIRST_YEAR = 2009
FLOAT_TAG = "EntityPublicFloat"
SHARES_TAG = "EntityCommonStockSharesOutstanding"
INSIDER_URL = (
    "https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/{year}q{quarter}_form345.zip"
)
# FRED series of the market regime: BAA corporate bond spread over the
# 10-year Treasury, the VIX, and the 10-year minus 2-year Treasury spread.
MACRO_SERIES = ("BAA10Y", "VIXCLS", "T10Y2Y")
FINRA_URL = "https://api.finra.org/data/group/otcMarket/name/consolidatedShortInterest"
SHORT_INTEREST_START = (2017, 12)
GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
NEWS_START = "20170101000000"

csv.field_size_limit(10_000_000)


# --- Public float ------------------------------------------------------------------------------


def float_path(cache_dir: Path, year: int, quarter: int, tag: str = FLOAT_TAG) -> Path:
    return cache_dir / f"{tag}_CY{year}Q{quarter}I.json.gz"


def fetch_public_float(
    sec: Any,
    cache_dir: Path,
    years: Iterable[int],
    *,
    refresh: bool = False,
    tag: str = FLOAT_TAG,
    unit: str = "USD",
) -> dict[str, int]:
    """Cache the public-float frame of every calendar quarter (a 10-K
    reports it as of its own second fiscal quarter, which can fall in any
    calendar quarter). With `tag=SHARES_TAG, unit="shares"`, the cover
    pages' shares outstanding instead."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    counts = {"fetched": 0, "cached": 0, "absent": 0, "failed": 0}
    for year in years:
        for quarter in range(1, 5):
            path = float_path(cache_dir, year, quarter, tag)
            if path.exists() and not refresh:
                counts["cached"] += 1
                continue
            try:
                rows = sec.frame(tag, f"CY{year}Q{quarter}I", unit=unit, taxonomy="dei")
                counts["fetched"] += 1
            except ProviderError as exc:
                if exc.reason != NOT_FOUND:
                    logger.warning("%s CY%dQ%d: %s", tag, year, quarter, exc)
                    counts["failed"] += 1
                    continue
                rows, counts["absent"] = [], counts["absent"] + 1
            with gzip.open(path, "wt", encoding="utf-8") as f:
                json.dump(rows, f)
    return counts


def load_public_float(cache_dir: Path, tag: str = FLOAT_TAG) -> dict[str, list[tuple[str, float, str]]]:
    """CIK -> [(as-of date, public float, accession number)], by date. The
    accession number is the filing that reported it. With `tag=SHARES_TAG`,
    shares outstanding as of each cover page's date."""
    out: dict[str, set[tuple[str, float, str]]] = defaultdict(set)
    for path in sorted(cache_dir.glob(f"{tag}_CY*.json.gz")):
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


# --- Short interest ----------------------------------------------------------------------------

ShortMonth = dict[str, list[Any]]
"""Symbol -> [settlement date, shares sold short, average daily volume]."""


def short_interest_path(cache_dir: Path, year: int, month: int) -> Path:
    return cache_dir / f"{year}-{month:02d}.json.gz"


def short_interest_months(today: date) -> list[tuple[int, int]]:
    """Months from SHORT_INTEREST_START whose month-end settlement is out
    (published about two weeks later)."""
    last = (today.year, today.month - 1) if today.day >= 15 else (today.year, today.month - 2)
    if last[1] <= 0:
        last = (last[0] - 1, last[1] + 12)
    out, (y, m) = [], SHORT_INTEREST_START
    while (y, m) <= last:
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def finra_post(url: str, body: dict[str, Any], *, attempts: int = 5, timeout: float = 120.0) -> list[dict[str, Any]]:
    """POST a FINRA data query; retries connection errors, 429s and 5xx."""
    for attempt in range(attempts):
        try:
            response = requests.post(url, json=body, headers={"Accept": "application/json"}, timeout=timeout)
        except requests.RequestException:
            response = None
        if response is not None and response.status_code == 200:
            return json.loads(response.text) if response.text.strip() else []
        if response is not None and response.status_code not in (429,) and response.status_code < 500:
            raise ProviderError(
                NOT_FOUND if response.status_code == 404 else "invalid_response", f"finra: {response.status_code}"
            )
        time.sleep(2.0 * 2**attempt)
    raise ProviderError("request_failed", "finra: no response")


def month_end_short_interest(rows: Iterable[dict[str, Any]]) -> ShortMonth:
    """The latest settlement in the month, per symbol."""
    out: ShortMonth = {}
    for row in rows:
        symbol, settled = row.get("symbolCode"), row.get("settlementDate")
        short = row.get("currentShortPositionQuantity")
        if not symbol or not settled or short is None:
            continue
        if symbol not in out or settled > out[symbol][0]:
            out[symbol] = [settled, float(short), float(row.get("averageDailyVolumeQuantity") or 0)]
    return out


def fetch_short_interest(
    cache_dir: Path, months: Iterable[tuple[int, int]], *, post: Any = finra_post, page: int = 5000
) -> dict[str, int]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    counts = {"fetched": 0, "cached": 0, "empty": 0, "failed": 0}
    fields = ["settlementDate", "symbolCode", "currentShortPositionQuantity", "averageDailyVolumeQuantity"]
    for year, month in months:
        path = short_interest_path(cache_dir, year, month)
        if path.exists():
            counts["cached"] += 1
            continue
        last_day = calendar.monthrange(year, month)[1]
        window = {"startDate": f"{year}-{month:02d}-24", "endDate": f"{year}-{month:02d}-{last_day}"}
        rows: list[dict[str, Any]] = []
        try:
            while True:
                body = {
                    "limit": page,
                    "offset": len(rows),
                    "fields": fields,
                    "dateRangeFilters": [window | {"fieldName": "settlementDate"}],
                }
                batch = post(FINRA_URL, body)
                rows.extend(batch)
                if len(batch) < page:
                    break
        except ProviderError as exc:
            counts["failed"] += 1
            logger.warning("short interest %d-%02d: %s", year, month, exc)
            continue
        if not rows:
            counts["empty"] += 1
            continue
        data = month_end_short_interest(rows)
        with gzip.open(path, "wt", encoding="utf-8") as f:
            json.dump(data, f)
        counts["fetched"] += 1
        logger.info("short interest %d-%02d: %d symbols", year, month, len(data))
    return counts


def load_short_interest(cache_dir: Path) -> dict[str, list[tuple[str, float, float]]]:
    """Symbol -> [(settlement date, shares short, average daily volume)], by date."""
    out: dict[str, list[tuple[str, float, float]]] = defaultdict(list)
    for path in sorted(cache_dir.glob("*.json.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for symbol, (settled, short, adv) in json.load(f).items():
                out[symbol].append((settled, short, adv))
    return {symbol: sorted(rows) for symbol, rows in out.items()}


# --- News tone ---------------------------------------------------------------------------------

_NAME_SUFFIXES = re.compile(
    r"(,|\.|/[A-Z]{2,3}/?|\b(inc|incorporated|corp|corporation|co|company|companies|ltd|limited|plc|llc|lp|l\.p|"
    r"n\.v|s\.a|ag|se|holdings?|group|the|de|md|ma|nv|ny|pa|tx|ca)\b)",
    re.IGNORECASE,
)


def news_query(entity_name: str) -> str | None:
    """A quoted phrase for GDELT from a filer's name: legal suffixes and
    state tags dropped. None when too little is left to search for."""
    words = _NAME_SUFFIXES.sub(" ", entity_name).split()
    phrase = " ".join(w if not w.isupper() or len(w) <= 4 else w.capitalize() for w in words)
    phrase = re.sub(r"[^\w&' -]", "", phrase).strip()
    return f'"{phrase}"' if len(phrase) >= 4 else None


def parse_tone_timeline(data: Any) -> list[tuple[str, float]]:
    """(YYYY-MM-DD, average tone) pairs from a GDELT timelinetone answer.
    GDELT reports 0 for days with no matching article; those are dropped."""
    out: list[tuple[str, float]] = []
    for series in (data or {}).get("timeline", []) if isinstance(data, dict) else []:
        for point in series.get("data", []):
            try:
                day, value = str(point["date"]), float(point["value"])
            except (KeyError, TypeError, ValueError):
                continue
            if value != 0.0:
                out.append((f"{day[:4]}-{day[4:6]}-{day[6:8]}", value))
    return out


NEWS_STAMP = "%Y%m%d%H%M%S"
# A range GDELT won't total in time is split in half, down to about four months (still daily points).
NEWS_MIN_SPAN_DAYS = 120


def gdelt_get(query: str, start: str, end: str, *, attempts: int = 4, spacing: float = 6.0) -> Any:
    """One GDELT tone timeline. GDELT allows one request every 5 seconds, so each waits `spacing` first;
    a 429, a 5xx or a timeout is retried after a longer wait."""
    params = {
        "query": f"{query} sourcelang:english",
        "mode": "timelinetone",
        "format": "json",
        "startdatetime": start,
        "enddatetime": end,
    }
    for attempt in range(attempts):
        time.sleep(spacing if attempt == 0 else spacing + 15.0 * attempt)
        try:
            response = requests.get(GDELT_URL, params=params, timeout=90)
        except requests.RequestException:
            continue
        if response.status_code == 200:
            try:
                return response.json()
            except ValueError:
                return {}  # GDELT answers a query it can't run with a text message
        if response.status_code != 429 and response.status_code < 500:
            return {}
    raise ProviderError("rate_limited", "gdelt: no answer")


def tone_over(get: Any, query: str, start: datetime, end: datetime) -> tuple[list[tuple[str, float]], int]:
    """Daily tone from `start` to `end`, and the number of requests it took. GDELT refuses a long range for
    a much-reported name (429) while answering a year of it, so a range it won't answer is split in half
    rather than retried, down to NEWS_MIN_SPAN_DAYS; only a range that short is retried in full."""
    short = (end - start).days <= NEWS_MIN_SPAN_DAYS
    try:
        return parse_tone_timeline(
            get(query, start.strftime(NEWS_STAMP), end.strftime(NEWS_STAMP), attempts=4 if short else 1)
        ), 1
    except ProviderError:
        if short:
            raise
    mid = (start + (end - start) / 2).replace(hour=0, minute=0, second=0, microsecond=0)
    left, n_left = tone_over(get, query, start, mid)
    right, n_right = tone_over(get, query, mid, end)
    # the day the halves meet is whole only in the right half
    merged = dict(left)
    merged.update(right)
    return sorted(merged.items()), 1 + n_left + n_right


def fetch_news_tone(
    path: Path, companies: dict[str, str], *, get: Any = gdelt_get, end: str | None = None, save_every: int = 5
) -> dict[str, int]:
    """CIK -> {"query", "tone": [(date, tone)]} for each company, cached in
    one file and saved as it goes, so an interrupted run resumes."""
    end_at = (
        datetime.strptime(end, NEWS_STAMP) if end else datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    )
    start_at = datetime.strptime(NEWS_START, NEWS_STAMP)
    cached: dict[str, Any] = {}
    if path.exists():
        with gzip.open(path, "rt", encoding="utf-8") as f:
            cached = json.load(f)
    counts = {"fetched": 0, "cached": 0, "skipped": 0, "failed": 0}

    def save() -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(path, "wt", encoding="utf-8") as f:
            json.dump(cached, f)

    try:
        for cik, name in companies.items():
            if cik in cached:
                counts["cached"] += 1
                continue
            query = news_query(name)
            if query is None:
                counts["skipped"] += 1
                continue
            try:
                tone, requests_made = tone_over(get, query, start_at, end_at)
            except ProviderError as exc:
                counts["failed"] += 1
                logger.warning("news %s: %s", query, exc)
                continue
            if requests_made > 1:
                logger.info("news %s: split into %d requests", query, requests_made)
            cached[cik] = {"query": query, "tone": tone}
            counts["fetched"] += 1
            if counts["fetched"] % save_every == 0:
                save()
                logger.info("news: %d fetched, %d failed", counts["fetched"], counts["failed"])
    finally:
        save()  # also on an interrupt, so a rerun resumes from here
    return counts


def load_news_tone(path: Path) -> dict[str, list[tuple[str, float]]]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return {cik: [(d, float(v)) for d, v in item["tone"]] for cik, item in json.load(f).items()}


def news_companies(frames_dir: Path, limit: int) -> dict[str, str]:
    """The `limit` filers with the largest public float since 2016, with their
    names from the revenue frames: the companies most likely to be in the news.

    Many filers report their float a thousand or a million times too large,
    some for years running, so each company is ranked on the median of the
    floats that are believable (`base_rates.believable_float`: at most
    $10 trillion and at most 300 times the largest annual revenue it has
    reported). A company with no revenue on file is left out."""
    names: dict[str, str] = {}
    revenue: dict[str, float] = {}
    for path in sorted(frames_dir.glob("Revenue*_CY20*.json.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for row in json.load(f):
                cik = str(row["cik"])
                if row.get("entityName"):
                    names[cik] = str(row["entityName"])
                try:
                    revenue[cik] = max(revenue.get(cik, 0.0), float(row["val"]))
                except (KeyError, TypeError, ValueError):
                    continue
    size: dict[str, float] = {}
    for cik, rows in load_public_float(frames_dir).items():
        believable = [v for d, v, _ in rows if d >= "2016-06-01" and believable_float(v, revenue.get(cik, 0.0))]
        if believable and cik in names:
            size[cik] = float(np.median(believable))
    ranked = sorted(size, key=lambda c: -size[c])
    return {cik: names[cik] for cik in ranked[:limit]}


def news_company_list(frames_dir: Path, path: Path, limit: int, *, rebuild: bool = False) -> dict[str, str]:
    """The first `limit` companies of the committed list; with `rebuild` (or
    no list yet), the list is recomputed from the SEC frames and saved."""
    if rebuild or not path.exists():
        companies = news_companies(frames_dir, NEWS_LIST_SIZE)
        if not companies:
            raise SystemExit(f"No SEC frames in {frames_dir}: run --only float first, or use {path.name} from git")
        path.write_text(json.dumps(companies, indent=0, ensure_ascii=False) + "\n", encoding="utf-8")
    with path.open(encoding="utf-8") as f:
        listed: dict[str, str] = json.load(f)
    return dict(list(listed.items())[:limit])


# --- CLI ---------------------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jobs.sentiment_data", description=__doc__)
    parser.add_argument(
        "--only", choices=("float", "shares", "insider", "macro", "short", "news"), help="fetch one source"
    )
    parser.add_argument("--news-limit", type=int, default=600, help="companies to fetch news tone for")
    parser.add_argument("--refresh", action="store_true", help="re-download public-float frames")
    parser.add_argument(
        "--rebuild-news-list", action="store_true", help=f"recompute {NEWS_COMPANIES_PATH.name} from the SEC frames"
    )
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
    if args.only in (None, "shares"):
        print(
            "shares outstanding:",
            fetch_public_float(
                sec, FRAMES_DIR, range(FIRST_YEAR, today.year + 1), refresh=args.refresh, tag=SHARES_TAG, unit="shares"
            ),
        )
    if args.only in (None, "insider"):
        print("insider:", fetch_insider(sec, INSIDER_DIR, quarters_through(today)))
    if args.only in (None, "short"):
        print("short interest:", fetch_short_interest(SHORT_INTEREST_DIR, short_interest_months(today)))
    if args.only in (None, "news"):
        # Stopping the job (SIGTERM) exits through fetch_news_tone's save.
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
        companies = news_company_list(FRAMES_DIR, NEWS_COMPANIES_PATH, args.news_limit, rebuild=args.rebuild_news_list)
        print("news tone:", fetch_news_tone(NEWS_PATH, companies))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
