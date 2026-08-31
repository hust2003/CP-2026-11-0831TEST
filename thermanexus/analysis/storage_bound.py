"""储热容量下界分析（P2-A）。

基于充放电速率和持续时长计算最大储能容量界。
纯后处理——读 LP 结果中的充放电功率和 SOC，
计算理论最小储能容量需求。

参考文献
--------
Graves & Willems 2000 — GSM 储能下限分析。
"""

from __future__ import annotations


def storage_capacity_lower_bound(
    charge_profile_mw: list[float],
    discharge_profile_mw: list[float],
    rte: float = 0.85,
    self_discharge_rate: float = 0.002,
) -> dict[str, float]:
    """计算储能容量下界 [MWh]。

    通过累积净能量流的最大-最小差确定最小容量需求::

        SOC(t) = SOC(0) + Σ [rte·charge − discharge/(rte) − self_discharge]

        capacity_min = max(SOC) − min(SOC)

    Parameters
    ----------
    charge_profile_mw : list[float]
        充电功率时序 [MW]。
    discharge_profile_mw : list[float]
        放电功率时序 [MW]。
    rte : float
        往返效率 [0–1]。
    self_discharge_rate : float
        每小时自放电率 [0–1]。

    Returns
    -------
    dict[str, float]
        ``capacity_min_mwh``, ``max_soc_mwh``, ``min_soc_mwh``。
    """
    n = min(len(charge_profile_mw), len(discharge_profile_mw))
    if n == 0:
        return {
            "capacity_min_mwh": 0.0,
            "max_soc_mwh": 0.0,
            "min_soc_mwh": 0.0,
        }

    soc = 0.0
    soc_trace: list[float] = [0.0]
    for t in range(n):
        net = (
            rte * charge_profile_mw[t]
            - discharge_profile_mw[t] / max(rte, 1e-6)
        )
        soc = soc * (1.0 - self_discharge_rate) + net
        soc_trace.append(soc)

    max_soc = max(soc_trace)
    min_soc = min(soc_trace)

    return {
        "capacity_min_mwh": max_soc - min_soc,
        "max_soc_mwh": max_soc,
        "min_soc_mwh": min_soc,
    }
