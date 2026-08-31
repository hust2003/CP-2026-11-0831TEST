"""级联分解编排器——超图（投资层，超区级）→ 按超区（运行层）级联。

将超图三层分解与按区分解按算法中的实际适用位置组合：

1. **投资层**：超图三层 BCD（城市/区域/用户多尺度协调）在 **超区级** 运作。
   每个超区内部，城市层 LP 联合优化所有 member zones + 内部管段
   （含跨 zone 末端管），从而正确路由跨 zone 末端管。
2. **运行层**：按区 ADMM 按 **超区** 分组（非 per-zone）。每个超区子问题
   继承投资层已优化的内部管径；ADMM 仅协调跨超区骨干管段。

两条路径的分工：
- 超图三层：纵向多尺度（投资决策跨层级耦合）+ 超区内部跨 zone 末端管
- 按区分解：横向地理（运行调度跨超区扩展，ADMM 协调骨干管）

小规模（≤8 zone）退化为标准两阶段（无分解开销）。

References
----------
algorithm/12 —— 超图三层分解 + 多尺度耦合
algorithm/21 —— 块坐标下降 + ADMM
algorithm/03 —— 两阶段分解（投资→运行）
algorithm/24 —— 超区聚合（OPTICS + 跨区末端管处理）
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.coupling import BCDConfig, solve_bcd
from thermanexus.optimization.district import solve_district_decomposition
from thermanexus.optimization.investment import build_investment_model
from thermanexus.optimization.operation import build_operation_model
from thermanexus.optimization.solver import solve
from thermanexus.profiling import profiling

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

@dataclass
class CascadedDecompositionConfig:
    """级联分解配置。

    Attributes
    ----------
    investment_max_iter : int
        投资层 BCD 最大迭代次数。
    operation_max_iter : int
        运行层 ADMM 最大迭代次数。
    district_parallel : bool
        按区分解是否并行（SLURM array）。
    tol_objective : float
        目标函数收敛容差。
    tol_coupling : float
        耦合违反量收敛容差 [MW]。
    """

    investment_max_iter: int = 50
    operation_max_iter: int = 50
    district_parallel: bool = True
    tol_objective: float = 1e-4
    tol_coupling: float = 1e-3


# ---------------------------------------------------------------------------
# Result
# ---------------------------------------------------------------------------

@dataclass
class CascadedDecompositionResult:
    """级联分解结果。

    Attributes
    ----------
    strategy : str
        实际使用的策略 ("standard" | "hypergraph_then_district")。
    investment_status : str
        投资层求解状态。
    operation_status : str
        运行层求解状态。
    capacities : dict
        投资层容量解 {source: {zone: MW}}。
    dispatch : dict
        运行层调度解。标准模式 {zone: {source: MW}}；超区模式
        {super_zone_id: {(source, t): MW}}。
    total_objective : float
        总投资+运行成本。
    investment_time_s : float
        投资层求解时间。
    operation_time_s : float
        运行层求解时间。
    super_zones : list
        超区聚合结果（algorithm/24）；标准模式为空列表。
    """

    strategy: str
    investment_status: str
    operation_status: str
    capacities: dict[str, dict[str, float]] = field(default_factory=dict)
    dispatch: dict[str, Any] = field(default_factory=dict)
    total_objective: float = 0.0
    investment_time_s: float = 0.0
    operation_time_s: float = 0.0
    super_zones: list[Any] = field(default_factory=list)

    @property
    def total_time_s(self) -> float:
        return self.investment_time_s + self.operation_time_s


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def solve_cascaded_decomposition(
    config: Config,
    model_input: ModelInput,
) -> CascadedDecompositionResult:
    """2-arg 测试辅助入口——委托全参数入口。

    Parameters
    ----------
    config : Config
        场景配置。
    model_input : ModelInput
        全系统数据注入。

    Returns
    -------
    CascadedDecompositionResult
        级联分解结果。
    """
    with profiling.timed("orchestration.cascaded"):
        return solve_cascaded_decomposition_full(config, model_input)


def solve_cascaded_decomposition_full(
    config: Config,
    model_input: ModelInput,
    cascaded_config: CascadedDecompositionConfig | None = None,
    *,
    zone_coords: np.ndarray | None = None,
    pipes: list[tuple[int, int]] | None = None,
) -> CascadedDecompositionResult:
    """生产入口：超区级级联分解（含预构建 ModelInput）。

    超图投资层在超区级运作：需传入 zone_coords 以构建超区聚合
    （algorithm/24）。未提供 zone_coords 时超区为空，运行层退化为
    per-zone 分解（向后兼容）。

    Parameters
    ----------
    config : Config
        场景配置。
    model_input : ModelInput
        全系统数据注入。
    cascaded_config : CascadedDecompositionConfig or None
        级联分解配置；None 使用默认值。
    zone_coords : np.ndarray or None
        zone 质心坐标 [Z, 2]（lon, lat），顺序与 model_input.zone_ids
        对齐。None = 不构建超区。
    pipes : list[tuple[int, int]] or None
        管段列表，每项为 (zone_idx_a, zone_idx_b) 的 zone 索引对。
        None = 跳过管段分配。

    Returns
    -------
    CascadedDecompositionResult
        级联分解结果（含 super_zones）。
    """
    if cascaded_config is None:
        cascaded_config = CascadedDecompositionConfig()

    n_zones = len(model_input.zone_ids)

    # 小规模 → 标准两阶段（无分解开销）
    if n_zones <= 8:
        with profiling.timed("orchestration.standard_two_stage"):
            return _solve_standard_two_stage_full(config, model_input, cascaded_config)

    # 中大规模 → 超图（投资，超区级）→ 按区（运行，超区级）
    with profiling.timed("orchestration.hypergraph_then_district"):
        return _solve_hypergraph_then_district_full(
            config, model_input, cascaded_config,
            zone_coords=zone_coords, pipes=pipes,
        )


# ---------------------------------------------------------------------------
# Internal paths
# ---------------------------------------------------------------------------

def _solve_standard_two_stage_full(
    config: Config,
    model_input: ModelInput,
    cfg: CascadedDecompositionConfig,
) -> CascadedDecompositionResult:
    """标准两阶段（投资 LP → 运行 LP），小规模路径。"""
    t_start = time.perf_counter()
    inv_model = build_investment_model(config, model_input)
    inv_result = solve(inv_model, objective="cost")
    inv_time = time.perf_counter() - t_start

    if inv_result.status != "optimal":
        return CascadedDecompositionResult(
            strategy="standard",
            investment_status=inv_result.status,
            operation_status="not_attempted",
            investment_time_s=inv_time,
        )

    capacities = _extract_capacities(inv_model)
    op_model = build_operation_model(config, model_input, capacities)
    t_op = time.perf_counter()
    op_result = solve(op_model, objective="cost")
    op_time = time.perf_counter() - t_op

    return CascadedDecompositionResult(
        strategy="standard",
        investment_status=inv_result.status,
        operation_status=op_result.status,
        capacities=capacities,
        dispatch=_extract_dispatch(op_model),
        total_objective=(inv_result.objective or 0.0) + (op_result.objective or 0.0),
        investment_time_s=inv_time,
        operation_time_s=op_time,
    )


def _solve_hypergraph_then_district_full(
    config: Config,
    model_input: ModelInput,
    cfg: CascadedDecompositionConfig,
    *,
    zone_coords: np.ndarray | None = None,
    pipes: list[tuple[int, int]] | None = None,
) -> CascadedDecompositionResult:
    """超图（投资，超区级）→ 按区（运行，超区级）。

    投资层：超图三层 BCD 在超区级运作。需提供 zone_coords 以构建超区
    （build_hypergraph_model 内部调用 aggregate_zones_to_super_zones），
    城市层 LP 联合优化超区内部所有 member zones + 跨 zone 末端管。

    运行层：按区 ADMM 按超区分组（district_groups 来自 super_zones），
    每个超区子问题覆盖其 member zones + 内部管；ADMM 仅协调跨超区骨干管。
    """
    t_start = time.perf_counter()

    from thermanexus.optimization.hypergraph import build_hypergraph_model

    # 构建超图（含超区聚合，需 zone_coords）
    with profiling.timed("orchestration.build_hypergraph"):
        hg = build_hypergraph_model(
            config, model_input,
            zone_coords=zone_coords, pipes=pipes,
        )

    # -- 投资层：超图三层 BCD（超区级）--
    bcd_config = BCDConfig(
        max_iter=cfg.investment_max_iter,
        tol_objective=cfg.tol_objective,
        tol_coupling=cfg.tol_coupling,
    )
    with profiling.timed("orchestration.bcd_solve"):
        bcd_result = solve_bcd(config, model_input, bcd_config)
    inv_time = time.perf_counter() - t_start

    investment_status = bcd_result.status
    if investment_status not in ("optimal", "max_iter"):
        return CascadedDecompositionResult(
            strategy="hypergraph_then_district",
            investment_status=investment_status,
            operation_status="not_attempted",
            investment_time_s=inv_time,
            super_zones=list(getattr(hg, "super_zones", [])),
        )

    # 从超图层提取容量解 {source: {zone: MW}}
    capacities = _extract_capacities_from_hypergraph(hg)

    # 构建超区分组 {super_zone_id: [zone_ids]}，用于运行层 ADMM
    district_groups: dict[str, list[str]] | None = None
    if hg.super_zones:
        district_groups = {
            sz.super_zone_id: list(sz.zone_ids) for sz in hg.super_zones
        }
        logger.info(
            "Cascaded decomposition: %d zones → %d super-zones "
            "(district ADMM groups)",
            len(model_input.zone_ids), len(district_groups),
        )

    # -- 运行层：按区 ADMM（超区分组）--
    pipe_diameter_mm: dict[int, float] = {}
    t_op = time.perf_counter()
    with profiling.timed("orchestration.district_solve"):
        district_result = solve_district_decomposition(
            config,
            model_input,
            capacities,
            pipe_diameter_mm,
            max_iter=cfg.operation_max_iter,
            tol_objective=cfg.tol_objective,
            tol_coupling=cfg.tol_coupling,
            district_groups=district_groups,
        )
    op_time = time.perf_counter() - t_op

    return CascadedDecompositionResult(
        strategy="hypergraph_then_district",
        investment_status=investment_status,
        operation_status=district_result.status,
        capacities=capacities,
        dispatch=_aggregate_district_dispatch(district_result),
        total_objective=(bcd_result.objective or 0.0),
        investment_time_s=inv_time,
        operation_time_s=op_time,
        super_zones=list(hg.super_zones),
    )


# ---------------------------------------------------------------------------
# Extraction helpers
# ---------------------------------------------------------------------------

def _extract_capacities(inv_model) -> dict[str, dict[str, float]]:
    """从投资 LP 解提取 {source: {zone: MW}}。"""
    capacities: dict[str, dict[str, float]] = {}
    x_new = getattr(inv_model, "x_new", None)
    if x_new is None:
        return capacities
    for idx in x_new:
        i, z = idx
        val = float(pyo.value(x_new[idx]))
        capacities.setdefault(i, {})[z] = val
    return capacities


def _extract_capacities_from_hypergraph(hg) -> dict[str, dict[str, float]]:
    """从超图城市层解提取容量 {source: {zone: MW}}。

    城市层 x_city_supply[t, i, z] 给出每个 zone 的热源出力上限。
    跨超区聚合不影响容量口径——容量始终按 zone 记录。
    """
    capacities: dict[str, dict[str, float]] = {}
    city_model = getattr(hg, "city_model", None)
    if city_model is None:
        return capacities
    x_city = getattr(city_model, "x_city_supply", None)
    if x_city is None:
        return capacities
    for idx in x_city:
        t, i, z = idx
        val = float(pyo.value(x_city[idx]))
        capacities.setdefault(i, {})[z] = max(capacities.get(i, {}).get(z, 0.0), val)
    return capacities


def _extract_dispatch(op_model) -> dict[str, dict[str, float]]:
    """从运行 LP 解提取 {zone: {source: MW}}。"""
    dispatch: dict[str, dict[str, float]] = {}
    x_out = getattr(op_model, "x_out", None)
    if x_out is None:
        return dispatch
    for idx in x_out:
        t, i, z = idx
        val = float(pyo.value(x_out[idx]))
        dispatch.setdefault(z, {})[i] = val
    return dispatch


def _aggregate_district_dispatch(
    district_result,  # DistrictDecompositionResult
) -> dict[str, Any]:
    """聚合按区级分解的调度解。

    超区模式下 district_results 的 key 为 super_zone_id，每个子问题的
    dispatch 为 {(source, t): MW}。返回 {super_zone_id: {(source, t): MW}}。
    """
    dispatch: dict[str, Any] = {}
    for district_id, district in district_result.district_results.items():
        dispatch[district_id] = dict(district.dispatch)
    return dispatch
