"""基于逐 zone MILP 的热源站选址。

每个 zone 的热源站选址是一个独立 MILP——Z 个 zone 可完全并发运行。
既有站点固定不变；MILP 从候选站点中选择，以最小成本满足 zone 的热流量估计。

参考文献
----------
- 推导 14：热源站选址 MILP
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

import pyomo.environ as pyo

from thermanexus.profiling import profiling

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data-default loader (from data/config/default_siting.yaml)
# ---------------------------------------------------------------------------

_siting_cache: dict[str, Any] | None = None


def _load_siting_defaults() -> dict[str, Any]:
    """加载热源站选址默认值 YAML。"""
    global _siting_cache
    if _siting_cache is not None:
        return _siting_cache
    import yaml
    from pathlib import Path

    path = Path("data/config/default_siting.yaml")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        logger.warning("default_siting.yaml not found — using built-in fallbacks")
        raw = _BUILT_IN_SITING_FALLBACK
    except Exception as exc:
        logger.warning("Failed to load default_siting.yaml (%s) — using built-in fallbacks", exc)
        raw = _BUILT_IN_SITING_FALLBACK
    _siting_cache = raw if raw is not None else _BUILT_IN_SITING_FALLBACK
    return _siting_cache


_BUILT_IN_SITING_FALLBACK: dict[str, Any] = {
    "annual_cost_per_kw": {
        "coal_chp": 800.0,
        "gas_boiler": 400.0,
        "air_source_hp": 600.0,
        "water_source_hp": 700.0,
        "solar_thermal": 500.0,
        "industrial_waste_heat": 300.0,
        "biomass_boiler": 550.0,
        "electric_boiler": 350.0,
        "default": 500.0,
    },
    "default_zone_flow_mw": 100.0,
}



@dataclass
class HeatSourceCandidate:
    """A candidate heat source station site.

    Attributes
    ----------
    site_id : str
        Unique site identifier.
    lat : float
        Latitude in decimal degrees.
    lon : float
        Longitude in decimal degrees.
    allowed_technologies : list[str]
        Technology IDs that can be installed at this site.
    max_capacity_mw : float
        Maximum installable capacity at this site [MW].
    """

    site_id: str
    lat: float
    lon: float
    allowed_technologies: list[str]
    max_capacity_mw: float


@dataclass
class SelectedSite:
    """A selected heat source station result.

    Attributes
    ----------
    site_id : str
        Selected site identifier.
    technology : str
        Technology chosen for this site.
    capacity_mw : float
        Installed capacity [MW].
    estimated_annual_cost_CNY : float
        Estimated annualised cost [CNY/year].
    """

    site_id: str
    technology: str
    capacity_mw: float
    estimated_annual_cost_CNY: float  # noqa: N815


@profiling.profile("forge.siting")
def select_heat_source_sites(
    zone_id: str,
    candidates: list[HeatSourceCandidate],
    existing_sites: list[str],
    flow_estimates: dict[str, float],
    catalogue: dict[str, Any] | None = None,
) -> list[SelectedSite]:
    """Select heat source sites for one zone via MILP.

    Parameters
    ----------
    zone_id : str
        Zone identifier.
    candidates : list[HeatSourceCandidate]
        Candidate sites in this zone.
    existing_sites : list[str]
        Site IDs already committed (excluded from MILP decision).
    flow_estimates : dict[str, float]
        Estimated thermal flow demand per zone [MW].
    catalogue : dict[str, SourceParams] or None
        Techno-economic catalogue keyed by technology ID.  When provided,
        per-technology annual cost is derived from ``capex_CNY_per_kW``
        (CRF-annualised) + ``opex_fixed_CNY_per_kW_year``; otherwise the
        built-in fallback cost table is used.

    Returns
    -------
    list[SelectedSite]
        Selected sites with technology assignment and capacity.
    """
    # Filter out existing sites
    existing_set = set(existing_sites)
    new_candidates = [c for c in candidates if c.site_id not in existing_set]

    if not new_candidates:
        return []

    total_flow = flow_estimates.get(zone_id, 0.0)
    if total_flow <= 0.0:
        total_flow = _default_zone_flow_mw  # default_optimization.yaml

    # Collect all technologies across candidates
    all_techs: list[str] = []
    tech_to_idx: dict[str, int] = {}
    for c in new_candidates:
        for tech in c.allowed_technologies:
            if tech not in tech_to_idx:
                tech_to_idx[tech] = len(all_techs)
                all_techs.append(tech)

    if not all_techs:
        return []

    # Build MILP
    with profiling.timed("forge.siting.build"):
        m = pyo.ConcreteModel(f"source_siting_{zone_id}")
        m.I = pyo.Set(initialize=range(len(new_candidates)))
        m.J = pyo.Set(initialize=range(len(all_techs)))

        # Cost estimates: approximate CAPEX + OPEX annualised [CNY/kW/year].
        # Catalogue (SourceParams.capex/opex, CRF-annualised) takes precedence;
        # this table is the fallback when no catalogue entry exists.
        _siting_defaults = _load_siting_defaults()
        _fallback_annual_cost = _siting_defaults["annual_cost_per_kw"]
        _default_zone_flow_mw = _siting_defaults["default_zone_flow_mw"]

        def _annual_cost(tech: str) -> float:
            sp = catalogue.get(tech) if catalogue else None
            if sp is not None:
                n = int(getattr(sp, "lifetime_years", 20) or 20)
                r = 0.05
                crf = r * (1.0 + r) ** n / ((1.0 + r) ** n - 1.0)
                capex = float(getattr(sp, "capex_CNY_per_kW", 0.0) or 0.0)
                opex = float(
                    getattr(sp, "opex_fixed_CNY_per_kW_year", 0.0) or 0.0
                )
                return capex * crf + opex
            return _fallback_annual_cost.get(tech, _fallback_annual_cost.get("default", 500.0))

        tech_annual_cost: dict[str, float] = {
            t: _annual_cost(t) for t in all_techs
        }

        # Decision: x[i,j] = capacity at site i for technology j [MW]
        m.x = pyo.Var(m.I, m.J, domain=pyo.NonNegativeReals)

        # Objective: minimise annual cost
        m.obj = pyo.Objective(
            expr=sum(
                tech_annual_cost.get(all_techs[j], 500.0) * m.x[i, j]
                for i in m.I
                for j in m.J
            ),
            sense=pyo.minimize,
        )

        # Capacity constraint per site
        def site_cap_rule(m: pyo.ConcreteModel, i: int) -> pyo.Expression:
            return sum(m.x[i, j] for j in m.J) <= new_candidates[i].max_capacity_mw

        m.site_cap = pyo.Constraint(m.I, rule=site_cap_rule)

        # Technology availability: x[i,j] = 0 if tech j not allowed at site i
        def tech_avail_rule(
            m: pyo.ConcreteModel, i: int, j: int
        ) -> pyo.Expression | pyo.Constraint.Skip:
            if all_techs[j] not in new_candidates[i].allowed_technologies:
                return m.x[i, j] == 0
            return pyo.Constraint.Skip

        m.tech_avail = pyo.Constraint(m.I, m.J, rule=tech_avail_rule)

        # Total capacity must cover flow estimate (with 20% margin)
        def demand_rule(m: pyo.ConcreteModel) -> pyo.Expression:
            return sum(m.x[i, j] for i in m.I for j in m.J) >= total_flow * 1.2

        m.demand = pyo.Constraint(rule=demand_rule)

    # Solve
    with profiling.timed("forge.siting.solve"):
        t0 = time.perf_counter()
        solver = pyo.SolverFactory("appsi_highs")
        try:
            result = solver.solve(m, tee=False)
        except RuntimeError:
            return []  # infeasible — no site combination can meet demand
        logger.info(
            "Source siting MILP (%s): %s in %.1fs",
            zone_id, result.solver.termination_condition, time.perf_counter() - t0,
        )

    # Extract solution
    with profiling.timed("forge.siting.extract"):
        selected: list[SelectedSite] = []
        for i in range(len(new_candidates)):
            for j in range(len(all_techs)):
                val = pyo.value(m.x[i, j])
                if val is not None and val > 0.01:  # 10 kW threshold
                    cap = round(val, 2)
                    annual_cost = cap * tech_annual_cost.get(all_techs[j], 500.0)
                    selected.append(
                        SelectedSite(
                            site_id=new_candidates[i].site_id,
                            technology=all_techs[j],
                            capacity_mw=cap,
                            estimated_annual_cost_CNY=round(annual_cost, 1),
                        )
                    )

    return selected
