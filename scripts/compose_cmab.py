"""CMAB + OSM composer — combine CMAB buildings with OSM roads/landuse.

Produces a multi-layer GeoPackage per city (buildings, road_network,
land_use, secondary_network), mirroring the format of
``data/composed/city/{city}/{city}.gpkg`` but using CMAB as the building
source instead of GBA.

Usage::

    uv run --group composer python scripts/compose_cmab.py
    uv run --group composer python scripts/compose_cmab.py --cities 西安 成都
    uv run --group composer python scripts/compose_cmab.py --force
"""

from __future__ import annotations

import argparse
import sys
import warnings
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import minimum_spanning_tree
from shapely.geometry import LineString, MultiPoint, Point
from shapely.ops import nearest_points, unary_union

# Ensure project root is on sys.path (uv run may not add it for scripts).
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from composer.constants import ERA_BINS, ERA_DEFAULTS, GB50736_TABLE
from composer.gpkg_writer import write_spatial
from composer.osm_reader import read_city
from composer.weather_mapper import find_station

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

CMAB_CITY_DIR = Path("data/processed/cmab/cities")
OSM_DIR = Path("data/processed/osm")
OUTPUT_DIR = Path("data/composed/cmab")

# Chinese city name → OSM pinyin filename
_CITY_PINYIN = {
    "成都": "chengdu",
    "济南": "jinan",
    "酒泉": "jiuquan",
    "沈阳": "shenyang",
    "乌海": "wuhai",
    "武汉": "wuhan",
    "西安": "xian",
}

# OSM highway types that can carry DH pipes.
_ROAD_TYPES = {
    "primary", "secondary", "tertiary", "residential",
    "unclassified", "living_street", "road",
    "primary_link", "secondary_link", "tertiary_link",
}


# ---------------------------------------------------------------------------
# Landuse / envelope helpers (from building_factory logic)
# ---------------------------------------------------------------------------

def _classify_landuse(tag: object) -> str | None:
    """Map OSM landuse tag to canonical category."""
    if not isinstance(tag, str):
        return None
    t = tag.strip().lower()
    if t.startswith("farm"):
        return None
    if t == "retail":
        return "commercial"
    if t in ("residential", "commercial", "industrial"):
        return t
    return None


def _resolve_gb50736_zone(climate_zone: str) -> str:
    """Resolve climate zone to a key present in GB50736_TABLE."""
    if climate_zone in GB50736_TABLE:
        return climate_zone
    matching = sorted(k for k in GB50736_TABLE if k.startswith(climate_zone))
    if matching:
        return matching[0]
    if "2" in GB50736_TABLE:
        return "2"
    return next(iter(GB50736_TABLE.keys()))


def _zone_group(climate_zone: str) -> str:
    """Extract numeric zone group: '1A' → '1', '3B' → '3'."""
    return climate_zone[0]


def _lookup_envelope(
    climate_zone: str,
    era: str,
    building_type: str,
    rng: np.random.Generator,
) -> dict[str, float]:
    """Look up GB 50736 envelope parameters with ±10 % noise."""
    gb_zone = _resolve_gb50736_zone(climate_zone)
    table = GB50736_TABLE.get(gb_zone, {})
    era_table = table.get(era, {})
    params = era_table.get(building_type)

    if params is None:
        for e in ERA_BINS:
            if building_type in table.get(e, {}):
                params = table[e][building_type]
                break

    if params is None:
        params = {"U_wall": 0.60, "U_roof": 0.45, "SHGC": 0.50, "ACH": 0.80}

    result: dict[str, float] = {}
    for key in ("U_wall", "U_roof", "SHGC", "ACH"):
        base = float(params.get(key, 0.5))
        noise = 1.0 + rng.uniform(-0.10, 0.10)
        result[key] = base * noise

    result["SHGC"] = float(np.clip(result["SHGC"], 0.1, 0.9))
    result["ACH"] = float(np.clip(result["ACH"], 0.1, 3.0))
    return result


# ---------------------------------------------------------------------------
# Zone assignment (OPTICS)
# ---------------------------------------------------------------------------

def _assign_zones(bld: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Assign zone_id to buildings via OPTICS clustering + merge-to-cap.

    Reuses ``composer.zone_partition`` logic (project to UTM → OPTICS →
    merge_small_zones).  Noise points are reassigned to the nearest zone.
    """
    from composer.zone_partition import (
        merge_small_zones,
        partition_zones,
        recommended_max_zones,
        _project_to_utm,
    )

    bld = bld.copy()
    centroid_lon = bld.geometry.centroid.x.values
    centroid_lat = bld.geometry.centroid.y.values

    # OPTICS partition (noise reassigned internally by partition_zones).
    labels = partition_zones(centroid_lon, centroid_lat)

    # Merge small zones to cap.
    xs, ys = _project_to_utm(centroid_lon, centroid_lat)
    max_zones = recommended_max_zones(len(bld))
    if len(set(labels)) > max_zones:
        labels = merge_small_zones(labels, xs, ys, max_zones)

    bld["zone_id"] = labels.astype(int)
    return bld


# ---------------------------------------------------------------------------
# Secondary network: road MST + perpendicular building connections
# ---------------------------------------------------------------------------

def _build_road_graph(roads: gpd.GeoDataFrame):
    """Build a graph from road LineStrings.

    Returns
    -------
    node_list : list[tuple[float, float]]
        Unique nodes (lon/lat coords).
    edge_list : list[tuple[int, int, float]]
        (from_node_idx, to_node_idx, length_m).
    edge_geom : list[LineString]
        Geometry per edge (WGS84).
    """
    node_idx: dict[tuple[float, float], int] = {}
    edge_list: list[tuple[int, int, float]] = []
    edge_geom: list[LineString] = []

    from pyproj import Geod
    geod = Geod(ellps="WGS84")

    for geom in roads.geometry:
        if geom is None or geom.is_empty:
            continue
        if isinstance(geom, LineString):
            coords = list(geom.coords)
        else:
            continue
        for i in range(len(coords) - 1):
            a, b = tuple(coords[i]), tuple(coords[i + 1])
            # Snap to existing nodes (1m tolerance in lon/lat ≈ coarse but OK).
            a_key = (round(a[0], 6), round(a[1], 6))
            b_key = (round(b[0], 6), round(b[1], 6))
            if a_key not in node_idx:
                node_idx[a_key] = len(node_list) if 'node_list' in dir() else len(node_idx)
            if b_key not in node_idx:
                node_idx[b_key] = len(node_idx)
            ia, ib = node_idx[a_key], node_idx[b_key]
            if ia == ib:
                continue
            _, _, dist = geod.inv(a[0], a[1], b[0], b[1])
            edge_list.append((ia, ib, abs(dist)))
            edge_geom.append(LineString([a, b]))

    node_list = [None] * len(node_idx)
    for key, idx in node_idx.items():
        node_list[idx] = key
    return node_list, edge_list, edge_geom


def _road_mst(node_list, edge_list, edge_geom, root_node_idx: int):
    """Compute MST on road graph starting from root.

    Returns
    -------
    selected_edge_indices : list[int]
        Indices into edge_list that form the MST.
    """
    n = len(node_list)
    if n < 2 or not edge_list:
        return []

    # Build sparse adjacency (undirected: duplicate each edge both ways).
    rows, cols, data = [], [], []
    for i, (a, b, w) in enumerate(edge_list):
        rows += [a, b]
        cols += [b, a]
        data += [w, w]
    graph = csr_matrix((data, (rows, cols)), shape=(n, n))

    mst = minimum_spanning_tree(graph)
    # Extract MST edge indices.
    mst_coo = mst.tocoo()
    selected = set()
    # Map (a,b) pairs back to original edge indices.
    edge_map: dict[tuple[int, int], int] = {}
    for i, (a, b, _) in enumerate(edge_list):
        key = (min(a, b), max(a, b))
        edge_map[key] = i
    for a, b in zip(mst_coo.row, mst_coo.col):
        key = (min(int(a), int(b)), max(int(a), int(b)))
        if key in edge_map:
            selected.add(edge_map[key])
    return list(selected)


def _perpendicular_connections(
    buildings: gpd.GeoDataFrame,
    main_segments: gpd.GeoDataFrame,
) -> gpd.GeoDataFrame:
    """Connect each building centroid perpendicularly to the nearest main segment.

    Returns
    -------
    GeoDataFrame with columns: from_building_id, to_node, length_m, zone_id, geometry.
    """
    if main_segments.empty or buildings.empty:
        return gpd.GeoDataFrame(
            columns=["from_building_id", "to_node", "length_m", "zone_id", "geometry"],
            crs="EPSG:4326",
        )

    main_union = unary_union(main_segments.geometry.values)
    records = []

    for idx in range(len(buildings)):
        bld_id = int(buildings.iloc[idx]["building_id"])
        zone = buildings.iloc[idx]["zone_id"]
        pt = buildings.iloc[idx].geometry.centroid
        nearest_on_main = nearest_points(pt, main_union)[1]
        dist = pt.distance(nearest_on_main) * 111_000  # rough deg→m
        if dist > 500:  # skip if >500m from any main
            continue
        geom = LineString([pt, nearest_on_main])
        records.append({
            "from_building_id": bld_id,
            "to_node": f"road_{nearest_on_main.x:.6f}_{nearest_on_main.y:.6f}",
            "length_m": dist,
            "zone_id": zone,
            "geometry": geom,
        })

    return gpd.GeoDataFrame(records, crs="EPSG:4326")


def generate_secondary_network(
    buildings: gpd.GeoDataFrame,
    roads: gpd.GeoDataFrame,
) -> gpd.GeoDataFrame:
    """Generate secondary network: road MST mains + building service connections.

    Parameters
    ----------
    buildings : GeoDataFrame
        Must contain building_id, zone_id, centroid via geometry.
    roads : GeoDataFrame
        OSM road network (LineString, WGS84).

    Returns
    -------
    GeoDataFrame
        pipe_id, pipe_type ('main'/'service'), from_node, to_node,
        from_building_id, length_m, zone_id, geometry.
    """
    all_pipes: list[dict] = []
    pipe_counter = 0

    for zone_id, zone_bld in buildings.groupby("zone_id"):
        # Zone centroid as MST root.
        zone_center = zone_bld.geometry.unary_union.centroid

        # Roads within this zone (bbox filter for efficiency).
        bounds = zone_bld.total_bounds
        zone_roads = roads.cx[bounds[0]:bounds[2], bounds[1]:bounds[3]]
        if zone_roads.empty:
            continue

        # Build road graph.
        node_list, edge_list, edge_geom = _build_road_graph(zone_roads)
        if len(node_list) < 2 or not edge_list:
            continue

        # Find root node (nearest to zone centroid).
        node_arr = np.array(node_list)
        dists = (node_arr[:, 0] - zone_center.x) ** 2 + (node_arr[:, 1] - zone_center.y) ** 2
        root_idx = int(np.argmin(dists))

        # Compute MST.
        selected = _road_mst(node_list, edge_list, edge_geom, root_idx)

        # Add main pipes (MST edges).
        for ei in selected:
            a, b, length = edge_list[ei]
            geom = edge_geom[ei]
            all_pipes.append({
                "pipe_id": pipe_counter,
                "pipe_type": "main",
                "from_node": f"road_{node_list[a][0]:.6f}_{node_list[a][1]:.6f}",
                "to_node": f"road_{node_list[b][0]:.6f}_{node_list[b][1]:.6f}",
                "from_building_id": -1,
                "length_m": length,
                "zone_id": zone_id,
                "geometry": geom,
            })
            pipe_counter += 1

        # Building service connections (perpendicular to nearest main).
        main_gdf = gpd.GeoDataFrame(
            [edge_geom[ei] for ei in selected],
            columns=["geometry"],
            crs="EPSG:4326",
        )
        services = _perpendicular_connections(zone_bld, main_gdf)
        for _, row in services.iterrows():
            all_pipes.append({
                "pipe_id": pipe_counter,
                "pipe_type": "service",
                "from_node": f"bld_{row['from_building_id']}",
                "to_node": row["to_node"],
                "from_building_id": row["from_building_id"],
                "length_m": row["length_m"],
                "zone_id": zone_id,
                "geometry": row["geometry"],
            })
            pipe_counter += 1

    if not all_pipes:
        return gpd.GeoDataFrame(
            columns=["pipe_id", "pipe_type", "from_node", "to_node",
                     "from_building_id", "length_m", "zone_id", "geometry"],
            crs="EPSG:4326",
        )
    return gpd.GeoDataFrame(all_pipes, crs="EPSG:4326")


# ---------------------------------------------------------------------------
# Per-city composer
# ---------------------------------------------------------------------------

def compose_city(city: str, force: bool = False) -> Path | None:
    """Combine CMAB buildings + OSM roads/landuse into one GPKG.

    Parameters
    ----------
    city : str
        Chinese city name (e.g. ``"西安"``).
    force : bool
        Overwrite existing output.

    Returns
    -------
    Path or None
        Path to written GPKG, or None if skipped.
    """
    pinyin = _CITY_PINYIN.get(city)
    if pinyin is None:
        print(f"[SKIP] {city}: no pinyin mapping")
        return None

    cmab_path = CMAB_CITY_DIR / f"{city}.gpkg"
    osm_path = OSM_DIR / f"{pinyin}.osm.pbf"
    if not cmab_path.exists():
        print(f"[SKIP] {city}: {cmab_path} not found")
        return None
    if not osm_path.exists():
        print(f"[SKIP] {city}: {osm_path} not found")
        return None

    out_dir = OUTPUT_DIR
    out_path = out_dir / city / f"{city}.gpkg"
    if out_path.exists() and not force:
        print(f"[SKIP] {out_path} already exists (use --force)")
        return out_path

    print(f"[COMPOSE] {city}")

    # -- Read CMAB buildings ---------------------------------------------
    bld = gpd.read_file(cmab_path)
    print(f"  CMAB: {len(bld):,} buildings")

    # -- Read OSM roads + landuse ----------------------------------------
    osm_buildings, roads, landuse = read_city(str(osm_path))
    print(f"  OSM:  {len(roads):,} roads, {len(landuse):,} landuse polygons")

    # -- Climate zone from xauat DB --------------------------------------
    centroid = bld.geometry.unary_union.centroid
    try:
        weather = find_station(city, centroid.x, centroid.y)
        climate_zone = weather.climate_zone
        print(f"  Climate zone: {climate_zone} (station: {weather.station_name})")
    except Exception as e:
        climate_zone = "2"
        print(f"  [WARN] climate zone lookup failed ({e}), defaulting to '2'")

    rng = np.random.default_rng(42)

    # -- Step 1: Zone assignment (OPTICS) -------------------------------
    bld = _assign_zones(bld)
    n_zones = bld["zone_id"].nunique()
    print(f"  Zones: {n_zones}")

    # -- Step 2: Landuse spatial join for era refinement ----------------
    if not landuse.empty and "landuse" in landuse.columns:
        lu = landuse.copy()
        lu["_lu_cat"] = lu["landuse"].apply(_classify_landuse)
        lu_valid = lu[lu["_lu_cat"].notna()].copy()

        if not lu_valid.empty:
            bld_points = bld.copy()
            bld_points["geometry"] = bld_points.geometry.centroid
            with warnings.catch_warnings():
                warnings.filterwarnings("ignore")
                joined = gpd.sjoin(
                    bld_points[["geometry"]],
                    lu_valid[["_lu_cat", "geometry"]],
                    how="left",
                    predicate="within",
                )
            landuse_matched = (joined["index_right"] >= 0).sum()
            print(f"  Landuse join: {landuse_matched:,} buildings matched")

    # -- Step 3: Envelope lookup -----------------------------------------
    zone_grp = _zone_group(climate_zone)
    is_residential = bld["building_type"] == "residential"
    era_dist = ERA_DEFAULTS.get(
        (zone_grp, "residential" if is_residential.any() else "non-residential"),
        ERA_DEFAULTS.get((zone_grp, "all"), dict.fromkeys(ERA_BINS, 0.25)),
    )

    envelope_records = []
    for idx in range(len(bld)):
        era = bld.iloc[idx]["era"]
        btype = bld.iloc[idx]["building_type"]
        if era is None and era_dist:
            eras = list(era_dist.keys())
            probs = np.array(list(era_dist.values()), dtype=float)
            probs /= probs.sum()
            era = rng.choice(eras, p=probs)
        env = _lookup_envelope(climate_zone, era or "2001-2015", btype, rng)
        envelope_records.append(env)

    env_df = pd.DataFrame(envelope_records)
    bld["U_wall_W_per_m2K"] = env_df["U_wall"].values
    bld["U_roof_W_per_m2K"] = env_df["U_roof"].values
    bld["SHGC"] = env_df["SHGC"].values
    bld["ACH"] = env_df["ACH"].values
    bld["climate_zone"] = climate_zone
    bld["is_heated"] = True
    bld["source"] = "cmab"

    # -- Step 4: Secondary network (road MST + building connections) -----
    secondary = generate_secondary_network(bld, roads)
    print(f"  Secondary network: {len(secondary):,} segments "
          f"({(secondary['pipe_type'] == 'main').sum():,} mains, "
          f"{(secondary['pipe_type'] == 'service').sum():,} services)")
    total_km = secondary["length_m"].sum() / 1000
    print(f"  Secondary total length: {total_km:.1f} km")

    # -- Write multi-layer GPKG ------------------------------------------
    out_dir.mkdir(parents=True, exist_ok=True)
    write_spatial(str(out_dir), city, bld, roads, landuse)

    # Append secondary_network layer.
    if not secondary.empty:
        secondary.to_file(str(out_path), layer="secondary_network", driver="GPKG")

    print(f"  ✓ → {out_path}")
    return out_path


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Combine CMAB + OSM into composed GeoPackage.",
    )
    parser.add_argument(
        "--cities",
        nargs="+",
        metavar="NAME",
        help="Chinese city names. Default: all 7.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing output.",
    )
    args = parser.parse_args()

    cities = args.cities or list(_CITY_PINYIN.keys())
    print(f"Composing {len(cities)} cities...\n")
    for city in cities:
        compose_city(city, force=args.force)
    print("\nDone.")


if __name__ == "__main__":
    main()
