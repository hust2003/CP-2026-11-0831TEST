"""逐超区（super-zone）投资分解——根本解决大场景超时问题。

将单大模型投资 LP（93K 变量，>1654s 超时）分解为独立超区子问题：
- 每超区投资 LP（~1K 变量，<1s）
- 聚合容量解
- 运行 LP（容量固定）

加速比：54 超区 × 1s = 54s（vs 当前 1654s 超时）

当 ModelInput 注入 ``super_zone_ids``（Phase 5 三级递阶）时，LP 在
超区层运作——``zone_ids`` 即超区标识，函数按超区切片 ModelInput。
缺省回退逐 zone 切片（向后兼容）。

References
----------
algorithm/03 — 两阶段分解（投资→运行）.
"""

from pathlib import Path as _Path

from thermanexus.data.pipeline import aggregate_stations_to_zone_capacities


def _load_decomposition_config(section: str) -> dict:
    """从 data/config/decomposition.yaml 读取配置。"""
    try:
        import yaml
        path = _Path("data/config/decomposition.yaml")
        if path.exists():
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            return data.get(section, {})
    except Exception:
        pass
    return {}


from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import numpy as np

from contracts import Config, ModelInput

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Result
# ---------------------------------------------------------------------------

@dataclass
class PerSuperZoneInvestmentResult:
    """逐超区投资分解结果。

    Attributes
    ----------
    status : str
        整体求解状态。
    zone_status : dict
        {zone_id: status} 每超区（或 zone）状态。
    capacities : dict
        {source_id: {zone_id: capacity_mw}} 投资容量解。
    zone_objectives : dict
        {zone_id: objective} 每超区（或 zone）目标值。
    total_objective : float
        总目标值（各超区之和）。
    total_time_s : float
        总求解时间 [s].
    """
    status: str = "optimal"
    zone_status: dict[str, str] = field(default_factory=dict)
    capacities: dict[str, dict[str, float]] = field(default_factory=dict)
    zone_objectives: dict[str, float] = field(default_factory=dict)
    total_objective: float = 0.0
    total_time_s: float = 0.0


# 向后兼容别名（Phase 5 前消费者直引用 PerZoneInvestmentResult）。
PerZoneInvestmentResult = PerSuperZoneInvestmentResult


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def solve_per_super_zone_investment(
    config: Config,
    model_input: ModelInput,
) -> PerSuperZoneInvestmentResult:
    """逐超区（super-zone）投资分解主入口。

    当 ``model_input.super_zone_ids`` 非空时（Phase 5 三级递阶），
    LP 在超区层运作——按超区切片 ModelInput 并逐超区求解投资 LP。
    缺省回退逐 zone 切片（向后兼容）。

    Parameters
    ----------
    config : Config
        场景配置。
    model_input : ModelInput
        系统数据注入。

    Returns
    -------
    PerSuperZoneInvestmentResult
        分解结果（容量 + 目标值 + 时间）。
    """
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.solver import solve

    # 从 decomposition.yaml 读取 per_zone 配置
    pz_cfg = _load_decomposition_config("per_zone")
    _zone_timeout = int(pz_cfg.get("solver_timeout_s", 120))
    _zone_threads = int(pz_cfg.get("threads", 1))

    # 三级递阶（Phase 5）：按超区切片；缺省回退逐 zone。
    zone_ids = model_input.super_zone_ids or model_input.zone_ids

    t_start = time.time()
    capacities: dict[str, dict[str, float]] = {}
    zone_status: dict[str, str] = {}
    zone_objectives: dict[str, float] = {}
    total_objective = 0.0
    any_error = False

    for z_idx, zone_id in enumerate(zone_ids):
        # 构建单超区（或单 zone）ModelInput
        mi_z = _slice_model_input(model_input, z_idx, zone_id)

        # 构建并求解单超区投资 LP
        t_z = time.time()
        try:
            model_z = build_investment_model(config, mi_z)
            result_z = solve(model_z, solver_timeout_s=_zone_timeout, threads=_zone_threads)
        except Exception as e:
            logger.error("SuperZone %s solve failed: %s", zone_id, e)
            zone_status[zone_id] = "error"
            any_error = True
            continue

        zone_status[zone_id] = result_z.status
        zone_objectives[zone_id] = result_z.objective or 0.0
        total_objective += result_z.objective or 0.0

        # 提取容量解
        if result_z.status in ("ok", "optimal"):
            caps = _extract_capacities(model_z, mi_z)
            for i, zone_caps in caps.items():
                capacities.setdefault(i, {}).update(zone_caps)

        logger.debug(
            "SuperZone %s: status=%s, obj=%.2f, time=%.2fs",
            zone_id, result_z.status, result_z.objective or 0.0,
            time.time() - t_z,
        )

    elapsed = time.time() - t_start
    status = "error" if any_error else "optimal"

    # Part A: Station → Zone 聚合（三级递阶）。
    # 当存在 station→zone 映射时，将 station 级容量聚合到 zone 级。
    if model_input.station_to_zone and capacities:
        capacities = aggregate_stations_to_zone_capacities(
            capacities, model_input.station_to_zone
        )

    return PerSuperZoneInvestmentResult(
        status=status,
        zone_status=zone_status,
        capacities=capacities,
        zone_objectives=zone_objectives,
        total_objective=total_objective,
        total_time_s=elapsed,
    )


# 向后兼容别名（Phase 5 前消费者直引用 solve_per_zone_investment）。
solve_per_zone_investment = solve_per_super_zone_investment


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _slice_model_input(
    model_input: ModelInput,
    z_idx: int,
    zone_id: str,
) -> ModelInput:
    """切片 ModelInput 为单 zone。

    Parameters
    ----------
    model_input : ModelInput
        全系统 ModelInput。
    z_idx : int
        zone 索引。
    zone_id : str
        zone 标识。

    Returns
    -------
    ModelInput
        单 zone ModelInput。
    """
    return ModelInput(
        demand=model_input.demand[:, z_idx:z_idx + 1],
        T_ambient=model_input.T_ambient,
        solar_irradiance=model_input.solar_irradiance,
        electricity_price=model_input.electricity_price,
        zone_ids=[zone_id],
        source_ids=model_input.source_ids,
        storage_ids=model_input.storage_ids,
        timesteps=model_input.timesteps,
        peak_demand_mw=model_input.peak_demand_mw[z_idx:z_idx + 1],
    )


def _extract_capacities(
    model,  # pyo.ConcreteModel
    mi_z: ModelInput,
) -> dict[str, dict[str, float]]:
    """从单 zone 投资 LP 提取容量解。

    Parameters
    ----------
    model : pyo.ConcreteModel
        已求解的 Pyomo 模型。
    mi_z : ModelInput
        单 zone ModelInput。

    Returns
    -------
    dict
        {source_id: {zone_id: capacity_mw}}
    """
    import pyomo.environ as pyo

    capacities: dict[str, dict[str, float]] = {}
    x_new = getattr(model, "x_new", None)
    if x_new is None:
        return capacities

    for i in x_new:
        idx = tuple(i) if not isinstance(i, tuple) else i
        source_id = idx[0]
        zone_id = mi_z.zone_ids[0]
        val = float(pyo.value(x_new[idx]))
        if val is not None and val > 1e-3:
            capacities.setdefault(source_id, {})[zone_id] = val

    return capacities
