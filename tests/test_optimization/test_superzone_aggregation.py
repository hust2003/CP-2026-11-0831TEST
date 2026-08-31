"""thermanexus/optimization/hyperzone.py 超区聚合单元测试。

覆盖 SuperZone 数据类、AggregationConfig 默认值、aggregate_zones_to_super_zones()
核心逻辑（OPTICS 聚类、小聚类合并、管段分类）、以及 build_hypergraph_model()
集成后 HypergraphModel.super_zones 的填充。
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from contracts import ModelInput

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def agg_config():
    """默认 AggregationConfig 的 SimpleNamespace 镜像。"""
    return SimpleNamespace(
        max_eps_m=5000.0,
        min_samples=2,
        min_zones_per_super_zone=2,
        load_correlation_threshold=0.7,
    )


def _make_model_input(
    n_t: int,
    n_z: int,
    zone_ids: list[str] | None = None,
    seed: int = 42,
) -> ModelInput:
    """构造最小 ModelInput（确定性伪随机）。"""
    rng = np.random.default_rng(seed)
    demand = rng.uniform(10.0, 50.0, size=(n_t, n_z))
    zone_ids = zone_ids or [f"z{i}" for i in range(n_z)]
    return ModelInput(
        demand=demand,
        T_ambient=rng.uniform(-5.0, 10.0, size=n_t),
        solar_irradiance=np.zeros(n_t),
        wind_capacity_factor=None,
        electricity_price=np.full(n_t, 500.0),
        zone_ids=zone_ids,
        source_ids=["gas_boiler", "ashp"],
        storage_ids=["water_tank"],
        timesteps=list(range(n_t)),
        I_solar_ori=None,
        cluster_weights=None,
        building_C_MW_per_K_per_h=np.full(n_z, 10.0),
        building_UA_MW_per_K=np.full(n_z, 0.5),
        building_T_setpoint_C=np.full(n_z, 20.0),
        building_C_cooling_MW_per_K_per_h=None,
        building_UA_cooling_MW_per_K=None,
        building_T_setpoint_cooling_C=None,
        demand_high_grade=None,
        demand_low_grade=None,
        peak_demand_mw=np.max(demand, axis=0),
        peak_demand_high_mw=None,
        t_req_peak=None,
        cooling_mask=None,
        zone_cold_storage_MWh=None,
        zone_cold_storage_power_MW=None,
        waste_heat_factor=None,
        existing_pipe_capacity=None,
    )


# ---------------------------------------------------------------------------
# SuperZone dataclass
# ---------------------------------------------------------------------------


class TestSuperZoneDataclass:
    """SuperZone 数据类字段与默认值。"""

    def test_super_zone_fields(self):
        """SuperZone 包含全部必需字段。"""
        from thermanexus.optimization.hypergraph import SuperZone

        sz = SuperZone(
            super_zone_id="sz_0",
            zone_ids=["z0", "z1"],
            centroid=(108.0, 34.0),
            peak_demand_mw=100.0,
        )
        assert sz.super_zone_id == "sz_0"
        assert sz.zone_ids == ["z0", "z1"]
        assert sz.centroid == (108.0, 34.0)
        assert sz.peak_demand_mw == 100.0
        # 可选字段默认空列表
        assert sz.internal_pipe_ids == []
        assert sz.cross_pipe_ids == []

    def test_super_zone_pipe_defaults(self):
        """SuperZone 管段字段可显式赋值。"""
        from thermanexus.optimization.hypergraph import SuperZone

        sz = SuperZone(
            super_zone_id="sz_0",
            zone_ids=["z0"],
            centroid=(108.0, 34.0),
            peak_demand_mw=50.0,
            internal_pipe_ids=[1, 2, 3],
            cross_pipe_ids=[4, 5],
        )
        assert sz.internal_pipe_ids == [1, 2, 3]
        assert sz.cross_pipe_ids == [4, 5]


# ---------------------------------------------------------------------------
# AggregationConfig
# ---------------------------------------------------------------------------


class TestAggregationConfig:
    """AggregationConfig 数据类默认值。"""

    def test_default_values(self):
        """AggregationConfig 默认值符合规格。"""
        from thermanexus.optimization.hypergraph import AggregationConfig

        cfg = AggregationConfig()
        assert cfg.max_eps_m == 5000.0
        assert cfg.min_samples == 2
        assert cfg.min_zones_per_super_zone == 2
        assert cfg.load_correlation_threshold == 0.7

    def test_custom_values(self):
        """AggregationConfig 支持自定义覆盖。"""
        from thermanexus.optimization.hypergraph import AggregationConfig

        cfg = AggregationConfig(
            max_eps_m=3000.0,
            min_samples=3,
            min_zones_per_super_zone=4,
            load_correlation_threshold=0.5,
        )
        assert cfg.max_eps_m == 3000.0
        assert cfg.min_samples == 3
        assert cfg.min_zones_per_super_zone == 4
        assert cfg.load_correlation_threshold == 0.5


# ---------------------------------------------------------------------------
# aggregate_zones_to_super_zones
# ---------------------------------------------------------------------------


class TestAggregateZonesToSuperZones:
    """aggregate_zones_to_super_zones() 核心逻辑。"""

    def test_import(self):
        """函数可从 hypergraph 模块导入。"""
        from thermanexus.optimization.hypergraph import (
            aggregate_zones_to_super_zones,
        )

        assert callable(aggregate_zones_to_super_zones)

    def test_returns_list_of_super_zones(self, agg_config):
        """返回 list[SuperZone]。"""
        from thermanexus.optimization.hypergraph import (
            SuperZone,
            aggregate_zones_to_super_zones,
        )

        n_z = 9
        mi = _make_model_input(n_t=24, n_z=n_z, seed=0)
        zone_coords = np.array([
            [108.0 + 0.01 * (i % 3), 34.0 + 0.01 * (i // 3)]
            for i in range(n_z)
        ])

        result = aggregate_zones_to_super_zones(
            mi, zone_coords=zone_coords, config=agg_config,
        )
        assert isinstance(result, list)
        assert all(isinstance(sz, SuperZone) for sz in result)

    def test_super_zone_count_sqrt_z(self, agg_config):
        """S ≈ √Z 超区数（Z=9 → 2–4 个超区）。"""
        from thermanexus.optimization.hypergraph import (
            aggregate_zones_to_super_zones,
        )

        n_z = 9
        mi = _make_model_input(n_t=24, n_z=n_z, seed=1)
        zone_coords = np.array([
            [108.0 + 0.01 * (i % 3), 34.0 + 0.01 * (i // 3)]
            for i in range(n_z)
        ])

        result = aggregate_zones_to_super_zones(
            mi, zone_coords=zone_coords, config=agg_config,
        )
        # √9 = 3，允许 2–4 范围
        assert 2 <= len(result) <= 4

    def test_each_super_zone_has_min_zones(self, agg_config):
        """每个超区至少含 min_zones_per_super_zone 个 zone。"""
        from thermanexus.optimization.hypergraph import (
            aggregate_zones_to_super_zones,
        )

        n_z = 9
        mi = _make_model_input(n_t=24, n_z=n_z, seed=2)
        zone_coords = np.array([
            [108.0 + 0.01 * (i % 3), 34.0 + 0.01 * (i // 3)]
            for i in range(n_z)
        ])

        result = aggregate_zones_to_super_zones(
            mi, zone_coords=zone_coords, config=agg_config,
        )
        for sz in result:
            assert len(sz.zone_ids) >= agg_config.min_zones_per_super_zone, (
                f"超区 {sz.super_zone_id} 仅含 {len(sz.zone_ids)} 个 zone"
            )

    def test_all_zones_covered(self, agg_config):
        """所有 zone 被分配且仅分配一次。"""
        from thermanexus.optimization.hypergraph import (
            aggregate_zones_to_super_zones,
        )

        n_z = 6
        zone_ids = [f"z{i}" for i in range(n_z)]
        mi = _make_model_input(n_t=24, n_z=n_z, zone_ids=zone_ids, seed=3)
        zone_coords = np.array([
            [108.0 + 0.02 * (i % 3), 34.0 + 0.02 * (i // 3)]
            for i in range(n_z)
        ])

        result = aggregate_zones_to_super_zones(
            mi, zone_coords=zone_coords, config=agg_config,
        )
        collected = []
        for sz in result:
            collected.extend(sz.zone_ids)
        assert sorted(collected) == sorted(zone_ids)
        # 无重复
        assert len(collected) == len(set(collected))

    def test_super_zone_centroid_within_bounds(self, agg_config):
        """超区质心落在 member zone 坐标范围内。"""
        from thermanexus.optimization.hypergraph import (
            aggregate_zones_to_super_zones,
        )

        n_z = 6
        mi = _make_model_input(n_t=24, n_z=n_z, seed=4)
        zone_coords = np.array([
            [108.0 + 0.01 * (i % 3), 34.0 + 0.01 * (i // 3)]
            for i in range(n_z)
        ])

        result = aggregate_zones_to_super_zones(
            mi, zone_coords=zone_coords, config=agg_config,
        )
        for sz in result:
            member_coords = zone_coords[
                [mi.zone_ids.index(z) for z in sz.zone_ids]
            ]
            assert member_coords[:, 0].min() <= sz.centroid[0] <= member_coords[:, 0].max()
            assert member_coords[:, 1].min() <= sz.centroid[1] <= member_coords[:, 1].max()

    def test_super_zone_peak_demand_positive(self, agg_config):
        """超区峰值需求 = 成员 zone 峰值之和（正值）。"""
        from thermanexus.optimization.hypergraph import (
            aggregate_zones_to_super_zones,
        )

        n_z = 6
        mi = _make_model_input(n_t=24, n_z=n_z, seed=5)
        zone_coords = np.array([
            [108.0 + 0.01 * (i % 3), 34.0 + 0.01 * (i // 3)]
            for i in range(n_z)
        ])

        result = aggregate_zones_to_super_zones(
            mi, zone_coords=zone_coords, config=agg_config,
        )
        for sz in result:
            assert sz.peak_demand_mw > 0.0

    def test_internal_pipe_assignment(self, agg_config):
        """内部管段：两端 zone 在同一超区。"""
        from thermanexus.optimization.hypergraph import (
            aggregate_zones_to_super_zones,
        )

        n_z = 6
        mi = _make_model_input(n_t=24, n_z=n_z, seed=6)
        zone_coords = np.array([
            [108.0 + 0.01 * (i % 3), 34.0 + 0.01 * (i // 3)]
            for i in range(n_z)
        ])
        # 管段：0→1（同超区）、2→3（同超区）、0→4（跨超区）
        pipes = [(0, 1), (2, 3), (0, 4)]

        result = aggregate_zones_to_super_zones(
            mi, zone_coords=zone_coords, pipes=pipes, config=agg_config,
        )
        zone_to_sz = {}
        for sz in result:
            for z in sz.zone_ids:
                zone_to_sz[z] = sz.super_zone_id

        for sz in result:
            for p in sz.internal_pipe_ids:
                za, zb = pipes[p]
                assert zone_to_sz[mi.zone_ids[za]] == sz.super_zone_id
                assert zone_to_sz[mi.zone_ids[zb]] == sz.super_zone_id

    def test_cross_pipe_assignment(self, agg_config):
        """跨超区管段：两端 zone 在不同超区。"""
        from thermanexus.optimization.hypergraph import (
            aggregate_zones_to_super_zones,
        )

        n_z = 6
        mi = _make_model_input(n_t=24, n_z=n_z, seed=7)
        zone_coords = np.array([
            [108.0 + 0.05 * (i // 3), 34.0 + 0.01 * (i % 3)]
            for i in range(n_z)
        ])
        # 管段跨两个空间簇
        pipes = [(0, 3), (1, 4), (0, 1)]

        result = aggregate_zones_to_super_zones(
            mi, zone_coords=zone_coords, pipes=pipes, config=agg_config,
        )
        zone_to_sz = {}
        for sz in result:
            for z in sz.zone_ids:
                zone_to_sz[z] = sz.super_zone_id

        all_cross = []
        for sz in result:
            all_cross.extend(sz.cross_pipe_ids)
        for p in all_cross:
            za, zb = pipes[p]
            assert zone_to_sz[mi.zone_ids[za]] != zone_to_sz[mi.zone_ids[zb]]


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


class TestEdgeCases:
    """边界条件处理。"""

    def test_single_zone_single_super_zone(self, agg_config):
        """Z=1 → 1 个超区（含 1 个 zone，放宽 min_zones 约束）。"""
        from thermanexus.optimization.hypergraph import (
            aggregate_zones_to_super_zones,
        )

        mi = _make_model_input(n_t=24, n_z=1, seed=8)
        zone_coords = np.array([[108.0, 34.0]])

        result = aggregate_zones_to_super_zones(
            mi, zone_coords=zone_coords, config=agg_config,
        )
        assert len(result) == 1
        assert result[0].zone_ids == ["z0"]

    def test_two_zones_one_super_zone(self, agg_config):
        """Z=2 → 1 个超区（满足 min_zones=2）。"""
        from thermanexus.optimization.hypergraph import (
            aggregate_zones_to_super_zones,
        )

        mi = _make_model_input(n_t=24, n_z=2, seed=9)
        zone_coords = np.array([[108.0, 34.0], [108.001, 34.001]])

        result = aggregate_zones_to_super_zones(
            mi, zone_coords=zone_coords, config=agg_config,
        )
        assert len(result) == 1
        assert set(result[0].zone_ids) == {"z0", "z1"}


# ---------------------------------------------------------------------------
# HypergraphModel integration
# ---------------------------------------------------------------------------


class TestHypergraphModelIntegration:
    """build_hypergraph_model() 集成后 super_zones 填充。"""

    def test_super_zones_field_exists(self):
        """HypergraphModel 含 super_zones 与 super_zone_count 字段。"""
        from thermanexus.optimization.hypergraph import HypergraphModel

        hg = HypergraphModel()
        assert hg.super_zones == []
        assert hg.super_zone_count == 0

    def test_build_populates_super_zones(self, agg_config):
        """build_hypergraph_model() 调用后 super_zones 非空。"""
        from thermanexus.optimization.hypergraph import (
            AggregationConfig,
            SuperZone,
            build_hypergraph_model,
        )

        n_z = 9
        mi = _make_model_input(n_t=24, n_z=n_z, seed=10)
        zone_coords = np.array([
            [108.0 + 0.01 * (i % 3), 34.0 + 0.01 * (i // 3)]
            for i in range(n_z)
        ])

        cfg = SimpleNamespace()
        cfg.comfort = SimpleNamespace(T_min=18.0, T_max=22.0)
        cfg.hypergraph = SimpleNamespace(
            primary_network_loss_pct=0.05,
            secondary_network_loss_pct=0.03,
            cross_zone_dispatch_cost=10.0,
            exchange_operating_cost=5.0,
            storage_operating_cost=1.0,
            demand_response_penalty=50.0,
            heat_pump_cop=3.0,
            aggregation=AggregationConfig(),
        )
        cfg.techno_economic = None
        cfg.economic = SimpleNamespace(
            discount_rate=0.05,
            electricity_price_CNY_per_MWh=500.0,
            fuel_prices=SimpleNamespace(
                coal_CNY_per_MWh=100.0,
                natural_gas_CNY_per_MWh=200.0,
                biomass_CNY_per_MWh=150.0,
            ),
        )

        hg = build_hypergraph_model(
            cfg, mi, zone_coords=zone_coords,
        )
        assert len(hg.super_zones) > 0
        assert all(isinstance(sz, SuperZone) for sz in hg.super_zones)
        assert hg.super_zone_count == len(hg.super_zones)
