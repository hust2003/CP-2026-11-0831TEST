"""Building-to-road condensation: snap building centroids to road segments,
cluster into demand nodes, and generate star-topology branch pipes.

Composer step that bridges the building stock and the pipe network — projects
each building centroid onto its nearest road, clusters co-linear buildings into
demand nodes, and generates preliminary branch pipes (star topology) from each
zone header to its nodes.  Pipe lengths are placeholder zero; they are refined
when zone centroids become available later in the pipeline.

References
----------
- Task specification: ``docs/superpowers/plans/2026-07-22-building-to-road-connector.md``
- Downstream consumer: ``thermanexus/forge/`` (reads demand nodes + branch pipes
  from gpkg and builds the hydraulic network model)
"""

from __future__ import annotations

import logging
import time
from typing import Any

import geopandas as gpd
import numpy as np
from scipy.spatial import cKDTree
from shapely.geometry import LineString, Point

logger = logging.getLogger(__name__)

# Heat load density [W/m²] — rough per-building estimate; refined by forge 1R1C
# in downstream model assembly.  Typical Chinese residential design load per
# GB 50736 is 30–50 W/m² for cold-climate cities.
_HEAT_LOAD_DENSITY_W_PER_M2: float = 40.0


def _perpendicular_foot(
    point: tuple[float, float],
    seg_start: tuple[float, float],
    seg_end: tuple[float, float],
) -> tuple[tuple[float, float], float]:
    """Foot of perpendicular from *point* onto the line segment.

    Parameters
    ----------
    point : tuple[float, float]
        (x, y) coordinates of the query point.
    seg_start : tuple[float, float]
        (x, y) coordinates of segment start.
    seg_end : tuple[float, float]
        (x, y) coordinates of segment end.

    Returns
    -------
    tuple[tuple[float, float], float]
        ((x, y) of foot point, fraction_along) with fraction_along in [0, 1].
    """
    x0, y0 = point
    x1, y1 = seg_start
    x2, y2 = seg_end
    dx = x2 - x1
    dy = y2 - y1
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
    fraction_threshold: float = 0.05,
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Condense building centroids onto nearest road segments, cluster into
    demand nodes, and generate star-topology branch pipes from zone headers.

    Algorithm
    ---------
    1. Build a KDTree on road segment midpoints for fast nearest-segment lookup.
    2. For each building centroid, find the nearest road segment via KDTree.
    3. Compute the perpendicular foot of the centroid onto that segment line
       and its fraction along the segment (0 = start, 1 = end).
    4. Sort by ``(road_segment_id, zone_id, fraction_along)`` and merge
       consecutive buildings into demand nodes when they share the same segment
       and zone and their fractions differ by less than *fraction_threshold*.
    5. For each demand node, create a branch pipe from its zone header
       (``from_node_id = -1``); pipe length is placeholder 0.0 until zone
       centroids are known.

    Parameters
    ----------
    buildings : gpd.GeoDataFrame
        Building point geometries (EPSG:4326).  Required columns:
        ``centroid_lon``, ``centroid_lat``, ``floor_area_m2``, ``zone_id``.
        When ``station_id`` is present it is used as the primary clustering
        key (atomic unit ~200 buildings); falls back to ``zone_id`` for
        backward compatibility.
    roads : gpd.GeoDataFrame
        Road segment LineString geometries (EPSG:4326).
    fraction_threshold : float
        Maximum difference in *fraction_along* for merging consecutive
        buildings on the same road segment and zone into a single demand node.
        Default 0.05 (5 % of segment length).

    Returns
    -------
    tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]
        ``(demand_nodes, branch_pipes)``, both in EPSG:4326.

        *demand_nodes* columns: ``node_id``, ``zone_id``, ``station_id``,
        ``super_zone_id``, ``road_segment_id``, ``fraction_along``,
        ``total_heat_load_kw``, ``total_floor_area_m2``,
        ``centroid_lon``, ``centroid_lat``, ``geometry`` (Point).

        *branch_pipes* columns: ``pipe_id``, ``zone_id``, ``station_id``,
        ``super_zone_id``, ``from_node_id``, ``to_node_id``, ``length_m``,
        ``geometry`` (LineString).
    """
    if len(buildings) == 0 or len(roads) == 0:
        empty_nodes = gpd.GeoDataFrame(
            columns=[
                "node_id", "zone_id", "station_id", "super_zone_id",
                "road_segment_id", "fraction_along",
                "total_heat_load_kw", "total_floor_area_m2",
                "centroid_lon", "centroid_lat",
            ],
            geometry=[],
            crs="EPSG:4326",
        )
        empty_pipes = gpd.GeoDataFrame(
            columns=[
                "pipe_id", "zone_id", "station_id", "super_zone_id",
                "from_node_id", "to_node_id", "length_m",
            ],
            geometry=[],
            crs="EPSG:4326",
        )
        return empty_nodes, empty_pipes

    # ---- 1. Build KDTree on road segment midpoints --------------------------
    n_roads = len(roads)
    road_midpoints = np.empty((n_roads, 2), dtype=float)
    for i in range(n_roads):
        centroid = roads.geometry.iloc[i].centroid
        road_midpoints[i, 0] = centroid.x
        road_midpoints[i, 1] = centroid.y

    tree = cKDTree(road_midpoints)

    # ---- 2. Find nearest road segment for each building ---------------------
    n_buildings = len(buildings)
    building_lons = buildings["centroid_lon"].to_numpy(dtype=float)
    building_lats = buildings["centroid_lat"].to_numpy(dtype=float)
    building_coords = np.column_stack([building_lons, building_lats])

    _, road_indices = tree.query(building_coords)

    # ---- 3. Project each building onto its nearest road segment -------------
    projected_lons = np.empty(n_buildings, dtype=float)
    projected_lats = np.empty(n_buildings, dtype=float)
    fractions = np.empty(n_buildings, dtype=float)

    t_project = time.perf_counter()
    for i in range(n_buildings):
        if (i + 1) % 50_000 == 0:
            logger.info(
                "connector: projecting buildings onto roads %d/%d (%.0fs)",
                i + 1, n_buildings, time.perf_counter() - t_project,
            )
        ridx = road_indices[i]
        geom = roads.geometry.iloc[ridx]
        coords = list(geom.coords)
        if len(coords) < 2:
            # Degenerate road segment (single point).
            projected_lons[i] = coords[0][0]
            projected_lats[i] = coords[0][1]
            fractions[i] = 0.0
            continue
        start = coords[0]
        end = coords[-1]
        foot, frac = _perpendicular_foot(
            (building_lons[i], building_lats[i]), start, end,
        )
        projected_lons[i] = foot[0]
        projected_lats[i] = foot[1]
        fractions[i] = frac

    # ---- 4. Sort by (road_segment_id, zone_id, fraction_along) and merge ----
    # Primary clustering key: station_id when present (atomic unit), else zone_id.
    if "station_id" in buildings.columns:
        cluster_ids = buildings["station_id"].to_numpy(dtype=int)
    else:
        cluster_ids = buildings["zone_id"].to_numpy(dtype=int)
    zone_ids = buildings["zone_id"].to_numpy(dtype=int)
    station_ids = (
        buildings["station_id"].to_numpy(dtype=int)
        if "station_id" in buildings.columns
        else zone_ids
    )
    super_zone_ids = (
        buildings["super_zone_id"].to_numpy(dtype=int)
        if "super_zone_id" in buildings.columns
        else zone_ids
    )
    floor_areas = buildings["floor_area_m2"].to_numpy(dtype=float)
    is_heated = buildings.get("is_heated")
    if is_heated is not None:
        is_heated_arr = is_heated.to_numpy(dtype=bool)
    else:
        is_heated_arr = np.ones(n_buildings, dtype=bool)

    sort_order = np.lexsort((fractions, cluster_ids, road_indices))
    sorted_road = road_indices[sort_order]
    sorted_cluster = cluster_ids[sort_order]
    sorted_zone = zone_ids[sort_order]
    sorted_station = station_ids[sort_order]
    sorted_super = super_zone_ids[sort_order]
    sorted_frac = fractions[sort_order]
    sorted_lon = projected_lons[sort_order]
    sorted_lat = projected_lats[sort_order]
    sorted_area = floor_areas[sort_order]
    sorted_heated = is_heated_arr[sort_order]

    # Cluster buildings into demand nodes.
    node_records: list[dict[str, Any]] = []
    cluster_start = 0

    while cluster_start < n_buildings:
        if cluster_start and cluster_start % 100_000 == 0:
            logger.info(
                "connector: clustered %d/%d buildings (%d nodes)",
                cluster_start, n_buildings, len(node_records),
            )
        cluster_end = cluster_start
        while cluster_end + 1 < n_buildings:
            same_road = sorted_road[cluster_end + 1] == sorted_road[cluster_start]
            same_zone = (
                sorted_cluster[cluster_end + 1] == sorted_cluster[cluster_start]
            )
            close_frac = (
                abs(sorted_frac[cluster_end + 1] - sorted_frac[cluster_end])
                < fraction_threshold
            )
            if same_road and same_zone and close_frac:
                cluster_end += 1
            else:
                break

        # Aggregate cluster.
        mask = slice(cluster_start, cluster_end + 1)
        cluster_areas = sorted_area[mask]
        cluster_heated = sorted_heated[mask]
        cluster_lon = float(np.mean(sorted_lon[mask]))
        cluster_lat = float(np.mean(sorted_lat[mask]))
        cluster_frac = float(np.mean(sorted_frac[mask]))
        total_floor = float(np.sum(cluster_areas))
        heated_floor = float(np.sum(cluster_areas[cluster_heated]))
        heat_load_kw = round(heated_floor * _HEAT_LOAD_DENSITY_W_PER_M2 / 1000.0, 3)

        node_records.append({
            "node_id": len(node_records),
            "zone_id": int(sorted_zone[cluster_start]),
            "station_id": int(sorted_station[cluster_start]),
            "super_zone_id": int(sorted_super[cluster_start]),
            "road_segment_id": int(sorted_road[cluster_start]),
            "fraction_along": cluster_frac,
            "total_heat_load_kw": heat_load_kw,
            "total_floor_area_m2": total_floor,
            "centroid_lon": cluster_lon,
            "centroid_lat": cluster_lat,
        })

        cluster_start = cluster_end + 1

    n_nodes = len(node_records)
    logger.info(
        "Condensed %d buildings into %d demand nodes on %d road segments",
        n_buildings, n_nodes, len(set(road_indices)),
    )

    # ---- 5. Generate star-topology branch pipes -----------------------------
    pipe_records: list[dict[str, Any]] = []
    for node in node_records:
        node_id = node["node_id"]
        lon = node["centroid_lon"]
        lat = node["centroid_lat"]
        pipe_records.append({
            "pipe_id": len(pipe_records),
            "zone_id": node["zone_id"],
            "station_id": node["station_id"],
            "super_zone_id": node["super_zone_id"],
            "from_node_id": -1,
            "to_node_id": node_id,
            "length_m": 0.0,
            "geometry": LineString([(lon, lat), (lon, lat)]),
        })

    # ---- Write per-building mapping columns back to input GDF -----------------
    # road_segment_id and fraction_along are per-building values from KDTree
    # query (road_indices[i] and fractions[i] correspond to building[i]).
    buildings["road_segment_id"] = road_indices.astype(np.int32)
    buildings["fraction_along"] = fractions.astype(np.float32)

    # demand_node_id needs reverse-mapping through sort_order because
    # the clustering loop works on sorted buildings.
    node_ids = np.full(n_buildings, -1, dtype=np.int32)
    for s in range(n_buildings):
        original_idx = sort_order[s]
        node_ids[original_idx] = -1  # placeholder: filled below
    # Re-traverse clusters to assign node_id to each sorted building
    cs = 0
    current_nid = 0
    while cs < n_buildings:
        ce = cs
        while ce + 1 < n_buildings:
            same_road = sorted_road[ce + 1] == sorted_road[cs]
            same_zone = sorted_cluster[ce + 1] == sorted_cluster[cs]
            close_frac = abs(sorted_frac[ce + 1] - sorted_frac[ce]) < fraction_threshold
            if same_road and same_zone and close_frac:
                ce += 1
            else:
                break
        for s in range(cs, ce + 1):
            original_idx = sort_order[s]
            node_ids[original_idx] = current_nid
        current_nid += 1
        cs = ce + 1
    buildings["demand_node_id"] = node_ids

    # ---- Assemble output GeoDataFrames --------------------------------------
    node_geom = [Point(r["centroid_lon"], r["centroid_lat"]) for r in node_records]
    demand_nodes = gpd.GeoDataFrame(
        node_records,
        geometry=node_geom,
        crs="EPSG:4326",
    )

    pipe_geom = [r.pop("geometry") for r in pipe_records]
    branch_pipes = gpd.GeoDataFrame(
        pipe_records,
        geometry=pipe_geom,
        crs="EPSG:4326",
    )

    return demand_nodes, branch_pipes
