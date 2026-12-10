from pathlib import Path

from mep_router.bom import compute_bom, count_elbows
from mep_router.model import CellType, load_building
from mep_router.router import route_all_v0, route_single_bfs

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_bfs_routes_all_fixture_requests_without_entering_walls():
    for fname in ["two_bed_apartment_mep.json", "compact_studio_mep.json"]:
        grid = load_building(FIXTURES / fname)
        result = route_all_v0(grid)
        assert result.unrouted_count == 0
        assert result.routed_count == len(grid.requests)

        for route in result.routes:
            assert route.found
            assert route.coords[0] == route.request.source
            assert route.coords[-1] == route.request.target
            assert route.step_count >= route.manhattan_lower_bound
            for coord in route.coords[1:-1]:
                assert grid.get_cell(coord) not in (
                    CellType.WALL,
                    CellType.FLOOR_SLAB,
                    CellType.OBSTACLE,
                )


def test_v0_detects_cross_system_collision_and_drain_slope_warning():
    grid = load_building(FIXTURES / "two_bed_apartment_mep.json")
    result = route_all_v0(grid)
    # cw_kitchen and hw_kitchen share identical source/target -> v0 BFS produces overlapping path
    assert len(result.collision_voxels) > 0
    assert any("0% slope" in w for w in result.drain_slope_warnings)

    bom = compute_bom(result, grid.voxel_size_m)
    assert bom.total_length_m > 0
    assert bom.total_elbows > 0
    assert bom.collision_count == len(result.collision_voxels)


def test_count_elbows_and_unreachable_returns_none():
    assert count_elbows(((0, 0, 0), (1, 0, 0), (2, 0, 0), (2, 1, 0), (2, 1, 1))) == 2
    grid = load_building(FIXTURES / "compact_studio_mep.json")
    # Target inside floor slab cannot be reached if blocked, wait: endpoint is allowed, so test out-of-bounds
    assert route_single_bfs(grid, (0, 0, 0), (99, 99, 99)) is None
