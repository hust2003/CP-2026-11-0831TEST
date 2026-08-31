"""过供热/欠供热室内温度指标（后验校验带）。

纯函数：逐时室内温度序列 → 过供热/欠供热小时数、供热季加权时长、最大
偏差、per-zone 汇总 JSON（答辩图表数据源）。零 Pyomo 依赖——analysis/
规则：data in, numbers out。

校验带语义（S5 spec v2 钉死）
------------------------------
本模块的 ``T_upper``/``T_lower``（默认 24/18°C）是**后验校验带**——用于
/validate 闭环后评估仿真室内温度是否落在工程合理区间。它与 LP 舒适约束
C7（``ComfortConfig`` 默认 [18, 22]°C，contracts/scenario.py）是两套语义，
不混用：C7 是优化时的硬约束区间，校验带是仿真后的验收区间。

供热季加权时长（v2）：默认**纯小时数**（``weights=None``）；传入逐时权重
时按权重累加（每时 1h 的推广，为 cluster_weights 口径预留）。

边界语义：``T > t_upper`` 计过供热、``T < t_lower`` 计欠供热——严格不等，
恰在边界不算越限。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


def oversupply_hours(
    temps: Sequence[float],
    t_upper: float = 24.0,
) -> int:
    """过供热小时数——``T_indoor(t) > t_upper`` 的时数。

    Parameters
    ----------
    temps : Sequence[float]
        逐时室内温度序列 [°C]。
    t_upper : float
        校验带上界 [°C]（默认 24.0）。

    Returns
    -------
    int
        过供热小时数（严格大于上界）。
    """
    return sum(1 for v in temps if v > t_upper)


def undersupply_hours(
    temps: Sequence[float],
    t_lower: float = 18.0,
) -> int:
    """欠供热小时数——``T_indoor(t) < t_lower`` 的时数。

    Parameters
    ----------
    temps : Sequence[float]
        逐时室内温度序列 [°C]。
    t_lower : float
        校验带下界 [°C]（默认 18.0）。

    Returns
    -------
    int
        欠供热小时数（严格小于下界）。
    """
    return sum(1 for v in temps if v < t_lower)


def weighted_hours(
    temps: Sequence[float],
    weights: Sequence[float] | None = None,
) -> float:
    """供热季加权时长 [h]——v2 钉死默认纯小时数。

    Parameters
    ----------
    temps : Sequence[float]
        逐时室内温度序列 [°C]（长度 = 供热季小时数）。
    weights : Sequence[float] or None
        逐时权重（如 cluster_weights 口径）；``None`` 时每时计 1h。

    Returns
    -------
    float
        加权时长 [h]。
    """
    if weights is None:
        return float(len(temps))
    if len(weights) != len(temps):
        raise ValueError(
            f"weights length {len(weights)} != temps length {len(temps)}"
        )
    return float(sum(weights))


def max_deviation(
    temps: Sequence[float],
    t_upper: float = 24.0,
    t_lower: float = 18.0,
) -> float:
    """最大偏差——越出校验带的最大幅度（过供热/欠供热双向取大）。

    Parameters
    ----------
    temps : Sequence[float]
        逐时室内温度序列 [°C]。
    t_upper : float
        校验带上界 [°C]（默认 24.0）。
    t_lower : float
        校验带下界 [°C]（默认 18.0）。

    Returns
    -------
    float
        最大偏差 [°C]；全部在带内时为 0.0。
    """
    worst = 0.0
    for v in temps:
        over = v - t_upper
        under = t_lower - v
        worst = max(worst, over, under)
    return worst if worst > 0.0 else 0.0


def zone_summary(
    zone_temps: Mapping[str, Sequence[float]],
    t_upper: float = 24.0,
    t_lower: float = 18.0,
) -> dict[str, Any]:
    """per-zone 过供热/欠供热指标 + 汇总 JSON（答辩图表数据源）。

    Parameters
    ----------
    zone_temps : Mapping[str, Sequence[float]]
        分区逐时室内温度序列 ``{zone_id: [T_0, T_1, ...]}`` [°C]。
    t_upper : float
        校验带上界 [°C]（默认 24.0）。
    t_lower : float
        校验带下界 [°C]（默认 18.0）。

    Returns
    -------
    dict
        结构：

        - ``t_upper`` / ``t_lower`` : 校验带边界 [°C]。
        - ``zones`` : ``{zone_id: {...}}``，每区含 ``oversupply_hours`` /
          ``undersupply_hours`` / ``max_overshoot_c`` / ``max_undershoot_c`` /
          ``min_temp`` / ``max_temp`` / ``mean_temp`` / ``first_violation_h`` /
          ``last_violation_h``（首个/最末越限小时 0-indexed，带内为 ``None``
          的定位信息）。空序列的分区不产生条目。
        - ``total`` : 汇总——``total_hours``（Σ 分区小时数）/
          ``oversupply_hours`` / ``undersupply_hours`` / ``in_band_ratio``
          （目标区间命中率）/ ``max_overshoot_c`` / ``max_undershoot_c``。
    """
    zones: dict[str, dict[str, Any]] = {}
    total_hours = 0
    total_over = 0
    total_under = 0
    total_over_dev = 0.0
    total_under_dev = 0.0

    for z, temps in zone_temps.items():
        if not temps:
            continue
        over_h = oversupply_hours(temps, t_upper)
        under_h = undersupply_hours(temps, t_lower)
        max_over = max((v - t_upper for v in temps if v > t_upper), default=0.0)
        max_under = max((t_lower - v for v in temps if v < t_lower), default=0.0)
        viol_h = [i for i, v in enumerate(temps) if v > t_upper or v < t_lower]
        zones[z] = {
            "oversupply_hours": over_h,
            "undersupply_hours": under_h,
            "max_overshoot_c": max_over,
            "max_undershoot_c": max_under,
            "min_temp": float(min(temps)),
            "max_temp": float(max(temps)),
            "mean_temp": float(sum(temps) / len(temps)),
            "first_violation_h": viol_h[0] if viol_h else None,
            "last_violation_h": viol_h[-1] if viol_h else None,
        }
        total_hours += len(temps)
        total_over += over_h
        total_under += under_h
        total_over_dev = max(total_over_dev, max_over)
        total_under_dev = max(total_under_dev, max_under)

    in_band_ratio = 1.0
    if total_hours > 0:
        in_band_ratio = (total_hours - total_over - total_under) / total_hours

    return {
        "t_upper": t_upper,
        "t_lower": t_lower,
        "zones": zones,
        "total": {
            "total_hours": total_hours,
            "oversupply_hours": total_over,
            "undersupply_hours": total_under,
            "in_band_ratio": in_band_ratio,
            "max_overshoot_c": total_over_dev,
            "max_undershoot_c": total_under_dev,
        },
    }
