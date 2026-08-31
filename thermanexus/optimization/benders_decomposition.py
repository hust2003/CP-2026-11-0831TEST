"""Benders 分解——投资-运行层时间耦合。

解决两阶段规划的根本缺陷：
- 投资 LP（典型日）→ 运行 LP（全季节）→ 解耦
- Benders：Master（投资）↔ Sub（运行）→ 迭代割平面 → 收敛
- 保证 LP 下全局最优。

架构：
  Master（投资层）：容量决策 x_new + eta（运行成本近似）
  Sub（运行层）：固定容量，全季调度
  → Sub 不可行 → feasibility cut → Master
  → Sub 次优 → optimality cut → Master
  → 迭代直到收敛

References
----------
algorithm/03 — 两阶段分解（投资→运行）.
Benders decomposition: master (complicating vars) + sub (feasibility/optimality).
"""

from __future__ import annotations

import contextlib
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path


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
from typing import Any

import pyomo.environ as pyo

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

@dataclass
class BendersConfig:
    """Benders 分解配置。

    Attributes
    ----------
    max_iter : int
        最大迭代次数。默认从 data/config/decomposition.yaml 读取。
    tol : float
        收敛容差（最优性间隙）。默认从 data/config/decomposition.yaml 读取。
    solver_timeout_s : int
        单个 LP 求解超时 [s]。默认从 data/config/decomposition.yaml 读取。
    feasibility_cut_incr_mw : float
        可行性割最小容量增量 [MW]。
    """
    max_iter: int | None = None
    tol: float | None = None
    solver_timeout_s: int = 600
    feasibility_cut_incr_mw: float = 1.0


@dataclass
class BendersResult:
    """Benders 分解结果。

    Attributes
    ----------
    status : str
        求解状态 ("optimal" | "max_iter").
    objective : float
        最终目标函数值（投资 + 运行）。
    iterations : int
        Benders 迭代次数。
    master_time_s : float
        主问题求解时间 [s]。
    sub_time_s : float
        子问题求解时间 [s]。
    history : list[dict]
        迭代历史（gap / objective / capacities 快照）。
    """
    status: str = "optimal"
    objective: float = 0.0
    iterations: int = 0
    master_time_s: float = 0.0
    sub_time_s: float = 0.0
    history: list[dict[str, Any]] = field(default_factory=list)

    @property
    def total_time_s(self) -> float:
        return self.master_time_s + self.sub_time_s


# ---------------------------------------------------------------------------
# Cut storage
# ---------------------------------------------------------------------------

@dataclass
class _BendersCut:
    """Benders 割平面——Master 累积的线性不等式。

    Optimality cut::

        eta >= sub_obj + Σ_{(i,z)} π[i,z] * (x_new[i,z] - x_new_fixed[i,z])
        等价于:
        eta - Σ π[i,z] * x_new[i,z] >= sub_obj - Σ π[i,z] * x_new_fixed[i,z]

    Feasibility cut::

        Σ_{(i,z)} x_new[i,z] >= total_fixed + ε
        （Farkas 简化：Sub 不可行 → 强制 Master 增加容量）
    """
    kind: str  # "optimality" | "feasibility"
    coefficients: dict[tuple[str, str], float]  # (i, z) → π 或 1.0
    rhs: float  # 右端常数
    iteration: int  # 生成该割的迭代编号


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def solve_benders_decomposition(
    config,
    model_input: "ModelInput",
    benders_config: BendersConfig | None = None,
) -> BendersResult:
    """Benders 分解主入口——投资-运行层迭代耦合。

    Parameters
    ----------
    config : Config
        场景配置。
    model_input : ModelInput
        系统数据注入。
    benders_config : BendersConfig or None
        Benders 配置。None 使用默认。

    Returns
    -------
    BendersResult
        求解结果（目标值 + 迭代次数 + 时间）。
    """
    if benders_config is None:
        benders_config = BendersConfig()
    # 从 decomposition.yaml 填充默认值
    if benders_config.max_iter is None or benders_config.tol is None:
        defaults = _load_decomposition_config("benders")
        if benders_config.max_iter is None:
            benders_config.max_iter = defaults.get("max_iter", 50)
        if benders_config.tol is None:
            benders_config.tol = defaults.get("tol", 1e-4)

    t_start = time.perf_counter()
    master_time = 0.0
    sub_time = 0.0
    cuts: list[_BendersCut] = []
    history: list[dict[str, Any]] = []

    master_result: dict[str, Any] = {}
    sub_result: dict[str, Any] = {}

    for k in range(benders_config.max_iter):
        # 求解 Master（投资层）
        t_master = time.perf_counter()
        master_result = _solve_master(config, model_input, cuts, benders_config.solver_timeout_s)
        master_time += time.perf_counter() - t_master

        if master_result["status"] != "optimal":
            return BendersResult(
                status=master_result["status"],
                objective=master_result.get("objective", 0.0),
                iterations=k + 1,
                master_time_s=master_time,
                sub_time_s=sub_time,
                history=history,
            )

        # 从 Master 提取容量决策
        capacities = _extract_capacities_from_master(master_result)

        # 求解 Sub（运行层）
        t_sub = time.perf_counter()
        sub_result = _solve_operation_sub(
            config, model_input, capacities, benders_config.solver_timeout_s
        )
        sub_time += time.perf_counter() - t_sub

        # 记录迭代历史
        eta_val = master_result.get("eta_value", 0.0)
        sub_obj = sub_result.get("objective", 0.0) if sub_result["status"] == "optimal" else float("inf")
        gap = sub_obj - eta_val if sub_result["status"] == "optimal" else float("inf")
        history.append({
            "iteration": k + 1,
            "master_obj": master_result["objective"],
            "eta": eta_val,
            "sub_obj": sub_obj,
            "gap": gap,
            "n_cuts": len(cuts),
        })

        if sub_result["status"] == "optimal":
            # 检查最优性差距：eta ≈ sub_objective → 收敛
            if abs(gap) <= benders_config.tol:
                total = time.perf_counter() - t_start
                logger.info(
                    "Benders converged in %d iterations (|gap|=%.2e <= tol=%.1e), "
                    "total %.1fs (master %.1fs, sub %.1fs)",
                    k + 1, abs(gap), benders_config.tol, total, master_time, sub_time,
                )
                # 总目标 = CAPEX + OPEX = master_obj - eta + sub_obj
                # 由于 eta ≈ sub_obj → total ≈ master_obj
                total_obj = master_result["objective"] - eta_val + sub_obj
                return BendersResult(
                    status="optimal",
                    objective=total_obj,
                    iterations=k + 1,
                    master_time_s=master_time,
                    sub_time_s=sub_time,
                    history=history,
                )
            else:
                # 添加最优性割
                _add_optimality_cut(master_result, sub_result, cuts, k)
                logger.debug(
                    "Benders iter %d: eta=%.2f, sub_obj=%.2f, gap=%.2e → optimality cut",
                    k + 1, eta_val, sub_obj, gap,
                )
        else:
            # 不可行 → 添加可行性割
            _add_feasibility_cut(master_result, cuts, k, benders_config.feasibility_cut_incr_mw)
            logger.debug(
                "Benders iter %d: sub infeasibility → feasibility cut", k + 1
            )

    # 达到最大迭代
    total = time.perf_counter() - t_start
    logger.warning(
        "Benders max_iter reached (%d iters), total %.1fs", benders_config.max_iter, total
    )
    total_obj = master_result.get("objective", 0.0)
    if sub_result.get("status") == "optimal":
        total_obj = total_obj - master_result.get("eta_value", 0.0) + sub_result.get("objective", 0.0)
    return BendersResult(
        status="max_iter",
        objective=total_obj,
        iterations=benders_config.max_iter,
        master_time_s=master_time,
        sub_time_s=sub_time,
        history=history,
    )


# ---------------------------------------------------------------------------
# Capacity extraction helpers
# ---------------------------------------------------------------------------

def _extract_capacities_from_master(master_result: dict[str, Any]) -> dict[str, dict[str, float]]:
    """从 Master 结果提取容量字典 {source: {zone: mw}}。"""
    capacities: dict[str, dict[str, float]] = {}
    for (i, z), val in master_result.get("x_new", {}).items():
        capacities.setdefault(i, {})[z] = float(val)
    return capacities


# ---------------------------------------------------------------------------
# Master problem
# ---------------------------------------------------------------------------

def _build_master_model(
    config,
    model_input: "ModelInput",
    cuts: list[_BendersCut],
) -> pyo.ConcreteModel:
    """构建 Benders 主问题（投资 LP + eta + 割平面）。

    1. 调用 ``build_investment_model`` 构建投资 LP 骨架（含 x_new）；
    2. 添加辅助变量 ``eta >= 0``（运行成本近似）；
    3. 替换目标函数为 ``min CAPEX + eta``（不含 OPEX——由 Sub 处理）；
    4. 添加累积割平面（optimality / feasibility）。
    """
    from thermanexus.optimization.investment import build_investment_model

    model = build_investment_model(config, model_input)

    # 添加 eta 变量（运行成本近似，非负）
    model.eta = pyo.Var(domain=pyo.NonNegativeReals, initialize=0.0, bounds=(0, None))

    # 构建 Master 目标：min CAPEX + eta
    _attach_master_objective(model, config)

    # 添加割平面
    for k, cut in enumerate(cuts):
        _add_cut_to_master(model, cut, k)

    return model


def _attach_master_objective(
    model: pyo.ConcreteModel,
    config,
) -> None:
    """附加 Master 目标函数：min CAPEX + eta。

    仅含 CAPEX 项（不含 OPEX）——运行成本由 Sub 通过割平面反馈。
    """
    from thermanexus.optimization.objectives import (
        _capex_annualised,
        _storage_capex_annualised,
    )

    capex_ann = _capex_annualised(config)
    storage_capex_ann = _storage_capex_annualised(config)

    def _master_obj_rule(m: pyo.ConcreteModel) -> object:
        total = 0.0

        # 热源 CAPEX（年化，CNY/(kW·yr) × MW × 1000 = CNY/yr）
        if hasattr(m, "x_new"):
            for i in m.I:
                ann = capex_ann.get(i, 0.0)
                if ann == 0.0:
                    continue
                for z in m.Z:
                    total += ann * m.x_new[i, z] * 1000.0

        # 储热 CAPEX（年化，CNY/(MWh·yr) × MWh = CNY/yr）
        if hasattr(m, "x_new_storage"):
            for s_name in m.S:
                if s_name == "cold_storage":
                    continue
                ann = storage_capex_ann.get(s_name, 0.0)
                if ann == 0.0:
                    continue
                for z in m.Z:
                    total += ann * m.x_new_storage[s_name, z]

        # eta（运行成本近似）
        total += m.eta
        return total

    with contextlib.suppress(Exception):
        model.del_component("objective")
    with contextlib.suppress(Exception):
        model.del_component("cost_expr")
    model.objective = pyo.Objective(rule=_master_obj_rule, sense=pyo.minimize)


def _add_cut_to_master(
    model: pyo.ConcreteModel,
    cut: _BendersCut,
    cut_idx: int,
) -> None:
    """向 Master 添加割平面约束。

    Optimality::

        eta - Σ π[i,z] * x_new[i,z] >= rhs

    Feasibility::

        Σ x_new[i,z] >= rhs
    """
    if cut.kind == "optimality":
        coefficients = cut.coefficients
        rhs = cut.rhs

        def _opt_cut_rule(m: pyo.ConcreteModel, _idx=cut_idx) -> object:
            lhs = m.eta
            for (i, z), coeff in coefficients.items():
                lhs -= coeff * m.x_new[i, z]
            return lhs >= rhs

        # Use a unique name per cut to avoid collisions
        cut_name = f"_benders_opt_cut_{cut_idx}"
        setattr(model, cut_name, pyo.Constraint(rule=_opt_cut_rule))

    elif cut.kind == "feasibility":
        coefficients = cut.coefficients
        rhs = cut.rhs

        def _feas_cut_rule(m: pyo.ConcreteModel, _idx=cut_idx) -> object:
            lhs = sum(coeff * m.x_new[i, z] for (i, z), coeff in coefficients.items())
            return lhs >= rhs

        cut_name = f"_benders_feas_cut_{cut_idx}"
        setattr(model, cut_name, pyo.Constraint(rule=_feas_cut_rule))


def _solve_master(
    config,
    model_input: "ModelInput",
    cuts: list[_BendersCut],
    solver_timeout_s: int = 600,
) -> dict[str, Any]:
    """求解 Benders 主问题（投资层）。

    Returns
    -------
    dict with keys:
        status : str
        objective : float
        eta_value : float
        x_new : {(i, z): value}
        model : ConcreteModel
    """
    from thermanexus.optimization.solver import solve

    model = _build_master_model(config, model_input, cuts)

    result = solve(
        model,
        objective="cost",
        solver_timeout_s=solver_timeout_s,
        _skip_objective=True,
    )

    if result.status != "optimal":
        return {
            "status": result.status,
            "objective": 0.0,
            "eta_value": 0.0,
            "x_new": {},
            "model": model,
        }

    # 提取 x_new 决策值
    x_new_vals: dict[tuple[str, str], float] = {}
    if hasattr(model, "x_new"):
        for i in model.I:
            for z in model.Z:
                x_new_vals[(i, z)] = float(pyo.value(model.x_new[i, z]))

    eta_val = float(pyo.value(model.eta)) if hasattr(model, "eta") else 0.0

    return {
        "status": "optimal",
        "objective": float(result.objective),
        "eta_value": eta_val,
        "x_new": x_new_vals,
        "model": model,
    }


# ---------------------------------------------------------------------------
# Sub problem (operation)
# ---------------------------------------------------------------------------

def _build_operation_sub_model(
    config,
    model_input: "ModelInput",
    capacities: dict[str, dict[str, float]],
    storage_capacities: dict[str, dict[str, float]] | None = None,
) -> pyo.ConcreteModel:
    """构建 Benders 子问题（运行 LP + 固定容量）。

    调用 ``build_operation_model`` 构建运行 LP 并固定容量。
    """
    from thermanexus.optimization.operation import build_operation_model

    model = build_operation_model(
        config,
        model_input,
        capacities,
        storage_capacities=storage_capacities,
    )
    return model


def _solve_operation_sub(
    config,
    model_input: "ModelInput",
    capacities: dict[str, dict[str, float]],
    solver_timeout_s: int = 600,
    storage_capacities: dict[str, dict[str, float]] | None = None,
) -> dict[str, Any]:
    """求解 Benders 子问题（运行层）。

    Returns
    -------
    dict with keys:
        status : str
        objective : float  (OPEX)
        duals : {(t, i, z): dual_value}  (capacity_limit 对偶)
        model : ConcreteModel
    """
    from thermanexus.optimization.solver import solve

    model = _build_operation_sub_model(
        config, model_input, capacities, storage_capacities=storage_capacities
    )

    result = solve(model, objective="cost", solver_timeout_s=solver_timeout_s)

    if result.status != "optimal":
        return {
            "status": result.status,
            "objective": 0.0,
            "duals": {},
            "model": model,
        }

    # 提取 capacity_limit 对偶价格
    duals: dict[tuple[str, str, str], float] = {}
    if hasattr(model, "capacity_limit") and hasattr(model, "dual"):
        for t in model.T:
            for i in model.I:
                for z in model.Z:
                    c_ref = model.capacity_limit[t, i, z]
                    if c_ref in model.dual:
                        dual_val = model.dual[c_ref]
                        if dual_val is not None:
                            duals[(str(t), str(i), str(z))] = float(dual_val)

    return {
        "status": "optimal",
        "objective": float(result.objective),
        "duals": duals,
        "model": model,
    }


# ---------------------------------------------------------------------------
# Cut generation
# ---------------------------------------------------------------------------

def _add_optimality_cut(
    master_result: dict[str, Any],
    sub_result: dict[str, Any],
    cut_list: list[_BendersCut],
    iteration: int,
) -> None:
    """添加最优性割到 Master。

    从 Sub 的对偶价格生成 Benders 最优性割::

        eta >= sub_obj + Σ_{(i,z)} π[i,z] * (x_new[i,z] - x_new_fixed[i,z])

    其中 π[i,z] = Σ_t capacity_limit[t,i,z] 的对偶值。

    Parameters
    ----------
    master_result : dict
        Master 解（含 x_new 决策值）。
    sub_result : dict
        Sub 解（含 duals 和 objective）。
    cut_list : list[_BendersCut]
        割平面列表（原地追加）。
    iteration : int
        当前迭代编号。
    """
    sub_obj = sub_result["objective"]
    duals = sub_result["duals"]  # (t, i, z) → dual_value
    x_new_fixed = master_result["x_new"]  # (i, z) → capacity value

    # 聚合对偶：按 (i, z) 求和
    pi_agg: dict[tuple[str, str], float] = {}
    for (t, i, z), val in duals.items():
        key = (str(i), str(z))
        pi_agg[key] = pi_agg.get(key, 0.0) + val

    # 计算右端：sub_obj - Σ π[i,z] * x_new_fixed[i,z]
    rhs = sub_obj
    for (i, z), coeff in pi_agg.items():
        rhs -= coeff * x_new_fixed.get((i, z), 0.0)

    cut = _BendersCut(
        kind="optimality",
        coefficients=pi_agg,
        rhs=rhs,
        iteration=iteration,
    )
    cut_list.append(cut)


def _add_feasibility_cut(
    master_result: dict[str, Any],
    cut_list: list[_BendersCut],
    iteration: int,
    incr_mw: float = 1.0,
) -> None:
    """添加可行性割到 Master。

    Sub 不可行时，强制 Master 增加总容量::

        Σ_{(i,z)} x_new[i,z] >= Σ_{(i,z)} x_new_fixed[i,z] + ε

    这是 Farkas 割的简化形式——精确 Farkas 需 Phase-I 松弛，此处用
    "总容量增广"保证 Master 不会重复不可行的容量组合。

    Parameters
    ----------
    master_result : dict
        Master 解（含导致不可行的 x_new）。
    cut_list : list[_BendersCut]
        割平面列表（原地追加）。
    iteration : int
        当前迭代编号。
    incr_mw : float
        最小容量增量 [MW]。
    """
    x_new_fixed = master_result["x_new"]

    # 系数全 1（对每个 (i,z)）
    coefficients = {(i, z): 1.0 for (i, z) in x_new_fixed}
    total_fixed = sum(x_new_fixed.values())
    rhs = total_fixed + incr_mw

    cut = _BendersCut(
        kind="feasibility",
        coefficients=coefficients,
        rhs=rhs,
        iteration=iteration,
    )
    cut_list.append(cut)
