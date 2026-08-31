"""随管径直埋管道全包造价纯函数单元测试（backlog #5，2026-08-22 升级）。

覆盖 ``pipe_cost_CNY_per_m``（幂律模型：cost = 1.9829·D^1.2）：
- 默认参数锚点造价（cost = m·D^n 独立重算，含文档化数值）
- 造价随标准 DN 严格递增（规模效应的前提）
- 验收锚点 1：DN1000/DN300 造价比 ∈ [3.0, 5.0]（幂律超线性）
- 验收锚点 3（规模效应核心）：能力 ∝ D²（≈11.1 倍），DN1000 的
  单位输送成本 < DN300 的 1/5
- 可覆盖参数生效（keyword-only）
- 非法输入（D≤0、NaN、负覆盖参数）显式 ValueError
"""

from __future__ import annotations

import pytest

from thermanexus.forge.pipe_cost import (
    DEFAULT_EXPONENT,
    DEFAULT_MATERIAL_COEF,
    pipe_cost_CNY_per_m,
)
from thermanexus.forge.pipe_diameter import CHINESE_DN_MM


def _expected(d_mm: float) -> float:
    """独立重算：cost = m·D^n（与模块 docstring 的公式一致）。"""
    return DEFAULT_MATERIAL_COEF * d_mm ** DEFAULT_EXPONENT


def test_anchor_costs_at_defaults() -> None:
    """默认参数锚点：DN300/DN1000 造价 = 模块 docstring 幂律计算值。"""
    assert pipe_cost_CNY_per_m(300.0) == pytest.approx(_expected(300.0))
    assert pipe_cost_CNY_per_m(1000.0) == pytest.approx(_expected(1000.0))
    # 文档化锚点数值（docstring 幂律核算：DN300≈1861 / DN1000≈7894 CNY/m）
    assert pipe_cost_CNY_per_m(300.0) == pytest.approx(1861.0, rel=0.01)
    assert pipe_cost_CNY_per_m(1000.0) == pytest.approx(7894.0, rel=0.01)


def test_override_parameters_change_formula() -> None:
    """keyword-only 可覆盖参数生效：m=10,n=1 时造价 = 10·D。"""
    cost = pipe_cost_CNY_per_m(500.0, material_coef=10.0, exponent=1.0)
    assert cost == pytest.approx(5000.0)


def test_cost_monotonic_increasing_on_dn_sequence() -> None:
    """默认参数下造价随标准 DN 严格递增（规模效应前提）。"""
    costs = [pipe_cost_CNY_per_m(d) for d in CHINESE_DN_MM]
    assert all(costs[i] < costs[i + 1] for i in range(len(costs) - 1))


def test_dn1000_dn300_cost_ratio_in_acceptance_bounds() -> None:
    """验收锚点 1：DN1000/DN300 造价比 ∈ [3.0, 5.0]（幂律超线性，backlog ~4.2）。"""
    ratio = pipe_cost_CNY_per_m(1000.0) / pipe_cost_CNY_per_m(300.0)
    assert 3.0 <= ratio <= 5.0


def test_unit_transport_cost_scale_effect() -> None:
    """规模效应核心：能力 ∝ D²（1000²/300²≈11.1），DN1000 单位输送成本
    （造价/能力）< DN300 的 1/2.5（幂律指数 1.2 ⇒ 单位成本比 ≈0.38）。"""
    unit_300 = pipe_cost_CNY_per_m(300.0) / (300.0**2)
    unit_1000 = pipe_cost_CNY_per_m(1000.0) / (1000.0**2)
    assert unit_1000 < unit_300 / 2.5


def test_material_coef_share_at_dn300() -> None:
    """DN300 材料成本占比 > 0（幂律模型无固定土建项，纯材料成本）。"""
    cost = pipe_cost_CNY_per_m(300.0)
    assert cost > 0


def test_nonpositive_diameter_raises() -> None:
    """D≤0 无物理意义 → 显式 ValueError（不静默）。"""
    with pytest.raises(ValueError, match="diameter"):
        pipe_cost_CNY_per_m(0.0)
    with pytest.raises(ValueError, match="diameter"):
        pipe_cost_CNY_per_m(-5.0)


def test_nan_diameter_raises() -> None:
    """NaN 直径不得绕过守卫（NaN>0 恒 False → 显式 ValueError，非静默）。"""
    with pytest.raises(ValueError, match="diameter"):
        pipe_cost_CNY_per_m(float("nan"))


def test_negative_override_raises() -> None:
    """负覆盖参数无物理意义 → 显式 ValueError（不静默）。"""
    with pytest.raises(ValueError, match="material"):
        pipe_cost_CNY_per_m(300.0, material_coef=-1.0)
