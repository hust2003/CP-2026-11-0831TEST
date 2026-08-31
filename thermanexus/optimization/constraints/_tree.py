"""C8——二次管网树状流量约束。

当 ``SecondaryNetwork`` 实例附加到模型时激活（通过 ``model._secondary_networks``）。
多 zone 支持：为每个 zone 独立创建入口流平衡约束。

约束实现从 ``physics/distribution.py`` 的 ``add_to_model()`` 迁入——
physics 层保留纯拓扑计算（``is_branched`` / ``parent_child_order`` /
``node_flow_balance``），Pyomo 约束构建归属 optimization/constraints/。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("tree")
def add_tree_constraints(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    """二次管网流量约束（C8）——枝状管网节点流平衡（多 zone）。

    对每个 zone 的枝状拓扑，创建入口节点流平衡：
    热源总出力 = 入口管段流量之和。
    环状管网（多入口）暂推迟。

    Parameters
    ----------
    model : pyo.ConcreteModel
        基础模型（需含 ``_secondary_networks`` 属性方激活）。
    config : Config
        场景配置（本约束不直接消费）。
    model_input : ModelInput
        时序数据（本约束不直接消费）。
    """
    # 多 zone 支持（新接口）
    networks = getattr(model, "_secondary_networks", None)
    if networks is not None:
        for zone_id, sn in networks.items():
            if zone_id not in list(model.Z):
                continue
            _add_tree_for_zone(model, zone_id, sn)
        return

    # 向后兼容：单 zone 旧接口（_distribution_tree 从未赋值，保留以防外部引用）
    if not hasattr(model, "_distribution_tree"):
        return
    tree = model._distribution_tree
    if not hasattr(tree, "zone_id") or not hasattr(tree, "pipe_segments"):
        return
    _add_tree_for_zone(model, tree.zone_id, tree)


def _add_tree_for_zone(
    model: pyo.ConcreteModel,
    zone_id: str,
    sn: object,
) -> None:
    """为单个 zone 添加 C8 约束。"""
    order = sn.parent_child_order()
    if order is None:
        # Looped network — deferred (future: general node flow balance)
        return

    pipe_keys = [f"{u}>{v}" for (u, v) in sn.pipe_segments]
    flow_var_name = f"_secondary_pipe_flow_{zone_id}"

    setattr(model, flow_var_name, pyo.Var(
        model.T, pipe_keys, domain=pyo.NonNegativeReals,
    ))
    flow_var = getattr(model, flow_var_name)

    # 入口节点流平衡
    entry_pipe_keys = [
        f"{u}>{v}" for (u, v) in sn.pipe_segments
        if u in sn.entry_nodes
    ]

    def _entry_balance_rule(
        m: pyo.ConcreteModel, t: object,
        _flow=flow_var, _zi=zone_id, _keys=entry_pipe_keys,
    ) -> object:
        return (
            sum(m.x_out[t, i, _zi] for i in m.I)
            == sum(_flow[t, pk] for pk in _keys)
        )

    setattr(model, f"_secondary_entry_balance_{zone_id}", pyo.Constraint(
        model.T, rule=_entry_balance_rule,
    ))
