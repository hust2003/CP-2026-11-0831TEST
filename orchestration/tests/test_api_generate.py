"""POST /scenario/generate 端点的测试。

覆盖成功生成、验证错误，以及端到端 ScenarioModel 往返。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from contracts.scenario import ScenarioModel
from orchestration.api.main import app

client = TestClient(app)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def valid_payload() -> dict:
    """Minimal valid payload with 3 zones x 3 days for fast execution (<5 s)."""
    return {
        "city": {"name": "Beijing", "lat": 39.9, "lng": 116.4},
        "zones": [
            {
                "name": "Zone A",
                "building_mix": {"residential_heavy": 0.5, "commercial": 0.5},
                "population_density": 1000.0,
            },
            {
                "name": "Zone B",
                "building_mix": {"residential_light": 0.6, "commercial": 0.4},
                "population_density": 800.0,
            },
            {
                "name": "Zone C",
                "building_mix": {"industrial": 0.7, "commercial": 0.3},
                "population_density": 500.0,
            },
        ],
        "temporal": {
            "heating_season_start": "11-01",
            "heating_season_end": "11-03",
            "time_resolution_h": 1,
        },
        "energy": {
            "carbon_price": 50.0,
            "electricity_price": 650.0,
            "fuel_prices": {
                "natural_gas_CNY_per_MWh": 300.0,
                "biomass_CNY_per_MWh": 200.0,
                "coal_CNY_per_MWh": 120.0,
            },
        },
        "tech_mix": {
            "source_types": ["coal_chp", "gas_boiler", "air_source_hp"],
            "storage_types": ["water_tank"],
        },
        "network_pipe_density": 1.0,
        "random_seed": 42,
    }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestScenarioGenerateSuccess:
    """Happy-path tests for POST /scenario/generate."""

    def test_returns_200_with_scenario_key(self, valid_payload: dict) -> None:
        """Valid payload returns 200 and response contains 'scenario'."""
        response = client.post("/scenario/generate", json=valid_payload)
        assert response.status_code == 200, response.text
        data = response.json()
        assert "scenario" in data

    def test_response_has_all_envelope_keys(self, valid_payload: dict) -> None:
        """Response includes all four GeneratedScenario envelope keys."""
        response = client.post("/scenario/generate", json=valid_payload)
        assert response.status_code == 200
        data = response.json()
        for key in ("scenario", "weather", "demand", "electricity"):
            assert key in data, f"missing key '{key}'"

    def test_scenario_passes_model_validate(self, valid_payload: dict) -> None:
        """Generated scenario dict passes ScenarioModel.model_validate()."""
        response = client.post("/scenario/generate", json=valid_payload)
        assert response.status_code == 200
        data = response.json()
        scenario = ScenarioModel.model_validate(data["scenario"])
        assert scenario.meta.id is not None

    def test_weather_profile_shape(self, valid_payload: dict) -> None:
        """Weather profile arrays match expected timestep count."""
        response = client.post("/scenario/generate", json=valid_payload)
        assert response.status_code == 200
        weather = response.json()["weather"]
        # 3 days (Nov 1-3) inclusive = 72 hours
        assert len(weather["timesteps"]) == 72
        assert len(weather["TAmbient"]) == 72
        assert len(weather["GHI"]) == 72

    def test_demand_profile_shape(self, valid_payload: dict) -> None:
        """Demand profile has correct dimensions [T, Z]."""
        response = client.post("/scenario/generate", json=valid_payload)
        assert response.status_code == 200
        demand = response.json()["demand"]
        assert len(demand["zoneIds"]) == 3
        assert len(demand["timesteps"]) == 72
        assert len(demand["demand"]) == 72  # T rows
        assert all(len(row) == 3 for row in demand["demand"])  # Z columns per row

    def test_electricity_price_shape(self, valid_payload: dict) -> None:
        """Electricity price curve has correct length."""
        response = client.post("/scenario/generate", json=valid_payload)
        assert response.status_code == 200
        electricity = response.json()["electricity"]
        assert len(electricity["prices"]) == 72


class TestScenarioGenerateValidation:
    """Validation error tests for POST /scenario/generate."""

    def test_200_on_empty_payload_due_to_defaults(self) -> None:
        """Empty payload returns 200 because all GenerationParams fields have defaults."""
        response = client.post("/scenario/generate", json={})
        # With defaults: CitySpec(name="Beijing", lat=39.9, lng=116.4),
        # zones=[], temporal defaults to 11-01..03-31 (long), tech_mix empty.
        # Should still succeed because 0 zones + defaults produce a valid scenario.
        assert response.status_code == 200
        data = response.json()
        assert "scenario" in data

    def test_422_on_invalid_city_lat(self) -> None:
        """Latitude out of range returns 422."""
        payload = {
            "city": {"name": "Test", "lat": 999.0, "lng": 116.4},
        }
        response = client.post("/scenario/generate", json=payload)
        assert response.status_code == 422

    def test_422_on_invalid_tech_mix_type(self) -> None:
        """source_types as string (not list) returns 422."""
        payload = {
            "city": {"name": "Test", "lat": 39.9, "lng": 116.4},
            "tech_mix": {"source_types": "not_a_list", "storage_types": []},
        }
        response = client.post("/scenario/generate", json=payload)
        assert response.status_code == 422

    def test_422_on_negative_pipe_density(self) -> None:
        """Negative network_pipe_density returns 422."""
        payload = {
            "city": {"name": "Test", "lat": 39.9, "lng": 116.4},
            "network_pipe_density": -1.0,
        }
        response = client.post("/scenario/generate", json=payload)
        assert response.status_code == 422

    def test_422_on_invalid_heating_season_date_format(self) -> None:
        """Invalid date format for heating_season_start returns 422."""
        payload = {
            "city": {"name": "Test", "lat": 39.9, "lng": 116.4},
            "temporal": {
                "heating_season_start": "2025-11-01",  # wrong format
                "heating_season_end": "03-31",
            },
        }
        response = client.post("/scenario/generate", json=payload)
        assert response.status_code == 422


class TestScenarioGenerateDefaults:
    """Tests exercising default values in GenerationParams."""

    def test_minimal_payload_works(self) -> None:
        """Paylod with only city (required) and short temporal succeeds."""
        payload = {
            "city": {"name": "Harbin", "lat": 45.8, "lng": 126.5},
            "temporal": {"heating_season_start": "11-01", "heating_season_end": "11-01"},
        }
        response = client.post("/scenario/generate", json=payload)
        assert response.status_code == 200
        data = response.json()
        assert "scenario" in data

    def test_reproducibility_with_seed(self) -> None:
        """Same seed produces identical scenario meta.id."""
        payload = {
            "city": {"name": "Shenyang", "lat": 41.8, "lng": 123.4},
            "temporal": {"heating_season_start": "11-01", "heating_season_end": "11-01"},
            "random_seed": 123,
        }
        r1 = client.post("/scenario/generate", json=payload).json()
        r2 = client.post("/scenario/generate", json=payload).json()
        assert r1["scenario"]["meta"]["id"] == r2["scenario"]["meta"]["id"]


def test_default_pipeline_carbon_price_matches_schemas() -> None:
    """server 兜底场景碳价应与 schemas.EnergySpec 默认一致（0.0）。

    三处默认（server.py / schemas.py / generation/scenario.py）必须统一，
    否则同一服务不同入口生成的经济参数互相矛盾。
    """
    from orchestration.api.schemas import EnergySpec
    from orchestration.backends.thermasim import _default_pipeline_params

    params = _default_pipeline_params()
    economic = params["economic"]
    assert economic["carbon_price_CNY_per_tCO2"] == EnergySpec().carbon_price
