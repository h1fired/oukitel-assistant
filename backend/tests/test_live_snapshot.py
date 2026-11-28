"""Live Station snapshot over the WebSocket."""

from conftest import START, next_snapshot, online


def test_connecting_client_receives_the_current_snapshot(start_app):
    app = start_app(battery=40, port_power={"ac": 120})

    with app.live() as ws:
        snap = next_snapshot(ws, online)

    assert snap["battery"] == 40
    assert snap["inputW"] == 0
    assert snap["outputW"] == 120
    assert snap["name"] == "Demo Station"
    assert snap["lastUpdate"] == START * 1000


def test_a_pushed_reading_reaches_the_client(start_app):
    app = start_app(battery=40, port_power={"ac": 120})

    with app.live() as ws:
        next_snapshot(ws, online)
        app.push_reading(battery=39)
        snap = next_snapshot(ws)

    assert snap["battery"] == 39
    assert snap["outputW"] == 120


def test_telemetry_follows_the_clock_and_the_battery_charges(start_app):
    # 1024 W into a 1024 Wh battery adds 1 % every 36 s.
    app = start_app(battery=50, ac_input_w=1024, telemetry_interval_s=2)

    with app.live() as ws:
        next_snapshot(ws, online)
        app.advance(72)
        snap = next_snapshot(ws, lambda s: s["lastUpdate"] == (START + 72) * 1000)

    assert snap["battery"] == 52
    assert snap["inputW"] == 1024


def test_a_new_situation_shows_up_with_the_next_telemetry(start_app):
    app = start_app(battery=80, port_power={"ac": 100}, telemetry_interval_s=2)

    with app.live() as ws:
        next_snapshot(ws, online)
        app.update_station(ac_input_w=600, port_power={"ac": 250})
        app.advance(2)
        snap = next_snapshot(ws, lambda s: s["lastUpdate"] == (START + 2) * 1000)

    assert snap["inputW"] == 600
    assert snap["outputW"] == 250


def test_a_client_leaving_does_not_disturb_the_others(start_app):
    app = start_app(battery=70)

    with app.live() as staying:
        next_snapshot(staying, online)
        with app.live() as leaving:
            next_snapshot(leaving, online)
        app.push_reading(battery=69)
        snap = next_snapshot(staying, lambda s: s["battery"] == 69)

    assert snap["connection"] == "online"
