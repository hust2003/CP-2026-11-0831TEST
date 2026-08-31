"""End-to-end integration: forge ScenarioModel with secondary pipes → optimization C8 constraint.

Verifies the full pipeline:
1. ScenarioModel with primary + secondary pipes is valid Pydantic.
2. Secondary pipes are stored with level="secondary".
3. C8 tree constraint activates when SecondaryNetwork is attached to the model.
"""

from __future__ import annotations

import numpy as np
import pyomo.environ as pyo
import pytest

from contracts import ScenarioModel, scenario_to_config
from contracts.scenario import (
    BuildingArchetypeRef,
    ComfortConfig,
    EconomicParams,
    FuelPrices,
    HeatingCurve,
    HeatingSeason,
    NetworkConfig,
    NetworkParams,
    OptimizationConfig,
    PipeDef,
    ScenarioMeta,
    SpatialConfig,
    TechnologyConfig,
    TemporalConfig,
    ZoneConfig,
)
from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
from thermanexus.physics.distribution import SecondaryNetwork


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _make_scenario() -> ScenarioModel:
    """2-zone scenario with primary pipes AND secondary (intra-zone) pipes."""

    def _zone(zid: str, n_buildings: int = 10) -> ZoneConfig:
        return ZoneConfig(
            id=zid,
            name=f"Zone {zid}",
            building_archetypes=[
                BuildingArchetypeRef(
                    type="residential_heavy",
                    count=n_buildings,
                    total_floor_area_m2=n_buildings * 1000.0,
                ),
            ],
        )

    # Primary (inter-zone) pipe
    primary_pipe = PipeDef(
        from_zone="0",
        to_zone="1",
        length_m=500.0,
        diameter_mm=300.0,
        is_existing=False,
        level="primary",
    )

    # Secondary (intra-zone) pipes for zone 0
    secondary_pipes_zone0 = [
        PipeDef(
            from_zone="0",
            to_zone="0",
            length_m=80.0,
            diameter_mm=150.0,
            is_existing=False,
            level="secondary",
        ),
        PipeDef(
            from_zone="0",
            to_zone="0",
            length_m=120.0,
            diameter_mm=125.0,
            is_existing=False,
            level="secondary",
        ),
    ]

    # Secondary (intra-zone) pipes for zone 1
    secondary_pipes_zone1 = [
        PipeDef(
            from_zone="1",
            to_zone="1",
            length_m=90.0,
            diameter_mm=150.0,
            is_existing=False,
            level="secondary",
        ),
    ]

    all_pipes = [primary_pipe] + secondary_pipes_zone0 + secondary_pipes_zone1

    scenario = ScenarioModel(
        meta=ScenarioMeta(
            id="test-secondary-e2e",
            name="Secondary E2E",
            created="2026-08-24",
        ),
        spatial=SpatialConfig(
            zones=[_zone("0"), _zone("1")],
            network=NetworkConfig(pipes=all_pipes),
            heat_source_sites=[],
        ),
        temporal=TemporalConfig(
            heating_season=HeatingSeason(start="11-15", end="03-15"),
            n_typical_days=3,
        ),
        comfort=ComfortConfig(T_min=18.0, T_max=22.0),
        economic=EconomicParams(
            discount_rate=0.05,
            fuel_prices=FuelPrices(
                natural_gas_CNY_per_MWh=300.0,
                biomass_CNY_per_MWh=200.0,
                coal_CNY_per_MWh=150.0,
            ),
            electricity_price_CNY_per_MWh=600.0,
            grid_emission_factor_tCO2_per_MWh=0.57,
        ),
        network_params=NetworkParams(
            heating_curve=HeatingCurve(
                T_sup_high=90.0, T_amb_high=10.0,
                T_sup_low=60.0, T_amb_low=-10.0,
            ),
        ),
        technologies=TechnologyConfig(
            sources={
                "gas_boiler": {
                    "enabled": True, "is_existing": False, "overrides": {},
                },
            },
            storage={},
        ),
        optimization=OptimizationConfig(),
    )
    return scenario


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestScenarioModelSecondaryPipes:
    def test_scenario_is_valid(self):
        """ScenarioModel with primary + secondary pipes validates."""
        scenario = _make_scenario()
        assert scenario.meta.id == "test-secondary-e2e"

    def test_total_pipe_count(self):
        """1 primary + 3 secondary = 4 pipes total."""
        scenario = _make_scenario()
        assert len(scenario.spatial.network.pipes) == 4

    def test_primary_pipe_level(self):
        """The inter-zone pipe must have level='primary'."""
        scenario = _make_scenario()
        primary = [p for p in scenario.spatial.network.pipes if p.level == "primary"]
        assert len(primary) == 1
        assert primary[0].from_zone == "0"
        assert primary[0].to_zone == "1"

    def test_secondary_pipe_level(self):
        """All intra-zone pipes must have level='secondary'."""
        scenario = _make_scenario()
        secondary = [p for p in scenario.spatial.network.pipes if p.level == "secondary"]
        assert len(secondary) == 3
        for p in secondary:
            assert p.from_zone == p.to_zone  # intra-zone: from == to

    def test_secondary_pipes_per_zone(self):
        """Zone 0 has 2 secondary pipes, zone 1 has 1."""
        scenario = _make_scenario()
        secondary = [p for p in scenario.spatial.network.pipes if p.level == "secondary"]
        z0 = [p for p in secondary if p.from_zone == "0"]
        z1 = [p for p in secondary if p.from_zone == "1"]
        assert len(z0) == 2
        assert len(z1) == 1

    def test_scenario_to_config(self):
        """scenario_to_config extracts a valid Config from the scenario."""
        scenario = _make_scenario()
        config = scenario_to_config(scenario)
        assert config.spatial is not None
        assert len(config.spatial.network.pipes) == 4


class TestC8TreeConstraintActivation:
    """Verify C8 tree constraint activates for multi-zone with secondary networks."""

    @staticmethod
    def _build_minimal_model(zone_ids: list[str]) -> pyo.ConcreteModel:
        """Minimal Pyomo model with sets and x_out variable."""
        m = pyo.ConcreteModel("c8_e2e")
        m.T = pyo.Set(initialize=[0, 1])
        m.Z = pyo.Set(initialize=zone_ids)
        m.I = pyo.Set(initialize=["gas_boiler"])
        m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
        return m

    def test_c8_activates_with_secondary_networks(self):
        """C8 creates constraints when _secondary_networks is set on model."""
        net = SecondaryNetwork(
            zone_id="0",
            building_nodes=["b0", "b1"],
            entry_nodes=["sub"],
            pipe_defs=[
                ("sub", "b0", 80.0, 150.0),
                ("sub", "b1", 120.0, 125.0),
            ],
        )
        m = self._build_minimal_model(["0", "1"])
        m._secondary_networks = {"0": net}

        CONSTRAINT_REGISTRY["tree"](m, None, None)

        assert hasattr(m, "_secondary_entry_balance_0")
        assert hasattr(m, "_secondary_pipe_flow_0")

    def test_c8_skips_without_secondary_networks(self):
        """C8 does nothing when model lacks _secondary_networks."""
        m = self._build_minimal_model(["0", "1"])
        CONSTRAINT_REGISTRY["tree"](m, None, None)
        assert not hasattr(m, "_secondary_entry_balance_0")
        assert not hasattr(m, "_secondary_pipe_flow_0")

    def test_c8_multiple_zones(self):
        """C8 creates per-zone constraints for multiple secondary networks."""
        net0 = SecondaryNetwork(
            zone_id="0",
            building_nodes=["b0", "b1"],
            entry_nodes=["sub"],
            pipe_defs=[("sub", "b0", 80.0, 150.0), ("sub", "b1", 120.0, 125.0)],
        )
        net1 = SecondaryNetwork(
            zone_id="1",
            building_nodes=["b2"],
            entry_nodes=["sub1"],
            pipe_defs=[("sub1", "b2", 90.0, 150.0)],
        )
        m = self._build_minimal_model(["0", "1"])
        m._secondary_networks = {"0": net0, "1": net1}

        CONSTRAINT_REGISTRY["tree"](m, None, None)

        # Both zones should have constraints
        assert hasattr(m, "_secondary_entry_balance_0")
        assert hasattr(m, "_secondary_pipe_flow_0")
        assert hasattr(m, "_secondary_entry_balance_1")
        assert hasattr(m, "_secondary_pipe_flow_1")

    def test_c8_skips_zone_not_in_model(self):
        """C8 skips zones not present in model.Z."""
        net = SecondaryNetwork(
            zone_id="zone_x",  # not in model
            building_nodes=["b0"],
            entry_nodes=["sub"],
            pipe_defs=[("sub", "b0", 80.0, 150.0)],
        )
        m = self._build_minimal_model(["0", "1"])
        m._secondary_networks = {"zone_x": net}

        CONSTRAINT_REGISTRY["tree"](m, None, None)

        assert not hasattr(m, "_secondary_entry_balance_zone_x")

    def test_c8_meshed_skips(self):
        """Multi-entry (looped) network skips C8 (deferred)."""
        net = SecondaryNetwork(
            zone_id="0",
            building_nodes=["b0", "b1"],
            entry_nodes=["sub1", "sub2"],  # 2 entries → looped
            pipe_defs=[("sub1", "b0", 80.0, 150.0), ("sub2", "b1", 120.0, 125.0)],
        )
        m = self._build_minimal_model(["0", "1"])
        m._secondary_networks = {"0": net}

        CONSTRAINT_REGISTRY["tree"](m, None, None)

        # Looped network: no constraints created (deferred)
        assert not hasattr(m, "_secondary_entry_balance_0")

    def test_c8_flow_vars_match_pipe_segments(self):
        """Flow variables are created for each pipe segment with 'from>to' keys."""
        net = SecondaryNetwork(
            zone_id="0",
            building_nodes=["b0", "b1", "b2"],
            entry_nodes=["sub"],
            pipe_defs=[
                ("sub", "b0", 80.0, 150.0),
                ("b0", "b1", 60.0, 125.0),
                ("b1", "b2", 70.0, 100.0),
            ],
        )
        m = self._build_minimal_model(["0", "1"])
        m._secondary_networks = {"0": net}

        CONSTRAINT_REGISTRY["tree"](m, None, None)

        flow_var = m._secondary_pipe_flow_0
        for (u, v) in net.pipe_segments:
            assert (0, f"{u}>{v}") in flow_var.keys()
