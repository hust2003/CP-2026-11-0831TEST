"""排放后处理——总排放量与排放强度。

纯函数：接受 result dict[str, Any]，返回 float。零 Pyomo 依赖。
消费方：API 层与前端 EmissionChart。

参考文献
--------
- 排放核算：``docs/derivations/algorithm/13-emissions.md``（计划中）
"""

from __future__ import annotations

from typing import Any


def total_emissions(result: dict[str, Any], config: Any = None) -> float:
    """Return total CO₂ emissions.

    Parameters
    ----------
    result : dict[str, Any]
        Must contain ``"total_emission_tco2"`` (float, tCO₂).
    config : Any, optional
        Reserved for future use.

    Returns
    -------
    float
        Total CO₂ emission [tCO₂].
    """
    return float(result["total_emission_tco2"])


def emission_intensity(result: dict[str, Any], config: Any = None) -> float:
    """Compute emission intensity per unit of heat delivered.

    Parameters
    ----------
    result : dict[str, Any]
        Must contain ``"total_emission_tco2"`` (float, tCO₂) and
        ``"total_heat_delivered_mwh"`` (float, MWh).
    config : Any, optional
        Reserved for future use.

    Returns
    -------
    float
        Emission intensity [tCO₂ / MWh].

    Raises
    ------
    ValueError
        If ``total_heat_delivered_mwh`` is zero or negative.
    """
    emission = float(result["total_emission_tco2"])
    heat = float(result["total_heat_delivered_mwh"])
    if heat <= 0:
        raise ValueError("total_heat_delivered_mwh must be positive; got zero or negative")
    return emission / heat
