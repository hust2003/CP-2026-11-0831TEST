"""C13——用于季节性储能容量决策的跨典型日 SOC 传递。

将典型日 k 的 SOC_end 与典型日 k+1 的 SOC_start 关联，
并按聚类权重 w_k 表示的实际天数间隔进行衰减。

    SOC_start[k+1, s, z] = SOC_end[k, s, z] * (1 - sigma_s)^(w_k * 24)

**循环闭合（S6 T1）**：末典型日末 SOC → 首典型日初 SOC 同样建衰减链接，
衰减率与 k→k+1 一致、weight 取末典型日权重（weight 循环）：

    SOC_start[0, s, z] = SOC_end[n_weights-1, s, z] * (1 - sigma_s)^(w_last * 24)

闭合前首典型日初 SOC 无任何链接——LP 可免费置满并在季初免费放热（"免费
午餐"漏洞，按 zone × capacity_MWh 对冲本应购燃料的热量）；闭合后季初
SOC 必须由整个典型日链的充放循环支付能量。

仅在投资 LP 中存在 cluster_weights 参数时激活。
"""
from typing import cast

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("seasonal_storage")
def add_seasonal_storage_linking(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    # Gate: only investment LP carries cluster_weights
    if not hasattr(model, "cluster_weights"):
        return

    n_t = len(model.T)
    cluster_weights = model.cluster_weights
    n_weights = len(cluster_weights)
    steps_per_day = n_t // n_weights if n_weights > 0 else 0

    if steps_per_day < 1:
        return

    def _decay_factor(s: object, k: object) -> float:
        # cast 仅为类型标注，运行时为恒等——pyo.value 返回 Any；
        # mypy 的 float.__pow__ 声明为返回 Any（底数为负时结果可为复数）
        sigma = cast(float, pyo.value(model.storage_self_discharge[s]))
        w = cast(float, pyo.value(cluster_weights[k]))
        return cast(float, (1 - sigma) ** (w * 24))

    # day k -> day k+1 linking, with cyclic closure (S6 T1): k = last index
    # links the LAST typical-day end SOC back to the FIRST typical-day start
    # SOC, using the last day's weight (weight cycle) — same decay rate as
    # the k -> k+1 links.  Without this link x_soc[t0] is free: the LP fills
    # it at zero cost and discharges it against fuel-priced demand (free
    # lunch — the LP would "build storage" for that free energy).
    def _link_rule(m: pyo.ConcreteModel, k: int, s: object, z: object) -> object:
        # 蓄冷跳过：日内循环储能，跨典型日 SOC 链接会将其退化锁死。
        # 蓄冷特例（spec §4.2，T16 I1）：C13 跨典型日语义不适用于蓄冷——
        # 蓄冷是日内（制冷段内）循环储能，跨典型日 SOC 链接（(1−σ)^(w·24)
        # 坍缩）会把其退化锁死为日内循环。跳过（仿 _storage.py power_bound
        # 的 cold_storage 特判模式），water_tank 等仍按既有语义链接。
        if s == "cold_storage":
            return pyo.Constraint.Skip
        if k < n_weights - 1:
            t_end = k * steps_per_day + (steps_per_day - 1)
            t_start_next = (k + 1) * steps_per_day
            decay = _decay_factor(s, k)
            return m.x_soc[t_start_next, s, z] == m.x_soc[t_end, s, z] * decay
        # cyclic closure: last day end -> first day start (weight cycle)
        t_end = (n_weights - 1) * steps_per_day + (steps_per_day - 1)
        t_start_first = 0
        decay = _decay_factor(s, n_weights - 1)
        return m.x_soc[t_start_first, s, z] == m.x_soc[t_end, s, z] * decay

    model.seasonal_soc_link = pyo.Constraint(
        range(n_weights), model.S, model.Z, rule=_link_rule
    )
