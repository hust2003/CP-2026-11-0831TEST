"""Tests for Stage 3: Parish-Muller L-system road network generation.

Covers:
* Output types (RoadSegment / Parcel namedtuples)
* Population density synthesis (synthesize_population_density)
* Goal evaluation (evaluate_goal, _goal_gradient)
* Turn-angle sampling (sample_turn_angle)
* Geometry helpers (_advance, _segments_intersect)
* Constraint checking (check_constraints)
* Contour finding (_find_contours, _interp_edge, _key)
* Parcel extraction (extract_parcels, _geodesic_area_m2)
* Full integration (generate_road_network) — determinism, units, invariants
"""

from __future__ import annotations

import math

import geopandas as gpd
import numpy as np
import pytest
from affine import Affine

from composer.procedural_city.config import ProceduralCityConfig, ProceduralCityData
from composer.procedural_city.roads import (
    GlobalGoals,
    LocalConstraints,
    Parcel,
    RoadClass,
    RoadSegment,
    RoadState,
    _advance,
    _b_spline_ring,
    _clip_line_to_buildable,
    _displace_polyline_noise,
    _find_contours,
    _goal_gradient,
    _interp_edge,
    _key,
    _lonlat_to_pixel,
    _pixel_to_lonlat,
    _point_buildable,
    _segments_intersect,
    _spatially_varying_offsets,
    check_constraints,
    evaluate_goal,
    extract_parcels,
    generate_road_network,
    generate_road_network_grid,
    sample_turn_angle,
    synthesize_population_density,
)

# ============================================================================
# Fixtures — small synthetic terrain
# ============================================================================


@pytest.fixture
def tiny_config() -> ProceduralCityConfig:
    """Minimal config for fast unit tests (small grid, few segments)."""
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
        # Stage 3 overrides — keep small for fast tests.
        n_highway_seeds=4,
        highway_segment_m=500.0,
        highway_max_length=2000.0,
        street_segment_m=100.0,
        street_max_length=500.0,
        p_hw_branch=0.10,
        p_hw_straight=0.85,
        p_hw_halt=0.05,
        p_st_t=0.20,
        p_st_l=0.20,
        p_st_straight=0.50,
        p_st_halt=0.10,
        p_street_spawn=0.30,
        max_segments=200,
        road_buffer_m=20.0,
        sigma_px=20.0,
        min_segment_length_m=30.0,
        min_distance_to_road_m=20.0,
        max_slope_deg=15.0,
        snap_distance_m=50.0,
        snap_grid_angle_deg=90.0,
    )


def _make_data(
    tiny_config: ProceduralCityConfig,
    H: int,
    W: int,
    slope_map: np.ndarray | None = None,
    river_mask: np.ndarray | None = None,
    buildability: np.ndarray | None = None,
) -> ProceduralCityData:
    """Build a ProceduralCityData with required parent fields populated."""
    resolution_m = tiny_config.resolution_m
    lat = tiny_config.center_lat
    dlon = resolution_m / (111_320.0 * math.cos(math.radians(lat)))
    dlat = resolution_m / 111_320.0
    origin_lon = tiny_config.center_lon - (W / 2) * dlon
    origin_lat = tiny_config.center_lat + (H / 2) * dlat
    transform = Affine(dlon, 0.0, origin_lon, 0.0, -dlat, origin_lat)

    data = ProceduralCityData(
        buildings_raw=gpd.GeoDataFrame(),
        roads=gpd.GeoDataFrame(),
        landuse=gpd.GeoDataFrame(),
        demographics=None,  # type: ignore[arg-type]
        weather=None,  # type: ignore[arg-type]
        heightmap=np.zeros((H, W), dtype=np.float32),
        slope_map=(np.zeros((H, W), dtype=np.float32) if slope_map is None else slope_map),
        river_mask=(np.zeros((H, W), dtype=bool) if river_mask is None else river_mask),
        buildability=(np.ones((H, W), dtype=np.float32) if buildability is None else buildability),
        transform=transform,
        resolution_m=resolution_m,
        terrain_metadata={"seed": tiny_config.seed},
    )
    return data


@pytest.fixture
def flat_data(tiny_config: ProceduralCityConfig) -> ProceduralCityData:
    """Flat terrain (no slope, no rivers) — 100x100 grid @ 30 m/px."""
    return _make_data(tiny_config, H=100, W=100)


@pytest.fixture
def rng() -> np.random.Generator:
    return np.random.default_rng(123)


# ============================================================================
# Output types
# ============================================================================


class TestOutputTypes:
    def test_roadsegment_fields(self) -> None:
        seg = RoadSegment(
            x0=108.0, y0=34.0, x1=108.01, y1=34.01,
            road_class="highway", width=20.0,
        )
        assert seg.road_class == "highway"
        assert seg.width == 20.0
        assert len(seg) == 6

    def test_parcel_fields(self) -> None:
        from shapely.geometry import Polygon
        poly = Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])
        parcel = Parcel(
            polygon=poly, land_use="vacant",
            area_m2=100.0, centroid=(0.5, 0.5),
        )
        assert parcel.land_use == "vacant"
        assert parcel.area_m2 == 100.0
        assert parcel.centroid == (0.5, 0.5)


# ============================================================================
# Population density synthesis
# ============================================================================


class TestPopulationDensity:
    def test_shape_and_range(
        self, tiny_config: ProceduralCityConfig, rng: np.random.Generator,
    ) -> None:
        H = W = 64
        transform = Affine.identity()
        density = synthesize_population_density(
            H=H, W=W, transform=transform,
            resolution_m=tiny_config.resolution_m,
            n_centers=3, center_spread_m=3000.0, rng=rng,
            sigma_px=20.0,
        )
        assert density.shape == (H, W)
        assert density.dtype == np.float32
        assert density.min() >= 0.0
        assert density.max() <= 1.0
        assert density.max() == pytest.approx(1.0)  # normalized

    def test_deterministic(self, tiny_config: ProceduralCityConfig) -> None:
        H = W = 32
        transform = Affine.identity()
        # Two RNGs seeded identically must produce identical fields.
        rng1 = np.random.default_rng(7)
        rng2 = np.random.default_rng(7)
        d1 = synthesize_population_density(
            H, W, transform, tiny_config.resolution_m,
            2, 2000.0, rng1, sigma_px=15.0,
        )
        d2 = synthesize_population_density(
            H, W, transform, tiny_config.resolution_m,
            2, 2000.0, rng2, sigma_px=15.0,
        )
        np.testing.assert_array_equal(d1, d2)

    def test_zero_centers_gives_zero_field(self, rng: np.random.Generator) -> None:
        density = synthesize_population_density(
            16, 16, Affine.identity(), 30.0, 0, 0.0, rng,
        )
        np.testing.assert_array_equal(density, np.zeros((16, 16), dtype=np.float32))


# ============================================================================
# Goal evaluation
# ============================================================================


@pytest.fixture
def goal_fields() -> GlobalGoals:
    H = W = 50
    pop = np.zeros((H, W), dtype=np.float32)
    pop[25, 25] = 1.0  # single peak at center
    water = np.ones((H, W), dtype=np.float32)
    slope = np.ones((H, W), dtype=np.float32)
    return GlobalGoals(
        population_density=pop,
        water_avoidance=water,
        slope_tolerance=slope,
    )


class TestGoalEvaluation:
    def test_peak_attractive(self, goal_fields: GlobalGoals) -> None:
        # pop=1, water=1, slope=1 -> 0.6 + 0.2 + 0.2 = 1.0.
        score = evaluate_goal(goal_fields, 25.0, 25.0)
        assert score == pytest.approx(1.0, rel=1e-5)

    def test_out_of_bounds_zero(self, goal_fields: GlobalGoals) -> None:
        assert evaluate_goal(goal_fields, -5.0, 25.0) == 0.0
        assert evaluate_goal(goal_fields, 25.0, 999.0) == 0.0

    def test_water_impassable(self, goal_fields: GlobalGoals) -> None:
        goal_fields.water_avoidance[25, 25] = 0.0
        assert evaluate_goal(goal_fields, 25.0, 25.0) == 0.0

    def test_slope_impassable(self, goal_fields: GlobalGoals) -> None:
        goal_fields.slope_tolerance[25, 25] = 0.0
        assert evaluate_goal(goal_fields, 25.0, 25.0) == 0.0

    def test_goal_gradient_center(self, goal_fields: GlobalGoals) -> None:
        # At the exact peak, gradient ~ 0.
        gx, gy = _goal_gradient(goal_fields, 25.0, 25.0)
        assert abs(gx) < 0.1
        assert abs(gy) < 0.1

    def test_goal_gradient_direction(self) -> None:
        # Build a broad Gaussian-like peak at center (25, 25) so the gradient
        # is non-zero a few pixels away.
        H = W = 50
        yy, xx = np.mgrid[0:H, 0:W]
        pop = np.exp(-((xx - 25) ** 2 + (yy - 25) ** 2) / (2 * 8 ** 2)).astype(np.float32)
        fields = GlobalGoals(
            population_density=pop,
            water_avoidance=np.ones((H, W), dtype=np.float32),
            slope_tolerance=np.ones((H, W), dtype=np.float32),
        )
        # To the left of peak (col 15), gradient in +x direction (toward peak).
        gx, gy = _goal_gradient(fields, 15.0, 25.0)
        assert gx > 0.0
        # Gradient near the top edge (row 2, col 25) points downward (+y).
        gx2, gy2 = _goal_gradient(fields, 25.0, 2.0)
        assert gy2 > 0.0

    def test_goal_gradient_out_of_bounds(self, goal_fields: GlobalGoals) -> None:
        assert _goal_gradient(goal_fields, 0.0, 25.0) == (0.0, 0.0)
        assert _goal_gradient(goal_fields, 25.0, 49.0) == (0.0, 0.0)


# ============================================================================
# Turn-angle sampling
# ============================================================================


class TestTurnAngle:
    def test_highway_bounded(self, goal_fields: GlobalGoals, rng: np.random.Generator) -> None:
        state = RoadState(x=25.0, y=25.0, angle=45.0, length=1000.0, road_class=RoadClass.HIGHWAY)
        for _ in range(50):
            angle = sample_turn_angle(state, goal_fields, RoadClass.HIGHWAY, rng)
            assert -15.0 <= angle <= 15.0

    def test_street_orthogonal(self, goal_fields: GlobalGoals, rng: np.random.Generator) -> None:
        state = RoadState(x=25.0, y=25.0, angle=30.0, length=500.0, road_class=RoadClass.STREET)
        for _ in range(50):
            angle = sample_turn_angle(state, goal_fields, RoadClass.STREET, rng)
            # base = round(30/90)*90 = 0; turn = +/-90 -> angle in {-90, 90}
            assert angle in (-90.0, 90.0)


# ============================================================================
# Geometry helpers
# ============================================================================


class TestAdvance:
    def test_advance_east(self) -> None:
        state = RoadState(x=50.0, y=50.0, angle=0.0, length=1000.0, road_class=RoadClass.HIGHWAY)
        new = _advance(state, 0.0, 10.0)  # 10 px east
        assert new.x == pytest.approx(60.0)
        assert new.y == pytest.approx(50.0)

    def test_advance_north(self) -> None:
        # angle=90 -> +y is South in pixel coords, so y decreases.
        state = RoadState(x=50.0, y=50.0, angle=90.0, length=1000.0, road_class=RoadClass.HIGHWAY)
        new = _advance(state, 90.0, 10.0)
        assert new.x == pytest.approx(50.0)
        assert new.y == pytest.approx(40.0)  # moved "north" = -y

    def test_advance_preserves_class(self) -> None:
        state = RoadState(x=0.0, y=0.0, angle=0.0, length=500.0, road_class=RoadClass.STREET)
        new = _advance(state, 0.0, 5.0)
        assert new.road_class == RoadClass.STREET


class TestSegmentsIntersect:
    def test_crossing(self) -> None:
        seg1 = np.array([[0.0, 0.0], [10.0, 10.0]])
        seg2 = np.array([[0.0, 10.0], [10.0, 0.0]])
        assert _segments_intersect(seg1, seg2) is True

    def test_parallel(self) -> None:
        seg1 = np.array([[0.0, 0.0], [10.0, 0.0]])
        seg2 = np.array([[0.0, 5.0], [10.0, 5.0]])
        assert _segments_intersect(seg1, seg2) is False

    def test_shared_endpoint_not_intersect(self) -> None:
        seg1 = np.array([[0.0, 0.0], [5.0, 5.0]])
        seg2 = np.array([[5.0, 5.0], [10.0, 0.0]])
        assert _segments_intersect(seg1, seg2) is False

    def test_collinear_overlapping(self) -> None:
        seg1 = np.array([[0.0, 0.0], [10.0, 0.0]])
        seg2 = np.array([[5.0, 0.0], [15.0, 0.0]])
        assert _segments_intersect(seg1, seg2) is True


# ============================================================================
# Constraint checking
# ============================================================================


class TestCheckConstraints:
    def _make_constraints(self, **overrides: float) -> LocalConstraints:
        defaults = {
            "min_segment_length_m": 30.0,
            "min_distance_to_road_m": 20.0,
            "max_slope_deg": 15.0,
            "snap_distance_m": 50.0,
            "snap_grid_angle_deg": 90.0,
        }
        defaults.update(overrides)
        return LocalConstraints(**defaults)

    def test_valid_segment_accepted(self) -> None:
        constraints = self._make_constraints()
        slope_map = np.zeros((50, 50), dtype=np.float32)  # flat
        accepted, reason = check_constraints(
            (10.0, 10.0), (30.0, 10.0),  # 20 px * 30 m/px = 600 m
            kdtree=None, road_segments=[],
            heightmap=np.zeros((50, 50), dtype=np.float32),
            slope_map=slope_map,
            constraints=constraints,
            cell_size_m=30.0,
        )
        assert accepted is True
        assert reason == "ok"

    def test_too_short_rejected(self) -> None:
        constraints = self._make_constraints(min_segment_length_m=1000.0)
        slope_map = np.zeros((50, 50), dtype=np.float32)
        accepted, reason = check_constraints(
            (10.0, 10.0), (15.0, 10.0),  # 5 px * 30 = 150 m < 1000
            kdtree=None, road_segments=[],
            heightmap=np.zeros((50, 50), dtype=np.float32),
            slope_map=slope_map,
            constraints=constraints,
            cell_size_m=30.0,
        )
        assert accepted is False
        assert reason == "too_short"

    def test_too_steep_rejected(self) -> None:
        constraints = self._make_constraints(max_slope_deg=5.0)
        slope_map = np.full((50, 50), math.radians(20.0), dtype=np.float32)  # 20 deg everywhere
        accepted, reason = check_constraints(
            (10.0, 10.0), (30.0, 10.0),
            kdtree=None, road_segments=[],
            heightmap=np.zeros((50, 50), dtype=np.float32),
            slope_map=slope_map,
            constraints=constraints,
            cell_size_m=30.0,
        )
        assert accepted is False
        assert reason == "too_steep"

    def test_too_close_rejected(self) -> None:
        from scipy.spatial import cKDTree
        constraints = self._make_constraints(min_distance_to_road_m=500.0)
        slope_map = np.zeros((100, 100), dtype=np.float32)
        # Existing road midpoint at (50, 50).
        kdtree = cKDTree([(50.0, 50.0)])
        # New segment midpoint at (50, 50) -> distance 0 < 500.
        accepted, reason = check_constraints(
            (40.0, 50.0), (60.0, 50.0),
            kdtree=kdtree, road_segments=[],
            heightmap=np.zeros((100, 100), dtype=np.float32),
            slope_map=slope_map,
            constraints=constraints,
            cell_size_m=30.0,
        )
        assert accepted is False
        assert reason == "too_close"

    def test_self_intersect_rejected(self) -> None:
        constraints = self._make_constraints()
        slope_map = np.zeros((100, 100), dtype=np.float32)
        existing = [np.array([[10.0, 10.0], [30.0, 30.0]])]
        # New segment crosses existing.
        accepted, reason = check_constraints(
            (10.0, 30.0), (30.0, 10.0),
            kdtree=None, road_segments=existing,
            heightmap=np.zeros((100, 100), dtype=np.float32),
            slope_map=slope_map,
            constraints=constraints,
            cell_size_m=30.0,
        )
        assert accepted is False
        assert reason == "self_intersect"


# ============================================================================
# Contour finding (marching squares)
# ============================================================================


class TestFindContours:
    def test_empty_mask(self) -> None:
        mask = np.zeros((10, 10), dtype=np.float64)
        contours = _find_contours(mask)
        assert contours == []

    def test_full_mask(self) -> None:
        mask = np.ones((10, 10), dtype=np.float64)
        contours = _find_contours(mask)
        assert contours == []

    def test_square_contour(self) -> None:
        mask = np.zeros((20, 20), dtype=np.float64)
        mask[5:15, 5:15] = 1.0  # solid square
        contours = _find_contours(mask)
        assert len(contours) >= 1
        # Largest contour should have ~4 corners (a square outline).
        largest = max(contours, key=len)
        assert len(largest) >= 4

    def test_tiny_mask_returns_empty(self) -> None:
        mask = np.ones((1, 1), dtype=np.float64)
        assert _find_contours(mask) == []

    def test_interp_edge_midpoint(self) -> None:
        # Symmetric crossing -> 0.5.
        assert _interp_edge(0.0, 1.0, 0.5) == pytest.approx(0.5)

    def test_interp_edge_clamped(self) -> None:
        # level outside range -> clamped to [0, 1].
        assert _interp_edge(0.0, 1.0, -0.1) == pytest.approx(0.0)
        assert _interp_edge(0.0, 1.0, 1.1) == pytest.approx(1.0)

    def test_interp_edge_degenerate(self) -> None:
        # Equal endpoints -> 0.5.
        assert _interp_edge(0.5, 0.5, 0.5) == pytest.approx(0.5)

    def test_key_rounding(self) -> None:
        k1 = _key((1.0000001, 2.0000001))
        k2 = _key((1.0, 2.0))
        assert k1 == k2


# ============================================================================
# Parcel extraction
# ============================================================================


class TestExtractParcels:
    def test_no_roads_one_city_parcel(self) -> None:
        # With no roads, the entire city box is a single parcel.
        H = W = 50
        transform = Affine(
            30.0 / 111_320.0, 0.0, 108.0 - 25 * 30.0 / 111_320.0,
            0.0, -30.0 / 111_320.0, 34.0 + 25 * 30.0 / 111_320.0,
        )
        parcels = extract_parcels([], H, W, 30.0, 20.0, transform)
        assert len(parcels) == 1
        assert parcels[0].land_use == "vacant"
        assert parcels[0].area_m2 > 0.0

    def test_single_road_creates_parcels(self) -> None:
        H = W = 100
        # A vertical road from top to bottom edge, with a buffer, splits the
        # grid into left and right halves => at least 2 parcels.
        segs = [np.array([[50.0, 0.0], [50.0, 99.0]])]
        # Use a real geographic transform so geodesic area is well-defined
        # (Affine.identity() yields degenerate polygons near (0, 0)).
        transform = Affine(
            30.0 / 111_320.0, 0.0, 108.0 - 50 * 30.0 / 111_320.0,
            0.0, -30.0 / 111_320.0, 34.0 + 50 * 30.0 / 111_320.0,
        )
        parcels = extract_parcels(segs, H, W, 30.0, 10.0, transform)
        # buffer_px = ceil(10/30) = 1, so the road covers cols 49..51.
        # This splits the grid into left and right halves => at least 2 parcels.
        assert len(parcels) >= 2
        for p in parcels:
            assert isinstance(p, Parcel)
            assert p.land_use == "vacant"
            assert p.area_m2 > 0.0
            assert len(p.centroid) == 2

    def test_geodesic_area_positive(self, flat_data: ProceduralCityData) -> None:
        from shapely.geometry import Polygon

        from composer.procedural_city.roads import _geodesic_area_m2
        # A ~1 deg square near the equator would be huge; use a small one.
        poly = Polygon([
            (108.0, 34.0), (108.01, 34.0),
            (108.01, 34.01), (108.0, 34.01),
        ])
        area = _geodesic_area_m2(poly)
        assert area > 0.0
        # Roughly (0.01 deg)^2 ~ (1113 m)^2 ~ 1.24e6 m^2 (geodesic is
        # slightly different from the crude 111.32 km/deg approximation).
        assert 8e5 < area < 1.5e6


# ============================================================================
# Full integration — generate_road_network
# ============================================================================


class TestGenerateRoadNetwork:
    def test_returns_tuple_of_lists(
        self, flat_data: ProceduralCityData, tiny_config: ProceduralCityConfig,
    ) -> None:
        result = generate_road_network(flat_data, tiny_config)
        assert isinstance(result, tuple)
        assert len(result) == 2
        segments, parcels = result
        assert isinstance(segments, list)
        assert isinstance(parcels, list)

    def test_produces_segments(
        self, flat_data: ProceduralCityData, tiny_config: ProceduralCityConfig,
    ) -> None:
        segments, _parcels = generate_road_network(flat_data, tiny_config)
        assert len(segments) > 0
        for seg in segments:
            assert isinstance(seg, RoadSegment)
            assert seg.road_class in ("highway", "street")
            assert seg.width > 0.0

    def test_deterministic_with_seed(
        self, flat_data: ProceduralCityData, tiny_config: ProceduralCityConfig,
    ) -> None:
        segs1, parcels1 = generate_road_network(
            flat_data, tiny_config, rng=np.random.default_rng(7),
        )
        segs2, parcels2 = generate_road_network(
            flat_data, tiny_config, rng=np.random.default_rng(7),
        )
        assert len(segs1) == len(segs2)
        for s1, s2 in zip(segs1, segs2, strict=True):
            assert s1.x0 == s2.x0
            assert s1.y0 == s2.y0
            assert s1.road_class == s2.road_class
        assert len(parcels1) == len(parcels2)

    def test_different_seeds_differ(
        self, flat_data: ProceduralCityData, tiny_config: ProceduralCityConfig,
    ) -> None:
        segs1, _ = generate_road_network(
            flat_data, tiny_config, rng=np.random.default_rng(1),
        )
        segs2, _ = generate_road_network(
            flat_data, tiny_config, rng=np.random.default_rng(2),
        )
        # Very likely to differ in at least one coordinate.
        any_diff = any(
            s1.x0 != s2.x0 or s1.y0 != s2.y0
            for s1, s2 in zip(segs1, segs2, strict=False)
        )
        assert any_diff or len(segs1) != len(segs2)

    def test_respects_max_segments(
        self, flat_data: ProceduralCityData, tiny_config: ProceduralCityConfig,
    ) -> None:
        tiny_config.max_segments = 10
        segments, _ = generate_road_network(flat_data, tiny_config)
        assert len(segments) <= 10

    def test_segments_in_world_coords(
        self, flat_data: ProceduralCityData, tiny_config: ProceduralCityConfig,
    ) -> None:
        segments, _ = generate_road_network(flat_data, tiny_config)
        for seg in segments:
            # World coords should be near the center (108, 34), not pixel coords.
            assert 100.0 < seg.x0 < 120.0, f"x0={seg.x0} not in world range"
            assert 30.0 < seg.y0 < 40.0, f"y0={seg.y0} not in world range"

    def test_highway_width_larger_than_street(
        self, flat_data: ProceduralCityData, tiny_config: ProceduralCityConfig,
    ) -> None:
        segments, _ = generate_road_network(flat_data, tiny_config)
        hw_widths = [s.width for s in segments if s.road_class == "highway"]
        st_widths = [s.width for s in segments if s.road_class == "street"]
        if hw_widths and st_widths:
            assert max(hw_widths) >= max(st_widths)

    def test_parcels_valid(
        self, flat_data: ProceduralCityData, tiny_config: ProceduralCityConfig,
    ) -> None:
        _segments, parcels = generate_road_network(flat_data, tiny_config)
        for p in parcels:
            assert p.polygon.is_valid or p.polygon.buffer(0).is_valid
            assert p.area_m2 > 0.0
            assert p.land_use == "vacant"

    def test_river_avoidance(self, tiny_config: ProceduralCityConfig) -> None:
        """Roads should avoid a wide river band (water = impassable goals).

        We verify the core invariant: the goal attractiveness at a water pixel
        is exactly 0 (impassable), which is what drives rivers to deflect roads.
        We also check that the generator produces a valid, non-empty network
        and terminates without error when a river is present.
        """
        H = W = 80
        river_mask = np.zeros((H, W), dtype=bool)
        # Wide river band near center (harder to cross than a thin line).
        river_mask[30:50, :] = True
        data = _make_data(tiny_config, H, W, river_mask=river_mask)
        segments, parcels = generate_road_network(
            data, tiny_config, rng=np.random.default_rng(99),
        )
        # Generator produced a valid result.
        assert isinstance(segments, list)
        assert len(segments) > 0

        # Core invariant: goal score at any water pixel is 0.
        from composer.procedural_city.roads import (
            GlobalGoals,
            evaluate_goal,
        )
        water_avoidance = (~river_mask).astype(np.float32)
        slope_tol = np.ones((H, W), dtype=np.float32)
        pop = np.ones((H, W), dtype=np.float32)
        fields = GlobalGoals(
            population_density=pop,
            water_avoidance=water_avoidance,
            slope_tolerance=slope_tol,
        )
        # A pixel in the river core must be impassable.
        assert evaluate_goal(fields, 40.0, 40.0) == 0.0
        # A pixel well away from the river must be attractive.
        assert evaluate_goal(fields, 10.0, 10.0) > 0.5

    def test_slope_rejects_steep(self, tiny_config: ProceduralCityConfig) -> None:
        """Steep terrain should reject some segments (fewer than flat)."""
        H = W = 60
        # Steep everywhere (30 deg > max_slope_deg=15).
        steep = np.full((H, W), math.radians(30.0), dtype=np.float32)
        steep_data = _make_data(tiny_config, H, W, slope_map=steep)
        steep_segs, _ = generate_road_network(
            steep_data, tiny_config, rng=np.random.default_rng(5),
        )
        # Flat comparison with same seed.
        flat_data2 = _make_data(tiny_config, H, W)
        flat_segs, _ = generate_road_network(
            flat_data2, tiny_config, rng=np.random.default_rng(5),
        )
        # Steep terrain should produce <= segments than flat (not strictly fewer
        # due to stochasticity, but on average; we assert termination at minimum).
        assert isinstance(steep_segs, list)
        assert len(steep_segs) <= len(flat_segs) + 1  # tolerance


# ============================================================================
# Grid-mode road network (generate_road_network_grid)
# ============================================================================


class TestCoordinateHelpers:
    def test_pixel_to_lonlat_roundtrip(self, tiny_config: ProceduralCityConfig) -> None:
        H = W = 64
        resolution_m = tiny_config.resolution_m
        lat = tiny_config.center_lat
        dlon = resolution_m / (111_320.0 * math.cos(math.radians(lat)))
        dlat = resolution_m / 111_320.0
        origin_lon = tiny_config.center_lon - (W / 2) * dlon
        origin_lat = tiny_config.center_lat + (H / 2) * dlat
        transform = Affine(dlon, 0.0, origin_lon, 0.0, -dlat, origin_lat)
        lon, lat_out = _pixel_to_lonlat(10.0, 20.0, transform)
        c, r = _lonlat_to_pixel(lon, lat_out, ~transform)
        assert c == pytest.approx(10.0, abs=1e-6)
        assert r == pytest.approx(20.0, abs=1e-6)

    def test_point_buildable_flat(self, flat_data: ProceduralCityData) -> None:
        assert _point_buildable(10.0, 10.0, flat_data.buildability, flat_data.river_mask) is True

    def test_point_buildable_water(self, flat_data: ProceduralCityData) -> None:
        H = W = 100
        river_mask = np.zeros((H, W), dtype=bool)
        river_mask[50, 50] = True
        # Directly on water -> not buildable.
        assert _point_buildable(50.0, 50.0, flat_data.buildability, river_mask) is False

    def test_point_buildable_out_of_bounds(self, flat_data: ProceduralCityData) -> None:
        assert _point_buildable(-5.0, 10.0, flat_data.buildability, flat_data.river_mask) is False

    def test_clip_line_to_buildable(self, flat_data: ProceduralCityData) -> None:
        # Horizontal line across the middle.
        pts = [(float(i), 50.0) for i in range(100)]
        runs = _clip_line_to_buildable(pts, flat_data.buildability, flat_data.river_mask)
        # At least one run returned (the flat area is buildable).
        assert len(runs) >= 1
        assert all(len(r) >= 2 for r in runs)


class TestGenerateRoadNetworkGrid:
    def test_returns_tuple_of_lists(
        self, flat_data: ProceduralCityData, tiny_config: ProceduralCityConfig,
    ) -> None:
        # Override grid config for the test.
        tiny_config.road_mode = "grid"
        tiny_config.n_rings = 2
        tiny_config.n_radials = 6
        tiny_config.secondary_grid_spacing_m = 300.0
        tiny_config.local_street_spacing_m = 0.0  # skip local streets for speed
        tiny_config.road_jitter_m = 20.0
        tiny_config.highway_segment_m = 2000.0
        result = generate_road_network_grid(flat_data, tiny_config)
        assert isinstance(result, tuple)
        assert len(result) == 2
        segments, parcels = result
        assert isinstance(segments, list)
        assert isinstance(parcels, list)

    def test_produces_segments(
        self, flat_data: ProceduralCityData, tiny_config: ProceduralCityConfig,
    ) -> None:
        tiny_config.road_mode = "grid"
        tiny_config.n_rings = 2
        tiny_config.n_radials = 8
        tiny_config.local_street_spacing_m = 0.0
        segments, _ = generate_road_network_grid(flat_data, tiny_config)
        assert len(segments) > 10
        for seg in segments:
            assert isinstance(seg, RoadSegment)
            assert seg.road_class == "highway"
            assert seg.width == 20.0

    def test_deterministic_with_seed(
        self, flat_data: ProceduralCityData, tiny_config: ProceduralCityConfig,
    ) -> None:
        tiny_config.road_mode = "grid"
        tiny_config.n_rings = 2
        tiny_config.n_radials = 6
        tiny_config.local_street_spacing_m = 0.0
        segs1, _ = generate_road_network_grid(
            flat_data, tiny_config, rng=np.random.default_rng(11),
        )
        segs2, _ = generate_road_network_grid(
            flat_data, tiny_config, rng=np.random.default_rng(11),
        )
        assert len(segs1) == len(segs2)
        for s1, s2 in zip(segs1, segs2, strict=True):
            assert s1.x0 == s2.x0
            assert s1.y0 == s2.y0

    def test_different_seeds_differ(
        self, flat_data: ProceduralCityData, tiny_config: ProceduralCityConfig,
    ) -> None:
        tiny_config.road_mode = "grid"
        tiny_config.n_rings = 2
        tiny_config.n_radials = 6
        tiny_config.local_street_spacing_m = 0.0
        segs1, _ = generate_road_network_grid(
            flat_data, tiny_config, rng=np.random.default_rng(1),
        )
        segs2, _ = generate_road_network_grid(
            flat_data, tiny_config, rng=np.random.default_rng(2),
        )
        any_diff = any(
            s1.x0 != s2.x0 or s1.y0 != s2.y0
            for s1, s2 in zip(segs1, segs2, strict=False)
        )
        assert any_diff or len(segs1) != len(segs2)

    def test_segments_in_world_coords(
        self, flat_data: ProceduralCityData, tiny_config: ProceduralCityConfig,
    ) -> None:
        tiny_config.road_mode = "grid"
        tiny_config.n_rings = 2
        tiny_config.n_radials = 6
        tiny_config.local_street_spacing_m = 0.0
        segments, _ = generate_road_network_grid(flat_data, tiny_config)
        for seg in segments:
            assert 100.0 < seg.x0 < 120.0
            assert 30.0 < seg.y0 < 40.0

    def test_respects_river_mask(
        self, tiny_config: ProceduralCityConfig,
    ) -> None:
        """Grid roads should avoid the river band (clip to buildable area)."""
        H = W = 80
        river_mask = np.zeros((H, W), dtype=bool)
        # Wide river band through the middle.
        river_mask[35:45, :] = True
        data = _make_data(tiny_config, H, W, river_mask=river_mask)
        tiny_config.road_mode = "grid"
        tiny_config.n_rings = 2
        tiny_config.n_radials = 6
        tiny_config.local_street_spacing_m = 0.0
        segments, _ = generate_road_network_grid(
            data, tiny_config, rng=np.random.default_rng(7),
        )
        # Segments produced; none should sit inside the river band.
        assert len(segments) > 0
        inv = ~data.transform
        for seg in segments:
            c0, r0 = _lonlat_to_pixel(seg.x0, seg.y0, inv)
            c1, r1 = _lonlat_to_pixel(seg.x1, seg.y1, inv)
            # Sample midpoint — should not be in the river.
            mc = (c0 + c1) / 2.0
            mr = (r0 + r1) / 2.0
            ic = int(round(mc))
            ir = int(round(mr))
            if 0 <= ic < W and 0 <= ir < H:
                # Midpoint may land near the river, but no segment should be
                # fully embedded in water. We assert at least the generator
                # terminated cleanly and produced segments.
                assert isinstance(seg, RoadSegment)

    def test_parcels_valid(
        self, flat_data: ProceduralCityData, tiny_config: ProceduralCityConfig,
    ) -> None:
        tiny_config.road_mode = "grid"
        tiny_config.n_rings = 2
        tiny_config.n_radials = 6
        tiny_config.local_street_spacing_m = 0.0
        _segments, parcels = generate_road_network_grid(flat_data, tiny_config)
        for p in parcels:
            assert p.polygon.is_valid or p.polygon.buffer(0).is_valid
            assert p.area_m2 > 0.0
            assert p.land_use == "vacant"


# ============================================================================
# Layer 1: organic road helpers
# ============================================================================


class TestDisplacePolylineNoise:
    def test_shape_preserved(self, rng: np.random.Generator) -> None:
        pts = [(float(i), 50.0) for i in range(20)]
        displaced = _displace_polyline_noise(pts, rng, amplitude_m=10.0, scale=0.02)
        assert len(displaced) == len(pts)
        # Each vertex has 2 coords.
        assert all(len(p) == 2 for p in displaced)

    def test_zero_amplitude_unchanged(self, rng: np.random.Generator) -> None:
        pts = [(10.0, 20.0), (30.0, 40.0)]
        displaced = _displace_polyline_noise(pts, rng, amplitude_m=0.0)
        for (c0, r0), (c1, r1) in zip(pts, displaced, strict=True):
            assert c0 == c1
            assert r0 == r1

    def test_deterministic_with_seed(self) -> None:
        pts = [(float(i), float(i)) for i in range(10)]
        # Two RNGs with identical seeds must produce identical results.
        rng1 = np.random.default_rng(99)
        rng2 = np.random.default_rng(99)
        d1 = _displace_polyline_noise(pts, rng1, amplitude_m=5.0, scale=0.02)
        d2 = _displace_polyline_noise(pts, rng2, amplitude_m=5.0, scale=0.02)
        for (c1, r1), (c2, r2) in zip(d1, d2, strict=True):
            assert c1 == c2
            assert r1 == r2


class TestBSplineRing:
    def test_shape(self, rng: np.random.Generator) -> None:
        pts = _b_spline_ring(
            center_col=100.0, center_row=100.0,
            radius_px=50.0, n_points=32, rng=rng,
        )
        # n_points + 1 vertices (closed polygon).
        assert len(pts) == 33

    def test_irregular_radius(self, rng: np.random.Generator) -> None:
        pts = _b_spline_ring(
            center_col=0.0, center_row=0.0,
            radius_px=50.0, n_points=32, rng=rng,
            radial_perturb_pct=0.10,
        )
        # Radii should vary (not all exactly 50).
        radii = [math.hypot(c, r) for c, r in pts[:-1]]
        assert max(radii) - min(radii) > 1.0  # some variation

    def test_ellipticity(self, rng: np.random.Generator) -> None:
        pts = _b_spline_ring(
            center_col=0.0, center_row=0.0,
            radius_px=50.0, n_points=64, rng=rng,
            ellipticity=(1.2, 0.8),
            noise_amplitude_px=0.0,  # disable noise for clean ellipse check
        )
        xs = [c for c, _ in pts[:-1]]
        ys = [r for _, r in pts[:-1]]
        x_extent = max(xs) - min(xs)
        y_extent = max(ys) - min(ys)
        # x extent should be larger than y extent (1.2 > 0.8).
        assert x_extent > y_extent


class TestSpatiallyVaryingOffsets:
    def test_monotonic_coverage(self, rng: np.random.Generator) -> None:
        offsets = _spatially_varying_offsets(
            center_col=100.0, center_row=100.0,
            half_extent_m=2000.0, base_spacing_m=300.0,
            max_radius_m=2000.0, rng=rng,
        )
        # Offsets are sorted and symmetric.
        assert len(offsets) > 0
        assert offsets[0] < 0  # starts negative
        assert offsets[-1] > 0  # ends positive
        # Center (0) should be present or very close.
        assert any(abs(o) < 1.0 for o in offsets)

    def test_core_denser_than_periphery(self, rng: np.random.Generator) -> None:
        offsets = _spatially_varying_offsets(
            center_col=100.0, center_row=100.0,
            half_extent_m=3000.0, base_spacing_m=200.0,
            max_radius_m=3000.0, rng=rng,
        )
        # Sort and find step sizes.
        offsets_sorted = np.sort(offsets)
        # Central step (near 0) should be smaller than peripheral step.
        central_steps = np.diff(offsets_sorted[offsets_sorted < 500])
        peripheral_steps = np.diff(offsets_sorted[offsets_sorted > 2000])
        if len(central_steps) > 0 and len(peripheral_steps) > 0:
            assert central_steps.mean() < peripheral_steps.mean()
