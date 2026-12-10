"""Layer-slice SVG renderer for 3D voxel buildings and MEP routes."""

from __future__ import annotations

from collections import defaultdict
from html import escape

from .bom import count_elbows
from .model import BuildingGrid, CellType
from .router import ClashRecord, DrainSlopeDiagnostic, RoutePath, RoutingResult

CELL_COLORS = {
    CellType.AIR: "#0b1220",
    CellType.WALL: "#334155",
    CellType.FLOOR_SLAB: "#1e293b",
    CellType.PLENUM: "#101f3d",
    CellType.SHAFT: "#3b1d0a",
    CellType.FIXTURE: "#0f2d4a",
    CellType.OBSTACLE: "#3f1424",
}

SYSTEM_COLORS = {
    "cold_water": "#38bdf8",
    "hot_water": "#f97316",
    "drain": "#a3e635",
    "hvac": "#c084fc",
    "conduit": "#facc15",
    "electrical": "#facc15",
}

SYSTEM_STROKE_WIDTHS = {
    "hvac": 5.5,
    "drain": 4.5,
    "cold_water": 3.5,
    "hot_water": 3.5,
    "conduit": 2.8,
    "electrical": 2.8,
}


def _canonical_filter_system(system: str) -> str:
    return "electrical" if system == "conduit" else system


def _expand_system_filter(system_filter: set[str] | None) -> set[str] | None:
    if system_filter is None:
        return None
    expanded = set(system_filter)
    if "electrical" in expanded:
        expanded.add("conduit")
    if "conduit" in expanded:
        expanded.add("electrical")
    return expanded


def _summarize_route_clashes(
    clashes: tuple[ClashRecord, ...],
) -> dict[str, tuple[int, int, str]]:
    """Return {route_id: (shared_count, clearance_count, status_text)}."""
    shared_counts: dict[str, int] = defaultdict(int)
    clearance_counts: dict[str, int] = defaultdict(int)
    peers: dict[str, set[str]] = defaultdict(set)

    for c in clashes:
        if c.kind == "shared_voxel":
            shared_counts[c.route_a] += 1
            shared_counts[c.route_b] += 1
        else:
            clearance_counts[c.route_a] += 1
            clearance_counts[c.route_b] += 1
        peers[c.route_a].add(f"{c.route_b} ({c.system_b})")
        peers[c.route_b].add(f"{c.route_a} ({c.system_a})")

    summary: dict[str, tuple[int, int, str]] = {}
    all_route_ids = set(shared_counts) | set(clearance_counts)
    for rid in all_route_ids:
        sh = shared_counts[rid]
        cl = clearance_counts[rid]
        parts: list[str] = []
        if sh:
            parts.append(f"{sh} shared")
        if cl:
            parts.append(f"{cl} clearance")
        peer_str = ", ".join(sorted(peers[rid]))
        summary[rid] = (sh, cl, f"{', '.join(parts)} vs {peer_str}")
    return summary


def _drain_status_map(
    diagnostics: tuple[DrainSlopeDiagnostic, ...],
) -> dict[str, DrainSlopeDiagnostic]:
    return {d.route_id: d for d in diagnostics}


def _layer_role_label(grid: BuildingGrid, z_level: int) -> str:
    row_types = {
        grid.cells[z_level][y][x]
        for y in range(grid.ny)
        for x in range(grid.nx)
    }
    if CellType.FLOOR_SLAB in row_types and CellType.AIR not in row_types and CellType.PLENUM not in row_types:
        return "Floor Slab"
    if CellType.PLENUM in row_types:
        return "Ceiling Plenum"
    return "Room Level"


def render_layer_svg(
    grid: BuildingGrid,
    z_level: int,
    routing: RoutingResult | None = None,
    system_filter: set[str] | None = None,
) -> str:
    """Render a horizontal Z-slice of the 3D voxel building and routed MEP networks."""
    if not (0 <= z_level < grid.nz):
        raise ValueError(f"z_level {z_level} out of bounds [0, {grid.nz - 1}].")

    cell_px = 28
    pad_x = 28
    pad_top = 34
    pad_bottom = 20
    width = grid.nx * cell_px + pad_x * 2
    height = grid.ny * cell_px + pad_top + pad_bottom
    expanded_filter = _expand_system_filter(system_filter)

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'style="background:#070c17;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;">'
    ]

    # Coordinate grid rulers
    for x in range(0, grid.nx, 2):
        tx = pad_x + (x + 0.5) * cell_px
        parts.append(
            f'<text x="{tx:.1f}" y="{pad_top - 6}" fill="#64748b" font-size="8" '
            f'text-anchor="middle">{x}</text>'
        )
    for y in range(0, grid.ny, 2):
        ty = pad_top + (y + 0.5) * cell_px + 3
        parts.append(
            f'<text x="{pad_x - 8}" y="{ty:.1f}" fill="#64748b" font-size="8" '
            f'text-anchor="end">{y}</text>'
        )

    # Voxel grid cells at z_level
    for y in range(grid.ny):
        for x in range(grid.nx):
            ctype = grid.cells[z_level][y][x]
            px = pad_x + x * cell_px
            py = pad_top + y * cell_px
            fill = CELL_COLORS.get(ctype, "#0b1220")
            stroke = "#162235"
            if ctype == CellType.WALL:
                stroke = "#475569"
            elif ctype == CellType.PLENUM:
                stroke = "#1e3a6d"
            parts.append(
                f'<rect x="{px}" y="{py}" width="{cell_px}" height="{cell_px}" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="1" />'
            )
            if ctype == CellType.OBSTACLE:
                parts.append(
                    f'<line x1="{px + 4}" y1="{py + 4}" x2="{px + cell_px - 4}" y2="{py + cell_px - 4}" '
                    f'stroke="#be123c" stroke-width="1.5" opacity="0.85" />'
                    f'<line x1="{px + cell_px - 4}" y1="{py + 4}" x2="{px + 4}" y2="{py + cell_px - 4}" '
                    f'stroke="#be123c" stroke-width="1.5" opacity="0.85" />'
                )
            elif ctype == CellType.SHAFT:
                parts.append(
                    f'<rect x="{px + 3}" y="{py + 3}" width="{cell_px - 6}" height="{cell_px - 6}" '
                    f'fill="none" stroke="#d97706" stroke-width="1.2" stroke-dasharray="3 2" />'
                )

    # Shaft labels on this slice
    for sh in grid.shafts:
        if sh.z_min <= z_level <= sh.z_max:
            sx = pad_x + (sh.x + 0.5) * cell_px
            sy = pad_top + (sh.y + 0.5) * cell_px + 3
            parts.append(
                f'<text x="{sx:.1f}" y="{sy:.1f}" fill="#fbbf24" font-size="7.5" '
                f'font-weight="600" text-anchor="middle">SH</text>'
            )

    route_clash_summary = _summarize_route_clashes(routing.clashes) if routing is not None else {}
    drain_diag_map = _drain_status_map(routing.drain_diagnostics) if routing is not None else {}

    # Connected route statistics per fixture for rich fixture hover tooltips
    routes_by_fixture: dict[str, list[RoutePath]] = defaultdict(list)
    if routing is not None:
        for route in routing.routes:
            if route.request.fixture_id:
                routes_by_fixture[route.request.fixture_id].append(route)
            else:
                for fx in grid.fixtures:
                    if route.request.source == fx.coord or route.request.target == fx.coord:
                        routes_by_fixture[fx.id].append(route)

    # Routed MEP segments passing through z_level
    if routing is not None:
        for route in routing.routes:
            if not route.found or not route.coords:
                continue
            sys_name = route.request.system
            if expanded_filter is not None and sys_name not in expanded_filter:
                continue

            color = SYSTEM_COLORS.get(sys_name, "#ffffff")
            stroke_w = SYSTEM_STROKE_WIDTHS.get(sys_name, 3.8)
            canonical_sys = _canonical_filter_system(sys_name)
            coords = route.coords

            has_slice_presence = any(c[2] == z_level for c in coords)
            if not has_slice_presence:
                continue

            elbows = count_elbows(coords)
            length_m = route.step_count * grid.voxel_size_m
            z_vals = [c[2] for c in coords]
            z_span = f"Z={min(z_vals)}" if min(z_vals) == max(z_vals) else f"Z={min(z_vals)}..{max(z_vals)}"

            sh_c, cl_c, clash_detail = route_clash_summary.get(route.request.id, (0, 0, "Clean (0 clashes)"))
            total_c = sh_c + cl_c

            drain_diag = drain_diag_map.get(route.request.id)
            drain_status = ""
            climbing_edges: set[tuple[tuple[int, int, int], tuple[int, int, int]]] = set()
            flat_edges: set[tuple[tuple[int, int, int], tuple[int, int, int]]] = set()
            if drain_diag is not None:
                climbing_edges = set(drain_diag.climbing_segments)
                flat_edges = set(drain_diag.flat_segments)
                if drain_diag.has_upward_climb:
                    drain_status = f"FAIL: upward climb ({len(drain_diag.climbing_segments)} seg)"
                elif drain_diag.has_flat_segment:
                    drain_status = f"WARN: 0% flat segments (net drop {drain_diag.net_drop_voxels}v)"
                else:
                    drain_status = f"VALID: monotonic drop ({drain_diag.net_drop_voxels}v)"

            parts.append(
                f'<g class="mep-route" data-kind="route" '
                f'data-route-id="{escape(route.request.id)}" '
                f'data-system="{escape(sys_name)}" '
                f'data-filter-system="{escape(canonical_sys)}" '
                f'data-z-level="{z_level}" '
                f'data-z-span="{escape(z_span)}" '
                f'data-length-m="{length_m:.2f}" '
                f'data-steps="{route.step_count}" '
                f'data-elbows="{elbows}" '
                f'data-clash-count="{total_c}" '
                f'data-clash-status="{escape(clash_detail)}" '
                f'data-drain-status="{escape(drain_status)}">'
            )

            # Horizontal segments at z_level
            for i in range(len(coords) - 1):
                a, b = coords[i], coords[i + 1]
                if a[2] == z_level and b[2] == z_level:
                    x1 = pad_x + (a[0] + 0.5) * cell_px
                    y1 = pad_top + (a[1] + 0.5) * cell_px
                    x2 = pad_x + (b[0] + 0.5) * cell_px
                    y2 = pad_top + (b[1] + 0.5) * cell_px

                    is_climb = (a, b) in climbing_edges
                    is_flat = (a, b) in flat_edges
                    seg_stroke = "#ef4444" if is_climb else color
                    dash_attr = ' stroke-dasharray="4 3"' if is_climb else ""

                    # Casing + inner pipe
                    parts.append(
                        f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                        f'stroke="#020617" stroke-width="{stroke_w + 2.4:.1f}" stroke-linecap="round" opacity="0.7" />'
                    )
                    parts.append(
                        f'<line class="mep-seg" x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                        f'stroke="{seg_stroke}" stroke-width="{stroke_w:.1f}" stroke-linecap="round"{dash_attr} opacity="0.95" />'
                    )
                    if is_flat and sys_name == "drain":
                        mx = (x1 + x2) * 0.5
                        my = (y1 + y2) * 0.5
                        parts.append(
                            f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="2.2" fill="#f59e0b" opacity="0.9" />'
                        )
                    # Transparent wide hit-target for effortless hover tooltips
                    parts.append(
                        f'<line class="mep-hit" x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                        f'stroke="transparent" stroke-width="14" stroke-linecap="round" '
                        f'data-seg-z="{z_level}" />'
                    )

            # Nodes / Vertical transitions on z_level
            for idx, c in enumerate(coords):
                if c[2] != z_level:
                    continue
                cx = pad_x + (c[0] + 0.5) * cell_px
                cy = pad_top + (c[1] + 0.5) * cell_px
                goes_up = (idx > 0 and coords[idx - 1][2] > z_level) or (
                    idx + 1 < len(coords) and coords[idx + 1][2] > z_level
                )
                goes_down = (idx > 0 and coords[idx - 1][2] < z_level) or (
                    idx + 1 < len(coords) and coords[idx + 1][2] < z_level
                )

                if goes_up or goes_down:
                    parts.append(
                        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="6.2" '
                        f'fill="#070c17" stroke="{color}" stroke-width="2" />'
                    )
                    inner_r = "2.5" if goes_down else "3.6"
                    fill_inner = color if goes_up else "none"
                    parts.append(
                        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{inner_r}" '
                        f'fill="{fill_inner}" stroke="{color}" stroke-width="1.3" />'
                    )
                else:
                    parts.append(
                        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{max(2.6, stroke_w * 0.55):.1f}" fill="{color}" />'
                    )
                parts.append(
                    f'<circle class="mep-hit" cx="{cx:.1f}" cy="{cy:.1f}" r="8" fill="transparent" '
                    f'data-seg-z="{z_level}" />'
                )

            parts.append("</g>")

    # Fixtures on this Z slice (drawn above pipe endpoints so fixture badges stay legible)
    for fx in grid.fixtures:
        if fx.coord[2] != z_level:
            continue
        cx = pad_x + (fx.coord[0] + 0.5) * cell_px
        cy = pad_top + (fx.coord[1] + 0.5) * cell_px

        conn_routes = [r for r in routes_by_fixture.get(fx.id, []) if r.found]
        total_len_m = sum(r.step_count * grid.voxel_size_m for r in conn_routes)
        total_elbows = sum(count_elbows(r.coords) for r in conn_routes)
        fx_clashes = sum(route_clash_summary.get(r.request.id, (0, 0, ""))[0] + route_clash_summary.get(r.request.id, (0, 0, ""))[1] for r in conn_routes)
        fx_clash_status = "Clean (0 clashes)" if fx_clashes == 0 else f"{fx_clashes} clash(es) on connected run(s)"
        sys_list = ", ".join(fx.systems) if fx.systems else "none"
        filter_systems = " ".join(sorted({_canonical_filter_system(s) for s in fx.systems}))

        parts.append(
            f'<g class="mep-fixture" data-kind="fixture" '
            f'data-fixture-id="{escape(fx.id)}" '
            f'data-fixture-kind="{escape(fx.kind)}" '
            f'data-room="{escape(fx.room)}" '
            f'data-system="{escape(sys_list)}" '
            f'data-filter-systems="{escape(filter_systems)}" '
            f'data-z-level="{fx.coord[2]}" '
            f'data-coord="{fx.coord[0]},{fx.coord[1]},{fx.coord[2]}" '
            f'data-length-m="{total_len_m:.2f}" '
            f'data-elbows="{total_elbows}" '
            f'data-route-count="{len(conn_routes)}" '
            f'data-clash-count="{fx_clashes}" '
            f'data-clash-status="{escape(fx_clash_status)}">'
        )
        parts.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{cell_px * 0.34:.1f}" '
            f'fill="#0284c7" stroke="#e0f2fe" stroke-width="1.6" />'
        )
        parts.append(
            f'<text x="{cx:.1f}" y="{cy - cell_px * 0.44:.1f}" fill="#e2e8f0" font-size="8.5" '
            f'font-weight="600" text-anchor="middle">{escape(fx.id)}</text>'
        )
        parts.append("</g>")

    # Clash highlight markers at z_level
    if routing is not None:
        # Group clashes by voxel on z_level so markers carry exact details
        clashes_by_voxel: dict[tuple[int, int], list[ClashRecord]] = defaultdict(list)
        for clash in routing.clashes:
            if clash.coord[2] == z_level:
                clashes_by_voxel[(clash.coord[0], clash.coord[1])].append(clash)
            if clash.other_coord != clash.coord and clash.other_coord[2] == z_level:
                clashes_by_voxel[(clash.other_coord[0], clash.other_coord[1])].append(clash)

        # Fallback if routing has collision_voxels without ClashRecord objects
        for cx_v, cy_v, cz_v in routing.collision_voxels:
            if cz_v == z_level and (cx_v, cy_v) not in clashes_by_voxel:
                clashes_by_voxel[(cx_v, cy_v)] = []

        for (cx_v, cy_v), voxel_clashes in sorted(clashes_by_voxel.items()):
            involves_systems = sorted(
                {
                    _canonical_filter_system(s)
                    for c in voxel_clashes
                    for s in (c.system_a, c.system_b)
                }
            )
            if expanded_filter is not None and voxel_clashes:
                if not any(
                    c.system_a in expanded_filter and c.system_b in expanded_filter
                    for c in voxel_clashes
                ):
                    continue

            has_shared = any(c.kind == "shared_voxel" for c in voxel_clashes) or not voxel_clashes
            stroke_c = "#ef4444" if has_shared else "#f59e0b"
            kind_label = "shared_voxel" if has_shared else "clearance"
            summary_txt = (
                "; ".join(f"{c.route_a} ({c.system_a}) vs {c.route_b} ({c.system_b})" for c in voxel_clashes)
                or "Shared voxel collision"
            )
            rx = pad_x + cx_v * cell_px + 2
            ry = pad_top + cy_v * cell_px + 2
            cx_m = pad_x + (cx_v + 0.5) * cell_px
            cy_m = pad_top + (cy_v + 0.5) * cell_px
            sz = cell_px - 4

            parts.append(
                f'<g class="mep-clash" data-kind="clash" '
                f'data-clash-kind="{escape(kind_label)}" '
                f'data-filter-systems="{escape(" ".join(involves_systems))}" '
                f'data-coord="{cx_v},{cy_v},{z_level}" '
                f'data-z-level="{z_level}" '
                f'data-clash-status="{escape(summary_txt)}">'
            )
            parts.append(
                f'<rect x="{rx}" y="{ry}" width="{sz}" height="{sz}" '
                f'fill="{stroke_c}" fill-opacity="0.14" stroke="{stroke_c}" '
                f'stroke-width="2.2" stroke-dasharray="3 2" rx="3" />'
            )
            parts.append(
                f'<line x1="{cx_m - 4:.1f}" y1="{cy_m - 4:.1f}" x2="{cx_m + 4:.1f}" y2="{cy_m + 4:.1f}" '
                f'stroke="{stroke_c}" stroke-width="1.8" />'
                f'<line x1="{cx_m + 4:.1f}" y1="{cy_m - 4:.1f}" x2="{cx_m - 4:.1f}" y2="{cy_m + 4:.1f}" '
                f'stroke="{stroke_c}" stroke-width="1.8" />'
            )
            parts.append("</g>")

    role_label = _layer_role_label(grid, z_level)
    parts.append(
        f'<text x="{pad_x}" y="16" fill="#cbd5e1" font-size="10.5" font-weight="600">'
        f'{escape(grid.name)} · Z={z_level} ({z_level * grid.voxel_size_m:.2f}m · {escape(role_label)})</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)
