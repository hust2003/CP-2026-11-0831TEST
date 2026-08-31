"""thermasim.generation.demand 的测试 — generate_demand 合成需求。"""

import time

import numpy as np
import pytest
from scipy.stats import pearsonr

from contracts.boundary import DemandProfile, WeatherProfile
from contracts.scenario import (
    BuildingArchetypeRef,
    ComfortConfig,
    EconomicParams,
    FuelPrices,
    HeatingSeason,
    NetworkConfig,
    NetworkParams,
    OptimizationConfig,
    ScenarioMeta,
    ScenarioModel,
    SpatialConfig,
    TechnologyConfig,
    TemporalConfig,
    ZoneConfig,
)
from thermasim.generation.weather import generate_weather

# ---------------------------------------------------------------------------
# Minimal scenario builder
# ---------------------------------------------------------------------------


def _make_minimal_scenario(
    zone_specs: list[tuple[str, list[tuple[str, int, float]]]],
) -> ScenarioModel:
    """Build a minimal ``ScenarioModel`` with given zone specs.

    Each element of *zone_specs* is ``(zone_id, archetypes)`` where each
    archetype is ``(type_name, count, total_floor_area_m2)``.
    """
    zones: list[ZoneConfig] = []
    for zone_id, arch_list in zone_specs:
        refs: list[BuildingArchetypeRef] = []
        for arch_name, count, area in arch_list:
            refs.append(
                BuildingArchetypeRef(
                    type=arch_name,
                    count=count,
                    total_floor_area_m2=area,
                )
            )
        zones.append(
            ZoneConfig(id=zone_id, name=zone_id, building_archetypes=refs)
        )

    return ScenarioModel(
        meta=ScenarioMeta(id="test_demand", name="Test Demand"),
        spatial=SpatialConfig(
            zones=zones,
            network=NetworkConfig(pipes=[]),
        ),
        temporal=TemporalConfig(
            heating_season=HeatingSeason(start="11-15", end="03-01"),
        ),
        comfort=ComfortConfig(),
        economic=EconomicParams(
            discount_rate=0.05,
            fuel_prices=FuelPrices(
                natural_gas_CNY_per_MWh=300.0,
                biomass_CNY_per_MWh=200.0,
                coal_CNY_per_MWh=120.0,
            ),
            electricity_price_CNY_per_MWh=650.0,
            grid_emission_factor_tCO2_per_MWh=0.58,
        ),
        network_params=NetworkParams(),
        technologies=TechnologyConfig(sources={}, storage={}),
        optimization=OptimizationConfig(),
    )


def _make_cold_weather(timesteps: list[int]) -> WeatherProfile:
    """Generate cold winter weather for Beijing (heating demand expected)."""
    return generate_weather(
        lat=39.9, lng=116.4, timesteps=timesteps, random_seed=42,
    )


# ---------------------------------------------------------------------------
# Output validation
# ---------------------------------------------------------------------------


class TestOutputShape:
    """Output structure matches DemandProfile schema."""

    def test_demand_profile_model_validate(self):
        """generate_demand output passes DemandProfile.model_validate."""
        from thermasim.generation.demand import generate_demand

        scenario = _make_minimal_scenario(
            [("zone_a", [("residential_heavy", 10, 40_000.0)])]
        )
        weather = _make_cold_weather(list(range(168)))
        result = generate_demand(scenario, weather)
        validated = DemandProfile.model_validate(result)
        assert isinstance(validated, DemandProfile)

    def test_output_shape_matches_inputs(self):
        """Demand array has shape [T, Z]."""
        from thermasim.generation.demand import generate_demand

        n_zones = 3
        zone_specs = [
            (f"zone_{i}", [("residential_heavy", 5, 20_000.0)]) for i in range(n_zones)
        ]
        scenario = _make_minimal_scenario(zone_specs)
        weather = _make_cold_weather(list(range(72)))
        result = generate_demand(scenario, weather)

        T = len(weather.timesteps)
        assert len(result.demand) == T
        for row in result.demand:
            assert len(row) == n_zones

    def test_zone_ids_match_scenario(self):
        """zone_ids come from scenario in order."""
        from thermasim.generation.demand import generate_demand

        scenario = _make_minimal_scenario(
            [("first", [("residential_heavy", 1, 4_000.0)]),
             ("second", [("residential_light", 1, 4_000.0)])]
        )
        weather = _make_cold_weather(list(range(24)))
        result = generate_demand(scenario, weather)
        assert result.zone_ids == ["first", "second"]

    def test_timesteps_match_weather(self):
        """Output timesteps copied from weather input."""
        from thermasim.generation.demand import generate_demand

        scenario = _make_minimal_scenario(
            [("z", [("residential_heavy", 1, 4_000.0)])]
        )
        timesteps = [100, 101, 102, 103, 104]
        weather = _make_cold_weather(timesteps)
        result = generate_demand(scenario, weather)
        assert result.timesteps == timesteps


# ---------------------------------------------------------------------------
# Physical reasonableness
# ---------------------------------------------------------------------------


class TestPhysicalReasonableness:
    """Demand values obey physical constraints."""

    def test_demand_non_negative(self):
        """All Q_demand values are >= 0 for a heating-season scenario."""
        from thermasim.generation.demand import generate_demand

        scenario = _make_minimal_scenario(
            [("z0", [("residential_heavy", 5, 20_000.0)])]
        )
        weather = _make_cold_weather(list(range(168)))
        result = generate_demand(scenario, weather)

        for t, row in enumerate(result.demand):
            for z, val in enumerate(row):
                assert val >= 0.0, (
                    f"Negative demand at t={t}, z={z}: {val}"
                )

    def test_demand_temp_anticorrelation(self):
        """Pearson r between Q_demand and T_out < -0.8 (heating season)."""
        from thermasim.generation.demand import generate_demand

        scenario = _make_minimal_scenario(
            [("z0", [("residential_heavy", 10, 40_000.0)])]
        )
        weather = _make_cold_weather(list(range(720)))
        result = generate_demand(scenario, weather)

        demand_z0 = np.array([row[0] for row in result.demand])
        T_out = np.array(weather.T_ambient)

        # Filter: only non-zero demand timesteps (avoid flat regions)
        mask = demand_z0 > 0.01
        if mask.sum() < 10:
            pytest.skip("Not enough non-zero demand points for correlation")
        r, _ = pearsonr(demand_z0[mask], T_out[mask])
        assert r < -0.8, f"Pearson r = {r:.4f}, expected < -0.8"

    def test_demand_increases_with_colder_weather(self):
        """Mean demand is higher on colder days."""
        from thermasim.generation.demand import generate_demand

        scenario = _make_minimal_scenario(
            [("z0", [("residential_heavy", 10, 40_000.0)])]
        )
        # Use 720h (30 days) of winter
        weather = _make_cold_weather(list(range(720)))
        result = generate_demand(scenario, weather)

        demand = np.array([row[0] for row in result.demand])
        T_out = np.array(weather.T_ambient)

        # Split into "cold" half and "warm" half by T_out
        median_T = np.median(T_out)
        cold_mask = T_out <= median_T
        warm_mask = T_out > median_T
        mean_cold = demand[cold_mask].mean()
        mean_warm = demand[warm_mask].mean()

        assert mean_cold > mean_warm, (
            f"Cold-weather demand {mean_cold:.4f} <= warm-weather {mean_warm:.4f}"
        )


# ---------------------------------------------------------------------------
# Zone aggregation
# ---------------------------------------------------------------------------


class TestAggregation:
    """Zone-level demand equals sum of archetype × orientation clusters."""

    def test_single_zone_single_archetype_positive(self):
        """Zone with one archetype produces positive demand in winter."""
        from thermasim.generation.demand import generate_demand

        scenario = _make_minimal_scenario(
            [("z0", [("residential_heavy", 10, 40_000.0)])]
        )
        weather = _make_cold_weather(list(range(168)))
        result = generate_demand(scenario, weather)

        total = sum(row[0] for row in result.demand)
        assert total > 0.0, "Zero total demand for winter scenario"

    def test_two_zones_independent(self):
        """Two identical zones produce identical demand (same archetype, same
        weather)."""
        from thermasim.generation.demand import generate_demand

        scenario = _make_minimal_scenario(
            [("z0", [("residential_heavy", 10, 40_000.0)]),
             ("z1", [("residential_heavy", 10, 40_000.0)])]
        )
        weather = _make_cold_weather(list(range(168)))
        result = generate_demand(scenario, weather)

        z0 = [row[0] for row in result.demand]
        z1 = [row[1] for row in result.demand]
        assert z0 == pytest.approx(z1, abs=1e-9)

    def test_demand_scales_with_building_count(self):
        """Doubling building count approximately doubles demand."""
        from thermasim.generation.demand import generate_demand

        weather = _make_cold_weather(list(range(168)))
        s1 = _make_minimal_scenario(
            [("z0", [("residential_heavy", 5, 20_000.0)])]
        )
        s2 = _make_minimal_scenario(
            [("z0", [("residential_heavy", 10, 40_000.0)])]
        )

        r1 = generate_demand(s1, weather)
        r2 = generate_demand(s2, weather)

        total1 = sum(row[0] for row in r1.demand)
        total2 = sum(row[0] for row in r2.demand)

        # Allow 5% tolerance for nonlinear PI controller effects
        ratio = total2 / total1 if total1 > 0 else float("inf")
        assert 1.8 < ratio < 2.2, (
            f"Doubling buildings: ratio={ratio:.3f}, expected ~2.0"
        )


# ---------------------------------------------------------------------------
# Performance
# ---------------------------------------------------------------------------


class TestPerformance:
    """generate_demand meets performance targets."""

    def test_small_scale_performance(self):
        """2 zones x 1 archetype x 72h completes in < 1 second."""
        from thermasim.generation.demand import generate_demand

        scenario = _make_minimal_scenario(
            [("z0", [("residential_heavy", 1, 4_000.0)]),
             ("z1", [("residential_light", 1, 4_000.0)])]
        )
        weather = _make_cold_weather(list(range(72)))

        t0 = time.perf_counter()
        result = generate_demand(scenario, weather)
        elapsed = time.perf_counter() - t0

        assert len(result.demand) == 72
        assert len(result.zone_ids) == 2
        assert elapsed < 1.0, f"Took {elapsed:.3f}s, expected < 1.0s"


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


class TestEdgeCases:
    """Boundary inputs handled correctly."""

    def test_empty_timesteps(self):
        """Empty weather timesteps produces empty demand."""
        from thermasim.generation.demand import generate_demand

        scenario = _make_minimal_scenario(
            [("z0", [("residential_heavy", 1, 4_000.0)])]
        )
        weather = WeatherProfile(timesteps=[], T_ambient=[], GHI=[])
        result = generate_demand(scenario, weather)
        assert result.timesteps == []
        assert result.demand == []
        assert result.zone_ids == ["z0"]

    def test_single_timestep(self):
        """Single hour produces valid output."""
        from thermasim.generation.demand import generate_demand

        scenario = _make_minimal_scenario(
            [("z0", [("residential_heavy", 1, 4_000.0)])]
        )
        weather = _make_cold_weather([0])
        result = generate_demand(scenario, weather)
        assert len(result.demand) == 1
        assert len(result.demand[0]) == 1
        assert result.demand[0][0] >= 0.0

    def test_zone_with_no_archetypes(self):
        """Zone with empty building_archetypes produces zero demand."""
        from thermasim.generation.demand import generate_demand

        scenario = _make_minimal_scenario(
            [("empty_zone", [])]
        )
        weather = _make_cold_weather(list(range(24)))
        result = generate_demand(scenario, weather)
        # Zero archetypes => zero buildings => zero demand
        for row in result.demand:
            assert row[0] == 0.0

    def test_unknown_archetype_raises(self):
        """Unknown archetype name should raise ValueError."""
        from thermasim.generation.demand import generate_demand

        scenario = _make_minimal_scenario(
            [("z0", [("nonexistent_arch", 10, 40_000.0)])]
        )
        weather = _make_cold_weather(list(range(24)))
        with pytest.raises(ValueError, match="nonexistent_arch"):
            generate_demand(scenario, weather)


# ---------------------------------------------------------------------------
# Southern intermittent-heating setback (夏热冬冷强间歇性供暖)
# ---------------------------------------------------------------------------


class TestSouthernSetback:
    """Setback matches thermanexus.data.demand口径: night 22:00–06:00 setpoint
    lowered by setback_delta_c for southern archetypes only."""

    @staticmethod
    def _night_hours(n_hours: int) -> list[int]:
        return [t for t in range(n_hours) if t % 24 >= 22 or t % 24 < 6]

    def test_setback_reduces_night_demand(self):
        """Night demand drops vs constant-setpoint baseline; day hours equal."""
        from thermasim.generation.demand import generate_demand

        scenario = _make_minimal_scenario(
            [("z0", [("southern_residential", 10, 40_000.0)])]
        )
        weather = _make_cold_weather(list(range(72)))
        base = generate_demand(scenario, weather)
        sb = generate_demand(scenario, weather, southern_setback=True)

        night = [t for t in self._night_hours(72) if base.demand[t][0] > 0.01]
        assert night, "expected positive night demand for southern residential"
        for t in night:
            assert sb.demand[t][0] < base.demand[t][0], (
                f"t={t}: setback {sb.demand[t][0]:.4f} >= baseline {base.demand[t][0]:.4f}"
            )
        for t in range(72):
            if t not in self._night_hours(72):
                assert sb.demand[t][0] == base.demand[t][0]

    def test_setback_disabled_bitwise_identical(self):
        """southern_setback=False equals pre-setback behavior exactly."""
        from thermasim.generation.demand import generate_demand

        scenario = _make_minimal_scenario(
            [("z0", [("southern_residential", 10, 40_000.0)])]
        )
        weather = _make_cold_weather(list(range(48)))
        a = generate_demand(scenario, weather)
        b = generate_demand(
            scenario, weather, southern_setback=True, setback_delta_c=0.0
        )
        assert a.demand == b.demand
        assert a.timesteps == b.timesteps
        assert a.zone_ids == b.zone_ids

    def test_setback_does_not_affect_northern(self):
        """Northern archetypes are untouched by southern_setback."""
        from thermasim.generation.demand import generate_demand

        scenario = _make_minimal_scenario(
            [("z0", [("residential_heavy", 10, 40_000.0)])]
        )
        weather = _make_cold_weather(list(range(48)))
        a = generate_demand(scenario, weather)
        b = generate_demand(scenario, weather, southern_setback=True)
        assert a.demand == b.demand

    def test_setback_delta_scales_reduction(self):
        """Larger setback delta gives a larger night demand reduction."""
        from thermasim.generation.demand import generate_demand

        scenario = _make_minimal_scenario(
            [("z0", [("southern_commercial", 10, 40_000.0)])]
        )
        weather = _make_cold_weather(list(range(48)))
        base = generate_demand(scenario, weather)
        sb3 = generate_demand(
            scenario, weather, southern_setback=True, setback_delta_c=3.0
        )
        sb5 = generate_demand(
            scenario, weather, southern_setback=True, setback_delta_c=5.0
        )
        t_night = self._night_hours(48)[0]
        assert base.demand[t_night][0] > 0.0
        assert base.demand[t_night][0] > sb3.demand[t_night][0] > sb5.demand[t_night][0]

    def test_setback_window_configurable(self):
        """A custom setback window (e.g. 23:00–05:00) is honoured."""
        from thermasim.generation.demand import generate_demand

        scenario = _make_minimal_scenario(
            [("z0", [("southern_residential", 10, 40_000.0)])]
        )
        weather = _make_cold_weather(list(range(48)))
        base = generate_demand(scenario, weather)
        sb_default = generate_demand(scenario, weather, southern_setback=True)
        sb_custom = generate_demand(
            scenario, weather,
            southern_setback=True, setback_start_h=23, setback_end_h=5,
        )
        # Hour 22: in the default window (22–06) but outside the custom one.
        t22 = next(t for t in range(48) if t % 24 == 22)
        assert sb_custom.demand[t22][0] == base.demand[t22][0]
        assert sb_default.demand[t22][0] < base.demand[t22][0]
        # Hour 23: in both windows → both reduced by the same delta.
        t23 = next(t for t in range(48) if t % 24 == 23)
        assert sb_custom.demand[t23][0] == sb_default.demand[t23][0]
        assert sb_custom.demand[t23][0] < base.demand[t23][0]
