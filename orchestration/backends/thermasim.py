"""orchestration.backends.thermasim — in-process SimulatorBackend 实现。

直接驱动 thermasim.simulation.engine（进程内，零 HTTP）。同步段
（warm_up / step / generation）由 FastAPI 线程池或 asyncio.to_thread 承载。

会话管理：进程内**单槽全局**引擎（对应旧 thermasim ``app.state.sim_engine``
语义，last-init-wins）——/simulate/step 请求体无 scenario_id、frontend
init 不传 city/scenario_id，故不做注册表（spec 审查 F1）。
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from contracts import ControlCommand, Observation, WeatherProfile
from contracts.scenario import ScenarioModel
from contracts.sim_spec import scenario_to_sim_spec
from orchestration.backends.thermasim_paths import scenario_path
from thermasim.data.sim_spec_assembler import assemble_sim_spec
from thermasim.generation.pipeline import run_generation_pipeline
from thermasim.simulation.engine import SimulationEngine


class EngineNotInitializedError(RuntimeError):
    """模拟引擎未初始化（对应旧 HTTP 400 "Not initialized"）。"""


class SimulateEngineState:
    """进程内单槽引擎状态（模块级，对应旧 app.state.sim_engine）。"""

    engine: SimulationEngine | None = None


def reset_engine() -> None:
    """测试辅助：清空单槽引擎。"""
    SimulateEngineState.engine = None


def get_engine() -> SimulationEngine:
    """取当前引擎，未初始化抛 EngineNotInitializedError。"""
    engine = SimulateEngineState.engine
    if engine is None:
        raise EngineNotInitializedError(
            "Not initialized. Call /simulate/init first."
        )
    return engine


def _default_pipeline_params() -> dict[str, Any]:
    """最小有效 2-zone 生成参数（旧 thermasim server._default_pipeline_params 原样）。"""
    from contracts import (
        NATIONAL_BIOMASS_PRICE_CNY,
        NATIONAL_COAL_PRICE_CNY,
        NATIONAL_ELECTRICITY_PRICE_CNY_PER_MWH,
        NATIONAL_GAS_PRICE_CNY,
    )

    return {
        "city": {"name": "Beijing", "lat": 39.9, "lng": 116.4},
        "zones": [
            {
                "id": "zone_a",
                "name": "Zone A",
                "building_mix": {"residential_heavy": 0.6, "commercial": 0.4},
            },
            {
                "id": "zone_b",
                "name": "Zone B",
                "building_mix": {"residential_light": 0.5, "commercial": 0.5},
            },
        ],
        "temporal": {
            "heating_season": {"start": "11-01", "end": "11-03"},
            "time_resolution_h": 1,
        },
        "economic": {
            "fuel_prices": {
                "natural_gas_CNY_per_MWh": NATIONAL_GAS_PRICE_CNY,
                "biomass_CNY_per_MWh": NATIONAL_BIOMASS_PRICE_CNY,
                "coal_CNY_per_MWh": NATIONAL_COAL_PRICE_CNY,
            },
            "electricity_price_CNY_per_MWh": NATIONAL_ELECTRICITY_PRICE_CNY_PER_MWH,
            "carbon_price_CNY_per_tCO2": 0.0,
        },
        "tech_mix": {
            "source_types": ["gas_boiler", "air_source_hp"],
            "storage_types": ["water_tank"],
        },
        "network_pipe_density": 1.0,
        "random_seed": 42,
    }


def build_engine(
    *,
    city: str | None,
    scenario_id: str | None,
    weather_profile: WeatherProfile,
    dt_min: int,
    random_seed: int | None = None,
    initial_cold_storage_soc: dict[str, float] | None = None,
    observation_subset: str = "cooling",
) -> SimulationEngine:
    """构建仿真引擎（simulate/init 三路径，语义同旧 thermasim server）。

    - ``city`` 提供：新主路径——composer 产出 + derived 组装 SimSpec
    - 仅 ``scenario_id``：deprecated——``scenario_path`` 加载 ScenarioModel
    - 都无：generation pipeline 兜底 2-zone 默认场景

    ``observation_subset``（2026-08-16 P1-1）：供热窗口闭环传 ``"heated"``
    ——zone 观测 = 采暖子集均值（LP 供热模型同源同集）；默认 ``"cooling"``
    保持制冷窗口/既有行为（制冷能力子集均值）。
    """
    if city is not None:
        sim_spec = assemble_sim_spec(city=city, scenario_id=scenario_id)
        return SimulationEngine(
            sim_spec=sim_spec,
            weather=weather_profile,
            dt_min=dt_min,
            random_seed=random_seed,
            initial_cold_storage_soc=initial_cold_storage_soc,
            observation_subset=observation_subset,
        )
    if scenario_id is not None:
        scenario_file = scenario_path(scenario_id)
        if not scenario_file.is_file():
            raise FileNotFoundError(
                f"Scenario file not found: {scenario_file}"
            )
        scenario = ScenarioModel.model_validate(
            json.loads(scenario_file.read_text(encoding="utf-8"))
        )
        sim_spec = scenario_to_sim_spec(scenario)
        return SimulationEngine(
            sim_spec=sim_spec,
            weather=weather_profile,
            dt_min=dt_min,
            random_seed=random_seed,
            initial_cold_storage_soc=initial_cold_storage_soc,
            observation_subset=observation_subset,
        )
    params = _default_pipeline_params()
    result = run_generation_pipeline(params)
    scenario = result["scenario"]
    sim_weather = WeatherProfile(**result["weather"])
    sim_spec = scenario_to_sim_spec(scenario)
    return SimulationEngine(
        sim_spec=sim_spec,
        weather=sim_weather,
        dt_min=dt_min,
        random_seed=random_seed,
        initial_cold_storage_soc=initial_cold_storage_soc,
        observation_subset=observation_subset,
    )


class ThermasimBackend:
    """``SimulatorBackend`` 的 in-process 实现（spec §5）。

    行为语义与旧 HTTP 版一致（init 走主路径 / step 推进），只去掉网络往返。
    失败直接抛底层异常（FileNotFoundError → 404、EngineNotInitializedError →
    400），由路由层映射。
    """

    def __init__(self, dt_min: int = 60) -> None:
        # 旧端点默认 dt_min=5；本实现默认 60——闭环为小时级（与 MPC 时域一致），
        # M2 simulate 路由从请求体显式传值
        self._dt_min = dt_min

    async def init(
        self,
        *,
        city: str,
        scenario_id: str,
        weather_profile: WeatherProfile,
        initial_cold_storage_soc: dict[str, float] | None = None,
        pin_t_indoor_setpoint: float | None = None,
        observation_subset: str = "cooling",
    ) -> Observation:
        # 评审 Important-1：build_engine（含 generation pipeline）+ warm_up 是
        # 同步 CPU 段 → asyncio.to_thread 卸载，不阻塞事件循环
        # （closed_loop.run_mpc_closed_loop 的 controller.step 同款先例）
        engine = await asyncio.to_thread(
            build_engine,
            city=city,
            scenario_id=scenario_id,
            weather_profile=weather_profile,
            dt_min=self._dt_min,
            # 2026-08-14 P1：warm-up 可复现——sensor noise rng 固定种子
            # （此前 random_seed=None → warm-up 终态 29-31°C 逐次漂移，
            # 闭环验收不可重放）。
            random_seed=42,
            # 2026-08-14：蓄冷初始 SOC 注入（闭环验收口径）——warm_up 零
            # 控制不改变 SOC，warm-up 观测即初始值（否则闭环蓄冷恒 0）。
            initial_cold_storage_soc=initial_cold_storage_soc,
            # 2026-08-16 P1-1：观测子集（供热窗口 = "heated" 采暖子集均值
            # ——LP 供热模型同源同集；制冷窗口默认 "cooling" 既有行为）。
            observation_subset=observation_subset,
        )
        SimulateEngineState.engine = engine
        obs = await asyncio.to_thread(engine.warm_up, hours=72.0)
        if pin_t_indoor_setpoint is not None:
            # 制冷验收口径（2026-08-14）：warm_up 自由运行使制冷季建筑漂到
            # ~33°C（停机平衡）——验收初始条件 = 运营状态（舒适带内），
            # 钉回**冷却设定点**（如 26；sim 建筑 setpoint 是采暖设定点
            # tn_C≈20，必须显式传冷却设定点）后直接生成观测（零命令 step
            # 会 1h 漂移回高温——运营中是有制冷的，T 保持在设定点附近，
            # handoff P1"初始 T 钉冷却设定点"）。
            await asyncio.to_thread(engine.reset_indoor_to_setpoint, pin_t_indoor_setpoint)
            obs = await asyncio.to_thread(engine.observation_from_state)
        return obs

    async def step(self, command: ControlCommand) -> Observation:
        # 评审 Important-1：同步 step → to_thread；get_engine 在事件循环侧先取
        # （未初始化立即抛 EngineNotInitializedError，不进线程）
        engine = get_engine()
        return await asyncio.to_thread(engine.step, command)
