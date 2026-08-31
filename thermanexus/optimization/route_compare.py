"""三路线对比——同一城市两阶段求解三种技术路线 LP，汇总三维 Pareto。

每条路线激活不同的约束集（见 ``_ROUTE_CONSTRAINTS``），先以 cost 目标
求解投资 LP（典型日）定容量，再以 emission 目标求解运行 LP（固定容量）
得调度，记录成本-排放-利旧三维坐标，最后筛选非支配解构成 Pareto 前沿。

设计决策（来自 spec 修订 commit 2a975c6 / 2026-07-31 reuse 第三轴）：

1. **串行求解**：HiGHS 是 CPU-bound 进程内求解，asyncio 无加速。
2. **路线区分**：通过 ``_ROUTE_CONSTRAINTS`` 字典，每条路线激活不同约束集。
3. **两阶段**：阶段 1 投资 LP（``add_investment_variables``，cost 目标）
   的 x_new 容量计划是路线差异的实质；阶段 2 运行 LP（``fix_capacities``，
   emission 目标）提供排放坐标。reuse 评分取阶段 1 cost 最优解的容量计划
   + 其调度（H3 裁决），阶段 2 仅提供排放坐标。

参考文献
----------
- ``docs/superpowers/specs/2026-07-30-competition-differentiation-design.md``
  Analysis Layer 部分
- ``thermanexus/optimization/_base_model.py`` — ``_build_base_model``
- ``thermanexus/optimization/investment.py`` — ``add_investment_variables``
- ``thermanexus/optimization/operation.py`` — ``fix_capacities``
- ``thermanexus/optimization/solver.py`` — ``solve`` + ``SolveResult``
- ``thermanexus/optimization/reuse.py`` — ``compute_reuse_report``
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization._base_model import _build_base_model
from thermanexus.optimization.investment import add_investment_variables
from thermanexus.optimization.operation import fix_capacities
from thermanexus.optimization.reuse import compute_reuse_report
from thermanexus.optimization.solver import solve

# 不同路线激活不同的约束集——比较不同技术方案的差异
# 约束名称必须已在 constraints/_registry.py 中注册
_ROUTE_CONSTRAINTS: dict[str, list[str]] = {
    # 大热网：完整管网 + 枝状二次网 + 既存管网约束
    # 注意：不含 city_mode —— 路线对比关注容量/调度技术差异，不叠加
    # 城市规模政策约束（阶段 1 投资 LP 含 x_new，city_mode 会激活）
    # S1 T2：C4 "network" 已移除（管损并入 C2 节点平衡）——不再列出
    "large_network": [
        "capacity",
        "thermal_balance",
        "storage_dynamics",
        "ramp",
        "supply_temp",
        "comfort",
        "tree",
        "siting",
        "electric_balance",
        "high_grade",
        "legacy_temp",
        "legacy_network",
        "substation",
    ],
    # 区域供热：有管网但无枝状二次网（小区域不显著），无 TCES
    "district": [
        "capacity",
        "thermal_balance",
        "storage_dynamics",
        "ramp",
        "supply_temp",
        "comfort",
        "siting",
        "electric_balance",
        "substation",
    ],
    # 分布式：户级热泵，无区域管网，无二次网，无储热
    "distributed": [
        "capacity",
        "thermal_balance",
        "ramp",
        "supply_temp",
        "comfort",
        "siting",
        "electric_balance",
    ],
}


@dataclass
class RouteResult:
    """单条路线的求解摘要。

    不嵌入完整 ``SolveResult``，只保留成本-排放-利旧坐标和求解元数据。
    """

    route_type: str
    """路线类型："large_network" / "district" / "distributed"。"""

    status: str
    """求解状态："optimal" / "infeasible" / "timeout" / "error"。"""

    total_cost_CNY: float
    """年化总成本 [CNY]（来自 cost 目标求解的 objective）。"""

    total_emission_tCO2: float
    """总排放量 [tCO2]（来自 emission 目标求解的 objective）。"""

    solve_time_s: float
    """求解耗时 [s]（cost + emission 两次求解之和）。"""

    reuse_score: float = 0.0
    """利旧综合分 [0,1]（cost 最优解容量计划 + 其调度计算）。"""

    reuse_breakdown: dict[str, float] | None = None
    """四维分项：spatial / temporal / temperature / economic。"""


@dataclass
class RouteComparisonReport:
    """三路线对比报告。"""

    routes: list[RouteResult]
    """所有路线的求解结果（按 routes 参数顺序）。"""

    pareto_front: list[RouteResult]
    """非支配解集（Pareto 前沿），按 total_cost_CNY 升序排列。"""


def _solve_route(
    config: Config,
    model_input: ModelInput,
    constraint_names: list[str],
    solver_timeout_s: int = 600,
) -> RouteResult:
    """两阶段求解单条路线。

    阶段 1：投资 LP（典型日，cost 目标）定容量——x_new 由路线约束集
           决定，容量计划是路线差异的实质。
    阶段 2：运行 LP（固定容量，emission 目标）提供排放坐标。
    reuse 评分取阶段 1 cost 最优解容量计划 + 其调度（H3 裁决）；
    阶段 2 仅提供排放坐标。

    典型日契约：投资阶段期望典型日切片后的 ModelInput（项目两阶段约定，
    全季输入会使投资 LP 超规模）；运行阶段同 horizon（典型日同集），
    reuse 的 σ 按该 horizon 计算（spec 已注明）。

    串行求解（HiGHS CPU-bound）。

    Parameters
    ----------
    config : Config
        场景配置。
    model_input : ModelInput
        数据注入。
    constraint_names : list[str]
        该路线激活的约束名称列表。
    solver_timeout_s : int
        单次求解超时 [s]。

    Returns
    -------
    RouteResult
        求解摘要（status 反映两次求解中较差的那个）。
    """
    route_type = _route_type_for(constraint_names)

    # -- 阶段 1：投资 LP 定容 -------------------------------------------
    inv_model = _build_base_model(config, model_input, constraint_names)
    add_investment_variables(inv_model, config, model_input)
    cost_result = solve(inv_model, objective="cost", solver_timeout_s=solver_timeout_s)

    if cost_result.status != "optimal":
        # 阶段 1 失败：容量计划无意义，跳过阶段 2（调度/评分均无值）
        return RouteResult(
            route_type=route_type,
            status=cost_result.status,
            total_cost_CNY=float("inf"),
            total_emission_tCO2=float("inf"),
            solve_time_s=cost_result.solver_time_s,
        )

    capacities: dict[str, dict[str, float]] = {
        i: {z: pyo.value(inv_model.x_new[i, z]) for z in inv_model.Z}
        for i in inv_model.I
    }

    # -- 阶段 2：运行 LP 提供排放坐标 -----------------------------------
    op_model = _build_base_model(config, model_input, constraint_names)
    fix_capacities(op_model, capacities)
    emission_result = solve(
        op_model, objective="emission", solver_timeout_s=solver_timeout_s
    )

    # -- reuse 评分（阶段 1 cost 最优解容量计划 + 其调度，H3）------------
    # 阶段 1 非 optimal 已提前返回，此处 inv_model 必有完整解。
    dispatch = {
        i: np.array(
            [
                [pyo.value(inv_model.x_out[t, i, z]) for z in inv_model.Z]
                for t in inv_model.T
            ],
            dtype=float,
        )
        for i in inv_model.I
    }
    storage_net = None
    if (
        "storage_dynamics" in inv_model._active_constraints
        and hasattr(inv_model, "x_discharge")
        and hasattr(inv_model, "x_charge")
    ):
        storage_net = np.array(
            [
                [
                    sum(
                        pyo.value(inv_model.x_discharge[t, s, z])
                        - pyo.value(inv_model.x_charge[t, s, z])
                        for s in inv_model.S
                    )
                    for z in inv_model.Z
                ]
                for t in inv_model.T
            ],
            dtype=float,
        )
    demand = np.array(model_input.demand, dtype=float)
    report = compute_reuse_report(
        config, capacities, dispatch, demand, storage_net=storage_net
    )
    reuse_score = report.composite
    reuse_breakdown = report.scores

    # -- 状态综合（两次求解中较差者）-----------------------------------
    if cost_result.status == "optimal" and emission_result.status == "optimal":
        status = "optimal"
    elif cost_result.status == "infeasible" or emission_result.status == "infeasible":
        status = "infeasible"
    elif cost_result.status == "timeout" or emission_result.status == "timeout":
        status = "timeout"
    else:
        status = "error"

    total_cost = cost_result.objective if cost_result.objective is not None else float("inf")
    total_emission = (
        emission_result.objective if emission_result.objective is not None else float("inf")
    )
    total_time = cost_result.solver_time_s + emission_result.solver_time_s

    return RouteResult(
        route_type=route_type,
        status=status,
        total_cost_CNY=total_cost,
        total_emission_tCO2=total_emission,
        solve_time_s=total_time,
        reuse_score=reuse_score,
        reuse_breakdown=reuse_breakdown,
    )


def _resolve_route_constraints(config: Config | None) -> dict[str, list[str]]:
    """解析路线约束字典：优先使用 config.route_constraints_override，
    缺失时 fallback 到默认 ``_ROUTE_CONSTRAINTS``。
    """
    if config is not None:
        override: dict[str, list[str]] | None = getattr(
            config, "route_constraints_override", None
        )
        if override is not None:
            return override
    return _ROUTE_CONSTRAINTS


def _route_type_for(constraint_names: list[str]) -> str:
    """根据约束名称列表反推路线类型。"""
    for route_type, names in _ROUTE_CONSTRAINTS.items():
        if names == constraint_names:
            return route_type
    return "custom"


def _filter_pareto(routes: list[RouteResult]) -> list[RouteResult]:
    """从路线结果中筛选非支配解（三维 Pareto）。

    路线 A 支配路线 B 当且仅当：
    ``cost_A <= cost_B`` 且 ``emission_A <= emission_B`` 且 ``reuse_A >= reuse_B``
    （利旧度最大化，与其他两轴方向相反），且至少有一个严格不等式。

    仅考虑 status == "optimal" 的结果。
    """
    valid = [r for r in routes if r.status == "optimal"]
    if len(valid) < 2:
        return valid

    pareto: list[RouteResult] = []
    for i, ri in enumerate(valid):
        dominated = False
        for j, rj in enumerate(valid):
            if i == j:
                continue
            if (
                rj.total_cost_CNY <= ri.total_cost_CNY
                and rj.total_emission_tCO2 <= ri.total_emission_tCO2
                and rj.reuse_score >= ri.reuse_score
                and (
                    rj.total_cost_CNY < ri.total_cost_CNY
                    or rj.total_emission_tCO2 < ri.total_emission_tCO2
                    or rj.reuse_score > ri.reuse_score
                )
            ):
                dominated = True
                break
        if not dominated:
            pareto.append(ri)

    # 按成本升序排列
    pareto.sort(key=lambda r: r.total_cost_CNY)
    return pareto


def compare_routes(
    config: Config,
    model_input: ModelInput,
    routes: list[str] | None = None,
    solver_timeout_s: int = 600,
) -> RouteComparisonReport:
    """三路线对比——多次调用 LP，汇总 Pareto。

    串行求解（HiGHS CPU-bound）。
    每条路线使用不同的约束激活集（``_ROUTE_CONSTRAINTS``）。

    Parameters
    ----------
    config : Config
        场景配置。
    model_input : ModelInput
        数据注入（来自 ``data/pipeline.py`` 的 ``assemble_model_input``）。
    routes : list[str] | None
        要对比的路线列表。默认全部三条路线。
    solver_timeout_s : int
        单次求解超时 [s]。

    Returns
    -------
    RouteComparisonReport
        包含所有路线结果和 Pareto 前沿。
    """
    if routes is None:
        routes = list(_ROUTE_CONSTRAINTS.keys())

    # 验证路线名称
    for route in routes:
        if route not in _ROUTE_CONSTRAINTS:
            raise ValueError(
                f"Unknown route type: {route!r}. "
                f"Available: {list(_ROUTE_CONSTRAINTS.keys())}"
            )

    results: list[RouteResult] = []
    for route in routes:
        constraint_names = _ROUTE_CONSTRAINTS[route]
        route_result = _solve_route(
            config, model_input, constraint_names, solver_timeout_s
        )
        results.append(route_result)

    pareto = _filter_pareto(results)

    return RouteComparisonReport(
        routes=results,
        pareto_front=pareto,
    )


def get_route_constraints(route_type: str) -> list[str]:
    """获取指定路线的约束名称列表。

    Parameters
    ----------
    route_type : str
        路线类型："large_network" / "district" / "distributed"。

    Returns
    -------
    list[str]
        该路线激活的约束名称列表。

    Raises
    ------
    ValueError
        如果路线类型未知。
    """
    if route_type not in _ROUTE_CONSTRAINTS:
        raise ValueError(
            f"Unknown route type: {route_type!r}. "
            f"Available: {list(_ROUTE_CONSTRAINTS.keys())}"
        )
    return list(_ROUTE_CONSTRAINTS[route_type])


def available_routes() -> list[str]:
    """返回所有可用的路线类型名称。"""
    return list(_ROUTE_CONSTRAINTS.keys())
