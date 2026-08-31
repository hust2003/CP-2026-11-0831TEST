"""POST /scenario/forge — forge 草稿生成端点。

从 composer 产出（``data/composed/city/{city}/``）生成可编辑场景草稿，
返回给调用方；**不落盘、不注册**——正式 scenario.json 由用户经
``POST /scenario`` 保存动作产出（见 spec 2026-08-04）。

composer 与 forge 均 lazy import：geopandas / osmnx 等重依赖只在
端点被调用时加载，不拖慢 API 启动。

handler 是同步 ``def``——FastAPI 自动放入线程池，阻塞的
geopandas/npz 读取不卡事件循环（同 compose.py 的约定）。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from contracts import ScenarioModel
from orchestration.api.schemas import ForgeRequest, ForgeResponse

router = APIRouter(prefix="/scenario/forge", tags=["forge"])


@router.post("", response_model=ForgeResponse)
def forge_scenario(req: ForgeRequest) -> ForgeResponse:
    """Generate an editable scenario draft for a composed city.

    Sync handler — FastAPI runs it in a worker thread so the blocking
    geopandas/npz reads never stall the event loop.

    Returns a ``ScenarioModel`` draft (snake_case, identical shape to the
    on-disk scenario.json) plus the suggested ``meta.id``.  The caller may
    edit and persist it via ``POST /scenario``.

    Raises
    ------
    HTTPException
        404 if the city has not been composed; 422 if ``builder`` invalid
        (handled by FastAPI's Literal validation); 500 on forge failure.
    """
    # is_city_composed 很轻；forge 的较重导入放在 404 检查之后——未知城市
    # 不付出 geopandas/osmnx 导入成本。
    from composer.pipeline import is_city_composed

    if not is_city_composed(req.city):
        raise HTTPException(
            status_code=404,
            detail=(
                f"City '{req.city}' has no composer output. "
                "Call POST /scenario/compose first."
            ),
        )

    from thermanexus.forge.scenario_builder import (
        MultiZoneBuilder,
        SingleZoneBuilder,
        build_scenario_from_composer,
    )

    builder = SingleZoneBuilder if req.builder == "single" else MultiZoneBuilder
    scenario: ScenarioModel = build_scenario_from_composer(
        req.city, builder=builder
    )
    return ForgeResponse(scenario_id=scenario.meta.id, scenario=scenario)
