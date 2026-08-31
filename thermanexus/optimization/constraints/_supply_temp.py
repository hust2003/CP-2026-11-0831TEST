"""C6——供水温度可行性（含 #13 分区温降修正）。

x_out[t,i,z] <= feasible[i,t] * x_cap[i,z]

``feasible[i,t]`` 二元矩阵由供暖曲线（E1）预计算得出——
热源仅当其最高温度 ≥ 小时 *t* 所需的供水温度时才能出力。

当 ``zone_temp_derating_C[z]`` 存在时（由 #13 C13 约束注入），
额外施加分区温度降可行性门控——远端 zone 因沿程温降导致的
实际可用供水温度下降：
  x_out[t,i,z] <= feasible_with_derating[t,i,z] * x_cap[i,z]
"""

from typing import cast

import pyomo.environ as pyo

from contracts import Config, ModelInput
from contracts.scenario import HeatingCurve
from thermanexus.optimization.constraints._registry import register


@register("supply_temp")
def add_supply_temperature_feasibility(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    """供水温度可行性约束（C6）——热源仅在其最高温度 ≥ 小时需求供水温度时方可出力。

    当 ``zone_temp_derating_C[z]`` 存在时追加分区温度降可行性门控
    （远端 zone 因沿程温降导致的实际可用供水温度下降）。

    Parameters
    ----------
    model : pyo.ConcreteModel
        基础模型（需含 ``feasible`` Param 方激活）。
    config : Config
        场景配置（消费 ``network_params`` 解析供暖曲线）。
    model_input : ModelInput
        时序数据（本约束不直接消费）。
    """
    has_derating = hasattr(model, "zone_temp_derating_C")

    def _cap(m: pyo.ConcreteModel, i: object, z: object) -> object:
        # 容量基准：投资 LP 用 x_new，运行 LP 用 x_capacity。
        if hasattr(m, "x_new"):
            return m.x_new[i, z]
        if hasattr(m, "x_capacity"):
            return m.x_capacity[i, z]
        return 1e9

    def _feasibility_rule(m: pyo.ConcreteModel, t: object, i: object, z: object) -> object:
        # feasible[t,i] 二元矩阵：热源 i 在时间 t 是否满足供水温度需求。
        if not hasattr(m, "feasible"):
            return pyo.Constraint.Skip
        return (
            m.x_out[t, i, z]
            <= m.feasible[t, i] * _cap(m, i, z)
        )

    if hasattr(model, "feasible"):
        model.supply_temp_feasibility = pyo.Constraint(
            model.T, model.I, model.Z, rule=_feasibility_rule
        )

    # #13 Zone-specific derating: additional constraint that further limits
    # supply_temp_feasibility for zones far from the nearest heat source.
    # Uses pre-computed zone_temp_derating_C[z] [°C] from _base_model.
    if has_derating and hasattr(model, "T_ambient") and hasattr(model, "source_t_max"):
        # Resolve the heating curve once from config (single entry point).
        # Guard config is None for callers that build models without config
        # (e.g., legacy test paths).
        if config is not None:
            _curve = HeatingCurve.resolve(config.network_params)
        else:
            # 防御性分支：config 注解为 Config（非 None），但遗留调用路径可能传 None
            _curve = HeatingCurve.default_for("radiator")  # type: ignore[unreachable]

        def _zone_derating_rule(m: pyo.ConcreteModel, t: object, i: object, z: object) -> object:
            # 远端 zone 实际所需供水温度 = 设计供水温度 + 沿程温降修正。
            t_req = _curve.t_supply(pyo.value(m.T_ambient[t]))
            t_max = pyo.value(m.source_t_max[i])
            derating = pyo.value(m.zone_temp_derating_C[z])
            # 热源最高温度 ≥ 修正后需求温度时方可出力（二元门控）。
            zone_ok = 1.0 if t_max >= t_req + derating else 0.0
            # cast 仅为类型标注，运行时为恒等——_cap 返回 Pyomo 表达式
            return m.x_out[t, i, z] <= zone_ok * cast(float, _cap(m, i, z))

        model.supply_temp_zone_derating = pyo.Constraint(
            model.T, model.I, model.Z, rule=_zone_derating_rule
        )
