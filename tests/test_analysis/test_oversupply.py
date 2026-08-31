"""thermanexus.analysis.oversupply 的测试——过供热/欠供热室内温度指标。

纯函数：逐时室内温度序列 → 过供热/欠供热小时数、加权时长、最大偏差、
per-zone 汇总 JSON（答辩图表数据源）。校验带默认 [18, 24]°C（后验校验带，
与 LP 舒适约束 C7 [18, 22]°C 是两套语义——见模块 docstring）。
"""

from __future__ import annotations

import pytest

from thermanexus.analysis.oversupply import (
    max_deviation,
    oversupply_hours,
    undersupply_hours,
    weighted_hours,
    zone_summary,
)

# 8/4 基线实证序列：过供热真实偏差（27.5-29.4°C）
T_INDOOR = [20.0, 25.0, 23.0, 19.0, 26.0, 17.0]


def test_oversupply_hours_count() -> None:
    """T_upper=24 时 >24 计入过供热；等于边界不算。"""
    assert oversupply_hours(T_INDOOR) == 2  # 25, 26
    assert oversupply_hours([24.0, 23.9]) == 0  # 边界严格大于
    assert oversupply_hours([]) == 0


def test_undersupply_hours_count() -> None:
    """T_lower=18 时 <18 计入欠供热；等于边界不算。"""
    assert undersupply_hours(T_INDOOR) == 1  # 17
    assert undersupply_hours([18.0, 18.1]) == 0  # 边界严格小于
    assert undersupply_hours([]) == 0


def test_parameterized_bounds() -> None:
    """上下界参数化——校验带可自定义（非 C7 舒适带）。"""
    assert oversupply_hours(T_INDOOR, t_upper=22.0) == 3  # 25, 23, 26
    assert undersupply_hours(T_INDOOR, t_lower=20.0) == 2  # 19, 17


def test_weighted_hours_pure_count_default() -> None:
    """供热季加权时长——v2 钉死默认纯小时数（weights=None）。"""
    assert weighted_hours(T_INDOOR) == 6.0
    assert weighted_hours([]) == 0.0
    # 显式逐时权重时按权重累加（每时 1h 的推广）
    assert weighted_hours(T_INDOOR, weights=[1.0] * 6) == 6.0
    assert weighted_hours(T_INDOOR, weights=[0.5] * 6) == 3.0


def test_weighted_hours_shape_mismatch() -> None:
    """权重长度与温度序列不一致 → ValueError。"""
    with pytest.raises(ValueError):
        weighted_hours(T_INDOOR, weights=[1.0, 2.0])


def test_max_deviation() -> None:
    """最大偏差 = 越出校验带的最大幅度（双向取大）；带内为 0。"""
    assert max_deviation(T_INDOOR) == 2.0  # 26−24
    assert max_deviation([20.0, 21.0, 19.0]) == 0.0
    assert max_deviation([17.5, 25.0]) == 1.0  # max(0.5, 1.0)
    assert max_deviation([]) == 0.0


def test_zone_summary_json() -> None:
    """per-zone 指标 + 汇总 JSON 结构（答辩图表数据源）。"""
    zone_temps = {
        "z0": [20.0, 25.0, 23.0, 19.0, 26.0, 17.0],  # 过 2 / 欠 1
        "z1": [21.0, 22.0, 20.5],                     # 全带内
    }
    summary = zone_summary(zone_temps)
    assert summary["t_upper"] == 24.0
    assert summary["t_lower"] == 18.0

    z0 = summary["zones"]["z0"]
    assert z0["oversupply_hours"] == 2
    assert z0["undersupply_hours"] == 1
    assert z0["max_overshoot_c"] == 2.0
    assert z0["max_undershoot_c"] == 1.0
    assert z0["min_temp"] == 17.0
    assert z0["max_temp"] == 26.0
    # 定位信息：首个/最末越限小时（0-indexed）
    assert z0["first_violation_h"] == 1
    assert z0["last_violation_h"] == 5

    z1 = summary["zones"]["z1"]
    assert z1["oversupply_hours"] == 0
    assert z1["undersupply_hours"] == 0
    assert z1["max_overshoot_c"] == 0.0
    assert z1["max_undershoot_c"] == 0.0
    assert z1["first_violation_h"] is None
    assert z1["last_violation_h"] is None

    total = summary["total"]
    assert total["total_hours"] == 9
    assert total["oversupply_hours"] == 2
    assert total["undersupply_hours"] == 1
    assert total["in_band_ratio"] == pytest.approx(6 / 9)  # 目标区间命中率
    assert total["max_overshoot_c"] == 2.0
    assert total["max_undershoot_c"] == 1.0


def test_zone_summary_skips_empty_series() -> None:
    """空分区序列不产生 per-zone 条目（与 validate._summarize_comfort 一致）。"""
    summary = zone_summary({"z0": [], "z1": [20.0]})
    assert "z0" not in summary["zones"]
    assert summary["zones"]["z1"]["oversupply_hours"] == 0
    assert summary["total"]["total_hours"] == 1


def test_zone_summary_empty_all() -> None:
    """全空输入 → 全零汇总。"""
    summary = zone_summary({})
    assert summary["zones"] == {}
    assert summary["total"]["total_hours"] == 0
    assert summary["total"]["in_band_ratio"] == 1.0
