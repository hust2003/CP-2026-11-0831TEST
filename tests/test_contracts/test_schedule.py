"""contracts/schedule.py 纯函数测试。"""
import numpy as np
import pytest

from contracts.schedule import (
    dhw_hourly_factor,
    occupancy_curve,
    parse_design_temps,
    quality_adjust_curve,
)


def test_occupancy_curve_shape_and_range():
    for stype in ("residential_24h", "office", "school", "commercial",
                  "industrial_shift", "public_24h"):
        for season in ("winter", "summer"):
            for weekday in (True, False):
                c = occupancy_curve(stype, season, weekday, seed=42)
                assert c.shape == (24,)
                assert c.min() >= 0.0 and c.max() <= 1.0


def test_occupancy_seed_deterministic():
    c1 = occupancy_curve("office", "winter", True, seed=7)
    c2 = occupancy_curve("office", "winter", True, seed=7)
    assert np.array_equal(c1, c2)


def test_occupancy_seed_varies():
    c1 = occupancy_curve("office", "winter", True, seed=7)
    c2 = occupancy_curve("office", "winter", True, seed=8)
    assert not np.array_equal(c1, c2)


def test_office_peaks_daytime():
    c = occupancy_curve("office", "winter", True, seed=42)
    # 办公建筑白天（9-17h）占用率应显著高于凌晨（0-5h）
    assert c[9:17].mean() > c[0:5].mean() + 0.2


def test_residential_night_occupancy():
    c = occupancy_curve("residential_24h", "winter", True, seed=42)
    # 住宅夜间（20-23h）占用率不低于白天均值
    assert c[20:23].mean() >= c[9:17].mean() * 0.8


def test_dhw_hourly_factor_shape_double_peak():
    f = dhw_hourly_factor("residential_24h", seed=42)
    assert f.shape == (24,)
    assert f.min() >= 0.0
    # 早峰（7-9h）与晚峰（18-22h）应为局部高点
    assert f[7:9].mean() > f[3:5].mean()
    assert f[18:22].mean() > f[12:14].mean()


def test_dhw_hourly_factor_total_conserved():
    """峰移+归一化守恒：所有 seed 的 24h 和相同（Σ=24 小时系数，mean≈1）。"""
    sums = {seed: float(dhw_hourly_factor("residential_24h", seed).sum())
            for seed in (1, 2, 3, 4, 5)}
    assert len(set(sums.values())) == 1
    # 小时系数语义：Σ≈24 → 日能量 = base_kW(平均小时负荷) × Σfactor
    assert sums[1] == pytest.approx(24.0, abs=0.05)


def test_parse_design_temps():
    assert parse_design_temps("95/70") == (95.0, 70.0)
    assert parse_design_temps("45/35") == (45.0, 35.0)
    with pytest.raises(ValueError):
        parse_design_temps("garbage")
    with pytest.raises(ValueError):
        parse_design_temps("95/95")  # tg == th 无温差，防下游设计流量除零
    with pytest.raises(ValueError):
        parse_design_temps("")       # 空串


def test_quality_adjust_curve_anchor():
    """t_w = t_w' 时供水温度等于设计值（式 11-16 锚点）。"""
    tg = quality_adjust_curve(
        tn=18.0, tw_prime=-10.0, b=0.3, dt_s=64.5, dt_j=25.0,
        connection="direct",
    )
    # t_w = t_w' → Q̄ = 1 → τ1 = t_g'（直接连接无混水，Δt_w'=0）
    assert tg(-10.0) == pytest.approx(95.0, abs=0.5)


def test_quality_adjust_curve_at_warm_weather():
    """t_w = 5°C（停供温度）时供水温度显著低于设计值。"""
    tg = quality_adjust_curve(
        tn=18.0, tw_prime=-10.0, b=0.3, dt_s=64.5, dt_j=25.0,
        connection="direct",
    )
    assert tg(5.0) < 60.0


def test_quality_adjust_curve_mixing_linear_approx():
    """混水/间接连接：从 (t_w', t_g') 到 (5, t_n) 线性插值近似。"""
    kwargs = {"tn": 18.0, "tw_prime": -10.0, "b": 0.3, "dt_s": 64.5, "dt_j": 25.0}
    tg_mix = quality_adjust_curve(connection="mixing_pump", **kwargs)
    tg_direct = quality_adjust_curve(connection="direct", **kwargs)
    tg_prime = 18.0 + 64.5 + 0.5 * 25.0  # t_g' = tn + dt_s + 0.5dt_j = 95.0
    # 锚点：t_w = t_w' 处 == t_g'；t_w = 5°C（停供）处 == t_n
    assert tg_mix(-10.0) == pytest.approx(tg_prime, abs=0.5)
    assert tg_mix(5.0) == pytest.approx(18.0)
    # 中间点与直接连接幂律曲线不同（线性近似 vs 式 11-16）
    assert tg_mix(0.0) != pytest.approx(tg_direct(0.0), abs=0.5)


def test_occupancy_curve_unknown_type_raises():
    with pytest.raises(ValueError):
        occupancy_curve("bogus", "winter", True, seed=1)


def test_dhw_hourly_factor_unknown_type_raises():
    with pytest.raises(ValueError):
        dhw_hourly_factor("bogus", seed=1)


def test_occupancy_curve_seed_none_no_perturbation():
    """seed=None 返回未扰动的基准曲线（与 seed 0 不同）。"""
    base = occupancy_curve("office", "winter", True, seed=None)
    perturbed = occupancy_curve("office", "winter", True, seed=0)
    assert not np.array_equal(base, perturbed)


def test_dhw_hourly_factor_seed_none():
    """seed=None 返回基准曲线，Σ≈24。"""
    f = dhw_hourly_factor("residential_24h", seed=None)
    assert f.sum() == pytest.approx(24.0, abs=0.05)


def test_occupancy_seed_none_returns_fresh_array():
    """seed=None 返回新数组——调用方 roll/clip 不得污染后续调用（缓存契约）。"""
    a = occupancy_curve("office", "winter", True, seed=None)
    a[0] = -99.0  # 调用方就地修改
    b = occupancy_curve("office", "winter", True, seed=None)
    assert b[0] >= 0.0
    assert not np.array_equal(a, b)
