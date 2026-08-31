"""orchestration.api.routes.diagnostics._extract_source_output — 热源输出提取纯函数测试。

覆盖路由文件 diagnostics.py 中未被端点集成测试触达的纯函数分支：
- 模型缺少 x_out 属性 → 早退出返回空 dict
- 跨 timestep × zone 累加
- 近零过滤（total <= 1e-6 的来源被剔除）
- 多源场景下仅活跃源出现
"""

from __future__ import annotations

import pyomo.environ as pyo
import pytest

from orchestration.api.routes.diagnostics import _extract_source_output


def _make_model(
    sources: tuple[str, ...] = ("s1",),
    zones: tuple[str, ...] = ("z1",),
    n_t: int = 3,
    outputs: dict[tuple[int, str, str], float] | None = None,
    *,
    with_x_out: bool = True,
) -> pyo.ConcreteModel:
    """构建仅含 I/Z/T (与可选 x_out) 的最小 ConcreteModel。"""
    m = pyo.ConcreteModel()
    m.I = pyo.Set(initialize=list(sources))
    m.Z = pyo.Set(initialize=list(zones))
    m.T = pyo.Set(initialize=list(range(n_t)))
    if with_x_out:
        m.x_out = pyo.Var(m.T, m.I, m.Z, initialize=0.0)
        if outputs:
            for (t, i, z), val in outputs.items():
                m.x_out[t, i, z].set_value(val)
    return m


def test_extract_source_output_no_x_out_attribute() -> None:
    """模型缺少 x_out 属性 → 早退出返回空 dict。"""
    m = _make_model(with_x_out=False)
    assert _extract_source_output(m) == {}


def test_extract_source_output_sums_across_t_z() -> None:
    """跨 T×Z 累加：1 源 2 区 3 步，z1=1.0、z2=2.0 → 总计 9.0。"""
    outputs = {}
    for t in range(3):
        outputs[(t, "s1", "z1")] = 1.0
        outputs[(t, "s1", "z2")] = 2.0
    m = _make_model(
        sources=("s1",), zones=("z1", "z2"), n_t=3, outputs=outputs,
    )
    result = _extract_source_output(m)
    assert result == {"s1": pytest.approx(9.0)}


def test_extract_source_output_filters_near_zero() -> None:
    """全零源 total=0 <= 1e-6 → 被过滤，key 不出现。"""
    m = _make_model(sources=("s1",), zones=("z1",), n_t=3)
    result = _extract_source_output(m)
    assert "s1" not in result
    assert result == {}


def test_extract_source_output_multiple_sources() -> None:
    """多源场景：s1 有输出、s2 全零 → 仅 s1 出现。"""
    outputs = {(t, "s1", "z1"): 5.0 for t in range(3)}
    m = _make_model(
        sources=("s1", "s2"), zones=("z1",), n_t=3, outputs=outputs,
    )
    result = _extract_source_output(m)
    assert "s1" in result
    assert result["s1"] == pytest.approx(15.0)
    assert "s2" not in result
