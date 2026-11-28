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
