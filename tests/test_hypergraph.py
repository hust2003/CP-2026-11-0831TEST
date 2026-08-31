"""thermanexus/optimization/hypergraph.py 单元测试。"""

import numpy as np
import pyomo.environ as pyo
import pytest

from thermanexus.optimization.hypergraph import (
    CouplingVariable,
    HypergraphModel,
    LayerConfig,
    _allocate_building_demand,
    _allocate_city_demand,
    _allocate_zone_demand,
    _build_building_layer,
    _build_city_layer,
    _build_zone_layer,
    _init_coupling_variables,
    build_hypergraph_model,
    compute_coupling_violation,
)


@pytest.fixture
def minimal_config():
    """Create a minimal mock Config for hypergraph testing."""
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
    """Create a minimal ModelInput for hypergraph testing."""
    from contracts import ModelInput

    n_t = 24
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


class TestDemandAllocation:
    """Tests for layer demand allocation functions."""

    def test_city_demand_includes_loss(self, minimal_model_input, minimal_config):
        """City demand = demand * (1 + loss_factor)."""
        city_demand = _allocate_city_demand(minimal_model_input, minimal_config)
        expected = minimal_model_input.demand * 1.05
        np.testing.assert_allclose(city_demand, expected, rtol=1e-10)

    def test_zone_demand_no_loss(self, minimal_model_input, minimal_config):
        """Zone demand = raw demand (city layer already includes loss)."""
        zone_demand = _allocate_zone_demand(minimal_model_input, minimal_config)
        expected = minimal_model_input.demand  # No loss factor (city layer handles it)
        np.testing.assert_allclose(zone_demand, expected, rtol=1e-10)

    def test_building_demand_no_loss(self, minimal_model_input, minimal_config):
        """Building demand = demand (no loss)."""
        building_demand = _allocate_building_demand(minimal_model_input, minimal_config)
        np.testing.assert_allclose(
            building_demand, minimal_model_input.demand, rtol=1e-10
        )


class TestLayerBuilders:
    """Tests for individual layer model builders."""

    def test_city_layer_builds(self, minimal_model_input, minimal_config):
        """City layer builds without error and has expected components."""
        lc = LayerConfig(
            layer_id="city",
            source_ids=list(minimal_model_input.source_ids),
            storage_ids=[],
            zone_ids=list(minimal_model_input.zone_ids),
            demand=minimal_model_input.demand,
            t_ambient=minimal_model_input.T_ambient,
            electricity_price=minimal_model_input.electricity_price,
        )
        m = _build_city_layer(minimal_config, minimal_model_input, lc)
        assert hasattr(m, "x_city_supply")
        assert hasattr(m, "x_city_cross_zone")
        assert hasattr(m, "node_balance")
        assert hasattr(m, "supply_cap")
        assert m._layer_id == "city"

    def test_zone_layer_builds(self, minimal_model_input, minimal_config):
        """Zone layer builds without error and has expected components."""
        lc = LayerConfig(
            layer_id="zone",
            source_ids=[],
            storage_ids=list(minimal_model_input.storage_ids),
            zone_ids=list(minimal_model_input.zone_ids),
            demand=minimal_model_input.demand,
            t_ambient=minimal_model_input.T_ambient,
            electricity_price=minimal_model_input.electricity_price,
        )
        m = _build_zone_layer(minimal_config, minimal_model_input, lc)
        assert hasattr(m, "x_zone_exchange")
        assert hasattr(m, "x_zone_storage_charge")
        assert hasattr(m, "x_zone_storage_discharge")
        assert hasattr(m, "x_zone_soc")
        assert hasattr(m, "zone_balance")
        assert m._layer_id == "zone"

    def test_building_layer_builds(self, minimal_model_input, minimal_config):
        """Building layer builds without error and has expected components."""
        lc = LayerConfig(
            layer_id="building",
            source_ids=[],
            storage_ids=[],
            zone_ids=list(minimal_model_input.zone_ids),
            demand=minimal_model_input.demand,
            t_ambient=minimal_model_input.T_ambient,
            electricity_price=minimal_model_input.electricity_price,
        )
        m = _build_building_layer(minimal_config, minimal_model_input, lc)
        assert hasattr(m, "x_building_heat_pump")
        assert hasattr(m, "x_building_demand_response")
        assert hasattr(m, "x_building_indoor_temp")
        assert hasattr(m, "thermal_dynamics")
        assert hasattr(m, "comfort_lower")
        assert hasattr(m, "comfort_upper")
        assert m._layer_id == "building"


class TestCouplingVariables:
    """Tests for coupling variable initialization."""

    def test_init_coupling_variables(self, minimal_model_input, minimal_config):
        """Coupling variables are created for each zone."""
        c2z, z2b = _init_coupling_variables(minimal_config, minimal_model_input)
        assert len(c2z) == len(minimal_model_input.zone_ids)
        assert len(z2b) == len(minimal_model_input.zone_ids)
        for cv in c2z:
            assert cv.upstream_layer == "city"
            assert cv.downstream_layer == "zone"
            assert cv.dual == 0.0
        for cv in z2b:
            assert cv.upstream_layer == "zone"
            assert cv.downstream_layer == "building"

    def test_coupling_violation_zero_when_matched(self):
        """Violation is zero when target == actual."""
        cv = CouplingVariable(
            upstream_layer="city", downstream_layer="zone",
            zone_id="z1", target_mw=30.0, actual_mw=30.0, dual=0.0,
        )
        hg = HypergraphModel(city_to_zone=[cv], zone_to_building=[])
        viol = compute_coupling_violation(hg)
        assert viol["city_to_zone_max"] == pytest.approx(0.0, abs=1e-10)

    def test_coupling_violation_nonzero(self):
        """Violation is |target - actual| when mismatched."""
        cv = CouplingVariable(
            upstream_layer="city", downstream_layer="zone",
            zone_id="z1", target_mw=30.0, actual_mw=25.0, dual=0.0,
        )
        hg = HypergraphModel(city_to_zone=[cv], zone_to_building=[])
        viol = compute_coupling_violation(hg)
        assert viol["city_to_zone_max"] == pytest.approx(5.0, abs=1e-10)


class TestBuildHypergraphModel:
    """Tests for the top-level hypergraph builder."""

    def test_build_hypergraph_model(self, minimal_model_input, minimal_config):
        """Full hypergraph model builds with all components."""
        hg = build_hypergraph_model(minimal_config, minimal_model_input)
        assert hg.city_model is not None
        assert hg.zone_model is not None
        assert hg.building_model is not None
        assert len(hg.city_to_zone) == len(minimal_model_input.zone_ids)
        assert len(hg.zone_to_building) == len(minimal_model_input.zone_ids)
        assert hg.config is minimal_config

    def test_city_model_has_correct_sets(self, minimal_model_input, minimal_config):
        """City model sets match model_input."""
        hg = build_hypergraph_model(minimal_config, minimal_model_input)
        m = hg.city_model
        assert len(list(m.T)) == len(minimal_model_input.timesteps)
        assert len(list(m.Z)) == len(minimal_model_input.zone_ids)
        assert len(list(m.I)) == len(minimal_model_input.source_ids)
