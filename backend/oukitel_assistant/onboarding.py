"""Onboarding: from a Cloud Account login to a registered, connected Station.

1. ``cloud_login``: log in to the Cloud Account, remember it, list its Stations.
2. ``add_station``: pick one of them (implicit when there is only one), find it on the LAN by
   MAC unless a host is given, check that it answers, register it and start supervising it.

Calling ``add_station`` again for the same Station updates it (e.g. a new friendly name).
Later, ``change_cloud_account`` replaces the stored Cloud Account (from the settings panel).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from .gateway import (
    CloudAuthError,
    CloudStation,
    CloudUnavailableError,
    StationGateway,
    StationRef,
    StationUnreachableError,
)
from .models import model_name
from .settings import CloudAccount, SettingsStore

REGIONS = ("EU", "US", "CN")

_TELEMETRY_HINT = (
    "The Station must be switched on, on the same network as this computer, "
    "and also have internet access to stream Telemetry."
)


class OnboardingError(Exception):
    """A problem the user can act on. ``code`` is stable; ``message`` is English fallback text."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class Onboarding:
    def __init__(
        self,
        gateway: StationGateway,
        settings: SettingsStore,
        supervise: Callable[[StationRef], Awaitable[None]],
    ) -> None:
        self._gateway = gateway
        self._settings = settings
        self._supervise = supervise
        self._cloud_stations: list[CloudStation] | None = None

    async def cloud_login(self, region: str, email: str, password: str) -> list[CloudStation]:
        account = CloudAccount(region=region, email=email, password=password)
        stations = await self._login(account)
        self._settings.save_cloud_account(account)  # kept to refresh the Station key later
        return stations

    async def change_cloud_account(
        self, region: str, email: str, password: str, registered: list[StationRef]
    ) -> CloudAccount:
        """Check new credentials by logging in and store them, as long as the account still holds
        every ``registered`` Station (otherwise their keys could no longer be refreshed)."""
        account = CloudAccount(region=region, email=email, password=password)
        on_account = {s.id for s in await self._login(account)}
        missing = [s.name for s in registered if s.id not in on_account]
        if missing:
            raise OnboardingError(
                409,
                "station-not-on-account",
                f"{', '.join(missing)} is not on this Cloud Account. Sign in with the account it is bound to.",
            )
        self._settings.save_cloud_account(account)
        return account

    async def add_station(self, station_id: str | None, name: str | None, host: str | None) -> StationRef:
        cloud = self._pick(self._known_cloud_stations(), station_id)
        host = host.strip() if host else None
        if not host:
            host = await self._gateway.discover(cloud.mac)
            if host is None:
                raise OnboardingError(
                    404, "station-not-found", f"Couldn't find {cloud.name} on your network. {_TELEMETRY_HINT}"
                )
        station = StationRef(
            id=cloud.id,
            name=(name or "").strip() or cloud.name,
            model=model_name(cloud.product_key),
            host=host,
            key=cloud.key,
            product_key=cloud.product_key,
            mac=cloud.mac,
        )
        try:
            probe = await self._gateway.open_link(station)
        except StationUnreachableError:
            raise OnboardingError(
                502, "station-unreachable", f"No Station answered at {host}. {_TELEMETRY_HINT}"
            ) from None
        await probe.close()
        self._settings.save_station(station)
        await self._supervise(station)
        return station

    async def _login(self, account: CloudAccount) -> list[CloudStation]:
        if account.region not in REGIONS:
            raise OnboardingError(422, "unknown-region", f"Region must be one of {', '.join(REGIONS)}.")
        try:
            stations = await self._gateway.login(account.region, account.email, account.password)
        except CloudAuthError:
            raise OnboardingError(
                401,
                "wrong-credentials",
                "The WonderFree email or password is wrong, or the account is in another region.",
            ) from None
        except CloudUnavailableError:
            raise OnboardingError(
                502, "cloud-unavailable", "Couldn't reach the WonderFree cloud. Check the internet connection."
            ) from None
        self._cloud_stations = stations
        return stations

    def _known_cloud_stations(self) -> list[CloudStation]:
        if self._cloud_stations is None:  # e.g. the app restarted in the middle of the wizard
            raise OnboardingError(409, "not-logged-in", "Log in to the Cloud Account first.")
        return self._cloud_stations

    @staticmethod
    def _pick(stations: list[CloudStation], station_id: str | None) -> CloudStation:
        if station_id is None:
            if len(stations) == 1:
                return stations[0]
            raise OnboardingError(422, "choose-station", "Choose which Station to connect.")
        for station in stations:
            if station.id == station_id:
                return station
        raise OnboardingError(404, "unknown-station", "That Station is not on the Cloud Account.")
