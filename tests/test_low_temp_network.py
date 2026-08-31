"""4GDH 低温网 contracts / physics 扩展的纯契约 + 纯物理测试。

覆盖 A2（LowTempNetworkConfig + Config/ScenarioModel/ModelInput 字段）
与 A3（SecondaryNetwork.bidirectional + signed_flow_balance +
aggregate_prosumer_potential）。

验证核心向后兼容约束：所有新增字段 None 默认 = no-op。
"""
from __future__ import annotations

import numpy as np

from contracts import (
    Config,
    LowTempNetworkConfig,
    ModelInput,
    ScenarioModel,
    scenario_to_config,
)
from thermanexus.physics.distribution import SecondaryNetwork

# ===========================================================================
# A2 — LowTempNetworkConfig
# ===========================================================================


class TestLowTempNetworkConfig:
    """LowTempNetworkConfig 默认值与构造（4GDH §7.1）。"""

    def test_default_disabled(self) -> None:
        """默认 enabled=False → 低温网关闭，LP 行为与现状一致。"""
        cfg = LowTempNetworkConfig()
        assert cfg.enabled is False
        assert cfg.low_temp_supply_C == 60.0
        assert cfg.low_temp_return_C == 35.0
        assert cfg.low_temp_bypass_threshold_C == 45.0
        assert cfg.prosumer_max_inject_MW == 1e6
        assert cfg.high_temp_demand_fraction == 0.2

    def test_custom_construction(self) -> None:
        """自定义字段原样保留。"""
        cfg = LowTempNetworkConfig(
            enabled=True,
            low_temp_supply_C=55.0,
            low_temp_return_C=30.0,
            low_temp_bypass_threshold_C=40.0,
            prosumer_max_inject_MW=50.0,
            high_temp_demand_fraction=0.3,
        )
        assert cfg.enabled is True
        assert cfg.low_temp_supply_C == 55.0
        assert cfg.low_temp_return_C == 30.0
        assert cfg.low_temp_bypass_threshold_C == 40.0
        assert cfg.prosumer_max_inject_MW == 50.0
        assert cfg.high_temp_demand_fraction == 0.3

    def test_extra_fields_ignored(self) -> None:
        """extra="ignore" 场景 JSON 兼容。"""
        cfg = LowTempNetworkConfig.model_validate(
            {"enabled": True, "_note": "comment", "unknown_field": 42}
        )
        assert cfg.enabled is True
        assert not hasattr(cfg, "_note")


# ===========================================================================
# A2 — Config / ScenarioModel 字段 + scenario_to_config 传参
# ===========================================================================


class TestConfigLowTempField:
    """Config.low_temp_network 与 ScenarioModel.low_temp_network。"""

    def test_config_default_none(self) -> None:
        """Config 默认 low_temp_network=None → no-op（向后兼容）。"""
        cfg = _minimal_config()
        assert cfg.low_temp_network is None

    def test_config_with_low_temp_network(self) -> None:
        """Config 可携带 LowTempNetworkConfig。"""
        lt = LowTempNetworkConfig(enabled=True)
        cfg = _minimal_config(low_temp_network=lt)
        assert cfg.low_temp_network is not None
        assert cfg.low_temp_network.enabled is True
        assert cfg.low_temp_network.low_temp_supply_C == 60.0

    def test_scenario_to_config_default_none(self) -> None:
        """ScenarioModel 无 low_temp_network → scenario_to_config 传 None。"""
        s = _minimal_scenario()
        config = scenario_to_config(s)
        assert config.low_temp_network is None

    def test_scenario_to_config_passes_field(self) -> None:
        """scenario_to_config 将 ScenarioModel.low_temp_network 透传至 Config。"""
        s = _minimal_scenario()
        s.low_temp_network = LowTempNetworkConfig(enabled=True, prosumer_max_inject_MW=10.0)
        config = scenario_to_config(s)
        assert config.low_temp_network is not None
        assert config.low_temp_network.enabled is True
        assert config.low_temp_network.prosumer_max_inject_MW == 10.0

    def test_scenario_json_roundtrip_with_low_temp(self) -> None:
        """ScenarioModel JSON roundtrip 保留 low_temp_network。"""
        s1 = _minimal_scenario()
        s1.low_temp_network = LowTempNetworkConfig(enabled=True)
        data = s1.model_dump()
        s2 = ScenarioModel.model_validate(data)
        assert s2.low_temp_network is not None
        assert s2.low_temp_network.enabled is True


# ===========================================================================
# A2 — ModelInput.prosumer_potential / low_temp_demand
# ===========================================================================


class TestModelInputLowTemp:
    """ModelInput 新增 [T, Z] 字段的默认、校验、切片传播。"""

    def test_defaults_none(self) -> None:
        """默认 None → C19a/b 约束跳过（向后兼容）。"""
        mi = _mi()
        assert mi.prosumer_potential is None
        assert mi.low_temp_demand is None

    def test_construction(self) -> None:
        """构造时传入的 [T, Z] 数组原样保留。"""
        mi = _mi(prosumer_potential=np.ones((48, 1)), low_temp_demand=np.full((48, 1), 5.0))
        assert mi.prosumer_potential is not None
        assert mi.prosumer_potential.shape == (48, 1)
        assert mi.low_temp_demand is not None
        assert mi.low_temp_demand[0, 0] == 5.0

    def test_slice_time_propagates(self) -> None:
        """slice_time 切片 [T, Z] 字段——不丢数据。"""
        mi = _mi(prosumer_potential=np.ones((48, 1)), low_temp_demand=np.full((48, 1), 5.0))
        sub = mi.slice_time(12, 36)
        assert sub.prosumer_potential is not None
        assert sub.prosumer_potential.shape == (24, 1)
        assert sub.low_temp_demand is not None
        np.testing.assert_allclose(sub.low_temp_demand, 5.0)

    def test_slice_time_none_stays_none(self) -> None:
        """None 语义经 slice_time 保持 None。"""
        sub = _mi().slice_time(0, 24)
        assert sub.prosumer_potential is None
        assert sub.low_temp_demand is None

    def test_validate_shapes_ok(self) -> None:
        """正确 shape [T, Z] 不报 issue。"""
        mi = _mi(prosumer_potential=np.ones((48, 1)), low_temp_demand=np.zeros((48, 1)))
        issues = mi.validate_shapes()
        assert not any(i.startswith("prosumer_potential") for i in issues)
        assert not any(i.startswith("low_temp_demand") for i in issues)

    def test_validate_shapes_mismatch(self) -> None:
        """错误 shape [T, Z] 报 issue；None 跳过。"""
        mi = _mi(prosumer_potential=np.ones((10, 1)), low_temp_demand=np.zeros((48, 2)))
        issues = mi.validate_shapes()
        assert any(i.startswith("prosumer_potential") for i in issues)
        assert any(i.startswith("low_temp_demand") for i in issues)
        # None = 未启用，跳过校验
        assert not any(
            i.startswith("prosumer_potential") for i in _mi().validate_shapes()
        )


# ===========================================================================
# A3 — SecondaryNetwork.bidirectional + signed_flow_balance +
#       aggregate_prosumer_potential
# ===========================================================================


class TestSecondaryNetworkBidirectional:
    """SecondaryNetwork 双向流扩展（默认向后兼容）。"""

    def test_default_unidirectional(self) -> None:
        """默认 bidirectional=False → 行为与现状一致。"""
        net = _branched_net()
        assert net.bidirectional is False

    def test_bidirectional_flag_stored(self) -> None:
        """bidirectional=True 原样保留。"""
        net = SecondaryNetwork(
            zone_id="z",
            building_nodes=["b1"],
            entry_nodes=["s"],
            pipe_defs=[("s", "b1", 100.0, 200.0)],
            bidirectional=True,
        )
        assert net.bidirectional is True

    def test_signed_flow_balance_branched(self) -> None:
        """signed_flow_balance 在枝状网上返回正确的符号约定。"""
        net = _branched_net()
        sfb = net.signed_flow_balance()
        # 管段 substation_a -> b1：b1 流入 (True)，substation_a 流出 (False)
        assert ("substation_a>b1", True) in sfb["b1"]
        assert ("substation_a>b1", False) in sfb["substation_a"]
        # 节点集合完整
        assert set(sfb.keys()) == {"substation_a", "b1", "b2", "b3"}

    def test_signed_flow_balance_respects_pipe_direction(self) -> None:
        """符号约定严格遵循 pipe_defs 的 (from, to) 方向。"""
        net = SecondaryNetwork(
            zone_id="z",
            building_nodes=["b1", "b2"],
            entry_nodes=["s"],
            pipe_defs=[("s", "b1", 100.0, 200.0), ("b1", "b2", 100.0, 150.0)],
        )
        sfb = net.signed_flow_balance()
        # s->b1: s 流出, b1 流入
        assert ("s>b1", False) in sfb["s"]
        assert ("s>b1", True) in sfb["b1"]
        # b1->b2: b1 流出, b2 流入
        assert ("b1>b2", False) in sfb["b1"]
        assert ("b1>b2", True) in sfb["b2"]

    def test_signed_flow_balance_looped(self) -> None:
        """signed_flow_balance 在环网（多入口）上亦可调用。"""
        net = SecondaryNetwork(
            zone_id="z",
            building_nodes=["b1", "b2", "b3"],
            entry_nodes=["s1", "s2"],
            pipe_defs=[
                ("s1", "b1", 100.0, 200.0),
                ("s2", "b3", 100.0, 200.0),
                ("b1", "b2", 100.0, 150.0),
                ("b2", "b3", 100.0, 150.0),
            ],
            bidirectional=True,
        )
        sfb = net.signed_flow_balance()
        assert set(sfb.keys()) == {"s1", "s2", "b1", "b2", "b3"}
        # 每个管段贡献 2 个条目（from 端 + to 端）
        total = sum(len(v) for v in sfb.values())
        assert total == 8  # 4 管段 × 2

    def test_aggregate_prosumer_potential_negative_only(self) -> None:
        """取负部求和——产消者（Q_net<0）贡献可注入热量，纯消费者贡献 0。"""
        net = _branched_net()
        # b1: 产消者（负需求→可注入），b2: 纯消费者，b3: 混合
        # 逐时负部求和：t0: max(2,0)+0+max(1,0)=3, t1: 3+0+0=3, t2: 1+0+3=4
        demand = {
            "b1": [-2.0, -3.0, -1.0],
            "b2": [1.0, 2.0, 3.0],
            "b3": [-1.0, 2.0, -3.0],
        }
        potential = net.aggregate_prosumer_potential(demand)
        np.testing.assert_allclose(potential, [3.0, 3.0, 4.0])

    def test_aggregate_prosumer_potential_missing_building_skipped(self) -> None:
        """building_net_demand 缺失 zone 内建筑时静默跳过（零注入）。"""
        net = _branched_net()
        # 仅提供 b1，b2/b3 缺失
        potential = net.aggregate_prosumer_potential({"b1": [-2.0, -3.0]})
        np.testing.assert_allclose(potential, [2.0, 3.0])

    def test_aggregate_prosumer_potential_empty(self) -> None:
        """空需求字典 → 无法推断 T，返回空数组（shape (0,)）。"""
        net = _branched_net()
        potential = net.aggregate_prosumer_potential({})
        # 无需求数组可推断时间步长 → 返回 zeros(0)
        assert potential.shape == (0,)


# ===========================================================================
# Helpers
# ===========================================================================


def _branched_net() -> SecondaryNetwork:
    """单入口枝状网（与 test_distribution.py 同 fixture）。"""
    return SecondaryNetwork(
        zone_id="zone_a",
        building_nodes=["b1", "b2", "b3"],
        entry_nodes=["substation_a"],
        pipe_defs=[
            ("substation_a", "b1", 200.0, 200.0),
            ("substation_a", "b2", 300.0, 200.0),
            ("b2", "b3", 150.0, 150.0),
        ],
    )


def _mi(**overrides) -> ModelInput:
    """构造 48 步 1 区的迷你 ModelInput。"""
    base: dict = {
        "demand": np.zeros((48, 1)),
        "T_ambient": np.zeros(48),
        "solar_irradiance": np.zeros(48),
        "electricity_price": np.zeros(48),
        "zone_ids": ["z1"],
        "source_ids": ["s1"],
        "storage_ids": [],
        "timesteps": list(range(48)),
    }
    base.update(overrides)
    return ModelInput(**base)


def _minimal_config(**overrides) -> Config:
    """构造最小 Config（必需字段填空，其余默认）。"""
    lt = overrides.pop("low_temp_network", None)
    return Config(
        **{
            "meta": {"id": "t", "name": "t"},
            "spatial": {"zones": [], "network": {"pipes": []}},
            "temporal": {"heating_season": {"start": "11-01", "end": "03-31"}},
            "comfort": {"T_min": 18, "T_max": 22},
            "economic": {
                "discount_rate": 0.05,
                "fuel_prices": {
                    "natural_gas_CNY_per_MWh": 300,
                    "biomass_CNY_per_MWh": 200,
                    "coal_CNY_per_MWh": 100,
                },
                "electricity_price_CNY_per_MWh": 650,
                "grid_emission_factor_tCO2_per_MWh": 0.58,
            },
            "network_params": {},
            "technologies": {"sources": {}, "storage": {}},
            "optimization": {},
            "low_temp_network": lt,
            **overrides,
        }
    )


def _minimal_scenario() -> ScenarioModel:
    """构造最小 ScenarioModel（必需字段填空，其余默认）。"""
    return ScenarioModel.model_validate(
        {
            "meta": {"id": "t", "name": "t"},
            "spatial": {"zones": [], "network": {"pipes": []}},
            "temporal": {"heating_season": {"start": "11-01", "end": "03-31"}},
            "comfort": {"T_min": 18, "T_max": 22},
            "economic": {
                "discount_rate": 0.05,
                "fuel_prices": {
                    "natural_gas_CNY_per_MWh": 300,
                    "biomass_CNY_per_MWh": 200,
                    "coal_CNY_per_MWh": 100,
                },
                "electricity_price_CNY_per_MWh": 650,
                "grid_emission_factor_tCO2_per_MWh": 0.58,
            },
            "network_params": {},
            "technologies": {"sources": {}, "storage": {}},
            "optimization": {},
        }
    )
