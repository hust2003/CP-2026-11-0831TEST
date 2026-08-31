"""POST /api/diagnostics —— 能效诊断。

对已求解的 LP 进行后处理诊断：约束违反、热源利用率、异常检测。
纯分析层调用——从已求解的 model 提取 ``x_out`` 变量值，调用
``diagnose_dispatch()`` 生成 ``DiagnosticReport``。

对应赛题"温度对口、能效诊断"——自动识别低利用热源、约束违反。
"""

from __future__ import annotations

from typing import Any, cast

import pyomo.environ as pyo
from fastapi import APIRouter, HTTPException

from orchestration.api.routes._paths import scenario_path
from orchestration.api.schemas import (
    AnomalySchema,
    ConstraintViolationSchema,
    DiagnosticsRequest,
    DiagnosticsResponse,
)

router = APIRouter(tags=["diagnostics"])


def _extract_source_output(model: pyo.ConcreteModel) -> dict[str, float]:
    """从已求解的 model 提取各热源总供热量 {source_id: total_MWh}。

    遍历 ``x_out[t, i, z]`` 变量，按 source 累加全部 timestep 和 zone。
    """
    source_output: dict[str, float] = {}
    if not hasattr(model, "x_out"):
        return source_output

    for i in model.I:
        i_str = str(i)
        total = 0.0
        for z in model.Z:
            for t in model.T:
                val = pyo.value(model.x_out[t, i, z])
                if val is not None:
                    total += float(val)
        if total > 1e-6:
            source_output[i_str] = total
    return source_output


def _run_diagnostics_pipeline(scenario_id: str) -> dict[str, Any]:
    """Diagnostics pipeline.  Mockable by tests."""
    path = scenario_path(scenario_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Scenario '{scenario_id}' not found")

    # Task 4 评审修复：统一入口 solve_investment（峰值流量下限全端点同口径）。
    # 超时/线程保持原 solve(model) 默认（600s / None）；return_model=True
    # 取回已求解模型供 _extract_source_output 提取。
    from thermanexus.data.pipeline import run_scenario_pipeline
    from thermanexus.optimization.investment import solve_investment

    pipeline_result = run_scenario_pipeline(
        scenario_id=scenario_id, scenario_path=path,
    )
    config = pipeline_result.config
    solve_result, model = cast(
        tuple[Any, Any],
        solve_investment(
            config,
            pipeline_result.model_input,
            peak_day_model_input=pipeline_result.peak_day_model_input,
            solver_timeout_s=600,
            threads=None,
            return_model=True,
        ),
    )

    # Extract source output from solved model
    source_output = _extract_source_output(model)

    # 从 model 获取实际时间步数，用于利用率计算
    lp_hours = len(list(model.T))

    from thermanexus.analysis.diagnostics import diagnose_dispatch

    report = diagnose_dispatch(solve_result, config, source_output, lp_hours=lp_hours)

    violations = []
    for v in report.constraint_violations:
        violations.append({
            "constraint_name": v.constraint_name,
            "timestep": v.timestep,
            "zone": v.zone,
            "severity": v.severity,
        })

    anomalies = []
    for a in report.anomalies:
        anomalies.append({
            "device_type": a.device_type,
            "device_id": a.device_id,
            "anomaly_type": a.anomaly_type,
            "description": a.description,
            "severity": a.severity,
        })

    return {
        "scenario_id": scenario_id,
        "constraint_violations": violations,
        "source_utilization": report.source_utilization,
        "network_efficiency": report.network_efficiency,
        "anomalies": anomalies,
    }


@router.post("/diagnostics", response_model=DiagnosticsResponse)
async def run_diagnostics(request: DiagnosticsRequest) -> DiagnosticsResponse:
    """Run energy-efficiency diagnostics.

    1. Load scenario -> config.
    2. Build ModelInput.
    3. Build + solve investment LP.
    4. Extract ``x_out`` variable values (source output).
    5. Call ``diagnose_dispatch()`` to generate diagnostic report.
    """
    try:
        result = _run_diagnostics_pipeline(request.scenario_id)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Diagnostics failed: {str(e)}",
        ) from e

    return DiagnosticsResponse(
        scenarioId=result["scenario_id"],
        constraintViolations=[
            ConstraintViolationSchema(**v)
            for v in result["constraint_violations"]
        ],
        sourceUtilization=result["source_utilization"],
        networkEfficiency=result["network_efficiency"],
        anomalies=[AnomalySchema(**a) for a in result["anomalies"]],
    )
