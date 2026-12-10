"""3D voxel MEP routers (v0 BFS baseline and Milestone 1 system-aware A*) and diagnostics."""

from __future__ import annotations

import heapq
from collections import Counter, defaultdict, deque
from collections.abc import Collection, Mapping, Sequence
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

DEFAULT_SYSTEM_PRIORITY: tuple[str, ...] = (
    "drain",
    "hvac",
    "cold_water",
    "hot_water",
    "conduit",
    "electrical",
)


@dataclass(frozen=True)
class AStarConfig:
    """Configuration for system-aware 3D orthogonal A* MEP routing."""

    bend_penalty: float = 0.5
    vertical_penalty: float = 1.0
    clash_penalty: float = 12.0
    same_system_clash_penalty: float = 8.0
    clearance_penalty: float = 2.0
    clearance_radius: int = 0
    system_priority: tuple[str, ...] = DEFAULT_SYSTEM_PRIORITY
    enforce_drain_non_climbing: bool = True

    def __post_init__(self) -> None:
        for field_name in (
            "bend_penalty",
            "vertical_penalty",
            "clash_penalty",
            "same_system_clash_penalty",
            "clearance_penalty",
        ):
            if getattr(self, field_name) < 0:
                raise ValueError(f"{field_name} must be non-negative.")
        if self.clearance_radius < 0:
            raise ValueError("clearance_radius must be non-negative.")


@dataclass(frozen=True)
class ClashRecord:
    """Exact 3D shared-voxel or clearance collision between two routed paths."""

    kind: str
    coord: Coord3D
    other_coord: Coord3D
    route_a: str
    route_b: str
    system_a: str
    system_b: str
    distance_voxels: int
    cross_system: bool


@dataclass(frozen=True)
class DrainSlopeDiagnostic:
    """Sanitary drain-slope validation report for a single drain route."""

    route_id: str
    valid: bool
    has_upward_climb: bool
    has_flat_segment: bool
    climbing_segments: tuple[tuple[Coord3D, Coord3D], ...]
    flat_segments: tuple[tuple[Coord3D, Coord3D], ...]
    net_drop_voxels: int
    slope_ratio: float | None
    message: str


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
    mode: str = "v0_bfs"
    clashes: tuple[ClashRecord, ...] = ()
    drain_diagnostics: tuple[DrainSlopeDiagnostic, ...] = ()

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


def _manhattan(a: Coord3D, b: Coord3D) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])


def validate_drain_slope(route: RoutePath) -> DrainSlopeDiagnostic:
    """Validate that a sanitary drain route never climbs upward toward its riser."""
    if not route.found or not route.coords:
        return DrainSlopeDiagnostic(
            route_id=route.request.id,
            valid=False,
            has_upward_climb=False,
            has_flat_segment=False,
            climbing_segments=(),
            flat_segments=(),
            net_drop_voxels=0,
            slope_ratio=None,
            message=f"Drain route '{route.request.id}' could not be routed.",
        )

    climbing: list[tuple[Coord3D, Coord3D]] = []
    flat: list[tuple[Coord3D, Coord3D]] = []
    for i in range(len(route.coords) - 1):
        a, b = route.coords[i], route.coords[i + 1]
        dz = b[2] - a[2]
        if dz > 0:
            climbing.append((a, b))
        elif dz == 0:
            flat.append((a, b))

    has_upward_climb = bool(climbing)
    has_flat_segment = bool(flat)
    net_drop = route.coords[0][2] - route.coords[-1][2]
    horiz_steps = len(flat)
    slope_ratio = round(net_drop / horiz_steps, 4) if horiz_steps > 0 else None

    if has_upward_climb:
        first_a, first_b = climbing[0]
        message = (
            f"Drain route '{route.request.id}' climbs upward toward riser at "
            f"{len(climbing)} segment(s): {first_a} -> {first_b}."
        )
    elif has_flat_segment:
        message = (
            f"Drain route '{route.request.id}' never climbs upward "
            f"(net drop {net_drop} voxel(s)); contains flat horizontal voxel segments "
            f"(0% slope at voxel resolution)."
        )
    else:
        message = f"Drain route '{route.request.id}' drops monotonically with no upward climbs."

    return DrainSlopeDiagnostic(
        route_id=route.request.id,
        valid=not has_upward_climb,
        has_upward_climb=has_upward_climb,
        has_flat_segment=has_flat_segment,
        climbing_segments=tuple(climbing),
        flat_segments=tuple(flat),
        net_drop_voxels=net_drop,
        slope_ratio=slope_ratio,
        message=message,
    )


def validate_drain_routes(routes: Sequence[RoutePath]) -> tuple[DrainSlopeDiagnostic, ...]:
    """Run sanitary drain-slope validation across all drain routes."""
    return tuple(validate_drain_slope(r) for r in routes if r.request.system == "drain")


def detect_clashes(
    routes: Sequence[RoutePath],
    *,
    clearance_voxels: int = 0,
    cross_system_only: bool = False,
) -> tuple[ClashRecord, ...]:
    """
    Detect exact 3D shared-voxel collisions and optional clearance violations across routed paths.

    Endpoints are excluded so shared riser/fixture terminals are not flagged as mid-run clashes.
    """
    if clearance_voxels < 0:
        raise ValueError("clearance_voxels must be non-negative.")

    routed = [r for r in routes if r.found and len(r.coords) > 2]
    clashes: list[ClashRecord] = []

    for i in range(len(routed)):
        ra = routed[i]
        interior_a = sorted(set(ra.coords[1:-1]))
        set_a = set(interior_a)
        for j in range(i + 1, len(routed)):
            rb = routed[j]
            cross_system = ra.request.system != rb.request.system
            if cross_system_only and not cross_system:
                continue

            interior_b = sorted(set(rb.coords[1:-1]))
            set_b = set(interior_b)

            for coord in sorted(set_a & set_b):
                clashes.append(
                    ClashRecord(
                        kind="shared_voxel",
                        coord=coord,
                        other_coord=coord,
                        route_a=ra.request.id,
                        route_b=rb.request.id,
                        system_a=ra.request.system,
                        system_b=rb.request.system,
                        distance_voxels=0,
                        cross_system=cross_system,
                    )
                )

            if clearance_voxels > 0:
                for a in interior_a:
                    for b in interior_b:
                        if a == b:
                            continue
                        dist = _manhattan(a, b)
                        if 0 < dist <= clearance_voxels:
                            clashes.append(
                                ClashRecord(
                                    kind="clearance",
                                    coord=a,
                                    other_coord=b,
                                    route_a=ra.request.id,
                                    route_b=rb.request.id,
                                    system_a=ra.request.system,
                                    system_b=rb.request.system,
                                    distance_voxels=dist,
                                    cross_system=cross_system,
                                )
                            )

    return tuple(clashes)


def _occupancy_penalty(
    coord: Coord3D,
    system: str,
    start: Coord3D,
    goal: Coord3D,
    config: AStarConfig,
    occupied_voxels: Mapping[Coord3D, Collection[str] | int] | None,
) -> float:
    if not occupied_voxels or coord == start or coord == goal:
        return 0.0

    penalty = 0.0
    occupants = occupied_voxels.get(coord)
    if occupants is not None:
        if isinstance(occupants, int):
            penalty += occupants * config.clash_penalty
        else:
            cross_count = sum(1 for s in occupants if s != system)
            same_count = sum(1 for s in occupants if s == system)
            penalty += (
                cross_count * config.clash_penalty
                + same_count * config.same_system_clash_penalty
            )

    if config.clearance_radius > 0 and config.clearance_penalty > 0:
        r = config.clearance_radius
        cx, cy, cz = coord
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                for dz in range(-r, r + 1):
                    dist = abs(dx) + abs(dy) + abs(dz)
                    if dist == 0 or dist > r:
                        continue
                    nb = (cx + dx, cy + dy, cz + dz)
                    if nb == start or nb == goal:
                        continue
                    nb_occ = occupied_voxels.get(nb)
                    if not nb_occ:
                        continue
                    if isinstance(nb_occ, int):
                        if nb_occ > 0:
                            penalty += config.clearance_penalty
                    elif any(s != system for s in nb_occ):
                        penalty += config.clearance_penalty

    return penalty


def route_single_astar(
    grid: BuildingGrid,
    start: Coord3D,
    goal: Coord3D,
    *,
    system: str = "cold_water",
    config: AStarConfig | None = None,
    occupied_voxels: Mapping[Coord3D, Collection[str] | int] | None = None,
) -> tuple[Coord3D, ...] | None:
    """
    Find a minimum-cost 6-neighbor orthogonal path using system-aware 3D A*.

    Supports configurable bend penalties, vertical-riser penalties, soft cross-system
    clash avoidance, and non-climbing enforcement for sanitary drain routes.
    """
    if not grid.in_bounds(start) or not grid.in_bounds(goal):
        return None
    if start == goal:
        return (start,)

    cfg = config or AStarConfig()
    if system == "drain" and cfg.enforce_drain_non_climbing and start[2] < goal[2]:
        return None

    State = tuple[Coord3D, Coord3D | None]
    start_state: State = (start, None)
    best_g: dict[State, float] = {start_state: 0.0}
    came_from: dict[State, State | None] = {start_state: None}
    heap: list[tuple[float, int, float, Coord3D, Coord3D | None]] = [
        (float(_manhattan(start, goal)), 0, 0.0, start, None)
    ]
    counter = 0

    while heap:
        _, _, cur_g, coord, prev_dir = heapq.heappop(heap)
        cur_state: State = (coord, prev_dir)
        if cur_g > best_g.get(cur_state, float("inf")):
            continue

        if coord == goal:
            path: list[Coord3D] = []
            trace: State | None = cur_state
            while trace is not None:
                path.append(trace[0])
                trace = came_from[trace]
            path.reverse()
            return tuple(path)

        cx, cy, cz = coord
        for d in DIRECTIONS_6:
            dx, dy, dz = d
            if system == "drain" and cfg.enforce_drain_non_climbing and dz > 0:
                continue
            nxt = (cx + dx, cy + dy, cz + dz)
            if not grid.is_traversable(nxt, start=start, goal=goal):
                continue

            step_cost = 1.0
            if dz != 0:
                step_cost += cfg.vertical_penalty
            if prev_dir is not None and d != prev_dir:
                step_cost += cfg.bend_penalty
            step_cost += _occupancy_penalty(nxt, system, start, goal, cfg, occupied_voxels)

            nxt_g = cur_g + step_cost
            nxt_state: State = (nxt, d)
            if nxt_g < best_g.get(nxt_state, float("inf")):
                best_g[nxt_state] = nxt_g
                came_from[nxt_state] = cur_state
                counter += 1
                f_score = nxt_g + _manhattan(nxt, goal)
                heapq.heappush(heap, (f_score, counter, nxt_g, nxt, d))

    return None


def route_all_astar(
    grid: BuildingGrid,
    config: AStarConfig | None = None,
    *,
    clearance_voxels: int | None = None,
) -> RoutingResult:
    """
    Route all requests sequentially by system priority using 3D A* with soft clash avoidance,
    then run exact 3D clash detection and sanitary drain-slope validation.
    """
    cfg = config or AStarConfig()
    priority_rank = {sys_name: idx for idx, sys_name in enumerate(cfg.system_priority)}
    ordered_requests = [
        req
        for _, req in sorted(
            enumerate(grid.requests),
            key=lambda item: (priority_rank.get(item[1].system, len(cfg.system_priority)), item[0]),
        )
    ]

    occupied: dict[Coord3D, list[str]] = defaultdict(list)
    routes: list[RoutePath] = []

    for req in ordered_requests:
        lb = _manhattan(req.source, req.target)
        path = route_single_astar(
            grid,
            req.source,
            req.target,
            system=req.system,
            config=cfg,
            occupied_voxels=occupied,
        )
        if path is None:
            routes.append(
                RoutePath(request=req, found=False, coords=(), manhattan_lower_bound=lb)
            )
            continue

        routes.append(
            RoutePath(request=req, found=True, coords=path, manhattan_lower_bound=lb)
        )
        # Exclude endpoints so shared riser/fixture terminals can connect multiple runs
        for coord in path[1:-1]:
            occupied[coord].append(req.system)

    effective_clearance = cfg.clearance_radius if clearance_voxels is None else clearance_voxels
    clashes = detect_clashes(routes, clearance_voxels=effective_clearance)
    collision_voxels = tuple(sorted({c.coord for c in clashes if c.kind == "shared_voxel"}))
    drain_diagnostics = validate_drain_routes(routes)
    drain_warnings = tuple(
        diag.message for diag in drain_diagnostics if not diag.valid or diag.has_flat_segment
    )

    return RoutingResult(
        routes=tuple(routes),
        collision_voxels=collision_voxels,
        drain_slope_warnings=drain_warnings,
        mode="astar",
        clashes=clashes,
        drain_diagnostics=drain_diagnostics,
    )


def route_all_v0(grid: BuildingGrid, *, clearance_voxels: int = 0) -> RoutingResult:
    """
    Route all requests independently via BFS and detect cross-system voxel collisions
    plus flat-horizontal drain run warnings.
    """
    routes: list[RoutePath] = []
    voxel_usage: Counter[Coord3D] = Counter()
    drain_warnings: list[str] = []

    for req in grid.requests:
        lb = _manhattan(req.source, req.target)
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
            has_climb = any(path[i + 1][2] > path[i][2] for i in range(len(path) - 1))
            has_flat_run = any(
                path[i][2] == path[i + 1][2] for i in range(len(path) - 1)
            )
            if has_climb:
                drain_warnings.append(
                    f"Drain route '{req.id}' climbs upward toward riser in v0."
                )
            if has_flat_run:
                drain_warnings.append(
                    f"Drain route '{req.id}' contains flat horizontal voxel segments (0% slope in v0)."
                )

    collisions = tuple(sorted(coord for coord, count in voxel_usage.items() if count > 1))
    clashes = detect_clashes(routes, clearance_voxels=clearance_voxels)
    drain_diagnostics = validate_drain_routes(routes)
    return RoutingResult(
        routes=tuple(routes),
        collision_voxels=collisions,
        drain_slope_warnings=tuple(drain_warnings),
        mode="v0_bfs",
        clashes=clashes,
        drain_diagnostics=drain_diagnostics,
    )
