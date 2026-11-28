"""LAN gateway: the real Station gateway, against a fake home network on 127.0.0.1.

The fake cloud, discovery responder and Station speak the real wire formats (see ``fake_lan``),
so these tests cover the glue between the Station gateway interface and the vendored protocol
and cloud client, not the protocol internals (the vendored upstream tests cover those).
"""

from __future__ import annotations

import pytest
from fake_lan import AUTH_KEY, MAC, PRODUCT_KEY, FakeHome

from oukitel_assistant.gateway import CloudAuthError, CloudStation, CloudUnavailableError, StationRef
from oukitel_assistant.lan_gateway import LanGateway
from oukitel_assistant.tags import OUTPUT_VOLTAGE, TEMPERATURE

pytestmark = pytest.mark.anyio


@pytest.fixture
def home():
    home = FakeHome().start()
    yield home
    home.stop()


def gateway_for(home: FakeHome, **overrides) -> LanGateway:
    options = dict(
        cloud_base_urls=home.cloud_urls(),
        control_port=home.control_port,
        discovery_port=home.discovery_port,
        discovery_targets=[home.host],
        discovery_timeout=0.6,
    )
    return LanGateway(**{**options, **overrides})


def station_ref(home: FakeHome, **overrides) -> StationRef:
    fields = dict(
        id=MAC, name="P1000E Plus", model="P1000E/P1500E Plus", host=home.host, key=home.key,
        product_key=PRODUCT_KEY, mac=MAC,
    )
    return StationRef(**{**fields, **overrides})


async def test_login_lists_the_stations_with_the_key_they_accept(home):
    stations = await gateway_for(home).login("EU", home.email, home.password)

    # the stale key userDeviceList still lists is replaced by the Station's current one
    assert stations == [CloudStation(id=MAC, name="P1000E Plus", product_key=PRODUCT_KEY, key=AUTH_KEY, mac=MAC)]


async def test_login_with_a_wrong_password_is_a_cloud_auth_error(home):
    with pytest.raises(CloudAuthError):
        await gateway_for(home).login("EU", home.email, "wrong")


async def test_login_falls_back_to_the_listed_key_when_the_cloud_has_no_current_one(home):
    home.regenerate_works = False

    [station] = await gateway_for(home).login("EU", home.email, home.password)

    assert station.key == home.listed_key


async def test_an_unreachable_cloud_is_reported_as_unavailable(home):
    closed = gateway_for(home, cloud_base_urls={"EU": "http://127.0.0.1:9"})

    with pytest.raises(CloudUnavailableError):
        await closed.login("EU", home.email, home.password)


async def test_fetch_key_gets_the_key_the_station_currently_accepts(home):
    home.key = "bmV3LWtleS0wMTIzNDU2Nw=="

    assert await gateway_for(home).fetch_key("EU", home.email, home.password, station_ref(home)) == home.key


async def test_fetch_key_with_a_wrong_password_is_a_cloud_auth_error(home):
    with pytest.raises(CloudAuthError):
        await gateway_for(home).fetch_key("EU", home.email, "wrong", station_ref(home))


async def test_cloud_readings_are_only_the_cloud_only_tags(home):
    readings = await gateway_for(home).cloud_readings("EU", home.email, home.password, station_ref(home))

    assert readings == {TEMPERATURE: 27, OUTPUT_VOLTAGE: 230}


async def test_cloud_readings_with_a_wrong_password_are_a_cloud_auth_error(home):
    with pytest.raises(CloudAuthError):
        await gateway_for(home).cloud_readings("EU", home.email, "wrong", station_ref(home))


async def test_discover_finds_the_station_by_mac(home):
    assert await gateway_for(home).discover(MAC) == home.host


async def test_discover_matches_the_mac_whatever_its_case(home):
    assert await gateway_for(home).discover(MAC.upper()) == home.host


async def test_discover_returns_none_when_no_station_with_that_mac_answers(home):
    gateway = gateway_for(home)

    assert await gateway.discover("0123456789ab") is None
    home.discoverable = False
    assert await gateway.discover(MAC) is None
