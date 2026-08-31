"""溴化锂机组制冷段时段门控（层 2 第二批，批次 0.1.41）。

溴化锂吸收制冷机组（``absorption_chiller``）在 LP 中是普通源技术——
若不加时段限制，fuel_cost=0（余热驱动简化）的零燃料属性会让 LP 把它当
"免费锅炉"在供热季出力（冬季采暖排挤燃气锅炉，语义错误）。本工厂按
``ModelInput.cooling_mask``（1 = 制冷段时间步）把溴化锂出力门控到制冷段：

    x_out[t, absorption_chiller, z] <= cooling_mask[t] * capacity

语义（plan 2026-08-09-lithium-bromide-investment.md 语义 4 "约束"分支）：
- 溴化锂机组只在制冷段出力（供热季不出力）——制冷需求只存在于制冷段，
  机组容量由制冷段峰值需求驱动（COP 已含需求侧折算，1:1 满足）。
- 门控容量项复用 ``x_capacity``（投资 LP 内其默认 1e9——门控只负责时段
  归零，容量绑定由 capacity_limit 重建到 x_new 完成；运行 LP 内
  x_capacity 即投资解容量，门控 = 精确的时段出力上界）。

激活条件：``cooling_mask`` 注入且源集含 ``absorption_chiller``——
旧场景/调用方（mask=None）零影响（向后兼容）。

**对称门控（2026-08-15）**：非溴化锂源制冷段出力 0（供热段自由）——
集中供冷口径（制冷段热需求由溴化锂独立承担）；sim 冷却通道只认
absorption_chiller 的 setpoint，其他源分派在 sim 中无处消费（丢源偏热）。
"""

from __future__ import annotations

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register

# 时段门控的源技术——溴化锂吸收制冷机组（余热驱动，仅制冷段出力）。
_COOLING_GATE_SOURCES: frozenset[str] = frozenset({"absorption_chiller"})


@register("cooling_gate")
def add_cooling_gate(
    model: pyo.ConcreteModel, config: Config, model_input: ModelInput
) -> None:
    """溴化锂机组出力仅限制冷段时间步（供热季不出力）。

    Parameters
    ----------
    model : pyo.ConcreteModel
        基础模型（投资 LP 与运行 LP 共用）。
    config : Config
        场景配置（门控不依赖——仅用于签名一致）。
    model_input : ModelInput
        含 ``cooling_mask`` [T]（1 = 制冷段）时激活门控。
    """
    mask = getattr(model_input, "cooling_mask", None)
    if mask is None:
        return
    gated = [i for i in model.I if i in _COOLING_GATE_SOURCES]
    if not gated:
        return
    if len(mask) < len(model.T):
        raise ValueError(
            f"cooling_mask 长度 {len(mask)} < 时间步数 {len(model.T)}"
        )

    # 必须挂载到模型（model.<name> = ...）——局部变量不参与构造，规则求值时
    # IndexedParam 未构造 → "component has not been constructed"。
    model.cooling_mask_param = pyo.Param(
        model.T,
        # 按位置对齐（enumerate(model.T)）：MPC 切片保留全局时间步（48..95），
        # mask 按 0..47 位置索引——与 _comfort.py 同构（2026-08-10 修复）。
        initialize={t: float(mask[ti]) for ti, t in enumerate(model.T)},
        within=pyo.Binary,
    )

    def _gate_rule(
        m: pyo.ConcreteModel, t: object, i: object, z: object
    ) -> object:
        if i in gated:
            # 溴化锂：仅制冷段出力（供热季 0——免费源不排挤锅炉）。
            return m.x_out[t, i, z] <= m.cooling_mask_param[t] * m.x_capacity[i, z]
        # 2026-08-15 对称门控：非溴化锂源制冷段出力 0（供热段自由）。
        # 根因：制冷段需求（网络侧热需求——驱动溴化锂）在 LP 中允许任何
        # 源供给（C2 平衡），但 sim 的冷却通道只认 absorption_chiller 的
        # setpoint（engine chiller_cooling_by_zone）——电锅炉等源的分派在
        # sim 中无处消费 → 分派丢失 → sim 偏热（b1 收官全链实测 avg
        # 28.7 超带上界）。集中供冷口径：制冷段热需求由溴化锂独立承担。
        return (
            m.x_out[t, i, z]
            <= (1.0 - m.cooling_mask_param[t]) * m.x_capacity[i, z]
        )

    model.cooling_gate = pyo.Constraint(
        model.T, model.I, model.Z, rule=_gate_rule
    )

    # 记录被门控的源技术——投资 LP 的峰值容量兜底（C1b peak_demand /
    # peak_demand_high_grade 重建）须把它们排除出容量求和：门控源在供热季
    # 出力为 0，其容量不能兑付供热峰值（否则 LP 会买"幻影容量"填峰值
    # 缺口——x_new[chiller] > 0 但冬季零出力的伪投资，实测 0.1.41 复现）。
    model._cooling_gated_sources = frozenset(gated)
