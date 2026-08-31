# Composer Output Refactoring Design

**Date**: 2026-07-23
**Status**: Design draft
**Author**: Zxzz106

## Motivation

Current composer output has two problems:

1. **Scalability**: GPKG with 20+ columns per building and full MultiPolygon geometry
   does not scale to cities with 10^5--10^6 buildings.  Forge reads GPKG row by row,
   builds BuildingRecord dataclass instances, then converts to arrays -- unnecessary
   serialization round-trip.

2. **Missing connectors**: Buildings are spatially isolated in the GPKG with no
   topological link to the road network that serves as the pipe corridor.  The
   DemandNodeRecord and BranchPipeRecord contracts exist but are not produced.

This refactoring adds a building-to-road connector, shifts forge consumption from
dataclass iteration to NumPy matrices, and separates frontend geometry (GPKG) from
computation data (`.npz`).  Per-building precision is preserved throughout.

## Architecture

```
composer output directory:

data/composed/{city}/
├── {city}.gpkg                    # Geometry for frontend 3D rendering
│   ├── buildings                  # MultiPolygon + height_m, height_var
│   ├── road_network               # LineString
│   ├── land_use                   # Polygon
│   ├── demand_nodes               # Point (new, connector output)
│   └── branch_pipes               # LineString (new, connector output)
│
├── {city}.npz                     # Numeric matrices for forge
│   ├── centroids                  (N, 2) float32    lon, lat
│   ├── archetype_idx              (N, 2) int8       [building_type_idx, era_idx]
│   ├── floor_area                 (N,)  float32     m2
│   ├── footprint_area             (N,)  float32     m2
│   ├── is_heated                  (N,)  bool
│   ├── zone_id                    (N,)  int32
│   ├── demand_node_id             (N,)  int32        building → demand node
│   ├── road_segment_id            (N,)  int32        building → nearest road
│   └── fraction_along             (N,)  float32      projection position [0, 1]
│
├── {city}_columns.json            # Column-name lookup for .npz arrays
│   └── {"centroids": ["lon", "lat"], ...}
│
├── {city}_meta.json               # Non-spatial metadata
│   ├── weather_profile            # WeatherProfile (from weather_mapper)
│   ├── energy_prices              # EnergyPriceProfile (from price_deriver)
│   ├── demographics               # Demographics (from demography)
│   └── system_params
│       ├── supply_temp_C          # Design supply temperature
│       ├── return_temp_C          # Design return temperature
│       ├── roughness_mm           # Pipe absolute roughness (0.5 mm)
│       ├── archetype_table        # Equivalent to contracts/archetypes.py
│       └── climate_zone_labels    # Zone name ↔ index mapping
│
└── {city}_cities.json             # (existing) city index metadata
```

### Separation of concerns

| File | Consumer | Purpose |
|------|----------|---------|
| `{city}.gpkg` | Frontend (deck.gl, MapLibre) | 3D building rendering, road map, land use overlay |
| `{city}.npz` | Forge (scenario_builder.py) | All numeric inputs: centroids, archetypes, zones, topology links |
| `{city}_meta.json` | Forge, data pipeline | Weather, prices, demographics, system constants |
| `{city}_columns.json` | Forge | Column-name to index mapping for .npz arrays |

Total matrix storage for 1M buildings: ~23 MB (vs ~400 MB+ for full GPKG with
geometry + 20 columns).

## Changes by Module

### 1. contracts/physical.py

**BuildingRecord** — simplify per-row storage.  Remove fields that are either
frontend-only (height_m, height_var, source, gba_id) or derivable from archetype
+ noise (individual U, SHGC, ACH, climate_zone on every row).

| Field | Status | Rationale |
|-------|--------|-----------|
| `building_id` | keep | Primary key, links NPZ row to GPKG row |
| `building_type` / `era` | replace with `archetype_idx` | (type_idx, era_idx) int8 → lookup table in meta.json |
| `floor_area_m2` | keep | Per-building unique, needed for load scaling |
| `footprint_area_m2` | keep | Per-building unique |
| `n_floors` | keep | Height correction (+2% per m above 4m, §1.3.三) |
| `U_wall_W_per_m2K` | remove → archetype | GB 50736 table lookup + ±10% noise |
| `U_roof_W_per_m2K` | remove → archetype | Same |
| `SHGC` | remove → archetype | Same |
| `ACH` | remove → archetype | Same |
| `climate_zone` | remove → meta | One per city, not per building |
| `centroid_lon` / `centroid_lat` | keep | Essential for spatial ops |
| `is_heated` | keep | Flags participation in district heating |
| `zone_id` | keep | OPTICS partition membership |
| `osm_id` | remove → GPKG only | Frontend provenance only |
| `height_m` / `height_var` | remove → GPKG only | Frontend 3D stretch only |
| `source` / `gba_id` | remove → GPKG only | Frontend provenance only |

New `archetype_idx` is `tuple[int, int]` = `(building_type, era)`, each `int8`.
Building types mapped: residential(0), commercial(1), industrial(2), public(3).
Eras mapped: pre-1980(0), 1980-2000(1), 2001-2015(2), post-2015(3).

**BranchPipeRecord** — keep minimal, no hydraulic presets.

```python
@dataclass(slots=True)
class BranchPipeRecord:
    pipe_id: int
    zone_id: int
    from_node_id: int          # zone header (-1) or upstream node
    to_node_id: int            # demand node
    length_m: float            # Euclidean or road-following distance
```

Rationale: diameter, flow rate, and pressure drop are LP optimization decisions
made by `pipe_sizing.py`, not composer inputs.  Roughness is a global constant
(0.5 mm, meta.json).  Per-pipe hydraulic defaults would artificially constrain
the optimization.

**ConstructionLayer dataclass** — NOT added.  No data source provides per-building
material-layer information at city scale.  Archetype-based GB 50736 tables are
the appropriate abstraction for planning stage.

**DemandNodeRecord** — already adequate (kept as-is):

```python
@dataclass(slots=True)
class DemandNodeRecord:
    node_id: int
    zone_id: int
    road_segment_id: int
    fraction_along: float
    total_heat_load_kw: float      # Archetype estimate, refined by forge 1R1C
    total_floor_area_m2: float
    centroid_lon: float
    centroid_lat: float
    building_ids: list[int]        # Per-building precision traceability
```

### 2. composer/connector.py (new module)

**Input**: building centroids (from building_factory output), road network (from osm_reader).

**Output**: demand_nodes GeoDataFrame + branch_pipes GeoDataFrame.

**Algorithm**:

```
Step 1: KDTree on road-segment midpoints → nearest segment per building centroid
        Complexity: O(R log R) build + O(N log R) query

Step 2: Per-building: compute perpendicular foot on nearest segment
        Compute fraction_along = distance from segment start / segment length
        Complexity: O(N)

Step 3: Sort by (road_segment_id, fraction_along)
        Merge adjacent buildings within threshold (default 0.05 of segment length)
        into same demand node.  Each node records its building_ids for traceability.
        Complexity: O(N log N)

Step 4: For each demand node, create branch pipe from zone header (-1)
        to node.  Length = node's road distance from zone centroid.
        Complexity: O(D) where D = number of demand nodes ≈ O(R)
```

**Output columns for demand_nodes**:

```python
_DEMAND_NODE_COLUMNS = [
    "node_id", "zone_id", "road_segment_id", "fraction_along",
    "total_heat_load_kw", "total_floor_area_m2",
    "centroid_lon", "centroid_lat",
]
```

Building IDs are stored in-memory for the pipe record but NOT written directly to
GPKG (they would be variable-length and bloat the file).  Instead, the NPZ file
carries `demand_node_id` per building to reconstruct the mapping.

**Validation** (new function in `composer/validation.py`):

```python
def validate_connector(
    demand_nodes: gpd.GeoDataFrame,
    branch_pipes: gpd.GeoDataFrame,
    zones: int,
) -> list[str]:
    """Run sanity checks on connector output.

    Checks:
    1. Every demand_node has a valid zone_id in [0, zones)
    2. Every branch_pipe has from_node_id and to_node_id that exist
    3. No duplicate node_id or pipe_id
    4. total_heat_load_kw <= 0 triggers ceil(0) warning
    5. fraction_along in [0, 1] for all nodes
    Returns list of warning strings (never raises).
    """
```

**Output columns for branch_pipes**:

```python
_BRANCH_PIPE_COLUMNS = [
    "pipe_id", "zone_id", "from_node_id", "to_node_id", "length_m",
]
```

### 3. composer/gpkg_writer.py

Changes:

- Add `demand_nodes` and `branch_pipes` layers (when connector output is present)
- Always strip numerical thermal columns from `buildings` layer (U_*, SHGC, ACH,
  floor_area, footprint_area, climate_zone) — they are in .npz now.  Keep only
  what frontend needs for 3D rendering and display:

```python
_BUILDING_COLUMNS_FRONTEND = [
    "building_id",          # Link back to .npz row
    "building_type_idx",    # int8 for per-type coloring
    "zone_id",
    "height_m",
    "height_var",
    "source",
    "gba_id",
]
# geometry (MultiPolygon) always included by _safe_select_columns
```

### 4. composer/matrix_writer.py (new module)

**Input**: all internal composer arrays (centroids, archetype assignments, areas, etc.)
+ connector output (demand_node_id, road_segment_id, fraction_along).

**Output**: `{city}.npz` + `{city}_columns.json`.

```python
def write_matrices(
    out_dir: str,
    city: str,
    centroids: np.ndarray,              # (N, 2) float32
    archetype_idx: np.ndarray,          # (N, 2) int8
    floor_area: np.ndarray,             # (N,) float32
    footprint_area: np.ndarray,         # (N,) float32
    is_heated: np.ndarray,              # (N,) bool
    zone_id: np.ndarray,                # (N,) int32
    demand_node_id: np.ndarray | None,  # (N,) int32
    road_segment_id: np.ndarray | None, # (N,) int32
    fraction_along: np.ndarray | None,  # (N,) float32
) -> tuple[Path, Path]:
    """Write .npz and _columns.json to {out_dir}/{city}/."""
```

**Design decisions**:

- Distances matrices are NOT pre-computed.  Forge builds Delaunay adjacency from
  centroids on demand (O(N log N)), which is cheaper than storing N×N sparse even
  at ~6N nonzeros.
- Column-name JSON is the minimal self-describing layer so forge can do
  `arr[:, cols["lon"]]` rather than magic index numbers.
- Data type is float32 for spatial/area (3-4 significant digits is enough) and
  int8/int32 for indices.  This keeps memory and file size low.

### 5. composer/meta_writer.py

Extend to include `system_params` block:

```python
class SystemParams(BaseModel):
    supply_temp_C: float = 95.0        # Traditional design temp (Ch.3)
    return_temp_C: float = 70.0        # Traditional design temp (Ch.3)
    roughness_mm: float = 0.5          # Outdoor pipe (§9.1, K = 0.5 mm)
    archetype_table: dict[str, dict]   # See schema below
    climate_zone_labels: dict[int, str]
```

The `archetype_table` duplicates `contracts/archetypes.py` in meta.json so that
forge can load it without a code import — pure data dependency.  Schema:

```python
# Key format: "{building_type}/{era}"  e.g. "residential/post-2015"
# Value: dict with numerical thermal params
archetype_table = {
    "residential/post-2015": {
        "U_wall": 0.45, "U_roof": 0.35, "SHGC": 0.5, "ACH": 0.5,
        "T_indoor": 20.0,
    },
    # ... all (type × era × climate_zone) combinations present
}
```

Supply/return temperature defaults (95/70 °C) follow traditional Chinese design
practice (Ch. 3, Table 3-1).  Low-temperature radiator emission (45/35 °C) is
an alternative used when `building_type` distribution is dominated by residential.
The caller can override via `compose_city(city, supply_temp_C=75, ...)`.

### 6. composer/pipeline.py

Add steps to call connector and matrix_writer in the compose flow:

```python
def compose_city(city: str, *, seed: int = None, out_dir: str = "data/composed") -> list[str]:
    # ... existing steps: osm_reader, building_factory, etc. ...

    # NEW: Connector
    demand_nodes_gdf, branch_pipes_gdf = connector.connect_buildings_to_roads(
        buildings_gdf, roads_gdf, rng,
    )
    warnings.extend(validation.validate_connector(demand_nodes_gdf, branch_pipes_gdf))

    # NEW: Matrix writer
    write_matrices(out_dir, city, centroids=...)

    # MODIFIED: GPKG writer — receives demand_nodes and branch_pipes
    write_spatial(out_dir, city, buildings_gdf, roads_gdf, landuse_gdf,
                  demand_nodes=demand_nodes_gdf,
                  branch_pipes=branch_pipes_gdf)

    # MODIFIED: Meta writer — includes system_params
    system = SystemParams(supply_temp_C=..., ...)
    write_meta(out_dir, city, weather, prices, demog, system, warnings)
    # ...
```

### 7. thermanexus/forge/scenario_builder.py

Replace `_load_buildings()` (reads GPKG, builds BuildingRecord list) with
`_load_matrices()` (reads .npz + _columns.json + _meta.json for archetypes).

```python
def _load_matrices(npz_path: str, meta_path: str) -> dict[str, np.ndarray]:
    """Load .npz into a dict of arrays, attach column names from JSON."""
```

The per-building heat load computation (1R1C) stays in forge — nothing changes
there.  It receives per-building parameters via archetype lookup.

The `DemandNodeRecord` and `branch_pipes` arrays feed into topology candidate
generation and OPTICS clustering (which stays in forge for the refactoring phase).

## Complexity Summary

| Step | Complexity | 10^4 buildings | 10^5 buildings | 10^6 buildings |
|------|:----------:|:--------------:|:--------------:|:--------------:|
| OSM PBF parse | O(N+R) stream | ~2 s | ~10 s | ~60 s |
| Building factory | O(N log N) | ~1 s | ~5 s | ~30 s |
| **Connector (new)** | **O(N log N)** | **~0.3 s** | **~2 s** | **~3 s** |
| **Matrix writer (new)** | **O(N)** I/O | **~0.05 s** | **~0.5 s** | **~3 s** |
| GPKG write | O(N) I/O | ~0.5 s | ~2 s | ~15 s |

Memory peak: ~400-700 MB for 1M buildings (geometry dominates).  The .npz file
itself is ~23 MB for 1M buildings.

## Key Design Decisions

1. **BranchPipeRecord stays minimal** — no hydraulic presets.  d, G_t, ΔP are LP
   optimization decisions (pipe_sizing.py).  Roughness K = 0.5 mm is a global
   constant in meta.json.

2. **Archetype index instead of per-row thermal params** — GB 50736 table lookup
   per type/era/zone + ±10% noise is the best available at city scale.  No data
   source provides per-building material layers.

3. **No distance matrix in .npz** — forge builds Delaunay from centroids at
   O(N log N).  N×N sparse (~6N nonzeros) is 24 MB for 10^6 buildings, but would
   be stale if centroids move; compute-on-demand is cheaper and fresher.

4. **Building→node mapping preserved** — DemandNodeRecord.building_ids keeps
   per-building identity through the condensation.  The .npz demand_node_id array
   provides a dense column for aggregation GROUP BY.

5. **connector topology is star** (zone header → demand node) not road-MST.
   Simpler, O(N) construction, sufficient for planning-stage pipe length
   estimation.  MST refinement happens in forge topology_candidate if needed.

6. **GPKG frontend-optimized** — building layer drops 15 numerical columns
   (now in .npz), keeping only geometry + height variables + building_id for
   mapping back to computation data.

7. **Archetype table duplicated in meta.json** — forge can load it without
   importing contracts/archetypes.py.  Pure data dependency, cleaner for
   matrix-consumption path.

## Per-Building Precision Path

```
composer (.npz + meta):
  centroids, archetype_idx, floor_area  (per building)     ← 1M rows

forge physics/building.py (1R1C):
  for b in range(N):
    params = load_archetype(meta.archetype_table, archetype_idx[b])
    heat_load[b, :] = 1R1C(params, weather)               ← per building

connector (DemandNodeRecord):
  node.building_ids = [b₁, b₂, ...]                        ← building → node map

forge data/pipeline:
  node_heat_load[k, :] = sum(heat_load[b, :] for b in node.building_ids)  ← aggregate

LP:
  Operates on node-level variables (N ~ 10^4)
  Traceable back to per-building results via building_ids

thermasim / MPC (post-LP verification):
  Per-building resolution restored via building_ids
```

This ensures that no information is lost through the condensation step — the
optimization operates on aggregated nodes for tractability, but the simulation
engine can always reconstruct per-building resolution.
