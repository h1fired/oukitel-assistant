"""Settings API: ``GET|PUT /api/settings`` — the owner's settings for each registered Station.

Per Station: its name (in the Station registry), and its preferences — battery capacity (the
Model's default unless the owner set one), low-battery Alert threshold, and whether to fetch the
cloud-only Readings. A change is validated as a whole, saved, and handed to the Station's
supervisor, so it shows in the very next snapshot. The Cloud Account has its own endpoint
(``PUT /api/settings/cloud-account``, in ``app.py``); here it is only shown, without the password.
"""

from __future__ import annotations

import math
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .gateway import StationRef
from .models import model_for
from .settings import SettingsStore, StationPreferences

NAME_MAX_LEN = 40
CAPACITY_WH_RANGE = (50, 20_000)
LOW_BATTERY_PCT_RANGE = (5, 50)


class StationSettingsChange(BaseModel):
    """The settings to change for one Station; the ones left out stay as they are.
    ``capacityWh: null`` goes back to the Model's capacity."""

    id: str
    name: str | None = None
    capacityWh: float | None = None
    lowBatteryPct: float | None = None
    cloudReadings: bool | None = None


class SettingsChange(BaseModel):
    stations: list[StationSettingsChange] = []


# Hands a saved change to the running Station: (Station, its new preferences).
ApplyStationSettings = Callable[[StationRef, StationPreferences], Awaitable[None]]


def settings_routes(store: Callable[[], SettingsStore], apply: ApplyStationSettings) -> APIRouter:
    router = APIRouter()

    def settings_json() -> dict[str, Any]:
        account = store().cloud_account()
        return {
            "cloudAccount": account and {"region": account.region, "email": account.email},
            "stations": [_station_json(s, store().preferences(s.id)) for s in store().stations()],
        }

    @router.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        """The Cloud Account (never its password) and every Station's settings."""
        return settings_json()

    @router.put("/api/settings")
    async def put_settings(change: SettingsChange) -> dict[str, Any]:
        """Change Station settings. All or nothing: an invalid value fails the whole change with
        422 ``{detail: {code: "invalid-setting", field, message}}``; an unknown Station is 404."""
        stations = {s.id: s for s in store().stations()}
        updates: list[tuple[StationRef, StationPreferences]] = []
        for item in change.stations:
            station = stations.get(item.id)
            if station is None:
                raise HTTPException(404, detail={"code": "unknown-station", "message": "Unknown Station"})
            updates.append(_changed(station, store().preferences(station.id), item))
        for station, prefs in updates:
            store().rename_station(station.id, station.name)
            store().save_preferences(station.id, prefs)
            await apply(station, prefs)
        return settings_json()

    return router


def _changed(
    station: StationRef, prefs: StationPreferences, item: StationSettingsChange
) -> tuple[StationRef, StationPreferences]:
    """The Station and preferences with ``item`` applied, or HTTPException 422."""
    sent = item.model_fields_set
    if item.name is not None:
        name = item.name.strip()
        if not name:
            raise _invalid("name", "Give the Station a name.")
        if len(name) > NAME_MAX_LEN:
            raise _invalid("name", f"Keep the name to {NAME_MAX_LEN} characters or fewer.")
        station = replace(station, name=name)
    elif "name" in sent:
        raise _invalid("name", "Give the Station a name.")
    if "capacityWh" in sent:
        if item.capacityWh is not None and not _within(item.capacityWh, CAPACITY_WH_RANGE):
            low, high = CAPACITY_WH_RANGE
            raise _invalid("capacityWh", f"Battery capacity must be between {low} and {high} Wh.")
        prefs = replace(prefs, capacity_wh=item.capacityWh)
    if item.lowBatteryPct is not None:
        if not _within(item.lowBatteryPct, LOW_BATTERY_PCT_RANGE):
            low, high = LOW_BATTERY_PCT_RANGE
            raise _invalid("lowBatteryPct", f"The low-battery threshold must be between {low} and {high} %.")
        prefs = replace(prefs, low_battery_pct=item.lowBatteryPct)
    elif "lowBatteryPct" in sent:
        raise _invalid("lowBatteryPct", "Set a low-battery threshold.")
    if item.cloudReadings is not None:
        prefs = replace(prefs, cloud_readings=item.cloudReadings)
    elif "cloudReadings" in sent:
        raise _invalid("cloudReadings", "Say whether to fetch Readings from the cloud.")
    return station, prefs


def _within(value: float, bounds: tuple[float, float]) -> bool:
    return math.isfinite(value) and bounds[0] <= value <= bounds[1]


def _invalid(field: str, message: str) -> HTTPException:
    return HTTPException(422, detail={"code": "invalid-setting", "field": field, "message": message})


def _station_json(station: StationRef, prefs: StationPreferences) -> dict[str, Any]:
    model_capacity = model_for(station.product_key).default_capacity_wh
    return {
        "id": station.id,
        "name": station.name,
        "model": station.model,
        "capacityWh": prefs.capacity_wh or model_capacity,
        "modelCapacityWh": model_capacity,
        "lowBatteryPct": prefs.low_battery_pct,
        "cloudReadings": prefs.cloud_readings,
    }
