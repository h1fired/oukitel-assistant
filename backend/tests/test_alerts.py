"""Alerts raised from the Station's situation, through the API with a fake Clock."""

from conftest import START


def kinds(alerts: list[dict]) -> list[str]:
    return [a["kind"] for a in alerts]


def test_mains_lost_after_thirty_seconds_without_input(start_app):
    app = start_app(battery=80, ac_input_w=400, loads={"ac": 100})
    app.push_reading(ac_input_w=0)

    app.advance(29)
    assert app.alerts() == []

    app.advance(1)
    [alert] = app.alerts()
    assert alert["kind"] == "mains-lost"
    assert alert["severity"] == "critical"
    assert alert["active"] is True
    assert alert["at"] == (START + 30) * 1000


def test_a_moment_without_input_is_not_an_outage(start_app):
    app = start_app(battery=80, ac_input_w=400, loads={"ac": 100})
    app.push_reading(ac_input_w=0)
    app.advance(20)
    app.push_reading(ac_input_w=400)

    app.advance(60)

    assert app.alerts() == []


def test_mains_restored_after_thirty_seconds_of_input_following_a_loss(start_app):
    app = start_app(battery=80, ac_input_w=400, loads={"ac": 100})
    app.push_reading(ac_input_w=0)
    app.advance(30)
    restored_at = START + 30

    app.push_reading(ac_input_w=400)
    app.advance(29)
    assert kinds(app.alerts()) == ["mains-lost"]

    app.advance(1)
    restored, lost = app.alerts()
    assert restored["kind"] == "mains-restored"
    assert restored["severity"] == "info"
    assert restored["active"] is False
    assert restored["at"] == (restored_at + 30) * 1000
    assert lost["active"] is False
    assert lost["endedAt"] == (restored_at + 30) * 1000


def test_input_returning_only_briefly_does_not_restore_mains(start_app):
    app = start_app(battery=80, ac_input_w=400, loads={"ac": 100})
    app.push_reading(ac_input_w=0)
    app.advance(30)

    app.push_reading(ac_input_w=400)
    app.advance(10)
    app.push_reading(ac_input_w=0)
    app.advance(60)

    [lost] = app.alerts()
    assert lost["kind"] == "mains-lost"
    assert lost["active"] is True


def test_input_present_from_the_start_raises_nothing(start_app):
    app = start_app(battery=80, ac_input_w=400, loads={"ac": 100})

    app.advance(120)

    assert app.alerts() == []


def test_low_battery_fires_once_on_battery_below_twenty_percent(start_app):
    app = start_app(battery=22, loads={"ac": 100})  # an outage from the start
    app.advance(30)
    assert kinds(app.alerts()) == ["mains-lost"]

    app.push_reading(battery=20)
    assert kinds(app.alerts()) == ["mains-lost"]

    app.push_reading(battery=19)
    low = app.alerts()[0]
    assert low["kind"] == "low-battery"
    assert low["severity"] == "critical"
    assert low["active"] is True

    app.push_reading(battery=18)
    app.push_reading(battery=17)
    assert kinds(app.alerts()) == ["low-battery", "mains-lost"]


def test_low_battery_does_not_flap_around_the_threshold_and_rearms_five_points_above(start_app):
    app = start_app(battery=19, loads={"ac": 100})
    assert kinds(app.alerts()) == ["low-battery"]

    for level in (20, 19, 21, 18, 24, 19):
        app.push_reading(battery=level)
    assert kinds(app.alerts()) == ["low-battery"]

    app.push_reading(battery=25)  # threshold + 5: re-armed, and the Alert is over
    [low] = app.alerts()
    assert low["active"] is False

    app.push_reading(battery=19)
    assert kinds(app.alerts()) == ["low-battery", "low-battery"]


def test_low_battery_needs_the_station_on_battery(start_app):
    app = start_app(battery=15, ac_input_w=400, loads={"ac": 100})

    app.advance(60)

    assert app.alerts() == []


def test_low_battery_alert_ends_when_power_returns(start_app):
    app = start_app(battery=15, loads={"ac": 100})
    app.push_reading(ac_input_w=400)

    [low] = app.alerts()
    assert low["kind"] == "low-battery"
    assert low["active"] is False


def test_low_battery_threshold_comes_from_the_station_preferences(start_app):
    app = start_app(battery=35, loads={"ac": 100})
    app.set_station_preferences(low_battery_pct=30)
    app.restart()

    app.push_reading(battery=31)
    assert "low-battery" not in kinds(app.alerts())

    app.push_reading(battery=29)
    assert kinds(app.alerts()) == ["low-battery"]


def test_station_silent_for_over_two_minutes_raises_offline(start_app):
    app = start_app(battery=70, ac_input_w=400, loads={"ac": 100})
    app.update_station(silent=True)

    app.advance(119)
    assert app.alerts() == []

    app.advance(2)
    [offline] = app.alerts()
    assert offline["kind"] == "station-offline"
    assert offline["severity"] == "warning"
    assert offline["active"] is True

    app.update_station(silent=False)
    app.advance(2)
    [offline] = app.alerts()
    assert offline["active"] is False


def test_station_unreachable_for_over_two_minutes_raises_offline(start_app):
    app = start_app(battery=70, ac_input_w=400, loads={"ac": 100})
    app.station.host = "192.168.1.99"  # it moved; nothing answers where it used to be
    app.restart()

    app.advance(119)
    assert app.alerts() == []

    app.advance(2)
    assert kinds(app.alerts()) == ["station-offline"]


def test_battery_full_fires_once_when_it_reaches_one_hundred(start_app):
    app = start_app(battery=98, ac_input_w=400, loads={"ac": 100})
    app.push_reading(battery=99)
    assert app.alerts() == []

    app.push_reading(battery=100)
    [full] = app.alerts()
    assert full["kind"] == "battery-full"
    assert full["severity"] == "info"
    assert full["active"] is False

    for level in (99, 100, 97, 100):  # a full battery topping itself up
        app.push_reading(battery=level)
    assert kinds(app.alerts()) == ["battery-full"]


def test_battery_full_rearms_after_the_battery_drops_to_ninety_five(start_app):
    app = start_app(battery=99, ac_input_w=400, loads={"ac": 100})
    app.push_reading(battery=100)

    app.push_reading(battery=95)
    app.push_reading(battery=100)

    assert kinds(app.alerts()) == ["battery-full", "battery-full"]


def test_a_station_already_full_when_watching_starts_raises_nothing(start_app):
    app = start_app(battery=100, ac_input_w=400, loads={"ac": 100})

    app.advance(60)

    assert app.alerts() == []
