import csv
import io
import json
import threading
import urllib.request
from pathlib import Path

from mep_router.bom import BOM_CSV_HEADER, bom_to_csv, compute_bom
from mep_router.model import load_building
from mep_router.router import AStarConfig, route_all_astar
from mep_router.server import create_server

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_duplex_fixture_structure_and_drain_slope_compliance():
    grid = load_building(FIXTURES / "duplex_mep.json")
    assert grid.nz >= 10
    assert len(grid.shafts) == 2

    rooms = {fx.room for fx in grid.fixtures}
    assert "kitchen" in rooms
    assert "laundry" in rooms
    assert sum(1 for r in rooms if "bath" in r) >= 2

    z_levels = {fx.coord[2] for fx in grid.fixtures}
    assert any(z < 6 for z in z_levels)
    assert any(z > 6 for z in z_levels)

    result = route_all_astar(grid)
    assert result.unrouted_count == 0
    assert result.routed_count == len(grid.requests)
    assert result.clashes == ()
    assert len(result.drain_diagnostics) >= 4
    for diag in result.drain_diagnostics:
        assert diag.valid is True
        assert diag.has_upward_climb is False
        assert diag.climbing_segments == ()


def test_penalties_and_priority_change_route_cost():
    grid = load_building(FIXTURES / "duplex_mep.json")

    low_bend = route_all_astar(grid, config=AStarConfig(bend_penalty=0.0))
    high_bend = route_all_astar(grid, config=AStarConfig(bend_penalty=4.0))
    low_bend_bom = compute_bom(low_bend, grid.voxel_size_m)
    high_bend_bom = compute_bom(high_bend, grid.voxel_size_m)
    assert low_bend_bom.total_elbows > high_bend_bom.total_elbows
    assert low_bend_bom.total_estimated_cost != high_bend_bom.total_estimated_cost

    zero_riser = route_all_astar(grid, config=AStarConfig(vertical_penalty=0.0))
    high_riser = route_all_astar(grid, config=AStarConfig(vertical_penalty=6.0))
    zero_riser_bom = compute_bom(zero_riser, grid.voxel_size_m)
    high_riser_bom = compute_bom(high_riser, grid.voxel_size_m)
    assert zero_riser_bom.total_estimated_cost != high_riser_bom.total_estimated_cost

    zero_clash = route_all_astar(
        grid, config=AStarConfig(clash_penalty=0.0, same_system_clash_penalty=0.0)
    )
    high_clash = route_all_astar(grid, config=AStarConfig(clash_penalty=20.0))
    zero_clash_bom = compute_bom(zero_clash, grid.voxel_size_m)
    high_clash_bom = compute_bom(high_clash, grid.voxel_size_m)
    assert len(zero_clash.clashes) > 0
    assert len(high_clash.clashes) == 0
    assert zero_clash_bom.total_estimated_cost != high_clash_bom.total_estimated_cost

    reordered = route_all_astar(
        grid,
        config=AStarConfig(
            system_priority=("conduit", "hot_water", "cold_water", "hvac", "drain")
        ),
    )
    assert reordered.routes[0].request.system == "conduit"
    assert reordered.routes[-1].request.system == "drain"


def test_bom_csv_header_rows_and_http_export():
    grid = load_building(FIXTURES / "duplex_mep.json")
    result = route_all_astar(grid)
    bom = compute_bom(result, grid.voxel_size_m)

    csv_text = bom_to_csv(bom)
    assert csv_text == bom.to_csv()

    rows = list(csv.reader(io.StringIO(csv_text)))
    assert tuple(rows[0]) == BOM_CSV_HEADER
    assert rows[0] == ["system", "diameter", "length", "elbows", "risers", "cost"]
    assert len(rows) == 1 + len(bom.systems) + 1

    by_sys = {s.system: s for s in bom.systems}
    for row in rows[1:-1]:
        sys_name, diam, length_s, elbows_s, risers_s, cost_s = row
        spec = by_sys[sys_name]
        assert diam == spec.nominal_size_label
        assert float(length_s) == round(spec.total_length_m, 3)
        assert int(elbows_s) == spec.elbow_count
        assert int(risers_s) == spec.vertical_transition_count
        assert float(cost_s) == round(spec.estimated_cost, 2)

    total_row = rows[-1]
    assert total_row[0] == "TOTAL"
    assert float(total_row[2]) == round(bom.total_length_m, 3)
    assert int(total_row[3]) == bom.total_elbows
    assert int(total_row[4]) == bom.total_vertical_transitions
    assert float(total_row[5]) == round(bom.total_estimated_cost, 2)

    server = create_server(port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/fixtures") as resp:
            fixtures_payload = json.loads(resp.read().decode("utf-8"))
        assert "duplex_mep.json" in fixtures_payload["fixtures"]

        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/fixtures/duplex_mep.json/bom.csv"
        ) as resp:
            assert resp.status == 200
            assert "text/csv" in resp.headers.get("Content-Type", "")
            get_csv = resp.read().decode("utf-8")
        assert get_csv == csv_text

        building_data = json.loads((FIXTURES / "duplex_mep.json").read_text(encoding="utf-8"))
        post_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/bom.csv",
            data=json.dumps(
                {
                    "building": building_data,
                    "mode": "astar",
                    "astarConfig": {
                        "bendPenalty": 3.0,
                        "riserPenalty": 2.0,
                        "clashPenalty": 15.0,
                        "systemPriority": ["drain", "hvac", "cold_water", "hot_water", "conduit"],
                    },
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(post_req) as resp:
            assert resp.status == 200
            assert "text/csv" in resp.headers.get("Content-Type", "")
            post_csv = resp.read().decode("utf-8")
        post_rows = list(csv.reader(io.StringIO(post_csv)))
        assert post_rows[0] == ["system", "diameter", "length", "elbows", "risers", "cost"]
        assert len(post_rows) == 1 + len(bom.systems) + 1
    finally:
        server.shutdown()
        server.server_close()
