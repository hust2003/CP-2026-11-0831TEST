"""绿色基线场景变体改写规则测试。"""

import numpy as np
import pytest

from contracts import ModelInput
from orchestration.experiments.reuse_greenfield import (
    _off_lp_network_cost,
    _off_lp_substation_cost,
    build_greenfield_model_input,
    build_greenfield_variant,
)


class _Sp:
    def __init__(self, source_type="new", capex_CNY_per_kW=2000.0,
                 distance_to_network_m=0.0):
        self.source_type = source_type
        self.capex_CNY_per_kW = capex_CNY_per_kW
        self.distance_to_network_m = distance_to_network_m


class _Pipe:
    def __init__(self, length_m=1000.0, is_existing=True):
        self.length_m = length_m
        self.is_existing = is_existing


class _St:
    def __init__(self, replacement_value_CNY=3_000_000.0, is_existing=True):
        self.replacement_value_CNY = replacement_value_CNY
        self.is_existing = is_existing


def _cfg():
    # 字段放实例属性——模拟 Pydantic Config 的 __dict__ 语义，
    # 否则类属性共享会导致深拷贝无法隔离（改写泄漏回原 config）。
    class Te:
        def __init__(self):
            self.source_params = {
                "coal_chp": _Sp("existing", distance_to_network_m=40_000.0),
                "hp": _Sp("new"),
            }

    class Net:
        def __init__(self):
            self.pipes = [_Pipe(), _Pipe(is_existing=False)]
            self.pipe_replacement_cost_CNY_per_m = 20_000.0
            self.pipe_lifetime_years = 30

    class Sp:
        def __init__(self):
            self.network = Net()

    class Cfg:
        def __init__(self):
            self.techno_economic = Te()
            self.spatial = Sp()
            self.legacy_network = type(
                "Lg",
                (),
                {
                    "pipe_unit_cost_CNY_per_MW_m": 2000.0,
                    "per_zone_remaining_capacity_mw": [123.0, 456.0],
                },
            )()
            self.substations = [_St(), _St(is_existing=False)]
            self.economic = type("Ec", (), {"discount_rate": 0.05})()

    return Cfg()


def _model_input(existing_pipe_capacity):
    """最小 ModelInput——仅核心时序字段 + legacy 容量。"""
    return ModelInput(
        demand=np.zeros((2, 2)),
        T_ambient=np.zeros(2),
        solar_irradiance=np.zeros(2),
        electricity_price=np.zeros(2),
        zone_ids=["z0", "z1"],
        source_ids=["s0"],
        storage_ids=[],
        timesteps=[0, 1],
        existing_pipe_capacity=existing_pipe_capacity,
    )


def test_greenfield_rewrites_existing_sources():
    """is_existing 源改写为 new；距离清零（无扩展项）。"""
    cfg = _cfg()
    variant = build_greenfield_variant(cfg)
    coal = variant.techno_economic.source_params["coal_chp"]
    assert coal.source_type == "new"
    assert coal.distance_to_network_m == 0.0
    # 原 config 不受影响（深拷贝）
    assert cfg.techno_economic.source_params["coal_chp"].source_type == "existing"


def test_greenfield_rewrites_pipes_and_substations():
    """全部管段/换热站标记为新建（不计入保留）。"""
    variant = build_greenfield_variant(_cfg())
    assert all(not p.is_existing for p in variant.spatial.network.pipes)
    assert all(not st.is_existing for st in variant.substations)


def test_greenfield_extension_cost_disabled():
    """绿色基线无扩展项：pipe_unit_cost 置 None。"""
    variant = build_greenfield_variant(_cfg())
    assert variant.legacy_network.pipe_unit_cost_CNY_per_MW_m is None


def test_greenfield_clears_remaining_capacity():
    """绿色基线无既有管网：剩余容量置 None（C17 休眠）。

    LegacyNetworkConfig.per_zone_remaining_capacity_mw 驱动管线注入
    existing_pipe_capacity → C17 约束。全部新建世界里不存在既有管网，
    该字段必须清空，否则新源出力被实际方案的剩余容量约束。
    """
    variant = build_greenfield_variant(_cfg())
    assert variant.legacy_network.per_zone_remaining_capacity_mw is None


def test_greenfield_model_input_drops_legacy_capacity():
    """绿色基线共享 ModelInput 时剥离 existing_pipe_capacity。

    管线已按实际场景配置填充该字段（数据源：实际方案的 legacy_network），
    绿色变体必须用剥离后的副本求解——C17 的 _legacy_capacity Param 只在
    注入时创建，剥离后工厂提前返回，约束休眠。原输入不得被改写。
    """
    mi = _model_input(np.array([123.0, 456.0]))
    out = build_greenfield_model_input(mi)
    assert out.existing_pipe_capacity is None
    assert out is not mi
    assert mi.existing_pipe_capacity is not None


def test_off_lp_network_cost_annualised():
    """管网重建年化手算：2 管 × 1000 m × 20000 CNY/m = 40M。

    CRF(5%, 30) ≈ 0.065051 → 年化 ≈ 2.602M，与 LP 目标年化口径一致。
    """
    assert _off_lp_network_cost(_cfg()) == pytest.approx(2_602_057.4, rel=1e-4)


def test_off_lp_substation_cost_annualised():
    """换热站重建年化手算：2 座 × 3M CNY = 6M。

    CRF(5%, 20) ≈ 0.080243 → 年化 ≈ 0.481M，与 LP 目标年化口径一致。
    """
    assert _off_lp_substation_cost(_cfg()) == pytest.approx(481_455.6, rel=1e-4)
