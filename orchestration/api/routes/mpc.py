"""POST /mpc/run — MPC 闭环仿真。

运行 ``n_steps`` 小时的滚动时域 MPC 仿真。
支持 LP 模式（始终正确，<0.5 s/步）和 NN 模式
（ONNX 加速，<15 ms/步，需预加载 ONNX 模型）。
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import numpy as np
from fastapi import APIRouter, HTTPException, Request

from orchestration.api.routes._paths import scenario_path
from orchestration.api.schemas import MPCLog, MPCMetrics, MPCRequest, MPCTimestep
from orchestration.core.planning import _mpc_windows, run_mpc_closed_loop_pipeline
from thermanexus.control.mpc import MPCController, MPCState, MPCStepResult
from thermanexus.data.weather import WeatherData

logger = logging.getLogger(__name__)

router = APIRouter(tags=["mpc"])


def _heating_season_hours(
    temporal: Any, *, reference_year: int | None = None
) -> int:
    """由场景 ``heating_season``（MM-DD 起止）换算采暖季小时数。

    Parameters
    ----------
    reference_year : int | None
        采暖季起算年；缺省用当前年（避免年份硬编码陈旧）。跨年采暖季
        （end < start）结束日落在 ``reference_year + 1``——测试传固定年份
        （如 2024）锁定闰年语义，保证确定性。
    """
    from datetime import datetime

    year = datetime.now().year if reference_year is None else reference_year
    start = datetime.strptime(f"{year}-{temporal.heating_season.start}", "%Y-%m-%d")
    end = datetime.strptime(f"{year}-{temporal.heating_season.end}", "%Y-%m-%d")
    if end < start:
        end = end.replace(year=year + 1)
    return int((end - start).days * 24)


def _comfort_setpoint(comfort: Any) -> float:
    """初始室温设定值 = config.comfort 区间中点。"""
    return 0.5 * (float(comfort.T_min) + float(comfort.T_max))


def _format_timestep(
    step_index: int,
    zone_ids: list[str],
    storage_ids: list[str],
    result: MPCStepResult,
) -> MPCTimestep:
    """Convert an MPCStepResult to an MPCTimestep Pydantic model."""
    indoor_temp = {
        zid: result.T_indoor_pred[zi]
        for zi, zid in enumerate(zone_ids)
        if zi < len(result.T_indoor_pred)
    }
    soc = {
        sid: result.soc_pred[si]
        for si, sid in enumerate(storage_ids)
        if si < len(result.soc_pred)
    }
    return MPCTimestep(
        t=step_index,
        executed=result.dispatch,
        indoor_temp=indoor_temp,
        soc=soc,
    )


def _run_mpc_pipeline(
    scenario_id: str,
    n_steps: int,
    mode: str,
) -> dict[str, Any]:
    """Run MPC closed-loop simulation.  Mockable by tests."""
    path = scenario_path(scenario_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Scenario '{scenario_id}' not found")

    from contracts import (
        SYNTHETIC_T_OUTDOOR_C,
        SYNTHETIC_WIND_SPEED_M_PER_S,
        ScenarioModel,
        load_techno_economic,
        scenario_to_config,
    )

    scenario = ScenarioModel.model_validate(json.loads(path.read_text(encoding="utf-8")))
    tech_econ = load_techno_economic()
    config = scenario_to_config(scenario, tech_econ)

    # --- Build full-season ModelInput for MPC --------------------------------
    zone_ids = [z.id for z in config.spatial.zones]
    n_zones = len(zone_ids)
    storage_ids = list(config.technologies.storage.keys())

    # Generate synthetic weather for the heating season (hours derived from
    # the scenario's heating_season, not a hardcoded 3648)
    from datetime import datetime

    # 合成气象时间基准 = 当前年（与 _heating_season_hours 起算年一致，
    # 不硬编码年份）；T_out/风速默认取 contracts/config_defaults 常量。
    reference_year = datetime.now().year
    n_timesteps = _heating_season_hours(
        config.temporal, reference_year=reference_year
    )
    t_out = np.full(n_timesteps, SYNTHETIC_T_OUTDOOR_C, dtype=np.float32)
    ghi = np.zeros(n_timesteps, dtype=np.float32)
    zero_arr = np.zeros(n_timesteps, dtype=np.float32)
    ts = [datetime(reference_year, 1, 1) for _ in range(n_timesteps)]

    weather = WeatherData(
        timestamps=ts,
        T_out=t_out,
        GHI=ghi,
        DNI=None,
        DHI=None,
        relative_humidity=zero_arr.copy(),
        wind_speed=np.full(
            n_timesteps, SYNTHETIC_WIND_SPEED_M_PER_S, dtype=np.float32
        ),
        ground_temp=zero_arr.copy(),
    )

    # Generate demand profiles
    from thermanexus.data.demand import generate_demand_profiles

    demand_dict = generate_demand_profiles(
        config.spatial.zones,
        T_out=weather.T_out,
        I_solar=weather.GHI,
    )

    # Assemble full-season ModelInput (no clustering for MPC)
    from contracts import ModelInput
    from thermanexus.data.pipeline import assemble_model_input

    model_input = assemble_model_input(
        config, weather, demand_dict, cluster_result=None,
    )

    # --- Build initial MPCState ----------------------------------------------
    past_window, horizon = _mpc_windows()
    initial_state = MPCState(
        T_indoor=[_comfort_setpoint(config.comfort)] * n_zones,
        soc=[0.0] * len(storage_ids),
        T_out_recent=list(model_input.T_ambient[:past_window]),
    )

    # --- Create ModelInput slices for each step ------------------------------
    total_horizon = model_input.n_timesteps
    model_inputs: list[ModelInput] = []
    for t in range(min(n_steps, total_horizon - horizon)):
        model_inputs.append(model_input.slice_time(t, t + horizon))
    if not model_inputs:
        model_inputs.append(model_input.slice_time(0, min(horizon, total_horizon)))

    # --- Build MPCController -------------------------------------------------
    forecast_model_path = (
        os.environ.get("THERMANEXUS_MODEL_DIR", "./models/")
    ) + "load_forecast.onnx" if mode == "nn" else None
    policy_model_path = (
        os.environ.get("THERMANEXUS_MODEL_DIR", "./models/")
    ) + "mpc_policy.onnx" if mode == "nn" else None

    controller = MPCController(
        config=config,
        mode=mode,  # type: ignore[arg-type]
        forecast_model_path=forecast_model_path,
        policy_model_path=policy_model_path,
    )

    # --- Run simulation ------------------------------------------------------
    trajectory = controller.run_simulation(
        initial_state=initial_state,
        n_steps=n_steps,
        model_inputs=model_inputs,
    )

    timesteps = [
        _format_timestep(t, zone_ids, storage_ids, result)
        for t, result in enumerate(trajectory)
    ]

    # Compute aggregate metrics
    t_min = float(config.comfort.T_min)
    t_max = float(config.comfort.T_max)
    total_violations = sum(
        1 for ts in trajectory
        for T_pred in ts.T_indoor_pred
        if T_pred < t_min or T_pred > t_max
    )

    return {
        "scenario_id": scenario_id,
        "mode": mode,
        "timesteps": [ts.model_dump(mode="json") for ts in timesteps],
        "metrics": {
            "total_cost_cny": 0.0,
            "total_emission_tco2": 0.0,
            "comfort_violation_count": total_violations,
            "regret_pct": 0.0,
        },
    }


async def _run_mpc_thermasim_pipeline(
    scenario_id: str,
    n_steps: int,
    mode: str,
) -> dict[str, Any]:
    """Run MPC closed-loop against ThermaSim（薄壳：T16 下沉 core/planning）。

    流程函数已下沉 ``core.planning.run_mpc_closed_loop_pipeline``（懒物化
    derived → 同源气象装配 → in-process ``ThermasimBackend`` 闭环 → 轨迹
    dict）；本路由仅保留 HTTP 边界——异常穿透由 ``mpc_run`` 映射
    （FileNotFoundError → 404、MPC LP 非 optimal RuntimeError → 500）。
    """
    return await run_mpc_closed_loop_pipeline(scenario_id, n_steps, mode)


@router.post("/mpc/run", response_model=MPCLog)
async def mpc_run(req: MPCRequest, request: Request) -> MPCLog:
    """Run MPC closed-loop simulation.

    ``mode="lp"`` uses the LP controller (<0.5 s/step, always correct).
    ``mode="nn"`` uses ONNX-accelerated neural controller (<15 ms/step, faster).

    ``simulation="internal"``（默认）进程内 1R1C 闭环；
    ``simulation="thermasim"`` 驱动 ThermaSim 2R1C 高保真闭环（in-process 引擎，
    异常穿透：FileNotFoundError → 404、其他 → 500）。

    NN mode requires pre-initialised ONNX sessions on ``request.app.state``.
    """
    if req.mode == "nn":
        fs = getattr(request.app.state, "forecast_session", None)
        ps = getattr(request.app.state, "policy_session", None)
        if fs is None or ps is None:
            raise HTTPException(
                status_code=400,
                detail="NN mode requested but ONNX models are not loaded. "
                       "Place models/load_forecast.onnx and models/mpc_policy.onnx "
                       "in the model directory, or use mode='lp'.",
            )

    try:
        if req.simulation == "thermasim":
            result = await _run_mpc_thermasim_pipeline(
                req.scenario_id, req.n_steps, req.mode,
            )
        else:
            result = _run_mpc_pipeline(
                req.scenario_id, req.n_steps, req.mode,
            )
    except HTTPException:
        raise
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"MPC simulation failed: {str(e)}",
        ) from e

    return MPCLog(
        scenario_id=result["scenario_id"],
        mode=result["mode"],
        timesteps=[MPCTimestep(**ts) for ts in result["timesteps"]],
        metrics=MPCMetrics(**result["metrics"]),
    )
