"""thermanexus.analysis.quality — 室内舒适度指标的测试。"""

import numpy as np
import pytest

from thermanexus.analysis.quality import (
    comfort_satisfaction_hours,
    overshoot_frequency,
    temperature_volatility,
)


class TestComfortSatisfactionHours:
    def test_all_in_bounds(self):
        T = np.array([19.0, 20.0, 21.0, 20.0, 19.5])
        result = comfort_satisfaction_hours(T, bounds=(18.0, 22.0))
        assert result == pytest.approx(1.0)

    def test_half_out_of_bounds(self):
        T = np.array([17.0, 20.0, 23.0, 20.0])
        result = comfort_satisfaction_hours(T, bounds=(18.0, 22.0))
        assert result == pytest.approx(0.5)

    def test_all_below(self):
        T = np.array([15.0] * 10)
        result = comfort_satisfaction_hours(T, bounds=(18.0, 22.0))
        assert result == pytest.approx(0.0)

    def test_boundary_inclusive(self):
        T = np.array([18.0, 22.0])
        result = comfort_satisfaction_hours(T, bounds=(18.0, 22.0))
        assert result == pytest.approx(1.0)


class TestTemperatureVolatility:
    def test_constant(self):
        T = np.array([20.0] * 10)
        assert temperature_volatility(T) == pytest.approx(0.0)

    def test_varying(self):
        T = np.array([19.0, 20.0, 21.0, 20.0, 19.0])
        result = temperature_volatility(T)
        expected = float(np.std(T, ddof=1))
        assert result == pytest.approx(expected)


class TestOvershootFrequency:
    def test_no_overshoot(self):
        T = np.array([19.0, 20.0, 21.0])
        assert overshoot_frequency(T, upper_bound=22.0) == 0

    def test_some_overshoot(self):
        T = np.array([19.0, 23.0, 21.0, 24.0])
        assert overshoot_frequency(T, upper_bound=22.0) == 2

    def test_all_overshoot(self):
        T = np.array([23.0] * 5)
        assert overshoot_frequency(T, upper_bound=22.0) == 5


class TestComfortSeasonalBand:
    """C7 舒适带随制冷段掩码逐时切换（op LP 全季与 MPC 48h 切片共用）。"""

    @pytest.fixture
    def cooling_config(self):
        from contracts import (
            ComfortConfig,
            Config,
            EconomicParams,
            FuelPrices,
            HeatingSeason,
            NetworkConfig,
            NetworkParams,
            OptimizationConfig,
            ScenarioMeta,
            SpatialConfig,
            TechnologyConfig,
            TechnologyOverride,
            TemporalConfig,
            ZoneConfig,
        )

        return Config(
            meta=ScenarioMeta(id="cooling-test", name="Cooling Test",
                              description="", base_preset="test",
                              created="2026-08-10"),
            spatial=SpatialConfig(
                zones=[ZoneConfig(id="z1", name="Z1")],
                network=NetworkConfig(pipes=[]),
            ),
            temporal=TemporalConfig(
                heating_season=HeatingSeason(start="2025-11-15",
                                             end="2026-03-15"),
                n_typical_days=12,
            ),
            comfort=ComfortConfig(T_min=18.0, T_max=22.0),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices=FuelPrices(
                    coal_CNY_per_MWh=100.0, natural_gas_CNY_per_MWh=300.0,
                    biomass_CNY_per_MWh=200.0),
                electricity_price_CNY_per_MWh=500.0,
                grid_emission_factor_tCO2_per_MWh=0.6,
            ),
            network_params=NetworkParams(
                heat_loss_coefficient_W_per_mK_default=0.02,
                supply_temp_C=90.0, return_temp_C=50.0,
            ),
            technologies=TechnologyConfig(
                sources={
                    "absorption_chiller": TechnologyOverride(
                        capex_CNY_per_MW=800000.0,
                        opex_fixed_CNY_per_MW_per_year=20000.0,
                        opex_variable_CNY_per_MWh=5.0,
                        fuel_type=None, efficiency=1.0, lifetime_years=20,
                        emission_tCO2_per_MWh=0.0),
                },
                storage={},
            ),
            optimization=OptimizationConfig(
                cooling_demand=True, cooling_setpoint_c=26.0,
                absorption_cop=1.0,
            ),
        )

    @pytest.fixture
    def cooling_model_input(self):
        import numpy as np

        from contracts import ModelInput

        return ModelInput(
            demand=np.zeros((48, 1)),
            T_ambient=np.zeros(48),
            solar_irradiance=np.zeros(48),
            electricity_price=np.zeros(48),
            zone_ids=["z1"],
            source_ids=["absorption_chiller"],
            storage_ids=[],
            timesteps=list(range(48)),
            cooling_mask=np.array([0.0] * 24 + [1.0] * 24),
            building_C_MW_per_K_per_h=np.array([1.0]),
            building_UA_MW_per_K=np.array([0.5]),
            building_T_setpoint_C=np.array([20.0]),
        )

    def test_cooling_band_params_created(self, cooling_config,
                                         cooling_model_input):
        from pyomo.environ import value

        from thermanexus.optimization._base_model import _build_base_model
        from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

        model = _build_base_model(cooling_config, cooling_model_input,
                                  OPERATION_CONSTRAINTS,
                                  t_indoor_init=[20.0])
        assert model.comfort_cooling_lo.value == 24.0   # 26 - (22-18)/2
        assert model.comfort_cooling_hi.value == 28.0   # 26 + 2
        # Pyomo 6.10.1：索引 Param 直接返回原始值（无 .value）——用 pyo.value
        assert value(model.comfort_cooling_mask[24]) == 1.0
        assert value(model.comfort_cooling_mask[0]) == 0.0

    def test_band_switches_per_timestep(self, cooling_config,
                                        cooling_model_input):
        from pyomo.environ import value

        from thermanexus.optimization._base_model import _build_base_model
        from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

        model = _build_base_model(cooling_config, cooling_model_input,
                                  OPERATION_CONSTRAINTS,
                                  t_indoor_init=[20.0])
        # 供热步：供热带下限 18；制冷步：制冷带下限——恢复时限
        # （_COOLING_RECOVERY_HOURS=48，2026-08-16）内带外初值（20 < 24）
        # 允许以初值为下限（不允许更冷，物理拉回语义），其后带下界 24
        assert value(model.comfort_lower[4, "z1"].lower) == 18.0
        assert value(model.comfort_upper[4, "z1"].upper) == 22.0
        assert value(model.comfort_lower[30, "z1"].lower) == 20.0
        assert value(model.comfort_upper[30, "z1"].upper) == 28.0

    def test_no_mask_no_cooling_params(self, cooling_config,
                                       cooling_model_input):
        from dataclasses import replace

        from thermanexus.optimization._base_model import _build_base_model
        from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

        mi = replace(cooling_model_input, source_ids=["gas_boiler"],
                     cooling_mask=None)
        model = _build_base_model(cooling_config, mi, OPERATION_CONSTRAINTS)
        assert not hasattr(model, "comfort_cooling_lo")
        from pyomo.environ import value
        assert value(model.comfort_lower[4, "z1"].lower) == 18.0

    def test_offset_timesteps_mask_positional(self, cooling_config,
                                              cooling_model_input):
        # MPC 切片回归：slice_time(t, t+48) 保留全局时间步 48..95，而
        # cooling_mask 仍按 0..47 位置索引——mask 必须按 model.T 位置对齐
        # （pre-fix：mask[48] IndexError → _step_lp 宽 except 吞掉 →
        # 制冷带/门控永不启用）。
        from dataclasses import replace

        from pyomo.environ import value

        from thermanexus.optimization._base_model import _build_base_model
        from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

        mi = replace(cooling_model_input, timesteps=list(range(48, 96)))
        model = _build_base_model(cooling_config, mi, OPERATION_CONSTRAINTS,
                                  t_indoor_init=[20.0])
        # 位置对齐：mask 位置 24（=1）应对应模型 t=48+24=72；位置 0（=0）→ t=48
        assert value(model.comfort_cooling_mask[72]) == 1.0
        assert value(model.comfort_cooling_mask[48]) == 0.0
        # 门控同构：cooling_mask_param 同样按位置对齐
        assert value(model.cooling_mask_param[72]) == 1.0
        assert value(model.cooling_mask_param[48]) == 0.0
        # 舒适带随全局时间步切换：制冷步上限 28；下限在恢复时限
        # （_COOLING_RECOVERY_HOURS=48）内随带外初值 20（不允许更冷）
        assert value(model.comfort_lower[72, "z1"].lower) == 20.0
        assert value(model.comfort_upper[72, "z1"].upper) == 28.0
        assert value(model.comfort_lower[60, "z1"].lower) == 18.0
        assert value(model.comfort_upper[60, "z1"].upper) == 22.0
