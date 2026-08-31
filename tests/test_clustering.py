"""thermanexus.data.clustering — k-medoids 典型日选取的测试。"""
import numpy as np
import pytest

from contracts import ModelInput
from thermanexus.data.clustering import (
    compute_cluster_weights,
    select_typical_days,
    select_typical_days_per_super_zone,
)


class TestComputeClusterWeights:
    def test_sum_to_one(self):
        weights = compute_cluster_weights([30, 20, 50])
        assert sum(weights) == pytest.approx(1.0)

    def test_single_cluster(self):
        weights = compute_cluster_weights([100])
        assert weights == [1.0]

    def test_equal_sizes(self):
        weights = compute_cluster_weights([25, 25, 25, 25])
        assert all(w == pytest.approx(0.25) for w in weights)

    def test_all_positive(self):
        weights = compute_cluster_weights([1, 1, 1])
        assert all(w > 0 for w in weights)


class TestSelectTypicalDays:
    @pytest.fixture
    def demand_matrix(self):
        """Synthetic daily demand: 30 days, 2 zones x 24h = 48 features."""
        n_days = 30
        n_features = 48  # 2 zones x 24h
        rng = np.random.default_rng(42)
        # Three distinct patterns
        demand = np.zeros((n_days, n_features))
        # Pattern 1: cold weekdays (days 0-9)
        demand[:10] = rng.normal(500, 50, size=(10, n_features))
        # Pattern 2: mild weekdays (days 10-19)
        demand[10:20] = rng.normal(300, 40, size=(10, n_features))
        # Pattern 3: weekends (days 20-29)
        demand[20:] = rng.normal(200, 30, size=(10, n_features))
        return np.maximum(demand, 0.0)

    def test_returns_valid_medoid_indices(self, demand_matrix):
        medoids, weights = select_typical_days(demand_matrix, n_clusters=3)
        assert len(medoids) == 3
        assert len(weights) == 3
        # Medoid indices must be within range
        for idx in medoids:
            assert 0 <= idx < 30

    def test_weights_sum_to_one(self, demand_matrix):
        _, weights = select_typical_days(demand_matrix, n_clusters=3)
        assert sum(weights) == pytest.approx(1.0)

    def test_k1_returns_single_medoid(self, demand_matrix):
        medoids, weights = select_typical_days(demand_matrix, n_clusters=1)
        assert len(medoids) == 1
        assert weights == [1.0]

    def test_default_k12(self, demand_matrix):
        """n_clusters defaults to 12."""
        medoids, weights = select_typical_days(demand_matrix)
        assert len(medoids) == min(12, len(demand_matrix))
        assert len(weights) == len(medoids)

    def test_k24_for_year_round(self, demand_matrix):
        """C13 year-round clustering: K=24."""
        # Need enough days for 24 clusters
        large_demand = np.tile(demand_matrix, (3, 1))  # 90 days
        medoids, weights = select_typical_days(large_demand, n_clusters=24)
        assert len(medoids) == 24
        assert len(weights) == 24
        assert sum(weights) == pytest.approx(1.0)

    def test_k_cannot_exceed_n_days(self, demand_matrix):
        """Requesting more clusters than days should raise ValueError."""
        with pytest.raises(ValueError):
            select_typical_days(demand_matrix, n_clusters=50)


class TestSelectTypicalDaysPerSuperZone:
    """Phase 4: 每个 super-zone 独立选取典型日（空间异质性）。"""

    @pytest.fixture
    def mi_two_sz(self):
        """2 super-zones × 2 zones each × 30 days × 24h 的 ModelInput。"""
        n_days, n_zones = 30, 4
        T = n_days * 24
        rng = np.random.default_rng(7)
        # 两个 super-zone 需求模式不同（验证独立聚类）
        demand = np.zeros((T, n_zones))
        demand[:, 0] = np.tile(rng.normal(500, 30, size=(1, 24)), n_days)
        demand[:, 1] = np.tile(rng.normal(450, 30, size=(1, 24)), n_days)
        demand[:, 2] = np.tile(rng.normal(200, 20, size=(1, 24)), n_days)
        demand[:, 3] = np.tile(rng.normal(180, 20, size=(1, 24)), n_days)
        demand = np.maximum(demand, 0.0) / 1000.0  # MW
        return ModelInput(
            demand=demand,
            T_ambient=np.full(T, -5.0),
            solar_irradiance=np.zeros(T),
            electricity_price=np.full(T, 600.0),
            zone_ids=["z0", "z1", "z2", "z3"],
            source_ids=[],
            storage_ids=[],
            timesteps=list(range(T)),
            super_zone_ids=["sz_a", "sz_b"],
            zone_to_super_zone={"z0": "sz_a", "z1": "sz_a", "z2": "sz_b", "z3": "sz_b"},
        )

    def test_returns_dict_keyed_by_super_zone(self, mi_two_sz):
        result = select_typical_days_per_super_zone(mi_two_sz, n_clusters=3)
        assert set(result.keys()) == {"sz_a", "sz_b"}
        for medoids, weights in result.values():
            assert len(medoids) == 3
            assert len(weights) == 3
            assert sum(weights) == pytest.approx(1.0)
            # medoid 索引在日域内
            for idx in medoids:
                assert 0 <= idx < 30

    def test_empty_without_super_zones(self):
        """无 super-zone 分解 → 空字典（向后兼容）。"""
        mi = ModelInput(
            demand=np.zeros((48, 2)),
            T_ambient=np.zeros(48), solar_irradiance=np.zeros(48),
            electricity_price=np.zeros(48), zone_ids=["a", "b"],
            source_ids=[], storage_ids=[], timesteps=list(range(48)),
        )
        assert select_typical_days_per_super_zone(mi) == {}

    def test_type_error_on_wrong_type(self, mi_two_sz):
        with pytest.raises(TypeError, match="ModelInput"):
            select_typical_days_per_super_zone(mi_two_sz.demand)  # type: ignore[arg-type]
