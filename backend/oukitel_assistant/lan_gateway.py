"""LAN gateway: the Station gateway for real Stations, thin glue over the vendored protocol.

- Cloud Account (``login``, ``fetch_key``, ``cloud_readings``): the vendored ``OukitelCloud``
  client. A Station's key comes from ``regenerateAuthKey``, the vendor app's own fetch, which
  returns the key the Station currently accepts; the copy in the device list can be stale (on
  shared accounts it is frozen at binding time), so it is only a fallback.
- Discovery (``discover``): a UDP probe broadcast on port 6606; the Station with that MAC
  answers with its address.
- Link (``open_link``): the vendored ``OukitelConnection`` over TCP 6607: handshake, then
  subscribe + read all, with the connection's own keepalive. Its reports are the Readings.

Errors from the vendored code are mapped to the gateway's error types. Passwords and keys are
never logged.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from typing import TypeVar

import aiohttp

from oukitel_protocol.cloud import OukitelCloud, OukitelCloudAuthError, OukitelCloudError
from oukitel_protocol.const import CONTROL_PORT, DISCOVERY_PORT, DISCOVERY_PROBE_CMD
# Private names of the vendored discovery module, reused rather than copied (a local adaptation:
# we send the probe to more targets). Re-check them whenever the protocol is re-vendored.
from oukitel_protocol.discovery import _broadcast_targets, _DiscoveryProtocol
from oukitel_protocol.product import resolve_manifest
from oukitel_protocol.protocol import OukitelAuthError, OukitelConnection, OukitelError, build_frame

from .gateway import (
    CloudAuthError,
    CloudStation,
    CloudUnavailableError,
    Readings,
    StationKeyRejectedError,
    StationRef,
    StationUnreachableError,
)

_LOGGER = logging.getLogger(__name__)

T = TypeVar("T")

DISCOVERY_TIMEOUT_S = 4.0
# A link that connected but has reported nothing after this long is worth a warning in the log:
# a Station without internet access completes the handshake but never streams Telemetry.
NO_TELEMETRY_WARNING_S = 30.0
# How long closing a link waits for the connection's read loop to finish.
_LISTENER_STOP_S = 2.0


class LanGateway:
    """The ports, broadcast targets and cloud addresses can be overridden for tests."""

    def __init__(
        self,
        *,
        control_port: int = CONTROL_PORT,
        discovery_port: int = DISCOVERY_PORT,
        discovery_targets: Sequence[str] | None = None,  # None: every local broadcast address
        discovery_timeout: float = DISCOVERY_TIMEOUT_S,
        cloud_base_urls: Mapping[str, str] | None = None,  # region -> base URL; None: the vendor's
    ) -> None:
        self._control_port = control_port
        self._discovery_port = discovery_port
        self._discovery_targets = list(discovery_targets) if discovery_targets is not None else None
        self._discovery_timeout = discovery_timeout
        self._cloud_base_urls = dict(cloud_base_urls or {})

    # ---- LAN discovery ---------------------------------------------------
    async def discover(self, mac: str) -> str | None:
        """Broadcast the discovery probe a few times; the Station with ``mac`` answers with its IP.

        Same exchange as the vendored ``async_discover``, but sent to every local network's
        broadcast address (a Windows PC often has virtual adapters besides the home network)
        and to the configured targets in tests.
        """
        loop = asyncio.get_running_loop()
        found: asyncio.Future[str] = loop.create_future()
        targets = self._discovery_targets if self._discovery_targets is not None else broadcast_targets()
        _LOGGER.info("Looking for station %s on the LAN (UDP %d to %s)", mac.lower(), self._discovery_port, ", ".join(targets))
        started = time.monotonic()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.bind(("", 0))
            transport, _ = await loop.create_datagram_endpoint(lambda: _DiscoveryProtocol(mac, found), sock=sock)
        except OSError as e:
            sock.close()
            _LOGGER.warning("Cannot look for station %s: %s", mac, e)
            return None
        probe = build_frame(1000, DISCOVERY_PROBE_CMD)
        try:
            for _ in range(3):  # UDP gets lost: send the probe again a couple of times
                for target in targets:
                    try:
                        transport.sendto(probe, (target, self._discovery_port))
                    except OSError as e:  # e.g. a network that just went away
                        _LOGGER.debug("discovery probe to %s failed: %s", target, e)
                with contextlib.suppress(TimeoutError):
                    host = await asyncio.wait_for(asyncio.shield(found), self._discovery_timeout / 3)
                    _LOGGER.info("Found station %s at %s (%.1f s)", mac.lower(), host, time.monotonic() - started)
                    return host
            _LOGGER.warning(
                "Station %s did not answer the discovery probe within %.0f s. It must be on, on the same "
                "network, and the firewall must let UDP replies from port %d in.",
                mac.lower(),
                self._discovery_timeout,
                self._discovery_port,
            )
            return None
        finally:
            transport.close()

    # ---- link ------------------------------------------------------------
    async def open_link(self, station: StationRef) -> LanLink:
        """Handshake with the Station, start listening, then subscribe and read everything."""
        manifest = resolve_manifest(station.product_key) if station.product_key else None
        read_tags = manifest.read_tag_ids() if manifest is not None else None
        where = f"{station.host}:{self._control_port}"
        _LOGGER.info("Connecting to station %s at %s", station.id, where)
        started = time.monotonic()
        link = LanLink(station.id, where)
        try:
            conn = OukitelConnection(
                station.host, station.key, on_report=link.deliver, port=self._control_port, read_tags=read_tags
            )
        except ValueError as e:  # not base64: no Station takes it
            raise StationKeyRejectedError(f"the key of station {station.id} is malformed") from e
        try:
            await conn.connect()
        except OukitelAuthError as e:
            _LOGGER.warning("Station %s at %s refused its key (%s)", station.id, where, e)
            raise StationKeyRejectedError(f"station {station.id} refused its key: {e}") from None
        except OukitelError as e:
            _LOGGER.warning("Cannot connect to station %s at %s: %s", station.id, where, e)
            raise StationUnreachableError(f"no Station answered at {where}: {e}") from None
        if _cancel_requested():
            await conn.close()
            raise asyncio.CancelledError
        _LOGGER.info("Station %s at %s: handshake OK (%.1f s)", station.id, where, time.monotonic() - started)
        await link.start(conn)  # the reader runs before subscribing, as upstream does
        return link

    # ---- Cloud Account ---------------------------------------------------
    async def login(self, region: str, email: str, password: str) -> list[CloudStation]:
        async def run(cloud: OukitelCloud) -> list[CloudStation]:
            devices = await cloud.get_devices()
            stations = []
            for device in devices:
                pk, dk = str(device["productKey"]), str(device["deviceKey"]).lower()
                stations.append(
                    CloudStation(
                        id=dk,
                        name=str(device.get("deviceName") or device.get("productName") or dk),
                        product_key=pk,
                        key=await self._current_key(cloud, pk, dk, fallback=str(device["authKey"])),
                        mac=dk,
                    )
                )
            _LOGGER.info(
                "Cloud Account (%s): %d Station(s): %s",
                region,
                len(stations),
                ", ".join(f"{s.name!r} (model {s.product_key}, MAC {s.mac})" for s in stations) or "none",
            )
            return stations

        return await self._with_cloud("log in to the Cloud Account", region, email, password, run)

    async def fetch_key(self, region: str, email: str, password: str, station: StationRef) -> str:
        async def run(cloud: OukitelCloud) -> str:
            key = await cloud.regenerate_auth_key(station.product_key, station.mac)
            _LOGGER.info("Cloud Account: fetched the current key of station %s", station.id)
            return key

        return await self._with_cloud(f"fetch the key of station {station.id}", region, email, password, run)

    async def cloud_readings(self, region: str, email: str, password: str, station: StationRef) -> Readings:
        async def run(cloud: OukitelCloud) -> Readings:
            shadow = await cloud.get_business_attributes(station.product_key, station.mac)
            manifest = resolve_manifest(station.product_key) if station.product_key else None
            cloud_only = manifest.cloud_only_tags() if manifest is not None else ()
            return {tag: value for tag, value in shadow.items() if tag in cloud_only}

        return await self._with_cloud(
            f"fetch cloud-only Readings of station {station.id}", region, email, password, run
        )

    async def _current_key(self, cloud: OukitelCloud, pk: str, dk: str, *, fallback: str) -> str:
        try:
            return await cloud.regenerate_auth_key(pk, dk)
        except OukitelCloudAuthError:
            raise
        except OukitelCloudError as e:
            _LOGGER.warning("Cloud Account: no current key for station %s (%s); using the listed one", dk, e)
            return fallback

    async def _with_cloud(
        self,
        what: str,
        region: str,
        email: str,
        password: str,
        run: Callable[[OukitelCloud], Awaitable[T]],
    ) -> T:
        """Log in to the Cloud Account and ``run`` requests with it; maps the cloud's errors."""
        try:
            async with aiohttp.ClientSession() as session:
                cloud = _Cloud(session, region, self._cloud_base_urls.get(region))
                await cloud.login(email, password)
                _LOGGER.debug("Cloud Account (%s): logged in", region)
                return await run(cloud)
        except OukitelCloudAuthError as e:
            _LOGGER.warning("Cannot %s: the cloud rejected the login (%s)", what, e)
            raise CloudAuthError(str(e)) from None
        except OukitelCloudError as e:
            _LOGGER.warning("Cannot %s: %s", what, e)
            raise CloudUnavailableError(str(e)) from None
        except aiohttp.ClientError as e:  # the vendored client maps these; belt and braces
            _LOGGER.warning("Cannot %s: %s", what, e)
            raise CloudUnavailableError(str(e)) from None


class _Cloud(OukitelCloud):
    """The vendored cloud client, optionally at another address (tests)."""

    def __init__(self, session: aiohttp.ClientSession, region: str, base: str | None) -> None:
        super().__init__(session, region)
        self._base_override = base

    @property
    def base(self) -> str:
        return self._base_override or super().base


def broadcast_targets() -> list[str]:
    """Where the discovery probe goes: the vendored targets (global broadcast and the default
    network's /24) plus the /24 broadcast address of every other local IPv4 address."""
    targets = _broadcast_targets()
    with contextlib.suppress(OSError):
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = str(info[4][0])
            if not ip.startswith(("127.", "169.254.")):
                targets.append(ip.rsplit(".", 1)[0] + ".255")
    return list(dict.fromkeys(targets))


def _cancel_requested() -> bool:
    """Whether this task was cancelled although the last await returned normally.

    On Python 3.11 ``asyncio.wait_for`` (used by the vendored ``connect``) swallows a cancellation
    that arrives just as the awaited work completes. Without this check a supervisor stopped
    mid-connect would carry on with a fresh link and never stop.
    """
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0


_DROPPED = object()


class LanLink:
    """An open link to one Station over the vendored ``OukitelConnection``.

    The connection's reports (cmd20 pushes and replies to its periodic reads) are the Readings,
    struct tags as nested ``{subtag: value}``. The connection keeps itself alive (re-subscribes
    every 12 s); when its read loop ends (the Station closed the socket, or nothing arrived for
    90 s) the Readings iterator ends.
    """

    def __init__(self, station_id: str, where: str) -> None:
        self._station_id = station_id
        self._where = where
        self._conn: OukitelConnection | None = None
        self._listener: asyncio.Task[None] | None = None
        self._queue: asyncio.Queue[object] = asyncio.Queue()
        self._closed = False
        self._opened_at = time.monotonic()
        self._reports = 0
        self._quiet_warning: asyncio.TimerHandle | None = None

    async def start(self, conn: OukitelConnection) -> None:
        self._conn = conn
        self._listener = asyncio.create_task(conn.listen(), name=f"lan-link:{self._station_id}")
        self._listener.add_done_callback(self._listener_ended)
        try:
            await conn.subscribe_and_read()
        except OukitelError as e:
            await self.close()
            _LOGGER.warning("Station %s at %s: subscribing failed: %s", self._station_id, self._where, e)
            raise StationUnreachableError(f"station {self._station_id} dropped the link: {e}") from None
        except BaseException:  # cancelled: hang up rather than leave the read loop running
            await self.close()
            raise
        _LOGGER.info("Station %s at %s: subscribed to Telemetry", self._station_id, self._where)
        self._quiet_warning = asyncio.get_running_loop().call_later(NO_TELEMETRY_WARNING_S, self._warn_quiet)

    def deliver(self, report: dict[int, object]) -> None:
        """``on_report`` of the connection; runs on the event loop."""
        if self._closed:
            return
        self._reports += 1
        if self._reports == 1:
            _LOGGER.info(
                "Station %s: first Telemetry %.1f s after connecting (%d Readings)",
                self._station_id,
                time.monotonic() - self._opened_at,
                len(report),
            )
            if self._quiet_warning is not None:
                self._quiet_warning.cancel()
        self._queue.put_nowait(report)

    async def readings(self) -> AsyncIterator[Readings]:
        while True:
            item = await self._queue.get()
            if item is _DROPPED:
                self._queue.put_nowait(_DROPPED)  # every later reader ends too
                return
            yield item  # type: ignore[misc]

    async def write(self, tag: int, value: int | bool) -> None:
        conn = self._conn
        if self._closed or conn is None or self._listener is None or self._listener.done():
            raise StationUnreachableError(f"the link to station {self._station_id} is closed")
        try:
            await conn.async_set(tag, value, is_bool=isinstance(value, bool))
        except (OukitelError, AssertionError) as e:  # AssertionError: the socket went away meanwhile
            raise StationUnreachableError(f"could not send to station {self._station_id}: {e}") from None
        _LOGGER.info("Station %s: sent tag %d = %r", self._station_id, tag, value)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._quiet_warning is not None:
            self._quiet_warning.cancel()
        self._queue.put_nowait(_DROPPED)  # readers end right away
        if self._listener is not None:
            self._listener.cancel()
        if self._conn is not None:
            _LOGGER.info("Station %s: link closed (frames %s)", self._station_id, self._conn.stats())
            # Hanging up also ends a read loop that missed the cancel (on Python 3.11
            # asyncio.wait_for can swallow a cancellation that races a completed read).
            await self._conn.close()
        if self._listener is not None:
            await asyncio.wait({self._listener}, timeout=_LISTENER_STOP_S)

    def _listener_ended(self, task: asyncio.Task[None]) -> None:
        error = None if task.cancelled() else task.exception()  # always retrieve it
        if self._closed:
            return
        _LOGGER.warning(
            "Station %s at %s: link dropped after %.0f s (%s; frames %s)",
            self._station_id,
            self._where,
            time.monotonic() - self._opened_at,
            error or "stopped",
            self._conn.stats() if self._conn is not None else "",
        )
        if self._quiet_warning is not None:
            self._quiet_warning.cancel()
        self._queue.put_nowait(_DROPPED)

    def _warn_quiet(self) -> None:
        if self._closed or self._reports:
            return
        _LOGGER.warning(
            "Station %s: connected for %.0f s but no Telemetry yet (frames %s). A Station streams "
            "Telemetry only while it has internet access itself.",
            self._station_id,
            NO_TELEMETRY_WARNING_S,
            self._conn.stats() if self._conn is not None else "",
        )
