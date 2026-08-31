"""碳捕集经济性扩展——添加捕集成本项。

当前为占位；完整捕集经济性模型在 Sprint 5。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("carbon_capture_economics")
def add_carbon_capture_economics(
    model: pyo.ConcreteModel, config: Config, model_input: ModelInput
) -> None:
    """碳捕集经济性扩展——捕集成本项（占位，Sprint 5 完整实现）。

    计划引入 CO₂ 价格、运输与封存成本项，将碳捕集运行成本纳入
    目标函数。当前为占位——调用方/registry 调度时 no-op。

    Parameters
    ----------
    model : pyo.ConcreteModel
        基础模型（需含 ``_capture_unit`` 方有意义）。
    config : Config
        场景配置（Sprint 5 将消费碳价参数）。
    model_input : ModelInput
        时序数据（Sprint 5 将消费排放曲线）。
    """
    if not hasattr(model, "_capture_unit"):
        return
    # Sprint 5: CO₂ price, transport, storage costs
    pass
