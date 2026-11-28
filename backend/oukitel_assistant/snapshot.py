"""Station snapshot: the current view of one Station, folded from its Readings (pure).

The JSON form (``to_json``) is the contract with the frontend (``frontend/src/station/types.ts``).
Derivations (Ports, on-battery, runtime, status, ...) and the Model catalog join here later.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Literal

from . import tags
from .gateway import Readings, StationRef

Connection = Literal["online", "stale", "offline"]


@dataclass(frozen=True)
class StationSnapshot:
    id: str
    name: str
    model: str
    connection: Connection = "offline"
    last_update: float = 0.0  # seconds since epoch of the last Telemetry; 0 = never
    battery: float = 0
    input_w: float = 0
    output_w: float = 0

    @classmethod
    def initial(cls, station: StationRef) -> StationSnapshot:
        return cls(id=station.id, name=station.name, model=station.model)


def fold(snapshot: StationSnapshot, readings: Readings, now: float) -> StationSnapshot:
    """Apply a batch of Readings that arrived at ``now``."""
    changes: dict[str, Any] = {"connection": "online", "last_update": now}
    if (v := _number(readings.get(tags.BATTERY))) is not None:
        changes["battery"] = v
    if (v := _number(readings.get(tags.TOTAL_INPUT_POWER))) is not None:
        changes["input_w"] = v
    if (v := _number(readings.get(tags.TOTAL_OUTPUT_POWER))) is not None:
        changes["output_w"] = v
    return replace(snapshot, **changes)


def went_offline(snapshot: StationSnapshot) -> StationSnapshot:
    return replace(snapshot, connection="offline")


def to_json(snapshot: StationSnapshot) -> dict[str, Any]:
    return {
        "id": snapshot.id,
        "name": snapshot.name,
        "model": snapshot.model,
        "connection": snapshot.connection,
        "lastUpdate": round(snapshot.last_update * 1000),
        "battery": snapshot.battery,
        "inputW": snapshot.input_w,
        "outputW": snapshot.output_w,
    }


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value
