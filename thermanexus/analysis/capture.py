"""碳捕集与封存（CCS）经济分析。

纯函数：接受 result dict，返回 dataclass 或 float。
零 Pyomo 依赖。消费方：API 层。

参考文献
--------
- MAC 曲线方法：``docs/derivations/algorithm/17-mac-curve.md``（计划中）
- CCS 热集成：``docs/derivations/physics/H1-carbon-capture.md``（计划中）
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class MACCurve:
    """Marginal abatement cost curve.

    Attributes
    ----------
    emission : list[float]
        Emission levels [tCO₂], descending (from least to most abatement).
    mac : list[float]
        Marginal abatement cost at each emission level [CNY/tCO₂].
        Monotonically non-decreasing (diminishing returns to abatement).
    """

    emission: list[float]
    mac: list[float]


def marginal_abatement_cost(pareto_results: list[dict[str, Any]]) -> MACCurve:
    """Compute MAC curve from a Pareto front (cost vs emission).

    The Pareto front must be sorted by emission descending (cost ascending).
    MACᵢ = (costᵢ₊₁ − costᵢ) / (emissionᵢ − emissionᵢ₊₁) for each
    adjacent pair.

    Parameters
    ----------
    pareto_results : list[dict]
        Each dict must contain ``"total_cost"`` (float, CNY) and
        ``"total_emission_tco2"`` (float, tCO₂).  Sorted by emission
        descending.

    Returns
    -------
    MACCurve
    """
    n = len(pareto_results)
    if n < 2:
        return MACCurve(emission=[], mac=[])

    emission_vals: list[float] = []
    mac_vals: list[float] = []

    for i in range(n - 1):
        delta_e = (
            pareto_results[i]["total_emission_tco2"]
            - pareto_results[i + 1]["total_emission_tco2"]
        )
        delta_c = (
            pareto_results[i + 1]["total_cost"]
            - pareto_results[i]["total_cost"]
        )
        if delta_e <= 0:
            continue  # skip degenerate or flat segments
        mac_vals.append(delta_c / delta_e)
        emission_vals.append(pareto_results[i + 1]["total_emission_tco2"])

    return MACCurve(emission=emission_vals, mac=mac_vals)


def heat_recovery_contribution(
    results_with: dict[str, Any], results_without: dict[str, Any]
) -> dict[str, float]:
    """Decompose the heat recovery contribution of carbon capture.

    Compares two scenarios — with and without CCS heat recovery — to
    quantify the net heat gain and the capture-originated heat fraction.

    Parameters
    ----------
    results_with : dict
        Must contain ``"heat_output_mwh"`` and ``"heat_from_capture_mwh"``.
    results_without : dict
        Must contain ``"heat_output_mwh"`` and ``"heat_from_capture_mwh"``.

    Returns
    -------
    dict[str, float]
        Keys: ``"net_heat_gain_mwh"``, ``"capture_heat_mwh"``,
        ``"base_heat_mwh"``.
    """
    heat_with = float(results_with["heat_output_mwh"])
    heat_without = float(results_without["heat_output_mwh"])
    capture_heat = float(results_with.get("heat_from_capture_mwh", 0.0))

    return {
        "net_heat_gain_mwh": heat_with - heat_without,
        "capture_heat_mwh": capture_heat,
        "base_heat_mwh": heat_without,
    }


def carbon_break_even(capture_results: dict[str, Any], economic_params: dict[str, Any]) -> float:
    """Compute the CO₂ price at which CCS breaks even (NPV = 0).

    Simplification: annualised cost / annual CO₂ captured.

    Parameters
    ----------
    capture_results : dict
        Must contain ``"capex_annual"``, ``"opex_annual"`` (CNY),
        ``"co2_captured_tpy"`` (tCO₂/year).
    economic_params : dict
        Must contain ``"discount_rate"`` and ``"lifetime_years"``
        (reserved for future NPV expansion).

    Returns
    -------
    float
        Break-even carbon price [CNY/tCO₂].  ``float("inf")`` if zero
        capture.
    """
    annual_cost = float(capture_results["capex_annual"]) + float(capture_results["opex_annual"])
    captured = float(capture_results["co2_captured_tpy"])
    if captured <= 0:
        return float("inf")
    return annual_cost / captured
