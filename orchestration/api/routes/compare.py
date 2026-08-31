"""POST /compare —— 三路线对比。

同一城市运行三种技术路线 LP（大热网 / 区域供热 / 分布式电气化），
每条路线激活不同的约束集，分别以 cost 和 emission 目标求解，
汇总成本-排放坐标并筛选 Pareto 前沿。

对应赛题"三种路线叠加并存"的技术叙事——用数据说明不同技术路线的
成本-排放权衡。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from orchestration.api.routes._paths import scenario_path
from orchestration.api.schemas import (
    CompareRequest,
    CompareResponse,
    RouteResultSchema,
)

router = APIRouter(tags=["compare"])


def _run_compare_pipeline(
    scenario_id: str,
    routes: list[str] | None,
    solver_timeout_s: int,
) -> dict[str, Any]:
    """Three-route comparison pipeline.  Mockable by tests."""
    path = scenario_path(scenario_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Scenario '{scenario_id}' not found")

    from thermanexus.data.pipeline import run_scenario_pipeline

    pipeline_result = run_scenario_pipeline(
        scenario_id=scenario_id, scenario_path=path,
    )
    config = pipeline_result.config

    from thermanexus.optimization.route_compare import compare_routes

    report = compare_routes(
        config,
        pipeline_result.model_input,
        routes=routes,
        solver_timeout_s=solver_timeout_s,
    )

    route_results = []
    for r in report.routes:
        route_results.append({
            "route_type": r.route_type,
            "status": r.status,
            "total_cost_cny": r.total_cost_CNY,
            "total_emission_tco2": r.total_emission_tCO2,
            "solve_time_s": r.solve_time_s,
            "reuse_score": r.reuse_score,
            "reuse_breakdown": r.reuse_breakdown,
        })

    pareto_results = []
    for r in report.pareto_front:
        pareto_results.append({
            "route_type": r.route_type,
            "status": r.status,
            "total_cost_cny": r.total_cost_CNY,
            "total_emission_tco2": r.total_emission_tCO2,
            "solve_time_s": r.solve_time_s,
            "reuse_score": r.reuse_score,
            "reuse_breakdown": r.reuse_breakdown,
        })

    return {
        "scenario_id": scenario_id,
        "routes": route_results,
        "pareto_front": pareto_results,
    }


@router.post("/compare", response_model=CompareResponse)
async def run_compare(request: CompareRequest) -> CompareResponse:
    """Run three-route comparison analysis.

    1. Load scenario -> config.
    2. Build ModelInput.
    3. Call ``compare_routes()`` to solve all routes serially.
    4. Return ``RouteComparisonReport`` with Pareto front.
    """
    try:
        result = _run_compare_pipeline(
            request.scenario_id,
            request.routes,
            request.solver_timeout_s,
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Compare computation failed: {str(e)}",
        ) from e

    return CompareResponse(
        scenarioId=result["scenario_id"],
        routes=[RouteResultSchema(**r) for r in result["routes"]],
        paretoFront=[RouteResultSchema(**r) for r in result["pareto_front"]],
    )
