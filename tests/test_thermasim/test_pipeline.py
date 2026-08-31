"""thermasim.generation.pipeline 的测试。

覆盖 run_generation_pipeline 和 generate_electricity_price。
"""

import time

import numpy as np
import pytest

from contracts.boundary import DemandProfile, ElectricityPriceCurve, WeatherProfile
from contracts.scenario import ScenarioModel

# ---------------------------------------------------------------------------
# Minimal params fixture for end-to-end pipeline
# ---------------------------------------------------------------------------


@pytest.fixture
def minimal_params():
    """Minimal params dict that should produce valid pipeline output.

    Uses 3 zones x 3-day (72h) heating season for fast execution (<5s).
    """
    return {
        "meta": {
            "id": "test-pipeline-001",
            "name": "Test Pipeline Scenario",
        },
        "city": {
            "name": "Beijing",
            "lat": 39.9,
            "lng": 116.4,
        },
        "random_seed": 42,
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
            "heating_season": {"start": "11-01", "end": "11-03"},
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
# generate_electricity_price tests
# ---------------------------------------------------------------------------


class TestGenerateElectricityPrice:
    """Unit tests for generate_electricity_price."""

    def test_output_length_matches_timesteps(self):
        """Prices array has same length as input timesteps."""
        from thermasim.generation.pipeline import generate_electricity_price

        timesteps = list(range(24))
        result = generate_electricity_price(timesteps, 650.0)
        assert len(result.prices) == 24
        assert result.timesteps == timesteps

    def test_constant_price_for_scalar(self):
        """Scalar price_level produces per-hour prices (not raw scalar)."""
        from thermasim.generation.pipeline import generate_electricity_price

        result = generate_electricity_price(list(range(24)), 650.0)
        # With peak/off-peak, prices will vary — but all should be finite
        assert all(np.isfinite(p) for p in result.prices)

    def test_peak_valley_variation(self):
        """Prices vary between peak and valley periods."""
        from thermasim.generation.pipeline import generate_electricity_price

        # Generate 48h so we cover two full days
        result = generate_electricity_price(list(range(48)), 100.0)
        prices = result.prices
        assert max(prices) > min(prices), (
            "Expected peak/valley price variation, got constant"
        )

    def test_valley_period_lowest(self):
        """Valley period (22:00-06:00) has the lowest prices."""
        from thermasim.generation.pipeline import generate_electricity_price

        # Generate a full 24h day starting at hour 0
        result = generate_electricity_price(list(range(24)), 100.0)
        prices = result.prices

        # Valley hours: 22-23 and 0-5
        valley_indices = [0, 1, 2, 3, 4, 5, 22, 23]
        peak_indices = [8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18]

        valley_prices = [prices[i] for i in valley_indices]
        peak_prices = [prices[i] for i in peak_indices]

        assert min(valley_prices) < min(peak_prices), (
            f"Valley prices {valley_prices} not lower than peak {peak_prices}"
        )

    def test_peak_valley_ratio_3_to_1(self):
        """Peak-to-valley price ratio is approximately 3:1."""
        from thermasim.generation.pipeline import generate_electricity_price

        result = generate_electricity_price(list(range(24)), 100.0)
        prices = result.prices

        # Valley: hour 3, peak: hour 10
        valley_price = prices[3]
        peak_price = prices[10]
        ratio = peak_price / valley_price
        assert ratio == pytest.approx(3.0, rel=0.01), (
            f"Expected peak/valley ratio 3:1, got {ratio:.3f}"
        )

    def test_flat_timestep_zero_preserves_currency(self):
        """ElectricityPriceCurve has correct currency/unit metadata."""
        from thermasim.generation.pipeline import generate_electricity_price

        result = generate_electricity_price([], 650.0)
        assert result.currency == "CNY"
        assert result.unit == "MWh"

    def test_electricity_price_model_validate(self):
        """Output passes ElectricityPriceCurve.model_validate."""
        from thermasim.generation.pipeline import generate_electricity_price

        result = generate_electricity_price(list(range(24)), 650.0)
        validated = ElectricityPriceCurve.model_validate(
            result.model_dump()
        )
        assert isinstance(validated, ElectricityPriceCurve)

    def test_reproducibility_same_timesteps(self):
        """Same inputs produce identical output."""
        from thermasim.generation.pipeline import generate_electricity_price

        r1 = generate_electricity_price(list(range(24)), 650.0)
        r2 = generate_electricity_price(list(range(24)), 650.0)
        assert r1.prices == r2.prices


# ---------------------------------------------------------------------------
# run_generation_pipeline tests
# ---------------------------------------------------------------------------


class TestRunGenerationPipeline:
    """End-to-end tests for run_generation_pipeline."""

    def test_returns_expected_keys(self, minimal_params):
        """Result dict has the four expected keys."""
        from thermasim.generation.pipeline import run_generation_pipeline

        result = run_generation_pipeline(minimal_params)
        assert set(result.keys()) == {"scenario", "weather", "demand", "electricity"}

    def test_scenario_validate_roundtrip(self, minimal_params):
        """Scenario can be round-tripped through model_validate."""
        from thermasim.generation.pipeline import run_generation_pipeline

        result = run_generation_pipeline(minimal_params)
        validated = ScenarioModel.model_validate(
            result["scenario"].model_dump()
        )
        assert isinstance(validated, ScenarioModel)

    def test_weather_validate(self, minimal_params):
        """Weather passes WeatherProfile.model_validate."""
        from thermasim.generation.pipeline import run_generation_pipeline

        result = run_generation_pipeline(minimal_params)
        validated = WeatherProfile.model_validate(result["weather"])
        assert isinstance(validated, WeatherProfile)

    def test_demand_validate(self, minimal_params):
        """Demand passes DemandProfile.model_validate."""
        from thermasim.generation.pipeline import run_generation_pipeline

        result = run_generation_pipeline(minimal_params)
        validated = DemandProfile.model_validate(result["demand"])
        assert isinstance(validated, DemandProfile)

    def test_electricity_validate(self, minimal_params):
        """Electricity passes ElectricityPriceCurve.model_validate."""
        from thermasim.generation.pipeline import run_generation_pipeline

        result = run_generation_pipeline(minimal_params)
        validated = ElectricityPriceCurve.model_validate(
            result["electricity"]
        )
        assert isinstance(validated, ElectricityPriceCurve)

    def test_timesteps_consistent_across_outputs(self, minimal_params):
        """All output timesteps are identical."""
        from thermasim.generation.pipeline import run_generation_pipeline

        result = run_generation_pipeline(minimal_params)
        w_ts = result["weather"]["timesteps"]
        d_ts = result["demand"]["timesteps"]
        e_ts = result["electricity"]["timesteps"]
        assert w_ts == d_ts == e_ts

    def test_weather_length_matches_heating_season(self, minimal_params):
        """Weather timesteps count matches the 3-day heating season (72h)."""
        from thermasim.generation.pipeline import run_generation_pipeline

        result = run_generation_pipeline(minimal_params)
        # 3 days × 24h = 72 timesteps
        assert len(result["weather"]["timesteps"]) == 72

    def test_demand_length_matches_weather(self, minimal_params):
        """Demand has same number of timesteps as weather."""
        from thermasim.generation.pipeline import run_generation_pipeline

        result = run_generation_pipeline(minimal_params)
        assert len(result["demand"]["demand"]) == len(result["weather"]["timesteps"])

    def test_electricity_length_matches_weather(self, minimal_params):
        """Electricity price curve has same length as weather timesteps."""
        from thermasim.generation.pipeline import run_generation_pipeline

        result = run_generation_pipeline(minimal_params)
        assert len(result["electricity"]["prices"]) == len(result["weather"]["timesteps"])

    def test_demand_zones_match_scenario(self, minimal_params):
        """Demand zone_ids match scenario zones."""
        from thermasim.generation.pipeline import run_generation_pipeline

        result = run_generation_pipeline(minimal_params)
        scenario_zone_ids = [z.id for z in result["scenario"].spatial.zones]
        assert result["demand"]["zone_ids"] == scenario_zone_ids

    def test_end_to_end_performance(self, minimal_params):
        """3 zones x 72h completes in < 5 seconds."""
        from thermasim.generation.pipeline import run_generation_pipeline

        t0 = time.perf_counter()
        result = run_generation_pipeline(minimal_params)
        elapsed = time.perf_counter() - t0

        assert elapsed < 5.0, f"Took {elapsed:.3f}s, expected < 5.0s"
        assert len(result["demand"]["demand"]) == 72
        assert len(result["demand"]["zone_ids"]) == 3

    def test_reproducibility(self, minimal_params):
        """Same params produce identical output."""
        from thermasim.generation.pipeline import run_generation_pipeline

        r1 = run_generation_pipeline(minimal_params)
        r2 = run_generation_pipeline(minimal_params)

        assert r1["scenario"].model_dump() == r2["scenario"].model_dump()
        assert r1["weather"] == r2["weather"]
        assert r1["demand"] == r2["demand"]
        assert r1["electricity"] == r2["electricity"]

    def test_electricity_has_peak_valley_variation(self, minimal_params):
        """Electricity price shows peak/valley variation."""
        from thermasim.generation.pipeline import run_generation_pipeline

        result = run_generation_pipeline(minimal_params)
        prices = result["electricity"]["prices"]
        assert max(prices) > min(prices), (
            "Expected peak/valley variation in pipeline electricity prices"
        )
