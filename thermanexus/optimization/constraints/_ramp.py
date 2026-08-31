"""C5——爬坡率约束。

|x_out[t,i,z] − x_out[t−1,i,z]| ≤ ramp_rate[i] · x_cap[i,z]

适用于 t ≥ 1。以 x_new（投资）或 x_capacity（运行）作为容量基准。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("ramp")
def add_ramp_constraints(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    """爬坡率约束（C5）——热源出力变化速率上界。

    对每个热源 ``i`` 和相邻时间步::

        |x_out[t,i,z] - x_out[t-1,i,z]| <= ramp_rate[i] * capacity[i,z]

    容量基准：投资 LP 用 ``x_new``，运行 LP 用 ``x_capacity``。
    首时间步无前值，约束跳过。

    Parameters
    ----------
    model : pyo.ConcreteModel
        基础模型（需含 ``ramp_rate`` Param + ``x_out`` Var）。
    config : Config
        场景配置（本约束不直接消费）。
    model_input : ModelInput
        时序数据（本约束不直接消费）。
    """

    def _cap(m: pyo.ConcreteModel, i: str, z: str) -> object:
        """容量基准：优先投资决策变量，回退固定容量参数。

        Raises
        ------
        RuntimeError
            模型既无 x_new（投资 LP）也无 x_capacity（运行 LP）——
            约束工厂被挂载到不兼容的模型上，不静默返回无界值。
        """
        if hasattr(m, "x_new"):
            return m.x_new[i, z]
        if hasattr(m, "x_capacity"):
            return m.x_capacity[i, z]
        raise RuntimeError(
            f"C5 ramp: 模型既无 x_new 也无 x_capacity——"
            f"ramp 约束无法确定容量基准（source={i}, zone={z}）"
        )

    def _ramp_up_rule(m: pyo.ConcreteModel, t: int, i: str, z: str) -> object:
        # 首时间步无前值——无爬坡约束。
        if t == m.T.first():
            return pyo.Constraint.Skip
        # 向上爬坡：t 出力 − t-1 出力 ≤ 爬坡率 × 容量。
        return (
            m.x_out[t, i, z] - m.x_out[m.T.prev(t), i, z]
            <= m.ramp_rate[i] * _cap(m, i, z)
        )

    def _ramp_down_rule(m: pyo.ConcreteModel, t: int, i: str, z: str) -> object:
        # 首时间步无前值——无爬坡约束。
        if t == m.T.first():
            return pyo.Constraint.Skip
        # 向下爬坡：t-1 出力 − t 出力 ≤ 爬坡率 × 容量。
        return (
            m.x_out[m.T.prev(t), i, z] - m.x_out[t, i, z]
            <= m.ramp_rate[i] * _cap(m, i, z)
        )

    if not hasattr(model, "ramp_rate"):
        # ramp_rate 可能由 _base_model 延迟注入；缺失时设默认 0.1（10%/h）。
        model.ramp_rate = pyo.Param(
            model.I, initialize=dict.fromkeys(model.I, 0.1)
        )

    model.ramp_up = pyo.Constraint(
        model.T, model.I, model.Z, rule=_ramp_up_rule
    )
    model.ramp_down = pyo.Constraint(
        model.T, model.I, model.Z, rule=_ramp_down_rule
    )
