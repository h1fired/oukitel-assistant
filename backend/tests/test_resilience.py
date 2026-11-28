"""Connection resilience: the dashboard gets its link to the Station back by itself."""

from conftest import next_snapshot, online


def offline(s: dict) -> bool:
    return s["connection"] == "offline"


def test_after_a_healthy_link_drops_the_station_reconnects_right_away(start_app):
    app = start_app(battery=70, telemetry_interval_s=2)
    app.advance(600)

    with app.live() as ws:
        next_snapshot(ws, online)
        app.script(lambda s: s.drop_link())
        next_snapshot(ws, offline)
        snap = next_snapshot(ws, online)

    assert snap["battery"] == 70
    assert snap["reconnect"] is None  # no clock time passed: it reconnected without waiting


def retry_in(app) -> float:
    """Seconds until the supervisor tries to reach the Station again, as the snapshot tells it."""
    snap = app.snapshot()
    assert snap["connection"] == "offline"
    assert snap["reconnect"]["phase"] == "waiting"
    return snap["reconnect"]["retryAt"] / 1000 - app.clock.now()


def test_while_the_station_cannot_be_reached_the_retries_back_off(start_app):
    app = start_app(battery=70)
    app.script(lambda s: s.set_reachable(False))

    delays = []
    for _ in range(5):
        delays.append(retry_in(app))
        app.advance(delays[-1])

    assert delays[0] > 0
    assert all(later > earlier for earlier, later in zip(delays, delays[1:]))

    app.script(lambda s: s.set_reachable(True))
    app.advance(retry_in(app))
    snap = app.snapshot()
    assert snap["connection"] == "online"
    assert snap["reconnect"] is None


def test_the_retry_delay_is_capped(start_app):
    app = start_app()
    app.script(lambda s: s.set_reachable(False))

    for _ in range(20):
        delay = retry_in(app)
        app.advance(delay)

    assert 30 <= delay <= 300


def test_a_link_that_keeps_dropping_right_after_it_opens_backs_off_too(start_app):
    app = start_app()

    delays = []
    for _ in range(3):
        app.script(lambda s: s.drop_link())
        delays.append(retry_in(app))
        app.advance(delays[-1])
        assert app.snapshot()["connection"] == "online"

    assert all(later > earlier for earlier, later in zip(delays, delays[1:]))


def registered_hosts(app) -> list[str]:
    return [s["host"] for s in app.client.get("/api/app").json()["stations"]]


def test_a_station_that_moved_to_another_address_is_found_by_mac_and_remembered(start_app):
    app = start_app(host="192.168.1.50")
    app.advance(600)

    app.script(lambda s: s.move_to("192.168.1.81"))

    assert app.snapshot()["connection"] == "online"
    assert registered_hosts(app) == ["192.168.1.81"]

    app.station.discoverable = False  # after a restart it must connect to the remembered address
    app.restart()
    assert app.snapshot()["connection"] == "online"


def test_a_rejected_key_is_refreshed_through_the_cloud_account_and_remembered(start_app):
    app = start_app()
    app.advance(600)

    app.script(lambda s: s.rotate_key("bmV3LWtleQ=="))

    assert app.snapshot()["connection"] == "online"

    app.station.cloud_available = False  # after a restart it must use the remembered key
    app.restart()
    assert app.snapshot()["connection"] == "online"
