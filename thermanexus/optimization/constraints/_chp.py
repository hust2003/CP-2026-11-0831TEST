"""CHP 最小出力约束（O8）。

must_run 热源（煤电机组）的 LP 调度出力不得低于稳定燃烧下限：

    x_out[t, i, z] >= min_load_pct[i] * x_capacity[i, z]

其中 ``min_load_pct`` 从 ``config.techno_economic.source_params`` 读取
（对应 ``SourceParams.min_load_pct``），``x_capacity`` 由运行 LP 或
投资 LP 的 ``x_new`` 提供。

仅当模型上存在 ``_chp_units`` 集合时激活。

参考文献
--------
B2 Eq. (4-6) -- 背压式 CHP 可行域与最小技术出力。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("chp_min_load")
def add_chp_min_load_constraints(
    model: pyo.ConcreteModel, config: Config, model_input: ModelInput
) -> None:
    """CHP 最小技术出力约束（O8）。

    对每个 must_run 热源 ``i``，其热出力 ``x_out[t,i,z]`` 不得低于
    ``min_load_pct[i] * capacity[i,z]``。容量取值优先用投资变量
    ``x_new``，否则回退到 ``x_capacity``。

    Parameters
    ----------
    model : pyo.ConcreteModel
        基础模型（需含 ``_chp_units`` 集合 + ``min_load_pct`` Param）。
    config : Config
        场景配置（本约束不直接消费）。
    model_input : ModelInput
        时序数据（本约束不直接消费）。
    """
    if not hasattr(model, "_chp_units"):
        return

    def _min_load_rule(m: pyo.ConcreteModel, t: object, i: object, z: object) -> object:
        # 容量基准：投资 LP 用决策变量 x_new，运行 LP 用固定参数 x_capacity。
        cap = m.x_new[i, z] if hasattr(m, "x_new") else m.x_capacity[i, z]
        # 最小稳燃出力 = 最小负载率 × 容量（低于此值燃烧不稳定，机组必须停机）。
        return m.x_out[t, i, z] >= m.min_load_pct[i] * cap

    model.chp_min_load_constraint = pyo.Constraint(
        model.T, model._chp_units, model.Z, rule=_min_load_rule
    )
