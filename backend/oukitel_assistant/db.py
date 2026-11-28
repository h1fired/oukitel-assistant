"""SQLite access (stdlib ``sqlite3``, no ORM).

``open_database`` opens the file and brings its schema up to date. Each module that persists
something (Settings store, History, Alerts) appends its migration to ``MIGRATIONS``; the schema
version is tracked in ``PRAGMA user_version``.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

# Append-only. Migration N (1-based) brings the schema from version N-1 to N.
MIGRATIONS: list[str] = []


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
