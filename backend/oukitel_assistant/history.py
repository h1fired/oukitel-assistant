"""History: past Power and battery of each Station, and the daily Energy calculated from it.

A ``HistoryRecorder`` per Station listens to the Station snapshots and integrates Power over
time in 10-second windows aligned to the Clock. Only time the Station is online counts: while it
is stale or offline nothing is recorded, so those periods stay gaps instead of invented values.
Each closed window is written to the ``HistoryStore``:

- a raw sample (time-weighted means of input, output and battery), kept ``RAW_KEEP_S`` (7 days);
- into its 1-minute aggregate, kept ``MINUTE_KEEP_S`` (1 year);
- into the daily Energy totals (in, out and per Port), kept forever. A day is a calendar day in
  local time; local midnight always falls on a window boundary.

Everything is keyed by Station id.
"""

from __future__ import annotations

import asyncio
import contextlib
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo

from .clock import Clock
from .snapshot import StationSnapshot

STEP_S = 10
MINUTE_S = 60
DAY_S = 86_400
RAW_KEEP_S = 7 * DAY_S
MINUTE_KEEP_S = 365 * DAY_S
PRUNE_EVERY_S = 3600


@dataclass
class Window:
    """What happened in one 10-second window: Power and battery integrated over online time."""

    start: int
    online_s: float = 0.0
    input_ws: float = 0.0  # watt-seconds
    output_ws: float = 0.0
    battery_s: float = 0.0  # %-seconds
    port_ws: dict[str, float] = field(default_factory=lambda: defaultdict(float))

    def add(self, snapshot: StationSnapshot, seconds: float) -> None:
        self.online_s += seconds
        self.input_ws += snapshot.input_w * seconds
        self.output_ws += snapshot.output_w * seconds
        self.battery_s += snapshot.battery * seconds
        for port in snapshot.ports:
            self.port_ws[port.id] += port.watts * seconds


@dataclass(frozen=True)
class DayEnergy:
    day: date
    in_kwh: float | None  # None: nothing was recorded that day
    out_kwh: float | None
    ports_kwh: dict[str, float]


class HistoryStore:
    """``local_tz`` decides where days begin; None means the computer's local time zone."""

    def __init__(self, db: sqlite3.Connection, local_tz: tzinfo | None = None) -> None:
        self._db = db
        self._tz = local_tz

    def local_day(self, t: float) -> date:
        return datetime.fromtimestamp(t, self._tz).date()

    def record(self, station_id: str, window: Window) -> None:
        if window.online_s <= 0:
            return
        day = self.local_day(window.start).isoformat()
        energy = {"in": window.input_ws, "out": window.output_ws}
        energy.update({f"port:{p}": ws for p, ws in window.port_ws.items()})
        with self._db:
            self._db.executemany(
                """
                INSERT INTO energy_daily (station_id, day, channel, wh) VALUES (?, ?, ?, ?)
                ON CONFLICT (station_id, day, channel) DO UPDATE SET wh = wh + excluded.wh
                """,
                [(station_id, day, channel, ws / 3600) for channel, ws in energy.items()],
            )

    def energy(self, station_id: str, days: int, now: float) -> list[DayEnergy]:
        """Daily Energy for the last ``days`` local days, oldest first, ending today."""
        today = self.local_day(now)
        first = today - timedelta(days=days - 1)
        totals: dict[str, dict[str, float]] = defaultdict(dict)
        for day, channel, wh in self._db.execute(
            "SELECT day, channel, wh FROM energy_daily WHERE station_id = ? AND day >= ? AND day <= ?",
            (station_id, first.isoformat(), today.isoformat()),
        ):
            totals[day][channel] = wh
        out = []
        for i in range(days):
            day = first + timedelta(days=i)
            t = totals.get(day.isoformat())
            if not t:
                out.append(DayEnergy(day, None, None, {}))
                continue
            ports = {c.removeprefix("port:"): wh / 1000 for c, wh in t.items() if c.startswith("port:")}
            out.append(DayEnergy(day, t.get("in", 0) / 1000, t.get("out", 0) / 1000, ports))
        return out


class HistoryRecorder:
    """Records one Station's snapshots into the History store. Feed it with ``observe``."""

    def __init__(self, station_id: str, store: HistoryStore, clock: Clock) -> None:
        self._station_id = station_id
        self._store = store
        self._clock = clock
        self._current: StationSnapshot | None = None  # the latest snapshot, while online
        self._since = 0.0  # integrated up to here
        self._window: Window | None = None
        self._online = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def observe(self, snapshot: StationSnapshot) -> None:
        now = self._clock.now()
        self._integrate(now)
        self._since = now
        if snapshot.connection == "online":
            self._current = snapshot
            self._online.set()
        else:
            self._current = None
            self._online.clear()

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name=f"history:{self._station_id}")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _run(self) -> None:
        while True:
            await self._online.wait()
            now = self._clock.now()
            start = int(now // STEP_S * STEP_S)
            self._window = Window(start)
            self._since = max(self._since, start)
            await self._clock.sleep(start + STEP_S - now)
            self._integrate(start + STEP_S)
            window, self._window = self._window, None
            self._store.record(self._station_id, window)

    def _integrate(self, until: float) -> None:
        """Add the time from ``_since`` to ``until`` (within the open window) at the current values."""
        w = self._window
        if w is None or self._current is None:
            return
        until = min(until, w.start + STEP_S)
        if until > self._since:
            w.add(self._current, until - self._since)
            self._since = until

