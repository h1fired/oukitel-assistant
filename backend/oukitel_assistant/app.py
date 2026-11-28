"""FastAPI app: the HTTP/WebSocket API and, in production, the built frontend.

``create_app`` is the composition root. Demo mode and the tests wire it with the Simulated
Station and the Clock of their choice; it is also the seam the API tests drive.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Callable, Iterable
from datetime import tzinfo
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .alerts import Alert, AlertsEngine, AlertStore, Notifier
from .alerts import to_json as alert_json
from .automations import AutomationEngine, AutomationRun, AutomationStore, run_json
from .automations_api import StationAutomations, automation_routes
from .clock import Clock
from .cloud_readings import CloudReadingsPoller
from .db import open_database
from .errors import ApiError, unknown_station
from .gateway import REGIONS, CloudAccount, StationGateway, StationRef, is_region
from .history import HistoryRecorder, HistoryStore
from .history_api import history_routes
from .onboarding import Onboarding
from .models import model_name
from .settings import SettingsStore, StationPreferences
from .settings_api import settings_routes
from .simulated import SITUATIONS, SimulatedStation
from .snapshot import StationSnapshot, to_json
from .supervisor import StationSupervisor

_LOGGER = logging.getLogger(__name__)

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
    supervised: dict[str, _SupervisedStation] = {}
    listeners: list[Callable[[dict[str, Any]], None]] = []  # one per WebSocket client

    def send_to_clients(message: dict[str, Any]) -> None:
        for listener in list(listeners):
            listener(message)

    def broadcast(snapshot: StationSnapshot) -> None:
        send_to_clients({"type": "snapshot", "station": to_json(snapshot)})

    # Alerts go to the in-app channel, the outside channels, and the Automation engines (mains
    # lost/restored are Automation triggers). Automation runs go to the first two.
    channels = [_InAppNotifier(send_to_clients), *notifiers]
    alert_channels = [*channels, _AutomationTriggers(supervised)]

    def publish_run(run: AutomationRun) -> None:
        for channel in channels:
            if (ran := getattr(channel, "automation_ran", None)) is not None:
                try:
                    ran(run)
                except Exception:  # one broken channel must not stop the others
                    _LOGGER.exception("notifier failed to deliver automation run")

    async def supervise(station: StationRef) -> None:
        if (old := supervised.pop(station.id, None)) is not None:
            await old.stop()
        store: SettingsStore = app.state.settings
        sup = StationSupervisor(
            station,
            gateway,
            clock,
            store,
            cloud=CloudReadingsPoller(gateway, clock, store.cloud_account),
            preferences=store.preferences(station.id),
        )
        alerts = AlertsEngine(
            station.id, clock, app.state.alerts, alert_channels, lambda: settings().preferences(station.id).low_battery_pct
        )
        recorder = HistoryRecorder(station.id, app.state.history, clock)
        automations = AutomationEngine(
            station.id,
            clock,
            app.state.automations,
            lambda control, value: sup.apply_control(control, value, True),  # confirmed when saved
            publish_run,
            local_tz,
        )
        supervised[station.id] = running = _SupervisedStation(sup, recorder, alerts, automations)
        await running.start(broadcast)

    def station_automations(station_id: str) -> StationAutomations:
        sup = supervisor(station_id)
        return StationAutomations(
            supervised[station_id].automations, lambda: tuple(c.spec for c in sup.snapshot.controls)
        )

    def supervisor(station_id: str) -> StationSupervisor:
        """The running supervisor of a registered Station; ApiError 404 otherwise."""
        if (running := supervised.get(station_id)) is None:
            raise unknown_station()
        return running.supervisor

    async def station_settings_changed(station: StationRef, prefs: StationPreferences) -> None:
        if (running := supervised.get(station.id)) is not None:
            running.supervisor.rename(station.name)
            running.supervisor.set_preferences(prefs)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db = open_database(db_path)
        app.state.settings = SettingsStore(db)
        app.state.history = HistoryStore(db, local_tz)
        app.state.alerts = AlertStore(db)
        app.state.automations = AutomationStore(db)
        app.state.onboarding = Onboarding(gateway, app.state.settings, supervise)
        for station in app.state.settings.stations():
            await supervise(station)
        try:
            yield
        finally:
            for running in supervised.values():
                await running.stop()
            db.close()

    app = FastAPI(title="Oukitel Assistant", lifespan=lifespan)

    @app.exception_handler(ApiError)
    async def refused(request: Request, e: ApiError) -> JSONResponse:
        """Every refusal has one shape: ``{detail: {code, message, ...}}`` with its status."""
        return JSONResponse(status_code=e.status, content={"detail": e.detail})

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

    @app.post("/api/onboarding/cloud-login")
    async def cloud_login(body: CloudLogin) -> dict[str, Any]:
        """Log in to the Cloud Account and list its Stations (keys stay on the server)."""
        onboarding: Onboarding = app.state.onboarding
        stations = await onboarding.cloud_login(body.account())
        return {"stations": [{"id": s.id, "name": s.name, "model": model_name(s.product_key)} for s in stations]}

    @app.post("/api/onboarding/station")
    async def add_station(body: AddStation) -> dict[str, Any]:
        """Find the Station on the LAN (or use ``host``), connect to it and register it."""
        onboarding: Onboarding = app.state.onboarding
        station = await onboarding.add_station(body.stationId, body.name, body.host)
        return {"station": _station_json(station)}

    @app.put("/api/settings/cloud-account")
    async def update_cloud_account(body: CloudLogin) -> dict[str, Any]:
        """Check new Cloud Account credentials by logging in, then store and use them: the
        Stations retry with them at once and fetch their cloud-only Readings again. Refused with
        401 wrong-credentials, 422 unknown-region, 502 cloud-unavailable, or 409
        station-not-on-account (the account does not hold a registered Station)."""
        onboarding: Onboarding = app.state.onboarding
        account = body.account()
        await onboarding.change_cloud_account(account, settings().stations())
        for running in supervised.values():
            running.supervisor.credentials_changed()
        return {"cloudAccount": {"region": account.region, "email": account.email}}

    @app.get("/api/stations/{station_id}")
    def station_snapshot(station_id: str) -> dict[str, Any]:
        """The Station's current snapshot."""
        return to_json(supervisor(station_id).snapshot)

    @app.get("/api/stations/{station_id}/alerts")
    def station_alerts(station_id: str) -> dict[str, Any]:
        """The Station's recent Alerts, newest first."""
        supervisor(station_id)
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
        confirmed = await supervisor(station_id).apply_control(body.control, body.value, body.confirmed)
        return {"control": body.control, "value": body.value, "confirmed": confirmed}

    app.include_router(settings_routes(settings, station_settings_changed))
    app.include_router(history_routes(clock, lambda station_id: station_id in supervised))
    app.include_router(automation_routes(lambda: app.state.automations, station_automations))

    if demo:
        if not isinstance(gateway, SimulatedStation):
            raise TypeError("demo mode runs against the Simulated Station")
        _add_demo_api(app, gateway)

    @app.websocket("/ws")
    async def live(ws: WebSocket) -> None:
        """Push ``{type: "snapshot", station}`` for every Station on connect and on every change,
        ``{type: "alert", alert}`` whenever an Alert is raised or ends, and
        ``{type: "automation-run", run}`` for every Automation run."""
        await ws.accept()
        outbox: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        listeners.append(outbox.put_nowait)
        for running in supervised.values():
            outbox.put_nowait({"type": "snapshot", "station": to_json(running.supervisor.snapshot)})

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


class _SupervisedStation:
    """Everything that runs for one registered Station: its supervisor and the History recorder,
    Alerts engine and Automation engine fed by its snapshots. They start and stop together."""

    def __init__(
        self,
        supervisor: StationSupervisor,
        recorder: HistoryRecorder,
        alerts: AlertsEngine,
        automations: AutomationEngine,
    ) -> None:
        self.supervisor = supervisor
        self.recorder = recorder
        self.alerts = alerts
        self.automations = automations

    async def start(self, broadcast: Callable[[StationSnapshot], None]) -> None:
        """Wire the snapshot listeners (``broadcast`` first), start everything, and publish the
        first snapshot."""
        sup = self.supervisor
        sup.subscribe(broadcast)
        sup.subscribe(self.recorder.observe)
        self.recorder.start()
        sup.subscribe(self.alerts.observe)
        sup.subscribe(self.automations.observe)
        await sup.start()
        await self.automations.start()
        broadcast(sup.snapshot)
        self.alerts.observe(sup.snapshot)
        self.automations.observe(sup.snapshot)

    async def stop(self) -> None:
        await self.automations.stop()
        await self.supervisor.stop()
        await self.recorder.stop()
        await self.alerts.stop()


class _InAppNotifier:
    """The in-app channel: Alerts go to every WebSocket client (the feed is the AlertStore).
    A raised and an ended Alert are the same message; ``alert.active`` tells them apart."""

    def __init__(self, send: Callable[[dict[str, Any]], None]) -> None:
        self._send = send

    def alert_raised(self, alert: Alert) -> None:
        self._send({"type": "alert", "alert": alert_json(alert)})

    alert_ended = alert_raised

    def automation_ran(self, run: AutomationRun) -> None:
        self._send({"type": "automation-run", "run": run_json(run)})


class _AutomationTriggers:
    """Hands each Station's Alerts to its Automation engine (mains lost/restored triggers)."""

    def __init__(self, supervised: dict[str, _SupervisedStation]) -> None:
        self._supervised = supervised

    def alert_raised(self, alert: Alert) -> None:
        if (running := self._supervised.get(alert.station_id)) is not None:
            running.automations.on_alert(alert)

    def alert_ended(self, alert: Alert) -> None:
        pass


class CloudLogin(BaseModel):
    region: str  # checked by ``account`` so a wrong one is the coded "unknown-region"
    email: str = Field(min_length=1)
    password: str = Field(min_length=1)

    def account(self) -> CloudAccount:
        """The Cloud Account to log in with; ApiError 422 unknown-region for a wrong region."""
        if not is_region(self.region):
            raise ApiError(422, "unknown-region", f"Region must be one of {', '.join(REGIONS)}.")
        return CloudAccount(region=self.region, email=self.email, password=self.password)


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
            raise ApiError(422, "unknown-situation", f"Unknown situation {choice.situation!r}")
        station.set_situation(choice.situation)
        return demo_state()
