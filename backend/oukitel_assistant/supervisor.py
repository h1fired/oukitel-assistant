"""Station supervisor: owns the link to one Station and its current snapshot.

It opens a link through the Station gateway, folds incoming Readings into the Station state,
derives the Station snapshot from it (with the Station's Model) and publishes every change to its listeners (the WebSocket today; History and Alerts
later). Reconnect with backoff, rediscovery, key refresh, stale detection, cloud polling and
Controls belong here too and arrive with later tickets.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable

from .clock import Clock
from .gateway import StationGateway, StationLink, StationRef
from .models import model_for
from .snapshot import StationSnapshot, StationState, derive, fold, went_offline

_LOGGER = logging.getLogger(__name__)

Listener = Callable[[StationSnapshot], None]


class StationSupervisor:
    def __init__(self, station: StationRef, gateway: StationGateway, clock: Clock) -> None:
        self._station = station
        self._gateway = gateway
        self._clock = clock
        self._model = model_for(station.product_key)
        self._state = StationState()
        self._snapshot = derive(station, self._model, self._state)
        self._listeners: list[Listener] = []
        self._link: StationLink | None = None
        self._task: asyncio.Task[None] | None = None

    @property
    def snapshot(self) -> StationSnapshot:
        return self._snapshot

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        """Call ``listener`` with every new snapshot. Returns an unsubscribe function."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    async def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name=f"supervisor:{self._station.id}")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        if self._link:
            await self._link.close()

    async def _run(self) -> None:
        try:
            self._link = await self._gateway.open_link(self._station)
            async for readings in self._link.readings():
                self._apply(fold(self._state, readings, self._clock.now()))
        except asyncio.CancelledError:
            raise
        except Exception:  # reconnect with backoff arrives with the connection-resilience ticket
            _LOGGER.exception("link to station %s failed", self._station.id)
        self._apply(went_offline(self._state))

    def _apply(self, state: StationState) -> None:
        self._state = state
        snapshot = derive(self._station, self._model, state)
        if snapshot == self._snapshot:
            return
        self._snapshot = snapshot
        for listener in list(self._listeners):
            listener(snapshot)
