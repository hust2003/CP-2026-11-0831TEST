"""运行性能指标——容量因子、可再生能源渗透率、储能利用率、均一性指数。

纯函数：接受 dict[str, Any] 输入，返回 dict[str, Any] 或 float。零 Pyomo 依赖。
消费方：API 层与前端图表。

参考文献
--------
- 容量因子定义：``docs/derivations/algorithm/14-metrics.md``（计划中）
- Marquant 2017 — HI（均一性指数）+ 负荷规模联合权重
"""

from __future__ import annotations

from typing import Any

import numpy as np


def capacity_factor(dispatch: dict[str, Any], capacities: dict[str, Any]) -> dict[str, float]:
    """Compute capacity factor for each heat source.

    Capacity factor = mean hourly output / installed capacity.
    If installed capacity is zero, returns 0.0 for that source.

    Parameters
    ----------
    dispatch : dict[str, list[float]]
        Per-source hourly output [MW].  Each value is a list of |T| floats.
    capacities : dict[str, float]
        Per-source installed capacity [MW].

    Returns
    -------
    dict[str, float]
        Capacity factor per source, each in [0, 1].
    """
    result = {}
    for src_id, output in dispatch.items():
        cap = float(capacities.get(src_id, 0.0))
        if cap <= 0:
            result[src_id] = 0.0
        else:
            result[src_id] = float(sum(output) / len(output) / cap)
    return result


def renewable_penetration(
    dispatch: dict[str, Any], renewable_ids: list[str] | None = None, config: Any = None
) -> float:
    """Compute renewable energy penetration fraction.

    Penetration = total renewable heat output / total heat output.
    Both summed over all timesteps.

    Parameters
    ----------
    dispatch : dict[str, list[float]]
        Per-source hourly output [MW].
    renewable_ids : list[str] or None
        Source IDs considered renewable.  If ``None``, returns 0.0.
    config : Any, optional
        Reserved for future auto-detection of renewable sources from
        ``config.techno_economic.source_params``.

    Returns
    -------
    float
        Renewable penetration fraction in [0, 1].
    """
    renewable_ids = renewable_ids or []
    total_all = sum(sum(v) for v in dispatch.values())
    if total_all <= 0:
        return 0.0
    total_renewable = sum(sum(dispatch[rid]) for rid in renewable_ids if rid in dispatch)
    return total_renewable / total_all


def thermal_homogeneity_index(
    demand_profiles: dict[str, list[float]],
) -> dict[str, float]:
    """Compute thermal complementarity index (HI) per zone.

    HI measures demand complementarity between zones — high HI means
    the zone's peak demand occurs at different times from peers
    (anti-correlated), enabling capacity sharing and lower total
    installed capacity.  Low HI means synchronized peaks (no sharing
    benefit).

    HI(z) = mean((1 − ρ(z, z')) / 2) over all z' ≠ z, where ρ is Pearson
    correlation.  Range [0, 1].

    - HI ≈ 1: perfectly anti-correlated (peak at different times) —
      maximum complementarity, best for microgrid sharing.
    - HI ≈ 0.5: uncorrelated — moderate complementarity.
    - HI ≈ 0: perfectly synchronized (peak together) — no sharing benefit.

    References: Marquant 2017 — HI + 负荷规模联合权重.

    Parameters
    ----------
    demand_profiles : dict[str, list[float]]
        Per-zone hourly demand [MW].

    Returns
    -------
    dict[str, float]
        ``{zone_id: hi_score}`` — average complementarity for each zone
        vs all others.  Higher = more complementary (better for sharing).
    """
    zones = list(demand_profiles.keys())
    n = len(zones)
    if n == 0:
        return {}

    profiles = {z: np.asarray(demand_profiles[z], dtype=np.float64) for z in zones}

    result: dict[str, float] = {}
    for i, z1 in enumerate(zones):
        hi_sum = 0.0
        count = 0
        for j, z2 in enumerate(zones):
            if i == j:
                continue
            p1, p2 = profiles[z1], profiles[z2]
            std1, std2 = np.std(p1), np.std(p2)
            if std1 < 1e-9 or std2 < 1e-9:
                hi_sum += 0.5  # flat profile = uncorrelated baseline
            else:
                corr = np.corrcoef(p1, p2)[0, 1]
                hi_sum += (1.0 - corr) / 2.0
            count += 1
        result[z1] = hi_sum / count if count > 0 else 0.5

    return result


def storage_utilization(soc_trajectory: dict[str, Any]) -> dict[str, float]:
    """Compute storage utilisation from state-of-charge trajectory.

    Utilisation = mean SOC / max SOC over the period.  If the trajectory
    is flat or max is zero, returns the mean value.

    Parameters
    ----------
    soc_trajectory : dict[str, list[float]]
        Per-storage hourly state-of-charge [MWh] or normalised [0–1].

    Returns
    -------
    dict[str, float]
        Utilisation per storage, each in [0, 1].
    """
    result = {}
    for sto_id, soc in soc_trajectory.items():
        if not soc:
            result[sto_id] = 0.0
            continue
        max_soc = max(soc)
        if max_soc <= 0:
            result[sto_id] = 0.0
        else:
            result[sto_id] = float(sum(soc) / len(soc) / max_soc)
    return result
