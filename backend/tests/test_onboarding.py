"""Onboarding: Cloud Account login, picking a Station, finding it on the LAN, and remembering it."""

from conftest import next_snapshot, online


def test_a_fresh_app_asks_for_onboarding(start_app):
    app = start_app(onboarded=False)

    state = app.client.get("/api/app").json()

    assert state["onboarded"] is False
    assert state["stations"] == []


def test_onboarding_registers_and_connects_the_station(start_app):
    app = start_app(onboarded=False, name="Garage Station", battery=55)

    login = app.cloud_login()
    assert login.status_code == 200
    assert login.json()["stations"] == [
        {"id": app.station.station_id, "name": "Garage Station", "model": "P1000E/P1500E Plus"}
    ]

    added = app.add_station(stationId=app.station.station_id, name="Living room")
    assert added.status_code == 200
    assert added.json()["station"]["name"] == "Living room"

    state = app.client.get("/api/app").json()
    assert state["onboarded"] is True
    assert [(s["id"], s["name"]) for s in state["stations"]] == [(app.station.station_id, "Living room")]
    with app.live() as ws:
        snap = next_snapshot(ws, online)
    assert snap["name"] == "Living room"
    assert snap["battery"] == 55
