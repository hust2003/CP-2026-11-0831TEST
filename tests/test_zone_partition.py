"""Tests for ``composer/zone_partition.py`` — OPTICS partitioning + the
dynamic zone-count cap ``recommended_max_zones``.

The dynamic cap replaces the old fixed ``MAX_ZONES = 12`` so that a 37k-building
town keeps ~4 zones while a 540k-building city keeps ~13.  These tests lock in
the scaling formula and its clamp band.
"""

from __future__ import annotations

import numpy as np
import pytest

from composer.zone_partition import (
    _MAX_ZONES,
    _MIN_ZONES,
    merge_small_zones,
    partition_zones,
    recommended_max_zones,
)

# ---------------------------------------------------------------------------
# recommended_max_zones — scaling formula
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "n_buildings, expected",
    [
        (0, _MIN_ZONES),          # degenerate → floor
        (10_000, _MIN_ZONES),     # tiny town → floor (4)
        (37_000, _MIN_ZONES),     # 乌海 / 酒泉 scale → floor (4)
        (80_000, 8),              # 80k / 10k = 8（S3 后 _BUILDINGS_PER_ZONE 40k→10k）
        (160_000, 16),            # 160k / 10k = 16
        (254_000, 25),            # 沈阳 scale
        (260_000, 26),            # 济南 scale
        (400_000, 40),            # 400k / 10k = 40
        (540_000, 54),            # 西安 / 武汉 scale（xian 实测 54）
        (600_000, 60),            # 600k / 10k = 60
        (800_000, 80),            # 800k / 10k = 80
        (812_000, 81),            # 成都 scale
        (2_000_000, _MAX_ZONES),  # mega-city → ceiling (100)
    ],
)
def test_recommended_max_zones_scales_with_city_size(
    n_buildings: int, expected: int,
) -> None:
    """Zone-count cap grows with building count, clamped to [MIN, MAX]."""
    assert recommended_max_zones(n_buildings) == expected


def test_recommended_max_zones_respects_clamp_band() -> None:
    """Never returns below the floor or above the ceiling."""
    assert recommended_max_zones(1) >= _MIN_ZONES
    assert recommended_max_zones(100) == _MIN_ZONES
    assert recommended_max_zones(10_000_000) == _MAX_ZONES


# ---------------------------------------------------------------------------
# merge_small_zones — dynamic cap is honoured
# ---------------------------------------------------------------------------

def _fake_labels(n: int, n_zones: int) -> np.ndarray:
    """Deterministic labels: building i → zone (i * n_zones // n)."""
    return np.array([min(i * n_zones // n, n_zones - 1) for i in range(n)])


def test_merge_small_zones_respects_dynamic_cap() -> None:
    """With a dynamic cap of 6, a 254k-building city keeps ≤ 6 zones."""
    n = 254_000
    labels = _fake_labels(n, 50)  # start with 50 micro-zones
    xs = np.random.default_rng(0).random(n) * 1e5
    ys = np.random.default_rng(1).random(n) * 1e5

    merged = merge_small_zones(labels, xs, ys, max_zones=6)
    assert len(set(merged)) <= 6
    # Labels are relabelled contiguously 0..K-1.
    assert set(merged) == set(range(len(set(merged))))


def test_merge_small_zones_small_city_keeps_few_zones() -> None:
    """A 37k-building town with cap=4 keeps ≤ 4 zones."""
    n = 37_000
    labels = _fake_labels(n, 20)
    xs = np.random.default_rng(2).random(n) * 1e4
    ys = np.random.default_rng(3).random(n) * 1e4

    merged = merge_small_zones(labels, xs, ys, max_zones=4)
    assert len(set(merged)) <= 4


def test_merge_small_zones_preserves_building_count() -> None:
    """Merging never drops or duplicates buildings."""
    n = 10_000
    labels = _fake_labels(n, 30)
    xs = np.random.default_rng(4).random(n) * 1e5
    ys = np.random.default_rng(5).random(n) * 1e5

    merged = merge_small_zones(labels, xs, ys, max_zones=6)
    assert len(merged) == n
    # Every original building is still assigned to exactly one zone.
    assert merged.shape == labels.shape


def test_merge_small_zones_already_under_cap_is_noop() -> None:
    """If OPTICS already produced fewer zones than the cap, no merge happens."""
    n = 5_000
    labels = _fake_labels(n, 3)  # 3 zones, cap is 4
    xs = np.random.default_rng(6).random(n) * 1e4
    ys = np.random.default_rng(7).random(n) * 1e4

    merged = merge_small_zones(labels, xs, ys, max_zones=4)
    assert len(set(merged)) == 3  # unchanged


# ---------------------------------------------------------------------------
# partition_zones — smoke test (real OPTICS, tiny synthetic city)
# ---------------------------------------------------------------------------

def test_partition_zones_runs_on_synthetic_city() -> None:
    """OPTICS + merge on a small synthetic city returns contiguous labels."""
    rng = np.random.default_rng(42)
    n = 500
    # Two clusters 200 m apart so OPTICS finds structure.
    lon = np.concatenate([rng.normal(108.95, 0.002, n // 2),
                          rng.normal(109.10, 0.002, n // 2)])
    lat = np.concatenate([rng.normal(34.27, 0.002, n // 2),
                          rng.normal(34.40, 0.002, n // 2)])

    labels = partition_zones(lon, lat)
    # No noise left behind.
    assert (labels >= 0).all()
    # Contiguous 0..K-1.
    assert set(labels) == set(range(len(set(labels))))
    # More than one cluster found.
    assert len(set(labels)) >= 2
