"""HTTP API for History and Energy (see ``history.py``)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from .clock import Clock
from .history import HistoryStore


def history_routes(clock: Clock, is_station: Callable[[str], bool]) -> APIRouter:
    """``is_station(id)`` tells whether the Station is registered. Handlers are async so the
    History store is only used from the event loop, like the recorders writing to it."""
    router = APIRouter()

    def store(request: Request, station_id: str) -> HistoryStore:
        if not is_station(station_id):
            raise HTTPException(status_code=404, detail="Unknown Station")
        return request.app.state.history

    @router.get("/api/stations/{station_id}/energy")
    async def energy(request: Request, station_id: str, days: int = Query(7, ge=1, le=366)) -> dict[str, Any]:
        """Daily Energy (kWh) for the last ``days`` local days, oldest first, ending today."""
        totals = store(request, station_id).energy(station_id, days, clock.now())
        return {
            "days": [
                {
                    "day": d.day.isoformat(),
                    "inKWh": _kwh(d.in_kwh),
                    "outKWh": _kwh(d.out_kwh),
                    "ports": {p: _kwh(v) for p, v in d.ports_kwh.items()},
                }
                for d in totals
            ]
        }

    return router


def _kwh(value: float | None) -> float | None:
    return None if value is None else round(value, 4)
