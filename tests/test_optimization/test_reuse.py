"""利旧匹配四维评分测试。"""

import numpy as np
import pytest

from thermanexus.optimization.reuse import (
    ReuseReport,
    _asset_reuse,
    _delta_t_upscale_mw,
    _economic_score,
    _resolve_weights,
    _spatial_score,
    _temperature_score,
    _temporal_score,
    compute_reuse_report,
)


class _Sp:
    def __init__(self, source_type="new", intermittent=False, grade="medium",
                 capex_CNY_per_kW=2000.0, distance_to_network_m=0.0):
        self.source_type = source_type
        self.intermittent = intermittent
        self.grade = grade
        self.capex_CNY_per_kW = capex_CNY_per_kW
        self.distance_to_network_m = distance_to_network_m


class _Legacy:
    pipe_unit_cost_CNY_per_MW_m = 2000.0


class _Network:
    def __init__(self, pipes=None):
        self.pipe_replacement_cost_CNY_per_m = 20_000.0
        self.pipe_lifetime_years = 30
        self.pipes = pipes or []


class _Pipe:
    def __init__(self, length_m=0.0, is_existing=False):
        self.length_m = length_m
        self.is_existing = is_existing


class _Sub:
    def __init__(self, capacity_MW=0.0, is_existing=False,
                 replacement_value_CNY=0.0, delta_T_ratio=1.0):
        self.capacity_MW = capacity_MW
        self.is_existing = is_existing
        self.replacement_value_CNY = replacement_value_CNY
        self.delta_T_ratio = delta_T_ratio


class _Zone:
    def __init__(self, existing_sources=None):
        self.existing_sources = existing_sources or {}


class _Cfg:
    def __init__(self, source_params, legacy=None, legacy_network=None,
                 network=None, reuse_scoring=None, substations=None,
                 zones=None):
        self.techno_economic = type(
            "Te", (), {"source_params": source_params}
        )()
        self.legacy_network = legacy_network if legacy_network is not None else legacy
        self.spatial = type(
            "Sp", (), {"network": network or _Network(), "zones": zones or []}
        )()
        self.reuse_scoring = reuse_scoring
        self.substations = substations or []


def test_resolve_weights_defaults_equal() -> None:
    w = _resolve_weights(_Cfg({}))
    assert w == {"spatial": 0.25, "temporal": 0.25, "temperature": 0.25, "economic": 0.25}


def test_resolve_weights_partial_normalised() -> None:
    # 显式 0.4 + 未设置维度默认 0.25×3 参与 → 相对归一化：0.4/1.15 ≈ 0.3478
    cfg = _Cfg({}, reuse_scoring=type("Rs", (), {"spatial_weight": 0.4})())
    w = _resolve_weights(cfg)
    assert w["spatial"] == pytest.approx(0.4 / 1.15)
    assert w["temporal"] == pytest.approx(0.25 / 1.15)
    assert w["temperature"] == pytest.approx(0.25 / 1.15)
    assert w["economic"] == pytest.approx(0.25 / 1.15)


def test_resolve_weights_all_explicit_zero_falls_back() -> None:
    # 全显式 0 → 回退等权 0.25
    cfg = _Cfg({}, reuse_scoring=type(
        "Rs", (), {"spatial_weight": 0.0, "temporal_weight": 0.0,
                   "temperature_weight": 0.0, "economic_weight": 0.0})())
    assert _resolve_weights(cfg) == {
        "spatial": 0.25, "temporal": 0.25, "temperature": 0.25, "economic": 0.25,
    }


def test_resolve_weights_negative_clamped_to_zero() -> None:
    # 负权重 clamp 到 0；其余维度默认 0.25 → total = 0.75
    cfg = _Cfg({}, reuse_scoring=type("Rs", (), {"spatial_weight": -1.0})())
    w = _resolve_weights(cfg)
    assert w["spatial"] == pytest.approx(0.0)
    assert w["temporal"] == pytest.approx(0.25 / 0.75)


def test_spatial_score_no_data_neutral() -> None:
    assert _spatial_score(_Cfg({}), {"gas_boiler": {"z1": 10.0}}) == 1.0


def test_spatial_score_extension_penalises() -> None:
    cfg = _Cfg(
        {"geo": _Sp(distance_to_network_m=100.0, capex_CNY_per_kW=2000.0)},
        legacy=_Legacy(),
    )
    # ext = 1 MW × 100 m × 2000 = 200k；新源 CAPEX = 1 × 2000 × 1000 = 2M
    score = _spatial_score(cfg, {"geo": {"z1": 1.0}})
    assert score == pytest.approx(0.9)


def test_temporal_score_no_non_dispatchable_neutral() -> None:
    sp = {"gas_boiler": _Sp()}
    dispatch = {"gas_boiler": np.full((4, 1), 10.0)}
    demand = np.full((4, 1), 50.0)
    assert _temporal_score(dispatch, demand, sp) == 1.0


def test_temporal_score_constant_non_dispatchable_neutral() -> None:
    # 不可调度源出力恒定 → 分母 σ < 1e-9 → 1
    sp = {"chp": _Sp(source_type="must_run")}
    dispatch = {"chp": np.full((4, 1), 30.0)}
    demand = np.full((4, 1), 50.0)
    assert _temporal_score(dispatch, demand, sp) == 1.0


def test_temporal_score_unbuffered_mismatch_zero() -> None:
    # 不可调度源变幅 10；无储热 → 净负荷变幅与分母相同 → 0
    sp = {"chp": _Sp(source_type="must_run")}
    dispatch = {"chp": np.array([[30.0], [40.0], [30.0], [40.0]])}
    demand = np.full((4, 1), 50.0)
    score = _temporal_score(dispatch, demand, sp)
    assert score == pytest.approx(0.0)


def test_temporal_score_storage_buffers_to_one() -> None:
    # 储热净放电恰好抵消不可调度变幅 → 净负荷恒定 → 1.0
    sp = {"chp": _Sp(source_type="must_run")}
    dispatch = {"chp": np.array([[30.0], [40.0], [30.0], [40.0]])}
    demand = np.full((4, 1), 50.0)
    storage_net = np.array([[0.0], [-10.0], [0.0], [-10.0]])  # 放电为正
    score = _temporal_score(dispatch, demand, sp, storage_net=storage_net)
    assert score == pytest.approx(1.0)


def test_temperature_score_weighted_by_output() -> None:
    # supply 110°C；geo medium(75°C) 出力 10，gas_boiler high(120°C) 出力 90
    sp = {
        "geo": _Sp(grade="medium"),
        "gas_boiler": _Sp(grade="high"),
    }
    dispatch = {
        "geo": np.full((2, 1), 10.0),
        "gas_boiler": np.full((2, 1), 90.0),
    }
    score = _temperature_score(dispatch, sp, supply_temp_C=110.0)
    # (10×75/110 + 90×1) / 100 = (6.818 + 90)/100 = 0.96818
    assert score == pytest.approx((6.81818 + 90.0) / 100.0, rel=0.01)


def test_temperature_score_empty_dispatch_neutral() -> None:
    assert _temperature_score({}, {}, supply_temp_C=75.0) == 1.0


def test_economic_score_retained_sources_from_zones() -> None:
    # capacities 为 x_new-only；保留源从 zones.existing_sources 读取
    cfg = _Cfg(
        {"gas_boiler": _Sp(capex_CNY_per_kW=2000.0)},
        zones=[_Zone(existing_sources={"gas_boiler": 5.0})],
    )
    capacities = {"gas_boiler": {"z1": 15.0}}
    # retained = 5 × 2000 × 1000 = 10M；new = 15 × 2000 × 1000 = 30M → 0.25
    assert _economic_score(cfg, capacities) == pytest.approx(0.25)


def test_economic_score_pipe_reuse() -> None:
    net = _Network(pipes=[
        _Pipe(length_m=100.0, is_existing=True),
        _Pipe(length_m=300.0, is_existing=False),
    ])
    cfg = _Cfg({}, network=net)
    # retained = 100 × 20000 = 2M；new = 300 × 20000 = 6M → 0.25
    assert _economic_score(cfg, {}) == pytest.approx(0.25)


def test_economic_score_substation_reuse() -> None:
    cfg = _Cfg({}, substations=[
        _Sub(replacement_value_CNY=400.0, is_existing=True),
        _Sub(replacement_value_CNY=600.0, is_existing=False),
    ])
    assert _economic_score(cfg, {}) == pytest.approx(0.4)


def test_delta_t_upscale_mw_no_upscale_zero() -> None:
    # delta_T_ratio ≤ 1（含 0.9 降级）→ 提升量 0
    cfg = _Cfg({}, substations=[
        _Sub(capacity_MW=100.0, delta_T_ratio=1.0),
        _Sub(capacity_MW=50.0, delta_T_ratio=0.9),
    ])
    assert _delta_t_upscale_mw(cfg) == 0.0


def test_delta_t_upscale_mw_boost() -> None:
    cfg = _Cfg({}, substations=[
        _Sub(capacity_MW=100.0, delta_T_ratio=1.0),
        _Sub(capacity_MW=50.0, delta_T_ratio=1.4),
    ])
    # 0 + 50 × 0.4 = 20 MW
    assert _delta_t_upscale_mw(cfg) == pytest.approx(20.0)


def test_asset_reuse_pipe_and_substation() -> None:
    net = _Network(pipes=[
        _Pipe(length_m=100.0, is_existing=True),
        _Pipe(length_m=300.0, is_existing=False),
    ])
    cfg = _Cfg({}, network=net, substations=[
        _Sub(replacement_value_CNY=400.0, is_existing=True),
        _Sub(replacement_value_CNY=600.0, is_existing=False),
    ])
    reuse = _asset_reuse(cfg, {})
    assert reuse["primary_pipe"] == pytest.approx(0.25)
    assert reuse["substation"] == pytest.approx(0.4)


class _LegacyNet:
    def __init__(self, pipes=None):
        self.pipes = pipes or []


class _LegacyPipe:
    def __init__(self, length_m=0.0):
        self.length_m = length_m


def test_primary_pipe_reuse_prefers_legacy_network() -> None:
    """legacy_network 存在时一次管网利旧率取 legacy 管段而非 spatial.network.pipes。

    手算：legacy 管段 3200 m × 单价 20000 CNY/m = 64e6（全部保留）
    → primary_pipe = 1.0；旧逻辑（只看 spatial.network.pipes 的新建 1000 m）
    → 0.0。两分支区分明显。
    """
    from thermanexus.optimization.reuse import _asset_reuse

    cfg = _Cfg(
        {},
        zones=[_Zone()],
        network=_Network(pipes=[_Pipe(length_m=1000.0, is_existing=False)]),
        legacy_network=_LegacyNet(pipes=[_LegacyPipe(length_m=3200.0)]),
    )
    out = _asset_reuse(cfg, capacities={})
    assert out["primary_pipe"] == 1.0


def test_compute_reuse_report_composite() -> None:
    cfg = _Cfg(
        {
            "chp": _Sp(source_type="must_run", capex_CNY_per_kW=3000.0),
            "gas_boiler": _Sp(capex_CNY_per_kW=2000.0),
        },
        legacy=_Legacy(),
    )
    capacities = {"gas_boiler": {"z1": 10.0}}
    dispatch = {
        "chp": np.full((4, 1), 30.0),
        "gas_boiler": np.full((4, 1), 20.0),
    }
    demand = np.full((4, 1), 50.0)
    report = compute_reuse_report(cfg, capacities, dispatch, demand)
    assert isinstance(report, ReuseReport)
    assert set(report.scores) == {"spatial", "temporal", "temperature", "economic"}
    assert 0.0 <= report.composite <= 1.0
    assert "source" in report.asset_reuse


# ---------------------------------------------------------------------------
# C3 — 利旧决策扩展：更换 / 延寿 / 降额运行 三选项经济比较
# ---------------------------------------------------------------------------


def test_c3_reuse_decision_returns_three_options() -> None:
    """C3 报告包含三选项 + 推荐。"""
    from thermanexus.optimization.reuse import (
        ReuseDecisionReport,
        evaluate_reuse_decision,
    )

    # steel pipe L=30 p=1.5 age=15yr: factor = 1-(15/30)^1.5 ≈ 0.6464
    r = evaluate_reuse_decision(
        "pipe",
        nominal_capacity_mw=100.0,
        age_years=15.0,
        material_or_degradation_type="steel",
        new_capex_CNY_per_MW=500_000.0,
    )
    assert isinstance(r, ReuseDecisionReport)
    assert r.asset_type == "pipe"
    assert set(r.options) == {"replace", "life_extension", "derating"}
    assert r.recommendation in {"replace", "life_extension", "derating"}
    assert r.aging_factor == pytest.approx(0.64641, rel=1e-3)
    assert r.degraded_capacity_mw == pytest.approx(64.641, rel=1e-3)
    assert r.nominal_capacity_mw == 100.0


def test_c3_derating_cheapest_for_moderate_aging() -> None:
    """中度老化：降额运行年化成本最低（不投入，仅损失少量容量）。"""
    from thermanexus.optimization.reuse import evaluate_reuse_decision

    r = evaluate_reuse_decision(
        "pipe",
        nominal_capacity_mw=100.0,
        age_years=15.0,
        material_or_degradation_type="steel",
        new_capex_CNY_per_MW=500_000.0,
    )
    # 降额损失容量最小 → 年化成本最低
    assert r.recommendation == "derating"
    assert r.options["derating"].annualized_cost_CNY < r.options["replace"].annualized_cost_CNY
    assert r.options["derating"].upfront_cost_CNY == 0.0


def test_c3_replace_cost_highest_upfront() -> None:
    """更换一次性投入最高（新建全额容量）。"""
    from thermanexus.optimization.reuse import evaluate_reuse_decision

    r = evaluate_reuse_decision(
        "source",
        nominal_capacity_mw=50.0,
        age_years=8.0,
        material_or_degradation_type="gas_boiler",
        new_capex_CNY_per_MW=300_000.0,
    )
    replace = r.options["replace"]
    life_ext = r.options["life_extension"]
    derate = r.options["derating"]
    assert replace.upfront_cost_CNY == pytest.approx(50.0 * 300_000.0)
    assert replace.upfront_cost_CNY > life_ext.upfront_cost_CNY
    assert replace.restored_capacity_mw == 50.0
    assert life_ext.restored_capacity_mw == pytest.approx(50.0 * 0.85)
    assert derate.restored_capacity_mw == pytest.approx(50.0 * r.aging_factor)


def test_c3_source_degradation_gas_boiler() -> None:
    """C2 热源衰减：gas_boiler h=10yr age=8yr → factor ≈ 0.642。"""
    from thermanexus.optimization.reuse import evaluate_reuse_decision

    r = evaluate_reuse_decision(
        "source",
        nominal_capacity_mw=50.0,
        age_years=8.0,
        material_or_degradation_type="gas_boiler",
        new_capex_CNY_per_MW=300_000.0,
    )
    assert r.asset_type == "source"
    # gas_boiler h=10 p=1.5 age=8: factor = 1-0.5*(8/10)^1.5 ≈ 0.6417
    assert r.aging_factor == pytest.approx(0.6417, rel=1e-3)
    assert r.degraded_capacity_mw == pytest.approx(50.0 * 0.6417, rel=1e-3)


def test_c3_invalid_asset_type_raises() -> None:
    """非法 asset_type 抛 ValueError。"""
    from thermanexus.optimization.reuse import evaluate_reuse_decision

    with pytest.raises(ValueError, match="asset_type"):
        evaluate_reuse_decision(
            "bogus",
            nominal_capacity_mw=10.0,
            age_years=5.0,
            material_or_degradation_type="steel",
            new_capex_CNY_per_MW=100_000.0,
        )


def test_c3_rationale_mentions_recommendation() -> None:
    """推荐依据字符串包含推荐选项 + 成本排序。"""
    from thermanexus.optimization.reuse import evaluate_reuse_decision

    r = evaluate_reuse_decision(
        "pipe",
        nominal_capacity_mw=100.0,
        age_years=15.0,
        material_or_degradation_type="steel",
        new_capex_CNY_per_MW=500_000.0,
    )
    assert r.recommendation in r.rationale or any(
        label in r.rationale for label in ("更换", "延寿", "降额运行")
    )


def test_c3_no_zero_capacity_division() -> None:
    """额定容量为 0 时不产生除零错误。"""
    from thermanexus.optimization.reuse import evaluate_reuse_decision

    r = evaluate_reuse_decision(
        "pipe",
        nominal_capacity_mw=0.0,
        age_years=15.0,
        material_or_degradation_type="steel",
        new_capex_CNY_per_MW=500_000.0,
    )
    assert r.nominal_capacity_mw == 0.0
    assert all(o.restored_capacity_mw >= 0.0 for o in r.options.values())
