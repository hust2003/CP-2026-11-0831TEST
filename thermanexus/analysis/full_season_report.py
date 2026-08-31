"""全季节仿真统一后处理（Full-Season Unified Post-Processing）。

全季节 pipeline（``orchestration/core/planning.py`` 第 ⑤ 阶段的**纯函数**实现：
消费 LP 调度（已从 Pyomo 模型提取为 plain dict/np.ndarray）+
thermasim 轨迹（``{quantity: {id: [T]}}``）+ config，产出统一报告：

* 3648 h 轨迹（``T_indoor / source_output / storage_soc`` 等，透传）
* 过欠热统计（``oversupply.zone_summary``，后验校验带 18–24°C）
* 源荷匹配矩阵（``matching.source_load_matching``）
* 供需缺口 MWh（``supply_gap.over_under_supply_mwh``）
* 经济指标（``economics.levelized_cost_of_heat`` + ``cost_breakdown``）
* LP 能量守恒诊断（C2 约束的 total_supply ≈ total_demand 验证）

**架构定位**：analysis/ 模块——零 Pyomo 依赖。调度数组与轨迹数组由
orchestration 层从 Pyomo 模型 / thermasim 引擎提取后**按值传入**，
本模块只做数据进 / 数字出的纯函数变换。设计文档：
``docs/derivations/algorithm/23-full-season-dynamic-simulation.md`` §5。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from thermanexus.analysis.economics import (
    CostBreakdown,
    cost_breakdown,
    levelized_cost_of_heat,
)
from thermanexus.analysis.matching import source_load_matching
from thermanexus.analysis.oversupply import zone_summary
from thermanexus.analysis.supply_gap import over_under_supply_mwh

# ---------------------------------------------------------------------------
# 统一报告 dataclass
# ---------------------------------------------------------------------------


@dataclass
class FullSeasonReport:
    """全季节统一后处理报告（analysis/ 所有，零 Pyomo）。

    由 ``build_full_season_report`` 纯函数构造。字段对齐设计文档 §5.5
    ``FullSeasonResult`` TypedDict（orchestration/ 消费时按属性映射为
    schema）。
    """

    scenario_id: str
    status: str  # "ok" | "infeasible" | "error"
    season_hours: int  # ~3648 (or 8760 for full-year cooling)
    lp_solver_time_s: float
    sim_wall_time_s: float

    # 3648 h 轨迹（thermasim 物理响应，{quantity: {id: [T]}} 透传）
    trajectory: dict[str, dict[str, list[float]]] = field(default_factory=dict)

    # 过欠热统计（oversupply.zone_summary 输出）
    oversupply: dict[str, Any] = field(default_factory=dict)

    # 源荷匹配矩阵（matching.source_load_matching 输出）
    source_load_matching: dict[str, Any] = field(default_factory=dict)

    # 供需缺口 MWh（supply_gap.over_under_supply_mwh 输出）
    supply_gap: dict[str, Any] = field(default_factory=dict)

    # LP 能量守恒诊断（C2 约束验证）
    lp_energy_conservation: dict[str, float] = field(default_factory=dict)

    # 经济指标（缺输入字段时 None，不抛）
    cost_breakdown: CostBreakdown | None = None
    lcoh_cny_per_mwh: float | None = None


# ---------------------------------------------------------------------------
# 纯函数构造器
# ---------------------------------------------------------------------------


def build_full_season_report(
    *,
    scenario_id: str,
    status: str,
    season_hours: int,
    lp_solver_time_s: float,
    sim_wall_time_s: float,
    # --- LP 调度（flat, MW）：{source_id: [T]} 逐源逐时出力（zone 聚合）---
    lp_dispatch: Mapping[str, Sequence[float]],
    # --- LP 需求（MW）：[zone][timestep] 逐区逐时 ---
    lp_demand: Sequence[Sequence[float]],
    zone_ids: Sequence[str],
    source_ids: Sequence[str],
    config: Any,
    # --- thermasim 轨迹：{quantity: {id: [T]}}（status 非 ok 时可 None）---
    trajectory: Mapping[str, Mapping[str, Sequence[float]]] | None = None,
    # --- 经济指标输入 ---
    total_cost: float | None = None,
    comfort_band: tuple[float, float] = (18.0, 24.0),
    cost_breakdown_inputs: Mapping[str, float] | None = None,
) -> FullSeasonReport:
    """全季节统一后处理纯函数（数据进 / 数字出，零 Pyomo）。

    消费 orchestration 层已提取的 plain 数据，产出 ``FullSeasonReport``。
    所有子指标复用 analysis/ 现有纯函数：

    * ``oversupply.zone_summary`` — 后验校验带过欠热统计
    * ``matching.source_load_matching`` — 源荷匹配矩阵
    * ``supply_gap.over_under_supply_mwh`` — 供需缺口 MWh
    * ``economics.levelized_cost_of_heat`` / ``cost_breakdown`` — 经济指标

    LP 能量守恒诊断（``lp_energy_conservation``）：C2 节点热平衡约束
    要求逐时 ``Σ_i P_{i,z}[t] ≈ D_z[t]``，故 ``total_supply ≈ total_demand``。
    本函数计算 ``imbalance_pct = |supply − demand| / demand`` 作为调度质量的
    无量纲诊断（期望 < 1e-6，数值残差量级）。

    Parameters
    ----------
    scenario_id : str
        场景 id。
    status : str
        LP 求解状态（``"ok"`` / ``"optimal"`` / ``"infeasible"`` / ``"error"``）。
    season_hours : int
        全季小时数（~3648）。
    lp_solver_time_s : float
        LP 求解耗时 [s]。
    sim_wall_time_s : float
        thermasim 全季运行实测耗时 [s]。
    lp_dispatch : Mapping[str, Sequence[float]]
        LP 逐源逐时出力 [MW]（zone 聚合 flat shape），``{source_id: [T]}``。
    lp_demand : Sequence[Sequence[float]]
        LP 逐区逐时需求 [MW]，形状 ``[zone][timestep]``。
    zone_ids : Sequence[str]
        分区 id 序列（与 ``lp_demand`` 第一维对齐）。
    source_ids : Sequence[str]
        热源 id 序列（与 ``lp_dispatch`` 键对齐）。
    config : Any
        场景配置（``contracts.Config`` 或其同类）。
    trajectory : Mapping or None
        thermasim 轨迹 ``{quantity: {id: [T]}}``。至少含 ``"T_indoor"``
        （``{zone: [T]}``）供过欠热统计。status 非 ok 时可 None。
    total_cost : float or None
        LP 目标值（年化成本 [CNY]）。None 时 lcoh 回退 None。
    comfort_band : tuple[float, float]
        后验校验带 ``(t_lower, t_upper)`` [°C]，默认 ``(18.0, 24.0)``。
    cost_breakdown_inputs : Mapping or None
        成本分解输入 ``{"capex_annual", "fuel_cost", "electricity_cost",
        "carbon_cost"}``（均为 [CNY]）。None 时 ``cost_breakdown`` 回退 None。

    Returns
    -------
    FullSeasonReport
        统一后处理报告（dataclass）。
    """
    t_lo, t_hi = comfort_band
    trajectory = _normalize_trajectory(trajectory)

    # -- 过欠热统计（后验校验带，非 LP C7 约束带） -------------------------
    oversupply: dict[str, Any] = {}
    if trajectory:
        t_indoor = trajectory.get("T_indoor")
        if t_indoor:
            oversupply = zone_summary(
                zone_temps=dict(t_indoor),
                t_upper=t_hi,
                t_lower=t_lo,
            )

    # -- 供需逐时序列（MW）--------------------------------------------------
    # hourly_demand [T] = Σ_zone demand[zone_idx][t]
    demand_arr = np.asarray(list(lp_demand), dtype=np.float64)
    hourly_demand_arr = demand_arr.sum(axis=0) if demand_arr.ndim == 2 else demand_arr
    # hourly_supply [T] = Σ_source dispatch[source][t]（零源时与 demand 等长）
    hourly_supply_arr = _hourly_sum(lp_dispatch, source_ids, n_t=len(hourly_demand_arr))

    # -- 源荷匹配矩阵 -----------------------------------------------------
    demand_for_matching = (
        demand_arr.T if demand_arr.ndim == 2 else demand_arr
    )
    matching_result = source_load_matching(
        dispatch=dict(lp_dispatch),
        demand=demand_for_matching,
        source_ids=list(source_ids),
        zone_ids=list(zone_ids),
    )

    # -- 供需缺口 MWh -----------------------------------------------------
    supply_gap = over_under_supply_mwh(hourly_supply_arr, hourly_demand_arr)

    # -- LP 能量守恒诊断（C2 约束验证）-----------------------------------
    total_supply_mwh = float(hourly_supply_arr.sum())
    total_demand_mwh = float(hourly_demand_arr.sum())
    imbalance = total_supply_mwh - total_demand_mwh
    imbalance_pct = (
        abs(imbalance) / total_demand_mwh if total_demand_mwh > 0 else 0.0
    )
    lp_energy_conservation = {
        "total_supply_mwh": total_supply_mwh,
        "total_demand_mwh": total_demand_mwh,
        "imbalance_mwh": imbalance,
        "imbalance_pct": imbalance_pct,
    }

    # -- 经济指标（缺输入字段时回退 None，不抛）---------------------------
    lcoh: float | None = None
    cb: CostBreakdown | None = None
    total_heat_mwh = total_supply_mwh  # LP 计划供热量（≈ 总需求，C2 守恒）
    if total_cost is not None and total_heat_mwh > 0:
        try:
            lcoh = levelized_cost_of_heat(
                {"total_cost": total_cost, "total_heat_delivered_mwh": total_heat_mwh},
                config,
            )
        except Exception:
            lcoh = None
    if cost_breakdown_inputs is not None:
        try:
            cb = cost_breakdown(dict(cost_breakdown_inputs), config)
        except Exception:
            cb = None

    return FullSeasonReport(
        scenario_id=scenario_id,
        status=status,
        season_hours=season_hours,
        lp_solver_time_s=lp_solver_time_s,
        sim_wall_time_s=sim_wall_time_s,
        trajectory=trajectory,
        oversupply=oversupply,
        source_load_matching=matching_result,
        supply_gap=supply_gap,
        lp_energy_conservation=lp_energy_conservation,
        cost_breakdown=cb,
        lcoh_cny_per_mwh=lcoh,
    )


# ---------------------------------------------------------------------------
# 内部 helpers
# ---------------------------------------------------------------------------


def _normalize_trajectory(
    trajectory: Mapping[str, Mapping[str, Sequence[float]]] | None,
) -> dict[str, dict[str, list[float]]]:
    """将输入轨迹转为 dataclass 字段类型 dict[str, dict[str, list[float]]]。"""
    if trajectory is None:
        return {}
    return {
        k: {kk: list(vv) for kk, vv in v.items()} for k, v in trajectory.items()
    }


def _hourly_sum(
    dispatch: Mapping[str, Sequence[float]],
    source_ids: Sequence[str],
    n_t: int = 0,
) -> np.ndarray:
    """逐源逐时出力 → 逐时总出力 [T]（MW）。

    ``dispatch`` 为 ``{source_id: [T]}`` flat shape；缺失的源视为 0。
    ``n_t`` 为期望时间步长（由需求侧决定）：零源时返回 ``np.zeros(n_t)``，
    使供/需数组长度一致。
    """
    if not source_ids:
        return np.zeros(n_t, dtype=np.float64)
    n_t = 0
    arrays: list[np.ndarray] = []
    for src in source_ids:
        arr = np.asarray(list(dispatch.get(src, ())), dtype=np.float64)
        if arr.ndim != 1:
            raise ValueError(
                f"dispatch[{src!r}] must be 1-D [T], got shape {arr.shape}"
            )
        arrays.append(arr)
        n_t = max(n_t, len(arr))
    if n_t == 0:
        return np.zeros(0, dtype=np.float64)
    # 对齐长度（短序列补 0——防御非齐次输入）
    stacked = np.zeros((len(arrays), n_t), dtype=np.float64)
    for i, arr in enumerate(arrays):
        stacked[i, : len(arr)] = arr
    total: np.ndarray = np.sum(stacked, axis=0)
    return total
