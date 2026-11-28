"""Simulated Station: an in-memory Station gateway for demo mode and tests.

It produces believable Telemetry on the injected Clock and is scriptable: tests (or the demo
wiring) change its situation with ``update`` and push an immediate Reading with
``push_reading``. All methods must be called on the event loop the app runs on.

It also plays the vendor cloud and the home LAN around the Station. The fake Cloud Account
lists this Station (plus ``other_cloud_stations``, which are nowhere on the LAN) and accepts
any credentials unless ``cloud_password`` is set. Discovery by MAC finds the Station at
``host`` unless ``discoverable`` is False; a link opens only to the right host.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import AsyncIterator

from . import tags
from .clock import Clock
from .gateway import (
    CloudAuthError,
    CloudStation,
    Readings,
    StationRef,
    StationUnreachableError,
)

_DROPPED = object()


class SimulatedStation:
    def __init__(
        self,
        clock: Clock,
        *,
        battery: float = 62,
        input_w: float = 0,
        output_w: float = 0,
        capacity_wh: float = 1024,
        telemetry_interval_s: float = 2.0,
        load_jitter_w: float = 0,
        seed: int | None = None,
        station_id: str = "a0b1c2d3e4f5",
        name: str = "Demo Station",
        product_key: str = "p11uve",
        mac: str = "a0b1c2d3e4f5",
        host: str = "192.168.1.50",
        key: str = "c2ltdWxhdGVkLWtleQ==",
        cloud_password: str | None = None,
        other_cloud_stations: tuple[CloudStation, ...] = (),
        discoverable: bool = True,
    ) -> None:
        self.station_id = station_id
        self.cloud_station = CloudStation(id=station_id, name=name, product_key=product_key, key=key, mac=mac)
        self.host = host
        self.cloud_password = cloud_password
        self.other_cloud_stations = other_cloud_stations
        self.discoverable = discoverable
        self._clock = clock
        self._battery = float(battery)
        self._input_w = float(input_w)
        self._output_w = float(output_w)
        self._base_output_w = float(output_w)
        self._capacity_wh = capacity_wh
        self._interval = telemetry_interval_s
        self._jitter = load_jitter_w
        self._rng = random.Random(seed)
        self._links: set[_SimulatedLink] = set()

    # ---- Station gateway -------------------------------------------------
    async def login(self, region: str, email: str, password: str) -> list[CloudStation]:
        if self.cloud_password is not None and password != self.cloud_password:
            raise CloudAuthError("wrong email or password")
        return [self.cloud_station, *self.other_cloud_stations]

    async def discover(self, mac: str) -> str | None:
        return self.host if self.discoverable and mac == self.cloud_station.mac else None

    async def open_link(self, station: StationRef) -> _SimulatedLink:
        if station.host != self.host or station.key != self.cloud_station.key:
            raise StationUnreachableError(f"no Station answered at {station.host}")
        link = _SimulatedLink(self)
        self._links.add(link)
        link.deliver(self._telemetry())  # a Station reports everything right after connect
        link.start_telemetry()
        return link

    # ---- scripting -------------------------------------------------------
    def update(
        self,
        *,
        battery: float | None = None,
        input_w: float | None = None,
        output_w: float | None = None,
    ) -> None:
        """Change the situation; it shows up with the next periodic Telemetry."""
        if battery is not None:
            self._battery = float(battery)
        if input_w is not None:
            self._input_w = float(input_w)
        if output_w is not None:
            self._output_w = self._base_output_w = float(output_w)

    def push_reading(
        self,
        *,
        battery: float | None = None,
        input_w: float | None = None,
        output_w: float | None = None,
    ) -> None:
        """Change the situation and push just those Readings right now."""
        self.update(battery=battery, input_w=input_w, output_w=output_w)
        readings: Readings = {}
        if battery is not None:
            readings[tags.BATTERY] = round(self._battery)
        if input_w is not None:
            readings[tags.TOTAL_INPUT_POWER] = round(self._input_w)
        if output_w is not None:
            readings[tags.TOTAL_OUTPUT_POWER] = round(self._output_w)
        for link in list(self._links):
            link.deliver(readings)

    # ---- internals -------------------------------------------------------
    def _telemetry(self) -> Readings:
        return {
            tags.BATTERY: round(self._battery),
            tags.TOTAL_INPUT_POWER: round(self._input_w),
            tags.TOTAL_OUTPUT_POWER: round(self._output_w),
        }

    def _step(self, dt: float) -> None:
        """Advance the physics by dt seconds: the battery integrates net Power."""
        if self._jitter:
            wobble = self._rng.uniform(-self._jitter, self._jitter)
            self._output_w = max(0.0, self._base_output_w + wobble)
        net_w = self._input_w - self._output_w
        self._battery += net_w * dt / 3600 / self._capacity_wh * 100
        self._battery = min(100.0, max(0.0, self._battery))

    async def _telemetry_loop(self, link: _SimulatedLink) -> None:
        while True:
            await self._clock.sleep(self._interval)
            self._step(self._interval)
            link.deliver(self._telemetry())

    def _forget(self, link: _SimulatedLink) -> None:
        self._links.discard(link)


class _SimulatedLink:
    def __init__(self, station: SimulatedStation) -> None:
        self._station = station
        self._queue: asyncio.Queue[object] = asyncio.Queue()
        self._task: asyncio.Task[None] | None = None

    def start_telemetry(self) -> None:
        self._task = asyncio.create_task(self._station._telemetry_loop(self))

    def deliver(self, readings: Readings) -> None:
        self._queue.put_nowait(readings)

    async def readings(self) -> AsyncIterator[Readings]:
        while True:
            item = await self._queue.get()
            if item is _DROPPED:
                return
            yield item  # type: ignore[misc]

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
        self._station._forget(self)
        self._queue.put_nowait(_DROPPED)
