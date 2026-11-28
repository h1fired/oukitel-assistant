"""Station supervisor: owns the link to one Station and its current snapshot.

It opens a link through the Station gateway, folds incoming Readings into the Station state,
derives the Station snapshot from it (with the Station's Model) and publishes every change to its listeners (the WebSocket today; History and Alerts
later). A Station that stays connected but sends no Telemetry for ``STALE_AFTER_S`` is marked
stale. When given a ``CloudReadingsPoller`` it also folds in the cloud-only Readings it fetches.
Reconnect with backoff, rediscovery, key refresh and Controls belong here too and arrive with
later tickets.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable

from .clock import Clock
from .cloud_readings import CloudReadingsPoller
from .gateway import StationGateway, StationLink, StationRef
from .models import model_for
from .snapshot import (
    StationSnapshot,
    StationState,
    cloud_failed,
    derive,
    fold,
    fold_cloud,
    went_offline,
    went_stale,
)

_LOGGER = logging.getLogger(__name__)

Listener = Callable[[StationSnapshot], None]

STALE_AFTER_S = 120.0


class StationSupervisor:
    def __init__(
        self,
        station: StationRef,
        gateway: StationGateway,
        clock: Clock,
        cloud: CloudReadingsPoller | None = None,  # None: cloud fetching is off for this Station
    ) -> None:
        self._station = station
        self._cloud = cloud
        self._gateway = gateway
        self._clock = clock
        self._model = model_for(station.product_key)
        self._state = StationState()
        self._snapshot = derive(station, self._model, self._state)
        self._listeners: list[Listener] = []
        self._link: StationLink | None = None
        self._tasks: list[asyncio.Task[None]] = []
        self._telemetry_arrived = asyncio.Event()

    @property
    def snapshot(self) -> StationSnapshot:
        return self._snapshot

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        """Call ``listener`` with every new snapshot. Returns an unsubscribe function."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    async def start(self) -> None:
        self._tasks = [
            asyncio.create_task(self._run(), name=f"supervisor:{self._station.id}"),
            asyncio.create_task(self._watch_staleness(), name=f"staleness:{self._station.id}"),
        ]
        if self._cloud is not None:
            self._tasks.append(asyncio.create_task(self._poll_cloud(self._cloud), name=f"cloud:{self._station.id}"))

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        if self._link:
            await self._link.close()

    async def _run(self) -> None:
        try:
            self._link = await self._gateway.open_link(self._station)
            async for readings in self._link.readings():
                self._apply(fold(self._state, readings, self._clock.now()))
                self._telemetry_arrived.set()
        except asyncio.CancelledError:
            raise
        except Exception:  # reconnect with backoff arrives with the connection-resilience ticket
            _LOGGER.exception("link to station %s failed", self._station.id)
        self._apply(went_offline(self._state))

    async def _watch_staleness(self) -> None:
        """Mark the Station stale once no Telemetry has arrived for ``STALE_AFTER_S``."""
        while True:
            await self._telemetry_arrived.wait()
            self._telemetry_arrived.clear()
            while self._state.connection == "online":
                silent_for = self._clock.now() - self._state.last_update
                if silent_for >= STALE_AFTER_S:
                    self._apply(went_stale(self._state))
                    break
                await self._clock.sleep(STALE_AFTER_S - silent_for)

    async def _poll_cloud(self, cloud: CloudReadingsPoller) -> None:
        await cloud.run(
            self._station,
            on_readings=lambda readings: self._apply(fold_cloud(self._state, readings, self._clock.now())),
            on_failure=lambda: self._apply(cloud_failed(self._state, self._clock.now())),
        )

    def _apply(self, state: StationState) -> None:
        self._state = state
        snapshot = derive(self._station, self._model, state)
        if snapshot == self._snapshot:
            return
        self._snapshot = snapshot
        for listener in list(self._listeners):
            listener(snapshot)
