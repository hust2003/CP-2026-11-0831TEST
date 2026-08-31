"""POST /analysis/financials — 深度财务分析（S10 T3，薄壳）。

流程函数已下沉 :mod:`orchestration.core.planning`
（``run_financial_analysis_pipeline``）；本模块仅保留 HTTP 边界：
错误映射 + ``FinancialAnalysisResponse`` schema 映射。

口径（spec v2 §3.1）：改造场景（xian）增量现金流 = 改造方案 − do-nothing
（xian-legacy-001 基线，自动解析 ``{city}-legacy-001`` 兄弟场景）；新建
场景（武汉/成都）全量 NPV。多年期外推 30 年重复 + 残值 0 + 场景折现率。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from orchestration.api.schemas import (
    FinancialAnalysisRequest,
    FinancialAnalysisResponse,
)
from orchestration.core.planning import run_financial_analysis_pipeline

router = APIRouter(tags=["analysis"])


@router.post("/analysis/financials", response_model=FinancialAnalysisResponse)
async def financials(req: FinancialAnalysisRequest) -> FinancialAnalysisResponse:
    """Deep financial analysis — retrofit incremental vs do-nothing baseline.

    Runs the investment LP for the scenario (and the baseline when one
    exists — explicit ``baseline_scenario_id`` or auto-resolved
    ``{city}-legacy-001`` sibling), then computes payback / IRR / NPV with
    the 30-year repetition + zero salvage + scenario discount rate
    assumptions (spec v2 P2).

    每次调用跑 1–2 个投资 LP（xian ~250s/个 IPM）——深度分析端点，非高频。
    """
    try:
        result = run_financial_analysis_pipeline(
            req.scenario_id,
            baseline_scenario_id=req.baseline_scenario_id,
            discount_rate=req.discount_rate,
            horizon_years=req.horizon_years,
        )
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Financial analysis failed: {str(e)}",
        ) from e

    if result.get("diagnosis"):
        raise HTTPException(status_code=422, detail=result["diagnosis"]["suggestion"])

    return FinancialAnalysisResponse(
        scenario_id=result["scenario_id"],
        baseline_scenario_id=result.get("baseline_scenario_id"),
        caliber=result.get("caliber", "error"),
        discount_rate=result.get("discount_rate"),
        horizon_years=result.get("horizon_years", 30),
        finance=result.get("finance"),
        baseline_finance=result.get("baseline_finance"),
        financials=result.get("financials"),
        diagnosis=result.get("diagnosis"),
        note=result.get("note"),
    )
