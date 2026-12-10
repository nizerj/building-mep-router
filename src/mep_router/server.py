"""Local HTTP server and Chrome layer-slice viewer for building-mep-router."""

from __future__ import annotations

import json
import os
from collections import defaultdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .bom import compute_bom, count_elbows, count_vertical_transitions
from .model import BuildingGrid, BuildingModelError, CellType, parse_building
from .router import AStarConfig, ClashRecord, route_all_astar, route_all_v0
from .svg_viewer import render_layer_svg

PACKAGE_DIR = Path(__file__).resolve().parent
WEB_DIR = PACKAGE_DIR / "web"
ROOT_DIR = PACKAGE_DIR.parent.parent
FIXTURES_DIR = ROOT_DIR / "fixtures"


def list_fixtures() -> list[str]:
    if not FIXTURES_DIR.exists():
        return []
    return sorted(p.name for p in FIXTURES_DIR.iterdir() if p.is_file() and p.suffix == ".json")


def _parse_astar_config(raw_cfg: dict | None) -> AStarConfig | None:
    if not raw_cfg:
        return None
    if not isinstance(raw_cfg, dict):
        raise ValueError("'astarConfig' must be a JSON object.")
    kwargs: dict = {}
    if "bendPenalty" in raw_cfg:
        kwargs["bend_penalty"] = float(raw_cfg["bendPenalty"])
    if "verticalPenalty" in raw_cfg:
        kwargs["vertical_penalty"] = float(raw_cfg["verticalPenalty"])
    elif "riserPenalty" in raw_cfg:
        kwargs["vertical_penalty"] = float(raw_cfg["riserPenalty"])
    if "clashPenalty" in raw_cfg:
        kwargs["clash_penalty"] = float(raw_cfg["clashPenalty"])
    if "sameSystemClashPenalty" in raw_cfg:
        kwargs["same_system_clash_penalty"] = float(raw_cfg["sameSystemClashPenalty"])
    if "clearancePenalty" in raw_cfg:
        kwargs["clearance_penalty"] = float(raw_cfg["clearancePenalty"])
    if "clearanceRadius" in raw_cfg:
        kwargs["clearance_radius"] = int(raw_cfg["clearanceRadius"])
    if "enforceDrainNonClimbing" in raw_cfg:
        kwargs["enforce_drain_non_climbing"] = bool(raw_cfg["enforceDrainNonClimbing"])
    if "systemPriority" in raw_cfg:
        kwargs["system_priority"] = tuple(str(s) for s in raw_cfg["systemPriority"])
    return AStarConfig(**kwargs)


def _layer_roles(grid: BuildingGrid) -> list[str]:
    roles: list[str] = []
    for z in range(grid.nz):
        types = {
            grid.cells[z][y][x]
            for y in range(grid.ny)
            for x in range(grid.nx)
        }
        if CellType.FLOOR_SLAB in types and CellType.AIR not in types and CellType.PLENUM not in types:
            roles.append("Floor Slab")
        elif CellType.PLENUM in types:
            roles.append("Ceiling Plenum")
        else:
            roles.append("Room Level")
    return roles


def _route_clash_details(clashes: tuple[ClashRecord, ...]) -> dict[str, dict]:
    shared: dict[str, int] = defaultdict(int)
    clearance: dict[str, int] = defaultdict(int)
    peers: dict[str, set[str]] = defaultdict(set)

    for c in clashes:
        if c.kind == "shared_voxel":
            shared[c.route_a] += 1
            shared[c.route_b] += 1
        else:
            clearance[c.route_a] += 1
            clearance[c.route_b] += 1
        peers[c.route_a].add(f"{c.route_b} ({c.system_b})")
        peers[c.route_b].add(f"{c.route_a} ({c.system_a})")

    details: dict[str, dict] = {}
    for rid in set(shared) | set(clearance):
        sh = shared[rid]
        cl = clearance[rid]
        parts: list[str] = []
        if sh:
            parts.append(f"{sh} shared")
        if cl:
            parts.append(f"{cl} clearance")
        details[rid] = {
            "sharedClashCount": sh,
            "clearanceClashCount": cl,
            "clashCount": sh + cl,
            "clashStatus": f"{', '.join(parts)} vs {', '.join(sorted(peers[rid]))}",
        }
    return details


def route_and_render(
    data: dict,
    z_level: int = 1,
    systems: set[str] | None = None,
    mode: str = "astar",
    astar_config: AStarConfig | None = None,
    clearance_voxels: int = 0,
) -> dict:
    grid = parse_building(data)
    z = max(0, min(z_level, grid.nz - 1))
    normalized_mode = mode.strip().lower()
    if normalized_mode == "astar":
        routing = route_all_astar(grid, config=astar_config, clearance_voxels=clearance_voxels)
    elif normalized_mode in {"v0", "v0_bfs", "bfs"}:
        routing = route_all_v0(grid, clearance_voxels=clearance_voxels)
    else:
        raise ValueError(f"Unsupported routing mode '{mode}'. Use 'astar' or 'v0_bfs'.")

    bom = compute_bom(routing, grid.voxel_size_m)
    svg = render_layer_svg(grid, z_level=z, routing=routing, system_filter=systems)
    clash_by_route = _route_clash_details(routing.clashes)
    drain_by_route = {d.route_id: d for d in routing.drain_diagnostics}

    routes_payload: list[dict] = []
    for r in routing.routes:
        cinfo = clash_by_route.get(
            r.request.id,
            {
                "sharedClashCount": 0,
                "clearanceClashCount": 0,
                "clashCount": 0,
                "clashStatus": "Clean (0 clashes)",
            },
        )
        ddiag = drain_by_route.get(r.request.id)
        drain_status = None
        if ddiag is not None:
            if not r.found:
                drain_status = "UNROUTED"
            elif ddiag.has_upward_climb:
                drain_status = "FAIL"
            elif ddiag.has_flat_segment:
                drain_status = "WARN"
            else:
                drain_status = "VALID"

        routes_payload.append(
            {
                "id": r.request.id,
                "system": r.request.system,
                "found": r.found,
                "steps": r.step_count,
                "lengthM": round(r.step_count * grid.voxel_size_m, 3),
                "manhattanLB": r.manhattan_lower_bound,
                "elbows": count_elbows(r.coords),
                "verticalTransitions": count_vertical_transitions(r.coords),
                "source": list(r.request.source),
                "target": list(r.request.target),
                "fixtureId": r.request.fixture_id,
                "coords": [list(c) for c in r.coords],
                "clashCount": cinfo["clashCount"],
                "sharedClashCount": cinfo["sharedClashCount"],
                "clearanceClashCount": cinfo["clearanceClashCount"],
                "clashStatus": cinfo["clashStatus"],
                "drainStatus": drain_status,
            }
        )

    return {
        "name": grid.name,
        "mode": routing.mode,
        "dimensions": {
            "nx": grid.nx,
            "ny": grid.ny,
            "nz": grid.nz,
            "voxelSizeM": grid.voxel_size_m,
        },
        "layerRoles": _layer_roles(grid),
        "zLevel": z,
        "routedCount": routing.routed_count,
        "unroutedCount": routing.unrouted_count,
        "routingOrder": [r.request.id for r in routing.routes],
        "collisionVoxels": [list(c) for c in routing.collision_voxels],
        "clashes": [
            {
                "kind": c.kind,
                "coord": list(c.coord),
                "otherCoord": list(c.other_coord),
                "routeA": c.route_a,
                "routeB": c.route_b,
                "systemA": c.system_a,
                "systemB": c.system_b,
                "distanceVoxels": c.distance_voxels,
                "crossSystem": c.cross_system,
            }
            for c in routing.clashes
        ],
        "drainDiagnostics": [
            {
                "routeId": d.route_id,
                "valid": d.valid,
                "hasUpwardClimb": d.has_upward_climb,
                "hasFlatSegment": d.has_flat_segment,
                "climbingSegments": [[list(a), list(b)] for a, b in d.climbing_segments],
                "flatSegments": [[list(a), list(b)] for a, b in d.flat_segments],
                "netDropVoxels": d.net_drop_voxels,
                "slopeRatio": d.slope_ratio,
                "message": d.message,
            }
            for d in routing.drain_diagnostics
        ],
        "bom": bom.to_dict(),
        "bomCsv": bom.to_csv(),
        "svg": svg,
        "routes": routes_payload,
        "grid": {
            "cells": [[[cell.value for cell in row] for row in layer] for layer in grid.cells],
            "fixtures": [
                {
                    "id": fx.id,
                    "kind": fx.kind,
                    "room": fx.room,
                    "coord": list(fx.coord),
                    "systems": list(fx.systems),
                }
                for fx in grid.fixtures
            ],
            "shafts": [
                {
                    "id": sh.id,
                    "x": sh.x,
                    "y": sh.y,
                    "zMin": sh.z_min,
                    "zMax": sh.z_max,
                    "systems": list(sh.systems),
                }
                for sh in grid.shafts
            ],
        },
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

    def _send_text(
        self,
        status: int,
        content_type: str,
        text: str,
        *,
        disposition: str | None = None,
    ) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if disposition:
            self.send_header("Content-Disposition", disposition)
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

        if parsed.path.startswith("/api/fixtures/") and parsed.path.endswith("/bom.csv"):
            rel = unquote(parsed.path[len("/api/fixtures/") : -len("/bom.csv")])
            name = Path(rel).name
            fpath = FIXTURES_DIR / name
            if not fpath.is_file() or fpath.suffix != ".json":
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Fixture '{name}' not found."})
                return
            qs = parse_qs(parsed.query, keep_blank_values=True)
            try:
                mode = qs.get("mode", ["astar"])[0]
                clearance_voxels = int(qs.get("clearance", ["0"])[0])
                building_data = json.loads(fpath.read_text(encoding="utf-8"))
                payload = route_and_render(
                    building_data,
                    z_level=1,
                    mode=mode,
                    clearance_voxels=clearance_voxels,
                )
            except (json.JSONDecodeError, BuildingModelError, ValueError, KeyError) as exc:
                self._send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(exc)})
                return
            filename = f"{fpath.stem}-bom.csv"
            self._send_text(
                HTTPStatus.OK,
                "text/csv; charset=utf-8",
                payload["bomCsv"],
                disposition=f'attachment; filename="{filename}"',
            )
            return

        if parsed.path.startswith("/api/fixtures/"):
            name = Path(unquote(parsed.path[len("/api/fixtures/") :])).name
            fpath = FIXTURES_DIR / name
            if not fpath.is_file() or fpath.suffix != ".json":
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Fixture '{name}' not found."})
                return
            qs = parse_qs(parsed.query, keep_blank_values=True)
            try:
                z = int(qs.get("z", ["1"])[0])
                mode = qs.get("mode", ["astar"])[0]
                clearance_voxels = int(qs.get("clearance", ["0"])[0])
                if "systems" in qs:
                    raw_sys = qs["systems"][0]
                    sys_filter: set[str] | None = {s for s in raw_sys.split(",") if s}
                else:
                    sys_filter = None
                building_data = json.loads(fpath.read_text(encoding="utf-8"))
                payload = route_and_render(
                    building_data,
                    z_level=z,
                    systems=sys_filter,
                    mode=mode,
                    clearance_voxels=clearance_voxels,
                )
            except (json.JSONDecodeError, BuildingModelError, ValueError, KeyError) as exc:
                self._send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(exc)})
                return
            self._send_json(HTTPStatus.OK, {"building": building_data, **payload})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path not in {"/api/route", "/api/bom.csv"}:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return

        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        try:
            body = json.loads(raw)
            building_data = body.get("building", body)
            z = int(body.get("zLevel", 1))
            mode = str(body.get("mode", "astar"))
            clearance_voxels = int(body.get("clearanceVoxels", 0))
            astar_config = _parse_astar_config(body.get("astarConfig"))
            raw_systems = body.get("systems")
            systems = set(raw_systems) if raw_systems is not None else None
            payload = route_and_render(
                building_data,
                z_level=z,
                systems=systems,
                mode=mode,
                astar_config=astar_config,
                clearance_voxels=clearance_voxels,
            )
            if parsed.path == "/api/bom.csv":
                self._send_text(
                    HTTPStatus.OK,
                    "text/csv; charset=utf-8",
                    payload["bomCsv"],
                    disposition='attachment; filename="mep-bom.csv"',
                )
            else:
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
