"""收入/利润分析——不同供热定价模型下的收益计算。

纯函数：接受 SolveResult + Config + PricingModel，返回 ProfitReport。
零 Pyomo 依赖。消费方：API 层与前端 RevenueChart。

定价模式
--------
- ``area``：按建筑面积收费（CNY/m²/年）—— 传统模式
- ``heat``：按供热量收费（CNY/MWh）—— 计量模式
- ``two_part``：两部制 = 基本费（按面积）+ 计量费（按热量）

参考文献
--------
- 供热定价政策：``ref/lecture/从规模扩张到系统重构-胡景童.md``
- 接口契约：``docs/superpowers/specs/2026-07-30-competition-differentiation-design.md``
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from thermanexus.optimization.solver import SolveResult

# ---------------------------------------------------------------------------
# Pricing model (local dataclass — mirrors contracts PricingModel from Step 1)
# ---------------------------------------------------------------------------


@dataclass
class PricingModel:
    """Heat pricing model for revenue calculation.

    Attributes
    ----------
    mode : ``"area"`` | ``"heat"`` | ``"two_part"``
        Pricing regime.
    area_CNY_per_m2_year : float
        Area-based charge [CNY/m²/year].  Used by ``area`` and ``two_part``.
    heat_CNY_per_MWh : float
        Heat metered charge [CNY/MWh].  Used by ``heat`` and ``two_part``.
    basic_charge_CNY_per_m2_year : float
        Basic charge in two-part tariff [CNY/m²/year].
    metered_charge_CNY_per_MWh : float
        Metered charge in two-part tariff [CNY/MWh].
    """

    mode: str = "area"
    area_CNY_per_m2_year: float = 25.0  # noqa: N815
    heat_CNY_per_MWh: float = 0.0  # noqa: N815
    basic_charge_CNY_per_m2_year: float = 0.0  # noqa: N815
    metered_charge_CNY_per_MWh: float = 0.0  # noqa: N815


# ---------------------------------------------------------------------------
# Report dataclass
# ---------------------------------------------------------------------------


@dataclass
class ProfitReport:
    """Revenue / cost / profit summary.

    Attributes
    ----------
    total_revenue_CNY : float
        Total annual revenue [CNY].
    total_cost_CNY : float
        Total annual cost [CNY] — from LP objective.
    profit_CNY : float
        ``revenue - cost`` [CNY].
    revenue_by_type : dict[str, float]
        Revenue breakdown by charge type, e.g. ``{"area": 1e6}`` or
        ``{"basic": 5e5, "metered": 3e5}``.
    """

    total_revenue_CNY: float  # noqa: N815
    total_cost_CNY: float  # noqa: N815
    profit_CNY: float  # noqa: N815
    revenue_by_type: dict[str, float]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def compute_profit_report(
    solve_result: SolveResult,
    scenario: Any,
    pricing: PricingModel,
    total_heat_mwh: float | None = None,
) -> ProfitReport:
    """计算收入/利润——纯函数，零 Pyomo。

    从 ``solve_result.objective`` 提取总成本，从 ``scenario`` 提取建筑
    面积，结合 ``pricing`` 模型计算收入。总供热量由调用层从求解后的
    model 中提取后通过 ``total_heat_mwh`` 传入（方案 B：最小改动，不修改
    SolveResult）。

    Parameters
    ----------
    solve_result : SolveResult
        LP 求解结果，提供 ``objective``（总成本）。
    scenario : Config
       顶层配置对象，用于提取总建筑面积。
    pricing : PricingModel
        定价模型。
    total_heat_mwh : float | None, optional
        总供热量 [MWh]。若为 ``None``，则按热量/两部制模式收入为零。

    Returns
    -------
    ProfitReport
    """
    total_cost = solve_result.objective or 0.0

    total_floor_m2 = _compute_total_floor_area(scenario)

    revenue = 0.0
    revenue_by_type: dict[str, float] = {}

    if pricing.mode == "area":
        rev = pricing.area_CNY_per_m2_year * total_floor_m2
        revenue += rev
        revenue_by_type["area"] = rev

    elif pricing.mode == "heat":
        if total_heat_mwh is not None and total_heat_mwh > 0:
            rev = pricing.heat_CNY_per_MWh * total_heat_mwh
            revenue += rev
            revenue_by_type["heat"] = rev

    elif pricing.mode == "two_part":
        basic = pricing.basic_charge_CNY_per_m2_year * total_floor_m2
        revenue_by_type["basic"] = basic
        revenue += basic
        if total_heat_mwh is not None and total_heat_mwh > 0:
            metered = pricing.metered_charge_CNY_per_MWh * total_heat_mwh
            revenue_by_type["metered"] = metered
            revenue += metered

    profit = revenue - total_cost

    return ProfitReport(
        total_revenue_CNY=revenue,
        total_cost_CNY=total_cost,
        profit_CNY=profit,
        revenue_by_type=revenue_by_type,
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _compute_total_floor_area(scenario: Any) -> float:
    """从 scenario 提取总建筑面积 [m²]。

    遍历 ``scenario.spatial.zones`` 下每个 zone 的
    ``building_archetypes``，累加 ``total_floor_area_m2``。
    """
    total = 0.0
    spatial = getattr(scenario, "spatial", None)
    if spatial is None:
        return total
    zones = getattr(spatial, "zones", None)
    if zones is None:
        return total
    for zone in zones:
        archetypes = getattr(zone, "building_archetypes", None)
        if archetypes is None:
            continue
        for ref in archetypes:
            total += float(getattr(ref, "total_floor_area_m2", 0.0))
    return total
