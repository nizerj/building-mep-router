"""3D voxel building MEP routing baseline package."""

from .bom import BomReport, SystemBom, compute_bom
from .model import (
    BuildingGrid,
    CellType,
    Coord3D,
    Fixture,
    RiserShaft,
    RouteRequest,
    load_building,
    parse_building,
)
from .router import RoutePath, RoutingResult, route_all_v0, route_single_bfs
from .svg_viewer import render_layer_svg

__all__ = [
    "BomReport",
    "BuildingGrid",
    "CellType",
    "Coord3D",
    "Fixture",
    "RiserShaft",
    "RoutePath",
    "RouteRequest",
    "RoutingResult",
    "SystemBom",
    "compute_bom",
    "load_building",
    "parse_building",
    "render_layer_svg",
    "route_all_v0",
    "route_single_bfs",
]
