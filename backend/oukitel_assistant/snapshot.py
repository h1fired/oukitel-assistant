"""Station snapshot: the view of one Station the UI needs, derived from its Readings (pure).

The supervisor folds incoming Readings into a ``LatestReadings`` (the raw tag values plus link
freshness); ``derive`` turns that, the Model and the Station's preferences into the
``StationSnapshot``. The JSON form (``to_json``) is the contract with the frontend
(``frontend/src/station/types.ts``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from . import tags
from .gateway import Readings, StationRef
from .models import ControlSpec, Model, PortKind, PortSpec

# online: the link is up and Telemetry flows. stale: the link is up but the Station is silent.
# offline: there is no link; ``LatestReadings.reconnect`` says how getting it back is going.
Connection = Literal["online", "stale", "offline"]
Status = Literal["no-data", "low-battery", "on-battery", "full", "charging", "idle"]

DEFAULT_LOW_BATTERY_PCT = 20
# Cloud-only Readings older than this (three missed 5-minute polls) are hidden, not shown stale.
CLOUD_STALE_AFTER_S = 900.0


# connecting: an attempt to open the link is under way. waiting: the next attempt is due at
# ``retry_at``. needs-login: the Station rejects its key and the stored Cloud Account could not
# get a working one, so the owner has to sign in again (the link is still retried at ``retry_at``).
ReconnectPhase = Literal["connecting", "waiting", "needs-login"]


@dataclass(frozen=True)
class Reconnect:
    """How getting the link back is going, while the Station is offline."""

    phase: ReconnectPhase
    retry_at: float | None = None  # seconds since epoch of the next attempt


@dataclass(frozen=True)
class LatestReadings:
    """What the supervisor knows: the latest value of every tag and how fresh it is."""

    readings: Mapping[int, object] = field(default_factory=dict)
    connection: Connection = "offline"
    last_update: float = 0.0  # seconds since epoch of the last Telemetry; 0 = never
    reconnect: Reconnect | None = None  # only while offline
    # Readings the Station reports only to the vendor cloud, and when they were last fetched.
    cloud_readings: Mapping[int, object] = field(default_factory=dict)
    cloud_update: float = 0.0  # 0 = never


def fold(latest: LatestReadings, readings: Readings, now: float) -> LatestReadings:
    """Apply a batch of Readings that arrived at ``now``. Struct tags are replaced whole."""
    return replace(
        latest, readings={**latest.readings, **readings}, connection="online", last_update=now, reconnect=None
    )


def fold_cloud(latest: LatestReadings, readings: Readings, now: float) -> LatestReadings:
    """Apply cloud-only Readings fetched at ``now``."""
    return replace(latest, cloud_readings={**latest.cloud_readings, **readings}, cloud_update=now)


def cloud_failed(latest: LatestReadings, now: float) -> LatestReadings:
    """A cloud fetch failed at ``now``: keep the last values unless they are too old to show."""
    if latest.cloud_readings and now - latest.cloud_update >= CLOUD_STALE_AFTER_S:
        return replace(latest, cloud_readings={})
    return latest


def went_offline(latest: LatestReadings) -> LatestReadings:
    return replace(latest, connection="offline")


def reconnecting(latest: LatestReadings, reconnect: Reconnect) -> LatestReadings:
    return replace(latest, connection="offline", reconnect=reconnect)


def link_up(latest: LatestReadings, now: float, stale_after_s: float) -> LatestReadings:
    """The link is (back) up. Until Telemetry arrives on it, the last Readings count as current
    only if they are younger than ``stale_after_s``; older ones (or none) make the Station stale."""
    fresh = latest.last_update > 0 and now - latest.last_update < stale_after_s
    return replace(latest, connection="online" if fresh else "stale", reconnect=None)


def went_stale(latest: LatestReadings) -> LatestReadings:
    return replace(latest, connection="stale")


@dataclass(frozen=True)
class Port:
    id: str
    label: str
    kind: PortKind
    watts: float
    volts: float | None
    on: bool
    switchable: bool
    control: str | None = None  # the Control that switches it


@dataclass(frozen=True)
class Control:
    """A Control as the UI shows it: its current value (None: not known yet) and what it takes."""

    spec: ControlSpec
    value: object


@dataclass(frozen=True)
class StationSnapshot:
    id: str
    name: str
    model: str
    connection: Connection
    reconnect: Reconnect | None
    last_update: float
    battery: float
    ac_input_w: float
    dc_input_w: float
    input_w: float
    output_w: float
    charge_w: float  # + into the battery, - out of it
    on_battery: bool
    runtime_min: float | None  # time left on battery
    full_in_min: float | None  # time to full
    runtime_is_estimate: bool  # the time shown is the dashboard's estimate, not the Station's
    status: Status
    temp_c: float | None  # cloud-only on p11uve
    output_voltage: float | None  # AC output-voltage setting, V; cloud-only on p11uve
    ports: tuple[Port, ...]
    controls: tuple[Control, ...] = ()


def derive(
    station: StationRef,
    model: Model,
    latest: LatestReadings,
    *,
    capacity_wh: float | None = None,
    low_battery_pct: float = DEFAULT_LOW_BATTERY_PCT,
) -> StationSnapshot:
    """The snapshot of ``station``. ``capacity_wh`` defaults to the Model's battery capacity."""
    r = {**latest.readings, **latest.cloud_readings}
    battery = _number(r.get(tags.BATTERY)) or 0
    input_w = _number(r.get(tags.TOTAL_INPUT_POWER)) or 0
    output_w = _number(r.get(tags.TOTAL_OUTPUT_POWER)) or 0
    dc_input_w = _number(r.get(tags.DC_INPUT)) or 0
    # The AC input Reading is the charging share only; total input also carries what the grid
    # passes through to the Ports, so the grid's part is the total minus solar/DC.
    ac_input_w = max(0, input_w - dc_input_w)
    charge_w = input_w - output_w
    if battery >= 100 and charge_w > 0:
        charge_w = 0  # a full battery takes nothing; the surplus is conversion slack
    runtime_min, full_in_min, estimated = _times(
        battery, charge_w, _reported_remaining(model, r), capacity_wh or model.default_capacity_wh
    )
    on_battery = latest.last_update > 0 and input_w == 0
    return StationSnapshot(
        id=station.id,
        name=station.name,
        model=station.model or model.name,
        connection=latest.connection,
        reconnect=latest.reconnect,
        last_update=latest.last_update,
        battery=battery,
        ac_input_w=ac_input_w,
        dc_input_w=dc_input_w,
        input_w=input_w,
        output_w=output_w,
        charge_w=charge_w,
        # There is no mains Reading: no input at all means the Ports run from the battery.
        on_battery=on_battery,
        runtime_min=runtime_min,
        full_in_min=full_in_min,
        runtime_is_estimate=estimated,
        status=_status(latest.connection, on_battery, battery, charge_w, low_battery_pct),
        temp_c=_number(r.get(tags.TEMPERATURE)) if model.has_reading(tags.TEMPERATURE) else None,
        output_voltage=_number(r.get(tags.OUTPUT_VOLTAGE)) if model.has_reading(tags.OUTPUT_VOLTAGE) else None,
        ports=tuple(_port(spec, r) for spec in model.ports),
        controls=tuple(Control(c, c.value(r.get(c.tag))) for c in model.controls),
    )


def _reported_remaining(model: Model, r: Mapping[int, object]) -> float | None:
    """The Station's own remaining time, when it is present and plausible."""
    if not model.has_reading(tags.REMAINING_TIME):
        return None
    value = _number(r.get(tags.REMAINING_TIME))
    if value is None or value <= 0 or value == model.remaining_time_sentinel:
        return None
    return value


def _times(
    battery: float, charge_w: float, reported_min: float | None, capacity_wh: float
) -> tuple[float | None, float | None, bool]:
    """(time left on battery, time to full, whether it is our estimate). One of the two at most.

    Time left: the Station-reported remaining time when there is one, otherwise estimated as
    capacity x battery % / net discharge. Time to full is always estimated, as capacity x
    missing % / net charge: what the reported remaining time means while charging is unknown.
    """
    if charge_w < 0:
        if reported_min is not None:
            return reported_min, None, False
        return round(capacity_wh * battery / 100 / -charge_w * 60), None, True
    if charge_w > 0 and battery < 100:
        return None, round(capacity_wh * (100 - battery) / 100 / charge_w * 60), True
    return None, None, False


def _status(connection: Connection, on_battery: bool, battery: float, charge_w: float, low_pct: float) -> Status:
    """In priority order: no data, low battery, on battery, full, charging, idle."""
    if connection != "online":
        return "no-data"
    if on_battery:
        return "low-battery" if battery < low_pct else "on-battery"
    if battery >= 100:
        return "full"
    if charge_w > 0:
        return "charging"
    return "idle"


def _port(spec: PortSpec, r: Mapping[int, object]) -> Port:
    struct = r.get(spec.tag)
    values = struct if isinstance(struct, dict) else {}
    on = r.get(spec.switch_tag) is not False if spec.switch_tag is not None else True
    watts = (_number(values.get(spec.power_subtag)) or 0) if on else 0
    volts = _number(values.get(spec.volts_subtag)) if spec.volts_subtag is not None and on else None
    return Port(
        id=spec.id,
        label=spec.label,
        kind=spec.kind,
        watts=watts,
        volts=volts or None,  # 0 V means nothing is measured
        on=on,
        switchable=spec.switchable,
        control=spec.switch_control,
    )


def to_json(snapshot: StationSnapshot) -> dict[str, Any]:
    return {
        "id": snapshot.id,
        "name": snapshot.name,
        "model": snapshot.model,
        "connection": snapshot.connection,
        "reconnect": _reconnect_json(snapshot.reconnect),
        "lastUpdate": round(snapshot.last_update * 1000),
        "battery": snapshot.battery,
        "acInputW": snapshot.ac_input_w,
        "dcInputW": snapshot.dc_input_w,
        "inputW": snapshot.input_w,
        "outputW": snapshot.output_w,
        "chargeW": snapshot.charge_w,
        "onBattery": snapshot.on_battery,
        "runtimeMin": snapshot.runtime_min,
        "fullInMin": snapshot.full_in_min,
        "runtimeIsEstimate": snapshot.runtime_is_estimate,
        "status": snapshot.status,
        "tempC": snapshot.temp_c,
        "outputVoltage": snapshot.output_voltage,
        "ports": [_port_json(p) for p in snapshot.ports],
        "controls": {c.spec.id: _control_json(c) for c in snapshot.controls},
    }


def _reconnect_json(reconnect: Reconnect | None) -> dict[str, Any] | None:
    if reconnect is None:
        return None
    retry_at = None if reconnect.retry_at is None else round(reconnect.retry_at * 1000)
    return {"phase": reconnect.phase, "retryAt": retry_at}


def _port_json(port: Port) -> dict[str, Any]:
    out: dict[str, Any] = {"id": port.id, "label": port.label, "kind": port.kind, "watts": port.watts}
    if port.volts is not None:
        out["volts"] = port.volts
    out.update(on=port.on, switchable=port.switchable)
    if port.control is not None:
        out["control"] = port.control
    return out


def _guarded_json(spec: ControlSpec) -> bool | list[object]:
    """Which changes need confirmation, from the Guarded Control rule: every change (True),
    none (False), or only changing to one of the listed values."""
    values = spec.values()
    guarded = [v for v in values if (raw := spec.raw(v)) is not None and spec.needs_confirmation(raw)]
    if len(guarded) == len(values):
        return True
    return guarded or False


def _control_json(control: Control) -> dict[str, Any]:
    spec = control.spec
    out: dict[str, Any] = {"value": control.value}
    if spec.kind == "choice":
        out["options"] = [value for value, _ in spec.choices]
    if spec.kind == "range":
        out.update(min=spec.min, max=spec.max, step=spec.step)
    out["guarded"] = _guarded_json(spec)
    return out


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value
