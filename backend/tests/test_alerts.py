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
