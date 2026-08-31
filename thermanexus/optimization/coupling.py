"""块坐标下降（BCD）框架——三层超图交替优化 + ADMM 对偶更新。

将超图三层分解模型（hypergraph.py）的全局问题分解为三个子问题：

1. **城市级子问题**：固定区域级和用户级变量，优化热源出力和跨区调度
2. **区域级子问题**：固定城市级和用户级变量，优化换热站和储热
3. **用户级子问题**：固定城市级和区域级变量，优化热泵和需求响应

每步子问题目标 = 局部目标 + 增广拉格朗日耦合项：

    L_k(x_k) = f_k(x_k) + λ^T (A_k x_k - b) + (ρ/2) ||A_k x_k - b||²

其中 λ 为对偶变量，ρ 为罚参数。

对偶变量更新（ADMM 风格）：

    λ^{k+1} = λ^k + ρ (A_k x_k^{k+1} - b)

收敛判据：
- 目标函数变化 < 1e-4（相对）
- 耦合违反量 < 1e-3 MW
- 最大迭代次数（默认 50）

References
----------
algorithm/21 —— 块坐标下降 + ADMM 对偶更新
algorithm/12 —— 超图三层分解（hypergraph.py）
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.hypergraph import (
    HypergraphModel,
    build_hypergraph_model,
    compute_coupling_violation,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class BCDConfig:
    """块坐标下降算法配置。

    Attributes
    ----------
    max_iter : int
        最大迭代次数。
    tol_objective : float
        目标函数相对变化收敛容差。
    tol_coupling : float
        耦合违反量收敛容差 [MW]。
    rho : float
        ADMM 罚参数。
    rho_adapt : bool
        是否自适应调整罚参数。
    rho_factor : float
        罚参数自适应缩放因子。
    verbose : bool
        是否输出迭代日志。
    """
    max_iter: int = 50
    tol_objective: float = 1e-4
    tol_coupling: float = 1e-3
    rho: float = 1.0
    rho_adapt: bool = True
    rho_factor: float = 2.0
    verbose: bool = True


@dataclass
class BCDIteration:
    """单次 BCD 迭代记录。

    Attributes
    ----------
    iteration : int
        迭代编号。
    objective : float
        全局目标函数值。
    city_objective : float
        城市级目标值。
    zone_objective : float
        区域级目标值。
    building_objective : float
        用户级目标值。
    coupling_violation : dict[str, float]
        耦合违反量。
    solve_time_s : float
        本轮求解时间 [s]。
    """
    iteration: int
    objective: float
    city_objective: float = 0.0
    zone_objective: float = 0.0
    building_objective: float = 0.0
    coupling_violation: dict[str, float] = field(default_factory=dict)
    solve_time_s: float = 0.0


@dataclass
class BCDResult:
    """BCD 算法求解结果。

    Attributes
    ----------
    status : str
        求解状态（"optimal" | "max_iter" | "error"）。
    objective : float
        最终全局目标函数值。
    iterations : list[BCDIteration]
        迭代历史。
    hypergraph : HypergraphModel | None
        最终超图模型（含求解后的变量值）。
    total_time_s : float
        总求解时间 [s]。
    """
    status: str
    objective: float
    iterations: list[BCDIteration] = field(default_factory=list)
    hypergraph: HypergraphModel | None = None
    total_time_s: float = 0.0


# ---------------------------------------------------------------------------
# Layer objectives (augmented Lagrangian)
# ---------------------------------------------------------------------------

def _build_city_objective(
    hg: HypergraphModel,
    config: Config,
    bcd_config: BCDConfig,
) -> None:
    """构建城市级子问题目标函数（含增广拉格朗日耦合项）。

    目标 = Σ_{t,i,z} fuel_cost[i] * x_city_supply[t,i,z]
           + Σ_{t,z_src,z_dst} cross_zone_cost * x_city_cross_zone[t,z_src,z_dst]
           + Σ_z (λ_c2z,z * (supply_z - target_z) + (ρ/2) * (supply_z - target_z)²)

    其中 supply_z = Σ_t,i x_city_supply[t,i,z] / |T|（城市级对 zone z 的平均出力）。
    """
    m = hg.city_model
    if m is None:
        return

    rho = bcd_config.rho

    # 燃料成本系数
    fuel_costs = {}
    for i in m.I:
        te = getattr(config, "techno_economic", None)
        if te is not None:
            sp = te.source_params.get(i)
            if sp is not None:
                fuel_costs[i] = sp.fuel_cost if hasattr(sp, "fuel_cost") else 100.0
            else:
                fuel_costs[i] = 100.0
        else:
            fuel_costs[i] = 100.0
    m._fuel_cost_city = pyo.Param(m.I, initialize=fuel_costs, mutable=True)

    # 跨区调度成本（小罚项，鼓励就地平衡）
    cross_zone_cost = getattr(
        getattr(config, "hypergraph", None), "cross_zone_dispatch_cost", 10.0
    ) or 10.0

    # 耦合变量查找
    c2z_map = {cv.zone_id: cv for cv in hg.city_to_zone}

    def _city_obj_rule(mod):
        # 燃料成本
        fuel = sum(
            mod._fuel_cost_city[i] * mod.x_city_supply[t, i, z]
            for t in mod.T for i in mod.I for z in mod.Z
        )
        # 跨区调度成本
        cross = sum(
            cross_zone_cost * mod.x_city_cross_zone[t, z_src, z_dst]
            for t in mod.T
            for z_src in mod.Z
            for z_dst in mod.Z
            if z_src != z_dst
        )
        # 增广拉格朗日耦合项（线性化：仅用对偶项 λ·diff，
        # 不用二次罚项 (ρ/2)·diff² —— HiGHS 不支持 QP）
        aug_lag = 0.0
        for z in mod.Z:
            cv = c2z_map.get(z)
            if cv is None:
                continue
            n_t = len(list(mod.T))
            # 城市级对 zone z 的平均出力
            supply_z = sum(
                mod.x_city_supply[t, i, z] for t in mod.T for i in mod.I
            ) / max(n_t, 1)
            diff = supply_z - cv.target_mw
            aug_lag += cv.dual * diff
        return fuel + cross + aug_lag

    if hasattr(m, "objective"):
        m.del_component("objective")
    m.objective = pyo.Objective(rule=_city_obj_rule, sense=pyo.minimize)


def _build_zone_objective(
    hg: HypergraphModel,
    config: Config,
    bcd_config: BCDConfig,
) -> None:
    """构建区域级子问题目标函数（含增广拉格朗日耦合项）。

    目标 = Σ_{t,z} exchange_cost * x_zone_exchange[t,z]
           + Σ_{t,s,z} storage_cost * (charge + discharge)
           + Σ_z (λ_c2z,z * (exchange_z - target_z) + (ρ/2) * (exchange_z - target_z)²)
           + Σ_z (λ_z2b,z * (exchange_z - target_z) + (ρ/2) * (exchange_z - target_z)²)
    """
    m = hg.zone_model
    if m is None:
        return

    rho = bcd_config.rho

    # 换热站运行成本
    exchange_cost = getattr(
        getattr(config, "hypergraph", None), "exchange_operating_cost", 5.0
    ) or 5.0
    storage_cost = getattr(
        getattr(config, "hypergraph", None), "storage_operating_cost", 1.0
    ) or 1.0

    c2z_map = {cv.zone_id: cv for cv in hg.city_to_zone}
    z2b_map = {cv.zone_id: cv for cv in hg.zone_to_building}

    def _zone_obj_rule(mod):
        # 换热站运行成本
        exch = sum(
            exchange_cost * mod.x_zone_exchange[t, z]
            for t in mod.T for z in mod.Z
        )
        # 储热运行成本
        stor = sum(
            storage_cost * (
                mod.x_zone_storage_charge[t, s, z]
                + mod.x_zone_storage_discharge[t, s, z]
            )
            for t in mod.T for s in mod.S for z in mod.Z
        )
        # 增广拉格朗日耦合项（城市→区域 + 区域→用户）
        aug_lag = 0.0
        for z in mod.Z:
            n_t = len(list(mod.T))
            # 区域级对 zone z 的平均换热出力
            exchange_z = sum(
                mod.x_zone_exchange[t, z] for t in mod.T
            ) / max(n_t, 1)

            # 城市→区域耦合（线性化：仅对偶项）
            cv_c2z = c2z_map.get(z)
            if cv_c2z is not None:
                diff_c2z = exchange_z - cv_c2z.target_mw
                aug_lag += cv_c2z.dual * diff_c2z

            # 区域→用户耦合（线性化：仅对偶项）
            cv_z2b = z2b_map.get(z)
            if cv_z2b is not None:
                diff_z2b = exchange_z - cv_z2b.target_mw
                aug_lag += cv_z2b.dual * diff_z2b

        return exch + stor + aug_lag

    if hasattr(m, "objective"):
        m.del_component("objective")
    m.objective = pyo.Objective(rule=_zone_obj_rule, sense=pyo.minimize)


def _build_building_objective(
    hg: HypergraphModel,
    config: Config,
    bcd_config: BCDConfig,
) -> None:
    """构建用户级子问题目标函数（含增广拉格朗日耦合项）。

    目标 = Σ_{t,z} elec_price[t] * x_building_heat_pump[t,z] / COP
           + Σ_{t,z} dr_penalty * x_building_demand_response[t,z]²
           + Σ_z (λ_z2b,z * (heat_pump_z - target_z) + (ρ/2) * (heat_pump_z - target_z)²)
    """
    m = hg.building_model
    if m is None:
        return

    rho = bcd_config.rho

    # 需求响应惩罚系数
    dr_penalty = getattr(
        getattr(config, "hypergraph", None), "demand_response_penalty", 50.0
    ) or 50.0

    # COP（热泵性能系数，默认 3.0）
    cop = getattr(
        getattr(config, "hypergraph", None), "heat_pump_cop", 3.0
    ) or 3.0

    z2b_map = {cv.zone_id: cv for cv in hg.zone_to_building}

    def _building_obj_rule(mod):
        # 热泵电耗成本
        elec = sum(
            mod.electricity_price[t] * mod.x_building_heat_pump[t, z] / cop
            for t in mod.T for z in mod.Z
        )
        # 需求响应惩罚（线性化：HiGHS 不支持 QP）
        dr = sum(
            dr_penalty * mod.x_building_demand_response[t, z]
            for t in mod.T for z in mod.Z
        )
        # 增广拉格朗日耦合项（区域→用户）
        aug_lag = 0.0
        for z in mod.Z:
            cv = z2b_map.get(z)
            if cv is None:
                continue
            n_t = len(list(mod.T))
            # 用户级对 zone z 的平均热泵出力
            heat_pump_z = sum(
                mod.x_building_heat_pump[t, z] for t in mod.T
            ) / max(n_t, 1)
            diff = heat_pump_z - cv.target_mw
            aug_lag += cv.dual * diff
        return elec + dr + aug_lag

    if hasattr(m, "objective"):
        m.del_component("objective")
    m.objective = pyo.Objective(rule=_building_obj_rule, sense=pyo.minimize)


# ---------------------------------------------------------------------------
# Subproblem solvers
# ---------------------------------------------------------------------------

def _solve_city_subproblem(
    hg: HypergraphModel,
    config: Config,
    solver_timeout_s: int = 120,
) -> tuple[str, float]:
    """求解城市级子问题。

    Returns
    -------
    tuple[str, float]
        (status, objective_value)。
    """
    from thermanexus.optimization.solver import solve

    m = hg.city_model
    if m is None:
        return ("error", 0.0)
    result = solve(m, objective="cost", solver_timeout_s=solver_timeout_s, _skip_objective=True)
    obj = result.objective if result.objective is not None else 0.0
    return (result.status, float(obj))


def _solve_zone_subproblem(
    hg: HypergraphModel,
    config: Config,
    solver_timeout_s: int = 120,
) -> tuple[str, float]:
    """求解区域级子问题。

    Returns
    -------
    tuple[str, float]
        (status, objective_value)。
    """
    from thermanexus.optimization.solver import solve

    m = hg.zone_model
    if m is None:
        return ("error", 0.0)
    result = solve(m, objective="cost", solver_timeout_s=solver_timeout_s, _skip_objective=True)
    obj = result.objective if result.objective is not None else 0.0
    return (result.status, float(obj))


def _solve_building_subproblem(
    hg: HypergraphModel,
    config: Config,
    solver_timeout_s: int = 120,
) -> tuple[str, float]:
    """求解用户级子问题。

    Returns
    -------
    tuple[str, float]
        (status, objective_value)。
    """
    from thermanexus.optimization.solver import solve

    m = hg.building_model
    if m is None:
        return ("error", 0.0)
    result = solve(m, objective="cost", solver_timeout_s=solver_timeout_s, _skip_objective=True)
    obj = result.objective if result.objective is not None else 0.0
    return (result.status, float(obj))


# ---------------------------------------------------------------------------
# Coupling variable update (ADMM)
# ---------------------------------------------------------------------------

def _update_coupling_variables(
    hg: HypergraphModel,
    bcd_config: BCDConfig,
) -> None:
    """更新层间耦合变量（ADMM 对偶更新 + consensus 目标更新）。

    对偶更新：λ^{k+1} = λ^k + ρ * (actual - target)
    目标更新：target^{k+1} = 上游层最新出力
    actual^{k+1} = 下游层最新接收
    """
    rho = bcd_config.rho

    # -- 城市→区域耦合 --
    for cv in hg.city_to_zone:
        m_city = hg.city_model
        if m_city is None:
            continue
        z = cv.zone_id
        # 城市级对 zone z 的平均出力
        n_t = len(list(m_city.T))
        supply_z = sum(
            pyo.value(m_city.x_city_supply[t, i, z], exception=False) or 0.0
            for t in m_city.T for i in m_city.I
        ) / max(n_t, 1)
        # 更新目标（上游承诺）
        cv.target_mw = supply_z

    # -- 区域→用户耦合 --
    for cv in hg.zone_to_building:
        m_zone = hg.zone_model
        if m_zone is None:
            continue
        z = cv.zone_id
        # 区域级对 zone z 的平均换热出力
        n_t = len(list(m_zone.T))
        exchange_z = sum(
            pyo.value(m_zone.x_zone_exchange[t, z], exception=False) or 0.0
            for t in m_zone.T
        ) / max(n_t, 1)
        # 更新目标（上游承诺）
        cv.target_mw = exchange_z

    # -- 对偶变量更新 --
    for cv in hg.city_to_zone:
        m_zone = hg.zone_model
        if m_zone is None:
            continue
        z = cv.zone_id
        n_t = len(list(m_zone.T))
        # 下游层（区域级）实际接收
        exchange_z = sum(
            pyo.value(m_zone.x_zone_exchange[t, z], exception=False) or 0.0
            for t in m_zone.T
        ) / max(n_t, 1)
        cv.actual_mw = exchange_z
        # ADMM 对偶更新
        cv.dual += rho * (cv.actual_mw - cv.target_mw)

    for cv in hg.zone_to_building:
        m_building = hg.building_model
        if m_building is None:
            continue
        z = cv.zone_id
        n_t = len(list(m_building.T))
        # 下游层（用户级）实际消耗
        heat_pump_z = sum(
            pyo.value(m_building.x_building_heat_pump[t, z], exception=False) or 0.0
            for t in m_building.T
        ) / max(n_t, 1)
        cv.actual_mw = heat_pump_z
        # ADMM 对偶更新
        cv.dual += rho * (cv.actual_mw - cv.target_mw)


# ---------------------------------------------------------------------------
# Adaptive penalty update
# ---------------------------------------------------------------------------

def _adapt_penalty(
    bcd_config: BCDConfig,
    coupling_violation: dict[str, float],
) -> None:
    """自适应调整 ADMM 罚参数。

    当耦合违反量较大时增大 ρ，当违反量较小时减小 ρ。
    策略：原始残差 > 10 × 对偶残差 → ρ *= factor
          对偶残差 > 10 × 原始残差 → ρ /= factor
    """
    if not bcd_config.rho_adapt:
        return

    max_violation = max(
        coupling_violation.get("city_to_zone_max", 0.0),
        coupling_violation.get("zone_to_building_max", 0.0),
    )

    # 简单自适应：违反量 > 1 MW 时增大罚参数
    if max_violation > 1.0:
        bcd_config.rho *= bcd_config.rho_factor
        logger.debug("Penalty increased: rho = %.4f", bcd_config.rho)
    elif max_violation < 0.01 and bcd_config.rho > 0.1:
        bcd_config.rho /= bcd_config.rho_factor
        logger.debug("Penalty decreased: rho = %.4f", bcd_config.rho)


# ---------------------------------------------------------------------------
# Main BCD solver
# ---------------------------------------------------------------------------

def solve_bcd(
    config: Config,
    model_input: ModelInput,
    bcd_config: BCDConfig | None = None,
    solver_timeout_s: int = 120,
) -> BCDResult:
    """块坐标下降求解器——三层超图交替优化。

    主入口：构建超图模型 → 交替优化各层 → 更新对偶变量 → 收敛判断。

    Parameters
    ----------
    config : Config
        场景配置。
    model_input : ModelInput
        全系统数据注入。
    bcd_config : BCDConfig or None
        BCD 算法配置。None 使用默认配置。
    solver_timeout_s : int
        每个子问题的 HiGHS 时限。

    Returns
    -------
    BCDResult
        求解结果（含迭代历史和最终模型）。
    """
    if bcd_config is None:
        bcd_config = BCDConfig()

    t_start = time.perf_counter()

    # -- Build hypergraph model --
    hg = build_hypergraph_model(config, model_input)

    prev_objective = float("inf")
    iterations: list[BCDIteration] = []

    for k in range(bcd_config.max_iter):
        t_iter = time.perf_counter()

        # -- Step 1: Build objectives (augmented Lagrangian) --
        _build_city_objective(hg, config, bcd_config)
        _build_zone_objective(hg, config, bcd_config)
        _build_building_objective(hg, config, bcd_config)

        # -- Step 2: Solve subproblems (Gauss-Seidel order: city → zone → building) --
        city_status, city_obj = _solve_city_subproblem(hg, config, solver_timeout_s)
        zone_status, zone_obj = _solve_zone_subproblem(hg, config, solver_timeout_s)
        building_status, building_obj = _solve_building_subproblem(
            hg, config, solver_timeout_s,
        )

        # 检查子问题求解状态
        if city_status != "optimal" or zone_status != "optimal" or building_status != "optimal":
            logger.warning(
                "BCD iter %d: subproblem not optimal (city=%s, zone=%s, building=%s)",
                k, city_status, zone_status, building_status,
            )

        # -- Step 3: Update coupling variables (ADMM) --
        _update_coupling_variables(hg, bcd_config)

        # -- Step 4: Compute metrics --
        total_obj = city_obj + zone_obj + building_obj
        coupling_viol = compute_coupling_violation(hg)

        iter_time = time.perf_counter() - t_iter

        bcd_iter = BCDIteration(
            iteration=k,
            objective=total_obj,
            city_objective=city_obj,
            zone_objective=zone_obj,
            building_objective=building_obj,
            coupling_violation=coupling_viol,
            solve_time_s=iter_time,
        )
        iterations.append(bcd_iter)

        if bcd_config.verbose:
            logger.info(
                "BCD iter %d: obj=%.4f (city=%.2f, zone=%.2f, building=%.2f), "
                "coupling_viol=(cz_max=%.4f, zb_max=%.4f), time=%.2fs",
                k, total_obj, city_obj, zone_obj, building_obj,
                coupling_viol.get("city_to_zone_max", 0.0),
                coupling_viol.get("zone_to_building_max", 0.0),
                iter_time,
            )

        # -- Step 5: Convergence check --
        obj_change = abs(total_obj - prev_objective) / max(abs(prev_objective), 1e-10)
        max_coupling_viol = max(
            coupling_viol.get("city_to_zone_max", 0.0),
            coupling_viol.get("zone_to_building_max", 0.0),
        )

        if obj_change < bcd_config.tol_objective and max_coupling_viol < bcd_config.tol_coupling:
            if bcd_config.verbose:
                logger.info(
                    "BCD converged at iter %d: obj_change=%.2e, coupling_viol=%.4f MW",
                    k, obj_change, max_coupling_viol,
                )
            total_time = time.perf_counter() - t_start
            return BCDResult(
                status="optimal",
                objective=total_obj,
                iterations=iterations,
                hypergraph=hg,
                total_time_s=total_time,
            )

        # -- Step 6: Adaptive penalty --
        _adapt_penalty(bcd_config, coupling_viol)

        prev_objective = total_obj

    # Max iterations reached
    total_time = time.perf_counter() - t_start
    logger.warning("BCD reached max iterations (%d)", bcd_config.max_iter)
    return BCDResult(
        status="max_iter",
        objective=prev_objective,
        iterations=iterations,
        hypergraph=hg,
        total_time_s=total_time,
    )
