"""Tests for composer.zone_partition zone-count scaling (S3 T2).

Spec v2 §3.2: ``_MAX_ZONES`` 20 → 100, ``recommended_max_zones``
re-calibrated so 西安 (543,275 buildings) lands in 50–100 zones, and the
OPTICS input is grid-downsampled to ≤100k representative centroids.
"""

from __future__ import annotations

import numpy as np
import pyproj

from composer.zone_partition import (
    _MAX_ZONES,
    MAX_ZONES,
    grid_downsample,
    recommended_max_zones,
)

_UTM = pyproj.CRS("EPSG:32649")  # UTM 49N（西安）
_WGS84 = pyproj.CRS("EPSG:4326")
_TO_WGS84 = pyproj.Transformer.from_crs(_UTM, _WGS84, always_xy=True)
_TO_UTM = pyproj.Transformer.from_crs(_WGS84, _UTM, always_xy=True)

_BASE_X, _BASE_Y = 600_000.0, 3_900_000.0


def _lonlat(x_m: np.ndarray, y_m: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """UTM-metre offsets relative to the 西安 base point → WGS84 arrays."""
    lon, lat = _TO_WGS84.transform(
        np.asarray(x_m, dtype=float) + _BASE_X,
        np.asarray(y_m, dtype=float) + _BASE_Y,
    )
    return np.asarray(lon), np.asarray(lat)


def _utm(lon: np.ndarray, lat: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Forward UTM projection (assertion helper, metres relative to base)."""
    x, y = _TO_UTM.transform(lon, lat)
    return np.asarray(x) - _BASE_X, np.asarray(y) - _BASE_Y


# ---------------------------------------------------------------------------
# Zone-count scaling
# ---------------------------------------------------------------------------


def test_max_zones_ceiling_is_100() -> None:
    assert _MAX_ZONES == 100
    assert MAX_ZONES == 100


def test_recommended_max_zones_xian_in_50_100_band() -> None:
    assert recommended_max_zones(543_275) == 54
    assert 50 <= recommended_max_zones(543_275) <= 100


def test_recommended_max_zones_clamps_to_band() -> None:
    assert recommended_max_zones(1_000_000) == 100  # 上限可达
    assert recommended_max_zones(37_000) == 4  # 下限保持
    assert recommended_max_zones(20_000) == 4


# ---------------------------------------------------------------------------
# Grid downsampling
# ---------------------------------------------------------------------------


def test_grid_downsample_identity_below_cap() -> None:
    """n ≤ max_points: unchanged points, identity mapping."""
    lon = np.array([109.0, 109.001, 109.002])
    lat = np.array([34.0, 34.001, 34.002])
    s_lon, s_lat, cell_of = grid_downsample(lon, lat)
    np.testing.assert_array_equal(s_lon, lon)
    np.testing.assert_array_equal(s_lat, lat)
    np.testing.assert_array_equal(cell_of, np.arange(3))


def test_grid_downsample_merges_cell_members() -> None:
    """5 points in 3 UTM cells capped at 2 representatives: cell means + map."""
    x = np.array([0.0, 10.0, 60.0, 70.0, 200.0])  # cells [0,50) [50,100) [200,250)
    y = np.zeros(5)
    lon, lat = _lonlat(x, y)
    s_lon, s_lat, cell_of = grid_downsample(lon, lat, max_points=2)
    assert len(s_lon) == 2
    np.testing.assert_array_equal(cell_of, [0, 0, 0, 0, 1])
    sx, sy = _utm(s_lon, s_lat)
    assert abs(sx[0] - 35.0) < 1e-3  # mean of the four left points
    assert abs(sy[0]) < 1e-3
    assert abs(sx[1] - 200.0) < 1e-3
    assert abs(sy[1]) < 1e-3


def test_grid_downsample_caps_at_100k_points() -> None:
    """A 25 km × 25 km city lattice (400×400 = 160k points, one per 50 m
    cell) must come back with ≤100k representatives."""
    side = np.arange(0, 20_000, 50)  # 0..19950 → 400 per side → 160k points
    gx, gy = np.meshgrid(side, side)
    lon, lat = _lonlat(gx.ravel(), gy.ravel())
    s_lon, s_lat, cell_of = grid_downsample(lon, lat)
    assert len(s_lon) <= 100_000
    assert len(s_lon) < len(lon)
    assert len(cell_of) == len(lon)
    assert cell_of.min() == 0
    assert cell_of.max() == len(s_lon) - 1


def test_grid_downsample_deterministic() -> None:
    x = np.array([0.0, 10.0, 60.0, 70.0, 200.0])
    lon, lat = _lonlat(x, np.zeros(5))
    a = grid_downsample(lon, lat, max_points=2)
    b = grid_downsample(lon, lat, max_points=2)
    np.testing.assert_array_equal(a[0], b[0])
    np.testing.assert_array_equal(a[1], b[1])
    np.testing.assert_array_equal(a[2], b[2])
