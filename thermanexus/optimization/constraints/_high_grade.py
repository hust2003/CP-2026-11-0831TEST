"""C12——热化学储能的高品位热源门控。

TCES 充电：x_charge[t,"thermochemical",z] <= Sum_{i: T_max[i] >= theta_charge} x_out[t,i,z]

仅当储热集合中存在 TCES 时激活。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("high_grade")
def add_high_grade_source_constraint(
    model: pyo.ConcreteModel, config: Config, model_input: ModelInput
) -> None:
    """TCES 充电的高品位热源门控约束（C12）。

    仅当储热集合中存在 TCES 时激活。TCES 充电仅允许由最高供水温度
    ≥ 充电温度阈值的热源驱动——低品位热源无法提供足够品位的热量
    完成热化学储能反应。

    Parameters
    ----------
    model : pyo.ConcreteModel
        基础模型（需含 ``x_charge`` / ``source_t_max`` /
        ``storage_charge_temp_threshold`` 属性）。
    config : Config
        场景配置（本约束不直接消费）。
    model_input : ModelInput
        时序数据（本约束不直接消费）。
    """
    tces_present = "thermochemical" in [str(s) for s in model.S]
    if not tces_present:
        return
    has_charge = hasattr(model, "x_charge")
    has_source_temps = hasattr(model, "source_t_max")
    has_threshold = hasattr(model, "storage_charge_temp_threshold")
    if not (has_charge and has_source_temps and has_threshold):
        return

    # 读取 TCES 充电温度阈值（单位：°C）——仅 t_max ≥ 阈值的热源可驱动充电。
    threshold = pyo.value(
        model.storage_charge_temp_threshold["thermochemical"]
    )

    # 筛选满足品位要求的热源集合。
    high_sources = [
        i for i in model.I
        if pyo.value(model.source_t_max[i]) >= threshold
    ]

    def _rule(m: pyo.ConcreteModel, t: object, z: object) -> object:
        # 无高品位源时 TCES 充电量强制为 0（无法驱动热化学反应）。
        if not high_sources:
            return m.x_charge[t, "thermochemical", z] == 0.0
        # 充电量 ≤ 高品位源总出力（品位匹配约束）。
        return m.x_charge[t, "thermochemical", z] <= sum(
            m.x_out[t, i, z] for i in high_sources
        )

    model.high_grade_source = pyo.Constraint(
        model.T, model.Z, rule=_rule
    )
