"""C1——容量约束。

``x_out[t,i,z] <= x_cap[i,z]``，其中 *x_cap* 为：
- ``x_new[i,z]``（投资 LP——决策变量）
- ``x_capacity[i,z]``（运行 LP / MPC——固定 Param）

同时读取 ``siting`` 约束和 ``TechnologyConfig.enabled``，
对不可用技术设零容量。
"""

from collections.abc import Iterable

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("capacity")
def add_capacity_constraints(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    """Add capacity constraints to *model*.

    For each timestep *t*, source *i*, and zone *z*:

        x_out[t,i,z] <= x_cap[i,z]

    where *x_cap* is the installed capacity variable (investment LP) or
    fixed parameter (operation LP / MPC).  Upper bounds on *x_new* are
    set from per-zone siting constraints and technology enable flags.
    """
    zone_map = {z.id: z for z in config.spatial.zones}
    tech_cfg = config.technologies

    def _existing_sources(source_ids: Iterable[str]) -> set[str]:
        """识别既有热源集合（source_type == "existing"）。

        既有热源已占用管网输送能力，不参与 C4 老化容量约束。
        """
        existing: set[str] = set()
        _te = getattr(config, "techno_economic", None)
        if _te is not None:
            for sid in source_ids:
                sp = _te.source_params.get(sid)
                if sp is not None and sp.source_type == "existing":
                    existing.add(sid)
        return existing

    def _capacity_var(m: pyo.ConcreteModel, i: str, z: str) -> object:
        """Return the capacity variable or param for source *i* in zone *z*."""
        if hasattr(m, "x_new"):
            return m.x_new[i, z]
        if hasattr(m, "x_capacity"):
            return m.x_capacity[i, z]
        raise AttributeError(
            "Model has neither x_new (investment) nor x_capacity (operation)"
        )

    def _cap_upper(i: str, z: str) -> float:
        """Compute capacity upper bound for source *i* in zone *z*."""
        zone = zone_map.get(z)
        if zone is None:
            return 0.0

        override = tech_cfg.sources.get(i)
        if override is None or not override.enabled:
            return 0.0

        siting = zone.siting
        if i == "solar_thermal" and siting.solar_max_mw is not None:
            return siting.solar_max_mw
        if i == "water_source_hp" and not siting.water_source_available:
            return 0.0
        if i == "industrial_waste_heat":
            return siting.waste_heat_max_mw
        return 1e9  # effectively unbounded

    def _capacity_rule(m: pyo.ConcreteModel, t: int, i: str, z: str) -> object:
        cap = _capacity_var(m, i, z)
        # S7: wind sources get an hourly availability upper bound —
        # x_out[wind,t] <= wind_capacity_factor[t] * x_cap[wind] (implicit
        # curtailment allowed: nothing forces output up to the bound).
        if hasattr(m, "wind_sources") and i in m.wind_sources:
            cap = m.wind_capacity_factor[t] * cap
        # S7 同款：溴化锂余热逐时上限（spec §4.1，2026-08-12）——x_out ≤
        # waste_heat_factor[t] × x_cap（余热白天多；外生逐时天花板，无下限）
        if hasattr(m, "waste_heat_sources") and i in m.waste_heat_sources:
            cap = m.waste_heat_factor[t] * cap
        return m.x_out[t, i, z] <= cap

    model.capacity_limit = pyo.Constraint(
        model.T, model.I, model.Z, rule=_capacity_rule
    )

    # Bind x_new upper bounds to siting caps
    if hasattr(model, "x_new"):
        for i in model.I:
            for z in model.Z:
                cap = _cap_upper(i, z)
                model.x_new[i, z].setub(cap)

        # C4 — 投资 LP 联动：老化管道容量上限 = 原容量 × aging_factor。
        # 新热源投资容量受限于既有管网经 C1 老化衰减后的可用品额：
        #   sum(x_new[i, z] for i in new_sources)
        #       <= existing_pipe_capacity[z] × pipe_aging_factor[z]
        # 既有热源（source_type == "existing"）已占用管网能力，不参与此项约束。
        # 仅在既有管网剩余能力 + 老化系数同时注入时激活。
        if hasattr(model, "_legacy_capacity") and hasattr(
            model, "_pipe_aging_factor"
        ):
            aging_new_sources = [
                i for i in model.I if i not in _existing_sources(model.I)
            ]
            if aging_new_sources:

                def _aging_capacity_rule(
                    m: pyo.ConcreteModel, z: object
                ) -> object:
                    return sum(
                        m.x_new[i, z] for i in aging_new_sources
                    ) <= m._legacy_capacity[z] * m._pipe_aging_factor[z]

                model.aging_capacity_limit = pyo.Constraint(
                    model.Z, rule=_aging_capacity_rule
                )
