# building-mep-router

3D orthogonal Mechanical, Electrical, and Plumbing (MEP) routing engine and interactive Z-slice visualizer for multi-room apartment buildings.

## Implemented Baseline (v0.1)

- **Multi-Room 3D Voxel Grid Building Model** (`src/mep_router/model.py`): Represents building dimensions (`nx, ny, nz` at configurable `voxelSizeM`), structural walls with doorway cutouts, floor/ceiling plenums, vertical riser shafts, MEP fixtures, and source-to-fixture routing requests across disciplines (`cold_water`, `hot_water`, `drain`, `hvac`, `conduit`).
- **Single-Pipe Manhattan Shortest-Path v0 Router** (`src/mep_router/router.py`): 6-neighbor 3D BFS router that computes valid shortest-path trajectories through walkable plenums, shafts, and open room voxels independently per route, while flagging cross-system voxel collisions and drain slope issues for downstream resolution.
- **Bill-of-Materials (BOM) Calculator** (`src/mep_router/bom.py`): Computes per-system and total linear pipe/duct run length (`m`), 90-degree elbow counts from direction transitions, vertical riser segments, and pairwise path collision counts.
- **Layer-Slice SVG Viewer & Chrome UI** (`src/mep_router/svg_viewer.py`, `src/mep_router/server.py`): Zero-dependency `http.server` web viewer allowing Z-layer scrubbing (floor slab, room elevation, ceiling plenum), system filtering, BOM inspection, and collision diagnostics.
- **Fixtures & Test Suite** (`fixtures/`, `tests/`): Synthetic 2-bedroom (`two_bed_apartment_mep.json`) and studio (`compact_studio_mep.json`) building voxel models with `pytest` tests.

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
