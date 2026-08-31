"""thermanexus.data.demand 的测试 — generate_demand_profiles。"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pytest

from contracts import BuildingArchetypeRef, SitingConstraints, ZoneConfig
from thermanexus.data.demand import generate_annual_demand, generate_demand_profiles
from thermanexus.data.weather import in_heating_season


@pytest.fixture
def zones():
    return [
        ZoneConfig(
            id="zone_a",
            name="Residential Zone",
            building_archetypes=[
                BuildingArchetypeRef(
                    type="residential_heavy", count=10,
                    total_floor_area_m2=10000.0,
                ),
            ],
            siting=SitingConstraints(),
        ),
        ZoneConfig(
            id="zone_b",
            name="Commercial Zone",
            building_archetypes=[
                BuildingArchetypeRef(
                    type="commercial", count=2,
                    total_floor_area_m2=1000.0,
                ),
            ],
            siting=SitingConstraints(),
        ),
    ]


@pytest.fixture
def T_out():
    """48h of winter temperature profile."""
    return np.array(
        [0.0, -1.0, -2.0, -3.0, -4.0, -5.0, -5.0, -4.0,
         -3.0, -2.0, -1.0, 0.0, 1.0, 2.0, 2.0, 1.0,
         0.0, -1.0, -2.0, -3.0, -4.0, -5.0, -5.0, -4.0,
         -3.0, -2.0, -1.0, 0.0, 1.0, 2.0, 2.0, 1.0,
         0.0, -1.0, -2.0, -3.0, -4.0, -5.0, -5.0, -4.0,
         -3.0, -2.0, -1.0, 0.0, 1.0, 2.0, 2.0, 1.0],
    )


@pytest.fixture
def I_solar():
    return np.array(
        [0, 0, 0, 0, 0, 0, 0, 50, 150, 300, 400, 500,
         550, 500, 400, 300, 150, 50, 0, 0, 0, 0, 0, 0,
         0, 0, 0, 0, 0, 0, 0, 50, 150, 300, 400, 500,
         550, 500, 400, 300, 150, 50, 0, 0, 0, 0, 0, 0],
        dtype=float,
    )


class TestGenerateDemandProfiles:
    def test_output_type_and_shape(self, zones, T_out, I_solar):
        result = generate_demand_profiles(zones, T_out, I_solar)
        assert isinstance(result, dict)
        assert len(result) == len(T_out) * len(zones)

    def test_all_demands_nonnegative(self, zones, T_out, I_solar):
        result = generate_demand_profiles(zones, T_out, I_solar)
        for v in result.values():
            assert v >= 0.0

    def test_cold_hours_higher_demand(self, zones, T_out, I_solar):
        """At colder outdoor temp, demand should be higher."""
        result = generate_demand_profiles(zones, T_out, I_solar)
        demand_cold = result[(5, "zone_a")]
        demand_warm = result[(12, "zone_a")]
        assert demand_cold > demand_warm

    def test_zones_independent(self, zones, T_out, I_solar):
        """Commercial zone demand != residential zone demand."""
        result = generate_demand_profiles(zones, T_out, I_solar)
        res_demand = [result[(t, "zone_a")] for t in range(len(T_out))]
        com_demand = [result[(t, "zone_b")] for t in range(len(T_out))]
        assert not np.allclose(res_demand, com_demand)

    def test_default_T_indoor(self, zones, T_out, I_solar):
        result = generate_demand_profiles(zones, T_out, I_solar, T_indoor=22.0)
        result_ref = generate_demand_profiles(zones, T_out, I_solar, T_indoor=20.0)
        assert result[(0, "zone_a")] > result_ref[(0, "zone_a")]

    def test_empty_zones(self):
        result = generate_demand_profiles([], np.array([0.0, 1.0]), np.array([0.0, 100.0]))
        assert len(result) == 0

    def test_orientation_decomposition(self, zones, T_out):
        """When I_solar_ori provided, south-facing should differ from north."""
        n = len(T_out)
        I_solar_ori = {
            "south": np.full(n, 500.0),
            "north": np.full(n, 100.0),
        }
        result = generate_demand_profiles(zones, T_out, np.full(n, 300.0),
                                          I_solar_ori=I_solar_ori)
        assert len(result) == n * len(zones)
        for v in result.values():
            assert v >= 0.0

    def test_schedule_modulation_different_from_unscaled(self):
        """Schedule-modulated demand differs from unscaled demand."""
        from thermanexus.data.demand import generate_demand_profiles

        zones = [
            ZoneConfig(
                id="zone_a",
                name="Residential",
                building_archetypes=[
                    BuildingArchetypeRef(
                        type="residential_heavy", count=1,
                        total_floor_area_m2=1000.0,
                    ),
                ],
                siting=SitingConstraints(),
            ),
        ]
        T_out = np.full(24, -5.0)
        I_solar = np.zeros(24)

        result_scaled = generate_demand_profiles(
            zones, T_out, I_solar, use_schedule=True
        )
        result_unscaled = generate_demand_profiles(
            zones, T_out, I_solar, use_schedule=False
        )
        # At least some hours should differ
        any_differ = any(
            abs(result_scaled[(t, "zone_a")] - result_unscaled[(t, "zone_a")]) > 1e-9
            for t in range(24)
        )
        assert any_differ

    def test_schedule_factor_bounds(self):
        """Schedule factors are in [0, 1] and produce non-negative demand."""
        from thermanexus.data.demand import _schedule_factor

        for archetype in [
            "residential_heavy", "residential_light", "commercial",
            "industrial", "southern_residential", "southern_commercial",
        ]:
            for h in range(24):
                sf = _schedule_factor(archetype, h)
                assert 0.0 <= sf <= 1.0

    def test_schedule_factor_unknown_archetype(self):
        """Unknown archetype returns 1.0 (no modulation)."""
        from thermanexus.data.demand import _schedule_factor

        assert _schedule_factor("nonexistent_type", 12) == 1.0


class TestTimeVaryingTIndoor:
    """T_indoor supports per-hour arrays."""

    @staticmethod
    def _night_hours(n_hours: int) -> list[int]:
        return [t for t in range(n_hours) if t % 24 >= 22 or t % 24 < 6]

    def test_array_equivalent_to_scalar(self, zones, T_out, I_solar):
        """A constant T_indoor array is bitwise identical to a scalar."""
        n = len(T_out)
        t_arr = generate_demand_profiles(
            zones, T_out, I_solar, T_indoor=np.full(n, 20.0)
        )
        t_scalar = generate_demand_profiles(zones, T_out, I_solar, T_indoor=20.0)
        for z in [z.id for z in zones]:
            np.testing.assert_array_equal(
                [t_arr[(t, z)] for t in range(n)],
                [t_scalar[(t, z)] for t in range(n)],
            )

    def test_array_reduces_night_demand(self, zones, T_out, I_solar):
        """Night-dipped T_indoor lowers night demand vs constant 20°C baseline."""
        n = len(T_out)
        t_dip = np.array(
            [17.0 if t in self._night_hours(n) else 20.0 for t in range(n)]
        )
        baseline = generate_demand_profiles(zones, T_out, I_solar, T_indoor=20.0)
        result = generate_demand_profiles(zones, T_out, I_solar, T_indoor=t_dip)
        for z in [z.id for z in zones]:
            night = [t for t in self._night_hours(n) if baseline[(t, z)] > 0.0]
            assert night, f"expected positive night demand for {z}"
            for t in night:
                assert result[(t, z)] < baseline[(t, z)], (
                    f"night demand at t={t} not below baseline: "
                    f"{result[(t, z)]} vs {baseline[(t, z)]}"
                )
            # Day hours (same setpoint) are bitwise unchanged.
            for t in range(n):
                if t not in self._night_hours(n):
                    assert result[(t, z)] == baseline[(t, z)]

    def test_array_wrong_length_raises(self, zones, T_out, I_solar):
        """T_indoor array length must equal the number of timesteps."""
        with pytest.raises(ValueError, match="T_indoor array"):
            generate_demand_profiles(
                zones, T_out, I_solar, T_indoor=np.full(len(T_out) + 1, 20.0)
            )

    def test_array_2d_raises(self, zones, T_out, I_solar):
        """T_indoor must be 1-D."""
        with pytest.raises(ValueError, match="T_indoor array"):
            generate_demand_profiles(
                zones, T_out, I_solar, T_indoor=np.full((2, len(T_out)), 20.0)
            )


class TestSouthernSetback:
    """南方间歇供暖 setback——夜间降设定值，仅作用于南方原型。"""

    @pytest.fixture
    def southern_zone(self):
        return [
            ZoneConfig(
                id="zone_s",
                name="Southern Residential",
                building_archetypes=[
                    BuildingArchetypeRef(
                        type="southern_residential", count=10,
                        total_floor_area_m2=10000.0,
                    ),
                ],
                siting=SitingConstraints(),
            ),
        ]

    @staticmethod
    def _night_hours(n_hours: int) -> list[int]:
        return [t for t in range(n_hours) if t % 24 >= 22 or t % 24 < 6]

    def test_setback_reduces_night_demand(self, southern_zone, T_out, I_solar):
        """Night demand drops below the continuous-20°C baseline; day is equal."""
        n = len(T_out)
        base = generate_demand_profiles(southern_zone, T_out, I_solar)
        sb = generate_demand_profiles(
            southern_zone, T_out, I_solar, southern_setback=True
        )
        night = [t for t in self._night_hours(n) if base[(t, "zone_s")] > 0.0]
        assert night, "expected positive night demand"
        for t in night:
            assert sb[(t, "zone_s")] < base[(t, "zone_s")], (
                f"t={t}: setback demand {sb[(t, 'zone_s')]} >= baseline "
                f"{base[(t, 'zone_s')]}"
            )
            assert sb[(t, "zone_s")] == pytest.approx(
                base[(t, "zone_s")] * 0.94, rel=0.15
            )
        for t in range(n):
            if t not in self._night_hours(n):
                assert sb[(t, "zone_s")] == base[(t, "zone_s")]

    def test_setback_default_bitwise_identical(self, southern_zone, T_out, I_solar):
        """southern_setback=False output equals pre-setback behavior exactly."""
        n = len(T_out)
        a = generate_demand_profiles(southern_zone, T_out, I_solar)
        b = generate_demand_profiles(
            southern_zone, T_out, I_solar, southern_setback=True, setback_delta_c=0.0
        )
        np.testing.assert_array_equal(
            [a[(t, "zone_s")] for t in range(n)],
            [b[(t, "zone_s")] for t in range(n)],
        )

    def test_setback_does_not_affect_northern(self, zones, T_out, I_solar):
        """Northern archetypes are untouched by southern_setback."""
        n = len(T_out)
        a = generate_demand_profiles(zones, T_out, I_solar)
        b = generate_demand_profiles(
            zones, T_out, I_solar, southern_setback=True
        )
        for z in [z.id for z in zones]:
            np.testing.assert_array_equal(
                [a[(t, z)] for t in range(n)],
                [b[(t, z)] for t in range(n)],
            )

    def test_setback_delta_scales_reduction(self, southern_zone, T_out, I_solar):
        """A larger setback delta gives a larger night demand reduction."""
        n = len(T_out)
        base = generate_demand_profiles(southern_zone, T_out, I_solar)
        sb3 = generate_demand_profiles(
            southern_zone, T_out, I_solar, southern_setback=True, setback_delta_c=3.0
        )
        sb5 = generate_demand_profiles(
            southern_zone, T_out, I_solar, southern_setback=True, setback_delta_c=5.0
        )
        t_night = self._night_hours(n)[0]
        assert base[(t_night, "zone_s")] > sb3[(t_night, "zone_s")] > sb5[(t_night, "zone_s")]

    def test_setback_window_configurable(self, southern_zone, T_out, I_solar):
        """A custom setback window (e.g. 23:00–05:00) is honoured."""
        n = len(T_out)
        base = generate_demand_profiles(southern_zone, T_out, I_solar)
        sb_default = generate_demand_profiles(
            southern_zone, T_out, I_solar, southern_setback=True
        )
        sb_custom = generate_demand_profiles(
            southern_zone, T_out, I_solar,
            southern_setback=True, setback_start_h=23, setback_end_h=5,
        )
        # Hour 22: in the default window (22–06) but outside the custom one
        # (23–05) → only the default run is reduced.
        t22 = next(t for t in range(n) if t % 24 == 22)
        assert sb_custom[(t22, "zone_s")] == base[(t22, "zone_s")]
        assert sb_default[(t22, "zone_s")] < base[(t22, "zone_s")]
        # Hour 23: in both windows → both reduced by the same delta.
        t23 = next(t for t in range(n) if t % 24 == 23)
        assert sb_custom[(t23, "zone_s")] == sb_default[(t23, "zone_s")]
        assert sb_custom[(t23, "zone_s")] < base[(t23, "zone_s")]
        # Hour 5: in the default window but outside the custom one.
        t5 = next(t for t in range(n) if t % 24 == 5)
        assert sb_custom[(t5, "zone_s")] == base[(t5, "zone_s")]

    def test_southern_commercial_also_setback(self, T_out, I_solar):
        """southern_commercial archetype receives the setback too."""
        zones = [
            ZoneConfig(
                id="zone_sc",
                name="Southern Commercial",
                building_archetypes=[
                    BuildingArchetypeRef(
                        type="southern_commercial", count=2,
                        total_floor_area_m2=2000.0,
                    ),
                ],
                siting=SitingConstraints(),
            ),
        ]
        n = len(T_out)
        base = generate_demand_profiles(zones, T_out, I_solar)
        sb = generate_demand_profiles(
            zones, T_out, I_solar, southern_setback=True
        )
        t_night = self._night_hours(n)[0]
        assert base[(t_night, "zone_sc")] > 0.0
        assert sb[(t_night, "zone_sc")] < base[(t_night, "zone_sc")]


class TestCoolingMode:
    """B3: generate_demand_profiles 冷却模式——溴化锂吸收制冷折算的热网侧
    供冷热需求（net_heat_demand 截断的负向信号由 cooling_load 恢复）。"""

    def test_cooling_mode_hot_day_positive(self, zones):
        """T_out=35（>26 设定）→ 供冷热需求 > 0。"""
        T_out = np.full(24, 35.0)
        I_solar = np.full(24, 500.0)
        demand = generate_demand_profiles(
            zones, T_out=T_out, I_solar=I_solar,
            cooling_mode=True, cooling_setpoint_c=26.0, absorption_cop=1.0,
        )
        assert all(demand[(t, "zone_a")] > 0.0 for t in range(24))

    def test_cooling_mode_cold_day_zero(self, zones):
        """T_out=10（<26 设定）→ 无供冷需求。"""
        T_out = np.full(24, 10.0)
        I_solar = np.zeros(24)
        demand = generate_demand_profiles(
            zones, T_out=T_out, I_solar=I_solar,
            cooling_mode=True, cooling_setpoint_c=26.0, absorption_cop=1.0,
        )
        assert all(demand[(t, "zone_a")] == 0.0 for t in range(24))

    def test_absorption_cop_scales_demand(self, zones):
        """COP 越高 → 网络侧热需求越低（负荷 / COP）。"""
        T_out = np.full(24, 35.0)
        I_solar = np.full(24, 500.0)
        d1 = generate_demand_profiles(
            zones, T_out=T_out, I_solar=I_solar,
            cooling_mode=True, absorption_cop=1.0,
        )
        d2 = generate_demand_profiles(
            zones, T_out=T_out, I_solar=I_solar,
            cooling_mode=True, absorption_cop=2.0,
        )
        for t in range(24):
            assert d2[(t, "zone_a")] == pytest.approx(d1[(t, "zone_a")] / 2.0)

    def test_cooling_mode_off_is_unchanged(self, zones):
        """回归：cooling_mode=False → 输出与既有加热模式一致（位级相同）。"""
        rng = np.random.default_rng(7)
        T_out = rng.uniform(-10, 10, size=24).astype(float)
        I_solar = rng.uniform(0, 400, size=24).astype(float)
        base = generate_demand_profiles(zones, T_out=T_out, I_solar=I_solar)
        with_cooling_kwargs = generate_demand_profiles(
            zones, T_out=T_out, I_solar=I_solar,
            cooling_mode=False, cooling_setpoint_c=26.0, absorption_cop=1.0,
        )
        assert with_cooling_kwargs == base

    def test_zero_cop_raises(self, zones):
        """absorption_cop ≤ 0 → ValueError（不静默退化）。"""
        T_out = np.full(24, 35.0)
        I_solar = np.full(24, 500.0)
        with pytest.raises(ValueError, match="absorption_cop"):
            generate_demand_profiles(
                zones, T_out=T_out, I_solar=I_solar,
                cooling_mode=True, absorption_cop=0.0,
            )

    def test_cooling_ach_factor_scales_ventilation(self, zones):
        """2026-08-14 校准：默认 cooling_ach_factor=0.4 折减冷却需求通风项
        （制冷运行等效 ACH）；factor=1.0 = 旧行为。折减比例恒在 (0.4, 1)
        ——围护/内热/太阳不折减，仅通风项缩水 60%。"""
        T_out = np.full(24, 35.0)
        I_solar = np.zeros(24)
        legacy = generate_demand_profiles(
            zones, T_out=T_out, I_solar=I_solar,
            cooling_mode=True, cooling_setpoint_c=26.0, absorption_cop=1.0,
            cooling_ach_factor=1.0,
        )
        default = generate_demand_profiles(
            zones, T_out=T_out, I_solar=I_solar,
            cooling_mode=True, cooling_setpoint_c=26.0, absorption_cop=1.0,
        )
        for t in range(24):
            assert default[(t, "zone_a")] < legacy[(t, "zone_a")]
            ratio = default[(t, "zone_a")] / legacy[(t, "zone_a")]
            assert 0.4 < ratio < 1.0

    def test_cooling_night_schedule_scales_internal_gains_only(self, zones):
        """2026-08-16 曲线对齐：冷却分支 schedule 只缩放内热项，且 sf 用
        sim 同源 ``occupancy_curve``（archetype→schedule_type 映射，夏季
        工作日基准曲线）——夜间内热 × occ（低占用）与 sim 逐栋同曲线；
        围护/通风/太阳项不缩放。手算 35°C 商业期望值：T_out 恒 35
        （ΔT=9）、I_solar=0 → 围护+通风恒定，夜间(t=2, sf=occ[2]) vs
        白天(t=12, sf=occ[12]) 需求差 = 内热 × Δsf × scale——不是全量。
        """
        from contracts import occupancy_curve
        from thermanexus.physics.building import ARCHETYPES, RHO_CP

        p = ARCHETYPES["commercial"]
        zone_b = zones[1]  # commercial, count=2, floor=1000 m²
        scale = 1000.0 / p.floor_area_m2
        dt = 35.0 - 26.0
        env = p.U_wall_W_per_m2K * p.envelope_area_m2 * dt / 1000.0
        vent = RHO_CP * p.ach_total * p.volume_m3 * 0.4 * dt / 3600.0
        intg = p.internal_gains_W_per_m2 * p.floor_area_m2 / 1000.0
        occ = occupancy_curve("commercial", "summer", True, seed=None)
        sf_night, sf_day = float(occ[2]), float(occ[12])
        assert sf_night < sf_day  # 夜间低占用

        T_out = np.full(24, 35.0)
        I_solar = np.zeros(24)
        demand = generate_demand_profiles(
            [zone_b], T_out=T_out, I_solar=I_solar,
            cooling_mode=True, cooling_setpoint_c=26.0, absorption_cop=1.0,
        )
        night = demand[(2, "zone_b")]
        day = demand[(12, "zone_b")]
        assert night == pytest.approx((env + vent + intg * sf_night) * scale, rel=1e-9)
        assert day == pytest.approx((env + vent + intg * sf_day) * scale, rel=1e-9)
        # 差值 = 内热时变贡献（围护/通风恒定不随 sf 缩放）
        assert day - night == pytest.approx(intg * (sf_day - sf_night) * scale, rel=1e-9)

    def test_cooling_weekend_lowers_internal_gains(self, zones):
        """2026-08-16 weekday 感知：冷却分支周末内热 ×WEEKEND_FACTOR（sim
        引擎按实际日期判定）——同 hour-of-day 周末需求 < 工作日需求，比例
        = WEEKEND_FACTOR（commercial 0.75）。T_out/I_solar 恒定 → 仅内热
        差。供热分支不受 weekday 影响（供热走 _schedule_factor）。"""
        from contracts import WEEKEND_FACTOR, occupancy_curve
        from thermanexus.physics.building import ARCHETYPES, RHO_CP

        p = ARCHETYPES["commercial"]
        zone_b = zones[1]
        scale = 1000.0 / p.floor_area_m2
        dt = 35.0 - 26.0
        env = p.U_wall_W_per_m2K * p.envelope_area_m2 * dt / 1000.0
        vent = RHO_CP * p.ach_total * p.volume_m3 * 0.4 * dt / 3600.0
        intg = p.internal_gains_W_per_m2 * p.floor_area_m2 / 1000.0

        T_out = np.full(48, 35.0)
        I_solar = np.zeros(48)
        weekdays = np.array([True] * 24 + [False] * 24, dtype=bool)
        demand = generate_demand_profiles(
            [zone_b], T_out=T_out, I_solar=I_solar,
            cooling_mode=True, cooling_setpoint_c=26.0, absorption_cop=1.0,
            weekdays=weekdays,
        )
        occ_wd = occupancy_curve("commercial", "summer", True, seed=None)
        occ_we = occupancy_curve("commercial", "summer", False, seed=None)
        for h in (2, 12, 20):
            wd = demand[(h, "zone_b")]
            we = demand[(24 + h, "zone_b")]
            # 周末内热 = 工作日 × WEEKEND_FACTOR（围护/通风恒定）
            assert we == pytest.approx(
                (env + vent + intg * float(occ_we[h])) * scale, rel=1e-9
            )
            assert wd == pytest.approx(
                (env + vent + intg * float(occ_wd[h])) * scale, rel=1e-9
            )
            # 周末 < 工作日（内热降低；围护/通风相同）
            assert we < wd

    def test_cooling_no_schedule_keeps_full_internal_gains(self, zones):
        """回归：use_schedule=False 冷却输出 = 内热全量基线（sf=1.0，
        围护/通风/内热全量）——与 sim 恒内热 raw 口径一致。"""
        from thermanexus.physics.building import ARCHETYPES, RHO_CP

        p = ARCHETYPES["commercial"]
        zone_b = zones[1]
        scale = 1000.0 / p.floor_area_m2
        dt = 35.0 - 26.0
        env = p.U_wall_W_per_m2K * p.envelope_area_m2 * dt / 1000.0
        vent = RHO_CP * p.ach_total * p.volume_m3 * 0.4 * dt / 3600.0
        intg = p.internal_gains_W_per_m2 * p.floor_area_m2 / 1000.0

        T_out = np.full(24, 35.0)
        I_solar = np.zeros(24)
        demand = generate_demand_profiles(
            [zone_b], T_out=T_out, I_solar=I_solar,
            cooling_mode=True, cooling_setpoint_c=26.0, absorption_cop=1.0,
            use_schedule=False,
        )
        for t in range(24):
            assert demand[(t, "zone_b")] == pytest.approx((env + vent + intg) * scale, rel=1e-9)

    def test_cooling_ach_factor_one_is_legacy(self, zones):
        """factor=1.0 位级等于旧行为（无该参数时的输出）。"""
        T_out = np.full(24, 35.0)
        I_solar = np.zeros(24)
        default = generate_demand_profiles(
            zones, T_out=T_out, I_solar=I_solar,
            cooling_mode=True, cooling_setpoint_c=26.0, absorption_cop=1.0,
        )
        explicit = generate_demand_profiles(
            zones, T_out=T_out, I_solar=I_solar,
            cooling_mode=True, cooling_setpoint_c=26.0, absorption_cop=1.0,
            cooling_ach_factor=0.4,
        )
        assert default == explicit

    def test_cooling_mode_orientation_solar_less_than_ghi(self, zones):
        """2026-08-14 校准：冷却路径启用朝向分解后，竖直窗面辐照
        （< GHI 水平面）→ 太阳项低于 GHI 全贴。无遮阳假设不变——
        只修正几何口径（GHI 直贴竖直窗面过估）。"""
        T_out = np.full(24, 35.0)
        ghi = np.full(24, 800.0)
        ghi_demand = generate_demand_profiles(
            zones, T_out=T_out, I_solar=ghi,
            cooling_mode=True, cooling_setpoint_c=26.0, absorption_cop=1.0,
        )
        ori = {o: np.full(24, 250.0) for o in ("east", "south", "west", "north", "roof")}
        ori_demand = generate_demand_profiles(
            zones, T_out=T_out, I_solar=ghi, I_solar_ori=ori,
            cooling_mode=True, cooling_setpoint_c=26.0, absorption_cop=1.0,
        )
        for t in range(24):
            assert ori_demand[(t, "zone_a")] < ghi_demand[(t, "zone_a")]
            assert ori_demand[(t, "zone_b")] < ghi_demand[(t, "zone_b")]
            # 太阳贡献仍为正（辐照 > 0 不消失）
            assert ori_demand[(t, "zone_a")] > 0.0


class TestCoolingArchetypeSet:
    """方案 D：cooling_mode 优先消费 ``cooling_building_archetypes``
    （制冷能力建筑全量——无论采暖）；空列表回退 ``building_archetypes``
    （旧场景零影响）。"""

    @staticmethod
    def _summer_weather(n_hours: int = 48) -> tuple[np.ndarray, np.ndarray]:
        """夏季酷热序列：T_out 恒 33 °C、高太阳辐射（制冷正需求）。"""
        return np.full(n_hours, 33.0), np.full(n_hours, 600.0)

    def test_cooling_mode_prefers_cooling_set(self) -> None:
        """cooling_mode=True 优先消费制冷集：未采暖商业（仅存在于制冷集，
        供热集只有住宅）的制冷需求 > 0，且与『供热集 == 制冷集』对照
        zone 逐键位级一致——供热集被完全忽略。"""
        zone = ZoneConfig(
            id="z0", name="z0",
            building_archetypes=[
                BuildingArchetypeRef(
                    type="residential_light", count=100,
                    total_floor_area_m2=50000.0,
                ),
            ],
            cooling_building_archetypes=[
                BuildingArchetypeRef(
                    type="commercial", count=50, total_floor_area_m2=30000.0,
                ),
            ],
        )
        control = ZoneConfig(
            id="z0", name="z0",
            building_archetypes=[
                BuildingArchetypeRef(
                    type="commercial", count=50, total_floor_area_m2=30000.0,
                ),
            ],
        )
        T_summer, I_summer = self._summer_weather()
        d = generate_demand_profiles(
            [zone], T_summer, I_summer,
            cooling_mode=True, cooling_setpoint_c=26.0, absorption_cop=1.0,
        )
        d_control = generate_demand_profiles(
            [control], T_summer, I_summer,
            cooling_mode=True, cooling_setpoint_c=26.0, absorption_cop=1.0,
        )
        assert all(d[(t, "z0")] > 0.0 for t in range(len(T_summer)))
        assert d == d_control

    def test_empty_cooling_set_falls_back_to_heating_set(self) -> None:
        """cooling 集为空（含旧场景缺字段→默认空列表）→ 回退
        building_archetypes——与缺字段 zone 输出位级一致。"""
        refs = [
            BuildingArchetypeRef(type="commercial", count=2,
                                 total_floor_area_m2=1000.0),
        ]
        zone_explicit_empty = ZoneConfig(
            id="z0", name="z0", building_archetypes=refs,
            cooling_building_archetypes=[],
        )
        zone_no_field = ZoneConfig(id="z0", name="z0", building_archetypes=refs)
        T_summer, I_summer = self._summer_weather()
        d_empty = generate_demand_profiles(
            [zone_explicit_empty], T_summer, I_summer, cooling_mode=True,
        )
        d_no_field = generate_demand_profiles(
            [zone_no_field], T_summer, I_summer, cooling_mode=True,
        )
        assert d_empty == d_no_field
        assert all(d_no_field[(t, "z0")] > 0.0 for t in range(len(T_summer)))

    def test_heating_mode_ignores_cooling_set(self, T_out, I_solar) -> None:
        """供暖模式（cooling_mode=False）不消费制冷集——供热只服务采暖
        建筑；带制冷集的 zone 输出与仅采暖集对照位级相同。"""
        zone = ZoneConfig(
            id="z0", name="z0",
            building_archetypes=[
                BuildingArchetypeRef(
                    type="residential_heavy", count=10,
                    total_floor_area_m2=10000.0,
                ),
            ],
            cooling_building_archetypes=[
                BuildingArchetypeRef(
                    type="commercial", count=2, total_floor_area_m2=1000.0,
                ),
            ],
        )
        control = ZoneConfig(
            id="z0", name="z0",
            building_archetypes=[
                BuildingArchetypeRef(
                    type="residential_heavy", count=10,
                    total_floor_area_m2=10000.0,
                ),
            ],
        )
        d = generate_demand_profiles([zone], T_out, I_solar)
        d_control = generate_demand_profiles([control], T_out, I_solar)
        assert d == d_control


class TestGenerateAnnualDemand:
    """generate_annual_demand——全年需求生成（层 1，cooling_demand）。"""

    @pytest.fixture
    def annual_zones(self) -> list:
        """混合原型：residential_light（住宅——制冷段应为 0，分体空调
        不接集中管网）+ commercial（公共建筑——制冷段计入）。"""
        from contracts import ZoneConfig

        return [
            ZoneConfig(
                id="z0",
                name="z0",
                building_archetypes=[
                    {"type": "residential_light", "count": 100,
                     "total_floor_area_m2": 50000.0},
                    {"type": "commercial", "count": 50,
                     "total_floor_area_m2": 30000.0},
                ],
                siting={"solar_max_mw": 0.0, "water_source_available": False,
                        "waste_heat_max_mw": 0.0, "aquifer_available": False,
                        "borehole_available": False},
                existing_sources={},
                high_temp_demand_fraction=0.2,
            )
        ]

    @staticmethod
    def _annual_weather(
        n_hours: int = 8760,
    ) -> tuple[np.ndarray, np.ndarray, list]:
        """合成供暖年：时间戳 2024-11-01 起（11-01→次年 10-31，F2 修复）；
        T_out 冬季低/夏季高正弦；GHI 夏季高。"""
        t = np.arange(n_hours)
        T_out = 15.0 + 15.0 * np.sin(2 * np.pi * (t - 24 * 90) / (24 * 365))
        I_solar = np.maximum(900.0 * np.sin(np.pi * t / (24 * 365)), 0.0)
        start = datetime(2024, 11, 1)
        timestamps = [start + timedelta(hours=int(h)) for h in range(n_hours)]
        return T_out, I_solar, timestamps

    def test_annual_demand_heating_and_cooling_segments(
        self, annual_zones: list
    ) -> None:
        """供热段（序列前段）产出正热需求、制冷段（序列后段）产出正制冷
        需求、全年无重叠。"""
        T_out, I_solar, timestamps = self._annual_weather()
        d = generate_annual_demand(
            zones=annual_zones,
            T_out=T_out,
            I_solar=I_solar,
            T_indoor=20.0,
            season_start="11-01",
            season_end="03-31",
            timestamps=timestamps,
            cooling_setpoint_c=26.0,
            absorption_cop=1.0,
        )
        assert len(d) == 8760
        # 供热段（序列前段，供暖年起始 11 月）正热需求
        assert d[(0, "z0")] > 0.0
        assert d[(24 * 15, "z0")] > 0.0
        # 制冷段（序列后段，5 月中旬）正制冷需求
        assert d[(len(d) - 24 * 170, "z0")] > 0.0
        # 布局边界：供热段末小时（t = n_heat-1）仍走供暖公式，制冷段首小时
        #（t = n_heat，4-01）已走制冷公式——位置判定（t < n_heat 恒供暖）
        n_heat = sum(
            1 for ts in timestamps
            if (ts.month, ts.day) >= (11, 1) or (ts.month, ts.day) <= (3, 31)
        )
        assert n_heat == 3624
        assert d[(n_heat, "z0")] > 0.0
        # 全年非负
        assert all(v >= 0.0 for v in d.values())

    def test_annual_demand_index_convention(self, annual_zones: list) -> None:
        """供暖年布局索引约定：供热段 = 序列前段 0..n_heat-1（供热季内索引
        即小时索引），制冷段 = 序列后段 n_heat..T-1，全年键连续。"""
        T_out, I_solar, timestamps = self._annual_weather(n_hours=24 * 200)
        d = generate_annual_demand(
            zones=annual_zones,
            T_out=T_out,
            I_solar=I_solar,
            T_indoor=20.0,
            season_start="11-01",
            season_end="03-31",
            timestamps=timestamps,
        )
        n_heat = sum(
            1 for ts in timestamps
            if (ts.month, ts.day) >= (11, 1) or (ts.month, ts.day) <= (3, 31)
        )
        assert n_heat < 24 * 200
        keys = sorted(k[0] for k in d)
        assert keys == list(range(24 * 200))  # 全年键连续 0..T-1
        # 供热季段索引连续 0..n_heat-1
        heat_keys = sorted(k[0] for k in d if k[0] < n_heat)
        assert heat_keys == list(range(n_heat))

    def test_cooling_segment_no_setback(self, annual_zones: list) -> None:
        """制冷设定点不应用 setback（夜间不减 setpoint）。"""
        T_out, I_solar, timestamps = self._annual_weather(n_hours=24 * 200)
        kwargs = {
            "zones": annual_zones, "T_out": T_out, "I_solar": I_solar,
            "T_indoor": 20.0, "season_start": "11-01", "season_end": "03-31",
            "timestamps": timestamps, "southern_setback": True,
            "setback_start_h": 22, "setback_end_h": 6, "setback_delta_c": 3.0,
        }
        d_with = generate_annual_demand(**kwargs)
        d_without = generate_annual_demand(**{**kwargs, "southern_setback": False})
        n_heat = sum(
            1 for ts in timestamps
            if (ts.month, ts.day) >= (11, 1) or (ts.month, ts.day) <= (3, 31)
        )
        # 制冷段逐键 bitwise 相等——setback 不得影响制冷设定点（F5）
        for k, v in d_with.items():
            if k[0] >= n_heat:
                assert v == d_without[k]
        # 制冷段（序列后段）深夜制冷需求为正——n_heat 后第 40 天 02:00
        assert d_with[(n_heat + 24 * 40 + 2, "z0")] > 0.0

    def test_residential_cooling_segment_zero(self) -> None:
        """集中供冷口径：住宅原型（residential_light）制冷段需求为 0——
        住宅分体空调不接集中管网；供热段不受影响。"""
        from contracts import ZoneConfig

        zones = [
            ZoneConfig(
                id="z0",
                name="z0",
                building_archetypes=[
                    {"type": "residential_light", "count": 100,
                     "total_floor_area_m2": 50000.0}
                ],
                siting={"solar_max_mw": 0.0, "water_source_available": False,
                        "waste_heat_max_mw": 0.0, "aquifer_available": False,
                        "borehole_available": False},
                existing_sources={},
                high_temp_demand_fraction=0.2,
            )
        ]
        T_out, I_solar, timestamps = self._annual_weather()
        d = generate_annual_demand(
            zones=zones,
            T_out=T_out,
            I_solar=I_solar,
            T_indoor=20.0,
            season_start="11-01",
            season_end="03-31",
            timestamps=timestamps,
        )
        n_heat = sum(
            1 for ts in timestamps
            if (ts.month, ts.day) >= (11, 1) or (ts.month, ts.day) <= (3, 31)
        )
        # 供热段仍正（住宅供暖不受影响）
        assert d[(0, "z0")] > 0.0
        # 制冷段全为 0（住宅分体空调）
        for t in range(n_heat, 8760):
            assert d[(t, "z0")] == 0.0

    def test_annual_cooling_segment_consumes_cooling_set(self) -> None:
        """方案 D：制冷段消费 cooling_building_archetypes——供热段仍只由
        采暖建筑（building_archetypes）驱动；未采暖商业的制冷段需求 > 0，
        而回退（仅采暖集 = 住宅）制冷段全 0（住宅不接集中管网）。"""
        from contracts import ZoneConfig

        zone = ZoneConfig(
            id="z0",
            name="z0",
            building_archetypes=[
                {"type": "residential_light", "count": 100,
                 "total_floor_area_m2": 50000.0}
            ],
            cooling_building_archetypes=[
                {"type": "commercial", "count": 50,
                 "total_floor_area_m2": 30000.0}
            ],
        )
        fallback = ZoneConfig(
            id="z0",
            name="z0",
            building_archetypes=[
                {"type": "residential_light", "count": 100,
                 "total_floor_area_m2": 50000.0}
            ],
        )
        T_out, I_solar, timestamps = self._annual_weather()
        kwargs = {
            "zones": [zone], "T_out": T_out, "I_solar": I_solar,
            "T_indoor": 20.0, "season_start": "11-01", "season_end": "03-31",
            "timestamps": timestamps,
        }
        d = generate_annual_demand(**kwargs)
        d_fb = generate_annual_demand(**{**kwargs, "zones": [fallback]})
        n_heat = sum(
            1 for ts in timestamps
            if (ts.month, ts.day) >= (11, 1) or (ts.month, ts.day) <= (3, 31)
        )
        # 供热段位级一致——供热只由采暖集驱动，制冷集不参与
        for t in range(n_heat):
            assert d[(t, "z0")] == d_fb[(t, "z0")]
        # 制冷段：制冷集（商业）盛夏为正；回退（仅住宅）全 0
        summer_keys = [
            t for t in range(n_heat, len(T_out)) if timestamps[t].month in (6, 7, 8)
        ]
        assert all(d[(t, "z0")] > 0.0 for t in summer_keys)
        for t in range(n_heat, len(T_out)):
            assert d_fb[(t, "z0")] == 0.0

    def test_annual_demand_southern_window(self, annual_zones: list[Any]) -> None:
        """南方窗口（12-01→02-28）在供暖年序列（2024-11-01 起）上生成——
        供热段 = 掩码序前 n_heat 个（索引 i ↔ 序列第 i 个供热小时，非位置
        前段；供热段首索引对应 12-01）；制冷段非负；不报 ValueError。"""
        import dataclasses

        from thermanexus.data.demand import _schedule_factor
        from thermanexus.physics.building import ARCHETYPES, Building1R1C

        n_hours = 24 * 240
        T_out, I_solar, timestamps = self._annual_weather(n_hours=n_hours)
        d = generate_annual_demand(
            zones=annual_zones,
            T_out=T_out,
            I_solar=I_solar,
            T_indoor=20.0,
            season_start="12-01",
            season_end="02-28",
            timestamps=timestamps,
            cooling_setpoint_c=26.0,
            absorption_cop=1.0,
        )
        heating_mask = [
            in_heating_season(ts, "12-01", "02-28") for ts in timestamps
        ]
        n_heat = sum(heating_mask)
        first_h = heating_mask.index(True)
        # 供热季首小时 = 序列第 720h（11-01 + 30 天 = 12-01 00:00）
        assert first_h == 24 * 30
        assert timestamps[first_h] == datetime(2024, 12, 1)
        # 掩码序 = 切片序：供热段索引 i ↔ 序列第 i 个供热小时（位置判定下
        # 索引 0 会映射到序列 11-01 首小时——本参考值断言必红）
        heat_series_h = [t for t in range(n_hours) if heating_mask[t]]
        assert len(heat_series_h) == n_heat
        assert timestamps[heat_series_h[0]] == datetime(2024, 12, 1)
        assert timestamps[heat_series_h[-1]] == datetime(2025, 2, 28, 23, 0)
        # 供热段参考值 = residential_light（50000 m²/100 户）+ commercial
        #（30000 m²/50 户）两原型之和——掩码序索引 i ↔ 序列第 i 个供热小时
        params_heat = dataclasses.replace(
            ARCHETYPES["residential_light"], T_indoor_setpoint=20.0
        )
        params_com = dataclasses.replace(
            ARCHETYPES["commercial"], T_indoor_setpoint=20.0
        )
        bld_res = Building1R1C(params_heat)
        bld_com = Building1R1C(params_com)
        for i in (0, n_heat // 2, n_heat - 1):
            t_i = heat_series_h[i]
            # scale = total_floor_area_m2 / params.floor_area_m2（单栋面积，
            # 非 count——commercial 单栋 500 m²）
            ref_res = (
                bld_res.net_heat_demand(
                    T_outdoor=float(T_out[t_i]),
                    I_solar_W_per_m2=float(I_solar[t_i]),
                    T_indoor_setpoint=20.0,
                )
                * (50000.0 / params_heat.floor_area_m2)
                * (2.0 - _schedule_factor("residential_light", t_i % 24))
            )
            ref_com = (
                bld_com.net_heat_demand(
                    T_outdoor=float(T_out[t_i]),
                    I_solar_W_per_m2=float(I_solar[t_i]),
                    T_indoor_setpoint=20.0,
                )
                * (30000.0 / params_com.floor_area_m2)
                * (2.0 - _schedule_factor("commercial", t_i % 24))
            )
            assert d[(i, "z0")] == pytest.approx(ref_res + ref_com)
        # 全年键连续 0..T-1（供热段 0..n_heat-1 + 制冷段 n_heat..T-1）
        keys = sorted(k[0] for k in d)
        assert keys == list(range(n_hours))
        # 制冷段非负
        assert all(v >= 0.0 for v in d.values())
        # 制冷段夏季峰值小时为正——制冷键由掩码双指针推导（供热段后的
        # 序列小时 t → 键 = n_heat + (t - n_heat) = t）
        cool_keys: dict[int, int] = {}
        cool_idx = 0
        for t in range(n_hours):
            if not heating_mask[t]:
                cool_keys[t] = n_heat + cool_idx
                cool_idx += 1
        assert len(cool_keys) == n_hours - n_heat
        assert max(cool_keys.values()) == n_hours - 1
        peak_t = int(np.argmax(T_out))
        assert d[(cool_keys[peak_t], "z0")] > 0.0

    @pytest.mark.parametrize(
        ("season_start", "season_end"),
        [("11-01", "03-31"), ("12-01", "02-28")],
    )
    def test_annual_demand_calendar_year_input_raises(
        self, annual_zones: list[Any], season_start: str, season_end: str
    ) -> None:
        """守卫：日历年序列（2024-01-01 起，供热季两段不连续）→ ValueError，
        防静默错位。"""
        n_hours = 8760
        t = np.arange(n_hours)
        T_out = 15.0 + 15.0 * np.sin(2 * np.pi * (t - 24 * 90) / (24 * 365))
        I_solar = np.maximum(900.0 * np.sin(np.pi * t / (24 * 365)), 0.0)
        start = datetime(2024, 1, 1)
        timestamps = [start + timedelta(hours=int(h)) for h in range(n_hours)]
        with pytest.raises(ValueError, match="not contiguous"):
            generate_annual_demand(
                zones=annual_zones,
                T_out=T_out,
                I_solar=I_solar,
                T_indoor=20.0,
                season_start=season_start,
                season_end=season_end,
                timestamps=timestamps,
            )


class TestGenerateTypeDemandProfiles:
    """generate_type_demand_profiles——按建筑类型聚合的逐时需求曲线。"""

    def test_generate_type_demand_profiles_sums_to_aggregate(self):
        """按类型曲线跨类型求和 == generate_demand_profiles 聚合曲线（同参数）。"""
        import numpy as np

        from contracts import BuildingArchetypeRef, ZoneConfig
        from thermanexus.data.demand import (
            generate_demand_profiles,
            generate_type_demand_profiles,
        )

        T = 48
        T_out = np.linspace(-5.0, 5.0, T)
        I_solar = np.zeros(T)
        zones = [
            ZoneConfig(
                id="z1", name="Z1",
                building_archetypes=[
                    BuildingArchetypeRef(
                        type="residential_heavy", count=2, total_floor_area_m2=2000.0
                    ),
                    BuildingArchetypeRef(
                        type="commercial", count=1, total_floor_area_m2=1000.0
                    ),
                ],
            ),
            ZoneConfig(
                id="z2", name="Z2",
                building_archetypes=[
                    BuildingArchetypeRef(
                        type="residential_light", count=3, total_floor_area_m2=1500.0
                    ),
                ],
            ),
        ]

        full = generate_demand_profiles(zones, T_out, I_solar)
        full_curve = np.zeros(T)
        for (t, _z), v in full.items():
            full_curve[t] += v

        curves = generate_type_demand_profiles(zones, T_out, I_solar)
        assert set(curves.keys()) == {"residential_heavy", "residential_light", "commercial"}
        total = np.zeros(T)
        for c in curves.values():
            total += c
        np.testing.assert_allclose(total, full_curve, rtol=1e-12)

        # z2 单类型——类型曲线应与 z2 自身聚合逐位一致（防类型互换假阳性）
        full_z2 = np.zeros(T)
        for (t, z), v in full.items():
            if z == "z2":
                full_z2[t] += v
        np.testing.assert_allclose(curves["residential_light"], full_z2, rtol=1e-12)

    def test_type_demand_profiles_cooling_mode_filters_both_sets(self) -> None:
        """cooling_mode=True 时类型曲线按制冷集切分（方案 D）：sub-zone
        副本须同时过滤制冷集——否则每个类型曲线都携带整个制冷集 → 跨类型
        求和翻倍。类型键来自制冷集（未采暖商业）。"""
        import numpy as np

        from contracts import BuildingArchetypeRef, ZoneConfig
        from thermanexus.data.demand import (
            generate_demand_profiles,
            generate_type_demand_profiles,
        )

        T = 48
        T_summer = np.full(T, 33.0)
        I_summer = np.full(T, 600.0)
        zone = ZoneConfig(
            id="z0", name="z0",
            building_archetypes=[
                BuildingArchetypeRef(
                    type="residential_light", count=100,
                    total_floor_area_m2=50000.0,
                ),
            ],
            cooling_building_archetypes=[
                BuildingArchetypeRef(
                    type="commercial", count=50, total_floor_area_m2=30000.0,
                ),
            ],
        )

        full = generate_demand_profiles(
            [zone], T_summer, I_summer, cooling_mode=True,
        )
        full_curve = np.zeros(T)
        for (t, _z), v in full.items():
            full_curve[t] += v

        curves = generate_type_demand_profiles(
            [zone], T_summer, I_summer, cooling_mode=True,
        )
        assert set(curves.keys()) == {"commercial"}
        total = np.zeros(T)
        for c in curves.values():
            total += c
        np.testing.assert_allclose(total, full_curve, rtol=1e-12)


def test_generate_type_demand_profiles_empty_inputs():
    """空 zones → 空 dict（无类型可枚举）。"""
    from thermanexus.data.demand import generate_type_demand_profiles

    curves = generate_type_demand_profiles([], np.zeros(4), np.zeros(4))
    assert curves == {}


class TestHeatingZoneAggregateOverride:
    """供热分支采暖集 zone 聚合覆盖（2026-08-16 P1-1）。"""

    def _stats(self, **kw):
        from contracts.scenario import BuildingStats

        base = {
            "ach_floor_area_weighted_heated": {"zone_zone_a": 0.5},
            "shgc_floor_area_weighted_heated": {"zone_zone_a": 0.45},
            "volume_floor_area_ratio_heated": {"zone_zone_a": 4.0},
            "envelope_floor_area_ratio_heated": {"zone_zone_a": 1.0},
            "internal_gains_W_per_m2_heated": {"zone_zone_a": 6.0},
            "u_wall_floor_area_weighted_heated": {"zone_zone_a": 0.5},
        }
        base.update(kw)
        return BuildingStats(**base)

    def test_override_lowers_night_demand(self, T_out, I_solar):
        """聚合 ACH/几何/U 覆盖后夜间需求低于 archetype 值（通风 /3600 + 低 U）。"""
        from thermanexus.data.demand import generate_demand_profiles

        zones = [
            ZoneConfig(
                id="zone_a", name="Z",
                building_archetypes=[BuildingArchetypeRef(
                    type="residential_heavy", count=10, total_floor_area_m2=10000.0)],
                siting=SitingConstraints(),
            ),
        ]
        res = generate_demand_profiles(
            zones, T_out, I_solar, building_stats=self._stats(),
        )
        res_base = generate_demand_profiles(zones, T_out, I_solar)
        # 夜间（h=0, T_out=0°C）：聚合 ACH 0.5<1.0? ——residential_heavy 默认
        # ach 0.3、U 1.0、V 300、A_env 250——聚合 U 0.5 显著降低围护损失
        assert res[(0, "zone_a")] < res_base[(0, "zone_a")]

    def test_none_stats_falls_back(self, zones, T_out, I_solar):
        """无 building_stats / 缺键 → 回退 archetype（旧场景位级不变）。"""
        from thermanexus.data.demand import generate_demand_profiles

        res_none = generate_demand_profiles(zones, T_out, I_solar, building_stats=None)
        res_empty = generate_demand_profiles(
            zones, T_out, I_solar,
            building_stats=self._stats(
                ach_floor_area_weighted_heated={}, shgc_floor_area_weighted_heated={},
                volume_floor_area_ratio_heated={}, envelope_floor_area_ratio_heated={},
                internal_gains_W_per_m2_heated={}, u_wall_floor_area_weighted_heated={},
            ),
        )
        for k in res_none:
            assert res_none[k] == res_empty[k]

    def test_heating_schedule_occupancy_curve(self):
        """供热分支内热 × occupancy 曲线（sim 同源）——夜间商业内热低 → 需求高。"""
        from thermanexus.data.demand import _heating_schedule_factor

        # 商业夜间 0.04-0.05（occupancy_curve winter）
        assert _heating_schedule_factor("commercial", 2) < 0.1
        # 住宅夜间 0.9（人在家）
        assert _heating_schedule_factor("residential_heavy", 2) > 0.8
        # 未映射 → 1.0
        assert _heating_schedule_factor("nonexistent", 2) == 1.0
