"""Tests for composer.zone_partition.partition_with_anchors.

The anchored partition flow (S3 spec v2 §3.1):

    OPTICS partition → per-cluster nearest substation anchor (KDTree) →
    merge clusters sharing the same anchor → nearest-neighbour merge down to
    ``max_zones`` if still over the cap → over-bound diagnostic
    (zone centroid → nearest anchor distance > 2 km is flagged).

Fixtures are built in UTM metres around a base point near 西安 (EPSG:32649)
and transformed back to WGS84 — the module re-projects to UTM internally, so
asserting in metres is exact.
"""

from __future__ import annotations

import numpy as np
import pyproj
import pytest

from composer.zone_partition import partition_with_anchors

_ANCHOR_BOUND_M = 2000.0  # 界值钉死（spec v2）


@pytest.fixture(autouse=True)
def _single_threaded_optics(monkeypatch: pytest.MonkeyPatch) -> None:
    """OPTICS with ``n_jobs=_default_n_jobs()`` (= 256 cores here) spawns a
    joblib thread pool per fit (~40 s each) — useless for tiny synthetic
    inputs.  SLURM-aware thread selection is covered by its own tests in
    ``test_zone_partition.py``."""
    monkeypatch.setattr("composer.zone_partition._default_n_jobs", lambda: 1)

_UTM = pyproj.CRS("EPSG:32649")  # UTM 49N（西安）
_WGS84 = pyproj.CRS("EPSG:4326")
_TO_WGS84 = pyproj.Transformer.from_crs(_UTM, _WGS84, always_xy=True)

_BASE_X, _BASE_Y = 600_000.0, 3_900_000.0


def _utm_to_lonlat(xs: list[float], ys: list[float]) -> tuple[np.ndarray, np.ndarray]:
    """UTM-metre offsets relative to the 西安 base point → WGS84 arrays."""
    lon, lat = _TO_WGS84.transform(
        np.asarray(xs) + _BASE_X, np.asarray(ys) + _BASE_Y,
    )
    return np.asarray(lon), np.asarray(lat)


def _cluster_at(
    x: float, y: float, n: int = 80, sigma: float = 120.0, seed: int = 0,
) -> tuple[np.ndarray, np.ndarray]:
    """Gaussian point cluster centred at UTM (x, y), returned as WGS84."""
    rng = np.random.default_rng(seed)
    return _utm_to_lonlat(
        [x + v for v in rng.normal(0.0, sigma, n)],
        [y + v for v in rng.normal(0.0, sigma, n)],
    )


def _line_clusters(
    n_clusters: int, spacing_m: float = 1200.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """``n_clusters`` well-separated blobs along the x-axis + anchor per blob.

    Returns ``(lon, lat, anchor_lon, anchor_lat)``.  Anchors sit at the
    cluster centres, so a correct anchored partition never trips the 2 km
    over-bound diagnostic.
    """
    centers = [(float(i) * spacing_m, 0.0) for i in range(n_clusters)]
    lon = np.concatenate([_cluster_at(x, y, seed=i)[0] for i, (x, y) in enumerate(centers)])
    lat = np.concatenate([_cluster_at(x, y, seed=i)[1] for i, (x, y) in enumerate(centers)])
    a_lon, a_lat = _utm_to_lonlat([x for x, _ in centers], [y for _, y in centers])
    return lon, lat, a_lon, a_lat


def test_anchor_merge_keeps_zone_count_within_limit() -> None:
    """8 clusters / 8 anchors capped at 5 zones: ≤5 zones, none over-bound."""
    lon, lat, a_lon, a_lat = _line_clusters(8)
    result = partition_with_anchors(lon, lat, a_lon, a_lat, max_zones=5)
    assert result.n_zones <= 5
    assert len(result.zones) == result.n_zones
    for z in result.zones:
        assert z.distance_m <= _ANCHOR_BOUND_M
        assert z.over_bound is False


def test_anchor_merge_assigns_distinct_anchors() -> None:
    """Without cap pressure every cluster keeps its own anchor."""
    lon, lat, a_lon, a_lat = _line_clusters(6, spacing_m=1500.0)
    result = partition_with_anchors(lon, lat, a_lon, a_lat)
    assert result.n_zones == 6
    anchor_ids = {z.anchor_id for z in result.zones}
    assert len(anchor_ids) == 6
    assert all(z.distance_m < 300.0 for z in result.zones)
    assert all(z.over_bound is False for z in result.zones)


def test_anchor_merge_unifies_clusters_sharing_anchor() -> None:
    """Two density peaks nearest to the SAME anchor merge into one zone."""
    lon1, lat1 = _cluster_at(-750.0, 0.0, seed=1)
    lon2, lat2 = _cluster_at(750.0, 0.0, seed=2)
    lon = np.concatenate([lon1, lon2])
    lat = np.concatenate([lat1, lat2])
    a_lon, a_lat = _utm_to_lonlat([0.0], [0.0])  # single anchor midway
    result = partition_with_anchors(lon, lat, a_lon, a_lat)
    assert result.n_zones == 1
    zone = result.zones[0]
    assert zone.n_buildings == len(lon)
    assert zone.anchor_id == 0


def test_anchor_merge_flags_over_bound_zones() -> None:
    """Anchor 5 km from the only cluster trips the 2 km diagnostic."""
    lon, lat = _cluster_at(0.0, 0.0, seed=3)
    a_lon, a_lat = _utm_to_lonlat([5000.0], [0.0])
    result = partition_with_anchors(lon, lat, a_lon, a_lat)
    assert result.n_over_bound == 1
    zone = result.zones[0]
    assert zone.over_bound is True
    assert zone.distance_m > _ANCHOR_BOUND_M


def test_anchor_merge_labels_contiguous_and_full_coverage() -> None:
    """Labels are contiguous 0..K-1 and cover every building."""
    lon, lat, a_lon, a_lat = _line_clusters(8)
    result = partition_with_anchors(lon, lat, a_lon, a_lat, max_zones=5)
    labels = result.labels
    assert len(labels) == len(lon)
    assert sorted(set(labels.tolist())) == list(range(result.n_zones))


def test_anchor_merge_rejects_empty_anchors() -> None:
    """Anchoring with no substations is a programming error, not a fallback."""
    lon, lat, _, _ = _line_clusters(2)
    try:
        partition_with_anchors(lon, lat, np.array([]), np.array([]))
    except ValueError:
        return
    raise AssertionError("partition_with_anchors must reject empty anchors")
