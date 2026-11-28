"""API-seam harness: the app wired with a Simulated Station, a fake Clock and a temp SQLite file.

Tests talk to the app only through HTTP/WebSocket, exactly like the frontend does. Anything that
must run on the app's event loop (advancing the Clock, scripting the Simulated Station) goes
through the TestClient's portal.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anyio
import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession

from oukitel_assistant.app import create_app
from oukitel_assistant.clock import FakeClock
from oukitel_assistant.simulated import SimulatedStation

# 2026-01-15 12:00:00 UTC, an arbitrary fixed start for the fake Clock.
START = 1_768_478_400.0


@dataclass
class Harness:
    client: TestClient
    clock: FakeClock
    station: SimulatedStation

    def advance(self, seconds: float) -> None:
        """Move the fake Clock forward, letting everything scheduled on it run."""
        self.client.portal.call(self.clock.advance, seconds)

    def push_reading(self, **values: Any) -> None:
        """Make the Simulated Station push a Reading right now."""
        self.client.portal.call(lambda: self.station.push_reading(**values))

    def update_station(self, **values: Any) -> None:
        """Change the Simulated Station's situation; shows up with its next Telemetry."""
        self.client.portal.call(lambda: self.station.update(**values))

    def live(self) -> WebSocketTestSession:
        return self.client.websocket_connect("/ws")


@pytest.fixture
def start_app(tmp_path) -> Iterator[Callable[..., Harness]]:
    with ExitStack() as stack:

        def start(*, frontend_dist: Path | None = None, demo: bool = True, **station_state: Any) -> Harness:
            clock = FakeClock(START)
            station = SimulatedStation(clock, **station_state)
            app = create_app(
                gateway=station,
                clock=clock,
                db_path=tmp_path / "test.sqlite",
                stations=[station.ref],
                frontend_dist=frontend_dist,
                demo_station=station if demo else None,
            )
            client = stack.enter_context(TestClient(app))
            return Harness(client=client, clock=clock, station=station)

        yield start


RECEIVE_TIMEOUT_S = 5.0


def receive_json(ws: WebSocketTestSession, timeout: float = RECEIVE_TIMEOUT_S) -> Any:
    """Like ``ws.receive_json()`` but fails the test instead of hanging when nothing arrives.

    Starlette's test session has no receive timeout, so a missing message would block forever.
    """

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


def online(s: dict) -> bool:
    return s["connection"] == "online"
