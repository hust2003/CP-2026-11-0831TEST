"""Tests for composer.zone_diagnostics (S3 spec v2 §3.3).

The diagnostics module is pure functions — data in, numbers out, all
JSON-serialisable: zone size distribution (area / buildings / floor area as
load proxy), substation assignment consistency, and zone centroid → nearest
anchor distance distribution with the pinned 2 km bound.
"""

from __future__ import annotations

import json

import numpy as np
import pyproj
import pytest

from composer.zone_diagnostics import (
    ANCHOR_BOUND_M,
    anchor_distance_distribution,
    assign_stations_to_zones,
    build_diagnostics_report,
    station_assignment_distribution,
    zone_area_m2,
    zone_size_distribution,
)

_UTM = pyproj.CRS("EPSG:32649")  # UTM 49N（西安）
_WGS84 = pyproj.CRS("EPSG:4326")
_TO_WGS84 = pyproj.Transformer.from_crs(_UTM, _WGS84, always_xy=True)

_BASE_X, _BASE_Y = 600_000.0, 3_900_000.0


def _lonlat(x_m: np.ndarray, y_m: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """UTM-metre offsets relative to the 西安 base point → WGS84 arrays."""
    lon, lat = _TO_WGS84.transform(
        np.asarray(x_m, dtype=float) + _BASE_X,
        np.asarray(y_m, dtype=float) + _BASE_Y,
    )
    return np.asarray(lon), np.asarray(lat)


def test_zone_size_distribution_counts() -> None:
    labels = np.array([0, 0, 0, 1, 1, 2])
    d = zone_size_distribution(labels)
    assert d["n_zones"] == 3
    assert d["n_buildings_total"] == 6
    bpz = d["buildings_per_zone"]
    assert bpz["min"] == 1
    assert bpz["max"] == 3
    assert bpz["mean"] == pytest.approx(2.0)


def test_zone_size_distribution_with_floor_area() -> None:
    labels = np.array([0, 0, 1])
    fa = np.array([100.0, 200.0, 50.0])
    d = zone_size_distribution(labels, floor_area_m2=fa)
    fapz = d["floor_area_m2_per_zone"]
    assert fapz["min"] == 50.0
    assert fapz["max"] == 300.0


def test_zone_size_distribution_with_zone_area() -> None:
    labels = np.array([0, 0, 1])
    d = zone_size_distribution(labels, zone_area_m2=np.array([5000.0, 2000.0]))
    azpz = d["zone_area_m2_per_zone"]
    assert azpz["min"] == 2000.0
    assert azpz["max"] == 5000.0
    assert azpz["mean"] == pytest.approx(3500.0)


def test_zone_size_distribution_area_length_must_match() -> None:
    labels = np.array([0, 0, 1])
    with pytest.raises(ValueError):
        zone_size_distribution(labels, zone_area_m2=np.array([1.0]))


def test_zone_area_m2_aligns_with_zone_ids() -> None:
    """Square zone 0 + degenerate line zone 1 → areas [10000, 0]."""
    sq_lon, sq_lat = _lonlat(np.array([0.0, 100.0, 100.0, 0.0]), np.array([0.0, 0.0, 100.0, 100.0]))
    ln_lon, ln_lat = _lonlat(np.array([0.0, 50.0, 100.0]), np.array([0.0, 0.0, 0.0]))
    lon = np.concatenate([sq_lon, ln_lon])
    lat = np.concatenate([sq_lat, ln_lat])
    labels = np.array([0, 0, 0, 0, 1, 1, 1])
    area = zone_area_m2(lon, lat, labels)
    assert area[0] == pytest.approx(10_000.0, rel=1e-2)
    assert area[1] == 0.0


def test_zone_area_m2_convex_hull() -> None:
    """100 m × 100 m square in one zone → hull area ≈ 10 000 m².

    The equirectangular approximation is not area-preserving (error ~0.1%
    at 西安's latitude), so the tolerance is engineering-grade.
    """
    lon, lat = _lonlat(np.array([0.0, 100.0, 100.0, 0.0]), np.array([0.0, 0.0, 100.0, 100.0]))
    area = zone_area_m2(lon, lat, np.zeros(4, dtype=int))
    assert area[0] == pytest.approx(10_000.0, rel=1e-2)


def test_zone_area_m2_degenerate_zone_is_zero() -> None:
    """Collinear points cannot form a hull — area must be 0, not an error."""
    lon, lat = _lonlat(np.array([0.0, 50.0, 100.0]), np.array([0.0, 0.0, 0.0]))
    area = zone_area_m2(lon, lat, np.zeros(3, dtype=int))
    assert area[0] == 0.0


def test_assign_stations_to_zones_nearest_centroid() -> None:
    """Zones at x=0 and x=1000 m; stations at 50, 1100, 300 m → zones 0, 1, 0."""
    zlon, zlat = _lonlat(np.array([0.0, 1000.0]), np.array([0.0, 0.0]))
    slon, slat = _lonlat(np.array([50.0, 1100.0, 300.0]), np.array([0.0, 0.0, 0.0]))
    assignment = assign_stations_to_zones(zlon, zlat, slon, slat)
    np.testing.assert_array_equal(assignment, [0, 1, 0])


def test_station_assignment_distribution() -> None:
    station_zone_id = np.array([0, 0, 1, 1, 1])
    d = station_assignment_distribution(station_zone_id, n_zones=3)
    assert d["n_stations"] == 5
    assert d["stations_per_zone"]["min"] == 0
    assert d["stations_per_zone"]["max"] == 3
    assert d["stations_per_zone"]["mean"] == pytest.approx(5.0 / 3.0)
    assert d["zones_without_station"] == [2]


def test_anchor_distance_distribution_flags_over_bound() -> None:
    dists = np.array([100.0, 500.0, 2500.0, 3000.0])
    d = anchor_distance_distribution(dists, bound_m=ANCHOR_BOUND_M)
    assert d["n_zones"] == 4
    assert d["n_over_bound"] == 2
    assert d["over_bound_zone_ids"] == [2, 3]
    assert d["distance_m"]["max"] == 3000.0
    assert d["distance_m"]["median"] == pytest.approx(1500.0)


def test_anchor_bound_is_pinned_at_2km() -> None:
    """Spec v2 pins the over-bound threshold at 2 km — the constant is the
    contract, not a tuning knob."""
    assert ANCHOR_BOUND_M == 2000.0


def test_build_diagnostics_report_json_serializable() -> None:
    labels = np.array([0, 0, 0, 1, 1, 2])
    station_zone_id = np.array([0, 1, 1])
    report = build_diagnostics_report(
        zone_labels=labels,
        zone_distance_m=np.array([100.0, 2500.0, 300.0]),
        station_zone_id=station_zone_id,
        floor_area_m2=np.array([100.0, 200.0, 50.0, 60.0, 40.0, 30.0]),
        zone_area_m2=np.array([8000.0, 12_000.0, 5000.0]),
    )
    assert set(report) == {
        "n_zones",
        "bound_m",
        "zone_size",
        "station_assignment",
        "anchor_distance",
    }
    assert report["n_zones"] == 3
    assert report["anchor_distance"]["n_over_bound"] == 1
    json.dumps(report, ensure_ascii=False)  # must not raise


def test_zone_size_distribution_rejects_empty() -> None:
    with pytest.raises(ValueError):
        zone_size_distribution(np.array([], dtype=int))
