"""C3——储能动态。

SOC 平衡：soc[t+1] = soc[t]*(1 - sigma) + eta*charge[t] - discharge[t]
SOC 边界：0 <= soc[t] <= storage_cap[s,z]
充/放功率受 C-rate 约束。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


def power_bound(
    m: pyo.ConcreteModel,
    t: object,
    s: object,
    z: object,
    capacity: object | None = None,
) -> object:
    """C-rate 充/放功率上界——三处重建共享（T7b，避免第四份漂移复制）。

    cold_storage 特例（spec §4.2，2026-08-12）：功率上界由 zone 聚合数组
    ``zone_cold_storage_power[z]`` 直接覆盖 ``c_rate×cap``——蓄冷充放功率是
    换热站建筑侧物理上限，与容量解耦；制冷段时段门控复用 ``cooling_gate``
    挂载的 ``cooling_mask_param``（供热季 mask=0 → 充放归零，蓄冷仅在制冷
    段运转）。门控依赖 dispatch 顺序：cooling_gate 必须先于 storage_dynamics
    执行（_registry.py 激活集顺序守卫，test_storage.py 有断言）。

    非 cold_storage：``c_rate(s) × capacity``；``capacity`` 缺省 →
    ``storage_cap[s, z]``（基础/运行 LP 静态容量），投资 LP 重建传
    ``x_new_storage[s, z]`` 决策变量（功率随容量决策缩放）。

    Parameters
    ----------
    m : pyo.ConcreteModel
        含 ``storage_c_rate``、``storage_cap``（及可选
        ``zone_cold_storage_power`` / ``cooling_mask_param``）的模型。
    t, s, z : object
        时步 / 储热技术 / zone 索引。
    capacity : object or None
        非 cold_storage 分支的容量表达式；None → ``m.storage_cap[s, z]``。

    Returns
    -------
    object
        充/放功率上界表达式（约束规则直接消费）。
    """
    if s == "cold_storage" and hasattr(m, "zone_cold_storage_power"):
        # zone 数组直接覆盖 c_rate×cap（spec §4.2）
        base = pyo.value(m.zone_cold_storage_power[z])
        # 供热季门控（cooling_mask 注入时）：mask=0 → 充放归零
        if hasattr(m, "cooling_mask_param"):
            base = base * m.cooling_mask_param[t]
        return base
    if capacity is None:
        capacity = m.storage_cap[s, z]
    return m.storage_c_rate[s] * capacity


@register("storage_dynamics")
def add_storage_dynamics(
    model: pyo.ConcreteModel,
    config: Config | None,  # 最小测试夹具可传 None（与 objectives 一致）
    model_input: ModelInput,
) -> None:
    has_storage = hasattr(model, "x_stor") or (
        hasattr(model, "S") and len(model.S) > 0
    )
    if not has_storage:
        return

    # -- SOC balance ---------------------------------------------------------
    def _soc_balance_rule(m: pyo.ConcreteModel, t: int, s: str, z: str) -> object:
        if t == m.T.last():
            return pyo.Constraint.Skip
        t_next = m.T.next(t)
        return m.x_soc[t_next, s, z] == (
            m.x_soc[t, s, z] * (1 - m.storage_self_discharge[s])
            + m.storage_rte[s] * m.x_charge[t, s, z]
            - m.x_discharge[t, s, z]
        )

    model.soc_balance = pyo.Constraint(
        model.T, model.S, model.Z, rule=_soc_balance_rule
    )

    # -- SOC upper bound -----------------------------------------------------
    def _soc_upper_rule(m: pyo.ConcreteModel, t: int, s: str, z: str) -> object:
        return m.x_soc[t, s, z] <= m.storage_cap[s, z]

    model.soc_upper = pyo.Constraint(
        model.T, model.S, model.Z, rule=_soc_upper_rule
    )

    # -- C-rate power bound (S6 T2, spec P2-3) -------------------------------
    # x_charge/x_discharge <= power_bound(m, t, s, z)——模块级共享函数
    # （investment.py / operation.py 重建时复用，避免第四份漂移复制）。
    # 基础/运行 LP 对静态 storage_cap；投资 LP 重建时传 x_new_storage 决策
    # 变量（功率随容量决策缩放）。没有此约束 LP 一小时放空整池——
    # "调峰解耦/跨季"叙事物理不成立（c_rate 零命中 before S6）。
    def _charge_crate_rule(
        m: pyo.ConcreteModel, t: object, s: object, z: object
    ) -> object:
        return m.x_charge[t, s, z] <= power_bound(m, t, s, z)

    def _discharge_crate_rule(
        m: pyo.ConcreteModel, t: object, s: object, z: object
    ) -> object:
        return m.x_discharge[t, s, z] <= power_bound(m, t, s, z)

    model.storage_c_rate_charge = pyo.Constraint(
        model.T, model.S, model.Z, rule=_charge_crate_rule
    )
    model.storage_c_rate_discharge = pyo.Constraint(
        model.T, model.S, model.Z, rule=_discharge_crate_rule
    )

    # -- 储热充电避峰软约束（2026-08-09，批次 0.1.40，以电定热）-------------
    # 高峰窗口充电受罚——物理上储热高峰充电 = 削峰的反面（电驱动储热）。
    # 软约束（惩罚项进 cost 目标，objectives.py 消费）而非硬约束——TOU 已
    # 驱动低谷充/高峰放，此惩罚强化语义。惩罚权重 = 调峰补偿单价（充电避
    # 峰的机会成本对称性——审查 F12 权重来源注记）。弃电豁免（弃电窗口可
    # 充电）随层 2 启用（审查 F1/F13）。惩罚不乘 _operating_scale（典型日
    # 模型近似——与 objectives.py uptime_slack 惩罚项一致：软约束量级语
    # 义；收益侧按小时缩放，见 F12 注记）。
    comp = (
        getattr(config.economic, "peak_shaving_compensation_CNY_per_MWh", 0.0)
        if config is not None
        else 0.0
    )
    if comp > 0.0 and hasattr(model, "electricity_price"):
        prices = [pyo.value(model.electricity_price[t]) for t in model.T]
        mean_price = sum(prices) / len(prices)
        model.storage_peak_charge_penalty = pyo.Expression(
            expr=sum(
                comp * model.x_charge[t, s, z]
                for t in model.T
                for s in model.S
                for z in model.Z
                if pyo.value(model.electricity_price[t]) > mean_price
            )
        )
