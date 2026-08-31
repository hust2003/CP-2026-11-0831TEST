"""管道热惯性递推 + 传输时滞耦合约束（C5/C6，spec 2026-08-19）。

桥接 LP 热平衡（MW）与管道动态（°C）：

1. **热惯性递推**（C5）——管壁温度动态::

    C_eff · dT_pipe/dt = (T_water − T_pipe)/R_conv
                          − (T_pipe − T_ground)/R_insul

   Euler 离散化（Δt = 1h）::

    T_pipe[t+1, p] = α_p · T_pipe[t, p] + (1 − α_p) · T_eq

    其中 α_p = exp(−Δt / τ_RC[p])，T_eq ≈ T_supply（供水温度常量
    ——LP 不追踪沿程温降，管壁换热驱动温度近似为供水温度）。

   **门控**：仅对 τ_RC[p] > 0.1h 的管段建立递推约束——τ_RC ≪ 1h 时
   α ≈ 1，管壁温度几乎不变化，递推退化为恒定地温热损（被 C2 的
   pipe_loss 常量取代，无需额外约束）。

2. **传输时滞耦合**（C6）——柱塞流出口热量 = d_p 步前入口热量。

   物理：t 时刻到达 dst(p) 的热量 = t − d_p 时刻从 src(p) 出发的热量。
   在 LP 中，节点流平衡（C2）消费的是**到达端信号**——有延迟时
   应消费 ``q_plus[t − d_p, p]`` 而非 ``q_plus[t, p]``。

   本工厂注册延迟消费标记 ``model._pipe_delay_consumed``，供
   ``_thermal_balance.py`` 在节点平衡中按延迟阶数消费信号（详见
   ``_thermal_balance.py`` 的 ``hasattr(model, "pipe_delay_param")``
   分支）。本工厂不重复建立节点平衡约束——仅注册标记 + 记录最大
   延迟阶数（供索引保护）。

   **门控**：仅对 d_p > 0 的管段激活延迟消费——城市级 <5km d_p = 0
   （无时滞，节点平衡消费即时信号）。

**向后兼容**：两约束族均通过 ``hasattr(model, "T_pipe")`` /
``hasattr(model, "pipe_delay_param")`` 门控——无动态参数注入时
_base_model 不挂载对应属性，本工厂 no-op（城市级场景零开销）。

**与 C2 热损的耦合**：动态热损 ``(T_pipe[t,p] − T_ground) / R_insul[p]``
由 ``_thermal_balance.py`` 在 ``hasattr(model, "T_pipe")`` 时替代
恒定 ``pipe_loss[p]``（见该模块的 hasattr 分支）。本工厂只负责
管壁温度递推和延迟消费标记，不重复热损计算。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register

# 热惯性可忽略阈值 [h]（与 physics.pipe_dynamics 同阈值）——τ_RC ≤ 阈值
# 的管段不建立递推约束（α ≈ 1，递推退化）。
_INERTIA_NEGLECT_THRESHOLD_H = 0.1


@register("pipe_dynamics")
def add_pipe_dynamics_constraints(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    """注册管道热惯性递推 + 传输时滞耦合约束。

    两约束族均通过 ``hasattr`` 门控——无动态参数时 no-op。

    - 热惯性递推：``hasattr(model, "T_pipe")`` 时激活，仅对
      ``τ_RC[p] > 0.1h`` 的管段建立递推约束。
    - 传输时滞耦合：``hasattr(model, "pipe_delay_param")`` 时激活，
      注册延迟消费标记 + 记录最大延迟阶数（供 _thermal_balance 消费
      延迟信号时索引保护）。
    """
    # -- 热惯性递推（C5）----------------------------------------------------
    if hasattr(model, "T_pipe"):
        _add_thermal_inertia_recurrence(model, config, model_input)

    # -- 传输时滞耦合（C6）--------------------------------------------------
    if hasattr(model, "pipe_delay_param"):
        _add_transport_delay_coupling(model, config, model_input)


def _add_thermal_inertia_recurrence(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    """管壁温度递推约束（C5）。

    T_pipe[t+1, p] = α_p · T_pipe[t, p] + (1 − α_p) · T_eq

    其中 T_eq = T_supply（简化：管壁换热驱动温度 = 供水温度常量；
    精确模型需区分供回水管——LP 不追踪沿程温降，T_supply 是合理近似）。

    仅对 τ_RC[p] > 0.1h 的管段建立递推（τ_RC ≤ 阈值的管段递推退化，
    管壁温度保持地温热损由 _thermal_balance 恒定 pipe_loss 处理）。
    """
    # 识别需建立递推的管段（τ_RC > 阈值）。
    dynamic_pipes = [
        p for p in model.P
        if float(model_input.pipe_tau_rc_h[p]) > _INERTIA_NEGLECT_THRESHOLD_H
    ]
    if not dynamic_pipes:
        return  # 全部可忽略——城市级场景无递推约束

    t_supply = float(config.network_params.supply_temp_C)

    def _inertia_rule(m: pyo.ConcreteModel, t: int, p: int) -> object:
        # 最后时间步无递推（无 t+1）。
        if (t + 1) not in m.T:
            return pyo.Constraint.Skip
        alpha = float(m.pipe_alpha[p])
        # T_eq = T_supply（供水温度常量——管壁温度最终趋近供水温度）。
        t_eq = t_supply
        return m.T_pipe[t + 1, p] == (
            alpha * m.T_pipe[t, p] + (1.0 - alpha) * t_eq
        )

    model.pipe_inertia_recurrence = pyo.Constraint(
        model.T, dynamic_pipes, rule=_inertia_rule
    )


def _add_transport_delay_coupling(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    """传输时滞耦合（C6）——注册延迟消费标记 + 记录最大延迟阶数。

    物理：t 时刻到达 dst(p) 的热量 = t − d_p 时刻从 src(p) 出发的热量。
    节点流平衡（C2）消费到达端信号——有延迟时应消费 ``q_plus[t−d_p, p]``
    而非 ``q_plus[t, p]``。

    本工厂注册标记 ``model._pipe_delay_consumed = True`` 并记录
    ``model._max_pipe_delay``，供 ``_thermal_balance.py`` 在节点平衡中
    按延迟阶数消费信号。本工厂不重复建立节点平衡约束。

    门控：仅对 d_p > 0 的管段激活延迟消费（城市级 d_p = 0 无时滞）。
    """
    # 识别需建立时滞耦合的管段（d_p > 0）。
    delay_pipes = [
        p for p in model.P
        if int(model.pipe_delay_param[p]) > 0
    ]
    if not delay_pipes:
        return  # 全部无时滞——城市级场景无耦合

    # 注册延迟消费标记（供 _thermal_balance.py 消费延迟信号）。
    model._pipe_delay_consumed = True
    # 记录最大延迟阶数（供 _thermal_balance 延迟消费信号的索引保护）。
    model._max_pipe_delay = max(int(model.pipe_delay_param[p]) for p in delay_pipes)
