"""C7——室内舒适度约束（仅运行 LP + MPC）。

边界：T_min ≤ T_indoor[t,z] ≤ T_max（t>t0；t0 由初始条件钉值——MPC 注入
当前实测状态，带外冷态不约束初始点，标准 MPC 状态约束语义）
初值条件：T_indoor[0,z] == T_indoor_init[z]（MPC 注入实测状态，缺省=设定值）
季节感知：注入 cooling_mask 时制冷段时间步切换为冷却设定点舒适带
（[cooling_setpoint_c ± Δ/2]，见 add_comfort_constraint）。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register

# 冷却带恢复时限 [时间步]（2026-08-15 制冷闭环）：t0 起该步数内冷却带
# 双端不约束（MPC 注入的 sim 观测可带外数 K——1h 拉回受物理升温/降温
# 速率限制不可行；预测窗口内渐进恢复）。1h 步 → 48 步 = 全预测窗口。
# 2026-08-16 6→24→48：等式供给 ≥ 0 限制升温速率 ΔT ≤ demand/C——反馈
# 修正压低 demand 后升温更慢（zone 4：修正后 demand ≈ 5 MW → 0.94K/步
# → 0.85→24 需 23.2K / 0.94 = 24.7 步 > 24 → 无解 fallback（3960+）。
# 48 步预算 45K 覆盖（LP 预测窗口末回带内）；作弊空间有限——恢复期
# T 升 = 少供 = 与 sim 物理升温一致（T 平无 ΔT 无免费项）。
_COOLING_RECOVERY_HOURS: int = 48

# 供热带恢复时限 [时间步]（2026-08-16 P1-1 供热闭环）：与冷却带同构——
# MPC 注入的 sim 观测可带外（供热闭环实证：温和季白天过热 zone 25.6°C、
# 夜间欠热 16.5°C）。物理降温速率受限（C2 热惯性非管网热源约束 RHS≥0：
# ΔT ≥ −(demand+UA·ΔT)/C ≈ −0.3K/h）——1h 拉回不可行，预测窗口内渐进
# 恢复（答辩口径同制冷）。**K=6 实测不可行**（north step-34 /
# smallcity step-27 fallback：带外初值在 6h 内拉不回——过热侧冷却速率
# 与欠热侧 C·ΔT 抬升都受限）→ 与冷却同取 24h。带内起步零影响
# （min/max 夹取 = 原带界）。
_HEATING_RECOVERY_HOURS: int = 24


@register("comfort")
def add_comfort_constraint(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    """Add comfort bounds and initial condition for x_T_indoor.

    Does nothing when x_T_indoor is absent (investment LP mode, or
    building thermal params not provided in ModelInput).
    制冷段（cooling_mask 注入时）按时间步切换为冷却设定点舒适带。
    """
    if not hasattr(model, "x_T_indoor"):
        return

    # 季节感知舒适带（C7，2026-08-10）：cooling_mask 注入且覆盖全时间步时，
    # 制冷段时间步切换为冷却设定点带 [cooling_setpoint_c ± Δ/2]（wuhan
    # 26±2 → [24,28]），供热段时间步保持 comfort_T_min/max。自有参数
    # （comfort_cooling_*）——不依赖 _cooling_gate 的 cooling_mask_param
    # （工厂注册顺序无保证）。无 mask 零回归（旧场景/调用方不变）。
    mask = getattr(model_input, "cooling_mask", None)
    cooling_band = mask is not None and len(mask) >= len(model.T)
    if cooling_band:
        assert mask is not None  # mypy 收窄（getattr 返回 Any | None）
        sp = float(getattr(getattr(config, "optimization", None),
                           "cooling_setpoint_c", 26.0))
        half = float(model.comfort_T_max.value - model.comfort_T_min.value) / 2.0
        model.comfort_cooling_lo = pyo.Param(initialize=sp - half)
        model.comfort_cooling_hi = pyo.Param(initialize=sp + half)
        model.comfort_cooling_mask = pyo.Param(
            model.T,
            # 按位置对齐（enumerate(model.T)）：MPC 切片 slice_time(t, t+48)
            # 保留全局时间步（如 48..95），mask 仍按 0..47 位置索引——
            # 直接 mask[t] 会在 t>=len(mask) 时 IndexError（_step_lp 宽
            # except 吞掉 → 制冷带永不启用，2026-08-10 修复）。
            initialize={t: int(mask[ti]) for ti, t in enumerate(model.T)},
            within=pyo.Binary,
        )
        # 制冷段起点（2026-08-16 P1-1 全时序操作 LP）：mask 0→1 转换
        # （供热→制冷段边界）出现在窗口内时，边界后 _COOLING_RECOVERY_
        # HOURS 步的冷却带下限从供热带下界线性升到冷却带下界——建筑无法
        # 1h 从供热温度（≤22）跳到冷却带（≥24）：物理升温速率受限（诚实
        # UA 下 April 初无冷却负荷，升温 ~0.12K/h），1h 跳变不可行（供热
        # 需求 /3600 修正后暴露：旧 /1000 UA 高估 3.6× 掩盖了该不可行）。
        # 纯制冷切片（mask 全 1，MPC 冷却窗口）不触发——其恢复语义走
        # T_indoor_init 分支（既有行为不变）。
        _cool_seg_start = None
        for _ti, _t in enumerate(model.T):
            if _ti >= len(mask):
                break
            if int(mask[_ti]) == 1:
                _cool_seg_start = _t
                break
        _transition = (
            _cool_seg_start is not None
            and _cool_seg_start > next(iter(model.T))
            and int(mask[max(0, list(model.T).index(_cool_seg_start) - 1)]) == 0
            # 仅全时序/长窗口模型（T > 1000，操作 LP 全年/制冷段验收）——
            # 短模型（MPC 切片/单元测试）的段边界语义不变（既有恢复逻辑）
            and len(model.T) > 1000
        )
        if _transition and _cool_seg_start is not None:
            # 前一步（供热段末）索引 = 段起点前一位置
            _prev_t = list(model.T)[list(model.T).index(_cool_seg_start) - 1]
            model.comfort_cooling_seg_start = pyo.Param(
                initialize=_cool_seg_start
            )
            model.comfort_cooling_seg_prev = pyo.Param(initialize=_prev_t)

    # Bounds: T_min <= T_indoor[t,z] <= T_max（B1 2026-08-07：T_indoor_init
    # 现可由 MPC 注入实测状态（_base_model.t_indoor_init），钉值 t0 可能带外
    # （S5 欠热 14.9-16.6°C < T_min）——舒适带只约束控制轨迹 t>t0，标准 MPC
    # 状态约束语义：初始点来自测量而非约束。无 init 时（x_T_indoor 存在但
    # 无建筑热参数）保持全 T 约束不变。
    # 2026-08-15 制冷闭环：**冷却带恢复时限**——sim 观测偏差（LP-sim
    # 动态差）使 MPC 注入的 t0 状态可带外数 K（过冷 6K / 过热 2K）——
    # 每步带内要求 1h 拉回，但物理升温速率（供给减到 0 时 gain/C ≈
    # 1.3K/h）与降温速率（容量限制）均不够 → 无解。恢复时限：t0 起
    # _COOLING_RECOVERY_HOURS 步内冷却带双端不约束（启动/扰动瞬态，
    # MPC 预测窗口内渐进恢复——答辩口径），其后带内。供热段不变。
    # 供热带恢复语义（2026-08-16 P1-1）：t0 起 _HEATING_RECOVERY_HOURS 步
    # 内，带外初值（T_init > T_max 过热 / < T_min 欠热）允许以初值为界的
    # 单侧放宽——"不允许更热/更冷"（恢复方向自由，物理拉回语义）；带内
    # 起步 min/max 夹取恒等于原带界（零影响）。
    def _heating_recovery(
        m: pyo.ConcreteModel, t: int, z: str
    ) -> tuple[float, float] | None:
        if t >= t0 + _HEATING_RECOVERY_HOURS or not hasattr(m, "T_indoor_init"):
            return None
        t_init = float(pyo.value(m.T_indoor_init[z]))
        lo = min(float(m.comfort_T_min.value), t_init)
        hi = max(float(m.comfort_T_max.value), t_init)
        if lo == float(m.comfort_T_min.value) and hi == float(m.comfort_T_max.value):
            return None
        return lo, hi

    def _lower_rule(m: pyo.ConcreteModel, t: int, z: str) -> object:
        if cooling_band and m.comfort_cooling_mask[t]:
            # 段起点恢复（2026-08-16 P1-1，全时序模型）：边界后 K 步下限
            # 线性过渡——T ≥ T_heat_lo + (冷却带下界 − T_heat_lo)·i/K
            # （i = 进入制冷段步数；T_heat_lo = 供热带下界）。物理升温速率
            # 受限（无冷却负荷时 ~0.12K/h），边界跳变不可行。优先于
            # t0+_COOLING_RECOVERY_HOURS 分支（全时序 t0=0 时该分支恒覆盖
            # 制冷段）。
            if hasattr(m, "comfort_cooling_seg_start") and t >= int(
                m.comfort_cooling_seg_start.value
            ):
                i = t - int(m.comfort_cooling_seg_start.value)
                k = _COOLING_RECOVERY_HOURS
                heat_lo = float(m.comfort_T_min.value)
                cool_lo = float(m.comfort_cooling_lo.value)
                ramp = heat_lo + (cool_lo - heat_lo) * min(i, k) / k
                return m.x_T_indoor[t, z] >= ramp
            if t >= t0 + _COOLING_RECOVERY_HOURS:
                return m.x_T_indoor[t, z] >= m.comfort_cooling_lo
            # 恢复期下限 = min(带下界, t0 初值)——带内起步 → 带下界
            # （堵骤降作弊：C·ΔT / UA·ΔT 负项免费抵消 C2 等式 → 分派
            # 不足，2026-08-15 等式时代诊断）；带外过冷起步 → 初值
            # （不允许更冷，恢复方向自由——物理拉回语义）。
            lo = m.comfort_cooling_lo
            if hasattr(m, "T_indoor_init"):
                lo = min(float(pyo.value(lo)), float(pyo.value(m.T_indoor_init[z])))
            return m.x_T_indoor[t, z] >= lo
        rec = _heating_recovery(m, t, z)
        if rec is not None:
            return m.x_T_indoor[t, z] >= rec[0]
        return m.x_T_indoor[t, z] >= m.comfort_T_min

    def _upper_rule(m: pyo.ConcreteModel, t: int, z: str) -> object:
        if cooling_band and m.comfort_cooling_mask[t]:
            if t >= t0 + _COOLING_RECOVERY_HOURS:
                return m.x_T_indoor[t, z] <= m.comfort_cooling_hi
            # 恢复期上限 = max(带上界, t0 初值)——带外过热起步 → 初值
            # （不允许更热，恢复方向自由）。
            hi = m.comfort_cooling_hi
            if hasattr(m, "T_indoor_init"):
                hi = max(float(pyo.value(hi)), float(pyo.value(m.T_indoor_init[z])))
            return m.x_T_indoor[t, z] <= hi
        rec = _heating_recovery(m, t, z)
        if rec is not None:
            return m.x_T_indoor[t, z] <= rec[1]
        return m.x_T_indoor[t, z] <= m.comfort_T_max

    t0 = next(iter(model.T))
    t_bounds = (
        [t for t in model.T if t != t0]
        if hasattr(model, "T_indoor_init")
        else list(model.T)
    )

    model.comfort_lower = pyo.Constraint(
        t_bounds, model.Z, rule=_lower_rule
    )
    model.comfort_upper = pyo.Constraint(
        t_bounds, model.Z, rule=_upper_rule
    )

    # Initial condition: pin T_indoor at the first timestep
    if hasattr(model, "T_indoor_init"):

        def _init_rule(m: pyo.ConcreteModel, z: str) -> object:
            t0 = next(iter(m.T))
            return m.x_T_indoor[t0, z] == m.T_indoor_init[z]

        model.comfort_init = pyo.Constraint(
            model.Z, rule=_init_rule
        )
