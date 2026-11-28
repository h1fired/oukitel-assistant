"""Live Station snapshot over the WebSocket."""

from conftest import START, next_snapshot, online


def test_connecting_client_receives_the_current_snapshot(start_app):
    app = start_app(battery=40, input_w=0, output_w=120)

    with app.live() as ws:
        snap = next_snapshot(ws, online)

    assert snap["battery"] == 40
    assert snap["inputW"] == 0
    assert snap["outputW"] == 120
    assert snap["name"] == "Demo Station"
    assert snap["lastUpdate"] == START * 1000
