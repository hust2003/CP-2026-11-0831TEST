"""C20——并联环路不平衡率约束（GB50736 §5.9.1）。

并联环路压力损失相对差额 ≤±15%（可配置）。
仅当存在二次管网（_secondary_networks）时激活。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("thermal_imbalance")
def add_thermal_imbalance_constraints(
    model: object,
    config: Config,
    model_input: ModelInput,
) -> None:
    """并联环路不平衡率约束（C20）——GB50736 §5.9.1。

    对枝状二次管网的并联支路施加不平衡率约束：
    |ΔP_a - ΔP_b| / max(ΔP_a, ΔP_b) ≤ imbalance_limit

    简化线性化：ΔP ∝ flow × L / D�5（Darcy-Weisbach 线性近似），
    保持 LP 结构。

    仅当存在二次管网（_secondary_networks）时激活。
    """
    networks = getattr(model, "_secondary_networks", None)
    if networks is None:
        return

    imbalance_limit = getattr(config, "thermal_imbalance_limit", 0.15)
    if imbalance_limit <= 0:
        return

    for zone_id, sn in networks.items():
        if zone_id not in list(model.Z):
            continue
        if not sn.is_branched:
            continue  # 环状管网暂不处理

        order = sn.parent_child_order()
        if not order:
            continue

        flow_var_name = f"_secondary_pipe_flow_{zone_id}"
        flow_var = getattr(model, flow_var_name, None)
        if flow_var is None:
            continue

        # 识别并联支路（同一父节点的多个子节点）
        parent_children: dict[str, list[str]] = {}
        for parent, child in order:
            parent_children.setdefault(parent, []).append(child)

        # 对每组并联支路施加不平衡率约束
        for parent, children in parent_children.items():
            if len(children) < 2:
                continue
            # 获取父→子管段 key
            child_keys = [
                f"{parent}>{child}" for child in children
                if (parent, child) in sn.pipe_segments
            ]
            if len(child_keys) < 2:
                continue

            # 简化：基于流量的不平衡率约束
            # ΔP_a / ΔP_b ≤ 1 + limit 且 ΔP_b / ΔP_a ≤ 1 + limit
            # 使用流量近似（线性化）
            for i in range(len(child_keys)):
                for j in range(i + 1, len(child_keys)):
                    key_a = child_keys[i]
                    key_b = child_keys[j]

                    def _lo_rule(
                        m: object, t: object,
                        _flow=flow_var, _ka=key_a, _kb=key_b, _mu=imbalance_limit,
                    ) -> object:
                        return (1 - _mu) * _flow[t, _ka] <= _flow[t, _kb]

                    def _hi_rule(
                        m: object, t: object,
                        _flow=flow_var, _ka=key_a, _kb=key_b, _mu=imbalance_limit,
                    ) -> object:
                        return _flow[t, _ka] <= (1 + _mu) * _flow[t, _kb]

                    setattr(
                        model,
                        f"_thermal_imbalance_{zone_id}_{i}_{j}_lo",
                        pyo.Constraint(model.T, rule=_lo_rule),
                    )
                    setattr(
                        model,
                        f"_thermal_imbalance_{zone_id}_{i}_{j}_hi",
                        pyo.Constraint(model.T, rule=_hi_rule),
                    )
