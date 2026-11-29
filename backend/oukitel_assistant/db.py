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
    # 4. History store: 10-second raw samples, 1-minute aggregates, daily Energy (kWh = wh / 1000).
    #    IF NOT EXISTS so it can be renumbered when merged next to another ticket's migration.
    """
    CREATE TABLE IF NOT EXISTS history_raw (
        station_id TEXT NOT NULL,
        t INTEGER NOT NULL,
        input_w REAL NOT NULL,
        output_w REAL NOT NULL,
        battery REAL NOT NULL,
        PRIMARY KEY (station_id, t)
    ) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS history_minute (
        station_id TEXT NOT NULL,
        t INTEGER NOT NULL,
        online_s REAL NOT NULL,
        input_ws REAL NOT NULL,
        output_ws REAL NOT NULL,
        battery_s REAL NOT NULL,
        PRIMARY KEY (station_id, t)
    ) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS energy_daily (
        station_id TEXT NOT NULL,
        day TEXT NOT NULL,
        channel TEXT NOT NULL,
        wh REAL NOT NULL,
        PRIMARY KEY (station_id, day, channel)
    ) WITHOUT ROWID;
    """,
    # 5. Settings panel (ticket #11): the owner's battery capacity for the Station, overriding
    #    the Model's default (NULL: use the Model's).
    """
    ALTER TABLE station_preferences ADD COLUMN capacity_wh REAL;
    """,
    # 6. Automations: the rules (trigger/conditions/actions as JSON), their runs (the newest 500
    #    per Station are kept), and per-Station state: paused, and when they were last running.
    """
    CREATE TABLE automations (
        id INTEGER PRIMARY KEY,
        station_id TEXT NOT NULL,
        name TEXT NOT NULL,
        enabled INTEGER NOT NULL,
        body TEXT NOT NULL
    );
    CREATE TABLE automation_runs (
        id INTEGER PRIMARY KEY,
        station_id TEXT NOT NULL,
        automation_id INTEGER,
        name TEXT NOT NULL,
        at REAL NOT NULL,
        outcome TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX automation_runs_by_station ON automation_runs (station_id, at);
    CREATE TABLE automation_state (
        station_id TEXT PRIMARY KEY,
        paused INTEGER NOT NULL DEFAULT 0,
        alive_at REAL
    );
    """,
]


def open_database(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")  # the safe pairing with WAL; History writes every 10 s
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
        with conn:
            conn.executescript(script)
            conn.execute(f"PRAGMA user_version = {number}")
    return conn
