"""Multi-room 3D voxel building model for MEP routing."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

Coord3D = tuple[int, int, int]


class CellType(str, Enum):
    AIR = "air"
    WALL = "wall"
    FLOOR_SLAB = "floor_slab"
    PLENUM = "plenum"
    SHAFT = "shaft"
    FIXTURE = "fixture"
    OBSTACLE = "obstacle"


TRAVERSABLE_CELLS = {
    CellType.AIR,
    CellType.PLENUM,
    CellType.SHAFT,
    CellType.FIXTURE,
}

VALID_SYSTEMS = {"cold_water", "hot_water", "drain", "hvac", "conduit"}


@dataclass(frozen=True)
class RiserShaft:
    id: str
    x: int
    y: int
    z_min: int
    z_max: int
    systems: tuple[str, ...]


@dataclass(frozen=True)
class Fixture:
    id: str
    kind: str
    room: str
    coord: Coord3D
    systems: tuple[str, ...]


@dataclass(frozen=True)
class RouteRequest:
    id: str
    system: str
    source: Coord3D
    target: Coord3D
    fixture_id: str | None = None


class BuildingModelError(ValueError):
    """Raised when a voxel building model JSON fails validation."""


@dataclass
class BuildingGrid:
    name: str
    nx: int
    ny: int
    nz: int
    voxel_size_m: float
    cells: list[list[list[CellType]]] = field(repr=False)
    shafts: list[RiserShaft] = field(default_factory=list)
    fixtures: list[Fixture] = field(default_factory=list)
    requests: list[RouteRequest] = field(default_factory=list)

    def in_bounds(self, coord: Coord3D) -> bool:
        x, y, z = coord
        return 0 <= x < self.nx and 0 <= y < self.ny and 0 <= z < self.nz

    def get_cell(self, coord: Coord3D) -> CellType:
        x, y, z = coord
        return self.cells[z][y][x]

    def set_cell(self, coord: Coord3D, cell_type: CellType) -> None:
        x, y, z = coord
        self.cells[z][y][x] = cell_type

    def is_traversable(
        self,
        coord: Coord3D,
        start: Coord3D | None = None,
        goal: Coord3D | None = None,
    ) -> bool:
        if not self.in_bounds(coord):
            return False
        if coord == start or coord == goal:
            return True
        return self.get_cell(coord) in TRAVERSABLE_CELLS


def _fill_box(
    cells: list[list[list[CellType]]],
    x0: int,
    y0: int,
    z0: int,
    x1: int,
    y1: int,
    z1: int,
    cell_type: CellType,
) -> None:
    for z in range(z0, z1 + 1):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                cells[z][y][x] = cell_type


def parse_building(data: dict[str, Any]) -> BuildingGrid:
    """Parse and validate a voxel building JSON payload into a BuildingGrid."""
    if not isinstance(data, dict):
        raise BuildingModelError("Building root must be a JSON object.")

    name = str(data.get("name") or "").strip()
    if not name:
        raise BuildingModelError("Building 'name' must be non-empty.")

    dims = data.get("dimensions")
    if not isinstance(dims, dict):
        raise BuildingModelError("Missing 'dimensions' object.")
    nx = int(dims.get("nx", 0))
    ny = int(dims.get("ny", 0))
    nz = int(dims.get("nz", 0))
    voxel_size_m = float(dims.get("voxelSizeM", 0.5))
    if nx <= 0 or ny <= 0 or nz <= 0 or voxel_size_m <= 0:
        raise BuildingModelError("Dimensions nx, ny, nz, and voxelSizeM must be positive.")

    cells: list[list[list[CellType]]] = [
        [[CellType.AIR for _ in range(nx)] for _ in range(ny)] for _ in range(nz)
    ]

    for z in data.get("floorSlabLevels", []):
        zi = int(z)
        if 0 <= zi < nz:
            _fill_box(cells, 0, 0, zi, nx - 1, ny - 1, zi, CellType.FLOOR_SLAB)

    for z in data.get("plenumLevels", []):
        zi = int(z)
        if 0 <= zi < nz:
            _fill_box(cells, 0, 0, zi, nx - 1, ny - 1, zi, CellType.PLENUM)

    for box in data.get("wallBoxes", []):
        x0, y0, z0 = int(box["x0"]), int(box["y0"]), int(box["z0"])
        x1, y1, z1 = int(box["x1"]), int(box["y1"]), int(box["z1"])
        _fill_box(cells, x0, y0, z0, x1, y1, z1, CellType.WALL)

    for cutout in data.get("doorCutouts", []):
        x0, y0, z0 = int(cutout["x0"]), int(cutout["y0"]), int(cutout["z0"])
        x1, y1, z1 = int(cutout["x1"]), int(cutout["y1"]), int(cutout["z1"])
        _fill_box(cells, x0, y0, z0, x1, y1, z1, CellType.AIR)

    for obs in data.get("obstacles", []):
        x0, y0, z0 = int(obs["x0"]), int(obs["y0"]), int(obs["z0"])
        x1, y1, z1 = int(obs["x1"]), int(obs["y1"]), int(obs["z1"])
        _fill_box(cells, x0, y0, z0, x1, y1, z1, CellType.OBSTACLE)

    shafts: list[RiserShaft] = []
    for sh in data.get("shafts", []):
        shaft = RiserShaft(
            id=str(sh["id"]),
            x=int(sh["x"]),
            y=int(sh["y"]),
            z_min=int(sh["zMin"]),
            z_max=int(sh["zMax"]),
            systems=tuple(sh.get("systems", ())),
        )
        _fill_box(cells, shaft.x, shaft.y, shaft.z_min, shaft.x, shaft.y, shaft.z_max, CellType.SHAFT)
        shafts.append(shaft)

    fixtures: list[Fixture] = []
    fixture_map: dict[str, Fixture] = {}
    for fx in data.get("fixtures", []):
        coord = (int(fx["x"]), int(fx["y"]), int(fx["z"]))
        if not (0 <= coord[0] < nx and 0 <= coord[1] < ny and 0 <= coord[2] < nz):
            raise BuildingModelError(f"Fixture '{fx['id']}' coordinate {coord} out of bounds.")
        fixture = Fixture(
            id=str(fx["id"]),
            kind=str(fx.get("kind", "fixture")),
            room=str(fx.get("room", "")),
            coord=coord,
            systems=tuple(fx.get("systems", ())),
        )
        cells[coord[2]][coord[1]][coord[0]] = CellType.FIXTURE
        fixtures.append(fixture)
        fixture_map[fixture.id] = fixture

    requests: list[RouteRequest] = []
    for req in data.get("routeRequests", []):
        system = str(req["system"])
        if system not in VALID_SYSTEMS:
            raise BuildingModelError(f"Unsupported MEP system '{system}'.")
        source = tuple(int(v) for v in req["source"])
        if "target" in req:
            target = tuple(int(v) for v in req["target"])
            fixture_id = req.get("fixtureId")
        elif "fixtureId" in req and req["fixtureId"] in fixture_map:
            fixture_id = str(req["fixtureId"])
            target = fixture_map[fixture_id].coord
        else:
            raise BuildingModelError(f"RouteRequest '{req['id']}' requires 'target' or valid 'fixtureId'.")

        if len(source) != 3 or len(target) != 3:
            raise BuildingModelError(f"RouteRequest '{req['id']}' coordinates must be 3D.")

        requests.append(
            RouteRequest(
                id=str(req["id"]),
                system=system,
                source=source,  # type: ignore[arg-type]
                target=target,  # type: ignore[arg-type]
                fixture_id=fixture_id,
            )
        )

    return BuildingGrid(
        name=name,
        nx=nx,
        ny=ny,
        nz=nz,
        voxel_size_m=voxel_size_m,
        cells=cells,
        shafts=shafts,
        fixtures=fixtures,
        requests=requests,
    )


def load_building(path: str | Path) -> BuildingGrid:
    """Load and parse a building MEP fixture JSON file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return parse_building(data)
