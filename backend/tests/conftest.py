"""API-seam harness: the app wired with a Simulated Station, a fake Clock and a temp SQLite file.

Tests talk to the app only through HTTP/WebSocket, exactly like the frontend does. Anything that
must run on the app's event loop (advancing the Clock, scripting the Simulated Station) goes
through the TestClient's portal.

``start_app()`` returns an app whose Station is already onboarded (through the onboarding API);
``start_app(onboarded=False)`` returns a fresh app that still needs the wizard.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass, field, replace
from datetime import timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any

import anyio
import pytest
from fastapi.testclient import TestClient
from fake_lan import FakeHome
from starlette.testclient import WebSocketTestSession

from oukitel_assistant.alerts import Notifier
from oukitel_assistant.app import create_app
from oukitel_assistant.clock import FakeClock
from oukitel_assistant.simulated import SimulatedStation

# 2026-01-15 12:00:00 UTC, an arbitrary fixed start for the fake Clock.
START = 1_768_478_400.0

# The fake "local time" of the machine the app runs on (History splits days by local time):
# fixed, so tests do not depend on the time zone of the computer running them.
LOCAL_TZ = timezone(timedelta(hours=2))

CREDENTIALS = {"region": "EU", "email": "owner@example.com", "password": "correct horse"}


@dataclass
class Harness:
    client: TestClient
    clock: FakeClock
    station: SimulatedStation
    _relaunch: Callable[[], TestClient] = field(repr=False)
    _stop: Callable[[], None] = field(repr=False, default=lambda: None)

    def advance(self, seconds: float) -> None:
        """Move the fake Clock forward, letting everything scheduled on it run."""
        self.client.portal.call(self.clock.advance, seconds)

    def push_reading(self, **values: Any) -> None:
        """Make the Simulated Station push a Reading right now."""
        self.client.portal.call(lambda: self.station.push_reading(**values))

    def update_station(self, **values: Any) -> None:
        """Change the Simulated Station's situation; shows up with its next Telemetry."""
        self.client.portal.call(lambda: self.station.update(**values))

    def script(self, action: Callable[[SimulatedStation], object]) -> None:
        """Do something to the Simulated Station (drop its link, move it, ...) on the app's loop."""
        self.client.portal.call(lambda: action(self.station))

    def snapshot(self) -> dict:
        """The Station's current snapshot, as the main screen fetches it."""
        res = self.client.get(f"/api/stations/{self.station.station_id}")
        assert res.status_code == 200, res.text
        return res.json()

    def alerts(self) -> list[dict]:
        """The Station's recent-Alerts feed, newest first."""
        res = self.client.get(f"/api/stations/{self.station.station_id}/alerts")
        assert res.status_code == 200, res.text
        return res.json()["alerts"]

    def alert_kinds(self) -> list[str]:
        """The kinds of the recent Alerts, newest first."""
        return [a["kind"] for a in self.alerts()]

    def control(self, control: str, value: Any, **extra: Any):
        """Change a Control, as the dashboard does (``confirmed=True`` for a Guarded Control)."""
        body = {"control": control, "value": value, **extra}
        return self.client.post(f"/api/stations/{self.station.station_id}/controls", json=body)

    def control_while_time_passes(self, control: str, value: Any, *, step: float = 1.0, max_s: float = 60, **extra: Any):
        """Change a Control while the fake Clock keeps moving, for changes that only resolve
        after a while (e.g. a Station that never confirms)."""
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(self.control, control, value, **extra)
            waited = 0.0
            while not pending.done() and waited < max_s:
                self.advance(step)
                waited += step
                time.sleep(0.01)  # let the request reach the app
            return pending.result(timeout=5)

    def live(self) -> WebSocketTestSession:
        return self.client.websocket_connect("/ws")

    def set_station_preferences(self, **prefs: Any) -> None:
        """Change the Station's preferences in the Settings store directly, bypassing
        ``PUT /api/settings``; they apply from the next ``restart``."""
        store = self.client.app.state.settings
        sid = self.station.station_id
        store.save_preferences(sid, replace(store.preferences(sid), **prefs))

    def restart(self, *, after: float = 0) -> None:
        """Stop the app and start it again on the same database; the Station itself keeps running.
        ``after``: seconds that pass while the app is down (nothing runs meanwhile)."""
        self._stop()
        self.clock.jump(after)
        self.client = self._relaunch()

    # ---- onboarding, as the wizard does it --------------------------------
    def cloud_login(self, **overrides: Any):
        return self.client.post("/api/onboarding/cloud-login", json={**CREDENTIALS, **overrides})

    def add_station(self, **body: Any):
        return self.client.post("/api/onboarding/station", json=body)

    def onboard(self) -> None:
        assert self.cloud_login().status_code == 200
        assert self.add_station(stationId=self.station.station_id).status_code == 200


@pytest.fixture
def start_app(tmp_path) -> Iterator[Callable[..., Harness]]:
    with ExitStack() as stack:

        def start(
            *,
            frontend_dist: Path | None = None,
            onboarded: bool = True,
            demo: bool = False,
            local_tz: tzinfo = LOCAL_TZ,
            notifiers: Sequence[Notifier] = (),
            **station_setup: Any,
        ) -> Harness:
            clock = FakeClock(START)
            station = SimulatedStation(clock, **station_setup)
            running: list[ExitStack] = []

            def stop() -> None:
                if running:
                    running.pop().close()

            def launch() -> TestClient:
                stop()
                app = create_app(
                    gateway=station,
                    clock=clock,
                    db_path=tmp_path / "test.sqlite",
                    frontend_dist=frontend_dist,
                    demo=demo,
                    local_tz=local_tz,
                    notifiers=notifiers,
                )
                run = ExitStack()
                client = run.enter_context(TestClient(app))
                running.append(run)
                return client

            stack.callback(stop)
            harness = Harness(client=launch(), clock=clock, station=station, _relaunch=launch, _stop=stop)
            if onboarded:
                harness.onboard()
            return harness

        yield start


@pytest.fixture
def home() -> Iterator[FakeHome]:
    """A fake home network on 127.0.0.1 (cloud, discovery, Station) for the LAN gateway tests."""
    home = FakeHome().start()
    yield home
    home.stop()


def receive_json(ws: WebSocketTestSession, timeout: float = 5.0) -> dict:
    """Like ``ws.receive_json()`` but fails instead of hanging when nothing arrives."""

    async def receive() -> Any:
        with anyio.fail_after(timeout):
            return await ws._send_rx.receive()

    try:
        message = ws.portal.call(receive)
    except TimeoutError:
        raise AssertionError(f"no WebSocket message within {timeout} s") from None
    ws._raise_on_close(message)
    return json.loads(message["text"])


def next_snapshot(ws: WebSocketTestSession, where: Callable[[dict], bool] = lambda s: True) -> dict:
    """Read WebSocket messages until a snapshot matching `where` arrives (bounded)."""
    for _ in range(50):
        msg = receive_json(ws)
        if msg["type"] == "snapshot" and where(msg["station"]):
            return msg["station"]
    raise AssertionError("no matching snapshot in 50 messages")


def next_alert(ws: WebSocketTestSession, where: Callable[[dict], bool] = lambda a: True) -> dict:
    """Read WebSocket messages until an Alert matching `where` arrives (bounded)."""
    for _ in range(100):
        msg = receive_json(ws)
        if msg["type"] == "alert" and where(msg["alert"]):
            return msg["alert"]
    raise AssertionError("no matching alert in 100 messages")


def online(s: dict) -> bool:
    return s["connection"] == "online"
