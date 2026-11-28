"""Production serving: the API and the built frontend come from one server."""


def test_the_built_frontend_is_served_at_the_root(start_app, tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><title>Oukitel Assistant</title>")
    (dist / "manifest.webmanifest").write_text('{"name": "Oukitel Assistant"}')

    app = start_app(frontend_dist=dist)

    page = app.client.get("/")
    assert page.status_code == 200
    assert "Oukitel Assistant" in page.text
    assert app.client.get("/manifest.webmanifest").json() == {"name": "Oukitel Assistant"}
