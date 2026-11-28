"""Station supervisor: owns the link to one Station and its current snapshot.

It opens a link through the Station gateway, folds incoming Readings into the Station state,
derives the Station snapshot from it (with the Station's Model) and publishes every change to its listeners (the WebSocket today; History and Alerts
later). A Station that stays connected but sends no Telemetry for ``STALE_AFTER_S`` is marked
stale (the link is up, the Station is silent), as opposed to offline (no link). Whenever there is
no link, the ``Reconnector`` gets it back (backoff, rediscovery, key refresh). When given a
``CloudReadingsPoller`` it also folds in the cloud-only Readings it fetches; that polling runs
independently of the link. Controls belong here too and arrive with a later ticket.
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
from .reconnect import Reconnector, StationRegistry
from .snapshot import (
    Reconnect,
    StationSnapshot,
    StationState,
    cloud_failed,
    derive,
    fold,
    fold_cloud,
    link_up,
    reconnecting,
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
        registry: StationRegistry,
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
        self._went_online = asyncio.Event()
        self._reconnector = Reconnector(gateway, registry, clock, self._reconnecting)

    @property
    def snapshot(self) -> StationSnapshot:
        return self._snapshot

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        """Call ``listener`` with every new snapshot. Returns an unsubscribe function."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def credentials_changed(self) -> None:
        """The Cloud Account credentials were updated; if the Station needs them, use them now."""
        self._reconnector.credentials_changed()

    async def start(self) -> None:
        self._tasks = [
            asyncio.create_task(self._keep_link(), name=f"link:{self._station.id}"),
            asyncio.create_task(self._watch_staleness(), name=f"staleness:{self._station.id}"),
        ]
        if self._cloud is not None:
            self._tasks.append(asyncio.create_task(self._poll_cloud(self._cloud), name=f"cloud:{self._station.id}"))

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def _keep_link(self) -> None:
        """Connect, fold Telemetry into the state until the link drops, and start over."""
        while True:
            self._station, self._link = await self._reconnector.connect(self._station)
            self._apply(link_up(self._state, self._clock.now(), STALE_AFTER_S))
            try:
                async for readings in self._link.readings():
                    self._apply(fold(self._state, readings, self._clock.now()))
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - a broken link is just a dropped link
                _LOGGER.warning("link to station %s broke: %s", self._station.id, e)
            finally:
                link, self._link = self._link, None
                await link.close()
            _LOGGER.info("link to station %s dropped", self._station.id)
            self._apply(went_offline(self._state))

    def _reconnecting(self, reconnect: Reconnect) -> None:
        self._apply(reconnecting(self._state, reconnect))

    async def _watch_staleness(self) -> None:
        """Mark the Station stale once no Telemetry has arrived for ``STALE_AFTER_S``."""
        while True:
            await self._went_online.wait()
            self._went_online.clear()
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
        if state.connection == "online":
            self._went_online.set()
        snapshot = derive(self._station, self._model, state)
        if snapshot == self._snapshot:
            return
        self._snapshot = snapshot
        for listener in list(self._listeners):
            listener(snapshot)
