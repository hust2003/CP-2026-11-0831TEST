"""thermanexus.physics.building — 五通量热平衡 1R1C 模型的测试。"""

import numpy as np
import pytest
from tests.fixtures.cabr_platform_defaults import BUILDING_LOAD_BEIJING_OFFICE_LUMPED

from thermanexus.physics.building import (
    ARCHETYPES,
    CP_AIR,
    RHO_AIR,
    RHO_CP,
    Building1R1C,
    BuildingParams,
)

# ---------------------------------------------------------------------------
# BuildingParams — defaults
# ---------------------------------------------------------------------------


class TestBuildingParams:
    def test_default_values_are_sensible(self):
        p = BuildingParams()
        assert p.floor_area_m2 == 100.0
        assert p.U_wall_W_per_m2K == 1.0
        assert p.ach_total == 0.5
        assert 0.0 <= p.shgc <= 1.0
        assert 0.0 <= p.window_to_wall_ratio <= 1.0

    def test_custom_values_accepted(self):
        p = BuildingParams(
            floor_area_m2=200.0,
            U_wall_W_per_m2K=0.5,
            ach_total=1.2,
            internal_gains_W_per_m2=10.0,
        )
        assert p.floor_area_m2 == 200.0
        assert p.internal_gains_W_per_m2 == 10.0


# ---------------------------------------------------------------------------
# Building1R1C — component fluxes (steady-state scalar)
# ---------------------------------------------------------------------------


class TestTransmissionLoss:
    def test_positive_dT(self):
        bld = Building1R1C(BuildingParams(U_wall_W_per_m2K=1.0, envelope_area_m2=250.0))
        # Q = 1.0 * 250 * (20 - 0) / 1000 = 5.0 kW
        assert bld.transmission_loss(0.0) == pytest.approx(5.0)

    def test_zero_dT(self):
        bld = Building1R1C(BuildingParams())
        assert bld.transmission_loss(20.0) == pytest.approx(0.0)

    def test_negative_dT_clamped_to_zero(self):
        # T_out > T_in: no heating demand from transmission
        bld = Building1R1C(BuildingParams())
        assert bld.transmission_loss(30.0) == pytest.approx(0.0)


class TestVentilationLoss:
    def test_standard_conditions(self):
        bld = Building1R1C(
            BuildingParams(ach_total=0.5, volume_m3=300.0, T_indoor_setpoint=20.0)
        )
        # Q = RHO_CP * 0.5 * 300 * (20 - 10) / 3600（2026-08-16 P1-1 单位
        # 修正：RHO_CP·ACH·V 为 kJ/(K·h)，换算 kW/K 除 3600——旧 /1000 高估
        # 3.6×，与 cooling_load / sim g_inf 同口径）
        expected = RHO_CP * 0.5 * 300.0 * 10.0 / 3600.0
        assert bld.ventilation_loss(10.0) == pytest.approx(expected)

    def test_zero_ach(self):
        bld = Building1R1C(BuildingParams(ach_total=0.0))
        assert bld.ventilation_loss(0.0) == pytest.approx(0.0)


class TestSolarGain:
    def test_standard_conditions(self):
        bld = Building1R1C(
            BuildingParams(
                shgc=0.6,
                window_to_wall_ratio=0.2,
                envelope_area_m2=250.0,
            )
        )
        # A_window = 0.2 * 250 = 50 m2
        # Q = 0.6 * 50 * 300 / 1000 = 9.0 kW
        expected = 0.6 * 50.0 * 300.0 / 1000.0
        assert bld.solar_gain(300.0) == pytest.approx(expected)

    def test_no_windows(self):
        bld = Building1R1C(BuildingParams(window_to_wall_ratio=0.0))
        assert bld.solar_gain(500.0) == pytest.approx(0.0)

    def test_no_irradiance(self):
        bld = Building1R1C(BuildingParams())
        assert bld.solar_gain(0.0) == pytest.approx(0.0)

    def test_orientation_aware_gain(self):
        """Per-orientation WWR and SHGC should produce positive gain."""
        params = BuildingParams(
            envelope_area_m2=250.0,
            wwr_south=0.3,
            shgc_south=0.6,
            wwr_north=0.2,
            shgc_north=0.5,
        )
        building = Building1R1C(params)
        I_solar_ori = {
            "south": 500.0,
            "north": 100.0,
            "east": 200.0,
            "west": 200.0,
            "roof": 300.0,
        }
        gain = building.solar_gain(300.0, I_solar_ori=I_solar_ori)
        assert gain > 0

    def test_orientation_fallback_without_fields(self):
        """Without orientation fields set, both paths should use lumped formula."""
        params = BuildingParams(envelope_area_m2=250.0)
        building = Building1R1C(params)
        gain_lumped = building.solar_gain(500.0)
        gain_ori = building.solar_gain(500.0, I_solar_ori={"south": 500.0})
        assert gain_lumped == pytest.approx(gain_ori)


class TestInternalGains:
    def test_full_schedule(self):
        bld = Building1R1C(
            BuildingParams(internal_gains_W_per_m2=5.0, floor_area_m2=100.0)
        )
        # Q = 5.0 * 100 / 1000 = 0.5 kW
        assert bld.internal_gains(1.0) == pytest.approx(0.5)

    def test_half_schedule(self):
        bld = Building1R1C(
            BuildingParams(internal_gains_W_per_m2=10.0, floor_area_m2=200.0)
        )
        assert bld.internal_gains(0.5) == pytest.approx(1.0)

    def test_zero_gains(self):
        bld = Building1R1C(BuildingParams(internal_gains_W_per_m2=0.0))
        assert bld.internal_gains(1.0) == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Building1R1C — net_heat_demand (scalar)
# ---------------------------------------------------------------------------


class TestNetHeatDemand:
    def test_cold_day_no_solar(self):
        bld = Building1R1C(BuildingParams())
        demand = bld.net_heat_demand(T_outdoor=-10.0, I_solar_W_per_m2=0.0)
        # transmission + ventilation should be positive, solar/internal zero
        assert demand > 0.0

    def test_solar_reduces_demand(self):
        bld = Building1R1C(BuildingParams())
        d_no_sun = bld.net_heat_demand(T_outdoor=0.0, I_solar_W_per_m2=0.0)
        d_sun = bld.net_heat_demand(T_outdoor=0.0, I_solar_W_per_m2=500.0)
        assert d_sun < d_no_sun

    def test_warm_day_zero_demand(self):
        # Gains exceed losses — demand clamped to zero
        bld = Building1R1C(
            BuildingParams(
                internal_gains_W_per_m2=500.0,  # absurdly high
                floor_area_m2=100.0,
            )
        )
        assert bld.net_heat_demand(T_outdoor=20.0) == pytest.approx(0.0)

    def test_clamped_never_negative(self):
        bld = Building1R1C(
            BuildingParams(
                internal_gains_W_per_m2=1e6,
                shgc=1.0,
                window_to_wall_ratio=1.0,
            )
        )
        assert bld.net_heat_demand(T_outdoor=-50.0, I_solar_W_per_m2=1000.0) >= 0.0


# ---------------------------------------------------------------------------
# Building1R1C — demand_profile (vectorised)
# ---------------------------------------------------------------------------


class TestDemandProfile:
    def test_output_shape_and_nonnegativity(self):
        bld = Building1R1C(BuildingParams())
        T_out = np.array([-5.0, 0.0, 5.0, 10.0, 15.0, 20.0])
        demand = bld.demand_profile(T_out)
        assert demand.shape == (6,)
        assert np.all(demand >= 0.0)

    def test_demand_decreases_with_temperature(self):
        bld = Building1R1C(BuildingParams())
        T_out = np.array([-10.0, 0.0, 10.0])
        demand = bld.demand_profile(T_out)
        assert demand[0] >= demand[1] >= demand[2]

    def test_solar_reduces_demand_vector(self):
        bld = Building1R1C(BuildingParams())
        T_out = np.array([0.0, 0.0])
        I_solar = np.array([0.0, 500.0])
        demand = bld.demand_profile(T_out, I_solar_W_per_m2=I_solar)
        assert demand[1] < demand[0]

    def test_schedule_reduces_demand_vector(self):
        bld = Building1R1C(
            BuildingParams(internal_gains_W_per_m2=10.0, floor_area_m2=100.0)
        )
        T_out = np.array([0.0, 0.0])
        sched = np.array([1.0, 0.0])
        demand = bld.demand_profile(T_out, schedule_factor=sched)
        assert demand[1] > demand[0]  # less internal gain → more demand

    def test_optional_arguments_default_to_zero_and_one(self):
        bld = Building1R1C(BuildingParams())
        T_out = np.array([-5.0, 5.0])
        d1 = bld.demand_profile(T_out)
        d2 = bld.demand_profile(T_out, np.zeros(2), np.ones(2))
        np.testing.assert_array_almost_equal(d1, d2)


# ---------------------------------------------------------------------------
# BuildingArchetypes
# ---------------------------------------------------------------------------


class TestArchetypes:
    @pytest.mark.parametrize(
        "name",
        [
            "residential_heavy",
            "residential_light",
            "commercial",
            "industrial",
            "southern_residential",
            "southern_commercial",
        ],
    )
    def test_archetype_exists(self, name):
        assert name in ARCHETYPES
        assert isinstance(ARCHETYPES[name], BuildingParams)

    def test_heavy_has_larger_thermal_mass_than_light(self):
        assert (
            ARCHETYPES["residential_heavy"].thermal_mass_kJ_per_m2K
            > ARCHETYPES["residential_light"].thermal_mass_kJ_per_m2K
        )

    def test_industrial_has_highest_internal_gains(self):
        industrial = ARCHETYPES["industrial"].internal_gains_W_per_m2
        for name in ["residential_heavy", "residential_light", "commercial"]:
            assert industrial > ARCHETYPES[name].internal_gains_W_per_m2

    def test_southern_residential_better_insulation_than_northern(self):
        """Southern new-build should have lower U-value (tighter envelope)."""
        assert (
            ARCHETYPES["southern_residential"].U_wall_W_per_m2K
            < ARCHETYPES["residential_heavy"].U_wall_W_per_m2K
        )

    def test_southern_residential_lower_shgc_for_summer_shading(self):
        """Southern SHGC constrained by summer, not winter solar benefit."""
        assert ARCHETYPES["southern_residential"].shgc < 0.50

    def test_southern_residential_higher_wwr(self):
        """Southern new-build has larger windows (modern design)."""
        assert (
            ARCHETYPES["southern_residential"].window_to_wall_ratio
            > ARCHETYPES["residential_heavy"].window_to_wall_ratio
        )

    def test_southern_commercial_moderate_thermal_mass(self):
        """Southern commercial is modern lightweight, not heavy."""
        assert 60 < ARCHETYPES["southern_commercial"].thermal_mass_kJ_per_m2K < 200


# ---------------------------------------------------------------------------
# Physical constants
# ---------------------------------------------------------------------------


class TestConstants:
    def test_rho_cp_product(self):
        assert pytest.approx(RHO_CP) == RHO_AIR * CP_AIR

    def test_rho_cp_order_of_magnitude(self):
        # 1.2 * 1.005 ≈ 1.206 kJ/(m3·K) — per cubic metre per Kelvin
        assert 1.1 < RHO_CP < 1.3


class TestCoolingLoad:
    """B3: Building1R1C.cooling_load——夏季供冷负荷（net_heat_demand 截断的
    负向信号在此恢复）。"""

    def _bld(self):
        return Building1R1C(
            BuildingParams(
                U_wall_W_per_m2K=1.0,
                envelope_area_m2=250.0,
                ach_total=0.5,
                volume_m3=750.0,
                window_to_wall_ratio=0.2,
                T_indoor_setpoint=20.0,
            )
        )

    def test_hot_day_positive_cooling(self):
        """T_out=35 > 设定 26 → 传入热 + 太阳/内热 → 供冷负荷 > 0。"""
        bld = self._bld()
        load = bld.cooling_load(T_outdoor=35.0, I_solar_W_per_m2=400.0,
                                T_indoor_setpoint=26.0)
        assert load > 0.0
        # 传入热 = (U·A + ρcp·ACH·V)/1000 × (35−26)
        envelope_flow = (1.0 * 250.0 + RHO_CP * 0.5 * 750.0) / 1000.0
        assert load >= envelope_flow * 9.0  # 至少包含围护传入热

    def test_cold_day_zero_cooling(self):
        """T_out=10 < 设定 26 → 传出热抵消增益 → 0。"""
        bld = self._bld()
        assert bld.cooling_load(T_outdoor=10.0, I_solar_W_per_m2=100.0,
                                T_indoor_setpoint=26.0) == 0.0

    def test_solar_increases_cooling(self):
        """太阳辐照越高 → 供冷负荷越高（增益项）。"""
        bld = self._bld()
        low = bld.cooling_load(T_outdoor=32.0, I_solar_W_per_m2=100.0,
                               T_indoor_setpoint=26.0)
        high = bld.cooling_load(T_outdoor=32.0, I_solar_W_per_m2=600.0,
                                T_indoor_setpoint=26.0)
        assert high > low

    def test_schedule_factor_increases_cooling(self):
        """内热增益（占用）越高 → 供冷负荷越高。"""
        bld = self._bld()
        empty = bld.cooling_load(T_outdoor=34.0, I_solar_W_per_m2=200.0,
                                 schedule_factor=0.0, T_indoor_setpoint=26.0)
        occupied = bld.cooling_load(T_outdoor=34.0, I_solar_W_per_m2=200.0,
                                    schedule_factor=1.0, T_indoor_setpoint=26.0)
        assert occupied > empty

    def test_default_setpoint_uses_archetype(self):
        """T_indoor_setpoint=None → 用参数默认 20°C（更低的设定 → 更多传入热
        → 供冷负荷高于显式 26°C）。"""
        bld = self._bld()
        default = bld.cooling_load(T_outdoor=25.0, I_solar_W_per_m2=100.0)
        explicit = bld.cooling_load(T_outdoor=25.0, I_solar_W_per_m2=100.0,
                                    T_indoor_setpoint=26.0)
        assert default > explicit
        # T_out < 设定（传出热）但太阳/内热增益为正 → 负荷 ≥ 0（不截断反向）
        assert explicit >= 0.0

    def test_ach_factor_scales_ventilation_only(self):
        """制冷季通风折减系数只缩放通风项（RHO_CP·ACH·V），不触碰围护 U、
        太阳与内热。

        2026-08-14 需求模型校准（制冷闭环）——空调运行期机械通风按
        新风+热回收等效 ACH，而非采暖季全量 ACH。手算：T_out=35, ΔT=9,
        通风导纳 RHO_CP·0.5·750/1000 [kW/K]；折减 0.4 后总负荷仅少
        (1−0.4)·通风导纳·ΔT，太阳/内热贡献逐位不变。
        """
        bld = self._bld()
        base = bld.cooling_load(T_outdoor=35.0, I_solar_W_per_m2=400.0,
                                schedule_factor=1.0, T_indoor_setpoint=26.0)
        reduced = bld.cooling_load(T_outdoor=35.0, I_solar_W_per_m2=400.0,
                                   schedule_factor=1.0, T_indoor_setpoint=26.0,
                                   ach_factor=0.4)
        # 2026-08-15 单位修正（二次）：通风 kJ/(K·h) → kW/K ÷3600
        vent_kwK = RHO_CP * 0.5 * 750.0 / 3600.0  # 通风导纳 [kW/K]
        delta = vent_kwK * 9.0 * (1.0 - 0.4)
        assert base - reduced == pytest.approx(delta, rel=1e-9)
        assert reduced == pytest.approx(base - delta, rel=1e-9)

    def test_ach_factor_one_is_legacy(self):
        """ach_factor=1.0 → 与旧行为位级一致（默认向后兼容）。"""
        bld = self._bld()
        legacy = bld.cooling_load(T_outdoor=35.0, I_solar_W_per_m2=400.0,
                                  schedule_factor=1.0, T_indoor_setpoint=26.0)
        explicit = bld.cooling_load(T_outdoor=35.0, I_solar_W_per_m2=400.0,
                                    schedule_factor=1.0, T_indoor_setpoint=26.0,
                                    ach_factor=1.0)
        assert legacy == explicit

    def test_transmission_loss_positive_when_cold(self):
        """T_outdoor < T_inset → 传热损失为正。"""
        params = BuildingParams(**BUILDING_LOAD_BEIJING_OFFICE_LUMPED)
        bld = Building1R1C(params)
        # T_outdoor=-10 < T_inset=20 → 正损失
        loss = bld.transmission_loss(T_outdoor=-10.0)
        assert loss > 0.0
        # 温差翻倍 → 损失翻倍
        loss2 = bld.transmission_loss(T_outdoor=-40.0)
        assert loss2 == pytest.approx(2.0 * loss)

    def test_ventilation_loss_positive_when_cold(self):
        """T_outdoor < T_inset → 通风损失为正（ACH×V×ρcp/3600）。"""
        params = BuildingParams(**BUILDING_LOAD_BEIJING_OFFICE_LUMPED)
        bld = Building1R1C(params)
        vent = bld.ventilation_loss(T_outdoor=-10.0)
        assert vent > 0.0
        # 温差翻倍 → 损失翻倍
        vent2 = bld.ventilation_loss(T_outdoor=-40.0)
        assert vent2 == pytest.approx(2.0 * vent)

    def test_solar_gain_lumped_formula(self):
        """集总公式：Q_solar = SHGC × WWR × A_envelope × I_solar / 1000。"""
        params = BuildingParams(**BUILDING_LOAD_BEIJING_OFFICE_LUMPED)
        bld = Building1R1C(params)
        expected = (
            params.shgc
            * params.window_to_wall_ratio
            * params.envelope_area_m2
            * 500.0
            / 1000.0
        )
        assert bld.solar_gain(I_solar_W_per_m2=500.0) == pytest.approx(expected)

    def test_internal_gains_with_schedule_factor(self):
        """内得热 = q_density × A_floor × schedule_factor / 1000。"""
        params = BuildingParams(**BUILDING_LOAD_BEIJING_OFFICE_LUMPED)
        bld = Building1R1C(params)
        full = bld.internal_gains(schedule_factor=1.0)
        half = bld.internal_gains(schedule_factor=0.5)
        assert half == pytest.approx(0.5 * full)
        assert bld.internal_gains(schedule_factor=0.0) == 0.0

    def test_net_heat_demand_clamped_to_zero(self):
        """净需求 = max(损失 - 得热, 0)——不能为负。"""
        params = BuildingParams(**BUILDING_LOAD_BEIJING_OFFICE_LUMPED)
        bld = Building1R1C(params)
        # 炎热夏天 + 高辐射 → 得热 > 损失 → 钳位到 0
        net = bld.net_heat_demand(
            T_outdoor=35.0, I_solar_W_per_m2=800.0, schedule_factor=1.0
        )
        assert net == 0.0


# ---------------------------------------------------------------------------
# Building1R1C — floor_surface_temp（教材§2 式2-13，地板辐射地表面温度）
# ---------------------------------------------------------------------------


class TestFloorSurfaceTemp:
    """地板辐射地表面平均温度（教材§2 式2-13，简化模型：t_surface ≈ t_supply − 5°C）。"""

    def _bld(self):
        return Building1R1C(BuildingParams(T_indoor_setpoint=20.0))

    def test_typical_supply_temp(self):
        """典型供水温度 45°C → 地表面约 40°C（超过长期停留限值 29°C）。"""
        bld = self._bld()
        t_surf = bld.floor_surface_temp(t_supply=45.0)
        assert t_surf == pytest.approx(40.0)

    def test_low_supply_temp_within_limit(self):
        """供水 30°C → 地表面 25°C（低于长期停留限值 29°C，安全）。"""
        bld = self._bld()
        t_surf = bld.floor_surface_temp(t_supply=30.0)
        assert t_surf == pytest.approx(25.0)
        assert t_surf < 29.0

    def test_default_indoor_setpoint_accepted(self):
        """t_indoor=None 时使用默认值（简化模型忽略室内温度）。"""
        bld = self._bld()
        t_default = bld.floor_surface_temp(t_supply=40.0, t_indoor=None)
        t_explicit = bld.floor_surface_temp(t_supply=40.0, t_indoor=20.0)
        # 简化模型不消费 t_indoor → 两者相等
        assert t_default == pytest.approx(t_explicit)

    def test_flow_rate_accepted_but_unused(self):
        """flow_rate_kg_s 参数预留（精确模型使用），简化模型忽略。"""
        bld = self._bld()
        t_base = bld.floor_surface_temp(t_supply=40.0, flow_rate_kg_s=1.0)
        t_high = bld.floor_surface_temp(t_supply=40.0, flow_rate_kg_s=5.0)
        assert t_base == pytest.approx(t_high)

    def test_surface_temp_increases_with_supply_temp(self):
        """供水温度越高 → 地表面温度越高（线性，斜率 1）。"""
        bld = self._bld()
        t_35 = bld.floor_surface_temp(t_supply=35.0)
        t_45 = bld.floor_surface_temp(t_supply=45.0)
        assert t_45 > t_35
        assert t_45 - t_35 == pytest.approx(10.0)

    def test_textbook_limit_29C_long_stay(self):
        """教材§2 表1-13：人员长期停留区域地表面 ≤ 29°C。

        反推允许的最高供水温度：t_supply ≤ 29 + 5 = 34°C。
        """
        bld = self._bld()
        # 供水 34°C → 地表面 29°C（刚好达到限值）
        t_limit = bld.floor_surface_temp(t_supply=34.0)
        assert t_limit == pytest.approx(29.0)
        # 供水 35°C → 地表面 30°C（超过限值）
        t_over = bld.floor_surface_temp(t_supply=35.0)
        assert t_over > 29.0
