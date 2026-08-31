"""thermasim.generation.scenario 的测试 — generate_scenario 合成场景生成。"""

import pytest

from contracts.scenario import ScenarioModel

# ---------------------------------------------------------------------------
# Minimal valid params fixture
# ---------------------------------------------------------------------------


@pytest.fixture
def minimal_params():
    """Minimal params dict that should produce a valid ScenarioModel."""
    return {
        "meta": {
            "id": "test-scenario-001",
            "name": "Test Scenario",
        },
        "zones": [
            {
                "id": "zone_a",
                "name": "Zone A",
                "lat": 39.9,
                "lng": 116.4,
                "building_mix": {"residential_heavy": 0.5, "commercial": 0.3, "industrial": 0.2},
            },
            {
                "id": "zone_b",
                "name": "Zone B",
                "lat": 40.0,
                "lng": 116.5,
                "building_mix": {"residential_light": 0.6, "commercial": 0.4},
            },
            {
                "id": "zone_c",
                "name": "Zone C",
                "lat": 39.8,
                "lng": 116.3,
                "building_mix": {
                    "southern_residential": 0.4,
                    "southern_commercial": 0.3,
                    "industrial": 0.3,
                },
            },
        ],
        "tech_mix": {
            "source_types": ["coal_chp", "air_source_hp", "gas_boiler", "biomass_boiler"],
            "storage_types": ["water_tank", "pit_storage"],
        },
        "network_pipe_density": 1.5,
        "temporal": {
            "heating_season": {"start": "11-01", "end": "03-31"},
            "time_resolution_h": 1,
            "n_typical_days": 12,
        },
        "comfort": {"T_min": 18.0, "T_max": 22.0},
        "economic": {
            "discount_rate": 0.05,
            "fuel_prices": {
                "natural_gas_CNY_per_MWh": 300.0,
                "biomass_CNY_per_MWh": 200.0,
                "coal_CNY_per_MWh": 120.0,
            },
            "electricity_price_CNY_per_MWh": 650.0,
            "grid_emission_factor_tCO2_per_MWh": 0.58,
        },
        "network_params": {
            "supply_temp_C": 110.0,
            "return_temp_C": 50.0,
            "ground_temp_C": 10.0,
            "heat_loss_coefficient_W_per_mK_default": 0.5,
        },
        "optimization": {
            "pareto": False,
            "pareto_points": 10,
            "solver_timeout_s": 600,
        },
        "seed": 42,
    }


# ---------------------------------------------------------------------------
# Output validation
# ---------------------------------------------------------------------------


class TestScenarioModelValidate:
    """generate_scenario output must pass ScenarioModel validation."""

    def test_scenario_model_validate(self, minimal_params):
        """Output passes ScenarioModel.model_validate."""
        from thermasim.generation.scenario import generate_scenario

        result = generate_scenario(minimal_params)
        validated = ScenarioModel.model_validate(result.model_dump())
        assert isinstance(validated, ScenarioModel)

    def test_meta_preserved(self, minimal_params):
        """Meta fields are passed through to output."""
        from thermasim.generation.scenario import generate_scenario

        result = generate_scenario(minimal_params)
        assert result.meta.id == "test-scenario-001"
        assert result.meta.name == "Test Scenario"

    def test_temporal_preserved(self, minimal_params):
        """Temporal config is passed through."""
        from thermasim.generation.scenario import generate_scenario

        result = generate_scenario(minimal_params)
        assert result.temporal.heating_season.start == "11-01"
        assert result.temporal.heating_season.end == "03-31"

    def test_comfort_preserved(self, minimal_params):
        """Comfort config is passed through."""
        from thermasim.generation.scenario import generate_scenario

        result = generate_scenario(minimal_params)
        assert result.comfort.T_min == 18.0
        assert result.comfort.T_max == 22.0

    def test_economic_preserved(self, minimal_params):
        """Economic params are passed through."""
        from thermasim.generation.scenario import generate_scenario

        result = generate_scenario(minimal_params)
        assert result.economic.discount_rate == 0.05
        assert result.economic.fuel_prices.coal_CNY_per_MWh == 120.0

    def test_optimization_preserved(self, minimal_params):
        """Optimization config is passed through."""
        from thermasim.generation.scenario import generate_scenario

        result = generate_scenario(minimal_params)
        assert result.optimization.solver_timeout_s == 600


# ---------------------------------------------------------------------------
# Pipe topology
# ---------------------------------------------------------------------------


class TestPipeTopology:
    """Pipe network generated via Delaunay triangulation."""

    def test_pipe_count_bounds(self, minimal_params):
        """Pipe count is between n_zones and 3*n_zones."""
        from thermasim.generation.scenario import generate_scenario

        n_zones = len(minimal_params["zones"])
        result = generate_scenario(minimal_params)
        pipes = result.spatial.network.pipes
        assert len(pipes) >= n_zones, (
            f"Expected at least {n_zones} pipes, got {len(pipes)}"
        )
        assert len(pipes) <= 3 * n_zones, (
            f"Expected at most {3 * n_zones} pipes, got {len(pipes)}"
        )

    def test_no_self_loops(self, minimal_params):
        """No pipe connects a zone to itself."""
        from thermasim.generation.scenario import generate_scenario

        result = generate_scenario(minimal_params)
        for pipe in result.spatial.network.pipes:
            assert pipe.from_zone != pipe.to_zone, (
                f"Self-loop detected: {pipe.from_zone} -> {pipe.to_zone}"
            )

    def test_no_duplicate_edges(self, minimal_params):
        """No duplicate undirected edges."""
        from thermasim.generation.scenario import generate_scenario

        result = generate_scenario(minimal_params)
        edges = set()
        for pipe in result.spatial.network.pipes:
            edge = tuple(sorted([pipe.from_zone, pipe.to_zone]))
            assert edge not in edges, f"Duplicate edge: {edge}"
            edges.add(edge)

    def test_pipe_length_positive(self, minimal_params):
        """All pipe lengths are positive."""
        from thermasim.generation.scenario import generate_scenario

        result = generate_scenario(minimal_params)
        for pipe in result.spatial.network.pipes:
            assert pipe.length_m > 0.0, (
                f"Non-positive pipe length: {pipe.length_m}"
            )

    def test_pipe_diameter_positive(self, minimal_params):
        """All pipe diameters are positive."""
        from thermasim.generation.scenario import generate_scenario

        result = generate_scenario(minimal_params)
        for pipe in result.spatial.network.pipes:
            assert pipe.diameter_mm > 0.0, (
                f"Non-positive pipe diameter: {pipe.diameter_mm}"
            )


# ---------------------------------------------------------------------------
# Zone requirements
# ---------------------------------------------------------------------------


class TestZoneRequirements:
    """Zones meet the minimum content requirements."""

    def test_each_zone_has_at_least_one_archetype(self, minimal_params):
        """Every zone has at least one BuildingArchetypeRef."""
        from thermasim.generation.scenario import generate_scenario

        result = generate_scenario(minimal_params)
        for zone in result.spatial.zones:
            assert len(zone.building_archetypes) >= 1, (
                f"Zone {zone.id} has no building archetypes"
            )

    def test_archetype_count_positive(self, minimal_params):
        """Every archetype reference has positive count."""
        from thermasim.generation.scenario import generate_scenario

        result = generate_scenario(minimal_params)
        for zone in result.spatial.zones:
            for ref in zone.building_archetypes:
                assert ref.count > 0, f"Archetype {ref.type} in {zone.id} has count {ref.count}"

    def test_archetype_total_floor_area_positive(self, minimal_params):
        """Every archetype reference has positive floor area."""
        from thermasim.generation.scenario import generate_scenario

        result = generate_scenario(minimal_params)
        for zone in result.spatial.zones:
            for ref in zone.building_archetypes:
                assert ref.total_floor_area_m2 > 0.0, (
                    f"Archetype {ref.type} in {zone.id} has zero floor area"
                )

    def test_heat_source_sites_exist(self, minimal_params):
        """At least one heat source site is generated."""
        from thermasim.generation.scenario import generate_scenario

        result = generate_scenario(minimal_params)
        assert len(result.spatial.heat_source_sites) > 0, (
            "No heat source sites generated"
        )

    def test_source_technologies_in_params(self, minimal_params):
        """All heat source site technologies are from the allowed sets."""
        from thermasim.generation.scenario import generate_scenario

        allowed_sources = set(minimal_params["tech_mix"]["source_types"])
        allowed_storage = set(minimal_params["tech_mix"]["storage_types"])
        allowed = allowed_sources | allowed_storage
        result = generate_scenario(minimal_params)
        for site in result.spatial.heat_source_sites:
            assert site.technology in allowed, (
                f"Site technology {site.technology} not in {allowed}"
            )

    def test_technologies_config_sources_match(self, minimal_params):
        """Technologies config sources match the tech_mix source_types."""
        from thermasim.generation.scenario import generate_scenario

        expected = set(minimal_params["tech_mix"]["source_types"])
        result = generate_scenario(minimal_params)
        actual = set(result.technologies.sources.keys())
        assert actual == expected, (
            f"Technology sources {actual} != expected {expected}"
        )

    def test_technologies_config_storage_match(self, minimal_params):
        """Technologies config storage match the tech_mix storage_types."""
        from thermasim.generation.scenario import generate_scenario

        expected = set(minimal_params["tech_mix"]["storage_types"])
        result = generate_scenario(minimal_params)
        actual = set(result.technologies.storage.keys())
        assert actual == expected, (
            f"Technology storage {actual} != expected {expected}"
        )


# ---------------------------------------------------------------------------
# Reproducibility
# ---------------------------------------------------------------------------


class TestReproducibility:
    """Same params + seed produces identical output."""

    def test_same_seed_same_output(self, minimal_params):
        """Two calls with same seed return identical results."""
        from thermasim.generation.scenario import generate_scenario

        r1 = generate_scenario(minimal_params)
        r2 = generate_scenario(minimal_params)
        assert r1.model_dump() == r2.model_dump(), (
            "Same seed produced different outputs"
        )

    def test_different_seed_different_output(self, minimal_params):
        """Two calls with different seeds produce different outputs."""
        from thermasim.generation.scenario import generate_scenario

        p1 = dict(minimal_params, seed=1)
        p2 = dict(minimal_params, seed=2)
        r1 = generate_scenario(p1)
        r2 = generate_scenario(p2)
        assert r1.model_dump() != r2.model_dump(), (
            "Different seeds produced identical outputs"
        )

    def test_no_seed_not_equal(self, minimal_params):
        """None/no seed produces different results each call."""
        from thermasim.generation.scenario import generate_scenario

        p = dict(minimal_params)
        p.pop("seed", None)
        r1 = generate_scenario(p)
        r2 = generate_scenario(p)
        # Extremely unlikely to be identical across all fields
        assert r1.model_dump() != r2.model_dump(), (
            "No-seed calls produced identical outputs"
        )


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


class TestEdgeCases:
    """Boundary inputs handled correctly."""

    def test_minimal_zones(self):
        """Single zone produces valid output."""
        from thermasim.generation.scenario import generate_scenario

        params = {
            "meta": {"id": "minimal", "name": "Minimal"},
            "zones": [
                {"id": "zone_a", "name": "Zone A", "building_mix": {"residential_heavy": 1.0}},
            ],
            "tech_mix": {
                "source_types": ["coal_chp", "gas_boiler"],
                "storage_types": ["water_tank"],
            },
            "network_pipe_density": 1.0,
            "temporal": {"heating_season": {"start": "11-01", "end": "03-31"}},
            "comfort": {"T_min": 18.0, "T_max": 22.0},
            "economic": {
                "discount_rate": 0.05,
                "fuel_prices": {
                    "natural_gas_CNY_per_MWh": 300.0,
                    "biomass_CNY_per_MWh": 200.0,
                    "coal_CNY_per_MWh": 120.0,
                },
                "electricity_price_CNY_per_MWh": 650.0,
                "grid_emission_factor_tCO2_per_MWh": 0.58,
            },
            "network_params": {},
            "optimization": {},
            "seed": 42,
        }
        result = generate_scenario(params)
        validated = ScenarioModel.model_validate(result.model_dump())
        assert isinstance(validated, ScenarioModel)

    def test_no_storage_types(self):
        """Empty storage_types produces no storage config."""
        from thermasim.generation.scenario import generate_scenario

        params = {
            "meta": {"id": "no-storage", "name": "No Storage"},
            "zones": [
                {"id": "zone_a", "name": "Zone A", "building_mix": {"commercial": 1.0}},
            ],
            "tech_mix": {
                "source_types": ["coal_chp", "gas_boiler"],
                "storage_types": [],
            },
            "network_pipe_density": 1.0,
            "temporal": {"heating_season": {"start": "11-01", "end": "03-31"}},
            "comfort": {},
            "economic": {
                "discount_rate": 0.05,
                "fuel_prices": {
                    "natural_gas_CNY_per_MWh": 300.0,
                    "biomass_CNY_per_MWh": 200.0,
                    "coal_CNY_per_MWh": 120.0,
                },
                "electricity_price_CNY_per_MWh": 650.0,
                "grid_emission_factor_tCO2_per_MWh": 0.58,
            },
            "network_params": {},
            "optimization": {},
            "seed": 42,
        }
        result = generate_scenario(params)
        assert len(result.technologies.storage) == 0

    def test_zone_without_coords_gets_random_coords(self):
        """Zones without lat/lng get randomly assigned coordinates."""
        from thermasim.generation.scenario import generate_scenario

        params = {
            "meta": {"id": "no-coords", "name": "No Coords"},
            "zones": [
                {"id": "zone_a", "name": "Zone A", "building_mix": {"residential_heavy": 1.0}},
                {"id": "zone_b", "name": "Zone B", "building_mix": {"commercial": 1.0}},
            ],
            "tech_mix": {
                "source_types": ["coal_chp", "gas_boiler"],
                "storage_types": [],
            },
            "network_pipe_density": 1.5,
            "temporal": {"heating_season": {"start": "11-01", "end": "03-31"}},
            "comfort": {},
            "economic": {
                "discount_rate": 0.05,
                "fuel_prices": {
                    "natural_gas_CNY_per_MWh": 300.0,
                    "biomass_CNY_per_MWh": 200.0,
                    "coal_CNY_per_MWh": 120.0,
                },
                "electricity_price_CNY_per_MWh": 650.0,
                "grid_emission_factor_tCO2_per_MWh": 0.58,
            },
            "network_params": {},
            "optimization": {},
            "seed": 42,
        }
        result = generate_scenario(params)
        # With 2 zones, Delaunay produces 1 edge (valid)
        validated = ScenarioModel.model_validate(result.model_dump())
        assert isinstance(validated, ScenarioModel)
        assert len(result.spatial.zones) == 2

    def test_zones_with_partial_coords(self):
        """Some zones with coords, some without."""
        from thermasim.generation.scenario import generate_scenario

        params = {
            "meta": {"id": "partial-coords", "name": "Partial Coords"},
            "zones": [
                {
                    "id": "zone_a",
                    "name": "Zone A",
                    "lat": 39.9,
                    "lng": 116.4,
                    "building_mix": {"residential_heavy": 1.0},
                },
                {"id": "zone_b", "name": "Zone B", "building_mix": {"commercial": 1.0}},
                {
                    "id": "zone_c",
                    "name": "Zone C",
                    "lat": 40.1,
                    "lng": 116.6,
                    "building_mix": {"industrial": 1.0},
                },
            ],
            "tech_mix": {
                "source_types": ["coal_chp", "gas_boiler", "air_source_hp"],
                "storage_types": [],
            },
            "network_pipe_density": 1.5,
            "temporal": {"heating_season": {"start": "11-01", "end": "03-31"}},
            "comfort": {},
            "economic": {
                "discount_rate": 0.05,
                "fuel_prices": {
                    "natural_gas_CNY_per_MWh": 300.0,
                    "biomass_CNY_per_MWh": 200.0,
                    "coal_CNY_per_MWh": 120.0,
                },
                "electricity_price_CNY_per_MWh": 650.0,
                "grid_emission_factor_tCO2_per_MWh": 0.58,
            },
            "network_params": {},
            "optimization": {},
            "seed": 42,
        }
        result = generate_scenario(params)
        validated = ScenarioModel.model_validate(result.model_dump())
        assert isinstance(validated, ScenarioModel)
