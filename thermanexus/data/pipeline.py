"""数据管线编排 — 将上游模块组装为 ModelInput。

这是 scripts/ 和 orchestration/api/routes/ 调用的唯一入口，
输出可直接用于优化的 ModelInput。消费所有 data/
模块及 config/Config 对象。
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from contracts import Config, HeatingCurve, ModelInput
from thermanexus.data.weather import WeatherData
from thermanexus.data.weather import wind_capacity_factor as _wind_cf
from thermanexus.physics.building import ARCHETYPES, RHO_CP
from thermanexus.physics.pipe_dynamics import (
    compute_thermal_inertia_time_constant,
    compute_transport_delay,
)
from thermanexus.profiling import profiling

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Weather-default loader (from data/config/default_weather.yaml)
# ---------------------------------------------------------------------------

_weather_defaults_cache: dict | None = None


def _load_weather_defaults() -> dict:
    """加载气象数据默认值 YAML。"""
    global _weather_defaults_cache
    if _weather_defaults_cache is not None:
        return _weather_defaults_cache
    from pathlib import Path

    import yaml

    path = Path("data/config/default_weather.yaml")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raw = _BUILT_IN_WEATHER_FALLBACK
    except Exception as exc:
        logger.warning("Failed to load default_weather.yaml (%s) — using built-in fallbacks", exc)
        raw = _BUILT_IN_WEATHER_FALLBACK
    _weather_defaults_cache = raw if raw is not None else _BUILT_IN_WEATHER_FALLBACK
    return _weather_defaults_cache


_BUILT_IN_WEATHER_FALLBACK: dict = {
    "fallback_station": {"lat": 40.0, "lon": 116.0},
    "synthetic": {"base_load": 50.0, "daily_amplitude": 30.0, "yearly_amplitude": 10.0, "n_timesteps": 3648},
}



@dataclass
class PipelineResult:
    """`run_scenario_pipeline()` 的完整返回值。

    Attributes
    ----------
    config : Config
        解析后的扁平配置。
    model_input : ModelInput
        可直接注入优化层的 ModelInput（含典型日切片）。
    weather : WeatherData
        完整（非切片）气象数据。调用方可在后续运行 LP 验证时使用。
    demand_dict : dict
        完整逐时逐区热需求 [{timestep, zone_id} → kW]。
    cluster_result : tuple[list[int], list[float]] or None
        (medoid_indices, weights)，None 表示未启用聚类。
    peak_day_model_input : ModelInput or None
        全季 max 总需求所在日的 24h ModelInput 切片——管径定径全季峰值
        流量下限的数据源（spec 2026-08-11）；全季数据不足 24h 时为 None。
    scenario_id : str
        场景标识符。
    """

    config: Config
    model_input: ModelInput
    weather: WeatherData
    demand_dict: dict[tuple[int, str], float]
    """完整逐时逐区热需求 [{timestep, zone_id} → kW]."""
    cluster_result: tuple[list[int], list[float]] | None
    peak_day_model_input: ModelInput | None = None
    """全季 max 总需求日 24h 切片（管径定径全季峰值流量下限数据源，
    spec 2026-08-11；solve_investment 峰值日辅助 LP 消费）。
    None = 全季数据不足 24h（向后兼容）。"""
    scenario_id: str = ""


def _compute_zone_thermal_dynamics_params(
    config: Config,
    *,
    cooling: bool = False,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute per-zone aggregate C, UA, and T_setpoint from building archetypes.

    Uses the same formulas as ``Building1R1C`` in ``thermanexus.physics.building``,
    scaled from reference-building parameters to zone aggregate via floor area ratio.

    Parameters
    ----------
    cooling : bool
        ``True`` → 制冷能力子集变体（方案 A 2026-08-13）：消费
        ``zone.cooling_building_archetypes``（commercial/public/industrial
        全量，无论采暖——溴化锂集中供冷服务对象，与 demand.py 方案 D 同
        口径）。zone 无制冷集（空列表/缺字段）→ C/UA 回退加热集参数——
        该 zone 无制冷能力，制冷步观测 = 整体均值 = 采暖子集均值，LP 动力
        学保持加热 C/UA。默认 ``False`` = 加热集（既有行为逐位不变）。

    Returns
    -------
    C_MW_per_K_per_h : np.ndarray, shape [Z]
        Per-zone thermal capacitance in MW per K per hour.
        ``C_z = sum(thermal_mass_kJ_per_m2K * total_floor_area_m2) / 3_600_000``.
    UA_MW_per_K : np.ndarray, shape [Z]
        Per-zone total heat loss coefficient in MW/K.
    T_setpoint : np.ndarray, shape [Z]
        加热：floor-area-weighted average indoor setpoint temperature [°C]。
        制冷（2026-08-13 二次修正）：全 zone 同值 =
        ``config.optimization.cooling_setpoint_c``（缺省 26.0）——非 archetype
        加权设定点（archetype ``T_indoor_setpoint`` 是采暖设定点，实测
        17.5°C 制冷时段双计围护项 → 21 GW > 容量 6.8 GW → LP 不可行；
        制冷需求本身按 ``cooling_setpoint_c`` 生成，C2 修正须同口径）。
    """
    zone_ids = [z.id for z in config.spatial.zones]
    n_zones = len(zone_ids)
    C_MW_per_K_per_h = np.zeros(n_zones)
    UA_MW_per_K = np.zeros(n_zones)
    T_setpoint = np.zeros(n_zones)
    # 制冷设定点：场景优化配置（None → 26.0 兜底，与 demand.py 同模式）
    cool_setpoint = (
        float(getattr(config.optimization, "cooling_setpoint_c", 26.0))
        if cooling
        else None
    )

    # 采暖集 zone 聚合（2026-08-16 P1-1 供热口径）：building_stats
    # ``*_heated`` 键（is_heated 面积加权，与 sim 采暖子集同源同集）——
    # 供热 C2 动力学的 UA 与需求侧同口径（zone 聚合 ACH/几何覆盖 archetype，
    # 通风 /3600——与 demand.py 供热分支、sim envelope_to_rc 同公式）。
    # 制冷分支维持冷却集聚合（b1 现状，几何已随 composer 多层高度还原
    # 更新——口径与 sim 同源）。None 语义：缺 building_stats / zone 缺键 /
    # 聚合 None → 回退 archetype（旧场景零影响）。
    bs = getattr(config, "building_stats", None)
    zone_ach_h: dict[str, float | None] = {}
    zone_vr_h: dict[str, float | None] = {}
    zone_er_h: dict[str, float | None] = {}
    zone_uw_h: dict[str, float | None] = {}
    if bs is not None:
        zone_ach_h = bs.ach_floor_area_weighted_heated
        zone_vr_h = bs.volume_floor_area_ratio_heated
        zone_er_h = bs.envelope_floor_area_ratio_heated
        zone_uw_h = bs.u_wall_floor_area_weighted_heated

    for zi, zone in enumerate(config.spatial.zones):
        total_c_kJ_per_K = 0.0
        total_ua_kW_per_K = 0.0
        total_floor = 0.0
        weighted_setpoint = 0.0

        refs = zone.building_archetypes
        cool_fallback = False
        if cooling:
            cool_refs = getattr(zone, "cooling_building_archetypes", [])
            if cool_refs:
                refs = cool_refs
            else:
                # 无制冷集 → 回退加热集（该 zone 制冷步观测 = 整体均值，LP
                # 动力学保持加热参数口径——**逐位相等**，含 /3600 通风与
                # 采暖集聚合，2026-08-16 P1-1）
                cool_fallback = True

        # 采暖集 zone 聚合值（供热分支与冷却回退分支消费；纯制冷分支不
        # 消费——冷却 C/UA 已由 b1 用冷却集对齐，供热覆盖与其互不干扰）
        _use_heating = (not cooling) or cool_fallback
        ach_z = zone_ach_h.get(f"zone_{zone.id}") if _use_heating else None
        vr_z = zone_vr_h.get(f"zone_{zone.id}") if _use_heating else None
        er_z = zone_er_h.get(f"zone_{zone.id}") if _use_heating else None
        uw_z = zone_uw_h.get(f"zone_{zone.id}") if _use_heating else None

        for ref in refs:
            arch = ARCHETYPES.get(ref.type)
            if arch is None:
                continue

            # Thermal capacitance: C = thermal_mass * floor_area  [kJ/K]
            total_c_kJ_per_K += arch.thermal_mass_kJ_per_m2K * ref.total_floor_area_m2

            # 单栋热损失系数 [kW/K]（2026-08-16 P1-1：供热分支通风 /3600
            # 单位修正——RHO_CP·ACH·V 为 kJ/(K·h)，换算 kW/K 除 3600；旧
            # /1000 高估 3.6×，与 demand.py 供热分支 / physics.ventilation_loss
            # 同步）。**制冷分支保持历史 /1000**（b1 制冷闭环已按旧口径
            # 校准验证，供热修复不扰动既有制冷路径）。供热分支用采暖集
            # zone 聚合覆盖 ACH/几何（比值 × archetype 单栋面积，与
            # demand.py _heating_override_params 同换算）。
            _ach = ach_z if ach_z is not None else arch.ach_total
            _env = er_z * arch.floor_area_m2 if er_z is not None else arch.envelope_area_m2
            _vol = vr_z * arch.floor_area_m2 if vr_z is not None else arch.volume_m3
            _u_wall = uw_z if uw_z is not None else arch.U_wall_W_per_m2K
            _ua_trans = _u_wall * _env / 1000.0
            _ua_vent = RHO_CP * _ach * _vol / (3600.0 if _use_heating else 1000.0)
            ua_ref_kW_per_K = _ua_trans + _ua_vent

            # Scale from reference building to zone aggregate
            scale = ref.total_floor_area_m2 / max(arch.floor_area_m2, 1.0)
            total_ua_kW_per_K += ua_ref_kW_per_K * scale

            total_floor += ref.total_floor_area_m2
            weighted_setpoint += arch.T_indoor_setpoint * ref.total_floor_area_m2

        # Convert C: kJ/K → MW/(K·h)  (divide by 3,600,000)
        C_MW_per_K_per_h[zi] = total_c_kJ_per_K / 3_600_000.0
        # Convert UA: kW/K → MW/K
        UA_MW_per_K[zi] = total_ua_kW_per_K / 1000.0
        # 设定点：制冷 = 场景冷却设定点（全 zone 同值）；加热 = 面积加权均值
        if cooling:
            T_setpoint[zi] = cool_setpoint
        else:
            T_setpoint[zi] = weighted_setpoint / max(total_floor, 1.0)

    return C_MW_per_K_per_h, UA_MW_per_K, T_setpoint


def _compute_station_thermal_dynamics_params(
    config: Config,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute per-station aggregate C, UA, and T_setpoint.

    Station 是三级层次的原子单元（≈200 栋 = 1 换热站 + 1 二次网）。
    本函数把所属 zone 的建筑热工参数按 station 均分聚合——zone 内
    station 数目均分该 zone 的总 C / UA；T_setpoint 取 zone 面积加权
    均值（同 zone 内各 station 一致）。

    无 station 分解的场景（``config.spatial.stations`` 空）返回三个
    空数组——下游据此判定无 station 级热动力学（向后兼容）。

    Returns
    -------
    C_MW_per_K_per_h : np.ndarray, shape [N_stations]
        Per-station thermal capacitance [MW/(K·h)]。
    UA_MW_per_K : np.ndarray, shape [N_stations]
        Per-station total heat loss coefficient [MW/K]。
    T_setpoint : np.ndarray, shape [N_stations]
        Per-station 室内设定温度 [°C]（同 zone 内各 station 同值）。
    """
    stations = getattr(config.spatial, "stations", None)
    if not stations:
        return np.array([]), np.array([]), np.array([])

    # 先算 zone 级聚合（复用既有逻辑）
    zone_C, zone_UA, zone_Tset = _compute_zone_thermal_dynamics_params(config)
    zone_ids = [z.id for z in config.spatial.zones]
    zone_id_to_idx = {zid: i for i, zid in enumerate(zone_ids)}

    # zone → station 列表（均分 C/UA 用）
    zone_station_count: dict[str, int] = {}
    for st in stations:
        zone_station_count[st.zone_id] = zone_station_count.get(st.zone_id, 0) + 1

    n_stations = len(stations)
    C_arr = np.zeros(n_stations)
    UA_arr = np.zeros(n_stations)
    T_arr = np.zeros(n_stations)

    for i, st in enumerate(stations):
        zi = zone_id_to_idx.get(st.zone_id)
        if zi is None:
            continue
        n_sz = zone_station_count.get(st.zone_id, 1)
        C_arr[i] = zone_C[zi] / n_sz
        UA_arr[i] = zone_UA[zi] / n_sz
        T_arr[i] = zone_Tset[zi]

    return C_arr, UA_arr, T_arr


def aggregate_stations_to_zone_capacities(
    station_capacities: dict[str, dict[str, float]],
    station_to_zone: dict[str, str],
) -> dict[str, dict[str, float]]:
    """将 station 级容量聚合到 zone 级（LP 消费）。

    物理语义：zone 内所有 station 的热源/储热容量之和 = zone 总容量。
    LP 在 zone 层决策，需要 zone 级聚合容量。

    Parameters
    ----------
    station_capacities : dict[str, dict[str, float]]
        {source_id: {station_id: capacity_mw}} — station 级容量。
    station_to_zone : dict[str, str]
        {station_id: zone_id} — station → zone 映射。

    Returns
    -------
    dict[str, dict[str, float]]
        {source_id: {zone_id: capacity_mw}} — zone 级聚合容量。
    """
    zone_capacities: dict[str, dict[str, float]] = {}
    for source_id, station_caps in station_capacities.items():
        for station_id, cap in station_caps.items():
            zid = station_to_zone.get(station_id, station_id)
            zone_capacities.setdefault(source_id, {}).setdefault(zid, 0.0)
            zone_capacities[source_id][zid] += cap
    return zone_capacities


def distribute_zone_to_stations(
    zone_capacities: dict[str, dict[str, float]],
    station_to_zone: dict[str, str],
    station_demand_fraction: dict[str, dict[str, float]] | None = None,
) -> dict[str, dict[str, float]]:
    """将 zone 级容量按负荷比例分配到 station（运行/仿真消费）。

    物理语义：zone 总容量按各 station 需求比例分配。
    缺省：zone 内均分。

    Parameters
    ----------
    zone_capacities : dict[str, dict[str, float]]
        {source_id: {zone_id: capacity_mw}} — zone 级容量。
    station_to_zone : dict[str, str]
        {station_id: zone_id} — station → zone 映射。
    station_demand_fraction : dict[str, dict[str, float]] | None
        {source_id: {station_id: fraction}} — 各 station 需求占比。
        None → zone 内均分。

    Returns
    -------
    dict[str, dict[str, float]]
        {source_id: {station_id: capacity_mw}} — station 级容量。
    """
    station_capacities: dict[str, dict[str, float]] = {}
    for source_id, zone_caps in zone_capacities.items():
        for zone_id, cap in zone_caps.items():
            # 找到该 zone 内所有 station
            stations_in_zone = [
                sid for sid, zid in station_to_zone.items() if zid == zone_id
            ]
            if not stations_in_zone:
                continue
            if station_demand_fraction and source_id in station_demand_fraction:
                # 按需求比例分配
                fractions = station_demand_fraction[source_id]
                total_frac = sum(
                    fractions.get(sid, 0.0) for sid in stations_in_zone
                )
                for sid in stations_in_zone:
                    frac = fractions.get(sid, 0.0) / total_frac if total_frac > 0 else 1.0 / len(stations_in_zone)
                    station_capacities.setdefault(source_id, {})[sid] = cap * frac
            else:
                # 均分
                per_station = cap / len(stations_in_zone)
                for sid in stations_in_zone:
                    station_capacities.setdefault(source_id, {})[sid] = per_station
    return station_capacities


def _build_waste_heat_factor(
    n_hours: int,
    day_factor: float = 1.0,
    night_factor: float = 0.2,
    day_start_h: int = 8,
    day_end_h: int = 18,
) -> np.ndarray:
    """逐时余热可用因子 [0,1]——白天高/夜间低（参数化，spec §3.3）。

    溴化锂吸收制冷机组的外生余热逐时上限：白天（``day_start_h <= h <
    day_end_h``）为 ``day_factor``，其余时段为 ``night_factor``。逐日循环
    （``i % 24``）。由 ``assemble_model_input`` 按场景配置
    ``optimization.waste_heat_*`` 调用；配置缺省 None 时整体不注入。

    Parameters
    ----------
    n_hours : int
        曲线长度（= ModelInput T）。
    day_factor, night_factor : float
        白天/夜间可用因子。
    day_start_h, day_end_h : int
        白天窗口小时边界（左闭右开）。

    Returns
    -------
    np.ndarray
        shape [n_hours] 的逐时因子曲线。
    """
    f = np.full(n_hours, night_factor, dtype=float)
    for i in range(n_hours):
        h = i % 24
        if day_start_h <= h < day_end_h:
            f[i] = day_factor
    return f


def assemble_model_input(
    config: Config,
    weather: WeatherData,
    demand_dict: dict[tuple[int, str], float],
    cluster_result: tuple[list[int], list[float]] | None = None,
    I_solar_ori: dict[str, np.ndarray] | None = None,
    electricity_price_profile: list[float] | None = None,
    peak_demand_mw: np.ndarray | None = None,
    peak_demand_high_mw: np.ndarray | None = None,
    peak_demand_cooling_mw: np.ndarray | None = None,
    t_req_peak: float | None = None,
    cooling_mask: np.ndarray | None = None,
) -> ModelInput:
    """Assemble data pipeline outputs into a ModelInput instance.

    Parameters
    ----------
    config : Config
        Full scenario configuration (used for zone/source/storage IDs
        and electricity price fallback).
    weather : WeatherData
        Weather data for the simulation period.
    demand_dict : dict[tuple[int, str], float]
        Per-hour per-zone demand [kW], e.g. from ``DemandSource.get_demand()``.
        Keys: (timestep_index, zone_id); values: demand in kW.
        Internally converted to MW for the ``ModelInput.demand`` array
        (the optimisation layer works entirely in MW).
    cluster_result : tuple[list[int], list[float]] or None
        (medoid_indices, weights) from ``select_typical_days()``.
        None → operation LP / MPC mode (no cluster weights).
        Non-None → investment LP mode (cluster_weights included).
    I_solar_ori : dict[str, np.ndarray] or None
        Orientation-decomposed irradiance.  None if not enabled.
    electricity_price_profile : list[float] or None
        Hourly TOU electricity price [CNY/MWh].  None → flat price from
        ``config.economic.electricity_price_CNY_per_MWh`` broadcast to |T|.
    peak_demand_mw : np.ndarray or None
        [Z] 全采暖季逐区峰值热需求 [MW]（DECISIONS 2026-06-15 方案 A——
        投资 LP 峰值容量约束的独立数据源，不依赖典型日）。
        None → 峰值约束不激活（operation LP / MPC 模式）。
    peak_demand_high_mw : np.ndarray or None
        [Z] 全采暖季逐区**高温级**峰值热需求 [MW]（2026-08-09 54-zone
        capacity 族修复——投资 LP 容量约束按品位分级，与 ``demand_high_grade``
        同源：全季 ``max_t demand[t,z] × high_temp_demand_fraction[z]``）。
        None → 分级约束不激活（向后兼容）。
    t_req_peak : float or None
        全季最冷日所需供水温度 [°C]（spec 2026-08-11 温度分级兜底——
        HeatingCurve 口径与 _base_model 的 C6 feasible 同源）。
        None → 温度分级容量约束不激活（向后兼容）。
    cooling_mask : np.ndarray or None
        [T] 制冷段时间步掩码（1 = 制冷段）——溴化锂机组时段门控
        （批次 0.1.41）。None → 门控不激活（旧场景零影响）。

    Returns
    -------
    ModelInput
        Ready for injection into optimization layer.
    """
    # Zone IDs
    zone_ids = [z.id for z in config.spatial.zones]

    # -- Three-level hierarchy (Phase 4) ----------------------------------
    # station / super-zone ID 列表 + 双向映射。全部源自 composer → forge
    # 装配的 Config.spatial.stations / super_zones / zones。空列表/字典 =
    # 旧场景无层次分解（向后兼容，下游按空判定跳过）。
    station_ids = [s.id for s in config.spatial.stations]
    super_zone_ids = [sz.id for sz in config.spatial.super_zones]

    # station → zone：每个 station 归属一个 zone（StationDef.zone_id）
    station_to_zone = {s.id: s.zone_id for s in config.spatial.stations}

    # zone → super-zone：每个 zone 归属一个 super-zone（ZoneConfig.super_zone_id）
    # 空字符串 = 未分配（旧场景），跳过
    zone_to_super_zone = {
        z.id: z.super_zone_id
        for z in config.spatial.zones
        if z.super_zone_id
    }

    # Source and storage IDs from technology config
    source_ids = list(config.technologies.sources.keys())
    storage_ids = list(config.technologies.storage.keys())

    # Determine T (number of timesteps)
    T = max(k[0] for k in demand_dict) + 1 if demand_dict else len(weather.T_out)

    # Build demand array [T, Z] — convert kW → MW.
    # DemandSource / generate_demand_profiles output is in kW (per-building
    # 1R1C returns kW); the LP treats all energy quantities as MW.
    demand = np.zeros((T, len(zone_ids)))
    for (t, zid), val in demand_dict.items():
        if zid in zone_ids:
            j = zone_ids.index(zid)
            demand[t, j] = val / 1000.0

    # Ambient temperature [T]
    T_ambient = weather.T_out[:T]

    # Solar irradiance [T]
    solar_irradiance = weather.GHI[:T]

    # Hourly wind capacity factor [T] (S7) — ERA5 wind_speed_10m through
    # the parametrised turbine power curve (cut-in 3 / rated 12 / cut-out
    # 25 m/s + power-law hub-height extrapolation).  Always assembled;
    # the LP only consumes it when the scenario enables a wind source.
    wind_capacity_factor_ = _wind_cf(weather.wind_speed[:T])

    # Electricity price [T]
    if electricity_price_profile is not None:
        electricity_price = np.array(electricity_price_profile[:T], dtype=float)
    else:
        electricity_price = np.full(
            T, config.economic.electricity_price_CNY_per_MWh
        )

    # Cluster weights
    cluster_weights = None
    if cluster_result is not None:
        _, weights = cluster_result
        cluster_weights = list(weights)

    # Building thermal dynamics params (operation/MPC mode only)
    building_C = None
    building_UA = None
    building_T_set = None
    # 方案 A（2026-08-13）：制冷能力子集热参数 [Z]——LP C2 制冷步切换的
    # 数据源（观测 = 制冷子集均值，LP 动力学须同口径）。任一 zone 含制冷集
    # 才装配；全场景无制冷集 → None（C2 hasattr 门控不激活，旧场景零影响）。
    building_C_cooling = None
    building_UA_cooling = None
    building_T_set_cooling = None
    if cluster_result is None:
        building_C, building_UA, building_T_set = _compute_zone_thermal_dynamics_params(
            config
        )
        if any(
            getattr(z, "cooling_building_archetypes", None)
            for z in config.spatial.zones
        ):
            (
                building_C_cooling,
                building_UA_cooling,
                building_T_set_cooling,
            ) = _compute_zone_thermal_dynamics_params(config, cooling=True)

    # Timesteps
    timesteps = list(range(T))

    # -- Temperature-grade demand split (C14 cascade constraint) --
    # Dynamic grade fraction driven by the heating curve: on cold days the
    # required supply temperature is high, so a larger share of demand must
    # be served by high-grade sources (>= 90 °C); on mild days only
    # low-temperature supply (<= 60 °C) is needed.  The per-timestep
    # required supply temperature ``t_req[t]`` comes from the heating curve
    # evaluated at the ambient temperature; the high-grade fraction is the
    # linear ramp between low_threshold (60 °C → 0) and high_threshold
    # (90 °C → 1), clipped to [0, 1].  When no heating curve is configured
    # (network_params missing / emission_type unknown), fall back to the
    # per-zone static ``high_temp_demand_fraction`` to preserve backwards
    # compatibility.  Physics: high-grade sources serve high-temp demand
    # first; their residual heat cascades to low-temp demand.
    demand_high = None
    demand_low = None
    zones = getattr(config.spatial, "zones", None)
    if zones:
        high_threshold = 90.0
        low_threshold = 60.0
        high_frac: np.ndarray | None = None
        net_params = getattr(config, "network_params", None)
        if net_params is not None:
            try:
                heating_curve = HeatingCurve.resolve(net_params)
                t_req = np.array(
                    [heating_curve.t_supply(float(t)) for t in T_ambient]
                )
                high_frac = np.clip(
                    (t_req - low_threshold) / (high_threshold - low_threshold),
                    0.0,
                    1.0,
                )
            except Exception:
                logger.warning(
                    "HeatingCurve resolution failed — falling back to "
                    "static high_temp_demand_fraction",
                    exc_info=True,
                )
        if high_frac is None:
            high_frac = np.array(
                [getattr(z, "high_temp_demand_fraction", 0.2) for z in zones]
            )[np.newaxis, :]
            demand_high = demand * high_frac
            demand_low = demand * (1.0 - high_frac)
        else:
            demand_high = demand * high_frac[:, np.newaxis]
            demand_low = demand * (1.0 - high_frac[:, np.newaxis])

    # -- Legacy network remaining capacity (C17) -----------------------------
    # 数据源：ScenarioModel.legacy_network.per_zone_remaining_capacity_mw
    # （顺序 = config.spatial.zones 顺序，与 composer zone id 0..K-1 升序对齐）。
    existing_pipe_capacity = None
    legacy_net = getattr(config, "legacy_network", None)
    if legacy_net is not None and legacy_net.per_zone_remaining_capacity_mw is not None:
        existing_pipe_capacity = np.array(
            legacy_net.per_zone_remaining_capacity_mw, dtype=float
        )

    # -- Zone cold storage arrays (spec §3.2/3.3) ----------------------------
    # 数据源：composer meta building_stats → forge 透传 → ScenarioModel/
    # Config.building_stats。键格式 = composer 聚合键 ``zone_<id>``（pipeline
    # ``_compute_building_stats``，真实 zone id "0","1",... → "zone_0" 等）
    # ——查找必须拼 ``f"zone_{z.id}"``（T16 C1：此前用 z.id 直查恒 miss →
    # 全 0 → 蓄冷全链静默不激活，168h 验收必败）。顺序 = config.spatial.zones
    # 顺序；无块 / 缺键（旧 meta）→ 全 0（约束跳过，旧场景零影响）。
    # 数组非全 0（任一）时把 "cold_storage" 追加进 storage_ids——LP 侧 C3
    # 蓄冷技术依赖 storage_ids 注册（T5/T7 消费）。
    bs = getattr(config, "building_stats", None)
    zone_cold_storage_MWh = np.array(
        [
            bs.zone_cold_storage_MWh.get(f"zone_{z.id}", 0.0) if bs else 0.0
            for z in config.spatial.zones
        ],
        dtype=float,
    )
    zone_cold_storage_power_MW = np.array(
        [
            bs.zone_cold_storage_power_MW.get(f"zone_{z.id}", 0.0) if bs else 0.0
            for z in config.spatial.zones
        ],
        dtype=float,
    )
    if np.any(zone_cold_storage_MWh > 0.0) or np.any(zone_cold_storage_power_MW > 0.0):
        storage_ids = list(storage_ids) + ["cold_storage"]

    # -- Waste heat factor curve (spec §3.3) ---------------------------------
    # 溴化锂余热逐时可用因子 [T]：optimization.waste_heat_day/night_factor
    # 齐备才构造（白天高/夜间低）；任一 None → 不注入（现状免费无限语义，
    # 向后兼容）。
    opt_cfg = getattr(config, "optimization", None)
    wh_day = getattr(opt_cfg, "waste_heat_day_factor", None)
    wh_night = getattr(opt_cfg, "waste_heat_night_factor", None)
    waste_heat_factor = None
    if wh_day is not None and wh_night is not None:
        waste_heat_factor = _build_waste_heat_factor(
            n_hours=T,
            day_factor=wh_day,
            night_factor=wh_night,
            day_start_h=getattr(opt_cfg, "waste_heat_day_start_h", 8),
            day_end_h=getattr(opt_cfg, "waste_heat_day_end_h", 18),
        )

    # -- Pipe dynamics (C5 thermal inertia + C6 transport delay) -----------
    # 逐管计算热惯性时间常数 τ_RC [h] 与传输时滞 τ [h]（→ 整数步数）。
    # 物理模型见 thermanexus.physics.pipe_dynamics（集总 RC + 柱塞流）。
    # 激活判据（论文审稿）：单管 τ_RC < 0.1h 且 τ < 0.1h → 该管效应在 1h
    # 步长下可忽略；全管网所有管段均可忽略时整体保持 None（城市级场景默认
    # 行为，C5/C6 约束工厂 no-op，向后兼容）。
    pipe_tau_rc_h: np.ndarray | None = None
    pipe_delay_steps: np.ndarray | None = None
    pipes = getattr(config.spatial.network, "pipes", None)
    if pipes:
        n_pipes = len(pipes)
        tau_rc_arr = np.zeros(n_pipes)
        delay_steps_arr = np.zeros(n_pipes, dtype=int)

        # 逐管设计热负荷估算 [MW]：优先用 peak_demand_mw 按 to_zone 对齐；
        # 缺峰値数据（operation/MPC 模式）时回退到 demand_dict 逐 zone 最大
        # 值（kW→MW）；to_zone 非 zone 节点（如 source）时回退到均值/默认。
        zone_peak_mw: dict[str, float] = {}
        if peak_demand_mw is not None:
            for zid, pk in zip(zone_ids, peak_demand_mw):
                zone_peak_mw[zid] = float(pk)
        elif demand_dict:
            for zid in zone_ids:
                max_kw = max(
                    (v for (t, z), v in demand_dict.items() if z == zid),
                    default=0.0,
                )
                zone_peak_mw[zid] = max_kw / 1000.0
        # 非 zone 节点回退：可用 zone 峰值的均值，全无时 50 MW（同
        # pipe_dynamics.city_scale_dynamic_impact 的缺键默认）
        fallback_load_mw = (
            float(np.mean(list(zone_peak_mw.values())))
            if zone_peak_mw
            else 50.0
        )

        delta_t = (
            config.network_params.supply_temp_C
            - config.network_params.return_temp_C
        )
        heat_loss_coeff = (
            config.network_params.heat_loss_coefficient_W_per_mK_default
        )

        any_significant = False
        for p, pipe in enumerate(pipes):
            D = pipe.diameter_mm
            L = pipe.length_m
            # 列生成候选管（diameter_mm=None）的管径由优化层决定，
            # 数据装配层无法计算热感/时延——跳过（保持 0/0.0，等同可忽略）。
            if D is None:
                continue
            # to_zone 为下游受端：管段设计热负荷 ≈ 下游 zone 峰值需求
            Q_peak = zone_peak_mw.get(pipe.to_zone, fallback_load_mw)
            Q_peak = max(Q_peak, 1e-3)  # 防零/负 → 极小正值

            tau_rc = compute_thermal_inertia_time_constant(
                D, L, heat_loss_coeff_w_per_mk=heat_loss_coeff
            )
            tau_delay = compute_transport_delay(L, D, Q_peak, delta_t)

            # 仅当效应显著时存储（激活判据 0.1h = 6min）
            if tau_rc > 0.1:
                tau_rc_arr[p] = tau_rc
                any_significant = True
            if tau_delay > 0.1:
                delay_steps_arr[p] = math.ceil(tau_delay)
                any_significant = True

        # 任一管段效应显著 → 注入数组（可忽略管段保持 0/0.0）；全可忽略 →
        # 保持 None（城市级场景默认，C5/C6 不激活）
        if any_significant:
            pipe_tau_rc_h = tau_rc_arr
            pipe_delay_steps = delay_steps_arr

    return ModelInput(
        demand=demand,
        T_ambient=T_ambient,
        solar_irradiance=solar_irradiance,
        electricity_price=electricity_price,
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=timesteps,
        I_solar_ori=I_solar_ori,
        cluster_weights=cluster_weights,
        building_C_MW_per_K_per_h=building_C,
        building_UA_MW_per_K=building_UA,
        building_T_setpoint_C=building_T_set,
        building_C_cooling_MW_per_K_per_h=building_C_cooling,
        building_UA_cooling_MW_per_K=building_UA_cooling,
        building_T_setpoint_cooling_C=building_T_set_cooling,
        demand_high_grade=demand_high,
        demand_low_grade=demand_low,
        existing_pipe_capacity=existing_pipe_capacity,
        peak_demand_mw=peak_demand_mw,
        peak_demand_high_mw=peak_demand_high_mw,
        peak_demand_cooling_mw=peak_demand_cooling_mw,
        t_req_peak=t_req_peak,
        wind_capacity_factor=wind_capacity_factor_,
        cooling_mask=cooling_mask[:T] if cooling_mask is not None else None,
        zone_cold_storage_MWh=zone_cold_storage_MWh,
        zone_cold_storage_power_MW=zone_cold_storage_power_MW,
        waste_heat_factor=waste_heat_factor,
        pipe_tau_rc_h=pipe_tau_rc_h,
        pipe_delay_steps=pipe_delay_steps,
        # 三级层次映射（Phase 4）——station/super-zone ID + 双向映射
        station_ids=station_ids,
        super_zone_ids=super_zone_ids,
        station_to_zone=station_to_zone,
        zone_to_super_zone=zone_to_super_zone,
    )


# B3（2026-08-08）：夏季充储代表时段——非供暖季窗口（6-8 月）与代表日数。
# 跨季储热（C13）需要真实"夏季充储"语义：供热季窗口内无夏季代表日时，
# LP 把跨季储热退化为日间套利（S6 P2-4 触底判据失败的结构缺口）。
#
# 2026-08-14 阶段 3（制冷闭环验收）：夏季代表日由"窗口内 medoid"改为
# **峰值制冷周**（冷却掩码内最大 168h 块）——投资典型日链与闭环验收窗口
# 同口径。根因：medoid 代表"最典型"夏季日（峰值低），而闭环验收选峰值周
# （最大 168h 块）——统计对象错配 → 投资解容量低估（溴化锂 6.78 GW <
# 峰值周需求 18 GW）→ 钳 0 后 168h 步进不可行。容量必须由 LP 在链内看到
# 峰值周后自行优化，而非人工放大。
_SUMMER_WINDOW_MONTHS = (6, 7, 8)
_SUMMER_TYPICAL_DAYS = 1
# 峰值制冷周窗口长度 [h]——与闭环验收（_resolve_cooling_window）同长。
_PEAK_COOLING_WINDOW_HOURS: int = 168


def _peak_cooling_block(
    demand_sum: np.ndarray,
    cool_hours: np.ndarray,
    window_hours: int,
) -> int:
    """冷却段内 max ``window_hours`` 块需求（逐区之和）的首小时（掩码内索引）。

    复刻 ``orchestration.core.assemble._cooling_window_start`` 的滑动窗口
    判据（thermanexus 零 orchestration import——本地实现，语义逐位一致：
    块完全落在冷却段内，平局取最早起点）。投资典型日链与闭环验收窗口
    （``_resolve_cooling_window``）**必须同口径**——否则投资 LP 看不到峰值
    周 → 容量低估 → 钳 0 后闭环步进不可行（2026-08-14 阶段 3）。

    Parameters
    ----------
    demand_sum : np.ndarray
        冷却段逐时需求 [n_cool]（跨 zone 求和，kW）。
    cool_hours : np.ndarray
        冷却段小时索引 [n_cool]（全年索引——掩码内顺序）。
    window_hours : int
        窗口长度（小时）——闭环验收步数（168）。

    Returns
    -------
    int
        峰值块起点（掩码内索引，0..n_cool-window_hours）。
    """
    n_cool = len(cool_hours)
    if window_hours > n_cool:
        raise ValueError(
            f"冷却段 {n_cool} h < 峰值周窗口 {window_hours} h"
            "——投资典型日链无法并入峰值制冷周"
        )
    best_start, best_load = -1, -1.0
    for s in range(n_cool - window_hours + 1):
        load = float(demand_sum[s : s + window_hours].sum())
        if load > best_load:
            best_load, best_start = load, s
    return int(best_start)


def _extend_with_summer_periods(
    *,
    config: Any,
    weather_full: Any,
    lat: float,
    winter_typical_old_t: list[int],
    cluster_result: tuple[list[int], list[float]],
    model_input_weather: Any,
    sliced_demand_dict: dict[tuple[int, str], float],
    n_heating_days: int,
) -> tuple[
    tuple[list[int], list[float]],
    dict[tuple[int, str], float],
    Any,
    list[float] | None,
]:
    """B3：把夏季代表时段并入投资典型日链——**峰值周逐时包络日 + medoid 日**
    （2026-08-14 阶段 3）。

    夏季代表时段 = 峰值周**逐时包络日**（24h：冷却掩码内最大
    ``_PEAK_COOLING_WINDOW_HOURS``=168h 块内每小时取周内 7 天需求最大
    的一天——与闭环验收 ``_resolve_cooling_window`` 同口径定位峰值周）
    + 6-8 月窗口 k-medoid 日（24h，原语义恢复）。含溴化锂吸收制冷折算的
    供冷热需求（``cooling_setpoint_c`` / ``absorption_cop`` + 制冷校准：
    通风折减 + 朝向分解）。

    历史：阶段 3 初版用峰值周全 168h 块进链——54-zone 投资 LP 3600s
    超时不收敛（288h 链规模+数值病态）；降为包络日 + medoid 日 48h 夏季
    段。充分性：env[h] ≥ 周内任何天 h 时需求 → 容量/供给组合覆盖峰值周
    任何小时（容量下限另有 C1b 全季逐区峰值 ×1.05 兜底）；medoid 日
    保留夏季典型语义（C13 跨季充储 + 日内套利）。

    cluster_weights 追加夏季权重（夏季窗口天数 / 总天数，与冬季同归一化
    ——权重 basis 不变，包络日 + medoid 日平分夏季代表权重）。
    电价：全年 TOU 曲线按典型日**全年实际小时**取价（冬季日取冬季 TOU 价、
    夏季日取夏季 TOU 价）——典型日链原本平价广播（planning 路径不传
    profile），启用本标志后按真实小时取价。

    Returns
    -------
    (cluster_result, sliced_demand_dict, model_input_weather, price_profile)
    """
    from thermanexus.data.clustering import select_typical_days
    from thermanexus.data.demand import generate_demand_profiles
    from thermanexus.data.weather import (
        cooling_hour_mask,
        in_heating_season,
        orientation_irradiance,
    )

    opt = getattr(config, "optimization", None)
    abs_cop = float(getattr(opt, "absorption_cop", 1.0))
    cool_setpoint = float(getattr(opt, "cooling_setpoint_c", 26.0))

    season_start = config.temporal.heating_season.start
    season_end = config.temporal.heating_season.end
    n_zones = len(config.spatial.zones)

    # 冷却段（非供暖季小时掩码）——峰值周候选区（与闭环同源同口径）
    cooling_mask = cooling_hour_mask(
        weather_full.timestamps,
        season_start,
        season_end,
        len(weather_full.T_out),
    )
    cool_hours = np.flatnonzero(cooling_mask > 0)
    if cool_hours.size < _PEAK_COOLING_WINDOW_HOURS:
        logger.warning(
            "include_summer_periods: 冷却段 %d h < 峰值周 %d h，跳过",
            cool_hours.size, _PEAK_COOLING_WINDOW_HOURS,
        )
        return cluster_result, sliced_demand_dict, model_input_weather, None

    # 夏季窗口（6-8 月）——medoid 日候选区 + 权重归一化 basis（口径不变）
    summer_idx = [
        i
        for i, ts in enumerate(weather_full.timestamps)
        if ts.month in _SUMMER_WINDOW_MONTHS
    ]
    n_summer_days = len(summer_idx) // 24
    summer_idx_arr = np.array(summer_idx[: n_summer_days * 24], dtype=int)

    # 冷却段供冷热需求（溴化锂折算 + 制冷校准：通风折减/朝向分解）
    _ori = orientation_irradiance(weather_full, lat)
    cool_demand = generate_demand_profiles(
        zones=config.spatial.zones,
        T_out=weather_full.T_out[cool_hours],
        I_solar=weather_full.GHI[cool_hours],
        I_solar_ori={o: v[cool_hours] for o, v in _ori.items()},
        cooling_mode=True,
        cooling_setpoint_c=cool_setpoint,
        absorption_cop=abs_cop,
        # 2026-08-16 weekday 感知（sim 同日历——周末内热 ×WEEKEND_FACTOR）
        weekdays=np.array(
            [weather_full.timestamps[i].weekday() < 5 for i in cool_hours],
            dtype=bool,
        ),
    )

    # 峰值制冷周：冷却段内最大 168h 块（跨 zone 求和滑动窗口，与闭环验收
    # 同口径——见 _peak_cooling_block docstring）。
    demand_sum = np.zeros(cool_hours.size)
    for (t, _zid), v in cool_demand.items():
        demand_sum[t] += v
    block_start = _peak_cooling_block(
        demand_sum, cool_hours, _PEAK_COOLING_WINDOW_HOURS
    )

    # 峰值周**逐时包络日**（24h）：每小时取周内 7 天中需求最大的一天
    # （2026-08-14 链缩小——168h 全块 54-zone 投资 LP 3600s 超时不收敛，
    # 降为包络日 + medoid 日 48h 夏季段，求解规模与旧链同量级）。
    # 充分性：env[h] ≥ 周内任何天 h 时需求 → 容量/供给组合覆盖峰值周
    # 任何小时（C1b 另有全季逐区峰值 ×1.05 兜底容量下限）；medoid 日
    # 保留夏季典型语义（C13 跨季充储 + 日内套利）。
    n_block_days = _PEAK_COOLING_WINDOW_HOURS // 24  # 7
    env_day_of_hour = [
        int(np.argmax([float(demand_sum[block_start + d * 24 + h])
                       for d in range(n_block_days)]))
        for h in range(24)
    ]
    peak_env_full_idx = [
        int(cool_hours[block_start + env_day_of_hour[h] * 24 + h])
        for h in range(24)
    ]

    # 夏季 medoid 日（6-8 月窗口内 k-medoids，原语义恢复）
    summer_demand = generate_demand_profiles(
        zones=config.spatial.zones,
        T_out=weather_full.T_out[summer_idx_arr],
        I_solar=weather_full.GHI[summer_idx_arr],
        I_solar_ori={o: v[summer_idx_arr] for o, v in _ori.items()},
        cooling_mode=True,
        cooling_setpoint_c=cool_setpoint,
        absorption_cop=abs_cop,
        # 2026-08-16 weekday 感知（medoid 日语义保留——工作日/周末混合真实化）
        weekdays=np.array(
            [weather_full.timestamps[i].weekday() < 5 for i in summer_idx_arr],
            dtype=bool,
        ),
    )
    medoid_2d = np.zeros((n_summer_days, 24 * n_zones))
    for d in range(n_summer_days):
        for z_idx, z in enumerate(config.spatial.zones):
            for h in range(24):
                medoid_2d[d, z_idx * 24 + h] = summer_demand.get(
                    (d * 24 + h, z.id), 0.0
                )
    summer_medoids, _ = select_typical_days(
        medoid_2d, min(_SUMMER_TYPICAL_DAYS, n_summer_days)
    )
    summer_medoid_full_idx = [
        int(summer_idx_arr[d * 24 + h])
        for d in summer_medoids
        for h in range(24)
    ]

    # 合并典型日链（全年小时索引）：冬季典型日 + 峰值周包络日 + 夏季 medoid 日
    winter_idx_full = np.array(
        [
            i
            for i, ts in enumerate(weather_full.timestamps)
            if in_heating_season(ts, season_start, season_end)
        ],
        dtype=int,
    )
    chain_full_idx: list[int] = [
        int(winter_idx_full[t]) for t in winter_typical_old_t
    ]
    chain_full_idx.extend(peak_env_full_idx)
    chain_full_idx.extend(summer_medoid_full_idx)

    # 权重：冬季权重按同一归一化分母（供暖季 + 夏季窗口）重标；夏季
    # 2 天（包络日 + medoid 日）平分夏季代表权重（总和不变）。
    total_days = n_heating_days + n_summer_days
    merged_weights = [
        w * n_heating_days / total_days
        for w in cluster_result[1]
    ] + [
        n_summer_days / (total_days * 2)
        for _ in range(2)
    ]
    merged_cluster: tuple[list[int], list[float]] = (
        list(cluster_result[0]) + [len(cluster_result[0]), len(cluster_result[0]) + 1],
        merged_weights,
    )

    # 拼接气象/需求：冬季典型日（原切片）+ 峰值周包络日 + 夏季 medoid 日
    chain_arr = np.array(chain_full_idx, dtype=int)
    merged_weather = WeatherData(
        timestamps=[weather_full.timestamps[i] for i in chain_full_idx],
        T_out=weather_full.T_out[chain_arr],
        GHI=weather_full.GHI[chain_arr],
        DNI=None,
        DHI=None,
        relative_humidity=weather_full.relative_humidity[chain_arr],
        wind_speed=weather_full.wind_speed[chain_arr],
        ground_temp=weather_full.ground_temp[chain_arr],
    )
    merged_demand = dict(sliced_demand_dict)
    new_t_base = len(sliced_demand_dict) // n_zones
    for h in range(24):
        for z in config.spatial.zones:
            merged_demand[(new_t_base + h, z.id)] = cool_demand.get(
                (block_start + env_day_of_hour[h] * 24 + h, z.id), 0.0
            )
    for h in range(24):
        for z in config.spatial.zones:
            merged_demand[(new_t_base + 24 + h, z.id)] = summer_demand.get(
                (summer_medoids[0] * 24 + h, z.id), 0.0
            )

    # 电价链：全年 TOU 按典型日实际小时取价（覆盖时回退 None → 平价广播）
    price_chain: list[float] | None = None
    price_profile_full = getattr(
        getattr(config, "economic", None), "electricity_price_profile", None
    )
    if price_profile_full and len(price_profile_full) > max(chain_full_idx):
        price_chain = [float(price_profile_full[i]) for i in chain_full_idx]

    return merged_cluster, merged_demand, merged_weather, price_chain


@profiling.profile("pipeline.total")
def run_scenario_pipeline(
    scenario_id: str,
    scenario_path: Path | str | None = None,
    n_typical_days: int | None = None,
    year: int = 2023,
    fallback_lat: float | None = None,
    fallback_lon: float | None = None,
) -> PipelineResult:
    """一站式管线编排：场景 JSON → Config → ModelInput。

    封装完整的 7 步管线：
        1. 加载场景 JSON → ScenarioModel → Config
        2. 解析气象站坐标 (lat, lon)
        3. 加载逐时气象数据
        4. 生成逐区逐时热需求
        5. k-medoids 典型日聚类（投资 LP 模式）
        6. 裁切气象/需求到典型日
        7. assemble_model_input + shape 校验

    Parameters
    ----------
    scenario_id : str
        场景标识符。
    scenario_path : Path or str or None
        场景 JSON 文件路径。None 则使用默认位置
        ``data/derived/{scenario_id}/scenario.json``。
    n_typical_days : int or None
        典型日数量。None 则从 ``config.temporal.n_typical_days`` 读取。
    year : int
        气象数据年份。默认 2023。
    fallback_lat, fallback_lon : float
        station_id 不可解析时的回退坐标，默认北京。

    Returns
    -------
    PipelineResult
        含 Config、ModelInput、完整 WeatherData、demand_dict 和聚类结果。
        调用方可通过 ``result.model_input.validate_shapes()`` 获取 shape 校验报告。

    Raises
    ------
    FileNotFoundError
        场景 JSON 不存在时。
    RuntimeError
        管线步骤失败时。
    """
    from contracts import ScenarioModel, load_techno_economic, scenario_to_config
    from thermanexus.data.paths import scenario_path as _default_scenario_path

    # 1. Load scenario
    path = Path(scenario_path) if scenario_path is not None else _default_scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found at {path}")
    with profiling.timed("pipeline.load"):
        scenario = ScenarioModel.model_validate(json.loads(path.read_text(encoding="utf-8")))
        techno_economic = load_techno_economic()
        config = scenario_to_config(scenario, techno_economic=techno_economic)

    # 2. Resolve station coordinates
    # 优先级: 显式 fallback 参数 > city center (config.meta) > station_id 注册表 > 北京兜底
    from thermanexus.data.station_registry import resolve_weather_coords

    lat, lon = resolve_weather_coords(
        config.meta.station_id,
        center_lat=config.meta.center_lat,
        center_lon=config.meta.center_lon,
    )
    # 外部 fallback_lat/lon 参数仍优先于解析结果（测试/手动覆盖用）
    if fallback_lat is not None:
        lat = fallback_lat
    if fallback_lon is not None:
        lon = fallback_lon

    # 3. Load weather
    from thermanexus.data.weather import load_weather, orientation_irradiance

    with profiling.timed("pipeline.weather"):
        weather = load_weather(
            lat=lat, lon=lon,
            year=year,
            season_start=config.temporal.heating_season.start,
            season_end=config.temporal.heating_season.end,
        )

    # 4. Generate demand（cooling_demand 时全年生成——层 1）
    from thermanexus.data.demand import generate_annual_demand, generate_demand_profiles

    opt_cfg = getattr(config, "optimization", None)
    if getattr(opt_cfg, "cooling_demand", False):
        # 全年气象（8760h 系列）——非供暖季制冷需求输入；weather 保持供热季
        # 切片供后续聚类/峰值/assemble 消费。
        from thermanexus.data.weather import load_weather as _load_weather_full

        weather_full = _load_weather_full(
            lat=lat, lon=lon,
            year=year,
            season_start=config.temporal.heating_season.start,
            season_end=config.temporal.heating_season.end,
            full_year=True,
        )
        with profiling.timed("pipeline.demand"):
            demand_dict = generate_annual_demand(
                zones=config.spatial.zones,
                T_out=weather_full.T_out,
                I_solar=weather_full.GHI,
                I_solar_ori=orientation_irradiance(weather_full, lat),
                T_indoor=config.comfort.T_max,
                season_start=config.temporal.heating_season.start,
                season_end=config.temporal.heating_season.end,
                timestamps=weather_full.timestamps,
                cooling_setpoint_c=getattr(opt_cfg, "cooling_setpoint_c", 26.0),
                absorption_cop=getattr(opt_cfg, "absorption_cop", 1.0),
                # B5：南方场景夜间 setback（供热季段应用；制冷段不应用）
                southern_setback=config.comfort.southern_setback,
            )
    else:
        with profiling.timed("pipeline.demand"):
            demand_dict = generate_demand_profiles(
                zones=config.spatial.zones,
                T_out=weather.T_out,
                I_solar=weather.GHI,
                T_indoor=config.comfort.T_max,
                # B5：南方场景夜间 setback（场景配置 → 需求生成侧，C7 不变）
                southern_setback=config.comfort.southern_setback,
            )

    # 4b. 全季逐区峰值需求 [MW]（典型日裁切之前——峰值约束的数据源）。
    # k-medoids 典型日不含极端日，容量若只由典型日需求决定会低估；
    # 峰值容量约束用全季 max_t demand[t,z] 独立兜底（DECISIONS 2026-06-15
    # 方案 A）。demand_dict 值为 kW，此处换算 MW。
    full_n_t = len(weather.T_out)
    with profiling.timed("pipeline.peak"):
        peak_demand_mw = np.array(
            [
                max(
                    (demand_dict.get((t, z.id), 0.0) for t in range(full_n_t)),
                    default=0.0,
                )
                / 1000.0
                for z in config.spatial.zones
            ],
            dtype=float,
        )
        # 高温级全季峰值 [MW]（2026-08-09，54-zone capacity 族修复）：
        # C14 cascade 要求高温需求由高品位源（T_max >= 90 °C）承担——投资
        # 容量约束按品位分级。与 demand_high_grade 同源（high_temp_demand_fraction，
        # 默认 0.2）：全季 max_t demand×fraction，典型日裁切前计算，否则
        # K5 典型日切片漏全季高温级峰值 → 高品位源容量不足 → 运行 LP
        # 全季高温级缺额 infeasible（xian-54-001 实测）。
        peak_demand_high_mw = np.array(
            [
                max(
                    (
                        demand_dict.get((t, z.id), 0.0)
                        * getattr(z, "high_temp_demand_fraction", 0.2)
                        for t in range(full_n_t)
                    ),
                    default=0.0,
                )
                / 1000.0
                for z in config.spatial.zones
            ],
            dtype=float,
        )
        # 制冷段逐区峰值 [MW]（2026-08-14，制冷闭环）——C1b 制冷口径的
        # 数据源：非供暖季小时 max。供热峰值（peak_demand_mw）只由非门控
        # 源兑付（溴化锂供热季门控）；**制冷峰值须含门控溴化锂**（集中供冷
        # 主力）——_peak_demand.py 制冷分支用全部源。weather 保持供热季
        # 切片（历史口径不动），制冷峰值从全年 demand_dict + 掩码取。
        peak_demand_cooling_mw: np.ndarray | None = None
        if getattr(opt_cfg, "cooling_demand", False):
            from thermanexus.data.weather import cooling_hour_mask

            _cool_mask = cooling_hour_mask(
                weather_full.timestamps,
                config.temporal.heating_season.start,
                config.temporal.heating_season.end,
                len(weather_full.T_out),
            )
            _cool_ts = np.flatnonzero(_cool_mask > 0)
            peak_demand_cooling_mw = np.array(
                [
                    max(
                        (
                            demand_dict.get((int(t), z.id), 0.0)
                            for t in _cool_ts
                        ),
                        default=0.0,
                    )
                    / 1000.0
                    for z in config.spatial.zones
                ],
                dtype=float,
            )

    # 4b2. 全季最冷日所需供水温度 [°C]（spec 2026-08-11 温度分级兜底）：
    # HeatingCurve 口径与 _base_model 的 C6 feasible 同源——投资 LP 据此
    # 保证极端冷日可行源容量 >= 全季峰值 × margin（C1b 之外的温度维度）。
    # None = 全季数据不足 24h（向后兼容，约束 no-op）。
    t_req_peak: float | None = None
    if full_n_t >= 24:
        _curve = HeatingCurve.resolve(config.network_params)
        t_req_peak = float(_curve.t_supply(float(min(weather.T_out))))

    # 4c. 峰值日 24h ModelInput（I-1 治本数据源，spec 2026-08-11）：全季
    # max 总需求所在日切片——管径定径全季峰值流量下限的数据源
    # （solve_investment 峰值日辅助 LP ②）。峰值域与 C1b peak_demand 同源
    # （weather 索引域 = 供热季完整日；cooling 分支 demand_dict 拼接制冷段
    # 键，只扫供热段——制冷日不驱动采暖管径定径）。None = 全季数据不足
    # 24h（向后兼容）。
    peak_day_model_input: ModelInput | None = None
    if full_n_t >= 24 and demand_dict:
        with profiling.timed("pipeline.peak_day"):
            n_days_full = full_n_t // 24
            daily_total_kw = np.array(
                [
                    sum(
                        demand_dict.get((d * 24 + h, z.id), 0.0)
                        for h in range(24)
                        for z in config.spatial.zones
                    )
                    for d in range(n_days_full)
                ],
                dtype=float,
            )
            peak_day = int(daily_total_kw.argmax())
            # 装配需求子集限定 weather 索引域（cooling 分支 demand_dict 含
            # 制冷段拼接键——全量装配与 weather 长度不一致，shape 错位）
            peak_demand_subset = {
                (t, z): v for (t, z), v in demand_dict.items() if t < full_n_t
            }
            peak_day_mi = assemble_model_input(
                config, weather, peak_demand_subset, None,
                t_req_peak=t_req_peak,
            )
            peak_day_model_input = peak_day_mi.slice_time(
                peak_day * 24, peak_day * 24 + 24
            )

    # 5-6. Cluster typical days + slice
    n_clusters = int(
        n_typical_days
        if n_typical_days is not None
        else getattr(config.temporal, "n_typical_days", 12)
    )
    n_timesteps = len(weather.T_out)
    n_zones = len(config.spatial.zones)
    n_days = n_timesteps // 24

    typical_timesteps: list[int] = []
    price_chain: list[float] | None = None
    if n_days < n_clusters:
        logger.warning(
            "n_days=%d < n_clusters=%d; using full season as typical days",
            n_days, n_clusters,
        )
        cluster_result = None
        model_input_weather = weather
        sliced_demand_dict: dict[tuple[int, str], float] = demand_dict
    else:
        from thermanexus.data.clustering import select_typical_days

        with profiling.timed("pipeline.cluster"):
            demand_2d = np.zeros((n_days, 24 * n_zones))
            for d in range(n_days):
                for z_idx, z in enumerate(config.spatial.zones):
                    for h in range(24):
                        t = d * 24 + h
                        demand_2d[d, z_idx * 24 + h] = demand_dict.get((t, z.id), 0.0)

            cluster_result = select_typical_days(demand_2d, n_clusters)
            medoid_indices, _ = cluster_result

        # Slice demand and weather to typical days
        with profiling.timed("pipeline.slice"):
            sliced_demand_dict = {}
            for day_idx in medoid_indices:
                for h in range(24):
                    old_t = day_idx * 24 + h
                    new_t = len(typical_timesteps)
                    typical_timesteps.append(old_t)
                    for z in config.spatial.zones:
                        v = demand_dict.get((old_t, z.id), 0.0)
                        sliced_demand_dict[(new_t, z.id)] = v

            typical_t_out = weather.T_out[np.array(typical_timesteps)]
            typical_ghi = weather.GHI[np.array(typical_timesteps)]
            typical_rh = weather.relative_humidity[np.array(typical_timesteps)]
            typical_wind = weather.wind_speed[np.array(typical_timesteps)]
            typical_ground = weather.ground_temp[np.array(typical_timesteps)]

            model_input_weather = WeatherData(
                timestamps=[weather.timestamps[t] for t in typical_timesteps],
                T_out=typical_t_out,
                GHI=typical_ghi,
                DNI=None,
                DHI=None,
                relative_humidity=typical_rh,
                wind_speed=typical_wind,
                ground_temp=typical_ground,
            )

        # B3：夏季充储代表时段（跨季储热语义）——投资典型日链并入非供暖季
        # 代表日（溴化锂吸收制冷的供冷热需求 + 高太阳 + 夏季 TOU 电价）。
        if getattr(
            getattr(config, "optimization", None), "include_summer_periods", False
        ):
            from thermanexus.data.weather import load_weather as _load_weather

            weather_full = _load_weather(
                lat=lat, lon=lon,
                year=year,
                season_start=config.temporal.heating_season.start,
                season_end=config.temporal.heating_season.end,
                full_year=True,
            )
            (
                cluster_result,
                sliced_demand_dict,
                model_input_weather,
                price_chain,
            ) = _extend_with_summer_periods(
                config=config,
                weather_full=weather_full,
                lat=lat,
                winter_typical_old_t=typical_timesteps,
                cluster_result=cluster_result,
                model_input_weather=model_input_weather,
                sliced_demand_dict=sliced_demand_dict,
                n_heating_days=n_days,
            )
            logger.info(
                "include_summer_periods: 典型日链 %d 小时 → %d 小时（含夏季代表时段）",
                len(typical_timesteps),
                len(sliced_demand_dict) // n_zones,
            )

    # 6b. 制冷段时间步掩码（批次 0.1.41）——溴化锂机组时段门控的数据源。
    # 掩码在最终 ModelInput 时间步空间上构造：
    #   · 投资典型日链（cluster_result 非 None）：供热典型日段 0 + 夏季代表
    #     日拼接段 1（include_summer_periods 未开则全 0——制冷需求不进投资
    #     链 → 溴化锂容量 0，与"无制冷需求 → 0"语义一致）；
    #   · 运行/全链（cluster_result None）：供热季段 0 + 制冷段 1
    #     （层 1 拼接索引约定：demand_dict 键 0..n_heat-1 供热、n_heat 起制冷）。
    # 非 cooling 场景：absorption_chiller 在源集时全 0 掩码（机组在任何时段
    # 都不出力——零燃料锅炉效应消解），否则 None（旧场景零影响）。
    cooling_mask: np.ndarray | None = None
    _n_z = max(len(config.spatial.zones), 1)
    _mask_T = len(sliced_demand_dict) // _n_z
    if "absorption_chiller" in config.technologies.sources and _mask_T > 0:
        _mask = np.zeros(_mask_T, dtype=float)
        if getattr(opt_cfg, "cooling_demand", False):
            if cluster_result is not None and len(typical_timesteps) < _mask_T:
                # 投资链：夏季代表日拼接段自供热典型日段之后起
                _mask[len(typical_timesteps):] = 1.0
            else:
                # 运行/全链（含 n_days<n_clusters 全季兜底）：供热季段后制冷
                _season_len = min(len(weather.T_out), _mask_T)
                _mask[_season_len:] = 1.0
        cooling_mask = _mask

    # 7. Assemble ModelInput + validate shapes
    with profiling.timed("pipeline.assemble"):
        model_input = assemble_model_input(
            config, model_input_weather, sliced_demand_dict, cluster_result,
            electricity_price_profile=price_chain,
            peak_demand_mw=peak_demand_mw,
            peak_demand_high_mw=peak_demand_high_mw,
            peak_demand_cooling_mw=peak_demand_cooling_mw,
            t_req_peak=t_req_peak,
            cooling_mask=cooling_mask,
        )

    issues = model_input.validate_shapes()
    if issues:
        logger.warning(
            "ModelInput shape issues for scenario %s:\n  %s",
            scenario_id, "\n  ".join(issues),
        )

    return PipelineResult(
        config=config,
        model_input=model_input,
        weather=weather,
        demand_dict=demand_dict,
        cluster_result=cluster_result,
        peak_day_model_input=peak_day_model_input,
        scenario_id=scenario_id,
    )
