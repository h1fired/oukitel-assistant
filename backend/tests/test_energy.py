"""Daily Energy: the integral of the recorded Power, split by local calendar day."""

from datetime import timedelta, timezone

import pytest


def energy(app, days: int = 7) -> list[dict]:
    res = app.client.get(f"/api/stations/{app.station.station_id}/energy", params={"days": days})
    assert res.status_code == 200, res.text
    return res.json()["days"]


def test_daily_energy_is_the_integral_of_power(start_app):
    # START is 12:00 UTC = 14:00 local, so everything below happens on the same local day.
    app = start_app(battery=50, ac_input_w=300, port_power={"ac": 200})  # 300 W in, 200 W out

    app.advance(3600)  # 1 h
    app.push_reading(ac_input_w=0, port_power={"ac": 500})  # outage: 0 W in, 500 W out
    app.advance(1800)  # 30 min
    app.push_reading(port_power={"ac": 0})  # nothing plugged in any more
    app.advance(600)

    today = energy(app)[-1]
    assert today["day"] == "2026-01-15"
    assert today["inKWh"] == pytest.approx(0.3, abs=1e-3)  # 300 W x 1 h
    assert today["outKWh"] == pytest.approx(0.2 + 0.25, abs=1e-3)  # 200 W x 1 h + 500 W x 0.5 h
    assert today["ports"]["ac"] == pytest.approx(0.45, abs=1e-3)
    assert today["ports"]["usb1"] == pytest.approx(0, abs=1e-6)


def test_days_are_split_at_local_midnight(start_app):
    # A local time zone in which START (12:00 UTC) is 23:30 local on 2026-01-15.
    app = start_app(local_tz=timezone(timedelta(hours=11, minutes=30)), port_power={"ac": 100})

    app.advance(3600)  # 100 W from 23:30 to 00:30 local

    *_, yesterday, today = energy(app)
    assert (yesterday["day"], today["day"]) == ("2026-01-15", "2026-01-16")
    assert yesterday["outKWh"] == pytest.approx(0.05, abs=1e-3)
    assert today["outKWh"] == pytest.approx(0.05, abs=1e-3)


def test_days_without_any_history_have_no_energy(start_app):
    app = start_app(port_power={"ac": 100})
    app.advance(60)

    days = energy(app, days=7)

    assert [d["day"] for d in days] == [f"2026-01-{n:02d}" for n in range(9, 16)]
    assert days[0] == {"day": "2026-01-09", "inKWh": None, "outKWh": None, "ports": {}}
    assert days[-1]["outKWh"] > 0


def test_todays_energy_grows_as_the_day_progresses(start_app):
    app = start_app(battery=40, ac_input_w=400, port_power={"ac": 100})

    app.advance(900)
    first = energy(app, days=1)[0]
    app.advance(900)
    later = energy(app, days=1)[0]

    assert first["inKWh"] == pytest.approx(0.1, abs=1e-3)  # 400 W x 15 min
    assert later["inKWh"] == pytest.approx(0.2, abs=1e-3)
    assert later["outKWh"] == pytest.approx(0.05, abs=1e-3)  # 100 W x 30 min
