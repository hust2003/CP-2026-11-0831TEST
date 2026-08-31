"""Tests for composer/virtual_city.py — virtual city generator."""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import pytest
import yaml
from shapely.geometry import LineString, Polygon

from composer.virtual_city import (
    VirtualCityConfig,
    _synthesize_weather,
    generate_virtual_city,
    load_virtual_config,
)

# ============================================================================
# Helpers
# ============================================================================


def _make_config(
    tmp_path: Path,
    *,
    seed: int = 42,
    preset: str = "tiny",
    climate_zone: str = "2",
    overrides: dict | None = None,
) -> Path:
    """Write a minimal virtual-city YAML config and return its path."""
    overrides = overrides or {}
    override_lines = "\n".join(f"  {k}: {v}" for k, v in overrides.items())
    override_block = f"\n{override_lines}" if override_lines else ""
    yaml_content = f"""city: "test-virtual"
province: "陕西省"
climate_zone: "{climate_zone}"
center: {{lon: 108.94, lat: 34.26}}
seed: {seed}

scale:
  preset: {preset}{override_block}

layout:
  cluster_std_km: 0.8
  road_grid_spacing_m: 200
  building_type_mix:
    residential: 0.65
    commercial: 0.20
    public: 0.10
    industrial: 0.05

demographics:
  population_total: 50000
  heating_area_10k_m2: 1200
  heating_area_residential_10k_m2: 900
  heating_area_public_10k_m2: 300
"""
    yaml_path = tmp_path / "test_virtual.yaml"
    yaml_path.write_text(yaml_content, encoding="utf-8")
    return yaml_path


# ============================================================================
# Tests
# ============================================================================


class TestLoadVirtualConfig:
    def test_load_virtual_config(self, tmp_path: Path) -> None:
        """Parse YAML, check types, check sampled values in range."""
        yaml_path = _make_config(tmp_path, preset="tiny")
        config = load_virtual_config(yaml_path)

        assert isinstance(config, VirtualCityConfig)
        assert config.city == "test-virtual"
        assert config.province == "陕西省"
        assert config.climate_zone == "2"
        assert config.center_lon == 108.94
        assert config.center_lat == 34.26
        assert config.seed == 42

        # Sampled values should be within tiny preset ranges
        assert 500 <= config.n_buildings <= 1500
        assert 2 <= config.n_clusters <= 4
        assert 1.0 <= config.radius_km <= 3.0
        assert 30000 <= config.population_total <= 100000

        # Layout params
        assert config.cluster_std_km == 0.8
        assert config.road_grid_spacing_m == 200
        assert "residential" in config.building_type_mix
        assert abs(sum(config.building_type_mix.values()) - 1.0) < 0.01

    def test_load_virtual_config_with_overrides(self, tmp_path: Path) -> None:
        """Overrides should override sampled values."""
        yaml_path = _make_config(tmp_path, preset="tiny", overrides={"n_buildings": 500})
        config = load_virtual_config(yaml_path)
        assert config.n_buildings == 500.0

    def test_load_virtual_config_unknown_preset(self, tmp_path: Path) -> None:
        """Unknown preset should raise ValueError."""
        yaml_path = _make_config(tmp_path, preset="nonexistent")
        with pytest.raises(ValueError, match="Unknown scale preset"):
            load_virtual_config(yaml_path)


class TestNeymanThomasBasic:
    def test_neyman_thomas_basic(self, tmp_path: Path) -> None:
        """500 buildings, correct count, Polygon geometry, type mix ~ target."""
        yaml_path = _make_config(
            tmp_path,
            preset="tiny",
            overrides={"n_buildings": 500, "n_clusters": 3},
        )
        config = load_virtual_config(yaml_path)
        rng = np.random.default_rng(42)
        data = generate_virtual_city(config, rng)

        # Correct count
        assert len(data.buildings_raw) == 500

        # Polygon geometry
        assert all(
            isinstance(g, Polygon) for g in data.buildings_raw.geometry
        )

        # Type mix roughly matches target (within tolerance for randomness)
        type_counts = data.buildings_raw["building_type"].value_counts(normalize=True)
        assert type_counts.get("residential", 0) > 0.55  # target 0.65
        assert type_counts.get("commercial", 0) > 0.12   # target 0.20

        # Footprint areas are positive
        assert (data.buildings_raw["footprint_area_m2"] > 0).all()

        # CRS is EPSG:4326
        assert data.buildings_raw.crs is not None
        assert data.buildings_raw.crs.to_epsg() == 4326


class TestNeymanThomasReproducible:
    def test_neyman_thomas_reproducible(self, tmp_path: Path) -> None:
        """Same seed -> identical output."""
        yaml_path = _make_config(
            tmp_path,
            seed=123,
            preset="tiny",
            overrides={"n_buildings": 200},
        )
        config = load_virtual_config(yaml_path)

        rng1 = np.random.default_rng(123)
        data1 = generate_virtual_city(config, rng1)

        rng2 = np.random.default_rng(123)
        data2 = generate_virtual_city(config, rng2)

        # Same building count
        assert len(data1.buildings_raw) == len(data2.buildings_raw)

        # Same coordinates
        np.testing.assert_array_almost_equal(
            data1.buildings_raw["centroid_lon"].to_numpy(),
            data2.buildings_raw["centroid_lon"].to_numpy(),
        )
        np.testing.assert_array_almost_equal(
            data1.buildings_raw["centroid_lat"].to_numpy(),
            data2.buildings_raw["centroid_lat"].to_numpy(),
        )

        # Same building types
        assert (
            data1.buildings_raw["building_type"].to_list()
            == data2.buildings_raw["building_type"].to_list()
        )


class TestRoadNetworkConnectivity:
    def test_road_network_connectivity(self, tmp_path: Path) -> None:
        """Roads exist, LineString, positive length."""
        yaml_path = _make_config(
            tmp_path,
            preset="tiny",
            overrides={"n_buildings": 500},
        )
        config = load_virtual_config(yaml_path)
        data = generate_virtual_city(config)

        # Roads exist
        assert len(data.roads) > 0

        # LineString geometry
        assert all(isinstance(g, LineString) for g in data.roads.geometry)

        # Positive length
        assert (data.roads["length_m"] > 0).all()

        # Highway column present
        assert "highway" in data.roads.columns
        assert set(data.roads["highway"].unique()).issubset(
            {"primary", "secondary", "residential"}
        )


class TestLanduseGeneration:
    def test_landuse_generation(self, tmp_path: Path) -> None:
        """Polygons exist, landuse column present."""
        yaml_path = _make_config(
            tmp_path,
            preset="tiny",
            overrides={"n_buildings": 500},
        )
        config = load_virtual_config(yaml_path)
        data = generate_virtual_city(config)

        # Polygons exist
        assert len(data.landuse) > 0

        # All geometries are polygons
        assert all(
            g.geom_type in ("Polygon", "MultiPolygon")
            for g in data.landuse.geometry
        )

        # landuse column present
        assert "landuse" in data.landuse.columns
        assert set(data.landuse["landuse"].unique()).issubset(
            {"residential", "commercial", "industrial"}
        )


class TestDemographicsNoInfill:
    def test_demographics_no_infill(self, tmp_path: Path) -> None:
        """built_up_area_km2 is None."""
        yaml_path = _make_config(tmp_path)
        config = load_virtual_config(yaml_path)
        data = generate_virtual_city(config)

        # CRITICAL: built_up_area_km2 must be None to disable SYNTHETIC_INFILL
        assert data.demographics.built_up_area_km2 is None

        # Other fields populated
        assert data.demographics.city == "test-virtual"
        assert data.demographics.province == "陕西省"
        assert data.demographics.heating_area_10k_m2 == 1200
        assert data.demographics.heating_area_residential_10k_m2 == 900
        assert data.demographics.heating_area_public_10k_m2 == 300

    def test_demographics_public_computed(self, tmp_path: Path) -> None:
        """If heating_area_public is None but total+residential given, compute public."""
        yaml_content = """city: "test-virtual"
province: "陕西省"
climate_zone: "2"
center: {lon: 108.94, lat: 34.26}
seed: 42

scale:
  preset: tiny
  n_buildings: 100

layout:
  cluster_std_km: 0.8
  road_grid_spacing_m: 200
  building_type_mix:
    residential: 0.65
    commercial: 0.20
    public: 0.10
    industrial: 0.05

demographics:
  population_total: 50000
  heating_area_10k_m2: 1200
  heating_area_residential_10k_m2: 900
"""
        yaml_path = tmp_path / "test_virtual.yaml"
        yaml_path.write_text(yaml_content, encoding="utf-8")
        config = load_virtual_config(yaml_path)
        data = generate_virtual_city(config)

        assert data.demographics.heating_area_public_10k_m2 == 300.0


class TestWeatherAllClimateZones:
    def test_weather_all_climate_zones(self, tmp_path: Path) -> None:
        """All 5 zones produce valid MonthlyNormals, design temps < 10°C."""
        for zone in ["1", "2", "3", "4", "5", "6", "7"]:
            yaml_path = _make_config(tmp_path, climate_zone=zone)
            config = load_virtual_config(yaml_path)
            data = generate_virtual_city(config)

            # Valid MonthlyNormals
            normals = data.weather.monthly_normals
            assert len(normals.temperature_day_avg) == 12
            assert len(normals.humidity_avg) == 12

            # Design temps should be reasonable for winter (< 15°C even for mild zones)
            assert data.weather.outdoor_design.temper_win_air_ct_48h < 15.0
            assert data.weather.outdoor_design.temper_win_air_ct_24h < 15.0

            # 48h design temp should be colder than 24h (longer non-guarantee period)
            assert (
                data.weather.outdoor_design.temper_win_air_ct_48h
                < data.weather.outdoor_design.temper_win_air_ct_24h
            )

            # Design temps should be derived from January average
            jan_avg = normals.temperature_day_avg[0]
            assert (
                data.weather.outdoor_design.temper_win_air_ct_48h
                == pytest.approx(jan_avg - 5.0)
            )
            assert (
                data.weather.outdoor_design.temper_win_air_ct_24h
                == pytest.approx(jan_avg - 3.0)
            )

            # typical_year_288h is None
            assert data.weather.typical_year_288h is None

            # Station name reflects virtual origin
            assert "Virtual" in data.weather.station_name
            assert data.weather.distance_km == 0.0


class TestWeatherInvalidClimateZone:
    def test_weather_invalid_climate_zone(self) -> None:
        """Unknown climate zone raises ValueError."""
        config = VirtualCityConfig(
            city="test",
            province="",
            climate_zone="9",
            center_lon=108.94,
            center_lat=34.26,
            seed=42,
            n_buildings=10,
            n_clusters=1,
            radius_km=1.0,
            cluster_std_km=0.8,
            road_grid_spacing_m=200.0,
            building_type_mix={"residential": 1.0},
            population_total=10000,
        )
        with pytest.raises((ValueError, KeyError)):
            _synthesize_weather(config)


class TestGenerateVirtualCity:
    def test_generate_virtual_city(self, tmp_path: Path) -> None:
        """Orchestration produces complete VirtualCityData."""
        yaml_path = _make_config(
            tmp_path,
            preset="tiny",
            overrides={"n_buildings": 500, "n_clusters": 3},
        )
        config = load_virtual_config(yaml_path)
        data = generate_virtual_city(config)

        # All components present
        assert isinstance(data.buildings_raw, gpd.GeoDataFrame)
        assert isinstance(data.roads, gpd.GeoDataFrame)
        assert isinstance(data.landuse, gpd.GeoDataFrame)
        assert data.demographics is not None
        assert data.weather is not None

        # using_gba is True (virtual cities disable synthetic infill like GBA)
        assert data.using_gba is True

        # Buildings have required columns
        required_cols = {
            "building_id", "building_type", "centroid_lon",
            "centroid_lat", "footprint_area_m2", "building",
        }
        assert required_cols.issubset(set(data.buildings_raw.columns))

        # Roads have required columns
        assert {"road_id", "highway", "length_m"}.issubset(set(data.roads.columns))

        # Landuse has required columns
        assert {"landuse_id", "landuse"}.issubset(set(data.landuse.columns))

        # All GeoDataFrames have CRS
        assert data.buildings_raw.crs is not None
        assert data.roads.crs is not None
        assert data.landuse.crs is not None


def test_compose_virtual_tiny(tmp_path: Path) -> None:
    """End-to-end: generate a tiny virtual city and verify output files."""
    import json

    config_dict = {
        "city": "test-virtual-tiny",
        "province": "陕西省",
        "climate_zone": "2",
        "center": {"lon": 108.94, "lat": 34.26},
        "seed": 42,
        "scale": {"preset": "tiny", "n_buildings": 100},
        "layout": {
            "cluster_std_km": 0.5,
            "road_grid_spacing_m": 150,
            "building_type_mix": {
                "residential": 0.65,
                "commercial": 0.20,
                "public": 0.10,
                "industrial": 0.05,
            },
        },
        "demographics": {
            "population_total": 50000,
            "heating_area_10k_m2": 200,
            "heating_area_residential_10k_m2": 150,
            "heating_area_public_10k_m2": 50,
        },
    }
    config_path = tmp_path / "test-virtual.yaml"
    config_path.write_text(yaml.dump(config_dict))

    out_dir = tmp_path / "output"
    out_dir.mkdir()

    from composer.virtual_city import compose_virtual_city

    compose_virtual_city(
        str(config_path), seed=42, out_dir=str(out_dir)
    )

    # Output files exist
    city_dir = out_dir / "test-virtual-tiny"
    assert (city_dir / "test-virtual-tiny.gpkg").exists()
    assert (city_dir / "test-virtual-tiny_meta.json").exists()

    # Meta JSON is valid and has correct building count
    meta = json.loads((city_dir / "test-virtual-tiny_meta.json").read_text())
    assert meta["n_buildings"] == 100
    # Population is sampled from preset range and stored in demographics
    assert meta["demographics"]["population_total"] > 0

    # GPKG has buildings layer with correct count
    import geopandas as gpd

    bld = gpd.read_file(city_dir / "test-virtual-tiny.gpkg", layer="buildings")
    assert len(bld) == 100


def test_compose_virtual_scale_sweep(tmp_path: Path) -> None:
    """Building counts increase monotonically from tiny to medium."""
    from composer.virtual_city import generate_virtual_city, load_virtual_config

    presets = ["tiny", "small", "medium"]
    counts: list[int] = []

    for preset in presets:
        config_dict = {
            "city": f"test-{preset}",
            "province": "陕西省",
            "climate_zone": "2",
            "center": {"lon": 108.94, "lat": 34.26},
            "seed": 42,
            "scale": {"preset": preset},
            "layout": {
                "cluster_std_km": 0.8,
                "road_grid_spacing_m": 200,
                "building_type_mix": {
                    "residential": 0.65,
                    "commercial": 0.20,
                    "public": 0.10,
                    "industrial": 0.05,
                },
            },
            "demographics": {
                "population_total": 100000,
                "heating_area_10k_m2": 500,
                "heating_area_residential_10k_m2": 400,
                "heating_area_public_10k_m2": 100,
            },
        }
        config_path = tmp_path / f"{preset}.yaml"
        config_path.write_text(yaml.dump(config_dict))
        config = load_virtual_config(str(config_path))
        data = generate_virtual_city(config)
        counts.append(len(data.buildings_raw))

    # Each preset should produce more buildings than the previous
    assert counts[0] < counts[1] < counts[2], f"Counts not monotonic: {counts}"
