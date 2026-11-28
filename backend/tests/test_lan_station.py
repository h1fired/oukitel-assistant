"""The app in normal mode: wired with the LAN gateway, against a fake home network on 127.0.0.1.

The same API the frontend uses: onboard with the Cloud Account, find the Station on the LAN,
watch its live Telemetry and switch a Port, all over the real wire protocols (see ``fake_lan``).
"""

from __future__ import annotations

import pytest
from conftest import START, next_snapshot, online
from fake_lan import MAC, FakeHome
from fastapi.testclient import TestClient

from oukitel_assistant.app import create_app
from oukitel_assistant.cli import make_app, parse_args
from oukitel_assistant.clock import FakeClock
from oukitel_assistant.lan_gateway import LanGateway
from oukitel_assistant.tags import AC_DATA, AC_SWITCH, BATTERY, TOTAL_OUTPUT_POWER


@pytest.fixture
def home():
    home = FakeHome().start()
    yield home
    home.stop()


@pytest.fixture
def client(home, tmp_path):
    gateway = LanGateway(
        cloud_base_urls=home.cloud_urls(),
        control_port=home.control_port,
        discovery_port=home.discovery_port,
        discovery_targets=[home.host],
        discovery_timeout=0.6,
    )
    app = create_app(gateway=gateway, clock=FakeClock(START), db_path=tmp_path / "test.sqlite")
    with TestClient(app) as client:
        yield client


def test_onboarding_finds_the_real_station_and_shows_its_live_telemetry(home, client):
    login = client.post(
        "/api/onboarding/cloud-login", json={"region": "EU", "email": home.email, "password": home.password}
    )
    assert login.status_code == 200, login.text
    assert login.json()["stations"] == [{"id": MAC, "name": "P1000E Plus", "model": "P1000E/P1500E Plus"}]

    added = client.post("/api/onboarding/station", json={"name": "Living room"})
    assert added.status_code == 200, added.text
    assert added.json()["station"]["host"] == home.host  # found by MAC on the LAN

    with client.websocket_connect("/ws") as ws:
        snap = next_snapshot(ws, lambda s: online(s) and s["battery"] == 97)  # the reference reply
        assert snap["name"] == "Living room"

        home.push({BATTERY: 96, TOTAL_OUTPUT_POWER: 152, AC_DATA: {2: 150, 3: 230}, AC_SWITCH: True})
        snap = next_snapshot(ws, lambda s: s["battery"] == 96)
        ac = next(p for p in snap["ports"] if p["id"] == "ac")
        assert (ac["watts"], ac["volts"], ac["on"]) == (150, 230, True)
        assert snap["outputW"] == 152

    switched = client.post(f"/api/stations/{MAC}/controls", json={"control": "acPort", "value": False, "confirmed": True})
    assert switched.status_code == 200, switched.text
    assert switched.json()["confirmed"] is True  # the Station echoed the new value
    assert {AC_SWITCH: False} in home.writes


def test_a_station_not_on_the_lan_cannot_be_onboarded_without_its_address(home, client):
    home.discoverable = False
    client.post("/api/onboarding/cloud-login", json={"region": "EU", "email": home.email, "password": home.password})

    added = client.post("/api/onboarding/station", json={})

    assert added.status_code == 404
    assert added.json()["detail"]["code"] == "station-not-found"

    by_address = client.post("/api/onboarding/station", json={"host": home.host})
    assert by_address.status_code == 200, by_address.text


def test_normal_mode_runs_on_the_lan_gateway_and_demo_mode_on_the_simulated_station(tmp_path):
    with TestClient(make_app(parse_args(["--data-dir", str(tmp_path)]))) as client:
        assert client.get("/api/app").json()["demo"] is False
        assert client.get("/api/demo").status_code == 404

    with TestClient(make_app(parse_args(["--demo", "--data-dir", str(tmp_path)]))) as client:
        assert client.get("/api/app").json()["demo"] is True
        assert client.get("/api/demo").status_code == 200
