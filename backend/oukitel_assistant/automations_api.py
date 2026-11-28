"""Automations API: a Station's Automations, their pause switch and their recent runs.

Saving an enabled Automation that can cut power (it turns a Port off) needs ``confirmed: true``,
like any Guarded Control (409 confirmation-required otherwise); after that it runs unattended.
A saved change is picked up by the Station's Automation engine at once.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Body, Response

from .automations import Automation, AutomationEngine, AutomationStore, guard_message, run_json, to_json, validate
from .errors import ApiError
from .models import ControlSpec


@dataclass(frozen=True)
class StationAutomations:
    """What the routes need of a running Station."""

    engine: AutomationEngine
    controls: Callable[[], tuple[ControlSpec, ...]]  # the Model's Controls


def automation_routes(store: Callable[[], AutomationStore], station: Callable[[str], StationAutomations]) -> APIRouter:
    """``station(id)`` raises ApiError 404 unknown-station for a Station that isn't registered."""
    router = APIRouter()
    base = "/api/stations/{station_id}"

    @router.get(base + "/automations")
    def list_automations(station_id: str) -> dict[str, Any]:
        station(station_id)
        return {
            "paused": store().paused(station_id),
            "automations": [to_json(a) for a in store().list(station_id)],
        }

    @router.post(base + "/automations", status_code=201)
    def create_automation(station_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        running = station(station_id)
        saved = store().save(_checked(station_id, 0, body, running))
        running.engine.reload()
        return {"automation": to_json(saved)}

    @router.put(base + "/automations/{automation_id}")
    def update_automation(station_id: str, automation_id: int, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        running = station(station_id)
        if store().get(station_id, automation_id) is None:
            raise _unknown()
        saved = store().save(_checked(station_id, automation_id, body, running))
        running.engine.reload()
        return {"automation": to_json(saved)}

    @router.delete(base + "/automations/{automation_id}", status_code=204)
    def delete_automation(station_id: str, automation_id: int) -> Response:
        running = station(station_id)
        if not store().delete(station_id, automation_id):
            raise _unknown()
        running.engine.reload()
        return Response(status_code=204)

    @router.put(base + "/automations-paused")
    def pause(station_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        station(station_id)
        paused = body.get("paused")
        if not isinstance(paused, bool):
            raise ApiError(422, "invalid-automation", "paused must be true or false.", field="paused")
        store().set_paused(station_id, paused)
        return {"paused": paused}

    @router.get(base + "/automation-runs")
    def recent_runs(station_id: str) -> dict[str, Any]:
        station(station_id)
        return {"runs": [run_json(r) for r in store().recent_runs(station_id)]}

    return router


def _checked(station_id: str, automation_id: int, body: dict[str, Any], running: StationAutomations) -> Automation:
    controls = running.controls()
    trigger, conditions, actions, guarded = validate(body, controls)
    enabled = bool(body.get("enabled", True))
    if enabled and guarded and body.get("confirmed") is not True:
        raise ApiError(409, "confirmation-required", guard_message(actions, controls))
    return Automation(automation_id, station_id, body["name"].strip(), enabled, trigger, conditions, actions, guarded)


def _unknown() -> ApiError:
    return ApiError(404, "unknown-automation", "Unknown Automation")
