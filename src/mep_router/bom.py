"""Bill-of-materials length, fitting, nominal diameter, and cost calculator."""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass

from .model import Coord3D
from .router import RoutePath, RoutingResult


@dataclass(frozen=True)
class SystemCostSpec:
    """Nominal pipe/duct sizing and unit cost metadata for an MEP system."""

    system: str
    nominal_diameter_mm: int
    nominal_size_label: str
    unit_cost_per_m: float
    elbow_unit_cost: float
    vertical_transition_cost: float


DEFAULT_SYSTEM_COSTS: dict[str, SystemCostSpec] = {
    "drain": SystemCostSpec(
        system="drain",
        nominal_diameter_mm=100,
        nominal_size_label="DN100",
        unit_cost_per_m=28.0,
        elbow_unit_cost=18.0,
        vertical_transition_cost=12.0,
    ),
    "hvac": SystemCostSpec(
        system="hvac",
        nominal_diameter_mm=200,
        nominal_size_label="DN200",
        unit_cost_per_m=42.0,
        elbow_unit_cost=35.0,
        vertical_transition_cost=22.0,
    ),
    "cold_water": SystemCostSpec(
        system="cold_water",
        nominal_diameter_mm=25,
        nominal_size_label="DN25",
        unit_cost_per_m=14.0,
        elbow_unit_cost=8.0,
        vertical_transition_cost=5.0,
    ),
    "hot_water": SystemCostSpec(
        system="hot_water",
        nominal_diameter_mm=25,
        nominal_size_label="DN25",
        unit_cost_per_m=18.0,
        elbow_unit_cost=10.0,
        vertical_transition_cost=6.0,
    ),
    "conduit": SystemCostSpec(
        system="conduit",
        nominal_diameter_mm=20,
        nominal_size_label="DN20",
        unit_cost_per_m=11.0,
        elbow_unit_cost=6.5,
        vertical_transition_cost=4.0,
    ),
    "electrical": SystemCostSpec(
        system="electrical",
        nominal_diameter_mm=20,
        nominal_size_label="DN20",
        unit_cost_per_m=11.0,
        elbow_unit_cost=6.5,
        vertical_transition_cost=4.0,
    ),
}


def get_system_cost_spec(
    system: str,
    cost_table: Mapping[str, SystemCostSpec] | None = None,
) -> SystemCostSpec:
    """Return nominal diameter and unit cost metadata for an MEP system."""
    table = cost_table if cost_table is not None else DEFAULT_SYSTEM_COSTS
    if system in table:
        return table[system]
    return SystemCostSpec(
        system=system,
        nominal_diameter_mm=25,
        nominal_size_label="DN25",
        unit_cost_per_m=15.0,
        elbow_unit_cost=10.0,
        vertical_transition_cost=5.0,
    )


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


def count_vertical_transitions(coords: tuple[Coord3D, ...]) -> int:
    """Count contiguous vertical riser/drop segments along a 3D voxel path."""
    transitions = 0
    in_vertical = False
    for i in range(len(coords) - 1):
        is_vert = coords[i + 1][2] != coords[i][2]
        if is_vert and not in_vertical:
            transitions += 1
        in_vertical = is_vert
    return transitions


@dataclass(frozen=True)
class SystemBom:
    system: str
    route_count: int
    total_steps: int
    total_length_m: float
    elbow_count: int
    vertical_length_m: float
    nominal_diameter_mm: int = 25
    nominal_size_label: str = "DN25"
    vertical_transition_count: int = 0
    unit_cost_per_m: float = 0.0
    elbow_unit_cost: float = 0.0
    vertical_transition_cost: float = 0.0
    length_cost: float = 0.0
    elbow_cost: float = 0.0
    vertical_cost: float = 0.0
    estimated_cost: float = 0.0


@dataclass(frozen=True)
class BomReport:
    voxel_size_m: float
    systems: tuple[SystemBom, ...]
    total_length_m: float
    total_elbows: int
    collision_count: int
    drain_warnings: tuple[str, ...]
    total_vertical_transitions: int = 0
    total_estimated_cost: float = 0.0

    def to_dict(self) -> dict:
        return {
            "voxelSizeM": self.voxel_size_m,
            "totalLengthM": round(self.total_length_m, 3),
            "totalElbows": self.total_elbows,
            "totalVerticalTransitions": self.total_vertical_transitions,
            "totalEstimatedCost": round(self.total_estimated_cost, 2),
            "collisionCount": self.collision_count,
            "drainWarnings": list(self.drain_warnings),
            "systems": [
                {
                    "system": s.system,
                    "nominalDiameterMm": s.nominal_diameter_mm,
                    "nominalSizeLabel": s.nominal_size_label,
                    "routeCount": s.route_count,
                    "totalSteps": s.total_steps,
                    "totalLengthM": round(s.total_length_m, 3),
                    "elbowCount": s.elbow_count,
                    "verticalLengthM": round(s.vertical_length_m, 3),
                    "verticalTransitionCount": s.vertical_transition_count,
                    "unitCostPerM": round(s.unit_cost_per_m, 2),
                    "elbowUnitCost": round(s.elbow_unit_cost, 2),
                    "verticalTransitionUnitCost": round(s.vertical_transition_cost, 2),
                    "lengthCost": round(s.length_cost, 2),
                    "elbowCost": round(s.elbow_cost, 2),
                    "verticalCost": round(s.vertical_cost, 2),
                    "estimatedCost": round(s.estimated_cost, 2),
                }
                for s in self.systems
            ],
        }

    def to_csv(self) -> str:
        return bom_to_csv(self)


BOM_CSV_HEADER: tuple[str, ...] = ("system", "diameter", "length", "elbows", "risers", "cost")


def bom_to_csv(report: BomReport) -> str:
    """Serialize a BomReport to CSV with columns: system,diameter,length,elbows,risers,cost."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(BOM_CSV_HEADER)
    for s in report.systems:
        writer.writerow(
            [
                s.system,
                s.nominal_size_label,
                f"{s.total_length_m:.3f}",
                str(s.elbow_count),
                str(s.vertical_transition_count),
                f"{s.estimated_cost:.2f}",
            ]
        )
    writer.writerow(
        [
            "TOTAL",
            "",
            f"{report.total_length_m:.3f}",
            str(report.total_elbows),
            str(report.total_vertical_transitions),
            f"{report.total_estimated_cost:.2f}",
        ]
    )
    return buf.getvalue()


def compute_bom(
    result: RoutingResult,
    voxel_size_m: float,
    cost_table: Mapping[str, SystemCostSpec] | None = None,
) -> BomReport:
    """Aggregate run lengths, fittings, vertical transitions, nominal diameters, and estimated costs."""
    grouped: dict[str, list[RoutePath]] = defaultdict(list)
    for route in result.routes:
        if route.found:
            grouped[route.request.system].append(route)

    systems: list[SystemBom] = []
    for system in sorted(grouped):
        routes = grouped[system]
        spec = get_system_cost_spec(system, cost_table=cost_table)
        steps = sum(r.step_count for r in routes)
        total_length_m = steps * voxel_size_m
        elbows = sum(count_elbows(r.coords) for r in routes)
        vert_steps = sum(count_vertical_steps(r.coords) for r in routes)
        vert_transitions = sum(count_vertical_transitions(r.coords) for r in routes)

        length_cost = total_length_m * spec.unit_cost_per_m
        elbow_cost = elbows * spec.elbow_unit_cost
        vertical_cost = vert_transitions * spec.vertical_transition_cost
        estimated_cost = length_cost + elbow_cost + vertical_cost

        systems.append(
            SystemBom(
                system=system,
                route_count=len(routes),
                total_steps=steps,
                total_length_m=total_length_m,
                elbow_count=elbows,
                vertical_length_m=vert_steps * voxel_size_m,
                nominal_diameter_mm=spec.nominal_diameter_mm,
                nominal_size_label=spec.nominal_size_label,
                vertical_transition_count=vert_transitions,
                unit_cost_per_m=spec.unit_cost_per_m,
                elbow_unit_cost=spec.elbow_unit_cost,
                vertical_transition_cost=spec.vertical_transition_cost,
                length_cost=length_cost,
                elbow_cost=elbow_cost,
                vertical_cost=vertical_cost,
                estimated_cost=estimated_cost,
            )
        )

    return BomReport(
        voxel_size_m=voxel_size_m,
        systems=tuple(systems),
        total_length_m=sum(s.total_length_m for s in systems),
        total_elbows=sum(s.elbow_count for s in systems),
        collision_count=len(result.collision_voxels),
        drain_warnings=result.drain_slope_warnings,
        total_vertical_transitions=sum(s.vertical_transition_count for s in systems),
        total_estimated_cost=sum(s.estimated_cost for s in systems),
    )
