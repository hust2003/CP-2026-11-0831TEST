"""orchestration.backends.thermasim — in-process backend 测试（零 HTTP）。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from contracts import ControlCommand, Observation, WeatherProfile
from orchestration.backends.thermasim import (
    EngineNotInitializedError,
    SimulateEngineState,
    ThermasimBackend,
    build_engine,
    reset_engine,
)
from thermasim.simulation.engine import SimulationEngine

# 最小有效 ScenarioModel JSON（deprecated 分支测试用，同 test_assemble.SAMPLE_SCENARIO）
SAMPLE_SCENARIO = {
    "meta": {
        "id": "test-001",
        "name": "测试城市",
        "description": "test",
        "base_preset": "default",
        "created": "2026-08-04",
        "tags": ["test"],
    },
    "spatial": {
        "zones": [
            {
                "id": "0",
                "name": "Zone 0",
                "building_archetypes": [],
                "siting": {},
                "existing_sources": {},
            }
        ],
        "network": {"pipes": [], "pump_max_head_m": 50.0, "pump_efficiency": 0.72},
        "heat_source_sites": [],
    },
    "temporal": {
        "heating_season": {"start": "11-15", "end": "03-01"},
        "time_resolution_h": 1,
        "n_typical_days": 12,
    },
    "comfort": {"T_min": 18.0, "T_max": 22.0},
    "economic": {
        "discount_rate": 0.05,
        "fuel_prices": {
            "natural_gas_CNY_per_MWh": 200.0,
            "biomass_CNY_per_MWh": 180.0,
            "coal_CNY_per_MWh": 120.0,
        },
        "electricity_price_CNY_per_MWh": 600.0,
        "grid_emission_factor_tCO2_per_MWh": 0.6,
        "electricity_price_profile": None,
        "carbon_price_CNY_per_tCO2": 0.0,
    },
    "network_params": {
        "supply_temp_C": 75.0,
        "return_temp_C": 45.0,
        "ground_temp_C": 10.0,
        "heat_loss_coefficient_W_per_mK_default": 0.6,
    },
    "technologies": {
        "sources": {"coal_chp": {"enabled": True, "is_existing": True, "overrides": {}}},
        "storage": {"water_tank": {"enabled": True, "is_existing": False, "overrides": {}}},
    },
    "optimization": {"pareto": False, "pareto_points": 10, "solver_timeout_s": 600},
    "demand_source": "physics",
}

OBS = Observation(
    timestep=0,
    zone_indoor_temps={"zone_a": 20.0},
    storage_soc={},
)


def _weather(window: int = 80) -> WeatherProfile:
    return WeatherProfile(
        timesteps=list(range(window)),
        TAmbient=[0.0] * window,
        GHI=[0.0] * window,
        wind_speed=[1.0] * window,
    )


class FakeEngine:
    """最小引擎替身：warm_up 返回给定观测，step 返回推进后的观测。"""

    def __init__(self, weather_profile: WeatherProfile) -> None:
        self.weather_profile = weather_profile
        self.steps = 0

    def warm_up(self, hours: float) -> Observation:
        return OBS

    def step(self, command: ControlCommand) -> Observation:
        self.steps += 1
        return OBS


def _patch_build_engine(
    monkeypatch: pytest.MonkeyPatch, built: list[FakeEngine]
) -> None:
    """替换 build_engine 为 FakeEngine 工厂，并记录每次构建的实例。"""

    def _make(**kw: Any) -> FakeEngine:
        engine = FakeEngine(kw["weather_profile"])
        built.append(engine)
        return engine

    monkeypatch.setattr("orchestration.backends.thermasim.build_engine", _make)


def test_build_engine_fallback_path() -> None:
    """兜底路径（无 city/scenario_id）→ generation pipeline 默认引擎可构建。"""
    engine = build_engine(
        city=None,
        scenario_id=None,
        weather_profile=_weather(),
        dt_min=60,
    )
    obs = engine.warm_up(hours=72.0)
    assert obs.zone_indoor_temps != {}


def test_build_engine_deprecated_scenario_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """deprecated 分支：scenario_id → scenario_path 加载 ScenarioModel 可构建引擎。"""
    scenario_dir = tmp_path / "s1"
    scenario_dir.mkdir()
    (scenario_dir / "scenario.json").write_text(
        json.dumps(SAMPLE_SCENARIO), encoding="utf-8"
    )
    monkeypatch.setenv("THERMANEXUS_CONFIG_DIR", str(tmp_path))

    engine = build_engine(
        city=None,
        scenario_id="s1",
        weather_profile=_weather(),
        dt_min=60,
    )
    assert isinstance(engine, SimulationEngine)
    # FileNotFoundError 分支：不存在的 scenario_id
    with pytest.raises(FileNotFoundError):
        build_engine(
            city=None,
            scenario_id="missing",
            weather_profile=_weather(),
            dt_min=60,
        )


def test_backend_init_stores_single_slot(monkeypatch: pytest.MonkeyPatch) -> None:
    """init → 单槽引擎 + warm-up 观测回传（last-init-wins：槽位被新实例覆盖）。"""
    built: list[FakeEngine] = []
    _patch_build_engine(monkeypatch, built)
    reset_engine()
    backend = ThermasimBackend()
    obs = asyncio.run(
        backend.init(city="测试市", scenario_id="s1", weather_profile=_weather())
    )
    assert obs == OBS
    engine1 = built[0]
    # last-init-wins：再次 init 覆盖（新实例替换旧实例）
    asyncio.run(
        backend.init(city="测试市", scenario_id="s2", weather_profile=_weather())
    )
    engine2 = built[1]
    # 槽位指向新实例：step 推进的是 engine2 而非旧 engine1（未被覆盖则断言失败）
    asyncio.run(
        backend.step(ControlCommand(timestep=0, source_setpoints={}))
    )
    assert engine2.steps == 1
    assert engine1.steps == 0
    assert isinstance(SimulateEngineState.engine, FakeEngine)


def test_backend_step_requires_init() -> None:
    """未 init 直接 step → EngineNotInitializedError。"""
    reset_engine()
    backend = ThermasimBackend()
    with pytest.raises(EngineNotInitializedError):
        asyncio.run(backend.step(ControlCommand(timestep=0, source_setpoints={})))


def test_backend_step_advances_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """init 后 step → 引擎推进，返回观测。"""
    built: list[FakeEngine] = []
    _patch_build_engine(monkeypatch, built)
    reset_engine()
    backend = ThermasimBackend()
    asyncio.run(
        backend.init(city="测试市", scenario_id="s1", weather_profile=_weather())
    )
    engine = built[0]
    obs = asyncio.run(
        backend.step(ControlCommand(timestep=0, source_setpoints={}))
    )
    assert obs == OBS
    assert engine.steps == 1
    reset_engine()
