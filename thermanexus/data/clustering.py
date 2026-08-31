"""时序聚类——k-medoids 典型日选取 + OPTICS 自动分区。

保留在 data/（非 forge/），因为它是必经路径：
投资 LP 需要典型日约简（D34）。forge/spatial_clustering.py
提供空间 OPTICS 聚类（建筑坐标 → zone 划分），本模块提供
时序 OPTICS 聚类（需求曲线 → 典型日）。

两种模式：
- ``select_typical_days()``：k-medoids（需指定 K，确定性高）
- ``select_typical_days_optics()``：OPTICS（自动确定 K，无需超参）

References
----------
algorithm/03 -- two-stage decomposition (k-medoids typical days)
Marquant 2017 -- k-medoids for energy system typical periods
Ankerst 1999 -- OPTICS density-based clustering
"""

from __future__ import annotations

import numpy as np
from scipy.spatial.distance import cdist

from contracts import ModelInput


def compute_cluster_weights(cluster_sizes: list[int]) -> list[float]:
    """Normalised cluster weights from cluster sizes.

    weight[i] = size[i] / sum(sizes).  Sum of weights = 1.0.
    """
    total = sum(cluster_sizes)
    if total == 0:
        raise ValueError("cluster_sizes sum to zero")
    return [s / total for s in cluster_sizes]


def _kmedoids_fit(
    data: np.ndarray,
    n_clusters: int,
    max_iter: int = 100,
    random_state: int = 42,
) -> tuple[list[int], np.ndarray]:
    """Partitioning Around Medoids (PAM) with alternating refinement.

    Initialises medoids randomly, then alternates between assignment
    and update steps until convergence or max_iter.

    Parameters
    ----------
    data : np.ndarray, shape (n_samples, n_features)
    n_clusters : int
    max_iter : int
    random_state : int

    Returns
    -------
    medoid_indices : list[int]
    labels : np.ndarray, shape (n_samples,), dtype=int
    """
    n_samples = data.shape[0]
    rng = np.random.default_rng(random_state)

    # Initialise medoids randomly without replacement
    medoid_indices = sorted(rng.choice(n_samples, size=n_clusters, replace=False).tolist())

    # Precompute pairwise distance matrix (symmetric)
    dist = cdist(data, data, metric="euclidean")

    for _ in range(max_iter):
        # Assignment: each point to its nearest medoid
        labels = np.argmin(dist[:, medoid_indices], axis=1)

        # Update: for each cluster, pick the point that minimises
        # the sum of distances to all other members
        new_medoid_indices = []
        for k in range(n_clusters):
            cluster_mask = labels == k
            if not cluster_mask.any():
                # Empty cluster: keep old medoid
                new_medoid_indices.append(medoid_indices[k])
                continue
            cluster_idx = np.where(cluster_mask)[0]
            intra_dists = dist[cluster_idx][:, cluster_idx].sum(axis=1)
            best_local = cluster_idx[np.argmin(intra_dists)]
            new_medoid_indices.append(int(best_local))

        new_medoid_indices = sorted(new_medoid_indices)
        if new_medoid_indices == medoid_indices:
            break
        medoid_indices = new_medoid_indices

    # Final assignment
    labels = np.argmin(dist[:, medoid_indices], axis=1)
    return medoid_indices, labels


def select_typical_days(
    demand: np.ndarray,
    n_clusters: int = 12,
) -> tuple[list[int], list[float]]:
    """Select typical days via k-medoids clustering.

    Parameters
    ----------
    demand : np.ndarray, shape (n_days, 24 * n_zones)
        Flattened daily demand vectors.  Each row is one day's 24h demand
        profile for all zones concatenated.
    n_clusters : int
        Number of typical days (K).  Default 12 for heating season (~151 days).
        Set to 24 for year-round clustering (C13 cross-typical-day SOC).

    Returns
    -------
    medoid_indices : list[int]
        Row indices of the K medoid (representative) days.
    weights : list[float]
        Normalised weight per cluster (proportional to cluster size).

    Raises
    ------
    ValueError
        If n_clusters > n_days or n_clusters < 1.
    """
    n_days = demand.shape[0]

    if n_clusters < 1:
        raise ValueError(f"n_clusters must be >= 1, got {n_clusters}")
    if n_clusters > n_days:
        raise ValueError(
            f"n_clusters ({n_clusters}) cannot exceed n_days ({n_days})"
        )

    medoid_indices, labels = _kmedoids_fit(demand, n_clusters=n_clusters)

    # Count cluster sizes
    cluster_sizes = [
        int(np.sum(labels == i)) for i in range(n_clusters)
    ]
    weights = compute_cluster_weights(cluster_sizes)

    return medoid_indices, weights


def select_typical_days_optics(
    demand: np.ndarray,
    min_samples: int = 3,
    xi: float = 0.05,
    max_eps: float | None = None,
    min_clusters: int = 2,
    max_clusters: int = 24,
) -> tuple[list[int], list[float]]:
    """Select typical days via OPTICS density-based clustering (auto K).

    Unlike :func:`select_typical_days` (k-medoids), OPTICS does **not**
    require the number of clusters to be specified in advance.  It
    automatically determines K from the density structure of the demand
    data, making it suitable for scenarios where the appropriate number
    of typical days is unknown.

    Each cluster's medoid (the point with smallest mean distance to
    other members) is chosen as the representative day.

    Parameters
    ----------
    demand : np.ndarray, shape (n_days, 24 * n_zones)
        Flattened daily demand vectors.  Each row is one day's 24h demand
        profile for all zones concatenated.
    min_samples : int, default 3
        Minimum number of points to form a dense region (OPTICS parameter).
        Smaller values detect finer structure but are more sensitive to
        noise.
    xi : float, default 0.05
        OPTICS xi parameter controlling the steepness of cluster
        boundaries.  Smaller values produce more clusters.
    max_eps : float or None, default None
        Maximum neighbourhood radius.  None → infinity (use full
        distance range).  Setting a finite value speeds up computation
        for large datasets.
    min_clusters : int, default 2
        Minimum acceptable number of clusters.  If OPTICS finds fewer,
        falls back to k-medoids with K=min_clusters.
    max_clusters : int, default 24
        Maximum acceptable number of clusters.  If OPTICS finds more,
        merges the smallest clusters until K <= max_clusters.

    Returns
    -------
    medoid_indices : list[int]
        Row indices of the representative days (one per cluster).
    weights : list[float]
        Normalised weight per cluster (proportional to cluster size).

    Raises
    ------
    ValueError
        If demand has fewer than 2 rows.

    References
    ----------
    Ankerst et al. (1999). OPTICS: Ordering Points To Identify the
    Clustering Structure.  ACM SIGMOD.
    """
    n_days = demand.shape[0]
    if n_days < 2:
        raise ValueError(f"demand must have >= 2 rows, got {n_days}")

    from sklearn.cluster import OPTICS

    clusterer = OPTICS(
        min_samples=min(min_samples, n_days),
        xi=xi,
        max_eps=max_eps if max_eps is not None else np.inf,
        metric="euclidean",
    )
    clusterer.fit(demand)

    labels = clusterer.labels_
    unique_labels = set(labels)
    unique_labels.discard(-1)  # Remove noise label.
    n_clusters = len(unique_labels)

    # Post-process: enforce cluster count bounds.
    if n_clusters < min_clusters:
        # Fall back to k-medoids with the minimum acceptable K.
        return select_typical_days(demand, n_clusters=min_clusters)

    if n_clusters > max_clusters:
        # Merge smallest clusters until within budget.
        labels = _merge_small_clusters(demand, labels, max_clusters)
        unique_labels = set(labels)
        unique_labels.discard(-1)
        n_clusters = len(unique_labels)

    # Compute medoid for each cluster.
    medoid_indices: list[int] = []
    cluster_sizes: list[int] = []
    for k in sorted(unique_labels):
        mask = labels == k
        indices = np.where(mask)[0]
        cluster_sizes.append(int(mask.sum()))
        if len(indices) == 1:
            medoid_indices.append(int(indices[0]))
            continue
        # Medoid = point with minimum mean distance to other members.
        sub_dist = cdist(demand[indices], demand[indices], metric="euclidean")
        mean_dists = sub_dist.mean(axis=1)
        medoid_indices.append(int(indices[np.argmin(mean_dists)]))

    weights = compute_cluster_weights(cluster_sizes)
    return medoid_indices, weights


def select_typical_days_per_super_zone(
    model_input: ModelInput,
    n_clusters: int = 12,
) -> dict[str, tuple[list[int], list[float]]]:
    """Each super-zone independently selects typical days (spatial heterogeneity).

    不同 super-zone 的气象/需求时序差异显著（城市尺度空间异质性），
    统一典型日会丢失局部特征。本函数对每个 super-zone 独立运行
    k-medoids，返回各自的 (medoid_indices, weights)。

    super-zone 的典型日基于其下属 zone 的逐时需求拼接向量聚类——
    与 ``select_typical_days`` 同算法，仅输入数据限定到该 super-zone。

    Parameters
    ----------
    model_input : ModelInput
        已装配的 ModelInput（须含 ``super_zone_ids``、``zone_ids``、
        ``zone_to_super_zone`` 与 ``demand``）。无 super-zone 分解时
        返回空字典。
    n_clusters : int, default 12
        每个 super-zone 的典型日数 K。

    Returns
    -------
    dict[str, tuple[list[int], list[float]]]
        ``{super_zone_id: (medoid_indices, weights)}``。medoid_indices
        为 ``model_input.demand`` 行域（日索引）内的代表日位置。
    """
    if not isinstance(model_input, ModelInput):
        raise TypeError("model_input must be a ModelInput instance")

    sz_ids = model_input.super_zone_ids
    if not sz_ids:
        return {}

    zone_to_sz = model_input.zone_to_super_zone
    zone_ids = model_input.zone_ids
    # zone_id → column index in demand
    zone_col = {zid: j for j, zid in enumerate(zone_ids)}

    # super-zone → zone 列索引
    sz_cols: dict[str, list[int]] = {sz: [] for sz in sz_ids}
    for zid, sz in zone_to_sz.items():
        if sz in sz_cols and zid in zone_col:
            sz_cols[sz].append(zone_col[zid])

    demand = model_input.demand  # [T, Z]
    n_days = demand.shape[0] // 24
    if n_days < 1:
        return {}

    result: dict[str, tuple[list[int], list[float]]] = {}
    for sz in sz_ids:
        cols = sz_cols.get(sz, [])
        if not cols:
            continue
        # 拼接该 super-zone 下属 zone 的逐日向量 [n_days, 24 * n_zones_in_sz]
        sz_demand = demand[:, cols]  # [T, n_zones_in_sz]
        daily = sz_demand.reshape(n_days, -1)
        medoids, weights = select_typical_days(daily, n_clusters=n_clusters)
        result[sz] = (medoids, weights)

    return result


def _merge_small_clusters(
    data: np.ndarray,
    labels: np.ndarray,
    target_k: int,
) -> np.ndarray:
    """Merge smallest clusters until K <= target_k.

    Iteratively merges the smallest cluster into its nearest neighbour
    (measured by centroid distance) until the number of clusters is
    within the target.
    """
    labels = labels.copy()
    unique = set(labels)
    unique.discard(-1)

    while len(unique) > target_k:
        # Find smallest cluster.
        cluster_sizes = {k: int(np.sum(labels == k)) for k in unique}
        smallest_k = min(cluster_sizes, key=lambda k: cluster_sizes[k])

        # Find nearest cluster by centroid distance.
        centroids = {}
        for k in unique:
            mask = labels == k
            centroids[k] = data[mask].mean(axis=0)

        smallest_centroid = centroids[smallest_k]
        best_dist = np.inf
        best_k = None
        for k in unique:
            if k == smallest_k:
                continue
            d = float(np.linalg.norm(centroids[k] - smallest_centroid))
            if d < best_dist:
                best_dist = d
                best_k = k

        if best_k is None:
            break

        # Merge smallest into best.
        labels[labels == smallest_k] = best_k
        unique.discard(smallest_k)

    return labels
