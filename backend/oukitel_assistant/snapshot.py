"""Station snapshot: the view of one Station the UI needs, derived from its Readings (pure).

The supervisor folds incoming Readings into a ``StationState`` (the raw tag values plus link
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
from .models import Model, PortKind, PortSpec

Connection = Literal["online", "stale", "offline"]


@dataclass(frozen=True)
class StationState:
    """What the supervisor knows: the latest value of every tag and how fresh it is."""

    readings: Mapping[int, object] = field(default_factory=dict)
    connection: Connection = "offline"
    last_update: float = 0.0  # seconds since epoch of the last Telemetry; 0 = never


def fold(state: StationState, readings: Readings, now: float) -> StationState:
    """Apply a batch of Readings that arrived at ``now``. Struct tags are replaced whole."""
    return StationState(readings={**state.readings, **readings}, connection="online", last_update=now)


def went_offline(state: StationState) -> StationState:
    return replace(state, connection="offline")


@dataclass(frozen=True)
class Port:
    id: str
    label: str
    kind: PortKind
    watts: float
    volts: float | None
    on: bool
    switchable: bool


@dataclass(frozen=True)
class StationSnapshot:
    id: str
    name: str
    model: str
    connection: Connection
    last_update: float
    battery: float
    ac_input_w: float
    dc_input_w: float
    input_w: float
    output_w: float
    charge_w: float  # + into the battery, - out of it
    on_battery: bool
    ports: tuple[Port, ...]


def derive(station: StationRef, model: Model, state: StationState) -> StationSnapshot:
    r = state.readings
    battery = _number(r.get(tags.BATTERY)) or 0
    input_w = _number(r.get(tags.TOTAL_INPUT_POWER)) or 0
    output_w = _number(r.get(tags.TOTAL_OUTPUT_POWER)) or 0
    dc_input_w = _number(r.get(tags.DC_INPUT)) or 0
    # The AC input Reading is the charging share only; total input also carries what the grid
    # passes through to the loads, so the grid's part is the total minus solar/DC.
    ac_input_w = max(0, input_w - dc_input_w)
    charge_w = input_w - output_w
    if battery >= 100 and charge_w > 0:
        charge_w = 0  # a full battery takes nothing; the surplus is conversion slack
    return StationSnapshot(
        id=station.id,
        name=station.name,
        model=station.model or model.name,
        connection=state.connection,
        last_update=state.last_update,
        battery=battery,
        ac_input_w=ac_input_w,
        dc_input_w=dc_input_w,
        input_w=input_w,
        output_w=output_w,
        charge_w=charge_w,
        # There is no mains Reading: no input at all means the loads run from the battery.
        on_battery=state.last_update > 0 and input_w == 0,
        ports=tuple(_port(spec, r) for spec in model.ports),
    )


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
    )


def to_json(snapshot: StationSnapshot) -> dict[str, Any]:
    return {
        "id": snapshot.id,
        "name": snapshot.name,
        "model": snapshot.model,
        "connection": snapshot.connection,
        "lastUpdate": round(snapshot.last_update * 1000),
        "battery": snapshot.battery,
        "acInputW": snapshot.ac_input_w,
        "dcInputW": snapshot.dc_input_w,
        "inputW": snapshot.input_w,
        "outputW": snapshot.output_w,
        "chargeW": snapshot.charge_w,
        "onBattery": snapshot.on_battery,
        "ports": [_port_json(p) for p in snapshot.ports],
    }


def _port_json(port: Port) -> dict[str, Any]:
    out: dict[str, Any] = {"id": port.id, "label": port.label, "kind": port.kind, "watts": port.watts}
    if port.volts is not None:
        out["volts"] = port.volts
    out.update(on=port.on, switchable=port.switchable)
    return out


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value
