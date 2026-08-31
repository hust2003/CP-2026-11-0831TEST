"""温度匹配约束（C16）——低温热源接入高温管网时折算。

当热源最高供水温度 ``source_t_max[i]`` 低于既有管网供水温度
``legacy_network.supply_temp_C`` 时，该热源对高温管网有效供热量按
温度比例折算——直接约束 ``x_out`` 上界，不引入辅助变量::

    x_out[t,i,z] <= (source_t_max[i] / network_temp) * capacity[i,z]

高品位热源（``source_t_max >= network_temp``）上界为原始容量，无需折算。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("legacy_temp")
def add_legacy_temperature_constraints(
    model: pyo.ConcreteModel, config: Config, model_input: ModelInput
) -> None:
    """温度匹配约束（C16）——低温热源接入高温管网时出力折算。

    当热源最高供水温度低于管网供水温度时，该热源对高温管网有效供热量
    按温度比例折算（容量折减）。高品位热源（t_max ≥ network_temp）
    上界为原始容量，无需折算。

    Parameters
    ----------
    model : pyo.ConcreteModel
        基础模型（需含 ``_legacy_network_temp`` + ``source_t_max``）。
    config : Config
        场景配置（本约束不直接消费）。
    model_input : ModelInput
        时序数据（本约束不直接消费）。
    """
    if not hasattr(model, "_legacy_network_temp"):
        return
    if not hasattr(model, "source_t_max"):
        return

    # 既有管网供水温度（°C）——低温热源接入时出力按比例折减。
    network_temp = pyo.value(model._legacy_network_temp)
    if network_temp <= 0:
        return

    # 按最高供水温度区分低温/高温热源。
    low_grade = [
        i
        for i in model.I
        if pyo.value(model.source_t_max[i]) < network_temp
    ]
    if not low_grade:
        return

    # 低温热源：x_out 上界按温度比例折算（容量折减）。
    def _derate_rule(
        m: pyo.ConcreteModel, t: object, i: object, z: object
    ) -> object:
        # 温度折算比 = 热源最高温度 / 管网供水温度（< 1 → 出力上界折减）。
        ratio = pyo.value(m.source_t_max[i]) / network_temp
        # 容量基准：投资 LP 用 x_new，运行 LP 用 x_capacity。
        if hasattr(m, "x_new"):
            cap = m.x_new[i, z]
        elif hasattr(m, "x_capacity"):
            cap = m.x_capacity[i, z]
        else:
            raise AttributeError(
                "Model has neither x_new (investment) nor x_capacity (operation)"
            )
        return m.x_out[t, i, z] <= ratio * cap

    model.legacy_temp_derate = pyo.Constraint(
        model.T, low_grade, model.Z, rule=_derate_rule
    )
