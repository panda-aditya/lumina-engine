"""
store/schema.py

SQLite schema for the point-in-time store. Every record carries the date it
became public, so a backtest can ask "what did we know on date D?" without
leaking later information:

- SEC facts: the filing date (`filed`). A restated value arrives in a later
  filing as a new row; the original is kept.
- Market snapshots: when we fetched them (`fetched_at`) and the trading day
  they describe (`price_as_of`).
- Macro observations: `available_at`, the observation date plus the
  series' publication lag.

Migrations are applied in order and tracked with SQLite's `user_version`.
"""

from __future__ import annotations

import sqlite3

MIGRATIONS: tuple[str, ...] = (
    # 1: initial schema
    """
    CREATE TABLE tickers (
        ticker      TEXT PRIMARY KEY,
        cik         TEXT NOT NULL,
        name        TEXT,
        fetched_at  TEXT NOT NULL
    );

    CREATE TABLE companies (
        cik               TEXT PRIMARY KEY,
        name              TEXT,
        facts_fetched_at  TEXT NOT NULL,
        latest_filed      TEXT,
        n_facts           INTEGER NOT NULL
    );

    CREATE TABLE sec_facts (
        cik        TEXT NOT NULL,
        namespace  TEXT NOT NULL,
        tag        TEXT NOT NULL,
        unit       TEXT NOT NULL,
        start      TEXT NOT NULL DEFAULT '',   -- '' for point-in-time (balance sheet) facts
        end        TEXT NOT NULL,
        val        REAL NOT NULL,
        fy         INTEGER,
        fp         TEXT,
        form       TEXT,
        filed      TEXT NOT NULL,
        accn       TEXT NOT NULL,
        frame      TEXT,
        PRIMARY KEY (cik, namespace, tag, unit, start, end, accn)
    ) WITHOUT ROWID;
    CREATE INDEX sec_facts_by_filed ON sec_facts (cik, filed);

    CREATE TABLE market_snapshots (
        ticker              TEXT NOT NULL,
        fetched_at          TEXT NOT NULL,
        price               REAL NOT NULL,
        price_as_of         TEXT,
        market_cap          REAL,
        shares_outstanding  REAL,
        beta                REAL,
        source              TEXT NOT NULL,
        PRIMARY KEY (ticker, fetched_at)
    );

    CREATE TABLE macro_observations (
        series_id     TEXT NOT NULL,
        date          TEXT NOT NULL,
        value         REAL NOT NULL,
        available_at  TEXT NOT NULL,
        source        TEXT NOT NULL,
        fetched_at    TEXT NOT NULL,
        PRIMARY KEY (series_id, date)
    );

    CREATE TABLE provider_calls (
        provider  TEXT NOT NULL,
        day       TEXT NOT NULL,
        count     INTEGER NOT NULL,
        PRIMARY KEY (provider, day)
    );

    CREATE TABLE ingestion_runs (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        job           TEXT NOT NULL,
        started_at    TEXT NOT NULL,
        finished_at   TEXT,
        status        TEXT NOT NULL,
        items_ok      INTEGER NOT NULL DEFAULT 0,
        items_failed  INTEGER NOT NULL DEFAULT 0,
        detail        TEXT
    );
    """,
)


def migrate(conn: sqlite3.Connection) -> int:
    """Applies pending migrations; returns the resulting schema version."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > len(MIGRATIONS):
        raise RuntimeError(f"Database schema version {version} is newer than this code supports ({len(MIGRATIONS)})")
    for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
        # One transaction per migration: executescript() commits anything
        # pending first, then the script's own BEGIN/COMMIT makes it atomic.
        conn.executescript(f"BEGIN;\n{script}\nPRAGMA user_version = {number};\nCOMMIT;")
    return len(MIGRATIONS)
