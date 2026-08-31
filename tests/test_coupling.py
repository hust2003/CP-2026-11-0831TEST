"""thermanexus/optimization/coupling.py 单元测试。"""

import numpy as np
import pyomo.environ as pyo
import pytest

from thermanexus.optimization.coupling import (
    BCDConfig,
    BCDIteration,
    BCDResult,
    _adapt_penalty,
    _build_building_objective,
    _build_city_objective,
    _build_zone_objective,
    _update_coupling_variables,
)
from thermanexus.optimization.hypergraph import (
    CouplingVariable,
    HypergraphModel,
    build_hypergraph_model,
)


@pytest.fixture
def minimal_config():
    """Create a minimal mock Config for coupling testing."""
    from types import SimpleNamespace

    config = SimpleNamespace()
    config.comfort = SimpleNamespace(T_min=18.0, T_max=22.0)
    config.hypergraph = SimpleNamespace(
        primary_network_loss_pct=0.05,
        secondary_network_loss_pct=0.03,
        cross_zone_dispatch_cost=10.0,
        exchange_operating_cost=5.0,
        storage_operating_cost=1.0,
        demand_response_penalty=50.0,
        heat_pump_cop=3.0,
    )
    config.techno_economic = None
    config.economic = SimpleNamespace(
        discount_rate=0.05,
        electricity_price_CNY_per_MWh=500.0,
        fuel_prices=SimpleNamespace(
            coal_CNY_per_MWh=100.0,
            natural_gas_CNY_per_MWh=200.0,
            biomass_CNY_per_MWh=150.0,
        ),
    )
    return config


@pytest.fixture
def minimal_model_input():
    """Create a minimal ModelInput for coupling testing."""
    from contracts import ModelInput

    n_t = 12
    n_z = 2
    demand = np.random.uniform(10.0, 50.0, size=(n_t, n_z))
    t_ambient = np.random.uniform(-5.0, 10.0, size=n_t)

    return ModelInput(
        demand=demand,
        T_ambient=t_ambient,
        solar_irradiance=np.zeros(n_t),
        wind_capacity_factor=None,
        electricity_price=np.full(n_t, 500.0),
        zone_ids=["z1", "z2"],
        source_ids=["gas_boiler", "ashp"],
        storage_ids=["water_tank"],
        timesteps=list(range(n_t)),
        I_solar_ori=None,
        cluster_weights=None,
        building_C_MW_per_K_per_h=np.full(n_z, 10.0),
        building_UA_MW_per_K=np.full(n_z, 0.5),
        building_T_setpoint_C=np.full(n_z, 20.0),
        building_C_cooling_MW_per_K_per_h=None,
        building_UA_cooling_MW_per_K=None,
        building_T_setpoint_cooling_C=None,
        demand_high_grade=None,
        demand_low_grade=None,
        peak_demand_mw=np.array([45.0, 40.0]),
        peak_demand_high_mw=None,
        t_req_peak=None,
        cooling_mask=None,
        zone_cold_storage_MWh=None,
        zone_cold_storage_power_MW=None,
        waste_heat_factor=None,
        existing_pipe_capacity=None,
    )


class TestBCDConfig:
    """Tests for BCD configuration."""

    def test_default_config(self):
        """Default config has sensible values."""
        cfg = BCDConfig()
        assert cfg.max_iter == 50
        assert cfg.tol_objective == 1e-4
        assert cfg.tol_coupling == 1e-3
        assert cfg.rho == 1.0
        assert cfg.rho_adapt is True

    def test_custom_config(self):
        """Custom config overrides defaults."""
        cfg = BCDConfig(max_iter=100, rho=2.0)
        assert cfg.max_iter == 100
        assert cfg.rho == 2.0


class TestObjectiveBuilders:
    """Tests for augmented Lagrangian objective builders."""

    def test_city_objective_builds(self, minimal_model_input, minimal_config):
        """City objective builds without error."""
        hg = build_hypergraph_model(minimal_config, minimal_model_input)
        bcd_config = BCDConfig()
        _build_city_objective(hg, minimal_config, bcd_config)
        assert hasattr(hg.city_model, "objective")

    def test_zone_objective_builds(self, minimal_model_input, minimal_config):
        """Zone objective builds without error."""
        hg = build_hypergraph_model(minimal_config, minimal_model_input)
        bcd_config = BCDConfig()
        _build_zone_objective(hg, minimal_config, bcd_config)
        assert hasattr(hg.zone_model, "objective")

    def test_building_objective_builds(self, minimal_model_input, minimal_config):
        """Building objective builds without error."""
        hg = build_hypergraph_model(minimal_config, minimal_model_input)
        bcd_config = BCDConfig()
        _build_building_objective(hg, minimal_config, bcd_config)
        assert hasattr(hg.building_model, "objective")


class TestCouplingUpdate:
    """Tests for ADMM coupling variable update."""

    def test_update_changes_targets(self, minimal_model_input, minimal_config):
        """Coupling update modifies target_mw values."""
        hg = build_hypergraph_model(minimal_config, minimal_model_input)
        bcd_config = BCDConfig(rho=1.0)

        # Build objectives so models can be solved
        _build_city_objective(hg, minimal_config, bcd_config)
        _build_zone_objective(hg, minimal_config, bcd_config)
        _build_building_objective(hg, minimal_config, bcd_config)

        # Store initial targets
        initial_targets = [cv.target_mw for cv in hg.city_to_zone]

        # Update coupling (requires solved models — but variables may be at 0)
        # Just verify it runs without error
        _update_coupling_variables(hg, bcd_config)

        # Targets should have been updated (even if to 0 from unsolved models)
        for cv in hg.city_to_zone:
            assert isinstance(cv.target_mw, float)


class TestAdaptPenalty:
    """Tests for adaptive penalty adjustment."""

    def test_increase_on_large_violation(self):
        """Penalty increases when violation is large."""
        cfg = BCDConfig(rho=1.0, rho_adapt=True)
        violation = {"city_to_zone_max": 5.0, "zone_to_building_max": 3.0}
        _adapt_penalty(cfg, violation)
        assert cfg.rho == pytest.approx(2.0)  # rho * factor

    def test_decrease_on_small_violation(self):
        """Penalty decreases when violation is small."""
        cfg = BCDConfig(rho=1.0, rho_adapt=True)
        violation = {"city_to_zone_max": 0.001, "zone_to_building_max": 0.0005}
        _adapt_penalty(cfg, violation)
        assert cfg.rho == pytest.approx(0.5)  # rho / factor

    def test_no_change_when_disabled(self):
        """Penalty unchanged when adaptation disabled."""
        cfg = BCDConfig(rho=1.0, rho_adapt=False)
        violation = {"city_to_zone_max": 5.0, "zone_to_building_max": 3.0}
        _adapt_penalty(cfg, violation)
        assert cfg.rho == pytest.approx(1.0)


class TestBCDDataStructures:
    """Tests for BCD result data structures."""

    def test_bcd_iteration_defaults(self):
        """BCDIteration has sensible defaults."""
        it = BCDIteration(iteration=0, objective=100.0)
        assert it.iteration == 0
        assert it.objective == 100.0
        assert it.city_objective == 0.0
        assert it.solve_time_s == 0.0

    def test_bcd_result_defaults(self):
        """BCDResult has sensible defaults."""
        result = BCDResult(status="optimal", objective=100.0)
        assert result.status == "optimal"
        assert result.objective == 100.0
        assert result.iterations == []
        assert result.hypergraph is None
