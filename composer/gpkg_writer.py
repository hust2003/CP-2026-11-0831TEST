"""GeoPackage writer — writes composed spatial data to a single .gpkg file.

Usage::

    >>> from composer.gpkg_writer import write_spatial
    >>> gpkg_path = write_spatial("data/composed/city", "西安", buildings, roads, landuse)
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

import geopandas as gpd

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Column sets for each layer (exported to GeoPackage)
# ---------------------------------------------------------------------------

_BUILDING_COLUMNS_FRONTEND = [
    "building_id",
    "building_type_idx",
    "zone_id",
    "station_id",
    "super_zone_id",
    "height_m",
    "height_var",
    "source",
    "gba_id",
    # 富属性——前端 era 过滤 / 「仅看供暖」开关 / nFloors·U 值·面积连续着色 /
    # 侧边栏详情卡片（2026-08-02 加列；此前 compose 的旧城市由
    # scripts/backfill-city-building-attrs.py 一次性回填，见该脚本 docstring）。
    "era_idx",
    "n_floors",
    "U_wall_W_per_m2K",
    "floor_area_m2",
    "is_heated",
    # 2026-08-10 spec：逐栋热工/末端/时段/水力学参数（Tier 1 全量）
    # A 围护结构补全——已有生成，此前未落盘（仿真吃默认值 0.5/0.5/0.5）
    "U_roof_W_per_m2K",
    "SHGC",
    "ACH",
    "terminal_type",
    "design_supply_return_C",
    "radiator_exp_b",
    "system_layout",
    "radiant_reduction",
    "tn_C",
    "tn_range_C",
    "thermal_mass_kJ_per_m2K",
    "internal_gains_W_per_m2",
    "ventilation_ratio",
    "has_dhw",
    "persons",
    "dhw_unit_L_per_person_day",
    "dhw_storage",
    "schedule_type",
    "schedule_seed",
    "connection_type",
    "indoor_pressure_drop_kPa",
    "design_flow_t_per_h",
    "existing_or_planned",
    "metering_and_thermostat",
    # 修复：thermasim bridge 需要的类型/年代/气候区列（此前缺失 → 仿真吃默认值）
    "building_type",
    "era",
    "climate_zone",
    # 2026-08-12 spec：建筑蓄冷（制冷段闭环；None = 无蓄冷）
    "cold_storage_capacity_MWh",
    "cold_storage_power_MW",
    "cold_storage_rte",
    "cold_storage_cop",
]

_ROAD_COLUMNS = ["road_id", "highway_type", "length_m", "osm_id"]

_LANDUSE_COLUMNS = ["landuse_id", "landuse_type", "area_m2", "osm_id"]

_PIPE_CANDIDATE_COLUMNS = ["from_zone", "to_zone", "length_m"]

_DEMAND_NODE_COLUMNS = [
    "node_id",
    "zone_id",
    "station_id",
    "super_zone_id",
    "road_segment_id",
    "fraction_along",
    "total_heat_load_kw",
    "total_floor_area_m2",
    "centroid_lon",
    "centroid_lat",
]

_BRANCH_PIPE_COLUMNS = [
    "pipe_id",
    "zone_id",
    "station_id",
    "super_zone_id",
    "from_node_id",
    "to_node_id",
    "length_m",
]


def _safe_select_columns(
    gdf: gpd.GeoDataFrame,
    columns: list[str],
) -> gpd.GeoDataFrame:
    """Select only *columns* that exist in *gdf*, preserving geometry.

    Missing columns are silently skipped rather than raising KeyError.
    """
    existing = [c for c in columns if c in gdf.columns]
    # Always include geometry — it is the spatial column, not a regular column.
    if "geometry" not in existing:
        existing.append("geometry")
    return gdf[existing].copy()


def _generate_sequential_ids(
    gdf: gpd.GeoDataFrame,
    id_column: str,
) -> gpd.GeoDataFrame:
    """Add *id_column* with sequential integers if missing from *gdf*."""
    if id_column not in gdf.columns:
        gdf = gdf.copy()
        gdf[id_column] = list(range(len(gdf)))
    return gdf


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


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

    Writes the ``buildings``, ``road_network``, ``land_use`` layers and,
    when optional DataFrames are supplied, ``pipe_candidates``,
    ``demand_nodes``, and ``branch_pipes`` layers.

    Parameters
    ----------
    out_dir : str
        Base output directory (e.g. ``"data/composed/city"``).
    city : str
        City name in Chinese (e.g. ``"西安"``).
    buildings : GeoDataFrame
        From :func:`composer.building_factory.generate_buildings`.
    roads : GeoDataFrame
        From :func:`composer.osm_reader.read_city`.
    landuse : GeoDataFrame
        From :func:`composer.osm_reader.read_city`.
    pipe_candidates : GeoDataFrame or None
        Delaunay candidate-pipe segments with ``from_zone``, ``to_zone``,
        ``length_m`` columns and a ``geometry`` (LineString, WGS84).
    demand_nodes : GeoDataFrame or None
        From :func:`composer.connector.connect_buildings_to_roads`.
        Points with ``node_id``, ``zone_id``, ``total_heat_load_kw``, etc.
    branch_pipes : GeoDataFrame or None
        From :func:`composer.connector.connect_buildings_to_roads`.
        Linestrings with ``pipe_id``, ``zone_id``, ``from_node_id``,
        ``to_node_id``, ``length_m``.

    Returns
    -------
    Path
        Path to the written ``.gpkg`` file.
    """
    city_dir = Path(out_dir) / city
    city_dir.mkdir(parents=True, exist_ok=True)

    gpkg_path = city_dir / f"{city}.gpkg"

    # Remove old file so stale pages from a previous (larger) compose
    # don't bloat the GeoPackage with free space that VACUUM would need
    # to reclaim.
    if gpkg_path.exists():
        gpkg_path.unlink()

    # ---- Buildings layer ----------------------------------------------------
    # ``zone_id`` may be absent for legacy composes — default to 0 (single
    # zone) so the column is always written.
    if "zone_id" not in buildings.columns:
        buildings = buildings.copy()
        buildings["zone_id"] = 0
    bld = _safe_select_columns(buildings, _BUILDING_COLUMNS_FRONTEND)
    t_layer = time.perf_counter()
    t_total = time.perf_counter()
    logger.info("gpkg: writing layer buildings (%d rows)", len(bld))
    bld.to_file(gpkg_path, layer="buildings", driver="GPKG")
    logger.info("gpkg: buildings layer done in %.1fs", time.perf_counter() - t_layer)

    # ---- Road network layer -------------------------------------------------
    rdf = roads.copy()

    # Map OSM column names to output column names.
    if "highway" in rdf.columns and "highway_type" not in rdf.columns:
        rdf = rdf.rename(columns={"highway": "highway_type"})

    rdf = _generate_sequential_ids(rdf, "road_id")
    rdf = _safe_select_columns(rdf, _ROAD_COLUMNS)
    logger.info("gpkg: writing layer road_network (%d rows)", len(rdf))
    rdf.to_file(gpkg_path, layer="road_network", driver="GPKG")

    # ---- Land use layer -----------------------------------------------------
    ldf = landuse.copy()

    # Map OSM column names to output column names.
    if "landuse" in ldf.columns and "landuse_type" not in ldf.columns:
        ldf = ldf.rename(columns={"landuse": "landuse_type"})

    ldf = _generate_sequential_ids(ldf, "landuse_id")
    ldf = _safe_select_columns(ldf, _LANDUSE_COLUMNS)
    logger.info("gpkg: writing layer land_use (%d rows)", len(ldf))
    ldf.to_file(gpkg_path, layer="land_use", driver="GPKG")

    # ---- Pipe-candidate layer (optional, multi-zone Phase 2) ---------------
    if pipe_candidates is not None and len(pipe_candidates) > 0:
        pc = _safe_select_columns(pipe_candidates, _PIPE_CANDIDATE_COLUMNS)
        logger.info("gpkg: writing layer pipe_candidates (%d rows)", len(pc))
        pc.to_file(gpkg_path, layer="pipe_candidates", driver="GPKG")

    # ---- Demand nodes layer (connector output) -----------------------------
    if demand_nodes is not None and len(demand_nodes) > 0:
        ndf = _safe_select_columns(demand_nodes, _DEMAND_NODE_COLUMNS)
        logger.info("gpkg: writing layer demand_nodes (%d rows)", len(ndf))
        ndf.to_file(gpkg_path, layer="demand_nodes", driver="GPKG")

    # ---- Branch pipes layer (connector output) -----------------------------
    if branch_pipes is not None and len(branch_pipes) > 0:
        pdf = _safe_select_columns(branch_pipes, _BRANCH_PIPE_COLUMNS)
        logger.info("gpkg: writing layer branch_pipes (%d rows)", len(pdf))
        pdf.to_file(gpkg_path, layer="branch_pipes", driver="GPKG")

    logger.info("gpkg written: %s in %.1fs", gpkg_path, time.perf_counter() - t_total)
    return gpkg_path
