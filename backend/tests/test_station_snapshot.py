"""The full Station snapshot over REST: what the main screen shows, derived from Readings."""

import pytest
from conftest import START


def test_the_current_snapshot_is_served_over_rest(start_app):
    app = start_app(battery=40)

    snap = app.snapshot()

    assert snap["id"] == app.station.station_id
    assert snap["name"] == "Demo Station"
    assert snap["connection"] == "online"
    assert snap["battery"] == 40
    assert snap["lastUpdate"] == START * 1000


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("GET", "/api/stations/nope", None),
        ("GET", "/api/stations/nope/alerts", None),
        ("GET", "/api/stations/nope/history", None),
        ("GET", "/api/stations/nope/energy", None),
        ("POST", "/api/stations/nope/controls", {"control": "led", "value": "high"}),
        ("PUT", "/api/settings", {"stations": [{"id": "nope", "name": "Shed"}]}),
    ],
)
def test_an_unknown_station_is_the_same_coded_404_everywhere(start_app, method, path, body):
    app = start_app()

    res = app.client.request(method, path, json=body)

    assert res.status_code == 404
    assert res.json() == {"detail": {"code": "unknown-station", "message": "Unknown Station"}}


def ports_of(snap: dict) -> dict[str, dict]:
    return {p["id"]: p for p in snap["ports"]}


def test_every_port_of_the_model_reports_its_power(start_app):
    app = start_app(port_power={"ac": 96, "usb1": 7, "typec1": 18, "dc": 12})

    snap = app.snapshot()

    assert [p["id"] for p in snap["ports"]] == ["ac", "usb1", "usb2", "typec1", "typec2", "dc"]
    ports = ports_of(snap)
    assert ports["ac"] == {"id": "ac", "label": "AC", "kind": "ac", "watts": 96, "volts": 230, "on": True, "switchable": True, "control": "acPort"}
    assert ports["usb1"] == {"id": "usb1", "label": "USB-A 1", "kind": "usb", "watts": 7, "on": True, "switchable": False}
    assert ports["usb2"]["watts"] == 0
    assert ports["typec1"] == {"id": "typec1", "label": "Type-C 1", "kind": "typec", "watts": 18, "on": True, "switchable": False}
    assert ports["dc"]["label"] == "Car DC"
    assert ports["dc"]["kind"] == "dc"
    assert ports["dc"]["switchable"] is True
    assert ports["dc"]["volts"] > 0
    assert snap["outputW"] == 96 + 7 + 18 + 12


def test_a_port_switched_off_draws_nothing(start_app):
    app = start_app(port_power={"ac": 96, "dc": 12}, ports_on={"ac": False})

    ports = ports_of(app.snapshot())

    assert ports["ac"]["on"] is False
    assert ports["ac"]["watts"] == 0
    assert "volts" not in ports["ac"]
    assert ports["dc"]["on"] is True


def test_input_is_split_into_grid_and_solar(start_app):
    app = start_app(battery=50, ac_input_w=300, dc_input_w=120, port_power={"ac": 100})

    snap = app.snapshot()

    assert snap["acInputW"] == 300
    assert snap["dcInputW"] == 120
    assert snap["inputW"] == 420
    assert snap["outputW"] == 100


def test_without_any_input_the_station_is_on_battery(start_app):
    app = start_app(battery=70, port_power={"ac": 150})

    snap = app.snapshot()

    assert snap["onBattery"] is True
    assert snap["chargeW"] == -150


def test_with_input_the_station_is_not_on_battery(start_app):
    app = start_app(battery=70, ac_input_w=450, port_power={"ac": 150})

    snap = app.snapshot()

    assert snap["onBattery"] is False
    assert snap["chargeW"] == 300


def test_a_full_battery_passes_the_grid_through_to_the_ports(start_app):
    app = start_app(battery=100, ac_input_w=500, port_power={"ac": 140})

    snap = app.snapshot()

    # the firmware counts passthrough in total input but not in the AC charging share
    assert snap["acInputW"] == 140
    assert snap["inputW"] == 140
    assert snap["chargeW"] == 0
    assert snap["onBattery"] is False


# Runtime. The Simulated Station is a P1000E Plus: 1024 Wh, and like the real firmware it
# reports remaining time as 5940 min ("unknown") unless a test scripts a plausible value.


def test_on_battery_with_the_5940_sentinel_the_runtime_is_estimated(start_app):
    # 50 % of 1024 Wh = 512 Wh; at 512 W that lasts one hour
    app = start_app(battery=50, port_power={"ac": 512})

    snap = app.snapshot()

    assert snap["runtimeMin"] == 60
    assert snap["runtimeIsEstimate"] is True
    assert snap["fullInMin"] is None


def test_on_battery_a_plausible_reported_runtime_is_used(start_app):
    app = start_app(battery=50, port_power={"ac": 512}, reported_remaining_min=95)

    snap = app.snapshot()

    assert snap["runtimeMin"] == 95
    assert snap["runtimeIsEstimate"] is False


def test_while_charging_the_time_to_full_is_estimated(start_app):
    # 50 % of 1024 Wh missing; at a net 256 W into the battery that takes two hours
    app = start_app(battery=50, ac_input_w=356, port_power={"ac": 100})

    snap = app.snapshot()

    assert snap["fullInMin"] == 120
    assert snap["runtimeIsEstimate"] is True
    assert snap["runtimeMin"] is None


def test_while_charging_the_reported_remaining_time_is_not_taken_as_time_to_full(start_app):
    # What the Station's remaining time means while charging is unknown, so it is never shown
    app = start_app(battery=50, ac_input_w=356, port_power={"ac": 100}, reported_remaining_min=110)

    snap = app.snapshot()

    assert snap["fullInMin"] == 120
    assert snap["runtimeIsEstimate"] is True


def test_a_full_battery_has_neither_runtime_nor_time_to_full(start_app):
    app = start_app(battery=100, ac_input_w=500, port_power={"ac": 140})

    snap = app.snapshot()

    assert snap["runtimeMin"] is None
    assert snap["fullInMin"] is None


@pytest.mark.parametrize(
    ("situation", "status"),
    [
        (dict(battery=14, port_power={"ac": 100}), "low-battery"),
        (dict(battery=20, port_power={"ac": 100}), "on-battery"),
        (dict(battery=100, ac_input_w=500, port_power={"ac": 100}), "full"),
        (dict(battery=60, ac_input_w=400, port_power={"ac": 100}), "charging"),
        (dict(battery=60, dc_input_w=200, port_power={"ac": 100}), "charging"),
        (dict(battery=60, ac_input_w=100, port_power={"ac": 100}), "idle"),
    ],
)
def test_status_follows_the_situation(start_app, situation, status):
    app = start_app(**situation)

    assert app.snapshot()["status"] == status


def test_temperature_is_unknown_until_the_cloud_reports_it(start_app):
    # p11uve reports temperature only to the cloud, never over the LAN
    app = start_app(cloud_available=False)

    assert app.snapshot()["tempC"] is None
