"""SQLite access (stdlib ``sqlite3``, no ORM).

``open_database`` opens the file and brings its schema up to date. Each module that persists
something (Settings store, History, Alerts) appends its migration to ``MIGRATIONS``; the schema
version is tracked in ``PRAGMA user_version``.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

# Append-only. Migration N (1-based) brings the schema from version N-1 to N.
MIGRATIONS: list[str] = [
    # 1. Settings store: the Cloud Account (one row) and the Station registry.
    """
    CREATE TABLE cloud_account (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        region TEXT NOT NULL,
        email TEXT NOT NULL,
        password TEXT NOT NULL
    );
    CREATE TABLE stations (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        host TEXT NOT NULL,
        key TEXT NOT NULL,
        product_key TEXT NOT NULL,
        mac TEXT NOT NULL
    );
    """,
    # 2. Per-Station preferences. A Station without a row uses the defaults.
    """
    CREATE TABLE station_preferences (
        station_id TEXT PRIMARY KEY REFERENCES stations (id),
        cloud_readings INTEGER NOT NULL DEFAULT 1
    );
    """,
    # 3. Alerts (ticket #6): the recent-Alerts feed, and the low-battery threshold preference.
    """
    CREATE TABLE alerts (
        id INTEGER PRIMARY KEY,
        station_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        severity TEXT NOT NULL,
        at REAL NOT NULL,
        active INTEGER NOT NULL,
        ended_at REAL
    );
    CREATE INDEX alerts_by_station ON alerts (station_id, at);
    ALTER TABLE station_preferences ADD COLUMN low_battery_pct REAL NOT NULL DEFAULT 20;
    """,
]


def open_database(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
        with conn:
            conn.executescript(script)
            conn.execute(f"PRAGMA user_version = {number}")
    return conn
