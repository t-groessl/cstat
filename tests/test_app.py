from pathlib import Path

from shiny.express import wrap_express_app
from starlette.testclient import TestClient


def test_app_serves_index():
    app = wrap_express_app(Path("app/app.py"))
    with TestClient(app) as client:
        r = client.get("/")
        lib = client.get("/maplibre-gl.js")
    assert lib.status_code == 200 and "MapLibre" in lib.text[:200]
    assert 'id="map"' in r.text and "map-stations" in r.text  # map.js inlined: ui.include_js(..., method="inline")
    assert r.status_code == 200 and "Zugverspätungen explorieren" in r.text and "Karte" in r.text
