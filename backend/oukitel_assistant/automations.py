"""Automations: owner-defined rules the dashboard runs on its own (see ADR 0002).

An Automation has one trigger, optional conditions (all must hold) and one or more actions
(Controls to change). It fires at the moment its trigger happens and changes the Controls once;
it never holds a state. Triggers:

- ``time``: every day (or on some weekdays) at HH:MM, local time.
- ``battery``: the battery drops below / rises to a level. Fires once per crossing and re-arms
  only after the battery moves ``BATTERY_REARM_PTS`` back the other way.
- ``mains``: mains power lost / restored, as the Alerts engine detects it (30 s debounce).
- ``idle``: a switchable Port is on but draws less than N W for M minutes.

Each firing is an ``AutomationRun`` (done, failed or skipped): skipped when its conditions don't
hold, when Automations are paused, or when the dashboard wasn't running at its time. An action
the Station can't take right now (offline or silent) is tried once more when it is back, up to
``RETRY_WITHIN_S`` after the trigger. Output frequency and voltage are never allowed: changing
them unattended can damage devices.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import sqlite3
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo
from typing import Any, Literal

from .alerts import Alert
from .clock import Clock
from .errors import ApiError
from .models import ControlSpec
from .snapshot import StationSnapshot

_LOGGER = logging.getLogger(__name__)

BATTERY_REARM_PTS = 2.0
RETRY_WITHIN_S = 300.0
HEARTBEAT_S = 60.0
RUNS_KEPT = 500
NAME_MAX_LEN = 60
MAX_ACTIONS = 5
_RETRYABLE = {"station-offline", "station-silent"}
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

Outcome = Literal["done", "failed", "skipped"]


# ---- the Automation itself -------------------------------------------------
@dataclass(frozen=True)
class Automation:
    id: int
    station_id: str
    name: str
    enabled: bool
    trigger: dict[str, Any]
    conditions: dict[str, Any]
    actions: tuple[dict[str, Any], ...]
    guarded: bool = False  # some action can cut power (a Guarded Control)


@dataclass(frozen=True)
class AutomationRun:
    id: int
    station_id: str
    automation_id: int | None
    name: str
    at: float  # seconds since epoch of the trigger
    outcome: Outcome
    detail: str = ""


def to_json(a: Automation) -> dict[str, Any]:
    return {
        "id": a.id,
        "name": a.name,
        "enabled": a.enabled,
        "trigger": a.trigger,
        "conditions": a.conditions,
        "actions": list(a.actions),
        "guarded": a.guarded,
    }


def run_json(r: AutomationRun) -> dict[str, Any]:
    return {
        "id": r.id,
        "stationId": r.station_id,
        "automationId": r.automation_id,
        "name": r.name,
        "at": round(r.at * 1000),
        "outcome": r.outcome,
        "detail": r.detail,
    }


# ---- validation ------------------------------------------------------------
def allowed_controls(controls: Iterable[ControlSpec]) -> dict[str, ControlSpec]:
    """The Controls an Automation may change: every one but those whose every change is
    guarded (output frequency and voltage)."""
    return {c.id: c for c in controls if c.guard != "always"}


def validate(body: dict[str, Any], controls: Iterable[ControlSpec]) -> tuple[dict, dict, tuple[dict, ...], bool]:
    """Check an Automation against the Station's Model; returns (trigger, conditions, actions,
    guarded) in canonical form. Raises ApiError 422 invalid-automation naming the field."""
    allowed = allowed_controls(controls)
    name = body.get("name")
    if not isinstance(name, str) or not (1 <= len(name.strip()) <= NAME_MAX_LEN):
        raise _invalid("name", f"Give it a name of 1 to {NAME_MAX_LEN} characters.")
    trigger = _trigger(body.get("trigger"), allowed)
    conditions = _conditions(body.get("conditions") or {})
    actions_in = body.get("actions")
    if not isinstance(actions_in, list) or not (1 <= len(actions_in) <= MAX_ACTIONS):
        raise _invalid("actions", f"Add 1 to {MAX_ACTIONS} actions.")
    actions: list[dict[str, Any]] = []
    guarded = False
    for i, action in enumerate(actions_in):
        if not isinstance(action, dict) or action.get("control") not in allowed:
            raise _invalid(f"actions.{i}.control", "An Automation can't change that Control on this Station.")
        spec = allowed[action["control"]]
        raw = spec.raw(action.get("value"))
        if raw is None:
            raise _invalid(f"actions.{i}.value", f"{action.get('value')!r} is not a valid value for the {spec.label}.")
        guarded = guarded or spec.needs_confirmation(raw)
        actions.append({"control": spec.id, "value": action["value"]})
    return trigger, conditions, tuple(actions), guarded


def guard_message(actions: Iterable[dict[str, Any]], controls: Iterable[ControlSpec]) -> str:
    specs = {c.id: c for c in controls}
    cut = []
    for action in actions:
        spec = specs.get(action["control"])
        raw = spec.raw(action["value"]) if spec else None
        if spec is not None and raw is not None and spec.needs_confirmation(raw):
            cut.append(spec.label)
    return (
        f"This Automation can turn off {', '.join(cut)} on its own, cutting power to whatever is plugged in. "
        "Confirm to let it."
    )


def _trigger(t: Any, allowed: dict[str, ControlSpec]) -> dict[str, Any]:
    if not isinstance(t, dict):
        raise _invalid("trigger", "Pick a trigger.")
    kind = t.get("type")
    if kind == "time":
        return {"type": "time", "at": _hhmm(t.get("at"), "trigger.at"), "days": _days(t.get("days"), "trigger.days")}
    if kind == "battery":
        if t.get("direction") not in ("below", "above"):
            raise _invalid("trigger.direction", "Pick below or above.")
        return {"type": "battery", "direction": t["direction"], "pct": _pct(t.get("pct"), "trigger.pct")}
    if kind == "mains":
        if t.get("event") not in ("lost", "restored"):
            raise _invalid("trigger.event", "Pick lost or restored.")
        return {"type": "mains", "event": t["event"]}
    if kind == "idle":
        spec = allowed.get(t.get("control", ""))
        if spec is None or spec.kind != "switch":
            raise _invalid("trigger.control", "Pick a Port this Station can switch.")
        watts = t.get("watts")
        if not _number(watts) or not (0 < watts <= 100):
            raise _invalid("trigger.watts", "Use a level between 0 and 100 W.")
        minutes = t.get("minutes")
        if not _number(minutes) or not (1 <= minutes <= 24 * 60):
            raise _invalid("trigger.minutes", "Use 1 to 1440 minutes.")
        return {"type": "idle", "control": spec.id, "watts": watts, "minutes": minutes}
    raise _invalid("trigger.type", "Pick a trigger.")


def _conditions(c: Any) -> dict[str, Any]:
    if not isinstance(c, dict):
        raise _invalid("conditions", "Conditions are not valid.")
    out: dict[str, Any] = {}
    if c.get("source") is not None:
        if c["source"] not in ("battery", "mains"):
            raise _invalid("conditions.source", "Pick on battery or on mains.")
        out["source"] = c["source"]
    for key in ("batteryBelow", "batteryAbove"):
        if c.get(key) is not None:
            out[key] = _pct(c[key], f"conditions.{key}")
    if c.get("window") is not None:
        w = c["window"]
        if not isinstance(w, dict):
            raise _invalid("conditions.window", "Use HH:MM to HH:MM.")
        out["window"] = {"from": _hhmm(w.get("from"), "conditions.window"), "to": _hhmm(w.get("to"), "conditions.window")}
    if c.get("days") is not None:
        out["days"] = _days(c["days"], "conditions.days")
    return out


def _hhmm(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not _HHMM.match(value):
        raise _invalid(field_name, "Use 24-hour time, HH:MM.")
    return value


def _days(value: Any, field_name: str) -> list[int]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(d, int) or isinstance(d, bool) or not 0 <= d <= 6 for d in value):
        raise _invalid(field_name, "Days are 0 (Monday) to 6 (Sunday).")
    return sorted(set(value))


def _pct(value: Any, field_name: str) -> float:
    if not _number(value) or not (0 <= value <= 100):
        raise _invalid(field_name, "Use 0 to 100 %.")
    return value


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _invalid(field_name: str, message: str) -> ApiError:
    return ApiError(422, "invalid-automation", message, field=field_name)


# ---- persistence ------------------------------------------------------------
class AutomationStore:
    """Automations, their runs, and per-Station state (paused, last seen running), in SQLite."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self._db = db

    def list(self, station_id: str) -> list[Automation]:
        rows = self._db.execute(
            "SELECT id, name, enabled, body FROM automations WHERE station_id = ? ORDER BY id", (station_id,)
        ).fetchall()
        return [self._row(station_id, *row) for row in rows]

    def get(self, station_id: str, automation_id: int) -> Automation | None:
        row = self._db.execute(
            "SELECT id, name, enabled, body FROM automations WHERE station_id = ? AND id = ?", (station_id, automation_id)
        ).fetchone()
        return self._row(station_id, *row) if row else None

    def save(self, a: Automation) -> Automation:
        body = json.dumps({"trigger": a.trigger, "conditions": a.conditions, "actions": list(a.actions), "guarded": a.guarded})
        with self._db:
            if a.id:
                self._db.execute(
                    "UPDATE automations SET name = ?, enabled = ?, body = ? WHERE id = ? AND station_id = ?",
                    (a.name, a.enabled, body, a.id, a.station_id),
                )
                return a
            cur = self._db.execute(
                "INSERT INTO automations (station_id, name, enabled, body) VALUES (?, ?, ?, ?)",
                (a.station_id, a.name, a.enabled, body),
            )
        return Automation(cur.lastrowid or 0, a.station_id, a.name, a.enabled, a.trigger, a.conditions, a.actions, a.guarded)

    def delete(self, station_id: str, automation_id: int) -> bool:
        with self._db:
            cur = self._db.execute("DELETE FROM automations WHERE station_id = ? AND id = ?", (station_id, automation_id))
        return cur.rowcount > 0

    def paused(self, station_id: str) -> bool:
        row = self._db.execute("SELECT paused FROM automation_state WHERE station_id = ?", (station_id,)).fetchone()
        return bool(row and row[0])

    def set_paused(self, station_id: str, paused: bool) -> None:
        with self._db:
            self._db.execute(
                "INSERT INTO automation_state (station_id, paused) VALUES (?, ?) "
                "ON CONFLICT (station_id) DO UPDATE SET paused = excluded.paused",
                (station_id, paused),
            )

    def alive_at(self, station_id: str) -> float | None:
        """When Automations were last known to be running for this Station."""
        row = self._db.execute("SELECT alive_at FROM automation_state WHERE station_id = ?", (station_id,)).fetchone()
        return row[0] if row else None

    def set_alive_at(self, station_id: str, at: float) -> None:
        with self._db:
            self._db.execute(
                "INSERT INTO automation_state (station_id, alive_at) VALUES (?, ?) "
                "ON CONFLICT (station_id) DO UPDATE SET alive_at = excluded.alive_at",
                (station_id, at),
            )

    def add_run(self, station_id: str, automation: Automation, at: float, outcome: Outcome, detail: str) -> AutomationRun:
        with self._db:
            cur = self._db.execute(
                "INSERT INTO automation_runs (station_id, automation_id, name, at, outcome, detail) VALUES (?, ?, ?, ?, ?, ?)",
                (station_id, automation.id, automation.name, at, outcome, detail),
            )
            self._db.execute(
                "DELETE FROM automation_runs WHERE station_id = ? AND id NOT IN "
                "(SELECT id FROM automation_runs WHERE station_id = ? ORDER BY id DESC LIMIT ?)",
                (station_id, station_id, RUNS_KEPT),
            )
        return AutomationRun(cur.lastrowid or 0, station_id, automation.id, automation.name, at, outcome, detail)

    def recent_runs(self, station_id: str, limit: int = 50) -> list[AutomationRun]:
        rows = self._db.execute(
            "SELECT id, automation_id, name, at, outcome, detail FROM automation_runs "
            "WHERE station_id = ? ORDER BY at DESC, id DESC LIMIT ?",
            (station_id, limit),
        ).fetchall()
        return [AutomationRun(id_, station_id, aid, name, at, outcome, detail) for id_, aid, name, at, outcome, detail in rows]

    @staticmethod
    def _row(station_id: str, id_: int, name: str, enabled: int, body: str) -> Automation:
        b = json.loads(body)
        return Automation(id_, station_id, name, bool(enabled), b["trigger"], b["conditions"], tuple(b["actions"]), b.get("guarded", False))


# ---- the engine --------------------------------------------------------------
ApplyControl = Callable[[str, object], Awaitable[bool]]  # (control, value) -> confirmed; raises ApiError
PublishRun = Callable[[AutomationRun], None]


@dataclass
class _Firing:
    automation: Automation
    at: float
    skip: str | None = None  # why it is skipped without trying (paused, missed, ...)


@dataclass
class _Watch:
    """Per-Automation trigger state for the battery and idle triggers."""

    armed: bool | None = None  # battery: None until the first level is known
    idle_since: float | None = None  # idle: when the Port started idling


class AutomationEngine:
    """Runs one Station's Automations. Feed it every snapshot with ``observe`` and every Alert
    with ``on_alert``; call ``reload`` after the Automations change."""

    def __init__(
        self,
        station_id: str,
        clock: Clock,
        store: AutomationStore,
        apply_control: ApplyControl,
        publish: PublishRun,
        local_tz: tzinfo | None = None,
    ) -> None:
        self._station_id = station_id
        self._clock = clock
        self._store = store
        self._apply = apply_control
        self._publish = publish
        self._tz = local_tz
        self._automations: list[Automation] = []
        self._watch: dict[int, _Watch] = {}
        self._snapshot: StationSnapshot | None = None
        self._online = asyncio.Event()
        self._checked_until = clock.now()  # time triggers up to here have been handled
        self._queue: asyncio.Queue[_Firing] = asyncio.Queue()
        self._poke = asyncio.Event()
        self._tasks: list[asyncio.Task[None]] = []

    # ---- lifecycle ----------------------------------------------------
    async def start(self) -> None:
        now = self._clock.now()
        self._automations = self._store.list(self._station_id)
        alive_at = self._store.alive_at(self._station_id)
        if alive_at is not None:
            for a in self._enabled("time"):
                if (missed := self._next_time(a, alive_at)) is not None and missed <= now:
                    self._queue.put_nowait(_Firing(a, missed, skip="Missed: the dashboard wasn't running at that time."))
        self._checked_until = now
        self._store.set_alive_at(self._station_id, now)
        self._tasks = [
            asyncio.create_task(self._schedule(), name=f"automations:{self._station_id}"),
            asyncio.create_task(self._work(), name=f"automation-runs:{self._station_id}"),
        ]

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks = []

    def reload(self) -> None:
        """The Automations changed: pick up the new set (trigger state of unchanged ones stays)."""
        self._automations = self._store.list(self._station_id)
        ids = {a.id for a in self._automations}
        self._watch = {i: w for i, w in self._watch.items() if i in ids}
        if self._snapshot is not None:
            self.observe(self._snapshot)
        self._poke.set()

    # ---- inputs -------------------------------------------------------
    def observe(self, snapshot: StationSnapshot) -> None:
        self._snapshot = snapshot
        if snapshot.connection != "online":
            self._online.clear()
            for w in self._watch.values():
                w.idle_since = None
            self._poke.set()
            return
        self._online.set()
        now = self._clock.now()
        for a in self._enabled("battery"):
            self._check_battery(a, snapshot, now)
        for a in self._enabled("idle"):
            self._check_idle(a, snapshot, now)
        self._poke.set()

    def on_alert(self, alert: Alert) -> None:
        event = {"mains-lost": "lost", "mains-restored": "restored"}.get(alert.kind)
        if event is None:
            return
        for a in self._enabled("mains"):
            if a.trigger["event"] == event:
                self._fire(a, alert.at)

    # ---- triggers -----------------------------------------------------
    def _enabled(self, kind: str) -> list[Automation]:
        return [a for a in self._automations if a.enabled and a.trigger["type"] == kind]

    def _check_battery(self, a: Automation, snap: StationSnapshot, now: float) -> None:
        w = self._watch.setdefault(a.id, _Watch())
        level, below = a.trigger["pct"], a.trigger["direction"] == "below"
        crossed = snap.battery < level if below else snap.battery >= level
        rearm = snap.battery >= level + BATTERY_REARM_PTS if below else snap.battery <= level - BATTERY_REARM_PTS
        if w.armed is None:  # first level seen: starting past the level is not a crossing
            w.armed = not crossed
        elif w.armed and crossed:
            w.armed = False
            self._fire(a, now)
        elif not w.armed and rearm:
            w.armed = True

    def _check_idle(self, a: Automation, snap: StationSnapshot, now: float) -> None:
        w = self._watch.setdefault(a.id, _Watch())
        ports = [p for p in snap.ports if p.control == a.trigger["control"]]
        on = any(p.on for p in ports)
        watts = sum(p.watts for p in ports if p.on)
        if on and watts < a.trigger["watts"]:
            if w.idle_since is None:
                w.idle_since = now
        else:
            w.idle_since = None

    def _fire(self, a: Automation, at: float) -> None:
        self._queue.put_nowait(_Firing(a, at))

    async def _schedule(self) -> None:
        """Wake for the next time trigger, idle deadline or heartbeat, whichever comes first."""
        next_heartbeat = self._clock.now() + HEARTBEAT_S
        while True:
            now = self._clock.now()
            # time triggers due since we last looked, in list order per instant
            due: list[tuple[float, int, Automation]] = []
            for a in self._enabled("time"):
                t = self._next_time(a, self._checked_until)
                while t is not None and t <= now:
                    due.append((t, a.id, a))
                    t = self._next_time(a, t)
            for t, _, a in sorted(due, key=lambda d: (d[0], d[1])):
                self._fire(a, t)
            self._checked_until = now
            for a in self._enabled("idle"):
                w = self._watch.get(a.id)
                if w and w.idle_since is not None and now - w.idle_since >= a.trigger["minutes"] * 60:
                    w.idle_since = now  # it may fire again after another idle stretch
                    self._fire(a, now)
            if now >= next_heartbeat:
                self._store.set_alive_at(self._station_id, now)
                next_heartbeat = now + HEARTBEAT_S

            deadlines = [next_heartbeat]
            for a in self._enabled("time"):
                if (t := self._next_time(a, now)) is not None:
                    deadlines.append(t)
            for a in self._enabled("idle"):
                w = self._watch.get(a.id)
                if w and w.idle_since is not None:
                    deadlines.append(w.idle_since + a.trigger["minutes"] * 60)
            self._poke.clear()
            sleep = asyncio.ensure_future(self._clock.sleep(max(0.0, min(deadlines) - now)))
            poke = asyncio.ensure_future(self._poke.wait())
            try:
                await asyncio.wait({sleep, poke}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                sleep.cancel()
                poke.cancel()

    def _next_time(self, a: Automation, after: float) -> float | None:
        """The first moment strictly after ``after`` when a time trigger fires."""
        hh, mm = (int(x) for x in a.trigger["at"].split(":"))
        days = set(a.trigger.get("days") or range(7))
        start = datetime.fromtimestamp(after, self._tz)
        for d in range(8):
            day = start + timedelta(days=d)
            candidate = day.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if candidate.weekday() in days and candidate.timestamp() > after:
                return candidate.timestamp()
        return None

    # ---- running ------------------------------------------------------
    async def _work(self) -> None:
        while True:
            firing = await self._queue.get()
            try:
                await self._run(firing)
            except asyncio.CancelledError:
                raise
            except Exception:  # one broken run must not stop the others
                _LOGGER.exception("automation %s failed", firing.automation.name)

    async def _run(self, firing: _Firing) -> None:
        a = firing.automation
        if firing.skip:
            return self._record(a, firing.at, "skipped", firing.skip)
        if self._store.paused(self._station_id):
            return self._record(a, firing.at, "skipped", "Automations are paused.")
        unmet = self._unmet(a.conditions, firing.at)
        if unmet:
            return self._record(a, firing.at, "skipped", f"Conditions not met: {unmet}.")
        failures = [msg for action in a.actions if (msg := await self._act(action, firing.at))]
        if failures:
            return self._record(a, firing.at, "failed", " ".join(failures))
        self._record(a, firing.at, "done", "")

    async def _act(self, action: dict[str, Any], fired_at: float) -> str | None:
        """Change one Control; returns why it failed, or None."""
        for attempt in (1, 2):
            try:
                await self._apply(action["control"], action["value"])
                return None
            except ApiError as e:
                if e.code not in _RETRYABLE or attempt == 2 or not await self._wait_online(fired_at + RETRY_WITHIN_S):
                    return e.message
        return None

    async def _wait_online(self, deadline: float) -> bool:
        if self._online.is_set():
            return True
        remaining = deadline - self._clock.now()
        if remaining <= 0:
            return False
        online = asyncio.ensure_future(self._online.wait())
        timeout = asyncio.ensure_future(self._clock.sleep(remaining))
        try:
            await asyncio.wait({online, timeout}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            online.cancel()
            timeout.cancel()
        return self._online.is_set()

    def _unmet(self, c: dict[str, Any], at: float) -> str:
        """Which conditions don't hold (empty when all do)."""
        snap = self._snapshot
        local = datetime.fromtimestamp(at, self._tz)
        unmet: list[str] = []
        if (source := c.get("source")) is not None:
            on_battery = snap is not None and snap.connection == "online" and snap.on_battery
            on_mains = snap is not None and snap.connection == "online" and not snap.on_battery
            if (source == "battery" and not on_battery) or (source == "mains" and not on_mains):
                unmet.append(f"not on {source}")
        if c.get("batteryBelow") is not None and not (snap and snap.battery < c["batteryBelow"]):
            unmet.append(f"battery not below {c['batteryBelow']:g}%")
        if c.get("batteryAbove") is not None and not (snap and snap.battery > c["batteryAbove"]):
            unmet.append(f"battery not above {c['batteryAbove']:g}%")
        if (window := c.get("window")) is not None and not _in_window(local, window["from"], window["to"]):
            unmet.append(f"outside {window['from']}–{window['to']}")
        if c.get("days") and local.weekday() not in c["days"]:
            unmet.append("not on that day")
        return ", ".join(unmet)

    def _record(self, a: Automation, at: float, outcome: Outcome, detail: str) -> None:
        run = self._store.add_run(self._station_id, a, at, outcome, detail)
        _LOGGER.info("automation %r on station %s: %s %s", a.name, self._station_id, outcome, detail)
        self._publish(run)


def _in_window(local: datetime, start: str, end: str) -> bool:
    minute = local.hour * 60 + local.minute
    s = int(start[:2]) * 60 + int(start[3:])
    e = int(end[:2]) * 60 + int(end[3:])
    return s <= minute < e if s <= e else minute >= s or minute < e
