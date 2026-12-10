"""Layer-slice SVG renderer for 3D voxel buildings and MEP routes."""

from __future__ import annotations

from html import escape

from .model import BuildingGrid, CellType
from .router import RoutingResult

CELL_COLORS = {
    CellType.AIR: "#0f172a",
    CellType.WALL: "#475569",
    CellType.FLOOR_SLAB: "#334155",
    CellType.PLENUM: "#172554",
    CellType.SHAFT: "#422006",
    CellType.FIXTURE: "#1e3a5f",
    CellType.OBSTACLE: "#3f1d2b",
}

SYSTEM_COLORS = {
    "cold_water": "#38bdf8",
    "hot_water": "#f97316",
    "drain": "#a3e635",
    "hvac": "#c084fc",
    "conduit": "#facc15",
}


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
    pad = 24
    width = grid.nx * cell_px + pad * 2
    height = grid.ny * cell_px + pad * 2

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'style="background:#0b1120;font-family:system-ui,-apple-system,sans-serif;">'
    ]

    # Voxel grid cells at z_level
    for y in range(grid.ny):
        for x in range(grid.nx):
            ctype = grid.cells[z_level][y][x]
            px = pad + x * cell_px
            py = pad + y * cell_px
            fill = CELL_COLORS.get(ctype, "#0f172a")
            parts.append(
                f'<rect x="{px}" y="{py}" width="{cell_px}" height="{cell_px}" '
                f'fill="{fill}" stroke="#1e293b" stroke-width="1" />'
            )

    # Fixtures on this Z slice
    for fx in grid.fixtures:
        if fx.coord[2] == z_level:
            cx = pad + (fx.coord[0] + 0.5) * cell_px
            cy = pad + (fx.coord[1] + 0.5) * cell_px
            parts.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{cell_px * 0.34:.1f}" '
                f'fill="#0284c7" stroke="#e0f2fe" stroke-width="1.5" />'
            )
            parts.append(
                f'<text x="{cx:.1f}" y="{cy - cell_px * 0.45:.1f}" fill="#e2e8f0" font-size="9" '
                f'text-anchor="middle">{escape(fx.id)}</text>'
            )

    # Routed MEP segments passing through z_level
    if routing is not None:
        for route in routing.routes:
            if not route.found:
                continue
            if system_filter is not None and route.request.system not in system_filter:
                continue
            color = SYSTEM_COLORS.get(route.request.system, "#ffffff")
            coords = route.coords
            # Horizontal segments at z_level
            for i in range(len(coords) - 1):
                a, b = coords[i], coords[i + 1]
                if a[2] == z_level and b[2] == z_level:
                    x1 = pad + (a[0] + 0.5) * cell_px
                    y1 = pad + (a[1] + 0.5) * cell_px
                    x2 = pad + (b[0] + 0.5) * cell_px
                    y2 = pad + (b[1] + 0.5) * cell_px
                    parts.append(
                        f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                        f'stroke="{color}" stroke-width="4" stroke-linecap="round" opacity="0.92" />'
                    )
            # Vertical pass-through dots on z_level
            for c in coords:
                if c[2] == z_level:
                    cx = pad + (c[0] + 0.5) * cell_px
                    cy = pad + (c[1] + 0.5) * cell_px
                    parts.append(
                        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.2" fill="{color}" />'
                    )

        # Collision highlights at z_level
        for cx_v, cy_v, cz_v in routing.collision_voxels:
            if cz_v == z_level:
                rx = pad + cx_v * cell_px + 2
                ry = pad + cy_v * cell_px + 2
                parts.append(
                    f'<rect x="{rx}" y="{ry}" width="{cell_px - 4}" height="{cell_px - 4}" '
                    f'fill="none" stroke="#ef4444" stroke-width="2.5" stroke-dasharray="3 2" />'
                )

    parts.append(
        f'<text x="{pad}" y="15" fill="#94a3b8" font-size="11">'
        f'{escape(grid.name)} · Z={z_level} ({z_level * grid.voxel_size_m:.2f} m)</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)
