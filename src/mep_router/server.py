"""Local HTTP server and Chrome layer-slice viewer for building-mep-router."""

from __future__ import annotations

import json
import os
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .bom import compute_bom
from .model import BuildingModelError, parse_building
from .router import route_all_v0
from .svg_viewer import render_layer_svg

PACKAGE_DIR = Path(__file__).resolve().parent
WEB_DIR = PACKAGE_DIR / "web"
ROOT_DIR = PACKAGE_DIR.parent.parent
FIXTURES_DIR = ROOT_DIR / "fixtures"


def list_fixtures() -> list[str]:
    if not FIXTURES_DIR.exists():
        return []
    return sorted(p.name for p in FIXTURES_DIR.iterdir() if p.is_file() and p.suffix == ".json")


def route_and_render(data: dict, z_level: int = 1, systems: set[str] | None = None) -> dict:
    grid = parse_building(data)
    z = max(0, min(z_level, grid.nz - 1))
    routing = route_all_v0(grid)
    bom = compute_bom(routing, grid.voxel_size_m)
    svg = render_layer_svg(grid, z_level=z, routing=routing, system_filter=systems)
    return {
        "name": grid.name,
        "dimensions": {
            "nx": grid.nx,
            "ny": grid.ny,
            "nz": grid.nz,
            "voxelSizeM": grid.voxel_size_m,
        },
        "zLevel": z,
        "routedCount": routing.routed_count,
        "unroutedCount": routing.unrouted_count,
        "bom": bom.to_dict(),
        "svg": svg,
        "routes": [
            {
                "id": r.request.id,
                "system": r.request.system,
                "found": r.found,
                "steps": r.step_count,
                "manhattanLB": r.manhattan_lower_bound,
            }
            for r in routing.routes
        ],
    }


class MepRouterHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, status: int, content_type: str, text: str) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/":
            html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
            self._send_text(HTTPStatus.OK, "text/html; charset=utf-8", html)
            return

        if parsed.path == "/api/fixtures":
            self._send_json(HTTPStatus.OK, {"fixtures": list_fixtures()})
            return

        if parsed.path.startswith("/api/fixtures/"):
            name = Path(unquote(parsed.path[len("/api/fixtures/") :])).name
            fpath = FIXTURES_DIR / name
            if not fpath.is_file() or fpath.suffix != ".json":
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Fixture '{name}' not found."})
                return
            qs = parse_qs(parsed.query)
            z = int(qs.get("z", ["1"])[0])
            raw_sys = qs.get("systems", [None])[0]
            sys_filter = set(raw_sys.split(",")) if raw_sys else None
            building_data = json.loads(fpath.read_text(encoding="utf-8"))
            payload = route_and_render(building_data, z_level=z, systems=sys_filter)
            self._send_json(HTTPStatus.OK, {"building": building_data, **payload})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path != "/api/route":
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return

        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        try:
            body = json.loads(raw)
            building_data = body.get("building", body)
            z = int(body.get("zLevel", 1))
            systems = set(body["systems"]) if body.get("systems") else None
            payload = route_and_render(building_data, z_level=z, systems=systems)
            self._send_json(HTTPStatus.OK, payload)
        except (json.JSONDecodeError, BuildingModelError, ValueError, KeyError) as exc:
            self._send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(exc)})


def create_server(host: str = "127.0.0.1", port: int = 8010) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), MepRouterHandler)


def main() -> None:
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8010"))
    server = create_server(host=host, port=port)
    print(f"building-mep-router listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    main()
