"""Automations, through the API with a fake Clock.

The fake Clock starts on Thursday 2026-01-15 at 14:00 local time (UTC+2, see conftest).
"""

from __future__ import annotations

from typing import Any

from conftest import START, Harness, receive_json

HOUR = 3600.0


# ---- helpers -------------------------------------------------------------
def automations_url(app: Harness) -> str:
    return f"/api/stations/{app.station.station_id}/automations"


def create(app: Harness, **body: Any):
    automation = {
        "name": "Test",
        "enabled": True,
        "trigger": {"type": "time", "at": "23:00"},
        "conditions": {},
        "actions": [{"control": "led", "value": "high"}],
        **body,
    }
    return app.client.post(automations_url(app), json=automation)


def created(app: Harness, **body: Any) -> dict:
    res = create(app, **body)
    assert res.status_code == 201, res.text
    return res.json()["automation"]


def runs(app: Harness) -> list[dict]:
    res = app.client.get(f"/api/stations/{app.station.station_id}/automation-runs")
    assert res.status_code == 200, res.text
    return res.json()["runs"]


def outcomes(app: Harness) -> list[tuple[str, str]]:
    """(name, outcome) of the recent Automation runs, newest first."""
    return [(r["name"], r["outcome"]) for r in runs(app)]


def control_value(app: Harness, control: str) -> Any:
    return app.snapshot()["controls"][control]["value"]


def port_on(app: Harness, port: str) -> bool:
    return next(p for p in app.snapshot()["ports"] if p["id"] == port)["on"]


# ---- managing Automations -----------------------------------------------
def test_a_new_station_has_no_automations(start_app):
    app = start_app()
    res = app.client.get(automations_url(app))
    assert res.status_code == 200
    assert res.json() == {"paused": False, "automations": []}


def test_create_list_update_and_delete(start_app):
    app = start_app()
    a = created(app, name="LED at night")
    assert a["id"] > 0
    assert a["guarded"] is False
    assert app.client.get(automations_url(app)).json()["automations"] == [a]

    res = app.client.put(f"{automations_url(app)}/{a['id']}", json={**a, "name": "LED late", "enabled": False})
    assert res.status_code == 200, res.text
    assert res.json()["automation"]["name"] == "LED late"
    assert res.json()["automation"]["enabled"] is False

    assert app.client.delete(f"{automations_url(app)}/{a['id']}").status_code == 204
    assert app.client.get(automations_url(app)).json()["automations"] == []


def test_automations_survive_a_restart(start_app):
    app = start_app()
    a = created(app)
    app.restart()
    assert app.client.get(automations_url(app)).json()["automations"] == [a]


def test_unknown_automation_is_404(start_app):
    app = start_app()
    res = app.client.put(f"{automations_url(app)}/999", json={"name": "x", "enabled": True,
                         "trigger": {"type": "time", "at": "23:00"}, "conditions": {},
                         "actions": [{"control": "led", "value": "off"}]})
    assert res.status_code == 404
    assert res.json()["detail"]["code"] == "unknown-automation"


def test_invalid_automations_are_refused_with_the_field(start_app):
    app = start_app()
    cases = [
        ({"trigger": {"type": "time", "at": "25:00"}}, "trigger.at"),
        ({"trigger": {"type": "time", "at": "23:00", "days": [7]}}, "trigger.days"),
        ({"trigger": {"type": "battery", "direction": "below", "pct": 120}}, "trigger.pct"),
        ({"trigger": {"type": "idle", "control": "led", "watts": 2, "minutes": 20}}, "trigger.control"),
        ({"trigger": {"type": "idle", "control": "acPort", "watts": 2, "minutes": 0}}, "trigger.minutes"),
        ({"actions": []}, "actions"),
        ({"actions": [{"control": "acChargingSpeed", "value": 101}]}, "actions.0.value"),
        ({"actions": [{"control": "usbPort", "value": False}]}, "actions.0.control"),  # not on p11uve
        ({"conditions": {"window": {"from": "23:00", "to": "7:00"}}}, "conditions.window"),
        ({"name": ""}, "name"),
    ]
    for body, field in cases:
        res = create(app, **body)
        assert res.status_code == 422, (body, res.text)
        assert res.json()["detail"]["code"] == "invalid-automation", body
        assert res.json()["detail"]["field"] == field, body


def test_output_frequency_and_voltage_are_not_allowed_in_automations(start_app):
    app = start_app()
    for control, value in (("outputFrequency", 60), ("outputVoltage", 220)):
        res = create(app, actions=[{"control": control, "value": value}], confirmed=True)
        assert res.status_code == 422
        assert res.json()["detail"]["field"] == "actions.0.control"


def test_an_enabled_automation_that_can_cut_power_needs_confirmation(start_app):
    app = start_app()
    body = {"actions": [{"control": "dcPort", "value": False}]}

    res = create(app, **body)
    assert res.status_code == 409
    assert res.json()["detail"]["code"] == "confirmation-required"
    assert "Car DC" in res.json()["detail"]["message"]

    a = created(app, **body, confirmed=True)
    assert a["guarded"] is True


def test_a_disabled_guarded_automation_needs_confirmation_only_when_enabled(start_app):
    app = start_app()
    a = created(app, enabled=False, actions=[{"control": "acPort", "value": False}])
    url = f"{automations_url(app)}/{a['id']}"

    assert app.client.put(url, json={**a, "enabled": True}).status_code == 409
    assert app.client.put(url, json={**a, "enabled": True, "confirmed": True}).status_code == 200


# ---- time trigger ----------------------------------------------------------
def test_a_time_automation_runs_at_its_local_time(start_app):
    app = start_app()
    created(app, name="LED on", trigger={"type": "time", "at": "23:00"}, actions=[{"control": "led", "value": "high"}])

    app.advance(9 * HOUR - 60)  # 22:59
    assert runs(app) == []
    assert control_value(app, "led") == "off"

    app.advance(60)  # 23:00
    [run] = runs(app)
    assert run["name"] == "LED on"
    assert run["outcome"] == "done"
    assert run["at"] == (START + 9 * HOUR) * 1000
    assert control_value(app, "led") == "high"


def test_a_time_automation_runs_every_day(start_app):
    app = start_app()
    created(app, trigger={"type": "time", "at": "15:00"})
    app.advance(HOUR)
    app.advance(24 * HOUR)
    assert outcomes(app) == [("Test", "done"), ("Test", "done")]


def test_a_time_automation_only_runs_on_its_days(start_app):
    app = start_app()
    created(app, trigger={"type": "time", "at": "15:00", "days": [4]})  # Fridays only (0 = Monday)
    app.advance(HOUR)  # Thursday 15:00
    assert runs(app) == []
    app.advance(24 * HOUR)  # Friday 15:00
    assert len(runs(app)) == 1


def test_night_charging_pair(start_app):
    app = start_app(ac_input_w=500)
    created(app, name="Fast at night", trigger={"type": "time", "at": "23:00"},
            actions=[{"control": "acChargingSpeed", "value": 100}])
    created(app, name="Slow by day", trigger={"type": "time", "at": "07:00"},
            actions=[{"control": "acChargingSpeed", "value": 30}])

    app.advance(9 * HOUR)
    assert control_value(app, "acChargingSpeed") == 100
    app.advance(8 * HOUR)
    assert control_value(app, "acChargingSpeed") == 30
    assert outcomes(app) == [("Slow by day", "done"), ("Fast at night", "done")]


def test_a_disabled_automation_never_runs(start_app):
    app = start_app()
    created(app, enabled=False, trigger={"type": "time", "at": "15:00"})
    app.advance(2 * HOUR)
    assert runs(app) == []


def test_a_manual_change_holds_until_the_next_trigger(start_app):
    app = start_app()
    created(app, trigger={"type": "time", "at": "15:00"}, actions=[{"control": "led", "value": "high"}])
    app.advance(HOUR)
    assert app.control("led", "off").status_code == 200
    app.advance(HOUR)
    assert control_value(app, "led") == "off"


def test_simultaneous_automations_run_in_list_order(start_app):
    app = start_app()
    created(app, name="First", trigger={"type": "time", "at": "15:00"}, actions=[{"control": "led", "value": "high"}])
    created(app, name="Second", trigger={"type": "time", "at": "15:00"}, actions=[{"control": "led", "value": "flash"}])
    app.advance(HOUR)
    assert outcomes(app) == [("Second", "done"), ("First", "done")]
    assert control_value(app, "led") == "flash"


# ---- conditions -----------------------------------------------------------
def test_unmet_conditions_skip_the_run(start_app):
    # on mains (with a load, so input stays above 0 once the battery is full)
    app = start_app(ac_input_w=400, port_power={"ac": 50})
    created(app, trigger={"type": "time", "at": "15:00"}, conditions={"source": "battery"})
    app.advance(HOUR)
    [run] = runs(app)
    assert run["outcome"] == "skipped"
    assert control_value(app, "led") == "off"


def test_met_conditions_let_it_run(start_app):
    app = start_app(battery=40)  # on battery
    created(app, trigger={"type": "time", "at": "15:00"},
            conditions={"source": "battery", "batteryBelow": 50, "window": {"from": "14:30", "to": "02:00"}})
    app.advance(HOUR)
    assert outcomes(app) == [("Test", "done")]


def test_time_window_wrapping_midnight(start_app):
    app = start_app()
    created(app, trigger={"type": "time", "at": "15:00"}, conditions={"window": {"from": "23:00", "to": "07:00"}})
    created(app, name="Night", trigger={"type": "time", "at": "01:00"}, conditions={"window": {"from": "23:00", "to": "07:00"}})
    app.advance(12 * HOUR)  # through 15:00 and 01:00
    assert outcomes(app) == [("Night", "done"), ("Test", "skipped")]


# ---- battery trigger ------------------------------------------------------
def test_battery_dropping_below_runs_once_and_rearms(start_app):
    app = start_app(battery=40)
    created(app, name="Save", trigger={"type": "battery", "direction": "below", "pct": 30},
            actions=[{"control": "dcPort", "value": False}], confirmed=True)

    app.push_reading(battery=29)
    app.advance(2)
    assert outcomes(app) == [("Save", "done")]
    assert port_on(app, "dc") is False

    app.push_reading(battery=28)
    app.push_reading(battery=31)  # not 2 points above: still disarmed
    app.push_reading(battery=29)
    app.advance(2)
    assert len(runs(app)) == 1

    app.push_reading(battery=33)
    app.push_reading(battery=29)
    app.advance(2)
    assert len(runs(app)) == 2


def test_starting_below_the_level_is_not_a_crossing(start_app):
    app = start_app(battery=20)
    created(app, trigger={"type": "battery", "direction": "below", "pct": 30})
    app.advance(10)
    assert runs(app) == []


def test_battery_rising_above(start_app):
    app = start_app(battery=70)
    created(app, trigger={"type": "battery", "direction": "above", "pct": 80})
    app.push_reading(battery=80)
    app.advance(2)
    assert len(runs(app)) == 1


# ---- mains trigger --------------------------------------------------------
def test_mains_lost_and_restored_triggers(start_app):
    app = start_app(battery=80, ac_input_w=400, port_power={"ac": 50})
    created(app, name="Lost", trigger={"type": "mains", "event": "lost"}, actions=[{"control": "led", "value": "sos"}])
    created(app, name="Back", trigger={"type": "mains", "event": "restored"},
            actions=[{"control": "acChargingSpeed", "value": 100}])

    app.push_reading(ac_input_w=0)
    app.advance(29)
    assert runs(app) == []
    app.advance(1)
    assert outcomes(app) == [("Lost", "done")]
    assert control_value(app, "led") == "sos"

    app.push_reading(ac_input_w=400)
    app.advance(30)
    assert outcomes(app) == [("Back", "done"), ("Lost", "done")]


# ---- idle trigger ----------------------------------------------------------
def test_an_idle_port_is_turned_off(start_app):
    app = start_app(ac_input_w=400, port_power={"ac": 1})
    created(app, name="AC idle", trigger={"type": "idle", "control": "acPort", "watts": 2, "minutes": 20},
            actions=[{"control": "acPort", "value": False}], confirmed=True)

    app.advance(20 * 60 - 10)
    assert runs(app) == []
    app.advance(12)
    assert outcomes(app) == [("AC idle", "done")]
    assert port_on(app, "ac") is False


def test_a_port_drawing_power_is_not_idle(start_app):
    app = start_app(ac_input_w=400, port_power={"ac": 1})
    created(app, trigger={"type": "idle", "control": "acPort", "watts": 2, "minutes": 20},
            actions=[{"control": "acPort", "value": False}], confirmed=True)
    app.advance(10 * 60)
    app.push_reading(port_power={"ac": 5})
    app.advance(15 * 60)
    app.push_reading(port_power={"ac": 1})
    app.advance(15 * 60)
    assert runs(app) == []
    app.advance(5 * 60 + 2)
    assert len(runs(app)) == 1


# ---- pause, failures, missed ----------------------------------------------
def test_pausing_all_automations_skips_their_runs(start_app):
    app = start_app()
    created(app, trigger={"type": "time", "at": "15:00"})
    res = app.client.put(f"/api/stations/{app.station.station_id}/automations-paused", json={"paused": True})
    assert res.status_code == 200
    assert app.client.get(automations_url(app)).json()["paused"] is True

    app.advance(HOUR)
    [run] = runs(app)
    assert run["outcome"] == "skipped"
    assert control_value(app, "led") == "off"


def test_an_action_on_an_offline_station_is_retried_when_it_comes_back(start_app):
    app = start_app()
    created(app, trigger={"type": "time", "at": "15:00"})
    app.advance(HOUR - 30)
    app.script(lambda s: s.set_reachable(False))
    app.script(lambda s: s.drop_link())
    app.advance(30)  # 15:00, the Station is away
    assert runs(app) == []  # still trying

    app.script(lambda s: s.set_reachable(True))
    app.advance(4 * 60)
    assert outcomes(app) == [("Test", "done")]
    assert control_value(app, "led") == "high"


def test_an_action_fails_when_the_station_stays_away(start_app):
    app = start_app()
    created(app, trigger={"type": "time", "at": "15:00"})
    app.advance(HOUR - 30)
    app.script(lambda s: s.set_reachable(False))
    app.script(lambda s: s.drop_link())
    app.advance(30 + 5 * 60 + 5)
    [run] = runs(app)
    assert run["outcome"] == "failed"
    assert run["detail"]


def test_a_run_missed_while_the_dashboard_was_down_is_recorded_as_skipped(start_app):
    app = start_app()
    created(app, name="Night", trigger={"type": "time", "at": "23:00"})
    app.advance(HOUR)
    app.restart(after=10 * HOUR)  # the dashboard is down past 23:00
    [run] = runs(app)
    assert run["name"] == "Night"
    assert run["outcome"] == "skipped"
    assert "running" in run["detail"]


# ---- delivery --------------------------------------------------------------
def test_runs_are_pushed_over_the_websocket(start_app):
    app = start_app()
    created(app, trigger={"type": "time", "at": "15:00"})
    app.advance(HOUR - 1)
    with app.live() as ws:
        app.advance(2)
        for _ in range(50):
            msg = receive_json(ws)
            if msg["type"] == "automation-run":
                assert msg["run"]["outcome"] == "done"
                break
        else:
            raise AssertionError("no automation-run message")


def test_notifiers_hear_about_runs(start_app):
    heard: list[Any] = []

    class Recorder:
        def alert_raised(self, alert): ...
        def alert_ended(self, alert): ...
        def automation_ran(self, run):
            heard.append(run)

    app = start_app(notifiers=[Recorder()])
    created(app, trigger={"type": "time", "at": "15:00"})
    app.advance(HOUR)
    assert [r.outcome for r in heard] == ["done"]


def test_deleting_an_automation_stops_it(start_app):
    app = start_app()
    a = created(app, trigger={"type": "time", "at": "15:00"})
    app.client.delete(f"{automations_url(app)}/{a['id']}")
    app.advance(2 * HOUR)
    assert runs(app) == []
