"""Station gateway: the boundary between the dashboard and the outside world.

Everything that leaves the process goes through this interface. Implementations:
- ``SimulatedStation`` (``simulated.py``): in-memory, scriptable; demo mode and tests.
- ``LanGateway`` (``lan_gateway.py``): real Stations, thin glue over the vendored ``oukitel_protocol``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal, Protocol, TypeGuard, get_args

# Where a Cloud Account lives: the vendor cloud has one server per region.
Region = Literal["EU", "US", "CN"]
REGIONS: tuple[Region, ...] = get_args(Region)


def is_region(value: str) -> TypeGuard[Region]:
    return value in REGIONS


@dataclass(frozen=True)
class CloudAccount:
    """The owner's WonderFree login: where it lives and its credentials."""

    region: Region
    email: str
    password: str


# A batch of Readings as the Station reports them: thing-model tag -> value.
# Struct tags (e.g. a Port's power and voltage) arrive as nested {subtag: value}.
Readings = dict[int, object]


@dataclass(frozen=True)
class StationRef:
    """What the dashboard knows about a Station before talking to it."""

    id: str
    name: str
    model: str
    host: str  # last known LAN address
    key: str  # the Station's authKey, from the Cloud Account
    product_key: str = ""  # identifies the Model, e.g. "p11uve"
    mac: str = ""  # 12 lowercase hex digits; how the Station is found on the LAN


@dataclass(frozen=True)
class CloudStation:
    """A Station bound to the Cloud Account, as the vendor cloud lists it."""

    id: str
    name: str
    product_key: str
    key: str  # authKey (base64); a secret, never sent to the browser
    mac: str  # 12 lowercase hex digits (the cloud's deviceKey)


class GatewayError(Exception):
    """Something outside the process did not work out."""


class CloudAuthError(GatewayError):
    """The Cloud Account rejected the email/password (or the account is not in that region)."""


class CloudUnavailableError(GatewayError):
    """The vendor cloud could not be reached or answered nonsense."""


class StationUnreachableError(GatewayError):
    """No Station answered at that host, or it refused the key."""


class StationKeyRejectedError(StationUnreachableError):
    """The Station answered but refused the key (it changed, e.g. after the Station was re-bound)."""


class StationLink(Protocol):
    """An open connection to one Station."""

    def readings(self) -> AsyncIterator[Readings]:
        """Telemetry as it arrives. The iterator ends when the link drops."""
        ...

    async def write(self, tag: int, value: int | bool) -> None:
        """Send a new value for a writable thing-model tag (bool for BOOL tags, int otherwise).

        Returns once the write is sent, NOT when it is applied: a Station acknowledges writes
        it then ignores (one without internet access does exactly that). A Station that
        applies a write reports the new value in its Telemetry; the supervisor confirms
        Controls that way, so an implementation must not report the value itself (no
        optimistic echo). Raises StationUnreachableError when the write cannot be sent.
        """
        ...

    async def close(self) -> None: ...


class StationGateway(Protocol):
    async def login(self, account: CloudAccount) -> list[CloudStation]:
        """Log in to the Cloud Account; returns the Stations bound to it.

        Raises CloudAuthError or CloudUnavailableError.
        """
        ...

    async def cloud_readings(self, account: CloudAccount, station: StationRef) -> Readings:
        """Fetch the Readings ``station`` reports only to the vendor cloud (its cloud shadow).

        Returns just the cloud-only tags (temperature, the output-voltage setting) the cloud has.
        Raises CloudAuthError or CloudUnavailableError.
        """
        ...

    async def fetch_key(self, account: CloudAccount, station: StationRef) -> str:
        """Log in to the Cloud Account and get ``station``'s current key from the cloud.

        Raises CloudAuthError or CloudUnavailableError.
        """
        ...

    async def discover(self, mac: str) -> str | None:
        """Find a Station on the LAN by MAC; returns its host, or None when nothing answers."""
        ...

    async def open_link(self, station: StationRef) -> StationLink:
        """Connect to a Station at ``station.host``.

        Raises StationKeyRejectedError when it refuses ``station.key``, otherwise
        StationUnreachableError.
        """
        ...
