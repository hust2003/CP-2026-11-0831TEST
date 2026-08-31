"""C14——温度梯级利用（cascade）约束。

实现胡景童演讲核心概念——"100 度能用一次，50 度就用不了一次"：

- 高品位热源（T_max >= 90 °C）先供高温需求（>= 90 °C），
  其余热（降温至 55–60 °C）再供低温需求（<= 60 °C）。
- 中/低品位热源（T_max < 90 °C）只能供低温需求。

引入辅助变量 ``x_high_grade[t,i,z]``——热源 *i* 供给高温需求的出力份额
（仅高品位热源非零）。三路约束：

  1'. ``sum_{high} x_high_grade[t,i,z] + transfers_in[t,z] >= demand_high_grade[t,z]``
      高温需求由高品位热源 + 跨区管网进口共同满足。
  2.  ``x_high_grade[t,i,z] <= x_out[t,i,z]``
      高温份额不超过热源总出力。
  3'. ``sum_{medium/low} x_out + sum_{high} (x_out - x_high_grade)
       + transfers_in[t,z] >= demand_low_grade[t,z]``
      低温需求由中/低品位热源 + 高品位余热 + 跨区进口共同满足。

跨区传输项（8/4 P1 调查修复 → S1 T2 显式管段流平移）
------------------------------------------------------
原 (1)(3) 只允许 zone 内高品位热源满足高温需求。与 C2 热平衡等式
``sum_i x_out + inflow - outflow = demand`` 联立（inflow 为到站净热、
outflow 为出发毛热 + 管损，均只按实际管段 ``m.P`` 求和）：

- (3) + C2 -> ``sum_high x_high_grade <= demand_high + outflow - inflow``
- (1)      -> ``sum_high x_high_grade >= demand_high``

任一净进口区（inflow > outflow）上下界交叉（下界 demand_high
大于上界 demand_high - net_import）-> 不可行。根因：进口热以管网设计
供水温度输送，本可服务高温需求，却被 C14 忽略。

修复：在 (1') 与 (3') 左侧加入 ``transfers_in[t,z]``。S1 T2 后流变量
只存在于管段索引 P 上（``q_plus``/``q_minus``，无全 Z×Z 自由变量），
按到达方向求和即与 C2 同口径（旧版需手工限定 ``m.P`` 以防止非管段对
"传送"；新变量层结构上不可能）。一致性窗口（无管损时即规格窗口）：

- (3') + C2 -> ``sum_high x_high_grade <= demand_high + outflow + loss``
  （``loss = gross_in - delivered_in >= 0``，只使上界更松）
- (1')      -> ``sum_high x_high_grade >= demand_high - gross_in``

窗口 ``[demand_high - gross_in, demand_high + gross_out + loss]`` 恒非空
（传输量皆非负）——内部无矛盾；可行域只扩大，既有最优解保持可行。
传输项仅在 ``hasattr(model, "q_plus")`` 且 ``m.P`` 非空时注入；
否则约束表达式与旧版一致（空和即 0，数值上逐位相同）。

当 ``demand_high_grade`` / ``demand_low_grade`` 未注入（None）时自动跳过。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("cascade")
def add_cascade_constraints(
    model: pyo.ConcreteModel, config: Config, model_input: ModelInput
) -> None:
    # Gate: requires both grade-demand split and source temperature grades.
    if not hasattr(model, "demand_high_grade"):
        return
    if not hasattr(model, "source_t_max"):
        return

    # 高品位热源门槛温度 [°C]。T_max >= 此值视为可供给高温需求。
    # 从 config 读取，缺失时 fallback 到历史硬编码值 90.0。
    threshold = 90.0
    if config is not None:
        threshold = float(getattr(config, "cascade_high_temp_threshold", 90.0))

    # Classify sources by their maximum supply temperature.
    high_grade_sources = [
        i
        for i in model.I
        if pyo.value(model.source_t_max[i]) >= threshold
    ]
    # If no high-grade source exists, there is nothing to cascade — skip.
    if not high_grade_sources:
        return

    medium_low_grade_sources = [
        i for i in model.I if i not in high_grade_sources
    ]

    # Auxiliary variable: portion of source i's output serving high-temp demand.
    # Bounded above by x_out via constraint (2); the upper bound is expressed as
    # a constraint rather than a Var bound because Pyomo bounds cannot depend on
    # another variable.
    model.x_high_grade = pyo.Var(
        model.T, model.I, model.Z, domain=pyo.NonNegativeReals
    )

    # Fix x_high_grade to zero for medium/low-grade sources (they cannot serve
    # high-temp demand).  This keeps the variable sparse and avoids leaving
    # unconstrained non-negative variables.
    for i in medium_low_grade_sources:
        for t in model.T:
            for z in model.Z:
                model.x_high_grade[t, i, z].fix(0.0)

    # Cross-zone pipe inflow (8/4 P1 fix): imported heat travels at the
    # network design supply temperature, so it can serve high-grade demand.
    # S1 T2 显式管段流：逐管索引 P 求和，到达方向计毛流量（spec §3.2）——
    #   transfers_in[t,z] = Σ_{p: dst(p)=z} q⁺_p,t + Σ_{p: src(p)=z} q⁻_p,t
    # 流变量只存在于管段上（无全 Z×Z 自由变量），传送语义与 C2 节点平衡
    # 同口径。P 空时约束表达式与旧版一致（空和即 0）。
    _has_pipe_transfer = (
        hasattr(model, "q_plus") and hasattr(model, "P") and len(model.P) > 0
    )

    # NOTE: transfers_in 是毛流量（未扣管损、未折换热站损）——见模块
    # docstring；与 C2 的出发端口径一致（管损单扣在 src 端）。
    def _transfers_in(
        m: pyo.ConcreteModel, t: object, z: object
    ) -> object:
        if not _has_pipe_transfer:
            return 0.0
        terms = []
        for p in m.P:
            pipe = m._pipe_defs[p]
            if pipe.to_zone == z:
                terms.append(m.q_plus[t, p])
            if pipe.from_zone == z:
                terms.append(m.q_minus[t, p])
        return sum(terms) if terms else 0.0

    # Constraint (1'): high-temp demand is met by high-grade sources plus
    # cross-zone imports (imports relieve the local high-grade requirement).
    def _high_balance(m: pyo.ConcreteModel, t: object, z: object) -> object:
        return (
            sum(m.x_high_grade[t, i, z] for i in high_grade_sources)
            + _transfers_in(m, t, z)
            >= m.demand_high_grade[t, z]
        )

    model.cascade_high_balance = pyo.Constraint(
        model.T, model.Z, rule=_high_balance
    )

    # Constraint (2): high-grade allocation cannot exceed total output.
    def _high_cap(m: pyo.ConcreteModel, t: object, i: object, z: object) -> object:
        return m.x_high_grade[t, i, z] <= m.x_out[t, i, z]

    model.cascade_high_cap = pyo.Constraint(
        model.T, high_grade_sources, model.Z, rule=_high_cap
    )

    # Constraint (3'): low-temp demand is met by medium/low-grade sources
    # plus the residual (waste heat) of high-grade sources plus imports.
    def _low_balance(m: pyo.ConcreteModel, t: object, z: object) -> object:
        low_supply = sum(m.x_out[t, i, z] for i in medium_low_grade_sources)
        high_residual = sum(
            m.x_out[t, i, z] - m.x_high_grade[t, i, z]
            for i in high_grade_sources
        )
        return (
            low_supply + high_residual + _transfers_in(m, t, z)
            >= m.demand_low_grade[t, z]
        )

    model.cascade_low_balance = pyo.Constraint(
        model.T, model.Z, rule=_low_balance
    )
