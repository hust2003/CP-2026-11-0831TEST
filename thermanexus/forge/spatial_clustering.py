"""基于 OPTICS + 密度分析的 zone 划分空间聚类。

从建筑坐标数据自动提供 zone 边界建议。使用 Ankerst 等（1999）提出的
OPTICS 算法，该方法被 Marquant 2017 推荐用于区域供热空间聚合。

时序聚类（k-medoids 典型日选取）请使用 ``thermanexus.data.clustering.select_typical_days``。

参考文献
----------
- Marquant, J. F., et al. (2017). A holarchic approach for multi-scale
  distributed energy system optimisation. Applied Energy, 208, 935–953.
- 推导 X4：OPTICS + HI + Leiden 协同作用
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class ZonePartitioningSuggestion:
    """OPTICS clustering result for zone partitioning.

    Attributes
    ----------
    labels : np.ndarray, shape (n_buildings,)
        Zone label for each building.  -1 denotes noise/outlier.
    outliers : np.ndarray, shape (n_buildings,), dtype bool
        True for buildings classified as noise by OPTICS.
    reachability_plot : np.ndarray, shape (n_buildings,)
        OPTICS reachability distance for each point, in the order
        visited.  Useful for rendering the reachability plot in the
        frontend.
    """

    labels: np.ndarray
    outliers: np.ndarray
    reachability_plot: np.ndarray


def suggest_zone_partitioning(
    building_locations: np.ndarray,
    min_samples: int = 4,
    xi: float = 0.05,
    max_eps: float = 200.0,
) -> ZonePartitioningSuggestion:
    """Suggest zone partitions from building coordinates using OPTICS.

    Parameters
    ----------
    building_locations : np.ndarray, shape (n, 2)
        Building coordinates in metres (projected CRS, e.g. UTM).
        Columns: [x, y].
    min_samples : int, default 4
        Minimum number of points to form a cluster.
    xi : float, default 0.05
        OPTICS xi parameter for cluster extraction — smaller values
        produce more clusters.
    max_eps : float, default 200.0
        Maximum neighbourhood radius in metres.

    Returns
    -------
    ZonePartitioningSuggestion
    """
    from sklearn.cluster import OPTICS

    clusterer = OPTICS(
        min_samples=min_samples,
        xi=xi,
        max_eps=max_eps,
        metric="euclidean",
        n_jobs=1,
    )
    clusterer.fit(building_locations)

    labels = clusterer.labels_
    outliers = labels == -1
    reachability = clusterer.reachability_

    # OPTICS may produce np.inf for unprocessed points; replace with
    # max_eps for plotting consistency.
    reachability = np.where(np.isinf(reachability), max_eps, reachability)

    return ZonePartitioningSuggestion(
        labels=labels,
        outliers=outliers,
        reachability_plot=reachability,
    )


def density_coefficient(
    building_locations: np.ndarray,
    zone_labels: np.ndarray,
) -> dict[int, float]:
    """Compute per-zone building density coefficient.

    The density coefficient is the normalised inverse of the mean pairwise
    building distance within each zone.  High values (> 0.7) indicate
    compact clusters suitable for centralised heating; low values (< 0.3)
    suggest distributed solutions.

    Parameters
    ----------
    building_locations : np.ndarray, shape (n, 2)
        Building coordinates in metres.
    zone_labels : np.ndarray, shape (n,), dtype int
        Zone label per building.  Noise points (label = -1) are ignored.

    Returns
    -------
    dict[int, float]
        Mapping from zone label to density coefficient in (0, 1].
    """
    unique_labels = sorted(set(zone_labels) - {-1})
    result: dict[int, float] = {}

    # Collect per-zone densities
    raw_densities: dict[int, float] = {}
    for label in unique_labels:
        mask = zone_labels == label
        pts = building_locations[mask]
        if len(pts) < 2:
            raw_densities[label] = 1.0
            continue
        # Mean pairwise distance via vectorised computation
        diff = pts[:, np.newaxis, :] - pts[np.newaxis, :, :]
        pairwise_dist = np.sqrt(np.sum(diff**2, axis=2))
        mean_dist = pairwise_dist.sum() / (len(pts) * (len(pts) - 1))
        raw_densities[label] = 1.0 / (1.0 + mean_dist)

    # Normalise so max density = 1.0
    if raw_densities:
        max_density = max(raw_densities.values())
        for label in unique_labels:
            result[label] = raw_densities[label] / max_density

    return result
