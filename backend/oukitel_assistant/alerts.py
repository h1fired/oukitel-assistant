"""Alerts engine: noteworthy changes in a Station's situation, raised from its snapshots.

One ``AlertsEngine`` per Station watches the Station snapshots its supervisor publishes, and
wakes itself on the Clock when a debounce or a silence runs out. Rules:

- Mains lost: total input 0 for ``MAINS_DEBOUNCE_S``. Mains restored: non-zero input for
  ``MAINS_DEBOUNCE_S`` after a loss. (There is no mains Reading; zero input is the inference.)
- Low battery: below the Station's low-battery threshold while on battery. It fires once and
  re-arms only after the battery rises ``LOW_BATTERY_REARM_PTS`` above the threshold.
- Station offline: no Telemetry for over ``OFFLINE_AFTER_S`` (link down, or connected but stale).
- Battery full: the battery reaches 100 %. It re-arms once the battery drops to
  ``FULL_REARM_PCT`` so a full battery hovering at 99/100 % doesn't repeat it.

Every Alert is recorded in the ``AlertStore`` (the recent-Alerts feed) and handed to each
``Notifier``. Alerts about an ongoing situation (mains lost, low battery, offline) stay active
until it ends; the Notifiers hear about that too.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from typing import Any, Literal, Protocol

from .clock import Clock
from .snapshot import StationSnapshot

_LOGGER = logging.getLogger(__name__)

AlertKind = Literal["mains-lost", "mains-restored", "low-battery", "station-offline", "battery-full"]
Severity = Literal["info", "warning", "critical"]

SEVERITY: dict[AlertKind, Severity] = {
    "mains-lost": "critical",
    "mains-restored": "info",
    "low-battery": "critical",
    "station-offline": "warning",
    "battery-full": "info",
}

MAINS_DEBOUNCE_S = 30.0
OFFLINE_AFTER_S = 120.0
LOW_BATTERY_REARM_PTS = 5.0
FULL_REARM_PCT = 95.0


@dataclass(frozen=True)
class Alert:
    id: int
    station_id: str
    kind: AlertKind
    severity: Severity
    at: float  # seconds since epoch when it was raised
    active: bool  # the situation it reports is still going on
    ended_at: float | None = None  # when an active Alert's situation ended


def to_json(alert: Alert) -> dict[str, Any]:
    return {
        "id": alert.id,
        "stationId": alert.station_id,
        "kind": alert.kind,
        "severity": alert.severity,
        "at": round(alert.at * 1000),
        "active": alert.active,
        "endedAt": None if alert.ended_at is None else round(alert.ended_at * 1000),
    }


class Notifier(Protocol):
    """A delivery channel for Alerts (in-app today; Telegram or push could follow).

    Called on the event loop and must not block: a channel that talks to the outside world
    should hand the Alert to its own task."""

    def alert_raised(self, alert: Alert) -> None: ...

    def alert_ended(self, alert: Alert) -> None:
        """An active Alert's situation is over (``alert.active`` is now False)."""
        ...


class AlertStore:
    """The recent-Alerts feed, in SQLite, keyed by Station."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self._db = db

    def add(self, station_id: str, kind: AlertKind, at: float, *, active: bool) -> Alert:
        with self._db:
            cur = self._db.execute(
                "INSERT INTO alerts (station_id, kind, severity, at, active) VALUES (?, ?, ?, ?, ?)",
                (station_id, kind, SEVERITY[kind], at, active),
            )
        return Alert(cur.lastrowid or 0, station_id, kind, SEVERITY[kind], at, active)

    def end(self, alert: Alert, at: float) -> Alert:
        with self._db:
            self._db.execute("UPDATE alerts SET active = 0, ended_at = ? WHERE id = ?", (at, alert.id))
        return replace(alert, active=False, ended_at=at)

    def recent(self, station_id: str, limit: int = 50) -> list[Alert]:
        """Newest first."""
        return self._select("WHERE station_id = ? ORDER BY at DESC, id DESC LIMIT ?", (station_id, limit))

    def active(self, station_id: str) -> list[Alert]:
        return self._select("WHERE station_id = ? AND active ORDER BY id", (station_id,))

    def _select(self, where: str, params: tuple[object, ...]) -> list[Alert]:
        rows = self._db.execute(
            f"SELECT id, station_id, kind, severity, at, active, ended_at FROM alerts {where}", params
        ).fetchall()
        return [Alert(id_, sid, kind, sev, at, bool(active), ended) for id_, sid, kind, sev, at, active, ended in rows]


class AlertsEngine:
    """Raises one Station's Alerts. Feed it every snapshot with ``observe``."""

    def __init__(
        self,
        station_id: str,
        clock: Clock,
        store: AlertStore,
        notifiers: Iterable[Notifier],
        low_battery_pct: Callable[[], float],
    ) -> None:
        self._station_id = station_id
        self._clock = clock
        self._store = store
        self._notifiers = list(notifiers)
        self._low_battery_pct = low_battery_pct
        self._snapshot: StationSnapshot | None = None
        # The open Alerts, by kind; picked up again after a restart so they aren't repeated.
        self._active: dict[AlertKind, Alert] = {a.kind: a for a in store.active(station_id)}
        # Mains: whether total input is zero, and since when (None until a fresh Reading says).
        self._input_zero: bool | None = None
        self._input_since = 0.0
        self._mains_lost = "mains-lost" in self._active
        self._low_armed = "low-battery" not in self._active
        self._full_armed: bool | None = None  # None until the first battery level is known
        self._silent_since = clock.now()  # when the Station was last heard of, if it is silent now
        self._timer: asyncio.Task[None] | None = None

    def observe(self, snapshot: StationSnapshot) -> None:
        now = self._clock.now()
        self._snapshot = snapshot
        if snapshot.connection == "online":
            zero = snapshot.input_w == 0
            if zero != self._input_zero:
                self._input_zero, self._input_since = zero, now
        else:
            self._input_zero = None  # no fresh Readings: the debounce starts over when they return
            if snapshot.last_update > 0:
                self._silent_since = snapshot.last_update
        self._evaluate()

    async def stop(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._timer

    # ---- rules -----------------------------------------------------------
    def _evaluate(self) -> None:
        snap = self._snapshot
        if snap is None:
            return
        now = self._clock.now()
        if self._input_zero is not None and now - self._input_since >= MAINS_DEBOUNCE_S:
            if self._input_zero and not self._mains_lost:
                self._mains_lost = True
                self._raise("mains-lost", now, active=True)
            elif not self._input_zero and self._mains_lost:
                self._mains_lost = False
                self._end("mains-lost", now)
                self._raise("mains-restored", now, active=False)
        if snap.connection == "online":  # battery rules need a fresh level
            self._end("station-offline", now)
            self._check_low_battery(snap, now)
            self._check_full(snap, now)
        elif now - self._silent_since >= OFFLINE_AFTER_S and "station-offline" not in self._active:
            self._raise("station-offline", now, active=True)
        self._schedule(now)

    def _check_low_battery(self, snap: StationSnapshot, now: float) -> None:
        threshold = self._low_battery_pct()
        if snap.battery >= threshold + LOW_BATTERY_REARM_PTS:
            self._low_armed = True
            self._end("low-battery", now)
        elif not snap.on_battery:
            self._end("low-battery", now)
        elif snap.battery < threshold and self._low_armed:
            self._low_armed = False
            self._raise("low-battery", now, active=True)

    def _check_full(self, snap: StationSnapshot, now: float) -> None:
        if self._full_armed is None:  # already full when we started watching: nothing happened
            self._full_armed = snap.battery < 100
        if snap.battery <= FULL_REARM_PCT:
            self._full_armed = True
        elif snap.battery >= 100 and self._full_armed:
            self._full_armed = False
            self._raise("battery-full", now, active=False)

    def _schedule(self, now: float) -> None:
        """Wake up again when the nearest debounce or silence runs out."""
        deadlines = []
        if self._input_zero is not None and self._input_zero != self._mains_lost:
            deadlines.append(self._input_since + MAINS_DEBOUNCE_S)
        if self._snapshot is not None and self._snapshot.connection != "online":
            deadlines.append(self._silent_since + OFFLINE_AFTER_S)
        if self._timer is not None and self._timer is not asyncio.current_task():
            self._timer.cancel()
        self._timer = None
        upcoming = [d for d in deadlines if d > now]
        if upcoming:
            self._timer = asyncio.create_task(self._wake_at(min(upcoming)))

    async def _wake_at(self, deadline: float) -> None:
        await self._clock.sleep(deadline - self._clock.now())
        self._timer = None
        self._evaluate()

    # ---- delivery --------------------------------------------------------
    def _raise(self, kind: AlertKind, now: float, *, active: bool) -> None:
        alert = self._store.add(self._station_id, kind, now, active=active)
        if active:
            self._active[kind] = alert
        for notifier in self._notifiers:
            _deliver(notifier.alert_raised, alert)

    def _end(self, kind: AlertKind, now: float) -> None:
        alert = self._active.pop(kind, None)
        if alert is None:
            return
        ended = self._store.end(alert, now)
        for notifier in self._notifiers:
            _deliver(notifier.alert_ended, ended)


def _deliver(send: Callable[[Alert], None], alert: Alert) -> None:
    try:
        send(alert)
    except Exception:  # one broken channel must not stop the others or the rules
        _LOGGER.exception("notifier failed to deliver alert %s", alert.kind)
