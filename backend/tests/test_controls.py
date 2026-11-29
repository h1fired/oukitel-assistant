"""Controls and Guarded Controls through the API: what the snapshot offers, and changing it."""

from conftest import next_snapshot, online


def test_the_snapshot_offers_only_the_controls_the_model_has(start_app):
    app = start_app(ports_on={"ac": True, "dc": False})

    controls = app.snapshot()["controls"]

    # p11uve has no USB switch: its USB-A and Type-C Ports are always on
    assert set(controls) == {"acPort", "dcPort", "acChargingSpeed", "outputFrequency", "outputVoltage", "led"}
    assert controls["acPort"] == {"value": True, "guarded": [False]}  # only turning it off
    assert controls["dcPort"] == {"value": False, "guarded": [False]}
    assert controls["outputFrequency"] == {"value": 50, "options": [50, 60], "guarded": True}
    assert controls["outputVoltage"]["options"] == [100, 110, 120, 220, 230, 240]
    assert controls["outputVoltage"]["guarded"] is True
    assert controls["led"] == {"value": "off", "options": ["off", "high", "flash", "sos"], "guarded": False}
    assert controls["acChargingSpeed"] == {"value": 100, "min": 3, "max": 100, "step": 1, "guarded": False}


def test_the_output_voltage_setting_comes_from_the_cloud(start_app):
    # p11uve reports its output-voltage setting only to the cloud, never over the LAN
    assert start_app(output_voltage=230).snapshot()["controls"]["outputVoltage"]["value"] == 230
    assert start_app(cloud_available=False).snapshot()["controls"]["outputVoltage"]["value"] is None


def test_switchable_ports_name_the_control_that_switches_them(start_app):
    app = start_app()

    ports = {p["id"]: p for p in app.snapshot()["ports"]}

    assert ports["ac"]["control"] == "acPort"
    assert ports["dc"]["control"] == "dcPort"
    assert "control" not in ports["usb1"]


def test_an_unguarded_control_applies_directly(start_app):
    app = start_app()

    res = app.control("led", "flash")

    assert res.status_code == 200, res.text
    assert res.json()["confirmed"] is True
    assert app.snapshot()["controls"]["led"]["value"] == "flash"


def test_turning_a_port_off_without_confirmation_is_refused_and_nothing_is_written(start_app):
    app = start_app(port_power={"ac": 96})

    res = app.control("acPort", False)

    assert res.status_code == 409
    detail = res.json()["detail"]
    assert detail["code"] == "confirmation-required"
    assert "AC" in detail["message"] and "96 W" in detail["message"]
    app.advance(2)  # the next Telemetry still has the Port on
    port = {p["id"]: p for p in app.snapshot()["ports"]}["ac"]
    assert port["on"] is True
    assert port["watts"] == 96


def test_a_confirmed_port_off_is_applied_and_shows_in_the_next_snapshot(start_app):
    app = start_app(port_power={"ac": 96, "usb1": 5})

    with app.live() as ws:
        next_snapshot(ws, online)
        res = app.control("acPort", False, confirmed=True)
        snap = next_snapshot(ws, lambda s: s["controls"]["acPort"]["value"] is False)

    assert res.status_code == 200, res.text
    assert res.json()["confirmed"] is True
    port = {p["id"]: p for p in snap["ports"]}["ac"]
    assert port["on"] is False
    assert port["watts"] == 0
    assert snap["outputW"] == 5


def test_turning_a_port_on_needs_no_confirmation(start_app):
    app = start_app(port_power={"dc": 12}, ports_on={"dc": False})

    res = app.control("dcPort", True)

    assert res.status_code == 200, res.text
    port = {p["id"]: p for p in app.snapshot()["ports"]}["dc"]
    assert port["on"] is True
    assert port["watts"] == 12


def test_changing_the_output_frequency_needs_confirmation(start_app):
    app = start_app()

    refused = app.control("outputFrequency", 60)
    assert refused.status_code == 409
    assert "60 Hz" in refused.json()["detail"]["message"]
    assert app.snapshot()["controls"]["outputFrequency"]["value"] == 50

    applied = app.control("outputFrequency", 60, confirmed=True)
    assert applied.status_code == 200, applied.text
    assert app.snapshot()["controls"]["outputFrequency"]["value"] == 60


def test_the_ac_charging_speed_applies_directly(start_app):
    app = start_app()

    assert app.control("acChargingSpeed", 80).status_code == 200
    assert app.snapshot()["controls"]["acChargingSpeed"]["value"] == 80


def test_a_write_the_station_does_not_apply_is_reported_as_failed(start_app):
    # The Station acknowledges the write but its Telemetry never shows the change.
    app = start_app(port_power={"ac": 96}, rejects_writes=True)

    res = app.control_while_time_passes("acPort", False, confirmed=True)

    assert res.status_code == 502
    assert res.json()["detail"]["code"] == "not-applied"
    port = {p["id"]: p for p in app.snapshot()["ports"]}["ac"]
    assert port["on"] is True
    assert port["watts"] == 96


def test_a_station_that_stopped_reporting_cannot_take_controls(start_app):
    # without internet a Station acks writes but neither applies nor reports them
    app = start_app(telemetry_interval_s=2)
    app.update_station(silent=True)
    app.advance(121)
    assert app.snapshot()["connection"] == "stale"

    res = app.control("led", "high")

    assert res.status_code == 503
    assert res.json()["detail"]["code"] == "station-silent"


def test_a_confirmed_voltage_change_is_sent_but_cannot_be_confirmed_over_the_lan(start_app):
    app = start_app(output_voltage=230)

    refused = app.control("outputVoltage", 220)
    assert refused.status_code == 409
    assert "220 V" in refused.json()["detail"]["message"]

    res = app.control("outputVoltage", 220, confirmed=True)

    assert res.status_code == 200, res.text
    assert res.json()["confirmed"] is False  # sent; only the cloud will tell
    assert app.snapshot()["controls"]["outputVoltage"]["value"] == 220
    app.advance(300)  # the next cloud fetch agrees
    assert app.snapshot()["controls"]["outputVoltage"]["value"] == 220
    assert app.snapshot()["outputVoltage"] == 220


def test_values_the_control_does_not_take_are_refused(start_app):
    app = start_app()

    assert app.control("outputFrequency", 55, confirmed=True).json()["detail"]["code"] == "invalid-value"
    assert app.control("acChargingSpeed", 101).status_code == 422
    assert app.control("acChargingSpeed", 2).status_code == 422
    assert app.control("acPort", "off", confirmed=True).status_code == 422
    assert app.control("led", "disco").status_code == 422


def test_a_control_the_model_does_not_have_is_refused(start_app):
    app = start_app()

    res = app.control("usbPort", False, confirmed=True)

    assert res.status_code == 422
    assert res.json()["detail"]["code"] == "unknown-control"


def test_controls_of_an_unknown_station_are_not_found(start_app):
    app = start_app()

    assert app.client.post("/api/stations/nope/controls", json={"control": "led", "value": "high"}).status_code == 404
