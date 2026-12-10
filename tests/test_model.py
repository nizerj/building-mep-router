from pathlib import Path
import pytest

from mep_router.model import BuildingModelError, CellType, load_building, parse_building

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_loads_synthetic_mep_fixtures():
    two_bed = load_building(FIXTURES / "two_bed_apartment_mep.json")
    assert two_bed.nx == 20 and two_bed.ny == 14 and two_bed.nz == 7
    assert two_bed.get_cell((0, 0, 1)) == CellType.WALL
    assert two_bed.get_cell((4, 7, 2)) == CellType.AIR  # door cutout
    assert two_bed.get_cell((2, 6, 5)) == CellType.SHAFT
    assert two_bed.get_cell((14, 2, 5)) == CellType.OBSTACLE
    assert len(two_bed.requests) == 7

    studio = load_building(FIXTURES / "compact_studio_mep.json")
    assert studio.nx == 14 and studio.ny == 12 and studio.nz == 6
    assert len(studio.requests) == 5


def test_rejects_invalid_system_and_out_of_bounds_fixture():
    with pytest.raises(BuildingModelError, match="out of bounds"):
        parse_building(
            {
                "name": "Bad",
                "dimensions": {"nx": 4, "ny": 4, "nz": 4, "voxelSizeM": 0.5},
                "fixtures": [{"id": "f1", "x": 10, "y": 1, "z": 1}],
            }
        )

    with pytest.raises(BuildingModelError, match="Unsupported MEP system"):
        parse_building(
            {
                "name": "BadSys",
                "dimensions": {"nx": 4, "ny": 4, "nz": 4, "voxelSizeM": 0.5},
                "routeRequests": [
                    {"id": "r1", "system": "steam", "source": [0, 0, 0], "target": [1, 1, 1]}
                ],
            }
        )
