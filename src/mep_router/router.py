"""Single-pipe Manhattan shortest-path v0 BFS router and collision diagnostics."""

from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass

from .model import BuildingGrid, Coord3D, RouteRequest

DIRECTIONS_6: tuple[Coord3D, ...] = (
    (1, 0, 0),
    (-1, 0, 0),
    (0, 1, 0),
    (0, -1, 0),
    (0, 0, 1),
    (0, 0, -1),
)


@dataclass(frozen=True)
class RoutePath:
    request: RouteRequest
    found: bool
    coords: tuple[Coord3D, ...]
    manhattan_lower_bound: int

    @property
    def step_count(self) -> int:
        return max(0, len(self.coords) - 1)


@dataclass(frozen=True)
class RoutingResult:
    routes: tuple[RoutePath, ...]
    collision_voxels: tuple[Coord3D, ...]
    drain_slope_warnings: tuple[str, ...]

    @property
    def routed_count(self) -> int:
        return sum(1 for r in self.routes if r.found)

    @property
    def unrouted_count(self) -> int:
        return sum(1 for r in self.routes if not r.found)


def route_single_bfs(grid: BuildingGrid, start: Coord3D, goal: Coord3D) -> tuple[Coord3D, ...] | None:
    """
    Find a shortest 6-neighbor Manhattan path between start and goal on the 3D voxel grid.

    Baseline v0 ignores cross-system collisions and drain slope gradients.
    """
    if not grid.in_bounds(start) or not grid.in_bounds(goal):
        return None
    if start == goal:
        return (start,)

    queue: deque[Coord3D] = deque([start])
    parent: dict[Coord3D, Coord3D | None] = {start: None}

    while queue:
        cx, cy, cz = queue.popleft()
        for dx, dy, dz in DIRECTIONS_6:
            nxt = (cx + dx, cy + dy, cz + dz)
            if nxt in parent:
                continue
            if not grid.is_traversable(nxt, start=start, goal=goal):
                continue
            parent[nxt] = (cx, cy, cz)
            if nxt == goal:
                path: list[Coord3D] = []
                cur: Coord3D | None = goal
                while cur is not None:
                    path.append(cur)
                    cur = parent[cur]
                path.reverse()
                return tuple(path)
            queue.append(nxt)

    return None


def route_all_v0(grid: BuildingGrid) -> RoutingResult:
    """
    Route all requests independently via BFS and detect cross-system voxel collisions
    plus flat-horizontal drain run warnings.
    """
    routes: list[RoutePath] = []
    voxel_usage: Counter[Coord3D] = Counter()
    drain_warnings: list[str] = []

    for req in grid.requests:
        lb = (
            abs(req.source[0] - req.target[0])
            + abs(req.source[1] - req.target[1])
            + abs(req.source[2] - req.target[2])
        )
        path = route_single_bfs(grid, req.source, req.target)
        if path is None:
            routes.append(
                RoutePath(request=req, found=False, coords=(), manhattan_lower_bound=lb)
            )
            continue

        routes.append(
            RoutePath(request=req, found=True, coords=path, manhattan_lower_bound=lb)
        )
        # Exclude endpoints so shared riser source voxels are not falsely marked as mid-run collisions
        for coord in path[1:-1]:
            voxel_usage[coord] += 1

        if req.system == "drain":
            has_flat_run = any(
                path[i][2] == path[i + 1][2] for i in range(len(path) - 1)
            )
            if has_flat_run:
                drain_warnings.append(
                    f"Drain route '{req.id}' contains flat horizontal voxel segments (0% slope in v0)."
                )

    collisions = tuple(sorted(coord for coord, count in voxel_usage.items() if count > 1))
    return RoutingResult(
        routes=tuple(routes),
        collision_voxels=collisions,
        drain_slope_warnings=tuple(drain_warnings),
    )
