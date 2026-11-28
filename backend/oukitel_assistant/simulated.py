"""Simulated Station: an in-memory Station gateway for demo mode and tests.

It simulates a P1000E Plus (``p11uve``): it reports the same thing-model tags a real one does
over the LAN, including its firmware quirks (remaining time pinned to the Model's "unknown"
value, no temperature). Which Ports it has, which can be switched and where their Readings go
come from the Model catalog.
It produces believable Telemetry on the injected Clock and is scriptable: tests change its
situation with ``update`` and make it report right away with ``push_reading``; demo mode picks
one of the ready-made ``SITUATIONS`` with ``set_situation``. All methods must be called on the
event loop the app runs on.

It accepts writes like a real Station: an applied write shows up in a report right away (the
echo the supervisor confirms Controls by). ``rejects_writes`` makes it acknowledge writes
without applying them, and so does going silent, like a real Station without internet access.

It also plays the vendor cloud and the home LAN around the Station. The fake Cloud Account
lists this Station (plus ``other_cloud_stations``, which are nowhere on the LAN) and accepts
any credentials unless ``cloud_password`` is set. Its cloud shadow serves the Readings a real
p11uve only reports to the cloud (``temp_c``, ``output_voltage``); set ``cloud_available`` to
False to make the cloud fail, and ``cloud_fetches`` counts the fetches. Discovery by MAC finds the Station at
``host`` unless ``discoverable`` is False; a link opens only to the right host.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import AsyncIterator, Mapping
from dataclasses import replace

from . import tags
from .clock import Clock
from .gateway import (
    CloudAuthError,
    CloudStation,
    CloudUnavailableError,
    Readings,
    StationKeyRejectedError,
    StationRef,
    StationUnreachableError,
)
from .models import PortSpec, model_for

_DROPPED = object()

AC_VOLTS = 230
CAR_VOLTS = 12

# Ready-made Situations for demo mode, so every main-screen Situation can be shown. ``port_power``
# is what is plugged into each Port (W); Ports left out draw nothing. The connection Situations
# ("stale", "offline", "relogin") keep whatever is going on; see ``set_situation``.
SITUATIONS: dict[str, dict[str, object]] = {
    "charging": dict(battery=47, ac_input_w=450, dc_input_w=0, port_power=dict(ac=96, usb1=7, typec1=18)),
    "full": dict(battery=100, ac_input_w=500, dc_input_w=0, port_power=dict(ac=142, usb1=5, typec1=9)),
    "outage": dict(battery=72, ac_input_w=0, dc_input_w=0, port_power=dict(ac=118, usb1=6, usb2=4, typec1=22, dc=12)),
    "low-battery": dict(battery=14, ac_input_w=0, dc_input_w=0, port_power=dict(ac=88, usb1=6, typec1=15)),
    "solar": dict(battery=63, ac_input_w=0, dc_input_w=236, port_power=dict(ac=41, typec1=12)),
    "stale": dict(silent=True),
    "offline": dict(reachable=False),
    "relogin": dict(key_rejected=True),
}


class SimulatedStation:
    def __init__(
        self,
        clock: Clock,
        *,
        battery: float = 62,
        ac_input_w: float = 0,
        dc_input_w: float = 0,
        port_power: Mapping[str, float] | None = None,
        ports_on: Mapping[str, bool] | None = None,
        reported_remaining_min: int | None = None,  # None: the Model's "unknown" value
        capacity_wh: float = 1024,
        telemetry_interval_s: float = 2.0,
        power_jitter_w: float = 0,
        seed: int | None = None,
        station_id: str = "a0b1c2d3e4f5",
        name: str = "Demo Station",
        product_key: str = "p11uve",
        mac: str = "a0b1c2d3e4f5",
        host: str = "192.168.1.50",
        key: str = "c2ltdWxhdGVkLWtleQ==",
        cloud_password: str | None = None,
        cloud_email: str | None = None,
        other_cloud_stations: tuple[CloudStation, ...] = (),
        discoverable: bool = True,
        temp_c: float = 27,
        output_voltage: int = AC_VOLTS,
        cloud_available: bool = True,
        rejects_writes: bool = False,
    ) -> None:
        self.station_id = station_id
        model = model_for(product_key)
        self._ports: tuple[PortSpec, ...] = model.ports
        self._port_ids = tuple(p.id for p in model.ports)
        self.cloud_station = CloudStation(id=station_id, name=name, product_key=product_key, key=key, mac=mac)
        self.host = host
        self.cloud_password = cloud_password
        self.cloud_email = cloud_email  # set: another email is another account, without this Station
        self.other_cloud_stations = other_cloud_stations
        self.discoverable = discoverable
        self.reachable = True
        self._key = key  # what the Station itself accepts
        self.temp_c = temp_c
        self.output_voltage = output_voltage
        self.cloud_available = cloud_available
        self.cloud_fetches = 0
        self.key_fetches = 0
        self._login_expired = False
        self._rotations = 0
        self.rejects_writes = rejects_writes
        self._clock = clock
        self._battery = float(battery)
        self._ac_input_w = float(ac_input_w)
        self._dc_input_w = float(dc_input_w)
        self._plugged_w = {p: 0.0 for p in self._port_ids}  # what is plugged into each Port
        self._port_power = dict(self._plugged_w)  # what each Port draws right now (AC wobbles)
        self._on = {p.id: True for p in model.ports if p.switchable}
        if reported_remaining_min is None:
            reported_remaining_min = model.remaining_time_sentinel or 0
        self._reported_remaining_min = reported_remaining_min
        self._capacity_wh = capacity_wh
        self._interval = telemetry_interval_s
        self._jitter = power_jitter_w
        self._rng = random.Random(seed)
        self._silent = False
        # Station settings, as raw thing-model values
        self._led = 0  # off
        self._ac_charge_limit = 100
        self._frequency = 0  # 50 Hz
        self.situation: str | None = None  # the last situation picked with set_situation
        self._links: set[_SimulatedLink] = set()
        self.update(port_power=port_power or {}, ports_on=ports_on or {})

    # ---- Station gateway -------------------------------------------------
    async def login(self, region: str, email: str, password: str) -> list[CloudStation]:
        if self.cloud_password is not None and password != self.cloud_password:
            raise CloudAuthError("wrong email or password")
        if self.cloud_email is not None and email != self.cloud_email:
            return []
        self._login_expired = False
        return [self.cloud_station, *self.other_cloud_stations]

    async def cloud_readings(self, region: str, email: str, password: str, station: StationRef) -> Readings:
        self.cloud_fetches += 1
        if not self.cloud_available:
            raise CloudUnavailableError("the cloud is not answering")
        if self._login_expired or (self.cloud_password is not None and password != self.cloud_password):
            raise CloudAuthError("wrong email or password")
        if station.id != self.station_id:
            raise CloudUnavailableError(f"no Station {station.id} on the Cloud Account")
        return {tags.TEMPERATURE: round(self.temp_c), tags.OUTPUT_VOLTAGE: self.output_voltage}

    async def fetch_key(self, region: str, email: str, password: str, station: StationRef) -> str:
        self.key_fetches += 1
        if not self.cloud_available:
            raise CloudUnavailableError("the cloud is not answering")
        if self._login_expired or (self.cloud_password is not None and password != self.cloud_password):
            raise CloudAuthError("wrong email or password")
        if station.id != self.station_id:
            raise CloudUnavailableError(f"no Station {station.id} on the Cloud Account")
        return self.cloud_station.key

    async def discover(self, mac: str) -> str | None:
        found = self.reachable and self.discoverable and mac == self.cloud_station.mac
        return self.host if found else None

    async def open_link(self, station: StationRef) -> _SimulatedLink:
        if not self.reachable or station.host != self.host:
            raise StationUnreachableError(f"no Station answered at {station.host}")
        if station.key != self._key:
            raise StationKeyRejectedError(f"the Station at {station.host} refused the key")
        link = _SimulatedLink(self)
        self._links.add(link)
        if not self._silent:  # a Station reports everything right after connect, unless it is silent
            link.deliver(self._telemetry())
        link.start_telemetry()
        return link

    # ---- scripting -------------------------------------------------------
    def update(
        self,
        *,
        battery: float | None = None,
        ac_input_w: float | None = None,
        dc_input_w: float | None = None,
        port_power: Mapping[str, float] | None = None,
        ports_on: Mapping[str, bool] | None = None,
        reported_remaining_min: int | None = None,
        silent: bool | None = None,
        rejects_writes: bool | None = None,
    ) -> None:
        """Change the situation; it shows up with the next periodic Telemetry.

        ``ac_input_w`` / ``dc_input_w`` are what the grid / solar can deliver; ``port_power`` is
        the Power drawn by what is plugged into each Port (W). ``silent`` keeps the link up but stops Telemetry, like a
        real Station that lost its internet access. Anything not named keeps its current value.
        """
        if battery is not None:
            self._battery = float(battery)
        if ac_input_w is not None:
            self._ac_input_w = float(ac_input_w)
        if dc_input_w is not None:
            self._dc_input_w = float(dc_input_w)
        for port, watts in (port_power or {}).items():
            if port not in self._plugged_w:
                raise ValueError(f"unknown Port {port!r}")
            self._plugged_w[port] = float(watts)
        for port, on in (ports_on or {}).items():
            if port not in self._on:
                raise ValueError(f"Port {port!r} cannot be switched")
            self._on[port] = bool(on)
        if reported_remaining_min is not None:
            self._reported_remaining_min = reported_remaining_min
        if silent is not None:
            self._silent = silent
        if rejects_writes is not None:
            self.rejects_writes = rejects_writes
        self._port_power = dict(self._plugged_w)

    def push_reading(self, **situation: object) -> None:
        """Change the situation (see ``update``) and report it right now."""
        self.update(**situation)  # type: ignore[arg-type]
        for link in list(self._links):
            link.deliver(self._telemetry())

    def drop_link(self) -> None:
        """End every open link from the Station's side, as when its Wi-Fi blips."""
        for link in list(self._links):
            link.end()

    def set_reachable(self, reachable: bool) -> None:
        """Take the Station off the network (dropping its links) or put it back."""
        self.reachable = reachable
        if not reachable:
            self.drop_link()

    def move_to(self, host: str) -> None:
        """Give the Station a new LAN address (as a DHCP change would), dropping its links."""
        self.host = host
        self.drop_link()

    def rotate_key(self, key: str, *, cloud_knows: bool = True) -> None:
        """Give the Station a new key (as re-binding it would), dropping its links. The cloud
        hands out the new key unless ``cloud_knows`` is False."""
        self._key = key
        if cloud_knows:
            self.cloud_station = replace(self.cloud_station, key=key)
        self.drop_link()

    def expire_cloud_login(self) -> None:
        """Make the cloud reject the stored login until someone logs in again (as after a
        password change in the WonderFree app)."""
        self._login_expired = True

    def set_situation(self, name: str) -> None:
        """Switch to one of ``SITUATIONS`` and report it right away.

        The connection Situations keep whatever is going on: "stale" only stops the Telemetry,
        "offline" takes the Station off the network, "relogin" gives it a new key while the
        stored Cloud Account login stops working until the owner signs in again.
        """
        if name not in SITUATIONS:
            raise ValueError(f"unknown situation {name!r}")
        self.situation = name
        situation = SITUATIONS[name]
        if situation.get("silent"):
            self.update(silent=True)
        elif situation.get("reachable") is False:
            self.set_reachable(False)
        elif situation.get("key_rejected"):
            self.expire_cloud_login()
            self._rotations += 1
            self.rotate_key(f"{self.cloud_station.key.rstrip('=')}{self._rotations}==")
        else:
            self.reachable = True
            plugged = situation.get("port_power", {})
            assert isinstance(plugged, dict)
            self.push_reading(
                **{**situation, "port_power": {p: plugged.get(p, 0.0) for p in self._port_ids}},
                ports_on=dict.fromkeys(self._on, True),
                silent=False,
            )

    # ---- internals -------------------------------------------------------
    def _write(self, tag: int, value: int | bool) -> None:
        """A write arrived on a link. Applied writes are echoed in a report to every link."""
        if self._silent or self.rejects_writes:
            return  # acknowledged, but not applied
        switched = [p.id for p in self._ports if p.switch_tag == tag]
        if switched:
            for port in switched:
                self._on[port] = bool(value)
        elif tag == tags.LED_MODE:
            self._led = int(value)
        elif tag == tags.AC_CHARGE_LIMIT:
            self._ac_charge_limit = int(value)
        elif tag == tags.OUTPUT_FREQUENCY:
            self._frequency = int(value)
        elif tag == tags.OUTPUT_VOLTAGE:
            self.output_voltage = int(value)
        else:
            return
        for link in list(self._links):
            link.deliver(self._telemetry())

    def _port_w(self, port: str) -> float:
        return self._port_power[port] if self._on.get(port, True) else 0.0

    def _flows(self) -> tuple[float, float, float]:
        """(AC input, DC input, output) in W. A full battery takes only what the Ports draw."""
        output = sum(self._port_w(p) for p in self._port_ids)
        ac, dc = self._ac_input_w, self._dc_input_w
        if self._battery >= 100:
            surplus = ac + dc - output
            if surplus > 0:
                cut_ac = min(ac, surplus)
                ac -= cut_ac
                dc -= min(dc, surplus - cut_ac)
        return ac, dc, output

    def _telemetry(self) -> Readings:
        ac_in, dc_in, output = self._flows()
        readings: Readings = {
            tags.BATTERY: round(self._battery),
            tags.REMAINING_TIME: self._reported_remaining_min,
            tags.TOTAL_INPUT_POWER: round(ac_in + dc_in),
            tags.TOTAL_OUTPUT_POWER: round(output),
        }
        for spec in self._ports:  # each Port's Readings go into its struct tag, as the catalog says
            struct = readings.setdefault(spec.tag, {})
            assert isinstance(struct, dict)
            on = self._on.get(spec.id, True)
            watts = round(self._port_w(spec.id))
            struct[spec.power_subtag] = watts
            if spec.volts_subtag is not None:
                volts = self.output_voltage if spec.kind == "ac" else CAR_VOLTS
                struct[spec.volts_subtag] = volts if on else 0
            if spec.kind == "dc":
                struct[4] = round(watts / CAR_VOLTS)  # car A
            if spec.switch_tag is not None:
                readings[spec.switch_tag] = on
        return {
            **readings,
            # ac_input is the AC charging share only; passthrough to the Ports is not in it
            tags.AC_CHARGING_INPUT: round(min(ac_in, max(0.0, ac_in + dc_in - output))),
            tags.DC_INPUT: round(dc_in),
            tags.LED_MODE: self._led,
            tags.AC_CHARGE_LIMIT: self._ac_charge_limit,
            tags.OUTPUT_FREQUENCY: self._frequency,
        }

    def _step(self, dt: float) -> None:
        """Advance the physics by dt seconds: the AC Port's Power wobbles, the battery integrates
        net Power."""
        if self._jitter and self._plugged_w.get("ac", 0) > 0:
            wobble = self._rng.uniform(-self._jitter, self._jitter)
            self._port_power["ac"] = max(0.0, self._plugged_w["ac"] + wobble)
        ac_in, dc_in, output = self._flows()
        net_w = ac_in + dc_in - output
        self._battery += net_w * dt / 3600 / self._capacity_wh * 100
        self._battery = min(100.0, max(0.0, self._battery))

    async def _telemetry_loop(self, link: _SimulatedLink) -> None:
        while True:
            await self._clock.sleep(self._interval)
            self._step(self._interval)
            if not self._silent:
                link.deliver(self._telemetry())

    def _forget(self, link: _SimulatedLink) -> None:
        self._links.discard(link)


class _SimulatedLink:
    def __init__(self, station: SimulatedStation) -> None:
        self._station = station
        self._queue: asyncio.Queue[object] = asyncio.Queue()
        self._task: asyncio.Task[None] | None = None
        self._closed = False

    def start_telemetry(self) -> None:
        self._task = asyncio.create_task(self._station._telemetry_loop(self))

    def deliver(self, readings: Readings) -> None:
        self._queue.put_nowait(readings)

    async def write(self, tag: int, value: int | bool) -> None:
        if self._closed:
            raise StationUnreachableError("the link to the Station is closed")
        self._station._write(tag, value)

    async def readings(self) -> AsyncIterator[Readings]:
        while True:
            item = await self._queue.get()
            if item is _DROPPED:
                return
            yield item  # type: ignore[misc]

    def end(self) -> None:
        self._closed = True
        if self._task:
            self._task.cancel()
        self._station._forget(self)
        self._queue.put_nowait(_DROPPED)

    async def close(self) -> None:
        self.end()
