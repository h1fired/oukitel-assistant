"""LAN gateway: the real Station gateway, against a fake home network on 127.0.0.1.

The fake cloud, discovery responder and Station speak the real wire formats (see ``fake_lan``),
so these tests cover the glue between the Station gateway interface and the vendored protocol
and cloud client, not the protocol internals (the vendored upstream tests cover those).
"""

from __future__ import annotations

import socket

import anyio
import pytest
from fake_lan import AUTH_KEY, MAC, PRODUCT_KEY, TELEMETRY, FakeHome

from oukitel_assistant.gateway import (
    CloudAccount,
    CloudAuthError,
    CloudStation,
    CloudUnavailableError,
    StationKeyRejectedError,
    StationRef,
    StationUnreachableError,
)
from oukitel_assistant.lan_gateway import LanGateway
from oukitel_assistant.tags import AC_SWITCH, DC_SWITCH, LED_MODE, OUTPUT_VOLTAGE, TEMPERATURE

pytestmark = pytest.mark.anyio


def gateway_for(home: FakeHome, **overrides) -> LanGateway:
    options = dict(
        cloud_base_urls=home.cloud_urls(),
        control_port=home.control_port,
        discovery_port=home.discovery_port,
        discovery_targets=[home.host],
        discovery_timeout=0.6,
    )
    return LanGateway(**{**options, **overrides})


def account(home: FakeHome, *, password: str | None = None) -> CloudAccount:
    return CloudAccount(region="EU", email=home.email, password=password or home.password)


def station_ref(home: FakeHome, **overrides) -> StationRef:
    fields = dict(
        id=MAC, name="P1000E Plus", model="P1000E/P1500E Plus", host=home.host, key=home.key,
        product_key=PRODUCT_KEY, mac=MAC,
    )
    return StationRef(**{**fields, **overrides})


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def test_login_lists_the_stations_with_the_key_they_accept(home):
    stations = await gateway_for(home).login(account(home))

    # the stale key userDeviceList still lists is replaced by the Station's current one
    assert stations == [CloudStation(id=MAC, name="P1000E Plus", product_key=PRODUCT_KEY, key=AUTH_KEY, mac=MAC)]


async def test_login_with_a_wrong_password_is_a_cloud_auth_error(home):
    with pytest.raises(CloudAuthError):
        await gateway_for(home).login(account(home, password="wrong"))


async def test_login_falls_back_to_the_listed_key_when_the_cloud_has_no_current_one(home):
    home.regenerate_works = False

    [station] = await gateway_for(home).login(account(home))

    assert station.key == home.listed_key


async def test_an_unreachable_cloud_is_reported_as_unavailable(home):
    closed = gateway_for(home, cloud_base_urls={"EU": "http://127.0.0.1:9"})

    with pytest.raises(CloudUnavailableError):
        await closed.login(account(home))


async def test_fetch_key_gets_the_key_the_station_currently_accepts(home):
    home.key = "bmV3LWtleS0wMTIzNDU2Nw=="

    assert await gateway_for(home).fetch_key(account(home), station_ref(home)) == home.key


async def test_fetch_key_with_a_wrong_password_is_a_cloud_auth_error(home):
    with pytest.raises(CloudAuthError):
        await gateway_for(home).fetch_key(account(home, password="wrong"), station_ref(home))


async def test_cloud_readings_are_only_the_cloud_only_tags(home):
    readings = await gateway_for(home).cloud_readings(account(home), station_ref(home))

    assert readings == {TEMPERATURE: 27, OUTPUT_VOLTAGE: 230}


async def test_cloud_readings_with_a_wrong_password_are_a_cloud_auth_error(home):
    with pytest.raises(CloudAuthError):
        await gateway_for(home).cloud_readings(account(home, password="wrong"), station_ref(home))


async def test_discover_finds_the_station_by_mac(home):
    assert await gateway_for(home).discover(MAC) == home.host


async def test_discover_matches_the_mac_whatever_its_case(home):
    assert await gateway_for(home).discover(MAC.upper()) == home.host


async def test_discover_returns_none_when_no_station_with_that_mac_answers(home):
    gateway = gateway_for(home)

    assert await gateway.discover("0123456789ab") is None
    home.discoverable = False
    assert await gateway.discover(MAC) is None


async def next_readings(link, timeout: float = 5.0) -> dict:
    with anyio.fail_after(timeout):
        return await anext(aiter(link.readings()))


async def test_a_link_streams_the_stations_telemetry(home):
    link = await gateway_for(home).open_link(station_ref(home))
    try:
        # the Station's answer to the first read (the captured reference reply)
        assert await next_readings(link) == TELEMETRY

        home.push({1: 96, 5: 160, 6: {2: 150, 3: 230}, 8: {2: 0, 5: 10}})
        assert await next_readings(link) == {1: 96, 5: 160, 6: {2: 150, 3: 230}, 8: {2: 0, 5: 10}}
    finally:
        await link.close()


async def test_a_station_that_refuses_the_key_is_a_rejected_key(home):
    with pytest.raises(StationKeyRejectedError):
        await gateway_for(home).open_link(station_ref(home, key="b3RoZXIta2V5LTAxMjM0NQ=="))


async def test_nothing_listening_at_the_host_is_an_unreachable_station(home):
    with pytest.raises(StationUnreachableError) as caught:
        await gateway_for(home, control_port=free_port()).open_link(station_ref(home))
    assert not isinstance(caught.value, StationKeyRejectedError)


async def test_writes_are_sent_as_the_tags_type_and_not_echoed_by_the_link(home):
    home.applies_writes = False  # acknowledged but not applied, like a Station without internet
    link = await gateway_for(home).open_link(station_ref(home))
    try:
        await next_readings(link)

        await link.write(AC_SWITCH, False)
        await link.write(LED_MODE, 3)

        writes = await anyio.to_thread.run_sync(home.wait_for_writes, 2)
        assert writes == [{AC_SWITCH: False}, {LED_MODE: 3}]
        assert [type(v) for w in writes for v in w.values()] == [bool, int]  # TTLV bool vs number
        with pytest.raises(TimeoutError):  # nothing reports the value but the Station
            await next_readings(link, timeout=0.5)
    finally:
        await link.close()


async def test_an_applied_write_shows_up_in_the_telemetry(home):
    link = await gateway_for(home).open_link(station_ref(home))
    try:
        await next_readings(link)

        await link.write(DC_SWITCH, True)

        assert await next_readings(link) == {DC_SWITCH: True}
    finally:
        await link.close()


async def test_the_readings_end_when_the_station_drops_the_link(home):
    link = await gateway_for(home).open_link(station_ref(home))
    try:
        await next_readings(link)

        home.drop_links()

        with anyio.fail_after(5):
            assert [r async for r in link.readings()] == []
        with pytest.raises(StationUnreachableError):
            await link.write(AC_SWITCH, True)
    finally:
        await link.close()


async def test_closing_a_link_ends_its_readings_and_hangs_up(home):
    link = await gateway_for(home).open_link(station_ref(home))
    await next_readings(link)

    await link.close()

    with anyio.fail_after(5):
        assert [r async for r in link.readings()] == []
    with pytest.raises(StationUnreachableError):
        await link.write(AC_SWITCH, True)
    with anyio.fail_after(5):
        while home.sessions:
            await anyio.sleep(0.01)
