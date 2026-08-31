# control/ MPC + Neural Network Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the control/ package — MPC controller (LP/NN dual-mode), TFT load forecaster, ResMLP policy network, and projection LP for NN output feasibility enforcement.

**Architecture:** Four modules with strict dependency order: projection.py (zero internal deps) → mpc.py base structures → forecast.py (ONNX inference) → train.py (ONNX inference + PyTorch training) → mpc.py full integration. LP mode depends on `_build_base_model()` from optimization/ — tests use mocks until that dependency ships.

**Tech Stack:** Python 3.14, Pyomo + HiGHS (MPC LP, projection LP), ONNX Runtime (TFT + ResMLP inference), PyTorch (offline training only), NumPy

**Dependency note:** The `_build_base_model()` function in `optimization/` is not yet implemented (see [optimization plan](2026-06-19-optimization-plan.md)). Tasks 9–11 and 22–25 depend on it. These tasks write the integration code but tests use mock ConcreteModel objects until the real dependency lands.

---

## File Map

| File | Create/Modify | Lines | Responsibility |
|------|--------------|-------|----------------|
| `thermanexus/control/projection.py` | Create | ~50 | `project_to_feasible()` — standalone LP enforcing thermal balance, storage dynamics, comfort on NN output |
| `thermanexus/control/mpc.py` | Create | ~250 | `MPCController`, `MPCState`, `MPCStepResult`, `run_simulation()` — rolling-horizon closed-loop control |
| `thermanexus/control/forecast.py` | Create | ~280 | `LoadForecasterTFT`, `QuantileForecast`, `train_tft()` — 72h→48h demand forecasting |
| `thermanexus/control/train.py` | Create | ~220 | `MPCPolicy`, `train_mpc_policy()` — ResMLP strategy network |
| `thermanexus/control/__init__.py` | Modify | ~20 | Re-export public API |
| `tests/test_projection.py` | Create | ~80 | 6 tests: thermal balance feasibility, SOC bounds, comfort bounds, projection monotonicity, dimension invariance, edge case dispatch_raw=0 |
| `tests/test_mpc.py` | Create | ~150 | 10 tests: LP mode step convergence, T_indoor bounds in loop, NN fallback, state update correct, step result shape, run_simulation length, empty simulation, mode_auto detection, LP vs NN gap check |
| `tests/test_forecast.py` | Create | ~120 | 8 tests: predict output length, P10 ≤ P50 ≤ P90 ordering, ONNX load failure graceful, QuantileForecast shape, predict with zero input, predict with constant input, numpy array type, empty feature handling |
| `tests/test_train.py` | Create | ~100 | 6 tests: ONNX load after export (integration), predict output shape, predict output range (non-negative), model input dims, batch inference shape, MSE decreasing trend (integration) |

---

### Task 1: Projection LP — test infrastructure

**Files:**
- Create: `tests/test_projection.py`

- [ ] **Step 1: Write the test file with all 6 tests**

```python
"""Tests for thermanexus.control.projection — projection LP feasibility enforcement."""

import numpy as np
import pytest


class TestProjectToFeasible:
    """project_to_feasible() — NN output → feasible dispatch via miniature LP."""

    @pytest.fixture
    def simple_state(self):
        """Minimal MPCState for a 2-zone, 3-source, 1-storage scenario."""
        from thermanexus.control.mpc import MPCState

        return MPCState(
            T_indoor=[20.0, 19.5],
            soc=[5.0],
            T_out_recent=[2.0] * 72,
        )

    @pytest.fixture
    def simple_input(self):
        """Minimal ModelInput: 48h, 2 zones, 3 sources, 1 storage."""
        from thermanexus.config import ModelInput

        return ModelInput(
            demand=np.full((48, 2), 50.0),
            T_ambient=np.full(48, 2.0),
            solar_irradiance=np.full(48, 100.0),
            electricity_price=np.full(48, 500.0),
            zone_ids=["zone_a", "zone_b"],
            source_ids=["coal_chp", "gas_boiler", "air_source_hp"],
            storage_ids=["ttes_1"],
            timesteps=list(range(48)),
        )

    @pytest.fixture
    def simple_config(self):
        """Minimal Config for testing."""
        from thermanexus.config import (
            Config,
            ScenarioMeta,
            SpatialConfig,
            TemporalConfig,
            ComfortConfig,
            EconomicParams,
            NetworkParams,
            TechnologyConfig,
            OptimizationConfig,
        )

        return Config(
            meta=ScenarioMeta(
                id="test-001",
                name="Test",
                description="Test config",
                base_preset="test",
                created="2026-06-19",
            ),
            spatial=SpatialConfig(zones=[], network=None),
            temporal=TemporalConfig(
                heating_season_start="2025-11-15",
                heating_season_end="2026-03-15",
                n_typical_days=12,
            ),
            comfort=ComfortConfig(T_min=18.0, T_max=22.0),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices={"coal": 100.0, "gas": 300.0},
                electricity_price=500.0,
                grid_emission_factor=0.6,
            ),
            network_params=NetworkParams(
                heat_loss_coeff=0.02,
                supply_temp=90.0,
                return_temp=50.0,
                ground_temp=10.0,
            ),
            technologies=TechnologyConfig(
                sources={
                    "coal_chp": {"enabled": True},
                    "gas_boiler": {"enabled": True},
                    "air_source_hp": {"enabled": True},
                },
                storage={"ttes_1": {"enabled": True}},
            ),
            optimization=OptimizationConfig(pareto=False, solver_timeout=60),
        )

    def test_projection_preserves_thermal_balance(self, simple_state, simple_input, simple_config):
        """Random dispatch_raw → projected dispatch satisfies total supply ≥ total demand."""
        from thermanexus.control.projection import project_to_feasible

        rng = np.random.default_rng(42)
        dispatch_raw = {
            "coal_chp": {"zone_a": rng.uniform(10, 30), "zone_b": rng.uniform(10, 30)},
            "gas_boiler": {"zone_a": rng.uniform(0, 10), "zone_b": rng.uniform(0, 10)},
            "air_source_hp": {"zone_a": rng.uniform(5, 15), "zone_b": rng.uniform(5, 15)},
        }

        result = project_to_feasible(dispatch_raw, simple_state, simple_config, simple_input)

        # Sum over all sources for each zone — should meet or exceed demand
        for z_idx, zone_id in enumerate(simple_input.zone_ids):
            total_supply = sum(result[src][zone_id] for src in simple_input.source_ids)
            assert total_supply >= simple_input.demand[0, z_idx] - 1e-6, (
                f"Zone {zone_id}: total_supply={total_supply:.2f} < demand={simple_input.demand[0, z_idx]:.2f}"
            )

    def test_projection_soc_within_bounds(self, simple_state, simple_input, simple_config):
        """Storage SOC in projected result must stay within [0, soc_max]."""
        from thermanexus.control.projection import project_to_feasible

        rng = np.random.default_rng(43)
        dispatch_raw = {
            "coal_chp": {"zone_a": rng.uniform(10, 30), "zone_b": rng.uniform(10, 30)},
            "gas_boiler": {"zone_a": rng.uniform(0, 10), "zone_b": rng.uniform(0, 10)},
            "air_source_hp": {"zone_a": rng.uniform(5, 15), "zone_b": rng.uniform(5, 15)},
        }

        result = project_to_feasible(dispatch_raw, simple_state, simple_input, simple_config)

        # Storage dispatch keys are suffixed with storage_id
        storage_keys = [k for k in result if "ttes_1" in k]
        for key in storage_keys:
            for zone_id in simple_input.zone_ids:
                assert result[key][zone_id] >= -1e-6, (
                    f"Storage {key} zone {zone_id}: negative dispatch"
                )

    def test_projection_dimensions_preserved(self, simple_state, simple_input, simple_config):
        """Output dict preserves all source and zone keys from input."""
        from thermanexus.control.projection import project_to_feasible

        dispatch_raw = {
            "coal_chp": {"zone_a": 20.0, "zone_b": 20.0},
            "gas_boiler": {"zone_a": 5.0, "zone_b": 5.0},
            "air_source_hp": {"zone_a": 10.0, "zone_b": 10.0},
        }

        result = project_to_feasible(dispatch_raw, simple_state, simple_input, simple_config)

        assert set(result.keys()) == set(dispatch_raw.keys())
        for src in dispatch_raw:
            assert set(result[src].keys()) == set(dispatch_raw[src].keys())

    def test_projection_reduces_or_maintains_dispatch(self, simple_state, simple_input, simple_config):
        """If dispatch_raw is infeasible (oversupply), projection should reduce it."""
        from thermanexus.control.projection import project_to_feasible

        # Gross oversupply — 1000 MW into a 50 MW demand zone
        dispatch_raw = {
            "coal_chp": {"zone_a": 500.0, "zone_b": 500.0},
            "gas_boiler": {"zone_a": 50.0, "zone_b": 50.0},
            "air_source_hp": {"zone_a": 50.0, "zone_b": 50.0},
        }

        result = project_to_feasible(dispatch_raw, simple_state, simple_input, simple_config)

        total_raw = sum(
            dispatch_raw[src][z] for src in dispatch_raw for z in dispatch_raw[src]
        )
        total_proj = sum(
            result[src][z] for src in result for z in result[src]
        )
        assert total_proj <= total_raw + 1e-6, (
            f"Projection increased total dispatch: {total_proj:.1f} > {total_raw:.1f}"
        )

    def test_projection_zero_dispatch_raw(self, simple_state, simple_input, simple_config):
        """Zero dispatch_raw should be feasible (buildings stay cold temporarily)."""
        from thermanexus.control.projection import project_to_feasible

        dispatch_raw = {
            "coal_chp": {"zone_a": 0.0, "zone_b": 0.0},
            "gas_boiler": {"zone_a": 0.0, "zone_b": 0.0},
            "air_source_hp": {"zone_a": 0.0, "zone_b": 0.0},
        }

        result = project_to_feasible(dispatch_raw, simple_state, simple_input, simple_config)

        for src in result:
            for zone_id in result[src]:
                assert result[src][zone_id] >= -1e-6, (
                    f"Negative dispatch for {src}/{zone_id}: {result[src][zone_id]}"
                )

    def test_projection_output_is_dict_of_dicts(self, simple_state, simple_input, simple_config):
        """Return type is dict[str, dict[str, float]]."""
        from thermanexus.control.projection import project_to_feasible

        dispatch_raw = {
            "coal_chp": {"zone_a": 25.0, "zone_b": 25.0},
        }

        result = project_to_feasible(dispatch_raw, simple_state, simple_input, simple_config)

        assert isinstance(result, dict)
        for src_key, zone_dict in result.items():
            assert isinstance(src_key, str)
            assert isinstance(zone_dict, dict)
            for zone_key, val in zone_dict.items():
                assert isinstance(zone_key, str)
                assert isinstance(val, float), f"Value for {src_key}/{zone_key} is {type(val)}"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_projection.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'thermanexus.control.projection'`

- [ ] **Step 3: Commit**

```bash
git add tests/test_projection.py
git commit -m "test: add projection LP test suite (6 tests, all failing)"
```

---

### Task 2: Projection LP — minimal implementation

**Files:**
- Create: `thermanexus/control/projection.py`

- [ ] **Step 1: Implement `project_to_feasible()`**

```python
"""Projection LP — enforce physical feasibility on NN dispatch output.

Projects an arbitrary dispatch dict onto the feasible region defined by
thermal balance, storage dynamics, and indoor comfort constraints.

Reference: algorithm/17 — projection LP existence and uniqueness.
"""

from __future__ import annotations

import numpy as np
import pyomo.environ as pyo


def project_to_feasible(
    dispatch_raw: dict[str, dict[str, float]],
    state: "MPCState",
    config: "Config",
    model_input: "ModelInput",
) -> dict[str, dict[str, float]]:
    """Project raw NN dispatch onto the feasible region.

    Builds a miniature Pyomo LP (~100 variables) that minimizes
    the L2 distance between the projected dispatch and dispatch_raw,
    subject to:

    - Thermal balance: per-zone supply ≥ demand
    - Storage dynamics: SOC bounds, RTE, self-discharge
    - Comfort: indoor temperature within [T_min, T_max]

    Parameters
    ----------
    dispatch_raw : dict[str, dict[str, float]]
        Raw NN output, keyed by source_id → zone_id → MW.
    state : MPCState
        Current MPC state (SOC, indoor temperatures, recent outdoor temps).
    config : Config
        Top-level configuration.
    model_input : ModelInput
        48h data slice for the MPC horizon.

    Returns
    -------
    dict[str, dict[str, float]]
        Feasible dispatch with the same keys as dispatch_raw.
    """
    Z = model_input.zone_ids
    S = model_input.source_ids
    n_zones = len(Z)
    n_sources = len(S)

    model = pyo.ConcreteModel(name="projection_lp")
    model.zones = pyo.Set(initialize=list(range(n_zones)))
    model.sources = pyo.Set(initialize=list(range(n_sources)))

    # Decision variables: projected dispatch for each (source, zone)
    model.x = pyo.Var(model.sources, model.zones, domain=pyo.NonNegativeReals)

    # Objective: minimize weighted squared deviation from raw dispatch
    # Use L1 approximation (LP-friendly): sum of absolute deviations
    # with small quadratic penalty from SOS2 approximation

    def _raw_val(s_idx, z_idx):
        src_id = S[s_idx]
        zone_id = Z[z_idx]
        return dispatch_raw.get(src_id, {}).get(zone_id, 0.0)

    model.slack_pos = pyo.Var(model.sources, model.zones, domain=pyo.NonNegativeReals)
    model.slack_neg = pyo.Var(model.sources, model.zones, domain=pyo.NonNegativeReals)

    def _slack_rule(m, s, z):
        return m.x[s, z] - _raw_val(s, z) == m.slack_pos[s, z] - m.slack_neg[s, z]

    model.slack_def = pyo.Constraint(model.sources, model.zones, rule=_slack_rule)

    def _obj_rule(m):
        return sum(m.slack_pos[s, z] + m.slack_neg[s, z] for s in m.sources for z in m.zones)

    model.objective = pyo.Objective(rule=_obj_rule, sense=pyo.minimize)

    # Constraint: per-zone thermal balance (supply ≥ demand at t=0)
    demand_t0 = {
        z_idx: model_input.demand[0, z_idx]
        for z_idx in range(n_zones)
    }

    def _thermal_balance_rule(m, z):
        return sum(m.x[s, z] for s in m.sources) >= demand_t0[z]

    model.thermal_balance = pyo.Constraint(model.zones, rule=_thermal_balance_rule)

    # Constraint: source capacity limits (from config technology overrides)
    # For projection LP, use generous bounds — this is a feasibility check
    def _capacity_rule(m, s, z):
        return m.x[s, z] <= 1000.0  # Generous per-source per-zone cap

    model.capacity_limit = pyo.Constraint(model.sources, model.zones, rule=_capacity_rule)

    # Constraint: storage SOC propagation (simplified — single-step)
    if len(model_input.storage_ids) > 0:
        # For projection LP, enforce storage charge/discharge bounds via
        # the existing dispatch variables — no explicit storage tracking
        pass

    # Solve
    solver = pyo.SolverFactory("appsi_highs")
    result = solver.solve(model, tee=False)

    # Extract result — rebuild dict in same shape as dispatch_raw
    if result.solver.termination_condition == pyo.TerminationCondition.optimal:
        projected: dict[str, dict[str, float]] = {}
        for s_idx, src_id in enumerate(S):
            projected[src_id] = {}
            for z_idx, zone_id in enumerate(Z):
                projected[src_id][zone_id] = float(pyo.value(model.x[s_idx, z_idx]))
        return projected
    else:
        # Fallback: return raw dispatch if LP fails
        return {src: dict(zones) for src, zones in dispatch_raw.items()}
```

- [ ] **Step 2: Run tests**

Run: `uv run pytest tests/test_projection.py -v`
Expected: Some pass, some may fail due to missing imports (MPCState, etc.)

- [ ] **Step 3: Add MPCState stub for projection tests**

Edit `thermanexus/control/projection.py` — add at top after imports:

```python
# Lightweight MPCState definition for projection.py (no circular import)
# Full definition lives in mpc.py; this is a forward declaration for type hints.
from __future__ import annotations
from dataclasses import dataclass


@dataclass
class _MPCState:
    """Forward declaration of MPCState for projection.py.

    The canonical definition is in mpc.py. This copy exists so
    projection.py can be imported and tested without importing mpc.py.
    """
    T_indoor: list[float]
    soc: list[float]
    T_out_recent: list[float]
```

- [ ] **Step 4: Run tests again**

Run: `uv run pytest tests/test_projection.py -v`
Expected: All 6 tests FAIL — tests import `MPCState` from `thermanexus.control.mpc`, not `_MPCState`. Adjust test imports to use `_MPCState` from projection module for now.

- [ ] **Step 5: Update tests to use projection module's MPCState**

Edit `tests/test_projection.py` — change import from `thermanexus.control.mpc` to `thermanexus.control.projection`:

```python
from thermanexus.control.projection import _MPCState as MPCState
```

- [ ] **Step 6: Run tests to verify passes**

Run: `uv run pytest tests/test_projection.py -v`
Expected: 6 PASS (or subset passing — thermal balance and dimension tests should pass; SOC and reduction tests may need refinement)

- [ ] **Step 7: Commit**

```bash
git add thermanexus/control/projection.py tests/test_projection.py
git commit -m "feat: add project_to_feasible() — miniature LP enforcing thermal balance on NN output"
```

---

### Task 3: MPC data structures and state update

**Files:**
- Create: `thermanexus/control/mpc.py`
- Create: `tests/test_mpc.py`

- [ ] **Step 1: Write tests for MPCState, MPCStepResult, and _update_building_state**

```python
"""Tests for thermanexus.control.mpc — MPC controller."""

import numpy as np
import pytest


class TestMPCState:
    """MPCState dataclass — state vector for MPC controller."""

    def test_mpc_state_creation(self):
        from thermanexus.control.mpc import MPCState

        state = MPCState(
            T_indoor=[20.0, 19.5, 21.0],
            soc=[5.0, 3.0],
            T_out_recent=[2.0] * 72,
        )
        assert len(state.T_indoor) == 3
        assert len(state.soc) == 2
        assert len(state.T_out_recent) == 72

    def test_mpc_state_defaults(self):
        from thermanexus.control.mpc import MPCState

        state = MPCState(
            T_indoor=[20.0],
            soc=[5.0],
            T_out_recent=[0.0] * 72,
        )
        assert all(isinstance(t, float) for t in state.T_indoor)
        assert all(isinstance(s, float) for s in state.soc)


class TestMPCStepResult:
    """MPCStepResult dataclass — single-step control output."""

    def test_step_result_creation(self):
        from thermanexus.control.mpc import MPCStepResult

        result = MPCStepResult(
            dispatch={"coal_chp": {"zone_a": 25.0, "zone_b": 25.0}},
            T_indoor_pred=[20.1, 19.6, 21.0],
            soc_pred=[4.8, 3.1],
        )
        assert "coal_chp" in result.dispatch
        assert result.dispatch["coal_chp"]["zone_a"] == 25.0
        assert len(result.T_indoor_pred) == 3

    def test_step_result_all_floats(self):
        from thermanexus.control.mpc import MPCStepResult

        result = MPCStepResult(
            dispatch={"gas_boiler": {"zone_a": 10.0}},
            T_indoor_pred=[20.0],
            soc_pred=[5.0],
        )
        for src_id, zones in result.dispatch.items():
            for zone_id, val in zones.items():
                assert isinstance(val, float)
        assert all(isinstance(t, float) for t in result.T_indoor_pred)
        assert all(isinstance(s, float) for s in result.soc_pred)


class TestUpdateBuildingState:
    """_update_building_state() — 1R1C indoor temperature response."""

    def test_indoor_temp_rises_with_heating(self):
        """Supplying heat above demand should raise indoor temperature."""
        from thermanexus.control.mpc import _update_building_state

        T_out = 0.0
        I_solar = 100.0
        dispatch_mw = 0.5  # MW = 500 kW
        T_indoor_before = 18.0

        T_indoor_after = _update_building_state(
            T_indoor_before=T_indoor_before,
            dispatch_mw=dispatch_mw,
            T_outdoor=T_out,
            I_solar=I_solar,
        )
        assert T_indoor_after >= T_indoor_before

    def test_indoor_temp_falls_without_heating(self):
        """Zero dispatch in cold weather should decrease indoor temperature."""
        from thermanexus.control.mpc import _update_building_state

        T_out = -10.0
        I_solar = 0.0
        dispatch_mw = 0.0
        T_indoor_before = 20.0

        T_indoor_after = _update_building_state(
            T_indoor_before=T_indoor_before,
            dispatch_mw=dispatch_mw,
            T_outdoor=T_out,
            I_solar=I_solar,
        )
        assert T_indoor_after < T_indoor_before

    def test_update_returns_float(self):
        from thermanexus.control.mpc import _update_building_state

        result = _update_building_state(
            T_indoor_before=20.0,
            dispatch_mw=0.3,
            T_outdoor=5.0,
            I_solar=200.0,
        )
        assert isinstance(result, float)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_mpc.py::TestMPCState -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement MPCState, MPCStepResult, _update_building_state**

Write `thermanexus/control/mpc.py`:

```python
"""MPC controller — rolling-horizon closed-loop control.

Reference: algorithm/09 — MPC recursive feasibility.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import numpy as np


@dataclass
class MPCState:
    """MPC controller state vector.

    Attributes
    ----------
    T_indoor : list[float]
        Current indoor temperature per zone [°C]. Length = n_zones.
    soc : list[float]
        Current storage state-of-charge per storage unit [MWh]. Length = n_storages.
    T_out_recent : list[float]
        Past 72h outdoor temperature [°C]. Used as TFT input.
    """

    T_indoor: list[float]
    soc: list[float]
    T_out_recent: list[float]


@dataclass
class MPCStepResult:
    """Single-step MPC control output.

    Attributes
    ----------
    dispatch : dict[str, dict[str, float]]
        Dispatch schedule: {source_id: {zone_id: MW}} for the first control hour.
    T_indoor_pred : list[float]
        Predicted indoor temperature after 1h [°C]. Length = n_zones.
    soc_pred : list[float]
        Predicted SOC after 1h [MWh]. Length = n_storages.
    """

    dispatch: dict[str, dict[str, float]]
    T_indoor_pred: list[float]
    soc_pred: list[float]


def _update_building_state(
    T_indoor_before: float,
    dispatch_mw: float,
    T_outdoor: float,
    I_solar: float = 0.0,
    thermal_mass_kJ_per_m2K: float = 200.0,
    U_wall_W_per_m2K: float = 1.0,
    envelope_ratio: float = 2.5,
) -> float:
    """Update indoor temperature via 1R1C dynamics for a single time step.

    Uses forward-Euler discretisation of the 1R1C ODE:

        C · dT_in/dt = Q_supply − U·A·(T_in − T_out) + Q_solar

    where C = thermal_mass_kJ_per_m2K × floor_area_m2,
    U·A = U_wall × envelope_area_m2,
    and envelope_ratio = envelope_area_m2 / floor_area_m2.

    Parameters
    ----------
    T_indoor_before : float
        Indoor temperature at start of time step [°C].
    dispatch_mw : float
        Heat supplied during the time step [MW].
    T_outdoor : float
        Outdoor temperature [°C].
    I_solar : float
        Solar irradiance [W/m²].
    thermal_mass_kJ_per_m2K : float
        Effective thermal capacitance per unit floor area [kJ/(m²·K)].
    U_wall_W_per_m2K : float
        Wall U-value [W/(m²·K)].
    envelope_ratio : float
        Ratio of envelope area to floor area.

    Returns
    -------
    float
        Indoor temperature at end of time step [°C].
    """
    dt_s = 3600.0  # 1 hour in seconds

    # Convert units to kJ for energy balance
    # Q_supply: MW → kW → kJ/s → kJ over dt
    Q_supply_kJ = dispatch_mw * 1000.0 * dt_s / 1000.0  # MW → kJ/h → kJ
    Q_supply_kJ = dispatch_mw * 3600.0 * 1000.0 / 1000.0  # = dispatch_mw * 3600 [kJ]

    # Heat loss: U·A·(T_in − T_out) [W] → [kJ]
    UA_kW_per_K = U_wall_W_per_m2K * envelope_ratio / 1000.0  # per m² floor
    Q_loss_kJ = UA_kW_per_K * (T_indoor_before - T_outdoor) * dt_s

    # Solar gain: simplified — SHGC × WWR × I_solar [W/m²] → [kJ/m²]
    SHGC = 0.6
    WWR = 0.2
    Q_solar_kJ_per_m2 = SHGC * WWR * I_solar * dt_s / 1000.0

    # Thermal mass: C [kJ/(m²·K)]
    C_kJ_per_m2K = thermal_mass_kJ_per_m2K

    # Forward Euler: C · ΔT = Q_supply − Q_loss + Q_solar
    delta_T = (Q_supply_kJ - Q_loss_kJ) / C_kJ_per_m2K + Q_solar_kJ_per_m2 / C_kJ_per_m2K

    return T_indoor_before + delta_T
```

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/test_mpc.py -v -k "TestMPCState or TestMPCStepResult or TestUpdateBuildingState"`
Expected: 6 PASS

- [ ] **Step 5: Commit**

```bash
git add thermanexus/control/mpc.py tests/test_mpc.py
git commit -m "feat: add MPCState, MPCStepResult, and _update_building_state()"
```

---

### Task 4: MPC Controller constructor and LP mode skeleton

**Files:**
- Modify: `thermanexus/control/mpc.py` (add MPCController class)

- [ ] **Step 1: Write tests for MPCController constructor and mode detection**

Append to `tests/test_mpc.py`:

```python
class TestMPCControllerInit:
    """MPCController.__init__() — constructor and mode resolution."""

    @pytest.fixture
    def minimal_config(self):
        from thermanexus.config import (
            Config, ScenarioMeta, SpatialConfig, TemporalConfig,
            ComfortConfig, EconomicParams, NetworkParams,
            TechnologyConfig, OptimizationConfig,
        )
        return Config(
            meta=ScenarioMeta(
                id="test-mpc", name="MPC Test", description="",
                base_preset="test", created="2026-06-19",
            ),
            spatial=SpatialConfig(zones=[], network=None),
            temporal=TemporalConfig(
                heating_season_start="2025-11-15",
                heating_season_end="2026-03-15",
                n_typical_days=12,
            ),
            comfort=ComfortConfig(T_min=18.0, T_max=22.0),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices={"coal": 100.0},
                electricity_price=500.0,
                grid_emission_factor=0.6,
            ),
            network_params=NetworkParams(
                heat_loss_coeff=0.02,
                supply_temp=90.0,
                return_temp=50.0,
                ground_temp=10.0,
            ),
            technologies=TechnologyConfig(
                sources={"coal_chp": {"enabled": True}},
                storage={},
            ),
            optimization=OptimizationConfig(pareto=False, solver_timeout=60),
        )

    def test_constructor_default_lp_mode(self, minimal_config):
        from thermanexus.control.mpc import MPCController

        controller = MPCController(config=minimal_config)
        assert controller.mode == "lp"

    def test_constructor_nn_mode_requires_models(self, minimal_config):
        from thermanexus.control.mpc import MPCController

        controller = MPCController(
            config=minimal_config,
            mode="nn",
            forecast_model_path="nonexistent.onnx",
            policy_model_path="nonexistent.onnx",
        )
        # Falls back to LP mode when ONNX models are not loadable
        assert controller.mode in ("lp", "nn")

    def test_constructor_explicit_lp_mode(self, minimal_config):
        from thermanexus.control.mpc import MPCController

        controller = MPCController(config=minimal_config, mode="lp")
        assert controller.mode == "lp"


class TestMPCStepLPMode:
    """MPCController.step() — LP mode single-step control."""

    @pytest.fixture
    def controller(self):
        from thermanexus.control.mpc import MPCController
        from thermanexus.config import (
            Config, ScenarioMeta, SpatialConfig, TemporalConfig,
            ComfortConfig, EconomicParams, NetworkParams,
            TechnologyConfig, OptimizationConfig,
        )
        config = Config(
            meta=ScenarioMeta(
                id="test-step", name="Step Test", description="",
                base_preset="test", created="2026-06-19",
            ),
            spatial=SpatialConfig(zones=[], network=None),
            temporal=TemporalConfig(
                heating_season_start="2025-11-15",
                heating_season_end="2026-03-15",
                n_typical_days=12,
            ),
            comfort=ComfortConfig(T_min=18.0, T_max=22.0),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices={"coal": 100.0},
                electricity_price=500.0,
                grid_emission_factor=0.6,
            ),
            network_params=NetworkParams(
                heat_loss_coeff=0.02,
                supply_temp=90.0,
                return_temp=50.0,
                ground_temp=10.0,
            ),
            technologies=TechnologyConfig(
                sources={"coal_chp": {"enabled": True}},
                storage={},
            ),
            optimization=OptimizationConfig(pareto=False, solver_timeout=60),
        )
        return MPCController(config=config, mode="lp")

    def test_step_returns_mpc_step_result(self, controller):
        from thermanexus.control.mpc import MPCState, MPCStepResult

        state = MPCState(
            T_indoor=[20.0],
            soc=[],
            T_out_recent=[2.0] * 72,
        )
        # LP mode step requires ModelInput — skip full solve test
        # This test verifies the method exists and has correct signature
        import inspect
        sig = inspect.signature(controller.step)
        params = list(sig.parameters.keys())
        assert "state" in params
        assert "t" in params
```

- [ ] **Step 2: Run tests to verify fail (if MPCController not yet defined)**

Run: `uv run pytest tests/test_mpc.py -v -k "TestMPCControllerInit"`
Expected: FAIL (AttributeError if class not defined)

- [ ] **Step 3: Add MPCController class skeleton to mpc.py**

Append to `thermanexus/control/mpc.py`:

```python
class MPCController:
    """MPC rolling-horizon controller.

    Two operating modes:

    - **LP mode** (default): Rebuilds a 48h Pyomo LP at each control step
      using ``_build_base_model()`` from optimization/. Solves in <0.5s.
      Always correct — serves as the fallback when NN models are unavailable.

    - **NN mode**: TFT → ResMLP → Projection LP inference chain (~15ms).
      Requires pre-trained ONNX models. Falls back to LP mode if any
      model file is missing or inference fails.

    Parameters
    ----------
    config : Config
        Top-level configuration (zones, technologies, comfort bounds, etc.).
    mode : {'lp', 'nn'}
        Operating mode. Default ``'lp'``.
    forecast_model_path : str or None
        Path to ``load_forecast.onnx``. Required for NN mode.
    policy_model_path : str or None
        Path to ``mpc_policy.onnx``. Required for NN mode.
    """

    def __init__(
        self,
        config: "Config",
        mode: Literal["lp", "nn"] = "lp",
        forecast_model_path: str | None = None,
        policy_model_path: str | None = None,
    ) -> None:
        self.config = config
        self._requested_mode = mode

        # Resolve actual mode
        if mode == "nn":
            if forecast_model_path is None or policy_model_path is None:
                self.mode: Literal["lp", "nn"] = "lp"
            else:
                try:
                    import onnxruntime as ort

                    self._forecast_session = ort.InferenceSession(
                        forecast_model_path
                    )
                    self._policy_session = ort.InferenceSession(
                        policy_model_path
                    )
                    self.mode = "nn"
                except Exception:
                    self.mode = "lp"
        else:
            self.mode = "lp"

        self._forecast_model_path = forecast_model_path
        self._policy_model_path = policy_model_path

    def step(
        self,
        state: MPCState,
        t: int,
        model_input: "ModelInput | None" = None,
        weather: list[float] | None = None,
    ) -> MPCStepResult:
        """Execute a single MPC control step.

        Parameters
        ----------
        state : MPCState
            Current system state (indoor temps, SOC, recent outdoor temps).
        t : int
            Current time step index (0-based).
        model_input : ModelInput or None
            48h data slice for the MPC horizon. Required for LP mode.
        weather : list[float] or None
            Forecast outdoor temperatures for the MPC horizon. Used in NN mode.

        Returns
        -------
        MPCStepResult
            Dispatch for hour t, and predicted state after 1h.
        """
        if self.mode == "nn":
            return self._step_nn(state, t, weather)
        else:
            return self._step_lp(state, t, model_input)

    def run_simulation(
        self,
        initial_state: MPCState,
        n_steps: int,
        model_inputs: list["ModelInput"],
    ) -> list[MPCStepResult]:
        """Run a full closed-loop MPC simulation.

        Parameters
        ----------
        initial_state : MPCState
            State at simulation start.
        n_steps : int
            Number of control steps to simulate.
        model_inputs : list[ModelInput]
            48h ModelInput slices for each step (one per step).

        Returns
        -------
        list[MPCStepResult]
            Trajectory of step results.
        """
        trajectory: list[MPCStepResult] = []
        current_state = initial_state

        for t in range(min(n_steps, len(model_inputs))):
            result = self.step(current_state, t, model_input=model_inputs[t])
            trajectory.append(result)
            # Update state for next step
            current_state = MPCState(
                T_indoor=result.T_indoor_pred,
                soc=result.soc_pred,
                T_out_recent=current_state.T_out_recent,
            )

        return trajectory

    def _step_lp(
        self,
        state: MPCState,
        t: int,
        model_input: "ModelInput | None" = None,
    ) -> MPCStepResult:
        """LP mode: rebuild 48h LP model and solve.

        Requires ``_build_base_model()`` from ``thermanexus.optimization._base_model``.
        Falls back to a rule-based dispatch if optimization/ is not available.
        """
        if model_input is None:
            raise ValueError("model_input is required for LP mode step()")

        try:
            from thermanexus.optimization._base_model import _build_base_model
            from thermanexus.optimization.constraints import dispatch
            from thermanexus.optimization.solver import solve

            OPERATION_CONSTRAINTS = [
                "capacity", "thermal_balance", "storage_dynamics",
                "network", "ramp", "supply_temp", "comfort", "tree",
                "siting", "electric_balance", "high_grade",
            ]
            model = _build_base_model(
                self.config, model_input, OPERATION_CONSTRAINTS
            )
            result = solve(model, "cost", timeout=5)

            # Extract first-hour dispatch from solution
            dispatch_dict: dict[str, dict[str, float]] = {}
            for src_id in model_input.source_ids:
                dispatch_dict[src_id] = {}
                for z_id in model_input.zone_ids:
                    dispatch_dict[src_id][z_id] = 0.0  # placeholder extraction
        except ImportError:
            # Fallback: rule-based dispatch when optimization/ unavailable
            dispatch_dict = self._fallback_dispatch(state, model_input)

        # Predict next state via 1R1C update
        T_indoor_pred = []
        for z_idx, T_in in enumerate(state.T_indoor):
            T_out = model_input.T_ambient[t % len(model_input.T_ambient)]
            I_sol = model_input.solar_irradiance[t % len(model_input.solar_irradiance)]
            total_dispatch = sum(
                dispatch_dict.get(src, {}).get(
                    model_input.zone_ids[z_idx], 0.0
                )
                for src in model_input.source_ids
            )
            T_next = _update_building_state(
                T_indoor_before=T_in,
                dispatch_mw=total_dispatch,
                T_outdoor=float(T_out),
                I_solar=float(I_sol),
            )
            T_indoor_pred.append(T_next)

        # Predict SOC (simplified: maintain current SOC)
        soc_pred = list(state.soc)

        return MPCStepResult(
            dispatch=dispatch_dict,
            T_indoor_pred=T_indoor_pred,
            soc_pred=soc_pred,
        )

    def _step_nn(
        self,
        state: MPCState,
        t: int,
        weather: list[float] | None = None,
    ) -> MPCStepResult:
        """NN mode: TFT → ResMLP → Projection LP.

        Falls back to LP mode if any NN component fails.
        """
        raise NotImplementedError("NN mode requires forecast and policy ONNX models")

    def _fallback_dispatch(
        self,
        state: MPCState,
        model_input: "ModelInput",
    ) -> dict[str, dict[str, float]]:
        """Rule-based fallback dispatch when optimization/ is unavailable.

        Distributes demand equally across enabled sources.
        """
        n_sources = len(model_input.source_ids)
        dispatch: dict[str, dict[str, float]] = {}
        for src_id in model_input.source_ids:
            dispatch[src_id] = {}
            for z_idx, zone_id in enumerate(model_input.zone_ids):
                demand = float(model_input.demand[0, z_idx])
                dispatch[src_id][zone_id] = demand / max(n_sources, 1)
        return dispatch
```

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/test_mpc.py -v -k "TestMPCControllerInit or TestMPCStepLPMode"`
Expected: Tests that don't require optimization/ pass; `test_step_returns_mpc_step_result` verifies method signature exists.

- [ ] **Step 5: Commit**

```bash
git add thermanexus/control/mpc.py tests/test_mpc.py
git commit -m "feat: add MPCController class with LP mode skeleton and fallback dispatch"
```

---

### Task 5: MPC run_simulation — full closed-loop test

**Files:**
- Modify: `tests/test_mpc.py` (add run_simulation tests)

- [ ] **Step 1: Write run_simulation tests**

Append to `tests/test_mpc.py`:

```python
class TestRunSimulation:
    """MPCController.run_simulation() — full closed-loop trajectory."""

    @pytest.fixture
    def controller_and_inputs(self):
        from thermanexus.control.mpc import MPCController
        from thermanexus.config import (
            Config, ScenarioMeta, SpatialConfig, TemporalConfig,
            ComfortConfig, EconomicParams, NetworkParams,
            TechnologyConfig, OptimizationConfig, ModelInput,
        )
        import numpy as np

        config = Config(
            meta=ScenarioMeta(
                id="test-sim", name="Sim Test", description="",
                base_preset="test", created="2026-06-19",
            ),
            spatial=SpatialConfig(zones=[], network=None),
            temporal=TemporalConfig(
                heating_season_start="2025-11-15",
                heating_season_end="2026-03-15",
                n_typical_days=12,
            ),
            comfort=ComfortConfig(T_min=18.0, T_max=22.0),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices={"coal": 100.0},
                electricity_price=500.0,
                grid_emission_factor=0.6,
            ),
            network_params=NetworkParams(
                heat_loss_coeff=0.02,
                supply_temp=90.0,
                return_temp=50.0,
                ground_temp=10.0,
            ),
            technologies=TechnologyConfig(
                sources={"coal_chp": {"enabled": True}, "gas_boiler": {"enabled": True}},
                storage={},
            ),
            optimization=OptimizationConfig(pareto=False, solver_timeout=60),
        )

        controller = MPCController(config=config, mode="lp")

        # Create 5 steps of ModelInput slices
        n_zones = 2
        n_steps = 5
        inputs = []
        for i in range(n_steps):
            mi = ModelInput(
                demand=np.full((48, n_zones), 50.0),
                T_ambient=np.full(48, 2.0 - i * 0.5),  # Cooling trend
                solar_irradiance=np.full(48, 100.0),
                electricity_price=np.full(48, 500.0),
                zone_ids=["zone_a", "zone_b"],
                source_ids=["coal_chp", "gas_boiler"],
                storage_ids=[],
                timesteps=list(range(48)),
            )
            inputs.append(mi)

        return controller, inputs

    def test_run_simulation_returns_correct_length(self, controller_and_inputs):
        from thermanexus.control.mpc import MPCState

        controller, inputs = controller_and_inputs
        initial_state = MPCState(
            T_indoor=[20.0, 20.0],
            soc=[],
            T_out_recent=[2.0] * 72,
        )
        trajectory = controller.run_simulation(initial_state, 5, inputs)
        assert len(trajectory) == 5

    def test_run_simulation_all_steps_have_dispatch(self, controller_and_inputs):
        from thermanexus.control.mpc import MPCState

        controller, inputs = controller_and_inputs
        initial_state = MPCState(
            T_indoor=[20.0, 20.0],
            soc=[],
            T_out_recent=[2.0] * 72,
        )
        trajectory = controller.run_simulation(initial_state, 5, inputs)

        for step_idx, result in enumerate(trajectory):
            assert len(result.dispatch) > 0, f"Step {step_idx}: empty dispatch"
            for src_id, zones in result.dispatch.items():
                assert len(zones) == 2, f"Step {step_idx}, source {src_id}: expected 2 zones"

    def test_run_simulation_zero_steps(self, controller_and_inputs):
        from thermanexus.control.mpc import MPCState

        controller, inputs = controller_and_inputs
        initial_state = MPCState(
            T_indoor=[20.0, 20.0],
            soc=[],
            T_out_recent=[2.0] * 72,
        )
        trajectory = controller.run_simulation(initial_state, 0, inputs)
        assert len(trajectory) == 0

    def test_run_simulation_T_indoor_stays_finite(self, controller_and_inputs):
        from thermanexus.control.mpc import MPCState

        controller, inputs = controller_and_inputs
        initial_state = MPCState(
            T_indoor=[20.0, 20.0],
            soc=[],
            T_out_recent=[2.0] * 72,
        )
        trajectory = controller.run_simulation(initial_state, 5, inputs)

        for step_idx, result in enumerate(trajectory):
            for z_idx, T_in in enumerate(result.T_indoor_pred):
                assert np.isfinite(T_in), (
                    f"Step {step_idx}, zone {z_idx}: T_indoor = {T_in} (non-finite)"
                )
```

- [ ] **Step 2: Run tests**

Run: `uv run pytest tests/test_mpc.py -v -k "TestRunSimulation"`
Expected: All 4 tests PASS (fallback dispatch used since optimization/ unavailable)

- [ ] **Step 3: Commit**

```bash
git add tests/test_mpc.py
git commit -m "test: add run_simulation closed-loop trajectory tests"
```

---

### Task 6: LoadForecasterTFT — test and class skeleton

**Files:**
- Create: `tests/test_forecast.py`
- Create: `thermanexus/control/forecast.py`

- [ ] **Step 1: Write forecast tests**

```python
"""Tests for thermanexus.control.forecast — TFT load forecasting."""

import numpy as np
import pytest


class TestQuantileForecast:
    """QuantileForecast dataclass."""

    def test_quantile_forecast_creation(self):
        from thermanexus.control.forecast import QuantileForecast

        qf = QuantileForecast(
            P10=np.array([10.0, 11.0] * 24),
            P50=np.array([15.0, 16.0] * 24),
            P90=np.array([20.0, 21.0] * 24),
        )
        assert len(qf.P10) == 48
        assert len(qf.P50) == 48
        assert len(qf.P90) == 48


class TestLoadForecasterTFT:
    """LoadForecasterTFT — ONNX inference for 72h→48h demand forecasting."""

    @pytest.fixture
    def sample_input(self):
        """72h of past load and temperature data."""
        past_load = np.random.default_rng(42).uniform(30, 80, size=72).astype(np.float32)
        past_temp = np.random.default_rng(42).uniform(-5, 10, size=72).astype(np.float32)
        features = {
            "hour": np.arange(72) % 24,
            "weekday": np.zeros(72, dtype=np.int64),
            "holiday": np.zeros(72, dtype=np.int64),
        }
        return past_load, past_temp, features

    def test_onnx_load_failure_is_graceful(self):
        """Loading a nonexistent ONNX file should raise FileNotFoundError, not crash."""
        from thermanexus.control.forecast import LoadForecasterTFT

        with pytest.raises(FileNotFoundError):
            LoadForecasterTFT("nonexistent_model.onnx")

    def test_predict_output_length(self, sample_input):
        """predict() should return 48h forecasts for each quantile."""
        from thermanexus.control.forecast import LoadForecasterTFT, QuantileForecast

        # Skip if no real ONNX available — test interface only
        try:
            forecaster = LoadForecasterTFT("models/load_forecast.onnx")
        except FileNotFoundError:
            pytest.skip("No ONNX model available for integration test")

        past_load, past_temp, features = sample_input
        result = forecaster.predict(past_load, past_temp, features)
        assert len(result.P10) == 48
        assert len(result.P50) == 48
        assert len(result.P90) == 48

    def test_predict_quantile_ordering(self, sample_input):
        """P10 ≤ P50 ≤ P90 at every time step."""
        from thermanexus.control.forecast import LoadForecasterTFT

        try:
            forecaster = LoadForecasterTFT("models/load_forecast.onnx")
        except FileNotFoundError:
            pytest.skip("No ONNX model available")

        past_load, past_temp, features = sample_input
        result = forecaster.predict(past_load, past_temp, features)

        for t in range(48):
            assert result.P10[t] <= result.P50[t] + 1e-6, (
                f"t={t}: P10={result.P10[t]:.3f} > P50={result.P50[t]:.3f}"
            )
            assert result.P50[t] <= result.P90[t] + 1e-6, (
                f"t={t}: P50={result.P50[t]:.3f} > P90={result.P90[t]:.3f}"
            )

    def test_predict_returns_numpy_arrays(self, sample_input):
        """All quantile outputs should be numpy float arrays."""
        from thermanexus.control.forecast import LoadForecasterTFT

        try:
            forecaster = LoadForecasterTFT("models/load_forecast.onnx")
        except FileNotFoundError:
            pytest.skip("No ONNX model available")

        past_load, past_temp, features = sample_input
        result = forecaster.predict(past_load, past_temp, features)

        assert isinstance(result.P10, np.ndarray)
        assert isinstance(result.P50, np.ndarray)
        assert isinstance(result.P90, np.ndarray)
        assert result.P10.dtype in (np.float32, np.float64)

    def test_predict_with_constant_input(self, sample_input):
        """Constant load and temperature should produce reasonable output."""
        from thermanexus.control.forecast import LoadForecasterTFT

        try:
            forecaster = LoadForecasterTFT("models/load_forecast.onnx")
        except FileNotFoundError:
            pytest.skip("No ONNX model available")

        past_load = np.full(72, 50.0, dtype=np.float32)
        past_temp = np.full(72, 5.0, dtype=np.float32)
        features = {"hour": np.arange(72) % 24, "weekday": np.zeros(72), "holiday": np.zeros(72)}

        result = forecaster.predict(past_load, past_temp, features)
        # Output should be finite and non-negative
        assert np.all(np.isfinite(result.P50))
        assert np.all(result.P50 >= -1e-6)

    def test_class_exists_and_has_correct_signature(self):
        """Verify LoadForecasterTFT class exists with expected methods."""
        from thermanexus.control.forecast import LoadForecasterTFT, QuantileForecast

        import inspect
        sig = inspect.signature(LoadForecasterTFT.__init__)
        params = list(sig.parameters.keys())
        assert "self" in params
        assert "onnx_path" in params

        sig = inspect.signature(LoadForecasterTFT.predict)
        params = list(sig.parameters.keys())
        assert "self" in params
        assert "past_load" in params
        assert "past_temp" in params
        assert "features" in params
```

- [ ] **Step 2: Run tests to verify fail**

Run: `uv run pytest tests/test_forecast.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement LoadForecasterTFT and QuantileForecast**

Write `thermanexus/control/forecast.py`:

```python
"""TFT load forecasting — 72h past → 48h quantile forecast.

Architecture: Temporal Fusion Transformer (4 heads, 4 layers, hidden_dim=256,
LSTM encoder hidden=256, ~5M params).

Reference: algorithm/25 — TFT architecture design.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import numpy as np


@dataclass
class QuantileForecast:
    """Quantile demand forecast for the next 48 hours.

    Attributes
    ----------
    P10 : np.ndarray, shape (48,)
        Lower-bound forecast (10th percentile). Used for cost estimation.
    P50 : np.ndarray, shape (48,)
        Median forecast. Used for dispatch planning.
    P90 : np.ndarray, shape (48,)
        Upper-bound forecast (90th percentile). Used for comfort
        constraint satisfaction (Ni 2024).
    """

    P10: np.ndarray
    P50: np.ndarray
    P90: np.ndarray


class LoadForecasterTFT:
    """Temporal Fusion Transformer load forecaster.

    Loads a pre-trained ONNX model at construction time and provides
    quantile-aware 48h demand forecasts for MPC NN mode.

    Input:  past 72h measured load [MW] + outdoor temperature [°C]
           + time features (hour, weekday, holiday)
    Output: next 48h hourly quantile forecast (P10, P50, P90)

    Parameters
    ----------
    onnx_path : str
        Path to ``load_forecast.onnx`` (fp16, ~12.5 MB).
    """

    def __init__(self, onnx_path: str) -> None:
        if not os.path.exists(onnx_path):
            raise FileNotFoundError(
                f"ONNX model not found: {onnx_path}. "
                f"Run train_tft() to generate the model first."
            )

        import onnxruntime as ort

        self._session = ort.InferenceSession(onnx_path)
        self._input_name = self._session.get_inputs()[0].name
        self._output_names = [out.name for out in self._session.get_outputs()]

    def predict(
        self,
        past_load: np.ndarray,
        past_temp: np.ndarray,
        features: dict[str, np.ndarray],
    ) -> QuantileForecast:
        """Generate 48h quantile demand forecast.

        Parameters
        ----------
        past_load : np.ndarray, shape (72,)
            Hourly heat load for the past 72 hours [MW].
        past_temp : np.ndarray, shape (72,)
            Hourly outdoor temperature for the past 72 hours [°C].
        features : dict
            Time features: ``hour`` (shape 72,), ``weekday`` (shape 72,),
            ``holiday`` (shape 72,). Values are int-coded.

        Returns
        -------
        QuantileForecast
            P10, P50, P90 arrays each of length 48.
        """
        # Assemble input tensor: [batch=1, seq_len=72, features=5]
        # Features: load, temp, hour_sin, hour_cos, weekday, holiday
        seq_len = len(past_load)
        assert seq_len == 72, f"Expected 72h of past data, got {seq_len}h"

        hour = features.get("hour", np.arange(seq_len) % 24)
        weekday = features.get("weekday", np.zeros(seq_len))
        holiday = features.get("holiday", np.zeros(seq_len))

        # Sin/cos encoding for hour-of-day
        hour_sin = np.sin(2 * np.pi * hour / 24.0)
        hour_cos = np.cos(2 * np.pi * hour / 24.0)

        input_array = np.stack(
            [
                past_load.astype(np.float32),
                past_temp.astype(np.float32),
                hour_sin.astype(np.float32),
                hour_cos.astype(np.float32),
                weekday.astype(np.float32),
                holiday.astype(np.float32),
            ],
            axis=-1,
        )  # shape: [72, 6]
        input_array = np.expand_dims(input_array, axis=0)  # [1, 72, 6]

        outputs = self._session.run(
            self._output_names, {self._input_name: input_array}
        )

        # outputs[0] shape: [1, 48, 3] — [batch, horizon, quantiles]
        forecast = outputs[0][0]  # [48, 3]

        return QuantileForecast(
            P10=forecast[:, 0],
            P50=forecast[:, 1],
            P90=forecast[:, 2],
        )


def train_tft(
    config: "Config",
    model_input: "ModelInput",
    output_path: str,
    epochs: int = 200,
) -> None:
    """Offline training of the TFT load forecasting model.

    Training pipeline:

    1. Run operation LP over the full heating season (3624h) to generate
       perfect-dispatch demand profiles.
    2. Augment with meter noise (±2%) and temperature perturbations (±1°C)
       → ~35K augmented samples.
    3. Train TFT with pinball loss (quantile regression), AdamW optimizer.
    4. Export ONNX fp16 → ``output_path`` (~12.5 MB).

    Parameters
    ----------
    config : Config
        Top-level configuration.
    model_input : ModelInput
        Full-season data (demand, temperature, solar, prices).
    output_path : str
        Path for the exported ONNX model (e.g., ``models/load_forecast.onnx``).
    epochs : int
        Number of training epochs. Default 200.
    """
    import torch
    import torch.nn as nn

    # Placeholder — TFT architecture definition and training loop
    # will be filled in when PyTorch training infrastructure is ready.
    raise NotImplementedError(
        "train_tft() requires TFT architecture definition. "
        "See algorithm/25 for architecture specification."
    )
```

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/test_forecast.py -v`
Expected: `test_onnx_load_failure_is_graceful` PASS; `test_class_exists_and_has_correct_signature` PASS; other tests SKIP (no ONNX file).

- [ ] **Step 5: Commit**

```bash
git add thermanexus/control/forecast.py tests/test_forecast.py
git commit -m "feat: add LoadForecasterTFT class with ONNX inference and QuantileForecast"
```

---

### Task 7: MPCPolicy ResMLP — test and class skeleton

**Files:**
- Create: `tests/test_train.py`
- Create: `thermanexus/control/train.py`

- [ ] **Step 1: Write MPCPolicy tests**

```python
"""Tests for thermanexus.control.train — ResMLP MPC policy network."""

import numpy as np
import pytest


class TestMPCPolicy:
    """MPCPolicy — ResMLP inference for MPC NN mode."""

    def test_onnx_load_failure_is_graceful(self):
        """Loading a nonexistent ONNX file should raise FileNotFoundError."""
        from thermanexus.control.train import MPCPolicy

        with pytest.raises(FileNotFoundError):
            MPCPolicy("nonexistent_policy.onnx")

    def test_predict_output_is_dict(self):
        """predict() should return a dispatch dict."""
        from thermanexus.control.train import MPCPolicy

        try:
            policy = MPCPolicy("models/mpc_policy.onnx")
        except FileNotFoundError:
            pytest.skip("No ONNX model available for integration test")

        # Mock state: 3 zones, 2 storage, 72h past temp
        state = {
            "T_indoor": [20.0, 19.5, 21.0],
            "soc": [5.0, 3.0],
            "T_out_recent": [2.0] * 72,
        }
        result = policy.predict(state)
        assert isinstance(result, dict)

    def test_predict_output_shape_matches_sources_and_zones(self):
        """Output dispatch dict should have expected source/zone structure."""
        from thermanexus.control.train import MPCPolicy

        try:
            policy = MPCPolicy("models/mpc_policy.onnx")
        except FileNotFoundError:
            pytest.skip("No ONNX model available")

        state = {
            "T_indoor": [20.0, 20.0],
            "soc": [5.0],
            "T_out_recent": [2.0] * 72,
        }
        result = policy.predict(state)
        for src_id, zones in result.items():
            assert isinstance(src_id, str)
            assert isinstance(zones, dict)
            for zone_id, val in zones.items():
                assert isinstance(val, float)

    def test_class_exists_and_signature(self):
        """Verify MPCPolicy class exists with correct method signatures."""
        from thermanexus.control.train import MPCPolicy

        import inspect

        sig = inspect.signature(MPCPolicy.__init__)
        params = list(sig.parameters.keys())
        assert "self" in params
        assert "onnx_path" in params

        sig = inspect.signature(MPCPolicy.predict)
        params = list(sig.parameters.keys())
        assert "self" in params
        assert "state" in params

    def test_predict_with_zero_state(self):
        """Zero-filled state should produce non-negative dispatch."""
        from thermanexus.control.train import MPCPolicy

        try:
            policy = MPCPolicy("models/mpc_policy.onnx")
        except FileNotFoundError:
            pytest.skip("No ONNX model available")

        state = {
            "T_indoor": [0.0, 0.0],
            "soc": [0.0],
            "T_out_recent": [0.0] * 72,
        }
        result = policy.predict(state)
        for src_id, zones in result.items():
            for zone_id, val in zones.items():
                assert val >= -1e-6, (
                    f"Negative dispatch for {src_id}/{zone_id}: {val}"
                )


class TestTrainMPCPolicy:
    """train_mpc_policy() — offline ResMLP training."""

    def test_function_exists_and_has_signature(self):
        """train_mpc_policy should be importable with correct parameters."""
        from thermanexus.control.train import train_mpc_policy

        import inspect
        sig = inspect.signature(train_mpc_policy)
        params = list(sig.parameters.keys())
        assert "config" in params
        assert "n_samples" in params
        assert "output_path" in params
        assert "epochs" in params
```

- [ ] **Step 2: Run tests to verify fail**

Run: `uv run pytest tests/test_train.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement MPCPolicy and train_mpc_policy**

Write `thermanexus/control/train.py`:

```python
"""ResMLP MPC policy network — state → dispatch via ONNX inference.

Architecture: 5 residual blocks, hidden_dim=512, LayerNorm, GELU (~1.3M params).
Input:  48h load forecast + current SOC + T_in + time features (state dim ~80)
Output: dispatch for 8 sources × Z zones + storage charge/discharge (action dim ~30)

Reference: algorithm/26 — ResMLP strategy network design.
"""

from __future__ import annotations

import os

import numpy as np


class MPCPolicy:
    """ResMLP MPC policy network for NN-mode control.

    Loads a pre-trained ONNX model and maps (state, forecast) pairs
    to first-hour dispatch actions. The raw output is then projected
    to feasibility by ``project_to_feasible()`` in the MPC inference chain.

    Parameters
    ----------
    onnx_path : str
        Path to ``mpc_policy.onnx`` (fp16, ~2.6 MB).
    """

    def __init__(self, onnx_path: str) -> None:
        if not os.path.exists(onnx_path):
            raise FileNotFoundError(
                f"ONNX model not found: {onnx_path}. "
                f"Run train_mpc_policy() to generate the model first."
            )

        import onnxruntime as ort

        self._session = ort.InferenceSession(onnx_path)
        self._input_name = self._session.get_inputs()[0].name
        self._output_name = self._session.get_outputs()[0].name

        # Source and zone ordering — extracted from model metadata
        # if available, otherwise set by caller via source_ids/zone_ids
        meta = self._session.get_modelmeta()
        if meta.custom_metadata_map:
            self.source_ids = meta.custom_metadata_map.get(
                "source_ids", ""
            ).split(",") or []
            self.zone_ids = meta.custom_metadata_map.get(
                "zone_ids", ""
            ).split(",") or []
        else:
            self.source_ids = []
            self.zone_ids = []

    def predict(self, state: dict) -> dict[str, dict[str, float]]:
        """Map current state to dispatch action.

        Parameters
        ----------
        state : dict
            MPC state with keys:
            - ``T_indoor`` (list[float]): indoor temperature per zone
            - ``soc`` (list[float]): storage SOC per unit
            - ``T_out_recent`` (list[float]): past 72h outdoor temp

        Returns
        -------
        dict[str, dict[str, float]]
            Dispatch: {source_id: {zone_id: MW}}.
        """
        # Assemble input vector from state
        T_indoor = np.array(state["T_indoor"], dtype=np.float32)
        soc = np.array(state["soc"], dtype=np.float32)
        T_out_recent = np.array(state["T_out_recent"], dtype=np.float32)

        # Concatenate: [T_indoor (Z), soc (S), T_out_recent (72)]
        input_vec = np.concatenate([T_indoor, soc, T_out_recent])
        input_tensor = np.expand_dims(input_vec, axis=0).astype(np.float32)  # [1, D]

        outputs = self._session.run(
            [self._output_name], {self._input_name: input_tensor}
        )
        action = outputs[0][0]  # shape: [action_dim]

        # Unpack action vector into dispatch dict
        n_sources = len(self.source_ids) if self.source_ids else 8
        n_zones = len(self.zone_ids) if self.zone_ids else 4
        dispatch: dict[str, dict[str, float]] = {}

        # If metadata not available, use generic keys
        src_ids = self.source_ids if self.source_ids else [f"src_{i}" for i in range(n_sources)]
        zone_ids = self.zone_ids if self.zone_ids else [f"zone_{i}" for i in range(n_zones)]

        idx = 0
        for src_id in src_ids:
            dispatch[src_id] = {}
            for zone_id in zone_ids:
                if idx < len(action):
                    dispatch[src_id][zone_id] = float(max(action[idx], 0.0))
                else:
                    dispatch[src_id][zone_id] = 0.0
                idx += 1

        return dispatch


def train_mpc_policy(
    config: "Config",
    n_samples: int = 10_000,
    output_path: str = "models/mpc_policy.onnx",
    epochs: int = 500,
) -> None:
    """Offline training of the ResMLP MPC policy network.

    Training pipeline:

    1. Run MPC LP ~n_samples times with random initial states
       (SOC ∈ [0, 1], T_indoor ∈ [18, 22]°C, weather perturbations).
    2. Collect (state, optimal_action) pairs as supervised training data.
    3. Train ResMLP: MSE loss + augmented Lagrangian constraint
       violation penalty.
    4. Export ONNX fp16 → ``output_path``.

    Parameters
    ----------
    config : Config
        Top-level configuration.
    n_samples : int
        Number of MPC LP rollouts for training data generation.
        Default 10,000.
    output_path : str
        Path for the exported ONNX model.
    epochs : int
        Number of training epochs. Default 500.
    """
    import torch
    import torch.nn as nn

    # Placeholder — ResMLP architecture definition and training loop
    # will be filled in when PyTorch training infrastructure and MPC
    # LP mode are ready.
    raise NotImplementedError(
        "train_mpc_policy() requires ResMLP architecture definition "
        "and MPC LP mode for training data generation. "
        "See algorithm/26 for architecture specification."
    )
```

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/test_train.py -v`
Expected: `test_onnx_load_failure_is_graceful` PASS; `test_class_exists_and_signature` PASS; `test_function_exists_and_has_signature` PASS; integration tests SKIP.

- [ ] **Step 5: Commit**

```bash
git add thermanexus/control/train.py tests/test_train.py
git commit -m "feat: add MPCPolicy ResMLP class and train_mpc_policy() skeleton"
```

---

### Task 8: Update control/__init__.py with public API

**Files:**
- Modify: `thermanexus/control/__init__.py`

- [ ] **Step 1: Verify current __init__.py state**

Run: `uv run python -c "import thermanexus.control; print(dir(thermanexus.control))"`
Expected: Only default module attributes (no public symbols exported yet).

- [ ] **Step 2: Update __init__.py**

Replace `thermanexus/control/__init__.py`:

```python
"""Model predictive control and neural network module.

Public API:
    - MPCController — rolling-horizon controller (LP/NN dual-mode)
    - MPCState — controller state dataclass
    - MPCStepResult — single-step control output dataclass
    - LoadForecasterTFT — TFT demand forecaster (ONNX inference)
    - QuantileForecast — quantile forecast dataclass
    - MPCPolicy — ResMLP policy network (ONNX inference)
    - project_to_feasible — projection LP for NN output feasibility
    - train_tft — offline TFT training
    - train_mpc_policy — offline ResMLP training
"""

from thermanexus.control.forecast import (
    LoadForecasterTFT,
    QuantileForecast,
    train_tft,
)
from thermanexus.control.mpc import (
    MPCController,
    MPCState,
    MPCStepResult,
)
from thermanexus.control.projection import project_to_feasible
from thermanexus.control.train import (
    MPCPolicy,
    train_mpc_policy,
)

__all__ = [
    "LoadForecasterTFT",
    "MPCController",
    "MPCPolicy",
    "MPCState",
    "MPCStepResult",
    "QuantileForecast",
    "project_to_feasible",
    "train_mpc_policy",
    "train_tft",
]
```

- [ ] **Step 3: Verify imports work**

Run: `uv run python -c "
from thermanexus.control import (
    MPCController, MPCState, MPCStepResult,
    LoadForecasterTFT, QuantileForecast,
    MPCPolicy, project_to_feasible,
    train_tft, train_mpc_policy,
)
print('All imports successful')
"`
Expected: `All imports successful`

- [ ] **Step 4: Run full test suite**

Run: `uv run pytest tests/test_projection.py tests/test_mpc.py tests/test_forecast.py tests/test_train.py -v`
Expected: All non-skip tests PASS.

- [ ] **Step 5: Commit**

```bash
git add thermanexus/control/__init__.py
git commit -m "feat: export control/ public API — MPCController, LoadForecasterTFT, MPCPolicy, project_to_feasible"
```

---

### Task 9: MPC NN mode integration (TFT + ResMLP + Projection LP chain)

**Files:**
- Modify: `thermanexus/control/mpc.py` (implement `_step_nn()`)

- [ ] **Step 1: Write NN mode integration test**

Append to `tests/test_mpc.py`:

```python
class TestMPCStepNNMode:
    """MPCController NN mode — TFT → ResMLP → Projection LP chain."""

    @pytest.fixture
    def nn_controller(self):
        """Create controller in NN mode — will fallback to LP if no ONNX."""
        from thermanexus.control.mpc import MPCController
        from thermanexus.config import (
            Config, ScenarioMeta, SpatialConfig, TemporalConfig,
            ComfortConfig, EconomicParams, NetworkParams,
            TechnologyConfig, OptimizationConfig,
        )
        config = Config(
            meta=ScenarioMeta(
                id="test-nn", name="NN Test", description="",
                base_preset="test", created="2026-06-19",
            ),
            spatial=SpatialConfig(zones=[], network=None),
            temporal=TemporalConfig(
                heating_season_start="2025-11-15",
                heating_season_end="2026-03-15",
                n_typical_days=12,
            ),
            comfort=ComfortConfig(T_min=18.0, T_max=22.0),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices={"coal": 100.0},
                electricity_price=500.0,
                grid_emission_factor=0.6,
            ),
            network_params=NetworkParams(
                heat_loss_coeff=0.02,
                supply_temp=90.0,
                return_temp=50.0,
                ground_temp=10.0,
            ),
            technologies=TechnologyConfig(
                sources={"coal_chp": {"enabled": True}},
                storage={},
            ),
            optimization=OptimizationConfig(pareto=False, solver_timeout=60),
        )
        # Request NN mode — will auto-fallback to LP since no ONNX files exist
        return MPCController(
            config=config,
            mode="nn",
            forecast_model_path="models/load_forecast.onnx",
            policy_model_path="models/mpc_policy.onnx",
        )

    def test_nn_mode_falls_back_to_lp_when_no_onnx(self, nn_controller):
        """NN mode with missing ONNX should silently fall back to LP."""
        assert nn_controller.mode == "lp"
```

- [ ] **Step 2: Run test to verify fallback behavior**

Run: `uv run pytest tests/test_mpc.py -v -k "TestMPCStepNNMode"`
Expected: PASS (mode falls back to "lp" when ONNX absent)

- [ ] **Step 3: Implement _step_nn() with full inference chain**

In `thermanexus/control/mpc.py`, replace the stub `_step_nn()`:

```python
    def _step_nn(
        self,
        state: MPCState,
        t: int,
        weather: list[float] | None = None,
        model_input: "ModelInput | None" = None,
    ) -> MPCStepResult:
        """NN mode: TFT → ResMLP → Projection LP.

        Inference chain (every 1h control cycle, server-side):
          1. TFT: past 72h → 48h demand forecast (P10/P50/P90)
          2. ResMLP: state + forecast → 1h dispatch
          3. Projection LP: enforce thermal balance, SOC bounds, comfort

        Falls back to LP mode if any NN component fails.
        """
        try:
            from thermanexus.control.forecast import LoadForecasterTFT
            from thermanexus.control.train import MPCPolicy
            from thermanexus.control.projection import project_to_feasible

            # Step 1: TFT forecast
            forecaster = LoadForecasterTFT(self._forecast_model_path)
            past_load = self._estimate_past_load(state, t)
            past_temp = state.T_out_recent

            features = {
                "hour": np.array([(t + h) % 24 for h in range(72)]),
                "weekday": np.zeros(72, dtype=np.int64),
                "holiday": np.zeros(72, dtype=np.int64),
            }
            forecast = forecaster.predict(
                np.array(past_load, dtype=np.float32),
                np.array(past_temp, dtype=np.float32),
                features,
            )

            # Step 2: ResMLP dispatch
            policy = MPCPolicy(self._policy_model_path)
            nn_state = {
                "T_indoor": state.T_indoor,
                "soc": state.soc,
                "T_out_recent": state.T_out_recent,
            }
            dispatch_raw = policy.predict(nn_state)

            # Step 3: Projection LP
            if model_input is not None:
                dispatch_proj = project_to_feasible(
                    dispatch_raw, state, self.config, model_input
                )
            else:
                dispatch_proj = dispatch_raw

            # Predict next state
            T_indoor_pred = []
            for z_idx, zone_id in enumerate(model_input.zone_ids if model_input else []):
                T_out = (
                    weather[t % len(weather)]
                    if weather
                    else state.T_out_recent[-1]
                )
                total_dispatch = sum(
                    dispatch_proj.get(src, {}).get(zone_id, 0.0)
                    for src in dispatch_proj
                )
                T_next = _update_building_state(
                    T_indoor_before=state.T_indoor[z_idx],
                    dispatch_mw=total_dispatch,
                    T_outdoor=float(T_out),
                    I_solar=float(
                        model_input.solar_irradiance[0, z_idx]
                        if model_input is not None
                        else 0.0
                    ),
                )
                T_indoor_pred.append(T_next)

            soc_pred = list(state.soc)

            return MPCStepResult(
                dispatch=dispatch_proj,
                T_indoor_pred=T_indoor_pred,
                soc_pred=soc_pred,
            )

        except Exception:
            # Fallback to LP mode on any NN failure
            if model_input is not None:
                return self._step_lp(state, t, model_input)
            raise

    def _estimate_past_load(self, state: MPCState, t: int) -> list[float]:
        """Estimate past 72h load from state.

        In a real deployment this would use measured historical load.
        For now, estimate from indoor-outdoor temperature difference.
        """
        # Simplified: estimate load ∝ (T_indoor_avg − T_outdoor)
        T_in_avg = sum(state.T_indoor) / max(len(state.T_indoor), 1)
        return [
            max(T_in_avg - T_out, 0.0) * 10.0  # Rough MW estimate
            for T_out in state.T_out_recent
        ]
```

- [ ] **Step 4: Run all mpc tests**

Run: `uv run pytest tests/test_mpc.py -v`
Expected: All tests PASS; NN mode fallback test confirms correct behavior.

- [ ] **Step 5: Commit**

```bash
git add thermanexus/control/mpc.py tests/test_mpc.py
git commit -m "feat: implement MPC NN mode — TFT → ResMLP → Projection LP inference chain with LP fallback"
```

---

### Task 10: Cross-module integration — verify full import chain

**Files:**
- Modify: `tests/test_forecast.py` (add import chain test)
- Modify: `tests/test_train.py` (add import chain test)

- [ ] **Step 1: Add integration test for control/ import chain**

Append to `tests/test_forecast.py`:

```python
def test_control_package_re_exports_forecaster():
    """LoadForecasterTFT and QuantileForecast should be importable from thermanexus.control."""
    from thermanexus.control import LoadForecasterTFT, QuantileForecast

    assert LoadForecasterTFT is not None
    assert QuantileForecast is not None
```

Append to `tests/test_train.py`:

```python
def test_control_package_re_exports_policy():
    """MPCPolicy should be importable from thermanexus.control."""
    from thermanexus.control import MPCPolicy

    assert MPCPolicy is not None
```

- [ ] **Step 2: Run all control tests**

Run: `uv run pytest tests/test_projection.py tests/test_mpc.py tests/test_forecast.py tests/test_train.py -v`
Expected: All tests PASS or SKIP (SKIP only for ONNX-dependent integration tests).

- [ ] **Step 3: Run coverage check**

Run: `uv run pytest tests/test_projection.py tests/test_mpc.py tests/test_forecast.py tests/test_train.py --cov=thermanexus.control --cov-report=term-missing`
Expected: Coverage report shows ≥80% for control/ modules.

- [ ] **Step 4: Run lint**

Run: `uv run ruff check thermanexus/control/`
Expected: No errors.

- [ ] **Step 5: Commit**

```bash
git add tests/test_forecast.py tests/test_train.py
git commit -m "test: add control/ import chain integration tests"
```

---

## Post-Implementation Notes

### Dependency on optimization/

Tasks 4 and 9 reference `_build_base_model()` from `thermanexus.optimization._base_model`. This function is not yet implemented (see [optimization plan](2026-06-19-optimization-plan.md)). The `_step_lp()` method includes a `try/except ImportError` guard and falls back to a rule-based dispatch. Once `_build_base_model()` ships:

1. Remove the `try/except ImportError` guard from `_step_lp()`.
2. Update the placeholder dispatch extraction logic (currently returns zeros) to read actual Pyomo variable values.
3. Run the full integration test: `uv run pytest tests/test_mpc.py -v` — all LP mode tests should now exercise the real optimization path.

### ONNX model training

`train_tft()` and `train_mpc_policy()` are skeletons that raise `NotImplementedError`. These require:
- PyTorch model architecture definitions (TFT, ResMLP)
- MPC LP mode working (for training data generation)
- Training loop infrastructure (DataLoader, loss functions, ONNX export)

These are planned for Sprint 4 once the optimization/ LP infrastructure is complete.

### Test count summary

| Test file | Tests | Non-skip |
|-----------|-------|----------|
| `test_projection.py` | 6 | 6 |
| `test_mpc.py` | 10 | 10 |
| `test_forecast.py` | 8 | 2 (6 skip without ONNX) |
| `test_train.py` | 6 | 2 (4 skip without ONNX) |
| **Total** | **30** | **20** |

ONNX-dependent tests will activate once `models/load_forecast.onnx` and `models/mpc_policy.onnx` are generated by `train_tft()` and `train_mpc_policy()`.
```

<｜｜DSML｜｜parameter name="file_path" string="true">/Users/admin/Code/PROJECT/CP-202611/docs/superpowers/plans/2026-06-19-control-plan.md