"""Demo mode: the Simulated Station's situations can be picked through the API."""

from conftest import CREDENTIALS

SITUATIONS = ["charging", "full", "outage", "low-battery", "solar", "stale", "offline", "relogin"]


def pick(app, situation: str):
    return app.client.put("/api/demo/situation", json={"situation": situation})


def test_demo_mode_lists_the_situations(start_app):
    app = start_app(demo=True)

    demo = app.client.get("/api/demo").json()

    assert demo["situations"] == SITUATIONS


def test_picking_a_situation_is_remembered(start_app):
    app = start_app(demo=True)

    assert pick(app, "outage").status_code == 200

    assert app.client.get("/api/demo").json()["situation"] == "outage"


def test_an_unknown_situation_is_rejected(start_app):
    app = start_app(demo=True)

    assert pick(app, "volcano").status_code == 422


def test_without_demo_mode_there_are_no_situations(start_app):
    app = start_app()

    assert app.client.get("/api/demo").status_code == 404
    assert pick(app, "outage").status_code == 404


def test_charging_from_the_grid(start_app):
    app = start_app(demo=True)
    pick(app, "charging")

    snap = app.snapshot()

    assert snap["status"] == "charging"
    assert snap["acInputW"] > 0
    assert snap["dcInputW"] == 0
    assert snap["fullInMin"] is not None


def test_full_passes_the_grid_through(start_app):
    app = start_app(demo=True)
    pick(app, "full")

    snap = app.snapshot()

    assert snap["status"] == "full"
    assert snap["battery"] == 100
    assert snap["inputW"] == snap["outputW"] > 0
    assert snap["chargeW"] == 0


def test_outage_runs_the_ports_from_the_battery(start_app):
    app = start_app(demo=True)
    pick(app, "outage")

    snap = app.snapshot()

    assert snap["status"] == "on-battery"
    assert snap["onBattery"] is True
    assert snap["runtimeMin"] is not None
    assert snap["runtimeIsEstimate"] is True  # the Simulated P1000E Plus reports 5940 like the real one


def test_low_battery_during_an_outage(start_app):
    app = start_app(demo=True)
    pick(app, "low-battery")

    snap = app.snapshot()

    assert snap["status"] == "low-battery"
    assert snap["battery"] < 20


def test_solar_charging(start_app):
    app = start_app(demo=True)
    pick(app, "solar")

    snap = app.snapshot()

    assert snap["status"] == "charging"
    assert snap["dcInputW"] > 0
    assert snap["acInputW"] == 0


def test_stale_goes_silent_and_turns_stale_after_two_minutes(start_app):
    app = start_app(demo=True)
    pick(app, "stale")

    assert app.snapshot()["connection"] == "online"
    app.advance(121)
    assert app.snapshot()["status"] == "no-data"


def test_leaving_stale_brings_telemetry_back_at_once(start_app):
    app = start_app(demo=True)
    pick(app, "stale")
    app.advance(121)

    pick(app, "outage")

    snap = app.snapshot()
    assert snap["connection"] == "online"
    assert snap["status"] == "on-battery"



def test_offline_takes_the_station_off_the_network_until_another_situation_is_picked(start_app):
    app = start_app(demo=True)
    app.advance(600)

    pick(app, "offline")
    snap = app.snapshot()
    assert snap["connection"] == "offline"
    assert snap["reconnect"]["phase"] == "waiting"

    pick(app, "charging")
    app.advance(60)
    assert app.snapshot()["status"] == "charging"


def test_relogin_needs_the_owner_to_sign_in_again(start_app):
    app = start_app(demo=True)
    app.advance(600)

    pick(app, "relogin")
    assert app.snapshot()["reconnect"]["phase"] == "needs-login"

    assert app.client.put("/api/settings/cloud-account", json=CREDENTIALS).status_code == 200
    assert app.snapshot()["connection"] == "online"
