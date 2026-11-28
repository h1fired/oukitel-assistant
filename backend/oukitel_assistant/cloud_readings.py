"""Cloud-only Readings poller: fetches what a Station reports only to the vendor cloud.

Temperature and the output-voltage setting never arrive over the LAN. This small collaborator
of the Station supervisor fetches them through the Station gateway with the stored Cloud
Account, right away and then every ``POLL_INTERVAL_S``, and hands each outcome to the
supervisor. A failed fetch never touches the LAN link: it is logged and tried again next round.
The supervisor only runs a poller when the Station's preference allows cloud fetching.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from .clock import Clock
from .gateway import GatewayError, Readings, StationGateway, StationRef
from .models import model_for
from .settings import CloudAccount

_LOGGER = logging.getLogger(__name__)

POLL_INTERVAL_S = 300.0


class CloudReadingsPoller:
    def __init__(
        self,
        gateway: StationGateway,
        clock: Clock,
        cloud_account: Callable[[], CloudAccount | None],
    ) -> None:
        self._gateway = gateway
        self._clock = clock
        self._cloud_account = cloud_account  # read on every fetch, so new credentials apply

    async def run(
        self,
        station: StationRef,
        on_readings: Callable[[Readings], None],
        on_failure: Callable[[], None],
    ) -> None:
        """Poll until cancelled: ``on_readings`` with each fetch's cloud-only Readings,
        ``on_failure`` when a fetch did not work out."""
        while True:
            readings = await self._fetch(station)
            if readings is None:
                on_failure()
            else:
                on_readings(readings)
            await self._clock.sleep(POLL_INTERVAL_S)

    async def _fetch(self, station: StationRef) -> Readings | None:
        account = self._cloud_account()
        if account is None:
            return None
        try:
            shadow = await self._gateway.cloud_readings(account.region, account.email, account.password, station)
        except GatewayError as e:
            _LOGGER.warning("cloud-only Readings for station %s: %s", station.id, e)
            return None
        except Exception:  # never let the cloud take the poller down
            _LOGGER.exception("cloud-only Readings for station %s failed", station.id)
            return None
        cloud_only = model_for(station.product_key).cloud_only_tags()
        return {tag: value for tag, value in shadow.items() if tag in cloud_only}
