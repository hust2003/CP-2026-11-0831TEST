"""过供热/欠供热 MWh 指标（Supply–Demand Gap）。

纯函数：逐时比较供热出力与热需求，输出过供热、欠供热的能量与小时数，
以及欠供热峰值缺口。零 Pyomo 依赖。消费方：API 层与前端图表。

字段对齐
--------
``orchestration.core.planning.run_operation_pipeline``：
``hourly_balance[t] = hourly_supply[t] - hourly_demand[t]``，其中
``hourly_supply`` 为逐时所有热源出力之和、``hourly_demand`` 为逐时
全区需求之和，均为 MW 级逐时序列（demand 已按 kW→MW 换算）。本模块
输入即这两个 MW 序列（或其同构数据），输出 MWh 级能量指标。
"""

from __future__ import annotations

from typing import Any

import numpy as np


def over_under_supply_mwh(
    hourly_supply: np.ndarray,
    hourly_demand: np.ndarray,
) -> dict[str, Any]:
    """Compute over-supply / under-supply energy and hour counts.

    Parameters
    ----------
    hourly_supply : np.ndarray
        Hourly total heat supply ``[T]`` in MW (all sources summed per
        timestep), aligned with
        :func:`orchestration.core.planning.run_operation_pipeline`
        ``hourly_supply``.
    hourly_demand : np.ndarray
        Hourly total heat demand ``[T]`` in MW (all zones summed per
        timestep), aligned with ``hourly_demand`` in the same route.

    Returns
    -------
    dict
        Keys:

        - ``over_supply_mwh`` : float — ``Σ_t max(0, s_t − d_t)`` [MWh].
        - ``under_supply_mwh`` : float — ``Σ_t max(0, d_t − s_t)`` [MWh].
        - ``over_hours`` : int — count of hours with ``s_t > d_t``.
        - ``under_hours`` : int — count of hours with ``d_t > s_t``.
        - ``balanced_mwh`` : float — ``Σ_t min(s_t, d_t)`` [MWh]: energy
          served and matched by demand.
        - ``peak_gap_mw`` : float — ``max(0, max(d) − max(s))`` [MW]:
          under-supply peak gap; 0 when the supply peak covers the demand
          peak.

    Notes
    -----
    Per-hour identity ``max(s, d) = min(s, d) + |s − d|`` (with
    ``over + under == Σ|s − d|``) gives the conservation check
    ``over + under + balanced == Σ_t max(s_t, d_t)``, equivalently
    ``over + balanced == Σ s`` and ``under + balanced == Σ d``.
    Hourly MW × 1 h = MWh.
    """
    supply = np.asarray(hourly_supply, dtype=np.float64).ravel()
    demand = np.asarray(hourly_demand, dtype=np.float64).ravel()
    if supply.shape != demand.shape:
        raise ValueError(
            f"shape mismatch: hourly_supply {supply.shape} vs hourly_demand {demand.shape}"
        )

    diff = supply - demand
    over_supply_mwh = float(np.maximum(diff, 0.0).sum())
    under_supply_mwh = float(np.maximum(-diff, 0.0).sum())
    balanced_mwh = float(np.minimum(supply, demand).sum())
    over_hours = int(np.count_nonzero(diff > 0))
    under_hours = int(np.count_nonzero(diff < 0))
    peak_gap_mw = 0.0
    if len(supply) > 0:
        peak_gap_mw = max(0.0, float(demand.max()) - float(supply.max()))

    return {
        "over_supply_mwh": over_supply_mwh,
        "under_supply_mwh": under_supply_mwh,
        "over_hours": over_hours,
        "under_hours": under_hours,
        "balanced_mwh": balanced_mwh,
        "peak_gap_mw": peak_gap_mw,
    }
