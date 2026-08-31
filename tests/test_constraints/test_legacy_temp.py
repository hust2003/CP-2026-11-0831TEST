"""温度匹配约束（C16）的测试。

覆盖场景：
  - 无 _legacy_network_temp → 工厂跳过
  - 无 source_t_max → 工厂跳过
  - 无低温热源（全部 high-grade）→ 工厂跳过
  - 低温热源 x_out 上界按温度比折算（legacy_temp_derate）
  - 完整 dispatch 流程（_build_base_model）不报错
"""

import numpy as np
import pyomo.environ as pyo

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_model(network_temp, source_t_max_map, capacity_map=None):
    """Build a minimal model with _legacy_network_temp + source_t_max."""
    m = pyo.ConcreteModel("legacy_temp_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=list(source_t_max_map.keys()))
    m.S = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m._legacy_network_temp = pyo.Param(initialize=network_temp)
    m.source_t_max = pyo.Param(m.I, initialize=source_t_max_map)
    if capacity_map is None:
        capacity_map = dict.fromkeys(source_t_max_map, 100.0)
    # x_capacity as Param (operation LP style) so derate rule can bind.
    m.x_capacity = pyo.Param(m.I, m.Z, initialize={
        (i, z): capacity_map[i] for i in source_t_max_map for z in ["z1"]
    })
    return m


def _run_legacy_temp(model):
    import thermanexus.optimization.constraints._legacy_temp  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    CONSTRAINT_REGISTRY["legacy_temp"](model, None, None)


# ---------------------------------------------------------------------------
# Gating tests
# ---------------------------------------------------------------------------


def test_c16_skips_without_legacy_temp():
    """No _legacy_network_temp -> factory skips cleanly."""
    m = pyo.ConcreteModel("c16_no_legacy")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["air_source_hp"])
    m.S = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.source_t_max = pyo.Param(m.I, initialize={"air_source_hp": 55.0})
    # _legacy_network_temp deliberately absent.

    _run_legacy_temp(m)
    assert not hasattr(m, "legacy_temp_derate")


def test_c16_skips_without_source_t_max():
    """No source_t_max -> factory skips cleanly."""
    m = pyo.ConcreteModel("c16_no_tmax")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.S = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m._legacy_network_temp = pyo.Param(initialize=110.0)
    # source_t_max deliberately absent.

    _run_legacy_temp(m)
    assert not hasattr(m, "legacy_temp_derate")


def test_c16_skips_when_all_high_grade():
    """All sources meet network temp -> no low-grade -> factory skips."""
    m = _make_model(110.0, {"coal_chp": 120.0, "gas_boiler": 120.0})
    _run_legacy_temp(m)
    assert not hasattr(m, "legacy_temp_derate")


# ---------------------------------------------------------------------------
# Constraint semantics
# ---------------------------------------------------------------------------


def test_c16_derate_constraint_exists():
    """Low-grade source present -> derate constraint exists."""
    # network 110°C; air_source_hp 55°C is low-grade; coal_chp 120°C high-grade.
    m = _make_model(110.0, {"air_source_hp": 55.0, "coal_chp": 120.0})
    _run_legacy_temp(m)
    assert hasattr(m, "legacy_temp_derate")


def test_c16_derate_body():
    """x_out <= (source_t_max / network_temp) * capacity.

    air_source_hp: ratio = 55/110 = 0.5; capacity=100 -> ub = 50.
    Pyomo normalizes the constant RHS, so check upper bound + slack.
    """
    m = _make_model(110.0, {"air_source_hp": 55.0}, capacity_map={"air_source_hp": 100.0})
    _run_legacy_temp(m)

    c = m.legacy_temp_derate[0, "air_source_hp", "z1"]
    # Upper bound = ratio * capacity = 0.5 * 100 = 50.
    assert abs(pyo.value(c.upper()) - 50.0) < 1e-9

    # Fix x_out at the bound -> slack = 0 (feasible).
    m.x_out[0, "air_source_hp", "z1"].fix(50.0)
    assert abs(pyo.value(c.uslack()) - 0.0) < 1e-9


def test_c16_derate_violated():
    """x_out exceeds derated limit -> negative slack (infeasible).

    air_source_hp: ratio=0.5, capacity=100 -> ub=50; fix x_out=60.
    slack = ub - x_out = 50 - 60 = -10 (infeasible).
    """
    m = _make_model(110.0, {"air_source_hp": 55.0}, capacity_map={"air_source_hp": 100.0})
    _run_legacy_temp(m)

    m.x_out[0, "air_source_hp", "z1"].fix(60.0)

    c = m.legacy_temp_derate[0, "air_source_hp", "z1"]
    assert abs(pyo.value(c.upper()) - 50.0) < 1e-9
    assert abs(pyo.value(c.uslack()) - (-10.0)) < 1e-9


# ---------------------------------------------------------------------------
# Integration: full _build_base_model dispatch
# ---------------------------------------------------------------------------


class _DummyZone:
    def __init__(self, zone_id):
        self.id = zone_id
        self.siting = _DummySiting()


class _DummySiting:
    solar_max_mw = 10.0
    water_source_available = True
    waste_heat_max_mw = 0.0
    aquifer_available = False
    borehole_available = False
    gas_available = True


class _DummyNetwork:
    pipes = []


class _DummyComfort:
    T_min = 18
    T_max = 22


class _DummyNetworkParams:
    heat_loss_coefficient_W_per_mK_default = 0.6
    supply_temp_C = 110
    ground_temp_C = 10
    return_temp_min_C = 40
    return_temp_max_C = 60
    temp_drop_degC_per_km = 5.0
    emission_type = "radiator"
    heating_curve = None


class _DummyFuel:
    coal_CNY_per_MWh = 120
    natural_gas_CNY_per_MWh = 200
    biomass_CNY_per_MWh = 150


class _DummyEconomic:
    discount_rate = 0.05
    carbon_price_CNY_per_tCO2 = 0.0
    grid_emission_factor_tCO2_per_MWh = 0.5
    electricity_price_CNY_per_MWh = 650
    fuel_prices = _DummyFuel()


class _DummyTechOverride:
    def __init__(self):
        self.enabled = True
        self.is_existing = False
        self.overrides = {}
        self.overrides_enabled = []


class _DummyTech:
    def __init__(self, source_ids, storage_ids):
        self.sources = {s: _DummyTechOverride() for s in source_ids}
        self.storage = {s: _DummyTechOverride() for s in storage_ids}


class _DummyLegacyNetwork:
    supply_temp_c = 110.0
    pipes = []
    max_heat_transfer_mw = 500.0
    is_looped = False


def _make_full_config(zone_ids, source_ids, storage_ids, legacy_network=None):
    class _Cfg:
        pass

    cfg = _Cfg()
    cfg.spatial = type(
        "Sp",
        (),
        {"zones": [_DummyZone(z) for z in zone_ids], "network": _DummyNetwork()},
    )()
    cfg.technologies = _DummyTech(source_ids, storage_ids)
    cfg.comfort = _DummyComfort()
    cfg.network_params = _DummyNetworkParams()
    cfg.economic = _DummyEconomic()
    cfg.techno_economic = None
    cfg.city_type = "northern_large"
    cfg.legacy_network = legacy_network
    return cfg


def test_c16_integration_dispatch_with_legacy_network():
    """Full _build_base_model with legacy network -> legacy_temp activates."""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1"]
    # coal_chp -> high grade (120 °C naming pattern); air_source_hp -> low (55 °C).
    source_ids = ["coal_chp", "air_source_hp"]
    storage_ids = ["water_tank"]
    n_t = 2

    mi = ModelInput(
        demand=np.ones((n_t, 1)) * 100.0,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )
    config = _make_full_config(
        zone_ids, source_ids, storage_ids, legacy_network=_DummyLegacyNetwork()
    )

    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    assert hasattr(model, "_legacy_network_temp")
    assert hasattr(model, "legacy_temp_derate")
    # air_source_hp (55 °C) is low-grade -> derate constraint indexed by it.
    assert (0, "air_source_hp", "z1") in model.legacy_temp_derate
    # coal_chp (120 °C) is high-grade -> no derate constraint for it.
    assert (0, "coal_chp", "z1") not in model.legacy_temp_derate


def test_c16_integration_dispatch_without_legacy_network():
    """Full _build_base_model without legacy network -> legacy_temp absent."""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1"]
    source_ids = ["coal_chp", "air_source_hp"]
    storage_ids = []
    n_t = 2

    mi = ModelInput(
        demand=np.ones((n_t, 1)) * 100.0,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )
    config = _make_full_config(zone_ids, source_ids, storage_ids, legacy_network=None)

    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    assert not hasattr(model, "_legacy_network_temp")
    assert not hasattr(model, "legacy_temp_derate")
