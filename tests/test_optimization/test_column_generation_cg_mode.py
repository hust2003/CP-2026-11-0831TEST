"""TDD: Column Generation (CG) mode integration — SOS2 pipe_cost skip + dual extraction.

Verifies that the three modules (solver.py, investment.py, constraints/_pipe_cost.py)
correctly detect and adapt to Column Generation mode:

1. ``_pipe_cost.add_pipe_cost_constraints`` — skip SOS2 registration when
   model has ``y_cg`` (CG convex coefficient variable present), EVEN WHEN
   the config would otherwise trigger full SOS2 construction.
2. ``investment.build_investment_model`` — exclude ``pipe_cost`` from the
   dispatched constraint list when config declares ``_mode="column_generation"``
   (verified via ``model._active_constraints``).
3. ``solver.solve`` — dual extraction works on CG models whose balance
   constraint is named ``cg_balance``; and ``_has_pipe_cost_sos2`` returns
   False for CG models (so the SLP path is not accidentally entered).

Backward compatibility: non-CG models (the existing SOS2 path) must be
completely unchanged.

References
----------
algorithm/12 — hypergraph 3-layer decomposition.
Column Generation eliminates binary variables from SOS2 pipe sizing.
"""

from __future__ import annotations

import types

import numpy as np
import pyomo.environ as pyo

from contracts import ModelInput

# ---------------------------------------------------------------------------
# Helpers — minimal fixtures
# ---------------------------------------------------------------------------

def _make_model_input(n_zones: int = 2, n_sources: int = 2) -> ModelInput:
    """Build a minimal ModelInput for CG tests."""
    zone_ids = [f"zone_{z}" for z in range(n_zones)]
    source_ids = [f"src_{i}" for i in range(n_sources)]
    timesteps = list(range(24))
    demand = np.ones((24, n_zones)) * 10.0
    return ModelInput(
        demand=demand,
        T_ambient=np.ones(24) * 5.0,
        solar_irradiance=np.zeros(24),
        electricity_price=np.ones(24) * 650.0,
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=[],
        timesteps=timesteps,
        peak_demand_mw=np.array([10.0] * n_zones),
    )


class _DummyPipeDef:
    """Minimal PipeDef stand-in matching contracts.PipeDef fields."""

    def __init__(self, from_z="z1", to_z="z2", length_m=1000.0,
                 diameter_mm=500.0, is_existing=False):
        self.from_zone = from_z
        self.to_zone = to_z
        self.length_m = length_m
        self.diameter_mm = diameter_mm
        self.is_existing = is_existing


def _make_valid_config() -> types.SimpleNamespace:
    """Config that would trigger full SOS2 pipe_cost registration.

    Has valid economic + network params + ΔT > 0 + pump_eta > 0, so
    ``_params_from_config`` returns a ``PipeCostTableParams`` (not None).
    """
    return types.SimpleNamespace(
        _mode="",
        spatial=types.SimpleNamespace(
            network=types.SimpleNamespace(
                pump_efficiency=0.72,
                pipe_lifetime_years=30,
                pipe_pump_equivalent_hours=3504.0,
            ),
            zones=[],
        ),
        network_params=types.SimpleNamespace(
            supply_temp_C=110.0,
            return_temp_C=50.0,
        ),
        economic=types.SimpleNamespace(
            discount_rate=0.05,
            electricity_price_CNY_per_MWh=650.0,
        ),
    )


def _make_valid_config_cg() -> types.SimpleNamespace:
    """Same as _make_valid_config but with CG mode flag set."""
    cfg = _make_valid_config()
    cfg._mode = "column_generation"
    return cfg


# ---------------------------------------------------------------------------
# Test 1: _pipe_cost.add_pipe_cost_constraints — CG guard
# ---------------------------------------------------------------------------

class TestPipeCostSkipsInCGMode:
    """_pipe_cost.add_pipe_cost_constraints skips SOS2 when model.y_cg present.

    The config is VALID (would trigger SOS2 in non-CG mode).  The ONLY
    thing that should prevent SOS2 registration is the presence of y_cg.
    """

    def _build_model_with_new_pipe(self, with_y_cg: bool):
        """Build a minimal investment-style model with one NEW pipe."""
        m = pyo.ConcreteModel("cg_pipe_cost_test")
        m.T = pyo.Set(initialize=[0, 1])
        m.Z = pyo.Set(initialize=["z1", "z2"])
        m.I = pyo.Set(initialize=["gas_boiler"])
        m.P = pyo.Set(initialize=[0])
        m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
        m._pipe_defs = [_DummyPipeDef(is_existing=False)]  # NEW pipe
        m.q_plus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
        m.q_minus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
        m.w_p = pyo.Var(m.P, domain=pyo.NonNegativeReals)
        if with_y_cg:
            m.y_cg = pyo.Var([0], domain=pyo.NonNegativeReals,
                             bounds=(0.0, 1.0))
        return m

    def test_cg_mode_skips_sos2_registration(self):
        """When model has y_cg variable AND config is valid, pipe_cost
        factory must be a no-op (no SOS2 components registered)."""
        from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

        m = self._build_model_with_new_pipe(with_y_cg=True)
        cfg = _make_valid_config()

        CONSTRAINT_REGISTRY["pipe_cost"](m, cfg, None)

        # CG mode: NO SOS2 components should be registered
        assert not hasattr(m, "_pipe_sos2_capex"), (
            "CG mode: pipe_cost must skip SOS2 capex variable registration"
        )
        assert not hasattr(m, "_pipe_sos2_pump"), (
            "CG mode: pipe_cost must skip SOS2 pump variable registration"
        )
        assert not any(
            hasattr(m, f"_pipe_sos2_segment_{p}") for p in m.P
        ), "CG mode: pipe_cost must skip SOS2 segment binaries"

    def test_non_cg_mode_registers_sos2(self):
        """Backward compat: without y_cg (config valid), SOS2 IS registered."""
        from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

        m = self._build_model_with_new_pipe(with_y_cg=False)
        cfg = _make_valid_config()

        CONSTRAINT_REGISTRY["pipe_cost"](m, cfg, None)

        # Non-CG mode: SOS2 components MUST be registered
        assert hasattr(m, "_pipe_sos2_capex"), (
            "Non-CG mode: pipe_cost must register SOS2 capex variable"
        )
        assert hasattr(m, "_pipe_sos2_pump"), (
            "Non-CG mode: pipe_cost must register SOS2 pump variable"
        )
        # The new pipe (p=0) must have segment binaries
        assert hasattr(m, "_pipe_sos2_segment_0"), (
            "Non-CG mode: pipe_cost must register SOS2 segment binaries"
        )


# ---------------------------------------------------------------------------
# Test 2: solver.solve — dual extraction on CG model
# ---------------------------------------------------------------------------

class TestSolverDualsOnCGModel:
    """solver.solve extracts duals correctly on a CG-style model with
    cg_balance constraint (not thermal_balance)."""

    def test_dual_extraction_handles_cg_balance_constraint(self):
        """solve() must extract duals from cg_balance[t,z] constraints
        and expose them in SolveResult.dual_values."""
        from thermanexus.optimization.solver import solve

        m = pyo.ConcreteModel("cg_dual_test")
        m.T = pyo.Set(initialize=[0, 1])
        m.Z = pyo.Set(initialize=["z1"])
        m.I = pyo.Set(initialize=["src"])
        m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
        m.demand = pyo.Param(m.T, m.Z,
                             initialize={(0, "z1"): 5.0, (1, "z1"): 8.0})

        # CG-style balance constraint (different name from thermal_balance)
        def _cg_balance_rule(mod, t, z):
            return sum(mod.x_out[t, i, z] for i in mod.I) >= mod.demand[t, z]

        m.cg_balance = pyo.Constraint(m.T, m.Z, rule=_cg_balance_rule)

        # CG variable y_cg
        m.y_cg = pyo.Var([0], domain=pyo.NonNegativeReals, bounds=(0.0, 1.0))

        m.objective = pyo.Objective(
            expr=sum(m.x_out[t, i, z] for t in m.T for i in m.I for z in m.Z),
            sense=pyo.minimize,
        )

        result = solve(m, objective="cost", solver_timeout_s=10,
                       _skip_objective=True)

        assert result.status == "optimal", f"CG model solve failed: {result.status}"
        assert result.dual_values is not None, "dual_values should not be None"
        # The cg_balance constraint must appear in duals
        cg_dual_keys = [k for k in result.dual_values
                        if k.startswith("cg_balance[")]
        assert len(cg_dual_keys) > 0, (
            f"cg_balance duals missing from dual_values: "
            f"got keys {list(result.dual_values.keys())[:10]}"
        )

    def test_has_pipe_cost_sos2_false_for_cg_model(self):
        """_has_pipe_cost_sos2 must return False for a CG model so the
        solver takes the normal LP path (not the SLP fixed-point path)."""
        from thermanexus.optimization.solver import _has_pipe_cost_sos2

        m = pyo.ConcreteModel("cg_sos2_check")
        m.T = pyo.Set(initialize=[0])
        m.Z = pyo.Set(initialize=["z1"])
        m.I = pyo.Set(initialize=["src"])
        m.P = pyo.Set(initialize=[0, 1])
        m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
        m.y_cg = pyo.Var([0], domain=pyo.NonNegativeReals)

        # CG model has NO _pipe_sos2_segment_{p} components
        assert _has_pipe_cost_sos2(m) is False, (
            "_has_pipe_cost_sos2 must be False for CG models"
        )


# ---------------------------------------------------------------------------
# Test 3: investment.build_investment_model — CG mode detection
# ---------------------------------------------------------------------------

class TestInvestmentCGModeDetection:
    """investment.build_investment_model skips pipe_cost in CG mode."""

    def test_cg_mode_excludes_pipe_cost_from_active_constraints(self):
        """When config._mode == 'column_generation', build_investment_model
        must NOT include 'pipe_cost' in model._active_constraints."""
        from tests.test_investment import DummyConfig
        from thermanexus.optimization.investment import build_investment_model

        zone_ids = ["z1", "z2"]
        source_ids = ["gas_boiler"]
        storage_ids = []

        cfg = DummyConfig(zone_ids, source_ids, storage_ids)
        cfg._mode = "column_generation"

        mi = _make_model_input(n_zones=2, n_sources=1)
        model = build_investment_model(cfg, mi)

        # CG mode: pipe_cost must NOT be in active constraints
        active = getattr(model, "_active_constraints", set())
        assert "pipe_cost" not in active, (
            f"CG mode: pipe_cost must be excluded from _active_constraints, "
            f"got {active}"
        )
        # Investment variables must still be present
        assert hasattr(model, "x_new"), (
            "x_new must exist in CG-mode investment model"
        )

    def test_non_cg_mode_includes_pipe_cost(self):
        """Backward compat: default config (no _mode) keeps pipe_cost active."""
        from tests.test_investment import DummyConfig
        from thermanexus.optimization.investment import build_investment_model

        zone_ids = ["z1", "z2"]
        source_ids = ["gas_boiler"]
        storage_ids = []

        cfg = DummyConfig(zone_ids, source_ids, storage_ids)
        # No _mode attribute → non-CG behaviour

        mi = _make_model_input(n_zones=2, n_sources=1)
        model = build_investment_model(cfg, mi)

        # Non-CG mode: pipe_cost SHOULD be in active constraints
        active = getattr(model, "_active_constraints", set())
        assert "pipe_cost" in active, (
            f"Non-CG mode: pipe_cost must be in _active_constraints, "
            f"got {active}"
        )


# ---------------------------------------------------------------------------
# Test 4: CG mode detection helper semantics
# ---------------------------------------------------------------------------

class TestCGModeDetectionHelper:
    """Verify the CG mode detection idiom works for both signals."""

    def test_detect_cg_via_model_attribute(self):
        """hasattr(model, 'y_cg') detects CG mode."""
        m = pyo.ConcreteModel()
        assert not hasattr(m, "y_cg")
        m.y_cg = pyo.Var([0], domain=pyo.NonNegativeReals)
        assert hasattr(m, "y_cg")

    def test_detect_cg_via_config_flag(self):
        """config._mode contains 'column_generation' detects CG mode."""
        cfg = _make_valid_config()
        assert "column_generation" not in getattr(cfg, "_mode", "")
        cfg_cg = _make_valid_config_cg()
        assert "column_generation" in cfg_cg._mode


# ---------------------------------------------------------------------------
# Run: python3 -m pytest tests/test_optimization/test_column_generation_cg_mode.py -q --no-cov
# ---------------------------------------------------------------------------
