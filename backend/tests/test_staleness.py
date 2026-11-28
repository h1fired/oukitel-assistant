"""A Station that is connected but sends no Telemetry for over 2 minutes is stale."""

from conftest import START, next_snapshot, online


def snapshot(app) -> dict:
    return app.client.get("/api/stations/demo").json()


def test_after_two_minutes_of_silence_the_station_is_stale(start_app):
    app = start_app(battery=70, loads={"ac": 100})
    app.update_station(silent=True)

    app.advance(119)
    assert snapshot(app)["connection"] == "online"

    app.advance(2)
    snap = snapshot(app)
    assert snap["connection"] == "stale"
    assert snap["status"] == "no-data"
    assert snap["lastUpdate"] == START * 1000  # the last Telemetry it did send
    assert snap["battery"] == 70  # the last known values stay on screen


def test_regular_telemetry_keeps_the_station_online(start_app):
    app = start_app(battery=70, loads={"ac": 100}, telemetry_interval_s=2)

    app.advance(300)

    assert snapshot(app)["connection"] == "online"


def test_going_stale_is_pushed_to_live_clients(start_app):
    app = start_app(battery=70, loads={"ac": 100})

    with app.live() as ws:
        next_snapshot(ws, online)
        app.update_station(silent=True)
        app.advance(121)
        snap = next_snapshot(ws, lambda s: s["connection"] == "stale")

    assert snap["status"] == "no-data"


def test_when_telemetry_resumes_the_station_is_online_again(start_app):
    app = start_app(battery=70, loads={"ac": 100}, telemetry_interval_s=2)
    app.update_station(silent=True)
    app.advance(150)
    assert snapshot(app)["connection"] == "stale"

    app.update_station(silent=False)
    app.advance(2)

    snap = snapshot(app)
    assert snap["connection"] == "online"
    assert snap["lastUpdate"] == (START + 152) * 1000
