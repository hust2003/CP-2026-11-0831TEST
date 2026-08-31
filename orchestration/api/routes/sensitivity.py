"""POST /sensitivity — 参数敏感性扫描（薄壳，T13）。

对指定场景的某个经济/技术参数做一维扫描：每个参数值重跑一次
完整投资+运行管线（``core.planning.run_full_optimize_pipeline``），
返回逐点年化成本 [CNY] 与全季排放 [tCO₂]。

参数注入方式：读取场景 JSON → 按点号路径（如
``economic.discount_rate``）改写参数 → 写入临时场景文件 →
以显式 ``scenario_path`` 重跑管线，磁盘上的原始场景不被修改。
流程函数已下沉 :mod:`orchestration.core.planning`；本模块仅保留
HTTP 边界（参数路径预校验 + 错误映射 + schema 映射）。
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException

from contracts import ScenarioModel
from orchestration.api.routes._paths import scenario_path
from orchestration.api.schemas import (
    SensitivityPoint,
    SensitivityRequest,
    SensitivityResponse,
)
from orchestration.core.planning import run_sensitivity_sweep

router = APIRouter(tags=["sensitivity"])


def _param_path_valid(scenario: ScenarioModel, dotted_path: str) -> bool:
    """Check the dotted path resolves against the validated scenario model.

    T13 审查修复：判断逻辑自 core/planning 路由本地化——core 私有 helper
    不跨 core/api 边界。run_sensitivity_sweep 内部 ``_set_dotted`` 仅对
    **中间段**缺失抛 KeyError；叶子拼写错误（如 discount_rat）会被静默
    新建键、跑出无操作扫描，故此处 400 预校验必须保留（core 不覆盖）。
    """
    node: Any = scenario
    for part in dotted_path.split("."):
        if not hasattr(node, part):
            return False
        node = getattr(node, part)
    return True


@router.post("/sensitivity", response_model=SensitivityResponse)
async def sensitivity(req: SensitivityRequest) -> SensitivityResponse:
    """Run a one-dimensional parameter sensitivity sweep.

    Each value in ``values`` re-runs the full optimisation pipeline with
    ``param`` rewritten (dot path into the scenario JSON, e.g.
    ``economic.discount_rate``); returns per-point annualised cost [CNY]
    and total emission [tCO₂].
    """
    # Validate the dotted path against the scenario schema up front, so a
    # typo surfaces as a 400 instead of a silent no-op sweep.
    path = scenario_path(req.scenario_id)
    if not path.exists():
        raise HTTPException(
            status_code=404, detail=f"Scenario '{req.scenario_id}' not found"
        )
    try:
        scenario = ScenarioModel.model_validate(
            json.loads(path.read_text(encoding="utf-8"))
        )
    except Exception as e:
        raise HTTPException(
            status_code=500, detail=f"Failed to load scenario: {e}"
        ) from e
    if not _param_path_valid(scenario, req.param):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unknown parameter path '{req.param}' for scenario "
                f"'{req.scenario_id}'"
            ),
        )

    # 求解闭包由 core/planning.run_sensitivity_sweep 的 solve_fn=None 默认
    # 分支构造（_build_solve_fn 不跨 core/api 边界；路由测试注入 fake 时
    # 直指 core 模块 patch，见 test_sensitivity_api.py）。
    try:
        result = run_sensitivity_sweep(req.scenario_id, req.param, req.values)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except (KeyError, ValueError) as e:
        raise HTTPException(
            status_code=400, detail=f"Invalid parameter: {e}"
        ) from e
    except Exception as e:
        raise HTTPException(
            status_code=500, detail=f"Sensitivity sweep failed: {str(e)}"
        ) from e

    points = [
        SensitivityPoint(
            value=float(r.get("_param_value", 0.0)),
            cost_cny=float(r.get("cost_cny", 0.0)),
            emission_tco2=float(r.get("emission_tco2", 0.0)),
            status=str(r.get("status", "error")),
            # S10 T3：逐点全量口径财务指标（NPV/IRR/回收期——敏感性表）
            financials=r.get("financials"),
        )
        for r in result["results"]
    ]
    return SensitivityResponse(
        param=result["param"], values=result["values"], results=points
    )
