"""POST /operation — 全采暖季运行调度验证 LP。

在投资 LP 求得的容量固定下，对完整供暖季（~3625h）逐时求解运行 LP，
返回逐时供需平衡、分源供电量、分区的需求量与能流。

对应赛题"动态仿真能力（15 分）"——证明模型可在完整供暖季时间尺度下
实现逐时供需平衡计算。

T16：流程函数已下沉 :mod:`orchestration.core.planning`
（``run_operation_pipeline``，同 T13 模式）；本模块仅保留 HTTP 边界
（LP 同步段 to_thread + 错误映射 + schema 映射）。
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException

from orchestration.api.schemas import (
    OperationRequest,
    OperationResult,
    SankeyFlow,
)
from orchestration.core.planning import run_operation_pipeline

router = APIRouter(tags=["operation"])


@router.post("/operation", response_model=OperationResult)
async def operation(req: OperationRequest) -> OperationResult:
    """Run full-season dispatch validation LP for a scenario.

    Fixes capacities from the investment LP, then solves the operation LP
    over the entire heating season to verify hourly supply/demand balance.
    """
    try:
        # LP 段（投资 + 全季运行，30-120s）→ 线程池，不阻塞事件循环
        result = await asyncio.to_thread(run_operation_pipeline, req.scenario_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Operation validation failed: {str(e)}",
        ) from e

    return OperationResult(
        scenario_id=result["scenario_id"],
        status=result["status"],
        objective=result.get("objective"),
        solver_time_s=result.get("solver_time_s", 0.0),
        season_hours=result.get("season_hours", 0),
        total_supply_mwh=result.get("total_supply_mwh", 0.0),
        total_demand_mwh=result.get("total_demand_mwh", 0.0),
        max_hourly_balance_mwh=result.get("max_hourly_balance_mwh", 0.0),
        supply_by_source=result.get("supply_by_source", {}),
        demand_by_zone=result.get("demand_by_zone", {}),
        hourly_balance=result.get("hourly_balance", []),
        demand=result.get("demand", []),
        zone_ids=result.get("zone_ids", []),
        timestep_labels=result.get("timestep_labels", []),
        flows=[SankeyFlow(**f) for f in result.get("flows", [])],
        comfort_violation_hours=result.get("comfort_violation_hours", 0),
        slack_report=result.get("slack_report"),
        # S11：供热季系统能流汇总（EnergyFlowSummarySchema 嵌套校验）
        energy_flow=result.get("energy_flow"),
        # S11：成本构成叠加（管径 CAPEX / 泵耗年成本）
        pipe_capex_cny=result.get("pipe_capex_cny"),
        pump_cost_cny=result.get("pump_cost_cny"),
    )
