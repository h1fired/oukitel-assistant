"""Reconnector: gets the link to a Station (back) up, however long it takes.

Used by the Station supervisor whenever it has no link: on start and after every drop. Each
failed attempt is followed by a growing pause (``retry_delay``). A link that dropped soon after
it opened counts as a failure too, so a flapping Station backs off instead of being hammered.
Progress is reported as a ``Reconnect`` so the snapshot can show it.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

from .clock import Clock
from .gateway import StationGateway, StationLink, StationRef
from .snapshot import Reconnect

_LOGGER = logging.getLogger(__name__)

# Pause after the 1st, 2nd, ... failed attempt in a row; the last one repeats.
RETRY_DELAYS_S = (2.0, 4.0, 8.0, 16.0, 32.0, 60.0)
# A link that stayed up this long was healthy: after it drops, the next attempt is immediate.
STABLE_LINK_S = 60.0


def retry_delay(failures: int) -> float:
    """The pause after ``failures`` (>= 1) failed attempts in a row."""
    return RETRY_DELAYS_S[min(failures, len(RETRY_DELAYS_S)) - 1]


class Reconnector:
    def __init__(self, gateway: StationGateway, clock: Clock, report: Callable[[Reconnect], None]) -> None:
        self._gateway = gateway
        self._clock = clock
        self._report = report
        self._failures = 0
        self._connected_at: float | None = None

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
            self._report(Reconnect("connecting"))
            try:
                link = await self._gateway.open_link(station)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - whatever went wrong, try again later
                _LOGGER.info("station %s: cannot connect (%s)", station.id, e)
            else:
                self._connected_at = self._clock.now()
                return station, link
            self._failures += 1
            await self._pause()

    async def _pause(self) -> None:
        delay = retry_delay(self._failures)
        self._report(Reconnect("waiting", retry_at=self._clock.now() + delay))
        await self._clock.sleep(delay)
