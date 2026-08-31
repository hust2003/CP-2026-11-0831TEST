"""生物质供应链约束（§5B.4）。

生物质热源受物理边界约束：
- 年度总量上限：Σ_t x_out[t,i,z] · Δt ≤ biomass_annual_mwh[i]
- 月度可用性系数：x_out[t,i,z] ≤ availability[month(t)] · x_capacity[i,z]

仅当 config.techno_economic.source_params 中对应热源设置了
``biomass_annual_mwh`` 时激活。

参考文献
--------
§5B.4 — 场景二生物质供应链约束。收运半径 ~50–100 km 经济半径、
季节性供应波动（秋收后秸秆集中供应）。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("biomass_supply")
def add_biomass_supply_constraints(
    model: pyo.ConcreteModel, config: Config, model_input: ModelInput
) -> None:
    """生物质供应约束——年度总量上限。

    对每个设置了 biomass_annual_mwh 的生物质热源，限制其全年
    总产热量不超过年度可用总量。
    """
    import pyomo.environ as pyo

    if not hasattr(model, "_biomass_caps"):
        return

    caps = model._biomass_caps  # dict: source_id -> annual_mwh

    def _annual_cap_rule(m: pyo.ConcreteModel, i: object) -> object:
        """Σ_t,z x_out[t,i,z] · Δt_h ≤ annual_mwh[i]。

        假设每个 timestep 代表 1 小时（Δt = 1 h）。
        求和覆盖全部时间步与 zone——年度总量跨 zone 共享上限。
        """
        return sum(
            m.x_out[t, i, z] for t in m.T for z in m.Z
        ) <= caps[i]

    model.biomass_annual_cap = pyo.Constraint(
        list(caps.keys()), rule=_annual_cap_rule
    )
