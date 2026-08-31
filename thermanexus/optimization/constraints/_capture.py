"""C9——碳捕集约束。

当场景中启用了 ``CarbonCaptureUnit`` 时激活。
添加再生热和电力消耗变量。

约束实现从 ``physics/capture_unit.py`` 的 ``add_to_model()`` 迁入——
physics 层保留纯物理系数计算（``heat_demand_mw`` / ``electricity_demand_mw``
/ ``recovered_heat_mw``），Pyomo 约束构建归属 optimization/constraints/。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("carbon_capture")
def add_carbon_capture_constraints(
    model: pyo.ConcreteModel, config: Config, model_input: ModelInput
) -> None:
    """Add carbon capture parasitic load and heat recovery constraints.

    Creates per-timestep variables for CO2 capture rate and links them
    to the model's emission sources via the heat balance.  Recovered
    heat is added to the thermal balance as a negative heat demand.
    """
    import pyomo.environ as pyo

    if not hasattr(model, "_capture_unit"):
        return

    unit = model._capture_unit

    if not hasattr(unit, "capture_rate"):
        return

    # CO2 capture rate [tCO2/h] per zone, proportional to emission output.
    model.x_capture_rate = pyo.Var(
        model.T, model.Z, domain=pyo.NonNegativeReals,
    )

    # Capture rate = capture_rate * actual CO2 output.
    # Emission per source follows the same calibre as the emission objective
    # (objectives.py): emission_factor / efficiency per unit of heat output.
    def _capture_limit_rule(m: pyo.ConcreteModel, t: object, z: object) -> object:
        total_emission = sum(
            m.x_out[t, i, z]
            * pyo.value(m.emission_factor[i])
            / (
                pyo.value(m.efficiency[i])
                if hasattr(m, "efficiency") and pyo.value(m.efficiency[i]) > 0
                else 1.0
            )
            for i in m.I
            if hasattr(m, "emission_factor") and pyo.value(m.emission_factor[i]) > 0
        )
        return m.x_capture_rate[t, z] <= unit.capture_rate * total_emission

    model._capture_rate_limit = pyo.Constraint(
        model.T, model.Z, rule=_capture_limit_rule,
    )

    # Parasitic heat demand from regeneration (reduces net heat supply).
    model.capture_heat = pyo.Var(model.T, model.Z, domain=pyo.NonNegativeReals)

    def _capture_heat_parasitic_rule(m: pyo.ConcreteModel, t: object, z: object) -> object:
        return m.capture_heat[t, z] == unit.heat_demand_mw(m.x_capture_rate[t, z])

    model._capture_heat_parasitic = pyo.Constraint(
        model.T, model.Z, rule=_capture_heat_parasitic_rule,
    )

    # Recovered heat variable
    model.capture_recovered_heat = pyo.Var(
        model.T, model.Z, domain=pyo.NonNegativeReals,
    )

    def _capture_heat_recovery_rule(m: pyo.ConcreteModel, t: object, z: object) -> object:
        return (
            m.capture_recovered_heat[t, z]
            == unit.recovered_heat_mw(m.x_capture_rate[t, z])
        )

    model._capture_heat_recovery = pyo.Constraint(
        model.T, model.Z, rule=_capture_heat_recovery_rule,
    )
