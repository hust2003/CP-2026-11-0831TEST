"""用 CABR 建研能碳云平台默认参数验证 1R1C 模型。

2026-06-15 实测 aihvac.online 抓取。
"""
import pytest

from tests.fixtures.cabr_platform_defaults import (
    BUILDING_LOAD_BEIJING_OFFICE,
    BUILDING_LOAD_BEIJING_OFFICE_LUMPED,
    CABR_CITIES,
    MULTI_ENERGY_SYSTEM_DEFAULTS,
    THERMOELECTRIC_COOPT_DEFAULTS,
)
from thermanexus.physics.building import Building1R1C, BuildingParams


class TestBuildingParamsFromCabrDefaults:
    """BuildingParams 接受 CABR 集总值构造，不抛异常。"""

    def test_lumped_params_construct(self):
        p = BuildingParams(**BUILDING_LOAD_BEIJING_OFFICE_LUMPED)
        assert p.floor_area_m2 == 7455.0
        assert p.volume_m3 == 29329
        assert 0.0 < p.window_to_wall_ratio < 1.0

    def test_lumped_params_produce_reasonable_fluxes(self):
        bld = Building1R1C(BuildingParams(**BUILDING_LOAD_BEIJING_OFFICE_LUMPED))
        # 北京冬季设计温度 ~-9°C
        q_trans = bld.transmission_loss(-9.0)
        q_vent = bld.ventilation_loss(-9.0)
        # 含窗加权 U 的集总值在 -9°C 时传热+通风损失约 341 kW（2026-08-16
        # P1-1 通风单位修正 /1000→/3600 后：通风项 171 kW——旧 /1000 高估
        # 3.6×）。CABR TRNSYS 为 422 kW（TRNSYS 计入太阳得热+内热抵消+
        # 逐时动态）；1R1C 稳态仅计算总热损失，合理量级即可
        assert 250 < q_trans + q_vent < 500, f"got {q_trans + q_vent:.0f} kW"

    def test_internal_gains_at_full_schedule(self):
        bld = Building1R1C(BuildingParams(**BUILDING_LOAD_BEIJING_OFFICE_LUMPED))
        q_int = bld.internal_gains(schedule_factor=1.0)
        # 7455 m² × 5 W/m² / 1000 = 37.3 kW
        assert 30 < q_int < 50


class TestCabrCityCoordinates:
    """7 个城市坐标有效。"""

    @pytest.mark.parametrize("city,lat,lng", [
        ("Beijing", 39.9, 116.4),
        ("Harbin", 45.75, 126.63),
        ("Shanghai", 31.23, 121.47),
        ("Guangzhou", 23.13, 113.26),
    ])
    def test_coordinates_in_range(self, city, lat, lng):
        assert city in CABR_CITIES
        assert CABR_CITIES[city] == (lat, lng)


class TestMultiEnergyDefaults:
    """多能源系统默认参数合理性。"""

    def test_capacities_positive(self):
        caps = MULTI_ENERGY_SYSTEM_DEFAULTS["capacities_kW"]
        for name, val in caps.items():
            if name != "storage_tank_m3":
                assert val > 0, f"{name} should be positive"

    def test_cop_values_physical(self):
        cops = MULTI_ENERGY_SYSTEM_DEFAULTS["cop"]
        for name, cop in cops.items():
            assert 1.5 < cop < 10.0, f"{name} COP={cop} out of physical range"

    def test_carbon_factor_positive(self):
        cf = MULTI_ENERGY_SYSTEM_DEFAULTS["carbon_factors"]
        assert cf["electricity_kg_per_kWh"] == pytest.approx(0.5306)
        assert cf["gas_kg_per_m3"] > 0


class TestThermoelectricDefaults:
    """热电协同策略参数合理性。"""

    def test_storage_rates_in_range(self):
        ts = THERMOELECTRIC_COOPT_DEFAULTS["thermal_storage"]
        assert 0 < ts["charge_rate"] <= 1.0
        assert 0 < ts["discharge_rate"] <= 1.0

    def test_battery_efficiency_in_range(self):
        bat = THERMOELECTRIC_COOPT_DEFAULTS["battery"]
        assert 0.5 < bat["efficiency"] <= 1.0
        assert bat["capacity_kWh"] > 0


class TestEndToEndRegression:
    """端到端：用 CABR 朝向分解参数聚合为集总值，验证一致性。"""

    def test_orientation_lumped_U_value(self):
        d = BUILDING_LOAD_BEIJING_OFFICE
        walls = d["wall_areas_m2"]
        Ks = d["wall_K_W_per_m2K"]
        total_area = sum(walls.values())
        # 墙体面积加权平均 U (不含窗户)
        U_wall_only = sum(walls[ori] * Ks[ori] for ori in walls) / total_area
        # 墙体 K 值均 ~0.5, 屋顶 ~0.45 → 加权 ≈0.494
        assert U_wall_only == pytest.approx(0.494, rel=0.01)
        # 含窗户后 U 值升至 ~0.99 (已在 LUMPED fixture 中验证)

    def test_orientation_window_wall_ratio(self):
        d = BUILDING_LOAD_BEIJING_OFFICE
        A_win = sum(d["window_areas_m2"].values())
        A_env = sum(d["wall_areas_m2"].values())
        wwr = A_win / A_env
        expected = BUILDING_LOAD_BEIJING_OFFICE_LUMPED["window_to_wall_ratio"]
        assert wwr == pytest.approx(expected, rel=0.01)
