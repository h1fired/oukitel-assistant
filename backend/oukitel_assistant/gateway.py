"""Station gateway: the boundary between the dashboard and the outside world.

Everything that leaves the process goes through this interface. Implementations:
- ``SimulatedStation`` (``simulated.py``): in-memory, scriptable; demo mode and tests.
- LAN gateway (later): thin glue over the vendored ``oukitel_protocol``.

Later tickets extend it with the Cloud Account (login, cloud-only Readings), LAN discovery by
MAC, and writes on the link for Controls.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol

# A batch of Readings as the Station reports them: thing-model tag -> value.
# Struct tags (e.g. a Port's power and voltage) arrive as nested {subtag: value}.
Readings = dict[int, object]


@dataclass(frozen=True)
class StationRef:
    """What the dashboard knows about a Station before talking to it."""

    id: str
    name: str
    model: str
    host: str
    key: str
    product_key: str = "p11uve"  # identifies the Model (see models.py)


class StationLink(Protocol):
    """An open connection to one Station."""

    def readings(self) -> AsyncIterator[Readings]:
        """Telemetry as it arrives. The iterator ends when the link drops."""
        ...

    async def close(self) -> None: ...


class StationGateway(Protocol):
    async def open_link(self, station: StationRef) -> StationLink: ...
