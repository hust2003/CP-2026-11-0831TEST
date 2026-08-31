"""OPTICS spatial partitioning + Delaunay pipe-candidate generation.

Composer-side counterpart of ``thermanexus/forge/spatial_clustering``.
Produces two downstream artefacts:

1. ``zone_id`` per building (int, 0-based; noise reassigned to nearest zone)
   written into the ``buildings`` gpkg layer.
2. ``pipe_candidates`` — Delaunay edges between zone centroids, written as a
   new gpkg layer.

This module is deliberately self-contained in ``composer/`` because
``composer/`` may not import ``thermanexus/`` or ``forge/`` (dependency rule).
It re-implements the small OPTICS wrapper that also lives in
``forge/spatial_clustering.py``; the two are kept in sync by design.

References
----------
- Marquant, J. F., et al. (2017). A holarchic approach for multi-scale
  distributed energy system optimisation. Applied Energy, 208, 935–953.
- Ankerst, M., et al. (1999). OPTICS: Ordering Points To Identify the
  Clustering Structure. ACM SIGMOD.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pyproj
import yaml
from scipy.spatial import Delaunay, cKDTree
from shapely.geometry import LineString

logger = logging.getLogger(__name__)

# Fixed OPTICS parameters (spec §D5: parameters fixed, zone count emerges).
# OPTICS reveals density peaks at many scales; in a dense city it can
# produce thousands of micro-zones — far too many for the downstream
# investment LP. We therefore run OPTICS as-is, then merge the smallest
# zones into their nearest neighbour until n_zones <= max_zones. The merge
# is by UTM centroid distance, deterministic, and preserves every building.
_MIN_SAMPLES = 20
_XI = 0.05
_MAX_EPS = 3000.0  # metres

# Station-count scaling (atomic unit: ~200 buildings = 1 substation + 1
# secondary network).  All three are module-level so unit tests can import
# and assert on them without running OPTICS.
_BUILDINGS_PER_STATION = 200  # target buildings per station
_MIN_STATIONS = 4  # floor
_MAX_STATIONS = 5000  # ceiling — stations scale with city size

# Zone-count scaling (planning unit: ~2000 buildings = ~10 stations).  The
# three are module-level so unit tests can import and assert on them without
# running OPTICS.  ``buildings_per_zone`` here keeps the legacy super-zone
# target (10 000) so ``recommended_max_zones`` is unchanged; the new planning
# unit is governed by ``stations_per_zone`` in the aggregation step.
_BUILDINGS_PER_ZONE = 10_000  # legacy super-zone target (kept for recommended_max_zones)
_STATIONS_PER_ZONE = 10  # target stations per planning-zone
_MIN_ZONES = 4  # floor — fewer zones stop with OPTICS' natural count
_GRID_CELL_M = 500.0  # grid cell size [m] for deterministic station partition
# Module constant stays 100 (legacy super-zone cap) so the
# ``test_max_zones_ceiling_is_100`` test and ``recommended_max_zones`` keep
# their semantics; the config YAML supplies the planning-unit override (500)
# used at runtime.
_MAX_ZONES = 100  # ceiling — sweep-friendly experiment variable (SLURM)
# Legacy alias kept for backward compatibility (tests import MAX_ZONES).
MAX_ZONES = _MAX_ZONES

# Super-Zone-count scaling (LP unit: ~10 000 buildings = ~7 zones).  Module
# level for the same reason as the others.
_ZONES_PER_SUPER_ZONE = 7  # target zones per super-zone ≈ √Z
_MIN_SUPER_ZONES = 4  # floor
_MAX_SUPER_ZONES = 100  # ceiling — sweep-friendly experiment variable

# OPTICS input downsampling (S3 spec v2 §3.2): full-city OPTICS on 543K
# points is ~5× more expensive than needed.  ``grid_downsample`` bins UTM
# centroids into grid cells and keeps ≤ ``_MAX_SAMPLE_POINTS`` cell-mean
# representatives; debug runs under the cap run directly.
_MAX_SAMPLE_POINTS = 100_000
_DOWNSAMPLE_CELL_M = 50.0  # starting grid cell size [metres]

# Zone centroid → nearest substation anchor distance bound [metres] (S3 spec
# v2 §3.1: pinned at 2 km — zones beyond it are flagged ``over_bound``).
_ANCHOR_BOUND_M = 2000.0

# Default values for ``_load_zone_config`` — kept identical to the module
# constants above so real-city compose output is unchanged when the YAML
# config is absent.  ``_load_zone_config`` merges YAML on top of these.
_ZONE_CONFIG_DEFAULTS: dict[str, Any] = {
    "optics": {
        "min_samples": _MIN_SAMPLES,
        "xi": _XI,
        "max_eps_m": _MAX_EPS,
        "max_sample_points": _MAX_SAMPLE_POINTS,
        "anchor_bound_m": _ANCHOR_BOUND_M,
    },
    "station_sizing": {
        "buildings_per_station": _BUILDINGS_PER_STATION,
        "min_stations": _MIN_STATIONS,
        "max_stations": _MAX_STATIONS,
    },
    "zone_sizing": {
        "buildings_per_zone": _BUILDINGS_PER_ZONE,
        "stations_per_zone": _STATIONS_PER_ZONE,
        "min_zones": _MIN_ZONES,
        "max_zones": _MAX_ZONES,
    },
    "super_zone_sizing": {
        "zones_per_super_zone": _ZONES_PER_SUPER_ZONE,
        "min_super_zones": _MIN_SUPER_ZONES,
        "max_super_zones": _MAX_SUPER_ZONES,
    },
}


def _load_zone_config() -> dict[str, Any]:
    """从 data/config/zone_partition.yaml 读取分区参数。

    YAML 缺失或字段不全时回退到模块常量默认值（与当前硬编码完全一致 →
    真实城市 compose 产物不变）。
    """
    yaml_path = (
        Path(__file__).resolve().parent.parent / "data" / "config" / "zone_partition.yaml"
    )
    if not yaml_path.exists():
        return {k: dict(v) for k, v in _ZONE_CONFIG_DEFAULTS.items()}
    with open(yaml_path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    # 合并：YAML 覆盖默认值（None 字段视为未设置，保留默认）。
    # 深拷贝避免 .update() 污染模块级默认字典。
    result = {k: dict(v) for k, v in _ZONE_CONFIG_DEFAULTS.items()}
    for section in ("optics", "station_sizing", "zone_sizing", "super_zone_sizing"):
        if section in data:
            result[section].update(
                {k: v for k, v in data[section].items() if v is not None}
            )
    return result


_zone_config: dict[str, Any] | None = None  # lazy-loaded config cache


def _get_zone_config() -> dict[str, Any]:
    """Lazy-load + cache zone partition config (read YAML once per process)."""
    global _zone_config
    if _zone_config is None:
        _zone_config = _load_zone_config()
    return _zone_config


@dataclass(frozen=True)
class AnchoredZone:
    """One output zone of an anchored partition.

    ``centroid_*`` / ``anchor_*`` are WGS84 lon/lat; ``distance_m`` is the
    UTM centroid→anchor distance used by the over-bound diagnostic.
    """

    zone_id: int
    n_buildings: int
    centroid_lon: float
    centroid_lat: float
    anchor_id: int
    anchor_lon: float
    anchor_lat: float
    distance_m: float
    over_bound: bool


@dataclass(frozen=True)
class AnchoredPartition:
    """Result of :func:`partition_with_anchors` — labels + per-zone anchors."""

    labels: np.ndarray
    zones: tuple[AnchoredZone, ...]
    n_zones: int
    n_over_bound: int

# Pipe candidates shorter than this are dropped (zones already co-located).
_MIN_PIPE_M = 50.0


def _default_n_jobs() -> int:
    """Threads for the OPTICS KNN search.

    Resolution order:
    1. SLURM allocation (``SLURM_CPUS_PER_TASK`` from ``--cpus-per-task``,
       then ``SLURM_NTASKS`` / ``SLURM_CPUS_ON_NODE``).  The cluster does not
       enforce cgroup limits (``TaskPlugin=task/none``), so reading the
       environment is the only reliable way to stay within the allocation
       instead of oversubscribing concurrent jobs.
    2. CPU affinity (``os.sched_getaffinity``) — automatically follows
       taskset / cpuset cgroups / containers when running outside SLURM.
    3. ``os.cpu_count()`` fallback.  Note ``os.cpu_count()`` ignores
       affinity, so it is only correct for an unpinned process.
    """
    for var in ("SLURM_CPUS_PER_TASK", "SLURM_NTASKS", "SLURM_CPUS_ON_NODE"):
        raw = os.environ.get(var)
        if raw and raw.isdigit() and int(raw) > 0:
            return int(raw)
    getaffinity = getattr(os, "sched_getaffinity", None)
    if getaffinity is not None:
        try:
            return max(1, len(getaffinity(0)))
        except OSError:
            pass
    return os.cpu_count() or 1


def _utm_zone_number(longitude: float, latitude: float = 0.0) -> int:
    """UTM zone number from longitude (latitude selects N/S hemisphere EPSG)."""
    zone = int((longitude + 180.0) / 6.0) + 1
    return zone


def _utm_crs(longitude: float, latitude: float) -> pyproj.CRS:
    """EPSG code for the UTM zone containing (lon, lat)."""
    zone = _utm_zone_number(longitude, latitude)
    south = latitude < 0
    epsg = 32700 + zone if south else 32600 + zone
    return pyproj.CRS(f"EPSG:{epsg}")


def _infer_utm_crs(lon: np.ndarray, lat: np.ndarray) -> pyproj.CRS:
    """Infer the UTM CRS for an array of WGS84 (lon, lat) points."""
    return _utm_crs(float(np.mean(lon)), float(np.mean(lat)))


def _project_to_utm(lon: np.ndarray, lat: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Project WGS84 (lon, lat) to UTM eastings/northings [metres].

    The UTM zone is inferred from the centroid of the input so a single city
    (always <200 km across) stays in one zone.
    """
    mid_lon = float(np.mean(lon))
    mid_lat = float(np.mean(lat))
    utm = _utm_crs(mid_lon, mid_lat)
    wgs84 = pyproj.CRS("EPSG:4326")
    transformer = pyproj.Transformer.from_crs(wgs84, utm, always_xy=True)
    return transformer.transform(lon, lat)


def partition_zones(
    centroid_lon: np.ndarray,
    centroid_lat: np.ndarray,
    *,
    min_samples: int | None = None,
    xi: float | None = None,
    max_eps: float | None = None,
) -> np.ndarray:
    """OPTICS zone partition of building centroids.

    OPTICS parameters default to ``None`` — resolved from the zone-partition
    config (``data/config/zone_partition.yaml``) at call time, falling back to
    the module constants when the YAML is absent.  Pass explicit values to
    override the config (e.g. unit tests).

    Parameters
    ----------
    centroid_lon : np.ndarray, shape (n,)
        WGS84 longitudes [degrees].
    centroid_lat : np.ndarray, shape (n,)
        WGS84 latitudes [degrees].
    min_samples : int, optional
        OPTICS min_samples.  ``None`` → config/default.
    xi : float, optional
        OPTICS xi (steepness threshold for cluster extraction).  ``None`` →
        config/default.
    max_eps : float, optional
        OPTICS maximum neighbourhood radius [metres].  ``None`` →
        config/default.

    Returns
    -------
    np.ndarray, shape (n,), dtype int
        Zone label per building in 0..K-1.  Noise points (label = -1 from
        OPTICS) are reassigned to the nearest zone centroid so the output has
        no -1 values.
    """
    from sklearn.cluster import OPTICS

    cfg = _get_zone_config()["optics"]
    if min_samples is None:
        min_samples = cfg["min_samples"]
    if xi is None:
        xi = cfg["xi"]
    if max_eps is None:
        max_eps = cfg["max_eps_m"]

    xs, ys = _project_to_utm(centroid_lon, centroid_lat)
    coords = np.column_stack([xs, ys])
    n_jobs = _default_n_jobs()

    t_fit = time.perf_counter()
    logger.info(
        "OPTICS fit: %d points, %d threads (min_samples=%d, xi=%s, max_eps=%.0fm)",
        len(coords), n_jobs, min_samples, xi, max_eps,
    )
    clusterer = OPTICS(
        min_samples=min_samples,
        xi=xi,
        max_eps=max_eps,
        metric="euclidean",
        n_jobs=n_jobs,
    )
    clusterer.fit(coords)
    logger.info("OPTICS fit done in %.1fs", time.perf_counter() - t_fit)
    # sklearn does not type ``labels_`` (Any) — declare the ndarray type
    # so the annotated return holds.
    labels: np.ndarray = clusterer.labels_.copy()

    # Reassign noise (label == -1) to the nearest zone centroid.
    n_noise = int(np.sum(labels == -1))
    if n_noise > 0:
        labels = _reassign_noise(xs, ys, labels)
        logger.info(
            "OPTICS produced %d noise points (%s%%) — reassigned to nearest zone",
            n_noise, f"{100.0 * n_noise / len(labels):.1f}",
        )

    n_zones = len(set(labels))
    logger.info(
        "OPTICS partitioned %d buildings into %d zones (min_samples=%d, xi=%s, max_eps=%.0fm)",
        len(labels), n_zones, min_samples, xi, max_eps,
    )
    return labels


def _reassign_noise(
    xs: np.ndarray, ys: np.ndarray, labels: np.ndarray
) -> np.ndarray:
    """Assign every noise point (label == -1) to the nearest zone centroid."""
    result = labels.copy()
    noise_mask = labels == -1
    if not np.any(noise_mask):
        return result

    zone_ids = sorted(set(labels) - {-1})
    if not zone_ids:
        # OPTICS labelled everything as noise — fall back to a single zone.
        return np.zeros_like(labels)

    # Zone centroids in UTM.
    centroids = np.array(
        [
            (xs[labels == z].mean(), ys[labels == z].mean())
            for z in zone_ids]
    )

    noise_pts = np.column_stack([xs[noise_mask], ys[noise_mask]])
    # Pairwise distances noise × centroids.
    deltas = noise_pts[:, np.newaxis, :] - centroids[np.newaxis, :, :]
    dists = np.sqrt(np.sum(deltas ** 2, axis=2))
    nearest = np.argmin(dists, axis=1)

    noise_idx = np.where(noise_mask)[0]
    for i, zone_idx in enumerate(nearest):
        result[noise_idx[i]] = zone_ids[zone_idx]
    return result


def recommended_max_zones(n_buildings: int) -> int:
    """Dynamic zone-count cap that scales with city size.

    A one-size-fits-all cap is wrong: forcing a 37k-building town and a
    540k-building city to the same zone count either over-splits the town
    (zones too small to be statistically meaningful) or under-splits the
    city (zones too large to reveal spatial heterogeneity).  We therefore
    target a fixed number of buildings per zone, clamped to a tractable
    band:

    ``max_zones = clamp(n_buildings / BUILDINGS_PER_ZONE, MIN_ZONES, MAX_ZONES)``

    Parameters
    ----------
    n_buildings : int
        Number of buildings in the city.

    Returns
    -------
    int
        Recommended zone-count cap (pass to ``merge_small_zones``).

    Examples
    --------
    >>> recommended_max_zones(543_275)   # 西安
    54
    >>> recommended_max_zones(812_000)   # 成都
    81
    >>> recommended_max_zones(37_000)    # 乌海 / 酒泉
    4
    """
    cfg = _get_zone_config()
    sizing = cfg["zone_sizing"]
    raw = n_buildings / sizing["buildings_per_zone"]
    return int(max(sizing["min_zones"], min(sizing["max_zones"], raw)))


def recommended_max_stations(n_buildings: int) -> int:
    """Dynamic station-count cap that scales with city size.

    Stations are the atomic unit (~200 buildings = 1 substation + 1 secondary
    network).  The cap targets a fixed number of buildings per station,
    clamped to a tractable band:

    ``max_stations = clamp(n_buildings / BUILDINGS_PER_STATION, MIN_STATIONS, MAX_STATIONS)``

    Parameters
    ----------
    n_buildings : int
        Number of buildings in the city.

    Returns
    -------
    int
        Recommended station-count cap (pass to ``merge_small_stations``).

    Examples
    --------
    >>> recommended_max_stations(543_275)   # 西安 → ~2716 stations
    2716
    >>> recommended_max_stations(37_000)    # 乌海 / 酒泉
    185
    """
    cfg = _get_zone_config()
    sizing = cfg["station_sizing"]
    raw = n_buildings / sizing["buildings_per_station"]
    return int(max(sizing["min_stations"], min(sizing["max_stations"], raw)))


# Default OPTICS parameters for the station scale (atomic unit).  Stations are
# smaller than zones, so we use a smaller min_samples and max_eps.
_STATION_MIN_SAMPLES = 10
_STATION_MAX_EPS_M = 1500.0  # metres


def partition_stations(
    centroid_lon: np.ndarray,
    centroid_lat: np.ndarray,
    *,
    min_samples: int | None = None,
    xi: float | None = None,
    max_eps: float | None = None,
) -> np.ndarray:
    """OPTICS station partition of building centroids.

    Stations are the atomic unit (~200 buildings = 1 substation + 1 secondary
    network).  OPTICS parameters default to station-scale values (smaller than
    the zone scale) and can be overridden via kwargs (e.g. unit tests).

    Parameters
    ----------
    centroid_lon : np.ndarray, shape (n,)
        WGS84 longitudes [degrees].
    centroid_lat : np.ndarray, shape (n,)
        WGS84 latitudes [degrees].
    min_samples : int, optional
        OPTICS min_samples.  ``None`` → station-scale default (10).
    xi : float, optional
        OPTICS xi (steepness threshold for cluster extraction).  ``None`` →
        config/default (0.05).
    max_eps : float, optional
        OPTICS maximum neighbourhood radius [metres].  ``None`` →
        station-scale default (1500 m).

    Returns
    -------
    np.ndarray, shape (n,), dtype int
        Station label per building in 0..K-1.  Noise points (label = -1 from
        OPTICS) are reassigned to the nearest station centroid so the output
        has no -1 values.
    """
    from sklearn.cluster import MiniBatchKMeans
    from scipy.ndimage import label as ndlabel

    cfg = _get_zone_config()
    target = cfg["station_sizing"]["buildings_per_station"]
    n = len(centroid_lon)

    # 1. K-Means clustering (O(N·K·iter)), scalable to millions
    k = max(1, n // target)
    xs, ys = _project_to_utm(centroid_lon, centroid_lat)
    coords = np.column_stack([xs, ys])

    if n < 3:
        return np.zeros(n, dtype=int)

    kmeans = MiniBatchKMeans(
        n_clusters=k,
        random_state=42,
        n_init=3,
        max_iter=100,
        batch_size=min(1000, n),
    )
    labels = kmeans.fit_predict(coords)

    # 2. Contiguity repair (reassign disconnected fragments)
    labels = _repair_contiguity(labels, coords, k)

    # 3. Size repair (merge small + split large)
    labels = _enforce_target_size(labels, coords, target, k)

    n_stations = len(set(labels))
    logger.info(
        "K-Means partition: %d buildings → %d stations "
        "(K=%d, target=%d)",
        n, n_stations, k, target,
    )
    return labels


def _repair_contiguity(
    labels: np.ndarray,
    coords: np.ndarray,
    n_clusters: int,
) -> np.ndarray:
    """Repair contiguity by reassigning disconnected fragments to nearest zone.

    Vectorized implementation: O(n log n) with cKDTree.
    """
    from scipy.ndimage import label as ndlabel
    from scipy.spatial import cKDTree

    n = len(labels)
    grid_size = 500.0  # metres
    xs, ys = coords[:, 0], coords[:, 1]

    cell_x = np.floor(xs / grid_size).astype(np.int64)
    cell_y = np.floor(ys / grid_size).astype(np.int64)
    cx_min, cy_min = cell_x.min(), cell_y.min()
    cell_x -= cx_min
    cell_y -= cy_min
    ncx, ncy = cell_x.max() + 1, cell_y.max() + 1

    new_labels = labels.copy()
    # Build KDTree for fast nearest-neighbor queries
    tree = cKDTree(coords)

    for c in range(n_clusters):
        mask = labels == c
        n_buildings = mask.sum()
        if n_buildings <= 1:
            continue
        # Build binary grid for this cluster
        grid = np.zeros((ncx, ncy), dtype=np.int32)
        grid[cell_x[mask], cell_y[mask]] = 1
        # Label connected components
        labeled, n_components = ndlabel(grid)
        if n_components <= 1:
            continue
        # Find largest component
        component_sizes = np.bincount(labeled.ravel())[1:]  # skip background
        largest = np.argmax(component_sizes) + 1
        # Reassign non-largest components to nearest zone (vectorized)
        for comp_id in range(1, n_components + 1):
            if comp_id == largest:
                continue
            # Buildings in this component (vectorized lookup)
            comp_mask = np.zeros(ncx, dtype=bool)
            comp_rows, comp_cols = np.where(labeled == comp_id)
            comp_mask[comp_rows] = True
            # Find which original buildings fall in this component's cells
            comp_buildings = np.where(comp_mask[cell_x[mask]])[0]
            if len(comp_buildings) == 0:
                continue
            # Find nearest building from other clusters (vectorized)
            comp_coords = coords[comp_buildings]
            # Query KDTree for nearest neighbor (excluding same cluster)
            dists, indices = tree.query(comp_coords, k=2)
            # k=2 because nearest might be self or same-cluster
            nearest = np.where(
                labels[indices[:, 0]] != c, indices[:, 0], indices[:, 1]
            )
            new_labels[comp_buildings] = labels[nearest]

    return new_labels


def _enforce_target_size(
    labels: np.ndarray,
    coords: np.ndarray,
    target: int,
    n_clusters: int,
) -> np.ndarray:
    """Enforce target buildings/station by merging small and splitting large.

    Vectorized implementation using cluster centroids.
    """
    from sklearn.cluster import KMeans

    new_labels = labels.copy()
    merge_threshold = target // 2
    split_threshold = int(target * 1.5)
    max_label = n_clusters

    for _ in range(3):
        counts = np.bincount(new_labels, minlength=max_label)
        small = np.where((counts[:max_label] > 0) & (counts[:max_label] < merge_threshold))[0]
        if len(small) == 0:
            break
        # Compute cluster centroids (vectorized)
        active_clusters = np.where(counts[:max_label] > 0)[0]
        centroids = np.array([
            coords[new_labels == c].mean(axis=0) for c in active_clusters
        ])
        # Merge small clusters into nearest active cluster
        for c in small:
            mask = new_labels == c
            if mask.sum() == 0:
                continue
            idx = np.where(active_clusters == c)[0][0]
            dists = np.sum((centroids - centroids[idx]) ** 2, axis=1)
            dists[idx] = np.inf
            nearest_idx = np.argmin(dists)
            nearest_id = active_clusters[nearest_idx]
            new_labels[mask] = nearest_id
        max_label = int(new_labels.max()) + 1

    for _ in range(3):
        counts = np.bincount(new_labels, minlength=max_label)
        large = np.where(counts[:max_label] > split_threshold)[0]
        if len(large) == 0:
            break
        for c in large:
            mask = new_labels == c
            n_buildings = mask.sum()
            if n_buildings <= split_threshold:
                continue
            sub_coords = coords[mask]
            sub_km = KMeans(n_clusters=2, random_state=42, n_init=1)
            sub_labels = sub_km.fit_predict(sub_coords)
            new_cluster_id = int(new_labels.max()) + 1
            sub_indices = np.where(mask)[0]
            new_labels[sub_indices[sub_labels == 1]] = new_cluster_id
        max_label = int(new_labels.max()) + 1

    return new_labels


def merge_small_stations(
    labels: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    max_stations: int,
) -> np.ndarray:
    """Merge smallest stations into their nearest neighbour until capped.

    OPTICS at the station scale produces many micro-stations.  After projecting
    to UTM, repeatedly merge the fewest-building station into its nearest
    neighbour (by centroid distance) until ``n_stations <= max_stations``.
    Labels are relabelled contiguously 0..K-1 on return.

    Parameters
    ----------
    labels : np.ndarray
        Per-building station labels from :func:`partition_stations`.
    xs, ys : np.ndarray
        UTM coordinates (metres) matching ``labels``.
    max_stations : int
        Target cap — the pipeline passes
        ``recommended_max_stations(n_buildings)`` so the cap scales with
        city size.
    """
    labels = labels.copy()
    unique = set(labels)
    t_merge = time.perf_counter()
    merged_n = 0
    while len(unique) > max_stations:
        merged_n += 1
        if merged_n % 50 == 0:
            logger.info(
                "merge_small_stations: %d stations left (merged %d, %.1fs)",
                len(unique), merged_n, time.perf_counter() - t_merge,
            )
        counts = {z: int(np.sum(labels == z)) for z in unique}
        smallest = min(unique, key=lambda z: counts[z])
        others = sorted(unique - {smallest})
        if not others:
            break
        centroids = np.array([
            (xs[labels == z].mean(), ys[labels == z].mean()) for z in others
        ])
        sx, sy = xs[labels == smallest].mean(), ys[labels == smallest].mean()
        dists = np.sqrt((centroids[:, 0] - sx) ** 2 + (centroids[:, 1] - sy) ** 2)
        nearest = others[int(np.argmin(dists))]
        labels[labels == smallest] = nearest
        unique = set(labels)
    logger.info(
        "merge_small_stations: %d → %d stations in %.1fs",
        merged_n + len(unique), len(unique), time.perf_counter() - t_merge,
    )
    # Relabel contiguously 0..K-1.
    mapping = {old: new for new, old in enumerate(sorted(unique))}
    return np.array([mapping[lab] for lab in labels])


def _aggregate_units_to_upper(
    unit_labels: np.ndarray,
    centroid_lon: np.ndarray,
    centroid_lat: np.ndarray,
    *,
    min_samples: int,
    xi: float,
    max_eps: float,
    level_name: str,
) -> np.ndarray:
    """Aggregate lower-level unit centroids into upper-level labels via OPTICS.

    Each lower-level unit (e.g. station) is represented by its UTM centroid;
    OPTICS clusters those centroids into upper-level groups (e.g. zones).
    The resulting upper-level label is broadcast back to every building that
    belongs to the corresponding lower-level unit.

    Parameters
    ----------
    unit_labels : np.ndarray, shape (n,)
        Lower-level label per building (contiguous 0..K-1).
    centroid_lon, centroid_lat : np.ndarray, shape (n,)
        WGS84 building centroid coordinates [degrees].
    min_samples : int
        OPTICS min_samples for the centroid-level clustering.
    xi : float
        OPTICS xi.
    max_eps : float
        OPTICS maximum neighbourhood radius [metres].
    level_name : str
        Human-readable level name for logging (e.g. ``"zone"``).

    Returns
    -------
    np.ndarray, shape (n,), dtype int
        Upper-level label per building in 0..K-1.
    """
    from sklearn.cluster import OPTICS

    xs, ys = _project_to_utm(centroid_lon, centroid_lat)
    unit_ids = sorted(set(unit_labels))
    n_units = len(unit_ids)

    # Lower-level unit centroids in UTM, indexed by position in unit_ids.
    cx = np.array([xs[unit_labels == u].mean() for u in unit_ids])
    cy = np.array([ys[unit_labels == u].mean() for u in unit_ids])
    coords = np.column_stack([cx, cy])

    n_jobs = _default_n_jobs()
    logger.info(
        "OPTICS fit (%s aggregation): %d unit centroids, %d threads "
        "(min_samples=%d, xi=%s, max_eps=%.0fm)",
        level_name, n_units, n_jobs, min_samples, xi, max_eps,
    )
    clusterer = OPTICS(
        min_samples=min_samples,
        xi=xi,
        max_eps=max_eps,
        metric="euclidean",
        n_jobs=n_jobs,
    )
    clusterer.fit(coords)
    upper_of_unit: np.ndarray = clusterer.labels_.copy()

    # Reassign noise (label == -1) to the nearest upper-level centroid.
    n_noise = int(np.sum(upper_of_unit == -1))
    if n_noise > 0:
        upper_ids = sorted(set(upper_of_unit) - {-1})
        if upper_ids:
            upper_cx = np.array([cx[upper_of_unit == g].mean() for g in upper_ids])
            upper_cy = np.array([cy[upper_of_unit == g].mean() for g in upper_ids])
            noise_mask = upper_of_unit == -1
            noise_pts = np.column_stack([cx[noise_mask], cy[noise_mask]])
            deltas = noise_pts[:, np.newaxis, :] - np.column_stack(
                [upper_cx, upper_cy]
            )[np.newaxis, :, :]
            dists = np.sqrt(np.sum(deltas ** 2, axis=2))
            nearest = np.argmin(dists, axis=1)
            noise_idx = np.where(noise_mask)[0]
            for i, gi in enumerate(nearest):
                upper_of_unit[noise_idx[i]] = upper_ids[gi]
        else:
            upper_of_unit = np.zeros_like(upper_of_unit)
        logger.info(
            "OPTICS (%s aggregation) produced %d noise unit centroids (%s%%) — "
            "reassigned",
            level_name, n_noise,
            f"{100.0 * n_noise / len(upper_of_unit):.1f}",
        )

    # Map each lower-level unit id → upper-level label.
    unit_to_upper = {unit_ids[i]: int(upper_of_unit[i]) for i in range(n_units)}
    building_labels = np.array([unit_to_upper[lab] for lab in unit_labels])

    # Relabel contiguously 0..K-1.
    mapping = {old: new for new, old in enumerate(sorted(set(building_labels)))}
    building_labels = np.array([mapping[lab] for lab in building_labels])

    n_upper = len(set(building_labels))
    logger.info(
        "Aggregated %d %s-centroids into %d %ss",
        n_units, level_name, n_upper, level_name,
    )
    return building_labels


def aggregate_stations_to_zones(
    station_labels: np.ndarray,
    centroid_lon: np.ndarray,
    centroid_lat: np.ndarray,
) -> np.ndarray:
    """Aggregate stations → zones using OPTICS on station centroids.

    Each station is represented by its UTM building-centroid mean; OPTICS
    clusters those station centroids into planning-zones (~10 stations/zone).
    The resulting zone label is broadcast back to every building belonging to
    the corresponding station.

    Parameters
    ----------
    station_labels : np.ndarray, shape (n,)
        Per-building station label (contiguous 0..K-1) from
        :func:`partition_stations` + :func:`merge_small_stations`.
    centroid_lon, centroid_lat : np.ndarray, shape (n,)
        WGS84 building centroid coordinates [degrees].

    Returns
    -------
    np.ndarray, shape (n,), dtype int
        Zone label per building in 0..K-1.
    """
    cfg = _get_zone_config()
    opt = cfg["optics"]
    # Station centroids are sparser than building centroids; use a smaller
    # min_samples so OPTICS can extract zone structure at this scale.
    return _aggregate_units_to_upper(
        station_labels, centroid_lon, centroid_lat,
        min_samples=max(3, opt["min_samples"] // 4),
        xi=opt["xi"],
        max_eps=opt["max_eps_m"],
        level_name="zone",
    )


def aggregate_zones_to_super_zones(
    zone_labels: np.ndarray,
    centroid_lon: np.ndarray,
    centroid_lat: np.ndarray,
) -> np.ndarray:
    """Aggregate zones → super-zones using OPTICS on zone centroids.

    Each zone is represented by its UTM building-centroid mean; OPTICS
    clusters those zone centroids into LP super-zones (~7 zones/super-zone).
    The resulting super-zone label is broadcast back to every building
    belonging to the corresponding zone.

    Parameters
    ----------
    zone_labels : np.ndarray, shape (n,)
        Per-building zone label (contiguous 0..K-1) from
        :func:`aggregate_stations_to_zones`.
    centroid_lon, centroid_lat : np.ndarray, shape (n,)
        WGS84 building centroid coordinates [degrees].

    Returns
    -------
    np.ndarray, shape (n,), dtype int
        Super-zone label per building in 0..K-1.
    """
    cfg = _get_zone_config()
    opt = cfg["optics"]
    # Zone centroids are even sparser; use a small min_samples.
    return _aggregate_units_to_upper(
        zone_labels, centroid_lon, centroid_lat,
        min_samples=3,
        xi=opt["xi"],
        max_eps=opt["max_eps_m"],
        level_name="super-zone",
    )


def grid_downsample(
    centroid_lon: np.ndarray,
    centroid_lat: np.ndarray,
    *,
    max_points: int | None = None,
    cell_m: float = _DOWNSAMPLE_CELL_M,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Grid-cell downsampling of building centroids for the OPTICS step.

    Full-city OPTICS (543K buildings for 西安) costs ~5× more than needed;
    the S3 spec caps the OPTICS input at 100K points (spec v2 §3.2).  Points
    are binned into ``cell_m``-wide UTM grid cells and each cell is
    represented by its mean centroid, so density mass is preserved.  The cell
    size doubles until the representative count is ≤ ``max_points`` — sparse
    or sprawling cities converge too.  Cities already under the cap are
    returned unchanged.

    Parameters
    ----------
    centroid_lon, centroid_lat : np.ndarray, shape (n,)
        WGS84 building centroid coordinates [degrees].
    max_points : int, optional
        Cap on the number of representative centroids returned.  ``None`` →
        config/default.
    cell_m : float
        Starting grid cell size [metres]; doubled until ``max_points`` is
        met.  (SLURM experiment variable.)

    Returns
    -------
    tuple[np.ndarray, np.ndarray, np.ndarray]
        ``(sample_lon, sample_lat, cell_of_building)`` — the representative
        centroids (≤ ``max_points`` of them) and, for every ORIGINAL
        building, the index of its representative in the sample arrays.
        Feed the samples to :func:`partition_zones` / ``partition_with_anchors``
        and index the labels back with ``cell_of_building`` to label every
        building.
    """
    if max_points is None:
        max_points = _get_zone_config()["optics"]["max_sample_points"]
    n = len(centroid_lon)
    if max_points < 1:
        raise ValueError("max_points must be >= 1")
    if n <= max_points:
        return centroid_lon.copy(), centroid_lat.copy(), np.arange(n)

    xs, ys = _project_to_utm(centroid_lon, centroid_lat)
    size = cell_m
    while True:
        cell_x = np.floor(xs / size).astype(np.int64)
        cell_y = np.floor(ys / size).astype(np.int64)
        _, cell_of_building = np.unique(
            np.column_stack([cell_x, cell_y]), axis=0, return_inverse=True,
        )
        if int(cell_of_building.max()) + 1 <= max_points:
            break
        size *= 2.0

    counts = np.bincount(cell_of_building)
    sample_lon = (
        np.bincount(
            cell_of_building,
            weights=np.asarray(centroid_lon, dtype=np.float64),
        )
        / counts
    )
    sample_lat = (
        np.bincount(
            cell_of_building,
            weights=np.asarray(centroid_lat, dtype=np.float64),
        )
        / counts
    )
    logger.info(
        "grid_downsample: %d → %d representative points (cell=%.0f m)",
        n, len(counts), size,
    )
    return sample_lon, sample_lat, cell_of_building


def merge_small_zones(
    labels: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    max_zones: int,
) -> np.ndarray:
    """Merge smallest zones into their nearest neighbour until capped.

    OPTICS on a dense city produces many micro-zones, far too many for the
    downstream investment LP. After projecting to UTM, repeatedly merge the
    fewest-building zone into its nearest neighbour (by centroid distance)
    until ``n_zones <= max_zones``. Labels are relabelled contiguously
    0..K-1 on return so zone ids compose cleanly with the pipe-candidate
    indices from :func:`generate_pipe_candidates`.

    Parameters
    ----------
    labels : np.ndarray
        Per-building zone labels from :func:`partition_zones`.
    xs, ys : np.ndarray
        UTM coordinates (metres) matching ``labels``.
    max_zones : int
        Target cap — the pipeline passes
        ``recommended_max_zones(n_buildings)`` so the cap scales with
        city size.
    """
    labels = labels.copy()
    unique = set(labels)
    t_merge = time.perf_counter()
    merged_n = 0
    while len(unique) > max_zones:
        merged_n += 1
        if merged_n % 50 == 0:
            logger.info(
                "merge_small_zones: %d zones left (merged %d, %.1fs)",
                len(unique), merged_n, time.perf_counter() - t_merge,
            )
        counts = {z: int(np.sum(labels == z)) for z in unique}
        smallest = min(unique, key=lambda z: counts[z])
        others = sorted(unique - {smallest})
        if not others:
            break
        centroids = np.array([
            (xs[labels == z].mean(), ys[labels == z].mean()) for z in others
        ])
        sx, sy = xs[labels == smallest].mean(), ys[labels == smallest].mean()
        dists = np.sqrt((centroids[:, 0] - sx) ** 2 + (centroids[:, 1] - sy) ** 2)
        nearest = others[int(np.argmin(dists))]
        labels[labels == smallest] = nearest
        unique = set(labels)
    logger.info(
        "merge_small_zones: %d → %d zones in %.1fs",
        merged_n + len(unique), len(unique), time.perf_counter() - t_merge,
    )
    # Relabel contiguously 0..K-1.
    mapping = {old: new for new, old in enumerate(sorted(unique))}
    return np.array([mapping[lab] for lab in labels])


def partition_with_anchors(
    centroid_lon: np.ndarray,
    centroid_lat: np.ndarray,
    anchor_lon: np.ndarray,
    anchor_lat: np.ndarray,
    *,
    min_samples: int | None = None,
    xi: float | None = None,
    max_eps: float | None = None,
    max_zones: int | None = None,
    anchor_bound_m: float | None = None,
) -> AnchoredPartition:
    """OPTICS partition post-processed to substation-anchored zones.

    sklearn's OPTICS has no seed-point mechanism (S3 spec v2 §3.1), so
    anchoring happens after clustering: every OPTICS cluster is assigned its
    nearest substation anchor (KDTree over UTM anchor centroids), and clusters
    sharing the same anchor are merged into one zone — each zone is therefore
    anchored to a unique substation service area.  If the result still
    exceeds ``max_zones``, the smallest zones are merged into their nearest
    neighbour (:func:`merge_small_zones`) as a granularity cap.

    Every output zone carries its centroid, its anchor, and the
    centroid→anchor distance; zones farther than ``anchor_bound_m`` (2 km by
    default, pinned by the spec) are flagged ``over_bound`` and counted in
    ``AnchoredPartition.n_over_bound`` — the anchor-distance diagnostic.

    Parameters
    ----------
    centroid_lon, centroid_lat : np.ndarray, shape (n,)
        WGS84 building centroid coordinates [degrees].
    anchor_lon, anchor_lat : np.ndarray, shape (m,)
        WGS84 substation anchor coordinates [degrees].
    min_samples : int, optional
        OPTICS min_samples (threaded through to :func:`partition_zones`).
        ``None`` → config/default.
    xi : float, optional
        OPTICS xi (threaded through to :func:`partition_zones`).  ``None`` →
        config/default.
    max_eps : float, optional
        OPTICS maximum neighbourhood radius [metres].  ``None`` →
        config/default.
    max_zones : int, optional
        Zone-count cap.  After anchor merging, zones still over the cap are
        merged nearest-neighbour-wise.  ``None`` → config/default.
    anchor_bound_m : float, optional
        Over-bound diagnostic threshold [metres] (2 km, pinned by spec v2).
        ``None`` → config/default.

    Returns
    -------
    AnchoredPartition
        ``labels`` (per-building zone id, contiguous 0..K-1), one
        ``AnchoredZone`` per output zone, and the over-bound count.
    """
    cfg = _get_zone_config()
    opt = cfg["optics"]
    sizing = cfg["zone_sizing"]
    if min_samples is None:
        min_samples = opt["min_samples"]
    if xi is None:
        xi = opt["xi"]
    if max_eps is None:
        max_eps = opt["max_eps_m"]
    if max_zones is None:
        max_zones = sizing["max_zones"]
    if anchor_bound_m is None:
        anchor_bound_m = opt["anchor_bound_m"]

    n = len(centroid_lon)
    if n == 0:
        raise ValueError("partition_with_anchors requires at least one building")
    if len(anchor_lon) != len(anchor_lat):
        raise ValueError("anchor_lon and anchor_lat must have equal length")
    if len(anchor_lon) == 0:
        raise ValueError("partition_with_anchors requires at least one anchor")
    if max_zones < 1:
        raise ValueError("max_zones must be >= 1")

    labels = partition_zones(
        centroid_lon, centroid_lat,
        min_samples=min_samples, xi=xi, max_eps=max_eps,
    )
    xs, ys = _project_to_utm(centroid_lon, centroid_lat)
    axs, ays = _project_to_utm(anchor_lon, anchor_lat)
    utm_crs = _infer_utm_crs(centroid_lon, centroid_lat)

    # Nearest anchor per OPTICS cluster (KDTree over UTM anchor centroids).
    cluster_ids = sorted(set(labels))
    cx, cy = zone_centroids(xs, ys, labels)
    anchor_tree = cKDTree(np.column_stack([axs, ays]))
    _, nearest_anchor = anchor_tree.query(np.column_stack([cx, cy]), k=1)

    # Merge clusters sharing the same nearest anchor — anchor uniqueness
    # first, granularity cap second.  Groups ordered by smallest cluster id
    # so the output is deterministic.
    anchor_groups: dict[int, list[int]] = {}
    for cid, aid in zip(cluster_ids, nearest_anchor, strict=True):
        anchor_groups.setdefault(int(aid), []).append(cid)
    merged = np.empty(n, dtype=int)
    for zone_id, aid in enumerate(
        sorted(anchor_groups, key=lambda a: min(anchor_groups[a]))
    ):
        for cid in anchor_groups[aid]:
            merged[labels == cid] = zone_id

    # Granularity cap: nearest-neighbour merge of the smallest zones.
    if len(anchor_groups) > max_zones:
        merged = merge_small_zones(merged, xs, ys, max_zones=max_zones)

    # Finalise zone descriptors: centroid → nearest anchor distance (spec
    # §3.3 semantics) in UTM, coordinates reported in WGS84.
    to_wgs84 = pyproj.Transformer.from_crs(
        utm_crs, pyproj.CRS("EPSG:4326"), always_xy=True,
    )
    zone_ids = sorted(set(merged))
    zcx, zcy = zone_centroids(xs, ys, merged)
    dists, a_idx = anchor_tree.query(np.column_stack([zcx, zcy]), k=1)

    zones: list[AnchoredZone] = []
    n_over_bound = 0
    for zid in zone_ids:
        distance = float(dists[zid])
        aid = int(a_idx[zid])
        lon, lat = to_wgs84.transform(zcx[zid], zcy[zid])
        alon, alat = to_wgs84.transform(axs[aid], ays[aid])
        zones.append(AnchoredZone(
            zone_id=zid,
            n_buildings=int(np.sum(merged == zid)),
            centroid_lon=float(lon),
            centroid_lat=float(lat),
            anchor_id=aid,
            anchor_lon=float(alon),
            anchor_lat=float(alat),
            distance_m=distance,
            over_bound=distance > anchor_bound_m,
        ))
        if distance > anchor_bound_m:
            n_over_bound += 1

    logger.info(
        "Anchored partition: %d zones from %d OPTICS clusters over %d anchors "
        "(%d zones over %.0f m bound)",
        len(zones), len(cluster_ids), len(anchor_lon),
        n_over_bound, anchor_bound_m,
    )
    return AnchoredPartition(
        labels=merged,
        zones=tuple(zones),
        n_zones=len(zones),
        n_over_bound=n_over_bound,
    )


def zone_centroids(
    xs: np.ndarray, ys: np.ndarray, labels: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Mean UTM (x, y) of each zone, indexed by zone id 0..K-1."""
    zone_ids = sorted(set(labels))
    cx = np.array([xs[labels == z].mean() for z in zone_ids])
    cy = np.array([ys[labels == z].mean() for z in zone_ids])
    return cx, cy


def classify_zones_urban_rural(
    zone_labels: np.ndarray,
    centroid_lon: np.ndarray,
    centroid_lat: np.ndarray,
    center_lons: np.ndarray,
    center_lats: np.ndarray,
    *,
    urban_distance_km: float = 3.0,
) -> dict[str, bool]:
    """Classify each zone as urban (gas-available) or rural (no gas).

    Zones whose centroid lies within ``urban_distance_km`` of the nearest
    urban center are tagged ``gas_available=True``; the rest are rural
    (``gas_available=False``).  This is the spatial expression of the
    城郊结构: dense urban cores have gas pipeline infrastructure,
    outlying villages rely on distributed renewables (heat pumps,
    biomass, solar).

    Parameters
    ----------
    zone_labels : np.ndarray, shape (n,)
        Zone label per building (0..K-1).
    centroid_lon : np.ndarray, shape (n,)
        WGS84 longitude of each building [deg].
    centroid_lat : np.ndarray, shape (n,)
        WGS84 latitude of each building [deg].
    center_lons : np.ndarray, shape (m,)
        Longitude of each urban center [deg].
    center_lats : np.ndarray, shape (m,)
        Latitude of each urban center [deg].
    urban_distance_km : float
        Distance threshold [km].  Zones within this distance of the
        nearest center are urban; default 3 km.

    Returns
    -------
    dict[str, bool]
        ``{str(zone_id): gas_available}`` per zone.
    """
    if len(center_lons) == 0:
        # No center info → all zones default to urban (backward compat).
        zone_ids = sorted(set(zone_labels))
        return {str(z): True for z in zone_ids}

    # Project buildings and centers to UTM for metric distance.
    xs, ys = _project_to_utm(centroid_lon, centroid_lat)
    utm_crs = _infer_utm_crs(centroid_lon, centroid_lat)
    to_utm = pyproj.Transformer.from_crs(
        pyproj.CRS("EPSG:4326"), utm_crs, always_xy=True
    )
    cx, cy = to_utm.transform(center_lons, center_lats)

    zone_ids = sorted(set(zone_labels))
    result: dict[str, bool] = {}
    for z in zone_ids:
        mask = zone_labels == z
        zx = float(xs[mask].mean())
        zy = float(ys[mask].mean())
        # Distance [m] to nearest center.
        dx = cx - zx
        dy = cy - zy
        dists = np.sqrt(dx * dx + dy * dy)
        nearest_m = float(dists.min())
        result[str(z)] = nearest_m < urban_distance_km * 1000.0
    n_urban = sum(1 for v in result.values() if v)
    logger.info(
        "Zone classification: %d urban (gas) / %d rural (no gas) "
        "(urban_distance_km=%.1f)",
        n_urban, len(result) - n_urban, urban_distance_km,
    )
    return result


def generate_pipe_candidates(
    zone_x: np.ndarray,
    zone_y: np.ndarray,
    *,
    utm_crs: pyproj.CRS,
    min_length_m: float = _MIN_PIPE_M,
    level: str = "zone",
) -> list[tuple[int, int, float, LineString]]:
    """Delaunay triangulation of zone centroids → candidate pipe segments.

    Parameters
    ----------
    zone_x : np.ndarray, shape (K,)
        UTM eastings of zone centroids [metres].
    zone_y : np.ndarray, shape (K,)
        UTM northings of zone centroids [metres].
    utm_crs : pyproj.CRS
        CRS that ``zone_x``/``zone_y`` are projected in (inferred at partition
        time and threaded through so this function need not re-infer UTM from
        geographic coords again).
    min_length_m : float
        Drop candidates shorter than this.
    level : str
        Hierarchy level of the centroids (``"station"``, ``"zone"``, or
        ``"super_zone"``).  Used for logging and downstream column naming.
        Default ``"zone"``.

    Returns
    -------
    list[tuple[int, int, float, LineString]]
        One entry per candidate: ``(from_zone, to_zone, length_m, geometry)``.
        Geometry is stored in WGS84 (consistent with buildings/roads layers).
    """
    if len(zone_x) < 2:
        return []

    pts = np.column_stack([zone_x, zone_y])
    if len(zone_x) == 2:
        simples = [(0, 1)]
    else:
        tri = Delaunay(pts)
        # Dedupe edges from the triangulation's simplices.
        edge_set: set[tuple[int, int]] = set()
        for simplex in tri.simplices:
            for a, b in ((simplex[0], simplex[1]),
                         (simplex[1], simplex[2]),
                         (simplex[2], simplex[0])):
                edge_set.add((min(a, b), max(a, b)))
        simples = list(edge_set)

    wgs84 = pyproj.CRS("EPSG:4326")
    to_wgs84 = pyproj.Transformer.from_crs(utm_crs, wgs84, always_xy=True)

    candidates: list[tuple[int, int, float, LineString]] = []
    for a, b in simples:
        length = float(np.hypot(zone_x[a] - zone_x[b], zone_y[a] - zone_y[b]))
        if length < min_length_m:
            continue
        x0, y0 = to_wgs84.transform(zone_x[a], zone_y[a])
        x1, y1 = to_wgs84.transform(zone_x[b], zone_y[b])
        geom = LineString([(x0, y0), (x1, y1)])
        candidates.append((a, b, length, geom))

    logger.info(
        "Delaunay produced %d pipe candidates for %d %s centroids (min_length=%.0fm)",
        len(candidates), len(zone_x), level, min_length_m,
    )
    return candidates
