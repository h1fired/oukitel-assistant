"""Cloud-only Readings: temperature and the output-voltage setting come from the vendor cloud.

The Station never sends them over the LAN, so the dashboard fetches them with the stored Cloud
Account on start and every 5 minutes, when the Station's preference allows it (on by default).
"""

from conftest import next_snapshot


def test_cloud_only_readings_are_fetched_on_start(start_app):
    app = start_app(temp_c=27, output_voltage=230)

    snap = app.snapshot()

    assert snap["tempC"] == 27
    assert snap["outputVoltage"] == 230


def test_cloud_only_readings_are_fetched_again_every_five_minutes(start_app):
    app = start_app(temp_c=27, output_voltage=230)
    app.station.temp_c = 31
    app.station.output_voltage = 220

    app.advance(299)
    assert app.snapshot()["tempC"] == 27

    app.advance(1)
    snap = app.snapshot()
    assert snap["tempC"] == 31
    assert snap["outputVoltage"] == 220
    assert app.station.cloud_fetches == 2


def test_a_change_in_cloud_only_readings_reaches_live_clients(start_app):
    app = start_app(temp_c=27, telemetry_interval_s=60)

    with app.live() as ws:
        next_snapshot(ws, lambda s: s["tempC"] == 27)
        app.station.temp_c = 35
        app.advance(300)
        snap = next_snapshot(ws, lambda s: s["tempC"] == 35)

    assert snap["connection"] == "online"


def test_a_failing_cloud_does_not_affect_lan_telemetry(start_app):
    app = start_app(battery=70, port_power={"ac": 100}, cloud_available=False, telemetry_interval_s=2)

    app.advance(600)
    app.push_reading(battery=69)

    snap = app.snapshot()
    assert snap["connection"] == "online"
    assert snap["battery"] == 69
    assert snap["outputW"] == 100
    assert snap["tempC"] is None
    assert snap["outputVoltage"] is None
    assert app.station.cloud_fetches == 3  # it kept trying


def test_cloud_only_readings_come_back_when_the_cloud_does(start_app):
    app = start_app(temp_c=27, cloud_available=False)
    assert app.snapshot()["tempC"] is None

    app.station.cloud_available = True
    app.advance(300)

    assert app.snapshot()["tempC"] == 27


def test_last_cloud_values_stay_through_short_outages_and_hide_when_too_old(start_app):
    app = start_app(temp_c=27, output_voltage=230)
    app.station.cloud_available = False

    app.advance(600)  # two failed fetches: ten minutes old is still worth showing
    assert app.snapshot()["tempC"] == 27

    app.advance(300)  # fifteen minutes without a fresh value: hidden rather than shown stale
    snap = app.snapshot()
    assert snap["tempC"] is None
    assert snap["outputVoltage"] is None
    assert snap["connection"] == "online"  # the LAN link is a separate matter


def test_wrong_cloud_password_is_a_cloud_failure_only(start_app):
    app = start_app(battery=55)
    app.station.cloud_password = "changed in the app"  # the stored Cloud Account is now out of date
    app.station.temp_c = 40

    app.advance(300)

    snap = app.snapshot()
    assert snap["tempC"] == 27  # the last value fetched with the old password
    assert snap["battery"] == 55
    assert snap["connection"] == "online"


def test_with_cloud_fetching_turned_off_nothing_is_fetched(start_app):
    app = start_app(battery=70)
    app.set_station_preferences(cloud_readings=False)
    app.restart()
    fetches_before = app.station.cloud_fetches

    app.advance(900)

    assert app.station.cloud_fetches == fetches_before
    snap = app.snapshot()
    assert snap["tempC"] is None
    assert snap["outputVoltage"] is None
    assert snap["connection"] == "online"
    assert snap["battery"] == 70


def test_turning_cloud_fetching_back_on_fetches_again(start_app):
    app = start_app(temp_c=27)
    app.set_station_preferences(cloud_readings=False)
    app.restart()
    app.set_station_preferences(cloud_readings=True)
    app.restart()

    assert app.snapshot()["tempC"] == 27
