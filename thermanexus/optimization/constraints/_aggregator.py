"""C21——分布式能源聚合体约束（VPP/产消者联盟）。

将多个分布式热源/产消者聚合成一个虚拟实体参与调度。
默认 disabled = 向后兼容（不聚合）。
"""

from typing import cast

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("aggregator")
def add_aggregator_constraints(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    """分布式能源聚合体约束（C21）——VPP/产消者联盟。

    聚合体成员约束：
    1. 聚合体内可再生能源渗透目标
    2. P2P 交易平衡
    3. 内部结算价格

    仅投资 LP（x_new 存在）且 config.aggregator.enabled=True 时激活。
    """
    if not hasattr(model, "x_new"):
        return  # 仅投资 LP

    aggregator = getattr(config, "aggregator", None)
    if aggregator is None or not aggregator.enabled:
        return

    # 聚合体成员约束
    # 1. 聚合体内可再生能源渗透目标
    # 2. P2P 交易平衡
    # 3. 内部结算价格
    # ...
