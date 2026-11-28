"""Demo mode: the Simulated Station's situations can be picked through the API."""

SITUATIONS = ["charging", "full", "outage", "low-battery", "solar", "stale"]


def snapshot(app) -> dict:
    return app.client.get("/api/stations/demo").json()


def pick(app, situation: str):
    return app.client.put("/api/demo/situation", json={"situation": situation})


def test_demo_mode_lists_the_situations(start_app):
    app = start_app()

    demo = app.client.get("/api/demo").json()

    assert demo["situations"] == SITUATIONS


def test_picking_a_situation_is_remembered(start_app):
    app = start_app()

    assert pick(app, "outage").status_code == 200

    assert app.client.get("/api/demo").json()["situation"] == "outage"


def test_an_unknown_situation_is_rejected(start_app):
    app = start_app()

    assert pick(app, "volcano").status_code == 422


def test_without_demo_mode_there_are_no_situations(start_app):
    app = start_app(demo=False)

    assert app.client.get("/api/demo").status_code == 404
    assert pick(app, "outage").status_code == 404


def test_charging_from_the_grid(start_app):
    app = start_app()
    pick(app, "charging")

    snap = snapshot(app)

    assert snap["status"] == "charging"
    assert snap["acInputW"] > 0
    assert snap["dcInputW"] == 0
    assert snap["fullInMin"] is not None


def test_full_passes_the_grid_through(start_app):
    app = start_app()
    pick(app, "full")

    snap = snapshot(app)

    assert snap["status"] == "full"
    assert snap["battery"] == 100
    assert snap["inputW"] == snap["outputW"] > 0
    assert snap["chargeW"] == 0


def test_outage_runs_the_loads_from_the_battery(start_app):
    app = start_app()
    pick(app, "outage")

    snap = snapshot(app)

    assert snap["status"] == "on-battery"
    assert snap["onBattery"] is True
    assert snap["runtimeMin"] is not None
    assert snap["runtimeIsEstimate"] is True  # the Simulated P1000E Plus reports 5940 like the real one


def test_low_battery_during_an_outage(start_app):
    app = start_app()
    pick(app, "low-battery")

    snap = snapshot(app)

    assert snap["status"] == "low-battery"
    assert snap["battery"] < 20


def test_solar_charging(start_app):
    app = start_app()
    pick(app, "solar")

    snap = snapshot(app)

    assert snap["status"] == "charging"
    assert snap["dcInputW"] > 0
    assert snap["acInputW"] == 0


def test_stale_goes_silent_and_turns_stale_after_two_minutes(start_app):
    app = start_app()
    pick(app, "stale")

    assert snapshot(app)["connection"] == "online"
    app.advance(121)
    assert snapshot(app)["status"] == "no-data"


def test_leaving_stale_brings_telemetry_back_at_once(start_app):
    app = start_app()
    pick(app, "stale")
    app.advance(121)

    pick(app, "outage")

    snap = snapshot(app)
    assert snap["connection"] == "online"
    assert snap["status"] == "on-battery"

