"""orchestration.api.routes.validate — 纯辅助函数单元测试（零 LP、零场景）。

覆盖 5 个纯辅助函数（``_build_oversupply_check`` /
``_synthesize_sim_dispatch`` / ``_synthesize_indoor_temps`` /
``_summarize_comfort`` / ``_winter_medoid_window_start``），确定性输入
（固定 rng seed），快速可复现——不计入求解器时间。
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from orchestration.api.routes.validate import (
    _build_oversupply_check,
    _summarize_comfort,
    _synthesize_indoor_temps,
    _synthesize_sim_dispatch,
    _winter_medoid_window_start,
)


def test_summarize_comfort_counts_violations() -> None:
    """违例计数 / 超调 / 极值 / 总时长（含空序列跳过语义）。"""
    out = _summarize_comfort({"z1": [17.0, 21.0, 25.0]}, t_min=18.0, t_max=22.0)
    assert out["total_hours"] == 3
    assert out["violation_hours"] == 2  # 17.0 低 + 25.0 高
    assert out["max_overshoot_c"] == pytest.approx(3.0)  # max(18-17, 25-22)
    assert out["zones"]["z1"]["min_temp"] == 17.0
    assert out["zones"]["z1"]["max_temp"] == 25.0
    assert out["zones"]["z1"]["violation_hours"] == 2

    empty = _summarize_comfort({"z1": []}, t_min=18.0, t_max=22.0)
    assert empty["total_hours"] == 0
    assert empty["violation_hours"] == 0
    assert empty["zones"] == {}  # 空序列不写入 zones


def test_synthesize_sim_dispatch_noisy_nonnegative() -> None:
    """加噪非负 + 零噪声恒等 + 大幅负噪声裁剪路径。"""
    rng = np.random.default_rng(42)
    noisy = _synthesize_sim_dispatch({"s1": 10.0}, rng, noise_std=0.05)
    assert "s1" in noisy
    assert noisy["s1"] >= 0.0

    exact = _synthesize_sim_dispatch({"s1": 10.0}, rng, noise_std=0.0)
    assert exact["s1"] == pytest.approx(10.0)

    # 大幅负噪声（val=0.001 * (1 + huge_negative) < 0）→ 裁剪到 0
    clipped = _synthesize_sim_dispatch({"s1": 0.001}, rng, noise_std=2.0)
    assert clipped["s1"] >= 0.0


def test_synthesize_indoor_temps_saturation() -> None:
    """供需平衡 ≈ setpoint；供>>需 ↑；供<<需 ↓；缺省 zone 参与语义。"""
    rng = np.random.default_rng(42)
    balanced = _synthesize_indoor_temps(
        {"z1": 5.0}, {"z1": 5.0}, ["z1"], setpoint=20.0, rng=rng,
    )
    assert balanced["z1"] == pytest.approx(20.0, abs=1.0)

    hot = _synthesize_indoor_temps(
        {"z1": 10.0}, {"z1": 1.0}, ["z1"], setpoint=20.0, rng=rng,
    )
    assert hot["z1"] > 20.0  # imbalance=+9 → drift≈+2

    cold = _synthesize_indoor_temps(
        {"z1": 1.0}, {"z1": 10.0}, ["z1"], setpoint=20.0, rng=rng,
    )
    assert cold["z1"] < 20.0  # imbalance≈-0.9 → drift<0

    # z2 无数据 → supply=demand=0 → scale=max(0,1e-3)=1e-3, imbalance=0
    partial = _synthesize_indoor_temps(
        {"z1": 5.0}, {"z1": 5.0}, ["z1", "z2"], setpoint=20.0, rng=rng,
    )
    assert "z2" in partial
    assert partial["z2"] == pytest.approx(20.0, abs=1.0)


def test_build_oversupply_check_none_when_no_hourly() -> None:
    """无 hourly → None；带内 → False；远超带上沿 → True + oversupply_hours>0。"""
    assert _build_oversupply_check([]) is None

    in_band = _build_oversupply_check(
        [{"indoor_temp": {"z1": 21.0}}],
        t_upper=24.0, t_lower=18.0, threshold=0.1,
    )
    assert isinstance(in_band, dict)
    assert in_band["exceeds_threshold"] is False

    way_over = _build_oversupply_check(
        [{"indoor_temp": {"z1": 30.0}}],
        t_upper=24.0, t_lower=18.0, threshold=0.1,
    )
    assert way_over["exceeds_threshold"] is True
    assert way_over["oversupply_hours"] > 0


def test_winter_medoid_window_start() -> None:
    """None → 0；取平均 T_out 最低的 medoid 日 × 24。"""
    assert _winter_medoid_window_start(None, weather=SimpleNamespace(T_out=np.zeros(24))) == 0

    # 3 天：day0=5°C, day1=10°C, day2=0°C（最冷）
    weather = SimpleNamespace(T_out=np.array([5.0] * 24 + [10.0] * 24 + [0.0] * 24))
    start = _winter_medoid_window_start(([2, 0, 1], [1.0, 1.0, 1.0]), weather)
    assert start == 2 * 24
