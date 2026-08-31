"""经济比摩阻选径纯函数单元测试（backlog #4）。

覆盖 ``size_pipe_diameter_mm``：
- 已知 Q/ΔT → 期望 DN（锚点表，K=0.5 mm、ρ=975 kg/m³、γ=0.4e-6 m²/s、c=4186）
- 小负荷取最小 DN；大负荷 clamp 到 DN1600 并显式告警
- 双指标（DN≥400 → v≤3.5 m/s；DN<400 → R≤300 Pa/m）恒不违反
- R 随 DN 增大单调下降（结构性质）
- 温度制度参数化：ΔT 大 → 管径不大于 ΔT 小
- 非法输入（Q≤0、ΔT≤0）显式 ValueError
"""

from __future__ import annotations

import math

import pytest

from thermanexus.forge.pipe_diameter import (
    CHINESE_DN_MM,
    size_pipe_diameter_mm,
)

# 与实现一致的物理常数（测试断言用——公式同书 04 章，选径结果锚点
# 由独立计算给出，此处仅用于双指标不等式的重算）
_RHO = 975.0
_GAMMA = 0.4e-6
_K_MM = 0.5
_CP = 4186.0


def _hydraulic(design_load_mw: float, d_mm: float, delta_t: float) -> tuple[float, float]:
    """重算 (v, R)——与书 04 章公式一致，供双指标断言使用。"""
    g = design_load_mw * 1e6 / (_CP * delta_t)
    d_m = d_mm / 1000.0
    v = 4.0 * g / (math.pi * _RHO * d_m * d_m)
    re = v * d_m / _GAMMA
    lam = 0.11 * (_K_MM / 1000.0 / d_m + 68.0 / re) ** 0.25
    r = lam / d_m * _RHO * v * v / 2.0
    return v, r


def test_known_load_maps_to_expected_dn() -> None:
    """锚点表（ΔT=30）：已知段负荷 → 期望标准 DN。"""
    # 锚点由独立数值计算给出（见实现 docstring 的公式与物性）
    assert size_pipe_diameter_mm(0.5, 75, 45) == 100.0
    assert size_pipe_diameter_mm(1.0, 75, 45) == 125.0
    assert size_pipe_diameter_mm(10.0, 75, 45) == 300.0
    assert size_pipe_diameter_mm(40.0, 75, 45) == 500.0
    assert size_pipe_diameter_mm(100.0, 75, 45) == 700.0
    assert size_pipe_diameter_mm(200.0, 75, 45) == 900.0


def test_small_load_takes_smallest_dn() -> None:
    """小负荷：最小 DN 即满足经济比摩阻上限。"""
    assert size_pipe_diameter_mm(0.05, 75, 45) == 100.0
    assert size_pipe_diameter_mm(0.01, 75, 45) == 100.0


def test_dual_index_never_violated_across_load_range() -> None:
    """双指标校核（§9.6）：任意负荷下选径结果恒满足。"""
    for q in (0.1, 1.0, 20.0, 40.0, 100.0, 300.0, 600.0, 800.0):
        d_mm = size_pipe_diameter_mm(q, 75, 45)
        v, r = _hydraulic(q, d_mm, 30.0)
        if d_mm >= 400.0:
            assert v <= 3.5, f"Q={q} DN{d_mm}: v={v:.2f} > 3.5"
        else:
            assert r <= 300.0, f"Q={q} DN{d_mm}: R={r:.1f} > 300"


def test_dual_index_kept_when_velocity_bound_active() -> None:
    """DN≥400 且 v>3.5 时向上取更大 DN——输出 v 恒 ≤3.5（校核冗余保护）。"""
    for q in (100.0, 200.0, 400.0, 800.0):
        d_mm = size_pipe_diameter_mm(q, 75, 45)
        v, _ = _hydraulic(q, d_mm, 30.0)
        assert v <= 3.5


def test_friction_monotonic_decreasing_with_dn() -> None:
    """结构性质：固定负荷下比摩阻 R 随 DN 增大严格递减（选径基础）。"""
    q = 100.0
    rs = [_hydraulic(q, d, 30.0)[1] for d in CHINESE_DN_MM]
    assert all(rs[i] > rs[i + 1] for i in range(len(rs) - 1))


def test_delta_t_larger_gives_smaller_or_equal_dn() -> None:
    """ΔT 大（供回水温差大）→ 同 Q 所需流量小 → 管径不大于 ΔT 小。"""
    for q in (1.0, 10.0, 100.0, 300.0):
        dn_30 = size_pipe_diameter_mm(q, 75, 45)
        dn_20 = size_pipe_diameter_mm(q, 75, 55)
        assert dn_30 <= dn_20, f"Q={q}: DN(ΔT30)={dn_30} > DN(ΔT20)={dn_20}"


def test_large_load_clamps_to_dn1600_with_warning(caplog: pytest.LogCaptureFixture) -> None:
    """全 DN 序列（至 1600）无解 → clamp 到 DN1600 并显式告警（不静默）。"""
    with caplog.at_level("WARNING"):
        result = size_pipe_diameter_mm(6000.0, 75, 45)
    assert result == 1600.0
    assert caplog.records, "clamp 路径必须产生显式 warning"


def test_invalid_temperature_delta_raises() -> None:
    """ΔT≤0 无物理意义 → 显式 ValueError（不静默）。"""
    with pytest.raises(ValueError, match="temperature"):
        size_pipe_diameter_mm(10.0, 45, 45)
    with pytest.raises(ValueError, match="temperature"):
        size_pipe_diameter_mm(10.0, 40, 45)


def test_nonpositive_load_raises() -> None:
    """Q≤0 无物理意义 → 显式 ValueError（不静默）。"""
    with pytest.raises(ValueError, match="load"):
        size_pipe_diameter_mm(0.0, 75, 45)
    with pytest.raises(ValueError, match="load"):
        size_pipe_diameter_mm(-5.0, 75, 45)


def test_dn_sequence_covers_1600() -> None:
    """DN 序列扩展至 1600（附录 9-1），且为升序标准序列。"""
    assert CHINESE_DN_MM[0] == 100.0
    assert CHINESE_DN_MM[-1] == 1600.0
    assert tuple(sorted(CHINESE_DN_MM)) == CHINESE_DN_MM
    assert len(CHINESE_DN_MM) == 18


def test_nan_load_raises() -> None:
    """NaN 负荷不得绕过守卫（NaN<=0 为 False）：显式 ValueError，而非静默 1600。"""
    with pytest.raises(ValueError, match="load"):
        size_pipe_diameter_mm(float("nan"), 75, 45)


def test_nan_temperature_delta_raises() -> None:
    """NaN 供回水温度不得绕过守卫：显式 ValueError，而非静默 1600。"""
    with pytest.raises(ValueError, match="temperature"):
        size_pipe_diameter_mm(10.0, float("nan"), 45)
    with pytest.raises(ValueError, match="temperature"):
        size_pipe_diameter_mm(10.0, 75, float("nan"))
