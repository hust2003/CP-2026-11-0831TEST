"""Integration test: full procedural city → compose_city pipeline."""

from __future__ import annotations

import json

import numpy as np
import pytest

from composer.procedural_city import ProceduralCityConfig, generate_procedural_city


def test_full_pipeline_runs_all_stages() -> None:
    """Smoke test: all 6 stages run without error."""
    config = ProceduralCityConfig(
        city="proc-test",
        province="测试省",
        climate_zone="2",
        center_lon=108.94,
        center_lat=34.26,
        seed=42,
        n_buildings=200,
        radius_km=3.0,
        n_clusters=3,
        cluster_std_km=0.8,
        road_grid_spacing_m=200,
        building_type_mix={
            "residential": 0.65,
            "commercial": 0.2,
            "public": 0.1,
            "industrial": 0.05,
        },
        population_total=100_000,
        heating_area_10k_m2=500,
        grid_shape=(128, 128),
        resolution_m=50.0,
        n_droplets=5000,
        min_elevation_m=20.0,
        max_elevation_m=150.0,
        sleuth_n_years=0,
    )

    data = generate_procedural_city(config, verbose=False)

    # Terrain fields
    assert data.heightmap.shape == (128, 128)
    assert data.slope_map.shape == (128, 128)
    assert data.river_mask.shape == (128, 128)
    assert data.buildability.shape == (128, 128)
    assert data.land_use_raster.shape == (128, 128)

    # Roads + parcels
    assert len(data.road_segments) > 0
    assert len(data.parcels) > 0

    # Buildings
    assert len(data.buildings_raw) > 0
    required_cols = {
        "building_id",
        "building_type",
        "geometry",
        "centroid_lon",
        "centroid_lat",
        "footprint_area_m2",
        "building",
    }
    assert required_cols.issubset(set(data.buildings_raw.columns))

    # Determinism
    data2 = generate_procedural_city(config, verbose=False)
    np.testing.assert_array_equal(data.heightmap, data2.heightmap)


def test_buildings_raw_schema_compatible_with_building_factory() -> None:
    """Verify buildings_raw schema matches building_factory expectations."""
    config = ProceduralCityConfig(
        city="schema-test",
        province="测试省",
        climate_zone="2",
        center_lon=108.94,
        center_lat=34.26,
        seed=99,
        n_buildings=100,
        radius_km=3.0,
        n_clusters=3,
        cluster_std_km=0.8,
        road_grid_spacing_m=200,
        building_type_mix={
            "residential": 0.65,
            "commercial": 0.2,
            "public": 0.1,
            "industrial": 0.05,
        },
        population_total=100_000,
        heating_area_10k_m2=500,
        grid_shape=(128, 128),
        resolution_m=50.0,
        n_droplets=5000,
        min_elevation_m=20.0,
        max_elevation_m=150.0,
        sleuth_n_years=0,
    )

    data = generate_procedural_city(config, verbose=False)

    # building_type must be string (pandas stores as object dtype)
    assert isinstance(data.buildings_raw["building_type"].iloc[0], str)
    assert data.buildings_raw["building_type"].iloc[0] in {
        "residential", "commercial", "industrial", "public",
    }

    # building must be True
    assert data.buildings_raw["building"].all()

    # footprint_area_m2 must be positive
    assert (data.buildings_raw["footprint_area_m2"] > 0).all()


def test_procedural_city_data_is_virtual_city_data_subclass() -> None:
    """ProceduralCityData must be usable as VirtualCityData."""
    from composer.virtual_city import VirtualCityData

    config = ProceduralCityConfig(
        city="compat-test",
        province="测试省",
        climate_zone="2",
        center_lon=108.94,
        center_lat=34.26,
        seed=7,
        n_buildings=50,
        radius_km=2.0,
        n_clusters=2,
        cluster_std_km=0.5,
        road_grid_spacing_m=200,
        building_type_mix={"residential": 0.65, "commercial": 0.2, "public": 0.1, "industrial": 0.05},
        population_total=50_000,
        heating_area_10k_m2=200,
        grid_shape=(64, 64),
        resolution_m=50.0,
        n_droplets=2000,
        min_elevation_m=20.0,
        max_elevation_m=100.0,
        sleuth_n_years=0,
    )

    data = generate_procedural_city(config, verbose=False)

    # isinstance check
    assert isinstance(data, VirtualCityData)

    # VirtualCityData fields accessible
    assert hasattr(data, "buildings_raw")
    assert hasattr(data, "roads")
    assert hasattr(data, "landuse")
    assert hasattr(data, "demographics")
    assert hasattr(data, "weather")
    assert hasattr(data, "using_gba")
    assert hasattr(data, "pre_sampled_types")
    assert hasattr(data, "center_lons")
    assert hasattr(data, "center_lats")
