"""orchestration.core.flows.mpc —— MPC 闭环。

从 ``orchestration.core.planning`` 迁移的 MPC 闭环管线：
``_nn_stage_timing_summary``、``run_mpc_closed_loop_pipeline``。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Literal

import numpy as np

from orchestration.core.closed_loop import SimulatorBackend
from orchestration.core.flows._shared import (
    _mpc_windows,
)
from orchestration.core.weather import WeatherForecastProvider
from thermanexus.data.paths import scenario_path

logger = logging.getLogger(__name__)

__all__ = [
    "_nn_stage_timing_summary",
    "run_mpc_closed_loop_pipeline",
]


async def run_mpc_closed_loop_pipeline(
    scenario_id: str,
    n_steps: int,
    mode: str = "lp",
    backend: SimulatorBackend | None = None,
    weather_forecaster: WeatherForecastProvider | None = None,
    window: Literal["heating", "cooling"] = "heating",
) -> dict[str, Any]:
    """Run MPC closed-loop against ThermaSim（T16 自 api/routes/mpc.py 下沉）。

    in-process 流程：懒物化 derived（缺失 → 现场求解投资 LP + 落盘）→
    同源气象装配（``assemble_closed_loop_inputs``）→ 滚动时域闭环
    （``run_mpc_closed_loop`` + in-process ``ThermasimBackend``，协议注入
    --backend 可覆盖，默认构造）→ 轨迹 dict 序列化（MPCTimestep 等 schema
    映射留在路由层）。

    core 零 api 依赖：场景缺失抛 ``FileNotFoundError``（路由映射 404）；
    MPC LP 非 optimal → ``RuntimeError`` 穿透（路由映射 500）。

    Parameters
    ----------
    scenario_id : str
        场景 id（data/derived/{id}/scenario.json）。
    n_steps : int
        请求的仿真步数（按季节长度封顶）。
    mode : str
        "lp"（LP 控制器，始终正确）或 "nn"（ONNX 加速，需预加载模型）。
        制冷窗口（``window="cooling"``）强制 LP 回退——制冷段策略未训练
        （spec §2.4），"nn" 传入时静默降级为 "lp"。
    backend : SimulatorBackend or None
        仿真器后端；None 时构造 in-process ``ThermasimBackend``。
    weather_forecaster : WeatherForecastProvider or None
        气象预报源（NN 模式 weather 来源；None → 默认 Oracle，与现状等价）。
    window : {"heating", "cooling"}
        "heating"（默认，供热季窗口）或 "cooling"（全供暖年峰值制冷周，
        透传 ``assemble_closed_loop_inputs``；初始 T_indoor 用冷却设定点）。

    Returns
    -------
    dict[str, Any]
        ``{"scenario_id", "mode", "timesteps": [dict], "metrics": dict}``——
        timesteps 元素与 ``MPCTimestep`` schema 字段一致（t/forecast/executed/
        indoor_temp/soc），路由层直接 ``MPCTimestep(**ts)`` 映射。
    """
    from contracts import ScenarioModel
    from orchestration.backends.thermasim import ThermasimBackend
    from orchestration.core.assemble import (
        _load_investment_capacities,
        assemble_closed_loop_inputs,
    )
    from orchestration.core.closed_loop import run_mpc_closed_loop
    from thermanexus.control.mpc import MPCController, MPCState

    if window == "cooling":
        # NN 预留（spec §2.4）：制冷段策略未训练，强制 LP 回退
        mode = "lp"

    path = scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found")

    scenario = ScenarioModel.model_validate(
        json.loads(path.read_text(encoding="utf-8"))
    )
    # 懒物化 derived（缺失 → 现场求解投资 LP + 落盘）；同步段 → 线程池
    # （评审 Important-1：投资 LP ~40-90s 不阻塞事件循环）
    # lazy import 避免循环依赖；经 ``planning`` 模块 lookup 调用，保证
    # ``patch("orchestration.core.planning._ensure_derived_with_solve")`` 生效（测试契约）。
    from orchestration.core import planning

    await asyncio.to_thread(planning._ensure_derived_with_solve, scenario, path)

    # 同源气象装配（load_weather → demand → ModelInput 切片 + WeatherProfile）；
    # 同步段 → 线程池（评审 Important-1）
    past_window = _mpc_windows()[0]
    inputs = await asyncio.to_thread(
        assemble_closed_loop_inputs,
        scenario_id,
        n_steps,
        past_window=past_window,
        window=window,
    )

    # NN 模型路径与 internal 分支一致（env 构造）
    forecast_model_path = (
        os.environ.get("THERMANEXUS_MODEL_DIR", "./models/")
    ) + "load_forecast.onnx" if mode == "nn" else None
    policy_model_path = (
        os.environ.get("THERMANEXUS_MODEL_DIR", "./models/")
    ) + "mpc_policy.onnx" if mode == "nn" else None

    # 投资解容量注入（完成 _mpc_capacities 1e9 TODO——2026-08-05 评审 P0-3）。
    # 读取与 ensure_derived 共用 _load_investment_capacities（评审 Minor：
    # 损坏 JSON / 缺字段 → 告警 + None → MPC 回退无界 1e9，不 500 路由）
    capacities = _load_investment_capacities(path.parent / "results", scenario_id)

    # 全季节聚合 occupancy（[T]）——每步切片传入 TFT encoder/decoder 的
    # occupancy known real。occupancy 是需求的主要驱动因子（内热项 × occupancy），
    # 模型当前看不到 → 退化为常数预测（虚拟场景 ~2× 高估）。None → 回退零填充。
    agg_occ: np.ndarray | None = None
    try:
        from thermanexus.data.demand import compute_aggregate_occupancy

        agg_occ = compute_aggregate_occupancy(
            zones=list(inputs.config.spatial.zones),
            T_out=np.asarray(inputs.weather.T_out),
        )
    except Exception as exc:  # noqa: BLE001 — 降级旧行为，不阻塞闭环
        logger.warning("aggregate_occupancy 计算失败（回退零填充）：%s", exc)

    controller = MPCController(
        config=inputs.config,
        mode=mode,  # type: ignore[arg-type]
        forecast_model_path=forecast_model_path,
        policy_model_path=policy_model_path,
        capacities=capacities,
        aggregate_occupancy=agg_occ,
    )
    # TFT 过去窗口：全季前 past_window 小时（orchestration 装配，独立于切片；
    # 评审 Minor-4：长度判定兜底，而非 truthiness）
    # 制冷窗口初值语义（spec §2.3）：夏季 T_indoor 以冷却设定点（26°C）为
    # 种子（t_min/t_max 是夏季温度，中点无物理意义）；供热窗口维持原中点。
    # 注意：仅为预热前种子——warm-up Observation 会在闭环内覆盖（seed
    # 语义变更，非硬约束）。
    _t_indoor_init = (
        float(getattr(inputs.config.optimization, "cooling_setpoint_c", 26.0))
        if window == "cooling"
        else 0.5 * (inputs.t_min + inputs.t_max)
    )
    initial_state = MPCState(
        T_indoor=[_t_indoor_init] * len(inputs.zone_ids),
        soc=[0.0] * len(inputs.storage_ids),
        T_out_recent=(
            inputs.t_out_recent
            if len(inputs.t_out_recent) == past_window
            else [5.0] * past_window
        ),
    )
    if backend is None:
        backend = ThermasimBackend()

    result = await run_mpc_closed_loop(
        controller,
        backend,
        city=scenario.meta.name,
        scenario_id=scenario_id,
        initial_state=initial_state,
        inputs=inputs,
        weather_forecaster=weather_forecaster,
    )

    # 序列化：indoor_temp 用 2R1C 观测（评审 P0-2，不信任 T_indoor_pred）；
    # soc 用 2R1C 观测（soc_observed，station-level 扁平 map）
    timesteps = [
        {
            "t": t,
            "forecast": {},
            "executed": step_result.dispatch,
            "indoor_temp": indoor,
            "soc": soc,
        }
        for t, (step_result, indoor, soc) in enumerate(
            zip(
                result.trajectory,
                result.indoor_observed,
                result.soc_observed,
                strict=True,
            )
        )
    ]
    total_violations = sum(
        1
        for indoor in result.indoor_observed
        for v in indoor.values()
        if v < inputs.t_min or v > inputs.t_max
    )

    # Per-stage NN timing summary (P5 reviewer request). Always computed when
    # trajectory carries ``timing_ms`` (NN mode); ``None`` otherwise (LP mode
    # or NN fallback). Used by ``mpc_mode_compare`` for inference time
    # decomposition reporting.
    profile = _nn_stage_timing_summary(result.trajectory)

    return {
        "scenario_id": scenario_id,
        "mode": mode,
        "timesteps": timesteps,
        "metrics": {
            "total_cost_cny": 0.0,
            "total_emission_tco2": 0.0,
            "comfort_violation_count": total_violations,
            "regret_pct": 0.0,
        },
        "profile": profile,
    }


def _nn_stage_timing_summary(
    trajectory: list[Any],
) -> dict[str, dict[str, float]] | None:
    """Aggregate per-stage NN timing across a closed-loop trajectory.

    Computes mean / P50 / P95 for each stage key in ``MPCStepResult.timing_ms``
    (``preprocess_ms``, ``tft_ms``, ``resmlp_ms``, ``proj_ms``). Returns
    ``None`` when no step recorded any timing (LP mode or NN fallback).

    Parameters
    ----------
    trajectory : list[MPCStepResult]
        Closed-loop trajectory from ``run_mpc_closed_loop``.

    Returns
    -------
    dict[str, dict[str, float]] or None
        ``{stage: {"mean_ms", "p50_ms", "p95_ms", "n_samples"}}`` keyed by
        stage name; ``None`` when timing data is absent.
    """
    import math as _math
    import statistics as _stats

    stages: dict[str, list[float]] = {}
    for step in trajectory:
        timing = getattr(step, "timing_ms", None)
        if not timing:
            continue
        for key, value in timing.items():
            stages.setdefault(key, []).append(value)

    if not stages:
        return None

    summary: dict[str, dict[str, float]] = {}
    for key, values in stages.items():
        if not values:
            continue
        sorted_vals = sorted(values)
        n = len(sorted_vals)
        p95_idx = min(_math.ceil(0.95 * n) - 1, n - 1)
        p50_idx = min(_math.ceil(0.50 * n) - 1, n - 1)
        summary[key] = {
            "mean_ms": round(_stats.mean(sorted_vals), 3),
            "p50_ms": round(sorted_vals[p50_idx], 3),
            "p95_ms": round(sorted_vals[p95_idx], 3),
            "n_samples": n,
        }
    return summary
