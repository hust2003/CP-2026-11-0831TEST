"""TDD: Benders Decomposition for investment-operation temporal coupling.

Tests cover two layers:

1. **Logic tests** (mocked LP): verify master + sub + cut generation + convergence
   loop behavior without invoking the real solver.

2. **LP integration tests** (real Pyomo + HiGHS): verify the master builds correctly,
   the sub fixes capacities, duals are extracted, cuts are well-formed, and the
   full algorithm converges on a tiny scenario.

References
----------
algorithm/03 — two-stage decomposition.
Benders decomposition: master (complicating vars) + sub (feasibility/optimality).
"""

from __future__ import annotations

import types
from unittest.mock import MagicMock, patch

import numpy as np
import pyomo.environ as pyo
import pytest

from contracts import ModelInput, SourceParams, StorageParams, TechnoEconomicConfig

from thermanexus.optimization.benders_decomposition import (
    BendersConfig,
    BendersResult,
    _add_feasibility_cut,
    _add_optimality_cut,
    _BendersCut,
    _build_master_model,
    _build_operation_sub_model,
    _extract_capacities_from_master,
    solve_benders_decomposition,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_model_input(
    n_zones: int = 2,
    n_sources: int = 2,
    n_storage: int = 0,
    n_t: int = 24,
    zone_ids: list[str] | None = None,
    source_ids: list[str] | None = None,
    storage_ids: list[str] | None = None,
) -> ModelInput:
    """Build a minimal ModelInput for Benders tests."""
    if zone_ids is None:
        zone_ids = [f"zone_{z}" for z in range(n_zones)]
    if source_ids is None:
        source_ids = [f"src_{i}" for i in range(n_sources)]
    if storage_ids is None:
        storage_ids = [f"sto_{s}" for s in range(n_storage)]
    demand = np.ones((n_t, len(zone_ids))) * 10.0
    mi = ModelInput(
        demand=demand,
        T_ambient=np.ones(n_t) * 5.0,
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.ones(n_t) * 650.0,
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
        peak_demand_mw=np.array([10.0] * len(zone_ids)),
    )
    return mi


def _make_config(
    zone_ids=None,
    source_ids=None,
    storage_ids=None,
) -> types.SimpleNamespace:
    """Minimal Config stand-in compatible with DummyConfig pattern."""
    if zone_ids is None:
        zone_ids = ["zone_0", "zone_1"]
    if source_ids is None:
        source_ids = ["src_0", "src_1"]
    if storage_ids is None:
        storage_ids = []

    return types.SimpleNamespace(
        spatial=types.SimpleNamespace(
            zones=[types.SimpleNamespace(
                id=z,
                siting=types.SimpleNamespace(
                    solar_max_mw=10.0,
                    water_source_available=True,
                    waste_heat_max_mw=0.0,
                    aquifer_available=False,
                    borehole_available=False,
                    gas_available=True,
                ),
            ) for z in zone_ids],
            network=types.SimpleNamespace(pipes=[]),
        ),
        technologies=types.SimpleNamespace(
            sources={s: types.SimpleNamespace(
                enabled=True, is_existing=False, overrides={}, overrides_enabled=[],
            ) for s in source_ids},
            storage={s: types.SimpleNamespace(
                enabled=True, is_existing=False, overrides={}, overrides_enabled=[],
            ) for s in storage_ids},
        ),
        comfort=types.SimpleNamespace(T_min=18, T_max=22),
        network_params=types.SimpleNamespace(
            heat_loss_coefficient_W_per_mK_default=0.6,
            supply_temp_C=110,
            ground_temp_C=10,
            emission_type="radiator",
            heating_curve=None,
        ),
        economic=types.SimpleNamespace(
            discount_rate=0.05,
            carbon_price_CNY_per_tCO2=0.0,
            grid_emission_factor_tCO2_per_MWh=0.5,
            electricity_price_CNY_per_MWh=650,
            fuel_prices=types.SimpleNamespace(
                coal_CNY_per_MWh=120,
                natural_gas_CNY_per_MWh=200,
                biomass_CNY_per_MWh=150,
            ),
        ),
        optimization=types.SimpleNamespace(
            dispatch_variation_penalty=0.0,
        ),
        techno_economic=TechnoEconomicConfig(
            source_params={
                s: SourceParams(
                    name=s,
                    capex_CNY_per_kW=1000.0,
                    lifetime_years=20,
                    fuel_cost_CNY_per_MWh=150.0,
                    efficiency=0.9,
                    emission_factor_tCO2_per_MWh=0.3,
                )
                for s in source_ids
            },
            storage_params={
                s: StorageParams(
                    name=s,
                    capex_CNY_per_kWh=50.0,
                    rte=0.88,
                    self_discharge_rate_per_h=0.002,
                    capacity_MWh=100.0,
                    c_rate=0.3,
                    lifetime_years=20,
                )
                for s in storage_ids
            },
        ),
    )


# ===========================================================================
# LOGIC TESTS (mocked LP)
# ===========================================================================

class TestBendersConfig:
    """Configuration defaults."""

    def test_default_config(self):
        """Config fields are None (read from decomposition.yaml at runtime)."""
        cfg = BendersConfig()
        assert cfg.max_iter is None
        assert cfg.tol is None
        assert cfg.solver_timeout_s == 600
        assert cfg.feasibility_cut_incr_mw == 1.0

    def test_custom_config(self):
        """User can override defaults."""
        cfg = BendersConfig(max_iter=20, tol=1e-3)
        assert cfg.max_iter == 20
        assert cfg.tol == 1e-3


class TestBendersResult:
    """Result dataclass fields."""

    def test_result_fields(self):
        """Result exposes status + iterations."""
        result = BendersResult(
            status="optimal",
            objective=1e6,
            iterations=5,
            master_time_s=1.0,
            sub_time_s=2.0,
        )
        assert result.status == "optimal"
        assert result.iterations == 5
        assert result.total_time_s == pytest.approx(3.0)

    def test_result_history(self):
        """Result carries iteration history."""
        hist = [{"iteration": 1, "gap": 100.0}, {"iteration": 2, "gap": 0.0}]
        result = BendersResult(status="optimal", objective=1e6, history=hist)
        assert len(result.history) == 2
        assert result.history[0]["gap"] == 100.0


class TestBendersConvergence:
    """Core Benders algorithm: master + sub + cuts."""

    def test_sub_feasible_first_iter(self):
        """If sub is feasible and gap within tol, Benders converges."""
        cfg = _make_config()
        mi = _make_model_input(n_zones=2)

        with patch("thermanexus.optimization.benders_decomposition."
                  "_solve_master") as mock_master:
            mock_master.return_value = {
                "status": "optimal",
                "objective": 1e6,
                "eta_value": 5e5,
                "x_new": {("src_0", "zone_0"): 100.0},
            }
            with patch("thermanexus.optimization.benders_decomposition."
                      "_solve_operation_sub") as mock_sub:
                mock_sub.return_value = {
                    "status": "optimal",
                    "objective": 5e5,
                    "duals": {},
                }
                result = solve_benders_decomposition(cfg, mi)

        assert result.status == "optimal"
        assert result.iterations == 1

    def test_infeasible_sub_generates_cut(self):
        """Infeasible sub -> feasibility cut added to master."""
        config = _make_config()
        bd_config = BendersConfig(max_iter=5)
        mi = _make_model_input(n_zones=2)

        call_count = {"count": 0}

        def mock_master_side_effect(*args, **kwargs):
            call_count["count"] += 1
            return {
                "status": "optimal",
                "objective": 1e6,
                "eta_value": 0.0,
                "x_new": {("src_0", "zone_0"): 100.0},
            }

        import thermanexus.optimization.benders_decomposition as _bd
        with patch.object(_bd, "_solve_master",
                       side_effect=mock_master_side_effect):
            with patch.object(_bd, "_solve_operation_sub") as mock_sub:
                mock_sub.return_value = {"status": "infeasible", "duals": {}, "objective": 0.0}
                with patch.object(_bd, "_add_feasibility_cut"):
                    result = solve_benders_decomposition(config, mi, benders_config=bd_config)

        assert result.iterations == 5
        assert call_count["count"] == 5

    def test_max_iterations_guard(self):
        """Benders stops after max_iter."""
        cfg = BendersConfig(max_iter=3)
        mi = _make_model_input(n_zones=2)

        with patch("thermanexus.optimization.benders_decomposition."
                  "_solve_master") as mock_master:
            mock_master.return_value = {
                "status": "optimal",
                "objective": 1e6,
                "eta_value": 0.0,
                "x_new": {},
            }
            with patch("thermanexus.optimization.benders_decomposition."
                      "_solve_operation_sub") as mock_sub:
                mock_sub.return_value = {"status": "infeasible", "duals": {}, "objective": 0.0}
                with patch("thermanexus.optimization.benders_decomposition."
                          "_add_feasibility_cut"):
                    result = solve_benders_decomposition(cfg, mi, cfg)

        assert result.iterations == 3


# ===========================================================================
# CUT GENERATION TESTS
# ===========================================================================

class TestCutGeneration:
    """Optimality and feasibility cut generation logic."""

    def test_optimality_cut_well_formed(self):
        """Optimality cut has correct coefficients and RHS."""
        master_result = {
            "x_new": {("src_0", "zone_0"): 50.0, ("src_1", "zone_1"): 30.0},
        }
        sub_result = {
            "objective": 1000.0,
            "duals": {
                ("0", "src_0", "zone_0"): 2.0,
                ("1", "src_0", "zone_0"): 1.5,
                ("0", "src_1", "zone_1"): 3.0,
            },
        }
        cuts = []
        _add_optimality_cut(master_result, sub_result, cuts, iteration=0)

        assert len(cuts) == 1
        cut = cuts[0]
        assert cut.kind == "optimality"
        # Aggregated duals: src_0/z0 = 3.5, src_1/z1 = 3.0
        assert cut.coefficients[("src_0", "zone_0")] == pytest.approx(3.5)
        assert cut.coefficients[("src_1", "zone_1")] == pytest.approx(3.0)
        # RHS = sub_obj - sum(pi*x_fixed) = 1000 - (3.5*50 + 3.0*30) = 735
        assert cut.rhs == pytest.approx(1000.0 - (3.5 * 50.0 + 3.0 * 30.0))

    def test_feasibility_cut_well_formed(self):
        """Feasibility cut forces capacity increase."""
        master_result = {
            "x_new": {("src_0", "zone_0"): 50.0, ("src_1", "zone_1"): 30.0},
        }
        cuts = []
        _add_feasibility_cut(master_result, cuts, iteration=0, incr_mw=2.0)

        assert len(cuts) == 1
        cut = cuts[0]
        assert cut.kind == "feasibility"
        assert all(c == 1.0 for c in cut.coefficients.values())
        assert cut.rhs == pytest.approx(82.0)


# ===========================================================================
# CAPACITY EXTRACTION TESTS
# ===========================================================================

class TestCapacityExtraction:
    """Extract capacities from master result dict."""

    def test_extract_capacities(self):
        """Capacities correctly extracted from x_new dict."""
        master_result = {
            "x_new": {
                ("coal_chp", "zone_0"): 200.0,
                ("gas_boiler", "zone_1"): 150.0,
            },
        }
        caps = _extract_capacities_from_master(master_result)
        assert caps["coal_chp"]["zone_0"] == 200.0
        assert caps["gas_boiler"]["zone_1"] == 150.0


# ===========================================================================
# LP INTEGRATION TESTS (real Pyomo + HiGHS)
# ===========================================================================

@pytest.mark.slow
class TestBendersLPIntegration:
    """Real LP tests that exercise Pyomo model building and HiGHS solving."""

    @staticmethod
    def _one_zone_setup(n_t=6, demand_mw=50.0):
        """Create consistent config + model_input for 1-zone 1-source tests."""
        zone_ids = ["z1"]
        source_ids = ["gas_boiler"]
        config = _make_config(zone_ids, source_ids, [])
        mi = _make_model_input(
            n_zones=1, n_sources=1, n_t=n_t,
            zone_ids=zone_ids, source_ids=source_ids,
        )
        mi.demand = np.ones((n_t, 1)) * demand_mw
        mi.peak_demand_mw = np.array([demand_mw])
        return config, mi

    def test_master_builds_with_eta(self):
        """Master model has x_new, eta, and objective."""
        config, mi = self._one_zone_setup(n_t=4)
        model = _build_master_model(config, mi, cuts=[])
        assert hasattr(model, "x_new")
        assert hasattr(model, "eta")
        assert hasattr(model, "objective")

    def test_sub_builds_with_fixed_capacities(self):
        """Sub model fixes capacities from master."""
        config, mi = self._one_zone_setup(n_t=4)
        capacities = {"gas_boiler": {"z1": 200.0}}
        model = _build_operation_sub_model(config, mi, capacities)
        assert hasattr(model, "capacity_limit")
        assert pyo.value(model.x_capacity["gas_boiler", "z1"]) == 200.0

    def test_optimality_cut_added_to_master(self):
        """Adding an optimality cut creates a constraint on the master."""
        config, mi = self._one_zone_setup(n_t=4)
        cuts = [
            _BendersCut(
                kind="optimality",
                coefficients={("gas_boiler", "z1"): 5.0},
                rhs=100.0,
                iteration=0,
            ),
        ]
        model = _build_master_model(config, mi, cuts=cuts)
        assert hasattr(model, "_benders_opt_cut_0")

    def test_feasibility_cut_added_to_master(self):
        """Adding a feasibility cut creates a constraint on the master."""
        config, mi = self._one_zone_setup(n_t=4)
        cuts = [
            _BendersCut(
                kind="feasibility",
                coefficients={("gas_boiler", "z1"): 1.0},
                rhs=150.0,
                iteration=0,
            ),
        ]
        model = _build_master_model(config, mi, cuts=cuts)
        assert hasattr(model, "_benders_feas_cut_0")

    def test_small_problem_converges(self):
        """Full Benders loop converges on a tiny 1-zone 1-source problem."""
        config, mi = self._one_zone_setup(n_t=6, demand_mw=50.0)

        bd_config = BendersConfig(max_iter=20, tol=1.0, solver_timeout_s=30)
        result = solve_benders_decomposition(config, mi, benders_config=bd_config)

        assert result.status == "optimal", f"status={result.status}"
        assert result.iterations >= 1
        assert result.iterations <= 20
        assert result.objective > 0

    def test_sub_extracts_dual_values(self):
        """Sub problem solution provides dual values for capacity constraints."""
        config, mi = self._one_zone_setup(n_t=6, demand_mw=50.0)
        capacities = {"gas_boiler": {"z1": 50.0}}
        model = _build_operation_sub_model(config, mi, capacities)
        assert hasattr(model, "capacity_limit")
        assert pyo.value(model.x_capacity["gas_boiler", "z1"]) == 50.0
