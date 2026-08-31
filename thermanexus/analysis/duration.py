"""全季负荷持续曲线（Load Duration Curve）指标。

纯函数：输入全季逐时负荷矩阵，聚合全区后按负荷降序排列，输出持续
曲线及其关键统计量（峰值、全季能量、累积能量占比）。零 Pyomo 依赖。
消费方：API 层与前端图表。

参考文献
--------
- 负荷持续曲线定义：供热/电力系统规划中按小时负荷从大到小排列的
  经典曲线，x 轴为小时序数、y 轴为负荷（供热规划通用定义）。
"""

from __future__ import annotations

from typing import Any

import numpy as np


def load_duration_curve(demand: np.ndarray) -> dict[str, Any]:
    """Compute the full-season load duration curve (LDC).

    Aggregates hourly demand across all zones (sum over zones), sorts the
    resulting hourly totals in descending order, and returns the sorted
    curve together with peak load, season energy and cumulative energy
    fraction.

    Parameters
    ----------
    demand : np.ndarray
        Full-season hourly demand matrix ``[T, Z]`` in MW, where ``T`` is
        the number of hourly timesteps (the *full* season chronology, not
        typical-day slices) and ``Z`` the number of zones.  A 1-D array
        ``[T]`` is accepted as a single-zone season.

    Returns
    -------
    dict
        Keys:

        - ``hours`` : list[int] — x-axis of the curve, ``[1 .. T]``
          (hours sorted by descending load; hour 1 is the peak hour).
        - ``load_mw`` : list[float] — hourly aggregated loads in
          descending order [MW].
        - ``peak_mw`` : float — max hourly aggregated load [MW]
          (== ``load_mw[0]`` when ``T > 0``).
        - ``energy_mwh`` : float — total season heat energy, ``Σ load``
          [MWh] (hourly MW × 1 h).
        - ``cdf`` : list[float] — cumulative share of season energy
          consumed by the first ``k`` hours, non-decreasing in ``[0, 1]``
          (``cdf[-1] == 1.0`` when ``T > 0``; all zeros for an
          all-zero season).
    """
    arr = np.asarray(demand, dtype=np.float64)
    if arr.ndim == 1:
        hourly = arr
    elif arr.ndim == 2:
        hourly = arr.sum(axis=1)
    else:
        raise ValueError(f"demand must be 1-D [T] or 2-D [T, Z], got shape {arr.shape}")

    n_hours = len(hourly)
    if n_hours == 0:
        return {
            "hours": [],
            "load_mw": [],
            "peak_mw": 0.0,
            "energy_mwh": 0.0,
            "cdf": [],
        }

    sorted_loads = np.sort(hourly)[::-1]
    total_energy = float(sorted_loads.sum())
    if total_energy > 0.0:
        cdf = (np.cumsum(sorted_loads) / total_energy).tolist()
    else:
        cdf = [0.0] * n_hours

    return {
        "hours": list(range(1, n_hours + 1)),
        "load_mw": sorted_loads.tolist(),
        "peak_mw": float(sorted_loads[0]),
        "energy_mwh": total_energy,
        "cdf": cdf,
    }
