"""换热站容量约束（C18）——一次侧到达量受限（S1 T2 显式管段流）。

zone z 的一次侧到达量（与 C2 节点平衡到达项同口径）受限于该 zone
换热站聚合容量::

    Σ_{p: dst(p)=z} q⁺_p,t·(1−sl_z) + Σ_{p: src(p)=z} q⁻_p,t·(1−sl_z)
        <= _substation_capacity[z]

- **到达方向**：q⁺ 到 dst(p)、q⁻ 到 src(p)——与 C2 节点平衡的入流项
  逐项同构（"对应方向扣损净入流"）。
- **扣损口径**：到达量折换热站热损 (1−sl_z)（P1-5 平移——旧 C18b 的
  就地折减并入到达项；管损 loss_p 在 C2 扣在发送端，不在到达端重扣）。
- ``_substation_capacity`` 由 _base_model.py 从 ``config.substations`` 聚合
  注入（Σ capacity_MW × delta_T_ratio）。大温差升级（delta_T_ratio > 1）
  不改变 LP 结构——升级 vs 保留由场景变体对比决策。

注册到 INVESTMENT_CONSTRAINTS + OPERATION_CONSTRAINTS 双列表——换热站
是基础设施物理约束，投资与运行 LP 都需要。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("substation")
def add_substation_constraints(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    """换热站容量约束（C18）——一次侧到达量受限。

    对每个 zone ``z``，到达量（与 C2 节点平衡到达项同口径）受限于
    该 zone 换热站聚合容量。到达量折换热站热损 (1−sl_z)。

    Parameters
    ----------
    model : pyo.ConcreteModel
        基础模型（需含 ``_substation_capacity`` + ``P`` 管段集合）。
    config : Config
        场景配置（本约束不直接消费）。
    model_input : ModelInput
        时序数据（本约束不直接消费）。
    """
    if not hasattr(model, "P") or len(model.P) == 0:
        return

    # 换热站容量数据源（Phase 5 三级递阶）：
    #   1. station 级（_station_substation_capacity on m.Station）——
    #      按 station_to_zone 聚合到 zone 层（composer 输出 station 资产时）。
    #   2. zone 级（_substation_capacity on m.Zone）——向后兼容回退。
    # 两者皆无 → 工厂跳过（无换热站约束）。
    use_station_level = (
        hasattr(model, "_station_substation_capacity")
        and hasattr(model, "station_to_zone")
    )
    if not use_station_level and not hasattr(model, "_substation_capacity"):
        return

    def _zone_capacity(m: pyo.ConcreteModel, z: object) -> float:
        """解析 zone 级有效换热站容量（station 聚合 or 直读）."""
        if use_station_level:
            # 聚合该 zone 下所有 station 容量：Σ capacity_MW × delta_T_ratio。
            return sum(
                pyo.value(m._station_substation_capacity[s])
                for s in m.Station
                if pyo.value(m.station_to_zone[s]) == z
            )
        return pyo.value(m._substation_capacity[z])

    def _zone_loss(m: pyo.ConcreteModel, z: object) -> float:
        """解析 zone 级换热站热损（容量加权平均 or 直读）."""
        if use_station_level and hasattr(m, "_station_substation_loss"):
            num = 0.0
            den = 0.0
            for s in m.Station:
                if pyo.value(m.station_to_zone[s]) == z:
                    cap_s = pyo.value(m._station_substation_capacity[s])
                    num += pyo.value(m._station_substation_loss[s]) * cap_s
                    den += cap_s
            return num / den if den > 0.0 else 0.0
        if hasattr(m, "_substation_loss"):
            return pyo.value(m._substation_loss[z])
        return 0.0

    def _capacity_rule(m: pyo.ConcreteModel, t: object, z: object) -> object:
        sl = _zone_loss(m, z)
        # 聚合所有到达 z 的管段流量：q⁺ 到 dst(p)、q⁻ 到 src(p)——与 C2
        # 节点平衡的入流项逐项同构（"对应方向扣损净入流"）。
        inflow = []
        for p in m.P:
            pipe = m._pipe_defs[p]
            if pipe.to_zone == z:
                inflow.append(m.q_plus[t, p] * (1.0 - sl))
            if pipe.from_zone == z:
                inflow.append(m.q_minus[t, p] * (1.0 - sl))
        # 无到达对 → 表达式折叠为平凡布尔（0 <= cap 恒真），
        # Pyomo 会拒绝；语义上结构为零，直接返回 Feasible。
        if not inflow:
            return pyo.Constraint.Feasible
        # 到达量之和 ≤ 该 zone 换热站聚合容量（Σ capacity_MW × delta_T_ratio）。
        return sum(inflow) <= _zone_capacity(m, z)

    model.substation_capacity_limit = pyo.Constraint(
        model.T, model.Z, rule=_capacity_rule
    )

    # -- 二次网入口容量（换热站容量限制二次网入口流量）--
    networks = getattr(model, "_secondary_networks", None)
    if networks is None:
        return

    def _secondary_inlet_rule(
        m: pyo.ConcreteModel, t: object, z: object,
    ) -> object:
        network = networks.get(z)
        if network is None:
            return pyo.Constraint.Feasible
        flow_var_name = f"_secondary_pipe_flow_{z}"
        flow_var = getattr(m, flow_var_name, None)
        if flow_var is None:
            return pyo.Constraint.Feasible
        entry_keys = [
            f"{u}>{v}"
            for (u, v) in network.pipe_segments
            if u in network.entry_nodes
        ]
        if not entry_keys:
            return pyo.Constraint.Feasible
        return (
            sum(flow_var[t, pk] for pk in entry_keys)
            <= _zone_capacity(m, z)
        )

    sec_zones = [z for z in model.Z if z in networks]
    if sec_zones:
        model._secondary_inlet_zones = pyo.Set(initialize=sec_zones)
        model.substation_secondary_inlet_limit = pyo.Constraint(
            model.T, model._secondary_inlet_zones, rule=_secondary_inlet_rule,
        )
