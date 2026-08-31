"""㶲效率后处理——按品位/技术/时段分解 + 储热品位-时间分析 + 系统级㶲效率。

纯函数：接受 result dict，返回 dataclass 或 dict[str, float]。
零 Pyomo 依赖。消费方：API 层（㶲 Sankey 数据、储能诊断）。

系统级㶲效率（``system_exergy_efficiency_full``）基于 Lin et al. (2026) Eq. 16：
- 输入侧㶲：``Ex_in = Σ_t Σ_i P_out[i,t] × (1 - T_amb[t] / (T_max[i] + 273.15))``
- 输出侧㶲：``Ex_out = Σ_t D_total[t] × (1 - T_amb[t] / (t_req[t] + 273.15))``
- 系统㶲效率：``η_ex = Ex_out / Ex_in``

参考文献
--------
- 㶲核算：``docs/derivations/physics/G1-exergy-efficiency.md``（计划中）
- TCES 品位-时间模型：``docs/derivations/physics/G2-tces-grade-time.md``（计划中）
- 品位分类：``docs/design/key-assumptions.md`` § temperature grades
- Lin et al. (2026) Eq. 16 — 系统㶲效率定义
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

# =============================================================================
# 㶲效率
# =============================================================================


def exergy_efficiency_by_grade(result: dict[str, Any], config: Any = None) -> dict[str, float]:
    """Compute exergy efficiency for each temperature grade.

    Parameters
    ----------
    result : dict
        Must contain float keys: ``"exergy_input_high"``,
        ``"exergy_input_medium"``, ``"exergy_input_low"``,
        ``"exergy_output_high"``, ``"exergy_output_medium"``,
        ``"exergy_output_low"`` (all MWh).
    config : Any, optional
        Reserved for future use.

    Returns
    -------
    dict[str, float]
        Efficiency per grade: ``{"high": η, "medium": η, "low": η}``.
    """
    return {
        "high": _safe_ratio(result["exergy_output_high"], result["exergy_input_high"]),
        "medium": _safe_ratio(result["exergy_output_medium"], result["exergy_input_medium"]),
        "low": _safe_ratio(result["exergy_output_low"], result["exergy_input_low"]),
    }


def exergy_efficiency_by_tech(result: dict[str, Any], config: Any = None) -> dict[str, float]:
    """Compute exergy efficiency per technology.

    Parameters
    ----------
    result : dict
        Must contain ``"exergy_input_by_tech"`` and
        ``"exergy_output_by_tech"``, both ``dict[str, float]`` (MWh).
    config : Any, optional
        Reserved for future use.

    Returns
    -------
    dict[str, float]
        Efficiency per technology ID.
    """
    input_by_tech = result["exergy_input_by_tech"]
    output_by_tech = result["exergy_output_by_tech"]
    return {
        tech: _safe_ratio(output_by_tech.get(tech, 0.0), input_by_tech.get(tech, 0.0))
        for tech in input_by_tech
    }


def exergy_efficiency_by_period(result: dict[str, Any], config: Any = None) -> dict[str, float]:
    """Compute exergy efficiency per time period (month or season).

    Parameters
    ----------
    result : dict
        Must contain ``"exergy_by_period"``: ``dict[str, dict]`` where each
        inner dict has ``"input"`` and ``"output"`` float keys (MWh).
    config : Any, optional
        Reserved for future use.

    Returns
    -------
    dict[str, float]
        Efficiency per period key.
    """
    periods = result["exergy_by_period"]
    return {p: _safe_ratio(d["output"], d["input"]) for p, d in periods.items()}


def _safe_ratio(output: float, input_: float) -> float:
    """Return output / input, or 0.0 if input is zero."""
    if input_ <= 0:
        return 0.0
    ratio = output / input_
    return float(max(0.0, min(1.0, ratio)))


# =============================================================================
# 系统级㶲效率（Lin et al. 2026 Eq. 16）
# =============================================================================


def system_exergy_efficiency_full(
    dispatch: dict[str, np.ndarray],
    demand_total: np.ndarray,
    source_t_max: dict[str, float],
    t_req: np.ndarray,
    t_ambient: np.ndarray,
) -> float:
    """系统级㶲效率 = 需求侧㶲 / 输入侧㶲。

    基于 Lin et al. (2026) Eq. 16，使用逐时需求侧温度 ``t_req[t]``
    （由 ``HeatingCurve.t_supply(T_amb)`` 决定）和热源最大温度 ``T_max[i]``。

    Parameters
    ----------
    dispatch : dict[str, np.ndarray]
        ``{source_id: [T] MW}`` — 各源逐时出力。
    demand_total : np.ndarray
        ``[T] MW`` — 系统总需求（全 zone 求和）。
    source_t_max : dict[str, float]
        ``{source_id: °C}`` — 各源最大供水温度。
    t_req : np.ndarray
        ``[T] °C`` — 逐时需求侧温度（``HeatingCurve.t_supply(T_amb)``）。
    t_ambient : np.ndarray
        ``[T] °C`` — 逐时室外温度。

    Returns
    -------
    float
        系统㶲效率 η_ex ∈ [0, 1]。分母为零时返回 0.0。

    Notes
    -----
    物理公式：

    .. math::

        E_{x,in} = \\sum_t \\sum_i P_{out}[i,t] \\times
                   \\left(1 - \\frac{T_{amb}[t]}{T_{max}[i] + 273.15}\\right)

        E_{x,out} = \\sum_t D_{total}[t] \\times
                    \\left(1 - \\frac{T_{amb}[t]}{t_{req}[t] + 273.15}\\right)

        \\eta_{ex} = E_{x,out} / E_{x,in}

    所有温度计算使用开尔文（+ 273.15）。卡诺因子 =
    ``1 - T_ambient / T_working``（均为开尔文）。
    """
    if len(demand_total) == 0 or len(t_ambient) == 0 or len(t_req) == 0:
        return 0.0

    t_amb_k = t_ambient + 273.15  # [T] K

    # 输入侧㶲：Σ_t Σ_i P_out[i,t] × (1 - T_amb[t] / (T_max[i] + 273.15))
    ex_in = 0.0
    for src_id, power in dispatch.items():
        t_max_c = source_t_max.get(src_id)
        if t_max_c is None:
            continue
        t_max_k = t_max_c + 273.15
        if t_max_k <= 0.0:
            continue
        carnot = 1.0 - t_amb_k / t_max_k  # [T] 逐时卡诺因子
        ex_in += float(np.sum(power * carnot))

    if ex_in <= 0.0:
        return 0.0

    # 输出侧㶲：Σ_t D_total[t] × (1 - T_amb[t] / (t_req[t] + 273.15))
    t_req_k = t_req + 273.15  # [T] K
    # 避免除零：t_req_k <= 0 时卡诺因子置 0（物理上不合理，保守处理）
    carnot_out = np.where(t_req_k > 0.0, 1.0 - t_amb_k / t_req_k, 0.0)
    ex_out = float(np.sum(demand_total * carnot_out))

    return float(max(0.0, min(1.0, ex_out / ex_in)))


def system_exergy_components(
    dispatch: dict[str, np.ndarray],
    demand_total: np.ndarray,
    source_t_max: dict[str, float],
    t_req: np.ndarray,
    t_ambient: np.ndarray,
) -> dict[str, float]:
    """系统级㶲效率 + 输入/输出㶲分量（MWh）。

    与 ``system_exergy_efficiency_full`` 同口径，但返回完整的
    ``{efficiency, ex_input_mwh, ex_output_mwh}`` 三元组，
    供分析层/报告消费。

    Parameters
    ----------
    dispatch : dict[str, np.ndarray]
        ``{source_id: [T] MW}`` — 各源逐时出力。
    demand_total : np.ndarray
        ``[T] MW`` — 系统总需求（全 zone 求和）。
    source_t_max : dict[str, float]
        ``{source_id: °C}`` — 各源最大供水温度。
    t_req : np.ndarray
        ``[T] °C`` — 逐时需求侧温度。
    t_ambient : np.ndarray
        ``[T] °C`` — 逐时室外温度。

    Returns
    -------
    dict[str, float]
        ``{"efficiency": η_ex, "ex_input_mwh": Ex_in, "ex_output_mwh": Ex_out}``。
    """
    if len(demand_total) == 0 or len(t_ambient) == 0 or len(t_req) == 0:
        return {"efficiency": 0.0, "ex_input_mwh": 0.0, "ex_output_mwh": 0.0}

    t_amb_k = t_ambient + 273.15

    ex_in = 0.0
    for src_id, power in dispatch.items():
        t_max_c = source_t_max.get(src_id)
        if t_max_c is None:
            continue
        t_max_k = t_max_c + 273.15
        if t_max_k <= 0.0:
            continue
        carnot = 1.0 - t_amb_k / t_max_k
        ex_in += float(np.sum(power * carnot))

    t_req_k = t_req + 273.15
    carnot_out = np.where(t_req_k > 0.0, 1.0 - t_amb_k / t_req_k, 0.0)
    ex_out = float(np.sum(demand_total * carnot_out))

    eta = float(max(0.0, min(1.0, ex_out / ex_in))) if ex_in > 0.0 else 0.0
    return {"efficiency": eta, "ex_input_mwh": ex_in, "ex_output_mwh": ex_out}


# =============================================================================
# 储热品位-时间分析（原 exergy_storage.py）
# =============================================================================


@dataclass
class GradeTimeMatrix:
    """Grade-time decomposition of thermal output.

    Each band is a 1-D array of length |T| representing the hourly
    thermal output at that temperature grade [MW].

    Attributes
    ----------
    high_band : np.ndarray
        Output from high-grade sources (>=90 deg C), shape (T,).
    medium_band : np.ndarray
        Output from medium-grade sources (60--90 deg C), shape (T,).
    low_band : np.ndarray
        Output from low-grade sources (<=60 deg C), shape (T,).
    tces_charge : np.ndarray
        TCES charging power, shape (T,) — extracted from dispatch if
        present, otherwise zeros.
    """

    high_band: np.ndarray
    medium_band: np.ndarray
    low_band: np.ndarray
    tces_charge: np.ndarray


def grade_time_map(dispatch: dict[str, Any]) -> GradeTimeMatrix:
    """Construct the grade-time matrix from dispatch data.

    Parameters
    ----------
    dispatch : dict
        Must contain ``"high_grade_output"``, ``"medium_grade_output"``,
        ``"low_grade_output"`` (each ``list[float]``, MW).  May contain
        ``"tces_charge_mw"`` (``list[float]``) — defaults to zeros.

    Returns
    -------
    GradeTimeMatrix
    """
    high = np.asarray(dispatch.get("high_grade_output", []), dtype=float)
    medium = np.asarray(dispatch.get("medium_grade_output", []), dtype=float)
    low = np.asarray(dispatch.get("low_grade_output", []), dtype=float)
    tces = np.asarray(dispatch.get("tces_charge_mw", [0.0] * len(high)), dtype=float)
    return GradeTimeMatrix(
        high_band=high,
        medium_band=medium,
        low_band=low,
        tces_charge=tces,
    )


def tces_charging_penalty(
    dispatch_tces: dict[str, Any], dispatch_ptes: dict[str, Any]
) -> dict[str, float]:
    """Compare TCES and PTES charging losses over the period.

    Charging loss = total charge energy - total discharge energy.
    This is a simplified estimate; RTE-based loss accounting is more
    precise but requires storage model parameters.

    Parameters
    ----------
    dispatch_tces : dict
        Must contain ``"tces_charge_mw"`` and ``"tces_discharge_mw"``
        (``list[float]``, MW).
    dispatch_ptes : dict
        Must contain ``"ptes_charge_mw"`` and ``"ptes_discharge_mw"``
        (``list[float]``, MW).

    Returns
    -------
    dict[str, float]
        Keys: ``"tces_charging_loss_mwh"``, ``"ptes_charging_loss_mwh"``,
        ``"tces_rte_estimate"``, ``"ptes_rte_estimate"``.
    """
    tces_charge = float(sum(dispatch_tces.get("tces_charge_mw", [])))
    tces_discharge = float(sum(dispatch_tces.get("tces_discharge_mw", [])))
    ptes_charge = float(sum(dispatch_ptes.get("ptes_charge_mw", [])))
    ptes_discharge = float(sum(dispatch_ptes.get("ptes_discharge_mw", [])))

    tces_loss = max(0.0, tces_charge - tces_discharge)
    ptes_loss = max(0.0, ptes_charge - ptes_discharge)

    return {
        "tces_charging_loss_mwh": tces_loss,
        "ptes_charging_loss_mwh": ptes_loss,
        "tces_rte_estimate": tces_discharge / tces_charge if tces_charge > 0 else 0.0,
        "ptes_rte_estimate": ptes_discharge / ptes_charge if ptes_charge > 0 else 0.0,
    }


def high_grade_utilization(
    dispatch: dict[str, Any], high_grade_ids: list[str] | None = None
) -> float:
    """Fraction of total heat output from high-grade sources.

    Parameters
    ----------
    dispatch : dict[str, list[float]]
        Per-source hourly output [MW].
    high_grade_ids : list[str] or None
        Source IDs classified as high-grade (>=90 deg C).  If ``None`` or
        empty, returns 0.0.

    Returns
    -------
    float
        High-grade utilisation fraction in [0, 1].
    """
    high_grade_ids = high_grade_ids or []
    total_all = sum(sum(v) for v in dispatch.values())
    if total_all <= 0:
        return 0.0
    total_high = sum(sum(dispatch[sid]) for sid in high_grade_ids if sid in dispatch)
    return total_high / total_all
