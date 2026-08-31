"""building_factory — Stage 4 land_use_raster → building_type mapping.

Covers :func:`composer.building_factory.assign_building_types_from_raster`
and the :data:`~composer.building_factory.LAND_USE_MAP` constants:

* LAND_USE_MAP encoding (1=res, 2=com, 3=ind; water 0 and nodata −1 excluded).
* Water / nodata / out-of-bounds cells fall back to a random base type.
* ~10 % public reassignment of residential/commercial parcels.
* Determinism (same seed → identical output).
"""
from __future__ import annotations

from collections import Counter

import numpy as np
from affine import Affine

from composer.building_factory import (
    LAND_USE_COMMERCIAL,
    LAND_USE_INDUSTRIAL,
    LAND_USE_MAP,
    LAND_USE_NO_DATA,
    LAND_USE_RESIDENTIAL,
    LAND_USE_WATER,
    assign_building_types_from_raster,
)

# ============================================================================
# Constants
# ============================================================================


def test_land_use_map_encoding() -> None:
    """Confirmed LAND_USE_MAP = {1: res, 2: com, 3: ind}."""
    assert LAND_USE_MAP == {1: "residential", 2: "commercial", 3: "industrial"}


def test_water_and_nodata_constants() -> None:
    assert LAND_USE_WATER == 0
    assert LAND_USE_RESIDENTIAL == 1
    assert LAND_USE_COMMERCIAL == 2
    assert LAND_USE_INDUSTRIAL == 3
    assert np.int8(-1) == LAND_USE_NO_DATA


# ============================================================================
# Helpers
# ============================================================================


def _transform() -> Affine:
    """10x10 grid, origin (108.0, 34.0), 0.001 deg/pixel."""
    return Affine(0.001, 0.0, 108.0, 0.0, -0.001, 34.0)


def _raster() -> np.ndarray:
    """4-band raster: col 0-2 water, 3-5 res, 6-7 com, 8-9 ind."""
    H = W = 10
    raster = np.zeros((H, W), dtype=np.int8)
    raster[:, 3:6] = 1
    raster[:, 6:8] = 2
    raster[:, 8:10] = 3
    return raster


def _centroid_in_col(col: float) -> tuple[np.ndarray, np.ndarray]:
    """Return (lons, lats) landing on pixel column *col* (row 5)."""
    lon = 108.0 + col * 0.001 + 0.0005
    lat = 34.0 - 5 * 0.001 - 0.0005
    return np.array([lon]), np.array([lat])


# ============================================================================
# Mapping
# ============================================================================


class TestMapping:
    def test_residential_band(self) -> None:
        lons, lats = _centroid_in_col(4.0)  # col 4 → residential
        types = assign_building_types_from_raster(
            _raster(), lons, lats, _transform(), np.random.default_rng(1)
        )
        assert types == ["residential"]

    def test_commercial_band(self) -> None:
        lons, lats = _centroid_in_col(6.5)  # col 6 → commercial
        types = assign_building_types_from_raster(
            _raster(), lons, lats, _transform(), np.random.default_rng(1)
        )
        assert types == ["commercial"]

    def test_industrial_band(self) -> None:
        lons, lats = _centroid_in_col(8.5)  # col 8 → industrial
        types = assign_building_types_from_raster(
            _raster(), lons, lats, _transform(), np.random.default_rng(1)
        )
        assert types == ["industrial"]

    def test_water_falls_back_to_base_type(self) -> None:
        """Water (0) cells are excluded → random base type (not 'water')."""
        lons, lats = _centroid_in_col(1.0)  # col 1 → water
        types = assign_building_types_from_raster(
            _raster(), lons, lats, _transform(), np.random.default_rng(1)
        )
        assert types[0] in ("residential", "commercial", "industrial")

    def test_nodata_falls_back_to_base_type(self) -> None:
        """Nodata (−1) cells are excluded → random base type."""
        nd = np.full((10, 10), LAND_USE_NO_DATA, dtype=np.int8)
        lons, lats = _centroid_in_col(5.0)
        types = assign_building_types_from_raster(
            nd, lons, lats, _transform(), np.random.default_rng(1)
        )
        assert types[0] in ("residential", "commercial", "industrial")

    def test_out_of_bounds_falls_back(self) -> None:
        """Centroids outside the raster extent fall back to a base type."""
        lons = np.array([108.5])  # far right of the 10-px grid
        lats = np.array([33.995])
        types = assign_building_types_from_raster(
            _raster(), lons, lats, _transform(), np.random.default_rng(1)
        )
        assert types[0] in ("residential", "commercial", "industrial")


# ============================================================================
# Public reassignment
# ============================================================================


class TestPublicReassignment:
    def test_ten_percent_reassignment(self) -> None:
        """~10 % of residential parcels become public."""
        big = np.zeros((100, 100), dtype=np.int8)
        big[:, :] = 1  # all residential
        tf = Affine(0.001, 0.0, 108.0, 0.0, -0.001, 34.0)
        rng = np.random.default_rng(7)
        lons = 108.0 + (np.arange(1000) % 100) * 0.001 + 0.0005
        lats = 34.0 - (np.arange(1000) // 100) * 0.001 - 0.0005
        types = assign_building_types_from_raster(big, lons, lats, tf, rng)
        c = Counter(types)
        assert c["public"] > 0
        # 10 % of 1000 = 100; allow wide tolerance for the stochastic draw.
        assert 50 < c["public"] < 150

    def test_public_only_from_residential_and_commercial(self) -> None:
        """Industrial parcels are never reassigned to public."""
        big = np.zeros((100, 100), dtype=np.int8)
        big[:, :] = 3  # all industrial
        tf = Affine(0.001, 0.0, 108.0, 0.0, -0.001, 34.0)
        rng = np.random.default_rng(7)
        lons = 108.0 + (np.arange(500) % 100) * 0.001 + 0.0005
        lats = 34.0 - (np.arange(500) // 100) * 0.001 - 0.0005
        types = assign_building_types_from_raster(big, lons, lats, tf, rng)
        c = Counter(types)
        assert c.get("public", 0) == 0
        assert c["industrial"] == 500

    def test_zero_fraction_disables_reassignment(self) -> None:
        """public_reassign_fraction=0 → no public buildings."""
        big = np.zeros((50, 50), dtype=np.int8)
        big[:, :] = 1
        tf = Affine(0.001, 0.0, 108.0, 0.0, -0.001, 34.0)
        rng = np.random.default_rng(7)
        lons = 108.0 + (np.arange(200) % 50) * 0.001 + 0.0005
        lats = 34.0 - (np.arange(200) // 50) * 0.001 - 0.0005
        types = assign_building_types_from_raster(
            big, lons, lats, tf, rng, public_reassign_fraction=0.0
        )
        assert all(t == "residential" for t in types)


# ============================================================================
# Determinism
# ============================================================================


class TestDeterminism:
    def test_same_seed_same_output(self) -> None:
        big = np.zeros((50, 50), dtype=np.int8)
        big[:, :] = 1
        tf = Affine(0.001, 0.0, 108.0, 0.0, -0.001, 34.0)
        lons = 108.0 + (np.arange(200) % 50) * 0.001 + 0.0005
        lats = 34.0 - (np.arange(200) // 50) * 0.001 - 0.0005
        rng1 = np.random.default_rng(99)
        rng2 = np.random.default_rng(99)
        t1 = assign_building_types_from_raster(big, lons, lats, tf, rng1)
        t2 = assign_building_types_from_raster(big, lons, lats, tf, rng2)
        assert t1 == t2

    def test_empty_input_returns_empty(self) -> None:
        types = assign_building_types_from_raster(
            _raster(),
            np.array([], dtype=float),
            np.array([], dtype=float),
            _transform(),
            np.random.default_rng(1),
        )
        assert types == []
