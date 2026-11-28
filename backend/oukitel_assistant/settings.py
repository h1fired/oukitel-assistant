"""Settings store: the Cloud Account, the Station registry and per-Station preferences, in the
local SQLite database.

Credentials never leave this machine except to log in to the vendor cloud.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

from .gateway import StationRef
from .models import model_name
from .snapshot import DEFAULT_LOW_BATTERY_PCT


@dataclass(frozen=True)
class CloudAccount:
    region: str
    email: str
    password: str


class SettingsStore:
    def __init__(self, db: sqlite3.Connection) -> None:
        self._db = db

    def stations(self) -> list[StationRef]:
        rows = self._db.execute(
            "SELECT id, name, host, key, product_key, mac FROM stations ORDER BY rowid"
        ).fetchall()
        return [
            StationRef(id=id_, name=name, model=model_name(pk), host=host, key=key, product_key=pk, mac=mac)
            for id_, name, host, key, pk, mac in rows
        ]

    def save_station(self, station: StationRef) -> None:
        """Register a Station, or update it when it is already registered."""
        with self._db:
            self._db.execute(
                """
                INSERT INTO stations (id, name, host, key, product_key, mac) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (id) DO UPDATE SET
                    name = excluded.name, host = excluded.host, key = excluded.key,
                    product_key = excluded.product_key, mac = excluded.mac
                """,
                (station.id, station.name, station.host, station.key, station.product_key, station.mac),
            )

    def cloud_account(self) -> CloudAccount | None:
        row = self._db.execute("SELECT region, email, password FROM cloud_account").fetchone()
        return CloudAccount(*row) if row else None

    def save_cloud_account(self, account: CloudAccount) -> None:
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO cloud_account (id, region, email, password) VALUES (1, ?, ?, ?)",
                (account.region, account.email, account.password),
            )

    # ---- per-Station preferences -----------------------------------------
    def low_battery_pct(self, station_id: str) -> float:
        """Battery % below which a Station on battery raises the low-battery Alert."""
        value = self._preference(station_id, "low_battery_pct")
        return float(value) if isinstance(value, (int, float)) else DEFAULT_LOW_BATTERY_PCT

    def set_low_battery_pct(self, station_id: str, pct: float) -> None:
        self._set_preference(station_id, "low_battery_pct", pct)

    def _preference(self, station_id: str, name: str) -> object:
        row = self._db.execute(
            "SELECT value FROM station_preferences WHERE station_id = ? AND name = ?", (station_id, name)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def _set_preference(self, station_id: str, name: str, value: object) -> None:
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO station_preferences (station_id, name, value) VALUES (?, ?, ?)",
                (station_id, name, json.dumps(value)),
            )
