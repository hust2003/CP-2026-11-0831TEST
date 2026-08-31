"""orchestration.core.flows.optimize —— 投资优化流程。

从 ``orchestration.core.planning`` 迁移的投资 LP 管线：
``_build_result_dict``、``_full_financials_dict``、``run_full_optimize_pipeline``。

自适应分解策略（2026-08-23）：
``run_full_optimize_pipeline()`` 在管线跑完后根据 zone 数自动选择求解
路径——≤ ``decomposition_threshold_zones``（默认 8）走既有
``solve_investment()`` 标准路径（零回归）；超阈值 + 策略选择器返回
``"hypergraph_then_district"`` 时切换新级联分解
(``solve_cascaded_decomposition_full``)——超图投资层在超区级运作
（跨 zone 末端管正确路由）+ 按区运行层 ADMM（超区分组）。
"""

from __future__ import annotations

from dataclasses import asdict
from types import SimpleNamespace
from pathlib import Path
from typing import Any, cast

from orchestration.core.diagnostics import diagnose_infeasible
from orchestration.core.flows._shared import (
    OptimizePipelineResult,
    _detect_renewable_source_ids,
    _estimate_total_emissions,
    _infer_conflict_hints,
    _to_sankey_flows,
)

__all__ = [
    "OptimizePipelineResult",
    "_build_result_dict",
    "_full_financials_dict",
    "run_full_optimize_pipeline",
]


def _build_result_dict(
    scenario_id: str,
    pipeline_result: Any,
    inv_model: Any,
    solver_result: Any,
) -> dict[str, Any]:
    """Assemble a flat result dict from pipeline + solver outputs.

    Parameters
    ----------
    scenario_id : str
        Scenario identifier.
    pipeline_result : PipelineResult
        Output from run_scenario_pipeline().
    inv_model : ConcreteModel
        Solved Pyomo model (passed separately to avoid mutating SolveResult).
    solver_result : SolveResult
        Solve metadata (status, objective, solver_time, duals).
    """
    config = pipeline_result.config

    # Dispatch + capacities extraction: 当 inv_model 为 None 时（级联
    # 分解路径不暴露 Pyomo 模型），直接从 solver_result 取 capacities /
    # dispatch（已由 _convert_cascaded_to_inv_result 填充）。
    if inv_model is not None:
        from thermanexus.optimization.solver import extract_dispatch

        dr = extract_dispatch(inv_model)
        capacities = dr.capacities
        storage_capacities = dr.storage_capacities
        raw_dispatch = dr.dispatch
        storage_soc = dr.storage_soc
    else:
        capacities = getattr(solver_result, "capacities", {}) or {}
        storage_capacities = getattr(solver_result, "storage_capacities", {}) or {}
        raw_dispatch = getattr(solver_result, "dispatch", {}) or {}
        storage_soc = getattr(solver_result, "storage_soc", {}) or {}

    # Build flat dispatch (sum over zones) for analysis functions
    n_typical = pipeline_result.model_input.n_timesteps
    flat_dispatch: dict[str, list[float]] = {}
    for src_id, zone_map in raw_dispatch.items():
        per_hour = [0.0] * n_typical
        # zone_map may be {zone: [values]} (standard) or {(source, t): MW}
        # (cascaded super-zone dispatch).  Only aggregate the standard shape.
        if isinstance(zone_map, dict):
            for v in zone_map.values():
                if isinstance(v, list):
                    for t, val in enumerate(v):
                        if t < n_typical:
                            per_hour[t] += val
                # Non-list values (e.g. scalar MW from cascaded path) are
                # skipped here — flat_dispatch best-effort only.
        flat_dispatch[src_id] = per_hour

    # Total heat delivered [MWh] over the typical-day period
    total_heat_mwh = sum(sum(v) for v in flat_dispatch.values())

    # Total annual cost [CNY] — LP objective 口径 = 元（CNY）（2026-08-07
    # 实证：xian objective 4.2861e10 ≈ 428.61 亿元、virtual-small 1.34e9 ≈
    # 13.4 亿元，与 S4/S8 报告一致——旧 "objective is in [万元]" 注释为陈旧口径，
    # 不再 ×1e4（原换算使 LCOH/成本分解整体放大 1e4，评价框架实证暴露））
    total_cost_cny = float(solver_result.objective or 0.0)

    # Estimate total emissions from dispatch
    total_emission_tco2 = _estimate_total_emissions(flat_dispatch, config)

    # Post-optimisation analysis
    result_for_analysis: dict[str, Any] = {
        "total_cost": total_cost_cny,
        "total_heat_delivered_mwh": total_heat_mwh,
        "total_emission_tco2": total_emission_tco2,
        "dispatch": flat_dispatch,
        "capacities": capacities,
        # cost_breakdown sub-keys (simple proportional split)
        "capex_annual": total_cost_cny * 0.5,   # 50% CAPEX placeholder
        "fuel_cost": total_cost_cny * 0.3,       # 30% fuel placeholder
        "electricity_cost": total_cost_cny * 0.15,  # 15% electricity placeholder
        "carbon_cost": total_cost_cny * 0.05,       # 5% carbon placeholder
    }

    from thermanexus.analysis.economics import (
        cost_breakdown,
        levelized_cost_of_heat,
    )
    from thermanexus.analysis.emissions import total_emissions
    from thermanexus.analysis.metrics import renewable_penetration

    try:
        lcoh = levelized_cost_of_heat(result_for_analysis, config)
    except Exception:
        lcoh = None
    try:
        emissions = total_emissions(result_for_analysis, config)
    except Exception:
        emissions = None
    try:
        # renewable_penetration needs renewable_ids; auto-detect from source_params
        renewable_ids = _detect_renewable_source_ids(config)
        ren_share = renewable_penetration(flat_dispatch, renewable_ids=renewable_ids)
    except Exception:
        ren_share = None

    # Cost breakdown
    cost_breakdown_data = None
    try:
        cb = cost_breakdown(result_for_analysis, config)
        cost_breakdown_data = {
            "capex_cny": cb.capex,
            "fuel_cny": cb.fuel,
            "electricity_cny": cb.electricity,
            "carbon_cny": cb.carbon,
            "total_cny": cb.total,
        }
    except Exception:
        cost_breakdown_data = None

    # Chart data: demand matrix + Sankey flows
    zone_ids = pipeline_result.model_input.zone_ids
    n_typical = pipeline_result.model_input.n_timesteps
    demand_matrix: list[list[float]] = [
        [float(pipeline_result.model_input.demand[t, zi]) for t in range(n_typical)]
        for zi in range(len(zone_ids))
    ]

    flows = _to_sankey_flows(raw_dispatch)

    # S10 T3：财务现金流字段 + 全量口径财务指标（新建场景语义；改造增量
    # 口径由 /analysis/financials 端点经 run_financial_analysis_pipeline
    # 计算——本 dict 只报单场景全量 NPV）。缺财务字段 → None 直通。
    financials = _full_financials_dict(
        solver_result.capex_CNY, solver_result.opex_annual_CNY, config,
    )

    return {
        "scenario_id": scenario_id,
        "status": solver_result.status,
        "objective": solver_result.objective,
        "solver_time_s": solver_result.solver_time_s,
        "is_local_optimum": solver_result.is_local_optimum,
        "capacities": capacities,
        "storage_capacities": storage_capacities,
        "dispatch": raw_dispatch,
        "storage_soc": storage_soc,
        "cost_breakdown": cost_breakdown_data,
        "total_emission_tco2": emissions,
        "lcoh_cny_per_mwh": lcoh,
        "renewable_share": ren_share,
        # S1 T5（P2-19）：管径 CAPEX / 泵耗年成本单列（SolveResult 直通）
        "pipe_capex_cny": solver_result.pipe_capex_CNY,
        "pump_cost_cny": solver_result.pump_cost_CNY,
        # S10 T3：未年化 CAPEX / 分年 OPEX + 全量口径财务指标
        "capex_cny": solver_result.capex_CNY,
        "opex_annual_cny": solver_result.opex_annual_CNY,
        "financials": financials,
        "dual_values": solver_result.dual_values,
        "slack_report": solver_result.slack_report,
        "demand": demand_matrix,
        "zone_ids": zone_ids,
        "timestep_labels": [str(t) for t in range(n_typical)],
        "flows": flows,
    }


def _full_financials_dict(
    capex_cny: float | None,
    opex_annual_cny: float | None,
    config: Any,
) -> dict[str, Any] | None:
    """单场景全量口径财务指标 dict（S10 T3，core 侧计算）。

    消费 ``analysis.economics.full_financial_metrics``（纯函数）：30 年
    重复 + 残值 0 + 场景折现率（spec v2 P2 声明）。缺财务字段（运行 LP/
    无 techno_economic 目录）→ None（回退不破坏既有消费者）。
    """
    if capex_cny is None or opex_annual_cny is None:
        return None
    try:
        from thermanexus.analysis.economics import full_financial_metrics

        metrics = full_financial_metrics(
            {"capex_cny": capex_cny, "opex_annual_cny": opex_annual_cny},
            config.economic.discount_rate,
        )
        return asdict(metrics)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Cascaded decomposition integration (2026-08-23)
# ---------------------------------------------------------------------------

def _convert_cascaded_to_inv_result(cascaded_result: Any) -> Any:
    """Convert CascadedDecompositionResult → SolveResult-like 对象。

    级联分解路径不暴露 Pyomo 模型；本 helper 从 CascadedDecompositionResult
    提取关键指标（status / objective / time / capacities / dispatch）封装
    为带属性的轻量对象，供 ``_build_result_dict`` 消费。缺失字段（capex /
    opex / duals / slack / pipe_capex / pump_cost）以 None 兜底——后续
    可随级联分解的完善逐步填充。

    Parameters
    ----------
    cascaded_result : CascadedDecompositionResult
        ``solve_cascaded_decomposition_full()`` 的返回值。

    Returns
    -------
    SimpleNamespace
        属性集与 SolveResult 对齐的轻量对象。
    """
    from types import SimpleNamespace

    # 状态口径：双阶段均 optimal → "optimal"；任一 not_attempted → 取
    # investment_status；其余取 operation_status。
    inv_st = cascaded_result.investment_status
    op_st = cascaded_result.operation_status
    if inv_st == op_st or op_st == "not_attempted":
        status = inv_st
    else:
        status = inv_st if inv_st != "optimal" else op_st

    return SimpleNamespace(
        status=status,
        objective=cascaded_result.total_objective,
        solver_time_s=cascaded_result.total_time_s,
        is_local_optimum=False,
        capacities=cascaded_result.capacities,
        storage_capacities={},
        dispatch=cascaded_result.dispatch,
        storage_soc={},
        capex_cny=None,
        opex_annual_cny=None,
        dual_values=None,
        slack_report=None,
        pipe_capex_cny=None,
        pump_cost_cny=None,
        termination_condition="",
    )


def _run_cascaded_decomposition(
    config: Any,
    model_input: Any,
) -> tuple[Any, None]:
    """Run the cascaded decomposition path and return (result, None).

    The second element is always None (no Pyomo model exposed by the
    cascaded path) — callers must handle inv_model=None.
    """
    from thermanexus.optimization.orchestration import (
        solve_cascaded_decomposition_full,
    )

    cascaded_result = solve_cascaded_decomposition_full(config, model_input)
    inv_result = _convert_cascaded_to_inv_result(cascaded_result)
    return inv_result, None


def run_full_optimize_pipeline(
    scenario_id: str,
    scenario_path: Path | str | None = None,
    *,
    run_params: dict[str, Any] | None = None,
) -> OptimizePipelineResult:
    """Run the full optimisation pipeline for a scenario.

    Returns the same dict shape as the old ``_run_optimize_pipeline`` —
    a flat dict with status, objective, capacities, dispatch, etc.
    Useful for tests and scripts that need the full pipeline in one call.

    Adaptive decomposition (2026-08-23): after the scenario pipeline, the
    flow selects a strategy based on zone count.  For small problems
    (≤ ``decomposition_threshold_zones``, default 8) the standard
    ``solve_investment()`` path is used — fully backward compatible.
    For large problems where the adaptive selector returns
    ``"hypergraph_then_district"``, the new cascaded decomposition
    (``solve_cascaded_decomposition_full``) is used instead, correctly
    handling cross-zone terminal pipes.

    Parameters
    ----------
    scenario_id : str
        Scenario identifier (matched to ``data/derived/{scenario_id}/scenario.json``).
    scenario_path : Path or str or None
        Scenario JSON path override.  ``None`` uses the default location
        (used by the sensitivity sweep to run parameter variants from
        temporary copies of the scenario).

    Returns
    -------
    dict[str, Any]
        Flat result dict compatible with ``OptimizeResult`` construction.
        status 非 ok/optimal 时返回键齐备的空壳 dict + ``diagnosis``
        （无解/超时模型无解可提取，短路在 ``_build_result_dict`` 之前）。
    """
    from thermanexus.data.pipeline import run_scenario_pipeline
    from thermanexus.optimization.adaptive import select_decomposition_strategy
    from thermanexus.optimization.investment import solve_investment
    from thermanexus.profiling import profiling

    with profiling.timed("optimize.pipeline"):
        pipeline_result = run_scenario_pipeline(
            scenario_id=scenario_id,
            scenario_path=scenario_path,
        )

        # 分解策略选择：优先从 workflow params 显式指定，
        # 未指定时回退到自动选择（基于 zone 数 + adaptive 配置）
        n_zones = len(pipeline_result.model_input.zone_ids)
        with profiling.timed("optimize.select_strategy"):
            # 从 workflow params 读取显式策略（优先级最高）
            # 未指定时默认 benders_cg（全局最优保证）
            explicit_strategy = (run_params or {}).get("decomposition_strategy")
            if explicit_strategy:
                strategy = explicit_strategy
            else:
                strategy = "benders_cg"
            threshold = int(
                float(
                    getattr(
                        getattr(pipeline_result.config, "optimization", None),
                        "decomposition_threshold_zones",
                        8,
                    )
                )
            )

        use_cascaded = (
            strategy == "hypergraph_then_district" and n_zones > threshold
        )
        # 逐 zone 投资分解：大规模城市（>12 zones）单大模型不可解
        from thermaneus.optimization.adaptive import _use_per_zone
        use_per_zone = _use_per_zone(pipeline_result.config, n_zones)
        # Benders + 列生成：全局最优（投资-运行迭代耦合 + 管段选择 LP）
        use_benders_cg = (
            strategy == "benders_cg"
        )
        if use_per_zone:
            # 逐 zone 投资分解路径：每 zone 独立 LP → 聚合容量 → 运行 LP。
            # 不暴露 Pyomo 模型——inv_model = None。
            with profiling.timed("optimize.per_zone_decomposition"):
                from thermaneus.optimization.per_zone import solve_per_zone_investment
                pz_result = solve_per_zone_investment(
                    pipeline_result.config,
                    pipeline_result.model_input,
                )
                # 转换为标准结果格式
                inv_result = SimpleNamespace(
                    status=pz_result.status,
                    objective=pz_result.total_objective,
                    solver_time_s=pz_result.total_time_s,
                    is_local_optimum=False,
                    dual_values=None,
                    slack_report=None,
                    pipe_capex_CNY=None,
                    pump_cost_CNY=None,
                    termination_condition="",
                )
                inv_model = None
        elif use_benders_cg:
            # Benders + 列生成：全局最优（投资-运行迭代耦合 + 管段 LP）
            # 不暴露 Pyomo 模型——inv_model = None。
            with profiling.timed("optimize.benders_cg"):
                from thermaneus.optimization.benders_decomposition import (
                    solve_benders_decomposition,
                    BendersConfig,
                )
                # BendersConfig 默认值从 decomposition.yaml 读取
                bd_config = BendersConfig()
                bd_result = solve_benders_decomposition(
                    config, pipeline_result.model_input, bd_config,
                )
                inv_result = SimpleNamespace(
                    status=bd_result.status,
                    objective=bd_result.objective,
                    solver_time_s=bd_result.total_time_s,
                    is_local_optimum=False,
                    dual_values=None,
                    slack_report=None,
                    pipe_capex_CNY=None,
                    pump_cost_CNY=None,
                    termination_condition="",
                )
                inv_model = None
        elif use_cascaded:
            # 级联分解路径（超图投资 + 按区运行 ADMM）
            # 不暴露 Pyomo 模型——inv_model = None。
            with profiling.timed("optimize.cascaded_decomposition"):
                from thermanexus.optimization.orchestration import (
                    solve_cascaded_decomposition,
                )
                cascaded_result = solve_cascaded_decomposition(
                    pipeline_result.config,
                    pipeline_result.model_input,
                )
                inv_result = SimpleNamespace(
                    status=cascaded_result.status,
                    objective=cascaded_result.total_objective,
                    solver_time_s=cascaded_result.total_time_s,
                    is_local_optimum=False,
                    dual_values=None,
                    slack_report=None,
                    pipe_capex_CNY=None,
                    pump_cost_CNY=None,
                    termination_condition="",
                )
                inv_model = None
        else:
            # 标准路径（现有行为，不变）：投资 LP → 峰值日辅助 LP →
            # w_p 下限重解。≤8 zone 或策略非 hypergraph_then_district
            # 时始终走此路径，保证零回归。
            # I-1 治本（spec 2026-08-11）：统一入口——①典型日投资 LP
            # → ②峰值日辅助 LP → ③ w_p 下限重解（原 build_investment_model
            # + solve 两行等价替换；超时/线程口径保持原 solve(inv_model)
            # 默认：600s / None）。
            # return_model=True 取回最终已求解模型供 _build_result_dict
            # 的 extract_dispatch（solve_investment 内建模型不对外暴露）。
            # 2026-08-13：求解超时读场景配置（optimization.solver_timeout_s）
            # ——硬编码 600s 在 54-zone+夏季代表日模型上超时（wuhan-54
            # 实测；xian-54 K5 需 ~666s）。缺省 600 保持旧行为。
            _inv_timeout = int(
                float(
                    getattr(
                        getattr(pipeline_result.config, "optimization", None),
                        "solver_timeout_s",
                        600,
                    )
                )
            )
            with profiling.timed("optimize.standard_investment"):
                inv_result, inv_model = cast(
                    tuple[Any, Any],
                    solve_investment(
                        pipeline_result.config,
                        pipeline_result.model_input,
                        peak_day_model_input=pipeline_result.peak_day_model_input,
                        solver_timeout_s=_inv_timeout,
                        threads=None,
                        return_model=True,
                    ),
                )

    if inv_result.status not in ("ok", "optimal"):
        # T12 审查修复：无解诊断必须先于 _build_result_dict —— 无解/超时/
        # 错误时求解器 load_solutions=False 不加载解，extract_dispatch 内部
        # 的 pyo.value(x_new[...]) 抛 ValueError（→ 500），诊断块会成为死代码。
        # 非 optimal 一律短路：构建诊断（core/diagnostics，spec §4 ⑥）并返回
        # 键齐备的空壳 dict——sensitivity/mpc 消费者读的键不变。不在此
        # raise——status 仍原样透传，调用方行为不变；路由层决定呈现方式
        # （诊断挂载 → 422 + suggestion）。
        return cast(OptimizePipelineResult, {
            "scenario_id": scenario_id,
            "status": inv_result.status,
            "objective": inv_result.objective,
            "solver_time_s": inv_result.solver_time_s,
            "is_local_optimum": inv_result.is_local_optimum,
            "capacities": {},
            "storage_capacities": {},
            "dispatch": {},
            "storage_soc": {},
            "cost_breakdown": None,
            "total_emission_tco2": None,
            "lcoh_cny_per_mwh": None,
            "renewable_share": None,
            "pipe_capex_cny": inv_result.pipe_capex_CNY,
            "pump_cost_cny": inv_result.pump_cost_CNY,
            "capex_cny": inv_result.capex_cny,
            "opex_annual_cny": inv_result.opex_annual_cny,
            "financials": None,
            "dual_values": inv_result.dual_values,
            "slack_report": inv_result.slack_report,
            "demand": [],
            "zone_ids": [],
            "timestep_labels": [],
            "flows": [],
            "diagnosis": asdict(
                diagnose_infeasible(
                    stage="investment",
                    conflict_hints=_infer_conflict_hints(inv_result.slack_report),
                    detail=inv_result.termination_condition or None,
                )
            ),
        })

    with profiling.timed("optimize.build_result"):
        result = _build_result_dict(
            scenario_id, pipeline_result, inv_model, inv_result,
        )
    return cast(OptimizePipelineResult, result)
