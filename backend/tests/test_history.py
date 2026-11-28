"""History: the 24 h chart's aligned series of Input, Output and battery, and how long it is kept."""

from conftest import START

DAY = 86_400


def history(app, range_: str = "24h", end: float | None = None) -> dict:
    params = {"range": range_} | ({} if end is None else {"end": end})
    res = app.client.get(f"/api/stations/{app.station.station_id}/history", params=params)
    assert res.status_code == 200, res.text
    return res.json()


def points(h: dict) -> list[tuple]:
    return list(zip(h["t"], h["input"], h["output"], h["battery"], strict=True))


def test_the_last_24_hours_come_as_10_second_samples(start_app):
    app = start_app(battery=50, ac_input_w=300, port_power={"ac": 100})

    app.advance(30)
    app.push_reading(ac_input_w=0, port_power={"ac": 200})
    app.advance(20)

    h = history(app)
    assert h["step"] == 10
    assert (h["from"], h["to"]) == (START + 50 - DAY, START + 50)
    assert points(h) == [
        (START, 300, 100, 50),
        (START + 10, 300, 100, 50),
        (START + 20, 300, 100, 50),
        (START + 30, 0, 200, 50),
        (START + 40, 0, 200, 50),
    ]


def test_a_sample_is_the_mean_over_its_10_seconds(start_app):
    app = start_app(battery=50, port_power={"ac": 100}, telemetry_interval_s=60)

    app.advance(4)
    app.push_reading(port_power={"ac": 200})  # 100 W for 4 s, then 200 W for 6 s
    app.advance(6)

    [(t, _, output, _)] = points(history(app))
    assert (t, output) == (START, 160)


def test_while_the_station_sends_no_telemetry_history_has_a_gap(start_app):
    app = start_app(battery=70, port_power={"ac": 100}, telemetry_interval_s=10)
    app.advance(60)
    app.update_station(silent=True)
    app.advance(600)  # stale after 2 min of silence
    app.update_station(silent=False)
    app.advance(60)

    h = history(app)

    gaps = [t for t, *values in points(h) if values == [None, None, None]]
    assert len(gaps) == 1
    stale_from = START + 60 + 120  # 2 min after the last Telemetry
    assert gaps[0] == stale_from
    assert all(t < stale_from for t in h["t"][: h["t"].index(gaps[0])])
    resumed = h["t"][h["t"].index(gaps[0]) + 1]
    assert resumed == START + 670  # the first Telemetry after it resumed
    assert all(v == 100 for v in h["output"] if v is not None)


def test_after_7_days_the_10_second_samples_give_way_to_1_minute_means(start_app):
    app = start_app(battery=50, port_power={"ac": 10}, telemetry_interval_s=60)
    app.advance(50)
    app.push_reading(port_power={"ac": 40})  # first minute: 10 W for 50 s, then 40 W for 10 s
    app.advance(70)
    window = {"range_": "1h", "end": START + 120}

    fresh = history(app, **window)
    assert fresh["step"] == 10
    assert len(fresh["t"]) == 12

    app.update_station(silent=True)
    app.advance(7 * DAY + 60)

    old = history(app, **window)
    assert old["step"] == 60
    assert points(old) == [(START, 0, 15, 50), (START + 60, 0, 40, 50)]


def test_ranges_longer_than_a_day_come_as_1_minute_means(start_app):
    app = start_app(battery=50, port_power={"ac": 100})
    app.advance(120)

    h = history(app, "7d")

    assert h["step"] == 60
    assert points(h) == [(START, 0, 100, 50), (START + 60, 0, 100, 50)]


def test_after_a_year_only_the_daily_energy_remains(start_app):
    app = start_app(port_power={"ac": 100}, telemetry_interval_s=3600)
    app.update_station(silent=True)  # 100 W until it is stale, 2 min after START

    app.advance(365 * DAY + 3600)

    assert history(app, "366d")["t"] == []
    days = app.client.get(f"/api/stations/{app.station.station_id}/energy", params={"days": 366}).json()["days"]
    assert days[0]["day"] == "2026-01-15"
    assert days[0]["outKWh"] == round(100 * 120 / 3600 / 1000, 4)


def test_history_survives_a_restart(start_app):
    app = start_app(battery=50, port_power={"ac": 100})
    app.advance(60)
    before = points(history(app))

    app.restart()
    app.advance(30)

    after = points(history(app))
    assert after[: len(before)] == before
    assert len(after) > len(before)


def test_an_unknown_station_has_no_history(start_app):
    app = start_app()

    assert app.client.get("/api/stations/nope/history").status_code == 404
    assert app.client.get("/api/stations/nope/energy").status_code == 404


def test_a_malformed_range_is_rejected(start_app):
    app = start_app()
    url = f"/api/stations/{app.station.station_id}/history"

    for bad in ("24", "0h", "1w", "400d"):
        assert app.client.get(url, params={"range": bad}).status_code == 422, bad
