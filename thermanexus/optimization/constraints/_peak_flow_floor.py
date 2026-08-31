"""峰值日全季流量下限（I-1 治本，spec 2026-08-11）——w_p 定径下限注入。

``solve_investment`` 第 ③ 步把全季峰值日流量（峰值日辅助 LP 提取的逐管
q⁺+q⁻ 峰值）注入 ``peak_flow_param[p]``，本工厂追加::

    w_p[p] >= peak_flow_param[p]      ∀p

与 ``_pipe_flow`` 的 ``w_p ≥ q⁺+q⁻`` 同式并存（max 语义）；无参数注入
（旧调用方/测试）零影响。组件名避开 ``_pipe_flow.py:141`` 已占用的
``pipe_peak_flow``。

激活契约（调用方责任，无机制强制）:
    ① ``build_investment_model`` 返回后 attach ``peak_flow_param``——
       标准构建路径（``_build_base_model`` → dispatch）先于任何参数
       存在即执行本工厂，此时无参 → no-op；
    ② 随后经 ``CONSTRAINT_REGISTRY["peak_flow_floor"](model, config,
       model_input)`` 重新 dispatch 本工厂**恰好一次**；
    ③ 非幂等——重复 dispatch 会触发 Pyomo DuplicateComponent
       （``peak_flow_floor_constr`` 组件重名）。
"""

from __future__ import annotations

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("peak_flow_floor")
def add_peak_flow_floor(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    """w_p[p] ≥ peak_flow_param[p]；无 param 或无 w_p → no-op。

    参数经模型属性注入（``model.peak_flow_param``，按 P 索引）——工厂不在
    自身创建 Param，避免给未注入路径（旧调用方/测试）引入默认值。无
    ``w_p``（手工模型）或无 ``peak_flow_param``（未注入）或 P 空（单 zone
    退化）时零影响，向后兼容。
    """
    if not hasattr(model, "w_p"):
        return  # P 空 / pipe_flow 未激活（单 zone 退化）
    if not hasattr(model, "peak_flow_param"):
        return  # 未注入（向后兼容）
    if len(model.P) == 0:
        return

    def _floor_rule(m: pyo.ConcreteModel, p: int) -> object:
        # 管径容量 ≥ 峰值日流量下限（治本 I-1：避免按典型日定径导致全季峰值日输送能力不足）。
        return m.w_p[p] >= m.peak_flow_param[p]

    model.peak_flow_floor_constr = pyo.Constraint(
        model.P, rule=_floor_rule
    )
