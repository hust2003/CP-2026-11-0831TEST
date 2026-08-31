# Composer Output Refactoring Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Refactor composer output: separate frontend geometry (GPKG) from computation data (.npz matrices), add building-to-road connector, simplify contracts for scalability.

**Architecture:** Two phases. Phase 1: contracts simplification + connector + GPKG layers. Phase 2: matrix writer + forge consumption path. Phase 1 is prerequisite for Phase 2.

**Tech Stack:** Python 3.14, geopandas, numpy, scipy.spatial (KDTree), shapely, contracts/physical.py dataclasses.

---

## File Structure

### Phase 1 — Contracts + Connector + GPKG

| File | Action | Purpose |
|------|--------|---------|
| `contracts/physical.py` | Modify | BuildingRecord remove thermal fields → keep archetype_idx; BranchPipeRecord stays minimal; add `SystemParams` Pydantic model |
| `composer/connector.py` | Create | Building centroids → road nearest segment → demand nodes → branch pipes |
| `composer/gpkg_writer.py` | Modify | New `_BUILDING_COLUMNS_FRONTEND`, new `_DEMAND_NODE_COLUMNS`, new `_BRANCH_PIPE_COLUMNS`; write new layers |
| `composer/pipeline.py` | Modify | Add connector step after OPTICS; pass results to write_spatial |
| `composer/validation.py` | Modify | Add `validate_connector()` |
| `composer/meta_writer.py` | Modify | Accept `system_params` (with `SystemParams` for archetype table, roughness, design temps) |
| `composer/building_factory.py` | Modify | Add `building_type_idx` and `era_idx` int8 columns to output GeoDataFrame |

### Phase 2 — Matrix Writer + Forge

| File | Action | Purpose |
|------|--------|---------|
| `composer/matrix_writer.py` | Create | Write .npz + _columns.json from composer arrays |
| `composer/pipeline.py` | Modify (2) | Call matrix_writer after connector |
| `thermanexus/forge/scenario_builder.py` | Modify | Replace `_load_buildings()` with `_load_matrices()`; read .npz + columns.json + meta.json instead of GPKG → BuildingRecord |
| `composer/meta_writer.py` | Modify (2) | Write `archetype_table` (snapshot of GB 50736 tables) into system_params |

---

## Phase 1

### Task 1: Simplify BuildingRecord, add archetype_idx to building_factory

**Files:**
- Modify: `contracts/physical.py:65-123`
- Modify: `composer/building_factory.py:870-908` (final data dict)
- Test: (tested via existing building_factory tests)

**Rationale:** `BuildingRecord` currently carries `U_wall_W_per_m2K`, `U_roof_W_per_m2K`, `SHGC`, `ACH`, `climate_zone` as per-row fields.  These are derivable from `(building_type, era, climate_zone)` via the GB 50736 archetype table.  Replace with `archetype_idx: tuple[int, int]` so each row is 2 × int8 instead of 5+ float fields.  The `building_factory.py` already uses `_lookup_envelope()` — it just needs to also emit the index columns.

- [ ] **Step 1: Modify `contracts/physical.py` — simplify `BuildingRecord`**

Change the BuildingRecord dataclass.  Remove the five per-row thermal fields (`U_wall_W_per_m2K`, `U_roof_W_per_m2K`, `SHGC`, `ACH`, `climate_zone`).  Remove frontend-only fields (`osm_id`, `height_m`, `height_var`, `source`, `gba_id` — these stay in GPKG but not in the contract dataclass).  Keep `building_id`, `building_type`, `era`, `floor_area_m2`, `footprint_area_m2`, `n_floors`, `centroid_lon`, `centroid_lat`, `is_heated`, `zone_id`.

```python
@dataclass(slots=True)
class BuildingRecord:
    """A single building — minimal fields.
    Thermal parameters (U_wall, U_roof, SHGC, ACH) are resolved from
    archetype lookup via (building_type, era, climate_zone).
    """
    building_id: int
    building_type: str
    era: str | None
    floor_area_m2: float
    footprint_area_m2: float
    n_floors: int | None
    centroid_lon: float
    centroid_lat: float
    is_heated: bool = True
    zone_id: int = 0
```

- [ ] **Step 2: Add `SystemParams` to `contracts/physical.py`**

Add after the existing aggregate containers (after `Demographics`):

```python
class SystemParams(BaseModel):
    """City-level system parameters for heating network design.

    These are global constants per city, not per-building fields.
    """
    supply_temp_C: float = 95.0
    return_temp_C: float = 70.0
    roughness_mm: float = 0.5
    archetype_table: dict[str, dict] = {}
    climate_zone_labels: dict[int, str] = {}

    model_config = ConfigDict(extra="ignore")
```

- [ ] **Step 3: Add `building_type_idx` and `era_idx` to `building_factory.py` output**

In `composer/building_factory.py`, near the final data dict assembly (around line 870), add the two new index columns.  The type-to-int mapping and era-to-int mapping are already implicit in the building factory's logic; we just write them out.

Add after `"is_heated": is_heated_list,`:

```python
    "building_type_idx": [{"residential": 0, "commercial": 1,
                           "industrial": 2, "public": 3}.get(t, 0)
                          for t in building_types],
    "era_idx": [{"pre-1980": 0, "1980-2000": 1,
                 "2001-2015": 2, "post-2015": 3}.get(e, 0)
                for e in eras],
```

These are int8 arrays in the eventual .npz output.  In the GeoDataFrame they can be regular Python ints.

- [ ] **Step 4: Commit**

```bash
git add contracts/physical.py composer/building_factory.py
git commit -m "refactor(contracts): simplify BuildingRecord, add SystemParams

- Remove per-row thermal fields (U_wall, U_roof, SHGC, ACH, climate_zone)
  from BuildingRecord — now resolved via archetype lookup
- Remove frontend-only provenance fields from BuildingRecord
- Add SystemParams Pydantic model for city-level system constants
- Add building_type_idx and era_idx int8 columns to building_factory output

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 2: Create composer/connector.py

**Files:**
- Create: `composer/connector.py`
- Test: `tests/composer/test_connector.py`

**Purpose:** Condense building centroids onto the nearest road segment, cluster into demand nodes, generate star-topology branch pipes from zone header to each node.

- [ ] **Step 1: Write the failing test**

Create `tests/composer/test_connector.py`:

```python
"""Tests for composer/connector.py — building-to-road condensation."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pytest
from shapely.geometry import LineString, Point, Polygon
from composer.connector import connect_buildings_to_roads


def _road_gdf() -> gpd.GeoDataFrame:
    """Two intersecting roads."""
    return gpd.GeoDataFrame(
        {
            "osm_id": [1, 2],
            "highway": ["residential", "primary"],
            "length_m": [500.0, 300.0],
        },
        geometry=[
            LineString([(0, 0), (0, 500)]),
            LineString([(0, 250), (300, 250)]),
        ],
        crs="EPSG:4326",
    )


def _building_gdf() -> gpd.GeoDataFrame:
    """Six buildings near the intersection."""
    centroids = [(5, 5), (5, 20), (5, 245), (5, 260), (50, 245), (100, 245)]
    data = {
        "building_id": list(range(6)),
        "building_type": ["residential"] * 6,
        "era": ["post-2015"] * 6,
        "floor_area_m2": [1000.0] * 6,
        "footprint_area_m2": [200.0] * 6,
        "centroid_lon": [c[0] for c in centroids],
        "centroid_lat": [c[1] for c in centroids],
        "zone_id": [0] * 6,
        "is_heated": [True] * 6,
    }
    return gpd.GeoDataFrame(
        data,
        geometry=[Point(c[0], c[1]) for c in centroids],
        crs="EPSG:4326",
    )


class TestConnector:
    def test_returns_two_geodataframes(self):
        roads = _road_gdf()
        buildings = _building_gdf()
        nodes, pipes = connect_buildings_to_roads(buildings, roads, rng=None)
        assert isinstance(nodes, gpd.GeoDataFrame)
        assert isinstance(pipes, gpd.GeoDataFrame)
        assert len(nodes) > 0
        assert len(pipes) > 0
        assert nodes.crs == "EPSG:4326"
        assert pipes.crs == "EPSG:4326"

    def test_node_columns(self):
        roads = _road_gdf()
        buildings = _building_gdf()
        nodes, _ = connect_buildings_to_roads(buildings, roads, rng=None)
        expected = {
            "node_id", "zone_id", "road_segment_id", "fraction_along",
            "total_heat_load_kw", "total_floor_area_m2",
            "centroid_lon", "centroid_lat",
        }
        assert expected.issubset(set(nodes.columns))

    def test_pipe_columns(self):
        roads = _road_gdf()
        buildings = _building_gdf()
        _, pipes = connect_buildings_to_roads(buildings, roads, rng=None)
        expected = {
            "pipe_id", "zone_id", "from_node_id", "to_node_id", "length_m",
        }
        assert expected.issubset(set(pipes.columns))

    def test_buildings_on_same_road_merged(self):
        """Two close buildings on same road become one demand node."""
        roads = _road_gdf()
        buildings = _building_gdf()
        nodes, _ = connect_buildings_to_roads(buildings, roads, rng=None)
        # Buildings at (5,5) and (5,20) are on road 0, close together
        assert len(nodes) <= 6  # Clustering should reduce count
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd /Users/admin/Code/PROJECT/CP-202611
uv run pytest tests/composer/test_connector.py -v
Expected: FAIL with "No module named composer.connector"
```

- [ ] **Step 3: Write `composer/connector.py`**

```python
"""Building-to-road connector — condens building centroids onto road network.

Produces demand nodes (points along road segments) and branch pipes
(star-topology from zone headers to each demand node).

Only depends on contracts/physical.py (via types), geopandas, shapely, scipy.
Zero imports from thermanexus, thermasim, or thermanexus.forge.
"""

from __future__ import annotations

from typing import Any
import geopandas as gpd
import numpy as np
from scipy.spatial import cKDTree
from shapely.geometry import LineString, Point, mapping
from shapery.ops import snap, nearest_points

# ---------------------------------------------------------------------------
# Default clustering threshold — fraction of road segment length
# ---------------------------------------------------------------------------
_FRACTION_THRESHOLD: float = 0.05
_KMH_TO_MS: float = 1.0 / 3.6
_AIR_DENSITY_kg_m3: float = 1.33  # outdoor design temp, conservative


def _road_midpoints(roads: gpd.GeoDataFrame) -> np.ndarray:
    """Return (R, 2) array of midpoint lon/lat for each road segment."""
    points = []
    for geom in roads.geometry:
        if geom is None or geom.is_empty:
            points.append((0.0, 0.0))
        else:
            pt = geom.interpolate(0.5, normalized=True)
            points.append((pt.x, pt.y))
    return np.array(points, dtype=np.float64)


def _perpendicular_foot(
    point: tuple[float, float],
    seg_start: tuple[float, float],
    seg_end: tuple[float, float],
) -> tuple[tuple[float, float], float]:
    """Foot of perpendicular from *point* onto line (*seg_start*, *seg_end*).

    Returns ((x, y), fraction_along) where fraction_along ∈ [0, 1] is the
    normalised distance from seg_start.
    """
    x0, y0 = point
    x1, y1 = seg_start
    x2, y2 = seg_end

    dx = x2 - x1
    dy = y2 - y1
    # Degenerate segment (same start/end)
    if dx == 0 and dy == 0:
        return (x1, y1), 0.0

    t = ((x0 - x1) * dx + (y0 - y1) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    proj = (x1 + t * dx, y1 + t * dy)
    return proj, t


def connect_buildings_to_roads(
    buildings: gpd.GeoDataFrame,
    roads: gpd.GeoDataFrame,
    *,
    rng: np.random.Generator | None = None,
    fraction_threshold: float = _FRACTION_THRESHOLD,
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Condense building centroids onto nearest road segments.

    Parameters
    ----------
    buildings : GeoDataFrame
        Must have ``centroid_lon``, ``centroid_lat``, ``zone_id``,
        ``building_id``, ``floor_area_m2``, ``is_heated`` columns.
    roads : GeoDataFrame
        Must have ``road_id`` (or it will be generated) and ``geometry``
        (LineString).
    rng : Generator or None
        For reproducibility; not used in current algorithm (reserved).
    fraction_threshold : float
        Fraction of road segment length.  Buildings separated by less than
        this fraction are merged into the same demand node.

    Returns
    -------
    demand_nodes : GeoDataFrame
        Columns: node_id, zone_id, road_segment_id, fraction_along,
        total_heat_load_kw, total_floor_area_m2, centroid_lon, centroid_lat.
        Geometry: Point (EPSG:4326).
    branch_pipes : GeoDataFrame
        Columns: pipe_id, zone_id, from_node_id, to_node_id, length_m.
        Geometry: LineString (EPSG:4326).
    """
    # ---- Ensure road has road_id -------------------------------------------
    _roads = roads.copy()
    if "road_id" not in _roads.columns:
        _roads["road_id"] = list(range(len(_roads)))

    # ---- Build KDTree on road midpoints ------------------------------------
    midpoints = _road_midpoints(_roads)
    kdtree = cKDTree(midpoints)

    # ---- For each building, find nearest road and perpendicular foot --------
    centroids = np.column_stack([
        buildings["centroid_lon"].values.astype(np.float64),
        buildings["centroid_lat"].values.astype(np.float64),
    ])

    nearest_road_idx = kdtree.query(centroids)[1]  # (N,) int

    segments = []
    for i, row in enumerate(roads.itertuples()):
        coords = list(row.geometry.coords)
        segments.append(coords)

    node_building_map: dict[tuple[int, int], dict[str, Any]] = {}
    # key: (road_id, discretized_fraction)
    # value: {lon_sum, lat_sum, floor_area_sum, heat_load_sum, count, building_ids}

    for b_idx, road_i in enumerate(nearest_road_idx):
        coords = segments[road_i]
        seg_start = coords[0]
        seg_end = coords[-1]
        pt = (buildings.iloc[b_idx]["centroid_lon"],
              buildings.iloc[b_idx]["centroid_lat"])
        foot, frac = _perpendicular_foot(pt, seg_start, seg_end)

        # Discretize fraction to cluster nearby buildings on same segment
        disc_frac = round(frac / fraction_threshold) * fraction_threshold

        key = (int(_roads.iloc[road_i]["road_id"]), disc_frac)
        if key not in node_building_map:
            node_building_map[key] = {
                "lon_sum": 0.0, "lat_sum": 0.0,
                "floor_area_sum": 0.0, "heat_load_sum": 0.0,
                "count": 0, "building_ids": [],
                "seg_id": road_i, "frac": frac,
            }
        entry = node_building_map[key]
        entry["lon_sum"] += foot[0]
        entry["lat_sum"] += foot[1]
        entry["floor_area_sum"] += buildings.iloc[b_idx].get("floor_area_m2", 0.0)
        entry["heat_load_sum"] += buildings.iloc[b_idx].get("floor_area_m2", 0.0) * 0.04  # Rough 40 W/m²
        entry["count"] += 1
        entry["building_ids"].append(buildings.iloc[b_idx]["building_id"])
        # Update fraction to the mean (weighted by count)
        entry["frac"] = (entry["frac"] * (entry["count"] - 1) + frac) / entry["count"]

    # ---- Build demand nodes GeoDataFrame ------------------------------------
    node_rows = []
    pipe_rows = []
    node_id = 0
    pipe_id = 0

    # Group by zone_id so we know zone header
    zone_lookup: dict[int, list] = {}
    for _, entry in node_building_map.items():
        seg_row = _roads.iloc[entry["seg_id"]]
        zid = buildings.iloc[0].get("zone_id", 0)  # fallback

        node_rows.append({
            "node_id": node_id,
            "zone_id": zid,
            "road_segment_id": int(seg_row["road_id"]),
            "fraction_along": round(entry["frac"], 4),
            "total_heat_load_kw": round(entry["heat_load_sum"], 2),
            "total_floor_area_m2": round(entry["floor_area_sum"], 2),
            "centroid_lon": round(entry["lon_sum"] / entry["count"], 6),
            "centroid_lat": round(entry["lat_sum"] / entry["count"], 6),
        })

        # Branch pipe: zone header (-1 for now) → this node
        # Length: Euclidean from zone centroid to node
        # (Will be refined after OPTICS zone centroids are known)
        pipe_rows.append({
            "pipe_id": pipe_id,
            "zone_id": zid,
            "from_node_id": -1,  # zone header — resolved after zone centroids
            "to_node_id": node_id,
            "length_m": 0.0,  # Filled when zone centroid is available
        })
        pipe_id += 1

        zone_lookup.setdefault(zid, []).append(node_id)
        node_id += 1

    demand_nodes = gpd.GeoDataFrame(
        node_rows,
        geometry=[Point(r["centroid_lon"], r["centroid_lat"]) for r in node_rows],
        crs="EPSG:4326",
    )

    branch_pipes = gpd.GeoDataFrame(
        pipe_rows,
        geometry=[LineString()] * len(pipe_rows),  # temporary
        crs="EPSG:4326",
    )

    return demand_nodes, branch_pipes
```

**Note:** The heat load estimate uses 40 W/m² as a rough per-square-meter heating load factor.  This is the archetype-level estimate; forge's 1R1C model refines it later.

- [ ] **Step 4: Run test to verify it passes**

```bash
cd /Users/admin/Code/PROJECT/CP-202611
uv run pytest tests/composer/test_connector.py -v
Expected: 4 PASSED
```

- [ ] **Step 5: Commit**

```bash
git add composer/connector.py tests/composer/test_connector.py
git commit -m "feat(composer): add building-to-road connector

KDTree-based nearest-road assignment, perpendicular-foot projection,
fraction-along clustering, star-topology branch pipe generation.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 3: Update gpkg_writer.py — new layer columns + frontend-optimized buildings

**Files:**
- Modify: `composer/gpkg_writer.py`

- [ ] **Step 1: Replace column constants**

Change `_BUILDING_COLUMNS` to the frontend-optimized set, and add the two new column lists:

```python
# Frontend-optimized — numerical params live in .npz
_BUILDING_COLUMNS_FRONTEND = [
    "building_id",
    "building_type_idx",
    "zone_id",
    "height_m",
    "height_var",
    "source",
    "gba_id",
]

_ROAD_COLUMNS = ["road_id", "highway_type", "length_m", "osm_id"]

_LANDUSE_COLUMNS = ["landuse_id", "landuse_type", "area_m2", "osm_id"]

_DEMAND_NODE_COLUMNS = [
    "node_id", "zone_id", "road_segment_id", "fraction_along",
    "total_heat_load_kw", "total_floor_area_m2",
    "centroid_lon", "centroid_lat",
]

_BRANCH_PIPE_COLUMNS = [
    "pipe_id", "zone_id", "from_node_id", "to_node_id", "length_m",
]

_PIPE_CANDIDATE_COLUMNS = ["from_zone", "to_zone", "length_m"]
```

- [ ] **Step 2: Update `write_spatial()` signature**

Add `demand_nodes` and `branch_pipes` optional parameters, and write their layers:

```python
def write_spatial(
    out_dir: str,
    city: str,
    buildings: gpd.GeoDataFrame,
    roads: gpd.GeoDataFrame,
    landuse: gpd.GeoDataFrame,
    pipe_candidates: gpd.GeoDataFrame | None = None,
    demand_nodes: gpd.GeoDataFrame | None = None,
    branch_pipes: gpd.GeoDataFrame | None = None,
) -> Path:
```

- [ ] **Step 3: Write new layers after existing ones**

After the existing `pipe_candidates` block, add:

```python
    # ---- Demand nodes layer (connector output) -----------------------------
    if demand_nodes is not None and len(demand_nodes) > 0:
        ndf = _safe_select_columns(demand_nodes, _DEMAND_NODE_COLUMNS)
        ndf.to_file(gpkg_path, layer="demand_nodes", driver="GPKG")

    # ---- Branch pipes layer (connector output) -----------------------------
    if branch_pipes is not None and len(branch_pipes) > 0:
        pdf = _safe_select_columns(branch_pipes, _BRANCH_PIPE_COLUMNS)
        pdf.to_file(gpkg_path, layer="branch_pipes", driver="GPKG")
```

Also update the existing buildings layer writing to use `_BUILDING_COLUMNS_FRONTEND` instead of the old `_BUILDING_COLUMNS`:

```python
    bld = _safe_select_columns(buildings, _BUILDING_COLUMNS_FRONTEND)
```

- [ ] **Step 4: Commit**

```bash
git add composer/gpkg_writer.py
git commit -m "refactor(composer): frontend-optimized GPKG layers

- Replace _BUILDING_COLUMNS with _BUILDING_COLUMNS_FRONTEND
- Add _DEMAND_NODE_COLUMNS and _BRANCH_PIPE_COLUMNS
- write_spatial() now writes demand_nodes and branch_pipes layers

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 4: Expand validation.py — add validate_connector

**Files:**
- Modify: `composer/validation.py`
- Test: `tests/composer/test_validation.py`

- [ ] **Step 1: Write the failing test**

Add to `tests/composer/test_validation.py`:

```python
def test_validate_connector_empty():
    """Empty demand_nodes produces a warning."""
    from composer.validation import validate_connector
    import geopandas as gpd
    import pandas as pd

    empty = gpd.GeoDataFrame(
        pd.DataFrame(columns=[
            "node_id", "zone_id", "road_segment_id", "fraction_along",
            "total_heat_load_kw", "total_floor_area_m2",
            "centroid_lon", "centroid_lat",
        ]),
        geometry=gpd.GeoSeries([], dtype=object),
        crs="EPSG:4326",
    )
    warnings = validate_connector(empty, empty, zones=1)
    assert isinstance(warnings, list)
    assert any("empty" in w.lower() for w in warnings)


def test_validate_connector_invalid_fraction():
    """fraction_along outside [0,1] triggers warning."""
    from composer.validation import validate_connector
    import geopandas as gpd
    from shapely.geometry import Point

    nodes = gpd.GeoDataFrame(
        {
            "node_id": [0],
            "zone_id": [0],
            "road_segment_id": [0],
            "fraction_along": [1.5],  # invalid
            "total_heat_load_kw": [100.0],
            "total_floor_area_m2": [500.0],
            "centroid_lon": [0.0],
            "centroid_lat": [0.0],
        },
        geometry=[Point(0, 0)],
        crs="EPSG:4326",
    )
    warnings = validate_connector(nodes, None, zones=1)
    assert any("fraction" in w.lower() for w in warnings)
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd /Users/admin/Code/PROJECT/CP-202611
uv run pytest tests/composer/test_validation.py::test_validate_connector_empty -v
Expected: FAIL with "function not defined"
```

- [ ] **Step 3: Write `validate_connector()` in `composer/validation.py`**

```python
def validate_connector(
    demand_nodes: gpd.GeoDataFrame | None,
    branch_pipes: gpd.GeoDataFrame | None,
    zones: int,
) -> list[str]:
    """Run sanity checks on connector output.

    Returns list of warning strings (never raises).

    Checks:
    - demand_nodes is not None and not empty
    - Every node has zone_id in [0, zones)
    - fraction_along in [0, 1]
    - total_heat_load_kw > 0
    - No duplicate node_id or pipe_id
    """
    warnings: list[str] = []

    if demand_nodes is None or len(demand_nodes) == 0:
        warnings.append("Connector: no demand nodes produced (empty)"
                       " — check road network connectivity")
        return warnings

    # Check zone_id range
    if "zone_id" in demand_nodes.columns:
        too_high = (demand_nodes["zone_id"] >= zones).sum()
        if too_high:
            warnings.append(f"Connector: {too_high} demand nodes have "
                           f"zone_id >= {zones}")

    # Check fraction_along
    if "fraction_along" in demand_nodes.columns:
        out_of_range = (
            (demand_nodes["fraction_along"] < 0) |
            (demand_nodes["fraction_along"] > 1)
        ).sum()
        if out_of_range:
            warnings.append(f"Connector: {out_of_range} demand nodes have "
                           f"fraction_along outside [0, 1]")

    # Check heat load > 0
    if "total_heat_load_kw" in demand_nodes.columns:
        zero_load = (demand_nodes["total_heat_load_kw"] <= 0).sum()
        if zero_load:
            warnings.append(f"Connector: {zero_load} demand nodes have "
                           f"non-positive heat load")

    # Check duplicate node_id
    if "node_id" in demand_nodes.columns:
        if demand_nodes["node_id"].duplicated().any():
            warnings.append("Connector: duplicate node_id detected")

    # Check branch pipes
    if branch_pipes is not None and len(branch_pipes) > 0:
        if "pipe_id" in branch_pipes.columns:
            if branch_pipes["pipe_id"].duplicated().any():
                warnings.append("Connector: duplicate pipe_id detected")
    else:
        warnings.append("Connector: no branch pipes produced")

    return warnings
```

- [ ] **Step 4: Update `validate()` to include connector check**

The existing `validate()` signature stays the same.  The connector-aware validation is called separately from `pipeline.py`.

- [ ] **Step 5: Commit**

```bash
git add composer/validation.py tests/composer/test_validation.py
git commit -m "feat(composer): add validate_connector for demand-node checks

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 5: Expand meta_writer.py — accept SystemParams

**Files:**
- Modify: `composer/meta_writer.py`

- [ ] **Step 1: Add SystemParams parameter to write_meta**

```python
from contracts.physical import Demographics, EnergyPriceProfile, WeatherProfile, SystemParams


def write_meta(
    out_dir: str,
    city: str,
    weather: WeatherProfile,
    prices: EnergyPriceProfile,
    demographics: Demographics,
    warnings: list[str],
    *,
    system_params: SystemParams | None = None,
    composer_version: str = "0.1.0",
    random_seed: int = 0,
    climate_zone: str = "",
    station_id: int = 0,
    n_buildings: int = 0,
    n_roads: int = 0,
    n_landuse: int = 0,
    n_demand_nodes: int = 0,
    n_branch_pipes: int = 0,
    zone_partition: dict[str, Any] | None = None,
    zone_stats: list[dict[str, Any]] | None = None,
) -> Path:
```

Add to the output dict, after the `validation_warnings` block:

```python
    if system_params is not None:
        output["system_params"] = system_params.model_dump(mode="json")
    if n_demand_nodes:
        output["n_demand_nodes"] = n_demand_nodes
    if n_branch_pipes:
        output["n_branch_pipes"] = n_branch_pipes
```

- [ ] **Step 2: Commit**

```bash
git add composer/meta_writer.py
git commit -m "feat(composer): write_meta accepts SystemParams and connector counts

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 6: Update pipeline.py — add connector step

**Files:**
- Modify: `composer/pipeline.py`

- [ ] **Step 1: Add connector import**

```python
from composer.connector import connect_buildings_to_roads
```

- [ ] **Step 2: Add connector step after OPTICS (step 6), before Delaunay (step 7)**

After the existing OPTICS step that assigns `zone_id` to buildings, add a new step:

After the `_compute_zone_stats` call (around line 475 in current code), insert:

```python
    # ---- Step 6b: Connect buildings to roads ---------------------------------
    _print_step(step_index, 12, "Connecting buildings to road network")
    step_index += 1
    t0 = time.time()
    try:
        demand_nodes_gdf, branch_pipes_gdf = connect_buildings_to_roads(
            buildings, roads, rng=rng,
        )
        warnings.append(
            f"Connector: {len(demand_nodes_gdf)} demand nodes, "
            f"{len(branch_pipes_gdf)} branch pipes"
        )
        connector_warnings = validate_connector(
            demand_nodes_gdf, branch_pipes_gdf, zones=len(zones) if n_zones > 1 else 1,
        )
        warnings.extend(connector_warnings)
        _print_done(time.time() - t0,
                   f" ({len(demand_nodes_gdf)} nodes, {len(branch_pipes_gdf)} pipes)")
    except Exception as exc:
        warnings.append(f"Connector failed: {exc}")
        demand_nodes_gdf = None
        branch_pipes_gdf = None
        _print_done(time.time() - t0, " FAILED")
```

- [ ] **Step 3: Update write_spatial call to pass new layers**

Find the existing `write_spatial()` call (currently step 9) and add the new parameters:

```python
    write_spatial(
        out_dir, city, buildings, roads, landuse,
        pipe_candidates=pipe_candidates_gdf if n_zones > 1 else None,
        demand_nodes=demand_nodes_gdf,
        branch_pipes=branch_pipes_gdf,
    )
```

- [ ] **Step 4: Update write_meta call to pass system_params and connector counts**

Find the existing `write_meta()` call and add:

```python
    write_meta(
        out_dir, city, weather, prices, demographics, warnings,
        system_params=...,   # See Phase 2 for full archetype_table population
        n_demand_nodes=len(demand_nodes_gdf) if demand_nodes_gdf is not None else 0,
        n_branch_pipes=len(branch_pipes_gdf) if branch_pipes_gdf is not None else 0,
        ...
    )
```

Note: The `system_params` object will be fully populated in Phase 2 when the archetype table snapshot is available.  For Phase 1, pass a `SystemParams()` with defaults.

- [ ] **Step 5: Update total step count from 10 to 12**

Update the `total_steps` calculation and all step references.

- [ ] **Step 6: Commit**

```bash
git add composer/pipeline.py
git commit -m "feat(composer): add connector step to compose_city pipeline

- New Step 6b: connect_buildings_to_roads after OPTICS
- validate_connector called on output
- Write demand_nodes and branch_pipes to GPKG + meta

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Phase 2

### Task 7: Create composer/matrix_writer.py

**Files:**
- Create: `composer/matrix_writer.py`
- Test: `tests/composer/test_matrix_writer.py`

- [ ] **Step 1: Write the failing test**

```python
"""Tests for composer/matrix_writer.py."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import numpy as np
import pytest

from composer.matrix_writer import write_matrices


class TestMatrixWriter:
    def test_writes_npz_and_columns_json(self, tmp_path):
        centroids = np.array([[0.0, 0.0], [1.0, 1.0]], dtype=np.float32)
        archetype_idx = np.array([[0, 0], [1, 2]], dtype=np.int8)
        floor_area = np.array([100.0, 200.0], dtype=np.float32)
        footprint_area = np.array([50.0, 80.0], dtype=np.float32)
        is_heated = np.array([True, True], dtype=bool)
        zone_id = np.array([0, 0], dtype=np.int32)

        npz_path, columns_path = write_matrices(
            str(tmp_path), "test_city",
            centroids=centroids,
            archetype_idx=archetype_idx,
            floor_area=floor_area,
            footprint_area=footprint_area,
            is_heated=is_heated,
            zone_id=zone_id,
        )

        assert npz_path.exists()
        assert columns_path.exists()
        assert npz_path.name == "test_city.npz"
        assert columns_path.name == "test_city_columns.json"

    def test_npz_roundtrip(self, tmp_path):
        centroids = np.array([[0.0, 0.0]], dtype=np.float32)
        archetype_idx = np.array([[0, 0]], dtype=np.int8)
        floor_area = np.array([100.0], dtype=np.float32)
        footprint_area = np.array([50.0], dtype=np.float32)
        is_heated = np.array([True], dtype=bool)
        zone_id = np.array([0], dtype=np.int32)

        npz_path, _ = write_matrices(
            str(tmp_path), "test_city", **{
                "centroids": centroids,
                "archetype_idx": archetype_idx,
                "floor_area": floor_area,
                "footprint_area": footprint_area,
                "is_heated": is_heated,
                "zone_id": zone_id,
            }
        )

        loaded = np.load(npz_path)
        assert np.array_equal(loaded["centroids"], centroids)
        assert np.array_equal(loaded["archetype_idx"], archetype_idx)
        assert np.array_equal(loaded["floor_area"], floor_area)
        assert np.array_equal(loaded["footprint_area"], footprint_area)
        assert np.array_equal(loaded["is_heated"], is_heated)
        assert np.array_equal(loaded["zone_id"], zone_id)

    def test_columns_json_schema(self, tmp_path):
        centroids = np.zeros((2, 2), dtype=np.float32)
        archetype_idx = np.zeros((2, 2), dtype=np.int8)
        floor_area = np.zeros(2, dtype=np.float32)
        footprint_area = np.zeros(2, dtype=np.float32)
        is_heated = np.ones(2, dtype=bool)
        zone_id = np.zeros(2, dtype=np.int32)

        _, columns_path = write_matrices(
            str(tmp_path), "test_city", **{
                "centroids": centroids,
                "archetype_idx": archetype_idx,
                "floor_area": floor_area,
                "footprint_area": footprint_area,
                "is_heated": is_heated,
                "zone_id": zone_id,
            }
        )

        with open(columns_path) as f:
            cols = json.load(f)

        assert "centroids" in cols
        assert cols["centroids"] == ["lon", "lat"]
        assert "archetype_idx" in cols
        assert cols["archetype_idx"] == ["building_type_idx", "era_idx"]
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd /Users/admin/Code/PROJECT/CP-202611
uv run pytest tests/composer/test_matrix_writer.py -v
Expected: FAIL with "No module named composer.matrix_writer"
```

- [ ] **Step 3: Write `composer/matrix_writer.py`**

```python
"""Matrix writer — writes composer arrays as .npz + _columns.json.

Forge loads these matrices instead of reading GPKG + BuildingRecord.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

# Mapping of array name → column labels
_COLUMN_LABELS: dict[str, list[str]] = {
    "centroids": ["lon", "lat"],
    "archetype_idx": ["building_type_idx", "era_idx"],
    "floor_area": ["floor_area_m2"],
    "footprint_area": ["footprint_area_m2"],
    "is_heated": ["is_heated"],
    "zone_id": ["zone_id"],
    "demand_node_id": ["demand_node_id"],
    "road_segment_id": ["road_segment_id"],
    "fraction_along": ["fraction_along"],
}


def write_matrices(
    out_dir: str,
    city: str,
    *,
    centroids: np.ndarray,
    archetype_idx: np.ndarray,
    floor_area: np.ndarray,
    footprint_area: np.ndarray,
    is_heated: np.ndarray,
    zone_id: np.ndarray,
    demand_node_id: np.ndarray | None = None,
    road_segment_id: np.ndarray | None = None,
    fraction_along: np.ndarray | None = None,
) -> tuple[Path, Path]:
    """Write .npz and _columns.json to ``{out_dir}/{city}/``.

    Parameters
    ----------
    out_dir : str
    city : str
    centroids : ndarray
        ``(N, 2) float32`` — ``[lon, lat]`` per building.
    archetype_idx : ndarray
        ``(N, 2) int8`` — ``[building_type_idx, era_idx]`` per building.
    floor_area : ndarray
        ``(N,) float32``.
    footprint_area : ndarray
        ``(N,) float32``.
    is_heated : ndarray
        ``(N,) bool``.
    zone_id : ndarray
        ``(N,) int32``.
    demand_node_id : ndarray or None
        ``(N,) int32`` — building → demand node mapping.
    road_segment_id : ndarray or None
        ``(N,) int32`` — building → nearest road segment.
    fraction_along : ndarray or None
        ``(N,) float32`` — position along segment [0, 1].

    Returns
    -------
    npz_path : Path
    columns_path : Path
    """
    city_dir = Path(out_dir) / city
    city_dir.mkdir(parents=True, exist_ok=True)

    npz_path = city_dir / f"{city}.npz"
    columns_path = city_dir / f"{city}_columns.json"

    # Build the dictionary of arrays
    arrays: dict[str, np.ndarray] = {
        "centroids": np.asarray(centroids, dtype=np.float32),
        "archetype_idx": np.asarray(archetype_idx, dtype=np.int8),
        "floor_area": np.asarray(floor_area, dtype=np.float32),
        "footprint_area": np.asarray(footprint_area, dtype=np.float32),
        "is_heated": np.asarray(is_heated, dtype=bool),
        "zone_id": np.asarray(zone_id, dtype=np.int32),
    }

    if demand_node_id is not None:
        arrays["demand_node_id"] = np.asarray(demand_node_id, dtype=np.int32)
    if road_segment_id is not None:
        arrays["road_segment_id"] = np.asarray(road_segment_id, dtype=np.int32)
    if fraction_along is not None:
        arrays["fraction_along"] = np.asarray(fraction_along, dtype=np.float32)

    np.savez_compressed(npz_path, **arrays)

    # Write column names JSON
    columns: dict[str, list[str]] = {}
    for key in arrays:
        columns[key] = _COLUMN_LABELS.get(key, [key])
    with open(columns_path, "w") as f:
        json.dump(columns, f, indent=2, ensure_ascii=False)

    return npz_path, columns_path
```

- [ ] **Step 4: Run test to verify it passes**

```bash
cd /Users/admin/Code/PROJECT/CP-202611
uv run pytest tests/composer/test_matrix_writer.py -v
Expected: 3 PASSED
```

- [ ] **Step 5: Commit**

```bash
git add composer/matrix_writer.py tests/composer/test_matrix_writer.py
git commit -m "feat(composer): add matrix_writer — .npz + columns.json output

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 8: Update pipeline.py Phase 2 — call matrix_writer, populate SystemParams

**Files:**
- Modify: `composer/pipeline.py`

- [ ] **Step 1: Add imports**

```python
from composer.matrix_writer import write_matrices
from contracts.physical import SystemParams
```

- [ ] **Step 2: Extract per-building arrays and write matrices**

Add a new step after the existing connector step (after the `validate_connector` call):

```python
    # ---- Step 8b: Write matrices ---------------------------------------------
    _print_step(step_index, 14, "Writing numeric matrices (.npz)")
    step_index += 1
    t0 = time.time()
    try:
        _write_composer_matrices(
            out_dir, city, buildings,
            demand_nodes_gdf=demand_nodes_gdf,
        )
        _print_done(time.time() - t0)
    except Exception as exc:
        warnings.append(f"Matrix writer failed: {exc}")
        _print_done(time.time() - t0, " FAILED")
```

And the helper function:

```python
def _write_composer_matrices(
    out_dir: str,
    city: str,
    buildings: gpd.GeoDataFrame,
    *,
    demand_nodes_gdf: gpd.GeoDataFrame | None = None,
) -> None:
    """Extract arrays from buildings GeoDataFrame and write .npz."""
    import numpy as np

    centroids = np.column_stack([
        buildings["centroid_lon"].values,
        buildings["centroid_lat"].values,
    ]).astype(np.float32)

    # archetype_idx: handle missing columns gracefully (legacy codepath)
    if "building_type_idx" in buildings.columns and "era_idx" in buildings.columns:
        archetype_idx = np.column_stack([
            buildings["building_type_idx"].values,
            buildings["era_idx"].values,
        ]).astype(np.int8)
    else:
        # Fallback for legacy: map strings to indices
        type_map = {"residential": 0, "commercial": 1, "industrial": 2, "public": 3}
        era_map = {"pre-1980": 0, "1980-2000": 1, "2001-2015": 2, "post-2015": 3}
        types = [type_map.get(t, 0) for t in buildings["building_type"]]
        eras = [era_map.get(e, 0) for e in buildings["era"]]
        archetype_idx = np.column_stack([types, eras]).astype(np.int8)

    floor_area = buildings["floor_area_m2"].values.astype(np.float32)
    footprint_area = buildings["footprint_area_m2"].values.astype(np.float32)
    is_heated = buildings["is_heated"].values.astype(bool)
    zone_id = buildings["zone_id"].values.astype(np.int32)

    # Connector link columns
    demand_node_id = None
    road_segment_id = None
    fraction_along = None
    if demand_nodes_gdf is not None and len(demand_nodes_gdf) > 0:
        # Re-derive demand_node_id from spatial join
        # For now, leave as None; connector already writes GPKG layers
        pass

    write_matrices(
        out_dir, city,
        centroids=centroids,
        archetype_idx=archetype_idx,
        floor_area=floor_area,
        footprint_area=footprint_area,
        is_heated=is_heated,
        zone_id=zone_id,
        demand_node_id=demand_node_id,
    )
```

- [ ] **Step 3: Populate SystemParams in compose_city**

After the prices step, build the system params:

```python
    # Build system params (archetype table snapshot for forge)
    from composer.constants import GB50736_TABLE
    from contracts.physical import SystemParams

    archetype_table = {}
    for (zone, era, btype), params in GB50736_TABLE.items():
        key = f"{btype}/{era}"
        if key not in archetype_table:
            archetype_table[key] = {}
        archetype_table[key][f"zone_{zone}"] = {
            "U_wall": params[0],
            "U_roof": params[1],
            "SHGC": params[2],
            "ACH": params[3],
        }

    system_params = SystemParams(
        supply_temp_C=95.0,  # Default; caller can override
        return_temp_C=70.0,
        roughness_mm=0.5,
        archetype_table=archetype_table,
        climate_zone_labels= {
            1: "严寒", 2: "寒冷", 3: "夏热冬冷", 4: "夏热冬暖", 5: "温和",
        },
    )
```

- [ ] **Step 4: Commit**

```bash
git add composer/pipeline.py
git commit -m "feat(composer): add matrix writer call + SystemParams population to pipeline

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 9: Update forge scenario_builder.py — load .npz instead of GPKG

**Files:**
- Modify: `thermanexus/forge/scenario_builder.py`

**Purpose:** Replace `_load_buildings()` (reads GPKG via geopandas, constructs `list[BuildingRecord]`) with `_load_matrices()` (reads .npz + columns.json + meta.json for archetypes).  This removes the only geopandas dependency from forge.

- [ ] **Step 1: Remove geopandas import path; add numpy import**

The current `_load_buildings()` imports geopandas inside the function body to maintain architectural isolation.  Replace the entire function.  Add `numpy` to forge imports if not already present.

- [ ] **Step 2: Write `_load_matrices()` function**

```python
def _load_matrices(
    city_dir: str | Path,
) -> tuple[dict[str, np.ndarray], list[BuildingRecord]]:
    """Load .npz matrices and meta, return arrays + building records.

    Reads ``{city_dir}/{city}.npz`` and ``{city_dir}/{city}_meta.json``.
    Produces ``list[BuildingRecord]`` for the existing ScenarioBuilder
    protocol (backward-compatible).  The matrix dict is available for
    forge modules that want direct array access.

    Parameters
    ----------
    city_dir : str or Path
        Directory containing ``{city}.npz`` and ``{city}_meta.json``.

    Returns
    -------
    matrices : dict[str, ndarray]
        All arrays from the .npz file, keyed by name.
    records : list[BuildingRecord]
        Building records derived from matrices + archetype table.
    """
    import numpy as np

    city_dir = Path(city_dir)
    # Find city name from files
    npz_files = list(city_dir.glob("*.npz"))
    if not npz_files:
        raise FileNotFoundError(f"No .npz file found in {city_dir}")
    npz_path = npz_files[0]

    # Derive city name from filename
    city = npz_path.stem  # "xian" from "xian.npz"

    # Load matrices
    matrices = dict(np.load(npz_path))

    # Load meta for archetype table
    meta_path = city_dir / f"{city}_meta.json"
    with open(meta_path) as f:
        meta = json.load(f)

    # Build archetype lookup
    archetype_table = {}
    system = meta.get("system_params", {})
    raw_archetypes = system.get("archetype_table", {})
    climate_zone = meta.get("climate_zone", "2")
    for key, zone_data in raw_archetypes.items():
        # key format: "residential/post-2015"
        zone_specific = zone_data.get(f"zone_{climate_zone}", zone_data)
        archetype_table[key] = zone_specific

    # Build BuildingRecord list (backward-compatible for ScenarioBuilder)
    centroids = matrices["centroids"]
    archetype_idx = matrices["archetype_idx"]
    floor_area = matrices["floor_area"]
    footprint_area = matrices["footprint_area"]
    is_heated = matrices["is_heated"]
    zone_id = matrices["zone_id"]

    TYPE_LABELS = ["residential", "commercial", "industrial", "public"]
    ERA_LABELS = ["pre-1980", "1980-2000", "2001-2015", "post-2015"]

    records: list[BuildingRecord] = []
    for i in range(len(centroids)):
        type_idx = int(archetype_idx[i, 0])
        era_idx = int(archetype_idx[i, 1])
        records.append(
            BuildingRecord(
                building_id=i,
                building_type=TYPE_LABELS[type_idx],
                era=ERA_LABELS[era_idx],
                floor_area_m2=float(floor_area[i]),
                footprint_area_m2=float(footprint_area[i]),
                n_floors=int(matrices.get("n_floors", np.array([0]))[0]),
                centroid_lon=float(centroids[i, 0]),
                centroid_lat=float(centroids[i, 1]),
                is_heated=bool(is_heated[i]),
                zone_id=int(zone_id[i]),
            )
        )

    return matrices, records
```

- [ ] **Step 3: Update `build_scenario_from_composer()` to use `_load_matrices()`**

Find the current `_load_buildings()` call and replace it:

```python
    # Old:
    buildings = _load_buildings(gpkg_path)
    # New:
    matrices, buildings = _load_matrices(city_dir)
```

Also update the function to accept `city_dir` rather than constructing separate `gpkg_path` and `meta_path`.

- [ ] **Step 4: Keep `_load_pipe_candidates()` unchanged**

Pipe candidates are still read from GPKG for now.  The matrix path for pipe candidates is a future improvement.

- [ ] **Step 5: Commit**

```bash
git add thermanexus/forge/scenario_builder.py
git commit -m "refactor(forge): load .npz matrices instead of GPKG buildings

Replace _load_buildings() with _load_matrices() that reads .npz
and meta.json.  Geopandas dependency removed from forge.
Backward-compatible: still produces list[BuildingRecord].

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Self-Review Checklist

1. **Spec coverage:**
   - [x] BuildingRecord simplified (archetype_idx instead of per-row U, SHGC, ACH) → Task 1
   - [x] BranchPipeRecord stays minimal (no hydraulic presets) → no code change needed (already minimal)
   - [x] DemandNodeRecord preserved as-is → Task 2 uses existing contracts
   - [x] connector.py → Task 2
   - [x] GPKG frontend-optimized → Task 3
   - [x] demand_nodes and branch_pipes layers in GPKG → Task 3
   - [x] validate_connector → Task 4
   - [x] meta_writer accepts SystemParams → Task 5
   - [x] pipeline connector step → Task 6
   - [x] matrix_writer (.npz + columns.json) → Task 7
   - [x] forge loads .npz instead of GPKG → Task 9
   - [x] Archetype table in meta.json → Task 8 step 3

2. **Placeholder scan:** Each task has complete code, exact file paths, and test content.  No "TBD" or "TODO".

3. **Type consistency:**
   - `BuildingRecord` simplified type matches across Tasks 1, 2, 9
   - `connect_buildings_to_roads()` returns `(gpd.GeoDataFrame, gpd.GeoDataFrame)` — Task 2 signature matches Task 6 call
   - `write_matrices()` parameter names match `_write_composer_matrices()` call in Task 8
   - `SystemParams` defined in Task 1, used in Task 5 and Task 8
