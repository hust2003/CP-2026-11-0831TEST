"""thermanexus.data.pipeline 的测试 — assemble_model_input。"""
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from contracts import (
    BuildingArchetypeRef,
    BuildingStats,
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
    StationDef,
    SuperZoneConfig,
    TechnologyConfig,
    TechnologyOverride,
    TemporalConfig,
    ZoneConfig,
)
from thermanexus.data.pipeline import assemble_model_input
from thermanexus.data.weather import WeatherData


def test_waste_heat_factor_curve_day_high_night_low():
    """spec §3.3：余热可用因子曲线——白天高/夜间低（参数化切换小时）。"""
    from thermanexus.data.pipeline import _build_waste_heat_factor

    f = _build_waste_heat_factor(
        n_hours=48, day_factor=1.0, night_factor=0.2,
        day_start_h=8, day_end_h=18,
    )
    assert f.shape == (48,)
    assert f[10] == 1.0 and f[0] == 0.2 and f[23] == 0.2
    # 跨天循环：第 2 天同样白天高/夜间低
    assert f[24 + 10] == 1.0 and f[24] == 0.2


class TestAssembleModelInput:
    @pytest.fixture
    def config(self):
        return Config(
            meta=ScenarioMeta(id="test", name="Test"),
            spatial=SpatialConfig(
                zones=[
                    ZoneConfig(id="zone_a", name="Zone A"),
                    ZoneConfig(id="zone_b", name="Zone B"),
                ],
                network=NetworkConfig(pipes=[]),
                heat_source_sites=[],
            ),
            temporal=TemporalConfig(
                heating_season=HeatingSeason(start="11-15", end="03-15"),
                n_typical_days=12,
            ),
            comfort=ComfortConfig(T_min=18.0, T_max=22.0),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices=FuelPrices(
                    natural_gas_CNY_per_MWh=300.0,
                    biomass_CNY_per_MWh=200.0,
                    coal_CNY_per_MWh=150.0,
                ),
                electricity_price_CNY_per_MWh=600.0,
                grid_emission_factor_tCO2_per_MWh=0.57,
            ),
            network_params=NetworkParams(),
            technologies=TechnologyConfig(sources={}, storage={}),
            optimization=OptimizationConfig(),
        )

    @pytest.fixture
    def weather(self):
        n = 168  # 1 week
        rng = np.random.default_rng(42)
        return WeatherData(
            timestamps=[datetime(2026, 1, 15, h % 24) for h in range(n)],
            T_out=rng.uniform(-10, 10, size=n).astype(float),
            GHI=rng.uniform(0, 600, size=n).astype(float),
            DNI=None,
            DHI=None,
            relative_humidity=np.full(n, 0.6),
            wind_speed=np.full(n, 3.0),
            ground_temp=np.full(n, 8.0),
        )

    @pytest.fixture
    def demand_dict(self, weather, config):
        result = {}
        for t_idx in range(len(weather.T_out)):
            for z in config.spatial.zones:
                result[(t_idx, z.id)] = 100.0  # constant 100 kW
        return result

    def test_t_req_peak_default_none(self, config, weather, demand_dict):
        """不传 t_req_peak → 默认 None（无天气装配路径向后兼容，约束 no-op）。"""
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
        )
        assert mi.t_req_peak is None

    def test_t_req_peak_passthrough(self, config, weather, demand_dict):
        """显式传 t_req_peak → ModelInput 原样保留（spec 2026-08-11 Task 1）。"""
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
            t_req_peak=82.7,
        )
        assert mi.t_req_peak == 82.7

    def test_operation_mode_no_clustering(self, config, weather, demand_dict):
        """Without cluster_result → operation LP mode (cluster_weights=None)."""
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
        )
        assert mi.cluster_weights is None
        assert mi.n_zones == 2
        assert mi.n_timesteps == 168

    def test_investment_mode_with_clustering(self, config, weather, demand_dict):
        """With cluster_result → investment LP mode (cluster_weights non-None)."""
        cluster_result = ([0, 5, 10, 15, 20, 25, 30],
                          [0.1, 0.15, 0.2, 0.2, 0.15, 0.1, 0.1])
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
            cluster_result=cluster_result,
        )
        assert mi.cluster_weights is not None
        assert len(mi.cluster_weights) == 7
        assert sum(mi.cluster_weights) == pytest.approx(1.0)

    def test_demand_array_shape(self, config, weather, demand_dict):
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
        )
        assert mi.demand.shape == (168, 2)  # [T, Z]
        # demand_dict is in kW; ModelInput.demand is in MW (÷1000).
        assert mi.demand[0, 0] == pytest.approx(0.1)

    def test_ambient_temperature_array(self, config, weather, demand_dict):
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
        )
        assert mi.T_ambient.shape == (168,)
        np.testing.assert_array_equal(mi.T_ambient, weather.T_out)

    def test_electricity_price_flat(self, config, weather, demand_dict):
        """Without TOU profile → constant electricity price."""
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
        )
        assert mi.electricity_price.shape == (168,)
        assert np.all(mi.electricity_price == pytest.approx(600.0))

    def test_electricity_price_tou(self, config, weather, demand_dict):
        """With TOU profile → hourly-varying prices."""
        tou_profile = [400.0] * 84 + [800.0] * 84  # 84h valley, 84h peak
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
            electricity_price_profile=tou_profile,
        )
        assert mi.electricity_price.shape == (168,)
        assert mi.electricity_price[0] == pytest.approx(400.0)
        assert mi.electricity_price[100] == pytest.approx(800.0)

    def test_zone_and_source_ids(self, config, weather, demand_dict):
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
        )
        assert mi.zone_ids == ["zone_a", "zone_b"]

    def test_timesteps(self, config, weather, demand_dict):
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
        )
        assert mi.timesteps == list(range(168))

    def test_solar_irradiance_passthrough(self, config, weather, demand_dict):
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
        )
        assert mi.solar_irradiance.shape == (168,)
        np.testing.assert_array_equal(mi.solar_irradiance, weather.GHI)

    def test_building_params_in_operation_mode(self, config, weather, demand_dict):
        """Operation mode → building thermal params are present (shape [Z])."""
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
        )
        assert mi.building_C_MW_per_K_per_h is not None
        assert mi.building_UA_MW_per_K is not None
        assert mi.building_T_setpoint_C is not None
        assert mi.building_C_MW_per_K_per_h.shape == (2,)  # 2 zones
        assert mi.building_UA_MW_per_K.shape == (2,)
        assert mi.building_T_setpoint_C.shape == (2,)

    def test_building_params_none_in_investment_mode(self, config, weather, demand_dict):
        """Investment mode → building thermal params are None."""
        cluster_result = ([0, 5, 10, 15], [0.25, 0.25, 0.25, 0.25])
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
            cluster_result=cluster_result,
        )
        assert mi.building_C_MW_per_K_per_h is None
        assert mi.building_UA_MW_per_K is None
        assert mi.building_T_setpoint_C is None

    def test_cooling_params_from_cooling_archetypes(
        self, config, weather, demand_dict,
    ):
        """方案 A（2026-08-13）：制冷集参数——含制冷集的 zone 非 None 且来自
        制冷集（commercial）；无制冷集的 zone 回退加热集参数（逐位相等）。"""
        from thermanexus.physics.building import ARCHETYPES, RHO_CP

        config.spatial.zones[0].building_archetypes = [
            BuildingArchetypeRef(
                type="residential_heavy", count=10, total_floor_area_m2=10_000.0,
            ),
        ]
        config.spatial.zones[0].cooling_building_archetypes = [
            BuildingArchetypeRef(
                type="commercial", count=5, total_floor_area_m2=8_000.0,
            ),
        ]
        config.spatial.zones[1].building_archetypes = [
            BuildingArchetypeRef(
                type="residential_heavy", count=20, total_floor_area_m2=20_000.0,
            ),
        ]
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
        )
        # 任一 zone 含制冷集 → 3 个制冷数组非 None，shape [Z]
        assert mi.building_C_cooling_MW_per_K_per_h is not None
        assert mi.building_UA_cooling_MW_per_K is not None
        assert mi.building_T_setpoint_cooling_C is not None
        assert mi.building_C_cooling_MW_per_K_per_h.shape == (2,)
        # zone_a 制冷参数 = 制冷集（commercial）手算值（与加热参数同公式）
        arch = ARCHETYPES["commercial"]
        c_expected = arch.thermal_mass_kJ_per_m2K * 8_000.0 / 3_600_000.0
        ua_ref = (
            arch.U_wall_W_per_m2K * arch.envelope_area_m2 / 1000.0
            + RHO_CP * arch.ach_total * arch.volume_m3 / 1000.0
        )
        ua_expected = (
            ua_ref * (8_000.0 / max(arch.floor_area_m2, 1.0)) / 1000.0
        )
        assert mi.building_C_cooling_MW_per_K_per_h[0] == pytest.approx(
            c_expected, rel=1e-9
        )
        assert mi.building_UA_cooling_MW_per_K[0] == pytest.approx(
            ua_expected, rel=1e-9
        )
        # 制冷设定点 = 场景优化配置 cooling_setpoint_c（缺省 26.0），全 zone
        # 同值——非 archetype 加权设定点（archetype T_indoor_setpoint 是
        # 采暖设定点，2026-08-13 实测 17.5°C 制冷时段双计围护项 → 21 GW >
        # 容量 6.8 GW → LP 不可行；制冷需求本身按 cooling_setpoint_c 生成，
        # C2 修正须同口径）。
        assert mi.building_T_setpoint_cooling_C[0] == pytest.approx(26.0)
        assert mi.building_T_setpoint_cooling_C[0] != pytest.approx(
            arch.T_indoor_setpoint
        )
        # 与加热集（residential_heavy）参数不同——制冷集确被消费
        assert mi.building_C_cooling_MW_per_K_per_h[0] != pytest.approx(
            mi.building_C_MW_per_K_per_h[0]
        )
        # zone_b 无制冷集 → C/UA 回退加热集参数（逐位相等，行为不变）；
        # T_set 仍为全 zone 同值冷却设定点（26.0 ≠ 采暖设定点）
        assert mi.building_C_cooling_MW_per_K_per_h[1] == pytest.approx(
            mi.building_C_MW_per_K_per_h[1]
        )
        assert mi.building_UA_cooling_MW_per_K[1] == pytest.approx(
            mi.building_UA_MW_per_K[1]
        )
        assert mi.building_T_setpoint_cooling_C[1] == pytest.approx(26.0)
        assert mi.building_T_setpoint_cooling_C[1] != pytest.approx(
            mi.building_T_setpoint_C[1]
        )

    def test_cooling_t_set_from_config_cooling_setpoint(
        self, config, weather, demand_dict,
    ):
        """制冷 T_set 跟随场景 cooling_setpoint_c（非硬编码 26.0）。"""
        from contracts import OptimizationConfig

        config.spatial.zones[0].cooling_building_archetypes = [
            BuildingArchetypeRef(
                type="commercial", count=5, total_floor_area_m2=8_000.0,
            ),
        ]
        config.optimization = OptimizationConfig(cooling_setpoint_c=24.0)
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
        )
        assert mi.building_T_setpoint_cooling_C is not None
        assert mi.building_T_setpoint_cooling_C[0] == pytest.approx(24.0)
        assert mi.building_T_setpoint_cooling_C[1] == pytest.approx(24.0)

    def test_cooling_t_set_default_26_without_optimization_config(
        self, config, weather, demand_dict,
    ):
        """optimization 缺省（None/无 cooling_setpoint_c）→ 26.0 兜底。"""
        config.spatial.zones[0].cooling_building_archetypes = [
            BuildingArchetypeRef(
                type="commercial", count=5, total_floor_area_m2=8_000.0,
            ),
        ]
        config.optimization = None
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
        )
        assert mi.building_T_setpoint_cooling_C is not None
        assert mi.building_T_setpoint_cooling_C[0] == pytest.approx(26.0)

    def test_cooling_params_none_without_cooling_archetypes(
        self, config, weather, demand_dict,
    ):
        """方案 A：无任何 zone 含制冷集 → 3 个制冷数组 = None（向后兼容，
        旧场景零影响——C2 制冷步 hasattr 门控不激活）。"""
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
        )
        assert mi.building_C_cooling_MW_per_K_per_h is None
        assert mi.building_UA_cooling_MW_per_K is None
        assert mi.building_T_setpoint_cooling_C is None

    def test_cooling_params_none_in_investment_mode(
        self, config, weather, demand_dict,
    ):
        """投资 LP 模式（cluster_result 非 None）：制冷数组 None（无
        x_T_indoor → C2 动力学块不激活，与加热参数同口径）。"""
        config.spatial.zones[0].cooling_building_archetypes = [
            BuildingArchetypeRef(
                type="commercial", count=5, total_floor_area_m2=8_000.0,
            ),
        ]
        cluster_result = ([0], [1.0])
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
            cluster_result=cluster_result,
        )
        assert mi.building_C_cooling_MW_per_K_per_h is None
        assert mi.building_UA_cooling_MW_per_K is None
        assert mi.building_T_setpoint_cooling_C is None

    def test_cold_storage_default_all_zero_no_activation(
        self, config, weather, demand_dict,
    ):
        """无 building_stats / 无 waste_heat 配置 → 全 0 数组、storage_ids 不含
        cold_storage、waste_heat_factor None——旧场景行为不变。"""
        mi = assemble_model_input(
            config=config, weather=weather, demand_dict=demand_dict,
        )
        assert mi.zone_cold_storage_MWh is not None
        assert mi.zone_cold_storage_MWh.shape == (len(config.spatial.zones),)
        assert np.all(mi.zone_cold_storage_MWh == 0.0)
        assert mi.zone_cold_storage_power_MW is not None
        assert mi.zone_cold_storage_power_MW.shape == (len(config.spatial.zones),)
        assert np.all(mi.zone_cold_storage_power_MW == 0.0)
        assert "cold_storage" not in mi.storage_ids
        assert mi.waste_heat_factor is None

    def test_cold_storage_arrays_from_building_stats(
        self, config, weather, demand_dict,
    ):
        """building_stats zone 聚合 → [Z] 数组（zone 顺序 = spatial.zones）+
        storage_ids 追加 "cold_storage"。

        键 = composer 聚合格式 ``zone_<id>``（本 fixture zone id = "zone_a"
        → 键 "zone_zone_a"；真实形态见
        test_cold_storage_arrays_real_zone_ids_composer_key_format）。"""
        cfg = config.model_copy(update={
            "building_stats": BuildingStats(
                zone_cold_storage_MWh={"zone_zone_a": 50.0, "zone_zone_b": 0.0},
                zone_cold_storage_power_MW={"zone_zone_a": 10.0, "zone_zone_b": 0.0},
            ),
            "technologies": TechnologyConfig(
                sources={}, storage={"water_tank": TechnologyOverride()},
            ),
        })
        mi = assemble_model_input(config=cfg, weather=weather, demand_dict=demand_dict)
        np.testing.assert_array_equal(mi.zone_cold_storage_MWh, [50.0, 0.0])
        np.testing.assert_array_equal(mi.zone_cold_storage_power_MW, [10.0, 0.0])
        assert mi.storage_ids == ["water_tank", "cold_storage"]

    def test_cold_storage_arrays_real_zone_ids_composer_key_format(
        self, config, weather, demand_dict,
    ):
        """T16 C1 交叉测试：真实 zone id（"0"/"1"）+ composer 键格式
        （zone_<id>）端到端——数组非 0 且 storage_ids 追加 cold_storage。

        此前 pipeline 用 ``z.id`` 直查（"0" 查 "zone_0" 恒 miss → 全 0 →
        蓄冷全链静默不激活）；本测试防回归（既有测试用 zone_a 且 fixture
        键一致，掩盖了该 bug）。"""
        cfg = config.model_copy(update={
            "spatial": SpatialConfig(
                zones=[
                    ZoneConfig(id="0", name="Z0"),
                    ZoneConfig(id="1", name="Z1"),
                ],
                network=NetworkConfig(pipes=[]),
            ),
            "building_stats": BuildingStats(
                zone_cold_storage_MWh={"zone_0": 50.0, "zone_1": 0.0},
                zone_cold_storage_power_MW={"zone_0": 10.0, "zone_1": 0.0},
            ),
            "technologies": TechnologyConfig(
                sources={}, storage={"water_tank": TechnologyOverride()},
            ),
        })
        mi = assemble_model_input(config=cfg, weather=weather, demand_dict=demand_dict)
        np.testing.assert_array_equal(mi.zone_cold_storage_MWh, [50.0, 0.0])
        np.testing.assert_array_equal(mi.zone_cold_storage_power_MW, [10.0, 0.0])
        assert mi.storage_ids == ["water_tank", "cold_storage"]

    def test_waste_heat_factor_from_optimization_config(
        self, config, weather, demand_dict,
    ):
        """optimization.waste_heat_* 配置齐备 → [T] 曲线注入；部分配置 → None。"""
        cfg = config.model_copy(update={
            "optimization": OptimizationConfig(
                waste_heat_day_factor=1.0,
                waste_heat_night_factor=0.2,
                waste_heat_day_start_h=8,
                waste_heat_day_end_h=18,
            ),
        })
        mi = assemble_model_input(config=cfg, weather=weather, demand_dict=demand_dict)
        n_t = len(weather.T_out)
        assert mi.waste_heat_factor is not None
        assert mi.waste_heat_factor.shape == (n_t,)
        assert mi.waste_heat_factor[10] == 1.0
        assert mi.waste_heat_factor[0] == 0.2

        cfg_partial = config.model_copy(update={
            "optimization": OptimizationConfig(waste_heat_day_factor=1.0),
        })
        mi_partial = assemble_model_input(
            config=cfg_partial, weather=weather, demand_dict=demand_dict,
        )
        assert mi_partial.waste_heat_factor is None


class TestExtendWithSummerPeriods:
    """B3: 夏季充储代表时段并入投资典型日链——权重归一化、链扩展、
    溴化锂供冷需求、全年 TOU 电价链。"""

    def _config(self):
        return Config(
            meta=ScenarioMeta(id="test-b3", name="Test B3"),
            spatial=SpatialConfig(
                zones=[
                    ZoneConfig(
                        id="zone_a",
                        name="Zone A",
                        building_archetypes=[
                            BuildingArchetypeRef(
                                type="residential_heavy", count=10,
                                total_floor_area_m2=10000.0,
                            ),
                        ],
                    ),
                ],
                network=NetworkConfig(pipes=[]),
                heat_source_sites=[],
            ),
            temporal=TemporalConfig(
                heating_season=HeatingSeason(start="11-15", end="03-15"),
                n_typical_days=12,
            ),
            comfort=ComfortConfig(T_min=18.0, T_max=22.0),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices=FuelPrices(
                    natural_gas_CNY_per_MWh=300.0,
                    biomass_CNY_per_MWh=200.0,
                    coal_CNY_per_MWh=150.0,
                ),
                electricity_price_CNY_per_MWh=600.0,
                electricity_price_profile=[600.0] * 2000,
                grid_emission_factor_tCO2_per_MWh=0.57,
            ),
            network_params=NetworkParams(),
            technologies=TechnologyConfig(sources={}, storage={}),
            optimization=OptimizationConfig(include_summer_periods=True),
        )

    def _weather_full(self):
        from datetime import datetime

        import numpy as np

        n = 24 * 60  # 60 天：1 月（供暖季）+ 6 月（夏季）
        hours = []
        for d in range(60):
            for h in range(24):
                hours.append(datetime(2023, 1 if d < 30 else 6, (d % 30) + 1, h))
        T_out = np.where(
            np.array([ts.month for ts in hours]) == 1,
            0.0, 35.0,
        ).astype(float)
        return WeatherData(
            timestamps=hours,
            T_out=T_out,
            GHI=np.full(n, 400.0),
            DNI=None,
            DHI=None,
            relative_humidity=np.full(n, 0.6),
            wind_speed=np.full(n, 3.0),
            ground_temp=np.full(n, 10.0),
        )

    def test_extends_chain_with_peak_cooling_week(self):
        """2026-08-14 阶段 3：夏季代表时段 = 峰值周逐时包络日 + medoid 日
        （48h 夏季段——168h 全块 54-zone 投资 LP 超时降链后的充分形式）。"""

        from thermanexus.data.pipeline import _extend_with_summer_periods

        config = self._config()
        weather_full = self._weather_full()
        # 冬季：2 个典型日（季节切片索引 0..47），权重 [0.6, 0.4]
        winter_old_t = list(range(48))
        cluster_result = ([0, 1], [0.6, 0.4])
        winter_weather = WeatherData(
            timestamps=weather_full.timestamps[:48],
            T_out=weather_full.T_out[:48],
            GHI=weather_full.GHI[:48],
            DNI=None,
            DHI=None,
            relative_humidity=weather_full.relative_humidity[:48],
            wind_speed=weather_full.wind_speed[:48],
            ground_temp=weather_full.ground_temp[:48],
        )
        sliced_demand = {(t, "zone_a"): 100.0 for t in range(48)}

        merged_cluster, merged_demand, merged_weather, price = (
            _extend_with_summer_periods(
                config=config,
                weather_full=weather_full,
                lat=30.0,
                winter_typical_old_t=winter_old_t,
                cluster_result=cluster_result,
                model_input_weather=winter_weather,
                sliced_demand_dict=sliced_demand,
                n_heating_days=2,
            )
        )
        medoids, weights = merged_cluster
        # 2 冬季日 + 峰值周包络日 + medoid 日；权重归一化（分母 2+30）
        assert len(medoids) == 4
        assert len(weights) == 4
        assert sum(weights) == pytest.approx(1.0, rel=1e-9)
        # 夏季 2 天平分夏季权重（总和 = 30/32 不变）
        assert sum(weights[2:]) == pytest.approx(30.0 / 32.0, rel=1e-9)
        # 链 = 48h 冬季 + 24h 包络日 + 24h medoid 日
        assert len(merged_weather.T_out) == 48 + 48
        # 夏季段（末 48h）温度高 → 供冷热需求 > 0
        assert merged_weather.T_out[-48:].mean() > 30.0
        assert all(merged_demand[(t, "zone_a")] > 0.0 for t in range(48, 96))
        # 电价链：全年 profile 按典型日实际小时取价（存在即非 None）
        assert price is not None and len(price) == 96

    def test_peak_cooling_block_picks_max_window(self):
        """_peak_cooling_block：冷却段内 max 168h 块（平局取最早起点）。"""

        import numpy as np

        from thermanexus.data.pipeline import _PEAK_COOLING_WINDOW_HOURS, _peak_cooling_block

        n = 30 * 24  # 30 天冷却段
        demand_sum = np.zeros(n)
        demand_sum[10 * 24 : 11 * 24] = 100.0  # 第 10 天全天 100
        demand_sum[20 * 24 : 21 * 24] = 90.0  # 第 20 天全天 90
        cool_hours = np.arange(n)
        start = _peak_cooling_block(demand_sum, cool_hours, _PEAK_COOLING_WINDOW_HOURS)
        # 窗口 168h 须含第 10 天全部 24h（s+167 ≥ 263 → s ≥ 96）；含 100 峰的
        # 任何块 load 相同（2400 > 90 峰块）→ 平局取最早起点 = 96。
        assert start == 96
        assert start + _PEAK_COOLING_WINDOW_HOURS - 1 >= 10 * 24 + 23  # 含峰日全天
        # 窗口外溢出：冷却段不足窗口 → ValueError
        with pytest.raises(ValueError, match="峰值周窗口"):
            _peak_cooling_block(np.zeros(100), np.arange(100), _PEAK_COOLING_WINDOW_HOURS)

    def test_absent_summer_returns_unchanged(self):
        """全年气象无 6-8 月 → 跳过夏季扩展（原链不变）。"""
        from thermanexus.data.pipeline import _extend_with_summer_periods

        config = self._config()
        # 去掉夏季：全改 1 月
        from datetime import datetime

        hours = [
            datetime(2023, 1, (i // 24) % 28 + 1, i % 24) for i in range(24 * 40)
        ]
        import numpy as np

        weather_no_summer = WeatherData(
            timestamps=hours,
            T_out=np.full(len(hours), 0.0),
            GHI=np.zeros(len(hours)),
            DNI=None,
            DHI=None,
            relative_humidity=np.full(len(hours), 0.6),
            wind_speed=np.full(len(hours), 3.0),
            ground_temp=np.full(len(hours), 10.0),
        )
        winter_weather = WeatherData(
            timestamps=weather_no_summer.timestamps[:48],
            T_out=weather_no_summer.T_out[:48],
            GHI=weather_no_summer.GHI[:48],
            DNI=None,
            DHI=None,
            relative_humidity=weather_no_summer.relative_humidity[:48],
            wind_speed=weather_no_summer.wind_speed[:48],
            ground_temp=weather_no_summer.ground_temp[:48],
        )
        cluster_result = ([0, 1], [0.6, 0.4])
        sliced_demand = {(t, "zone_a"): 100.0 for t in range(48)}
        merged_cluster, merged_demand, merged_weather, price = (
            _extend_with_summer_periods(
                config=config,
                weather_full=weather_no_summer,
                lat=30.0,
                winter_typical_old_t=list(range(48)),
                cluster_result=cluster_result,
                model_input_weather=winter_weather,
                sliced_demand_dict=sliced_demand,
                n_heating_days=2,
            )
        )
        assert len(merged_cluster[0]) == 2
        assert len(merged_weather.T_out) == 48
        assert price is None


class TestSouthernSetbackWiring:
    """B5: run_scenario_pipeline 把 config.comfort.southern_setback 透传给
    需求生成（接线——机制本身在 test_demand.py 已测）。"""

    def _scenario_json(self, tmp_path, setback: bool) -> Path:
        import json

        from contracts import ScenarioModel
        from contracts.scenario import (
            ComfortConfig,
            EconomicParams,
            FuelPrices,
            HeatingSeason,
            NetworkConfig,
            NetworkParams,
            ScenarioMeta,
            SpatialConfig,
            TechnologyConfig,
            TemporalConfig,
            ZoneConfig,
        )

        scenario = ScenarioModel(
            meta=ScenarioMeta(id="test-b5", name="B5", created="2026-08-08"),
            spatial=SpatialConfig(
                zones=[ZoneConfig(id="0", name="Z0")],
                network=NetworkConfig(pipes=[]),
                heat_source_sites=[],
            ),
            temporal=TemporalConfig(
                heating_season=HeatingSeason(start="12-01", end="02-28"),
                n_typical_days=2,
            ),
            comfort=ComfortConfig(T_min=18.0, T_max=22.0, southern_setback=setback),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices=FuelPrices(
                    natural_gas_CNY_per_MWh=300.0,
                    biomass_CNY_per_MWh=200.0,
                    coal_CNY_per_MWh=150.0,
                ),
                electricity_price_CNY_per_MWh=600.0,
                grid_emission_factor_tCO2_per_MWh=0.57,
            ),
            network_params=NetworkParams(),
            technologies=TechnologyConfig(sources={}, storage={}),
            optimization=OptimizationConfig(),
        )
        path = tmp_path / "b5.json"
        path.write_text(
            json.dumps(json.loads(scenario.model_dump_json(by_alias=True))),
            encoding="utf-8",
        )
        return path

    def test_pipeline_passes_setback_flag(self, tmp_path, monkeypatch):
        """southern_setback=true 的场景 → generate_demand_profiles 收到 True。"""
        import thermanexus.data.demand as demand_mod

        captured: dict = {}

        def fake_demand(zones, T_out, I_solar, T_indoor,
                        southern_setback: bool = False, **_kw) -> dict:
            captured["southern_setback"] = southern_setback
            return {
                (t, z.id): 100.0
                for t in range(len(T_out))
                for z in zones
            }

        monkeypatch.setattr(
            demand_mod, "generate_demand_profiles", fake_demand
        )
        # 需求全平 → 聚类权重可算（2 典型日 = 全季节）
        from thermanexus.data.pipeline import run_scenario_pipeline

        run_scenario_pipeline(
            "test-b5", scenario_path=self._scenario_json(tmp_path, True)
        )
        assert captured["southern_setback"] is True

    def test_pipeline_passes_setback_flag_false_default(self, tmp_path, monkeypatch):
        """缺省（False）场景 → 透传 False（北方场景行为不变）。"""
        import thermanexus.data.demand as demand_mod

        captured: dict = {}

        def fake_demand(zones, T_out, I_solar, T_indoor,
                        southern_setback: bool = False, **_kw) -> dict:
            captured["southern_setback"] = southern_setback
            return {
                (t, z.id): 100.0
                for t in range(len(T_out))
                for z in zones
            }

        monkeypatch.setattr(
            demand_mod, "generate_demand_profiles", fake_demand
        )
        from thermanexus.data.pipeline import run_scenario_pipeline

        run_scenario_pipeline(
            "test-b5", scenario_path=self._scenario_json(tmp_path, False)
        )
        assert captured["southern_setback"] is False


class TestPeakDayModelInput:
    """PipelineResult.peak_day_model_input——全季 max 总需求日 24h 切片
    （I-1 管径峰值流量兜底的数据源，spec 2026-08-11）。"""

    def _scenario_json(
        self,
        tmp_path,
        *,
        cooling_demand: bool = False,
        archetype: str = "residential_heavy",
    ) -> Path:
        import json

        from contracts import ScenarioModel
        from contracts.scenario import (
            BuildingArchetypeRef,
            ComfortConfig,
            EconomicParams,
            FuelPrices,
            HeatingSeason,
            NetworkConfig,
            NetworkParams,
            OptimizationConfig,
            ScenarioMeta,
            SpatialConfig,
            TechnologyConfig,
            TemporalConfig,
            ZoneConfig,
        )

        scenario = ScenarioModel(
            meta=ScenarioMeta(
                id="test-peak-day", name="PeakDay", created="2026-08-11"
            ),
            spatial=SpatialConfig(
                zones=[
                    ZoneConfig(
                        id="0", name="Z0",
                        building_archetypes=[
                            BuildingArchetypeRef(
                                type=archetype, count=10,
                                total_floor_area_m2=10000.0,
                            ),
                        ],
                    ),
                ],
                network=NetworkConfig(pipes=[]),
                heat_source_sites=[],
            ),
            temporal=TemporalConfig(
                heating_season=HeatingSeason(start="12-01", end="02-28"),
                n_typical_days=5,
            ),
            comfort=ComfortConfig(T_min=18.0, T_max=22.0),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices=FuelPrices(
                    natural_gas_CNY_per_MWh=300.0,
                    biomass_CNY_per_MWh=200.0,
                    coal_CNY_per_MWh=150.0,
                ),
                electricity_price_CNY_per_MWh=600.0,
                grid_emission_factor_tCO2_per_MWh=0.57,
            ),
            network_params=NetworkParams(),
            technologies=TechnologyConfig(sources={}, storage={}),
            optimization=OptimizationConfig(cooling_demand=cooling_demand),
        )
        path = tmp_path / "peak_day.json"
        path.write_text(
            json.dumps(json.loads(scenario.model_dump_json(by_alias=True))),
            encoding="utf-8",
        )
        return path

    @staticmethod
    def _daily_total_kw(result) -> np.ndarray:
        """逐日（24h 完整日）总需求 [kW]——与实现同口径（weather 索引域）。"""
        zone_ids = [z.id for z in result.config.spatial.zones]
        full_n = len(result.weather.T_out)
        return np.array(
            [
                sum(
                    result.demand_dict.get((d * 24 + h, z), 0.0)
                    for h in range(24)
                    for z in zone_ids
                )
                for d in range(full_n // 24)
            ],
            dtype=float,
        )

    def test_peak_day_slice(self, tmp_path):
        """峰值日 24h 切片 = 全季 max 总需求日；切片内容/单位/气象对齐。"""
        from thermanexus.data.pipeline import run_scenario_pipeline

        result = run_scenario_pipeline(
            "test-peak-day", scenario_path=self._scenario_json(tmp_path),
            n_typical_days=5,
        )
        pdi = result.peak_day_model_input
        assert pdi is not None
        assert pdi.n_timesteps == 24
        zone_ids = [z.id for z in result.config.spatial.zones]
        assert pdi.demand.shape == (24, len(zone_ids))

        # 峰值日选择 = 全季 max 总需求日（demand_dict 值 kW，切片 MW——÷1000）
        daily_total_kw = self._daily_total_kw(result)
        peak_day = int(daily_total_kw.argmax())
        expected = np.array(
            [
                [
                    result.demand_dict.get((peak_day * 24 + h, z), 0.0) / 1000.0
                    for z in zone_ids
                ]
                for h in range(24)
            ]
        )
        np.testing.assert_allclose(pdi.demand, expected)
        # 切片日总需求 = 全季 max 日总需求（MW 口径一致）
        assert pdi.demand.sum() == pytest.approx(daily_total_kw[peak_day] / 1000.0)
        # 气象切片与需求同日对齐（峰值日辅助 LP 的 T_ambient 一致性）
        np.testing.assert_array_equal(
            pdi.T_ambient,
            result.weather.T_out[peak_day * 24 : peak_day * 24 + 24],
        )

    def test_slice_peak_matches_peak_day_hourly(self, tmp_path):
        """切片内峰值 = 峰值日逐时总需求的 max（kW→MW 换算一致）。

        注：spec 峰值日 = max **总需求**日，非 max 小时日——全季最大小时
        与峰值日小时可相差 kW 级（实测 day 49 23:00 = 1329.38 kW vs
        day 40 峰值日小时峰值 1318.33 kW，差 11.05 kW / 0.84%；日总差
        1.35%），op 全季可行性门槛作最终认证（spec §2.1b）。
        """
        from thermanexus.data.pipeline import run_scenario_pipeline

        result = run_scenario_pipeline(
            "test-peak-day", scenario_path=self._scenario_json(tmp_path),
            n_typical_days=5,
        )
        pdi = result.peak_day_model_input
        assert pdi is not None
        zone_ids = [z.id for z in result.config.spatial.zones]
        daily_total_kw = self._daily_total_kw(result)
        peak_day = int(daily_total_kw.argmax())
        peak_day_hourly_kw = [
            sum(
                result.demand_dict.get((peak_day * 24 + h, z), 0.0)
                for z in zone_ids
            )
            for h in range(24)
        ]
        assert pdi.demand.sum(axis=1).max() == pytest.approx(
            max(peak_day_hourly_kw) / 1000.0
        )

    def test_cooling_demand_scenario_has_peak_day(self, tmp_path):
        """cooling_demand=true（demand_dict 拼接制冷段键）同样有峰值日
        切片——峰值域限定供热季（weather 索引域），与 C1b 同源。"""
        from thermanexus.data.pipeline import run_scenario_pipeline

        result = run_scenario_pipeline(
            "test-peak-day",
            scenario_path=self._scenario_json(
                tmp_path, cooling_demand=True, archetype="commercial",
            ),
            n_typical_days=5,
        )
        pdi = result.peak_day_model_input
        assert pdi is not None
        assert pdi.n_timesteps == 24
        zone_ids = [z.id for z in result.config.spatial.zones]
        assert pdi.demand.shape == (24, len(zone_ids))

        daily_total_kw = self._daily_total_kw(result)
        peak_day = int(daily_total_kw.argmax())
        expected = np.array(
            [
                [
                    result.demand_dict.get((peak_day * 24 + h, z), 0.0) / 1000.0
                    for z in zone_ids
                ]
                for h in range(24)
            ]
        )
        np.testing.assert_allclose(pdi.demand, expected)
        assert pdi.demand.sum() == pytest.approx(daily_total_kw[peak_day] / 1000.0)

    def test_none_below_24h_weather(self, tmp_path, monkeypatch):
        """全季数据不足 24h → peak_day_model_input = None（向后兼容）。"""
        from datetime import datetime, timedelta

        import thermanexus.data.weather as weather_mod
        from thermanexus.data.pipeline import run_scenario_pipeline
        from thermanexus.data.weather import WeatherData

        start = datetime(2023, 12, 1)
        timestamps = [start + timedelta(hours=h) for h in range(12)]

        def fake_load_weather(
            lat, lon, year,
            season_start="10-15", season_end="04-15",
            full_year=False, data_root=None,
        ):
            return WeatherData(
                timestamps=timestamps,
                T_out=np.linspace(0.0, -5.0, 12),
                GHI=np.zeros(12),
                DNI=None,
                DHI=None,
                relative_humidity=np.full(12, 0.6),
                wind_speed=np.full(12, 3.0),
                ground_temp=np.full(12, 8.0),
            )

        monkeypatch.setattr(weather_mod, "load_weather", fake_load_weather)
        result = run_scenario_pipeline(
            "test-peak-day", scenario_path=self._scenario_json(tmp_path),
            n_typical_days=5,
        )
        assert result.peak_day_model_input is None


_HAS_XIAN_54 = (
    Path(__file__).resolve().parents[1] / "data/derived/xian-54-001/scenario.json"
).exists()


@pytest.fixture(scope="class")
def xian54_pipeline_result():
    from thermanexus.data.pipeline import run_scenario_pipeline

    return run_scenario_pipeline("xian-54-001", n_typical_days=5)


@pytest.mark.skipif(not _HAS_XIAN_54, reason="xian-54-001 derived scenario not present")
class TestTReqPeakAssembly:
    """run_scenario_pipeline 装配 t_req_peak（spec 2026-08-11 Task 1）。

    xian-54-001 最冷日 T_out=-8.4°C → HeatingCurve（radiator 默认曲线）所需
    供水温度 ≈82.7°C——op 全季 infeasible 根因的温度分级容量数据源。
    """

    def test_t_req_peak_assembled_in_model_input(self, xian54_pipeline_result):
        """投资 LP 输入（典型日切片 ModelInput）携带全季最冷日供水温度。"""
        from contracts import HeatingCurve

        mi = xian54_pipeline_result.model_input
        assert mi.t_req_peak is not None
        # 自洽：与 HeatingCurve 手算同源（_base_model C6 feasible 口径）
        curve = HeatingCurve.resolve(xian54_pipeline_result.config.network_params)
        expected = curve.t_supply(
            float(xian54_pipeline_result.weather.T_out.min())
        )
        assert mi.t_req_peak == pytest.approx(expected, rel=1e-9)
        # 文档锚点：xian-54-001 最冷日 T_out=-8.4°C → ≈82.7°C
        assert mi.t_req_peak == pytest.approx(82.7, rel=0.01)

    def test_t_req_peak_in_peak_day_model_input(self, xian54_pipeline_result):
        """全季峰值日 24h 切片（slice_time 路径）同样携带 t_req_peak。"""
        assert xian54_pipeline_result.peak_day_model_input is not None
        assert xian54_pipeline_result.peak_day_model_input.t_req_peak == pytest.approx(
            82.7, rel=0.01
        )


class TestThreeLevelHierarchyAssembly:
    """Phase 4: assemble_model_input 装配三级层次映射（station/zone/super-zone）。"""

    @pytest.fixture
    def config_hierarchy(self):
        """2 zones × 2 stations each × 1 super-zone 的层次结构。"""
        return Config(
            meta=ScenarioMeta(id="test-hier", name="Hierarchy"),
            spatial=SpatialConfig(
                zones=[
                    ZoneConfig(
                        id="z0", name="Zone 0", super_zone_id="sz0",
                        stations=[
                            StationDef(
                                id="s0", zone_id="z0", super_zone_id="sz0",
                                centroid_lon=108.0, centroid_lat=34.0,
                            ),
                            StationDef(
                                id="s1", zone_id="z0", super_zone_id="sz0",
                                centroid_lon=108.1, centroid_lat=34.1,
                            ),
                        ],
                    ),
                    ZoneConfig(
                        id="z1", name="Zone 1", super_zone_id="sz0",
                        stations=[
                            StationDef(
                                id="s2", zone_id="z1", super_zone_id="sz0",
                                centroid_lon=108.2, centroid_lat=34.2,
                            ),
                            StationDef(
                                id="s3", zone_id="z1", super_zone_id="sz0",
                                centroid_lon=108.3, centroid_lat=34.3,
                            ),
                        ],
                    ),
                ],
                network=NetworkConfig(pipes=[]),
                stations=[
                    StationDef(
                        id="s0", zone_id="z0", super_zone_id="sz0",
                        centroid_lon=108.0, centroid_lat=34.0,
                    ),
                    StationDef(
                        id="s1", zone_id="z0", super_zone_id="sz0",
                        centroid_lon=108.1, centroid_lat=34.1,
                    ),
                    StationDef(
                        id="s2", zone_id="z1", super_zone_id="sz0",
                        centroid_lon=108.2, centroid_lat=34.2,
                    ),
                    StationDef(
                        id="s3", zone_id="z1", super_zone_id="sz0",
                        centroid_lon=108.3, centroid_lat=34.3,
                    ),
                ],
                super_zones=[
                    SuperZoneConfig(id="sz0", zones=[]),
                ],
            ),
            temporal=TemporalConfig(
                heating_season=HeatingSeason(start="11-15", end="03-15"),
                n_typical_days=12,
            ),
            comfort=ComfortConfig(T_min=18.0, T_max=22.0),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices=FuelPrices(
                    natural_gas_CNY_per_MWh=300.0,
                    biomass_CNY_per_MWh=200.0,
                    coal_CNY_per_MWh=150.0,
                ),
                electricity_price_CNY_per_MWh=600.0,
                grid_emission_factor_tCO2_per_MWh=0.57,
            ),
            network_params=NetworkParams(),
            technologies=TechnologyConfig(sources={}, storage={}),
            optimization=OptimizationConfig(),
        )

    @pytest.fixture
    def weather_h(self):
        from datetime import datetime

        n = 168
        rng = np.random.default_rng(42)
        return WeatherData(
            timestamps=[datetime(2026, 1, 15, h % 24) for h in range(n)],
            T_out=rng.uniform(-10, 10, size=n).astype(float),
            GHI=rng.uniform(0, 600, size=n).astype(float),
            DNI=None, DHI=None,
            relative_humidity=np.full(n, 0.6),
            wind_speed=np.full(n, 3.0),
            ground_temp=np.full(n, 8.0),
        )

    @pytest.fixture
    def demand_dict_h(self, weather_h, config_hierarchy):
        return {
            (t, z.id): 100.0
            for t in range(len(weather_h.T_out))
            for z in config_hierarchy.spatial.zones
        }

    def test_hierarchy_ids_assembled(self, config_hierarchy, weather_h, demand_dict_h):
        """station_ids / super_zone_ids 从 config.spatial 正确提取。"""
        mi = assemble_model_input(
            config=config_hierarchy, weather=weather_h, demand_dict=demand_dict_h,
        )
        assert mi.station_ids == ["s0", "s1", "s2", "s3"]
        assert mi.super_zone_ids == ["sz0"]

    def test_hierarchy_maps_assembled(self, config_hierarchy, weather_h, demand_dict_h):
        """station_to_zone / zone_to_super_zone 映射正确。"""
        mi = assemble_model_input(
            config=config_hierarchy, weather=weather_h, demand_dict=demand_dict_h,
        )
        assert mi.station_to_zone == {
            "s0": "z0", "s1": "z0", "s2": "z1", "s3": "z1",
        }
        assert mi.zone_to_super_zone == {"z0": "sz0", "z1": "sz0"}

    def test_hierarchy_propagated_in_slice_time(
        self, config_hierarchy, weather_h, demand_dict_h,
    ):
        """slice_time 传播层次映射（MPC 48h 子切片不丢）。"""
        mi = assemble_model_input(
            config=config_hierarchy, weather=weather_h, demand_dict=demand_dict_h,
        )
        sl = mi.slice_time(0, 48)
        assert sl.station_ids == ["s0", "s1", "s2", "s3"]
        assert sl.super_zone_ids == ["sz0"]
        assert sl.station_to_zone == mi.station_to_zone
        assert sl.zone_to_super_zone == mi.zone_to_super_zone

    def test_backward_compat_no_hierarchy(self, weather_h, demand_dict_h):
        """无 station/super-zone → 空列表/字典（旧场景逐位兼容）。"""
        cfg = Config(
            meta=ScenarioMeta(id="test-legacy", name="Legacy"),
            spatial=SpatialConfig(
                zones=[
                    ZoneConfig(id="z0", name="Zone 0"),
                    ZoneConfig(id="z1", name="Zone 1"),
                ],
                network=NetworkConfig(pipes=[]),
            ),
            temporal=TemporalConfig(
                heating_season=HeatingSeason(start="11-15", end="03-15"),
                n_typical_days=12,
            ),
            comfort=ComfortConfig(T_min=18.0, T_max=22.0),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices=FuelPrices(
                    natural_gas_CNY_per_MWh=300.0,
                    biomass_CNY_per_MWh=200.0,
                    coal_CNY_per_MWh=150.0,
                ),
                electricity_price_CNY_per_MWh=600.0,
                grid_emission_factor_tCO2_per_MWh=0.57,
            ),
            network_params=NetworkParams(),
            technologies=TechnologyConfig(sources={}, storage={}),
            optimization=OptimizationConfig(),
        )
        mi = assemble_model_input(
            config=cfg, weather=weather_h, demand_dict=demand_dict_h,
        )
        assert mi.station_ids == []
        assert mi.super_zone_ids == []
        assert mi.station_to_zone == {}
        assert mi.zone_to_super_zone == {}
