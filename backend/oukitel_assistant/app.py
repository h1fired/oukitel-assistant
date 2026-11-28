"""FastAPI app: the HTTP/WebSocket API and, in production, the built frontend.

``create_app`` is the composition root. Demo mode and the tests wire it with the Simulated
Station and the Clock of their choice; it is also the seam the API tests drive.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .clock import Clock
from .db import open_database
from .gateway import StationGateway, StationRef
from .simulated import SITUATIONS, SimulatedStation
from .snapshot import StationSnapshot, to_json
from .supervisor import StationSupervisor


def create_app(
    *,
    gateway: StationGateway,
    clock: Clock,
    db_path: Path,
    stations: Sequence[StationRef],
    frontend_dist: Path | None = None,
    demo_station: SimulatedStation | None = None,
) -> FastAPI:
    """``demo_station`` turns on demo mode: its situations can then be picked over the API."""
    supervisors = {s.id: StationSupervisor(s, gateway, clock) for s in stations}

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.db = open_database(db_path)
        for sup in supervisors.values():
            await sup.start()
        try:
            yield
        finally:
            for sup in supervisors.values():
                await sup.stop()
            app.state.db.close()

    app = FastAPI(title="Oukitel Assistant", lifespan=lifespan)

    @app.get("/api/stations/{station_id}")
    async def station(station_id: str) -> dict:
        """The Station's current snapshot."""
        sup = supervisors.get(station_id)
        if sup is None:
            raise HTTPException(status_code=404, detail="Unknown Station")
        return to_json(sup.snapshot)

    if demo_station is not None:
        _add_demo_api(app, demo_station)

    @app.websocket("/ws")
    async def live(ws: WebSocket) -> None:
        """Push ``{type: "snapshot", station}`` for every Station on connect and on every change."""
        await ws.accept()
        outbox: asyncio.Queue[StationSnapshot] = asyncio.Queue()
        unsubscribes = [sup.subscribe(outbox.put_nowait) for sup in supervisors.values()]
        for sup in supervisors.values():
            outbox.put_nowait(sup.snapshot)

        async def send() -> None:
            while True:
                snapshot = await outbox.get()
                await ws.send_json({"type": "snapshot", "station": to_json(snapshot)})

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
            for unsubscribe in unsubscribes:
                unsubscribe()

    if frontend_dist is not None and (frontend_dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")

    return app


class SituationChoice(BaseModel):
    situation: str


def _add_demo_api(app: FastAPI, station: SimulatedStation) -> None:
    def demo_state() -> dict:
        return {"situation": station.situation, "situations": list(SITUATIONS)}

    @app.get("/api/demo")
    async def demo() -> dict:
        """Demo mode: the Simulated Station's situations and the one picked last."""
        return demo_state()

    @app.put("/api/demo/situation")
    async def pick_situation(choice: SituationChoice) -> dict:
        if choice.situation not in SITUATIONS:
            raise HTTPException(status_code=422, detail=f"Unknown situation {choice.situation!r}")
        station.set_situation(choice.situation)
        return demo_state()
