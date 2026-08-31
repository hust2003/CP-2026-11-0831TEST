"""可调度热源的最小启停时间软约束（legacy，默认关闭）。

注：本约束不再占用 C 编号——C14 已由 ``_cascade.py``（温度梯级利用）使用。
默认 ``min_up_hours=0`` 时对全部热源未激活；启用需显式设置
``min_up_hours > 0``（见 2026-07-06 CHP 启停收紧 spec，保留为 legacy 路径）。

通过松弛变量惩罚频繁启停。该约束为软约束——
允许违反，但通过 ``uptime_slack`` 项在目标函数中进行惩罚。

二元启停指示变量 ``x_on[i,z,t]`` 通过以下方式与出力关联：:

    x_out[t,i,z] <= capacity[i,z] * x_on[i,z,t]

含松弛的最小启停时间约束：:

    sum_{tau in window} x_on[i,z,tau]
        >= min_up_hours[i] * (x_on[i,z,t] - x_on[i,z,t-1])
        - uptime_slack[i,z,t]

其中窗口为过去 ``min_up_hours[i]`` 个时间步。松弛变量
吸收违反量；将其加权和加入目标函数以惩罚频繁启停。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


def _cap(m: pyo.ConcreteModel, i: object, z: object) -> object:
    """Return the capacity variable or param for source *i* in zone *z*."""
    if hasattr(m, "x_new"):
        return m.x_new[i, z]
    if hasattr(m, "x_capacity"):
        return m.x_capacity[i, z]
    return 1e9


@register("min_uptime")
def add_min_uptime_constraints(
    model: pyo.ConcreteModel, config: Config, model_input: ModelInput
) -> None:
    """Add soft minimum uptime constraints to *model*.

    Only active for sources where ``min_up_hours[i] > 0``.  Binary
    on/off indicators are linked to output via capacity scaling.  A
    slack variable absorbs infeasibility on the uptime window sum.

    Parameters
    ----------
    model : pyo.ConcreteModel
        Pyomo model with Sets ``T``, ``I``, ``Z`` and Vars ``x_out``.
    config : Config
        Scenario configuration (unused; reserved for future extensions).
    model_input : ModelInput
        Timeseries data bundle (unused; reserved for future extensions).
    """
    if not hasattr(model, "min_up_hours"):
        return

    # -- 识别可调度热源（min_up_hours > 0 方受启停约束）------------------
    i_active = [
        i for i in model.I
        if pyo.value(model.min_up_hours[i]) > 0
    ]
    if not i_active:
        return

    i_set = pyo.Set(initialize=i_active)

    # -- 二元启停指示变量 -----------------------------------------------
    model.x_on = pyo.Var(i_set, model.Z, model.T, domain=pyo.Binary)

    # 出力 ≤ 容量 × x_on（停机时 x_on=0 → 出力上界 0，强制为零）。
    @model.Constraint(i_set, model.Z, model.T)  # type: ignore[untyped-decorator]  # Pyomo 装饰器无类型信息
    def on_off_link(m: pyo.ConcreteModel, i: object, z: object, t: object) -> object:
        return m.x_out[t, i, z] <= _cap(m, i, z) * m.x_on[i, z, t]

    # -- 松弛变量（软约束：允许违反，但目标函数惩罚）---------------------
    model.uptime_slack = pyo.Var(
        i_set, model.Z, model.T, domain=pyo.NonNegativeReals
    )

    @model.Constraint(i_set, model.Z, model.T)  # type: ignore[untyped-decorator]  # Pyomo 装饰器无类型信息
    def min_uptime(m: pyo.ConcreteModel, i: object, z: object, t: object) -> object:
        # 首时间步无前值——无启停转变，约束跳过。
        if t == m.T.first():
            return pyo.Constraint.Skip
        min_up = int(pyo.value(m.min_up_hours[i]))
        if min_up <= 1:
            return pyo.Constraint.Skip

        # 滑动窗口 [t - min_up + 1, t] 内的 x_on 之和——机组一旦启动须
        # 连续运行 min_up 小时。按序倒退避免负索引。
        pos = m.T.ord(t)  # 1-based ordinal
        on_sum = m.x_on[i, z, t]
        for k in range(pos - 1, max(0, pos - min_up), -1):
            on_sum += m.x_on[i, z, m.T.at(k)]

        prev_t = m.T.prev(t)
        # 启动转变（x_on[t] - x_on[t-1] = 1）时，窗口内 x_on 之和须 ≥ min_up；
        # 松弛变量吸收违反量（软约束）。
        return (
            on_sum
            >= min_up * (m.x_on[i, z, t] - m.x_on[i, z, prev_t])
            - m.uptime_slack[i, z, t]
        )
