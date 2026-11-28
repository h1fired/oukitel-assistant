"""Station supervisor: owns the link to one Station and its current snapshot.

It opens a link through the Station gateway, folds incoming Readings into the latest Readings,
derives the Station snapshot from it (with the Station's Model) and publishes every change to its listeners (the WebSocket today; History and Alerts
later). A Station that stays connected but sends no Telemetry for ``STALE_AFTER_S`` is marked
stale (the link is up, the Station is silent), as opposed to offline (no link). Whenever there is
no link, the ``Reconnector`` gets it back (backoff, rediscovery, key refresh). When given a
``CloudReadingsPoller`` it also folds in the cloud-only Readings it fetches, while the Station's
preferences allow it; that polling runs independently of the link. The Station's preferences
(capacity, low-battery threshold, cloud fetching) and its name can change while it runs
(``set_preferences``, ``rename``). It executes Controls and confirms them (see ``apply_control``).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from dataclasses import replace

from .clock import Clock
from .cloud_readings import CloudReadingsPoller
from .controls import ControlError, plan
from .gateway import GatewayError, StationGateway, StationLink, StationRef
from .models import model_for
from .reconnect import Reconnector, StationRegistry
from .settings import StationPreferences
from .snapshot import (
    Reconnect,
    StationSnapshot,
    LatestReadings,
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
# How long a write may take to show up in the Station's Telemetry before the Control counts as
# not applied. A real Station echoes an applied write within a second or two.
CONFIRM_TIMEOUT_S = 10.0


class StationSupervisor:
    def __init__(
        self,
        station: StationRef,
        gateway: StationGateway,
        clock: Clock,
        registry: StationRegistry,
        cloud: CloudReadingsPoller | None = None,  # None: no cloud fetching at all
        preferences: StationPreferences = StationPreferences(),
    ) -> None:
        self._station = station
        self._cloud = cloud
        self._prefs = preferences
        self._cloud_task: asyncio.Task[None] | None = None
        self._started = False
        self._gateway = gateway
        self._clock = clock
        self._model = model_for(station.product_key)
        self._latest = LatestReadings()
        self._snapshot = self._derive(self._latest)
        self._listeners: list[Listener] = []
        self._link: StationLink | None = None
        self._tasks: list[asyncio.Task[None]] = []
        self._went_online = asyncio.Event()
        self._reconnector = Reconnector(gateway, registry, clock, self._reconnecting)
        # Controls waiting for their confirmation: (tag, expected raw value, outcome)
        self._pending: list[tuple[int, object, asyncio.Future[bool]]] = []

    @property
    def snapshot(self) -> StationSnapshot:
        return self._snapshot

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        """Call ``listener`` with every new snapshot. Returns an unsubscribe function."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def credentials_changed(self) -> None:
        """The Cloud Account credentials were updated; if the Station needs them, use them now,
        and fetch the cloud-only Readings with them right away."""
        self._reconnector.credentials_changed()
        if self._cloud_task is not None:
            self._sync_cloud_polling(restart=True)

    def rename(self, name: str) -> None:
        """The owner renamed the Station; the next snapshot carries the new name."""
        self._station = replace(self._station, name=name)
        self._apply(self._latest)

    def set_preferences(self, prefs: StationPreferences) -> None:
        """New preferences take effect at once: the snapshot is derived again with them, and
        cloud fetching starts (with a fetch right away) or stops (its Readings are dropped)."""
        self._prefs = prefs
        self._sync_cloud_polling()
        self._apply(self._latest)

    async def start(self) -> None:
        self._tasks = [
            asyncio.create_task(self._keep_link(), name=f"link:{self._station.id}"),
            asyncio.create_task(self._watch_staleness(), name=f"staleness:{self._station.id}"),
        ]
        self._started = True
        self._sync_cloud_polling()

    async def stop(self) -> None:
        self._started = False
        for task in self._tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def _keep_link(self) -> None:
        """Connect, fold Telemetry into the latest Readings until the link drops, and start over."""
        while True:
            station, self._link = await self._reconnector.connect(self._station)
            self._station = replace(station, name=self._station.name)  # renamed meanwhile?
            self._apply(link_up(self._latest, self._clock.now(), STALE_AFTER_S))
            try:
                async for readings in self._link.readings():
                    self._apply(fold(self._latest, readings, self._clock.now()))
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - a broken link is just a dropped link
                _LOGGER.warning("link to station %s broke: %s", self._station.id, e)
            finally:
                link, self._link = self._link, None
                await link.close()
            _LOGGER.info("link to station %s dropped", self._station.id)
            self._apply(went_offline(self._latest))

    def _reconnecting(self, reconnect: Reconnect) -> None:
        self._apply(reconnecting(self._latest, reconnect))

    async def _watch_staleness(self) -> None:
        """Mark the Station stale once no Telemetry has arrived for ``STALE_AFTER_S``."""
        while True:
            await self._went_online.wait()
            self._went_online.clear()
            while self._latest.connection == "online":
                silent_for = self._clock.now() - self._latest.last_update
                if silent_for >= STALE_AFTER_S:
                    self._apply(went_stale(self._latest))
                    break
                await self._clock.sleep(STALE_AFTER_S - silent_for)

    async def apply_control(self, control_id: str, value: object, confirmed: bool) -> bool:
        """Change a Control. Returns whether the Station confirmed the change.

        Writes are acknowledged even when a Station ignores them, so a change counts as applied
        only once the Station's Telemetry reports the new value (within CONFIRM_TIMEOUT_S).
        A setting the Station reports only to the cloud cannot be confirmed that way: it is sent,
        shown as set, and False is returned. Raises ControlError when the change was refused,
        could not be sent, or was not applied.
        """
        write = plan(self._snapshot, control_id, value, confirmed)
        link = self._link
        if link is None or self._latest.connection == "offline":
            raise ControlError(503, "station-offline", "The Station is offline, so the change can't be sent.")
        if self._latest.connection == "stale":
            raise ControlError(
                503,
                "station-silent",
                "The Station isn't sending Telemetry, so it can't apply or confirm changes. "
                "It needs internet access to report.",
            )
        tag, raw = write.spec.tag, write.raw
        if not write.spec.reported:
            await self._send(link, tag, raw)
            # Show it as set until the next cloud fetch says otherwise (fetch time unchanged).
            self._apply(replace(self._latest, cloud_readings={**self._latest.cloud_readings, tag: raw}))
            return False
        outcome: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        pending = (tag, raw, outcome)
        self._pending.append(pending)
        try:
            await self._send(link, tag, raw)
            timeout = asyncio.ensure_future(self._clock.sleep(CONFIRM_TIMEOUT_S))
            await asyncio.wait({outcome, timeout}, return_when=asyncio.FIRST_COMPLETED)
            timeout.cancel()
            if not (outcome.done() and outcome.result()):
                raise ControlError(
                    502,
                    "not-applied",
                    f"The Station didn't apply the change to the {write.spec.label}: "
                    "its Telemetry never reported the new value. It may have refused it, "
                    "or lost its internet access (it needs internet to report).",
                )
        finally:
            self._pending.remove(pending)
            outcome.cancel()
        return True

    async def _send(self, link: StationLink, tag: int, raw: int | bool) -> None:
        try:
            await link.write(tag, raw)
        except GatewayError:
            _LOGGER.warning("write to station %s failed", self._station.id, exc_info=True)
            raise ControlError(503, "station-offline", "The change couldn't be sent to the Station.") from None

    def _settle_pending(self, latest: LatestReadings) -> None:
        """Confirm the Controls whose new value the Station now reports; fail them if it went away."""
        for tag, raw, outcome in self._pending:
            if outcome.done():
                continue
            if latest.connection == "offline":
                outcome.set_result(False)
            elif latest.connection == "online" and _same(latest.readings.get(tag), raw):
                outcome.set_result(True)
    def _sync_cloud_polling(self, *, restart: bool = False) -> None:
        """Run the cloud poller exactly when it should run; ``restart`` starts it over."""
        wanted = self._started and self._cloud is not None and self._prefs.cloud_readings
        if self._cloud_task is not None and (restart or not wanted):
            self._cloud_task.cancel()  # stop() awaits it with the other tasks
            self._cloud_task = None
            if not wanted:
                self._latest = replace(self._latest, cloud_readings={}, cloud_update=0.0)
        if wanted and self._cloud_task is None and self._cloud is not None:
            self._tasks = [t for t in self._tasks if not t.done()]
            self._cloud_task = asyncio.create_task(self._poll_cloud(self._cloud), name=f"cloud:{self._station.id}")
            self._tasks.append(self._cloud_task)

    async def _poll_cloud(self, cloud: CloudReadingsPoller) -> None:
        await cloud.run(
            self._station,
            on_readings=lambda readings: self._apply(fold_cloud(self._latest, readings, self._clock.now())),
            on_failure=lambda: self._apply(cloud_failed(self._latest, self._clock.now())),
        )

    def _apply(self, latest: LatestReadings) -> None:
        self._settle_pending(latest)
        self._latest = latest
        if latest.connection == "online":
            self._went_online.set()
        snapshot = self._derive(latest)
        if snapshot == self._snapshot:
            return
        self._snapshot = snapshot
        for listener in list(self._listeners):
            listener(snapshot)

    def _derive(self, latest: LatestReadings) -> StationSnapshot:
        return derive(
            self._station,
            self._model,
            latest,
            capacity_wh=self._prefs.capacity_wh,
            low_battery_pct=self._prefs.low_battery_pct,
        )


def _same(reported: object, raw: object) -> bool:
    """Equal thing-model values, without letting True pass for 1."""
    if isinstance(raw, bool) or isinstance(reported, bool):
        return reported is raw
    return reported == raw
