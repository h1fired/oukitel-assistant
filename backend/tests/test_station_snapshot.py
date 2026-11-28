"""The full Station snapshot over REST: what the main screen shows, derived from Readings."""

from conftest import START


def test_the_current_snapshot_is_served_over_rest(start_app):
    app = start_app(battery=40)

    res = app.client.get("/api/stations/demo")

    assert res.status_code == 200
    snap = res.json()
    assert snap["id"] == "demo"
    assert snap["name"] == "Demo Station"
    assert snap["connection"] == "online"
    assert snap["battery"] == 40
    assert snap["lastUpdate"] == START * 1000


def test_an_unknown_station_is_not_found(start_app):
    app = start_app()

    assert app.client.get("/api/stations/nope").status_code == 404


def snapshot(app) -> dict:
    return app.client.get("/api/stations/demo").json()


def ports_of(snap: dict) -> dict[str, dict]:
    return {p["id"]: p for p in snap["ports"]}


def test_every_port_of_the_model_reports_its_power(start_app):
    app = start_app(loads={"ac": 96, "usb1": 7, "typec1": 18, "dc": 12})

    snap = snapshot(app)

    assert [p["id"] for p in snap["ports"]] == ["ac", "usb1", "usb2", "typec1", "typec2", "dc"]
    ports = ports_of(snap)
    assert ports["ac"] == {"id": "ac", "label": "AC", "kind": "ac", "watts": 96, "volts": 230, "on": True, "switchable": True}
    assert ports["usb1"] == {"id": "usb1", "label": "USB-A 1", "kind": "usb", "watts": 7, "on": True, "switchable": False}
    assert ports["usb2"]["watts"] == 0
    assert ports["typec1"] == {"id": "typec1", "label": "Type-C 1", "kind": "typec", "watts": 18, "on": True, "switchable": False}
    assert ports["dc"]["label"] == "Car DC"
    assert ports["dc"]["kind"] == "dc"
    assert ports["dc"]["switchable"] is True
    assert ports["dc"]["volts"] > 0
    assert snap["outputW"] == 96 + 7 + 18 + 12


def test_a_port_switched_off_draws_nothing(start_app):
    app = start_app(loads={"ac": 96, "dc": 12}, ports_on={"ac": False})

    ports = ports_of(snapshot(app))

    assert ports["ac"]["on"] is False
    assert ports["ac"]["watts"] == 0
    assert "volts" not in ports["ac"]
    assert ports["dc"]["on"] is True


def test_input_is_split_into_grid_and_solar(start_app):
    app = start_app(battery=50, ac_input_w=300, dc_input_w=120, loads={"ac": 100})

    snap = snapshot(app)

    assert snap["acInputW"] == 300
    assert snap["dcInputW"] == 120
    assert snap["inputW"] == 420
    assert snap["outputW"] == 100


def test_without_any_input_the_station_is_on_battery(start_app):
    app = start_app(battery=70, loads={"ac": 150})

    snap = snapshot(app)

    assert snap["onBattery"] is True
    assert snap["chargeW"] == -150


def test_with_input_the_station_is_not_on_battery(start_app):
    app = start_app(battery=70, ac_input_w=450, loads={"ac": 150})

    snap = snapshot(app)

    assert snap["onBattery"] is False
    assert snap["chargeW"] == 300


def test_a_full_battery_passes_the_grid_through_to_the_loads(start_app):
    app = start_app(battery=100, ac_input_w=500, loads={"ac": 140})

    snap = snapshot(app)

    # the firmware counts passthrough in total input but not in the AC charging share
    assert snap["acInputW"] == 140
    assert snap["inputW"] == 140
    assert snap["chargeW"] == 0
    assert snap["onBattery"] is False
