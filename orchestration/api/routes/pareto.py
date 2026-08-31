"""POST /pareto — ε-约束 Pareto 前沿计算（薄壳，T13）。

每个点回答："在 ε_k 排放约束下，最经济的方案是什么？"
流程函数已下沉 :mod:`orchestration.core.planning`
（``run_pareto_pipeline``）；本模块仅保留 HTTP 边界：
错误映射 + ``ParetoResponse`` schema 映射。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from orchestration.api.schemas import (
    ParetoPoint,
    ParetoRequest,
    ParetoResponse,
)
from orchestration.core.planning import run_pareto_pipeline

router = APIRouter(tags=["pareto"])


@router.post("/pareto", response_model=ParetoResponse)
async def pareto(req: ParetoRequest) -> ParetoResponse:
    """Compute the Pareto front for a scenario via ε-constraint method.

    Each point minimizes cost subject to an emission cap.  Points are
    filtered to remove dominated (non-Pareto-optimal) solutions.
    """
    try:
        result = run_pareto_pipeline(req.scenario_id, req.n_points)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Pareto computation failed: {str(e)}",
        ) from e

    return ParetoResponse(
        scenario_id=result["scenario_id"],
        points=[ParetoPoint(**p) for p in result["points"]],
        n_filtered=result["n_filtered"],
    )
