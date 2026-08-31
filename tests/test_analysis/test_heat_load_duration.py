"""无因次热负荷延续时间图测试（教材§6 式6-12~6-21）。"""

from __future__ import annotations

import numpy as np
import pytest

from thermanexus.analysis.heat_load_duration import (
    DimensionlessCurveResult,
    dimensionless_heat_load_curve,
)

# ---------------------------------------------------------------------------
# 典型工况（北京近似参数）
# ---------------------------------------------------------------------------
T_W_PRIME_BJ = -7.6  # 室外采暖计算温度 [°C]
T_PJ_BJ = 1.6  # 采暖期平均温度 [°C]
T_N_BJ = 18.0  # 室内计算温度 [°C]
N_ZH_BJ = 2952.0  # 采暖期总小时数 [h]


def _curve(**overrides):
    kwargs = {
        "t_w_prime": T_W_PRIME_BJ,
        "t_pj": T_PJ_BJ,
        "t_n": T_N_BJ,
        "N_zh": N_ZH_BJ,
    }
    kwargs.update(overrides)
    return dimensionless_heat_load_curve(**kwargs)


# ---------------------------------------------------------------------------
# 基本结构
# ---------------------------------------------------------------------------
def test_returns_dataclass_with_expected_fields():
    res = _curve(n_points=50)
    assert isinstance(res, DimensionlessCurveResult)
    for field in ("hours", "load_ratio", "R_n", "R_t", "mu", "beta_0", "b", "N_zh"):
        assert hasattr(res, field)


def test_output_lengths_equal_n_points():
    for n in (2, 10, 50, 100):
        res = _curve(n_points=n)
        assert len(res.hours) == n
        assert len(res.load_ratio) == n
        assert len(res.R_n) == n
        assert len(res.R_t) == n


def test_hours_span_full_season():
    res = _curve(n_points=100)
    assert res.hours[0] == pytest.approx(1.0)
    assert res.hours[-1] == pytest.approx(N_ZH_BJ)


# ---------------------------------------------------------------------------
# 中间参数校验（公式正确性）
# ---------------------------------------------------------------------------
def test_mu_formula():
    res = _curve()
    expected = N_ZH_BJ / (N_ZH_BJ - 5)
    assert res.mu == pytest.approx(expected)


def test_beta_0_formula():
    res = _curve()
    expected = (5 - T_W_PRIME_BJ) / (T_N_BJ - T_W_PRIME_BJ)
    assert res.beta_0 == pytest.approx(expected)


def test_b_formula():
    res = _curve()
    mu = N_ZH_BJ / (N_ZH_BJ - 5)
    expected = (5 - mu * T_PJ_BJ) / (mu * T_W_PRIME_BJ - T_W_PRIME_BJ)
    assert res.b == pytest.approx(expected)


def test_N_zh_preserved():
    res = _curve()
    assert res.N_zh == N_ZH_BJ


# ---------------------------------------------------------------------------
# 曲线形态：满负荷区 + 递减区
# ---------------------------------------------------------------------------
def test_full_load_region_below_120h():
    """N ≤ 120 时 Q̄ = 1（满负荷区）。"""
    res = _curve(n_points=200)
    for h, q in zip(res.hours, res.load_ratio, strict=True):
        if h <= 120.0:
            assert q == pytest.approx(1.0)


def test_load_ratio_at_season_end_is_one_minus_beta_0():
    """N = N_zh 时 Q̄ = 1 − β₀。"""
    res = _curve(n_points=100)
    assert res.load_ratio[-1] == pytest.approx(1.0 - res.beta_0)


def test_load_ratio_monotone_non_increasing():
    """Q̄ 单调不增。"""
    res = _curve(n_points=200)
    q = res.load_ratio
    assert all(a >= b for a, b in zip(q, q[1:], strict=False))


def test_load_ratio_in_unit_interval():
    """Q̄ ∈ [0, 1]。"""
    res = _curve(n_points=200)
    assert all(0.0 <= q <= 1.0 for q in res.load_ratio)


def test_R_t_monotone_non_decreasing():
    """R_t = R_n^|b| 单调不减。"""
    res = _curve(n_points=200)
    rt = res.R_t
    assert all(a <= b for a, b in zip(rt, rt[1:], strict=False))


def test_R_n_formula():
    """R_n = (N − 120)/(N_zh − 120)。"""
    res = _curve(n_points=100)
    expected = [(h - 120.0) / (N_ZH_BJ - 120.0) for h in res.hours]
    assert res.R_n == pytest.approx(expected)


# ---------------------------------------------------------------------------
# 边界条件
# ---------------------------------------------------------------------------
def test_minimum_n_points_is_2():
    res = _curve(n_points=2)
    assert len(res.hours) == 2
    assert res.hours[0] == pytest.approx(1.0)
    assert res.hours[-1] == pytest.approx(N_ZH_BJ)


def test_single_point_at_boundary():
    """n_points=2 时首尾分别为 1 与 N_zh。"""
    res = _curve(n_points=2)
    assert res.load_ratio[0] == pytest.approx(1.0)
    assert res.load_ratio[-1] == pytest.approx(1.0 - res.beta_0)


# ---------------------------------------------------------------------------
# 参数异常
# ---------------------------------------------------------------------------
def test_N_zh_too_small_raises():
    with pytest.raises(ValueError, match="N_zh"):
        _curve(N_zh=120)


def test_N_zh_equal_120_raises():
    with pytest.raises(ValueError, match="N_zh"):
        _curve(N_zh=50)


def test_n_points_below_2_raises():
    with pytest.raises(ValueError, match="n_points"):
        _curve(n_points=1)


def test_t_n_not_greater_than_t_w_prime_raises():
    with pytest.raises(ValueError, match="t_n"):
        _curve(t_n=-7.6)
    with pytest.raises(ValueError, match="t_n"):
        _curve(t_n=-10.0, t_w_prime=-5.0)


# ---------------------------------------------------------------------------
# 不同气候区（验证 |b| 处理使曲线始终物理正确）
# ---------------------------------------------------------------------------
def test_mild_climate_positive_b():
    """温和气候（t_pj 较高）→ b 为正，曲线仍正确。"""
    # 较高 t_pj 使分子 (5 - μ·t_pj) 变小
    res = _curve(t_w_prime=-2.0, t_pj=6.0, t_n=18.0, N_zh=2000.0)
    assert res.b > 0
    assert res.load_ratio[0] == pytest.approx(1.0)
    assert res.load_ratio[-1] == pytest.approx(1.0 - res.beta_0)
    assert all(0.0 <= q <= 1.0 for q in res.load_ratio)


def test_cold_climate_negative_b_handled():
    """严寒气候（t_pj 很低）→ b 为负，取 |b| 后曲线仍物理正确。"""
    res = _curve(t_w_prime=-26.0, t_pj=-12.0, t_n=20.0, N_zh=4500.0)
    assert res.b < 0
    # 满负荷区
    assert res.load_ratio[0] == pytest.approx(1.0)
    # 季末 Q̄ = 1 − β₀
    assert res.load_ratio[-1] == pytest.approx(1.0 - res.beta_0)
    # 全程在 [0, 1] 且单调不增
    assert all(0.0 <= q <= 1.0 for q in res.load_ratio)
    q = res.load_ratio
    assert all(a >= b for a, b in zip(q, q[1:], strict=False))


def test_beta_0_in_unit_interval():
    """β₀ = (5 − t_w')/(t_n − t_w') ∈ (0, 1) 当 t_w' < 5 < t_n。"""
    res = _curve()
    assert 0.0 < res.beta_0 < 1.0


def test_R_t_equals_R_n_power_abs_b():
    """验证 R_t = R_n^|b|（仅 N > 120 区域）。"""
    res = _curve(n_points=200)
    abs_b = abs(res.b)
    for h, r_n, r_t in zip(res.hours, res.R_n, res.R_t, strict=True):
        if h > 120.0:
            assert r_t == pytest.approx(r_n**abs_b)
        else:
            assert r_t == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# 数值稳定性
# ---------------------------------------------------------------------------
def test_no_nan_or_inf():
    res = _curve(n_points=200)
    for field in ("hours", "load_ratio", "R_n", "R_t"):
        arr = np.asarray(getattr(res, field))
        assert np.all(np.isfinite(arr)), f"{field} contains non-finite values"


def test_large_n_points():
    """大采样点数不产生异常。"""
    res = _curve(n_points=5000)
    assert len(res.hours) == 5000
    assert all(0.0 <= q <= 1.0 for q in res.load_ratio)
