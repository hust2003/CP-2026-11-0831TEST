"""POST /optimize — 触发场景投资 LP（薄壳，T13）。

流程函数已下沉 :mod:`orchestration.core.planning`
（``run_full_optimize_pipeline``）；本模块仅保留 HTTP 边界：
错误映射 + ``OptimizeResult`` schema 映射。返回结构化
``OptimizeResult``，包含容量、调度、成本和诊断信息。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from orchestration.api.routes._paths import scenario_path
from orchestration.api.schemas import (
    CostBreakdown,
    FinancialMetricsSchema,
    OptimizeRequest,
    OptimizeResult,
    SankeyFlow,
)
from orchestration.core.planning import run_full_optimize_pipeline

router = APIRouter(tags=["optimize"])


@router.post("/optimize", response_model=OptimizeResult)
async def optimize(req: OptimizeRequest) -> OptimizeResult:
    """Run investment LP for a scenario.

    Returns capacities, dispatch, costs, emissions, and diagnostics.
    """
    try:
        # 完整管线（core/planning.run_full_optimize_pipeline）：scenario JSON
        # → Config → ModelInput（典型日切片）→ 投资 LP 求解 → 结果字典。
        # 投资 LP 无解时 pipeline 内部挂诊断（T12），下方转 422。
        result = run_full_optimize_pipeline(
            req.scenario_id,
            scenario_path=scenario_path(req.scenario_id),
        )

    # T13 审查修复：try 内仅调用 core/planning.run_full_optimize_pipeline
    # （core 零 fastapi 依赖，scenario_path 来自 thermanexus.data.paths），
    # 不可能抛 HTTPException——原 ``except HTTPException: raise`` 为死代码，
    # 已删除。FileNotFoundError→404 / 其余→500 映射保持不变。
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Optimisation failed: {str(e)}",
        ) from e

    # 投资 LP 无解（status=infeasible）→ 422 + 诊断建议（T12）。响应 shape
    # 与既有错误分支一致（{"detail": ...}），前端 error 面板直接展示建议。
    diag = result.get("diagnosis")
    if diag:
        raise HTTPException(status_code=422, detail=diag["suggestion"])

    # Build CostBreakdown from dict if present
    cb = result.get("cost_breakdown")
    cost_breakdown = None
    if cb and isinstance(cb, dict):
        cost_breakdown = CostBreakdown(
            capex_cny=cb.get("capex_cny", 0.0),
            fuel_cny=cb.get("fuel_cny", 0.0),
            electricity_cny=cb.get("electricity_cny", 0.0),
            carbon_cny=cb.get("carbon_cny", 0.0),
            total_cny=cb.get("total_cny", 0.0),
        )

    # S10 T3: financials dict → schema（Pydantic 会做 dict→model 校验，
    # 此处显式构造以满足 mypy --strict）
    fin = result.get("financials")
    financials = None
    if fin and isinstance(fin, dict):
        financials = FinancialMetricsSchema(**fin)

    return OptimizeResult(
        scenario_id=result["scenario_id"],
        status=result["status"],
        objective=result.get("objective"),
        solver_time_s=result.get("solver_time_s", 0.0),
        capacities=result.get("capacities", {}),
        storage_capacities=result.get("storage_capacities", {}),
        dispatch=result.get("dispatch", {}),
        storage_soc=result.get("storage_soc", {}),
        cost_breakdown=cost_breakdown,
        total_emission_tco2=result.get("total_emission_tco2"),
        lcoh_cny_per_mwh=result.get("lcoh_cny_per_mwh"),
        renewable_share=result.get("renewable_share"),
        pipe_capex_cny=result.get("pipe_capex_cny"),
        pump_cost_cny=result.get("pump_cost_cny"),
        # S10 T3：未年化 CAPEX / 分年 OPEX + 全量口径财务指标
        capex_cny=result.get("capex_cny"),
        opex_annual_cny=result.get("opex_annual_cny"),
        financials=financials,
        dual_values=result.get("dual_values"),
        slack_report=result.get("slack_report"),
        demand=result.get("demand", []),
        zone_ids=result.get("zone_ids", []),
        timestep_labels=result.get("timestep_labels", []),
        flows=[SankeyFlow(**f) for f in result.get("flows", [])],
    )
