"""Settings store: the Cloud Account, the Station registry and per-Station preferences, in the
local SQLite database.

Credentials never leave this machine except to log in to the vendor cloud.
"""

from __future__ import annotations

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


@dataclass(frozen=True)
class StationPreferences:
    cloud_readings: bool = True  # fetch the cloud-only Readings (temperature, output voltage)
    low_battery_pct: float = DEFAULT_LOW_BATTERY_PCT  # below this on battery: the low-battery Alert
    capacity_wh: float | None = None  # battery capacity for runtime estimates; None: the Model's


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

    def set_station_host(self, station_id: str, host: str) -> None:
        """Remember where a registered Station was found on the LAN."""
        with self._db:
            self._db.execute("UPDATE stations SET host = ? WHERE id = ?", (host, station_id))

    def rename_station(self, station_id: str, name: str) -> None:
        with self._db:
            self._db.execute("UPDATE stations SET name = ? WHERE id = ?", (name, station_id))

    def set_station_key(self, station_id: str, key: str) -> None:
        """Remember a registered Station's new key."""
        with self._db:
            self._db.execute("UPDATE stations SET key = ? WHERE id = ?", (key, station_id))

    def preferences(self, station_id: str) -> StationPreferences:
        """The Station's preferences; the defaults until any are saved."""
        row = self._db.execute(
            "SELECT cloud_readings, low_battery_pct, capacity_wh FROM station_preferences WHERE station_id = ?",
            (station_id,),
        ).fetchone()
        if not row:
            return StationPreferences()
        return StationPreferences(cloud_readings=bool(row[0]), low_battery_pct=row[1], capacity_wh=row[2])

    def save_preferences(self, station_id: str, prefs: StationPreferences) -> None:
        with self._db:
            self._db.execute(
                """
                INSERT INTO station_preferences (station_id, cloud_readings, low_battery_pct, capacity_wh)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (station_id) DO UPDATE SET
                    cloud_readings = excluded.cloud_readings, low_battery_pct = excluded.low_battery_pct,
                    capacity_wh = excluded.capacity_wh
                """,
                (station_id, int(prefs.cloud_readings), prefs.low_battery_pct, prefs.capacity_wh),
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

