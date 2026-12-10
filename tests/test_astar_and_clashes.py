import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from mep_router.bom import SystemCostSpec, compute_bom, count_elbows, count_vertical_transitions
from mep_router.model import RouteRequest, load_building, parse_building
from mep_router.router import (
    AStarConfig,
    RoutePath,
    detect_clashes,
    route_all_astar,
    route_all_v0,
    route_single_astar,
    route_single_bfs,
    validate_drain_slope,
)
from mep_router.server import create_server

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_astar_routes_fixtures_with_priority_ordering_and_zero_clashes():
    for fname in ["two_bed_apartment_mep.json", "compact_studio_mep.json"]:
        grid = load_building(FIXTURES / fname)
        result = route_all_astar(grid)
        assert result.mode == "astar"
        assert result.unrouted_count == 0
        assert result.routed_count == len(grid.requests)
        assert result.collision_voxels == ()
        assert result.clashes == ()

        # Priority order must be monotonically non-decreasing:
        # drain -> hvac -> cold_water -> hot_water -> conduit/electrical
        rank = {"drain": 0, "hvac": 1, "cold_water": 2, "hot_water": 3, "conduit": 4, "electrical": 4}
        ranks = [rank[r.request.system] for r in result.routes]
        assert ranks == sorted(ranks)

        # Every drain route must validate as non-climbing
        assert len(result.drain_diagnostics) >= 1
        assert all(diag.valid and not diag.has_upward_climb for diag in result.drain_diagnostics)


def test_astar_bend_and_vertical_penalties():
    # Open 5x5x1 grid: bend_penalty prefers single-elbow L-shaped path
    open_grid = parse_building(
        {
            "name": "BendTest",
            "dimensions": {"nx": 5, "ny": 5, "nz": 1, "voxelSizeM": 0.5},
        }
    )
    path = route_single_astar(
        open_grid,
        (0, 0, 0),
        (4, 4, 0),
        config=AStarConfig(bend_penalty=2.0),
    )
    assert path is not None
    assert len(path) - 1 == 8
    assert count_elbows(path) == 1

    # 5x3x3 grid with wall blocking (2,1,1) and (2,2,1):
    # horizontal detour via y=0 (6 steps, 0 vertical) vs climbing to z=2 (6 steps, 2 vertical)
    vert_grid = parse_building(
        {
            "name": "VerticalPenaltyTest",
            "dimensions": {"nx": 5, "ny": 3, "nz": 3, "voxelSizeM": 0.5},
            "wallBoxes": [{"x0": 2, "y0": 1, "z0": 1, "x1": 2, "y1": 2, "z1": 1}],
        }
    )
    flat_path = route_single_astar(
        vert_grid,
        (0, 1, 1),
        (4, 1, 1),
        config=AStarConfig(bend_penalty=0.5, vertical_penalty=5.0),
    )
    assert flat_path is not None
    assert all(coord[2] == 1 for coord in flat_path)


def test_astar_soft_clash_avoidance_detour_and_bottleneck_fallback():
    # Parallel corridor allows hot_water to detour around cold_water
    detour_grid = parse_building(
        {
            "name": "DetourTest",
            "dimensions": {"nx": 5, "ny": 3, "nz": 1, "voxelSizeM": 0.5},
            "routeRequests": [
                {"id": "cw_1", "system": "cold_water", "source": [0, 1, 0], "target": [4, 1, 0]},
                {"id": "hw_1", "system": "hot_water", "source": [0, 1, 0], "target": [4, 1, 0]},
            ],
        }
    )
    detour_res = route_all_astar(detour_grid)
    assert detour_res.routed_count == 2
    assert detour_res.collision_voxels == ()
    assert detour_res.clashes == ()

    # Single-voxel-wide corridor forces overlap: soft penalty still finds a path and reports clashes
    bottleneck_grid = parse_building(
        {
            "name": "BottleneckTest",
            "dimensions": {"nx": 5, "ny": 1, "nz": 1, "voxelSizeM": 0.5},
            "routeRequests": [
                {"id": "cw_1", "system": "cold_water", "source": [0, 0, 0], "target": [4, 0, 0]},
                {"id": "hw_1", "system": "hot_water", "source": [0, 0, 0], "target": [4, 0, 0]},
            ],
        }
    )
    bottleneck_res = route_all_astar(bottleneck_grid)
    assert bottleneck_res.routed_count == 2
    assert set(bottleneck_res.collision_voxels) == {(1, 0, 0), (2, 0, 0), (3, 0, 0)}
    assert len(bottleneck_res.clashes) == 3
    assert all(c.kind == "shared_voxel" and c.cross_system for c in bottleneck_res.clashes)


def test_exact_3d_clash_detection_shared_and_clearance():
    r1 = RoutePath(
        request=RouteRequest(id="r_drain", system="drain", source=(0, 0, 1), target=(4, 0, 1)),
        found=True,
        coords=((0, 0, 1), (1, 0, 1), (2, 0, 1), (3, 0, 1), (4, 0, 1)),
        manhattan_lower_bound=4,
    )
    r2 = RoutePath(
        request=RouteRequest(id="r_cw", system="cold_water", source=(0, 1, 1), target=(4, 1, 1)),
        found=True,
        coords=((0, 1, 1), (1, 1, 1), (2, 0, 1), (3, 1, 1), (4, 1, 1)),
        manhattan_lower_bound=6,
    )

    shared_only = detect_clashes([r1, r2], clearance_voxels=0)
    assert len(shared_only) == 1
    assert shared_only[0].kind == "shared_voxel"
    assert shared_only[0].coord == (2, 0, 1)
    assert shared_only[0].distance_voxels == 0
    assert shared_only[0].cross_system is True

    with_clearance = detect_clashes([r1, r2], clearance_voxels=1)
    kinds = {c.kind for c in with_clearance}
    assert kinds == {"shared_voxel", "clearance"}
    clearance_hits = [c for c in with_clearance if c.kind == "clearance"]
    assert all(c.distance_voxels == 1 for c in clearance_hits)
    assert any(c.coord == (1, 0, 1) and c.other_coord == (1, 1, 1) for c in clearance_hits)


def test_sanitary_drain_slope_validation_and_non_climbing_astar():
    # Wall blocks z=1 at x=2, forcing any path from z=1 to z=1 to climb to z=2
    climb_grid = parse_building(
        {
            "name": "DrainClimbTest",
            "dimensions": {"nx": 5, "ny": 3, "nz": 3, "voxelSizeM": 0.5},
            "wallBoxes": [{"x0": 2, "y0": 0, "z0": 1, "x1": 2, "y1": 2, "z1": 1}],
            "floorSlabLevels": [0],
            "routeRequests": [
                {"id": "drain_up", "system": "drain", "source": [0, 1, 1], "target": [4, 1, 1]}
            ],
        }
    )

    # A* forbids climbing upward toward riser -> unroutable
    astar_res = route_all_astar(climb_grid)
    assert astar_res.unrouted_count == 1
    assert astar_res.drain_diagnostics[0].valid is False

    # v0 BFS climbs over the wall -> drain-slope validator flags upward climb
    bfs_res = route_all_v0(climb_grid)
    assert bfs_res.routed_count == 1
    diag = bfs_res.drain_diagnostics[0]
    assert diag.valid is False
    assert diag.has_upward_climb is True
    assert len(diag.climbing_segments) >= 1
    assert "climbs upward" in diag.message

    # Direct validation of a clean monotonic drop
    clean_route = RoutePath(
        request=RouteRequest(id="drain_ok", system="drain", source=(2, 1, 3), target=(0, 1, 1)),
        found=True,
        coords=((2, 1, 3), (1, 1, 3), (1, 1, 2), (0, 1, 2), (0, 1, 1)),
        manhattan_lower_bound=4,
    )
    ok_diag = validate_drain_slope(clean_route)
    assert ok_diag.valid is True
    assert ok_diag.has_upward_climb is False
    assert ok_diag.net_drop_voxels == 2
    assert route_single_bfs(climb_grid, (0, 1, 1), (4, 1, 1)) is not None


def test_bom_nominal_diameters_and_unit_cost_calculation():
    grid = load_building(FIXTURES / "two_bed_apartment_mep.json")
    result = route_all_astar(grid)
    bom = compute_bom(result, grid.voxel_size_m)

    by_sys = {s.system: s for s in bom.systems}
    assert by_sys["drain"].nominal_diameter_mm == 100
    assert by_sys["drain"].nominal_size_label == "DN100"
    assert by_sys["hvac"].nominal_diameter_mm == 200
    assert by_sys["cold_water"].nominal_diameter_mm == 25
    assert by_sys["hot_water"].nominal_diameter_mm == 25
    assert by_sys["conduit"].nominal_diameter_mm == 20

    for s in bom.systems:
        expected = s.length_cost + s.elbow_cost + s.vertical_cost
        assert s.estimated_cost == pytest.approx(expected)
        assert s.estimated_cost > 0

    assert bom.total_estimated_cost == pytest.approx(sum(s.estimated_cost for s in bom.systems))
    assert bom.total_vertical_transitions == sum(s.vertical_transition_count for s in bom.systems)

    payload = bom.to_dict()
    assert payload["totalEstimatedCost"] == round(bom.total_estimated_cost, 2)
    assert payload["totalVerticalTransitions"] == bom.total_vertical_transitions
    assert all("nominalDiameterMm" in s and "estimatedCost" in s for s in payload["systems"])

    # Verify exact math with a custom cost table and synthetic path
    custom_route = RoutePath(
        request=RouteRequest(id="cw_custom", system="cold_water", source=(0, 0, 2), target=(2, 0, 0)),
        found=True,
        coords=((0, 0, 2), (1, 0, 2), (2, 0, 2), (2, 0, 1), (2, 0, 0)),
        manhattan_lower_bound=4,
    )
    assert count_vertical_transitions(custom_route.coords) == 1
    custom_spec = {
        "cold_water": SystemCostSpec(
            system="cold_water",
            nominal_diameter_mm=32,
            nominal_size_label="DN32",
            unit_cost_per_m=10.0,
            elbow_unit_cost=5.0,
            vertical_transition_cost=20.0,
        )
    }
    from mep_router.router import RoutingResult

    custom_bom = compute_bom(
        RoutingResult(routes=(custom_route,), collision_voxels=(), drain_slope_warnings=()),
        voxel_size_m=0.5,
        cost_table=custom_spec,
    )
    # 4 steps * 0.5m = 2.0m * $10 = $20; 1 elbow * $5 = $5; 1 vert transition * $20 = $20 -> $45
    assert custom_bom.total_estimated_cost == pytest.approx(45.0)


def test_server_exposes_astar_mode_clashes_drain_diagnostics_and_costed_bom():
    server = create_server(port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/fixtures/two_bed_apartment_mep.json?z=5&mode=astar"
        ) as resp:
            astar_payload = json.loads(resp.read().decode("utf-8"))
        assert astar_payload["mode"] == "astar"
        assert astar_payload["routedCount"] == 7
        assert astar_payload["clashes"] == []
        assert astar_payload["bom"]["collisionCount"] == 0
        assert astar_payload["bom"]["totalEstimatedCost"] > 0
        assert len(astar_payload["drainDiagnostics"]) == 1
        assert astar_payload["drainDiagnostics"][0]["valid"] is True

        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/fixtures/two_bed_apartment_mep.json?z=5&mode=v0_bfs"
        ) as resp:
            bfs_payload = json.loads(resp.read().decode("utf-8"))
        assert bfs_payload["mode"] == "v0_bfs"
        assert len(bfs_payload["clashes"]) > 0

        post_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/route",
            data=json.dumps(
                {
                    "building": astar_payload["building"],
                    "zLevel": 2,
                    "mode": "astar",
                    "clearanceVoxels": 1,
                    "astarConfig": {"bendPenalty": 1.0, "verticalPenalty": 1.5},
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(post_req) as resp:
            post_data = json.loads(resp.read().decode("utf-8"))
        assert post_data["mode"] == "astar"
        assert post_data["zLevel"] == 2
        assert "routingOrder" in post_data
        assert post_data["bom"]["totalEstimatedCost"] > 0

        bad_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/route",
            data=json.dumps({"building": astar_payload["building"], "mode": "unknown"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(bad_req)
        assert exc_info.value.code == 422
    finally:
        server.shutdown()
        server.server_close()
