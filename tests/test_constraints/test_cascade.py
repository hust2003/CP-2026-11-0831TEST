"""C14 温度梯级利用（cascade）约束的测试。

覆盖场景：
  - 无 grade 需求拆分 → 工厂跳过
  - 无高品位热源 → 工厂跳过
  - 高温需求仅由高品位热源满足（cascade_high_balance）
  - 高温份额不超过总出力（cascade_high_cap）
  - 低温需求由中/低品位 + 高品位余热满足（cascade_low_balance）
  - 跨区传输：管道进口（transfers_in）抵减高温需求（1'）与低温需求（3'）
  - 传输按到达方向计毛流量：q⁺ 到 dst(p)、q⁻ 到 src(p)（S1 T2 显式管段流，
    无全 Z×Z 自由变量——不存在非管道对传送）
  - 8/4 P1 回归：净进口区（transfers_in > transfers_out）LP 必须可行
  - 端到端：极寒天气下高品位必须优先供给高温需求
  - 端到端：温和天气下低品位即可满足低温需求
  - 完整 dispatch 流程（_build_base_model）不报错
"""

import numpy as np
import pyomo.environ as pyo

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_base_model(source_t_max_map, demand_high, demand_low):
    """Build a minimal ConcreteModel that the cascade factory can consume.

    Parameters
    ----------
    source_t_max_map : dict[str, float]
        source_id -> max supply temperature [°C].
    demand_high, demand_low : float
        Per-timestep grade demand [MW] (uniform across t, z).
    """
    m = pyo.ConcreteModel("cascade_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=list(source_t_max_map.keys()))
    m.S = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.demand_high_grade = pyo.Param(
        m.T, m.Z, initialize={(0, "z1"): demand_high}
    )
    m.demand_low_grade = pyo.Param(
        m.T, m.Z, initialize={(0, "z1"): demand_low}
    )
    m.source_t_max = pyo.Param(m.I, initialize=source_t_max_map)
    return m


def _run_cascade(model):
    import thermanexus.optimization.constraints._cascade  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    CONSTRAINT_REGISTRY["cascade"](model, None, None)


def _make_two_zone_base_model(
    source_t_max_map,
    demand_high,
    demand_low,
    pipes=None,
    flow_values=None,
):
    """Two-zone base model (z1 demand, z2 pipe-connected) for transfer tests.

    ``pipes`` 为管段列表（逐管索引，S1 T2），``flow_values`` 以
    ``("q_plus"/"q_minus", pipe_index, value)`` 三元组固定流值。
    当 ``pipes`` 传入（即使是空列表）时附上 ``m.P`` / ``m.q_plus`` /
    ``m.q_minus`` / ``m._pipe_defs``——与真实模型一致：P 是逐管索引，
    只有管段上才有流变量（无全 Z×Z 自由变量）。
    """
    m = pyo.ConcreteModel("cascade_transfer_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1", "z2"])
    m.I = pyo.Set(initialize=list(source_t_max_map.keys()))
    m.S = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.demand_high_grade = pyo.Param(
        m.T, m.Z, initialize={(0, "z1"): demand_high, (0, "z2"): 0.0}
    )
    m.demand_low_grade = pyo.Param(
        m.T, m.Z, initialize={(0, "z1"): demand_low, (0, "z2"): 0.0}
    )
    m.source_t_max = pyo.Param(m.I, initialize=source_t_max_map)
    if pipes is not None:
        m.P = pyo.Set(initialize=range(len(pipes)))
        m._pipe_defs = pipes
        m.q_plus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
        m.q_minus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
        for (var_name, p_idx, val) in (flow_values or {}):
            m.__getattribute__(var_name)[0, p_idx].fix(val)
    return m


class _Pipe:
    def __init__(self, from_z, to_z):
        self.from_zone = from_z
        self.to_zone = to_z
        self.length_m = 1000.0
        self.diameter_mm = 500.0
        self.is_existing = False


# ---------------------------------------------------------------------------
# Gating tests
# ---------------------------------------------------------------------------

def test_c14_skips_without_grade_demand():
    """No demand_high_grade param -> factory skips cleanly."""
    m = pyo.ConcreteModel("c14_no_grade")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.S = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.source_t_max = pyo.Param(m.I, initialize={"coal_chp": 120.0})
    # demand_high_grade deliberately absent.

    _run_cascade(m)
    assert not hasattr(m, "cascade_high_balance")
    assert not hasattr(m, "x_high_grade")


def test_c14_skips_when_no_high_grade_source():
    """All sources below 90 °C -> no cascade possible -> factory skips."""
    m = _make_base_model(
        {"gas_boiler": 75.0, "air_source_hp": 55.0},
        demand_high=20.0,
        demand_low=80.0,
    )
    _run_cascade(m)
    assert not hasattr(m, "cascade_high_balance")


def test_c14_skips_without_source_t_max():
    """No source_t_max param -> factory skips."""
    m = pyo.ConcreteModel("c14_no_tmax")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.S = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.demand_high_grade = pyo.Param(m.T, m.Z, initialize={(0, "z1"): 20.0})
    m.demand_low_grade = pyo.Param(m.T, m.Z, initialize={(0, "z1"): 80.0})
    # source_t_max deliberately absent.

    _run_cascade(m)
    assert not hasattr(m, "cascade_high_balance")


# ---------------------------------------------------------------------------
# Constraint semantics — unit-level
# ---------------------------------------------------------------------------

def test_c14_high_balance_constraint():
    """High-temp demand is met by high-grade sources only (constraint 1).

    coal_chp (120 °C, high-grade) must cover the 30 MW high-temp demand.
    gas_boiler (75 °C, medium) is excluded from the high-balance sum.
    """
    m = _make_base_model(
        {"coal_chp": 120.0, "gas_boiler": 75.0},
        demand_high=30.0,
        demand_low=70.0,
    )
    _run_cascade(m)
    assert hasattr(m, "cascade_high_balance")
    assert hasattr(m, "x_high_grade")

    # coal_chp allocates 30 MW to high-temp; gas_boiler's x_high_grade fixed 0.
    m.x_high_grade[0, "coal_chp", "z1"].fix(30.0)
    body = pyo.value(m.cascade_high_balance[0, "z1"].body)
    # body = sum(x_high_grade[high]) = 30; constraint: body >= 30 -> slack 0
    assert abs(body - 30.0) < 1e-9


def test_c14_high_cap_constraint():
    """x_high_grade cannot exceed x_out (constraint 2)."""
    m = _make_base_model(
        {"coal_chp": 120.0},
        demand_high=40.0,
        demand_low=60.0,
    )
    _run_cascade(m)

    # x_out = 50, x_high_grade = 40 -> 40 <= 50 feasible (slack 10)
    m.x_out[0, "coal_chp", "z1"].fix(50.0)
    m.x_high_grade[0, "coal_chp", "z1"].fix(40.0)
    body = pyo.value(m.cascade_high_cap[0, "coal_chp", "z1"].body)
    # body = x_high_grade - x_out = 40 - 50 = -10 <= 0
    assert abs(body - (-10.0)) < 1e-9


def test_c14_low_balance_with_residual():
    """Low-temp demand met by medium/low sources + high-grade residual (3).

    Setup:
      - coal_chp (high): x_out=100, x_high_grade=30 -> residual 70
      - gas_boiler (medium): x_out=20
      - demand_low = 80
      low_balance body = 70 + 20 = 90 >= 80 -> slack 10
    """
    m = _make_base_model(
        {"coal_chp": 120.0, "gas_boiler": 75.0},
        demand_high=30.0,
        demand_low=80.0,
    )
    _run_cascade(m)

    m.x_out[0, "coal_chp", "z1"].fix(100.0)
    m.x_out[0, "gas_boiler", "z1"].fix(20.0)
    m.x_high_grade[0, "coal_chp", "z1"].fix(30.0)
    body = pyo.value(m.cascade_low_balance[0, "z1"].body)
    # body = (100 - 30) + 20 = 90
    assert abs(body - 90.0) < 1e-9


def test_c14_low_grade_source_x_high_grade_fixed_zero():
    """Medium/low-grade sources have x_high_grade fixed to 0."""
    m = _make_base_model(
        {"coal_chp": 120.0, "gas_boiler": 75.0, "air_source_hp": 55.0},
        demand_high=25.0,
        demand_low=75.0,
    )
    _run_cascade(m)

    # Medium/low-grade sources are fixed to 0 (cannot serve high-temp).
    assert m.x_high_grade[0, "gas_boiler", "z1"].fixed
    assert pyo.value(m.x_high_grade[0, "gas_boiler", "z1"]) == 0.0
    assert m.x_high_grade[0, "air_source_hp", "z1"].fixed
    assert pyo.value(m.x_high_grade[0, "air_source_hp", "z1"]) == 0.0
    # High-grade source remains free (>= 0).
    assert m.x_high_grade[0, "coal_chp", "z1"].lb == 0.0
    assert not m.x_high_grade[0, "coal_chp", "z1"].fixed


def test_c14_transfers_relieve_high_balance():
    """(1') imports relieve the local high-grade requirement.

    Zone z1 imports 15 MW along pipe z2 -> z1.  With x_high_grade = 30:
      high-balance body = 30 + 15 = 45 >= demand_high = 35
      low-balance body  = (100 - 30) + 20 + 15 = 105 >= demand_low = 80
    """
    m = _make_two_zone_base_model(
        {"coal_chp": 120.0, "gas_boiler": 75.0},
        demand_high=35.0,
        demand_low=80.0,
        pipes=[_Pipe("z2", "z1")],
        flow_values=[("q_plus", 0, 15.0)],
    )
    _run_cascade(m)

    m.x_out[0, "coal_chp", "z1"].fix(100.0)
    m.x_out[0, "gas_boiler", "z1"].fix(20.0)
    m.x_high_grade[0, "coal_chp", "z1"].fix(30.0)

    # (1') body = sum(x_high_grade) + transfers_in = 30 + 15 = 45.
    high_body = pyo.value(m.cascade_high_balance[0, "z1"].body)
    assert abs(high_body - 45.0) < 1e-9
    # (3') body = residual(100-30) + gas(20) + transfers_in(15) = 105.
    low_body = pyo.value(m.cascade_low_balance[0, "z1"].body)
    assert abs(low_body - 105.0) < 1e-9


def test_c14_transfers_only_count_arrival_direction():
    """transfers_in 只按到达方向计毛流量——无全 Z×Z 自由变量可传送。

    S1 T2 变量层后无 ``x_transfer(T,Z,Z)`` 自由变量：流变量只存在于管段
    索引 P 上。同一管段 (z2, z1) 上：
      - q⁺（z2→z1）到达 z1 → 计入 transfers_in(z1)
      - q⁻（z1→z2）到达 z2 → 不计入 z1
    """
    m = _make_two_zone_base_model(
        {"coal_chp": 120.0},
        demand_high=35.0,
        demand_low=80.0,
        pipes=[_Pipe("z2", "z1")],
        flow_values=[
            ("q_plus", 0, 15.0),   # 到达 z1 — 计入
            ("q_minus", 0, 40.0),  # 到达 z2 — 不计入 z1
        ],
    )
    _run_cascade(m)

    m.x_out[0, "coal_chp", "z1"].fix(100.0)
    m.x_high_grade[0, "coal_chp", "z1"].fix(30.0)

    # 只有 15 MW 的 q⁺ 到站计入；40 MW 的 q⁻ 不得进入 z1 的表达式。
    high_body = pyo.value(m.cascade_high_balance[0, "z1"].body)
    assert abs(high_body - 45.0) < 1e-9
    low_body = pyo.value(m.cascade_low_balance[0, "z1"].body)
    assert abs(low_body - 85.0) < 1e-9


def test_c14_transfers_empty_pipe_set_no_transfer_term():
    """Empty-but-attached m.P -> transfer term gated off.

    P is attached as an EMPTY set while q_plus exists; the 15 MW fixed
    flow value therefore cannot enter the bodies (no pipe index to fix).
    The reachability asserts prove this exercises the factory's
    ``len(model.P) > 0`` conjunct (q_plus and P both present).
    """
    m = _make_two_zone_base_model(
        {"coal_chp": 120.0},
        demand_high=35.0,
        demand_low=80.0,
        pipes=[],
        flow_values=[],
    )
    # Reachability proof: q_plus attached, P attached but EMPTY.
    assert hasattr(m, "q_plus")
    assert len(m.P) == 0
    _run_cascade(m)

    m.x_out[0, "coal_chp", "z1"].fix(100.0)
    m.x_high_grade[0, "coal_chp", "z1"].fix(30.0)

    # No pipe pairs -> no transfer term: body = sum(x_high_grade) = 30.
    high_body = pyo.value(m.cascade_high_balance[0, "z1"].body)
    assert abs(high_body - 30.0) < 1e-9
    low_body = pyo.value(m.cascade_low_balance[0, "z1"].body)
    assert abs(low_body - 70.0) < 1e-9


def test_c14_net_import_zone_feasible_with_transfers():
    """Regression for the 8/4 finding: net-import zones must stay feasible.

    z1 produces nothing locally — 100 MW demand (50 high / 50 low) is served
    entirely by pipe imports from z2 (C2 + network + cascade active).  With
    net imports (transfers_in > transfers_out), the old (1)(3) forced
    x_high_grade >= 50 AND x_high_grade <= -50 -> infeasible.  With (1')(3')
    the imports relieve high-grade demand and the LP is optimal.
    """
    import thermanexus.optimization.constraints  # noqa: F401  (registers factories)
    from thermanexus.optimization.constraints import dispatch

    m = pyo.ConcreteModel("cascade_net_import")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1", "z2"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.S = pyo.Set(initialize=[])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.P = pyo.Set(initialize=[0])
    m._pipe_defs = [_Pipe("z2", "z1")]
    m.q_plus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m.q_minus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m.demand = pyo.Param(
        m.T, m.Z, initialize={(0, "z1"): 100.0, (0, "z2"): 0.0}
    )
    m.demand_high_grade = pyo.Param(
        m.T, m.Z, initialize={(0, "z1"): 50.0, (0, "z2"): 0.0}
    )
    m.demand_low_grade = pyo.Param(
        m.T, m.Z, initialize={(0, "z1"): 50.0, (0, "z2"): 0.0}
    )
    m.source_t_max = pyo.Param(m.I, initialize={"coal_chp": 120.0})
    # 管损常量：U·L·((T_supply+T_return)/2 − T_ground)/1e6 = 0.0405 MW
    m.pipe_loss = pyo.Param(m.P, initialize={0: 0.0405})
    # Net-import zone: no local output, all heat arrives via the pipe.
    m.x_out[0, "coal_chp", "z1"].fix(0.0)

    dispatch(m, None, None, ["thermal_balance", "cascade"])
    m.obj = pyo.Objective(
        expr=m.x_out[0, "coal_chp", "z2"], sense=pyo.minimize
    )

    try:
        result = pyo.SolverFactory("appsi_highs").solve(m)
        tc = result.solver.termination_condition
    except RuntimeError as exc:
        # appsi_highs raises plain RuntimeError on infeasible LPs (verified
        # empirically; its MRO has no narrower subtype).  Guard the mapping
        # on the characteristic message so any OTHER RuntimeError propagates
        # loudly instead of being silently relabelled.
        assert "feasible solution was not found" in str(exc), str(exc)
        tc = "infeasible"
    assert tc in ("optimal", "globallyOptimal"), (
        f"net-import zone LP must be feasible, got {tc}"
    )

    # Imports carry z1's demand: gross q⁺ >= 100 (z2 另付管损 0.0405)。
    gross = pyo.value(m.q_plus[0, 0])
    assert gross >= 100.0
    # (1') body = sum(x_high_grade) + transfers_in >= demand_high;
    # with imports alone (>= 100) high-balance is satisfied for any x_high_grade.
    high_body = pyo.value(m.cascade_high_balance[0, "z1"].body)
    assert high_body >= 50.0 - 1e-9
    assert high_body >= gross - 1e-9


# ---------------------------------------------------------------------------
# End-to-end scenarios
# ---------------------------------------------------------------------------

def test_c14_scenario_extreme_cold_high_temp_priority():
    """极寒天气：高温需求大，高品位必须优先满足高温需求。

    demand_high=50, demand_low=50; only coal_chp (120 °C) can serve high.
    With x_out=100, x_high_grade must be >= 50 (high-balance) and <= 100 (cap).
    """
    m = _make_base_model(
        {"coal_chp": 120.0, "gas_boiler": 75.0},
        demand_high=50.0,
        demand_low=50.0,
    )
    _run_cascade(m)

    m.x_out[0, "coal_chp", "z1"].fix(80.0)
    m.x_out[0, "gas_boiler", "z1"].fix(20.0)
    # Allocate exactly 50 to high-temp (minimum to satisfy high-balance).
    m.x_high_grade[0, "coal_chp", "z1"].fix(50.0)

    high_body = pyo.value(m.cascade_high_balance[0, "z1"].body)
    cap_body = pyo.value(m.cascade_high_cap[0, "coal_chp", "z1"].body)
    low_body = pyo.value(m.cascade_low_balance[0, "z1"].body)

    assert high_body >= 50.0 - 1e-9  # high-balance satisfied
    assert cap_body <= 1e-9  # 50 - 80 <= 0
    # low: residual(80-50=30) + gas(20) = 50 >= 50
    assert abs(low_body - 50.0) < 1e-9


def test_c14_scenario_mild_low_grade_sufficient():
    """温和天气：低温需求为主，低品位热源即可满足低温需求。

    demand_high=10, demand_low=90; air_source_hp (55 °C) covers most low.
    """
    m = _make_base_model(
        {"coal_chp": 120.0, "air_source_hp": 55.0},
        demand_high=10.0,
        demand_low=90.0,
    )
    _run_cascade(m)

    m.x_out[0, "coal_chp", "z1"].fix(10.0)
    m.x_out[0, "air_source_hp", "z1"].fix(90.0)
    m.x_high_grade[0, "coal_chp", "z1"].fix(10.0)

    # high-balance: 10 >= 10 OK
    assert pyo.value(m.cascade_high_balance[0, "z1"].body) >= 10.0 - 1e-9
    # low-balance: residual(10-10=0) + ashp(90) = 90 >= 90 OK
    low_body = pyo.value(m.cascade_low_balance[0, "z1"].body)
    assert abs(low_body - 90.0) < 1e-9


# ---------------------------------------------------------------------------
# Integration: full _build_base_model dispatch
# ---------------------------------------------------------------------------

class _DummyZone:
    def __init__(self, zone_id, high_frac=0.25):
        self.id = zone_id
        self.high_temp_demand_fraction = high_frac


class _DummySiting:
    solar_max_mw = 10.0
    water_source_available = True
    waste_heat_max_mw = 0.0
    aquifer_available = False
    borehole_available = False
    gas_available = True


class _DummyPipe:
    def __init__(self, from_z, to_z, length):
        self.from_zone = from_z
        self.to_zone = to_z
        self.length_m = length
        self.diameter_mm = 500.0  # S1 T3：pipe_flow 运行 LP 全管硬需 vel_cap 输入
        self.is_existing = False


class _DummyNetwork:
    def __init__(self, pipes=None):
        self.pipes = pipes or []


class _DummyComfort:
    T_min = 18
    T_max = 22


class _DummyNetworkParams:
    heat_loss_coefficient_W_per_mK_default = 0.6
    supply_temp_C = 110
    ground_temp_C = 10
    return_temp_C = 45
    return_temp_min_C = 45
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


def _make_full_config(
    zone_ids, source_ids, storage_ids, high_fracs=None, pipes=None
):
    if high_fracs is None:
        high_fracs = [0.2] * len(zone_ids)

    class _Cfg:
        pass

    cfg = _Cfg()
    cfg.spatial = type(
        "Sp",
        (),
        {
            "zones": [
                _DummyZone(z, f)
                for z, f in zip(zone_ids, high_fracs, strict=False)
            ],
            "network": _DummyNetwork(pipes),
            "heat_source_sites": [],
        },
    )()
    cfg.technologies = _DummyTech(source_ids, storage_ids)
    cfg.comfort = _DummyComfort()
    cfg.network_params = _DummyNetworkParams()
    cfg.economic = _DummyEconomic()
    cfg.techno_economic = None
    return cfg


def test_c14_integration_dispatch_builds_cascade():
    """Full _build_base_model with grade demand -> cascade constraints exist."""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1"]
    # coal_chp -> high grade (120 °C, via "coal" naming pattern)
    # air_source_hp -> low grade (55 °C, via "air_source" naming pattern)
    source_ids = ["coal_chp", "air_source_hp"]
    storage_ids = ["water_tank"]
    n_t = 3
    demand = np.ones((n_t, 1)) * 100.0

    mi = ModelInput(
        demand=demand,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
        demand_high_grade=demand * 0.2,
        demand_low_grade=demand * 0.8,
    )
    config = _make_full_config(zone_ids, source_ids, storage_ids, [0.2])

    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    assert hasattr(model, "cascade_high_balance")
    assert hasattr(model, "cascade_high_cap")
    assert hasattr(model, "cascade_low_balance")
    assert hasattr(model, "x_high_grade")
    # air_source_hp (55 °C) is low-grade -> x_high_grade fixed 0.
    assert model.x_high_grade[0, "air_source_hp", "z1"].fixed
    assert pyo.value(model.x_high_grade[0, "air_source_hp", "z1"]) == 0.0


def test_c14_integration_dispatch_no_grade_skips():
    """Full _build_base_model without grade demand -> cascade absent."""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1"]
    source_ids = ["coal_chp"]
    storage_ids = []
    n_t = 2

    mi = ModelInput(
        demand=np.ones((n_t, 1)) * 50.0,
        T_ambient=np.full(n_t, 0.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
        # demand_high_grade / demand_low_grade left as None
    )
    config = _make_full_config(zone_ids, source_ids, storage_ids)

    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    assert not hasattr(model, "cascade_high_balance")
    assert not hasattr(model, "x_high_grade")


def test_c14_integration_transfers_relieve_high_demand():
    """Full _build_base_model: pipe imports enter the (1')/(3') bodies.

    z1's high demand (50 MW) is relieved by 100 MW of pipe imports from z2
    (gross q⁺ on pipe index 0).  With x_high_grade = 30:
      (1') body = 30 + 100 = 130 >= 50
      (3') body = (0 - 30) + 100 = 70 >= 50
    """
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model
    from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

    zone_ids = ["z1", "z2"]
    source_ids = ["coal_chp"]  # high grade (120 °C via "coal" pattern)
    storage_ids = []
    n_t = 2
    pipes = [_DummyPipe("z2", "z1", 1000.0)]

    demand = np.zeros((n_t, 2))
    demand[:, 0] = 100.0
    high = np.zeros((n_t, 2))
    high[:, 0] = 50.0
    low = np.zeros((n_t, 2))
    low[:, 0] = 50.0

    mi = ModelInput(
        demand=demand,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
        demand_high_grade=high,
        demand_low_grade=low,
    )
    config = _make_full_config(zone_ids, source_ids, storage_ids, pipes=pipes)

    model = _build_base_model(config, mi, OPERATION_CONSTRAINTS)

    assert hasattr(model, "cascade_high_balance")
    # Net-import zone: no local output, heat arrives via the z2 -> z1 pipe.
    model.x_out[0, "coal_chp", "z1"].fix(0.0)
    model.q_plus[0, 0].fix(100.0)  # pipe index 0 = (z2, z1)
    model.x_high_grade[0, "coal_chp", "z1"].fix(30.0)

    # (1') body = sum(x_high_grade) + transfers_in = 30 + 100 = 130.
    high_body = pyo.value(model.cascade_high_balance[0, "z1"].body)
    assert abs(high_body - 130.0) < 1e-9
    # (3') body = (0 - 30) + 100 = 70.
    low_body = pyo.value(model.cascade_low_balance[0, "z1"].body)
    assert abs(low_body - 70.0) < 1e-9
