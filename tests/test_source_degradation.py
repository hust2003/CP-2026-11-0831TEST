"""thermanexus.physics.source_degradation — 热源衰减模型（C2）纯物理测试。

约束构建不在本模块——source_degradation 提供纯系数/报告，由
optimization/constraints/ 读取后写入 Pyomo Param。
"""
import numpy as np
import pytest

from thermanexus.physics.source_degradation import (
    _SOURCE_DEGRADATION,
    SourceDegradationReport,
    assess_source,
    capacity_factor,
    end_of_life_age,
)
from thermanexus.physics.source_degradation import (
    degraded_capacity as degraded_source_capacity,
)
from thermanexus.physics.source_degradation import (
    remaining_life_years as remaining_source_life_years,
)


class TestCapacityFactor:
    """capacity_factor 核心衰减曲线。"""

    def test_new_equipment_is_one(self):
        """新设备（age=0）容量系数 = 1。"""
        for typ in _SOURCE_DEGRADATION:
            assert capacity_factor(0.0, typ) == pytest.approx(1.0)

    def test_half_life_anchor(self):
        """规格锚定：半寿命时 f = 0.5。"""
        for typ, params in _SOURCE_DEGRADATION.items():
            assert capacity_factor(params.half_life_years, typ) == pytest.approx(0.5)

    def test_gas_turbine_five_year_anchor(self):
        """燃气轮机 5 年 → 50%（规格核心锚定）。"""
        assert capacity_factor(5.0, "gas_chp") == pytest.approx(0.5)
        assert capacity_factor(5.0, "gas_turbine") == pytest.approx(0.5)

    def test_monotonically_decreasing(self):
        """龄期递增 → 系数单调不增。"""
        ages = np.linspace(0, 30, 31)
        for typ in _SOURCE_DEGRADATION:
            factors = capacity_factor(ages, typ)
            assert np.all(np.diff(factors) <= 1e-12), f"{typ} 非单调"

    def test_bounded_zero_one(self):
        """系数始终 ∈ [0, 1]（含超龄外推）。"""
        ages = np.linspace(-5, 40, 46)
        for typ in _SOURCE_DEGRADATION:
            factors = capacity_factor(ages, typ)
            assert np.all(factors >= 0.0) and np.all(factors <= 1.0), f"{typ} 越界"

    def test_negative_age_clamped_to_new(self):
        """负龄期 clamp 为新设备。"""
        assert capacity_factor(-3.0, "gas_chp") == pytest.approx(1.0)

    def test_convex_decay_shape(self):
        """凸衰减（p=1.5）：前期慢于线性、后期快于线性。"""
        # p=1.5, h=10 (gas_boiler): f(5) = 1 - 0.5*(0.5)^1.5 = 1 - 0.1768 = 0.8232
        # 线性应得 f(5)=0.75；凸衰减应 > 0.75
        f_mid = capacity_factor(5.0, "gas_boiler")
        assert f_mid > 0.75  # 凸衰减前半段高于线性

    def test_degradation_rate_ordering(self):
        """同龄期下，半寿命越短的设备衰减越快。"""
        age = 6.0
        f_gas = capacity_factor(age, "gas_chp")  # h=5, 最快
        f_boiler = capacity_factor(age, "gas_boiler")  # h=10
        f_hp = capacity_factor(age, "heat_pump")  # h=12
        assert f_gas < f_boiler < f_hp

    def test_vectorized_matches_scalar(self):
        """向量化结果与标量逐点一致。"""
        ages = np.array([0.0, 2.0, 5.0, 10.0, 20.0])
        for typ in _SOURCE_DEGRADATION:
            vec = capacity_factor(ages, typ)
            for i, a in enumerate(ages):
                assert vec[i] == pytest.approx(capacity_factor(a, typ))

    def test_unknown_type_raises(self):
        """未知热源类型抛 ValueError。"""
        with pytest.raises(ValueError, match="未知热源类型"):
            capacity_factor(5.0, "fusion_reactor")


class TestEndOfLifeAge:
    """end_of_life_age 寿命终止龄期。"""

    def test_formula(self):
        """T_end = h · 2^(1/p)。"""
        params = _SOURCE_DEGRADATION["gas_chp"]
        expected = params.half_life_years * 2.0 ** (1.0 / params.shape_exponent)
        assert end_of_life_age("gas_chp") == pytest.approx(expected)

    def test_factor_zero_at_end_of_life(self):
        """f(T_end) = 0。"""
        for typ, _params in _SOURCE_DEGRADATION.items():
            t_end = end_of_life_age(typ)
            assert capacity_factor(t_end, typ) == pytest.approx(0.0)

    def test_longer_half_life_longer_eol(self):
        """半寿命越长 → 寿命终止龄期越长。"""
        assert end_of_life_age("gas_chp") < end_of_life_age("heat_pump")


class TestRemainingLifeYears:
    """remaining_source_life_years 剩余寿命。"""

    def test_new_equipment_to_half_life(self):
        """新设备距半寿命剩余 = 半寿命 h。"""
        for typ, params in _SOURCE_DEGRADATION.items():
            assert remaining_source_life_years(0.0, typ) == pytest.approx(
                params.half_life_years
            )

    def test_decreases_with_age(self):
        """龄期越大 → 剩余寿命越短。"""
        r0 = remaining_source_life_years(0.0, "gas_chp")
        r3 = remaining_source_life_years(3.0, "gas_chp")
        r5 = remaining_source_life_years(5.0, "gas_chp")
        assert r0 > r3 > r5

    def test_zero_beyond_critical(self):
        """超过阈值对应龄期 → 剩余寿命 = 0。"""
        # gas_chp 半寿命=5yr；age=6yr 距半寿命已过
        assert remaining_source_life_years(6.0, "gas_chp") == pytest.approx(0.0)

    def test_invalid_threshold_raises(self):
        """threshold 越界抛 ValueError。"""
        with pytest.raises(ValueError, match="threshold"):
            remaining_source_life_years(0.0, "gas_chp", threshold=-0.1)
        with pytest.raises(ValueError, match="threshold"):
            remaining_source_life_years(0.0, "gas_chp", threshold=1.1)


class TestDegradedCapacity:
    """degraded_source_capacity 衰减后容量。"""

    def test_scales_with_factor(self):
        """衰减容量 = 额定容量 × 系数。"""
        cap = 200.0
        age = 5.0
        assert degraded_source_capacity(cap, age, "gas_chp") == pytest.approx(
            cap * capacity_factor(age, "gas_chp")
        )

    def test_new_equipment_unchanged(self):
        """新设备容量不变。"""
        assert degraded_source_capacity(100.0, 0.0, "gas_chp") == pytest.approx(100.0)


class TestAssessSource:
    """assess_source 综合评估。"""

    def test_new_equipment_report(self):
        """新设备报告：factor=1, 容量不变。"""
        r = assess_source(0.0, "gas_chp", 100.0)
        assert isinstance(r, SourceDegradationReport)
        assert r.capacity_factor == pytest.approx(1.0)
        assert r.degraded_capacity_mw == pytest.approx(100.0)
        assert r.nominal_capacity_mw == 100.0

    def test_gas_turbine_five_year_report(self):
        """燃气轮机 5 年报告：factor=0.5, 容量减半。"""
        r = assess_source(5.0, "gas_chp", 100.0)
        assert r.capacity_factor == pytest.approx(0.5)
        assert r.degraded_capacity_mw == pytest.approx(50.0)
        assert r.remaining_life_years == pytest.approx(0.0)  # 恰在半寿命

    def test_recommendation_progression(self):
        """衰减越严重 → 建议越激进。"""
        r_new = assess_source(0.0, "gas_chp", 100.0)
        r_old = assess_source(6.0, "gas_chp", 100.0)
        assert "良好" in r_new.recommendation
        assert ("更新" in r_old.recommendation) or ("更换" in r_old.recommendation)

    def test_end_of_life_report(self):
        """寿命终止：factor=0, degraded=0。"""
        t_end = end_of_life_age("gas_chp")
        r = assess_source(t_end, "gas_chp", 100.0)
        assert r.capacity_factor == pytest.approx(0.0)
        assert r.degraded_capacity_mw == pytest.approx(0.0)

    def test_recommendation_degraded_branch(self):
        """factor < 0.5 但仍有剩余寿命 → 建议规划更新（覆盖 _recommend 第三分支）。"""
        # gas_chp h=5：age=6 → factor ≈ 0.343 < 0.5；
        # threshold=0.3 → 临界龄期 = 5·(2·0.7)^(1/1.5) ≈ 6.27 > 6 → 仍有剩余
        r = assess_source(6.0, "gas_chp", 100.0, threshold=0.3)
        assert r.capacity_factor < 0.5
        assert r.remaining_life_years > 0.0
        assert "规划" in r.recommendation


class TestDegradationParams:
    """热源参数表完整性。"""

    def test_all_positive_half_life(self):
        """所有热源半寿命 > 0。"""
        for typ, params in _SOURCE_DEGRADATION.items():
            assert params.half_life_years > 0, typ
            assert params.shape_exponent > 0, typ

    def test_params_are_frozen(self):
        """SourceDegradationParams 不可变。"""
        p = _SOURCE_DEGRADATION["gas_chp"]
        with pytest.raises(AttributeError):
            p.half_life_years = 99.0  # type: ignore[misc]
