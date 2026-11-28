"""FastAPI app: the HTTP/WebSocket API and, in production, the built frontend.

``create_app`` is the composition root. Demo mode and the tests wire it with the Simulated
Station and the Clock of their choice; it is also the seam the API tests drive.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from datetime import tzinfo
from pathlib import Path
from typing import Any, TypeVar

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .alerts import Alert, AlertsEngine, AlertStore, Notifier
from .alerts import to_json as alert_json
from .clock import Clock
from .cloud_readings import CloudReadingsPoller
from .controls import ControlError
from .db import open_database
from .gateway import StationGateway, StationRef
from .history import HistoryRecorder, HistoryStore
from .history_api import history_routes
from .onboarding import Onboarding, OnboardingError
from .models import model_name
from .settings import SettingsStore, StationPreferences
from .settings_api import settings_routes
from .simulated import SITUATIONS, SimulatedStation
from .snapshot import StationSnapshot, to_json
from .supervisor import StationSupervisor


def create_app(
    *,
    gateway: StationGateway,
    clock: Clock,
    db_path: Path,
    frontend_dist: Path | None = None,
    demo: bool = False,
    local_tz: tzinfo | None = None,
    notifiers: Iterable[Notifier] = (),
) -> FastAPI:
    """The Stations to supervise come from the Station registry: on startup the app reconnects
    to every registered Station, and onboarding adds new ones while it runs.

    ``demo`` means the gateway is the Simulated Station; its situations can then be picked over
    the API. Every Alert goes to the in-app channel (``/ws`` and the feed) and to ``notifiers``.
    ``local_tz`` is where History's days begin (None: this computer's time zone)."""
    supervisors: dict[str, StationSupervisor] = {}
    alert_engines: dict[str, AlertsEngine] = {}
    recorders: dict[str, HistoryRecorder] = {}
    listeners: list[Callable[[dict[str, Any]], None]] = []  # one per WebSocket client

    def send_to_clients(message: dict[str, Any]) -> None:
        for listener in list(listeners):
            listener(message)

    def broadcast(snapshot: StationSnapshot) -> None:
        send_to_clients({"type": "snapshot", "station": to_json(snapshot)})

    channels = [_InAppNotifier(send_to_clients), *notifiers]

    async def supervise(station: StationRef) -> None:
        if (old := supervisors.pop(station.id, None)) is not None:
            await old.stop()
        if (old_recorder := recorders.pop(station.id, None)) is not None:
            await old_recorder.stop()
        if (old_engine := alert_engines.pop(station.id, None)) is not None:
            await old_engine.stop()
        store: SettingsStore = app.state.settings
        sup = StationSupervisor(
            station,
            gateway,
            clock,
            store,
            cloud=CloudReadingsPoller(gateway, clock, store.cloud_account),
            preferences=store.preferences(station.id),
        )
        engine = AlertsEngine(
            station.id, clock, app.state.alerts, channels, lambda: settings().preferences(station.id).low_battery_pct
        )
        sup.subscribe(broadcast)
        recorder = recorders[station.id] = HistoryRecorder(station.id, app.state.history, clock)
        sup.subscribe(recorder.observe)
        recorder.start()
        sup.subscribe(engine.observe)
        supervisors[station.id] = sup
        alert_engines[station.id] = engine
        await sup.start()
        broadcast(sup.snapshot)
        engine.observe(sup.snapshot)

    async def station_settings_changed(station: StationRef, prefs: StationPreferences) -> None:
        if (sup := supervisors.get(station.id)) is not None:
            sup.rename(station.name)
            sup.set_preferences(prefs)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db = open_database(db_path)
        app.state.settings = SettingsStore(db)
        app.state.history = HistoryStore(db, local_tz)
        app.state.alerts = AlertStore(db)
        app.state.onboarding = Onboarding(gateway, app.state.settings, supervise)
        for station in app.state.settings.stations():
            await supervise(station)
        try:
            yield
        finally:
            for sup in supervisors.values():
                await sup.stop()
            for recorder in recorders.values():
                await recorder.stop()
            for engine in alert_engines.values():
                await engine.stop()
            db.close()

    app = FastAPI(title="Oukitel Assistant", lifespan=lifespan)

    def settings() -> SettingsStore:
        return app.state.settings

    @app.get("/api/app")
    def app_state() -> dict[str, Any]:
        """Whether onboarding is done, and the registered Stations."""
        stations = settings().stations()
        return {
            "onboarded": bool(stations),
            "demo": demo,
            "stations": [_station_json(s) for s in stations],
        }

    async def onboarding_step(step: Awaitable[T]) -> T:
        try:
            return await step
        except OnboardingError as e:
            raise HTTPException(e.status, detail={"code": e.code, "message": e.message}) from None

    @app.post("/api/onboarding/cloud-login")
    async def cloud_login(body: CloudLogin) -> dict[str, Any]:
        """Log in to the Cloud Account and list its Stations (keys stay on the server)."""
        onboarding: Onboarding = app.state.onboarding
        stations = await onboarding_step(onboarding.cloud_login(body.region, body.email, body.password))
        return {"stations": [{"id": s.id, "name": s.name, "model": model_name(s.product_key)} for s in stations]}

    @app.post("/api/onboarding/station")
    async def add_station(body: AddStation) -> dict[str, Any]:
        """Find the Station on the LAN (or use ``host``), connect to it and register it."""
        onboarding: Onboarding = app.state.onboarding
        station = await onboarding_step(onboarding.add_station(body.stationId, body.name, body.host))
        return {"station": _station_json(station)}

    @app.put("/api/settings/cloud-account")
    async def update_cloud_account(body: CloudLogin) -> dict[str, Any]:
        """Check new Cloud Account credentials by logging in, then store and use them: the
        Stations retry with them at once and fetch their cloud-only Readings again. Refused with
        401 wrong-credentials, 422 unknown-region, 502 cloud-unavailable, or 409
        station-not-on-account (the account does not hold a registered Station)."""
        onboarding: Onboarding = app.state.onboarding
        await onboarding_step(
            onboarding.change_cloud_account(body.region, body.email, body.password, settings().stations())
        )
        for sup in supervisors.values():
            sup.credentials_changed()
        return {"cloudAccount": {"region": body.region, "email": body.email}}

    @app.get("/api/stations/{station_id}")
    def station_snapshot(station_id: str) -> dict[str, Any]:
        """The Station's current snapshot."""
        sup = supervisors.get(station_id)
        if sup is None:
            raise HTTPException(status_code=404, detail="Unknown Station")
        return to_json(sup.snapshot)

    @app.get("/api/stations/{station_id}/alerts")
    def station_alerts(station_id: str) -> dict[str, Any]:
        """The Station's recent Alerts, newest first."""
        if station_id not in supervisors:
            raise HTTPException(status_code=404, detail="Unknown Station")
        store: AlertStore = app.state.alerts
        return {"alerts": [alert_json(a) for a in store.recent(station_id)]}

    @app.post("/api/stations/{station_id}/controls")
    async def change_control(station_id: str, body: ControlChange) -> dict[str, Any]:
        """Change a Control. A Guarded Control needs ``confirmed: true`` (409 otherwise).

        200 means the Station took the change: ``confirmed`` says whether its Telemetry already
        shows it (false for settings it reports only to the cloud). Failures come back as
        ``{detail: {code, message}}``: 409 confirmation-required, 422 unknown-control or
        invalid-value, 503 station-offline or station-silent, 502 not-applied.
        """
        sup = supervisors.get(station_id)
        if sup is None:
            raise HTTPException(status_code=404, detail="Unknown Station")
        try:
            confirmed = await sup.apply_control(body.control, body.value, body.confirmed)
        except ControlError as e:
            raise HTTPException(e.status, detail={"code": e.code, "message": e.message}) from None
        return {"control": body.control, "value": body.value, "confirmed": confirmed}

    app.include_router(settings_routes(settings, station_settings_changed))
    app.include_router(history_routes(clock, lambda station_id: station_id in supervisors))

    if demo:
        if not isinstance(gateway, SimulatedStation):
            raise TypeError("demo mode runs against the Simulated Station")
        _add_demo_api(app, gateway)

    @app.websocket("/ws")
    async def live(ws: WebSocket) -> None:
        """Push ``{type: "snapshot", station}`` for every Station on connect and on every change,
        and ``{type: "alert", alert}`` whenever an Alert is raised or ends."""
        await ws.accept()
        outbox: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        listeners.append(outbox.put_nowait)
        for sup in supervisors.values():
            outbox.put_nowait({"type": "snapshot", "station": to_json(sup.snapshot)})

        async def send() -> None:
            while True:
                await ws.send_json(await outbox.get())

        async def until_disconnect() -> None:
            with contextlib.suppress(WebSocketDisconnect):
                while True:
                    await ws.receive_text()  # clients send nothing yet; this notices them leave

        tasks = [asyncio.create_task(send()), asyncio.create_task(until_disconnect())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            listeners.remove(outbox.put_nowait)

    if frontend_dist is not None and (frontend_dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")

    return app


T = TypeVar("T")


class _InAppNotifier:
    """The in-app channel: Alerts go to every WebSocket client (the feed is the AlertStore)."""

    def __init__(self, send: Callable[[dict[str, Any]], None]) -> None:
        self._send = send

    def alert_raised(self, alert: Alert) -> None:
        self._send({"type": "alert", "alert": alert_json(alert)})

    def alert_ended(self, alert: Alert) -> None:
        self._send({"type": "alert", "alert": alert_json(alert)})


class CloudLogin(BaseModel):
    region: str
    email: str = Field(min_length=1)
    password: str = Field(min_length=1)


class AddStation(BaseModel):
    stationId: str | None = None
    name: str | None = None
    host: str | None = None


class ControlChange(BaseModel):
    control: str
    value: Any
    confirmed: bool = False


def _station_json(station: StationRef) -> dict[str, Any]:
    return {"id": station.id, "name": station.name, "model": station.model, "host": station.host}


class SituationChoice(BaseModel):
    situation: str


def _add_demo_api(app: FastAPI, station: SimulatedStation) -> None:
    def demo_state() -> dict[str, Any]:
        return {"situation": station.situation, "situations": list(SITUATIONS)}

    @app.get("/api/demo")
    async def demo_situations() -> dict[str, Any]:
        """Demo mode: the Simulated Station's situations and the one picked last."""
        return demo_state()

    @app.put("/api/demo/situation")
    async def pick_situation(choice: SituationChoice) -> dict[str, Any]:
        if choice.situation not in SITUATIONS:
            raise HTTPException(status_code=422, detail=f"Unknown situation {choice.situation!r}")
        station.set_situation(choice.situation)
        return demo_state()
