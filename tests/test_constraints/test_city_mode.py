"""城市场景约束（C15）的测试。

覆盖场景：
  - 无 city_type → 工厂跳过
  - 无 x_new（运行 LP）→ 工厂跳过
  - northern_large：分布式热源容量占比 ≤ 30%
  - northern_small：热泵容量占比 ≥ 50%
  - southern_new：无额外约束
  - 完整 dispatch 流程（_build_base_model）不报错
"""

import numpy as np
import pyomo.environ as pyo

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_model_with_x_new(city_type_value, source_ids):
    """Build a minimal ConcreteModel with city_type + x_new for city_mode."""
    m = pyo.ConcreteModel("city_mode_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=source_ids)
    m.S = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.city_type = pyo.Param(initialize=city_type_value, within=pyo.Any)
    return m


def _run_city_mode(model):
    import thermanexus.optimization.constraints._city_mode  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    CONSTRAINT_REGISTRY["city_mode"](model, None, None)


# ---------------------------------------------------------------------------
# Gating tests
# ---------------------------------------------------------------------------


def test_c15_skips_without_city_type():
    """No city_type param -> factory skips cleanly."""
    m = pyo.ConcreteModel("c15_no_city_type")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.S = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    # city_type deliberately absent.

    _run_city_mode(m)
    assert not hasattr(m, "dist_cap_limit")
    assert not hasattr(m, "hp_min_frac")


def test_c15_skips_without_x_new():
    """No x_new var (operation LP) -> factory skips cleanly."""
    m = pyo.ConcreteModel("c15_no_xnew")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["air_source_hp"])
    m.S = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.city_type = pyo.Param(initialize="northern_small", within=pyo.Any)
    # x_new deliberately absent (operation LP mode).

    _run_city_mode(m)
    assert not hasattr(m, "hp_min_frac")


# ---------------------------------------------------------------------------
# Constraint semantics — northern_large
# ---------------------------------------------------------------------------


def test_c15_northern_large_dist_cap_limit_exists():
    """northern_large with distributed sources -> dist_cap_limit created."""
    m = _make_model_with_x_new(
        "northern_large", ["coal_chp", "air_source_hp", "electric_boiler"]
    )
    _run_city_mode(m)
    assert hasattr(m, "dist_cap_limit")
    assert not hasattr(m, "hp_min_frac")


def test_c15_northern_large_dist_cap_body():
    """Distributed capacity must be <= 30% of total new capacity.

    coal_chp (not distributed) = 70 MW; air_source_hp + electric_boiler
    (distributed) = 30 MW; total = 100 MW -> dist/total = 0.30 (feasible).
    """
    m = _make_model_with_x_new(
        "northern_large", ["coal_chp", "air_source_hp", "electric_boiler"]
    )
    _run_city_mode(m)

    m.x_new["coal_chp", "z1"].fix(70.0)
    m.x_new["air_source_hp", "z1"].fix(20.0)
    m.x_new["electric_boiler", "z1"].fix(10.0)

    body = pyo.value(m.dist_cap_limit.body)
    # body = dist_cap - 0.3 * total = 30 - 0.3 * 100 = 0 <= 0 (feasible)
    assert abs(body - 0.0) < 1e-9
    assert m.dist_cap_limit.has_ub()
    assert pyo.value(m.dist_cap_limit.ub) == 0.0


def test_c15_northern_large_dist_cap_violated_body():
    """Distributed share 40% -> body = 40 - 30 = 10 > 0 (would be infeasible)."""
    m = _make_model_with_x_new(
        "northern_large", ["coal_chp", "air_source_hp"]
    )
    _run_city_mode(m)

    m.x_new["coal_chp", "z1"].fix(60.0)
    m.x_new["air_source_hp", "z1"].fix(40.0)

    body = pyo.value(m.dist_cap_limit.body)
    # body = 40 - 0.3 * 100 = 10 > 0
    assert abs(body - 10.0) < 1e-9


# ---------------------------------------------------------------------------
# Constraint semantics — northern_small
# ---------------------------------------------------------------------------


def test_c15_northern_small_hp_min_frac_exists():
    """northern_small with heat pump sources -> hp_min_frac created."""
    m = _make_model_with_x_new(
        "northern_small", ["coal_chp", "air_source_hp", "ground_source_hp"]
    )
    _run_city_mode(m)
    assert hasattr(m, "hp_min_frac")
    assert not hasattr(m, "dist_cap_limit")


def test_c15_northern_small_hp_min_body():
    """Heat pump capacity must be >= 50% of total new capacity.

    air_source_hp + ground_source_hp = 60 MW; coal_chp = 40 MW;
    total = 100 MW -> hp/total = 0.60 (feasible).
    """
    m = _make_model_with_x_new(
        "northern_small", ["coal_chp", "air_source_hp", "ground_source_hp"]
    )
    _run_city_mode(m)

    m.x_new["coal_chp", "z1"].fix(40.0)
    m.x_new["air_source_hp", "z1"].fix(35.0)
    m.x_new["ground_source_hp", "z1"].fix(25.0)

    body = pyo.value(m.hp_min_frac.body)
    # Pyomo canonicalizes hp >= 0.5*total to (0.5*total - hp) <= 0.
    # body = 0.5 * 100 - 60 = -10 <= 0 (feasible).
    assert abs(body - (-10.0)) < 1e-9
    assert m.hp_min_frac.has_ub()
    assert pyo.value(m.hp_min_frac.ub) == 0.0


def test_c15_northern_small_hp_violated_body():
    """Heat pump share 40% -> body = 40 - 50 = -10 < 0 (would be infeasible)."""
    m = _make_model_with_x_new(
        "northern_small", ["coal_chp", "air_source_hp"]
    )
    _run_city_mode(m)

    m.x_new["coal_chp", "z1"].fix(60.0)
    m.x_new["air_source_hp", "z1"].fix(40.0)

    body = pyo.value(m.hp_min_frac.body)
    # Canonicalized: (0.5*total - hp) <= 0 -> body = 50 - 40 = 10 > 0 (infeasible)
    assert abs(body - 10.0) < 1e-9


# ---------------------------------------------------------------------------
# Constraint semantics — southern_new
# ---------------------------------------------------------------------------


def test_c15_southern_new_no_constraints():
    """southern_new -> no additional constraints created."""
    m = _make_model_with_x_new(
        "southern_new", ["coal_chp", "air_source_hp"]
    )
    _run_city_mode(m)
    assert not hasattr(m, "dist_cap_limit")
    assert not hasattr(m, "hp_min_frac")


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


def _make_full_config(zone_ids, source_ids, storage_ids, city_type="northern_large"):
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
    cfg.city_type = city_type
    return cfg


def test_c15_integration_dispatch_no_xnew_skips():
    """Full _build_base_model (operation mode, no x_new) -> city_mode skipped."""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1"]
    source_ids = ["coal_chp", "air_source_hp"]
    storage_ids = ["water_tank"]
    n_t = 3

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
    config = _make_full_config(zone_ids, source_ids, storage_ids, "northern_large")

    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    # Operation LP has no x_new -> city_mode should not create constraints.
    assert hasattr(model, "city_type")
    assert not hasattr(model, "dist_cap_limit")
    assert not hasattr(model, "hp_min_frac")
