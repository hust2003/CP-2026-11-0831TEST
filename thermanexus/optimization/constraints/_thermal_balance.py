"""C2——节点流平衡约束（Kirchhoff I，S1 D57 显式管段流）。

spec §3.2 审阅修正版公式（逐项照抄）：:

    ∀t, z:  Σ_{p: dst(p)=z} q⁺_p,t·(1−sl_z) − Σ_{p: src(p)=z} q⁺_p,t
          + Σ_{p: src(p)=z} q⁻_p,t·(1−sl_z) − Σ_{p: dst(p)=z} q⁻_p,t
          − Σ_{p: src(p)=z} loss_p
          + Σ_i x_out[i,z] + Σ_s (x_dis−x_chg)[s,z] = demand[t,z]

钉死语义：

- **管损单扣（P0-1）**：``loss_p`` 为每管常数（_base_model 按固定回温
  计算），只扣 **src 端一次**（零流量亦扣）——绝不双扣。全局守恒断言：
  Σ_z (lhs − demand) = Σ_i x_out − Σ_p loss_p − Σdemand（sl=0 时精确）。
- **换热站热损（P1-5）**：到达端折 (1−sl_z)，出发端不折（旧 C18b 平移）。
- **门控**：管流项仅当 ``m.P`` 非空时注入（q⁺/q⁻ 是自洽守恒变量，
  无旧版 ``x_transfer_delivered`` 自由变量问题——不再需要 "network" 激活
  门控；C4 已移除）。储热项仍由 ``storage_dynamics`` 激活门控。

碳捕集寄生热与建筑热动态（UA 修正 + C·dT/dt）通过 ``hasattr`` 门控。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("thermal_balance")
def add_thermal_balance(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    # Active-constraint set set by dispatch(); factories called standalone
    # (unit tests) default to no active constraints — free-variable terms
    # (storage discharge) are gated off unless their defining constraint is
    # active.  Without storage_dynamics, discharge would be a free zero-cost
    # heat source.  (Pipe flow terms need no such gate: q⁺/q⁻ conserve heat.)
    active: set[str] = getattr(model, "_active_constraints", set())

    def _balance_rule(m: pyo.ConcreteModel, t: int, z: str) -> object:
        # 制冷段判定（函数级——无 x_T_indoor 时也要用于不等式分支）
        cooling_step = (
            hasattr(m, "cooling_mask_t")
            and pyo.value(m.cooling_mask_t[t]) == 1
        )
        lhs = sum(m.x_out[t, i, z] for i in m.I)
        # Storage net term only when storage_dynamics is active — without its
        # SOC constraints, discharge would be a free zero-cost heat source.
        if "storage_dynamics" in active:
            lhs += sum(
                m.x_discharge[t, s, z] - m.x_charge[t, s, z] for s in m.S
            )
        # 显式管段流节点平衡（spec §3.2 公式）——P 空时无管项。
        if hasattr(m, "q_plus") and len(m.P) > 0:
            # 换热站热损因子：到达端折 (1−sl_z)，出发端不折（P1-5）。
            sl = m._substation_loss[z] if hasattr(m, "_substation_loss") else 0.0
            # 传输时滞（C6）：pipe_delay_param 存在时，到达端消费延迟信号
            # q_plus[t − d_p, p]（t 时刻到达 dst 的热量 = t−d_p 时刻从 src
            # 出发的热量——柱塞流）。出发端仍消费即时信号（热量从 src 出发
            # 是即时的，延迟体现在到达端）。
            has_delay = hasattr(m, "pipe_delay_param")
            for p in m.P:
                pipe = m._pipe_defs[p]
                # 延迟阶数（d_p）：到达端消费 q_plus/q_minus 的 t−d_p 信号。
                d_p = int(m.pipe_delay_param[p]) if has_delay else 0
                if pipe.to_zone == z:
                    # q⁺ 到达 dst(p)=z：折换热站损；有延迟时消费 t−d_p 信号。
                    if d_p > 0 and (t - d_p) in m.T:
                        lhs += m.q_plus[t - d_p, p] * (1.0 - sl)
                    elif d_p > 0 and (t - d_p) not in m.T:
                        # t < d_p：无延迟前信号——到达端无热量（边界效应）。
                        pass
                    else:
                        lhs += m.q_plus[t, p] * (1.0 - sl)
                if pipe.from_zone == z:
                    # q⁺ 从 src(p)=z 出发：全额（出发端即时——无延迟）。
                    lhs -= m.q_plus[t, p]
                if pipe.from_zone == z:
                    # q⁻ 到达 src(p)=z：折换热站损；有延迟时消费 t−d_p 信号。
                    if d_p > 0 and (t - d_p) in m.T:
                        lhs += m.q_minus[t - d_p, p] * (1.0 - sl)
                    elif d_p > 0 and (t - d_p) not in m.T:
                        pass
                    else:
                        lhs += m.q_minus[t, p] * (1.0 - sl)
                if pipe.to_zone == z:
                    # q⁻ 从 dst(p)=z 出发：全额（出发端即时——无延迟）。
                    lhs -= m.q_minus[t, p]
                if pipe.from_zone == z:
                    # 管损单扣（P0-1）：每管常数、扣 src 端一次（零流量亦扣）。
                    # 动态热损（spec 2026-08-19 C5）：T_pipe 存在时用
                    # (T_pipe[t,p] − T_ground) / R_insul[p] 替代恒定 pipe_loss[p]
                    # ——管壁温度动态驱动热损（°C → MW 桥接：除以 1e6）。
                    # 单位转换：R_insul [K/W] → 热损 [MW] = ΔT / R_insul / 1e6。
                    if hasattr(m, "T_pipe"):
                        lhs -= (
                            m.T_pipe[t, p] - m.T_ground
                        ) / m.R_insul[p] / 1e6
                    else:
                        lhs -= m.pipe_loss[p]
        # carbon capture: parasitic heat (reduces net supply) + recovered heat (adds back)
        if hasattr(m, "capture_heat"):
            lhs -= m.capture_heat[t, z]
        if hasattr(m, "capture_recovered_heat"):
            lhs += m.capture_recovered_heat[t, z]
        # 4GDH prosumer injection (C2' / algorithm/22 §4.4): 产消者注入降低净需求
        # ——与 capture_heat / capture_recovered_heat 同 hasattr 门控模式。
        # _low_temp_network 工厂必须先于 thermal_balance 运行（dispatch 顺序），
        # 使 x_prosumer_inject 在规则求值前存在。
        if hasattr(m, "x_prosumer_inject"):
            lhs += m.x_prosumer_inject[t, z]
        # building thermal dynamics: UA correction + C·dT/dt
        if hasattr(m, "x_T_indoor"):
            # 方案 A（2026-08-13）：制冷步用制冷能力子集参数——zone 观测 =
            # 制冷子集均值（sim 侧 _last_zone_indoor），LP 动力学须同口径
            # （观测/模型口径不一致 → 168h 闭环舒适违例 7,958/9,072 的
            # 根因之一）。供热步/无制冷参数 → 加热参数（既有行为逐位不变）。
            # cooling_mask_t 为常量 Param——pyo.value 在规则内（约束构建期）
            # 常量求值，与 C7 comfort_cooling_mask 同构建期语义（mask 在
            # 约束构建后不变化）。
            if (
                cooling_step
                and hasattr(m, "building_UA_cooling_MW_per_K")
                and hasattr(m, "T_setpoint_cooling_z")
            ):
                # 制冷时段 UA 修正符号翻转（2026-08-13 推导）：制冷需求已含
                # 围护得热 UA·(T_amb−T_set)；实际得热 UA·(T_amb−T_in)——修正
                # = −UA·(T_in−T_set)，与供热修正符号相反。供热式 +UA(T−T_set)
                # 在制冷时段双计围护项（实测 21 GW > 容量 6.8 GW → LP 不可行）。
                lhs += m.building_UA_cooling_MW_per_K[z] * (
                    m.x_T_indoor[t, z] - m.T_setpoint_cooling_z[z]
                )
            else:
                # UA correction: actual heat loss differs from
                # setpoint-based demand when T_indoor ≠ T_setpoint
                lhs -= m.building_UA_MW_per_K[z] * (
                    m.x_T_indoor[t, z] - m.T_setpoint_z[z]
                )
            # thermal mass dynamics: C_z * dT/dt  (forward Euler, 1 h)
            if (t + 1) in m.T:
                if (
                    cooling_step
                    and hasattr(m, "building_C_cooling_MW_per_K_per_h")
                ):
                    # 制冷步 C 项用制冷 C 且符号翻转（2026-08-13 二次修正）：
                    # C·ΔT = 得热 − 制冷出力（thermasim building_ensemble
                    # rhs_indoor 同口径——Q_cool 负热注入室内空气节点）。
                    # 供热式 lhs −= C·ΔT 在制冷时段方向相反（热惯性吸热时
                    # 反而要求更多供给——前向推进会预测停机降温）。
                    lhs += m.building_C_cooling_MW_per_K_per_h[z] * (
                        m.x_T_indoor[t + 1, z] - m.x_T_indoor[t, z]
                    )
                else:
                    lhs -= m.building_C_MW_per_K_per_h[z] * (
                        m.x_T_indoor[t + 1, z] - m.x_T_indoor[t, z]
                    )
        # 制冷段供给 = demand（2026-08-15 二次修正——demand 完全对齐 sim
        # 稳态 gain（LP 43 vs sim 44 W/m²）后不等式不再必要）：不等式允许
        # LP 少供（溴化锂零燃料退化解——分派远低于 gain → T 持续过热
        # 34°C）；等式强制分派 = demand ≈ gain → T 保持设定点。C7 恢复
        # 时限（t0 起 6 步）处理观测初值带外的物理拉回。供热段等式不变。
        return lhs == m.demand[t, z]

    model.thermal_balance = pyo.Constraint(
        model.T, model.Z, rule=_balance_rule
    )

    # 建筑热惯性非管网热源约束（2026-08-16 P1-1 供热口径）：
    #
    #     demand[t,z] + UA_z·(T[t,z]−Tsp_z) + C_z·(T[t+1,z]−T[t,z]) ≥ 0
    #
    # 物理依据：C2 等式（lhs = demand + UA·(T−Tsp) + C·ΔT）中 C·ΔT 负项
    # （建筑放热）可把 zone 的净平衡压为负——LP 借此"冷却"过热 zone 并经
    # 管网把热导出给欠热 zone（供热闭环实测：smallcity step-30 zone 2
    # 25.6→21.1°C 冷却 4.5K/h 导出 318 MW，LP 零分派仍报 optimal——sim
    # 侧散热器单向（Q = UA·max(0, T_supply−T) ≥ 0），建筑放热经围护散失
    # 不进管网 → 观测 T 持续漂移、LP 计划与物理不符）。本约束限制冷却
    # 速率 ≤ 自由运行速率（RHS=0 即 C·ΔT = gain−loss(T)，自由运行平衡），
    # 建筑不可成为管网净热源。仅供热分支（制冷分支已由 b1 等式校准，
    # 不动——cooling_mask 注入时跳过）。最后时间步无 C·ΔT 项（无动力学），
    # 不约束。投资 LP（无 x_T_indoor）不触发。
    if hasattr(model, "x_T_indoor") and not any(
        pyo.value(model.cooling_mask_t[t]) == 1
        for t in model.T
        if hasattr(model, "cooling_mask_t")
    ):
        def _rhs_nonneg_rule(
            m: pyo.ConcreteModel, t: int, z: str
        ) -> object:
            if (t + 1) not in m.T:
                return pyo.Constraint.Skip
            return (
                m.demand[t, z]
                + m.building_UA_MW_per_K[z]
                * (m.x_T_indoor[t, z] - m.T_setpoint_z[z])
                + m.building_C_MW_per_K_per_h[z]
                * (m.x_T_indoor[t + 1, z] - m.x_T_indoor[t, z])
            ) >= 0

        model.building_mass_not_network_source = pyo.Constraint(
            model.T, model.Z, rule=_rhs_nonneg_rule
        )
