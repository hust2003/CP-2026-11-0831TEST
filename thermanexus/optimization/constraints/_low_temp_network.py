"""C19——4GDH 低温二次网约束（产消者注入 + 低温旁通，algorithm/22）。

激活条件：``config.low_temp_network`` 存在且 ``enabled=True``。
未激活时整个工厂 no-op——LP 与现状逐位一致（向后兼容，验收 A1）。

新变量（运行层，不进入投资决策，algorithm/22 §3.1）：

- ``x_prosumer_inject[t,z]`` ∈ ℝ+  ——产消者向低温二次网注入的热量 [MW]。
- ``x_bypass_low[t,i,z]`` ∈ ℝ+  ——热源 i 旁通一次网、直供低温网的出力份额 [MW]。
- ``q_hx[t,z]`` ∈ ℝ+  ——一次网经换热站传入低温网的热量 [MW]（非独立变量，
  由 C2' 与 C19a 联立确定，此处作为显式松弛变量供约束引用）。

约束（algorithm/22 §4）：

- C19a ``q_hx + x_prosumer_inject + Σ_i x_bypass_low = D_low`` ——低温网能量平衡。
- C19b ``x_prosumer_inject[t,z] ≤ P_prosumer[t,z]`` ——产消者注入容量。
- C19c ``x_bypass_low[t,i,z] ≤ eligible_i · x_out[t,i,z]`` ——旁通容量 + 资格。

C2' 修正（algorithm/22 §4.4）：在 C2 节点平衡 LHS 添加 ``x_prosumer_inject``，
经 ``_thermal_balance.py`` 的 ``hasattr(m, "x_prosumer_inject")`` 门控注入
（与 ``capture_heat`` / ``capture_recovered_heat`` 同模式）。本工厂必须
先于 ``thermal_balance`` 在调度列表中运行，使变量在规则求值前存在。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("low_temp_network")
def add_low_temp_network_constraints(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    # 激活门控——_base_model 在 config.low_temp_network.enabled 时注入该标志
    # （design doc §6.2）。未注入 → no-op（向后兼容）。
    if not hasattr(model, "_low_temp_network_active"):
        return

    # 低温网配置（带默认值，便于工厂独立测试）。
    # 变量名保留 _C 后缀（温度量纲标记）——ruff N806 豁免。
    bypass_threshold_c = 45.0  # noqa: N806
    f_high = 0.2
    if config is not None:
        lt_cfg = getattr(config, "low_temp_network", None)
        if lt_cfg is not None:
            bypass_threshold_c = float(  # noqa: N806
                getattr(lt_cfg, "bypass_threshold_C", 45.0)
            )

    # 预计算参数（design doc §6.2 由 _base_model 注入）。
    # 未注入时提供回退，使工厂可在独立测试中运行。
    has_low_temp_demand = hasattr(model, "_low_temp_demand")
    has_prosumer_potential = hasattr(model, "_prosumer_potential")
    has_bypass_eligible = hasattr(model, "_source_bypass_eligible")

    # 旁通资格判定（回退：从 source_t_max inline 计算，同 _cascade.py 模式）。
    if has_bypass_eligible:
        eligible = {
            i: float(pyo.value(model._source_bypass_eligible[i]))
            for i in model.I
        }
    else:
        eligible = {}
        for i in model.I:
            t_max = pyo.value(model.source_t_max[i])
            eligible[i] = 1.0 if t_max < bypass_threshold_c else 0.0

    # 创建产消者注入变量（zone 级聚合，design doc §3.1 式 3）。
    model.x_prosumer_inject = pyo.Var(
        model.T, model.Z, domain=pyo.NonNegativeReals
    )

    # 创建旁通变量（design doc §3.1 式 4）。
    model.x_bypass_low = pyo.Var(
        model.T, model.I, model.Z, domain=pyo.NonNegativeReals
    )

    # 非资格源旁通量固定为 0（sparsity + 语义保证，同 _cascade.py）。
    for i in model.I:
        if eligible.get(i, 0.0) == 0.0:
            for t in model.T:
                for z in model.Z:
                    model.x_bypass_low[t, i, z].fix(0.0)

    # C2' 修正：向 thermal_balance LHS 添加 x_prosumer_inject（design doc §9.3）。
    _reconstruct_thermal_balance(model)

    # C19b: 产消者注入容量（design doc 式 6）。
    # 使用显式 ``expr <= 0`` 形式——Pyomo 对 Param-RHS 约束 ``x <= param``
    # 存储为 ``body=x, upper=param``（而非 ``body=x-param, upper=0``），
    # 与 _cascade.py 的 ``eligible * x_out`` 表达式 RHS 形式保持一致。
    def _prosumer_cap_rule(
        m: pyo.ConcreteModel, t: object, z: object
    ) -> object:
        if has_prosumer_potential:
            return (
                m.x_prosumer_inject[t, z] - m._prosumer_potential[t, z] <= 0
            )
        # 无产消者潜力 → 注入量上界为 0（保守回退）。
        return m.x_prosumer_inject[t, z] <= 0.0

    model.prosumer_inject_capacity = pyo.Constraint(
        model.T, model.Z, rule=_prosumer_cap_rule
    )

    # C19c: 旁通容量 + 资格（design doc 式 7）。
    def _bypass_cap_rule(
        m: pyo.ConcreteModel, t: object, i: object, z: object
    ) -> object:
        return m.x_bypass_low[t, i, z] <= eligible[i] * m.x_out[t, i, z]

    model.bypass_low_capacity = pyo.Constraint(
        model.T, model.I, model.Z, rule=_bypass_cap_rule
    )

    # C19a: 低温二次网能量平衡（design doc 式 5 可实施形式）。
    # 同 C19b，使用显式 ``expr <= 0`` 形式使 body = LHS - D_low, upper = 0
    # （Pyomo 对 Param-RHS 的 ``x <= param`` 会存为 ``body=x, upper=param``，
    # 与表达式 RHS 形式不一致；显式减法统一两者）。
    def _low_temp_balance_rule(
        m: pyo.ConcreteModel, t: object, z: object
    ) -> object:
        # 低温需求：优先读预计算参数，回退到 demand * (1 - f_high)。
        d_low = (
            m._low_temp_demand[t, z]
            if has_low_temp_demand
            else m.demand[t, z] * (1.0 - f_high)
        )
        return (
            m.x_prosumer_inject[t, z]
            + sum(m.x_bypass_low[t, i, z] for i in m.I)
            - d_low
            <= 0
        )

    model.low_temp_balance = pyo.Constraint(
        model.T, model.Z, rule=_low_temp_balance_rule
    )


def _reconstruct_thermal_balance(model: pyo.ConcreteModel) -> None:
    """重建 thermal_balance，LHS 添加 x_prosumer_inject（C2' design doc §9.3）。

    捕获现有约束的 body + RHS 后删除并重建（与 investment.py 中
    capacity_limit 重建同模式）。仅当 thermal_balance 存在时重建
    （dispatch 顺序保证 thermal_balance 先于 low_temp_network 构建）；
    不存在时静默跳过。
    """
    if not hasattr(model, "thermal_balance"):
        return

    # 捕获现有约束的 body + RHS。
    # Pyomo 对等式约束 ``lhs == rhs`` 存储 ``body = lhs``，
    # ``lower = upper = rhs``（设计 doc §4.4 实证）。
    bodies: dict[tuple[object, object], object] = {}
    uppers: dict[tuple[object, object], float] = {}
    for t in model.T:
        for z in model.Z:
            c = model.thermal_balance[t, z]
            bodies[(t, z)] = c.body
            uppers[(t, z)] = pyo.value(c.upper)

    model.del_component("thermal_balance")

    def _reconstructed_rule(
        m: pyo.ConcreteModel, t: object, z: object
    ) -> object:
        return (
            bodies[(t, z)] + m.x_prosumer_inject[t, z] == uppers[(t, z)]
        )

    model.thermal_balance = pyo.Constraint(
        model.T, model.Z, rule=_reconstructed_rule
    )
