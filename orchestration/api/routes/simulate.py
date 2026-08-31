"""orchestration.api.routes.simulate — thermasim 端点并入（in-process 引擎）。

/health 由 main.py 提供（原 thermasim /health 并入，不重复注册）。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from contracts import ControlCommand, Observation
from contracts.boundary import GeneratedScenario
from orchestration.api.schemas import GenerationParams, SimulateInitRequest
from orchestration.backends.thermasim import SimulateEngineState, build_engine
from thermasim.generation.pipeline import run_generation_pipeline

router = APIRouter()


@router.post("/scenario/generate", response_model=GeneratedScenario)
def generate_scenario_endpoint(params: GenerationParams) -> GeneratedScenario:
    """Generate a synthetic heating scenario from city-level parameters。

    同步 def——run_generation_pipeline 由 FastAPI 线程池承载（原 thermasim
    服务行为等价）。
    """
    result = run_generation_pipeline(params.to_pipeline_dict())
    return GeneratedScenario(**result)


@router.post("/simulate/init", response_model=Observation)
def simulate_init(body: SimulateInitRequest) -> Observation:
    """初始化引擎 + 72h 预热（in-process 单槽，语义同旧 thermasim 服务）。"""
    try:
        engine = build_engine(
            city=body.city,
            scenario_id=body.scenario_id,
            weather_profile=body.weather,
            dt_min=body.dt_min,
            random_seed=body.random_seed,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    SimulateEngineState.engine = engine
    return engine.warm_up(hours=72.0)


@router.post("/simulate/step", response_model=Observation)
def simulate_step(command: ControlCommand) -> Observation:
    """推进仿真一步（单槽引擎，未 init → 400，同旧语义）。"""
    engine = SimulateEngineState.engine
    if engine is None:
        raise HTTPException(
            status_code=400,
            detail="Not initialized. Call /simulate/init first.",
        )
    return engine.step(command)
