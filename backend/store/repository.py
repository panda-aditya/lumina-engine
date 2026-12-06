"""
store/repository.py

Read/write access to the point-in-time store (SQLite, see store/schema.py).

All timestamps are UTC ISO-8601 strings ("2026-12-05T22:30:00Z") and all
dates are "YYYY-MM-DD", so they compare correctly as text. Each thread
gets its own connection; WAL mode lets API requests read while an
ingestion job writes.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from sec_parser import trim_company_facts
from store.schema import migrate


def to_iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def from_iso(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


@dataclass(frozen=True)
class CompanyRecord:
    cik: str
    name: str | None
    facts_fetched_at: datetime
    latest_filed: str | None
    n_facts: int


@dataclass(frozen=True)
class StoredSnapshot:
    ticker: str
    fetched_at: datetime
    price: float
    price_as_of: str | None
    market_cap: float | None
    shares_outstanding: float | None
    beta: float | None
    source: str


@dataclass(frozen=True)
class Observation:
    series_id: str
    date: str
    value: float
    available_at: str
    fetched_at: datetime


@dataclass(frozen=True)
class IngestionRun:
    id: int
    job: str
    started_at: datetime
    finished_at: datetime | None
    status: str
    items_ok: int
    items_failed: int
    detail: str | None


_FACT_COLUMNS = ("namespace", "tag", "unit", "start", "end", "val", "fy", "fp", "form", "filed", "accn", "frame")


class Repository:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        with self._connection() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            migrate(conn)

    # -- connections ---------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=10.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            self._local.conn = conn
        return conn

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        yield self._connect()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        with conn:  # commits on success, rolls back on error
            yield conn

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None

    # -- ticker map ----------------------------------------------------------

    def replace_ticker_map(self, mapping: dict[str, tuple[str, str]], fetched_at: datetime) -> int:
        stamp = to_iso(fetched_at)
        with self._transaction() as conn:
            conn.execute("DELETE FROM tickers")
            conn.executemany(
                "INSERT INTO tickers (ticker, cik, name, fetched_at) VALUES (?, ?, ?, ?)",
                [(t.upper(), cik, name, stamp) for t, (cik, name) in mapping.items()],
            )
        return len(mapping)

    def cik_for(self, ticker: str) -> str | None:
        row = self._connect().execute("SELECT cik FROM tickers WHERE ticker = ?", (ticker.upper(),)).fetchone()
        return row["cik"] if row else None

    def ticker_map_fetched_at(self) -> datetime | None:
        row = self._connect().execute("SELECT MAX(fetched_at) AS at FROM tickers").fetchone()
        return from_iso(row["at"]) if row and row["at"] else None

    def tickers_for_cik(self, cik: str) -> list[str]:
        rows = self._connect().execute("SELECT ticker FROM tickers WHERE cik = ? ORDER BY ticker", (cik,))
        return [r["ticker"] for r in rows]

    # -- SEC facts -----------------------------------------------------------

    def store_company_facts(self, cik: str, data: dict[str, Any], fetched_at: datetime) -> int:
        """Stores the facts the parser reads (see sec_parser.trim_company_facts).
        Facts are immutable per filing, so existing rows are kept and new
        filings add rows. Returns the number of new facts."""
        cik = cik.zfill(10)
        trimmed = trim_company_facts(data)
        rows = []
        for namespace, tags in trimmed["facts"].items():
            for tag, body in tags.items():
                for unit, facts in body["units"].items():
                    for f in facts:
                        if f.get("val") is None or not f.get("end") or not f.get("filed") or not f.get("accn"):
                            continue
                        rows.append(
                            (
                                cik,
                                namespace,
                                tag,
                                unit,
                                f.get("start") or "",
                                f["end"],
                                float(f["val"]),
                                f.get("fy"),
                                f.get("fp"),
                                f.get("form"),
                                f["filed"],
                                f["accn"],
                                f.get("frame"),
                            )
                        )
        with self._transaction() as conn:
            before = conn.execute("SELECT COUNT(*) FROM sec_facts WHERE cik = ?", (cik,)).fetchone()[0]
            conn.executemany(
                f"INSERT OR IGNORE INTO sec_facts (cik, {', '.join(_FACT_COLUMNS)}) "
                f"VALUES ({', '.join('?' * (len(_FACT_COLUMNS) + 1))})",
                rows,
            )
            stats = conn.execute(
                "SELECT COUNT(*) AS n, MAX(filed) AS latest FROM sec_facts WHERE cik = ?", (cik,)
            ).fetchone()
            conn.execute(
                "INSERT INTO companies (cik, name, facts_fetched_at, latest_filed, n_facts) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (cik) DO UPDATE SET name = excluded.name, facts_fetched_at = excluded.facts_fetched_at, "
                "latest_filed = excluded.latest_filed, n_facts = excluded.n_facts",
                (cik, trimmed.get("entityName"), to_iso(fetched_at), stats["latest"], stats["n"]),
            )
        return stats["n"] - before

    def company(self, cik: str) -> CompanyRecord | None:
        row = self._connect().execute("SELECT * FROM companies WHERE cik = ?", (cik.zfill(10),)).fetchone()
        if row is None:
            return None
        return CompanyRecord(
            row["cik"], row["name"], from_iso(row["facts_fetched_at"]), row["latest_filed"], row["n_facts"]
        )

    def company_facts(self, cik: str, as_of: date | None = None) -> dict[str, Any] | None:
        """Rebuilds a companyfacts document from stored facts, keeping only
        facts filed on or before `as_of` (all of them if None): exactly
        what was public on that date. None if the company isn't stored."""
        cik = cik.zfill(10)
        record = self.company(cik)
        if record is None:
            return None
        query = f"SELECT {', '.join(_FACT_COLUMNS)} FROM sec_facts WHERE cik = ?"
        params: list[Any] = [cik]
        if as_of is not None:
            query += " AND filed <= ?"
            params.append(as_of.isoformat())
        query += " ORDER BY namespace, tag, unit, end, filed, accn, start"
        facts: dict[str, Any] = {}
        for r in self._connect().execute(query, params):
            fact: dict[str, Any] = {"end": r["end"], "val": r["val"], "accn": r["accn"], "filed": r["filed"]}
            if r["start"]:
                fact["start"] = r["start"]
            for key in ("fy", "fp", "form", "frame"):
                if r[key] is not None:
                    fact[key] = r[key]
            units = facts.setdefault(r["namespace"], {}).setdefault(r["tag"], {"units": {}})["units"]
            units.setdefault(r["unit"], []).append(fact)
        return {"cik": int(cik), "entityName": record.name, "facts": facts}

    # -- market snapshots ----------------------------------------------------

    def add_market_snapshot(
        self,
        ticker: str,
        fetched_at: datetime,
        *,
        price: float,
        price_as_of: str | None,
        market_cap: float | None,
        shares_outstanding: float | None,
        beta: float | None,
        source: str,
    ) -> None:
        with self._transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO market_snapshots "
                "(ticker, fetched_at, price, price_as_of, market_cap, shares_outstanding, beta, source) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (ticker.upper(), to_iso(fetched_at), price, price_as_of, market_cap, shares_outstanding, beta, source),
            )

    def latest_market_snapshot(self, ticker: str, as_of: datetime | None = None) -> StoredSnapshot | None:
        query = "SELECT * FROM market_snapshots WHERE ticker = ?"
        params: list[Any] = [ticker.upper()]
        if as_of is not None:
            query += " AND fetched_at <= ?"
            params.append(to_iso(as_of))
        row = self._connect().execute(query + " ORDER BY fetched_at DESC LIMIT 1", params).fetchone()
        if row is None:
            return None
        return StoredSnapshot(
            row["ticker"],
            from_iso(row["fetched_at"]),
            row["price"],
            row["price_as_of"],
            row["market_cap"],
            row["shares_outstanding"],
            row["beta"],
            row["source"],
        )

    def tracked_tickers(self) -> list[str]:
        """Tickers with stored market data, e.g. ones users have looked up."""
        rows = self._connect().execute("SELECT DISTINCT ticker FROM market_snapshots ORDER BY ticker")
        return [r["ticker"] for r in rows]

    def stored_ciks(self) -> list[str]:
        """Every company with stored filings."""
        return [r["cik"] for r in self._connect().execute("SELECT cik FROM companies ORDER BY cik")]

    # -- macro series --------------------------------------------------------

    def upsert_observations(
        self,
        series_id: str,
        observations: Iterable[tuple[str, float]],
        *,
        source: str,
        fetched_at: datetime,
        publication_lag_days: int = 1,
    ) -> int:
        """Stores (date, value) observations. `available_at` is the date
        plus the publication lag: a daily FRED series such as DGS10 is
        published the next business day."""
        stamp = to_iso(fetched_at)
        rows = [
            (
                series_id,
                obs_date,
                value,
                (date.fromisoformat(obs_date) + timedelta(days=publication_lag_days)).isoformat(),
                source,
                stamp,
            )
            for obs_date, value in observations
        ]
        with self._transaction() as conn:
            conn.executemany(
                "INSERT INTO macro_observations (series_id, date, value, available_at, source, fetched_at) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (series_id, date) DO UPDATE SET "
                "value = excluded.value, source = excluded.source, fetched_at = excluded.fetched_at",
                rows,
            )
        return len(rows)

    def latest_observation(self, series_id: str, as_of: date | None = None) -> Observation | None:
        """The most recent observation that was public on `as_of` (or the
        most recent one stored, if None)."""
        query = "SELECT * FROM macro_observations WHERE series_id = ?"
        params: list[Any] = [series_id]
        if as_of is not None:
            query += " AND available_at <= ?"
            params.append(as_of.isoformat())
        row = self._connect().execute(query + " ORDER BY date DESC LIMIT 1", params).fetchone()
        if row is None:
            return None
        return Observation(
            row["series_id"], row["date"], row["value"], row["available_at"], from_iso(row["fetched_at"])
        )

    def observation_on(self, series_id: str, day: str) -> float | None:
        """The value of the latest observation dated on or before `day`."""
        row = (
            self._connect()
            .execute(
                "SELECT value FROM macro_observations WHERE series_id = ? AND date <= ? ORDER BY date DESC LIMIT 1",
                (series_id, day),
            )
            .fetchone()
        )
        return None if row is None else float(row[0])

    def observation_history(self, series_id: str, since: str) -> list[tuple[str, float]]:
        """(date, value) pairs from `since` on, in date order."""
        rows = (
            self._connect()
            .execute(
                "SELECT date, value FROM macro_observations WHERE series_id = ? AND date >= ? ORDER BY date",
                (series_id, since),
            )
            .fetchall()
        )
        return [(row["date"], row["value"]) for row in rows]

    def series_fetched_at(self, series_id: str) -> datetime | None:
        row = (
            self._connect()
            .execute("SELECT MAX(fetched_at) AS at FROM macro_observations WHERE series_id = ?", (series_id,))
            .fetchone()
        )
        return from_iso(row["at"]) if row and row["at"] else None

    # -- provider call budget ------------------------------------------------

    def try_consume_call(self, provider: str, day: date, limit: int) -> bool:
        """Counts one call against `provider`'s budget for `day`; False (and
        nothing counted) if the budget is already used."""
        with self._transaction() as conn:
            conn.execute(
                "INSERT INTO provider_calls (provider, day, count) VALUES (?, ?, 0) ON CONFLICT DO NOTHING",
                (provider, day.isoformat()),
            )
            cursor = conn.execute(
                "UPDATE provider_calls SET count = count + 1 WHERE provider = ? AND day = ? AND count < ?",
                (provider, day.isoformat(), limit),
            )
            return cursor.rowcount == 1

    def calls_on(self, provider: str, day: date) -> int:
        row = (
            self._connect()
            .execute("SELECT count FROM provider_calls WHERE provider = ? AND day = ?", (provider, day.isoformat()))
            .fetchone()
        )
        return row["count"] if row else 0

    # -- ingestion runs ------------------------------------------------------

    def start_run(self, job: str, started_at: datetime) -> int:
        with self._transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO ingestion_runs (job, started_at, status) VALUES (?, ?, 'running')",
                (job, to_iso(started_at)),
            )
            assert cursor.lastrowid is not None
            return cursor.lastrowid

    def finish_run(
        self, run_id: int, finished_at: datetime, status: str, items_ok: int, items_failed: int, detail: str | None
    ) -> None:
        with self._transaction() as conn:
            conn.execute(
                "UPDATE ingestion_runs SET finished_at = ?, status = ?, items_ok = ?, items_failed = ?, detail = ? "
                "WHERE id = ?",
                (to_iso(finished_at), status, items_ok, items_failed, detail, run_id),
            )

    def recent_runs(self, limit: int = 10) -> list[IngestionRun]:
        rows = self._connect().execute("SELECT * FROM ingestion_runs ORDER BY id DESC LIMIT ?", (limit,))
        return [
            IngestionRun(
                r["id"],
                r["job"],
                from_iso(r["started_at"]),
                from_iso(r["finished_at"]) if r["finished_at"] else None,
                r["status"],
                r["items_ok"],
                r["items_failed"],
                r["detail"],
            )
            for r in rows
        ]

    # -- summary -------------------------------------------------------------

    def counts(self) -> dict[str, int]:
        conn = self._connect()
        return {
            "tickers": conn.execute("SELECT COUNT(*) FROM tickers").fetchone()[0],
            "companies": conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0],
            "sec_facts": conn.execute("SELECT COUNT(*) FROM sec_facts").fetchone()[0],
            "market_snapshots": conn.execute("SELECT COUNT(*) FROM market_snapshots").fetchone()[0],
            "macro_observations": conn.execute("SELECT COUNT(*) FROM macro_observations").fetchone()[0],
        }
