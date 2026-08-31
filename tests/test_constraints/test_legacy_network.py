"""管网输送能力约束（C17）的测试。

覆盖场景：
  - 无 _legacy_capacity → 工厂跳过
  - 全部热源为 existing → 无 new sources → 工厂跳过
  - 新热源出力受限于 zone 级剩余容量（legacy_capacity_limit）
  - 既有热源出力不受此限
  - 完整 dispatch 流程（_build_base_model）不报错
"""

import numpy as np
import pyomo.environ as pyo

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class _DummySourceParams:
    def __init__(self, source_type="new"):
        self.source_type = source_type
        self.efficiency = 0.85
        self.emission_factor_tCO2_per_MWh = 0.0
        self.ramp_rate_pct_per_h = 0.03
        self.min_load_pct = 0.0
        self.biomass_annual_mwh = None
        self.decay_schedule = None


class _DummyTechnoEconomic:
    def __init__(self, existing_sources: set[str]):
        self.source_params = {
            sid: _DummySourceParams("existing" if sid in existing_sources else "new")
            for sid in ["coal_chp", "gas_boiler", "air_source_hp"]
        }


def _run_legacy_network(model, existing_sources=None):
    import thermanexus.optimization.constraints._legacy_network  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    cfg = None
    if existing_sources is not None:
        cfg = type("Cfg", (), {"techno_economic": _DummyTechnoEconomic(existing_sources)})()
    CONSTRAINT_REGISTRY["legacy_network"](model, cfg, None)


# ---------------------------------------------------------------------------
# Gating tests
# ---------------------------------------------------------------------------


def test_c17_skips_without_legacy_capacity():
    """No _legacy_capacity -> factory skips cleanly."""
    m = pyo.ConcreteModel("c17_no_capacity")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.S = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    # _legacy_capacity deliberately absent.

    _run_legacy_network(m)
    assert not hasattr(m, "legacy_capacity_limit")


def test_c17_skips_when_all_existing():
    """All sources are existing -> no new sources -> factory skips."""
    m = pyo.ConcreteModel("c17_all_existing")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.S = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m._legacy_capacity = pyo.Param(m.Z, initialize={"z1": 100.0})

    _run_legacy_network(m, existing_sources={"coal_chp"})
    assert not hasattr(m, "legacy_capacity_limit")


# ---------------------------------------------------------------------------
# Constraint semantics
# ---------------------------------------------------------------------------


def test_c17_capacity_limit_exists():
    """New sources present + capacity -> legacy_capacity_limit created."""
    m = pyo.ConcreteModel("c17_limit")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp", "gas_boiler"])
    m.S = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m._legacy_capacity = pyo.Param(m.Z, initialize={"z1": 100.0})

    _run_legacy_network(m, existing_sources=set())
    assert hasattr(m, "legacy_capacity_limit")


def test_c17_capacity_limit_body():
    """New sources' total output <= remaining capacity.

    capacity[z1] = 100 MW; coal_chp (new) = 60, gas_boiler (new) = 30 ->
    total = 90 <= 100 (feasible). body = 90 - 100 = -10 <= 0.
    """
    m = pyo.ConcreteModel("c17_body")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp", "gas_boiler"])
    m.S = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m._legacy_capacity = pyo.Param(m.Z, initialize={"z1": 100.0})

    _run_legacy_network(m, existing_sources=set())

    m.x_out[0, "coal_chp", "z1"].fix(60.0)
    m.x_out[0, "gas_boiler", "z1"].fix(30.0)

    c = m.legacy_capacity_limit[0, "z1"]
    # Pyomo stores sum(x) <= cap as body=sum(x), ub=cap.
    assert pyo.value(c.body) == 90.0
    assert pyo.value(c.ub) == 100.0


def test_c17_capacity_limit_violated():
    """New sources exceed remaining capacity -> body > 0 (infeasible).

    capacity[z1] = 100; coal_chp=70 + gas_boiler=50 = 120 > 100.
    body = 120 - 100 = 20 > 0.
    """
    m = pyo.ConcreteModel("c17_violated")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp", "gas_boiler"])
    m.S = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m._legacy_capacity = pyo.Param(m.Z, initialize={"z1": 100.0})

    _run_legacy_network(m, existing_sources=set())

    m.x_out[0, "coal_chp", "z1"].fix(70.0)
    m.x_out[0, "gas_boiler", "z1"].fix(50.0)

    c = m.legacy_capacity_limit[0, "z1"]
    # body = 120 > ub 100 -> infeasible.
    assert pyo.value(c.body) == 120.0
    assert pyo.value(c.ub) == 100.0


def test_c17_existing_source_excluded():
    """Existing source output is NOT counted toward the capacity limit.

    coal_chp = existing (excluded), gas_boiler = new.
    capacity[z1] = 50; coal_chp=200 (existing, ignored), gas_boiler=40 (new).
    Only gas_boiler counts -> 40 <= 50 (feasible). body = 40 - 50 = -10.
    """
    m = pyo.ConcreteModel("c17_excluded")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp", "gas_boiler"])
    m.S = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m._legacy_capacity = pyo.Param(m.Z, initialize={"z1": 50.0})

    _run_legacy_network(m, existing_sources={"coal_chp"})

    m.x_out[0, "coal_chp", "z1"].fix(200.0)
    m.x_out[0, "gas_boiler", "z1"].fix(40.0)

    c = m.legacy_capacity_limit[0, "z1"]
    # Only gas_boiler (new) counts toward the limit: body=40 <= ub=50.
    assert pyo.value(c.body) == 40.0
    assert pyo.value(c.ub) == 50.0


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


def _make_full_config(zone_ids, source_ids, storage_ids, existing_pipe_capacity=None):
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
    cfg.legacy_network = None
    cfg.existing_pipe_capacity = existing_pipe_capacity
    return cfg


def test_c17_integration_dispatch_with_capacity():
    """Full _build_base_model with existing_pipe_capacity -> C17 activates."""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1"]
    source_ids = ["coal_chp", "gas_boiler"]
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
        existing_pipe_capacity=np.array([80.0]),
    )
    config = _make_full_config(zone_ids, source_ids, storage_ids)

    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    assert hasattr(model, "_legacy_capacity")
    assert hasattr(model, "legacy_capacity_limit")
    # coal_chp + gas_boiler both new -> limit indexed by (t, z1).
    assert (0, "z1") in model.legacy_capacity_limit


def test_c17_integration_dispatch_without_capacity():
    """Full _build_base_model without existing_pipe_capacity -> C17 absent."""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1"]
    source_ids = ["coal_chp"]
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
        # existing_pipe_capacity left as None.
    )
    config = _make_full_config(zone_ids, source_ids, storage_ids)

    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    assert not hasattr(model, "_legacy_capacity")
    assert not hasattr(model, "legacy_capacity_limit")
