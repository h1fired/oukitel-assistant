"""Controls and Guarded Controls through the API: what the snapshot offers, and changing it."""


def test_the_snapshot_offers_only_the_controls_the_model_has(start_app):
    app = start_app(ports_on={"ac": True, "dc": False})

    controls = app.snapshot()["controls"]

    # p11uve has no USB switch: its USB-A and Type-C Ports are always on
    assert set(controls) == {"acPort", "dcPort", "acChargeLimit", "outputFrequency", "outputVoltage", "led"}
    assert controls["acPort"] == {"value": True, "guarded": "off-only"}
    assert controls["dcPort"] == {"value": False, "guarded": "off-only"}
    assert controls["outputFrequency"] == {"value": 50, "options": [50, 60], "guarded": True}
    assert controls["outputVoltage"]["options"] == [100, 110, 120, 220, 230, 240]
    assert controls["outputVoltage"]["guarded"] is True
    assert controls["led"] == {"value": "off", "options": ["off", "high", "flash", "sos"], "guarded": False}
    assert controls["acChargeLimit"] == {"value": 100, "min": 3, "max": 100, "step": 1, "guarded": False}


def test_the_output_voltage_setting_is_unknown_over_the_lan(start_app):
    # p11uve reports its output-voltage setting only to the cloud
    app = start_app()

    assert app.snapshot()["controls"]["outputVoltage"]["value"] is None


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
