"""Onboarding: Cloud Account login, picking a Station, finding it on the LAN, and remembering it."""

from conftest import CREDENTIALS, next_snapshot, online

from oukitel_assistant.gateway import CloudStation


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


def test_wrong_credentials_are_reported_and_nothing_is_registered(start_app):
    app = start_app(onboarded=False, cloud_password="the real one")

    login = app.cloud_login(password="a typo")

    assert login.status_code == 401
    assert login.json()["detail"]["code"] == "wrong-credentials"
    assert "password" in login.json()["detail"]["message"]
    assert app.add_station().json()["detail"]["code"] == "not-logged-in"
    assert app.client.get("/api/app").json()["onboarded"] is False


def test_with_a_single_station_on_the_account_choosing_it_is_optional(start_app):
    app = start_app(onboarded=False, name="Only Station")

    assert len(app.cloud_login().json()["stations"]) == 1
    added = app.add_station()  # no stationId

    assert added.status_code == 200
    assert added.json()["station"]["name"] == "Only Station"
    assert app.client.get("/api/app").json()["onboarded"] is True


def test_with_several_stations_on_the_account_the_owner_must_choose(start_app):
    cabin = CloudStation(id="0a0b0c0d0e0f", name="Cabin", product_key="p11uve", key="a2V5", mac="0a0b0c0d0e0f")
    app = start_app(onboarded=False, name="Home", other_cloud_stations=(cabin,))

    listed = app.cloud_login().json()["stations"]
    assert [s["name"] for s in listed] == ["Home", "Cabin"]

    unchosen = app.add_station()
    assert unchosen.status_code == 422
    assert unchosen.json()["detail"]["code"] == "choose-station"

    chosen = app.add_station(stationId=app.station.station_id)
    assert chosen.json()["station"]["name"] == "Home"


def test_when_discovery_fails_the_owner_can_enter_the_host(start_app):
    app = start_app(onboarded=False, discoverable=False, host="192.168.1.77")
    app.cloud_login()

    not_found = app.add_station()
    assert not_found.status_code == 404
    assert not_found.json()["detail"]["code"] == "station-not-found"
    assert "internet access" in not_found.json()["detail"]["message"]

    wrong_host = app.add_station(host="192.168.1.99")
    assert wrong_host.status_code == 502
    assert wrong_host.json()["detail"]["code"] == "station-unreachable"
    assert "internet access" in wrong_host.json()["detail"]["message"]
    assert app.client.get("/api/app").json()["onboarded"] is False

    added = app.add_station(host="192.168.1.77")
    assert added.status_code == 200
    assert added.json()["station"]["host"] == "192.168.1.77"
    with app.live() as ws:
        assert next_snapshot(ws, online)["id"] == app.station.station_id


def test_after_a_restart_the_station_is_still_registered_and_connected(start_app):
    app = start_app(onboarded=False, battery=81)
    app.cloud_login()
    app.add_station(name="Living room")

    app.restart()

    state = app.client.get("/api/app").json()
    assert state["onboarded"] is True
    assert [s["name"] for s in state["stations"]] == ["Living room"]
    with app.live() as ws:
        snap = next_snapshot(ws, online)
        app.push_reading(battery=80)
        assert next_snapshot(ws)["battery"] == 80
    assert snap["name"] == "Living room"
    assert snap["battery"] == 81


def test_the_password_and_the_station_key_never_reach_the_browser(start_app):
    app = start_app(onboarded=False, key="c2VjcmV0LWtleQ==")

    responses = [app.cloud_login(), app.add_station(), app.client.get("/api/app")]

    for response in responses:
        assert CREDENTIALS["password"] not in response.text
        assert "c2VjcmV0LWtleQ==" not in response.text


def test_adding_the_station_again_renames_it(start_app):
    app = start_app(onboarded=False, name="Garage Station")
    app.cloud_login()
    found = app.add_station().json()["station"]

    renamed = app.add_station(stationId=found["id"], host=found["host"], name="  Living room ")

    assert renamed.json()["station"]["name"] == "Living room"
    assert [s["name"] for s in app.client.get("/api/app").json()["stations"]] == ["Living room"]
    with app.live() as ws:
        assert next_snapshot(ws, lambda s: s["name"] == "Living room" and online(s))


def test_an_unknown_region_is_rejected(start_app):
    app = start_app(onboarded=False)

    response = app.cloud_login(region="MARS")

    assert response.status_code == 422
    assert app.client.get("/api/app").json()["onboarded"] is False


def test_demo_mode_is_announced_so_the_wizard_can_say_any_login_works(start_app):
    assert start_app(onboarded=False).client.get("/api/app").json()["demo"] is False
    assert start_app(onboarded=False, demo=True).client.get("/api/app").json()["demo"] is True
