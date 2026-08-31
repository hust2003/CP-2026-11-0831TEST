"""网络分区分析（P2-A）。

基于导纳矩阵特征值的谱分区——将大网络分解为可独立优化的子区域。
纯后处理——读 LP 对偶值（LMP）构建导纳矩阵。

参考文献
--------
Huzsvar 2023 — Leiden 社区检测在分区优化中的应用。
"""

from __future__ import annotations

import numpy as np


def spectral_partition(
    admittance_matrix: np.ndarray,
    n_partitions: int = 2,
) -> list[np.ndarray]:
    """谱分区——基于拉普拉斯矩阵特征向量。

    Parameters
    ----------
    admittance_matrix : np.ndarray
        导纳矩阵 (N×N)，对称。
    n_partitions : int
        目标分区数。

    Returns
    -------
    list[np.ndarray]
        每个分区的节点索引数组。
    """
    n = admittance_matrix.shape[0]
    if n == 0 or n_partitions <= 0:
        return []
    if n_partitions >= n:
        return [np.array([i]) for i in range(n)]

    # Laplacian L = D - A.
    degree = np.sum(np.abs(admittance_matrix), axis=1)
    laplacian = np.diag(degree) - admittance_matrix

    # Compute smallest eigenvalues (excluding zero).
    n_eig = min(n_partitions + 1, n)
    try:
        eigenvalues, eigenvectors = np.linalg.eigh(laplacian)
    except np.linalg.LinAlgError:
        return [np.arange(n)]

    # Use eigenvectors 1..n_partitions (skip the zero-eigenvalue one).
    features = eigenvectors[:, 1:n_eig]

    # Simple k-means on spectral features (deterministic init).
    labels = _kmeans_simple(features, n_partitions)

    partitions: list[np.ndarray] = []
    for k in range(n_partitions):
        idx = np.where(labels == k)[0]
        if len(idx) > 0:
            partitions.append(idx)

    return partitions


def _kmeans_simple(
    data: np.ndarray, k: int, max_iter: int = 50
) -> np.ndarray:
    """简化 k-means（确定性初始化：均匀采样）。"""
    n = data.shape[0]
    if n == 0:
        return np.array([], dtype=int)

    # Deterministic init: pick k evenly spaced points.
    indices = np.linspace(0, n - 1, k, dtype=int)
    centroids = data[indices]

    labels = np.zeros(n, dtype=int)
    for _ in range(max_iter):
        # Assign.
        distances = np.array([
            np.sum((data - c) ** 2, axis=1) for c in centroids
        ])
        new_labels = np.argmin(distances, axis=0)
        if np.array_equal(new_labels, labels):
            break
        labels = new_labels
        # Update.
        for j in range(k):
            mask = labels == j
            if np.any(mask):
                centroids[j] = data[mask].mean(axis=0)

    return labels
