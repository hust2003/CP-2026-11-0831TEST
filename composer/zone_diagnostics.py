"""Zone quality diagnostics — pure functions: data in, numbers out.

S3 spec v2 §3.3 defines three distributions over an anchored zone
partition, all returned as JSON-serialisable dicts:

1. Zone size distribution — buildings per zone, convex-hull area per
   zone, and floor area per zone (load proxy).
2. Substation assignment consistency — every station mapped to its
   nearest zone centroid, with the stations-per-zone distribution and
   zones lacking a station.
3. Zone centroid → nearest anchor distance distribution with the
   pinned 2 km over-bound alarm (``ANCHOR_BOUND_M``).

Consumed by the xian re-zoning report (S3 T4) and by the S4 SLURM
experiments as the aggregation-error metric basis.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy.spatial import ConvexHull, QhullError, cKDTree

# Over-bound alarm threshold [metres] — pinned by S3 spec v2 §3.1/§3.3.
# Zone centroids farther than this from their nearest substation anchor
# are flagged in the anchor-distance distribution.
ANCHOR_BOUND_M = 2000.0

_EARTH_RADIUS_M = 6_371_000.0


def _equirect_m(
    lon: np.ndarray, lat: np.ndarray, lat0: float | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Equirectangular projection about latitude ``lat0`` → metres.

    City-scale approximation (x scaled by ``cos(lat0)``) — accurate to
    well under 1% across a city extent, good enough for diagnostics
    (nearest-zone assignment, hull areas), which are never LP inputs.
    """
    lon = np.asarray(lon, dtype=float)
    lat = np.asarray(lat, dtype=float)
    if lat0 is None:
        lat0 = float(np.mean(lat))
    x = np.radians(lon) * _EARTH_RADIUS_M * np.cos(np.radians(lat0))
    y = np.radians(lat) * _EARTH_RADIUS_M
    return x, y


def _distribution_stats(values: np.ndarray, n_bins: int = 10) -> dict[str, float | int | list[int]]:
    """min/max/mean/median/p90 + histogram for a per-zone value array."""
    v = np.asarray(values, dtype=float)
    counts, _ = np.histogram(v, bins=n_bins)
    return {
        "min": float(v.min()),
        "max": float(v.max()),
        "mean": float(v.mean()),
        "median": float(np.median(v)),
        "p90": float(np.percentile(v, 90)),
        "histogram": [int(c) for c in counts],
    }


def zone_size_distribution(
    zone_labels: np.ndarray,
    *,
    floor_area_m2: np.ndarray | None = None,
    zone_area_m2: np.ndarray | None = None,
) -> dict[str, Any]:
    """Zone size distribution: buildings, (optional) floor area and area.

    Parameters
    ----------
    zone_labels : np.ndarray, shape (n,)
        Per-building zone id.
    floor_area_m2 : np.ndarray, shape (n,), optional
        Per-building floor area — summed per zone as the load proxy.
    zone_area_m2 : np.ndarray, shape (K,), optional
        Per-zone convex-hull area, one value per zone in
        ``np.unique(zone_labels)`` order (from :func:`zone_area_m2`).

    Returns
    -------
    dict
        ``n_zones``, ``n_buildings_total``, ``buildings_per_zone`` stats and,
        when given, ``floor_area_m2_per_zone`` / ``zone_area_m2_per_zone``.
    """
    labels = np.asarray(zone_labels)
    if labels.size == 0:
        raise ValueError("zone_labels must not be empty")
    zone_ids = np.unique(labels)
    counts = np.array([int(np.sum(labels == z)) for z in zone_ids])

    result: dict[str, Any] = {
        "n_zones": int(zone_ids.size),
        "n_buildings_total": int(counts.sum()),
        "buildings_per_zone": _distribution_stats(counts),
    }
    if floor_area_m2 is not None:
        fa = np.asarray(floor_area_m2, dtype=float)
        if fa.size != labels.size:
            raise ValueError("floor_area_m2 must match zone_labels length")
        sums = np.array([float(fa[labels == z].sum()) for z in zone_ids])
        result["floor_area_m2_per_zone"] = _distribution_stats(sums)
    if zone_area_m2 is not None:
        za = np.asarray(zone_area_m2, dtype=float)
        if za.size != zone_ids.size:
            raise ValueError("zone_area_m2 must match the zone count")
        result["zone_area_m2_per_zone"] = _distribution_stats(za)
    return result


def zone_area_m2(
    centroid_lon: np.ndarray,
    centroid_lat: np.ndarray,
    zone_labels: np.ndarray,
) -> np.ndarray:
    """Convex-hull area [m²] per zone (equirectangular, city-scale).

    Returns one area per zone in ``np.unique(zone_labels)`` order.
    Degenerate zones (collinear / fewer than 3 points) have area 0.
    """
    xs, ys = _equirect_m(centroid_lon, centroid_lat)
    zone_ids = np.unique(zone_labels)
    areas = np.zeros(len(zone_ids))
    for i, z in enumerate(zone_ids):
        mask = zone_labels == z
        pts = np.column_stack([xs[mask], ys[mask]])
        if len(pts) < 3:
            continue
        # Degeneracy by PCA aspect ratio, not by QhullError: line-like
        # zones (a single row of buildings) pass Qhull but their hull
        # area misrepresents the zone — report a honest 0 instead of
        # numerical dust.  Exact collinearity never occurs in practice
        # because UTM→equirect re-projection curves lines slightly, so
        # an exact rank check would miss everything.  Aspect > 10⁴:1 is
        # far beyond any real district (5 km × 50 m ≈ 100:1).
        singular = np.linalg.svd(pts - pts.mean(axis=0), compute_uv=False)
        if singular.size < 2 or singular[0] <= 0 or singular[1] / singular[0] < 1e-4:
            continue
        try:
            hull = ConvexHull(pts)
        except QhullError:
            continue  # collinear zone — no measurable area
        areas[i] = float(hull.volume)  # scipy: 2-D hull "volume" == area
    return areas


def assign_stations_to_zones(
    zone_centroid_lon: np.ndarray,
    zone_centroid_lat: np.ndarray,
    station_lon: np.ndarray,
    station_lat: np.ndarray,
) -> np.ndarray:
    """Nearest zone centroid per station (KDTree, equirectangular metres).

    Returns a station→zone-id array matching ``station_lon``.
    """
    zlat = np.asarray(zone_centroid_lat, dtype=float)
    slat = np.asarray(station_lat, dtype=float)
    if zlat.size == 0:
        raise ValueError("need at least one zone centroid")
    if slat.size == 0:
        raise ValueError("need at least one station")
    lat0 = float(np.mean(np.concatenate([zlat, slat])))
    zx, zy = _equirect_m(zone_centroid_lon, zlat, lat0)
    sx, sy = _equirect_m(station_lon, slat, lat0)
    tree = cKDTree(np.column_stack([zx, zy]))
    _, idx = tree.query(np.column_stack([sx, sy]), k=1)
    # scipy stubs type query() results as Any — declare the ndarray type.
    assignment: np.ndarray = np.asarray(idx, dtype=int)
    return assignment


def station_assignment_distribution(
    station_zone_id: np.ndarray,
    n_zones: int,
) -> dict[str, Any]:
    """Stations-per-zone distribution for the assignment consistency check.

    Parameters
    ----------
    station_zone_id : np.ndarray, shape (m,)
        Zone id of every station (from :func:`assign_stations_to_zones`).
    n_zones : int
        Total zone count (the distribution is computed over all zones,
        including those without any station).

    Returns
    -------
    dict
        ``n_stations``, ``stations_per_zone`` stats and
        ``zones_without_station`` (ids of zones with no station).
    """
    sid = np.asarray(station_zone_id)
    if sid.size == 0:
        raise ValueError("station_zone_id must not be empty")
    if n_zones < 1:
        raise ValueError("n_zones must be >= 1")
    counts = np.bincount(sid, minlength=n_zones)
    return {
        "n_stations": int(sid.size),
        "n_zones": n_zones,
        "stations_per_zone": _distribution_stats(counts),
        "zones_without_station": [int(z) for z in np.flatnonzero(counts == 0)],
    }


def anchor_distance_distribution(
    zone_distance_m: np.ndarray,
    *,
    bound_m: float = ANCHOR_BOUND_M,
) -> dict[str, Any]:
    """Zone centroid → nearest anchor distance distribution (2 km alarm).

    Parameters
    ----------
    zone_distance_m : np.ndarray, shape (K,)
        Centroid→anchor distance of every zone (from
        ``AnchoredPartition.zones[].distance_m``).
    bound_m : float
        Over-bound threshold (``ANCHOR_BOUND_M`` = 2 km, pinned by spec).

    Returns
    -------
    dict
        ``n_zones``, ``n_over_bound``, ``over_bound_zone_ids`` and
        ``distance_m`` stats.
    """
    dists = np.asarray(zone_distance_m, dtype=float)
    if dists.size == 0:
        raise ValueError("zone_distance_m must not be empty")
    over = np.flatnonzero(dists > bound_m)
    return {
        "n_zones": int(dists.size),
        "n_over_bound": int(over.size),
        "over_bound_zone_ids": [int(z) for z in over],
        "distance_m": _distribution_stats(dists),
    }


def build_diagnostics_report(
    *,
    zone_labels: np.ndarray,
    zone_distance_m: np.ndarray,
    station_zone_id: np.ndarray | None = None,
    floor_area_m2: np.ndarray | None = None,
    zone_area_m2: np.ndarray | None = None,
    bound_m: float = ANCHOR_BOUND_M,
) -> dict[str, Any]:
    """Assemble the S3 §3.3 diagnostics report (JSON-serialisable).

    Combines the zone size, station assignment and anchor distance
    sections.  ``station_zone_id`` comes from
    :func:`assign_stations_to_zones`; ``zone_distance_m`` and per-zone
    areas from an ``AnchoredPartition`` / :func:`zone_area_m2`.
    """
    n_zones = int(np.unique(zone_labels).size)
    report: dict[str, Any] = {
        "n_zones": n_zones,
        "bound_m": bound_m,
        "zone_size": zone_size_distribution(
            zone_labels,
            floor_area_m2=floor_area_m2,
            zone_area_m2=zone_area_m2,
        ),
        "anchor_distance": anchor_distance_distribution(
            zone_distance_m, bound_m=bound_m,
        ),
    }
    if station_zone_id is not None:
        report["station_assignment"] = station_assignment_distribution(
            station_zone_id, n_zones=n_zones,
        )
    return report
