"""Reconnector: gets the link to a Station (back) up, however long it takes.

Used by the Station supervisor whenever it has no link: on start and after every drop. When
nothing answers at the Station's host, it looks for the Station on the LAN by MAC; if it turns
up at another address, that address is remembered in the Station registry and tried at once.
When the Station refuses its key, it asks the Cloud Account for the current one, at most once per
outage; a new key is remembered and tried at once. If the cloud rejects the stored credentials or
only has the refused key, the owner has to sign in again ("needs-login"): the link is still
retried with the key at hand, but the cloud is left alone until ``credentials_changed``.

Otherwise each failed attempt is followed by a growing pause (``retry_delay``). A link that
dropped soon after it opened counts as a failure too, so a flapping Station backs off instead of
being hammered. Progress is reported as a ``Reconnect`` so the snapshot can show it.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import replace
from typing import Protocol

from .clock import Clock
from .gateway import (
    CloudAuthError,
    GatewayError,
    StationGateway,
    StationKeyRejectedError,
    StationLink,
    StationRef,
    StationUnreachableError,
)
from .settings import CloudAccount
from .snapshot import Reconnect, ReconnectPhase

_LOGGER = logging.getLogger(__name__)

# Pause after the 1st, 2nd, ... failed attempt in a row; the last one repeats.
RETRY_DELAYS_S = (2.0, 4.0, 8.0, 16.0, 32.0, 60.0)
# A link that stayed up this long was healthy: after it drops, the next attempt is immediate.
STABLE_LINK_S = 60.0


def retry_delay(failures: int) -> float:
    """The pause after ``failures`` (>= 1) failed attempts in a row."""
    return RETRY_DELAYS_S[min(failures, len(RETRY_DELAYS_S)) - 1]


class StationRegistry(Protocol):
    """Where what the Reconnector learns about a Station is remembered (the Settings store)."""

    def set_station_host(self, station_id: str, host: str) -> None: ...

    def set_station_key(self, station_id: str, key: str) -> None: ...

    def cloud_account(self) -> CloudAccount | None: ...


class Reconnector:
    def __init__(
        self,
        gateway: StationGateway,
        registry: StationRegistry,
        clock: Clock,
        report: Callable[[Reconnect], None],
    ) -> None:
        self._gateway = gateway
        self._registry = registry
        self._clock = clock
        self._report = report
        self._failures = 0
        self._connected_at: float | None = None
        self._key_refreshed = False  # the cloud was asked for a key during this outage
        self._needs_login = False
        self._credentials_changed = asyncio.Event()

    def credentials_changed(self) -> None:
        """New Cloud Account credentials were saved: ask the cloud again, and try right away."""
        self._key_refreshed = False
        self._needs_login = False
        self._credentials_changed.set()

    async def connect(self, station: StationRef) -> tuple[StationRef, StationLink]:
        """Open a link to ``station``, retrying until it works.

        Returns the link and the Station as it was reached in the end.
        """
        if self._connected_at is not None:
            lasted = self._clock.now() - self._connected_at
            self._failures = 0 if lasted >= STABLE_LINK_S else self._failures + 1
            self._connected_at = None
        if self._failures:
            await self._pause()
        while True:
            self._credentials_changed.clear()
            self._report(Reconnect("needs-login" if self._needs_login else "connecting"))
            try:
                link = await self._gateway.open_link(station)
            except asyncio.CancelledError:
                raise
            except StationKeyRejectedError:
                _LOGGER.info("station %s refused its key", station.id)
                refreshed = await self._refresh_key(station)
                if refreshed is not None:
                    station = refreshed
                    continue
            except StationUnreachableError as e:
                _LOGGER.info("station %s: nothing answers at %s (%s)", station.id, station.host, e)
                moved = await self._rediscover(station)
                if moved is not None:
                    station = moved
                    continue
            except Exception as e:  # noqa: BLE001 - whatever went wrong, try again later
                _LOGGER.warning("station %s: cannot connect (%s)", station.id, e)
            else:
                self._connected_at = self._clock.now()
                self._key_refreshed = self._needs_login = False
                return station, link
            self._failures += 1
            await self._pause()

    async def _rediscover(self, station: StationRef) -> StationRef | None:
        """The Station at its new address, if it is on the LAN somewhere else; else None."""
        if not station.mac:
            return None
        try:
            host = await self._gateway.discover(station.mac)
        except GatewayError as e:
            _LOGGER.info("station %s: discovery failed (%s)", station.id, e)
            return None
        if host is None or host == station.host:
            return None
        _LOGGER.info("station %s: found at %s (was %s)", station.id, host, station.host)
        self._registry.set_station_host(station.id, host)
        return replace(station, host=host)

    async def _refresh_key(self, station: StationRef) -> StationRef | None:
        """The Station with a new key from the Cloud Account, if that gives one; else None."""
        if self._key_refreshed or self._needs_login:
            self._needs_login = True
            return None
        account = self._registry.cloud_account()
        if account is None:
            self._needs_login = True
            return None
        try:
            key = await self._gateway.fetch_key(account.region, account.email, account.password, station)
        except CloudAuthError as e:
            _LOGGER.warning("station %s: the Cloud Account rejected the stored login (%s)", station.id, e)
            self._needs_login = True
            return None
        except GatewayError as e:  # the cloud is down: ask again after the pause
            _LOGGER.warning("station %s: cannot refresh the key (%s)", station.id, e)
            return None
        self._key_refreshed = True
        if key == station.key:
            _LOGGER.warning("station %s: the cloud only has the key the Station refuses", station.id)
            self._needs_login = True
            return None
        _LOGGER.info("station %s: got a new key from the Cloud Account", station.id)
        self._registry.set_station_key(station.id, key)
        return replace(station, key=key)

    async def _pause(self) -> None:
        """Wait before the next attempt; new credentials cut the wait short."""
        delay = retry_delay(self._failures)
        phase: ReconnectPhase = "needs-login" if self._needs_login else "waiting"
        self._report(Reconnect(phase, retry_at=self._clock.now() + delay))
        sleep = asyncio.ensure_future(self._clock.sleep(delay))
        woken = asyncio.ensure_future(self._credentials_changed.wait())
        try:
            await asyncio.wait((sleep, woken), return_when=asyncio.FIRST_COMPLETED)
        finally:
            sleep.cancel()
            woken.cancel()
