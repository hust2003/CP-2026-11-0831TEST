"""warm-up 修复验证与标定回归（S5 T3）。

spec v2 §3.3：warm-up 残余根因修复已入库（engine.py:480-493 无供热节点
supply 温度回落 actual return temp 而非设计 75°C 幻影注入，cb2f30e +
63b9c1c）——本文件为**验证既有修复 + 标定测试**，回归钉死两个物理不变量：

  (1) 温和气象（换季过渡期，室外 15-21°C）下 warm-up 72h 零供热自由运行
      后初始室温进入 15-30°C 合理带（修复前幻影 75°C 注入把室温顶到
      33.9-54.1°C——2026-08-05 并行记录）；
  (2) 无供热节点无幻影 75°C 注入：warm-up 后无源分区（zone_b）节点供水
      温度 < 40°C——非设计供水 75°C；零供热步散热器路径不再注入热
      （Q_supply ≈ 0，engine.py:480-493 路径回归）。

**不改初值**——初值 T_indoor_setpoint ≈ 20°C 正确（building.py:135/140，
spec v2 §3.3 澄清），问题域在 warm-up 期供温注入。

气象随机游走扰动（±2°C/12 步）会偏移绝对自由运行值，两测试均关闭扰动
（``_WEATHER_PERTURB_INTERVAL = 10**9``），断言为纯物理量（室外 + 内热
的自由运行平衡）。
"""

from __future__ import annotations

import math

import numpy as np

from contracts.boundary import WeatherProfile
from contracts.mpc import ControlCommand
from contracts.sim_spec import BuildingSpec, NetworkDesign, PipeSpec, SimSpec, SourceSpec
from thermasim.simulation.engine import SimulationEngine

# 合理带（spec §3.3）：warm-up 后初始室温应落在此带内（修复前 33.9-54.1°C）
_BAND_LO = 15.0
_BAND_HI = 30.0


def _make_two_zone_spec(floor_area_m2: float = 100.0) -> SimSpec:
    """两分区一管网：源 s1 挂在 zone_a，zone_b 为无源分区（幻影注入敏感路径）。"""

    def _b(i: int, z: str) -> BuildingSpec:
        return BuildingSpec(
            building_id=f"b{i}",
            building_type="residential",
            era="2001-2015",
            floor_area_m2=floor_area_m2,
            footprint_area_m2=50.0,
            height_m=6.0,
            n_floors=2,
            U_wall_W_per_m2K=0.5,
            U_roof_W_per_m2K=0.5,
            SHGC=0.5,
            ACH=0.5,
            is_heated=True,
            zone_id=z,
        )

    return SimSpec(
        scenario_id="warmup-calib",
        city="T",
        buildings=[
            _b(0, "zone_a"),
            _b(1, "zone_a"),
            _b(2, "zone_b"),
            _b(3, "zone_b"),
        ],
        pipes=[
            PipeSpec(
                pipe_id="p1",
                from_node="zone_a",
                to_node="zone_b",
                length_m=100.0,
                diameter_mm=100.0,
            )
        ],
        sources=[
            SourceSpec(
                source_id="s1",
                node="zone_a",
                technology="gas_boiler",
                capacity_MW=2.0,
                cop_or_efficiency=0.9,
            )
        ],
        storage=[],
        network=NetworkDesign(),
    )


def _mild_weather(n_hours: int = 84) -> WeatherProfile:
    """温和气象（换季过渡期）：室外 15-21°C（日较差 ±3°C），无太阳辐射。

    自由运行平衡 ≈ 室外 + 内热 ≈ 16-22°C → 落在 15-30°C 合理带内；
    幻影 75°C 注入（修复前）会把它顶到 34°C+ → 出带。
    """
    return WeatherProfile(
        timesteps=list(range(n_hours)),
        TAmbient=[18.0 + 3.0 * math.sin(i * math.pi / 12.0) for i in range(n_hours)],
        GHI=[0.0] * n_hours,
        wind_speed=[3.0] * n_hours,
    )


def _make_engine() -> SimulationEngine:
    engine = SimulationEngine(
        sim_spec=_make_two_zone_spec(),
        weather=_mild_weather(),
        dt_min=60,  # 小时级（与 /validate 闭环 dt 一致）
        random_seed=42,
    )
    # 关闭气象随机游走扰动——断言为纯物理量（自由运行平衡 = 室外 + 内热）
    engine._WEATHER_PERTURB_INTERVAL = 10**9
    return engine


def test_warmup_indoor_in_reasonable_band() -> None:
    """warm-up 72h 自由运行后初始室温进入 15-30°C 合理带。

    修复前幻影 75°C 供温注入把自由运行室温顶到 33.9-54.1°C（8/5 记录）；
    修复后无供热节点回落 actual return temp，自由运行平衡 ≈ 室外 + 内热
    （本气象下 15-21°C + ~1°C）→ 落在合理带内。
    """
    engine = _make_engine()
    obs = engine.warm_up(hours=72.0)

    assert len(obs.zone_indoor_temps) == 2
    for z, t in obs.zone_indoor_temps.items():
        assert _BAND_LO <= t <= _BAND_HI, (
            f"zone {z}: warm-up initial indoor {t:.1f}°C outside reasonable "
            f"band [{_BAND_LO}, {_BAND_HI}]"
        )


def test_no_phantom_supply_injection_after_warmup() -> None:
    """无供热节点无幻影 75°C 注入（engine.py:480-493 路径回归）。

    (a) warm-up 后无源分区（zone_b）节点供水温度 < 40°C——非设计供水
        75°C（修复前回落 T_supply_default 的幻影值）；
    (b) 零供热步散热器路径不再注入热（Q_supply < 10 W）。
    """
    engine = _make_engine()
    engine.warm_up(hours=72.0)

    # (a) 无源分区节点温度：实际回水 ≈ 室内，远低于设计供水 75°C
    t_b = engine._last_node_temperatures.get("zone_b")
    assert t_b is not None
    assert t_b < 40.0, (
        f"zone_b node temp {t_b:.1f}°C — phantom design-supply (75°C) "
        "injection regression"
    )

    # (b) 零供热步散热器路径注入 ≈ 0
    cmd = ControlCommand(
        timestep=engine._timestep,
        source_setpoints=dict.fromkeys(engine._sources, 0.0),
        storage_commands={},
    )
    engine.step(cmd)
    for zone_id, ens in engine._ensembles.items():
        t_sup = engine._last_node_temperatures.get(zone_id, 75.0)
        q_sup = ens._emitter_UA * np.maximum(0.0, t_sup - ens._T_indoor)
        assert float(np.max(q_sup)) < 10.0, (
            f"zone {zone_id}: residual Q_supply {np.max(q_sup):.1f} W in "
            "free-run (zero-supply emitter path must not inject)"
        )
