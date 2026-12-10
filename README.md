# building-mep-router

3D orthogonal Mechanical, Electrical, and Plumbing (MEP) routing engine and interactive 2D/3D visualizer for multi-room apartment buildings.

## Implemented

- **Multi-Room 3D Voxel Grid Building Model** (`src/mep_router/model.py`): Represents building dimensions (`nx, ny, nz` at configurable `voxelSizeM`), structural walls with doorway cutouts, floor/ceiling plenums, vertical riser shafts, MEP fixtures, and source-to-fixture routing requests across disciplines (`cold_water`, `hot_water`, `drain`, `hvac`, `conduit`).
- **System-Aware 3D A* & v0 BFS Routers** (`src/mep_router/router.py`): Configurable 6-neighbor 3D orthogonal A* router with bend, vertical riser, and soft clash penalties, system priority ordering, non-climbing sanitary drain-slope enforcement, exact 3D shared-voxel and clearance clash detection, plus the baseline v0 BFS router.
- **Costed Bill-of-Materials & CSV Export** (`src/mep_router/bom.py`): Computes per-system and total linear pipe/duct run length (`m`), nominal diameters, 90-degree elbow counts, vertical riser transitions, estimated material/fitting costs, and downloadable CSV BOM export (`system,diameter,length,elbows,risers,cost`) via `POST /api/bom.csv` and `GET /api/fixtures/<name>/bom.csv`.
- **2D Z-Slice SVG & 3D Isometric Cutaway HUD** (`src/mep_router/svg_viewer.py`, `src/mep_router/server.py`, `src/mep_router/web/index.html`): Zero-dependency `http.server` web viewer with synchronized 2D Z-slice SVG and interactive 3D HTML5 Canvas cutaway, system visibility pills, live routing control sliders (bend, riser, and clash penalties), drag-to-reorder system priority list with `POST /api/route` re-routing, clickable clash list jumping both 2D slice and 3D camera to the clash coordinate, BOM inspection, and CSV download.
- **Fixtures & Test Suite** (`fixtures/`, `tests/`): Synthetic 2-level duplex (`duplex_mep.json` with 2 riser shafts, kitchen, 2 bathrooms, and laundry), 2-bedroom apartment (`two_bed_apartment_mep.json`), and studio (`compact_studio_mep.json`) building voxel models with `pytest` tests.

## Running Locally

Start the local web server (default `http://127.0.0.1:8010`, override with `PORT`):

```bash
PYTHONPATH=src python3 -m mep_router.server
```

Run the test suite:

```bash
pytest
```

## Remaining Work (8+ Hour C2 Roadmap)

1. **Multi-Layer Orthogonal A* & Rip-Up-and-Reroute Solver**: Replace independent BFS with congestion-penalized 3D A* and iterative rip-up-and-reroute across all MEP disciplines simultaneously.
2. **Hard Geometric & Code Constraints**: Enforce zero pipe-duct-wall intersections, discipline-specific clearance envelopes, minimum sanitary drain slopes (1–2% grade), and minimum bend-radius limits for HVAC ducts and conduits.
3. **Steiner Tree & Trunk-Branch Synthesis**: Consolidate parallel supply/drain runs into shared main trunks and branch takeoffs with tee fitting accounting.
4. **3D Cutaway Chrome Viewer**: Add an interactive 3D cutaway visualization (Canvas/WebGL) showing structural walls, plenums, shafts, and collision-free color-coded MEP networks.

### Done When Benchmarks

- Achieves zero pipe-duct-wall and cross-discipline collisions across 200 randomized multi-room apartment plans.
- Enforces 1–2% minimum downward slope on all sanitary drain runs and required clearance envelopes.
- Keeps total routed length within 10% of independent shortest-path lower bounds across all 200 benchmark plans.
