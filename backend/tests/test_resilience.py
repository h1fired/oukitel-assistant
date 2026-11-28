"""Connection resilience: the dashboard gets its link to the Station back by itself."""

from conftest import CREDENTIALS, next_snapshot, online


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


def phase(app) -> str | None:
    reconnect = app.snapshot()["reconnect"]
    return reconnect and reconnect["phase"]


def test_when_the_cloud_account_no_longer_works_the_owner_is_asked_to_sign_in_again(start_app):
    app = start_app()
    app.advance(600)
    app.station.cloud_password = "changed in the WonderFree app"

    app.script(lambda s: s.rotate_key("bmV3LWtleQ=="))

    snap = app.snapshot()
    assert snap["connection"] == "offline"
    assert snap["reconnect"]["phase"] == "needs-login"
    assert snap["status"] == "no-data"


def test_signing_in_again_brings_the_station_back(start_app):
    app = start_app()
    app.advance(600)
    app.station.cloud_password = "new password"
    app.script(lambda s: s.rotate_key("bmV3LWtleQ=="))
    assert phase(app) == "needs-login"

    wrong = app.client.put("/api/settings/cloud-account", json={**CREDENTIALS, "password": "old password"})
    assert wrong.status_code == 401
    assert wrong.json()["detail"]["code"] == "wrong-credentials"
    assert phase(app) == "needs-login"

    right = app.client.put("/api/settings/cloud-account", json={**CREDENTIALS, "password": "new password"})
    assert right.status_code == 200
    assert app.snapshot()["connection"] == "online"


def test_when_the_cloud_only_has_the_rejected_key_the_owner_is_asked_to_sign_in_again(start_app):
    app = start_app()
    app.advance(600)

    app.script(lambda s: s.rotate_key("bmV3LWtleQ==", cloud_knows=False))

    assert phase(app) == "needs-login"


def test_while_sign_in_is_needed_the_cloud_is_not_asked_again_but_the_link_is_retried(start_app):
    app = start_app()
    app.advance(600)
    app.station.cloud_password = "changed"
    app.script(lambda s: s.rotate_key("bmV3LWtleQ=="))
    assert phase(app) == "needs-login"
    asked = app.station.key_fetches

    app.advance(600)
    assert app.station.key_fetches == asked
    assert phase(app) == "needs-login"
    assert app.snapshot()["reconnect"]["retryAt"] is not None

    # e.g. it was a hiccup: the Station takes the key the dashboard still has again
    app.script(lambda s: s.rotate_key("c2ltdWxhdGVkLWtleQ=="))
    app.advance(60)
    assert app.snapshot()["connection"] == "online"


def test_while_the_cloud_is_unreachable_refreshing_the_key_is_retried_later(start_app):
    app = start_app()
    app.advance(600)
    app.station.cloud_available = False

    app.script(lambda s: s.rotate_key("bmV3LWtleQ=="))
    assert phase(app) == "waiting"

    app.station.cloud_available = True
    app.advance(retry_in(app))
    assert app.snapshot()["connection"] == "online"


def test_a_station_that_comes_back_but_stays_silent_is_stale_not_offline(start_app):
    app = start_app(battery=70, telemetry_interval_s=2)
    app.advance(600)
    app.update_station(silent=True)
    app.script(lambda s: s.set_reachable(False))
    assert app.snapshot()["connection"] == "offline"
    app.advance(300)

    app.script(lambda s: s.set_reachable(True))
    app.advance(60)

    snap = app.snapshot()
    assert snap["connection"] == "stale"  # the link is up; the Station just sends nothing
    assert snap["reconnect"] is None
    assert snap["battery"] == 70

    app.update_station(silent=False)
    app.advance(2)
    assert app.snapshot()["connection"] == "online"


def test_a_short_drop_does_not_reset_the_two_minutes_of_silence(start_app):
    app = start_app(telemetry_interval_s=2)
    app.advance(600)
    app.update_station(silent=True)
    app.advance(60)

    app.script(lambda s: s.drop_link())
    assert app.snapshot()["connection"] == "online"  # back at once, last Telemetry 60 s old

    app.advance(59)
    assert app.snapshot()["connection"] == "online"
    app.advance(2)
    assert app.snapshot()["connection"] == "stale"


def test_cloud_only_readings_keep_coming_while_the_link_is_down(start_app):
    app = start_app()
    app.script(lambda s: s.set_reachable(False))
    fetched = app.station.cloud_fetches

    app.advance(300)

    assert app.station.cloud_fetches == fetched + 1
    assert app.snapshot()["connection"] == "offline"


def test_controls_are_refused_while_offline_and_work_again_once_reconnected(start_app):
    app = start_app()
    app.script(lambda s: s.set_reachable(False))

    refused = app.control("led", "flash")
    assert refused.status_code == 503
    assert refused.json()["detail"]["code"] == "station-offline"

    app.script(lambda s: s.set_reachable(True))
    app.advance(retry_in(app))
    assert app.control("led", "flash").status_code == 200
