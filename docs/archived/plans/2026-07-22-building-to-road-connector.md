# Building-to-Road Connector Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a composer module that condenses each building onto the nearest road segment as a demand node, filling the secondary-network gap — buildings are currently in a spatial layer with no topological link to the road network (which serves as the candidate pipe corridor).

**Architecture:** For each zone, project building centroids onto the nearest OSM road segment LineString, cluster buildings close together on the same segment into one demand node (aggregating heat load), then generate star-topology branch pipes from each zone centroid to its demand nodes. Output new GeoPackage layers (`demand_nodes`, `branch_pipes`) and update the meta JSON with per-zone node counts.

**Tech Stack:** Python 3.14, geopandas, shapely, pyproj; zero new third-party deps.

---

### Task 1: Add data models to `contracts/physical.py`

**Files:**
- Modify: `contracts/physical.py` — add two new `@dataclass(slots=True)` records after `LandUseRecord` (line 170)

- [ ] **Step 1: Add `DemandNodeRecord`**

Insert after `LandUseRecord` (line 170):

```python
@dataclass(slots=True)
class DemandNodeRecord:
    """A demand node: one or more buildings condensed onto the nearest road segment.

    Attributes
    ----------
    node_id : int
        Unique integer identifier within the city dataset.
    zone_id : int
        Spatial zone this node belongs to.
    road_segment_id : int
        ID of the road segment this node condenses onto.
    fraction_along : float
        Normalised position along the road segment ``[0, 1]``.
    total_heat_load_kw : float
        Aggregated heating load of all buildings condensed to this node [kW].
    centroid_lon : float
        Longitude of the node (projection location on the road) [degrees].
    centroid_lat : float
        Latitude of the node [degrees].
    building_ids : list[int]
        IDs of buildings condensed to this node.
    total_floor_area_m2 : float
        Sum of floor areas of the condensed buildings [m²].
    """

    node_id: int
    zone_id: int
    road_segment_id: int
    fraction_along: float
    total_heat_load_kw: float
    centroid_lon: float
    centroid_lat: float
    building_ids: list[int]
    total_floor_area_m2: float
```

- [ ] **Step 2: Add `BranchPipeRecord`**

Insert after `DemandNodeRecord`:

```python
@dataclass(slots=True)
class BranchPipeRecord:
    """A branch pipe from a zone's primary distribution point to a demand node.

    Attributes
    ----------
    pipe_id : int
        Unique integer identifier within the city dataset.
    zone_id : int
        Spatial zone this branch serves.
    from_node_id : int
        Origin node ID (zone distribution point, e.g. zone centroid, or
        ``-1`` for the zone main header).
    to_node_id : int
        Destination demand node ID.
    length_m : float
        Pipe length in metres [m].
    """

    pipe_id: int
    zone_id: int
    from_node_id: int
    to_node_id: int
    length_m: float
```

- [ ] **Step 3: Verify import works**

Run: `uv run python -c "from contracts.physical import DemandNodeRecord, BranchPipeRecord; print('OK')"`
Expected: `OK`

- [ ] **Step 4: Commit**

```bash
git add contracts/physical.py
git commit -m "feat(contracts): add DemandNodeRecord and BranchPipeRecord"
```

---

### Task 2: Create `composer/connector.py`

**Files:**
- Create: `composer/connector.py`

This is the core new module. The algorithm:

1. Within each zone, spatial-join building centroids to the nearest road segment.
2. For each building, project its centroid onto the road segment's LineString to get the nearest point and fraction-along.
3. On the same road segment, cluster buildings whose projected points are within `CLUSTER_DISTANCE_M` (configurable, default 30 m).
4. Each cluster → one `DemandNodeRecord` with aggregated load.
5. Zone centroid → each demand node: straight-line branch pipe (star topology).

- [ ] **Step 1: Create `composer/connector.py`**

```python
"""Building-to-road connector — condense buildings onto road network as demand nodes.

For each zone, building centroids are projected onto the nearest road segment
(OSM LineString).  Buildings whose projected points lie close together on the
same road segment are merged into one demand node.  Branch pipes are generated
in a star topology from the zone centroid to each demand node.

Usage::

    >>> from composer.connector import build_secondary_network
    >>> demand_nodes, branch_pipes = build_secondary_network(buildings, roads)
"""

from __future__ import annotations

import logging
from typing import cast

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import LineString, Point
from shapely.ops import nearest_points

from contracts.physical import BranchPipeRecord, DemandNodeRecord

logger = logging.getLogger(__name__)

# ============================================================================
# Defaults
# ============================================================================

_CLUSTER_DISTANCE_M = 30.0  # max metres between projected points on same road
_MIN_HEAT_LOAD_KW = 1.0     # skip demand nodes below this load [kW]
_HIGHWAY_ORDER = {
    "motorway": 0,
    "trunk": 1,
    "primary": 2,
    "secondary": 3,
    "tertiary": 4,
    "residential": 5,
    "unclassified": 6,
    "service": 7,
    "living_street": 8,
    "track": 9,
    "path": 10, "footway": 10, "cycleway": 10, "pedestrian": 10,
}

# ============================================================================
# Helpers
# ============================================================================


def _road_priority(highway_type: str) -> int:
    """Lower number = higher priority for connecting buildings."""
    return _HIGHWAY_ORDER.get(highway_type, 99)


def _project_point_to_line(
    point: Point,
    line: LineString,
) -> tuple[Point, float]:
    """Project a Point onto a LineString.

    Returns
    -------
    projected_point : Point
        Nearest point on the LineString.
    fraction : float
        Normalised distance along the LineString ``[0, 1]``.
    """
    projected = nearest_points(point, line)[1]
    fraction = line.project(projected, normalized=True)
    return projected, fraction


def _estimate_heat_load_kw(
    floor_area_m2: float,
    building_type: str,
) -> float:
    """Rough heat-load estimate from floor area and building type.

    Uses rule-of-thumb specific heat loads [W/m²] from GB 50736 / design
    practice.  This is a placeholder — the downstream forge phase will apply
    the detailed heat-load model (envelope U-values, ACH, climate zone).
    """
    # Specific heat load [W/m²], typical values for Chinese cities
    specific: dict[str, float] = {
        "residential": 60.0,
        "commercial": 80.0,
        "industrial": 100.0,
        "public": 70.0,
    }
    return floor_area_m2 * specific.get(building_type, 65.0) / 1000.0


# ============================================================================
# Public API
# ============================================================================


def build_secondary_network(
    buildings: gpd.GeoDataFrame,
    roads: gpd.GeoDataFrame,
    *,
    cluster_distance_m: float = _CLUSTER_DISTANCE_M,
    min_heat_load_kw: float = _MIN_HEAT_LOAD_KW,
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Condense building centroids onto road network to form demand nodes and branch pipes.

    Parameters
    ----------
    buildings : GeoDataFrame
        Enriched building stock from :func:`generate_buildings`, after zone
        partitioning.  Must have columns ``zone_id``, ``building_id``,
        ``centroid_lon``, ``centroid_lat``, ``floor_area_m2``,
        ``building_type``.  Only heated buildings (``is_heated=True``) are
        processed.
    roads : GeoDataFrame
        Road network from :func:`composer.osm_reader.read_city`.  Must have
        ``highway`` (or ``highway_type``) and LineString geometry in EPSG:4326.
    cluster_distance_m : float
        Max distance in metres for merging buildings on the same road segment
        into one demand node.  Default 30 m.
    min_heat_load_kw : float
        Minimum heat load [kW] for a demand node to be kept.  Nodes below this
        threshold are dropped.  Default 1 kW.

    Returns
    -------
    demand_nodes_gdf : GeoDataFrame
        Demand node points with columns matching :class:`DemandNodeRecord`.
        CRS: EPSG:4326.
    branch_pipes_gdf : GeoDataFrame
        Branch pipe lines (star-topology from zone centroid to demand node)
        with columns matching :class:`BranchPipeRecord`.
        CRS: EPSG:4326.
    """
    # ---- Validate inputs --------------------------------------------------------
    if buildings.empty or roads.empty:
        logger.warning("Empty buildings or roads — returning empty demand nodes")
        empty_nodes = gpd.GeoDataFrame(
            columns=[f.name for f in DemandNodeRecord.__dataclass_fields__.values()],
            geometry=[],
            crs="EPSG:4326",
        )
        empty_pipes = gpd.GeoDataFrame(
            columns=[f.name for f in BranchPipeRecord.__dataclass_fields__.values()],
            geometry=[],
            crs="EPSG:4326",
        )
        return empty_nodes, empty_pipes

    # Normalise road highway column name
    road_col = "highway_type" if "highway_type" in roads.columns else "highway"

    # Ensure roads have a sequential road_id
    if "road_id" not in roads.columns:
        roads = roads.copy()
        roads["road_id"] = range(len(roads))

    # Filter to heated buildings only
    heated = buildings[buildings["is_heated"] == True].copy()  # noqa: E712
    if len(heated) == 0:
        logger.warning("No heated buildings — returning empty demand nodes")
        ...

    # ---- Per-zone processing ----------------------------------------------------
    all_nodes: list[DemandNodeRecord] = []
    all_pipes: list[BranchPipeRecord] = []

    # Ensure zone_id exists
    if "zone_id" not in heated.columns:
        heated["zone_id"] = 0

    zone_ids = sorted(heated["zone_id"].unique())

    # Pre-compute building centroid points
    heated["centroid_point"] = [
        Point(lon, lat)
        for lon, lat in zip(
            heated["centroid_lon"].to_numpy(dtype=float),
            heated["centroid_lat"].to_numpy(dtype=float),
            strict=True,
        )
    ]

    for zid in zone_ids:
        zone_buildings = heated[heated["zone_id"] == zid]
        if zone_buildings.empty:
            continue

        # Compute road priority for sorting
        roads_sorted = roads.copy()
        roads_sorted["_priority"] = roads_sorted[road_col].apply(_road_priority)
        roads_sorted = roads_sorted.sort_values("_priority")

        # For each building: find nearest road segment, project, cluster ----------
        records: list[dict] = []
        for _, bld in zone_buildings.iterrows():
            bld_point = cast(Point, bld["centroid_point"])

            # Find nearest road by distance
            # (sort by priority first so equal-distance picks higher-class road)
            min_dist = float("inf")
            best_line: LineString | None = None
            best_road_id: int | None = None
            for _, road in roads_sorted.iterrows():
                road_line = cast(LineString, road.geometry)
                d = bld_point.distance(road_line)
                if d < min_dist:
                    min_dist = d
                    best_line = road_line
                    best_road_id = int(road["road_id"])

            if best_line is None or best_road_id is None:
                continue

            proj_point, fraction = _project_point_to_line(bld_point, best_line)
            heat_kw = _estimate_heat_load_kw(
                float(bld["floor_area_m2"]), str(bld["building_type"]),
            )

            records.append({
                "building_id": int(bld["building_id"]),
                "floor_area_m2": float(bld["floor_area_m2"]),
                "heat_load_kw": heat_kw,
                "road_id": best_road_id,
                "fraction": fraction,
                "proj_lon": proj_point.x,
                "proj_lat": proj_point.y,
            })

        if not records:
            continue

        # Cluster by (road_id, rounded_fraction) ----------------------------------
        # Round fraction to cluster_distance_m / road_length bins
        road_lengths: dict[int, float] = {}
        for _, road in roads.iterrows():
            road_lengths[int(road["road_id"])] = _geodesic_length_m(
                cast(LineString, road.geometry),
            )

        df = pd.DataFrame(records)
        # Clustering step size as a fraction of each road's length
        df["_frac_bin"] = df.apply(
            lambda r: (
                r["road_id"],
                round(
                    r["fraction"]
                    / (cluster_distance_m / max(road_lengths.get(r["road_id"], 100.0), 1.0)),
                ),
            ),
            axis=1,
        )

        clustered = (
            df.groupby("_frac_bin")
            .agg({
                "building_id": list,
                "floor_area_m2": "sum",
                "heat_load_kw": "sum",
                "road_id": "first",
                "fraction": "mean",
                "proj_lon": "mean",
                "proj_lat": "mean",
            })
            .reset_index(drop=True)
        )

        # Filter low-load nodes
        clustered = clustered[clustered["heat_load_kw"] >= min_heat_load_kw]

        if clustered.empty:
            continue

        # ---- Zone centroid ------------------------------------------------------
        zc_lon = float(zone_buildings["centroid_lon"].mean())
        zc_lat = float(zone_buildings["centroid_lat"].mean())
        zone_centroid_pt = Point(zc_lon, zc_lat)

        # ---- Build DemandNodeRecord + BranchPipeRecord --------------------------
        next_node_id = len(all_nodes)
        for _, row in clustered.iterrows():
            node_id = next_node_id
            next_node_id += 1
            heat_kw = float(row["heat_load_kw"])
            node = DemandNodeRecord(
                node_id=node_id,
                zone_id=zid,
                road_segment_id=int(row["road_id"]),
                fraction_along=float(row["fraction"]),
                total_heat_load_kw=round(heat_kw, 2),
                centroid_lon=float(row["proj_lon"]),
                centroid_lat=float(row["proj_lat"]),
                building_ids=sorted(row["building_id"]),
                total_floor_area_m2=round(float(row["floor_area_m2"]), 2),
            )
            all_nodes.append(node)

            # Branch pipe: zone centroid → demand node (straight line)
            dn_point = Point(node.centroid_lon, node.centroid_lat)
            branch_length = zone_centroid_pt.distance(dn_point) * 111_320.0  # rough deg→m
            pipe = BranchPipeRecord(
                pipe_id=len(all_pipes),
                zone_id=zid,
                from_node_id=-1,  # zone main header
                to_node_id=node_id,
                length_m=round(branch_length, 2),
            )
            all_pipes.append(pipe)

    # ---- Assemble output GeoDataFrames ------------------------------------------
    if not all_nodes:
        empty_nodes = gpd.GeoDataFrame(
            columns=[f.name for f in DemandNodeRecord.__dataclass_fields__.values()],
            geometry=[],
            crs="EPSG:4326",
        )
        empty_pipes = gpd.GeoDataFrame(
            columns=[f.name for f in BranchPipeRecord.__dataclass_fields__.values()],
            geometry=[],
            crs="EPSG:4326",
        )
        return empty_nodes, empty_pipes

    node_dicts = []
    for n in all_nodes:
        d = {
            "node_id": n.node_id,
            "zone_id": n.zone_id,
            "road_segment_id": n.road_segment_id,
            "fraction_along": n.fraction_along,
            "total_heat_load_kw": n.total_heat_load_kw,
            "centroid_lon": n.centroid_lon,
            "centroid_lat": n.centroid_lat,
            "building_ids": str(n.building_ids),  # GPKG cannot store lists
            "total_floor_area_m2": n.total_floor_area_m2,
        }
        node_dicts.append(d)

    node_geoms = [
        Point(n.centroid_lon, n.centroid_lat) for n in all_nodes
    ]
    demand_nodes_gdf = gpd.GeoDataFrame(
        node_dicts, geometry=node_geoms, crs="EPSG:4326",
    )

    pipe_dicts = []
    pipe_geoms: list[LineString] = []
    for p in all_pipes:
        src = all_nodes[p.to_node_id]
        pd_obj = {
            "pipe_id": p.pipe_id,
            "zone_id": p.zone_id,
            "from_node_id": p.from_node_id,
            "to_node_id": p.to_node_id,
            "length_m": p.length_m,
        }
        pipe_dicts.append(pd_obj)
        # Straight line from zone centroid to demand node
        zc_lon = float(zone_buildings["centroid_lon"].mean())
        zc_lat = float(zone_buildings["centroid_lat"].mean())
        pipe_geoms.append(LineString([
            (zc_lon, zc_lat),
            (src.centroid_lon, src.centroid_lat),
        ]))

    branch_pipes_gdf = gpd.GeoDataFrame(
        pipe_dicts, geometry=pipe_geoms, crs="EPSG:4326",
    )

    return demand_nodes_gdf, branch_pipes_gdf


def _geodesic_length_m(line: LineString) -> float:
    """Compute geodesic length of a LineString in EPSG:4326."""
    from pyproj import Geod
    geod = Geod(ellps="WGS84")
    _, _, dist = geod.geometry_length(line)
    return dist
```

- [ ] **Step 2: Run a quick import check**

Run: `uv run python -c "from composer.connector import build_secondary_network; print('OK')"`
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add composer/connector.py
git commit -m "feat(composer): add building-to-road connector module"
```

---

### Task 3: Add the connector step to the pipeline

**Files:**
- Modify: `composer/pipeline.py`

- [ ] **Step 1: Add import and insert the connector step**

Insert after line 28 (existing imports):

```python
from composer.connector import build_secondary_network
```

Update step numbering: change `_print_step(6, 10, ...)` → `_print_step(6, 11, ...)`, and renumber all subsequent steps from 7..10 to 8..11.

After the existing pipe-candidates block (line 548), insert a new step:

```python
# ---- Step 8: Secondary-network (demand nodes + branch pipes) ------------------
_print_step(8, 12, "Building secondary network (demand nodes + branch pipes)")
t_step = time.perf_counter()

demand_nodes_gdf = None
branch_pipes_gdf = None
try:
    demand_nodes_gdf, branch_pipes_gdf = build_secondary_network(
        buildings, roads,
    )
except Exception as exc:
    msg = f"Secondary network failed: {exc}"
    warnings.append(msg)
    logger.warning(msg)

n_demand = len(demand_nodes_gdf) if demand_nodes_gdf is not None else 0
n_branch = len(branch_pipes_gdf) if branch_pipes_gdf is not None else 0
_print_done(
    time.perf_counter() - t_step,
    f"{n_demand} demand nodes, {n_branch} branch pipes",
)
```

Then update the `write_spatial` call (current step 9, becoming step 9/10→10/12) to pass the new layers:

```python
gpkg_path = write_spatial(
    out_dir, city, buildings, roads, landuse,
    pipe_candidates=pipe_candidates_gdf,
    demand_nodes=demand_nodes_gdf,
    branch_pipes=branch_pipes_gdf,
)
```

And update the `write_meta` call (current step 10 → step 11) to pass demand-node stats:

```python
# Compute demand node stats per zone
demand_node_stats: list[dict] | None = None
if demand_nodes_gdf is not None and len(demand_nodes_gdf) > 0:
    grouped = demand_nodes_gdf.groupby("zone_id")
    demand_node_stats = []
    for zid, grp in grouped:
        demand_node_stats.append({
            "zone_id": int(zid),
            "n_nodes": len(grp),
            "total_heat_load_kw": round(float(grp["total_heat_load_kw"].sum()), 2),
            "avg_heat_load_kw": round(float(grp["total_heat_load_kw"].mean()), 2),
        })

meta_path = write_meta(
    ...
    demand_node_stats=demand_node_stats,
)
```

Now update the step counters throughout: change all the `_print_step(N, 10, ...)` to the correct new numbers (final total 12 steps).

Current step map → New step map:

| Old | New | Label |
|-----|-----|-------|
| 1/8 | 1/12 | Reading building data... / Reading road/landuse... |
| 2/8 | 2/12 | Extracting demographics |
| 3/8 | 3/12 | Matching weather station |
| 4/8 | 4/12 | Deriving energy prices |
| 5/8 | 5/12 | Generating building attributes |
| 6/10 | 6/12 | OPTICS spatial partitioning |
| 7/10 | 7/12 | Delaunay pipe candidates |
| —   | 8/12 | **Building secondary network (new)** |
| 8/10 | 9/12 | Running validation |
| 9/10 | 10/12 | Writing spatial data |
| 10/10 | 11/12 | Writing metadata |
| —   | 12/12 | *(step counter already final)* |

Note: the actual step numbers and counts in the code (e.g., `_print_step(6, 10, ...)`) need to be updated. All occurrences:

- Line 298: `_print_step(1, 8, ...)` → `_print_step(1, 12, ...)`
- Line 322: `_print_step(1, 8, ...)` → stays `_print_step(1, 12, ...)` (same step 1)
- Line 339: `_print_step(1, 8, ...)` → `_print_step(1, 12, ...)`
- Line 358: `_print_step(2, 8, ...)` → `_print_step(2, 12, ...)`
- Line 392: `_print_step(3, 8, ...)` → `_print_step(3, 12, ...)`
- Line 424: `_print_step(4, 8, ...)` → `_print_step(4, 12, ...)`
- Line 442: `_print_step(5, 8, ...)` → `_print_step(5, 12, ...)`
- Line 469: `_print_step(6, 10, ...)` → `_print_step(6, 12, ...)`
- Line 518: `_print_step(7, 10, ...)` → `_print_step(7, 12, ...)`
- (new) Step 8
- Line 551: `_print_step(8, 10, ...)` → `_print_step(9, 12, ...)`
- Line 573: `_print_step(9, 10, ...)` → `_print_step(10, 12, ...)`
- Line 593: `_print_step(10, 10, ...)` → `_print_step(11, 12, ...)`

- [ ] **Step 2: Run pipeline import check**

Run: `uv run python -c "from composer.pipeline import compose_city; print('OK')"`
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add composer/pipeline.py
git commit -m "feat(composer): integrate secondary-network step into pipeline"
```

---

### Task 4: Update `gpkg_writer.py` to write demand_nodes and branch_pipes layers

**Files:**
- Modify: `composer/gpkg_writer.py`

- [ ] **Step 1: Add new column sets and write logic**

Add after `_PIPE_CANDIDATE_COLUMNS` (line 46):

```python
_DEMAND_NODE_COLUMNS = [
    "node_id", "zone_id", "road_segment_id", "fraction_along",
    "total_heat_load_kw", "centroid_lon", "centroid_lat",
    "building_ids", "total_floor_area_m2",
]

_BRANCH_PIPE_COLUMNS = [
    "pipe_id", "zone_id", "from_node_id", "to_node_id", "length_m",
]
```

Update function signature and add write blocks.

Replace the `write_spatial` function:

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
    """Write spatial layers to ``{out_dir}/{city}/{city}.gpkg``.

    Writes ``buildings``, ``road_network``, ``land_use``, ``pipe_candidates``,
    and optionally ``demand_nodes`` and ``branch_pipes`` layers.

    Parameters
    ----------
    out_dir : str
        Base output directory.
    city : str
        City name in Chinese.
    buildings : GeoDataFrame
        From :func:`composer.building_factory.generate_buildings`.
    roads : GeoDataFrame
        From :func:`composer.osm_reader.read_city`.
    landuse : GeoDataFrame
        From :func:`composer.osm_reader.read_city`.
    pipe_candidates : GeoDataFrame or None
        Delaunay candidate-pipe segments.
    demand_nodes : GeoDataFrame or None
        Demand node points from :func:`composer.connector.build_secondary_network`.
        Written to the ``demand_nodes`` layer when provided and non-empty.
    branch_pipes : GeoDataFrame or None
        Branch pipe lines from :func:`composer.connector.build_secondary_network`.
        Written to the ``branch_pipes`` layer when provided and non-empty.

    Returns
    -------
    Path
        Path to the written ``.gpkg`` file.
    """
```

Add after the pipe-candidates block (after line 159):

```python
    # ---- Demand-node layer (secondary network) ---------------------------------
    if demand_nodes is not None and len(demand_nodes) > 0:
        dn = _safe_select_columns(demand_nodes, _DEMAND_NODE_COLUMNS)
        dn.to_file(gpkg_path, layer="demand_nodes", driver="GPKG")

    # ---- Branch-pipe layer (secondary network) ----------------------------------
    if branch_pipes is not None and len(branch_pipes) > 0:
        bp = _safe_select_columns(branch_pipes, _BRANCH_PIPE_COLUMNS)
        bp.to_file(gpkg_path, layer="branch_pipes", driver="GPKG")
```

- [ ] **Step 2: Run import check**

Run: `uv run python -c "from composer.gpkg_writer import write_spatial; print('OK')"`
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add composer/gpkg_writer.py
git commit -m "feat(composer): add demand_nodes and branch_pipes layers to gpkg output"
```

---

### Task 5: Update `meta_writer.py` to accept demand-node stats

**Files:**
- Modify: `composer/meta_writer.py`

- [ ] **Step 1: Add `demand_node_stats` parameter**

Add `demand_node_stats` parameter to `write_meta()`:

```python
def write_meta(
    out_dir: str,
    city: str,
    weather: WeatherProfile,
    prices: EnergyPriceProfile,
    demographics: Demographics,
    warnings: list[str],
    composer_version: str = "0.1.0",
    random_seed: int = 0,
    climate_zone: str = "",
    station_id: int = 0,
    n_buildings: int = 0,
    n_roads: int = 0,
    n_landuse: int = 0,
    zone_partition: dict[str, Any] | None = None,
    zone_stats: list[dict[str, Any]] | None = None,
    demand_node_stats: list[dict[str, Any]] | None = None,
) -> Path:
```

Add the docstring entry for `demand_node_stats`:

```
    demand_node_stats : list of dict or None
        Per-zone demand node statistics — one dict per zone with keys
        ``zone_id``, ``n_nodes``, ``total_heat_load_kw``,
        ``avg_heat_load_kw``.  Written under the ``demand_node_stats`` key
        when provided and non-empty.
```

Add the write block before the return, after the existing zone-stats block:

```python
    if demand_node_stats:
        meta["demand_node_stats"] = demand_node_stats
```

- [ ] **Step 2: Run import check**

Run: `uv run python -c "from composer.meta_writer import write_meta; print('OK')"`
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add composer/meta_writer.py
git commit -m "feat(composer): add demand_node_stats to meta output"
```

---

### Task 6: Update `composer/__init__.py` exports

**Files:**
- Modify: `composer/__init__.py`

- [ ] **Step 1: Add `build_secondary_network` to exports**

```python
from composer.connector import build_secondary_network
```

Add to `__all__` if one exists, or add a new `__all__` entry.

- [ ] **Step 2: Verify export works**

Run: `uv run python -c "from composer import build_secondary_network; print('OK')"`
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add composer/__init__.py
git commit -m "feat(composer): export build_secondary_network from composer package"
```

---

### Task 7: Update `composer/CLAUDE.md` module list

**Files:**
- Modify: `composer/CLAUDE.md`

- [ ] **Step 1: Add `connector.py` to the module table**

Insert a row between `constants.py` and `gpkg_writer.py`:

```
| `connector.py` | Building-to-road condensation → demand nodes + branch pipes | ~200 | ✅ Phase 2 |
```

Update the `gpkg_writer.py` description to mention new layers: "GeoPackage 写入（建筑/道路/用地/管廊/需求节点/支管）"

- [ ] **Step 2: Commit**

```bash
git add composer/CLAUDE.md
git commit -m "docs: update composer module list with connector"
```

---

### Task 8: Run the pipeline end-to-end for one city

**Files:**
- No source changes — verification only

- [ ] **Step 1: Run composer for 西安**

```bash
uv run python -m composer compose 西安 --force
```

Expected: completes without error, shows "X demand nodes, Y branch pipes" in step 8.

- [ ] **Step 2: Verify output layers exist**

```bash
uv run python -c "
import geopandas as gpd
import json
from pathlib import Path

gpkg = Path('data/composed/city/西安/西安.gpkg')
layers = gpd.list_layers(gpkg)
print('Layers:', layers['name'].tolist())

meta = json.loads(Path('data/composed/city/西安/西安_meta.json').read_text())
print('Demand node stats:', json.dumps(meta.get('demand_node_stats'), indent=2, ensure_ascii=False))
"
```

Expected:
- Layers include `demand_nodes` and `branch_pipes`
- Meta JSON includes `demand_node_stats` with per-zone entries

- [ ] **Step 3: Commit the plan itself**

```bash
git add docs/superpowers/plans/2026-07-22-building-to-road-connector.md
git commit -m "docs: add building-to-road connector implementation plan"
```
