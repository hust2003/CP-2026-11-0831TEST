"""C11b——电网互动约束（以电定热调峰，E1）。

电锅炉参与电力市场调峰：电力高峰窗口购电功率上限
``x_grid_import[t] <= peak_demand_limit_MW`` 强制模型在低谷蓄热、
高峰放热——供热系统作为电网柔性负载削减峰荷。

高峰窗口 = TOU 高于均值时段（与 objectives.py 调峰收益/充电避峰惩罚
同口径）。仅运行 LP 激活（``x_grid_import`` 存在时）。``peak_demand_limit_MW``
缺省 None → 约束不激活（向后兼容）。

物理含义
--------
- 低谷电价窗口：电锅炉多出力 + 蓄热充电（购电功率高）
- 高峰电价窗口：蓄热放电替代电锅炉（购电功率受上限约束）
- 上限值 = 电网与供热系统的交互能力——容量裕度越小，调峰效果越强

与现有约束的关系
--------------
- ``electric_balance`` (C11)：电功率平衡（发电 + 购电 - 售电 - 电耗 = 0）
- 本约束：在 C11 基础上追加**高峰需求上限**——经济目标已鼓励低谷充/
  高峰放，此硬约束保证调峰量下限（合同承诺容量场景）。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("grid_interaction")
def add_grid_interaction(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    """Add the peak-demand cap constraint during peak TOU windows.

    For each timestep *t* in the peak window (electricity_price > mean)::

        x_grid_import[t] <= peak_demand_limit_MW

    The constraint is a no-op when ``peak_demand_limit_MW`` is ``None``
    (default) or when ``x_grid_import`` is absent (investment LP).

    Parameters
    ----------
    model : pyo.ConcreteModel
        Model with ``x_grid_import`` and ``electricity_price``.
    config : Config
        Scenario configuration providing ``economic.peak_demand_limit_MW``.
    model_input : ModelInput
        Unused (signature compatibility with factory protocol).
    """
    # peak_demand_limit_MW = None → 不激活（向后兼容）
    limit = getattr(config.economic, "peak_demand_limit_MW", None)
    if limit is None or limit <= 0.0:
        return
    if not hasattr(model, "x_grid_import"):
        return
    if not hasattr(model, "electricity_price"):
        return

    prices = [pyo.value(model.electricity_price[t]) for t in model.T]
    mean_price = sum(prices) / len(prices)

    def _peak_demand_cap_rule(m: pyo.ConcreteModel, t: int) -> object:
        # 非高峰窗口（价格 <= 均值）跳过——仅高峰窗口强制需求上限
        if pyo.value(m.electricity_price[t]) <= mean_price:
            return pyo.Constraint.Skip
        return m.x_grid_import[t] <= limit

    model.grid_interaction = pyo.Constraint(
        model.T, rule=_peak_demand_cap_rule
    )
