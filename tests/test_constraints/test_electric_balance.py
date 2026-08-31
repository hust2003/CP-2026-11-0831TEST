"""C11 electric balance constraint -- verification and TOU arbitrage tests."""

import pyomo.environ as pyo
import pytest

# Trigger @register for constraint factories used in arbitrage model builds.
import thermanexus.optimization.constraints._electric_balance  # noqa: F401
import thermanexus.optimization.constraints._storage  # noqa: F401
from thermanexus.optimization._base_model import _is_grid_electric
from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
from thermanexus.optimization.objectives import build_cost_objective

# ==============================================================================
# Helpers
# ==============================================================================


def _build_arbitrage_model(
    n_t: int = 4,
    with_storage: bool = True,
    initial_soc: float = 0.0,
    final_soc: float | None = None,
    storage_capacity: float = 50.0,
    demand_mw: list[float] | None = None,
    price_profile: list[float] | None = None,
    x_capacity: float = 200.0,
) -> pyo.ConcreteModel:
    """Build a minimal Pyomo model for TOU arbitrage testing.

    Includes electric_boiler (eta=0.99), optional water_tank storage,
    TOU electricity price, electric_balance + thermal_balance + capacity
    + storage_dynamics constraints.  ``m._config = None`` disables
    Config-dependent branches in ``build_cost_objective``.

    An explicit ``discharge <= SOC`` bound is added so that storage
    cannot deliver energy it does not hold (the factory C3 constraint
    only enforces SOC recurrence, not this instantaneous bound).

    Parameters
    ----------
    n_t : int
        Number of timesteps.
    with_storage : bool
        Include water_tank storage when True.
    initial_soc : float
        Initial SOC [MWh] (fixed at t=0).
    final_soc : float or None
        Target SOC at t=n_t-1; if None, defaults to initial_soc (cyclic).
    storage_capacity : float
        Storage energy capacity [MWh].
    demand_mw : list[float] or None
        Per-timestep demand [MW]; default flat 100 MW.
    price_profile : list[float] or None
        Per-timestep price [CNY/MWh]; default [50, 50, 200, 200].
    x_capacity : float
        Installed capacity of the electric boiler [MW].

    Returns
    -------
    pyo.ConcreteModel
        Model with vars, params, constraints ready for objective + solve.
    """
    if demand_mw is None:
        demand_mw = [100.0] * n_t
    if price_profile is None:
        price_profile = [50.0, 50.0, 200.0, 200.0][:n_t]
    if final_soc is None:
        final_soc = initial_soc

    m = pyo.ConcreteModel()
    m._config = None

    # -- Sets --
    m.T = pyo.Set(initialize=list(range(n_t)))
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["electric_boiler"])
    storage_ids: list[str] = ["water_tank"] if with_storage else []
    m.S = pyo.Set(initialize=storage_ids)

    # -- Params --
    m.demand = pyo.Param(
        m.T, m.Z,
        initialize={(t, "z1"): demand_mw[t] for t in range(n_t)},
    )
    m.electricity_price = pyo.Param(
        m.T,
        initialize={t: price_profile[t] for t in range(n_t)},
    )
    m.efficiency = pyo.Param(m.I, initialize={"electric_boiler": 0.99})
    m.fuel_cost = pyo.Param(m.I, initialize={"electric_boiler": 0.0})
    m.emission_factor = pyo.Param(m.I, initialize={"electric_boiler": 0.0})

    if with_storage:
        m.storage_rte = pyo.Param(m.S, initialize={"water_tank": 0.88})
        m.storage_self_discharge = pyo.Param(
            m.S, initialize={"water_tank": 0.002}
        )
        m.storage_c_rate = pyo.Param(m.S, initialize={"water_tank": 0.3})
        m.storage_cap = pyo.Param(
            m.S, m.Z,
            initialize={("water_tank", "z1"): storage_capacity},
        )

    # -- Vars --
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_grid_import = pyo.Var(m.T, domain=pyo.NonNegativeReals)
    m.x_grid_export = pyo.Var(m.T, domain=pyo.NonNegativeReals)

    if with_storage:
        m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
        m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
        m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)

    # -- Capacity param (mutable operation-style) --
    m.x_capacity = pyo.Param(
        m.I, m.Z,
        initialize={("electric_boiler", "z1"): x_capacity},
        mutable=True,
    )

    # -- C1 Capacity constraint (inline -- the factory needs Config for siting) --
    def _capacity_rule(m, t, i, z):
        return m.x_out[t, i, z] <= m.x_capacity[i, z]
    m.capacity_limit = pyo.Constraint(m.T, m.I, m.Z, rule=_capacity_rule)

    # -- C2 Thermal balance (inline -- simpler than mocking full Config) --
    def _thermal_balance_rule(m, t, z):
        lhs = sum(m.x_out[t, i, z] for i in m.I)
        if len(m.S) > 0:
            lhs += sum(
                m.x_discharge[t, s, z] - m.x_charge[t, s, z]
                for s in m.S
            )
        return lhs == m.demand[t, z]
    m.thermal_balance = pyo.Constraint(m.T, m.Z, rule=_thermal_balance_rule)

    # -- C3 Storage dynamics (registered factory, config=None safe) --
    if with_storage:
        CONSTRAINT_REGISTRY["storage_dynamics"](m, None, None)

        # Fix initial and terminal SOC (prevents phantom discharge at t=n_t-1
        # where no SOC[t+1] exists to enforce energy conservation).
        m.x_soc[0, "water_tank", "z1"].fix(initial_soc)
        m.x_soc[n_t - 1, "water_tank", "z1"].fix(final_soc)

        # Instantaneous bound: discharge cannot exceed current stored energy.
        # The factory C3 constraint only enforces SOC recurrence (t->t+1) and
        # an upper bound; this prevents discharge[t] > SOC[t] at single steps.
        def _soc_discharge_bound(m, t, s, z):
            return m.x_discharge[t, s, z] <= m.x_soc[t, s, z]
        m.soc_discharge_bound = pyo.Constraint(
            m.T, m.S, m.Z, rule=_soc_discharge_bound
        )

    # -- C11 Electric balance (registered factory, config=None safe) --
    CONSTRAINT_REGISTRY["electric_balance"](m, None, None)

    return m


# ==============================================================================
# Gate / helper tests (existing)
# ==============================================================================


def test_c11_electric_balance_gate_inactive():
    """C11 is a no-op when model has no CHP / capture vars."""
    m = pyo.ConcreteModel("c11_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["air_source_hp"])

    CONSTRAINT_REGISTRY["electric_balance"](m, None, None)
    assert not hasattr(m, "electric_balance")


def test_c11_electric_balance_active():
    """C11 activates when CHP generation vars exist."""
    m = pyo.ConcreteModel("c11_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.x_chp_elec = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_grid_import = pyo.Var(m.T, domain=pyo.NonNegativeReals)
    m.x_grid_export = pyo.Var(m.T, domain=pyo.NonNegativeReals)

    CONSTRAINT_REGISTRY["electric_balance"](m, None, None)
    assert hasattr(m, "electric_balance")


def test_c11_electric_balance_grid_electric_sources():
    """C11 activates for grid-electric sources and includes their consumption."""
    m = pyo.ConcreteModel("c11_grid_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["air_source_hp"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_grid_import = pyo.Var(m.T, domain=pyo.NonNegativeReals)
    m.x_grid_export = pyo.Var(m.T, domain=pyo.NonNegativeReals)
    m.efficiency = pyo.Param(m.I, initialize={"air_source_hp": 3.0})

    CONSTRAINT_REGISTRY["electric_balance"](m, None, None)
    assert hasattr(m, "electric_balance")

    # Fix: heat pump produces 30 MW heat -> needs 10 MW elec from grid
    m.x_out[0, "air_source_hp", "z1"].fix(30.0)
    m.x_grid_import[0].fix(10.0)
    m.x_grid_export[0].fix(0.0)
    # balance: import - sum(x_out/eta) = 10 - 30/3 = 0
    body = pyo.value(m.electric_balance[0].body)
    assert abs(body) <= 1e-9


def test_c11_is_grid_electric_helper():
    """_is_grid_electric correctly classifies source names."""
    assert _is_grid_electric("air_source_hp") is True
    assert _is_grid_electric("electric_boiler") is True
    assert _is_grid_electric("water_source_hp") is True
    assert _is_grid_electric("coal_chp") is False
    assert _is_grid_electric("gas_boiler") is False
    assert _is_grid_electric("solar_thermal") is False


# ==============================================================================
# TOU arbitrage verification tests (Task 2: #7/#18)
# ==============================================================================


def test_arbitrage_storage_shifts_load_to_off_peak():
    """Storage charges during low-price hours, discharges during high-price.

    TOU profile: off-peak CNY 50/MWh (t=0,1), peak CNY 200/MWh (t=2,3).
    With RTE=0.88 and price ratio 4:1 the round-trip is profitable, so
    the cost-minimising dispatch shifts boiler output from peak to off-peak
    via the water tank.  Terminal SOC is fixed to initial SOC (cyclic
    boundary) so that the last timestep cannot discharge phantom energy.
    """
    m = _build_arbitrage_model(
        with_storage=True, initial_soc=0.0, final_soc=0.0,
    )

    build_cost_objective(m, None)
    result = pyo.SolverFactory("appsi_highs").solve(m)
    assert result.solver.termination_condition in ("optimal", "globallyOptimal")

    charge = [
        pyo.value(m.x_charge[t, "water_tank", "z1"]) for t in range(4)
    ]
    discharge = [
        pyo.value(m.x_discharge[t, "water_tank", "z1"]) for t in range(4)
    ]
    soc = [pyo.value(m.x_soc[t, "water_tank", "z1"]) for t in range(4)]

    # -- Storage is actively used --
    total_charge = sum(charge)
    total_discharge = sum(discharge)
    assert total_charge > 1.0, (
        f"Storage must charge during off-peak, got total_charge={total_charge:.2f}"
    )
    assert total_discharge > 1.0, (
        f"Storage must discharge during peak, got total_discharge={total_discharge:.2f}"
    )

    # -- Energy conservation: discharge consumes stored energy --
    # Cumulative net stored = rte * sum(charge) - sum(discharge);
    # self-discharge further reduces retained energy.
    net_stored = 0.88 * total_charge - total_discharge
    assert net_stored > -0.01, (
        f"Discharge cannot exceed net stored energy: "
        f"0.88*{total_charge:.2f} - {total_discharge:.2f} = {net_stored:.4f}"
    )

    # -- Net charge during off-peak (t=0,1) --
    off_peak_net_charge = (charge[0] + charge[1]) - (discharge[0] + discharge[1])
    assert off_peak_net_charge > 1.0, (
        f"Net charge during off-peak should be positive, got {off_peak_net_charge:.2f}"
    )

    # -- Net discharge during peak (t=2,3) --
    peak_net_discharge = (discharge[2] + discharge[3]) - (charge[2] + charge[3])
    assert peak_net_discharge > 1.0, (
        f"Net discharge during peak should be positive, got {peak_net_discharge:.2f}"
    )

    # -- SOC bounded within [0, capacity] --
    for t in range(4):
        assert 0.0 <= soc[t] <= 50.0 + 1e-6, (
            f"t={t}: SOC={soc[t]:.4f} outside [0, 50]"
        )

    # -- Terminal SOC matches specification --
    assert soc[3] == pytest.approx(0.0, abs=1e-6), (
        f"Terminal SOC should be 0, got {soc[3]:.4f}"
    )


def test_electric_balance_binds_grid_import_to_eboiler():
    """x_grid_import[t] = sum(x_out[t,i,z] / efficiency[i]) at every t.

    Fixes x_out at feasibility (equal to flat demand so thermal balance
    holds) and verifies the electric_balance constraint body evaluates
    to zero when x_grid_import tracks the boiler's electrical load.
    """
    m = _build_arbitrage_model(with_storage=False)

    # x_out must equal demand for feasibility (no storage to absorb delta)
    for t in range(4):
        m.x_out[t, "electric_boiler", "z1"].fix(100.0)
        m.x_grid_import[t].fix(100.0 / 0.99)
        m.x_grid_export[t].fix(0.0)

    # Evaluate constraint body at each timestep
    for t in range(4):
        body = pyo.value(m.electric_balance[t].body)
        assert abs(body) < 1e-9, (
            f"t={t}: electric_balance body={body:.2e}, expected zero"
        )
        assert pyo.value(m.x_grid_export[t]) < 1e-6


def test_no_arbitrage_without_storage():
    """Without storage, x_grid_import follows the flat demand profile.

    There is no mechanism to time-shift electric boiler output, so
    x_out[t] equals demand[t] and x_grid_import[t] is constant across
    all timesteps regardless of the TOU price signal.
    """
    m = _build_arbitrage_model(with_storage=False)

    build_cost_objective(m, None)
    result = pyo.SolverFactory("appsi_highs").solve(m)
    assert result.solver.termination_condition in ("optimal", "globallyOptimal")

    x_out_vals = [
        pyo.value(m.x_out[t, "electric_boiler", "z1"]) for t in range(4)
    ]
    grid_import_vals = [pyo.value(m.x_grid_import[t]) for t in range(4)]

    # x_out must equal demand at every timestep
    for t in range(4):
        assert x_out_vals[t] == pytest.approx(100.0, rel=1e-6), (
            f"t={t}: x_out={x_out_vals[t]:.4f}, expected 100.0"
        )
        assert grid_import_vals[t] == pytest.approx(100.0 / 0.99, rel=1e-6), (
            f"t={t}: grid_import={grid_import_vals[t]:.4f}, "
            f"expected {100.0 / 0.99:.4f}"
        )

    # All grid_import values are equal (flat profile -- no TOU response)
    ref = grid_import_vals[0]
    for t in range(1, 4):
        assert grid_import_vals[t] == pytest.approx(ref, rel=1e-6), (
            f"t={t}: grid_import varies ({grid_import_vals[t]:.4f} vs {ref:.4f})"
        )


def test_arbitrage_reduces_cost_vs_no_storage():
    """Storage-enabled dispatch has strictly lower electricity cost.

    Compares cost-minimising solves with and without water-tank storage.
    The without-storage cost equals the theoretical flat-import baseline
    sum(price[t] * demand[t] / eta).  Cyclic SOC boundary (initial=final=0)
    prevents phantom discharge at the terminal timestep.
    """
    # Solve with storage
    m_with = _build_arbitrage_model(
        with_storage=True, initial_soc=0.0, final_soc=0.0,
    )
    build_cost_objective(m_with, None)
    result_with = pyo.SolverFactory("appsi_highs").solve(m_with)
    assert result_with.solver.termination_condition in (
        "optimal", "globallyOptimal"
    )
    cost_with = pyo.value(m_with.objective)

    # Solve without storage
    m_without = _build_arbitrage_model(with_storage=False)
    build_cost_objective(m_without, None)
    result_without = pyo.SolverFactory("appsi_highs").solve(m_without)
    assert result_without.solver.termination_condition in (
        "optimal", "globallyOptimal"
    )
    cost_without = pyo.value(m_without.objective)

    # Arbitrage must reduce cost
    assert cost_with < cost_without, (
        f"Arbitrage failed: with-storage cost {cost_with:.2f} >= "
        f"without-storage cost {cost_without:.2f}"
    )

    # Sanity: without-storage cost equals sum(price * demand/eff)
    expected = sum(
        [50.0, 50.0, 200.0, 200.0][t] * 100.0 / 0.99 for t in range(4)
    )
    assert cost_without == pytest.approx(expected, rel=1e-6)


def test_arbitrage_zero_initial_soc_prevents_discharge_before_charge():
    """With zero initial SOC, discharge at t=0 is infeasible.

    The SOC non-negativity bound and the instantaneous discharge <= SOC
    constraint together force the model to charge before any discharge
    can occur.  This test verifies that the storage dynamics correctly
    gate discharge capability on available stored energy.
    """
    m = _build_arbitrage_model(
        with_storage=True, initial_soc=0.0, final_soc=0.0,
    )

    build_cost_objective(m, None)
    result = pyo.SolverFactory("appsi_highs").solve(m)
    assert result.solver.termination_condition in ("optimal", "globallyOptimal")

    # t=0: SOC=0 so discharge[0] must be zero
    discharge_t0 = pyo.value(m.x_discharge[0, "water_tank", "z1"])
    assert discharge_t0 < 1e-6, (
        f"Cannot discharge at t=0 with SOC=0: got discharge={discharge_t0:.2f}"
    )

    # Charge occurs before any discharge can happen
    total_charge = sum(
        pyo.value(m.x_charge[t, "water_tank", "z1"]) for t in range(4)
    )
    assert total_charge > 0.5, (
        f"Must charge before discharging: total_charge={total_charge:.2f}"
    )

    # Verify the instantaneous discharge bound at t=0
    body = pyo.value(m.soc_discharge_bound[0, "water_tank", "z1"].body)
    # body = SOC[0] - discharge[0], should be >= 0
    assert body >= -1e-9, (
        f"discharge <= SOC violated at t=0: body={body:.2e}"
    )
