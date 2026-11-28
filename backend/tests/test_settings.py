"""Settings: the owner tunes the dashboard through ``GET|PUT /api/settings`` and
``PUT /api/settings/cloud-account``. Every change takes effect at once and survives a restart.
"""

import pytest
from conftest import CREDENTIALS, next_snapshot


def station_settings(app) -> dict:
    res = app.client.get("/api/settings")
    assert res.status_code == 200, res.text
    [station] = res.json()["stations"]
    return station


def put_settings(app, **changes):
    return app.client.put("/api/settings", json={"stations": [{"id": app.station.station_id, **changes}]})


def test_settings_start_from_the_onboarding_choices_and_the_model_defaults(start_app):
    app = start_app()

    res = app.client.get("/api/settings")

    assert res.status_code == 200
    body = res.json()
    assert body["cloudAccount"] == {"region": "EU", "email": "owner@example.com"}  # never the password
    assert body["stations"] == [
        {
            "id": app.station.station_id,
            "name": app.snapshot()["name"],
            "model": "P1000E/P1500E Plus",
            "capacityWh": 1024,
            "modelCapacityWh": 1024,
            "lowBatteryPct": 20,
            "cloudReadings": True,
        }
    ]


# ---- rename -----------------------------------------------------------------


def test_a_renamed_station_shows_its_new_name_in_the_next_snapshot(start_app):
    app = start_app()

    with app.live() as ws:
        next_snapshot(ws)
        res = put_settings(app, name="  Living room ")
        assert res.status_code == 200
        assert res.json()["stations"][0]["name"] == "Living room"
        assert next_snapshot(ws)["name"] == "Living room"

    assert app.client.get("/api/app").json()["stations"][0]["name"] == "Living room"


def test_the_new_name_survives_reconnecting_and_a_restart(start_app):
    app = start_app()
    app.script(lambda s: s.set_reachable(False))
    app.script(lambda s: s.drop_link())
    assert app.snapshot()["connection"] == "offline"

    put_settings(app, name="Garage")  # renamed while the dashboard keeps trying to reconnect
    app.script(lambda s: s.set_reachable(True))
    app.advance(60)
    snap = app.snapshot()
    assert snap["connection"] == "online"
    assert snap["name"] == "Garage"

    app.restart()
    assert app.snapshot()["name"] == "Garage"
    assert station_settings(app)["name"] == "Garage"


# ---- battery capacity ---------------------------------------------------------


def test_battery_capacity_changes_the_runtime_estimate_at_once(start_app):
    # 50 % of 1024 Wh at 512 W lasts an hour; of 1536 Wh, an hour and a half
    app = start_app(battery=50, port_power={"ac": 512})
    assert app.snapshot()["runtimeMin"] == 60

    with app.live() as ws:
        next_snapshot(ws)
        res = put_settings(app, capacityWh=1536)
        assert res.status_code == 200
        assert res.json()["stations"][0]["capacityWh"] == 1536
        assert res.json()["stations"][0]["modelCapacityWh"] == 1024
        assert next_snapshot(ws)["runtimeMin"] == 90


def test_battery_capacity_changes_the_time_to_full_and_survives_a_restart(start_app):
    # 50 % of 2048 Wh missing at a net 256 W takes four hours
    app = start_app(battery=50, ac_input_w=356, port_power={"ac": 100})
    put_settings(app, capacityWh=2048)

    app.restart()

    assert app.snapshot()["fullInMin"] == 240
    assert station_settings(app)["capacityWh"] == 2048


def test_battery_capacity_can_go_back_to_the_models(start_app):
    app = start_app(battery=50, port_power={"ac": 512})
    put_settings(app, capacityWh=1536)

    res = put_settings(app, capacityWh=None)

    assert res.json()["stations"][0]["capacityWh"] == 1024
    assert app.snapshot()["runtimeMin"] == 60


# ---- low-battery threshold ----------------------------------------------------


def alert_kinds(app) -> list[str]:
    return [a["kind"] for a in app.alerts()]


def test_the_low_battery_threshold_decides_when_the_alert_fires_without_a_restart(start_app):
    app = start_app(battery=35, port_power={"ac": 100})  # on battery from the start
    res = put_settings(app, lowBatteryPct=30)
    assert res.status_code == 200
    assert res.json()["stations"][0]["lowBatteryPct"] == 30

    app.push_reading(battery=31)
    assert "low-battery" not in alert_kinds(app)

    app.push_reading(battery=29)
    assert "low-battery" in alert_kinds(app)


def test_the_low_battery_threshold_decides_the_status_pill(start_app):
    app = start_app(battery=25, port_power={"ac": 100})
    assert app.snapshot()["status"] == "on-battery"

    put_settings(app, lowBatteryPct=30)

    assert app.snapshot()["status"] == "low-battery"


def test_the_low_battery_threshold_survives_a_restart(start_app):
    app = start_app(battery=25, port_power={"ac": 100})
    put_settings(app, lowBatteryPct=15)

    app.restart()

    assert station_settings(app)["lowBatteryPct"] == 15
    app.push_reading(battery=16)
    assert app.snapshot()["status"] == "on-battery"
    assert "low-battery" not in alert_kinds(app)
    app.push_reading(battery=14)
    assert app.snapshot()["status"] == "low-battery"
    assert "low-battery" in alert_kinds(app)


# ---- cloud-only Readings toggle -------------------------------------------------


def test_turning_cloud_fetching_off_stops_fetching_at_once(start_app):
    app = start_app(temp_c=27, output_voltage=230)
    assert app.snapshot()["tempC"] == 27
    fetches = app.station.cloud_fetches

    res = put_settings(app, cloudReadings=False)
    assert res.status_code == 200
    assert res.json()["stations"][0]["cloudReadings"] is False

    snap = app.snapshot()
    assert snap["tempC"] is None  # not left showing a value that will never be refreshed
    assert snap["outputVoltage"] is None
    app.advance(900)
    assert app.station.cloud_fetches == fetches
    assert app.snapshot()["connection"] == "online"


def test_turning_cloud_fetching_back_on_fetches_right_away_and_every_five_minutes(start_app):
    app = start_app(temp_c=27)
    put_settings(app, cloudReadings=False)
    app.station.temp_c = 31

    put_settings(app, cloudReadings=True)

    assert app.snapshot()["tempC"] == 31
    fetches = app.station.cloud_fetches
    app.advance(300)
    assert app.station.cloud_fetches == fetches + 1


def test_cloud_fetching_stays_off_after_a_restart(start_app):
    app = start_app(temp_c=27)
    put_settings(app, cloudReadings=False)

    app.restart()
    fetches = app.station.cloud_fetches
    app.advance(900)

    assert station_settings(app)["cloudReadings"] is False
    assert app.station.cloud_fetches == fetches
    assert app.snapshot()["tempC"] is None


def test_saving_other_settings_does_not_fetch_again(start_app):
    app = start_app(temp_c=27)
    fetches = app.station.cloud_fetches

    put_settings(app, name="Office", lowBatteryPct=25)

    assert app.station.cloud_fetches == fetches


# ---- validation ---------------------------------------------------------------


@pytest.mark.parametrize(
    "change, field",
    [
        ({"name": "   "}, "name"),
        ({"name": None}, "name"),
        ({"name": "x" * 41}, "name"),
        ({"capacityWh": 0}, "capacityWh"),
        ({"capacityWh": 49}, "capacityWh"),
        ({"capacityWh": 20_001}, "capacityWh"),
        ({"lowBatteryPct": 4}, "lowBatteryPct"),
        ({"lowBatteryPct": 51}, "lowBatteryPct"),
        ({"lowBatteryPct": None}, "lowBatteryPct"),
        ({"cloudReadings": None}, "cloudReadings"),
    ],
)
def test_invalid_settings_are_refused_and_nothing_changes(start_app, change, field):
    app = start_app()
    before = station_settings(app)

    # a valid change sent along with the invalid one is not applied either
    res = put_settings(app, **{"lowBatteryPct": 30, "name": "Valid", **change})

    assert res.status_code == 422
    detail = res.json()["detail"]
    assert detail["code"] == "invalid-setting"
    assert detail["field"] == field
    assert detail["message"]
    assert station_settings(app) == before
    assert app.snapshot()["name"] == before["name"]


def test_the_edges_of_each_range_are_accepted(start_app):
    app = start_app()

    assert put_settings(app, name="x" * 40, capacityWh=50, lowBatteryPct=5).status_code == 200
    assert put_settings(app, capacityWh=20_000, lowBatteryPct=50).status_code == 200


def test_settings_for_an_unknown_station_are_refused(start_app):
    app = start_app()

    res = app.client.put("/api/settings", json={"stations": [{"id": "nope", "name": "Shed"}]})

    assert res.status_code == 404
    assert res.json()["detail"]["code"] == "unknown-station"


# ---- Cloud Account ----------------------------------------------------------------


def put_cloud_account(app, **overrides):
    return app.client.put("/api/settings/cloud-account", json={**CREDENTIALS, **overrides})


def test_updated_cloud_account_shows_in_the_settings_and_survives_a_restart(start_app):
    app = start_app()

    res = put_cloud_account(app, region="US", email="new@example.com", password="new password")
    assert res.status_code == 200
    assert res.json()["cloudAccount"] == {"region": "US", "email": "new@example.com"}

    app.restart()
    assert app.client.get("/api/settings").json()["cloudAccount"] == {"region": "US", "email": "new@example.com"}


def test_new_credentials_fetch_the_cloud_only_readings_right_away(start_app):
    app = start_app(temp_c=27)
    app.station.cloud_password = "changed in the WonderFree app"  # the stored one stopped working
    app.station.temp_c = 33
    app.advance(300)
    assert app.snapshot()["tempC"] == 27  # still the last value fetched with the old password

    assert put_cloud_account(app, password="changed in the WonderFree app").status_code == 200

    assert app.snapshot()["tempC"] == 33


def test_wrong_credentials_are_refused_and_the_stored_ones_kept(start_app):
    app = start_app()
    app.station.cloud_password = "correct horse"

    res = put_cloud_account(app, email="new@example.com", password="wrong")

    assert res.status_code == 401
    assert res.json()["detail"]["code"] == "wrong-credentials"
    assert app.client.get("/api/settings").json()["cloudAccount"]["email"] == "owner@example.com"


def test_an_account_without_the_station_is_refused_and_the_stored_one_kept(start_app):
    app = start_app()
    app.station.cloud_email = "owner@example.com"  # a different account does not hold the Station

    res = put_cloud_account(app, email="neighbour@example.com")

    assert res.status_code == 409
    assert res.json()["detail"]["code"] == "station-not-on-account"
    assert app.client.get("/api/settings").json()["cloudAccount"]["email"] == "owner@example.com"


@pytest.mark.parametrize(
    "change", [{"email": ""}, {"password": ""}, {"region": "MARS"}]
)
def test_incomplete_cloud_credentials_are_refused(start_app, change):
    app = start_app()

    res = put_cloud_account(app, **change)

    assert res.status_code == 422
    assert app.client.get("/api/settings").json()["cloudAccount"]["email"] == "owner@example.com"
