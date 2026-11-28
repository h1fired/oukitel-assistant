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
from oukitel_protocol.discovery import _broadcast_targets, _DiscoveryProtocol
from oukitel_protocol.product import resolve_manifest
from oukitel_protocol.protocol import OukitelAuthError, OukitelConnection, OukitelError, build_frame

from . import tags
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
            return {tag: value for tag, value in shadow.items() if tag in tags.CLOUD_ONLY}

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
