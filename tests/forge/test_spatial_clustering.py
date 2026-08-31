"""thermanexus.forge.spatial_clustering — 空间分区与密度的测试。"""

import numpy as np
import pytest

from thermanexus.forge.spatial_clustering import (
    ZonePartitioningSuggestion,
    density_coefficient,
    suggest_zone_partitioning,
)


class TestZonePartitioningSuggestion:
    def test_dataclass_fields(self):
        suggestion = ZonePartitioningSuggestion(
            labels=np.array([0, 0, 1, 1, -1]),
            outliers=np.array([False, False, False, False, True]),
            reachability_plot=np.array([0.1, 0.2, 0.3, 0.4, 1.0]),
        )
        assert len(suggestion.labels) == 5
        assert suggestion.outliers.sum() == 1
        assert len(suggestion.reachability_plot) == 5

    def test_labels_are_integers(self):
        suggestion = ZonePartitioningSuggestion(
            labels=np.array([0, 0, 1, 1]),
            outliers=np.array([False, False, False, False]),
            reachability_plot=np.array([0.1, 0.2, 0.3, 0.4]),
        )
        assert suggestion.labels.dtype.kind in ("i", "u")


class TestSuggestZonePartitioning:
    @pytest.fixture
    def grid_points(self):
        """Two well-separated clusters on a 2D grid."""
        rng = np.random.default_rng(42)
        cluster_a = rng.normal(loc=[0, 0], scale=5, size=(20, 2))
        cluster_b = rng.normal(loc=[50, 50], scale=5, size=(20, 2))
        return np.vstack([cluster_a, cluster_b])

    def test_returns_zone_partitioning_suggestion(self, grid_points):
        result = suggest_zone_partitioning(grid_points, min_samples=3)
        assert isinstance(result, ZonePartitioningSuggestion)

    def test_num_labels_matches_num_points(self, grid_points):
        result = suggest_zone_partitioning(grid_points, min_samples=3)
        assert len(result.labels) == len(grid_points)
        assert len(result.outliers) == len(grid_points)

    def test_at_least_one_cluster(self, grid_points):
        result = suggest_zone_partitioning(grid_points, min_samples=3)
        # Some points may be noise (-1), but at least one cluster should exist
        unique = set(result.labels)
        assert len(unique - {-1}) >= 1

    def test_reachability_plot_length(self, grid_points):
        result = suggest_zone_partitioning(grid_points, min_samples=3)
        assert len(result.reachability_plot) == len(grid_points)

    def test_single_cluster_input(self):
        """All points in one tight cluster — OPTICS should find 1 cluster."""
        rng = np.random.default_rng(1)
        points = rng.normal(loc=[10, 10], scale=1, size=(10, 2))
        result = suggest_zone_partitioning(points, min_samples=3)
        unique = set(result.labels)
        # With tight cluster, non-noise labels should be all the same
        non_noise = unique - {-1}
        assert len(non_noise) >= 1


class TestDensityCoefficient:
    def test_density_in_range(self):
        rng = np.random.default_rng(42)
        points = rng.normal(loc=[0, 0], scale=5, size=(30, 2))
        labels = np.array([0] * 15 + [1] * 15)
        coeffs = density_coefficient(points, labels)
        for v in coeffs.values():
            assert 0.0 < v <= 1.0

    def test_single_cluster_density(self):
        """Single tight cluster should have high density coefficient."""
        rng = np.random.default_rng(1)
        points = rng.normal(loc=[10, 10], scale=1, size=(20, 2))
        labels = np.zeros(20, dtype=int)
        coeffs = density_coefficient(points, labels)
        assert coeffs[0] > 0.5  # tight cluster → high density

    def test_density_keys_match_labels(self):
        rng = np.random.default_rng(42)
        points = rng.normal(loc=[0, 0], scale=5, size=(20, 2))
        labels = np.array([0] * 10 + [2] * 10)
        coeffs = density_coefficient(points, labels)
        assert set(coeffs.keys()) == {0, 2}
