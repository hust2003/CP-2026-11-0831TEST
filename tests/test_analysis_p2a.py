"""P2-A 分析模块测试：storage_bound, partitioning, exergy_storage, coupling_diagnostics。"""

import numpy as np
import pytest

from thermanexus.analysis.coupling_diagnostics import (
    binding_constraints,
    coupling_tightness,
)
from thermanexus.analysis.exergy_storage import exergy_loss_in_storage_cycle
from thermanexus.analysis.partitioning import spectral_partition
from thermanexus.analysis.storage_bound import storage_capacity_lower_bound


class TestStorageCapacityLowerBound:
    def test_empty_profiles(self):
        result = storage_capacity_lower_bound([], [])
        assert result["capacity_min_mwh"] == 0.0

    def test_symmetric_cycle(self):
        """充放电对称时，容量下界为净累积能量。"""
        charge = [10.0] * 10
        discharge = [10.0] * 10
        result = storage_capacity_lower_bound(charge, discharge, rte=1.0)
        assert result["capacity_min_mwh"] >= 0

    def test_charge_only(self):
        """只充电不放电——SOC 单调上升。"""
        charge = [10.0] * 24
        discharge = [0.0] * 24
        result = storage_capacity_lower_bound(charge, discharge, rte=1.0)
        assert result["capacity_min_mwh"] > 0
        assert result["max_soc_mwh"] > 0

    def test_default_rte_matches_contracts(self):
        """默认 rte 应等于 contracts StorageParams.rte 默认（0.85）。"""
        charge = [100.0, 100.0, 0.0, 0.0]
        discharge = [0.0, 0.0, 50.0, 50.0]
        default = storage_capacity_lower_bound(charge, discharge)
        explicit = storage_capacity_lower_bound(charge, discharge, rte=0.85)
        assert default["capacity_min_mwh"] == pytest.approx(
            explicit["capacity_min_mwh"]
        )


class TestSpectralPartition:
    def test_empty_matrix(self):
        result = spectral_partition(np.zeros((0, 0)), n_partitions=2)
        assert result == []

    def test_two_clusters_valid_partition(self):
        """分区结果覆盖所有节点且无重叠。"""
        admittance = np.array([
            [0, 1, 0, 0],
            [1, 0, 0, 0],
            [0, 0, 0, 1],
            [0, 0, 1, 0],
        ], dtype=float)
        partitions = spectral_partition(admittance, n_partitions=2)
        # Should produce at least 2 partitions.
        assert len(partitions) >= 2
        # All nodes covered, no overlap.
        all_labels = np.concatenate(partitions)
        assert len(all_labels) == 4
        assert len(set(all_labels)) == 4

    def test_more_partitions_than_nodes(self):
        """分区数 > 节点数时，每节点一个分区。"""
        admittance = np.array([[0, 1], [1, 0]], dtype=float)
        partitions = spectral_partition(admittance, n_partitions=5)
        assert len(partitions) == 2


class TestExergyLossInStorageCycle:
    def test_empty_profiles(self):
        result = exergy_loss_in_storage_cycle([], [])
        assert result["exergy_loss_mj"] == 0.0

    def test_higher_temp_greater_loss(self):
        """温度差越大，㶲损越高。"""
        low_diff = exergy_loss_in_storage_cycle([60.0] * 10, [50.0] * 10)
        high_diff = exergy_loss_in_storage_cycle([90.0] * 10, [50.0] * 10)
        assert high_diff["exergy_loss_mj"] > low_diff["exergy_loss_mj"]


class TestCouplingTightness:
    def test_empty_duals(self):
        result = coupling_tightness({}, ["thermal_balance"])
        assert result["thermal_balance"] == 0.0

    def test_tightness_range(self):
        """紧度在 [0, 1) 范围内。"""
        duals = {
            "thermal_balance[0,z1]": 5.0,
            "thermal_balance[1,z1]": 0.1,
        }
        result = coupling_tightness(duals)
        assert 0 <= result["thermal_balance"] < 1.0

    def test_large_dual_tight(self):
        """大对偶值 → 紧度接近 1。"""
        duals = {"constraint[0]": 100.0}
        result = coupling_tightness(duals, ["constraint"])
        assert result["constraint"] > 0.9


class TestBindingConstraints:
    def test_filters_by_threshold(self):
        duals = {"a": 10.0, "b": 0.001, "c": 5.0}
        binding = binding_constraints(duals, threshold=0.01)
        names = [name for name, _ in binding]
        assert "a" in names
        assert "c" in names
        assert "b" not in names

    def test_sorted_by_magnitude(self):
        duals = {"a": 3.0, "b": 10.0, "c": 5.0}
        binding = binding_constraints(duals, threshold=0.0)
        values = [abs(v) for _, v in binding]
        assert values == sorted(values, reverse=True)
