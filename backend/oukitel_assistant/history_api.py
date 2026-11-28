"""HTTP API for History and Energy (see ``history.py``)."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from .clock import Clock
from .history import DAY_S, HistoryStore


def history_routes(clock: Clock, is_station: Callable[[str], bool]) -> APIRouter:
    """``is_station(id)`` tells whether the Station is registered. Handlers are async so the
    History store is only used from the event loop, like the recorders writing to it."""
    router = APIRouter()

    def store(request: Request, station_id: str) -> HistoryStore:
        if not is_station(station_id):
            raise HTTPException(status_code=404, detail="Unknown Station")
        return request.app.state.history

    @router.get("/api/stations/{station_id}/history")
    async def history(
        request: Request, station_id: str, range_: str = Query("24h", alias="range"), end: float | None = None
    ) -> dict[str, Any]:
        """Input, Output (W) and battery (%) over ``range`` (e.g. "24h", "7d") up to ``end``
        (seconds since epoch, default now), as aligned series. Times are seconds since epoch;
        a None entry marks a gap where the Station was not online."""
        span = _parse_range(range_)
        until = clock.now() if end is None else end
        s = store(request, station_id).series(station_id, until - span, until, clock.now())
        return {
            "step": s.step,
            "from": s.start,
            "to": s.end,
            "t": s.t,
            "input": s.input_w,
            "output": s.output_w,
            "battery": s.battery,
        }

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


_RANGE = re.compile(r"^([1-9][0-9]*)([hd])$")
MAX_RANGE_S = 366 * DAY_S


def _parse_range(value: str) -> int:
    m = _RANGE.match(value)
    seconds = int(m[1]) * (3600 if m[2] == "h" else DAY_S) if m else 0
    if not m or seconds > MAX_RANGE_S:
        raise HTTPException(status_code=422, detail=f"range must look like 24h or 7d, at most 366d: {value!r}")
    return seconds


def _kwh(value: float | None) -> float | None:
    return None if value is None else round(value, 4)
