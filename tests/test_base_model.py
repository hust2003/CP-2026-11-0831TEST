"""_build_base_model 共享 LP 框架的测试。"""

import numpy as np
import pyomo.environ as pyo
import pytest


class DummyZone:
    def __init__(self, zone_id):
        self.id = zone_id


class DummySiting:
    solar_max_mw = 10.0
    water_source_available = True
    waste_heat_max_mw = 0.0
    aquifer_available = False
    borehole_available = False
    gas_available = True

class DummyPipe:
    def __init__(self, from_z, to_z, length):
        self.from_zone = from_z
        self.to_zone = to_z
        self.length_m = length


class DummyNetwork:
    pipes = []


class DummyComfort:
    T_min = 18
    T_max = 22


class DummyNetworkParams:
    heat_loss_coefficient_W_per_mK_default = 0.6
    supply_temp_C = 110
    ground_temp_C = 10
    emission_type = "radiator"
    heating_curve = None


class DummyFuel:
    coal_CNY_per_MWh = 120
    natural_gas_CNY_per_MWh = 200
    biomass_CNY_per_MWh = 150


class DummyEconomic:
    discount_rate = 0.05
    carbon_price_CNY_per_tCO2 = 0.0
    grid_emission_factor_tCO2_per_MWh = 0.5
    electricity_price_CNY_per_MWh = 650
    fuel_prices = DummyFuel()


class DummyTechOverride:
    def __init__(self, enabled=True):
        self.enabled = enabled
        self.is_existing = False
        self.overrides = {}
        self.overrides_enabled = []


class DummyTech:
    def __init__(self, source_ids, storage_ids):
        self.sources = {s: DummyTechOverride() for s in source_ids}
        self.storage = {s: DummyTechOverride() for s in storage_ids}


class DummyConfig:
    def __init__(self, zone_ids, source_ids, storage_ids):
        self.spatial = type("Sp", (), {
            "zones": [DummyZone(z) for z in zone_ids],
            "network": DummyNetwork(),
        })()
        self.technologies = DummyTech(source_ids, storage_ids)
        self.comfort = DummyComfort()
        self.network_params = DummyNetworkParams()
        self.economic = DummyEconomic()
        self.techno_economic = None


def test_base_model_has_sets_and_params():
    """_build_base_model creates all required sets, params, and shared vars."""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1", "z2"]
    source_ids = ["coal_chp", "gas_boiler"]
    storage_ids = ["water_tank"]
    n_t = 3

    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )
    config = DummyConfig(zone_ids, source_ids, storage_ids)

    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    # Sets
    assert list(model.T) == list(range(n_t))
    assert list(model.Z) == zone_ids
    assert list(model.I) == source_ids
    assert list(model.S) == storage_ids

    # Shared vars（S1 T2：x_transfer 区对抽象已替换为显式管段流 q±）
    assert hasattr(model, "x_out")
    assert hasattr(model, "x_charge")
    assert hasattr(model, "x_discharge")
    assert hasattr(model, "x_soc")
    assert hasattr(model, "q_plus")
    assert hasattr(model, "q_minus")
    assert hasattr(model, "w_p")
    assert not hasattr(model, "x_transfer")
    assert not hasattr(model, "x_transfer_delivered")

    # Key params
    assert hasattr(model, "demand")
    assert hasattr(model, "T_ambient")
    assert hasattr(model, "electricity_price")
    assert hasattr(model, "fuel_cost")
    assert hasattr(model, "efficiency")
    assert hasattr(model, "ramp_rate")
    assert hasattr(model, "comfort_T_min")
    assert hasattr(model, "comfort_T_max")

    # No building params → no x_T_indoor
    assert not hasattr(model, "x_T_indoor")


def test_base_model_with_building_params_creates_indoor_temp():
    """x_T_indoor is created when building thermal params are provided."""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1", "z2"]
    source_ids = ["coal_chp"]
    storage_ids = []
    n_t = 3

    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
        building_C_MW_per_K_per_h=np.array([5.0, 3.0]),
        building_UA_MW_per_K=np.array([2.0, 1.5]),
        building_T_setpoint_C=np.array([20.0, 20.0]),
    )
    config = DummyConfig(zone_ids, source_ids, storage_ids)

    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    # x_T_indoor exists when building params provided
    assert hasattr(model, "x_T_indoor")
    assert hasattr(model, "building_C_MW_per_K_per_h")
    assert hasattr(model, "building_UA_MW_per_K")
    assert hasattr(model, "T_setpoint_z")
    assert hasattr(model, "T_indoor_init")

    # Comfort constraint is active (bounds + init)
    assert hasattr(model, "comfort_lower")
    assert hasattr(model, "comfort_upper")
    assert hasattr(model, "comfort_init")


def test_base_model_cooling_params_mount_when_injected():
    """方案 A（2026-08-13）：制冷数组注入 → 挂载制冷 C/UA/T_set [Z] Param
    + cooling_mask_t [T] Param（C2 制冷步切换的数据源）。

    cooling_mask_t 按位置对齐模型时间步（enumerate(model.T)，与 C7
    comfort_cooling_mask 同模式——MPC 切片 slice_time 保留全局时间步）。
    """
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1", "z2"]
    source_ids = ["coal_chp"]
    storage_ids = []
    n_t = 3

    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
        building_C_MW_per_K_per_h=np.array([5.0, 3.0]),
        building_UA_MW_per_K=np.array([2.0, 1.5]),
        building_T_setpoint_C=np.array([20.0, 20.0]),
        building_C_cooling_MW_per_K_per_h=np.array([4.0, 2.0]),
        building_UA_cooling_MW_per_K=np.array([1.0, 0.8]),
        building_T_setpoint_cooling_C=np.array([26.0, 26.0]),
        cooling_mask=np.array([0.0, 1.0, 0.0]),
    )
    config = DummyConfig(zone_ids, source_ids, storage_ids)

    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    assert hasattr(model, "building_C_cooling_MW_per_K_per_h")
    assert hasattr(model, "building_UA_cooling_MW_per_K")
    assert hasattr(model, "T_setpoint_cooling_z")
    assert hasattr(model, "cooling_mask_t")
    # 值注入 + 位置对齐（t=1 制冷步 mask=1）
    assert pyo.value(model.building_C_cooling_MW_per_K_per_h["z1"]) == 4.0
    assert pyo.value(model.building_UA_cooling_MW_per_K["z2"]) == 0.8
    assert pyo.value(model.T_setpoint_cooling_z["z1"]) == 26.0
    assert pyo.value(model.cooling_mask_t[0]) == 0
    assert pyo.value(model.cooling_mask_t[1]) == 1
    assert pyo.value(model.cooling_mask_t[2]) == 0


def test_base_model_cooling_params_not_mounted_when_absent():
    """方案 A：制冷数组 None → 不挂载制冷 Param / cooling_mask_t——
    既有行为逐位不变（供热步 C2 门控 hasattr 恒 False）。"""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1", "z2"]
    source_ids = ["coal_chp"]
    storage_ids = []
    n_t = 3

    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
        building_C_MW_per_K_per_h=np.array([5.0, 3.0]),
        building_UA_MW_per_K=np.array([2.0, 1.5]),
        building_T_setpoint_C=np.array([20.0, 20.0]),
        # 制冷数组 + mask 均不注入（旧场景形态）
    )
    config = DummyConfig(zone_ids, source_ids, storage_ids)

    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    assert not hasattr(model, "building_C_cooling_MW_per_K_per_h")
    assert not hasattr(model, "building_UA_cooling_MW_per_K")
    assert not hasattr(model, "T_setpoint_cooling_z")
    assert not hasattr(model, "cooling_mask_t")


def test_source_t_max_param_injected():
    """source_t_max Param is created from grade (naming-convention fallback)."""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1"]
    # coal → high grade → 120°C; air_source_hp → low grade → 55°C
    source_ids = ["coal_chp", "air_source_hp"]
    storage_ids = []
    n_t = 3

    mi = ModelInput(
        demand=np.ones((n_t, 1)) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )
    config = DummyConfig(zone_ids, source_ids, storage_ids)
    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    assert hasattr(model, "source_t_max")
    assert pyo.value(model.source_t_max["coal_chp"]) == 120.0
    assert pyo.value(model.source_t_max["air_source_hp"]) == 55.0


def test_feasible_matrix_injected():
    """feasible[T,I] Param is created from heating curve + source_t_max."""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1"]
    source_ids = ["coal_chp", "air_source_hp"]
    storage_ids = []
    n_t = 3

    # Very cold → high T_req → only coal_chp (120°C) is feasible
    mi = ModelInput(
        demand=np.ones((n_t, 1)) * 100,
        T_ambient=np.full(n_t, -15.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )
    config = DummyConfig(zone_ids, source_ids, storage_ids)
    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    assert hasattr(model, "feasible")
    for t in model.T:
        assert pyo.value(model.feasible[t, "coal_chp"]) == 1.0
        assert pyo.value(model.feasible[t, "air_source_hp"]) == 0.0


def test_feasible_matrix_warm_ambient():
    """At warm ambient, even low-grade sources are feasible."""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1"]
    source_ids = ["coal_chp", "air_source_hp"]
    storage_ids = []
    n_t = 3

    # Warm → low T_req (30°C) → both sources feasible
    mi = ModelInput(
        demand=np.ones((n_t, 1)) * 100,
        T_ambient=np.full(n_t, 20.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )
    config = DummyConfig(zone_ids, source_ids, storage_ids)
    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    for t in model.T:
        assert pyo.value(model.feasible[t, "coal_chp"]) == 1.0
        assert pyo.value(model.feasible[t, "air_source_hp"]) == 1.0


def test_grid_vars_injected_for_electric_sources():
    """x_grid_import / x_grid_export exist when grid-electric sources present."""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1"]
    source_ids = ["air_source_hp"]
    storage_ids = []
    n_t = 3

    mi = ModelInput(
        demand=np.ones((n_t, 1)) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )
    config = DummyConfig(zone_ids, source_ids, storage_ids)
    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    assert hasattr(model, "x_grid_import")
    assert hasattr(model, "x_grid_export")


def test_no_grid_vars_for_combustion_only():
    """No grid vars when only combustion sources exist."""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1"]
    source_ids = ["coal_chp", "gas_boiler"]
    storage_ids = []
    n_t = 3

    mi = ModelInput(
        demand=np.ones((n_t, 1)) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )
    config = DummyConfig(zone_ids, source_ids, storage_ids)
    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    assert not hasattr(model, "x_grid_import")
    assert not hasattr(model, "x_grid_export")


class DummySourceParams:
    def __init__(self, grade="medium", decay_schedule=None, efficiency=0.9):
        self.grade = grade
        self.decay_schedule = decay_schedule
        self.efficiency = efficiency
        self.emission_factor_tCO2_per_MWh = 0.0
        self.ramp_rate_pct_per_h = 0.1
        self.min_load_pct = 0.0
        self.source_type = "new"
        self.biomass_annual_mwh = None


class DummyTechnoEconomic:
    def __init__(self, source_params, storage_params=None):
        self.source_params = source_params
        self.storage_params = storage_params if storage_params is not None else {}


class DummyStorageParams:
    def __init__(
        self,
        rte=0.85,
        self_discharge_rate_per_h=0.002,
        capacity_MWh=100.0,
        charge_temp_threshold_C=None,
        c_rate=0.3,
    ):
        self.rte = rte
        self.self_discharge_rate_per_h = self_discharge_rate_per_h
        self.capacity_MWh = capacity_MWh
        self.charge_temp_threshold_C = charge_temp_threshold_C
        self.c_rate = c_rate


class DummyConfigWithDecay(DummyConfig):
    def __init__(self, zone_ids, source_ids, storage_ids, source_params, storage_params=None):
        super().__init__(zone_ids, source_ids, storage_ids)
        self.techno_economic = DummyTechnoEconomic(source_params, storage_params)


def test_decay_schedule_applied_to_capacity():
    """decay_schedule first-year factor scales x_capacity."""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1"]
    source_ids = ["coal_chp"]
    storage_ids = []
    n_t = 3

    mi = ModelInput(
        demand=np.ones((n_t, 1)) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )
    source_params = {"coal_chp": DummySourceParams(decay_schedule=[0.95, 0.9])}
    config = DummyConfigWithDecay(zone_ids, source_ids, storage_ids, source_params)
    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    # x_capacity should be 1e9 * 0.95 (first-year decay)
    assert abs(pyo.value(model.x_capacity["coal_chp", "z1"]) - 1e9 * 0.95) < 1e-3


def test_storage_params_read_from_catalogue():
    """storage_rte / self_discharge / cap 应从 techno_economic.storage_params 读取。"""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1"]
    source_ids = ["gas_boiler"]
    storage_ids = ["water_tank", "pit_storage"]
    n_t = 3

    mi = ModelInput(
        demand=np.ones((n_t, 1)) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )
    storage_params = {
        "water_tank": DummyStorageParams(
            rte=0.75, self_discharge_rate_per_h=0.001, capacity_MWh=500.0
        ),
        "pit_storage": DummyStorageParams(
            rte=0.70, self_discharge_rate_per_h=0.0004, capacity_MWh=2000.0
        ),
    }
    config = DummyConfigWithDecay(zone_ids, source_ids, storage_ids, {}, storage_params)
    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    assert pyo.value(model.storage_rte["water_tank"]) == pytest.approx(0.75)
    assert pyo.value(model.storage_rte["pit_storage"]) == pytest.approx(0.70)
    assert pyo.value(model.storage_self_discharge["water_tank"]) == pytest.approx(0.001)
    assert pyo.value(model.storage_self_discharge["pit_storage"]) == pytest.approx(0.0004)
    assert pyo.value(model.storage_cap["water_tank", "z1"]) == pytest.approx(500.0)
    assert pyo.value(model.storage_cap["pit_storage", "z1"]) == pytest.approx(2000.0)


def test_storage_params_fallback_when_catalogue_missing():
    """catalogue 缺失 storage 项时回退原默认 0.88 / 0.002 / 100。"""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1"]
    source_ids = ["gas_boiler"]
    storage_ids = ["water_tank"]
    n_t = 3

    mi = ModelInput(
        demand=np.ones((n_t, 1)) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )
    config = DummyConfig(zone_ids, source_ids, storage_ids)  # techno_economic=None
    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    assert pyo.value(model.storage_rte["water_tank"]) == pytest.approx(0.88)
    assert pyo.value(model.storage_self_discharge["water_tank"]) == pytest.approx(0.002)
    assert pyo.value(model.storage_cap["water_tank", "z1"]) == pytest.approx(100.0)


def test_storage_charge_temp_threshold_injected_for_tces():
    """C12 门控阈值应从 catalogue 注入，TCES 启用时约束激活。"""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model

    zone_ids = ["z1"]
    source_ids = ["coal_chp"]
    storage_ids = ["thermochemical"]
    n_t = 3

    mi = ModelInput(
        demand=np.ones((n_t, 1)) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )
    storage_params = {"thermochemical": DummyStorageParams(charge_temp_threshold_C=150.0)}
    config = DummyConfigWithDecay(zone_ids, source_ids, storage_ids, {}, storage_params)
    model = _build_base_model(config, mi, ["capacity", "storage_dynamics", "high_grade"])

    assert hasattr(model, "storage_charge_temp_threshold")
    assert (
        pyo.value(model.storage_charge_temp_threshold["thermochemical"])
        == pytest.approx(150.0)
    )
    assert hasattr(model, "high_grade_source"), "C12 约束应随阈值注入而激活"


def test_cluster_weights_activates_seasonal_storage():
    """cluster_weights injected → seasonal_soc_link constraint exists."""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model

    zone_ids = ["z0"]
    source_ids = ["gas_boiler"]
    storage_ids = ["water_tank"]
    n_t = 72

    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 50.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
        cluster_weights=[0.5, 0.3, 0.2],
    )
    config = DummyConfig(zone_ids, source_ids, storage_ids)

    m = _build_base_model(config, mi, ["capacity", "seasonal_storage"])

    assert hasattr(m, "cluster_weights"), "cluster_weights Param not injected"
    assert len(m.cluster_weights) == 3, f"Expected 3 weights, got {len(m.cluster_weights)}"
    assert pyo.value(m.cluster_weights[0]) == 0.5
    assert pyo.value(m.cluster_weights[1]) == 0.3
    assert pyo.value(m.cluster_weights[2]) == 0.2

    # seasonal_storage should have created seasonal_soc_link constraint
    assert hasattr(m, "seasonal_soc_link"), "seasonal_soc_link constraint not created"


def test_source_grade_catalogue_overrides_naming():
    """技术目录显式指定的 grade 应覆盖命名约定。"""
    from contracts.scenario import SourceParams
    from thermanexus.optimization._base_model import _source_grade

    class FakeTechnoEconomic:
        source_params = {
            "air_source_hp": SourceParams(name="air_source_hp", grade="medium")
        }

    class FakeConfig:
        techno_economic = FakeTechnoEconomic()

    grade = _source_grade("air_source_hp", FakeConfig())
    assert grade == "medium", f"Expected 'medium', got {grade!r}"


def test_source_grade_catalogue_default_does_not_override_naming():
    """目录默认 grade（未显式设置）不得覆盖命名推断。"""
    from contracts.scenario import SourceParams
    from thermanexus.optimization._base_model import _source_grade

    class FakeTechnoEconomic:
        source_params = {
            "coal_chp": SourceParams(name="coal_chp", capex_CNY_per_kW=3500.0)
        }

    class FakeConfig:
        techno_economic = FakeTechnoEconomic()

    # coal_chp 在目录中存在但 grade 未显式设置 → 命名推断 "high"
    grade = _source_grade("coal_chp", FakeConfig())
    assert grade == "high", f"Expected 'high', got {grade!r}"


def test_source_grade_fallback_when_no_catalogue():
    """无技术目录时回退到命名约定。"""
    from thermanexus.optimization._base_model import _source_grade

    class FakeConfig:
        techno_economic = None

    grade = _source_grade("coal_chp", FakeConfig())
    assert grade == "high"

    grade = _source_grade("air_source_hp", FakeConfig())
    assert grade == "low"

    grade = _source_grade("unknown_tech", FakeConfig())
    assert grade == "medium"


# ---------------------------------------------------------------------------
# 利旧匹配：换热站 + 扩展成本 Param 注入
# ---------------------------------------------------------------------------


class _DummySubstation:
    def __init__(self, sid, zone_id, capacity_MW, is_existing=False,
                 replacement_value_CNY=0.0, heat_loss_pct=0.03,
                 delta_T_ratio=1.0):
        self.id = sid
        self.zone_id = zone_id
        self.capacity_MW = capacity_MW
        self.is_existing = is_existing
        self.replacement_value_CNY = replacement_value_CNY
        self.heat_loss_pct = heat_loss_pct
        self.delta_T_ratio = delta_T_ratio


def _build_minimal(config, source_ids, n_t=2):
    """按本文件 L96 附近既有 ModelInput 构造模式建最小输入。"""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model

    model_input = ModelInput(
        demand=np.ones((n_t, len(config.spatial.zones))) * 50.0,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=[z.id for z in config.spatial.zones],
        source_ids=source_ids,
        storage_ids=[],
        timesteps=list(range(n_t)),
    )
    return _build_base_model(config, model_input, ["capacity"])


def test_substation_params_injected_from_config():
    """config.substations 非空 → _substation_capacity/_substation_loss 注入。"""
    import pyomo.environ as pyo

    config = DummyConfig(zone_ids=["z1"], source_ids=["gas_boiler"], storage_ids=[])
    config.substations = [
        _DummySubstation("st_1", "z1", 50.0, delta_T_ratio=1.4),
        _DummySubstation("st_2", "z1", 30.0, heat_loss_pct=0.05),
    ]
    m = _build_minimal(config, ["gas_boiler"])
    assert hasattr(m, "_substation_capacity")
    assert hasattr(m, "_substation_loss")
    # 容量 = 50×1.4 + 30×1.0 = 100；热损 = (0.03×50 + 0.05×30)/80 = 0.0375
    assert pyo.value(m._substation_capacity["z1"]) == pytest.approx(100.0)
    assert pyo.value(m._substation_loss["z1"]) == pytest.approx(0.0375)


def test_extension_cost_param_annualised():
    """distance × unit_cost × CRF(pipe_lifetime_years) 注入为 Param[I]。"""
    import pyomo.environ as pyo

    from contracts.scenario import LegacyNetworkConfig, SourceParams

    config = DummyConfig(
        zone_ids=["z1"], source_ids=["geo", "gas_boiler"], storage_ids=[]
    )
    # LegacyNetworkConfig 需 supply_temp_c（_legacy_network_temp 块读取）；
    # SourceParams 需 efficiency/source_type 等目录字段（efficiency 等块读取）。
    config.legacy_network = LegacyNetworkConfig(
        pipes=[],
        max_heat_transfer_mw=0.0,
        supply_temp_c=110.0,
        pipe_unit_cost_CNY_per_MW_m=2000.0,
    )
    config.spatial.network.pipe_lifetime_years = 30
    config.economic.discount_rate = 0.05
    config.techno_economic = DummyTechnoEconomic(
        {
            "geo": SourceParams(name="geo", distance_to_network_m=40_000.0),
            "gas_boiler": SourceParams(name="gas_boiler", distance_to_network_m=0.0),
        }
    )
    m = _build_minimal(config, ["geo", "gas_boiler"])
    assert hasattr(m, "_network_extension_cost")
    # CRF(5%, 30) = 0.05×1.05^30/(1.05^30−1) ≈ 0.065051
    expected = 40_000.0 * 2000.0 * 0.065051
    assert pyo.value(m._network_extension_cost["geo"]) == pytest.approx(
        expected, rel=0.01
    )
    assert pyo.value(m._network_extension_cost["gas_boiler"]) == pytest.approx(0.0)


def test_extension_cost_param_inactive_without_legacy():
    """无 legacy_network / unit_cost None → Param 全零。"""
    import pyomo.environ as pyo

    config = DummyConfig(
        zone_ids=["z1"], source_ids=["gas_boiler"], storage_ids=[]
    )
    m = _build_minimal(config, ["gas_boiler"])
    assert pyo.value(m._network_extension_cost["gas_boiler"]) == pytest.approx(0.0)


class TestTIndoorInitOverride:
    """B1：_build_base_model 支持 t_indoor_init 覆盖初始室内温度（MPC 状态注入）。

    MPC 闭环每步重建 LP 时注入当前实测室内状态（state.T_indoor）作
    C7 初始条件，缺省回退设定值（投资/运行 LP 口径不变）。
    """

    @staticmethod
    def _mi_with_building(n_t=3, zone_ids=("z1",), setpoint=20.0):
        from contracts import ModelInput
        return ModelInput(
            demand=np.full((n_t, len(zone_ids)), 100.0),
            T_ambient=np.full(n_t, -5.0),
            solar_irradiance=np.zeros(n_t),
            electricity_price=np.full(n_t, 650.0),
            zone_ids=list(zone_ids),
            source_ids=["coal_chp"],
            storage_ids=[],
            timesteps=list(range(n_t)),
            building_C_MW_per_K_per_h=np.full(len(zone_ids), 27.78),
            building_UA_MW_per_K=np.full(len(zone_ids), 2.1545),
            building_T_setpoint_C=np.full(len(zone_ids), setpoint),
        )

    def test_default_init_from_setpoint(self):
        """缺省：T_indoor_init = building_T_setpoint_C（回归——既有行为）。"""
        from thermanexus.optimization._base_model import _build_base_model
        from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

        mi = self._mi_with_building()
        config = DummyConfig(["z1"], ["coal_chp"], [])
        model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)
        assert hasattr(model, "T_indoor_init")
        assert pyo.value(model.T_indoor_init["z1"]) == 20.0

    def test_override_init_from_mpc_state(self):
        """t_indoor_init 提供 → T_indoor_init = 提供值（MPC 实测状态），非设定值。"""
        from thermanexus.optimization._base_model import _build_base_model
        from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

        mi = self._mi_with_building(zone_ids=("z1", "z2"))
        config = DummyConfig(["z1", "z2"], ["coal_chp"], [])
        model = _build_base_model(
            config, mi, OPERATION_CONSTRAINTS, t_indoor_init=[16.5, 17.2]
        )
        assert pyo.value(model.T_indoor_init["z1"]) == pytest.approx(16.5)
        assert pyo.value(model.T_indoor_init["z2"]) == pytest.approx(17.2)
        # T_setpoint_z 不受影响（仍是设定值）
        assert pyo.value(model.T_setpoint_z["z1"]) == 20.0

    def test_override_length_mismatch_raises(self):
        """t_indoor_init 长度 ≠ zone 数 → ValueError（不静默错位）。"""
        from thermanexus.optimization._base_model import _build_base_model
        from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

        mi = self._mi_with_building()
        config = DummyConfig(["z1"], ["coal_chp"], [])
        with pytest.raises(ValueError, match="t_indoor_init"):
            _build_base_model(
                config, mi, OPERATION_CONSTRAINTS, t_indoor_init=[16.0, 15.0]
            )

    def test_override_ignored_without_building_params(self):
        """无 building_T_setpoint_C → 无 T_indoor_init（t_indoor_init 无意义，忽略）。"""
        from contracts import ModelInput
        from thermanexus.optimization._base_model import _build_base_model
        from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

        mi = ModelInput(
            demand=np.full((3, 1), 100.0),
            T_ambient=np.full(3, -5.0),
            solar_irradiance=np.zeros(3),
            electricity_price=np.full(3, 650.0),
            zone_ids=["z1"],
            source_ids=["coal_chp"],
            storage_ids=[],
            timesteps=[0, 1, 2],
        )
        config = DummyConfig(["z1"], ["coal_chp"], [])
        model = _build_base_model(
            config, mi, OPERATION_CONSTRAINTS, t_indoor_init=[16.0]
        )
        assert not hasattr(model, "T_indoor_init")


# ---------------------------------------------------------------------------
# 制冷段：waste_heat_factor 挂载 + cold_storage zone 容量 + soc_init（spec §4.1/§4.2/§4.4）
# ---------------------------------------------------------------------------


def test_base_model_waste_heat_param_and_cold_storage_cap():
    """waste_heat_factor 仿 wind 挂载 + cold_storage 容量用 zone 数组覆盖。"""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model

    zone_ids = ["z1"]
    source_ids = ["absorption_chiller"]
    storage_ids = ["cold_storage"]
    n_t = 2

    mi = ModelInput(
        demand=np.ones((n_t, 1)) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
        zone_cold_storage_MWh=np.array([5.0]),
        waste_heat_factor=np.array([1.0, 0.2]),
    )
    config = DummyConfig(zone_ids, source_ids, storage_ids)

    m = _build_base_model(config, mi, ["capacity", "storage_dynamics"])

    # waste_heat_factor 逐时 Param + 源集（仅 absorption_chiller）
    assert hasattr(m, "waste_heat_factor")
    assert pyo.value(m.waste_heat_factor[0]) == 1.0
    assert pyo.value(m.waste_heat_factor[1]) == 0.2
    assert hasattr(m, "waste_heat_sources")
    assert "absorption_chiller" in m.waste_heat_sources

    # cold_storage 容量 = zone 数组（非目录默认 100）；无 catalogue 时 rte 回退 0.85
    assert pyo.value(m.storage_cap["cold_storage", "z1"]) == 5.0
    assert pyo.value(m.storage_rte["cold_storage"]) == pytest.approx(0.85)


def test_base_model_zone_cold_storage_power_mount():
    """zone_cold_storage_power_MW 注入 → zone 功率 Param 挂载；None → 不挂载。

    功率 Param 供 C3（_storage.py）cold_storage 分支消费——覆盖 c_rate×cap
    路径（spec §4.2）；未注入时零影响（向后兼容）。
    """
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model

    zone_ids = ["z1", "z2"]
    source_ids = ["gas_boiler"]
    storage_ids = ["cold_storage"]
    n_t = 2

    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
        zone_cold_storage_power_MW=np.array([1.0, 2.0]),
    )
    config = DummyConfig(zone_ids, source_ids, storage_ids)

    m = _build_base_model(config, mi, ["storage_dynamics"])
    assert pyo.value(m.zone_cold_storage_power["z1"]) == 1.0
    assert pyo.value(m.zone_cold_storage_power["z2"]) == 2.0

    # None → 不挂载（C3 走既有 c_rate×cap 路径，向后兼容）
    mi_none = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )
    m2 = _build_base_model(config, mi_none, ["storage_dynamics"])
    assert not hasattr(m2, "zone_cold_storage_power")


def test_base_model_soc_init_pin():
    """soc_init 只 pin 提供的 s 键（T16 I2）——water_tank（不在 soc_init）
    首步 SOC 自由（此前同场景被 pin 0，混合存储行为静默改变）；提供的 s
    内 z 级用 .get(str(z), 0.0) 保持（未提供 z → pin 0）。"""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model

    zone_ids = ["z1", "z2"]
    source_ids = ["gas_boiler"]
    storage_ids = ["cold_storage", "water_tank"]
    n_t = 3

    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )
    config = DummyConfig(zone_ids, source_ids, storage_ids)

    m = _build_base_model(
        config, mi, ["storage_dynamics"],
        soc_init={"cold_storage": {"z1": 2.0}},
    )

    # 注：pin 是等式约束（求解期生效），非解状态直接读约束 pin 值（.lower/.upper）。
    assert hasattr(m, "soc_init_pin")
    # 提供的 (s,z)：pin 到给定值
    assert pyo.value(m.soc_init_pin["cold_storage", "z1"].lower) == 2.0
    assert pyo.value(m.soc_init_pin["cold_storage", "z1"].upper) == 2.0
    # s 已提供、z 未提供：.get(str(z), 0.0) 保持——pin 0.0
    assert pyo.value(m.soc_init_pin["cold_storage", "z2"].lower) == 0.0
    # s 未提供（water_tank 不在 soc_init）→ 不 pin——首步 SOC 自由
    # （此前被 pin 0；含蓄冷场景混合存储行为静默改变，T16 I2）
    assert ("water_tank", "z1") not in m.soc_init_pin
    assert ("water_tank", "z2") not in m.soc_init_pin


def test_resolve_fuel_cost_clone_inherits_parent():
    """克隆源 {parent}_c{k} 燃料路由继承父源（_base_model 通用路由）。

    Task 3 虚拟场景生成器 catalogue 耗尽后克隆源（``{tech}_c{k}``）；
    修复前 fuel_cost 按精确源名匹配 → 克隆源 fuel=0（免费燃料）。修复后
    剥离 ``_c{k}`` 查父源（与 scaling_law_invest._patch_clone_economics
    同一剥离逻辑），非克隆源精确名路由零变化。
    """
    from thermanexus.optimization._base_model import _resolve_fuel_cost

    defaults = {"coal_chp": 120.0, "gas_boiler": 200.0, "biomass_boiler": 150.0}
    elec = 650.0

    # 非克隆源：精确名路由（行为零变化）
    assert _resolve_fuel_cost("coal_chp", defaults, elec) == 120.0
    assert _resolve_fuel_cost("solar", defaults, elec) == 0.0
    assert _resolve_fuel_cost("unknown_src", defaults, elec) == 0.0
    # 克隆源：继承父源燃烧燃料语义
    assert _resolve_fuel_cost("coal_chp_c0", defaults, elec) == 120.0
    assert _resolve_fuel_cost("gas_boiler_c2", defaults, elec) == 200.0
    assert _resolve_fuel_cost("biomass_boiler_c1", defaults, elec) == 150.0
    # 电网电源克隆：按名字段命中（修复前已生效，防回归）
    assert _resolve_fuel_cost("electric_boiler_c0", defaults, elec) == 650.0
    assert _resolve_fuel_cost("air_source_hp_c3", defaults, elec) == 650.0
    # 含 _c 子串的非克隆名不误判（_c 后非数字后缀 → 不剥离）
    assert _resolve_fuel_cost("my_chp", defaults, elec) == 0.0


def test_base_model_clone_sources_get_parent_fuel_cost():
    """克隆源在模型燃料路由中获得父源燃料成本（wiring 级验证）。"""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1"]
    source_ids = ["coal_chp_c0", "gas_boiler_c2", "electric_boiler_c0"]
    storage_ids = []
    n_t = 2

    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )
    config = DummyConfig(zone_ids, source_ids, storage_ids)

    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)
    fuel = {i: pyo.value(model.fuel_cost[i]) for i in model.I}
    assert fuel["coal_chp_c0"] == 120.0
    assert fuel["gas_boiler_c2"] == 200.0
    assert fuel["electric_boiler_c0"] == 650.0
