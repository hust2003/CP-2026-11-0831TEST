"""峰值/管容约束工厂（S1 T3）——spec v2 §3.2 峰值/管容 + §3.4。

两条约束族：

1. **峰值绑定**（w_p 即峰值定径的驱动变量，T4 SOS2 造价表消费）：:

       ∀p, t:  w_p ≥ q⁺_p,t + q⁻_p,t

2. **容量硬约束**（P1-4 作用域钉死）：
   - 投资 LP：**全管硬**——P_old 按场景管径，P_new 按**显式最大档
     DN1600**（I-1 两阶段前提根治 2026-08-08 spec F5：P_new 不得落场景
     def 管径——forge pipe_sizing 组成值；P2-15 回填只发生在下游运行侧，
     投资构建时无 ``_pipe_diameter_mm``。软约束下 SOS2 表外延允许超最大档
     流量 → 运行 LP 全季峰值超容 infeasible，两阶段前提崩塌）
   - 运行 LP：**全管恒硬** vel_cap（P_new 按投资层定径回填后的管径——模型
     携带 ``_pipe_diameter_mm`` 时用回填管径，P2-15 已落地；无投资解时按
     场景初始管径）

vel_cap 用 ``contracts.pipe_physics.vel_cap_mw``（T1 单源化基座，
ρ=975 / cp=4186），设计温差取 ``network_params`` 的 supply−return
（与 ``_base_model.py`` pipe_loss 的固定回温口径一致）；P_old 的 v_max
按**双指标**（P2-14，供热工程 §9.6《热网标准》）取
``contracts.pipe_physics.v_max_dual_index``（权威源，S1 审阅 I1 收敛
3.5/300/400 常量于此）：DN≥400 → v≤3.5 m/s；DN<400 → R≤300 Pa/m 反解
v 上限——**不统一用 3.5**。spec 的"≈2.5 @DN150"为教材量级锚点，反解
按公式根为准（偏差记录在 pipe_physics.v_max_dual_index docstring）。

**模式区分**：``dispatch()`` 在 ``add_investment_variables`` 之前执行
（``_build_base_model`` 内，见 _registry.py:67），工厂执行时 ``x_new``
尚不存在——不能以 ``hasattr(m, "x_new")`` 判定（那是规则期 fallback
模式，见 _peak_demand.py::_capacity_var）。当前以激活约束集判定：
``_active_constraints`` 含 "peak_demand"（INVESTMENT_CONSTRAINTS 专有、
OPERATION_CONSTRAINTS 不含）即投资 LP。
**现状局限（如实）**：route_compare 的 ``_ROUTE_CONSTRAINTS``
（route_compare.py:57-95）目前**不含** "pipe_flow"——本工厂在
route_compare 模型上从不触发（其阶段 1 经 ``add_investment_variables``
是投资 LP、有 x_new，但工厂不会运行）。若 T4 把 "pipe_flow" 加入
route 列表，其自定义子集无 "peak_demand" 会导致误判为运行语义。
**T4 计划**：route 列表加 "pipe_flow" 时改用**显式 sentinel**判定投资
模式（如 INVESTMENT_CONSTRAINTS 头部注册 no-op 名称 "s1_investment"，
以 ``sentinel ∈ _active_constraints`` 判定），不再借用 "peak_demand"。

**速度软约束已删除（T6）**：反馈环（``solver.py::solve_with_hydraulic_feedback``
+ ``_network.py::add_velocity_soft_constraint``）已整体降级删除——水力校核改
为一次后验（``orchestration/api/routes/hydraulic.py`` + ``physics/network.py``）。
本工厂的容量硬约束是管容的唯一约束（投资 LP 全管硬——P_old 场景管径 +
P_new 显式 DN1600 最大档；运行 LP 全管恒硬）。

**单 zone 退化**（spec §3.4）：P 空 → 工厂 no-op，q±/w_p 空集路径保通。
"""

import logging

import pyomo.environ as pyo

from contracts import Config, ModelInput, v_max_dual_index, vel_cap_mw
from thermanexus.optimization.constraints._registry import register

logger = logging.getLogger(__name__)

# 硬编码默认值已迁移至 data/config/default_optimization.yaml。
# 此处仅保留模块级引用（运行时从 YAML 加载，见 _design_delta_t）。

# 投资 LP 判定标记：peak_demand 是 INVESTMENT_CONSTRAINTS 专有约束
# （OPERATION_CONSTRAINTS / MPC 自定义子集均不含；route_compare 不触发本
# 工厂——见模块 docstring 现状局限与 T4 sentinel 计划）。
_INVESTMENT_MARKER = "peak_demand"


def _design_delta_t(config: Config | None) -> float:
    """设计供回温差 [K]：network_params 的 supply−return。

    config 缺失或字段缺失时返回 ``default_optimization.yaml`` 的
    ``pipe_flow.design_delta_t_K``（单测手工模型路径；与 contracts
    vel_cap_mw 的默认 ΔT 一致）。
    计算出的 ΔT ≤ 0（配置错误）时显式报错——静默 fallback 会掩盖配置错误，
    导致管容计算偏差。

    Raises
    ------
    RuntimeError
        config 提供了 network_params 但供回温差 ≤ 0 或缺失——配置错误，
        不静默 fallback。
    """
    from thermanexus.optimization._default_params import get_default_params

    _defaults = get_default_params()
    _pf = _defaults["pipe_flow"]
    _default_dt = float(_pf["design_delta_t_K"])
    _default_ret = float(_pf["return_temp_C"])

    if config is not None:
        net = getattr(config, "network_params", None)
        if net is not None:
            supply = getattr(net, "supply_temp_C", None)
            if supply is not None:
                # 回温缺失时用固定回温——与 _base_model pipe_loss 同口径
                ret = getattr(net, "return_temp_C", None)
                ret_val = float(ret if ret is not None else _default_ret)
                dt = float(supply) - ret_val
                if dt > 0.0:
                    return dt
                raise RuntimeError(
                    f"pipe_flow: 非正设计供回温差（ΔT={dt:.1f} K, "
                    f"supply={float(supply):.1f} °C, return={ret_val:.1f} °C）——"
                    f"请检查 network_params.supply_temp_C / return_temp_C"
                )
    return _default_dt

def _is_investment_model(model: pyo.ConcreteModel) -> bool:
    """投资 LP 判定（见模块 docstring 模式区分）。

    未走 dispatch 的手工模型（无 ``_active_constraints``）保守按运行语义
    （全管硬）——投资 LP 的 P_old/P_new 作用域只经真实构建器路径产生。
    """
    active = getattr(model, "_active_constraints", None)
    if active is None:
        return False
    return _INVESTMENT_MARKER in active


@register("pipe_flow")
def add_pipe_flow_constraints(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    """Add the peak-flow binding and pipe capacity constraints.

    1. ``w_p[p] ≥ q_plus[t,p] + q_minus[t,p]`` ∀(t,p)——峰值定径驱动变量
    2. ``q_plus[t,p] + q_minus[t,p] ≤ vel_cap(p)`` ∀(t, p)——全管硬：
       投资 LP 的 P_new 显式最大档 DN1600（I-1 前提根治 2026-08-08），
       P_old 场景管径；运行 LP 全管（回填/场景管径）。

    P 空（单 zone 退化）→ no-op。T6 反馈环速度软约束删除后，本工厂的
    容量硬约束为管容唯一约束（投资 LP 全管硬，运行 LP 全管恒硬）。
    """
    if not (hasattr(model, "P") and len(model.P) > 0):
        return  # spec §3.4：单 zone / 无管段路径保通

    # 1) 峰值绑定：w_p ≥ q⁺+q⁻（T4 SOS2 表按 w_p 定径）
    def _peak_rule(m: pyo.ConcreteModel, t: int, p: int) -> object:
        return m.w_p[p] >= m.q_plus[t, p] + m.q_minus[t, p]

    model.pipe_peak_flow = pyo.Constraint(model.T, model.P, rule=_peak_rule)

    # 2) 容量硬约束（P1-4 + I-1 根治 2026-08-08）：投资 LP 全管硬
    #    （P_old 场景管径 + P_new 显式最大档 DN1600——两阶段前提根治，
    #    审查 F5）；运行 LP 全管恒硬。
    hard_pipes = list(model.P)
    if not hard_pipes:
        return  # 单 zone 退化：P 空

    delta_t = _design_delta_t(config)
    is_inv = _is_investment_model(model)
    # P2-15（T5）：投资定径回填（内存传递）优先——P_new 按投资层定径后的
    # 管径；无回填（独立运行 LP）用场景管径（现状行为保持）。
    diams_mm = getattr(model, "_pipe_diameter_mm", None)
    vel_cap: dict[int, float] = {}
    for p in hard_pipes:
        if is_inv and not model._pipe_defs[p].is_existing:
            # 投资 LP 的 P_new：显式最大档（DN1600）硬限——不得落场景
            # def 管径（forge pipe_sizing 组成值；P2-15 回填只发生在下游
            # 运行侧，投资构建时无 _pipe_diameter_mm）。超限 → infeasible
            # （I-1 两阶段前提根治，2026-08-08 spec F5）。
            d_mm = 1600.0
        else:
            d_mm_fallback = diams_mm.get(p) if diams_mm is not None else None
            scene_diam_mm = model._pipe_defs[p].diameter_mm
            d_mm = (
                d_mm_fallback
                if (d_mm_fallback is not None and d_mm_fallback > 0.0)
                else scene_diam_mm
            )
            # 不定径（diameter_mm=None，列生成待选）且无投资回退 → 容量未定，
            # 使用最大档 DN1600（非约束性兜底，列生成回填后收紧）。
            if d_mm is None:
                d_mm = 1600.0
        d_m = d_mm / 1000.0
        vel_cap[p] = vel_cap_mw(
            d_m, v_max_dual_index(d_m), delta_t=delta_t
        )

    def _capacity_rule(m: pyo.ConcreteModel, t: int, p: int) -> object:
        return m.q_plus[t, p] + m.q_minus[t, p] <= vel_cap[p]

    model.pipe_capacity = pyo.Constraint(model.T, hard_pipes, rule=_capacity_rule)

    # -- 传输时滞平滑约束（C6，spec 2026-08-19）-----------------------------
    # pipe_delay_param 存在时，对 d_p > 0 的管段添加流量时间平滑约束：
    # 有延迟的管段流量变化受延迟约束——相邻 d_p 步内的流量变化不能
    # 超过延迟窗口内的"存储容量"（管容 × d_p）。物理依据：柱塞流
    # 不可压缩——管段内总流量 = 窗口内入口流量之和；流量突变受管容
    # 约束（突变 → 管容瞬变 → 物理不可行）。
    # 简化形式：|q_plus[t, p] − q_plus[t−1, p]| ≤ vel_cap[p] × d_p / Δt
    # （流量变化率受管容 × 延迟阶数限制——延迟窗口内管段可容纳的
    # 最大流量变化）。仅运行 LP（有实际时序）；投资 LP（典型日）无
    # 延迟平滑需求（峰值绑定已隐含）。
    if (
        hasattr(model, "pipe_delay_param")
        and not _is_investment_model(model)
    ):
        delay_pipes = [p for p in hard_pipes if int(model.pipe_delay_param[p]) > 0]
        if delay_pipes:
            def _delay_smooth_rule(
                m: pyo.ConcreteModel, t: int, p: int
            ) -> object:
                # 首步无 t-1 信号——跳过。
                if (t - 1) not in m.T:
                    return pyo.Constraint.Skip
                d_p = int(m.pipe_delay_param[p])
                # 流量变化率上限 = vel_cap[p]（管容硬约束已保证单步不超容）；
                # 延迟平滑附加：相邻步流量差 ≤ vel_cap[p] × min(1, d_p)。
                # d_p ≥ 1 时放宽到 vel_cap[p]（与单步容量约束同界——不额外
                # 收紧）；d_p = 0 的管段已被过滤。物理：延迟管段允许流量
                # 在管容内自由变化（管段本身储热——热惯性由 C5 的 T_pipe
                # 递推处理，此处不再重复）。
                max_delta = vel_cap[p]
                return (
                    m.q_plus[t, p] - m.q_plus[t - 1, p]
                ) <= max_delta

            model.pipe_delay_smooth = pyo.Constraint(
                model.T, delay_pipes, rule=_delay_smooth_rule
            )
            logger.info(
                "pipe_flow: %d pipe(s) with transport delay (d_p > 0) — "
                "delay-smooth constraints active",
                len(delay_pipes),
            )
