"""classify_microgrid_clusters 测试（§5B.6）。"""

import numpy as np

from thermanexus.forge.classification import (
    MicrogridCluster,
    classify_microgrid_clusters,
)


class TestClassifyMicrogridClusters:
    def test_empty_input(self):
        """空输入返回空列表。"""
        result = classify_microgrid_clusters([], [], np.array([]).reshape(0, 24))
        assert result == []

    def test_complementary_loads_merge(self):
        """互补负荷（峰谷时段不同）应合并到同一集群。"""
        # Building A peaks at hour 0, Building B peaks at hour 12.
        profiles = np.array([
            [100.0] + [10.0] * 23,  # peaks at hour 0
            [10.0] * 12 + [100.0] + [10.0] * 11,  # peaks at hour 12
        ])
        coords = [(0.0, 0.0), (50.0, 0.0)]
        result = classify_microgrid_clusters(
            building_ids=["A", "B"],
            coords=coords,
            daily_load_profiles=profiles,
            max_cluster_radius_m=500.0,
        )
        assert len(result) == 1
        assert set(result[0].building_ids) == {"A", "B"}
        # Combined peak < sum of individual peaks (complementarity benefit).
        assert result[0].peak_kw < 200.0

    def test_distant_buildings_not_merged(self):
        """超出空间半径的建筑不合并。"""
        profiles = np.array([
            [100.0] + [10.0] * 23,
            [10.0] * 12 + [100.0] + [10.0] * 11,
        ])
        coords = [(0.0, 0.0), (10000.0, 0.0)]  # 10 km apart
        result = classify_microgrid_clusters(
            building_ids=["A", "B"],
            coords=coords,
            daily_load_profiles=profiles,
            max_cluster_radius_m=500.0,
            min_buildings_per_cluster=2,
        )
        # Cannot merge due to distance → no cluster with 2+ buildings.
        assert len(result) == 0

    def test_output_type(self):
        """输出类型为 MicrogridCluster。"""
        profiles = np.array([
            [80.0, 10.0] + [20.0] * 22,
            [10.0, 80.0] + [20.0] * 22,
        ])
        coords = [(0.0, 0.0), (10.0, 0.0)]
        result = classify_microgrid_clusters(
            building_ids=["A", "B"],
            coords=coords,
            daily_load_profiles=profiles,
        )
        assert len(result) == 1
        assert isinstance(result[0], MicrogridCluster)
        assert result[0].cluster_id == "mg_0"
        assert result[0].peak_kw > 0
        assert result[0].annual_kwh > 0

    def test_single_building_no_cluster(self):
        """单建筑不形成集群（min_buildings_per_cluster=2）。"""
        profiles = np.array([[50.0] * 24])
        coords = [(0.0, 0.0)]
        result = classify_microgrid_clusters(
            building_ids=["A"],
            coords=coords,
            daily_load_profiles=profiles,
            min_buildings_per_cluster=2,
        )
        assert len(result) == 0
