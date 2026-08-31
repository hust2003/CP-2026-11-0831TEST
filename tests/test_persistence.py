"""thermanexus.data.persistence — 数据持久化与缓存管理测试。"""

from __future__ import annotations

import tempfile
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from thermanexus.data.persistence import (
    clear_all_cache,
    clear_scenario_cache,
    list_cached_scenarios,
    load_clusters_cache,
    load_demand_cache,
    load_weather_cache,
    pipeline_hash,
    save_clusters,
    save_demand,
    save_model_input,
    save_weather,
)
from thermanexus.data.weather import WeatherData


@pytest.fixture
def tmp_cache_dir():
    """Temporary cache directory, cleaned up after test."""
    with tempfile.TemporaryDirectory() as td:
        yield Path(td)


@pytest.fixture
def sample_weather():
    return WeatherData(
        timestamps=[datetime(2024, 1, 1, i) for i in range(24)],
        T_out=np.random.default_rng(42).random(24) * 20 - 5,
        GHI=np.random.default_rng(42).random(24) * 500,
        DNI=None,
        DHI=None,
        relative_humidity=np.full(24, 60.0),
        wind_speed=np.full(24, 3.0),
        ground_temp=np.full(24, 10.0),
    )


# =============================================================================
# Weather cache
# =============================================================================


class TestWeatherCache:
    def test_save_and_load(self, tmp_cache_dir, sample_weather):
        saved = save_weather(
            sample_weather, "test_city",
            lat=39.9, lon=116.4, year=2024,
            season_start="10-15", season_end="04-15",
            base_dir=tmp_cache_dir,
        )
        assert saved.exists()
        loaded = load_weather_cache(
            "test_city", lat=39.9, lon=116.4, year=2024,
            season_start="10-15", season_end="04-15",
            base_dir=tmp_cache_dir,
        )
        assert loaded is not None
        np.testing.assert_array_equal(sample_weather.T_out, loaded.T_out)
        np.testing.assert_array_equal(sample_weather.GHI, loaded.GHI)

    def test_miss_on_different_params(self, tmp_cache_dir, sample_weather):
        save_weather(
            sample_weather, "test_city",
            lat=39.9, lon=116.4, year=2024,
            season_start="10-15", season_end="04-15",
            base_dir=tmp_cache_dir,
        )
        # Different year → miss
        assert load_weather_cache(
            "test_city", lat=39.9, lon=116.4, year=2023,
            season_start="10-15", season_end="04-15",
            base_dir=tmp_cache_dir,
        ) is None
        # Different lat → miss
        assert load_weather_cache(
            "test_city", lat=40.0, lon=116.4, year=2024,
            season_start="10-15", season_end="04-15",
            base_dir=tmp_cache_dir,
        ) is None

    def test_miss_on_no_cache(self, tmp_cache_dir):
        assert load_weather_cache(
            "nonexistent", lat=0, lon=0, year=2024,
            season_start="10-15", season_end="04-15",
            base_dir=tmp_cache_dir,
        ) is None


# =============================================================================
# Demand cache
# =============================================================================


class TestDemandCache:
    def test_save_and_load(self, tmp_cache_dir):
        demand = {(0, "z1"): 100.0, (1, "z1"): 110.0, (0, "z2"): 50.0, (1, "z2"): 55.0}
        saved = save_demand(demand, ["z1", "z2"], "test_city", base_dir=tmp_cache_dir)
        assert saved.exists()
        loaded = load_demand_cache("test_city", ["z1", "z2"], base_dir=tmp_cache_dir)
        assert loaded is not None
        for k in demand:
            assert abs(demand[k] - loaded[k]) < 0.001

    def test_miss_on_zone_mismatch(self, tmp_cache_dir):
        demand = {(0, "z1"): 100.0}
        save_demand(demand, ["z1"], "test_city", base_dir=tmp_cache_dir)
        # Different zone order → miss
        assert load_demand_cache("test_city", ["z2"], base_dir=tmp_cache_dir) is None

    def test_with_n_clusters(self, tmp_cache_dir):
        demand = {(0, "z1"): 100.0}
        save_demand(demand, ["z1"], "test_city", n_clusters=12, base_dir=tmp_cache_dir)
        loaded = load_demand_cache("test_city", ["z1"], n_clusters=12, base_dir=tmp_cache_dir)
        assert loaded is not None
        # Different n_clusters → miss
        assert load_demand_cache("test_city", ["z1"], n_clusters=6, base_dir=tmp_cache_dir) is None


# =============================================================================
# Clusters cache
# =============================================================================


class TestClustersCache:
    def test_save_and_load(self, tmp_cache_dir):
        medoids = [3, 7, 12]
        weights = [0.4, 0.35, 0.25]
        saved = save_clusters(medoids, weights, "test_city", n_clusters=3, base_dir=tmp_cache_dir)
        assert saved.exists()
        loaded = load_clusters_cache("test_city", n_clusters=3, base_dir=tmp_cache_dir)
        assert loaded is not None
        assert loaded[0] == medoids
        assert loaded[1] == weights

    def test_miss_on_different_k(self, tmp_cache_dir):
        save_clusters([1, 2], [0.5, 0.5], "test_city", n_clusters=2, base_dir=tmp_cache_dir)
        assert load_clusters_cache("test_city", n_clusters=3, base_dir=tmp_cache_dir) is None


# =============================================================================
# Pipeline hash
# =============================================================================


class TestPipelineHash:
    def test_deterministic(self):
        h1 = pipeline_hash("test", 39.9, 116.4, 2024, "10-15", "04-15", ["z1", "z2"])
        h2 = pipeline_hash("test", 39.9, 116.4, 2024, "10-15", "04-15", ["z1", "z2"])
        assert h1 == h2

    def test_different_inputs_different_hash(self):
        h1 = pipeline_hash("test", 39.9, 116.4, 2024, "10-15", "04-15", ["z1"])
        h2 = pipeline_hash("test", 39.9, 116.4, 2024, "10-15", "04-15", ["z2"])
        assert h1 != h2

    def test_with_n_clusters_and_prices(self):
        h = pipeline_hash(
            "test", 39.9, 116.4, 2024, "10-15", "04-15",
            ["z1"], n_clusters=12, electricity_price_profile=[300.0, 400.0],
        )
        assert len(h) == 12


# =============================================================================
# Cache management
# =============================================================================


class TestCacheManagement:
    def test_clear_scenario(self, tmp_cache_dir):
        save_demand({(0, "z1"): 100.0}, ["z1"], "test_city", base_dir=tmp_cache_dir)
        assert clear_scenario_cache("test_city", base_dir=tmp_cache_dir)
        assert not (tmp_cache_dir / "test_city").exists()

    def test_clear_nonexistent(self, tmp_cache_dir):
        assert not clear_scenario_cache("nonexistent", base_dir=tmp_cache_dir)

    def test_clear_all(self, tmp_cache_dir):
        save_demand({(0, "z1"): 100.0}, ["z1"], "city_a", base_dir=tmp_cache_dir)
        save_demand({(0, "z1"): 200.0}, ["z1"], "city_b", base_dir=tmp_cache_dir)
        assert clear_all_cache(base_dir=tmp_cache_dir) == 2
        # Cache is cleared but empty scenario dirs may remain
        for d in tmp_cache_dir.iterdir():
            assert d.is_dir()
            assert not any(d.iterdir())  # cache/ removed, dir empty

    def test_list_cached(self, tmp_cache_dir):
        save_demand({(0, "z1"): 100.0}, ["z1"], "city_a", base_dir=tmp_cache_dir)
        save_demand({(0, "z1"): 200.0}, ["z1"], "city_b", base_dir=tmp_cache_dir)
        scenarios = list_cached_scenarios(base_dir=tmp_cache_dir)
        assert "city_a" in scenarios
        assert "city_b" in scenarios


# =============================================================================
# ModelInput cache
# =============================================================================


class TestModelInputCache:
    def test_save_model_input(self, tmp_cache_dir):
        from contracts import ModelInput

        mi = ModelInput(
            demand=np.zeros((24, 2)),
            T_ambient=np.zeros(24),
            solar_irradiance=np.zeros(24),
            electricity_price=np.full(24, 300.0),
            zone_ids=["z1", "z2"],
            source_ids=["s1"],
            storage_ids=[],
            timesteps=list(range(24)),
        )
        path = save_model_input(mi, "test_city", suffix="_test", base_dir=tmp_cache_dir)
        assert path.exists()
        # Verify we can load it back
        data = np.load(path)
        assert data["demand"].shape == (24, 2)
