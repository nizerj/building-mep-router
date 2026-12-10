import json
import threading
import urllib.request
from pathlib import Path

from mep_router.model import load_building
from mep_router.router import route_all_v0
from mep_router.server import create_server
from mep_router.svg_viewer import render_layer_svg

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_svg_layer_slice_and_http_endpoints():
    grid = load_building(FIXTURES / "two_bed_apartment_mep.json")
    routing = route_all_v0(grid)
    svg = render_layer_svg(grid, z_level=5, routing=routing)
    assert svg.startswith("<svg ")
    assert "Z=5" in svg
    assert "</svg>" in svg

    server = create_server(port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/fixtures") as resp:
            data = json.loads(resp.read().decode("utf-8"))
        assert "two_bed_apartment_mep.json" in data["fixtures"]

        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/fixtures/two_bed_apartment_mep.json?z=5"
        ) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        assert payload["routedCount"] == 7
        assert payload["unroutedCount"] == 0
        assert "<svg" in payload["svg"]

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/route",
            data=json.dumps({"building": payload["building"], "zLevel": 2}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            routed = json.loads(resp.read().decode("utf-8"))
        assert routed["zLevel"] == 2
        assert "Z=2" in routed["svg"]
    finally:
        server.shutdown()
        server.server_close()
