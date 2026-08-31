"""列生成（Column Generation）——管段网络设计的 LP 分解。

将管段选择从 forge 预生成移到 LP 迭代内：
- 不预生成全部候选管段（笛卡尔积 40K 变量）
- 初始：少量管段 → 求解 RMP → 检查 reduced cost
- 添加负 reduced cost 管段 → 迭代 → 直到最优

关键优势：
- 消除 SOS2 二进制变量（MILP → LP，5-10× 加速）
- 变量 40K → 2K（按需生成）
- 纯 LP（HiGHS IPM 快 5-10×）

References
----------
algorithm/12 — 超图三层分解.
Dantzig-Wolfe decomposition for LP with exponentially many variables.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)


def _load_decomposition_config(section: str) -> dict:
    """从 data/config/decomposition.yaml 读取配置。"""
    try:
        import yaml
        path = Path("data/config/decomposition.yaml")
        if path.exists():
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            return data.get(section, {})
    except Exception:
        pass
    return {}


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class ColumnCandidate:
    """候选管段——列生成的一列。

    Attributes
    ----------
    from_zone : str
        起始 zone.
    to_zone : str
        终止 zone.
    diameter_mm : float
        管径 [mm].
    length_m : float
        管长 [m].
    capex_cost : float
        年化 CAPEX [CNY/年].
    pump_cost : float
        年化泵耗 [CNY/年].
    """
    from_zone: str
    to_zone: str
    diameter_mm: float
    length_m: float
    capex_cost: float
    pump_cost: float


@dataclass
class ColumnGenerationConfig:
    """列生成配置。

    Attributes
    ----------
    max_iter : int
        最大迭代次数。默认从 data/config/decomposition.yaml 读取。
    tol : float
        收敛容差（reduced cost 阈值）。默认从 data/config/decomposition.yaml 读取。
    """
    max_iter: int | None = None   # None = 从 decomposition.yaml 读取
    tol: float | None = None


@dataclass
class ColumnGenerationResult:
    """列生成结果。

    Attributes
    ----------
    status : str
        求解状态 ("optimal" | "max_iter").
    objective : float
        目标函数值。
    selected_pipes : list[ColumnCandidate]
        选中的管段。
    iterations : int
        实际迭代次数。
    solving_time_s : float
        求解时间 [s].
    """
    status: str = "optimal"
    objective: float = 0.0
    selected_pipes: list[ColumnCandidate] = field(default_factory=list)
    iterations: int = 0
    solving_time_s: float = 0.0


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def solve_column_generation(
    config,
    model_input,
    candidates: list[ColumnCandidate],
    cg_config: ColumnGenerationConfig | None = None,
) -> ColumnGenerationResult:
    """列生成主入口——管段选择 LP 分解。

    Parameters
    ----------
    config : Config
        场景配置。
    model_input : ModelInput
        系统数据注入。
    candidates : list[ColumnCandidate]
        候选管段（全部可能的管径 × zone 对组合）。
    cg_config : ColumnGenerationConfig or None
        列生成配置。None 使用默认。

    Returns
    -------
    ColumnGenerationResult
        求解结果（选中管段 + 目标值 + 迭代次数）。
    """
    if cg_config is None:
        cg_config = ColumnGenerationConfig()
    # 从 decomposition.yaml 填充默认值
    if cg_config.max_iter is None or cg_config.tol is None:
        defaults = _load_decomposition_config("column_generation")
        if cg_config.max_iter is None:
            cg_config.max_iter = defaults.get("max_iter", 100)
        if cg_config.tol is None:
            cg_config.tol = defaults.get("tol", 1e-6)

    t_start = time.perf_counter()

    # 初始 RMP：少量管段（每对 zone 选 1 个最小 DN）
    selected = _select_initial_pipes(candidates)

    for k in range(cg_config.max_iter):
        # 求解 RMP
        rmp_result, duals = _solve_rmp(config, model_input, selected)

        # 定价子问题：找负 reduced cost管段
        new_pipe = _solve_pricing(duals, candidates, config, cg_config.tol)

        if new_pipe is None:
            # 无负 reduced cost → 收敛
            elapsed = time.perf_counter() - t_start
            return ColumnGenerationResult(
                status="optimal",
                objective=rmp_result.get("cost", 0.0),
                selected_pipes=selected,
                iterations=k + 1,
                solving_time_s=elapsed,
            )

        # 添加新列
        selected.append(new_pipe)

    # 达到最大迭代
    elapsed = time.perf_counter() - t_start
    return ColumnGenerationResult(
        status="max_iter",
        objective=rmp_result.get("cost", 0.0),
        selected_pipes=selected,
        iterations=cg_config.max_iter,
        solving_time_s=elapsed,
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _select_initial_pipes(
    candidates: list[ColumnCandidate],
) -> list[ColumnCandidate]:
    """选择初始管段——每对 zone 选 1 个最小 DN。"""
    best: dict[tuple[str, str], ColumnCandidate] = {}
    for c in candidates:
        key = (c.from_zone, c.to_zone)
        if key not in best or c.diameter_mm < best[key].diameter_mm:
            best[key] = c
    return list(best.values())


def _solve_rmp(
    config,
    model_input,
    selected: list[ColumnCandidate],
) -> tuple[dict[str, Any], dict[str, float]]:
    """求解 Restricted Master Problem（简化投资 LP + 列生成变量）。

    构建 Pyomo 模型：
    - 决策变量：y_cg[c] ∈ [0,1]（列生成凸组合系数）
    - 目标：min Σ_c y_c·(capex_c + pump_c) + fuel_cost
    - 约束：节点热平衡（含管段容量贡献）+ 峰值绑定

    返回 (result_dict, duals)。
    """
    import pyomo.environ as pyo

    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.solver import solve

    # 基础模型（thermal_balance + pipe_flow）
    model = _build_base_model(
        config, model_input, ["thermal_balance", "pipe_flow"],
    )

    # 挂载对偶 Suffix（列生成需要）
    model.dual = pyo.Suffix(direction=pyo.Suffix.IMPORT)

    # 列生成集合和变量
    cg_set = list(range(len(selected)))
    model.CG = pyo.Set(initialize=cg_set)

    # 管段容量参数（来自候选）
    _cg_capacity = pyo.Param(
        model.CG,
        initialize={idx: c.diameter_mm / 1000.0
                    for idx, c in enumerate(selected)},
        mutable=True,
    )
    _cg_cost = pyo.Param(
        model.CG,
        initialize={idx: c.capex_cost + c.pump_cost
                    for idx, c in enumerate(selected)},
        mutable=True,
    )

    # 列生成变量：y_cg[c] ∈ [0,1]
    model.y_cg = pyo.Var(
        model.CG, domain=pyo.NonNegativeReals,
        bounds=(0.0, 1.0),
        doc="CG column convex coefficient",
    )

    # 节点热平衡约束（含管段容量贡献）
    def _balance_with_cg(mod, t, z):
        lhs = sum(mod.x_out[t, i, z] for i in mod.I)
        # 列生成管段贡献
        for idx, c in enumerate(selected):
            if c.to_zone == z:
                cap = _cg_capacity[idx]
                lhs += mod.y_cg[idx] * cap
        return lhs >= mod.demand[t, z]

    model.cg_balance = pyo.Constraint(
        model.T, model.Z, rule=_balance_with_cg,
        doc="CG node balance with pipe capacity",
    )

    # 目标函数
    def _obj_rule(mod):
        total = 0.0
        # 燃料成本
        for t in mod.T:
            for i in mod.I:
                for z in mod.Z:
                    total += (mod.fuel_cost[i] / mod.efficiency[i]
                               * mod.x_out[t, i, z])
        # 管段成本（列生成）
        for idx in model.CG:
            total += mod.y_cg[idx] * _cg_cost[idx]
        return total

    with contextlib.suppress(Exception):
        model.del_component("objective")
    model.objective = pyo.Objective(rule=_obj_rule, sense=pyo.minimize)

    # 求解
    result = solve(model, objective="cost", solver_timeout_s=120,
                  _skip_objective=True)

    # 提取对偶价格
    duals: dict[str, float] = {}
    for z in model.Z:
        duals[f"thermal_balance[{z}"] = 0.0
    if hasattr(model, "dual"):
        for t in model.T:
            for z in model.Z:
                val = model.dual.get(model.cg_balance[t, z])
                if val is not None:
                    duals[f"thermal_balance[{z}"] += val

    return {"cost": result.objective or 0.0, "status": result.status}, duals


def _solve_pricing(
    duals: dict[str, float],
    candidates: list[ColumnCandidate],
    config,
    tol: float,
) -> ColumnCandidate | None:
    """定价子问题——找负 reduced cost 管段。

    返回负 reduced cost 管段，或 None（收敛）。
    """
    best_candidate = None
    best_rc = 0.0

    for c in candidates:
        rc = _compute_reduced_cost(c, duals, config)
        if rc < best_rc - tol:
            best_rc = rc
            best_candidate = c

    return best_candidate


def _compute_reduced_cost(
    candidate: ColumnCandidate,
    duals: dict[str, float],
    config,
) -> float:
    """计算候选管段的 reduced cost。

    reduced_cost = c_j - π^T · a_j
    其中 c_j 是管段 j 的成本，π 是对偶价格，a_j 是约束系数。
    """
    # 简化：成本 - 对偶价格加权和
    cost = candidate.capex_cost + candidate.pump_cost

    # 节点平衡对偶（from_zone 供给 +1，to_zone 需求 -1)
    pi_from = duals.get(f"thermal_balance[{candidate.from_zone}]", 0.0)
    pi_to = duals.get(f"thermal_balance[{candidate.to_zone}]", 0.0)

    reduced_cost = cost - pi_from - pi_to
    return reduced_cost
