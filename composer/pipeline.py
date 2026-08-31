"""Full composition pipeline — orchestrates all composer modules for one city.

Usage::

    >>> from composer.pipeline import compose_city
    >>> warnings = compose_city("西安")
    >>> for w in warnings:
    ...     print(w)
"""

from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd

from composer.building_factory import consolidate_small_buildings, generate_buildings
from composer.connector import connect_buildings_to_roads
from composer.demography import extract_demographics
from composer.gba_reader import CITY_BBOX
from composer.gba_reader import read_buildings as read_gba_buildings
from composer.gpkg_writer import write_spatial
from composer.matrix_writer import write_matrices
from composer.meta_writer import write_meta
from composer.osm_reader import read_city
from composer.price_deriver import derive_prices
from composer.validation import validate, validate_connector, validate_weather
from composer.virtual_city import VirtualCityData
from composer.weather_mapper import find_station
from composer.zone_partition import (
    _infer_utm_crs,
    _project_to_utm,
    aggregate_stations_to_zones,
    aggregate_zones_to_super_zones,
    classify_zones_urban_rural,
    generate_pipe_candidates,
    merge_small_stations,
    partition_stations,
    recommended_max_stations,
    zone_centroids,
)
from contracts.physical import SystemParams

# =============================================================================
# City name → pinyin mapping (for OSM PBF filenames)
# =============================================================================

CITY_TO_PINYIN: dict[str, str] = {
    "沈阳": "shenyang",
    "西安": "xian",
    "济南": "jinan",
    "乌海": "wuhai",
    "酒泉": "jiuquan",
    "武汉": "wuhan",
    "成都": "chengdu",
}

# =============================================================================
# City centre coordinates (lon, lat) for weather station lookup
# =============================================================================

CITY_COORDS: dict[str, tuple[float, float]] = {
    "沈阳": (123.43, 41.80),
    "西安": (108.94, 34.26),
    "济南": (117.00, 36.67),
    "乌海": (106.79, 39.66),
    "酒泉": (98.52, 39.74),
    "武汉": (114.30, 30.59),
    "成都": (104.07, 30.57),
}

# =============================================================================
# Helpers
# =============================================================================


def _maybe_get(col: Any, dtype: type) -> Any:
    """Extract values from an optional column Series or return None."""
    return col.values.astype(dtype) if col is not None else None


def _print_step(step: int, total: int, label: str) -> None:
    """Print a progress step header to stderr."""
    print(f"[{step}/{total}] {label}...", end=" ", file=sys.stderr, flush=True)


def _print_done(elapsed: float, extra: str = "") -> None:
    """Print the trailing detail and newline for a step."""
    suffix = f"  {extra}" if extra else ""
    print(f"{suffix}", file=sys.stderr)


def _compute_zone_stats(
    buildings: gpd.GeoDataFrame,
    n_zones: int,
    zone_gas_available: dict[str, bool] | None = None,
) -> list[dict[str, Any]] | None:
    """Aggregate per-zone building statistics from the composed GeoDataFrame.

    Returns one dict per zone (ordered by ``zone_id``) with keys
    ``zone_id``, ``building_count``, ``avg_u_wall``, ``avg_floors``,
    ``total_floor_area_m2``, ``centroid_lon``, ``centroid_lat``.
    ``None`` when ``n_zones < 2`` (single-zone composes carry no zone
    semantics to summarise).  ``zone_gas_available`` (城郊分类) 逐 zone
    天然气可用性，由 ``classify_zones_urban_rural`` 产出。
    """
    if n_zones < 2:
        return None
    zone_col = buildings.get("zone_id")
    if zone_col is None:
        return None
    stats: list[dict[str, Any]] = []
    grouped = buildings.groupby(zone_col)
    for zid in range(n_zones):
        grp = grouped.get_group(zid) if zid in grouped.groups else None
        if grp is None or len(grp) == 0:
            centroid_lon = float(buildings["centroid_lon"].mean())
            centroid_lat = float(buildings["centroid_lat"].mean())
            stats.append(
                {
                    "zone_id": zid,
                    "building_count": 0,
                    "avg_u_wall": None,
                    "avg_floors": None,
                    "total_floor_area_m2": 0.0,
                    "centroid_lon": centroid_lon,
                    "centroid_lat": centroid_lat,
                    "gas_available": (
                        zone_gas_available.get(str(zid), True)
                        if zone_gas_available is not None
                        else True
                    ),
                }
            )
            continue
        centroid_lon = float(grp["centroid_lon"].mean())
        centroid_lat = float(grp["centroid_lat"].mean())
        u_wall = grp["U_wall_W_per_m2K"].to_numpy(dtype=float)
        floors = grp["n_floors"].to_numpy(dtype=float)
        floor_area = grp["floor_area_m2"].to_numpy(dtype=float)
        stats.append(
            {
                "zone_id": zid,
                "building_count": int(len(grp)),
                "avg_u_wall": round(float(np.nanmean(u_wall)), 4),
                "avg_floors": round(float(np.nanmean(floors)), 2),
                "total_floor_area_m2": round(float(np.nansum(floor_area)), 2),
                "centroid_lon": round(centroid_lon, 6),
                "centroid_lat": round(centroid_lat, 6),
                "gas_available": (
                    zone_gas_available.get(str(zid), True)
                    if zone_gas_available is not None
                    else True
                ),
            }
        )
    return stats


def _compute_zones_data(
    buildings: gpd.GeoDataFrame,
    n_zones: int,
    zone_labels: np.ndarray,
    utm_crs: object | None,
) -> list[dict[str, Any]] | None:
    """计算每 zone 的详细数据（建筑坐标 + 换热站位置）。

    用于 forge/scenario_builder.py 的二次网 NSGA-II 规划。
    输出每 zone 的 building_data（建筑坐标）和 substations（换热站位置）。

    Parameters
    ----------
    buildings : gpd.GeoDataFrame
        Buildings GeoDataFrame（含 centroid_lon/lat/zone_id）。
    n_zones : int
        Zone 数量。
    zone_labels : np.ndarray
        每建筑的 zone 分配。
    utm_crs : object or None
        UTM 投影 CRS（用于计算换热站位置）。

    Returns
    -------
    list of dict or None
        每 zone 一个 dict：{zone_id, building_data, substations}。
    """
    try:
        # 按 zone 分组建筑
        zone_col = buildings.get("zone_id")
        if zone_col is None:
            return None

        zones_data: list[dict[str, Any]] = []
        grouped = buildings.groupby(zone_col)

        for zid in range(n_zones):
            grp = grouped.get_group(zid) if zid in grouped.groups else None

            # building_data: building_id → {lat, lon}
            building_data: dict[str, dict[str, float]] = {}
            if grp is not None and len(grp) > 0:
                for idx, row in grp.iterrows():
                    b_id = str(row.get("building_id", idx))
                    lat = row.get("centroid_lat")
                    lon = row.get("centroid_lon")
                    if lat is not None and lon is not None:
                        building_data[b_id] = {
                            "lat": round(float(lat), 6),
                            "lon": round(float(lon), 6),
                        }

            # substations: zone 建筑质心作为换热站位置（一个 zone 一个站）
            substations: list[dict[str, Any]] = []
            heat_sources: list[dict[str, Any]] = []
            storage_units: list[dict[str, Any]] = []
            if building_data:
                lats = [b["lat"] for b in building_data.values()]
                lons = [b["lon"] for b in building_data.values()]
                centroid_lon = round(sum(lons) / len(lons), 6)
                centroid_lat = round(sum(lats) / len(lats), 6)
                substations.append({
                    "id": f"sub_{zid}",
                    "lon": centroid_lon,
                    "lat": centroid_lat,
                })
                # Part B: 热源/储热与热力站同级——都作为二次网 entry_nodes
                # 位置：zone 质心 + 偏移（简化，实际应由 GIS 叠加决定）
                heat_sources.append({
                    "id": f"hs_{zid}",
                    "lon": round(centroid_lon + 0.001, 6),
                    "lat": centroid_lat,
                })
                storage_units.append({
                    "id": f"stor_{zid}",
                    "lon": round(centroid_lon - 0.001, 6),
                    "lat": centroid_lat,
                })

            zones_data.append({
                "zone_id": zid,
                "building_data": building_data,
                "substations": substations,
                "heat_sources": heat_sources,
                "storage_units": storage_units,
            })

        return zones_data if zones_data else None
    except Exception:
        return None


_DHW_TR_C = 60.0
_DHW_TL_WINTER_C = 5.0
_DHW_T_H = 24.0

# 制冷能力建筑集（2026-08-15 制冷闭环 b1）：commercial/public/industrial
# 全量，**无论采暖**——溴化锂集中供冷服务对象。口径与 forge
# ``_COOLING_BUILDING_TYPES`` 同集（composer 禁止 import thermanexus，
# 故本地镜像定义——变更必须两处同步）。本集同时驱动 ACH/SHGC 与
# 几何/内热三字段（volume_floor_area_ratio / envelope_floor_area_ratio /
# internal_gains_W_per_m2）的 zone 聚合——forge 侧仅消费（不动建集）。
_COOLING_BUILDING_TYPES: frozenset[str] = frozenset(
    {"commercial", "public", "industrial"}
)


def _compute_building_stats(
    buildings: pd.DataFrame,
    climate_zone: str,
    *,
    dhw_tr_C: float = _DHW_TR_C,
    dhw_tl_winter_C: float = _DHW_TL_WINTER_C,
    dhw_T_h: float = _DHW_T_H,
) -> dict[str, dict[str, float | None]]:
    """按 zone 聚合静态热指标（优化层预备：meta.json building_stats）。

    口径（spec §4.3）：
    - design_heat_load_kW = Σ floor_area × qf(building_type, era 节能等级) / 1000
      （qf 已含 5% 管网损失，不重复加；取附录 6-1 区间中值）
    - dhw_avg_load_kW = Σ 0.001163·persons·dhw_unit·(tr−tl)/T（T=dhw_T_h）
    - simultaneity_factor_kr：按 zone 总人数对附录 6-4 住宅表插值

    已知限制（spec 附录 6-2 按建筑类型 T）：
    - T=dhw_T_h 默认 24h 硬编码——住宅 24h 成立，但办公/商业应为 8~10h，
      商业/公共 zone 的时段平均负荷被低估 ~2.4–3×；调用方可用 dhw_T_h 覆盖
    - tl=5°C 固定（dhw_tl_winter_C），气候区查表为预留参数
      （climate_zone 保留作未来按气候区查表入参）

    ACH/SHGC 面积加权聚合（2026-08-15 制冷闭环 b1）：
    - 口径 = 面积加权均值 Σ(v_i·floor_i)/Σfloor_i，参与建筑 = 制冷能力集
      （``_COOLING_BUILDING_TYPES``——commercial/public/industrial 全量，
      无论采暖），与 forge 制冷集聚合同源同集
    - 键 ``zone_<id>`` 与其余字段同格式；zone 无制冷能力建筑 → ``None``
      （LP 冷却分支回退 archetype 值）
    - 退化建筑（footprint 1 m² 等）面积占比小，不主导聚合值
    - 缺列（旧 building_factory 产出无 ACH/SHGC）→ 两字段保持空 dict
      （下游按 None 回退，零影响）

    几何/内热面积加权聚合（2026-08-15 制冷闭环 b1 收官）：
    - 逐栋几何与 sim ``envelope_to_rc`` 同公式：体积 = footprint×height、
      围护面积 = wall+roof = 4√footprint·height + footprint（方形假设）
    - footprint 用 floor_area/n_floors 推导（同 sim composer_bridge 回退
      口径——gpkg 无 footprint 列，桥接按规则柱体 floor = footprint×n_floors
      反推；与 sim 逐栋同源同口径，闭环可比）
    - height 取 ``height_m`` 列（缺值 → 3.0，同 sim bridge ``_DEFAULTS``），
      缺列 → 3.0；clamp ≥ 1.0（同 sim ``max(height, 1.0)``）
    - ``volume_floor_area_ratio`` [m³/m²] = Σvolume_i/Σfloor_i、
      ``envelope_floor_area_ratio`` [m²/m²] = Σenvelope_i/Σfloor_i、
      ``internal_gains_W_per_m2`` [W/m²] = Σ(q_i·floor_i)/Σfloor_i
    - None 语义同 ACH/SHGC（zone 无制冷能力建筑 / 缺列）；消费方
      （``thermanexus.data.demand`` 冷却分支）单栋换算：比值 × archetype
      floor_area_m2
    """
    from composer.constants import (
        DHW_HOURLY_VARIATION_KR_TABLE,
        ERA_TO_ENERGY_LEVEL,
    )

    def kr_for(persons: float) -> float:
        if persons <= DHW_HOURLY_VARIATION_KR_TABLE[0][0]:
            return DHW_HOURLY_VARIATION_KR_TABLE[0][1]
        for (m1, k1), (m2, k2) in zip(
            DHW_HOURLY_VARIATION_KR_TABLE,
            DHW_HOURLY_VARIATION_KR_TABLE[1:],
            strict=False,
        ):
            if m1 < persons <= m2:
                t = (persons - m1) / (m2 - m1)
                return k1 + t * (k2 - k1)
        return DHW_HOURLY_VARIATION_KR_TABLE[-1][1]

    stats: dict[str, dict[str, float | None]] = {
        "design_heat_load_kW": {},
        "dhw_avg_load_kW": {},
        "persons": {},
        "heated_floor_area_m2": {},
        "simultaneity_factor_kr": {},
        # 2026-08-12 spec §3.3：蓄冷 zone 聚合（供 LP 消费）
        "zone_cold_storage_MWh": {},
        "zone_cold_storage_power_MW": {},
        # 2026-08-15 制冷闭环 b1：制冷能力建筑面积加权 ACH/SHGC（供 LP
        # 冷却需求覆盖 archetype——与 sim 逐栋 2R1C 同源数据）。None 语义：
        # zone 无制冷能力建筑 → None；缺列 → 空 dict（下游按 None 回退）。
        "ach_floor_area_weighted": {},
        "shgc_floor_area_weighted": {},
        # 2026-08-15 制冷闭环 b1 收官：几何/内热同模式聚合（供 LP 冷却
        # 分支覆盖 archetype 几何——与 ACH/SHGC 同数据源同口径）。None
        # 语义：zone 无制冷能力建筑 → None；缺列 → 空 dict（下游回退）。
        "volume_floor_area_ratio": {},
        "envelope_floor_area_ratio": {},
        "internal_gains_W_per_m2": {},
        # 2026-08-16 P1-1 供热口径：采暖集（is_heated）面积加权 ACH/SHGC/
        # 几何/内热——LP 供热需求与 sim 采暖子集同源同集（键 ``*_heated``，
        # None 语义同冷却集）。几何已按多层高度还原（见下方计算段注释）。
        "ach_floor_area_weighted_heated": {},
        "shgc_floor_area_weighted_heated": {},
        "volume_floor_area_ratio_heated": {},
        "envelope_floor_area_ratio_heated": {},
        "internal_gains_W_per_m2_heated": {},
        "u_wall_floor_area_weighted_heated": {},
    }

    # 蓄冷聚合——全建筑参与（制冷能力与供暖网无关，不经过 is_heated 过滤）；
    # 无蓄冷/缺列建筑贡献 0（None → 0）。
    if "cold_storage_capacity_MWh" in buildings.columns:
        cs_cap = (
            buildings["cold_storage_capacity_MWh"]
            .fillna(0.0)
            .to_numpy(dtype=float)
        )
    else:
        cs_cap = np.zeros(len(buildings), dtype=float)
    if "cold_storage_power_MW" in buildings.columns:
        cs_pw = buildings["cold_storage_power_MW"].fillna(0.0).to_numpy(dtype=float)
    else:
        cs_pw = np.zeros(len(buildings), dtype=float)
    zone_ids_all = buildings["zone_id"].astype(str).to_numpy()
    for zid in sorted(set(zone_ids_all), key=int):
        key = f"zone_{zid}"
        m = zone_ids_all == zid
        stats["zone_cold_storage_MWh"][key] = round(float(np.sum(cs_cap[m])), 3)
        stats["zone_cold_storage_power_MW"][key] = round(float(np.sum(cs_pw[m])), 3)

    # 制冷能力建筑面积加权 ACH/SHGC（2026-08-15 b1）。全建筑参与过滤
    # （不经过 is_heated——与蓄冷同规则）；无制冷能力建筑 zone → None。
    # 面积加权口径：Σ(v_i·floor_i)/Σfloor_i；NaN 行剔除（缺值建筑不参与）。
    # 采暖集变体 ``*_heated``（2026-08-16 P1-1）：is_heated 建筑面积加权
    # ——LP 供热需求与 sim 采暖子集同源同集；None 语义同冷却集。
    if "ACH" in buildings.columns and "SHGC" in buildings.columns:
        cooling_mask = (
            buildings["building_type"].astype(str).isin(_COOLING_BUILDING_TYPES)
        ).to_numpy(dtype=bool)
        if "is_heated" in buildings.columns:
            heated_mask = (
                buildings["is_heated"].fillna(True).astype(bool).to_numpy(dtype=bool)
            )
        else:
            heated_mask = np.ones(len(buildings), dtype=bool)
        ach_all = buildings["ACH"].to_numpy(dtype=float)
        shgc_all = buildings["SHGC"].to_numpy(dtype=float)
        floor_all = buildings["floor_area_m2"].to_numpy(dtype=float)
        valid = ~(np.isnan(ach_all) | np.isnan(shgc_all) | np.isnan(floor_all))
        for zid in sorted(set(zone_ids_all), key=int):
            key = f"zone_{zid}"
            m = (zone_ids_all == zid) & cooling_mask & valid
            if not np.any(m):
                stats["ach_floor_area_weighted"][key] = None
                stats["shgc_floor_area_weighted"][key] = None
            else:
                fl = floor_all[m]
                stats["ach_floor_area_weighted"][key] = round(
                    float(np.average(ach_all[m], weights=fl)), 4
                )
                stats["shgc_floor_area_weighted"][key] = round(
                    float(np.average(shgc_all[m], weights=fl)), 4
                )
            mh = (zone_ids_all == zid) & heated_mask & valid
            if not np.any(mh):
                stats["ach_floor_area_weighted_heated"][key] = None
                stats["shgc_floor_area_weighted_heated"][key] = None
            else:
                flh = floor_all[mh]
                stats["ach_floor_area_weighted_heated"][key] = round(
                    float(np.average(ach_all[mh], weights=flh)), 4
                )
                stats["shgc_floor_area_weighted_heated"][key] = round(
                    float(np.average(shgc_all[mh], weights=flh)), 4
                )

    # 几何/内热聚合（2026-08-15 b1 收官）——与 ACH/SHGC 同集同口径。
    # 逐栋几何与 sim envelope_to_rc 同公式：volume = footprint×height、
    # envelope = wall+roof = 4√footprint·height + footprint（方形假设）。
    # footprint 由 floor/n_floors 推导（sim composer_bridge 同回退口径——
    # gpkg 无 footprint 列）；height 取 height_m（缺值/缺列 → 3.0，同 sim
    # bridge _DEFAULTS），clamp ≥ 1.0。**多层高度还原（2026-08-16 P1-1，
    # 与 contracts.sim_spec.building_total_height_m 同规则）**：height_m ≤
    # 3.0（层高语义）且 n_floors > 1 → 总高 = 3.0 × n_floors——否则多层
    # 建筑被单层建模，墙面积/体积低估 n_floors×（LP 聚合与 sim 2R1C 必须
    # 同口径，供热闭环过热根因之一）。内热密度列 NaN 行剔除（缺值不参与）。
    # 仅需 n_floors/floor_area/height_m（均比 ACH/SHGC 更早存在的列）；
    # 缺 n_floors 列（旧产出）→ 三字段保持空 dict（下游按 None 回退
    # archetype，零影响）。
    if "n_floors" in buildings.columns and "floor_area_m2" in buildings.columns:
        geo_cooling_mask = (
            buildings["building_type"].astype(str).isin(_COOLING_BUILDING_TYPES)
        ).to_numpy(dtype=bool)
        floor_geo = np.maximum(
            buildings["floor_area_m2"].to_numpy(dtype=float), 0.0
        )
        nf = np.maximum(
            buildings["n_floors"].to_numpy(dtype=float), 1.0
        )
        foot = np.maximum(floor_geo / nf, 1.0)
        if "height_m" in buildings.columns:
            h_arr = np.nan_to_num(
                buildings["height_m"].to_numpy(dtype=float), nan=3.0
            )
        else:
            h_arr = np.full(len(buildings), 3.0)
        height = np.maximum(h_arr, 1.0)
        # 多层高度还原（与 sim envelope_to_rc 同规则——height_m ≤ 3.0 =
        # 层高语义 → 总高 = 3.0 × n_floors）
        height = np.where(
            (h_arr <= 3.0) & (nf > 1.0), 3.0 * nf, height
        )
        volume_all = foot * height
        envelope_all = 4.0 * np.sqrt(foot) * height + foot
        valid_geo = np.isfinite(volume_all) & np.isfinite(envelope_all)
        if "internal_gains_W_per_m2" in buildings.columns:
            ig_all = buildings["internal_gains_W_per_m2"].to_numpy(dtype=float)
            ig_valid = np.isfinite(ig_all) & ~np.isnan(ig_all)
        else:
            ig_all, ig_valid = None, None
        # 采暖集掩码（2026-08-16 P1-1 供热口径）：is_heated 建筑——LP 供热
        # 需求与 sim 采暖子集（emitter_UA > 0）同源同集。缺列 → 全量（旧
        # 产出回退，与 sim bridge is_heated 默认 True 同口径）。
        if "is_heated" in buildings.columns:
            heated_geo_mask = (
                buildings["is_heated"].fillna(True).astype(bool).to_numpy(dtype=bool)
            )
        else:
            heated_geo_mask = np.ones(len(buildings), dtype=bool)
        for zid in sorted(set(zone_ids_all), key=int):
            key = f"zone_{zid}"
            m = (zone_ids_all == zid) & geo_cooling_mask & valid_geo
            fl = floor_geo[m]
            if not np.any(m) or float(np.sum(fl)) <= 0.0:
                stats["volume_floor_area_ratio"][key] = None
                stats["envelope_floor_area_ratio"][key] = None
                stats["internal_gains_W_per_m2"][key] = None
            else:
                sum_fl = float(np.sum(fl))
                stats["volume_floor_area_ratio"][key] = round(
                    float(np.sum(volume_all[m]) / sum_fl), 4
                )
                stats["envelope_floor_area_ratio"][key] = round(
                    float(np.sum(envelope_all[m]) / sum_fl), 4
                )
                if ig_valid is not None and ig_all is not None:
                    fl_ig = fl[ig_valid[m]]
                    if np.any(ig_valid[m]) and float(np.sum(fl_ig)) > 0.0:
                        stats["internal_gains_W_per_m2"][key] = round(
                            float(np.average(ig_all[m & ig_valid], weights=fl_ig)), 2
                        )
                    else:
                        stats["internal_gains_W_per_m2"][key] = None
                else:
                    stats["internal_gains_W_per_m2"][key] = None
            # 采暖集几何/内热（2026-08-16 P1-1 供热口径——LP 供热需求与 sim
            # 采暖子集同源同集；键 ``*_heated``，None 语义同冷却集：zone 无
            # 采暖建筑 → None，LP 供热分支回退 archetype 值，旧场景零影响）
            mh = (zone_ids_all == zid) & heated_geo_mask & valid_geo
            flh = floor_geo[mh]
            if not np.any(mh) or float(np.sum(flh)) <= 0.0:
                stats["volume_floor_area_ratio_heated"][key] = None
                stats["envelope_floor_area_ratio_heated"][key] = None
                stats["internal_gains_W_per_m2_heated"][key] = None
                stats["u_wall_floor_area_weighted_heated"][key] = None
            else:
                sum_flh = float(np.sum(flh))
                stats["volume_floor_area_ratio_heated"][key] = round(
                    float(np.sum(volume_all[mh]) / sum_flh), 4
                )
                stats["envelope_floor_area_ratio_heated"][key] = round(
                    float(np.sum(envelope_all[mh]) / sum_flh), 4
                )
                if ig_valid is not None and ig_all is not None:
                    fl_ig_h = flh[ig_valid[mh]]
                    if np.any(ig_valid[mh]) and float(np.sum(fl_ig_h)) > 0.0:
                        stats["internal_gains_W_per_m2_heated"][key] = round(
                            float(np.average(ig_all[mh & ig_valid], weights=fl_ig_h)), 2
                        )
                    else:
                        stats["internal_gains_W_per_m2_heated"][key] = None
                else:
                    stats["internal_gains_W_per_m2_heated"][key] = None
                # U_wall 面积加权（2026-08-16 P1-1 供热口径：archetype
                # U_wall 0.5-1.0 vs 逐栋 0.44-0.48——需求 = loss−gain 两个
                # 大数之差，U 残差被放大数倍 → LP 过供 → 供热闭环日间过
                # 热。与 sim 逐栋同源同集）
                if "U_wall_W_per_m2K" in buildings.columns:
                    uw_all = buildings["U_wall_W_per_m2K"].to_numpy(dtype=float)
                    uw_valid = np.isfinite(uw_all)
                    m_uw = mh & uw_valid
                    fl_uw = floor_geo[m_uw]
                    if np.any(m_uw) and float(np.sum(fl_uw)) > 0.0:
                        stats["u_wall_floor_area_weighted_heated"][key] = round(
                            float(np.average(uw_all[m_uw], weights=fl_uw)), 4
                        )
                    else:
                        stats["u_wall_floor_area_weighted_heated"][key] = None
                else:
                    stats["u_wall_floor_area_weighted_heated"][key] = None

    heated = buildings[buildings["is_heated"]].copy()
    if len(heated) == 0:
        return stats

    # qf 查表向量化：era → 节能等级（未知 era 回退 no_retrofit 保守档）
    level_series = (
        heated["era"]
        .map(ERA_TO_ENERGY_LEVEL)
        .fillna("no_retrofit")
        .astype(str)
    )
    qf_lookup = _qf_lookup_table()
    qf_arr = np.array(
        [qf_lookup[(bt, lvl)] for bt, lvl in
         zip(heated["building_type"].astype(str), level_series, strict=True)],
        dtype=float,
    )
    floor_arr = heated["floor_area_m2"].to_numpy(dtype=float)
    zone_ids = heated["zone_id"].astype(str).to_numpy()

    for zid in sorted(set(zone_ids), key=int):
        key = f"zone_{zid}"
        m = zone_ids == zid
        floor_z = floor_arr[m]
        qf_z = qf_arr[m]
        stats["design_heat_load_kW"][key] = round(
            float(np.sum(qf_z * floor_z) / 1000.0), 2
        )
        stats["heated_floor_area_m2"][key] = round(float(np.sum(floor_z)), 2)

        sub = heated[m]
        persons = sub["persons"].astype(float).sum()
        stats["persons"][key] = round(float(persons), 0)
        stats["simultaneity_factor_kr"][key] = round(kr_for(persons), 3)

        dhw_rows = sub[sub["has_dhw"]]
        if len(dhw_rows) > 0:
            per = (
                dhw_rows["persons"].astype(float)
                * dhw_rows["dhw_unit_L_per_person_day"].astype(float)
                * (dhw_tr_C - dhw_tl_winter_C)
                * 0.001163
                / dhw_T_h
            )
            stats["dhw_avg_load_kW"][key] = round(float(per.sum()), 3)
        else:
            stats["dhw_avg_load_kW"][key] = 0.0

    return stats


def _qf_lookup_table() -> dict[tuple[str, str], float]:
    """qf 查表（type, 节能等级）→ W/m²——与 _compute_building_stats 同源。"""
    from composer.constants import QF_BY_TYPE_W_PER_M2

    return {
        (bt, lvl): QF_BY_TYPE_W_PER_M2[bt][lvl]
        for bt in QF_BY_TYPE_W_PER_M2
        for lvl in ("no_retrofit", "step2", "step3")
    }


def _building_design_heat_load_kW(  # noqa: N802 — 数组名与 meta building_stats 键一致（领域单位记号）
    buildings: pd.DataFrame,
) -> np.ndarray:
    """逐栋设计热负荷 [kW]——qf(附录6-1) × 面积 / 1000，非 heated 为 0。"""
    from composer.constants import ERA_TO_ENERGY_LEVEL

    lookup = _qf_lookup_table()
    levels = (
        buildings["era"].map(ERA_TO_ENERGY_LEVEL).fillna("no_retrofit").astype(str)
    )
    qf_arr = np.array(
        [
            lookup[(bt, lvl)]
            for bt, lvl in zip(
                buildings["building_type"].astype(str), levels, strict=True
            )
        ],
        dtype=float,
    )
    load: np.ndarray = (
        qf_arr * buildings["floor_area_m2"].to_numpy(dtype=float) / 1000.0
    )
    load[~buildings["is_heated"].to_numpy(dtype=bool)] = 0.0
    return load.astype(np.float32)


def _building_dhw_avg_load_kW(  # noqa: N802 — 数组名与 meta building_stats 键一致（领域单位记号）
    buildings: pd.DataFrame,
) -> np.ndarray:
    """逐栋 DHW 平均负荷 [kW]——0.001163·persons·unit·(tr−tl)/T，heated 且 has_dhw。"""
    persons = np.nan_to_num(buildings["persons"].to_numpy(dtype=float), nan=0.0)
    unit = np.nan_to_num(
        buildings["dhw_unit_L_per_person_day"].to_numpy(dtype=float), nan=0.0
    )
    heated = buildings["is_heated"].to_numpy(dtype=bool)
    has_dhw = buildings["has_dhw"].fillna(False).to_numpy(dtype=bool)
    load = np.zeros(len(buildings), dtype=float)
    mask = heated & has_dhw
    load[mask] = (
        0.001163 * persons[mask] * unit[mask]
        * (_DHW_TR_C - _DHW_TL_WINTER_C)
        / _DHW_T_H
    )
    return load.astype(np.float32)


def _building_persons(buildings: pd.DataFrame) -> np.ndarray:
    """逐栋人数——NaN → 0，非 heated 为 0（与 stats heated-only 口径一致）。"""
    persons: np.ndarray = np.nan_to_num(
        buildings["persons"].to_numpy(dtype=float), nan=0.0
    )
    persons[~buildings["is_heated"].to_numpy(dtype=bool)] = 0.0
    return persons.astype(np.float32)


def _write_matrices(
    out_dir: str,
    city: str,
    buildings: gpd.GeoDataFrame,
    *,
    rng: np.random.Generator | None = None,
) -> None:
    """Extract arrays from buildings GeoDataFrame and write .npz."""
    centroids = np.column_stack([
        buildings["centroid_lon"].values,
        buildings["centroid_lat"].values,
    ]).astype(np.float32)

    if "building_type_idx" in buildings.columns and "era_idx" in buildings.columns:
        archetype_idx = np.column_stack([
            buildings["building_type_idx"].values,
            buildings["era_idx"].values,
        ]).astype(np.int8)
    else:
        type_map = {"residential": 0, "commercial": 1, "industrial": 2, "public": 3}
        era_map = {"pre-1980": 0, "1980-2000": 1, "2001-2015": 2, "post-2015": 3}
        types = [type_map.get(t, 0) for t in buildings["building_type"]]
        eras = [era_map.get(e, 0) for e in buildings["era"]]
        archetype_idx = np.column_stack([types, eras]).astype(np.int8)

    floor_area = buildings["floor_area_m2"].values.astype(np.float32)
    footprint_area = buildings["footprint_area_m2"].values.astype(np.float32)
    is_heated = buildings["is_heated"].values.astype(bool)
    zone_id = buildings["zone_id"].values.astype(np.int32)

    # Hierarchy labels (station = atomic, super_zone = LP unit).  Absent for
    # legacy composes — fall back to 0 (single unit) so the array is always
    # written and downstream consumers can rely on its presence.
    station_id = buildings.get("station_id")
    if station_id is not None:
        station_id_arr = station_id.values.astype(np.int32)
    else:
        station_id_arr = np.zeros(len(buildings), dtype=np.int32)
    super_zone_id = buildings.get("super_zone_id")
    if super_zone_id is not None:
        super_zone_id_arr = super_zone_id.values.astype(np.int32)
    else:
        super_zone_id_arr = np.zeros(len(buildings), dtype=np.int32)

    # Optional connector mapping columns (may be absent if connector failed)
    dnode_col = buildings.get("demand_node_id")
    demand_node_id = _maybe_get(dnode_col, np.int32)
    rseg_col = buildings.get("road_segment_id")
    road_segment_id = _maybe_get(rseg_col, np.int32)
    falong_col = buildings.get("fraction_along")
    fraction_along = _maybe_get(falong_col, np.float32)

    design_heat_load_kW = _building_design_heat_load_kW(buildings)
    dhw_avg_load_kW = _building_dhw_avg_load_kW(buildings)
    persons = _building_persons(buildings)

    write_matrices(
        out_dir, city,
        centroids=centroids,
        archetype_idx=archetype_idx,
        floor_area=floor_area,
        footprint_area=footprint_area,
        is_heated=is_heated,
        zone_id=zone_id,
        station_id=station_id_arr,
        super_zone_id=super_zone_id_arr,
        demand_node_id=demand_node_id,
        road_segment_id=road_segment_id,
        fraction_along=fraction_along,
        design_heat_load_kW=design_heat_load_kW,
        dhw_avg_load_kW=dhw_avg_load_kW,
        persons=persons,
    )


# =============================================================================
# Public API
# =============================================================================

logger = logging.getLogger(__name__)


def is_city_composed(city: str, out_dir: str = "data/composed/city") -> bool:
    """Return True if *city* already has complete compose output.

    Completeness = ``{city}.gpkg``, ``{city}_meta.json`` and ``{city}.npz``
    all exist and are non-empty.  The npz (numeric matrices) is required by
    forge (``ScenarioModel``) and ``legacy_generator`` — a city without it
    cannot enter the planning pipeline, so it must not count as composed.
    This is deliberately seed-agnostic: compose outputs are identified by
    city name, and ``--force`` opts into regeneration.

    Note: we deliberately do NOT match on ``random_seed``.  The default seed
    uses ``hash(city)``, which is randomized per Python process
    (PYTHONHASHSEED), so a cross-process seed match would never succeed and
    skip would never trigger.
    """
    city_dir = Path(out_dir) / city
    gpkg = city_dir / f"{city}.gpkg"
    meta = city_dir / f"{city}_meta.json"
    npz = city_dir / f"{city}.npz"
    if not (gpkg.exists() and meta.exists() and npz.exists()):
        return False
    # Require non-empty files (a zero-byte meta.json is a failed/incomplete run)
    return (
        gpkg.stat().st_size > 0
        and meta.stat().st_size > 0
        and npz.stat().st_size > 0
    )


def rebuild_cities_json(out_dir: str = "data/composed/city") -> int:
    """Scan *out_dir* and regenerate ``cities.json`` from scratch.

    Unlike the per-city append in :func:`compose_city`, this reads every
    ``*_meta.json`` it finds, so the index stays consistent even when cities
    are composed in separate runs.  Returns the number of cities indexed.
    """
    base = Path(out_dir).parent
    cities_json = base / "cities.json"
    index: list[dict[str, Any]] = []
    # Scan ``{out_dir}/{city}/{city}_meta.json`` for each immediate subdirectory
    out_path = Path(out_dir)
    if out_path.exists():
        for child in sorted(out_path.iterdir()):
            meta = child / f"{child.name}_meta.json"
            if (child.is_dir() and meta.exists()):
                try:
                    m = json.loads(meta.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    continue
                # demographics is a nested object (see meta_writer.write_meta)
                demo = m.get("demographics") or {}
                pop = demo.get("population_total")
                heat = demo.get("heating_area_10k_m2")
                index.append({
                    "name": m.get("city", child.name),
                    "populationWan": round((pop or 0) / 10_000.0, 1),
                    "totalFloorAreaWanM2": round(heat or 0.0, 0),
                    "tileCount": m.get("n_buildings") or 0,
                })
    cities_json.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(index)


def compose_city(
    city: str,
    *,
    seed: int | None = None,
    force: bool = False,
    out_dir: str = "data/composed/city",
    pbf_dir: str = "data/processed/osm",
    gba_dir: str = "data/external/gba",
    cnki_db: str = "data/processed/statistical-data-cnki.db",
    xauat_db: str = "data/processed/buildingdata-xauat.db",
    max_zones: int | None = None,
    virtual: VirtualCityData | None = None,
) -> list[str]:
    """Full composition pipeline for one city.

    Steps
    -----
    1. Read building data from GBA (falls back to OSM if unavailable);
       read roads and land-use from OSM.
    2. Extract demographics from CNKI database.
    3. Match nearest xauat weather station.
    4. Derive energy prices from provincial benchmarks.
    5. Generate enriched building stock.
    6. OPTICS spatial partitioning → per-building zone_id.
    7. Connect buildings to roads → demand nodes + branch pipes.
    8. Delaunay pipe candidates between zone centroids.
    9. Run validation checks.
    10. Write numeric matrices (.npz).
    11. Write spatial layers to GeoPackage (incl. zone_id, pipe_candidates).
    12. Write non-spatial metadata to JSON (incl. zone_partition summary).

    Parameters
    ----------
    city : str
        City name in Chinese, e.g. ``"西安"``.
    seed : int or None
        Random seed for reproducibility.  Defaults to ``hash(city) % 2**32``.
    force : bool
        Re-run even if a matching compose already exists (determined by
        :func:`is_city_composed`).  Defaults to skip when outputs are valid.
    out_dir : str
        Base output directory (e.g. ``"data/composed/city"``).
    pbf_dir : str
        Directory containing ``.osm.pbf`` files.
    gba_dir : str
        Root directory of downloaded GBA data (e.g. ``"data/external/gba"``).
    cnki_db : str
        Path to ``statistical-data-cnki.db``.
    xauat_db : str
        Path to ``buildingdata-xauat.db``.
    max_zones : int or None
        Override the dynamic zone-count cap.  When ``None`` (default),
        uses :func:`recommended_max_zones(n_buildings)` so the cap scales
        with city size.  Set to a specific integer to force a fixed cap —
        useful for zone-count sweep experiments.

    Returns
    -------
    list[str]
        Validation warning strings.  Empty list means all checks passed.
        Errors are caught and returned as warnings — this function never
        raises.
    """
    warnings: list[str] = []
    t_start = time.perf_counter()

    # ---- Seed ---------------------------------------------------------------
    if seed is None:
        seed = hash(city) % 2**32
    rng = np.random.default_rng(seed)

    # ---- Skip if already composed (unless --force) --------------------------
    if not force and is_city_composed(city, out_dir=out_dir):
        print(
            f"\n=== SKIP {city}: already composed (seed={seed}). "
            f"Use --force to regenerate. ===",
            file=sys.stderr,
        )
        return warnings

    print(f"\n=== Composing {city} ===", file=sys.stderr)

    # ---- Step 1: Read buildings (GBA) + roads/landuse (OSM) -----------------
    osm_buildings = None
    if virtual is not None:
        # Virtual city path: use injected in-memory data (no file I/O)
        buildings_raw = virtual.buildings_raw
        roads = virtual.roads
        landuse = virtual.landuse
        using_gba = virtual.using_gba
        # ProceduralCityData: pre-sampled building types bypass tag inference
        pre_sampled_types = virtual.pre_sampled_types if hasattr(virtual, "pre_sampled_types") else None
        n_bld_raw = len(buildings_raw)
        n_roads = len(roads)
        n_landuse = len(landuse)
        _print_step(1, 12, f"Virtual city: {city}")
        _print_done(
            0.0,
            f"{n_bld_raw:,} buildings, {n_roads:,} roads, {n_landuse:,} landuse",
        )
    else:
        pinyin = CITY_TO_PINYIN.get(city)
        if pinyin is None:
            msg = f"City '{city}' not in CITY_TO_PINYIN mapping"
            warnings.append(msg)
            print(f"SKIPPED: {msg}", file=sys.stderr)
            return warnings

        pbf_path = Path(pbf_dir) / f"{pinyin}.osm.pbf"
        if not pbf_path.exists():
            msg = f"OSM PBF file not found: {pbf_path}"
            warnings.append(msg)
            print(f"SKIPPED: {msg}", file=sys.stderr)
            return warnings

        # Try GBA first for buildings
        _print_step(1, 12, "Reading building data from GBA")
        t_step = time.perf_counter()

        using_gba = False
        osm_buildings = None
        try:
            bbox = CITY_BBOX.get(city)
            buildings_raw = read_gba_buildings(city, gba_dir=gba_dir, bbox=bbox)
        except Exception as exc:
            # GBA raised an unexpected error — treat as unavailable
            buildings_raw = None
            print(f"GBA lookup error: {exc}", file=sys.stderr)

        if buildings_raw is not None and len(buildings_raw) > 0:
            using_gba = True
            n_bld_raw = len(buildings_raw)
            n_height = int(buildings_raw["n_floors"].notna().sum())
            pct_height = 100.0 * n_height / n_bld_raw if n_bld_raw > 0 else 0.0
            _print_done(
                time.perf_counter() - t_step,
                f"{n_bld_raw:,} buildings ({pct_height:.1f}% with height)",
            )

            # Read roads and landuse from OSM (keep buildings for tag transfer)
            _print_step(1, 12, "Reading road/landuse from OSM")
            t_step = time.perf_counter()
            try:
                osm_buildings, roads, landuse = read_city(str(pbf_path))
            except Exception as exc:
                msg = f"Failed to read OSM data: {exc}"
                warnings.append(msg)
                _print_done(time.perf_counter() - t_step, f"ERROR: {exc}")
                return warnings
            n_roads = len(roads)
            n_landuse = len(landuse)
            _print_done(
                time.perf_counter() - t_step,
                f"{n_roads:,} roads, {n_landuse:,} landuse",
            )
        else:
            # GBA not available — fall back to OSM for everything
            _print_step(1, 12, "GBA data not found, falling back to OSM")
            t_step = time.perf_counter()
            try:
                buildings_raw, roads, landuse = read_city(str(pbf_path))
            except Exception as exc:
                msg = f"Failed to read OSM data: {exc}"
                warnings.append(msg)
                _print_done(time.perf_counter() - t_step, f"ERROR: {exc}")
                return warnings

            n_bld_raw = len(buildings_raw)
            n_roads = len(roads)
            n_landuse = len(landuse)
            _print_done(
                time.perf_counter() - t_step,
                f"{n_bld_raw:,} buildings",
            )

    # ---- Step 2: Extract demographics ---------------------------------------
    if virtual is not None and virtual.demographics is not None:
        demographics = virtual.demographics
        _print_step(2, 12, "Virtual demographics")
        pop_str = (
            f"{demographics.population_total:,.0f}"
            if demographics.population_total is not None
            else "N/A"
        )
        heat_str = (
            f"{demographics.heating_area_10k_m2:,.0f} 万m² heating"
            if demographics.heating_area_10k_m2 is not None
            else "heating area N/A"
        )
        _print_done(0.0, f"{pop_str} population, {heat_str}")
    else:
        _print_step(2, 12, "Extracting demographics")
        t_step = time.perf_counter()

        if not Path(cnki_db).exists():
            msg = f"CNKI database not found: {cnki_db}"
            warnings.append(msg)
            _print_done(time.perf_counter() - t_step, f"WARNING: {msg}")
            # Continue with empty demographics — downstream steps degrade gracefully.
            demographics = extract_demographics(city, cnki_db)
        else:
            try:
                demographics = extract_demographics(city, cnki_db)
            except Exception as exc:
                msg = f"Failed to extract demographics: {exc}"
                warnings.append(msg)
                _print_done(time.perf_counter() - t_step, f"ERROR: {exc}")
                return warnings

        pop_str = (
            f"{demographics.population_total:,.0f}"
            if demographics.population_total is not None
            else "N/A"
        )
        heat_str = (
            f"{demographics.heating_area_10k_m2:,.0f} 万m² heating"
            if demographics.heating_area_10k_m2 is not None
            else "heating area N/A"
        )
        _print_done(
            time.perf_counter() - t_step,
            f"{pop_str} population, {heat_str}",
        )

    # ---- Step 3: Match weather station --------------------------------------
    if virtual is not None and virtual.weather is not None:
        weather = virtual.weather
        _print_step(3, 12, "Virtual weather")
        _print_done(
            0.0,
            f"{weather.station_name} ({weather.climate_zone}), "
            f"typical_year={'yes' if weather.typical_year_288h is not None else 'no'}",
        )
    else:
        _print_step(3, 12, "Matching weather station")
        t_step = time.perf_counter()

        coords = CITY_COORDS.get(city)
        if coords is None:
            msg = f"City '{city}' not in CITY_COORDS mapping"
            warnings.append(msg)
            _print_done(time.perf_counter() - t_step, f"SKIPPED: {msg}")
            return warnings

        lon, lat = coords

        if not Path(xauat_db).exists():
            msg = f"xauat database not found: {xauat_db}"
            warnings.append(msg)
            _print_done(time.perf_counter() - t_step, f"WARNING: {msg}")
            return warnings

        try:
            weather = find_station(city, lon, lat, xauat_db)
        except Exception as exc:
            msg = f"Failed to find weather station: {exc}"
            warnings.append(msg)
            _print_done(time.perf_counter() - t_step, f"ERROR: {exc}")
            return warnings

        _print_done(
            time.perf_counter() - t_step,
            f"{weather.station_name}({weather.station_id}), {weather.distance_km} km",
        )

    # ---- Step 4: Derive energy prices ---------------------------------------
    _print_step(4, 12, "Deriving energy prices")
    t_step = time.perf_counter()

    province = demographics.province or ""
    try:
        prices = derive_prices(city, province, demographics)
    except Exception as exc:
        msg = f"Failed to derive prices: {exc}"
        warnings.append(msg)
        _print_done(time.perf_counter() - t_step, f"ERROR: {exc}")
        return warnings

    _print_done(
        time.perf_counter() - t_step,
        f"flat={prices.electricity_flat:.0f} CNY/MWh, TOU ratio={prices.electricity_tou_ratio}",
    )

    # ---- Step 5: Generate building attributes --------------------------------
    _print_step(5, 12, "Generating building attributes")
    t_step = time.perf_counter()

    climate_zone = weather.climate_zone or "2"
    # Procedural-city data (ProceduralCityData subclass) carries a Stage 4
    # land_use_raster + transform; plain VirtualCityData lacks these attrs,
    # so getattr falls back to None and the raster path is skipped.
    land_use_raster = getattr(virtual, "land_use_raster", None)
    raster_transform = getattr(virtual, "transform", None)
    try:
        buildings = generate_buildings(
            buildings_raw,
            landuse,
            demographics,
            climate_zone,
            rng,
            using_gba=using_gba,
            osm_buildings_gdf=osm_buildings,
            pre_sampled_types=virtual.pre_sampled_types if virtual else None,
            land_use_raster=land_use_raster,
            raster_transform=raster_transform,
        )
    except Exception as exc:
        msg = f"Failed to generate buildings: {exc}"
        warnings.append(msg)
        _print_done(time.perf_counter() - t_step, f"ERROR: {exc}")
        return warnings

    n_buildings = len(buildings)
    _print_done(
        time.perf_counter() - t_step,
        f"{n_buildings:,} buildings",
    )

    # ---- Step 5.5: 退化建筑清洗（footprint 过滤 + 小建筑合并）-------------
    # 2026-08-15 制冷闭环验收根因：GBA 数据含病态建筑（极小 footprint /
    # 高宽比超标"柱子"），sim 侧热容 ∝ footprint×height → 极端温度响应。
    # 从源头清洗——噪声删除、小/柱状建筑并入最近主建筑（面积/体积守恒）。
    # 降级语义：失败仅告警并保留原 buildings，不阻断 compose（n_buildings
    # 只在成功时更新）。
    n_before = n_buildings
    try:
        buildings = consolidate_small_buildings(buildings)
        n_buildings = len(buildings)
        _print_done(
            0.0,
            f"{n_before:,} → {n_buildings:,} buildings (consolidated)",
        )
    except Exception as exc:
        msg = f"Failed to consolidate small buildings: {exc}"
        warnings.append(msg)
        _print_done(
            0.0,
            f"ERROR: {exc} (keep original {n_buildings:,} buildings)",
        )

    # ---- Steps 6–12: use dynamic step_index / total_steps --------------------
    total_steps = 12

    # ---- Step 6: OPTICS spatial partitioning --------------------------------
    step_index = 6
    _print_step(step_index, total_steps, "OPTICS spatial partitioning")
    step_index += 1
    t_step = time.perf_counter()

    n_zones = 1
    n_stations = 1
    n_super_zones = 1
    zone_partition: dict[str, object] | None = None
    station_partition: dict[str, object] | None = None
    super_zone_partition: dict[str, object] | None = None
    utm_crs = None
    zone_labels = np.zeros(n_buildings, dtype=int)
    station_labels = np.zeros(n_buildings, dtype=int)
    super_zone_labels = np.zeros(n_buildings, dtype=int)
    # Urban-center coordinates for zone classification (城郊结构).
    # 虚拟城市多中心生成产物（center_lons/lats）；真实城市无此数据 → 空。
    center_lons = np.array([])
    center_lats = np.array([])
    if virtual is not None and len(virtual.center_lons) > 0:
        center_lons = virtual.center_lons
        center_lats = virtual.center_lats
    try:
        centroid_lon = buildings["centroid_lon"].to_numpy(dtype=float)
        centroid_lat = buildings["centroid_lat"].to_numpy(dtype=float)
        utm_crs = _infer_utm_crs(centroid_lon, centroid_lat)
        xs, ys = _project_to_utm(centroid_lon, centroid_lat)

        # ---- Step 6a: Station level (atomic unit, ~200 buildings) ------------
        # OPTICS at the station scale produces many micro-stations — merge down
        # to a tractable cap that scales with city size.
        station_labels = partition_stations(centroid_lon, centroid_lat)
        station_labels = merge_small_stations(
            station_labels, xs, ys,
            max_stations=recommended_max_stations(n_buildings),
        )
        n_stations = int(station_labels.max()) + 1
        buildings["station_id"] = station_labels.astype(int)

        # ---- Step 6b: Zone level (planning unit, ~2000 buildings) ------------
        # Aggregate station centroids into zones via OPTICS (~10 stations/zone).
        zone_labels = aggregate_stations_to_zones(
            station_labels, centroid_lon, centroid_lat,
        )
        n_zones = int(zone_labels.max()) + 1
        buildings["zone_id"] = zone_labels.astype(int)

        # ---- Step 6c: Super-Zone level (LP unit, ~10000 buildings) ----------
        # Aggregate zone centroids into super-zones via OPTICS (~7 zones/super).
        super_zone_labels = aggregate_zones_to_super_zones(
            zone_labels, centroid_lon, centroid_lat,
        )
        n_super_zones = int(super_zone_labels.max()) + 1
        buildings["super_zone_id"] = super_zone_labels.astype(int)

        # 城郊分类：距最近中心 < urban_distance_km → 城市（有气），否则乡村
        zone_gas_available = classify_zones_urban_rural(
            zone_labels, centroid_lon, centroid_lat,
            center_lons, center_lats,
        )
        station_partition = {
            "n_stations": n_stations,
            "method": "OPTICS+merge",
            "buildings_per_station_target": 200,
        }
        zone_partition = {
            "n_zones": n_zones,
            "method": "station-centroid OPTICS",
            "stations_per_zone_target": 10,
            "n_urban": sum(1 for v in zone_gas_available.values() if v),
            "n_rural": sum(1 for v in zone_gas_available.values() if not v),
        }
        super_zone_partition = {
            "n_super_zones": n_super_zones,
            "method": "zone-centroid OPTICS",
            "zones_per_super_zone_target": 7,
        }
    except Exception as exc:
        msg = f"Zone partitioning failed: {exc} — falling back to single zone"
        warnings.append(msg)
        logger.warning(msg)
        station_labels = np.zeros(n_buildings, dtype=int)
        zone_labels = np.zeros(n_buildings, dtype=int)
        super_zone_labels = np.zeros(n_buildings, dtype=int)
        buildings["station_id"] = 0
        buildings["zone_id"] = 0
        buildings["super_zone_id"] = 0
        station_partition = {"n_stations": 1, "error": str(exc), "method": "fallback"}
        zone_partition = {"n_zones": 1, "error": str(exc), "method": "fallback"}
        super_zone_partition = {
            "n_super_zones": 1, "error": str(exc), "method": "fallback",
        }

    _print_done(
        time.perf_counter() - t_step,
        f"{n_stations} stations, {n_zones} zones, {n_super_zones} super-zones",
    )

    # ---- Step 7: Connect buildings to roads ---------------------------------
    _print_step(step_index, total_steps, "Connecting buildings to road network")
    step_index += 1
    t_step = time.perf_counter()

    demand_nodes_gdf = None
    branch_pipes_gdf = None
    try:
        demand_nodes_gdf, branch_pipes_gdf = connect_buildings_to_roads(
            buildings, roads,
        )
        warnings.append(
            f"Connector: {len(demand_nodes_gdf)} demand nodes, "
            f"{len(branch_pipes_gdf)} branch pipes"
        )
        connector_warnings = validate_connector(
            demand_nodes_gdf, branch_pipes_gdf,
            zones=n_zones,
        )
        warnings.extend(connector_warnings)
        _print_done(
            time.perf_counter() - t_step,
            f" ({len(demand_nodes_gdf)} nodes, {len(branch_pipes_gdf)} pipes)",
        )
    except Exception as exc:
        warnings.append(f"Connector failed: {exc}")
        demand_nodes_gdf = None
        branch_pipes_gdf = None
        _print_done(time.perf_counter() - t_step, " FAILED")

    # ---- Step 8: Delaunay pipe candidates -----------------------------------
    # Primary network: Delaunay triangulation of zone centroids (planning
    # unit).  Zone-level edges are what the investment LP consumes
    # (MultiZoneBuilder._build_pipes filters by zone_id).  Station-level
    # physical detail is captured separately by the secondary network
    # (intra-zone planning, Step 10).
    _print_step(step_index, total_steps, "Delaunay pipe candidates")
    step_index += 1
    t_step = time.perf_counter()

    pipe_candidates_gdf = None
    try:
        if n_zones > 1:
            xs, ys = _project_to_utm(centroid_lon, centroid_lat)
            # zone_centroids indexes by sorted(unique zone_labels); capture the
            # index→zone_id mapping so non-contiguous labels (merged zones)
            # still produce from_zone/to_zone that match scenario zone IDs.
            zone_ids_unique = sorted(set(zone_labels))
            cx, cy = zone_centroids(xs, ys, zone_labels)
        else:
            raise RuntimeError("single zone — no inter-zone pipes needed")
        # utm_crs is only None when _infer_utm_crs raised (single-zone path
        # already exited above) — narrow for mypy.
        assert utm_crs is not None
        raw = generate_pipe_candidates(
            cx, cy, utm_crs=utm_crs, level="zone",
        )
        if raw:
            pipe_candidates_gdf = gpd.GeoDataFrame(
                {
                    "from_zone": [zone_ids_unique[a] for a, _, _, _ in raw],
                    "to_zone": [zone_ids_unique[b] for _, b, _, _ in raw],
                    "length_m": [L for _, _, L, _ in raw],
                },
                geometry=[geom for _, _, _, geom in raw],
                crs="EPSG:4326",
            )
    except Exception as exc:
        msg = f"Delaunay pipe candidates failed: {exc}"
        warnings.append(msg)
        logger.warning(msg)
        pipe_candidates_gdf = None

    _print_done(
        time.perf_counter() - t_step,
        f"{len(pipe_candidates_gdf) if pipe_candidates_gdf is not None else 0} candidates",
    )

    # ---- Step 9: Run validation ----------------------------------------------
    _print_step(step_index, total_steps, "Running validation")
    step_index += 1
    t_step = time.perf_counter()

    try:
        bld_warnings = validate(buildings, demographics)
    except Exception as exc:
        bld_warnings = [f"Building validation crashed: {exc}"]

    try:
        wth_warnings = validate_weather(weather)
    except Exception as exc:
        wth_warnings = [f"Weather validation crashed: {exc}"]

    all_warnings = bld_warnings + wth_warnings
    warnings.extend(all_warnings)

    _print_done(
        time.perf_counter() - t_step,
        f"{len(all_warnings)} warnings",
    )

    # ---- Step 10: Write numeric matrices (.npz) -----------------------------
    _print_step(step_index, total_steps, "Writing numeric matrices (.npz)")
    step_index += 1
    t_step = time.perf_counter()
    try:
        _write_matrices(out_dir, city, buildings, rng=rng)
    except Exception as exc:
        # npz 是 forge/legacy_generator 的硬依赖——静默降级会让城市
        # "看似 composed" 却无法进入规划管线（is_city_composed 已查 npz）。
        _print_done(time.perf_counter() - t_step, " FAILED")
        raise RuntimeError(f"Matrix writer failed: {exc}") from exc
    _print_done(time.perf_counter() - t_step)

    # ---- Step 11: Write spatial data -----------------------------------------
    _print_step(step_index, total_steps, "Writing spatial data")
    step_index += 1
    t_step = time.perf_counter()

    try:
        gpkg_path = write_spatial(
            out_dir, city, buildings, roads, landuse,
            pipe_candidates=pipe_candidates_gdf,
            demand_nodes=demand_nodes_gdf,
            branch_pipes=branch_pipes_gdf,
        )
    except Exception as exc:
        msg = f"Failed to write spatial data: {exc}"
        warnings.append(msg)
        _print_done(time.perf_counter() - t_step, f"ERROR: {exc}")
        return warnings

    _print_done(
        time.perf_counter() - t_step,
        str(gpkg_path),
    )

    # ---- Step 12: Write metadata ----------------------------------------------
    _print_step(step_index, total_steps, "Writing metadata")
    t_step = time.perf_counter()

    try:
        # Build SystemParams from GB 50736 archetype table
        from composer.constants import GB50736_TABLE

        archetype_table: dict[str, dict[str, Any]] = {}
        for zone, eras in GB50736_TABLE.items():
            for era, btypes in eras.items():
                for btype, params in btypes.items():
                    key = f"{btype}/{era}"
                    if key not in archetype_table:
                        archetype_table[key] = {}
                    archetype_table[key][f"zone_{zone}"] = {
                        "U_wall": params["U_wall"],
                        "U_roof": params["U_roof"],
                        "SHGC": params["SHGC"],
                        "ACH": params["ACH"],
                    }

        system_params = SystemParams(
            supply_temp_C=95.0,
            return_temp_C=70.0,
            roughness_mm=0.5,
            archetype_table=archetype_table,
            climate_zone_labels={1: "严寒", 2: "寒冷", 3: "夏热冬冷", 4: "夏热冬暖", 5: "温和"},
        )

        n_demand_nodes_val = len(demand_nodes_gdf) if demand_nodes_gdf is not None else 0
        n_branch_pipes_val = len(branch_pipes_gdf) if branch_pipes_gdf is not None else 0

        zone_stats = _compute_zone_stats(
            buildings, n_zones,
            zone_gas_available=zone_gas_available if n_zones > 1 else None,
        )
        building_stats = _compute_building_stats(buildings, climate_zone)
        zones_data = _compute_zones_data(
            buildings, n_zones, zone_labels, utm_crs,
        )
        meta_path = write_meta(
            out_dir=out_dir,
            city=city,
            weather=weather,
            prices=prices,
            demographics=demographics,
            warnings=warnings,
            random_seed=seed,
            climate_zone=climate_zone,
            station_id=weather.station_id,
            center_lat=weather.center_lat,
            center_lon=weather.center_lon,
            n_buildings=n_buildings,
            n_roads=n_roads,
            n_landuse=n_landuse,
            zone_partition=zone_partition,
            station_partition=station_partition,
            super_zone_partition=super_zone_partition,
            zone_stats=zone_stats,
            zones=zones_data,
            system_params=system_params,
            building_stats=building_stats,
            n_demand_nodes=n_demand_nodes_val,
            n_branch_pipes=n_branch_pipes_val,
        )
    except Exception as exc:
        msg = f"Failed to write metadata: {exc}"
        warnings.append(msg)
        _print_done(time.perf_counter() - t_step, f"ERROR: {exc}")
        return warnings

    _print_done(
        time.perf_counter() - t_step,
        str(meta_path),
    )

    # legacy 摘要保留：compose --force 重跑会重写 meta.json——若 legacy
    # 文件存在，把 legacy_network 字段补回（composer legacy 命令同样写入，
    # 幂等；无 legacy 文件时不动 meta）。
    from composer.legacy_generator import write_legacy_meta_summary

    write_legacy_meta_summary(out_dir, city)

    # ---- Update cities.json index ------------------------------------------
    cities_json = Path(out_dir).parent / "cities.json"
    pop_10k = (demographics.population_total or 0) / 10_000.0
    heat_10k = demographics.heating_area_10k_m2 or 0.0
    entry = {
        "name": city,
        "populationWan": round(pop_10k, 1),
        "totalFloorAreaWanM2": round(heat_10k, 0),
        "tileCount": n_buildings,
    }
    if cities_json.exists():
        try:
            index = json.loads(cities_json.read_text())
        except (json.JSONDecodeError, OSError):
            index = []
    else:
        index = []
    # Replace or append
    replaced = False
    for i, e in enumerate(index):
        if e.get("name") == city:
            index[i] = entry
            replaced = True
            break
    if not replaced:
        index.append(entry)
    cities_json.write_text(json.dumps(index, ensure_ascii=False, indent=2))

    # ---- Done ---------------------------------------------------------------
    total_elapsed = time.perf_counter() - t_start
    w_count = len(warnings)
    print(
        f"Done in {total_elapsed:.1f}s. {w_count} warnings (see meta.json).",
        file=sys.stderr,
    )

    return warnings
