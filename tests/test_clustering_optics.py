"""data/clustering.py OPTICS 自动分区测试。"""

import numpy as np
import pytest

from thermanexus.data.clustering import (
    _merge_small_clusters,
    select_typical_days_optics,
)


@pytest.fixture
def multi_modal_demand():
    """Synthetic demand with 3 clear regimes (mild/cold/extreme)."""
    rng = np.random.default_rng(42)
    n_per = 30
    # Mild days: low demand, small variance.
    mild = rng.normal(30, 5, size=(n_per, 24))
    # Cold days: high demand.
    cold = rng.normal(80, 10, size=(n_per, 24))
    # Extreme days: very high demand.
    extreme = rng.normal(150, 15, size=(n_per, 24))
    return np.concatenate([mild, cold, extreme], axis=0)


def test_optics_detects_three_regimes(multi_modal_demand):
    """OPTICS should find ~3 clusters for clearly separated regimes."""
    medoids, weights = select_typical_days_optics(
        multi_modal_demand, min_samples=3, xi=0.05,
    )
    # Should find 2–4 clusters (3 ideal, but allow some flexibility).
    assert 2 <= len(medoids) <= 5, f"Expected 2-5 clusters, got {len(medoids)}"
    assert len(medoids) == len(weights)
    assert abs(sum(weights) - 1.0) < 1e-10


def test_optics_medoids_within_range(multi_modal_demand):
    """All medoid indices must be valid row indices."""
    medoids, _ = select_typical_days_optics(multi_modal_demand)
    n_days = multi_modal_demand.shape[0]
    assert all(0 <= m < n_days for m in medoids)


def test_optics_weights_positive_and_normalised(multi_modal_demand):
    """Weights are positive and sum to 1."""
    _, weights = select_typical_days_optics(multi_modal_demand)
    assert all(w > 0 for w in weights)
    assert sum(weights) == pytest.approx(1.0)


def test_optics_fallback_to_kmedoids_when_too_few_clusters():
    """When OPTICS finds < min_clusters, falls back to k-medoids."""
    # Uniform data — OPTICS may find 0-1 clusters.
    rng = np.random.default_rng(42)
    uniform = rng.normal(50, 1, size=(20, 24))  # Very tight distribution.
    medoids, weights = select_typical_days_optics(
        uniform, min_clusters=2, min_samples=3,
    )
    # Should fall back to k-medoids with K=2.
    assert len(medoids) >= 2


def test_optics_max_clusters_cap():
    """OPTICS respects max_clusters by merging small clusters."""
    rng = np.random.default_rng(42)
    # Many small distinct groups.
    data = rng.normal(50, 20, size=(100, 24))
    medoids, weights = select_typical_days_optics(
        data, max_clusters=5, min_samples=2, xi=0.02,
    )
    assert len(medoids) <= 5


def test_optics_rejects_too_few_rows():
    """OPTICS raises ValueError for < 2 rows."""
    with pytest.raises(ValueError, match=">= 2"):
        select_typical_days_optics(np.ones((1, 24)))


def test_merge_small_clusters_basic():
    """_merge_small_clusters reduces K to target."""
    rng = np.random.default_rng(42)
    data = rng.standard_normal((50, 10))
    labels = np.array([i % 10 for i in range(50)])  # 10 clusters.
    merged = _merge_small_clusters(data, labels, target_k=3)
    n_merged = len(set(merged) - {-1})
    assert n_merged <= 3


def test_merge_small_clusters_preserves_data():
    """Merged labels cover all original non-noise points."""
    rng = np.random.default_rng(42)
    data = rng.standard_normal((30, 5))
    labels = np.array([i % 5 for i in range(30)])
    merged = _merge_small_clusters(data, labels, target_k=2)
    # No new noise introduced; all original labels mapped.
    assert set(merged).issubset(set(labels) | set(range(max(labels) + 1)))


def test_optics_deterministic_with_seed():
    """OPTICS is deterministic for fixed input (no randomness in algorithm)."""
    rng = np.random.default_rng(42)
    data = rng.normal(50, 15, size=(40, 24))
    m1, w1 = select_typical_days_optics(data)
    m2, w2 = select_typical_days_optics(data)
    assert m1 == m2
    assert w1 == w2
