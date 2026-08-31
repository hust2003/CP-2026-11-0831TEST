"""thermanexus.physics.pipe_aging — 管道老化模型（C1）纯物理测试。

约束构建不在本模块——pipe_aging 提供纯系数/报告，由
optimization/constraints/ 读取后写入 Pyomo Param。
"""
import numpy as np
import pytest

from thermanexus.physics.pipe_aging import (
    _PIPE_MATERIAL_AGING,
    PipeAgingReport,
    aging_factor,
    assess_pipe,
    degraded_capacity,
    remaining_life_years,
)


class TestAgingFactor:
    """aging_factor 核心衰减曲线。"""

    def test_new_pipe_is_one(self):
        """新管（age=0）剩余能力系数 = 1。"""
        for mat in _PIPE_MATERIAL_AGING:
            assert aging_factor(0.0, mat) == pytest.approx(1.0)

    def test_end_of_life_is_zero(self):
        """龄期 = 特征寿命 → 系数 = 0。"""
        for mat, _params in _PIPE_MATERIAL_AGING.items():
            assert aging_factor(_params.characteristic_life_years, mat) == pytest.approx(
                0.0
            )

    def test_monotonically_decreasing(self):
        """龄期递增 → 系数单调不增。"""
        ages = np.linspace(0, 40, 41)
        for mat in _PIPE_MATERIAL_AGING:
            factors = aging_factor(ages, mat)
            assert np.all(np.diff(factors) <= 1e-12), f"{mat} 非单调"

    def test_bounded_zero_one(self):
        """系数始终 ∈ [0, 1]（含超龄外推）。"""
        ages = np.linspace(-5, 60, 66)
        for mat in _PIPE_MATERIAL_AGING:
            factors = aging_factor(ages, mat)
            assert np.all(factors >= 0.0) and np.all(factors <= 1.0), f"{mat} 越界"

    def test_negative_age_clamped_to_new(self):
        """负龄期 clamp 为新管（系数 = 1）。"""
        assert aging_factor(-5.0, "steel") == pytest.approx(1.0)

    def test_steel_half_life(self):
        """钢管半寿命点：f = 1 − 0.5^(1.5) ≈ 0.646 在 age=15（L/2）。"""
        # p=1.5: f(L/2) = 1 − (0.5)^1.5 = 1 − 0.3536 = 0.6464
        assert aging_factor(15.0, "steel") == pytest.approx(1.0 - 0.5 ** 1.5)

    def test_material_ordering(self):
        """同龄期下，特征寿命越短的材料衰减越快（铸铁 < 钢）。"""
        age = 15.0
        f_steel = aging_factor(age, "steel")  # L=30
        f_iron = aging_factor(age, "cast_iron")  # L=20
        assert f_iron < f_steel

    def test_vectorized_matches_scalar(self):
        """向量化结果与标量逐点一致。"""
        ages = np.array([0.0, 5.0, 10.0, 20.0, 30.0])
        for mat in _PIPE_MATERIAL_AGING:
            vec = aging_factor(ages, mat)
            for i, a in enumerate(ages):
                assert vec[i] == pytest.approx(aging_factor(a, mat))

    def test_unknown_material_raises(self):
        """未知材料抛 ValueError。"""
        with pytest.raises(ValueError, match="未知管材"):
            aging_factor(10.0, "unobtainium")


class TestDegradedCapacity:
    """degraded_capacity 衰减后能力。"""

    def test_scales_with_factor(self):
        """衰减能力 = 原能力 × 系数。"""
        cap = 100.0
        age = 10.0
        mat = "steel"
        assert degraded_capacity(cap, age, mat) == pytest.approx(
            cap * aging_factor(age, mat)
        )

    def test_new_pipe_unchanged(self):
        """新管能力不变。"""
        assert degraded_capacity(50.0, 0.0, "steel") == pytest.approx(50.0)

    def test_end_of_life_zero(self):
        """寿命终止 → 能力归零。"""
        assert degraded_capacity(50.0, 30.0, "steel") == pytest.approx(0.0)


class TestRemainingLifeYears:
    """remaining_life_years 剩余寿命。"""

    def test_new_pipe_remaining(self):
        """新管距半寿命剩余 = 临界龄期 = L·(0.5)^(1/p)。"""
        params = _PIPE_MATERIAL_AGING["steel"]
        expected = params.characteristic_life_years * (0.5) ** (
            1.0 / params.shape_exponent
        )
        assert remaining_life_years(0.0, "steel") == pytest.approx(expected)

    def test_decreases_with_age(self):
        """龄期越大 → 剩余寿命越短。"""
        r0 = remaining_life_years(0.0, "steel")
        r10 = remaining_life_years(10.0, "steel")
        r20 = remaining_life_years(20.0, "steel")
        assert r0 > r10 > r20

    def test_clamped_at_zero(self):
        """超过临界龄期 → 剩余寿命 = 0。"""
        # 钢临界龄期 = 30 * 0.5^(1/1.5) ≈ 18.9；age=20 应返回 0
        assert remaining_life_years(20.0, "steel") == pytest.approx(0.0)

    def test_custom_threshold(self):
        """θ=0.8 临界龄期比 θ=0.5 更短。"""
        r_half = remaining_life_years(0.0, "steel", threshold=0.5)
        r_high = remaining_life_years(0.0, "steel", threshold=0.8)
        assert r_high < r_half

    def test_invalid_threshold_raises(self):
        """threshold 越界抛 ValueError。"""
        with pytest.raises(ValueError, match="threshold"):
            remaining_life_years(0.0, "steel", threshold=1.5)
        with pytest.raises(ValueError, match="threshold"):
            remaining_life_years(0.0, "steel", threshold=0.0)


class TestAssessPipe:
    """assess_pipe 综合评估。"""

    def test_new_pipe_report(self):
        """新管报告：factor=1, grade=good, 能力不变。"""
        r = assess_pipe(0.0, "steel", 100.0)
        assert isinstance(r, PipeAgingReport)
        assert r.aging_factor == pytest.approx(1.0)
        assert r.degraded_capacity_mw == pytest.approx(100.0)
        assert r.grade == "good"
        assert r.original_capacity_mw == 100.0

    def test_old_pipe_grade_progression(self):
        """龄期增加 → 分级递降 good → fair → poor → critical。"""
        g_young = assess_pipe(5.0, "steel", 100.0).grade
        g_mid = assess_pipe(15.0, "steel", 100.0).grade
        g_old = assess_pipe(25.0, "steel", 100.0).grade
        # 单调不增（允许同级）
        grade_rank = {"good": 4, "fair": 3, "poor": 2, "critical": 1}
        assert grade_rank[g_young] >= grade_rank[g_mid] >= grade_rank[g_old]

    def test_end_of_life_report(self):
        """寿命终止：factor=0, degraded=0, grade=critical。"""
        r = assess_pipe(30.0, "steel", 100.0)
        assert r.aging_factor == pytest.approx(0.0)
        assert r.degraded_capacity_mw == pytest.approx(0.0)
        assert r.grade == "critical"


class TestMaterialParams:
    """材料参数表完整性。"""

    def test_all_materials_positive_life(self):
        """所有材料特征寿命 > 0。"""
        for mat, params in _PIPE_MATERIAL_AGING.items():
            assert params.characteristic_life_years > 0, mat
            assert params.shape_exponent > 0, mat

    def test_params_are_frozen(self):
        """PipeAgingParams 不可变。"""
        p = _PIPE_MATERIAL_AGING["steel"]
        with pytest.raises(AttributeError):
            p.characteristic_life_years = 99.0  # type: ignore[misc]
