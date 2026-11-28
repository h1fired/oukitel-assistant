"""Settings store: the Cloud Account and the Station registry, in the local SQLite database.

Credentials never leave this machine except to log in to the vendor cloud.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from .gateway import StationRef
from .models import model_name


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

    def set_station_host(self, station_id: str, host: str) -> None:
        """Remember where a registered Station was found on the LAN."""
        with self._db:
            self._db.execute("UPDATE stations SET host = ? WHERE id = ?", (host, station_id))

    def cloud_account(self) -> CloudAccount | None:
        row = self._db.execute("SELECT region, email, password FROM cloud_account").fetchone()
        return CloudAccount(*row) if row else None

    def save_cloud_account(self, account: CloudAccount) -> None:
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO cloud_account (id, region, email, password) VALUES (1, ?, ?, ?)",
                (account.region, account.email, account.password),
            )
