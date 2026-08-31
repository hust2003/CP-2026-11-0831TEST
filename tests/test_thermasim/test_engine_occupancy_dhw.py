"""引擎级 occupancy/DHW 接线测试（2026-08-10 spec §6.1）。

覆盖 review 发现的 3 条 engine 路径：
  1. 有 DHW 建筑（persons/unit 非 None）→ engine._last_demand_mw 更高
  2. occupancy 经 engine 影响室温：低占用时段室温下降
  3. 全不采暖 zone 不崩（空 BuildingEnsemble 的 occupancy_at/dhw 路径）
"""

import numpy as np

from contracts.boundary import WeatherProfile
from contracts.mpc import ControlCommand
from contracts.sim_spec import (
    BuildingSpec,
    NetworkDesign,
    PipeSpec,
    SimSpec,
    SourceSpec,
)
from thermasim.simulation.engine import SimulationEngine

# ---------------------------------------------------------------------------
# 最小场景构造：1 zone + 1 楼 + 1 源 + 1 管（冷冬扁平气象，零供热自由运行）
# ---------------------------------------------------------------------------


def _flat_weather(n: int, t_amb: float = -5.0) -> WeatherProfile:
    """常数室外温度 + 零太阳辐射的扁平气象（消除天气对对比的干扰）。"""
    return WeatherProfile(
        timesteps=list(range(n)),
        T_ambient=[t_amb] * n,
        GHI=[0.0] * n,
    )


def _make_spec(
    *,
    persons: int | None = None,
    dhw_unit_L_per_person_day: float | None = None,
    schedule_type: str = "office",
    is_heated: bool = True,
    floor_area_m2: float = 500.0,
) -> SimSpec:
    b = BuildingSpec(
        building_id="b0",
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
        internal_gains_W_per_m2=15.0,
        is_heated=is_heated,
        zone_id="zone_a",
        has_dhw=persons is not None,
        persons=persons,
        dhw_unit_L_per_person_day=dhw_unit_L_per_person_day,
        schedule_type=schedule_type,
        schedule_seed=7,
    )
    return SimSpec(
        scenario_id="occ-dhw",
        city="T",
        buildings=[b],
        pipes=[
            PipeSpec(
                pipe_id="p1",
                from_node="source",
                to_node="zone_a",
                length_m=100.0,
                diameter_mm=100.0,
            )
        ],
        sources=[
            SourceSpec(
                source_id="s1",
                node="source",
                technology="gas_boiler",
                capacity_MW=2.0,
                cop_or_efficiency=0.9,
            )
        ],
        storage=[],
        network=NetworkDesign(),
    )


def _zero_cmd(engine: SimulationEngine) -> ControlCommand:
    return ControlCommand(
        timestep=engine._timestep,
        source_setpoints=dict.fromkeys(engine._sources, 0.0),
        storage_commands={},
    )


def _make_engine(spec: SimSpec, n_steps: int) -> SimulationEngine:
    engine = SimulationEngine(
        sim_spec=spec,
        weather=_flat_weather(n_steps),
        dt_min=60,
        random_seed=42,
    )
    # 关闭气象随机游走扰动：扁平气象下保持 T_amb 恒定（对比纯物理量）
    engine._WEATHER_PERTURB_INTERVAL = 10**9
    return engine


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestEngineDHW:
    def test_dhw_adds_to_engine_demand(self):
        """有 DHW 建筑（persons/unit 非 None）→ _last_demand_mw 高于无 DHW。

        DHW 仅诊断口径并入 total_demand（v1 范围裁剪，不参与源侧出力）；
        两引擎其余完全相同（同楼同种子），差量即该小时 DHW 负荷。
        """
        spec_with = _make_spec(persons=100, dhw_unit_L_per_person_day=60.0)
        spec_without = _make_spec(persons=None)

        eng_with = _make_engine(spec_with, n_steps=96)
        eng_without = _make_engine(spec_without, n_steps=96)
        eng_with.warm_up(hours=24.0)
        eng_without.warm_up(hours=24.0)

        for _ in range(24):
            eng_with.step(_zero_cmd(eng_with))
            eng_without.step(_zero_cmd(eng_without))

        assert eng_with._last_demand_mw > eng_without._last_demand_mw, (
            "有 DHW 建筑的总需求应高于无 DHW 建筑"
        )
        # 差量 = 该小时 DHW 负荷 [MW·h]（dt_h=1）：base_kW×factor/1e3
        diff = eng_with._last_demand_mw - eng_without._last_demand_mw
        assert diff > 0.001, f"DHW 差量过小: {diff:.6f} MW·h"


class TestEngineOccupancy:
    def test_low_occupancy_hour_lower_indoor_temp(self):
        """occupancy 经 engine 影响室温：office 低占用时段（凌晨 2h）室温
        低于高占用时段（正午 12h）。

        扁平气象（T_amb 恒定、零 GHI、扰动关闭）+ 零供热自由运行 → 室温
        差异只可能来自 occupancy 时变内热。72h 预热让系统进入周期轨道后，
        再取第二个完整周期（96-119 步）的两个小时对比，避免瞬态干扰。
        """
        engine = _make_engine(
            _make_spec(schedule_type="office", floor_area_m2=500.0), n_steps=200
        )
        engine.warm_up(hours=72.0)

        t_by_hour: dict[int, float] = {}
        for _ in range(48):
            hour = engine._timestep % 24
            engine.step(_zero_cmd(engine))
            t_by_hour[hour] = float(np.mean(engine._ensembles["zone_a"]._T_indoor))

        assert 12 in t_by_hour and 2 in t_by_hour
        assert t_by_hour[12] > t_by_hour[2] + 0.1, (
            f"正午 12h 室内 {t_by_hour[12]:.2f}°C 应高于凌晨 2h "
            f"{t_by_hour[2]:.2f}°C（occupancy 时变内热未生效?）"
        )


class TestEngineUnheatedZone:
    def test_all_unheated_zone_does_not_crash(self):
        """全不采暖 zone 不崩：空 BuildingEnsemble 的 occupancy_at/dhw
        路径（review Critical 1 的 engine 路径——原实现 AttributeError）。"""
        spec = _make_spec(is_heated=False)
        engine = _make_engine(spec, n_steps=96)
        engine.warm_up(hours=24.0)

        # 引擎确实创建了空 ensemble（blist 非空 → ensemble n=0）
        ens = engine._ensembles["zone_a"]
        assert ens.n_buildings == 0
        # 空集合语义：occupancy (0,)、dhw zeros(24)
        assert ens.occupancy_at(hour=10, season="winter", weekday=True).shape == (0,)
        assert np.all(ens.dhw_hourly_load_mw(weekday=True) == 0.0)

        for _ in range(24):
            obs = engine.step(_zero_cmd(engine))
        assert engine._timestep > 0
        assert obs.zone_indoor_temps == {}
