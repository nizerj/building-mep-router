"""Bill-of-materials length and elbow fitting calculator."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .model import Coord3D
from .router import RoutePath, RoutingResult


def count_elbows(coords: tuple[Coord3D, ...]) -> int:
    """Count 90-degree direction changes along an orthogonal 3D voxel path."""
    if len(coords) < 3:
        return 0
    elbows = 0
    prev_dir = (
        coords[1][0] - coords[0][0],
        coords[1][1] - coords[0][1],
        coords[1][2] - coords[0][2],
    )
    for i in range(1, len(coords) - 1):
        cur_dir = (
            coords[i + 1][0] - coords[i][0],
            coords[i + 1][1] - coords[i][1],
            coords[i + 1][2] - coords[i][2],
        )
        if cur_dir != prev_dir:
            elbows += 1
        prev_dir = cur_dir
    return elbows


def count_vertical_steps(coords: tuple[Coord3D, ...]) -> int:
    """Count steps along the vertical Z axis."""
    return sum(1 for i in range(len(coords) - 1) if coords[i + 1][2] != coords[i][2])


@dataclass(frozen=True)
class SystemBom:
    system: str
    route_count: int
    total_steps: int
    total_length_m: float
    elbow_count: int
    vertical_length_m: float


@dataclass(frozen=True)
class BomReport:
    voxel_size_m: float
    systems: tuple[SystemBom, ...]
    total_length_m: float
    total_elbows: int
    collision_count: int
    drain_warnings: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            "voxelSizeM": self.voxel_size_m,
            "totalLengthM": round(self.total_length_m, 3),
            "totalElbows": self.total_elbows,
            "collisionCount": self.collision_count,
            "drainWarnings": list(self.drain_warnings),
            "systems": [
                {
                    "system": s.system,
                    "routeCount": s.route_count,
                    "totalSteps": s.total_steps,
                    "totalLengthM": round(s.total_length_m, 3),
                    "elbowCount": s.elbow_count,
                    "verticalLengthM": round(s.vertical_length_m, 3),
                }
                for s in self.systems
            ],
        }


def compute_bom(result: RoutingResult, voxel_size_m: float) -> BomReport:
    """Aggregate run lengths, 90-degree elbows, and vertical riser runs per MEP system."""
    grouped: dict[str, list[RoutePath]] = defaultdict(list)
    for route in result.routes:
        if route.found:
            grouped[route.request.system].append(route)

    systems: list[SystemBom] = []
    for system in sorted(grouped):
        routes = grouped[system]
        steps = sum(r.step_count for r in routes)
        elbows = sum(count_elbows(r.coords) for r in routes)
        vert_steps = sum(count_vertical_steps(r.coords) for r in routes)
        systems.append(
            SystemBom(
                system=system,
                route_count=len(routes),
                total_steps=steps,
                total_length_m=steps * voxel_size_m,
                elbow_count=elbows,
                vertical_length_m=vert_steps * voxel_size_m,
            )
        )

    return BomReport(
        voxel_size_m=voxel_size_m,
        systems=tuple(systems),
        total_length_m=sum(s.total_length_m for s in systems),
        total_elbows=sum(s.elbow_count for s in systems),
        collision_count=len(result.collision_voxels),
        drain_warnings=result.drain_slope_warnings,
    )
