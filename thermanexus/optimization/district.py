"""按区并行运行 LP + ADMM 协调——北京尺度扩展。

将全系统运行 LP 分解为独立的区级子问题，通过 ADMM（交替方向乘子法）
协调跨区耦合（管段流、电网交换、电平衡）。

架构：
    Coordinator（主进程）
      ├── 广播耦合变量 → 各区的 SLURM array task
      ├── 并行求解区级 LP（每区独立，embarrassingly parallel）
      ├── 聚合结果 → 更新对偶变量
      └── 收敛判断

耦合通道：
    1. 管段流 q+/q-（热平衡中连接相邻区）
    2. 电网交换 x_grid_import/export（全局单一变量）
    3. 电平衡 C11（全局求和约束）

ADMM 迭代流程：
  每轮迭代：
    1. 协调器广播：q+/q- 共识值 + x_grid_import/export + 对偶变量 λ
    2. 并行求解（SLURM array）：每区求解局部 LP（含增广拉格朗日耦合项）
    3. 聚合：收集各区 x_chp_elec, x_capture_elec, x_out（电网电热源）
    4. 更新全局变量：求解电网交换子问题
    5. 对偶更新：λ^{k+1} = λ^k + ρ·(actual − target)
    6. 收敛判断：耦合违反量 < 1e-3 MW → 停止

References
----------
algorithm/21 —— 块坐标下降 + ADMM 对偶更新
algorithm/03 —— 两阶段分解（投资→运行）
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization._base_model import (
    _get_heating_curve,
    _is_grid_electric,
    _is_wind_source,
    _resolve_fuel_cost,
    _source_grade,
)
from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS
from thermanexus.optimization.constraints._registry import dispatch
from thermanexus.optimization.objectives import build_cost_objective
from thermanexus.optimization.solver import solve
from thermanexus.profiling import profiling

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class DistrictCouplingParams:
    """区级耦合参数（协调器广播给各区的变量）。

    Attributes
    ----------
    pipe_flows : dict
        管段流共识值 {(pipe_id, t): q_plus, q_minus} — 协调器提供的
        相邻区管段流值，区级 LP 中作为固定参数。
    grid_import : float
        电网购电共识值 [MW] — 全局协调变量。
    grid_export : float
        电网售电共识值 [MW] — 全局协调变量。
    dual_pipe : dict
        管段流对偶变量 {(pipe_id, t): lambda} — ADMM 对偶变量。
    dual_grid : float
        电网交换对偶变量 — ADMM 对偶变量。
    rho : float
        ADMM 罚参数。
    """

    pipe_flows: dict[tuple[int, int], tuple[float, float]] = field(default_factory=dict)
    grid_import: float = 0.0
    grid_export: float = 0.0
    dual_pipe: dict[tuple[int, int], float] = field(default_factory=dict)
    dual_grid: float = 0.0
    rho: float = 1.0


@dataclass
class DistrictSubproblemResult:
    """单个区级子问题的求解结果。

    Attributes
    ----------
    district_id : str
        区标识符。
    status : str
        求解状态（"optimal" | "infeasible" | "error"）。
    objective : float
        区级目标函数值。
    dispatch : dict
        逐时出力 {(source_id, t): mw}。
    storage_soc : dict
        储热 SOC {(storage_id, t): mwh}。
    pipe_flows : dict
        管段流 {(pipe_id, t): (q_plus, q_minus)}。
    grid_import : dict
        区电网购电 {(t): mw}。
    grid_export : dict
        区电网售电 {(t): mw}。
    solve_time_s : float
        求解时间 [s]。
    """

    district_id: str
    status: str = "error"
    objective: float = 0.0
    dispatch: dict[tuple[str, int], float] = field(default_factory=dict)
    storage_soc: dict[tuple[str, int], float] = field(default_factory=dict)
    pipe_flows: dict[tuple[int, int], tuple[float, float]] = field(default_factory=dict)
    grid_import: dict[int, float] = field(default_factory=dict)
    grid_export: dict[int, float] = field(default_factory=dict)
    solve_time_s: float = 0.0


@dataclass
class DistrictDecompositionResult:
    """按区分解求解结果。

    Attributes
    ----------
    status : str
        整体求解状态。
    objective : float
        全局目标函数值。
    district_results : dict
        {district_id: DistrictSubproblemResult}。
    iterations : list[dict]
        ADMM 迭代历史。
    total_time_s : float
        总求解时间 [s]。
    """

    status: str = "error"
    objective: float = 0.0
    district_results: dict[str, DistrictSubproblemResult] = field(default_factory=dict)
    iterations: list[dict[str, Any]] = field(default_factory=list)
    total_time_s: float = 0.0


# ---------------------------------------------------------------------------
# District subproblem builder
# ---------------------------------------------------------------------------

@profiling.profile("district.build_model")
def build_district_model(
    config: Config,
    model_input: ModelInput,
    district_id: str,
    capacities: dict[str, dict[str, float]],
    pipe_diameter_mm: dict[int, float],
    storage_capacities: dict[str, dict[str, float]] | None = None,
    initial_soc: dict[str, dict[str, float]] | None = None,
    coupling_params: DistrictCouplingParams | None = None,
    member_zones: list[str] | None = None,
) -> pyo.ConcreteModel:
    """构建单个区的运行 LP 子问题。

    与 ``build_operation_model()`` 类似，但只包含指定区的变量和约束。
    默认 ``Z = {district_id}`` 单元素集合（细粒度 per-zone 分解）；
    当 ``member_zones`` 给出时，Z 覆盖该超区的全部 member zones
    （超区级分解），联合优化区内所有跨 zone 末端管。

    跨区管段的 q⁺/q⁻ 作为耦合变量，通过增广拉格朗日项与协调器共识值对齐。

    模型从零构建（不复用 ``_build_base_model``）——仅包含与本区相连
    的管段（区内 + 跨区），需求/建筑参数按本区切片。

    模型结构：

    - **集合**：T（全时序）、Z（member zones）、I（热源）、S（储热）、
      P（与本区相连的管段，含区内 + 跨区）
    - **决策变量**：x_out[t,i,z], x_charge/discharge[t,s,z], x_soc[t,s,z],
      x_T_indoor[t,z], q⁺/q⁻[t,p]（p ∈ P），x_grid_import/export[t]
    - **约束**：经 ``dispatch(m, config, input, OPERATION_CONSTRAINTS)``
      注入全部运行约束（容量 / 热平衡 / 储热 / 爬坡 / 供温 / 舒适 /
      选址 / 电平衡 / 高品位 / 梯级 / 碳捕集 / CHP / 利旧 / 换热站）
    - **目标**：区运行成本 + 增广拉格朗日耦合项（管流 + 电网）

    Parameters
    ----------
    config : Config
        场景配置。
    model_input : ModelInput
        全系统数据注入。
    district_id : str
        当前区的标识符。细粒度模式下必须是 ``model_input.zone_ids`` 之一；
        超区级模式下为超区 ID（如 ``"sz_0"``）。
    capacities : dict
        {source_id: {zone_id: capacity_mw}} — 投资 LP 容量。
    pipe_diameter_mm : dict
        投资定径管径 {p: mm}。
    storage_capacities : dict or None
        储热容量 {storage_id: {zone_id: capacity_mwh}}。
    initial_soc : dict or None
        季初 SOC {storage_id: {zone_id: soc_mwh}}。
    coupling_params : DistrictCouplingParams or None
        协调器提供的耦合参数。None = 无耦合（单区独立求解）。
    member_zones : list[str] or None
        超区成员 zone 列表。None = 细粒度单区（Z = {district_id}）；
        给出时 Z = member_zones（超区级联合优化）。

    Returns
    -------
    pyo.ConcreteModel
        区级 LP 模型。
    """
    zone_ids = list(model_input.zone_ids)
    # 确定本区覆盖的 zone 集合
    if member_zones:
        for z in member_zones:
            if z not in zone_ids:
                raise ValueError(
                    f"member_zone={z!r} not in model_input.zone_ids={zone_ids}"
                )
        covered_zones = list(member_zones)
    else:
        if district_id not in zone_ids:
            raise ValueError(
                f"district_id={district_id!r} not in model_input.zone_ids={zone_ids}"
            )
        covered_zones = [district_id]

    # zone → 列索引映射（用于从 ModelInput 切片）
    z_idx_map = {z: zone_ids.index(z) for z in covered_zones}

    m = pyo.ConcreteModel()
    m._config = config
    m._district_id = district_id

    # -- Sets ----------------------------------------------------------------
    m.T = pyo.Set(initialize=model_input.timesteps)
    m.Z = pyo.Set(initialize=covered_zones)
    m.I = pyo.Set(initialize=model_input.source_ids)
    m.S = pyo.Set(initialize=model_input.storage_ids)

    # 管段集合：所有与本区相连的管段（区内 + 跨区）。
    # m.P = {0..n-1} 与 ``m._pipe_defs``（有序 PipeDef 列表）按序对齐。
    # 区内管段（两端均在 covered_zones 内）的 q⁺/q⁻ 为局部决策变量；
    # 跨区管段（恰好一端在本区）的 q⁺/q⁻ 为耦合变量——协调器提供共识值，
    # 增广拉格朗日项强制对齐。
    covered_set = set(covered_zones)
    all_pipes: list[Any] = []
    for p in config.spatial.network.pipes:
        if p.from_zone in covered_set or p.to_zone in covered_set:
            all_pipes.append(p)
    m.P = pyo.Set(initialize=range(len(all_pipes)))
    m._pipe_defs = all_pipes  # 与 P 索引对齐的有序管段定义

    # -- Params from ModelInput（本区切片）----------------------------------
    m.demand = pyo.Param(
        m.T, m.Z,
        initialize={
            (t, z): float(model_input.demand[ti, z_idx_map[z]])
            for ti, t in enumerate(model_input.timesteps)
            for z in covered_zones
        },
    )

    # 温度分级需求（C14 梯级约束）——本区切片
    if model_input.demand_high_grade is not None:
        m.demand_high_grade = pyo.Param(
            m.T, m.Z,
            initialize={
                (t, z): float(model_input.demand_high_grade[ti, z_idx_map[z]])
                for ti, t in enumerate(model_input.timesteps)
                for z in covered_zones
            },
        )
    if model_input.demand_low_grade is not None:
        m.demand_low_grade = pyo.Param(
            m.T, m.Z,
            initialize={
                (t, z): float(model_input.demand_low_grade[ti, z_idx_map[z]])
                for ti, t in enumerate(model_input.timesteps)
                for z in covered_zones
            },
        )

    m.T_ambient = pyo.Param(
        m.T,
        initialize={
            t: float(model_input.T_ambient[ti])
            for ti, t in enumerate(model_input.timesteps)
        },
    )
    m.electricity_price = pyo.Param(
        m.T,
        initialize={
            t: float(model_input.electricity_price[ti])
            for ti, t in enumerate(model_input.timesteps)
        },
    )

    # -- 风电逐时可用率（S7）------------------------------------------------
    if model_input.wind_capacity_factor is not None:
        m.wind_capacity_factor = pyo.Param(
            m.T,
            initialize={
                t: float(model_input.wind_capacity_factor[ti])
                for ti, t in enumerate(model_input.timesteps)
            },
        )
        m.wind_sources = pyo.Set(
            initialize=[
                i for i in model_input.source_ids if _is_wind_source(i, config)
            ]
        )

    # -- 溴化锂余热逐时上限 -------------------------------------------------
    if model_input.waste_heat_factor is not None:
        m.waste_heat_factor = pyo.Param(
            m.T,
            initialize={
                t: float(model_input.waste_heat_factor[ti])
                for ti, t in enumerate(model_input.timesteps)
            },
        )
        m.waste_heat_sources = pyo.Set(
            initialize=[
                i for i in model_input.source_ids if i == "absorption_chiller"
            ]
        )

    # -- 建筑热动态参数（运行 LP 模式）--------------------------------------
    if model_input.building_C_MW_per_K_per_h is not None:
        m.building_C_MW_per_K_per_h = pyo.Param(
            m.Z,
            initialize={z: float(model_input.building_C_MW_per_K_per_h[z_idx_map[z]])
                       for z in covered_zones},
        )
    if model_input.building_UA_MW_per_K is not None:
        m.building_UA_MW_per_K = pyo.Param(
            m.Z,
            initialize={z: float(model_input.building_UA_MW_per_K[z_idx_map[z]])
                       for z in covered_zones},
        )
    if model_input.building_T_setpoint_C is not None:
        m.T_setpoint_z = pyo.Param(
            m.Z,
            initialize={z: float(model_input.building_T_setpoint_C[z_idx_map[z]])
                       for z in covered_zones},
        )
        m.T_indoor_init = pyo.Param(
            m.Z,
            initialize={z: float(model_input.building_T_setpoint_C[z_idx_map[z]])
                       for z in covered_zones},
        )

    # -- 制冷能力子集热参数（方案 A 2026-08-13）----------------------------
    if model_input.building_C_cooling_MW_per_K_per_h is not None:
        m.building_C_cooling_MW_per_K_per_h = pyo.Param(
            m.Z,
            initialize={
                z: float(model_input.building_C_cooling_MW_per_K_per_h[z_idx_map[z]])
                for z in covered_zones
            },
        )
    if model_input.building_UA_cooling_MW_per_K is not None:
        m.building_UA_cooling_MW_per_K = pyo.Param(
            m.Z,
            initialize={
                z: float(model_input.building_UA_cooling_MW_per_K[z_idx_map[z]])
                for z in covered_zones
            },
        )
    if model_input.building_T_setpoint_cooling_C is not None:
        m.T_setpoint_cooling_z = pyo.Param(
            m.Z,
            initialize={
                z: float(model_input.building_T_setpoint_cooling_C[z_idx_map[z]])
                for z in covered_zones
            },
        )
    if (
        model_input.cooling_mask is not None
        and model_input.building_C_cooling_MW_per_K_per_h is not None
    ):
        m.cooling_mask_t = pyo.Param(
            m.T,
            initialize={
                t: int(model_input.cooling_mask[ti])
                for ti, t in enumerate(m.T)
            },
            within=pyo.Binary,
        )

    # -- 热源品位温度（C6 供温可行性 + C12 高品位门控）-----------------------
    _grade_temp_map = getattr(config.network_params, "grade_temp_map", None) or {
        "high": 120.0,
        "medium": 75.0,
        "low": 55.0,
    }
    m.source_t_max = pyo.Param(
        m.I,
        initialize={
            i: _grade_temp_map.get(_source_grade(i, config), 90.0)
            for i in model_input.source_ids
        },
    )

    # -- 供温可行性矩阵 C6 --
    _curve = _get_heating_curve(config)
    feasible_init: dict[tuple[int, str], float] = {}
    for ti, t in enumerate(model_input.timesteps):
        t_req = _curve.t_supply(float(model_input.T_ambient[ti]))
        for i in model_input.source_ids:
            feasible_init[(t, i)] = (
                1.0 if pyo.value(m.source_t_max[i]) >= t_req else 0.0
            )
    m.feasible = pyo.Param(
        m.T, m.I, initialize=feasible_init, within=pyo.Binary
    )

    # -- 换热站热损（C2 到达端折减 + C18 容量）------------------------------
    _substations = getattr(config, "substations", None) or []
    if _substations:
        # 聚合本区全部 member zone 的换热站
        _sub_cap_by_zone: dict[str, float] = dict.fromkeys(covered_zones, 0.0)
        _sub_loss_num_by_zone: dict[str, float] = dict.fromkeys(covered_zones, 0.0)
        _sub_loss_den_by_zone: dict[str, float] = dict.fromkeys(covered_zones, 0.0)
        for _st in _substations:
            if _st.zone_id in covered_set:
                _sub_cap_by_zone[_st.zone_id] += (
                    _st.capacity_MW * _st.delta_T_ratio
                )
                _sub_loss_num_by_zone[_st.zone_id] += (
                    _st.heat_loss_pct * _st.capacity_MW
                )
                _sub_loss_den_by_zone[_st.zone_id] += _st.capacity_MW
        m._substation_capacity = pyo.Param(
            m.Z, initialize={z: _sub_cap_by_zone[z] for z in covered_zones},
        )
        m._substation_loss = pyo.Param(
            m.Z,
            initialize={
                z: (
                    _sub_loss_num_by_zone[z] / _sub_loss_den_by_zone[z]
                    if _sub_loss_den_by_zone[z] > 0.0 else 0.0
                )
                for z in covered_zones
            },
        )

    # -- 燃料成本 -----------------------------------------------------------
    _fuel_defaults = {
        "coal_chp": config.economic.fuel_prices.coal_CNY_per_MWh,
        "gas_boiler": config.economic.fuel_prices.natural_gas_CNY_per_MWh,
        "biomass_boiler": config.economic.fuel_prices.biomass_CNY_per_MWh,
    }
    _elec_price = config.economic.electricity_price_CNY_per_MWh
    m.fuel_cost = pyo.Param(
        m.I,
        initialize={
            i: _resolve_fuel_cost(i, _fuel_defaults, _elec_price)
            for i in model_input.source_ids
        },
    )

    # -- 热源效率 / 排放 / 爬坡 --------------------------------------------
    _eff_init: dict[str, float] = {}
    _emission_init: dict[str, float] = {}
    _ramp_init: dict[str, float] = {}
    _te = config.techno_economic
    for i in model_input.source_ids:
        default_eff: float = 0.85
        default_emission: float = 0.0
        default_ramp: float = 0.03
        if _te is not None:
            sp = _te.source_params.get(i)
            if sp is not None:
                default_eff = sp.efficiency if sp.efficiency else 0.85
                ef = sp.emission_factor_tCO2_per_MWh
                default_emission = ef if ef else 0.0
                default_ramp = sp.ramp_rate_pct_per_h
        _eff_init[i] = default_eff
        _emission_init[i] = default_emission
        _ramp_init[i] = default_ramp

    m.efficiency = pyo.Param(m.I, initialize=_eff_init)
    m.emission_factor = pyo.Param(m.I, initialize=_emission_init)
    m.ramp_rate = pyo.Param(m.I, initialize=_ramp_init)
    m.min_up_hours = pyo.Param(
        m.I, initialize=dict.fromkeys(model_input.source_ids, 0),
    )

    # -- CHP 最低稳燃出力（O8）---------------------------------------------
    _chp_units: list[str] = []
    _min_load_pct: dict[str, float] = {}
    if _te is not None:
        for sid in model_input.source_ids:
            sp = _te.source_params.get(sid)
            if sp is not None and sp.source_type == "must_run":
                _chp_units.append(sid)
                _min_load_pct[sid] = sp.min_load_pct
    if _chp_units:
        m._chp_units = pyo.Set(initialize=_chp_units)
        m.min_load_pct = pyo.Param(
            m.I,
            initialize={i: _min_load_pct.get(i, 0.0) for i in model_input.source_ids},
        )

    # -- 生物质年度总量上限 -------------------------------------------------
    _biomass_caps: dict[str, float] = {}
    if _te is not None:
        for sid in model_input.source_ids:
            sp = _te.source_params.get(sid)
            if sp is not None and sp.biomass_annual_mwh is not None:
                _biomass_caps[sid] = sp.biomass_annual_mwh
    if _biomass_caps:
        m._biomass_caps = _biomass_caps

    # -- 储热参数 -----------------------------------------------------------
    _sp = (
        config.techno_economic.storage_params
        if config.techno_economic is not None
        else {}
    )
    _storage_rte: dict[str, float] = {}
    _storage_sigma: dict[str, float] = {}
    _storage_cap: dict[str, float] = {}
    _storage_c_rate: dict[str, float] = {}
    _charge_threshold: dict[str, float] = {}
    for s in model_input.storage_ids:
        stp = _sp.get(s)
        _storage_rte[s] = (
            stp.rte if stp is not None else (0.85 if s == "cold_storage" else 0.88)
        )
        _storage_sigma[s] = (
            stp.self_discharge_rate_per_h if stp is not None else 0.002
        )
        _storage_cap[s] = stp.capacity_MWh if stp is not None else 100.0
        _storage_c_rate[s] = stp.c_rate if stp is not None else 0.3
        if stp is not None and stp.charge_temp_threshold_C is not None:
            _charge_threshold[s] = stp.charge_temp_threshold_C
        elif s == "thermochemical":
            _charge_threshold[s] = 150.0

    m.storage_rte = pyo.Param(m.S, initialize=_storage_rte)
    m.storage_self_discharge = pyo.Param(m.S, initialize=_storage_sigma)
    m.storage_c_rate = pyo.Param(m.S, initialize=_storage_c_rate)
    m.storage_cap = pyo.Param(
        m.S, m.Z,
        initialize={
            (s, z): (
                float(model_input.zone_cold_storage_MWh[z_idx_map[z]])
                if s == "cold_storage"
                and model_input.zone_cold_storage_MWh is not None
                else _storage_cap[s]
            )
            for s in model_input.storage_ids
            for z in covered_zones
        },
    )
    if model_input.zone_cold_storage_power_MW is not None:
        m.zone_cold_storage_power = pyo.Param(
            m.Z,
            initialize={
                z: float(model_input.zone_cold_storage_power_MW[z_idx_map[z]])
                for z in covered_zones
            },
        )
    if _charge_threshold:
        m.storage_charge_temp_threshold = pyo.Param(
            m.S, initialize=_charge_threshold
        )

    # -- 管网参数（管损常量 + 泵耗）-----------------------------------------
    if len(all_pipes) > 0:
        m.pipe_length = pyo.Param(
            m.P, initialize={p: all_pipes[p].length_m for p in m.P},
        )
        m.pipe_heat_loss_coef = pyo.Param(
            m.P,
            initialize=dict.fromkeys(
                m.P,
                config.network_params.heat_loss_coefficient_W_per_mK_default,
            ),
        )
        _loss_coef = float(
            config.network_params.heat_loss_coefficient_W_per_mK_default
        )
        _supply_c = float(config.network_params.supply_temp_C)
        _return_c = float(
            getattr(config.network_params, "return_temp_C", 45.0)
        )
        _ground_c = float(config.network_params.ground_temp_C)
        _t_avg = (_supply_c + _return_c) / 2.0
        m.pipe_loss = pyo.Param(
            m.P,
            initialize={
                p: _loss_coef * all_pipes[p].length_m * (_t_avg - _ground_c) / 1e6
                for p in m.P
            },
        )
    m.T_supply = pyo.Param(initialize=config.network_params.supply_temp_C)
    m.T_ground = pyo.Param(initialize=config.network_params.ground_temp_C)

    # -- 舒适带参数 ----------------------------------------------------------
    m.comfort_T_min = pyo.Param(initialize=config.comfort.T_min)
    m.comfort_T_max = pyo.Param(initialize=config.comfort.T_max)

    # -- 容量 Param（默认无界；由 _fix_district_capacities 替换）--------------
    m.x_capacity = pyo.Param(
        m.I, m.Z,
        initialize={
            (i, z): 1e9 for i in model_input.source_ids for z in covered_zones
        },
        mutable=True,
    )

    # -- 决策变量 -----------------------------------------------------------
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    # 管段流（S1 D57）——区内 + 跨区管段均为变量
    m.q_plus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m.q_minus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m.w_p = pyo.Var(m.P, domain=pyo.NonNegativeReals)

    # -- 电网交换变量 -------------------------------------------------------
    _has_grid_electric = any(
        _is_grid_electric(i) for i in model_input.source_ids
    )
    if _has_grid_electric:
        m.x_grid_import = pyo.Var(m.T, domain=pyo.NonNegativeReals)
        m.x_grid_export = pyo.Var(m.T, domain=pyo.NonNegativeReals)

    # -- 室内温度变量（运行 LP 模式）----------------------------------------
    if model_input.building_C_MW_per_K_per_h is not None:
        m.x_T_indoor = pyo.Var(m.T, m.Z, domain=pyo.NonNegativeReals)

    # -- 碳捕集装置 ---------------------------------------------------------
    _has_combustion = any(
        pyo.value(m.emission_factor[i]) > 0 for i in m.I
    )
    if _has_combustion:
        from thermanexus.physics.capture_unit import CarbonCaptureUnit
        m._capture_unit = CarbonCaptureUnit()

    # -- 投资定径管径（S1 T5 P2-15）----------------------------------------
    # 必须在 dispatch() 之前挂载——vel_cap 等构建期约束按回填管径烘焙。
    m._pipe_diameter_mm = pipe_diameter_mm

    # -- 约束工厂调度 -------------------------------------------------------
    dispatch(m, config, model_input, OPERATION_CONSTRAINTS)

    # -- 固定容量 -----------------------------------------------------------
    _fix_district_capacities(m, capacities)

    # -- 固定储热容量与初始 SOC --------------------------------------------
    if storage_capacities is not None or initial_soc is not None:
        _fix_district_storage(m, storage_capacities, initial_soc)

    # -- 增广拉格朗日耦合项 -------------------------------------------------
    if coupling_params is not None:
        _add_augmented_lagrangian(m, coupling_params)

    logger.info(
        "District model built: district=%s, T=%d, I=%d, S=%d, P=%d, "
        "coupling=%s",
        district_id, len(m.T), len(m.I), len(m.S), len(m.P),
        coupling_params is not None,
    )
    return m


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _fix_district_capacities(
    model: pyo.ConcreteModel,
    capacities: dict[str, dict[str, float]],
) -> None:
    """固定区级 LP 容量（本区全部 Z）。

    与 ``operation.fix_capacities()`` 语义相同。删除默认 ``x_capacity`` (1e9)
    与旧 ``capacity_limit``，按 ``capacities`` 重建——旧约束闭包捕获旧 Param
    对象，必须删除重建。
    """
    if hasattr(model, "capacity_limit"):
        model.del_component("capacity_limit")
    model.del_component("x_capacity")
    model.x_capacity = pyo.Param(
        model.I, model.Z,
        initialize={
            (i, z): capacities.get(i, {}).get(z, 0.0)
            for i in model.I for z in model.Z
        },
    )

    def _district_capacity_rule(
        m: pyo.ConcreteModel, t: object, i: object, z: object
    ) -> object:
        cap: object = m.x_capacity[i, z]
        if hasattr(m, "wind_sources") and i in m.wind_sources:
            cap = m.wind_capacity_factor[t] * cap
        if hasattr(m, "waste_heat_sources") and i in m.waste_heat_sources:
            cap = m.waste_heat_factor[t] * cap
        return m.x_out[t, i, z] <= cap

    model.capacity_limit = pyo.Constraint(
        model.T, model.I, model.Z, rule=_district_capacity_rule
    )


def _fix_district_storage(
    model: pyo.ConcreteModel,
    storage_capacities: dict[str, dict[str, float]] | None = None,
    initial_soc: dict[str, dict[str, float]] | None = None,
) -> None:
    """固定区级 LP 储热容量与初始 SOC。

    与 ``operation.fix_storage()`` 语义相同。
    """
    if storage_capacities is not None:
        # 重建 storage_cap Param（本区全部 Z）
        _old_cap = {
            (s, z): pyo.value(model.storage_cap[s, z])
            for s in model.S for z in model.Z
        }
        model.del_component("storage_cap")
        model.storage_cap = pyo.Param(
            model.S, model.Z,
            initialize={
                (s, z): (
                    _old_cap.get((s, z), 0.0)
                    if s == "cold_storage"
                    and "cold_storage" not in storage_capacities
                    else storage_capacities.get(str(s), {}).get(str(z), 0.0)
                )
                for s in model.S for z in model.Z
            },
        )
        # 重建引用 storage_cap 的约束
        if hasattr(model, "soc_upper"):
            model.del_component("soc_upper")

            def _fixed_soc_upper_rule(
                m: pyo.ConcreteModel, t: object, s: object, z: object
            ) -> object:
                return m.x_soc[t, s, z] <= m.storage_cap[s, z]

            model.soc_upper = pyo.Constraint(
                model.T, model.S, model.Z, rule=_fixed_soc_upper_rule
            )

    if initial_soc is not None:
        if hasattr(model, "soc_init_pin"):
            model.del_component("soc_init_pin")

        def _init_soc_rule(
            m: pyo.ConcreteModel, s: object, z: object
        ) -> object:
            return (
                m.x_soc[m.T.first(), s, z]
                == initial_soc.get(str(s), {}).get(str(z), 0.0)
            )

        model.soc_init_pin = pyo.Constraint(
            model.S, model.Z, rule=_init_soc_rule
        )


def _add_augmented_lagrangian(
    model: pyo.ConcreteModel,
    coupling_params: DistrictCouplingParams,
) -> None:
    """添加增广拉格朗日耦合项到区级模型目标函数。

    先调用 ``build_cost_objective`` 构建基础成本目标，再将增广
    拉格朗日项叠加到目标函数上。最终目标::

        min  f_cost + L_aug

    其中增广拉格朗日项::

        L_aug = Σ_{p,t} [ λ_p,t · (q_p,t − q*_p,t) + (ρ/2) · (q_p,t − q*_p,t)² ]
              + λ_grid · (x_grid − x*_grid) + (ρ/2) · (x_grid − x*_grid)²

    q* 为协调器广播的管段流共识值，x* 为电网交换共识值，λ 为对偶变量，
    ρ 为罚参数。

    Parameters
    ----------
    model : pyo.ConcreteModel
        区级 LP 模型（需含 ``q_plus``, ``q_minus``, 可选 ``x_grid_import``）。
    coupling_params : DistrictCouplingParams
        协调器提供的耦合参数。
    """
    rho = coupling_params.rho

    # 跨区管段判定：恰好一端在本区
    district_id = model._district_id
    cross_pipe_local: dict[int, int] = {}  # local_p_idx -> global_pipe_id
    for p in model.P:
        pipe = model._pipe_defs[p]
        is_intra = (
            pipe.from_zone == district_id and pipe.to_zone == district_id
        )
        if not is_intra:
            # 跨区管段：p 为局部索引，需映射到全局 pipe_id
            # 协调器按全局 pipe_id 索引——此处需找到全局索引
            cross_pipe_local[p] = _find_global_pipe_id(
                pipe, model._config, district_id
            )

    # 构建基础成本目标（attach model.cost_expr + model.objective）
    build_cost_objective(model, model._config)

    def _aug_lag_rule(m: pyo.ConcreteModel) -> object:
        total = 0.0
        # 管流耦合项
        for p_local, pipe_id in cross_pipe_local.items():
            for t in m.T:
                q_plus_star, q_minus_star = coupling_params.pipe_flows.get(
                    (pipe_id, t), (0.0, 0.0)
                )
                lam = coupling_params.dual_pipe.get((pipe_id, t), 0.0)
                diff_plus = m.q_plus[t, p_local] - q_plus_star
                diff_minus = m.q_minus[t, p_local] - q_minus_star
                total += (
                    lam * (diff_plus + diff_minus)
                    + (rho / 2.0) * (diff_plus * diff_plus + diff_minus * diff_minus)
                )
        # 电网耦合项（总量级）
        if (
            hasattr(m, "x_grid_import")
            and coupling_params.dual_grid != 0.0
        ):
            # 区级总电网购电/售电与共识值对齐
            total_import = sum(m.x_grid_import[t] for t in m.T)
            total_export = sum(m.x_grid_export[t] for t in m.T)
            diff_import = total_import - coupling_params.grid_import
            diff_export = total_export - coupling_params.grid_export
            total += (
                coupling_params.dual_grid * (diff_import + diff_export)
                + (rho / 2.0) * (diff_import * diff_import + diff_export * diff_export)
            )
        return total

    # 叠加增广拉格朗日项到基础成本目标
    # ``model.cost_expr`` 由 build_cost_objective 挂载（基础成本表达式），
    # 叠加后重建 objective 使求解器目标 = 成本 + 耦合惩罚。
    aug_expr = pyo.Expression(rule=_aug_lag_rule)
    model.del_component("objective")
    model.objective = pyo.Objective(
        expr=model.cost_expr + aug_expr,
        sense=pyo.minimize,
    )


def _find_global_pipe_id(
    pipe: Any,
    config: Config,
    district_id: str,
) -> int:
    """根据 PipeDef 查找全局 pipe_id（config.spatial.network.pipes 中的索引）。

    用于将局部管段索引映射到全局 pipe_id（协调器按全局索引通信）。
    """
    for idx, p in enumerate(config.spatial.network.pipes):
        if (
            p.from_zone == pipe.from_zone
            and p.to_zone == pipe.to_zone
            and abs(p.length_m - pipe.length_m) < 1e-6
        ):
            return idx
    # 回退：按端点 + 长度查找（应总能命中）
    raise ValueError(
        f"Cannot find global pipe_id for pipe {pipe.from_zone}->{pipe.to_zone} "
        f"(length={pipe.length_m})"
    )


# ---------------------------------------------------------------------------
# Coordinator (ADMM)
# ---------------------------------------------------------------------------

def solve_district_decomposition(
    config: Config,
    model_input: ModelInput,
    capacities: dict[str, dict[str, float]],
    pipe_diameter_mm: dict[int, float],
    storage_capacities: dict[str, dict[str, float]] | None = None,
    initial_soc: dict[str, dict[str, float]] | None = None,
    max_iter: int = 50,
    tol_objective: float = 1e-4,
    tol_coupling: float = 1e-3,
    rho: float = 1.0,
    verbose: bool = True,
    district_groups: dict[str, list[str]] | None = None,
) -> DistrictDecompositionResult:
    """按区分解 + ADMM 协调求解运行 LP。

    主入口：构建区级子问题 → ADMM 迭代 → 收敛判断。

    ADMM 迭代流程：
        1. 协调器广播：q+/q- 共识值 + x_grid_import/export + 对偶变量 λ
        2. 并行求解（SLURM array）：每区求解局部 LP（含增广拉格朗日耦合项）
        3. 聚合：收集各区 x_chp_elec, x_capture_elec, x_out（电网电热源）
        4. 更新全局变量：求解电网交换子问题
        5. 对偶更新：λ^{k+1} = λ^k + ρ·(actual − target)
        6. 收敛判断：耦合违反量 < 1e-3 MW → 停止

    Parameters
    ----------
    config : Config
        场景配置。
    model_input : ModelInput
        全系统数据注入。
    capacities : dict
        {source_id: {zone_id: capacity_mw}} — 投资 LP 容量。
    pipe_diameter_mm : dict
        投资定径管径 {p: mm}。
    storage_capacities : dict or None
        储热容量。
    initial_soc : dict or None
        季初 SOC。
    max_iter : int
        最大 ADMM 迭代次数。
    tol_objective : float
        目标函数相对变化收敛容差。
    tol_coupling : float
        耦合违反量收敛容差 [MW]。
    rho : float
        ADMM 罚参数。
    verbose : bool
        是否输出迭代日志。
    district_groups : dict[str, list[str]] or None
        区分组 {district_id: [zone_ids]}。None = 细粒度 per-zone 分组
        （每 zone 一个子问题）；给出时按超区/自定义分组，每个子问题
        联合优化其 member zones（含跨 zone 末端管）。

    Returns
    -------
    DistrictDecompositionResult
        求解结果（含各区子问题结果和迭代历史）。
    """
    t_start = time.perf_counter()

    # -- 识别跨区管段（耦合变量）--
    cross_pipes = _identify_cross_district_pipes(
        config, model_input, district_groups=district_groups,
    )

    if not cross_pipes:
        # 无跨区管段——退化为单区求解（全区 LP）
        logger.info("No cross-district pipes found — solving as single district")
        return _solve_as_single_district(
            config, model_input, capacities, pipe_diameter_mm,
            storage_capacities, initial_soc, t_start, verbose,
        )

    with profiling.timed("district.solve_decomposition"):
        # -- 初始化耦合变量 --
        # 管段流共识值：每对相邻区的 q+/q- 值
        pipe_flows_consensus: dict[tuple[int, int], tuple[float, float]] = {}
        dual_pipe: dict[tuple[int, int], float] = {}
        for p, _ in cross_pipes:
            for t in model_input.timesteps:
                pipe_flows_consensus[(p, t)] = (0.0, 0.0)
                dual_pipe[(p, t)] = 0.0

        # 电网交换共识值与对偶变量
        grid_import_consensus = 0.0
        grid_export_consensus = 0.0
        dual_grid_import = 0.0
        dual_grid_export = 0.0

        # -- ADMM 迭代 --
        prev_objective = float("inf")
        iterations: list[dict[str, Any]] = []
        district_results: dict[str, DistrictSubproblemResult] = {}
        status = "max_iter"

        for k in range(max_iter):
            t_iter = time.perf_counter()

            # Step 1: 构建耦合参数
            coupling_params = DistrictCouplingParams(
                pipe_flows=pipe_flows_consensus,
                grid_import=grid_import_consensus,
                grid_export=grid_export_consensus,
                dual_pipe=dual_pipe,
                dual_grid=dual_grid_import,
                rho=rho,
            )

            # Step 2: 并行求解各区（此处为串行循环，生产环境替换为 SLURM array）
            district_results = {}
            total_objective = 0.0
            all_optimal = True

            # 区分组：外部传入（超区）优先，否则 per-zone 细分
            if district_groups is None:
                district_groups = _group_zones_to_districts(
                    config, model_input, cross_pipes,
                )

            for district_id, zone_ids in district_groups.items():
                # 构建区级子问题（member_zones 覆盖该组全部 zone）
                model = build_district_model(
                    config=config,
                    model_input=model_input,
                    district_id=district_id,
                    capacities=capacities,
                    pipe_diameter_mm=pipe_diameter_mm,
                    storage_capacities=storage_capacities,
                    initial_soc=initial_soc,
                    coupling_params=coupling_params,
                    member_zones=zone_ids,
                )

                # 求解区级 LP
                with profiling.timed(f"district.admm_iter.{k}.solve"):
                    solve_result = solve(
                        model,
                        objective="cost",
                        solver_timeout_s=300,
                    )

                # 提取区级结果
                grid_import, grid_export = _extract_grid_from_model(model)
                district_result = DistrictSubproblemResult(
                    district_id=district_id,
                    status=solve_result.status,
                    objective=solve_result.objective or 0.0,
                    dispatch=_extract_dispatch_from_model(model, zone_ids),
                    storage_soc=_extract_storage_soc_from_model(model, zone_ids),
                    pipe_flows=_extract_pipe_flows_from_model(model),
                    grid_import=grid_import,
                    grid_export=grid_export,
                    solve_time_s=solve_result.solver_time_s,
                )
                district_results[district_id] = district_result
                total_objective += district_result.objective

                if solve_result.status != "optimal":
                    all_optimal = False
                    logger.warning(
                        "District %s subproblem not optimal: %s",
                        district_id, solve_result.status,
                    )

            # Step 3: 聚合管段流（计算耦合违反量）
            pipe_violations = _compute_pipe_flow_violations(
                district_results, cross_pipes, model_input.timesteps,
            )

            # Step 4: 计算电网交换耦合违反量（实际 vs 共识值）
            grid_violation = _update_grid_consensus(
                district_results,
                grid_import_consensus=grid_import_consensus,
                grid_export_consensus=grid_export_consensus,
            )

            # Step 5: 对偶变量更新
            dual_pipe, dual_grid_import, dual_grid_export = _update_dual_variables(
                dual_pipe=dual_pipe,
                dual_grid_import=dual_grid_import,
                dual_grid_export=dual_grid_export,
                district_results=district_results,
                pipe_flows_consensus=pipe_flows_consensus,
                grid_import_consensus=grid_import_consensus,
                grid_export_consensus=grid_export_consensus,
                cross_pipes=cross_pipes,
                timesteps=model_input.timesteps,
                rho=rho,
            )

            # 更新管段流共识值（取相邻区平均值）
            _update_pipe_flows_consensus(
                pipe_flows_consensus, district_results, cross_pipes, model_input.timesteps,
            )

            # 更新电网交换共识值
            grid_import_consensus, grid_export_consensus = _compute_grid_consensus(
                district_results,
            )

            iter_time = time.perf_counter() - t_iter

            # 计算最大耦合违反量
            max_pipe_violation = max(pipe_violations.values()) if pipe_violations else 0.0
            max_coupling_violation = max(max_pipe_violation, abs(grid_violation))

            # 记录迭代历史
            iter_record = {
                "iteration": k,
                "objective": total_objective,
                "max_coupling_violation": max_coupling_violation,
                "pipe_violations": pipe_violations,
                "grid_violation": grid_violation,
                "solve_time_s": iter_time,
                "all_optimal": all_optimal,
            }
            iterations.append(iter_record)

            if verbose:
                logger.info(
                    "ADMM iter %d: obj=%.4f, max_coupling_viol=%.6f MW, "
                    "grid_viol=%.6f MW, time=%.2fs",
                    k, total_objective, max_coupling_violation, grid_violation, iter_time,
                )

            # Step 6: 收敛判断
            obj_change = abs(total_objective - prev_objective) / max(abs(prev_objective), 1e-10)

            if obj_change < tol_objective and max_coupling_violation < tol_coupling:
                if verbose:
                    logger.info(
                        "ADMM converged at iter %d: obj_change=%.2e, "
                        "coupling_viol=%.6f MW",
                        k, obj_change, max_coupling_violation,
                    )
                total_time = time.perf_counter() - t_start
                return DistrictDecompositionResult(
                    status="optimal",
                    objective=total_objective,
                    district_results=district_results,
                    iterations=iterations,
                    total_time_s=total_time,
                )

            prev_objective = total_objective

        # 达到最大迭代次数
        total_time = time.perf_counter() - t_start
        logger.warning("ADMM reached max iterations (%d)", max_iter)
        return DistrictDecompositionResult(
            status=status,
            objective=prev_objective,
            district_results=district_results,
            iterations=iterations,
            total_time_s=total_time,
        )


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------


def _identify_cross_district_pipes(
    config: Config,
    model_input: ModelInput,
    district_groups: dict[str, list[str]] | None = None,
) -> list[tuple[int, str]]:
    """识别跨区管段——连接不同区的管道。

    区划分策略：基于 district_groups（超区分组或 per-zone）。
    跨区管段 = 两端属于**不同区**的管道。同一超区内的跨 zone 末端管
    不视为耦合变量（由超区子问题联合优化）。

    Parameters
    ----------
    config : Config
        场景配置。
    model_input : ModelInput
        全系统数据注入。
    district_groups : dict[str, list[str]] or None
        区分组 {district_id: [zone_ids]}。None = per-zone（每 zone 一区）。

    Returns
    -------
    list[tuple[int, str]]
        [(pipe_id, "zone_a->zone_b"), ...] 跨区管段列表。
    """
    zone_ids = set(model_input.zone_ids)

    # 构建 zone → district 映射
    zone_to_district: dict[str, str] = {}
    if district_groups is not None:
        for d_id, zones in district_groups.items():
            for z in zones:
                zone_to_district[z] = d_id
    else:
        # per-zone：每个 zone 自成一区
        for z in model_input.zone_ids:
            zone_to_district[z] = z

    cross_pipes: list[tuple[int, str]] = []
    for p_idx, pipe in enumerate(config.spatial.network.pipes):
        if pipe.from_zone not in zone_ids or pipe.to_zone not in zone_ids:
            continue
        za_district = zone_to_district.get(pipe.from_zone)
        zb_district = zone_to_district.get(pipe.to_zone)
        # 仅当两端属于不同区时才视为跨区耦合管段
        if za_district is not None and zb_district is not None and za_district != zb_district:
            cross_pipes.append(
                (p_idx, f"{pipe.from_zone}->{pipe.to_zone}"),
            )

    return cross_pipes


def _group_zones_to_districts(
    config: Config,
    model_input: ModelInput,
    cross_pipes: list[tuple[int, str]],
) -> dict[str, list[str]]:
    """将 zone 分组为区级子问题。

    当前策略：每个 zone 作为一个独立的区级子问题（细粒度分解）。
    未来可扩展为基于行政区划或管网拓扑的粗粒度分组。

    Parameters
    ----------
    config : Config
        场景配置。
    model_input : ModelInput
        全系统数据注入。
    cross_pipes : list[tuple[int, str]]
        跨区管段列表。

    Returns
    -------
    dict[str, list[str]]
        {district_id: [zone_ids]} 区级分组。
    """
    # 细粒度分解：每个 zone 一个子问题（district_id = zone_id）
    districts: dict[str, list[str]] = {}
    for z in model_input.zone_ids:
        districts[z] = [z]

    return districts


def _extract_pipe_flows_from_model(
    model: pyo.ConcreteModel,
) -> dict[tuple[int, int], tuple[float, float]]:
    """从求解后的模型中提取管段流。

    Parameters
    ----------
    model : pyo.ConcreteModel
        已求解的区级 LP 模型。

    Returns
    -------
    dict[tuple[int, int], tuple[float, float]]
        {(pipe_id, t): (q_plus, q_minus)} 管段流值 [MW]。
    """
    pipe_flows: dict[tuple[int, int], tuple[float, float]] = {}

    if not hasattr(model, "q_plus") or not hasattr(model, "q_minus"):
        return pipe_flows

    for p in model.P:
        for t in model.T:
            q_plus_val = pyo.value(model.q_plus[t, p], exception=False)
            q_minus_val = pyo.value(model.q_minus[t, p], exception=False)
            if q_plus_val is not None and q_minus_val is not None:
                pipe_flows[(p, t)] = (float(q_plus_val), float(q_minus_val))

    return pipe_flows


def _extract_grid_from_model(
    model: pyo.ConcreteModel,
) -> tuple[dict[int, float], dict[int, float]]:
    """从求解后的模型中提取电网交换（购电 + 售电）。

    Parameters
    ----------
    model : pyo.ConcreteModel
        已求解的区级 LP 模型。

    Returns
    -------
    tuple[dict[int, float], dict[int, float]]
        ({t: import_mw}, {t: export_mw}) — 购电/售电功率 [MW]。
    """
    grid_import: dict[int, float] = {}
    grid_export: dict[int, float] = {}

    for t in model.T:
        if hasattr(model, "x_grid_import"):
            val = pyo.value(model.x_grid_import[t], exception=False)
            if val is not None:
                grid_import[t] = float(val)
        if hasattr(model, "x_grid_export"):
            val = pyo.value(model.x_grid_export[t], exception=False)
            if val is not None:
                grid_export[t] = float(val)

    return grid_import, grid_export


def _extract_dispatch_from_model(
    model: pyo.ConcreteModel,
    zone_ids: list[str],
) -> dict[tuple[str, int], float]:
    """从求解后的模型中提取逐时出力。

    Parameters
    ----------
    model : pyo.ConcreteModel
        已求解的区级 LP 模型。
    zone_ids : list[str]
        该区的 zone 列表。

    Returns
    -------
    dict[tuple[str, int], float]
        {(source_id, t): mw} 逐时出力 [MW]。
    """
    dispatch: dict[tuple[str, int], float] = {}

    if not hasattr(model, "x_out"):
        return dispatch

    for i in model.I:
        for t in model.T:
            for z in zone_ids:
                if z in model.Z:
                    val = pyo.value(model.x_out[t, i, z], exception=False)
                    if val is not None and float(val) > 0.0:
                        dispatch[(i, t)] = float(val)

    return dispatch


def _extract_storage_soc_from_model(
    model: pyo.ConcreteModel,
    zone_ids: list[str],
) -> dict[tuple[str, int], float]:
    """从求解后的模型中提取储热 SOC。

    Parameters
    ----------
    model : pyo.ConcreteModel
        已求解的区级 LP 模型。
    zone_ids : list[str]
        该区的 zone 列表。

    Returns
    -------
    dict[tuple[str, int], float]
        {(storage_id, t): mwh} 储热 SOC [MWh]。
    """
    soc: dict[tuple[str, int], float] = {}

    if not hasattr(model, "x_soc"):
        return soc

    for s in model.S:
        for t in model.T:
            for z in zone_ids:
                if z in model.Z:
                    val = pyo.value(model.x_soc[t, s, z], exception=False)
                    if val is not None:
                        soc[(s, t)] = float(val)

    return soc


def _update_dual_variables(
    dual_pipe: dict[tuple[int, int], float],
    dual_grid_import: float,
    dual_grid_export: float,
    district_results: dict[str, DistrictSubproblemResult],
    pipe_flows_consensus: dict[tuple[int, int], tuple[float, float]],
    grid_import_consensus: float,
    grid_export_consensus: float,
    cross_pipes: list[tuple[int, str]],
    timesteps: Sequence[int],
    rho: float,
) -> tuple[dict[tuple[int, int], float], float, float]:
    """ADMM 对偶变量更新。

    对偶更新公式：
        λ^{k+1} = λ^k + ρ · (actual − target)

    其中 actual 为区级 LP 求解出的管段流/电网交换值，target 为共识值。

    Parameters
    ----------
    dual_pipe : dict
        当前管段流对偶变量。
    dual_grid_import : float
        当前电网购电对偶变量。
    dual_grid_export : float
        当前电网售电对偶变量。
    district_results : dict
        各区子问题求解结果。
    pipe_flows_consensus : dict
        当前管段流共识值。
    grid_import_consensus : float
        当前电网购电共识值。
    grid_export_consensus : float
        当前电网售电共识值。
    cross_pipes : list
        跨区管段列表。
    timesteps : Sequence[int]
        时间步序列。
    rho : float
        ADMM 罚参数。

    Returns
    -------
    tuple
        更新后的 (dual_pipe, dual_grid_import, dual_grid_export)。
    """
    # 管段流对偶更新
    new_dual_pipe = dict(dual_pipe)
    for p, _ in cross_pipes:
        for t in timesteps:
            key = (p, t)
            if key in new_dual_pipe:
                # 获取该区级 LP 的实际管段流
                actual_q_plus = 0.0
                actual_q_minus = 0.0
                for d_result in district_results.values():
                    if key in d_result.pipe_flows:
                        q_p, q_m = d_result.pipe_flows[key]
                        actual_q_plus += q_p
                        actual_q_minus += q_m

                # 共识值
                target_q_plus, target_q_minus = pipe_flows_consensus.get(
                    key, (0.0, 0.0),
                )

                # 对偶更新（分别对 q_plus 和 q_minus）
                # 使用平均违反量
                violation_plus = actual_q_plus - target_q_plus
                violation_minus = actual_q_minus - target_q_minus
                avg_violation = (violation_plus + violation_minus) / 2.0

                new_dual_pipe[key] = new_dual_pipe[key] + rho * avg_violation

    # 电网交换对偶更新
    total_grid_import = sum(
        sum(d_result.grid_import.values())
        for d_result in district_results.values()
    )
    total_grid_export = 0.0  # 简化：假设无售电

    new_dual_grid_import = dual_grid_import + rho * (
        total_grid_import - grid_import_consensus
    )
    new_dual_grid_export = dual_grid_export + rho * (
        total_grid_export - grid_export_consensus
    )

    return new_dual_pipe, new_dual_grid_import, new_dual_grid_export


def _compute_pipe_flow_violations(
    district_results: dict[str, DistrictSubproblemResult],
    cross_pipes: list[tuple[int, str]],
    timesteps: Sequence[int],
) -> dict[str, float]:
    """计算管段流耦合违反量。

    Parameters
    ----------
    district_results : dict
        各区子问题求解结果。
    cross_pipes : list
        跨区管段列表。
    timesteps : Sequence[int]
        时间步序列。

    Returns
    -------
    dict[str, float]
        各跨区管段的最大违反量 {pipe_key: max_violation_mw}。
    """
    violations: dict[str, float] = {}

    for p, pipe_label in cross_pipes:
        max_violation = 0.0
        for t in timesteps:
            # 收集所有区报告的该管段流值
            q_plus_values = []
            q_minus_values = []
            for d_result in district_results.values():
                if (p, t) in d_result.pipe_flows:
                    q_p, q_m = d_result.pipe_flows[(p, t)]
                    q_plus_values.append(q_p)
                    q_minus_values.append(q_m)

            if len(q_plus_values) >= 2:
                # 违反量 = 最大值 - 最小值（consensus 偏差）
                viol_plus = max(q_plus_values) - min(q_plus_values)
                viol_minus = max(q_minus_values) - min(q_minus_values)
                max_violation = max(max_violation, viol_plus, viol_minus)

        violations[pipe_label] = max_violation

    return violations


def _update_pipe_flows_consensus(
    pipe_flows_consensus: dict[tuple[int, int], tuple[float, float]],
    district_results: dict[str, DistrictSubproblemResult],
    cross_pipes: list[tuple[int, str]],
    timesteps: Sequence[int],
) -> None:
    """更新管段流共识值（取相邻区平均值）。

    Parameters
    ----------
    pipe_flows_consensus : dict
        管段流共识值（就地修改）。
    district_results : dict
        各区子问题求解结果。
    cross_pipes : list
        跨区管段列表。
    timesteps : Sequence[int]
        时间步序列。
    """
    for p, _ in cross_pipes:
        for t in timesteps:
            key = (p, t)
            q_plus_values = []
            q_minus_values = []

            for d_result in district_results.values():
                if key in d_result.pipe_flows:
                    q_p, q_m = d_result.pipe_flows[key]
                    q_plus_values.append(q_p)
                    q_minus_values.append(q_m)

            if q_plus_values:
                avg_q_plus = sum(q_plus_values) / len(q_plus_values)
                avg_q_minus = sum(q_minus_values) / len(q_minus_values)
                pipe_flows_consensus[key] = (avg_q_plus, avg_q_minus)


def _compute_grid_consensus(
    district_results: dict[str, DistrictSubproblemResult],
) -> tuple[float, float]:
    """计算电网交换共识值（取各区总和）。

    Parameters
    ----------
    district_results : dict
        各区子问题求解结果。

    Returns
    -------
    tuple[float, float]
        (grid_import_consensus, grid_export_consensus)。
    """
    total_import = sum(
        sum(d_result.grid_import.values())
        for d_result in district_results.values()
    )
    total_export = sum(
        sum(d_result.grid_export.values())
        for d_result in district_results.values()
    )

    return total_import, total_export


def _update_grid_consensus(
    district_results: dict[str, DistrictSubproblemResult],
    grid_import_consensus: float = 0.0,
    grid_export_consensus: float = 0.0,
) -> float:
    """计算电网交换耦合违反量（实际总量 vs 共识值）。

    违反量 = |Σ district 实际购电 - 共识购电| + |Σ district 实际售电 - 共识售电|。
    共识值为协调器广播的全局目标（初始为 0，迭代中由
    ``_compute_grid_consensus`` 更新为各区总和）。

    Parameters
    ----------
    district_results : dict
        各区子问题求解结果。
    grid_import_consensus : float
        协调器广播的购电共识值 [MW]。
    grid_export_consensus : float
        协调器广播的售电共识值 [MW]。

    Returns
    -------
    float
        电网交换违反量 [MW]（购电违反 + 售电违反）。
    """
    total_import = sum(
        sum(d_result.grid_import.values())
        for d_result in district_results.values()
    )
    total_export = sum(
        sum(d_result.grid_export.values())
        for d_result in district_results.values()
    )

    # 违反量 = 实际总量与共识值之差（非总量本身）
    violation = (
        abs(total_import - grid_import_consensus)
        + abs(total_export - grid_export_consensus)
    )
    return violation


def _solve_as_single_district(
    config: Config,
    model_input: ModelInput,
    capacities: dict[str, dict[str, float]],
    pipe_diameter_mm: dict[int, float],
    storage_capacities: dict[str, dict[str, float]] | None,
    initial_soc: dict[str, dict[str, float]] | None,
    t_start: float,
    verbose: bool,
) -> DistrictDecompositionResult:
    """无跨管段时退化为单区求解。

    Parameters
    ----------
    config : Config
        场景配置。
    model_input : ModelInput
        全系统数据注入。
    capacities : dict
        投资 LP 容量。
    pipe_diameter_mm : dict
        投资定径管径。
    storage_capacities : dict or None
        储热容量。
    initial_soc : dict or None
        季初 SOC。
    t_start : float
        开始时间戳。
    verbose : bool
        是否输出日志。

    Returns
    -------
    DistrictDecompositionResult
        求解结果。
    """
    from thermanexus.optimization.operation import build_operation_model

    model = build_operation_model(
        config, model_input, capacities, pipe_diameter_mm,
        storage_capacities, initial_soc,
    )

    solve_result = solve(model, objective="cost", solver_timeout_s=600)

    grid_import, grid_export = _extract_grid_from_model(model)
    district_result = DistrictSubproblemResult(
        district_id="single_district",
        status=solve_result.status,
        objective=solve_result.objective or 0.0,
        dispatch=_extract_dispatch_from_model(model, list(model_input.zone_ids)),
        storage_soc=_extract_storage_soc_from_model(model, list(model_input.zone_ids)),
        pipe_flows=_extract_pipe_flows_from_model(model),
        grid_import=grid_import,
        grid_export=grid_export,
        solve_time_s=solve_result.solver_time_s,
    )

    total_time = time.perf_counter() - t_start
    if verbose:
        logger.info(
            "Single district solved: status=%s, obj=%.4f, time=%.2fs",
            solve_result.status, solve_result.objective or 0.0, total_time,
        )

    return DistrictDecompositionResult(
        status=solve_result.status,
        objective=solve_result.objective or 0.0,
        district_results={"single_district": district_result},
        iterations=[],
        total_time_s=total_time,
    )


# ---------------------------------------------------------------------------
# Rolling horizon decomposition with warm-start
# ---------------------------------------------------------------------------


@dataclass
class DistrictWarmStart:
    """区级 ADMM 热启动状态——窗口间传递的解信息。

    前一个窗口收敛后，提取以下信息作为下一个窗口的初始值，
    使 ADMM 从接近最优的点起步（2-5 轮收敛 vs 冷启动 5-20 轮）。

    Attributes
    ----------
    pipe_flows_consensus : dict
        管段流共识值 {(pipe_id, t): (q_plus, q_minus)} [MW]。
    dual_pipe : dict
        管段流对偶变量 {(pipe_id, t): lambda}。
    dual_grid_import : float
        电网购电对偶变量。
    dual_grid_export : float
        电网售电对偶变量。
    final_soc : dict
        窗口末 SOC {storage_id: {zone_id: soc_mwh}} —— 作为下一窗口
        初始 SOC 注入 ``initial_soc``。
    """

    pipe_flows_consensus: dict[tuple[int, int], tuple[float, float]] = field(
        default_factory=dict
    )
    dual_pipe: dict[tuple[int, int], float] = field(default_factory=dict)
    dual_grid_import: float = 0.0
    dual_grid_export: float = 0.0
    final_soc: dict[str, dict[str, float]] = field(default_factory=dict)


def _warmstart_district_model(
    model: pyo.ConcreteModel,
    prev_district_result: DistrictSubproblemResult | None,
    district_id: str,
) -> None:
    """用前一个窗口的解初始化当前窗口的区级模型变量值。

    初始化顺序：x_out → q+/q- → x_soc → 对偶变量。
    通过设置 ``.value`` 属性为下一轮 LP 求解提供 hint（HiGHS 的 MIP
    热启动机制对 LP 同样有效——好的初始基可加速对偶单纯形）。

    Parameters
    ----------
    model : pyo.ConcreteModel
        当前窗口的区级 LP 模型（刚构建，未求解）。
    prev_district_result : DistrictSubproblemResult or None
        同一 district 在前一窗口的求解结果。None = 无热启动（首窗口）。
    district_id : str
        当前区标识符。
    """
    if prev_district_result is None:
        return

    # 1. 热源出力 x_out[t, i, z]
    if hasattr(model, "x_out"):
        for i in model.I:
            for t in model.T:
                for z in model.Z:
                    val = prev_district_result.dispatch.get((i, t))
                    if val is not None:
                        model.x_out[t, i, z].set_value(val)

    # 2. 管段流 q+/q-[t, p]
    if hasattr(model, "q_plus") and hasattr(model, "q_minus"):
        for p in model.P:
            for t in model.T:
                pipe_key = (p, t)
                if pipe_key in prev_district_result.pipe_flows:
                    q_p, q_m = prev_district_result.pipe_flows[pipe_key]
                    model.q_plus[t, p].set_value(q_p)
                    model.q_minus[t, p].set_value(q_m)

    # 3. 储热 SOC x_soc[t, s, z]
    if hasattr(model, "x_soc"):
        for s in model.S:
            for t in model.T:
                for z in model.Z:
                    val = prev_district_result.storage_soc.get((s, t))
                    if val is not None:
                        model.x_soc[t, s, z].set_value(val)


def _extract_window_warmstart(
    district_results: dict[str, DistrictSubproblemResult],
    pipe_flows_consensus: dict[tuple[int, int], tuple[float, float]],
    dual_pipe: dict[tuple[int, int], float],
    dual_grid_import: float,
    dual_grid_export: float,
    cross_pipes: list[tuple[int, str]],
    timesteps: Sequence[int],
) -> DistrictWarmStart:
    """从当前窗口的求解结果提取热启动状态（传递到下一窗口）。

    取窗口末段（最后 1 个时间步）的管段流共识值与对偶变量作为
    下一窗口的初始值——假设相邻窗口边界处的需求/温度连续，
    故边界处最优解近似相等。

    Parameters
    ----------
    district_results : dict
        当前窗口各区子问题求解结果。
    pipe_flows_consensus : dict
        当前窗口收敛后的管段流共识值。
    dual_pipe : dict
        当前窗口收敛后的管段流对偶变量。
    dual_grid_import : float
        当前窗口收敛后的电网购电对偶变量。
    dual_grid_export : float
        当前窗口收敛后的电网售电对偶变量。
    cross_pipes : list
        跨区管段列表。
    timesteps : Sequence[int]
        当前窗口时间步序列。

    Returns
    -------
    DistrictWarmStart
        热启动状态（供下一窗口使用）。
    """
    # 窗口末段管段流共识值（取最后一个时间步的值）
    last_t = timesteps[-1] if timesteps else 0
    boundary_pipe_flows: dict[tuple[int, int], tuple[float, float]] = {}
    boundary_dual_pipe: dict[tuple[int, int], float] = {}

    for p, _ in cross_pipes:
        key = (p, last_t)
        if key in pipe_flows_consensus:
            boundary_pipe_flows[key] = pipe_flows_consensus[key]
        if key in dual_pipe:
            boundary_dual_pipe[key] = dual_pipe[key]

    # 窗口末 SOC（作为下一窗口初始 SOC）
    final_soc: dict[str, dict[str, float]] = {}
    for d_result in district_results.values():
        for (s, t), soc_val in d_result.storage_soc.items():
            if t == last_t:
                # storage_id → zone_id → soc
                storage_id, _ = s, t
                if storage_id not in final_soc:
                    final_soc[storage_id] = {}
                # 从 district_result 反推 zone_id
                final_soc[storage_id][d_result.district_id] = soc_val

    return DistrictWarmStart(
        pipe_flows_consensus=boundary_pipe_flows,
        dual_pipe=boundary_dual_pipe,
        dual_grid_import=dual_grid_import,
        dual_grid_export=dual_grid_export,
        final_soc=final_soc,
    )


def _propagate_warmstart_to_next_window(
    warmstart: DistrictWarmStart,
    next_timesteps: Sequence[int],
    cross_pipes: list[tuple[int, str]],
) -> tuple[
    dict[tuple[int, int], tuple[float, float]],
    dict[tuple[int, int], float],
    float,
    float,
]:
    """将热启动状态传播到下一窗口的时间索引。

    边界值常数外推：用窗口末边界值填充下一窗口全部时间步
    （假设短时需求平稳，边界解近似为常数）。

    Parameters
    ----------
    warmstart : DistrictWarmStart
        前一窗口提取的热启动状态。
    next_timesteps : Sequence[int]
        下一窗口时间步序列。
    cross_pipes : list
        跨区管段列表。

    Returns
    -------
    tuple
        (pipe_flows_init, dual_pipe_init, dual_grid_init, dual_grid_export_init)
        —— 按下一窗口时间索引初始化的字典。
    """
    # 提取边界值（取第一个值作为常数外推基准）
    boundary_q: tuple[float, float] = (0.0, 0.0)
    boundary_lam: float = 0.0
    if warmstart.pipe_flows_consensus:
        boundary_q = next(iter(warmstart.pipe_flows_consensus.values()))
    if warmstart.dual_pipe:
        boundary_lam = next(iter(warmstart.dual_pipe.values()))

    # 常数外推到下一窗口全部时间步
    pipe_flows_init: dict[tuple[int, int], tuple[float, float]] = {}
    dual_pipe_init: dict[tuple[int, int], float] = {}
    for p, _ in cross_pipes:
        for t in next_timesteps:
            pipe_flows_init[(p, t)] = boundary_q
            dual_pipe_init[(p, t)] = boundary_lam

    return (
        pipe_flows_init,
        dual_pipe_init,
        warmstart.dual_grid_import,
        warmstart.dual_grid_export,
    )


def solve_district_rolling(
    config: Config,
    model_input: ModelInput,
    capacities: dict[str, dict[str, float]],
    pipe_diameter_mm: dict[int, float],
    storage_capacities: dict[str, dict[str, float]] | None = None,
    initial_soc: dict[str, dict[str, float]] | None = None,
    window_size: int = 48,
    max_iter_first: int = 50,
    max_iter_warm: int = 10,
    tol_objective: float = 1e-4,
    tol_coupling: float = 1e-3,
    rho: float = 1.0,
    verbose: bool = True,
) -> DistrictDecompositionResult:
    """滚动时域分解 + 热启动 ADMM 求解运行 LP。

    将全季（3648h）分为多个 48h 窗口（与 MPC 滚动窗口一致），
    每个窗口独立运行 ADMM 协调。用前一个窗口的解作为下一个窗口
    的初始值（管段流共识 + 对偶变量 + SOC 初值），使后续窗口
    ADMM 从接近最优的点起步（2-5 轮收敛 vs 冷启动 5-20 轮）。

    收敛加速策略：

    - **第一个窗口**：标准 ADMM（``max_iter_first`` 轮，通常 5-20 轮收敛）。
    - **后续窗口**：热启动 ADMM（``max_iter_warm`` 轮，通常 2-5 轮收敛）。
    - **全局收敛判据**：所有窗口的耦合违反量 < ``tol_coupling`` MW。

    窗口间传递：

    1. 管段流共识值 q+/q-（边界值常数外推）。
    2. 对偶变量 λ（边界值常数外推）。
    3. 储热 SOC 初值（窗口末 SOC → 下一窗口初始 SOC）。

    Parameters
    ----------
    config : Config
        场景配置。
    model_input : ModelInput
        全系统数据注入（全季 3648h）。
    capacities : dict
        {source_id: {zone_id: capacity_mw}} — 投资 LP 容量。
    pipe_diameter_mm : dict
        投资定径管径 {p: mm}。
    storage_capacities : dict or None
        储热容量。
    initial_soc : dict or None
        季初 SOC。
    window_size : int
        滚动窗口大小 [h]。默认 48h（与 MPC 滚动窗口一致）。
    max_iter_first : int
        首窗口最大 ADMM 迭代次数。
    max_iter_warm : int
        后续窗口最大 ADMM 迭代次数（热启动后收敛更快）。
    tol_objective : float
        目标函数相对变化收敛容差。
    tol_coupling : float
        耦合违反量收敛容差 [MW]。
    rho : float
        ADMM 罚参数。
    verbose : bool
        是否输出迭代日志。

    Returns
    -------
    DistrictDecompositionResult
        求解结果（含各区子问题结果和迭代历史）。
        时间索引为全局时间（非窗口内相对时间）。
    """
    t_start = time.perf_counter()
    n_t = model_input.n_timesteps

    # -- 划分窗口 --
    windows: list[tuple[int, int]] = []
    start = 0
    while start < n_t:
        end = min(start + window_size, n_t)
        windows.append((start, end))
        start = end

    if verbose:
        logger.info(
            "Rolling horizon: %d windows of %d h (total %d h), "
            "max_iter_first=%d, max_iter_warm=%d",
            len(windows), window_size, n_t, max_iter_first, max_iter_warm,
        )

    # -- 识别跨区管段 --
    cross_pipes = _identify_cross_district_pipes(config, model_input)

    if not cross_pipes:
        # 无跨区管段——退化为单区求解（全区 LP，无需滚动）
        logger.info("No cross-district pipes — solving as single district")
        return _solve_as_single_district(
            config, model_input, capacities, pipe_diameter_mm,
            storage_capacities, initial_soc, t_start, verbose,
        )

    # -- 逐窗口求解 --
    all_district_results: dict[str, DistrictSubproblemResult] = {}
    all_iterations: list[dict[str, Any]] = []
    total_objective = 0.0
    status = "optimal"

    # 热启动状态（首窗口为空 → 冷启动）
    warmstart = DistrictWarmStart()
    # 可变的初始 SOC 容器（窗口间就地更新）
    current_initial_soc: dict[str, dict[str, float]] = (
        dict(initial_soc) if initial_soc else {}
    )
    # 前一窗口的区级结果（用于热启动变量初始化；索引为全局时间）
    prev_window_results: dict[str, DistrictSubproblemResult] = {}

    # 按 zone 分组（每个 zone 一个子问题）
    district_groups = _group_zones_to_districts(config, model_input, cross_pipes)

    for w_idx, (w_start, w_end) in enumerate(windows):
        t_window = time.perf_counter()

        # 切片 ModelInput 到当前窗口
        window_input = model_input.slice_time(w_start, w_end)
        window_timesteps = list(window_input.timesteps)

        # 热启动状态传播到当前窗口时间索引
        pipe_flows_init, dual_pipe_init, dual_grid_init, dual_grid_export_init = (
            _propagate_warmstart_to_next_window(
                warmstart, window_timesteps, cross_pipes,
            )
        )

        # 当前窗口最大迭代次数
        max_iter = max_iter_first if w_idx == 0 else max_iter_warm

        # -- 当前窗口 ADMM 迭代 --
        prev_objective = float("inf")
        window_district_results: dict[str, DistrictSubproblemResult] = {}
        window_status = "max_iter"

        for k in range(max_iter):
            t_iter = time.perf_counter()

            # Step 1: 构建耦合参数（含热启动共识值与对偶变量）
            coupling_params = DistrictCouplingParams(
                pipe_flows=pipe_flows_init,
                grid_import=0.0,  # 每窗口重新计算
                grid_export=0.0,
                dual_pipe=dual_pipe_init,
                dual_grid=dual_grid_init,
                rho=rho,
            )

            # Step 2: 并行求解各区
            window_district_results = {}
            total_window_objective = 0.0
            all_optimal = True

            for district_id, zone_ids in district_groups.items():
                model = build_district_model(
                    config=config,
                    model_input=window_input,
                    district_id=district_id,
                    capacities=capacities,
                    pipe_diameter_mm=pipe_diameter_mm,
                    storage_capacities=storage_capacities,
                    initial_soc=current_initial_soc,
                    coupling_params=coupling_params,
                )

                # 热启动：用前一窗口同 district 的解初始化变量值
                prev_dr = prev_window_results.get(district_id)
                _warmstart_district_model(model, prev_dr, district_id)

                solve_result = solve(
                    model,
                    objective="cost",
                    solver_timeout_s=300,
                )

                grid_import, grid_export = _extract_grid_from_model(model)
                district_result = DistrictSubproblemResult(
                    district_id=district_id,
                    status=solve_result.status,
                    objective=solve_result.objective or 0.0,
                    dispatch=_extract_dispatch_from_model(model, zone_ids),
                    storage_soc=_extract_storage_soc_from_model(model, zone_ids),
                    pipe_flows=_extract_pipe_flows_from_model(model),
                    grid_import=grid_import,
                    grid_export=grid_export,
                    solve_time_s=solve_result.solver_time_s,
                )
                window_district_results[district_id] = district_result
                total_window_objective += district_result.objective

                if solve_result.status != "optimal":
                    all_optimal = False
                    logger.warning(
                        "Window %d, district %s not optimal: %s",
                        w_idx, district_id, solve_result.status,
                    )

            # Step 3: 计算耦合违反量
            pipe_violations = _compute_pipe_flow_violations(
                window_district_results, cross_pipes, window_timesteps,
            )

            # Step 4: 更新管段流共识值
            _update_pipe_flows_consensus(
                pipe_flows_init, window_district_results, cross_pipes, window_timesteps,
            )

            # Step 5: 对偶变量更新
            dual_pipe_init, dual_grid_init, dual_grid_export_init = (
                _update_dual_variables(
                    dual_pipe=dual_pipe_init,
                    dual_grid_import=dual_grid_init,
                    dual_grid_export=dual_grid_export_init,
                    district_results=window_district_results,
                    pipe_flows_consensus=pipe_flows_init,
                    grid_import_consensus=0.0,
                    grid_export_consensus=0.0,
                    cross_pipes=cross_pipes,
                    timesteps=window_timesteps,
                    rho=rho,
                )
            )

            iter_time = time.perf_counter() - t_iter

            # 最大耦合违反量
            max_pipe_violation = (
                max(pipe_violations.values()) if pipe_violations else 0.0
            )
            grid_violation = _update_grid_consensus(window_district_results)
            max_coupling_violation = max(max_pipe_violation, abs(grid_violation))

            # 记录迭代历史
            iter_record = {
                "window": w_idx,
                "iteration": k,
                "objective": total_window_objective,
                "max_coupling_violation": max_coupling_violation,
                "pipe_violations": pipe_violations,
                "grid_violation": grid_violation,
                "solve_time_s": iter_time,
                "all_optimal": all_optimal,
            }
            all_iterations.append(iter_record)

            if verbose:
                logger.info(
                    "Window %d/%d, iter %d: obj=%.4f, "
                    "max_coupling_viol=%.6f MW, time=%.2fs",
                    w_idx, len(windows) - 1, k, total_window_objective,
                    max_coupling_violation, iter_time,
                )

            # Step 6: 收敛判断
            obj_change = abs(total_window_objective - prev_objective) / max(
                abs(prev_objective), 1e-10
            )

            if obj_change < tol_objective and max_coupling_violation < tol_coupling:
                if verbose:
                    logger.info(
                        "Window %d converged at iter %d: obj_change=%.2e, "
                        "coupling_viol=%.6f MW",
                        w_idx, k, obj_change, max_coupling_violation,
                    )
                window_status = "optimal"
                break

            prev_objective = total_window_objective

        # 窗口状态记录
        if window_status != "optimal":
            logger.warning(
                "Window %d reached max iterations (%d)", w_idx, max_iter
            )
            status = "max_iter"

        # 累积目标函数
        total_objective += total_window_objective

        # 提取热启动状态传递到下一窗口
        warmstart = _extract_window_warmstart(
            district_results=window_district_results,
            pipe_flows_consensus=pipe_flows_init,
            dual_pipe=dual_pipe_init,
            dual_grid_import=dual_grid_init,
            dual_grid_export=dual_grid_export_init,
            cross_pipes=cross_pipes,
            timesteps=window_timesteps,
        )

        # 更新下一窗口初始 SOC（窗口末 SOC → 下一窗口初始 SOC）
        _update_initial_soc_from_window(warmstart, current_initial_soc)

        # 保存当前窗口结果作为下一窗口热启动源
        prev_window_results = window_district_results

        # 合并区级结果（时间索引保持全局——window_input.timesteps 已是全局）
        for district_id, result in window_district_results.items():
            if district_id not in all_district_results:
                all_district_results[district_id] = DistrictSubproblemResult(
                    district_id=district_id,
                    status=result.status,
                    objective=0.0,
                    dispatch={},
                    storage_soc={},
                    pipe_flows={},
                    grid_import={},
                )
            # 累积结果
            merged = all_district_results[district_id]
            merged.objective += result.objective
            merged.dispatch.update(result.dispatch)
            merged.storage_soc.update(result.storage_soc)
            merged.pipe_flows.update(result.pipe_flows)
            merged.grid_import.update(result.grid_import)
            merged.grid_export.update(result.grid_export)
            # 状态取最新
            if result.status != "optimal":
                merged.status = result.status

        window_time = time.perf_counter() - t_window
        if verbose:
            logger.info(
                "Window %d/%d done: status=%s, obj=%.4f, time=%.2fs",
                w_idx, len(windows) - 1, window_status,
                total_window_objective, window_time,
            )

    # -- 汇总结果 --
    total_time = time.perf_counter() - t_start
    if verbose:
        logger.info(
            "Rolling horizon done: status=%s, obj=%.4f, time=%.2fs, "
            "%d windows, %d iterations total",
            status, total_objective, total_time, len(windows),
            len(all_iterations),
        )

    return DistrictDecompositionResult(
        status=status,
        objective=total_objective,
        district_results=all_district_results,
        iterations=all_iterations,
        total_time_s=total_time,
    )


def _update_initial_soc_from_window(
    warmstart: DistrictWarmStart,
    current_initial_soc: dict[str, dict[str, float]] | None,
) -> None:
    """就地更新 initial_soc —— 将窗口末 SOC 写入作为下一窗口初值。

    Parameters
    ----------
    warmstart : DistrictWarmStart
        前一窗口提取的热启动状态（含 final_soc）。
    current_initial_soc : dict or None
        就地修改的初始 SOC 字典。
    """
    if not warmstart.final_soc:
        return
    if current_initial_soc is None:
        # 无法就地修改——应由调用方持有可变引用
        return
    # 用窗口末 SOC 覆盖下一窗口初始 SOC
    for storage_id, zone_vals in warmstart.final_soc.items():
        if storage_id not in current_initial_soc:
            current_initial_soc[storage_id] = {}
        for zone_id, soc_val in zone_vals.items():
            current_initial_soc[storage_id][zone_id] = soc_val


# ---------------------------------------------------------------------------
# SLURM array job: shared-data persistence
# ---------------------------------------------------------------------------


def _subproblem_result_to_dict(
    result: DistrictSubproblemResult,
) -> dict[str, Any]:
    """序列化区级子问题结果为 JSON 兼容 dict。

    ``DistrictSubproblemResult`` 含 tuple 键（dispatch/storage_soc/pipe_flows），
    JSON 序列化时转为字符串键 ``"k1,k2"``——聚合时按 ``,` split 还原。
    """
    return {
        "district_id": result.district_id,
        "status": result.status,
        "objective": result.objective,
        "dispatch": {f"{k[0]},{k[1]}": v for k, v in result.dispatch.items()},
        "storage_soc": {f"{k[0]},{k[1]}": v for k, v in result.storage_soc.items()},
        "pipe_flows": {
            f"{k[0]},{k[1]}": list(v) for k, v in result.pipe_flows.items()
        },
        "grid_import": {str(k): v for k, v in result.grid_import.items()},
        "grid_export": {str(k): v for k, v in result.grid_export.items()},
        "solve_time_s": result.solve_time_s,
    }


def _subproblem_result_from_dict(
    data: dict[str, Any],
) -> DistrictSubproblemResult:
    """从 JSON dict 反序列化 ``DistrictSubproblemResult``。"""
    dispatch = {}
    for k, v in data.get("dispatch", {}).items():
        parts = k.split(",")
        dispatch[(parts[0], int(parts[1]))] = float(v)
    storage_soc = {}
    for k, v in data.get("storage_soc", {}).items():
        parts = k.split(",")
        storage_soc[(parts[0], int(parts[1]))] = float(v)
    pipe_flows = {}
    for k, v in data.get("pipe_flows", {}).items():
        parts = k.split(",")
        pipe_flows[(int(parts[0]), int(parts[1]))] = (float(v[0]), float(v[1]))
    grid_import = {}
    for k, v in data.get("grid_import", {}).items():
        grid_import[int(k)] = float(v)
    return DistrictSubproblemResult(
        district_id=data["district_id"],
        status=data.get("status", "error"),
        objective=data.get("objective", 0.0),
        dispatch=dispatch,
        storage_soc=storage_soc,
        pipe_flows=pipe_flows,
        grid_import=grid_import,
        solve_time_s=data.get("solve_time_s", 0.0),
    )


def save_district_shared_data(
    scenario_id: str,
    config: Config,
    model_input: ModelInput,
    capacities: dict[str, dict[str, float]],
    pipe_diameter_mm: dict[int, float],
    storage_capacities: dict[str, dict[str, float]] | None = None,
    initial_soc: dict[str, dict[str, float]] | None = None,
    coupling_params: DistrictCouplingParams | None = None,
    out_dir: str | Path = "data/derived/profiling",
) -> Path:
    """持久化区级分解的共享数据到 JSON（供 SLURM array task 加载）。

    每个 array task 通过 :func:`load_district_shared_data` 读取此文件，
    独立构建并求解区级 LP——避免 Pyomo 模型跨进程传递。

    Parameters
    ----------
    scenario_id : str
        场景标识符（用于文件命名）。
    config : Config
        场景配置。
    model_input : ModelInput
        全系统数据注入。
    capacities : dict
        投资 LP 容量 {source_id: {zone_id: MW}}。
    pipe_diameter_mm : dict
        投资定径管径 {p: mm}。
    storage_capacities : dict or None
        储热容量。
    initial_soc : dict or None
        季初 SOC。
    coupling_params : DistrictCouplingParams or None
        协调器提供的耦合参数（ADMM 广播变量）。
    out_dir : str or Path
        输出目录。

    Returns
    -------
    Path
        写入的共享数据文件路径。
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{scenario_id}_district_shared.json"

    # 序列化 Config → JSON（contracts.Config 提供 ``model_dump_json()``）
    config_json = json.loads(config.model_dump_json())

    # 序列化 ModelInput → dict（dataclass 字段 + NumPy array → list）
    mi_dict = _model_input_to_dict(model_input)

    coupling_dict = None
    if coupling_params is not None:
        coupling_dict = {
            "pipe_flows": {
                f"{k[0]},{k[1]}": list(v)
                for k, v in coupling_params.pipe_flows.items()
            },
            "grid_import": coupling_params.grid_import,
            "grid_export": coupling_params.grid_export,
            "dual_pipe": {
                f"{k[0]},{k[1]}": val
                for k, val in coupling_params.dual_pipe.items()
            },
            "dual_grid": coupling_params.dual_grid,
            "rho": coupling_params.rho,
        }

    shared = {
        "scenario_id": scenario_id,
        "config": config_json,
        "model_input": mi_dict,
        "capacities": capacities,
        "pipe_diameter_mm": {str(k): v for k, v in pipe_diameter_mm.items()},
        "storage_capacities": storage_capacities,
        "initial_soc": initial_soc,
        "coupling_params": coupling_dict,
    }
    path.write_text(json.dumps(shared, indent=2), encoding="utf-8")
    logger.info("District shared data saved: %s", path)
    return path


def load_district_shared_data(
    path: str | Path,
) -> tuple[
    Config,
    ModelInput,
    dict[str, dict[str, float]],
    dict[int, float],
    dict[str, dict[str, float]] | None,
    dict[str, dict[str, float]] | None,
    DistrictCouplingParams | None,
]:
    """从 JSON 加载区级分解的共享数据。

    Parameters
    ----------
    path : str or Path
        共享数据文件路径。

    Returns
    -------
    tuple
        (config, model_input, capacities, pipe_diameter_mm,
         storage_capacities, initial_soc, coupling_params)。
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"District shared data not found: {path}")
    shared = json.loads(path.read_text(encoding="utf-8"))

    # 反序列化 Config
    config = Config.model_validate(shared["config"])

    # 反序列化 ModelInput
    model_input = _model_input_from_dict(shared["model_input"])

    capacities = shared["capacities"]
    pipe_diameter_mm = {
        int(k): float(v) for k, v in shared["pipe_diameter_mm"].items()
    }
    storage_capacities = shared.get("storage_capacities")
    initial_soc = shared.get("initial_soc")

    coupling_params = None
    cp_dict = shared.get("coupling_params")
    if cp_dict is not None:
        pipe_flows = {}
        for k, v in cp_dict.get("pipe_flows", {}).items():
            parts = k.split(",")
            pipe_flows[(int(parts[0]), int(parts[1]))] = (float(v[0]), float(v[1]))
        dual_pipe = {}
        for k, v in cp_dict.get("dual_pipe", {}).items():
            parts = k.split(",")
            dual_pipe[(int(parts[0]), int(parts[1]))] = float(v)
        coupling_params = DistrictCouplingParams(
            pipe_flows=pipe_flows,
            grid_import=cp_dict.get("grid_import", 0.0),
            grid_export=cp_dict.get("grid_export", 0.0),
            dual_pipe=dual_pipe,
            dual_grid=cp_dict.get("dual_grid", 0.0),
            rho=cp_dict.get("rho", 1.0),
        )

    return (
        config,
        model_input,
        capacities,
        pipe_diameter_mm,
        storage_capacities,
        initial_soc,
        coupling_params,
    )


def _model_input_to_dict(model_input: ModelInput) -> dict[str, Any]:
    """序列化 ModelInput 为 JSON 兼容 dict（NumPy array → list）。"""
    import numpy as np

    data: dict[str, Any] = {
        "timesteps": list(model_input.timesteps),
        "zone_ids": list(model_input.zone_ids),
        "source_ids": list(model_input.source_ids),
        "storage_ids": list(model_input.storage_ids),
        "n_timesteps": model_input.n_timesteps,
        "n_zones": model_input.n_zones,
        "n_sources": model_input.n_sources,
        "n_storage": model_input.n_storage,
    }

    def _arr_to_list(arr: Any) -> Any:
        if arr is None:
            return None
        if isinstance(arr, np.ndarray):
            return arr.tolist()
        return arr

    for attr in (
        "demand",
        "demand_high_grade",
        "demand_low_grade",
        "T_ambient",
        "electricity_price",
        "wind_capacity_factor",
        "waste_heat_factor",
        "building_C_MW_per_K_per_h",
        "building_UA_MW_per_K",
        "building_T_setpoint_C",
        "building_C_cooling_MW_per_K_per_h",
        "building_UA_cooling_MW_per_K",
        "building_T_setpoint_cooling_C",
        "cooling_mask",
        "zone_cold_storage_MWh",
        "zone_cold_storage_power_MW",
    ):
        data[attr] = _arr_to_list(getattr(model_input, attr, None))

    return data


def _model_input_from_dict(data: dict[str, Any]) -> ModelInput:
    """从 JSON dict 反序列化 ModelInput（list → NumPy array）。"""
    import numpy as np

    kwargs: dict[str, Any] = {
        "timesteps": np.array(data["timesteps"], dtype=np.int64),
        "zone_ids": data["zone_ids"],
        "source_ids": data["source_ids"],
        "storage_ids": data["storage_ids"],
        "demand": np.array(data["demand"], dtype=np.float64),
    }

    def _list_to_arr(val: Any) -> Any:
        if val is None:
            return None
        return np.array(val, dtype=np.float64)

    for attr in (
        "demand_high_grade",
        "demand_low_grade",
        "T_ambient",
        "electricity_price",
        "wind_capacity_factor",
        "waste_heat_factor",
        "building_C_MW_per_K_per_h",
        "building_UA_MW_per_K",
        "building_T_setpoint_C",
        "building_C_cooling_MW_per_K_per_h",
        "building_UA_cooling_MW_per_K",
        "building_T_setpoint_cooling_C",
        "zone_cold_storage_MWh",
        "zone_cold_storage_power_MW",
    ):
        if attr in data:
            kwargs[attr] = _list_to_arr(data[attr])

    # cooling_mask 保持 int
    if data.get("cooling_mask") is not None:
        kwargs["cooling_mask"] = np.array(
            data["cooling_mask"], dtype=np.int64,
        )

    return ModelInput(**kwargs)


# ---------------------------------------------------------------------------
# SLURM array job: single-district solver
# ---------------------------------------------------------------------------


def solve_single_district(
    district_id: int,
    shared_path: str | Path,
    out_path: str | Path,
    *,
    verbose: bool = True,
) -> DistrictSubproblemResult:
    """求解单个区的 LP（SLURM array task 入口）。

    加载共享数据（config / model_input / capacities / coupling_params），
    构建区级子问题，求解，并将结果写入 JSON。

    Parameters
    ----------
    district_id : int
        区索引（SLURM_ARRAY_TASK_ID，对应 zone 列表顺序）。
    shared_path : str or Path
        共享数据文件路径。
    out_path : str or Path
        结果输出路径。
    verbose : bool
        是否输出日志。

    Returns
    -------
    DistrictSubproblemResult
        区级子问题求解结果。
    """
    t_start = time.perf_counter()

    # 加载共享数据
    (
        config,
        model_input,
        capacities,
        pipe_diameter_mm,
        storage_capacities,
        initial_soc,
        coupling_params,
    ) = load_district_shared_data(shared_path)

    zone_ids = list(model_input.zone_ids)
    if district_id < 0 or district_id >= len(zone_ids):
        raise ValueError(
            f"district_id={district_id} out of range [0, {len(zone_ids)})"
        )
    district_id_str = zone_ids[district_id]

    if verbose:
        logger.info(
            "Solving district %d (%s): T=%d, I=%d, S=%d",
            district_id, district_id_str,
            model_input.n_timesteps, model_input.n_sources,
            model_input.n_storage,
        )

    # 构建区级子问题
    model = build_district_model(
        config=config,
        model_input=model_input,
        district_id=district_id_str,
        capacities=capacities,
        pipe_diameter_mm=pipe_diameter_mm,
        storage_capacities=storage_capacities,
        initial_soc=initial_soc,
        coupling_params=coupling_params,
    )

    # 求解区级 LP
    solve_result = solve(
        model,
        objective="cost",
        solver_timeout_s=300,
    )

    # 提取区级结果
    grid_import, grid_export = _extract_grid_from_model(model)
    district_result = DistrictSubproblemResult(
        district_id=district_id_str,
        status=solve_result.status,
        objective=solve_result.objective or 0.0,
        dispatch=_extract_dispatch_from_model(model, [district_id_str]),
        storage_soc=_extract_storage_soc_from_model(model, [district_id_str]),
        pipe_flows=_extract_pipe_flows_from_model(model),
        grid_import=grid_import,
        grid_export=grid_export,
        solve_time_s=solve_result.solver_time_s,
    )

    # 持久化结果到 JSON
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(
            _subproblem_result_to_dict(district_result),
            indent=2,
        ),
        encoding="utf-8",
    )

    total_time = time.perf_counter() - t_start
    if verbose:
        logger.info(
            "District %d (%s) solved: status=%s, obj=%.4f, time=%.2fs",
            district_id, district_id_str, solve_result.status,
            solve_result.objective or 0.0, total_time,
        )

    return district_result


# ---------------------------------------------------------------------------
# SLURM array job: result aggregation
# ---------------------------------------------------------------------------


def aggregate_district_results(
    scenario_id: str,
    n_districts: int,
    *,
    result_dir: str | Path = "data/derived/profiling",
    output: bool = True,
) -> DistrictDecompositionResult:
    """聚合所有区的求解结果 JSON 为 ``DistrictDecompositionResult``。

    读取 ``{result_dir}/{scenario_id}_district_{0..n-1}.json``，
    汇总为单一结果对象，可选写入
    ``{result_dir}/{scenario_id}_district_decomposition.json``。

    Parameters
    ----------
    scenario_id : str
        场景标识符。
    n_districts : int
        区的数量（array task 数）。
    result_dir : str or Path
        结果文件目录。
    output : bool
        是否写入汇总 JSON。

    Returns
    -------
    DistrictDecompositionResult
        汇总结果（各区子问题结果 + 求解时间）。
    """
    result_dir = Path(result_dir)
    district_results: dict[str, DistrictSubproblemResult] = {}
    total_time = 0.0
    all_optimal = True

    for i in range(n_districts):
        path = result_dir / f"{scenario_id}_district_{i}.json"
        if not path.exists():
            logger.warning("District result missing: %s", path)
            all_optimal = False
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        result = _subproblem_result_from_dict(data)
        district_results[result.district_id] = result
        total_time += result.solve_time_s
        if result.status != "optimal":
            all_optimal = False

    total_objective = sum(r.objective for r in district_results.values())
    status = "optimal" if all_optimal else "error"

    agg_result = DistrictDecompositionResult(
        status=status,
        objective=total_objective,
        district_results=district_results,
        iterations=[],  # ADMM 迭代历史由协调器维护
        total_time_s=total_time,
    )

    if output:
        out_path = result_dir / f"{scenario_id}_district_decomposition.json"
        summary = {
            "scenario_id": scenario_id,
            "status": agg_result.status,
            "objective": agg_result.objective,
            "total_time_s": agg_result.total_time_s,
            "districts": {
                did: _subproblem_result_to_dict(r)
                for did, r in district_results.items()
            },
        }
        out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        logger.info("Aggregated results saved: %s", out_path)

    return agg_result


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    """CLI 入口（``python -m thermanexus.optimization.district``）。

    子命令：

    - ``solve_single``: 求解单个区的 LP（SLURM array task 入口）
    - ``aggregate``: 聚合所有区的求解结果
    - ``save_shared``: 持久化共享数据（协调器调用）
    """
    parser = argparse.ArgumentParser(
        description="按区并行求解运行 LP（SLURM array job 包装）",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # solve_single 子命令
    single_parser = subparsers.add_parser(
        "solve_single", help="求解单个区的 LP（SLURM array task 入口）",
    )
    single_parser.add_argument(
        "--scenario", required=True, help="场景标识符",
    )
    single_parser.add_argument(
        "--district_id", type=int, required=True,
        help="区索引（SLURM_ARRAY_TASK_ID）",
    )
    single_parser.add_argument(
        "--shared", required=True, help="共享数据文件路径",
    )
    single_parser.add_argument(
        "--out", required=True, help="结果输出路径",
    )
    single_parser.add_argument(
        "--quiet", action="store_true", help="静默模式",
    )

    # aggregate 子命令
    agg_parser = subparsers.add_parser(
        "aggregate", help="聚合所有区的求解结果",
    )
    agg_parser.add_argument("--scenario", required=True, help="场景标识符")
    agg_parser.add_argument(
        "--n_districts", type=int, required=True, help="区的数量",
    )
    agg_parser.add_argument(
        "--result_dir", default="data/derived/profiling",
        help="结果文件目录",
    )

    # save_shared 子命令（协调器调用，持久化共享数据）
    save_parser = subparsers.add_parser(
        "save_shared", help="持久化共享数据（协调器调用）",
    )
    save_parser.add_argument("--scenario", required=True, help="场景标识符")
    save_parser.add_argument("--shared_path", required=True, help="输出路径")

    args = parser.parse_args(argv)

    if args.command == "solve_single":
        solve_single_district(
            district_id=args.district_id,
            shared_path=args.shared,
            out_path=args.out,
            verbose=not args.quiet,
        )
    elif args.command == "aggregate":
        aggregate_district_results(
            scenario_id=args.scenario,
            n_districts=args.n_districts,
            result_dir=args.result_dir,
        )
    elif args.command == "save_shared":
        # 占位——协调器直接调用 save_district_shared_data()，
        # 此子命令仅作 CLI 文档入口。
        print(
            "save_shared: 协调器应直接调用 save_district_shared_data() "
            "而非 CLI 子命令。",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
