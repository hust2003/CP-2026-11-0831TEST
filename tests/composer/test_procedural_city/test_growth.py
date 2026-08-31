"""Tests for Stage 6: SLEUTH urban growth cellular automaton (optional).

Covers:
* Road gravity field (compute_road_gravity_field) — shape, range, decay.
* Vectorized transition probability (compute_transition_prob_vectorized) —
  shape, range, EXCLUSION used directly, slope resistance.
* Edge growth (compute_edge_growth) — only non-urban adjacent cells fire.
* Road-influenced growth (compute_road_influenced) — only near-road cells.
* Urban area (urban_area_km2) — cell count × area.
* Self-modification (self_modify_coeffs) — coefficient response to mismatch.
* Seed + exclusion construction (make_urban_seed, make_exclusion_mask).
* Full pipeline (sleuth_growth) — output types, series lengths, determinism,
  monotonicity, self-modification path.
"""

from __future__ import annotations

import numpy as np
import pytest

from composer.procedural_city.config import ProceduralCityConfig
from composer.procedural_city.growth import (
    SleuthResult,
    compute_edge_growth,
    compute_road_gravity_field,
    compute_road_influenced,
    compute_transition_prob_vectorized,
    make_exclusion_mask,
    make_urban_seed,
    self_modify_coeffs,
    sleuth_growth,
    urban_area_km2,
)

# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture
def growth_config() -> ProceduralCityConfig:
    """Config tuned for fast, deterministic growth tests."""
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
        # Stage 6 SLEUTH coefficients.
        sleuth_enabled=True,
        sleuth_n_years=5,
        sleuth_seed_radius_m=500.0,
        sleuth_cell_size_m=50.0,
        sleuth_diffusion=0.3,
        sleuth_breed=0.1,
        sleuth_spread=0.4,
        sleuth_road_gravity=0.2,
        sleuth_road_gravity_length=3.0,
        sleuth_road_gravity_radius=3,
        sleuth_slope_critical_deg=45.0,
        sleuth_slope_exponent=2.0,
        sleuth_self_modify=False,
        sleuth_monte_carlo_runs=3,
        urban_threshold=0.5,
    )


def _flat_rasters(
    H: int = 64, W: int = 64
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return (slope_deg, exclusion, road_mask, heightmap) for flat terrain."""
    slope_deg = np.zeros((H, W), dtype=np.float32)
    exclusion = np.ones((H, W), dtype=np.float32)
    road_mask = np.zeros((H, W), dtype=bool)
    heightmap = np.zeros((H, W), dtype=np.float32)
    return slope_deg, exclusion, road_mask, heightmap


@pytest.fixture
def rng() -> np.random.Generator:
    return np.random.default_rng(99)


# ============================================================================
# Road gravity field
# ============================================================================


class TestRoadGravityField:
    def test_shape_and_range(self) -> None:
        H = W = 32
        road_mask = np.zeros((H, W), dtype=bool)
        road_mask[16, 16] = True
        field = compute_road_gravity_field(road_mask, 3.0, 3)
        assert field.shape == (H, W)
        assert field.dtype == np.float32
        assert np.all(field >= 0.0) and np.all(field <= 1.0)

    def test_onroad_cell_is_maximum(self) -> None:
        H = W = 32
        road_mask = np.zeros((H, W), dtype=bool)
        road_mask[16, 16] = True
        field = compute_road_gravity_field(road_mask, 3.0, 3)
        # The road cell itself has the highest gravity (dist=0 → exp(0)=1).
        assert field[16, 16] == pytest.approx(1.0, abs=1e-5)
        assert field[16, 16] == pytest.approx(field.max(), abs=1e-5)

    def test_decays_with_distance(self) -> None:
        H = W = 64
        road_mask = np.zeros((H, W), dtype=bool)
        road_mask[32, 32] = True
        field = compute_road_gravity_field(road_mask, 3.0, 5)
        # Gravity at a near cell exceeds that at a far cell.
        assert field[32, 34] > field[32, 50]

    def test_zero_outside_search_window(self) -> None:
        H = W = 64
        road_mask = np.zeros((H, W), dtype=bool)
        road_mask[32, 32] = True
        field = compute_road_gravity_field(road_mask, 3.0, 3)
        # Corner is > 3 cells away from the road → zero.
        assert field[0, 0] == 0.0

    def test_no_roads_yields_zero(self) -> None:
        road_mask = np.zeros((32, 32), dtype=bool)
        field = compute_road_gravity_field(road_mask, 3.0, 3)
        np.testing.assert_array_equal(field, 0.0)


# ============================================================================
# Transition probability (vectorized)
# ============================================================================


class TestTransitionProb:
    def test_shape_and_range(self, rng: np.random.Generator) -> None:
        H = W = 32
        slope_deg, exclusion, road_mask, _ = _flat_rasters(H, W)
        road_gravity = compute_road_gravity_field(road_mask, 3.0, 3)
        urban_t = np.zeros((H, W), dtype=bool)
        urban_t[16, 16] = True
        coeffs = {
            "diffusion": 0.3,
            "breed": 0.1,
            "spread": 0.4,
            "road_gravity": 0.2,
        }
        slope_penalty = np.ones((H, W), dtype=np.float32)
        p = compute_transition_prob_vectorized(
            urban_t, slope_penalty, exclusion, road_gravity, coeffs, 0.5
        )
        assert p.shape == (H, W)
        assert p.dtype == np.float32
        assert np.all(p >= 0.0) and np.all(p <= 1.0)

    def test_exclusion_used_directly(self) -> None:
        """EXCLUSION = exclusion_mask directly: excluded cells get P=0."""
        H = W = 32
        slope_deg, _, road_mask, _ = _flat_rasters(H, W)
        road_gravity = compute_road_gravity_field(road_mask, 3.0, 3)
        urban_t = np.zeros((H, W), dtype=bool)
        urban_t[16, 16] = True
        coeffs = {
            "diffusion": 0.5,
            "breed": 0.5,
            "spread": 0.5,
            "road_gravity": 0.5,
        }
        slope_penalty = np.ones((H, W), dtype=np.float32)
        # Fully excluded mask → all probabilities zero.
        excluded = np.zeros((H, W), dtype=np.float32)
        p = compute_transition_prob_vectorized(
            urban_t, slope_penalty, excluded, road_gravity, coeffs, 0.5
        )
        np.testing.assert_array_equal(p, 0.0)

    def test_developable_keeps_probability(self) -> None:
        """Developable cells (exclusion=1) near urban get positive probability."""
        H = W = 32
        _, _, road_mask, _ = _flat_rasters(H, W)
        # Strong road gravity everywhere to boost ROAD_GRAVITY term.
        road_gravity = np.ones((H, W), dtype=np.float32)
        urban_t = np.zeros((H, W), dtype=bool)
        # A block of urban cells so neighbors have high urban_fraction.
        urban_t[15:18, 15:18] = True
        coeffs = {
            "diffusion": 0.5,
            "breed": 0.5,
            "spread": 0.5,
            "road_gravity": 0.5,
        }
        slope_penalty = np.ones((H, W), dtype=np.float32)
        exclusion = np.ones((H, W), dtype=np.float32)
        p = compute_transition_prob_vectorized(
            urban_t, slope_penalty, exclusion, road_gravity, coeffs, 0.5
        )
        # The cell adjacent to the urban block should have positive probability.
        assert p[14, 16] > 0.0

    def test_slope_resistance(self) -> None:
        """Steep slope (θ ≥ θ_max) drives slope_penalty → 0 → P → 0."""
        H = W = 32
        _, exclusion, road_mask, _ = _flat_rasters(H, W)
        road_gravity = np.ones((H, W), dtype=np.float32)
        urban_t = np.zeros((H, W), dtype=bool)
        urban_t[16, 16] = True
        coeffs = {
            "diffusion": 0.5,
            "breed": 0.5,
            "spread": 0.5,
            "road_gravity": 0.5,
        }
        # Steep everywhere: slope_penalty = 0.
        slope_penalty = np.zeros((H, W), dtype=np.float32)
        p = compute_transition_prob_vectorized(
            urban_t, slope_penalty, exclusion, road_gravity, coeffs, 0.5
        )
        np.testing.assert_array_equal(p, 0.0)


# ============================================================================
# Edge growth (R3)
# ============================================================================


class TestEdgeGrowth:
    def test_only_nonurban_adjacent_fire(self, rng: np.random.Generator) -> None:
        H = W = 32
        urban_t = np.zeros((H, W), dtype=bool)
        urban_t[16, 16] = True
        p_grid = np.ones((H, W), dtype=np.float32)
        fire = compute_edge_growth(urban_t, p_grid, 1.0, rng)
        # No already-urban cell should fire.
        assert np.all(fire <= (~urban_t))
        # Only cells adjacent to urban can fire (within 1 cell).
        # The urban cell itself must not fire.
        assert fire[16, 16] == False  # noqa: E712

    def test_full_spread_fires_all_adjacent(self, rng: np.random.Generator) -> None:
        """With p=1.0 and spread_coeff=1.0, every adjacent non-urban cell fires."""
        H = W = 32
        urban_t = np.zeros((H, W), dtype=bool)
        urban_t[16, 16] = True
        p_grid = np.ones((H, W), dtype=np.float32)
        fire = compute_edge_growth(urban_t, p_grid, 1.0, rng)
        # The 8 Moore neighbors of (16,16) should all fire.
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                assert fire[16 + dy, 16 + dx]

    def test_zero_spread_fires_nothing(self, rng: np.random.Generator) -> None:
        H = W = 32
        urban_t = np.zeros((H, W), dtype=bool)
        urban_t[16, 16] = True
        p_grid = np.ones((H, W), dtype=np.float32)
        fire = compute_edge_growth(urban_t, p_grid, 0.0, rng)
        np.testing.assert_array_equal(fire, False)  # noqa: E712


# ============================================================================
# Road-influenced growth (R4)
# ============================================================================


class TestRoadInfluenced:
    def test_only_nearroad_nonurban_fire(self, rng: np.random.Generator) -> None:
        H = W = 32
        urban_t = np.zeros((H, W), dtype=bool)
        road_gravity = np.zeros((H, W), dtype=np.float32)
        road_gravity[10, 10] = 1.0
        p_grid = np.ones((H, W), dtype=np.float32)
        fire = compute_road_influenced(urban_t, road_gravity, p_grid, 1.0, rng)
        # No already-urban cell fires (none are urban here, but invariant holds).
        assert np.all(fire <= (~urban_t))
        # Cells far from the road (gravity=0) must not fire.
        assert fire[0, 0] == False  # noqa: E712

    def test_zero_coeff_fires_nothing(self, rng: np.random.Generator) -> None:
        H = W = 32
        urban_t = np.zeros((H, W), dtype=bool)
        road_gravity = np.ones((H, W), dtype=np.float32)
        p_grid = np.ones((H, W), dtype=np.float32)
        fire = compute_road_influenced(urban_t, road_gravity, p_grid, 0.0, rng)
        np.testing.assert_array_equal(fire, False)  # noqa: E712


# ============================================================================
# Urban area
# ============================================================================


class TestUrbanArea:
    def test_empty_is_zero(self) -> None:
        mask = np.zeros((32, 32), dtype=bool)
        assert urban_area_km2(mask, 50.0) == 0.0

    def test_single_cell(self) -> None:
        mask = np.zeros((32, 32), dtype=bool)
        mask[5, 5] = True
        # 1 cell × (50 m)^2 = 2500 m² = 0.0025 km².
        assert urban_area_km2(mask, 50.0) == pytest.approx(0.0025)

    def test_count_linear(self) -> None:
        mask = np.zeros((10, 10), dtype=bool)
        mask[0, :5] = True
        # 5 cells × (100 m)^2 = 5 × 0.01 km² = 0.05 km².
        assert urban_area_km2(mask, 100.0) == pytest.approx(0.05)


# ============================================================================
# Self-modification
# ============================================================================


class TestSelfModify:
    def test_no_target_unchanged(self) -> None:
        coeffs = {
            "diffusion": 0.3,
            "breed": 0.1,
            "spread": 0.4,
            "road_gravity": 0.2,
        }
        result = self_modify_coeffs(coeffs, [1.0, 1.1], None, 1)
        assert result == coeffs

    def test_actual_exceeded_increases_coeffs(self) -> None:
        """Actual growth > modeled growth → coefficients increase."""
        coeffs = {
            "diffusion": 0.3,
            "breed": 0.1,
            "spread": 0.4,
            "road_gravity": 0.2,
        }
        # Actual: area 1.0 → 2.0 (rate=1.0). Target: 1.0 → 1.1 (rate=0.1).
        # ramp = (1.0 − 0.1)/0.1 = 9.0 → (1+ramp)=10 → clip to 1.0.
        result = self_modify_coeffs(
            coeffs, [1.0, 2.0], [1.0, 1.1], 1
        )
        for key in coeffs:
            assert result[key] >= coeffs[key]
            assert result[key] <= 1.0

    def test_actual_lower_decreases_coeffs(self) -> None:
        """Actual growth < modeled growth → coefficients decrease."""
        coeffs = {
            "diffusion": 0.5,
            "breed": 0.5,
            "spread": 0.5,
            "road_gravity": 0.5,
        }
        # Actual: 2.0 → 2.1 (rate=0.05). Target: 1.0 → 2.0 (rate=1.0).
        # ramp = (0.05 − 1.0)/1.0 = −0.95 → (1+ramp)=0.05.
        result = self_modify_coeffs(
            coeffs, [2.0, 2.1], [1.0, 2.0], 1
        )
        for key in coeffs:
            assert result[key] <= coeffs[key]
            assert result[key] >= 0.0

    def test_year_zero_unchanged(self) -> None:
        coeffs = {
            "diffusion": 0.3,
            "breed": 0.1,
            "spread": 0.4,
            "road_gravity": 0.2,
        }
        result = self_modify_coeffs(coeffs, [1.0], [1.0, 1.1], 0)
        assert result == coeffs

    def test_modeled_rate_zero_unchanged(self) -> None:
        """If modeled_rate == 0, coefficients are returned unchanged."""
        coeffs = {
            "diffusion": 0.3,
            "breed": 0.1,
            "spread": 0.4,
            "road_gravity": 0.2,
        }
        # Target flat: 1.0 → 1.0 → modeled_rate = 0.
        result = self_modify_coeffs(
            coeffs, [1.0, 1.1], [1.0, 1.0], 1
        )
        assert result == coeffs


# ============================================================================
# Seed + exclusion construction
# ============================================================================


class TestSeedConstruction:
    def test_seed_at_center(self, growth_config: ProceduralCityConfig) -> None:
        H = W = 64
        land_use = np.zeros((H, W), dtype=np.int8)
        seed = make_urban_seed(growth_config, land_use)
        assert seed.shape == (H, W)
        assert seed.dtype == bool
        # Center cell must be urban.
        assert seed[H // 2, W // 2]
        # Some cells are urban (seed is non-empty).
        assert seed.any()

    def test_seed_respects_exclusion(
        self, growth_config: ProceduralCityConfig
    ) -> None:
        H = W = 64
        land_use = np.zeros((H, W), dtype=np.int8)
        # Fully excluded mask → seed should be empty (all cells removed).
        exclusion = np.zeros((H, W), dtype=np.float32)
        seed = make_urban_seed(growth_config, land_use, exclusion)
        assert seed.sum() == 0

    def test_seed_respects_slope(
        self, growth_config: ProceduralCityConfig
    ) -> None:
        H = W = 64
        land_use = np.zeros((H, W), dtype=np.int8)
        # Everywhere steep (90° > 45° critical) → seed empty.
        slope_deg = np.full((H, W), 90.0, dtype=np.float32)
        seed = make_urban_seed(
            growth_config, land_use, slope_map_deg=slope_deg
        )
        assert seed.sum() == 0


class TestExclusionMask:
    def test_water_forced_to_zero(self) -> None:
        buildability = np.ones((32, 32), dtype=np.float32)
        river = np.zeros((32, 32), dtype=bool)
        river[10, 10] = True
        exclusion = make_exclusion_mask(buildability, river)
        assert exclusion[10, 10] == 0.0
        assert exclusion[0, 0] == 1.0

    def test_nonwater_keeps_buildability(self) -> None:
        buildability = np.full((16, 16), 0.7, dtype=np.float32)
        river = np.zeros((16, 16), dtype=bool)
        exclusion = make_exclusion_mask(buildability, river)
        np.testing.assert_allclose(exclusion, 0.7)


# ============================================================================
# Full pipeline: sleuth_growth
# ============================================================================


class TestSleuthGrowth:
    def _make_seed(self, H: int, W: int) -> np.ndarray:
        seed = np.zeros((H, W), dtype=bool)
        seed[H // 2, W // 2] = True
        return seed

    def test_output_types(self, growth_config: ProceduralCityConfig) -> None:
        H = W = 32
        slope_deg, exclusion, road_mask, heightmap = _flat_rasters(H, W)
        seed = self._make_seed(H, W)
        result = sleuth_growth(
            growth_config,
            seed,
            slope_deg,
            exclusion,
            road_mask,
            heightmap,
            rng=np.random.default_rng(7),
        )
        assert isinstance(result, SleuthResult)
        assert isinstance(result.urban_masks, list)
        assert isinstance(result.coefficients_final, dict)
        assert isinstance(result.urban_area_km2_series, list)
        assert isinstance(result.growth_rate_series, list)

    def test_series_lengths(self, growth_config: ProceduralCityConfig) -> None:
        H = W = 32
        slope_deg, exclusion, road_mask, heightmap = _flat_rasters(H, W)
        seed = self._make_seed(H, W)
        result = sleuth_growth(
            growth_config,
            seed,
            slope_deg,
            exclusion,
            road_mask,
            heightmap,
            rng=np.random.default_rng(7),
        )
        n = growth_config.sleuth_n_years
        assert len(result.urban_masks) == n + 1
        assert len(result.urban_area_km2_series) == n + 1
        assert len(result.growth_rate_series) == n + 1
        # First growth rate is 0.0 (no prior year).
        assert result.growth_rate_series[0] == 0.0

    def test_seed_preserved_in_output(
        self, growth_config: ProceduralCityConfig
    ) -> None:
        H = W = 32
        slope_deg, exclusion, road_mask, heightmap = _flat_rasters(H, W)
        seed = self._make_seed(H, W)
        result = sleuth_growth(
            growth_config,
            seed,
            slope_deg,
            exclusion,
            road_mask,
            heightmap,
            rng=np.random.default_rng(7),
        )
        # Index 0 of urban_masks is the seed.
        np.testing.assert_array_equal(result.urban_masks[0], seed)

    def test_monotonic_area(self, growth_config: ProceduralCityConfig) -> None:
        """Urban area is non-decreasing across years (cells only urbanize)."""
        H = W = 32
        slope_deg, exclusion, road_mask, heightmap = _flat_rasters(H, W)
        seed = self._make_seed(H, W)
        result = sleuth_growth(
            growth_config,
            seed,
            slope_deg,
            exclusion,
            road_mask,
            heightmap,
            rng=np.random.default_rng(7),
        )
        areas = result.urban_area_km2_series
        for i in range(1, len(areas)):
            assert areas[i] >= areas[i - 1] - 1e-9

    def test_determinism(self, growth_config: ProceduralCityConfig) -> None:
        """Same seed + same RNG → identical trajectory."""
        H = W = 32
        slope_deg, exclusion, road_mask, heightmap = _flat_rasters(H, W)
        seed = self._make_seed(H, W)
        r1 = sleuth_growth(
            growth_config,
            seed,
            slope_deg,
            exclusion,
            road_mask,
            heightmap,
            rng=np.random.default_rng(123),
        )
        r2 = sleuth_growth(
            growth_config,
            seed,
            slope_deg,
            exclusion,
            road_mask,
            heightmap,
            rng=np.random.default_rng(123),
        )
        np.testing.assert_allclose(
            r1.urban_area_km2_series, r2.urban_area_km2_series
        )
        assert r1.coefficients_final == r2.coefficients_final

    def test_urban_grows_with_roads(
        self, growth_config: ProceduralCityConfig
    ) -> None:
        """With roads + positive coefficients, urban area increases."""
        H = W = 32
        slope_deg, exclusion, _, heightmap = _flat_rasters(H, W)
        # A road through the center.
        road_mask = np.zeros((H, W), dtype=bool)
        road_mask[H // 2, :] = True
        seed = self._make_seed(H, W)
        result = sleuth_growth(
            growth_config,
            seed,
            slope_deg,
            exclusion,
            road_mask,
            heightmap,
            rng=np.random.default_rng(5),
        )
        # Final area strictly exceeds the seed area.
        assert result.urban_area_km2_series[-1] > result.urban_area_km2_series[0]

    def test_self_modify_path(
        self, growth_config: ProceduralCityConfig
    ) -> None:
        """Self-modification runs without error and returns valid coeffs."""
        growth_config.sleuth_self_modify = True
        H = W = 32
        slope_deg, exclusion, road_mask, heightmap = _flat_rasters(H, W)
        seed = self._make_seed(H, W)
        # Target curve: linear growth from seed area to 2× seed area.
        a0 = urban_area_km2(seed, growth_config.sleuth_cell_size_m)
        target = [a0 * (1.0 + i / growth_config.sleuth_n_years) for i in range(
            growth_config.sleuth_n_years + 1
        )]
        result = sleuth_growth(
            growth_config,
            seed,
            slope_deg,
            exclusion,
            road_mask,
            heightmap,
            rng=np.random.default_rng(11),
            target_growth_curve=target,
        )
        # All coefficients remain in [0, 1].
        for key, value in result.coefficients_final.items():
            assert 0.0 <= value <= 1.0, f"{key}={value} out of range"

    def test_coefficients_final_keys(
        self, growth_config: ProceduralCityConfig
    ) -> None:
        H = W = 32
        slope_deg, exclusion, road_mask, heightmap = _flat_rasters(H, W)
        seed = self._make_seed(H, W)
        result = sleuth_growth(
            growth_config,
            seed,
            slope_deg,
            exclusion,
            road_mask,
            heightmap,
            rng=np.random.default_rng(7),
        )
        assert set(result.coefficients_final.keys()) == {
            "diffusion",
            "breed",
            "spread",
            "road_gravity",
        }
