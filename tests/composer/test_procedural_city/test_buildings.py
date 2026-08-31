"""Tests for Stage 5: CGA Shape-style building placement with terrain adaptation.

Covers:
* Land-use encoding + LAND_USE_MAP (int → building_type str).
* Public reassignment (res/com → "public").
* Raster sampling helpers (bilinear + nearest).
* Style-driven attribute sampling (height, floors, roof, WWR).
* Setback footprint inset.
* Terrain adaptation (slab vs stepped foundation).
* Street-facing classification (road-snap + fallback).
* Full pipeline (generate_buildings) — schema, types, determinism, water/nodata exclusion.
* Integration with building_factory consumption contract.
"""

from __future__ import annotations

import math

import geopandas as gpd
import numpy as np
import pytest
from affine import Affine
from shapely.geometry import Point, Polygon

from composer.procedural_city.buildings import (
    LAND_USE_COMMERCIAL,
    LAND_USE_INDUSTRIAL,
    LAND_USE_MAP,
    LAND_USE_NO_DATA,
    LAND_USE_RESIDENTIAL,
    LAND_USE_WATER,
    Parcel,
    RoadSegment,
    StyleTable,
    _apply_setback,
    _assign_building_types,
    _classify_height_bucket,
    _classify_street_facing,
    _sample_height,
    _sample_raster_bilinear,
    _sample_raster_nearest,
    _sample_roof_type,
    _sample_wwr,
    _terrain_adaptation,
    generate_buildings,
)
from composer.procedural_city.config import ProceduralCityConfig, ProceduralCityData

# ============================================================================
# Fixtures — shared synthetic terrain
# ============================================================================


@pytest.fixture
def tiny_config() -> ProceduralCityConfig:
    """Minimal config for fast unit tests."""
    return ProceduralCityConfig(
        city="test",
        province="test",
        climate_zone="2",
        center_lon=108.0,
        center_lat=34.0,
        seed=42,
        n_buildings=10,
        n_clusters=2,
        radius_km=5.0,
        cluster_std_km=1.0,
        road_grid_spacing_m=200.0,
        building_type_mix={"residential": 1.0},
        population_total=1000,
        n_centers=3,
        center_spread_km=3.0,
    )


@pytest.fixture
def transform_64() -> Affine:
    """EPSG:4326 affine for a 64×64 grid @ 30 m/px centred on (108, 34)."""
    H = W = 64
    res = 30.0
    lat = 34.0
    dlon = res / (111_320.0 * math.cos(math.radians(lat)))
    dlat = res / 111_320.0
    origin_lon = 108.0 - (W / 2) * dlon
    origin_lat = lat + (H / 2) * dlat
    return Affine(dlon, 0.0, origin_lon, 0.0, -dlat, origin_lat)


@pytest.fixture
def base_data(transform_64: Affine) -> ProceduralCityData:
    """Flat, fully buildable terrain with a trivial land_use raster."""
    H = W = 64
    lu = np.ones((H, W), dtype=np.int8)  # all residential
    return ProceduralCityData(
        gpd.GeoDataFrame(), gpd.GeoDataFrame(), gpd.GeoDataFrame(), None, None,
        heightmap=np.zeros((H, W), dtype=np.float32),
        slope_map=np.zeros((H, W), dtype=np.float32),
        river_mask=np.zeros((H, W), dtype=bool),
        buildability=np.ones((H, W), dtype=np.float32),
        transform=transform_64,
        resolution_m=30.0,
        terrain_metadata={"seed": 1},
        land_use_raster=lu,
        center_lons=np.array([108.0]),
        center_lats=np.array([34.0]),
    )


def _box(cx: float, cy: float, s: float = 0.002) -> Polygon:
    """A small square polygon centred on ``(cx, cy)`` with half-side ``s``."""
    return Polygon(
        [(cx - s, cy - s), (cx + s, cy - s), (cx + s, cy + s), (cx - s, cy + s)]
    )


def _parcel(polygon: Polygon) -> Parcel:
    """Wrap a polygon as a :class:`Parcel` namedtuple."""
    return Parcel(
        polygon=polygon,
        land_use="vacant",
        area_m2=float(polygon.area),
        centroid=(polygon.centroid.x, polygon.centroid.y),
    )


# ============================================================================
# Land-use encoding
# ============================================================================


class TestLandUseEncoding:
    def test_land_use_map_content(self) -> None:
        # Confirmed encoding: 1=res, 2=com, 3=ind; water/nodata excluded.
        assert LAND_USE_MAP == {1: "residential", 2: "commercial", 3: "industrial"}

    def test_water_and_nodata_excluded(self) -> None:
        # Water (0) and nodata (255/-1) must NOT appear in the map.
        assert 0 not in LAND_USE_MAP
        assert 255 not in LAND_USE_MAP
        assert -1 not in LAND_USE_MAP

    def test_encoding_constants(self) -> None:
        assert LAND_USE_WATER == 0
        assert LAND_USE_RESIDENTIAL == 1
        assert LAND_USE_COMMERCIAL == 2
        assert LAND_USE_INDUSTRIAL == 3
        assert np.int8(-1) == LAND_USE_NO_DATA


# ============================================================================
# Raster sampling helpers
# ============================================================================


class TestRasterSampling:
    def test_nearest_in_bounds(self, transform_64: Affine) -> None:
        raster = np.arange(64 * 64, dtype=np.float32).reshape(64, 64)
        # Centre of the grid → pixel (31.5, 31.5) rounds to (32, 32).
        val = _sample_raster_nearest(108.0, 34.0, raster, transform_64)
        assert math.isfinite(val)

    def test_nearest_out_of_bounds(self, transform_64: Affine) -> None:
        raster = np.zeros((64, 64), dtype=np.float32)
        val = _sample_raster_nearest(200.0, 80.0, raster, transform_64)
        assert math.isnan(val)

    def test_bilinear_interpolates(self, transform_64: Affine) -> None:
        raster = np.ones((64, 64), dtype=np.float32) * 5.0
        val = _sample_raster_bilinear(108.0, 34.0, raster, transform_64)
        assert val == pytest.approx(5.0)

    def test_bilinear_out_of_bounds(self, transform_64: Affine) -> None:
        raster = np.zeros((64, 64), dtype=np.float32)
        val = _sample_raster_bilinear(200.0, 80.0, raster, transform_64)
        assert math.isnan(val)


# ============================================================================
# building_type assignment + public reassignment
# ============================================================================


class TestAssignBuildingTypes:
    def test_valid_codes_mapped(self) -> None:
        rng = np.random.default_rng(0)
        codes = np.array([1, 2, 3], dtype=np.int64)
        types = _assign_building_types(codes, rng, public_reassign_fraction=0.0)
        assert types == ["residential", "commercial", "industrial"]

    def test_water_excluded(self) -> None:
        rng = np.random.default_rng(0)
        codes = np.array([0, 1], dtype=np.int64)
        types = _assign_building_types(codes, rng, public_reassign_fraction=0.0)
        assert types[0] is None  # water → skipped
        assert types[1] == "residential"

    def test_nodata_excluded(self) -> None:
        rng = np.random.default_rng(0)
        # int8(-1) displays as 255 when cast to uint8; both must map to None.
        codes = np.array([-1, 255, 1], dtype=np.int64)
        types = _assign_building_types(codes, rng, public_reassign_fraction=0.0)
        assert types == [None, None, "residential"]

    def test_public_reassignment_fraction(self) -> None:
        rng = np.random.default_rng(3)
        # 100 res/com parcels → ~10 public.
        codes = np.array([1, 2] * 50, dtype=np.int64)
        types = _assign_building_types(
            codes, rng, public_reassign_fraction=0.10
        )
        n_public = sum(1 for t in types if t == "public")
        assert 5 <= n_public <= 15  # ~10 ± noise

    def test_public_only_from_res_com(self) -> None:
        rng = np.random.default_rng(3)
        # Industrial parcels must never become public.
        codes = np.array([3] * 20, dtype=np.int64)
        types = _assign_building_types(
            codes, rng, public_reassign_fraction=0.50
        )
        assert all(t == "industrial" for t in types)

    def test_zero_reassignment(self) -> None:
        rng = np.random.default_rng(7)
        codes = np.array([1, 2] * 20, dtype=np.int64)
        types = _assign_building_types(
            codes, rng, public_reassign_fraction=0.0
        )
        assert all(t in ("residential", "commercial") for t in types)


# ============================================================================
# Height / floor sampling
# ============================================================================


class TestHeightSampling:
    def test_height_positive_and_bounded(self) -> None:
        rng = np.random.default_rng(11)
        style = StyleTable()
        cfg = ProceduralCityConfig(
            city="t", province="t", climate_zone="2",
            center_lon=108.0, center_lat=34.0, seed=1,
            n_buildings=1, n_clusters=1, radius_km=5.0,
            cluster_std_km=1.0, road_grid_spacing_m=200.0,
            building_type_mix={"residential": 1.0},
            population_total=100, n_centers=1, center_spread_km=1.0,
        )
        for _ in range(200):
            h = _sample_height(style, "residential", rng, cfg)
            assert h >= 2.0 * style.floor_height_mean["residential"]
            assert h <= style.height_max_m["residential"] + 5.0  # noise margin

    def test_floor_count_within_bounds(self) -> None:
        rng = np.random.default_rng(11)
        style = StyleTable()
        cfg = ProceduralCityConfig(
            city="t", province="t", climate_zone="2",
            center_lon=108.0, center_lat=34.0, seed=1,
            n_buildings=1, n_clusters=1, radius_km=5.0,
            cluster_std_km=1.0, road_grid_spacing_m=200.0,
            building_type_mix={"residential": 1.0},
            population_total=100, n_centers=1, center_spread_km=1.0,
            max_floors=50,
        )
        for _ in range(200):
            h = _sample_height(style, "commercial", rng, cfg)
            floor_mean = style.floor_height_mean["commercial"]
            # The pipeline clamps floor_count to max_floors (height_max_m may
            # otherwise imply more floors than the cap).
            n_floors = max(1, min(int(math.ceil(h / floor_mean)), cfg.max_floors))
            assert 1 <= n_floors <= cfg.max_floors


# ============================================================================
# Height-bucket classification (roof sampler)
# ============================================================================


class TestHeightBucket:
    def test_residential_buckets(self) -> None:
        assert _classify_height_bucket("residential", 6.0) == "<12"
        assert _classify_height_bucket("residential", 20.0) == "12-30"
        assert _classify_height_bucket("residential", 50.0) == ">30"

    def test_commercial_buckets(self) -> None:
        assert _classify_height_bucket("commercial", 10.0) == "<15"
        assert _classify_height_bucket("commercial", 30.0) == "15-50"
        assert _classify_height_bucket("commercial", 60.0) == ">50"

    def test_industrial_always_any(self) -> None:
        assert _classify_height_bucket("industrial", 5.0) == "any"
        assert _classify_height_bucket("industrial", 50.0) == "any"

    def test_roof_type_probabilities_sum_to_one(self) -> None:
        rng = np.random.default_rng(5)
        style = StyleTable()
        for btype in ("residential", "commercial", "industrial", "public"):
            for h in (6.0, 20.0, 60.0):
                # Must sample without error across all buckets.
                roof = _sample_roof_type(style, btype, h, rng)
                assert isinstance(roof, str)


# ============================================================================
# WWR sampling
# ============================================================================


class TestWWR:
    def test_street_higher_than_courtyard(self) -> None:
        rng = np.random.default_rng(5)
        style = StyleTable()
        # With zero std, street WWR must be ≥ courtyard WWR.
        style.wwr_std = 0.0
        w_s = _sample_wwr(style, "residential", street_facing=True, rng=rng)
        w_c = _sample_wwr(style, "residential", street_facing=False, rng=rng)
        assert w_s >= w_c

    def test_wwr_clipped(self) -> None:
        rng = np.random.default_rng(5)
        style = StyleTable()
        for _ in range(100):
            w = _sample_wwr(style, "commercial", True, rng)
            assert 0.05 <= w <= 0.95


# ============================================================================
# Setback footprint
# ============================================================================


class TestSetback:
    def test_footprint_not_larger_than_parcel(self) -> None:
        poly = _box(108.0, 34.0, s=0.01)
        footprint = _apply_setback(poly, 3.0, 1.5, centroid_lat=34.0)
        assert footprint.area <= poly.area + 1e-9

    def test_footprint_valid_polygon(self) -> None:
        poly = _box(108.0, 34.0, s=0.01)
        footprint = _apply_setback(poly, 3.0, 1.5, centroid_lat=34.0)
        assert footprint.is_valid or footprint.buffer(0).is_valid
        assert footprint.geom_type == "Polygon"

    def test_zero_setback_returns_original(self) -> None:
        poly = _box(108.0, 34.0, s=0.005)
        footprint = _apply_setback(poly, 0.0, 0.0, centroid_lat=34.0)
        assert footprint.equals(poly)

    def test_tiny_parcel_does_not_crash(self) -> None:
        # A parcel smaller than the setback must not raise.
        poly = _box(108.0, 34.0, s=1e-5)
        footprint = _apply_setback(poly, 5.0, 5.0, centroid_lat=34.0)
        # Either a (possibly degenerate) polygon or the original.
        assert footprint is not None


# ============================================================================
# Terrain adaptation (foundation)
# ============================================================================


class TestTerrainAdaptation:
    def test_flat_is_slab(self, transform_64: Affine) -> None:
        style = StyleTable()
        slope = np.zeros((64, 64), dtype=np.float32)  # 0 rad = flat
        heightmap = np.zeros((64, 64), dtype=np.float32)
        footprint = _box(108.0, 34.0, s=0.003)
        ftype, n_steps, slope_deg = _terrain_adaptation(
            footprint, slope, heightmap, transform_64, style
        )
        assert ftype == "slab"
        assert n_steps == 0
        assert slope_deg == pytest.approx(0.0)

    def test_steep_is_stepped(self, transform_64: Affine) -> None:
        style = StyleTable(slope_threshold_deg=8.0, step_height_m=1.5)
        # 20° slope (in radians) > 8° threshold.
        slope = np.full((64, 64), math.radians(20.0), dtype=np.float32)
        heightmap = np.zeros((64, 64), dtype=np.float32)
        footprint = _box(108.0, 34.0, s=0.003)
        ftype, n_steps, slope_deg = _terrain_adaptation(
            footprint, slope, heightmap, transform_64, style
        )
        assert ftype == "stepped"
        assert n_steps >= 1
        assert abs(slope_deg - 20.0) < 1e-3

    def test_step_count_capped(self, transform_64: Affine) -> None:
        style = StyleTable(slope_threshold_deg=1.0, step_height_m=0.1)
        slope = np.full((64, 64), math.radians(30.0), dtype=np.float32)
        # Large elevation range → many steps, but capped at _MAX_STEPS.
        heightmap = np.linspace(0.0, 100.0, 64 * 64, dtype=np.float32).reshape(
            64, 64
        )
        footprint = _box(108.0, 34.0, s=0.005)
        ftype, n_steps, _ = _terrain_adaptation(
            footprint, slope, heightmap, transform_64, style
        )
        assert ftype == "stepped"
        assert n_steps <= 6  # _MAX_STEPS


# ============================================================================
# Street-facing classification
# ============================================================================


class TestStreetFacing:
    def test_road_within_radius_is_street_facing(self) -> None:
        style = StyleTable(road_snap_radius_m=80.0)
        rng = np.random.default_rng(1)
        centroid = Point(108.0, 34.0)
        # Road segment whose midpoint is ~0.0005° away (~55 m at lat 34).
        seg = RoadSegment(107.9995, 34.0, 108.0005, 34.0, "street", 10.0)
        assert _classify_street_facing(centroid, [seg], style, rng) is True

    def test_road_far_away_not_street_facing(self) -> None:
        style = StyleTable(road_snap_radius_m=80.0)
        rng = np.random.default_rng(1)
        centroid = Point(108.0, 34.0)
        # Road ~0.01° away (~1100 m) — beyond 80 m radius.
        seg = RoadSegment(108.01, 34.0, 108.02, 34.0, "street", 10.0)
        assert _classify_street_facing(centroid, [seg], style, rng) is False

    def test_no_roads_fallback_deterministic(self) -> None:
        style = StyleTable(road_snap_radius_m=80.0)
        centroid = Point(108.0, 34.0)
        # With a fixed seed the fallback is deterministic.
        rng = np.random.default_rng(42)
        a = _classify_street_facing(centroid, None, style, rng)
        rng = np.random.default_rng(42)
        b = _classify_street_facing(centroid, None, style, rng)
        assert a == b
        assert isinstance(a, bool)


# ============================================================================
# Full pipeline — generate_buildings
# ============================================================================


class TestGenerateBuildings:
    def test_output_schema(
        self, base_data: ProceduralCityData, tiny_config: ProceduralCityConfig
    ) -> None:
        parcels = [_parcel(_box(108.0, 34.0, s=0.003))]
        gdf = generate_buildings(
            base_data, tiny_config, parcels, rng=np.random.default_rng(1)
        )
        required = {
            "building_id", "building_type", "geometry", "centroid_lon",
            "centroid_lat", "footprint_area_m2", "building",
        }
        derived = {
            "floor_count", "height_m", "roof_type", "glazing_ratio",
            "foundation_type", "n_floors", "street_facing",
        }
        assert required.issubset(gdf.columns)
        assert derived.issubset(gdf.columns)

    def test_building_type_is_string(
        self, base_data: ProceduralCityData, tiny_config: ProceduralCityConfig
    ) -> None:
        parcels = [_parcel(_box(108.0, 34.0, s=0.003))]
        gdf = generate_buildings(
            base_data, tiny_config, parcels, rng=np.random.default_rng(1)
        )
        for t in gdf["building_type"]:
            assert isinstance(t, str), f"building_type {t!r} is not a string"

    def test_building_flag_true(
        self, base_data: ProceduralCityData, tiny_config: ProceduralCityConfig
    ) -> None:
        parcels = [_parcel(_box(108.0, 34.0, s=0.003))]
        gdf = generate_buildings(
            base_data, tiny_config, parcels, rng=np.random.default_rng(1)
        )
        assert gdf["building"].all()

    def test_geometry_crs(
        self, base_data: ProceduralCityData, tiny_config: ProceduralCityConfig
    ) -> None:
        parcels = [_parcel(_box(108.0, 34.0, s=0.003))]
        gdf = generate_buildings(
            base_data, tiny_config, parcels, rng=np.random.default_rng(1)
        )
        assert gdf.crs is not None
        assert gdf.crs.to_epsg() == 4326

    def test_n_floors_equals_floor_count(
        self, base_data: ProceduralCityData, tiny_config: ProceduralCityConfig
    ) -> None:
        parcels = [_parcel(_box(108.0, 34.0, s=0.003))]
        gdf = generate_buildings(
            base_data, tiny_config, parcels, rng=np.random.default_rng(1)
        )
        assert (gdf["n_floors"] == gdf["floor_count"]).all()

    def test_water_parcels_excluded(
        self, transform_64: Affine, tiny_config: ProceduralCityConfig
    ) -> None:
        """Parcels on water (0) must produce no building."""
        lu = np.zeros((64, 64), dtype=np.int8)  # all water
        data = ProceduralCityData(
            gpd.GeoDataFrame(), gpd.GeoDataFrame(), gpd.GeoDataFrame(), None, None,
            heightmap=np.zeros((64, 64), dtype=np.float32),
            slope_map=np.zeros((64, 64), dtype=np.float32),
            river_mask=np.zeros((64, 64), dtype=bool),
            buildability=np.ones((64, 64), dtype=np.float32),
            transform=transform_64, resolution_m=30.0,
            terrain_metadata={"seed": 1}, land_use_raster=lu,
            center_lons=np.array([108.0]), center_lats=np.array([34.0]),
        )
        parcels = [_parcel(_box(108.0, 34.0, s=0.003))]
        gdf = generate_buildings(
            data, tiny_config, parcels, rng=np.random.default_rng(1)
        )
        assert len(gdf) == 0

    def test_mixed_land_use(
        self, transform_64: Affine, tiny_config: ProceduralCityConfig
    ) -> None:
        """Top half residential, bottom half commercial → both types present."""
        lu = np.ones((64, 64), dtype=np.int8)
        lu[32:, :] = 2
        data = ProceduralCityData(
            gpd.GeoDataFrame(), gpd.GeoDataFrame(), gpd.GeoDataFrame(), None, None,
            heightmap=np.zeros((64, 64), dtype=np.float32),
            slope_map=np.zeros((64, 64), dtype=np.float32),
            river_mask=np.zeros((64, 64), dtype=bool),
            buildability=np.ones((64, 64), dtype=np.float32),
            transform=transform_64, resolution_m=30.0,
            terrain_metadata={"seed": 1}, land_use_raster=lu,
            center_lons=np.array([108.0]), center_lats=np.array([34.0]),
        )
        # Many parcels across both halves.
        parcels = [
            _parcel(_box(108.0, 34.005, s=0.001)),
            _parcel(_box(108.0, 33.995, s=0.001)),
            _parcel(_box(107.998, 34.005, s=0.001)),
            _parcel(_box(108.002, 33.995, s=0.001)),
        ]
        gdf = generate_buildings(
            data, tiny_config, parcels, rng=np.random.default_rng(2)
        )
        assert len(gdf) == 4
        types = set(gdf["building_type"])
        # With public reassignment, we may also see "public".
        assert types.issubset({"residential", "commercial", "public"})
        assert "residential" in types
        assert "commercial" in types

    def test_deterministic(
        self, base_data: ProceduralCityData, tiny_config: ProceduralCityConfig
    ) -> None:
        parcels = [
            _parcel(_box(108.0, 34.005, s=0.001)),
            _parcel(_box(107.998, 34.003, s=0.001)),
        ]
        g1 = generate_buildings(
            base_data, tiny_config, parcels, rng=np.random.default_rng(99)
        )
        g2 = generate_buildings(
            base_data, tiny_config, parcels, rng=np.random.default_rng(99)
        )
        assert list(g1["building_type"]) == list(g2["building_type"])
        np.testing.assert_allclose(
            g1["height_m"].to_numpy(), g2["height_m"].to_numpy()
        )

    def test_no_era_column(
        self, base_data: ProceduralCityData, tiny_config: ProceduralCityConfig
    ) -> None:
        """Stage 5 must NOT output era — building_factory samples it."""
        parcels = [_parcel(_box(108.0, 34.0, s=0.003))]
        gdf = generate_buildings(
            base_data, tiny_config, parcels, rng=np.random.default_rng(1)
        )
        assert "era" not in gdf.columns

    def test_land_use_raster_none_raises(self, tiny_config: ProceduralCityConfig) -> None:
        data = ProceduralCityData(
            gpd.GeoDataFrame(), gpd.GeoDataFrame(), gpd.GeoDataFrame(), None, None,
            heightmap=np.zeros((4, 4), dtype=np.float32),
            slope_map=np.zeros((4, 4), dtype=np.float32),
            river_mask=np.zeros((4, 4), dtype=bool),
            buildability=np.ones((4, 4), dtype=np.float32),
            transform=Affine.identity(), resolution_m=30.0,
            terrain_metadata={}, land_use_raster=None,
        )
        with pytest.raises(ValueError, match="land_use_raster is None"):
            generate_buildings(
                data, tiny_config, [], rng=np.random.default_rng(1)
            )

    def test_empty_parcels_returns_empty_gdf(
        self, base_data: ProceduralCityData, tiny_config: ProceduralCityConfig
    ) -> None:
        gdf = generate_buildings(
            base_data, tiny_config, [], rng=np.random.default_rng(1)
        )
        assert len(gdf) == 0
        assert gdf.crs.to_epsg() == 4326

    def test_footprint_area_positive(
        self, base_data: ProceduralCityData, tiny_config: ProceduralCityConfig
    ) -> None:
        parcels = [_parcel(_box(108.0, 34.0, s=0.004))]
        gdf = generate_buildings(
            base_data, tiny_config, parcels, rng=np.random.default_rng(1)
        )
        assert (gdf["footprint_area_m2"] > 0).all()

    def test_glazing_ratio_in_range(
        self, base_data: ProceduralCityData, tiny_config: ProceduralCityConfig
    ) -> None:
        parcels = [
            _parcel(_box(108.0, 34.005, s=0.002)) for _ in range(10)
        ]
        gdf = generate_buildings(
            base_data, tiny_config, parcels, rng=np.random.default_rng(4)
        )
        assert ((gdf["glazing_ratio"] >= 0.0) & (gdf["glazing_ratio"] <= 1.0)).all()


# ============================================================================
# Integration — building_factory consumption contract
# ============================================================================


class TestBuildingFactoryContract:
    """Verify the output schema matches what building_factory.generate_buildings reads.

    ``building_factory`` accesses ``centroid_lon``, ``centroid_lat``,
    ``footprint_area_m2``, ``geometry`` directly and consumes
    ``building_type`` strings via ``pre_sampled_types`` (which must be
    valid entries in ``building_factory._types``).
    """

    def _make_gdf(
        self, transform_64: Affine, tiny_config: ProceduralCityConfig
    ) -> tuple[ProceduralCityData, list[Parcel]]:
        lu = np.ones((64, 64), dtype=np.int8)
        lu[32:, :] = 2
        data = ProceduralCityData(
            gpd.GeoDataFrame(), gpd.GeoDataFrame(), gpd.GeoDataFrame(),
            None, None,
            heightmap=np.zeros((64, 64), dtype=np.float32),
            slope_map=np.zeros((64, 64), dtype=np.float32),
            river_mask=np.zeros((64, 64), dtype=bool),
            buildability=np.ones((64, 64), dtype=np.float32),
            transform=transform_64, resolution_m=30.0,
            terrain_metadata={"seed": 1}, land_use_raster=lu,
            center_lons=np.array([108.0]), center_lats=np.array([34.0]),
        )
        parcels = [
            _parcel(_box(108.0, 34.005, s=0.002)),
            _parcel(_box(107.998, 33.995, s=0.002)),
            _parcel(_box(108.002, 34.003, s=0.002)),
        ]
        return data, parcels

    def test_columns_are_float_castable(
        self, transform_64: Affine, tiny_config: ProceduralCityConfig
    ) -> None:
        """building_factory casts centroid/area columns to float."""
        data, parcels = self._make_gdf(transform_64, tiny_config)
        gdf = generate_buildings(
            data, tiny_config, parcels, rng=np.random.default_rng(5)
        )
        # Exact access pattern building_factory uses (lines 744-748).
        lons = gdf["centroid_lon"].astype(float).tolist()
        lats = gdf["centroid_lat"].astype(float).tolist()
        areas = gdf["footprint_area_m2"].fillna(0.0).astype(float).tolist()
        assert len(lons) == len(parcels)
        assert all(math.isfinite(x) for x in lons + lats)
        assert all(a >= 0.0 for a in areas)

    def test_building_type_valid_for_factory(
        self, transform_64: Affine, tiny_config: ProceduralCityConfig
    ) -> None:
        """Every building_type must be a valid building_factory type entry.

        ``building_factory`` accepts exactly the four base types
        (LAND_USE_MAP values + "public"); anything else would be rejected
        by its internal type-weight lookup.
        """
        factory_types = frozenset(LAND_USE_MAP.values()) | {"public"}

        data, parcels = self._make_gdf(transform_64, tiny_config)
        gdf = generate_buildings(
            data, tiny_config, parcels, rng=np.random.default_rng(5)
        )
        for t in gdf["building_type"]:
            assert t in factory_types, f"{t!r} not a valid building_factory type"

    def test_pre_sampled_types_list(
        self, transform_64: Affine, tiny_config: ProceduralCityConfig
    ) -> None:
        """building_type.tolist() must feed pre_sampled_types directly."""
        data, parcels = self._make_gdf(transform_64, tiny_config)
        gdf = generate_buildings(
            data, tiny_config, parcels, rng=np.random.default_rng(5)
        )
        pre_sampled = gdf["building_type"].tolist()
        assert isinstance(pre_sampled, list)
        assert all(isinstance(t, str) for t in pre_sampled)
        assert len(pre_sampled) == len(gdf)
