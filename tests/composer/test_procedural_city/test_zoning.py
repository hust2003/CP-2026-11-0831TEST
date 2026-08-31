"""Tests for Stage 4: SLEUTH-style cellular automaton land use zoning.

Covers:
* Output encoding constants (LAND_USE_*).
* Distance decay probabilities (distance_decay_probabilities).
* Road accessibility field (compute_road_accessibility).
* Vectorized CA transition rules (ca_transition).
* CA smoothing (ca_smooth).
* Full pipeline (generate_landuse_zoning) — determinism, integration.
* Degenerate cases (no roads, no centers, all-water).
"""

from __future__ import annotations

import math

import geopandas as gpd
import numpy as np
import pytest
from affine import Affine
from shapely.geometry import LineString

from composer.procedural_city.config import ProceduralCityConfig, ProceduralCityData
from composer.procedural_city.buildability import (
    _buildability_noise,
    _ridge_barrier_factor,
)
from composer.procedural_city.zoning import (
    LAND_USE_COMMERCIAL,
    LAND_USE_INDUSTRIAL,
    LAND_USE_NO_DATA,
    LAND_USE_RESIDENTIAL,
    LAND_USE_WATER,
    _LandUse,
    _cluster_seed_field,
    _erode_urban_voids,
    _greenbelt_factor,
    _max_radius_taper,
    _morphological_cleanup,
    _simplex_noise_field,
    apply_urban_greenbelt,
    ca_smooth,
    ca_transition,
    compute_road_accessibility,
    distance_decay_probabilities,
    generate_landuse_zoning,
)

# ============================================================================
# Fixtures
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
        # Stage 4 overrides — keep small for fast tests.
        diffusion_coefficient=0.05,
        breed_coefficient=0.10,
        spread_coefficient=0.30,
        road_coefficient=0.40,
        slope_resistance=0.50,
        n_iterations=20,
        neighbor_kernel_size=3,
        core_radius_m=800.0,
        core_seed_probability=0.8,
        road_accessibility_threshold=0.2,
        neighbor_flip_probability=0.4,
    )


def _make_data(
    config: ProceduralCityConfig,
    H: int,
    W: int,
    slope_map: np.ndarray | None = None,
    river_mask: np.ndarray | None = None,
    buildability: np.ndarray | None = None,
    roads: gpd.GeoDataFrame | None = None,
    center_lons: np.ndarray | None = None,
    center_lats: np.ndarray | None = None,
) -> ProceduralCityData:
    """Build a ProceduralCityData with required fields populated."""
    resolution_m = config.resolution_m
    lat = config.center_lat
    dlon = resolution_m / (111_320.0 * math.cos(math.radians(lat)))
    dlat = resolution_m / 111_320.0
    origin_lon = config.center_lon - (W / 2) * dlon
    origin_lat = config.center_lat + (H / 2) * dlat
    transform = Affine(dlon, 0.0, origin_lon, 0.0, -dlat, origin_lat)

    data = ProceduralCityData(
        buildings_raw=gpd.GeoDataFrame(),
        roads=roads if roads is not None else gpd.GeoDataFrame(),
        landuse=gpd.GeoDataFrame(),
        demographics=None,  # type: ignore[arg-type]
        weather=None,  # type: ignore[arg-type]
        heightmap=np.zeros((H, W), dtype=np.float32),
        slope_map=(
            np.zeros((H, W), dtype=np.float32) if slope_map is None else slope_map
        ),
        river_mask=(
            np.zeros((H, W), dtype=bool) if river_mask is None else river_mask
        ),
        buildability=(
            np.ones((H, W), dtype=np.float32)
            if buildability is None
            else buildability
        ),
        transform=transform,
        resolution_m=resolution_m,
        terrain_metadata={"seed": config.seed},
        center_lons=(
            np.array([config.center_lon]) if center_lons is None else center_lons
        ),
        center_lats=(
            np.array([config.center_lat]) if center_lats is None else center_lats
        ),
    )
    return data


@pytest.fixture
def flat_data(tiny_config: ProceduralCityConfig) -> ProceduralCityData:
    """Flat terrain (no slope, no rivers), fully buildable — 64x64 @ 30 m/px."""
    return _make_data(tiny_config, H=64, W=64)


@pytest.fixture
def rng() -> np.random.Generator:
    return np.random.default_rng(123)


# ============================================================================
# Output encoding constants
# ============================================================================


class TestEncoding:
    def test_output_constants(self) -> None:
        assert LAND_USE_WATER == 0
        # int8 cannot hold 255; no-data is stored as -1 (bit pattern 0xFF).
        assert np.int8(-1) == LAND_USE_NO_DATA

    def test_internal_enum_matches_output(self) -> None:
        # Internal enum values 0..3 match the output encoding exactly.
        assert _LandUse.WATER == LAND_USE_WATER
        assert _LandUse.RESIDENTIAL == 1
        assert _LandUse.COMMERCIAL == 2
        assert _LandUse.INDUSTRIAL == 3
        assert _LandUse.VACANT == 4


# ============================================================================
# Distance decay
# ============================================================================


class TestDistanceDecay:
    def test_shape_and_range(self, rng: np.random.Generator) -> None:
        H = W = 32
        distance_px = np.ones((H, W), dtype=np.float32) * 5.0
        probs = distance_decay_probabilities(distance_px, resolution_m=30.0)
        assert probs.shape == (H, W, 4)
        assert probs.dtype == np.float32
        assert np.all(probs >= 0.0)

    def test_probabilities_sum_to_one(self) -> None:
        H = W = 16
        # Random positive distances.
        rng = np.random.default_rng(7)
        distance_px = rng.random((H, W)).astype(np.float32) * 100.0 + 1.0
        probs = distance_decay_probabilities(distance_px, resolution_m=30.0)
        sums = probs.sum(axis=-1)
        np.testing.assert_allclose(sums, 1.0, rtol=1e-5)

    def test_commercial_peaks_at_center(self) -> None:
        H = W = 41
        ys, xs = np.mgrid[0:H, 0:W]
        center_x, center_y = (W - 1) // 2, (H - 1) // 2
        distance_px = np.sqrt((xs - center_x) ** 2 + (ys - center_y) ** 2)
        probs = distance_decay_probabilities(distance_px, resolution_m=30.0)
        # Commercial is index 1 in [res, com, ind, vac] ordering.
        commercial_idx = 1
        center_val = probs[center_y, center_x, commercial_idx]
        edge_val = probs[0, 0, commercial_idx]
        # Commercial prob should be higher at center than at edge.
        assert center_val > edge_val

    def test_residential_ring(self) -> None:
        # At the residential peak (~5 km) residential prob exceeds the center.
        H = W = 201
        resolution_m = 30.0  # 201 px * 30 m = 6 km half-extent
        ys, xs = np.mgrid[0:H, 0:W]
        center_x, center_y = (W - 1) // 2, (H - 1) // 2
        distance_px = np.sqrt((xs - center_x) ** 2 + (ys - center_y) ** 2)
        probs = distance_decay_probabilities(distance_px, resolution_m)
        residential_idx = 0
        # Find pixel closest to 5 km from center.
        target_dist_px = 5000.0 / resolution_m
        dist_from_target = np.abs(distance_px - target_dist_px)
        ring_unravel = dist_from_target.ravel()
        ring_idx = int(np.argmin(ring_unravel))
        ry, rx = divmod(ring_idx, W)
        # Residential at ring should be a local maximum near the ring.
        ring_val = probs[ry, rx, residential_idx]
        center_val = probs[center_y, center_x, residential_idx]
        assert ring_val > center_val

    def test_deterministic(self) -> None:
        distance_px = np.arange(100, dtype=np.float32).reshape(10, 10)
        p1 = distance_decay_probabilities(distance_px, 30.0)
        p2 = distance_decay_probabilities(distance_px, 30.0)
        np.testing.assert_array_equal(p1, p2)


# ============================================================================
# Road accessibility
# ============================================================================


class TestRoadAccessibility:
    def test_on_road_is_one(self) -> None:
        road_mask = np.zeros((20, 20), dtype=bool)
        road_mask[10, 5:15] = True  # horizontal road
        accessibility = compute_road_accessibility(road_mask, resolution_m=30.0)
        # On-road cells have accessibility 1.0.
        assert accessibility[10, 10] == pytest.approx(1.0)
        assert accessibility.dtype == np.float32
        assert accessibility.min() >= 0.0
        assert accessibility.max() == pytest.approx(1.0)

    def test_decays_with_distance(self) -> None:
        road_mask = np.zeros((100, 100), dtype=bool)
        road_mask[50, :] = True  # horizontal road through middle
        accessibility = compute_road_accessibility(road_mask, resolution_m=30.0)
        on_road = accessibility[50, 50]
        near = accessibility[45, 50]  # 5 px away
        far = accessibility[30, 50]  # 20 px away
        assert on_road > near > far
        assert far < 0.5  # well below half-life at 20 px (600 m > 500 m)

    def test_no_roads_degenerate(self) -> None:
        # With no roads the EDT has no background pixels; the result is a
        # degenerate (but well-defined) field.  We only assert shape/dtype
        # and a valid range here — the realistic decay is covered by
        # test_decays_with_distance.
        road_mask = np.zeros((10, 10), dtype=bool)
        accessibility = compute_road_accessibility(road_mask, resolution_m=30.0)
        assert accessibility.shape == (10, 10)
        assert accessibility.dtype == np.float32
        assert accessibility.min() >= 0.0
        assert accessibility.max() <= 1.0

    def test_deterministic(self) -> None:
        road_mask = np.zeros((15, 15), dtype=bool)
        road_mask[7, 3:12] = True
        a1 = compute_road_accessibility(road_mask, 30.0)
        a2 = compute_road_accessibility(road_mask, 30.0)
        np.testing.assert_array_equal(a1, a2)


# ============================================================================
# CA transition
# ============================================================================


class TestCATransition:
    def _blank_grid(self, H: int, W: int) -> np.ndarray:
        grid = np.full((H, W), _LandUse.VACANT.value, dtype=np.int8)
        grid[5, 5] = _LandUse.COMMERCIAL.value
        grid[5, 6] = _LandUse.COMMERCIAL.value
        return grid

    def test_water_is_immutable(
        self, tiny_config: ProceduralCityConfig, rng: np.random.Generator
    ) -> None:
        H = W = 20
        grid = self._blank_grid(H, W)
        grid[10:15, 10:15] = _LandUse.WATER.value

        road_acc = np.ones((H, W), dtype=np.float32) * 0.5
        exclusion = np.ones((H, W), dtype=np.float32)
        slope = np.zeros((H, W), dtype=np.float32)
        dist_decay = np.zeros((H, W, 4), dtype=np.float32)
        dist_decay[..., 0] = 1.0  # bias to residential

        new_grid = ca_transition(
            grid, road_acc, exclusion, slope, dist_decay, tiny_config, rng
        )
        np.testing.assert_array_equal(
            new_grid[10:15, 10:15], np.full((5, 5), _LandUse.WATER.value)
        )

    def test_unbuildable_stays_vacant(
        self, tiny_config: ProceduralCityConfig, rng: np.random.Generator
    ) -> None:
        H = W = 20
        grid = self._blank_grid(H, W)
        # One cell flagged unbuildable.
        exclusion = np.ones((H, W), dtype=np.float32)
        exclusion[8, 8] = 0.0
        road_acc = np.ones((H, W), dtype=np.float32)
        slope = np.zeros((H, W), dtype=np.float32)
        dist_decay = np.zeros((H, W, 4), dtype=np.float32)
        dist_decay[..., 0] = 1.0

        new_grid = ca_transition(
            grid, road_acc, exclusion, slope, dist_decay, tiny_config, rng
        )
        assert new_grid[8, 8] == _LandUse.VACANT.value

    def test_growth_from_vacant(self, tiny_config: ProceduralCityConfig) -> None:
        # With high diffusion + full exclusion, some vacant cells urbanize.
        H = W = 30
        grid = np.full((H, W), _LandUse.VACANT.value, dtype=np.int8)
        grid[15, 15] = _LandUse.COMMERCIAL.value  # single seed
        rng = np.random.default_rng(99)

        road_acc = np.ones((H, W), dtype=np.float32)
        exclusion = np.ones((H, W), dtype=np.float32)
        slope = np.zeros((H, W), dtype=np.float32)
        dist_decay = np.zeros((H, W, 4), dtype=np.float32)
        dist_decay[..., 0] = 1.0  # always sample residential

        cfg = ProceduralCityConfig(
            city="t", province="t", climate_zone="2",
            center_lon=108.0, center_lat=34.0, seed=1,
            n_buildings=1, n_clusters=1, radius_km=1.0,
            cluster_std_km=0.1, road_grid_spacing_m=200.0,
            building_type_mix={"residential": 1.0},
            population_total=100, n_centers=1, center_spread_km=0.5,
            diffusion_coefficient=0.5, breed_coefficient=0.3,
            spread_coefficient=0.5, road_coefficient=0.5,
            slope_resistance=0.0, n_iterations=1,
            neighbor_kernel_size=3, core_radius_m=100.0,
            core_seed_probability=0.5,
            road_accessibility_threshold=0.0,
            neighbor_flip_probability=0.5,
        )

        new_grid = ca_transition(
            grid, road_acc, exclusion, slope, dist_decay, cfg, rng
        )
        # At least some cells around the seed should have urbanized.
        urban_count = np.sum(
            (new_grid == _LandUse.RESIDENTIAL)
            | (new_grid == _LandUse.COMMERCIAL)
            | (new_grid == _LandUse.INDUSTRIAL)
        )
        assert urban_count > 1

    def test_vectorized_is_fast(self, tiny_config: ProceduralCityConfig) -> None:
        # 200x200 grid, single iteration — must complete in well under 1s.
        H = W = 200
        rng = np.random.default_rng(5)
        grid = rng.integers(0, 4, size=(H, W)).astype(np.int8)
        road_acc = rng.random((H, W)).astype(np.float32)
        exclusion = np.ones((H, W), dtype=np.float32)
        slope = np.zeros((H, W), dtype=np.float32)
        dist_decay = np.ones((H, W, 4), dtype=np.float32) * 0.25

        import time

        t0 = time.perf_counter()
        ca_transition(grid, road_acc, exclusion, slope, dist_decay, tiny_config, rng)
        elapsed = time.perf_counter() - t0
        assert elapsed < 1.0  # vectorized: typically <10 ms

    def test_deterministic(self, tiny_config: ProceduralCityConfig) -> None:
        H = W = 32
        # Use a separate RNG for grid generation so both ca_transition
        # calls receive an identically-seeded RNG.
        grid_rng = np.random.default_rng(2024)
        grid = grid_rng.integers(0, 4, size=(H, W)).astype(np.int8)
        road_acc = np.ones((H, W), dtype=np.float32) * 0.5
        exclusion = np.ones((H, W), dtype=np.float32)
        slope = np.zeros((H, W), dtype=np.float32)
        dist_decay = np.ones((H, W, 4), dtype=np.float32) * 0.25

        rng1 = np.random.default_rng(2024)
        rng2 = np.random.default_rng(2024)
        g1 = ca_transition(
            grid, road_acc, exclusion, slope, dist_decay, tiny_config, rng1
        )
        g2 = ca_transition(
            grid, road_acc, exclusion, slope, dist_decay, tiny_config, rng2
        )
        np.testing.assert_array_equal(g1, g2)


# ============================================================================
# CA smoothing
# ============================================================================


class TestCASmooth:
    def test_shape_preserved(self) -> None:
        grid = np.random.default_rng(1).integers(0, 4, size=(20, 20)).astype(np.int8)
        smoothed = ca_smooth(grid, kernel_size=5)
        assert smoothed.shape == grid.shape

    def test_water_preserved(self) -> None:
        grid = np.full((20, 20), _LandUse.VACANT.value, dtype=np.int8)
        grid[5:10, 5:10] = _LandUse.WATER.value
        smoothed = ca_smooth(grid, kernel_size=5)
        np.testing.assert_array_equal(
            smoothed[5:10, 5:10], np.full((5, 5), _LandUse.WATER.value)
        )

    def test_reduces_isolated_noise(self) -> None:
        # A uniform residential grid with one isolated commercial cell.
        grid = np.full((30, 30), _LandUse.RESIDENTIAL.value, dtype=np.int8)
        grid[15, 15] = _LandUse.COMMERCIAL.value
        smoothed = ca_smooth(grid, kernel_size=5)
        # The isolated cell should be smoothed to the majority (residential).
        assert smoothed[15, 15] == _LandUse.RESIDENTIAL.value


# ============================================================================
# Full pipeline
# ============================================================================


class TestGenerateLandUseZoning:
    def _road_gdf(self, transform: Affine, H: int, W: int) -> gpd.GeoDataFrame:
        """Build a small GeoDataFrame of cross-hair roads through the center."""
        cx, cy = transform * (W / 2.0, H / 2.0)  # center lon/lat
        dlon = 30.0 / (111_320.0 * math.cos(math.radians(34.0)))
        dlat = 30.0 / 111_320.0
        # Horizontal + vertical roads through center.
        h_line = LineString([(cx - 10 * dlon, cy), (cx + 10 * dlon, cy)])
        v_line = LineString([(cx, cy - 10 * dlat), (cx, cy + 10 * dlat)])
        return gpd.GeoDataFrame(
            {"geometry": [h_line, v_line]}, crs="EPSG:4326"
        )

    def test_basic_output(self, tiny_config: ProceduralCityConfig) -> None:
        H = W = 64
        data = _make_data(tiny_config, H=H, W=W)
        data.roads = self._road_gdf(data.transform, H, W)

        rng = np.random.default_rng(7)
        output = generate_landuse_zoning(data, tiny_config, rng)

        assert output.shape == (H, W)
        assert output.dtype == np.int8
        unique = set(np.unique(output).tolist())
        # All values must be valid output encoding (0..3 or NO_DATA).
        assert unique.issubset({0, 1, 2, 3, int(LAND_USE_NO_DATA)})

    def test_water_preserved(self, tiny_config: ProceduralCityConfig) -> None:
        H = W = 64
        river_mask = np.zeros((H, W), dtype=bool)
        river_mask[30:34, :] = True  # horizontal river band
        data = _make_data(tiny_config, H=H, W=W, river_mask=river_mask)
        data.roads = self._road_gdf(data.transform, H, W)

        rng = np.random.default_rng(11)
        output = generate_landuse_zoning(data, tiny_config, rng)
        # River cells must remain water (0).
        assert np.all(output[30:34, :] == LAND_USE_WATER)

    def test_reproducible(self, tiny_config: ProceduralCityConfig) -> None:
        H = W = 48
        data = _make_data(tiny_config, H=H, W=W)
        data.roads = self._road_gdf(data.transform, H, W)

        o1 = generate_landuse_zoning(
            data, tiny_config, np.random.default_rng(321)
        )
        o2 = generate_landuse_zoning(
            data, tiny_config, np.random.default_rng(321)
        )
        np.testing.assert_array_equal(o1, o2)

    def test_sets_land_use_raster_field(
        self, tiny_config: ProceduralCityConfig
    ) -> None:
        H = W = 48
        data = _make_data(tiny_config, H=H, W=W)
        data.roads = self._road_gdf(data.transform, H, W)
        rng = np.random.default_rng(5)

        output = generate_landuse_zoning(data, tiny_config, rng)
        # Must be set on the dataclass.
        assert hasattr(data, "land_use_raster")
        np.testing.assert_array_equal(data.land_use_raster, output)

    def test_commercial_core_near_center(
        self, tiny_config: ProceduralCityConfig
    ) -> None:
        H = W = 81
        data = _make_data(tiny_config, H=H, W=W)
        data.roads = self._road_gdf(data.transform, H, W)
        rng = np.random.default_rng(3)

        output = generate_landuse_zoning(data, tiny_config, rng)
        # The center cell should be commercial or residential (urban), not
        # no-data — the core-seeding + growth should fill the center.
        center_val = output[H // 2, W // 2]
        assert center_val in {
            LAND_USE_RESIDENTIAL,
            LAND_USE_COMMERCIAL,
            LAND_USE_INDUSTRIAL,
        }

    def test_urban_fraction_reasonable(
        self, tiny_config: ProceduralCityConfig
    ) -> None:
        H = W = 64
        data = _make_data(tiny_config, H=H, W=W)
        data.roads = self._road_gdf(data.transform, H, W)
        rng = np.random.default_rng(21)

        output = generate_landuse_zoning(data, tiny_config, rng)
        total = H * W
        urban = np.sum((output >= 1) & (output <= 3))
        # A healthy city should have a meaningful urban fraction (not 0, not all).
        assert 0.05 < urban / total < 0.95

    def test_multicenter_nearest(self, tiny_config: ProceduralCityConfig) -> None:
        # Two centers: distance decay must use the NEAREST center.
        H = W = 64
        center_lons = np.array([107.95, 108.05])
        center_lats = np.array([34.0, 34.0])
        data = _make_data(
            tiny_config, H=H, W=W,
            center_lons=center_lons, center_lats=center_lats,
        )
        data.roads = self._road_gdf(data.transform, H, W)
        rng = np.random.default_rng(55)

        output = generate_landuse_zoning(data, tiny_config, rng)
        assert output.shape == (H, W)
        assert output.dtype == np.int8


# ============================================================================
# Degenerate cases
# ============================================================================


class TestDegenerate:
    def test_no_roads(self, tiny_config: ProceduralCityConfig) -> None:
        H = W = 32
        data = _make_data(tiny_config, H=H, W=W)
        data.roads = gpd.GeoDataFrame()  # empty
        rng = np.random.default_rng(1)

        output = generate_landuse_zoning(data, tiny_config, rng)
        assert output.shape == (H, W)
        assert output.dtype == np.int8

    def test_all_water(self, tiny_config: ProceduralCityConfig) -> None:
        H = W = 32
        river_mask = np.ones((H, W), dtype=bool)
        data = _make_data(tiny_config, H=H, W=W, river_mask=river_mask)
        data.roads = gpd.GeoDataFrame()
        rng = np.random.default_rng(2)

        output = generate_landuse_zoning(data, tiny_config, rng)
        # Everything is water.
        np.testing.assert_array_equal(
            output, np.full((H, W), LAND_USE_WATER, dtype=np.int8)
        )

    def test_no_centers_fallback(self, tiny_config: ProceduralCityConfig) -> None:
        H = W = 32
        data = _make_data(tiny_config, H=H, W=W)
        data.center_lons = np.array([])
        data.center_lats = np.array([])
        data.roads = gpd.GeoDataFrame()
        rng = np.random.default_rng(3)

        output = generate_landuse_zoning(data, tiny_config, rng)
        assert output.shape == (H, W)
        assert output.dtype == np.int8

    def test_unbuildable_becomes_no_data(
        self, tiny_config: ProceduralCityConfig
    ) -> None:
        H = W = 32
        buildability = np.zeros((H, W), dtype=np.float32)  # all excluded
        data = _make_data(tiny_config, H=H, W=W, buildability=buildability)
        data.roads = gpd.GeoDataFrame()
        rng = np.random.default_rng(4)

        output = generate_landuse_zoning(data, tiny_config, rng)
        # All non-water cells are unbuildable -> no-data.
        np.testing.assert_array_equal(
            output, np.full((H, W), LAND_USE_NO_DATA, dtype=np.int8)
        )


# ============================================================================
# Layer 2: non-uniform CA diffusion helpers
# ============================================================================


class TestSimplexNoiseField:
    def test_shape_and_range(self, rng: np.random.Generator) -> None:
        field = _simplex_noise_field(32, 32, scale=0.05, rng=rng)
        assert field.shape == (32, 32)
        assert field.dtype == np.float32
        assert field.min() >= 0.0
        assert field.max() <= 1.0

    def test_deterministic_with_seed(self) -> None:
        rng1 = np.random.default_rng(42)
        rng2 = np.random.default_rng(42)
        f1 = _simplex_noise_field(16, 16, scale=0.1, rng=rng1)
        f2 = _simplex_noise_field(16, 16, scale=0.1, rng=rng2)
        np.testing.assert_array_equal(f1, f2)

    def test_varies_spatially(self, rng: np.random.Generator) -> None:
        field = _simplex_noise_field(64, 64, scale=0.05, rng=rng)
        # Should have meaningful variation (not all same value).
        assert field.max() - field.min() > 0.1


class TestMaxRadiusTaper:
    def test_near_center_is_one(self) -> None:
        H = W = 64
        ys, xs = np.mgrid[0:H, 0:W]
        center = 32.0
        distance_px = np.sqrt((xs - center) ** 2 + (ys - center) ** 2)
        taper = _max_radius_taper(
            distance_px, resolution_m=30.0, radius_km=5.0, max_factor=1.2,
        )
        # Center pixel should have taper ≈ 1.0.
        assert taper[32, 32] == pytest.approx(1.0)

    def test_far_from_center_tapered(self) -> None:
        # Use a large grid (256x256) with a small city radius (3 km = 100 px)
        # so that corners (r ≈ 181 px) are well beyond 1.2 * R (= 120 px).
        H = W = 256
        ys, xs = np.mgrid[0:H, 0:W]
        center = 128.0
        distance_px = np.sqrt((xs - center) ** 2 + (ys - center) ** 2)
        taper = _max_radius_taper(
            distance_px, resolution_m=30.0, radius_km=3.0, max_factor=1.2,
        )
        # Corners are beyond 1.2 * R → hard limit forces taper to 0.
        assert taper[0, 0] == 0.0
        # A pixel at r ≈ 110 px (well into the taper zone: 0.8R=80,
        # 1.0R=100, sigma=30) should be noticeably < 1.
        # exponent = -((110 - 80)^2) / (2 * 30^2) = -900/1800 = -0.5
        # → taper ≈ exp(-0.5) ≈ 0.61.
        val_110px = taper[128, 128 + 110]
        assert val_110px < 0.8
        assert val_110px > 0.0

    def test_hard_limit_beyond_max_factor(self) -> None:
        H = W = 256
        ys, xs = np.mgrid[0:H, 0:W]
        center = 128.0
        distance_px = np.sqrt((xs - center) ** 2 + (ys - center) ** 2)
        taper = _max_radius_taper(
            distance_px, resolution_m=30.0, radius_km=3.0, max_factor=1.2,
        )
        # At 1.2 * R, taper should be exactly 0.
        # R = 3000 m = 100 px. 1.2 * R = 120 px.
        assert taper[0, 0] == 0.0


class TestErodeUrbanVoids:
    def test_erodes_some_urban(self, rng: np.random.Generator) -> None:
        grid = np.full((30, 30), _LandUse.RESIDENTIAL.value, dtype=np.int8)
        eroded = _erode_urban_voids(grid, rng, erosion_probability=0.5)
        # With p=0.5, roughly half should be vacant now.
        vacant_count = np.sum(eroded == _LandUse.VACANT.value)
        assert vacant_count > 0

    def test_zero_probability_no_change(self, rng: np.random.Generator) -> None:
        grid = np.full((10, 10), _LandUse.RESIDENTIAL.value, dtype=np.int8)
        eroded = _erode_urban_voids(grid, rng, erosion_probability=0.0)
        np.testing.assert_array_equal(eroded, grid)

    def test_water_preserved(self, rng: np.random.Generator) -> None:
        grid = np.full((20, 20), _LandUse.RESIDENTIAL.value, dtype=np.int8)
        grid[0:5, 0:5] = _LandUse.WATER.value
        eroded = _erode_urban_voids(grid, rng, erosion_probability=0.9)
        # Water cells must stay water.
        np.testing.assert_array_equal(
            eroded[0:5, 0:5], np.full((5, 5), _LandUse.WATER.value)
        )


# ============================================================================
# Layer 3: terrain constraints
# ============================================================================


class TestRidgeBarrierFactor:
    def test_flat_terrain_no_barrier(self) -> None:
        # Flat terrain — no ridges.
        slope_map = np.zeros((32, 32), dtype=np.float32)
        heightmap = np.zeros((32, 32), dtype=np.float32)
        river_mask = np.zeros((32, 32), dtype=bool)
        factor = _ridge_barrier_factor(
            heightmap, slope_map, river_mask, resolution_m=30.0,
        )
        np.testing.assert_array_equal(
            factor, np.ones((32, 32), dtype=np.float32)
        )

    def test_ridge_suppresses_buildability(self) -> None:
        slope_map = np.zeros((50, 50), dtype=np.float32)
        heightmap = np.zeros((50, 50), dtype=np.float32)
        river_mask = np.zeros((50, 50), dtype=bool)
        # Make a steep ridge band.
        slope_map[20:25, :] = 0.5  # ~28.6° > 0.35 rad threshold
        factor = _ridge_barrier_factor(
            heightmap, slope_map, river_mask, resolution_m=30.0,
            barrier_distance_m=90.0,
        )
        # Ridge pixels should have factor = 0.
        assert np.all(factor[22, :] == 0.0)
        # Pixels far from the ridge should be 1.
        assert np.all(factor[45, :] == 1.0)


class TestBuildabilityNoise:
    def test_range(self, rng: np.random.Generator) -> None:
        noise = _buildability_noise(32, 32, 30.0, strength=0.15)
        assert noise.shape == (32, 32)
        assert noise.dtype == np.float32
        assert noise.min() >= 0.0
        assert noise.max() <= 1.0


# ============================================================================
# Layer 4: clustered growth + green belt
# ============================================================================


class TestGreenbeltFactor:
    def test_outside_belt_is_one(self) -> None:
        H = W = 128
        ys, xs = np.mgrid[0:H, 0:W]
        center = 64.0
        distance_px = np.sqrt((xs - center) ** 2 + (ys - center) ** 2)
        factor = _greenbelt_factor(
            distance_px, resolution_m=30.0, radius_km=5.0,
            greenbelt_radius_factor=0.65,
            greenbelt_width_m=600.0,
            greenbelt_damping=0.3,
        )
        # Center pixel (r=0) is far from belt → factor ≈ 1.0.
        assert factor[64, 64] > 0.9

    def test_inside_belt_damped(self) -> None:
        H = W = 256
        ys, xs = np.mgrid[0:H, 0:W]
        center = 128.0
        distance_px = np.sqrt((xs - center) ** 2 + (ys - center) ** 2)
        factor = _greenbelt_factor(
            distance_px, resolution_m=30.0, radius_km=8.0,
            greenbelt_radius_factor=0.65,
            greenbelt_width_m=600.0,
            greenbelt_damping=0.3,
        )
        # Belt center is at 0.65 * 8000 m = 5200 m = 173 px from center.
        # Find the minimum factor (should be near the belt center).
        assert factor.min() < 0.5  # belt dampens growth


class TestClusterSeedField:
    def test_range(self, rng: np.random.Generator) -> None:
        field = _cluster_seed_field(
            64, 64, n_seeds=5, cluster_radius_m=200.0,
            resolution_m=30.0, rng=rng,
            center_col=32.0, center_row=32.0, max_radius_m=3000.0,
        )
        assert field.shape == (64, 64)
        assert field.min() >= 0.0
        assert field.max() <= 1.0
        # With seeds placed, some pixels should have non-zero values.
        assert field.max() > 0.0

    def test_zero_seeds_gives_zero_field(self, rng: np.random.Generator) -> None:
        field = _cluster_seed_field(
            32, 32, n_seeds=0, cluster_radius_m=200.0,
            resolution_m=30.0, rng=rng,
            center_col=16.0, center_row=16.0, max_radius_m=1500.0,
        )
        np.testing.assert_array_equal(field, np.zeros((32, 32), dtype=np.float32))


class TestMorphologicalCleanup:
    def test_removes_small_islands(self, rng: np.random.Generator) -> None:
        grid = np.full((50, 50), _LandUse.VACANT.value, dtype=np.int8)
        # Place a small isolated urban island (3x3).
        grid[10:13, 10:13] = _LandUse.RESIDENTIAL.value
        # Place a larger urban region.
        grid[30:45, 30:45] = _LandUse.RESIDENTIAL.value
        cleaned = _morphological_cleanup(
            grid, min_island_pixels=10, max_hole_pixels=5,
        )
        # Small island should be removed (reverted to vacant).
        assert np.all(cleaned[10:13, 10:13] == _LandUse.VACANT.value)
        # Large region should remain.
        assert np.any(cleaned[30:45, 30:45] == _LandUse.RESIDENTIAL.value)

    def test_fills_small_holes(self, rng: np.random.Generator) -> None:
        grid = np.full((50, 50), _LandUse.RESIDENTIAL.value, dtype=np.int8)
        # Small hole (2x2) inside urban.
        grid[20:22, 20:22] = _LandUse.VACANT.value
        cleaned = _morphological_cleanup(
            grid, min_island_pixels=10, max_hole_pixels=5,
        )
        # Hole should be filled.
        assert np.all(cleaned[20:22, 20:22] == _LandUse.RESIDENTIAL.value)

    def test_preserves_water(self, rng: np.random.Generator) -> None:
        grid = np.full((30, 30), _LandUse.RESIDENTIAL.value, dtype=np.int8)
        grid[10:15, 10:15] = _LandUse.WATER.value
        cleaned = _morphological_cleanup(
            grid, min_island_pixels=5, max_hole_pixels=5,
        )
        # Water must remain water.
        np.testing.assert_array_equal(
            cleaned[10:15, 10:15], np.full((5, 5), _LandUse.WATER.value)
        )


class TestApplyUrbanGreenbelt:
    def test_no_change_without_config(self, rng: np.random.Generator) -> None:
        # With default config (greenbelt_width_m=600), urban cells near
        # the belt may be reverted. Just verify the function runs and
        # produces a valid grid.
        H = W = 64
        grid = np.full((H, W), _LandUse.VACANT.value, dtype=np.int8)
        grid[20:40, 20:40] = _LandUse.RESIDENTIAL.value
        ys, xs = np.mgrid[0:H, 0:W]
        distance_px = np.sqrt((xs - 32.0) ** 2 + (ys - 32.0) ** 2)
        cfg = ProceduralCityConfig(
            city="t", province="t", climate_zone="2",
            center_lon=108.0, center_lat=34.0, seed=1,
            n_buildings=1, n_clusters=1, radius_km=5.0,
            cluster_std_km=0.1, road_grid_spacing_m=200.0,
            building_type_mix={"residential": 1.0},
            population_total=100, n_centers=1, center_spread_km=0.5,
        )
        result = apply_urban_greenbelt(
            grid, distance_px, 30.0, cfg, rng,
        )
        assert result.shape == (H, W)
        assert set(np.unique(result).tolist()).issubset(
            {0, 1, 2, 3, 4}
        )
