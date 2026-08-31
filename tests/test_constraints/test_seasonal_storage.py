"""C13 季节性储能跨典型日 SOC 链接的测试。"""

import numpy as np
import pyomo.environ as pyo


def _build_c13_model(n_days: int = 2, steps_per_day: int = 2) -> pyo.ConcreteModel:
    """Minimal standalone C13 model (no full investment pipeline)."""
    m = pyo.ConcreteModel("c13_cycle_test")
    n_t = n_days * steps_per_day
    m.T = pyo.Set(initialize=list(range(n_t)))
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["pit_storage", "water_tank"])
    m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.K = pyo.Set(initialize=list(range(n_days)))
    weights = {k: float(3 + 2 * k) for k in m.K}  # day 0: 3 days, day 1: 5 days
    m.cluster_weights = pyo.Param(m.K, initialize=weights)
    m.storage_self_discharge = pyo.Param(
        m.S, initialize={"pit_storage": 0.0003, "water_tank": 0.002}
    )

    import thermanexus.optimization.constraints._seasonal_storage  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["seasonal_storage"](m, None, None)
    return m


def test_c13_cross_day_soc_linking():
    """C13 links SOC_end of day k to SOC_start of day k+1 with decay."""
    m = pyo.ConcreteModel("c13_test")
    # Simulate 2 typical days x 2 timesteps each
    m.T = pyo.Set(initialize=[0, 1, 2, 3])
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["pit_storage", "water_tank"])

    m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)

    # cluster weights: day 0 covers 3 real days, day 1 covers 5 real days
    m.K = pyo.Set(initialize=[0, 1])
    m.cluster_weights = pyo.Param(
        m.K, initialize={0: 3.0, 1: 5.0}
    )
    m.storage_self_discharge = pyo.Param(
        m.S, initialize={"pit_storage": 0.0003, "water_tank": 0.002}
    )

    import thermanexus.optimization.constraints._seasonal_storage  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["seasonal_storage"](m, None, None)

    assert hasattr(m, "seasonal_soc_link")


def test_c13_no_cluster_weights_skips():
    """C13 skips when cluster_weights is missing."""
    m = pyo.ConcreteModel("c13_no_clusters")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["pit_storage"])

    import thermanexus.optimization.constraints._seasonal_storage  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["seasonal_storage"](m, None, None)

    assert not hasattr(m, "seasonal_soc_link")


def test_c13_cyclic_link_last_to_first():
    """Cyclic closure (S6 T1): last typical-day end SOC links to first
    typical-day start SOC with the SAME decay rate as k -> k+1, using the
    last day's weight (weight cycle).

    Model: 2 typical days x 2h, weights {0: 3.0, 1: 5.0}.
      k=0 link:  x_soc[2] == x_soc[1] * (1-sigma)^(3*24)
      k=1 link:  x_soc[0] == x_soc[3] * (1-sigma)^(5*24)   <- cyclic closure
    """
    m = _build_c13_model(n_days=2, steps_per_day=2)
    assert hasattr(m, "seasonal_soc_link")

    decay_w0 = (1 - 0.002) ** (3 * 24)
    decay_w1 = (1 - 0.002) ** (5 * 24)

    # k -> k+1 link preserved (day 0 end -> day 1 start)
    m.x_soc[1, "water_tank", "z1"].fix(100.0)
    m.x_soc[2, "water_tank", "z1"].fix(100.0 * decay_w0)
    body = pyo.value(
        m.seasonal_soc_link[0, "water_tank", "z1"].body
    )
    assert abs(body) < 1e-9

    # cyclic closure: last day end -> first day start, decay by w_last=5 days
    m.x_soc[3, "water_tank", "z1"].fix(100.0)
    m.x_soc[0, "water_tank", "z1"].fix(100.0 * decay_w1)
    body = pyo.value(
        m.seasonal_soc_link[1, "water_tank", "z1"].body
    )
    assert abs(body) < 1e-9


def test_c13_single_typical_day_gets_cycle_link():
    """A single typical day (n_weights=1) gets ONLY the cyclic link
    (day closes on itself) — previously range(n_weights-1)=range(0) built
    no constraint at all, leaving the free-lunch hole wide open."""
    m = _build_c13_model(n_days=1, steps_per_day=2)
    assert hasattr(m, "seasonal_soc_link")
    # one k index (the cyclic one) x S x Z — previously range(0) built none
    assert len(m.seasonal_soc_link) == len(m.S) * len(m.Z)
    # the only link is cyclic: x_soc[0] == x_soc[1] * (1-sigma)^(w0*24)
    decay_w0 = (1 - 0.002) ** (3 * 24)
    m.x_soc[1, "water_tank", "z1"].fix(50.0)
    m.x_soc[0, "water_tank", "z1"].fix(50.0 * decay_w0)
    body = pyo.value(
        m.seasonal_soc_link[0, "water_tank", "z1"].body
    )
    assert abs(body) < 1e-9


def test_c13_skips_cold_storage():
    """spec §4.2：C13 跨典型日语义不适用于蓄冷——cold_storage 跳过链接
    （跨典型日 SOC 自由）而 water_tank 仍被链接（k→k+1 + cyclic closure）。"""
    m = pyo.ConcreteModel("c13_cold_storage_skip")
    n_days, spd = 2, 2
    m.T = pyo.Set(initialize=list(range(n_days * spd)))
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["water_tank", "cold_storage"])
    m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.K = pyo.Set(initialize=list(range(n_days)))
    m.cluster_weights = pyo.Param(m.K, initialize={0: 3.0, 1: 5.0})
    m.storage_self_discharge = pyo.Param(
        m.S, initialize={"water_tank": 0.002, "cold_storage": 0.0}
    )

    import thermanexus.optimization.constraints._seasonal_storage  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["seasonal_storage"](m, None, None)

    assert hasattr(m, "seasonal_soc_link")
    idx = list(m.seasonal_soc_link)
    # 仅 water_tank 被链接（k→k+1 + cyclic = 2 条）；cold_storage 无任何链接
    assert all(s == "water_tank" for (_k, s, _z) in idx)
    assert len(idx) == 2


def test_c13_investment_lp_cold_storage_free_across_typical_days():
    """spec §4.2 投资 LP 端到端：含 cold_storage 的投资 LP（cluster_weights）
    → seasonal_soc_link 无 cold_storage 索引（跨典型日自由）而 water_tank
    仍被链接（2 典型日 → k→k+1 + cyclic 共 2 条）。"""
    from contracts import ModelInput, StorageParams, TechnoEconomicConfig
    from tests.test_investment import DummyConfig
    from thermanexus.optimization.investment import build_investment_model

    zone_ids = ["z1"]
    source_ids = ["gas_boiler"]
    storage_ids = ["water_tank", "cold_storage"]
    n_t = 4  # 2 typical days x 2h

    config = DummyConfig(zone_ids, source_ids, storage_ids)
    config.technologies.storage["water_tank"].overrides = {"capacity_MWh": 500.0}
    config.techno_economic = TechnoEconomicConfig(
        storage_params={
            "water_tank": StorageParams(
                name="water_tank",
                capex_CNY_per_kWh=0.0,
                rte=0.88,
                self_discharge_rate_per_h=0.002,
                capacity_MWh=500.0,
                c_rate=0.3,
            )
        }
    )

    mi = ModelInput(
        demand=np.array([[600.0], [100.0], [100.0], [100.0]]),
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
        cluster_weights=[3.0, 5.0],
        zone_cold_storage_MWh=np.array([10.0]),
    )

    model = build_investment_model(config, mi)
    assert hasattr(model, "seasonal_soc_link")

    linked_s = [s for (_k, s, _z) in model.seasonal_soc_link]
    # water_tank 仍被链接（k→k+1 + cyclic closure）
    assert linked_s.count("water_tank") == 2
    # cold_storage 无任何链接——跨典型日 SOC 自由（spec §4.2）
    assert "cold_storage" not in linked_s


def test_free_lunch_closed_after_cycle_binding():
    """Free-lunch regression (S6 T1): without cyclic closure the investment
    LP fills x_soc at the season start for free and discharges it against
    fuel-priced demand.  With the closure link, all discharged energy must
    be paid for:  sum(discharge) <= rte * sum(charge) + one-hour demand
    (the C3 last-timestep SOC-balance skip is the only remaining leak,
    bounded by demand at the final hour).
    """
    from contracts import ModelInput, StorageParams, TechnoEconomicConfig
    from tests.test_investment import DummyConfig
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.solver import solve

    zone_ids = ["z1"]
    source_ids = ["gas_boiler"]
    storage_ids = ["water_tank"]
    n_t = 4  # 2 typical days x 2h

    config = DummyConfig(zone_ids, source_ids, storage_ids)
    config.technologies.storage["water_tank"].overrides = {"capacity_MWh": 500.0}
    config.techno_economic = TechnoEconomicConfig(
        storage_params={
            "water_tank": StorageParams(
                name="water_tank",
                capex_CNY_per_kWh=0.0,
                rte=0.88,
                self_discharge_rate_per_h=0.002,
                capacity_MWh=500.0,
                c_rate=0.3,
            )
        }
    )

    mi = ModelInput(
        demand=np.array([[600.0], [100.0], [100.0], [100.0]]),
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
        cluster_weights=[3.0, 5.0],
    )

    model = build_investment_model(config, mi)
    result = solve(model, objective="cost", solver_timeout_s=60)
    assert result.status == "optimal", f"Got status: {result.status}"

    total_charge = sum(
        pyo.value(model.x_charge[t, s, z], exception=False) or 0.0
        for t in model.T for s in model.S for z in model.Z
    )
    total_discharge = sum(
        pyo.value(model.x_discharge[t, s, z], exception=False) or 0.0
        for t in model.T for s in model.S for z in model.Z
    )
    rte = 0.88

    # The only free energy left after closure is the C3 last-timestep leak:
    # discharge at the final hour is not tied to SOC (bounded by demand).
    one_hour_demand = 100.0
    assert total_discharge <= rte * total_charge + one_hour_demand + 1e-6, (
        f"Free lunch: discharged {total_discharge:.1f} MWh with only "
        f"{total_charge:.1f} MWh charged (rte={rte})"
    )
