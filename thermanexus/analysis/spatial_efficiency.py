"""空间覆盖效率量化指标（§5B.2）。

纯后处理——读已有管段长度、管段热损、zone 数据，
不改 LP。输出三项综合指标：

- network_density (m/km²)：单位供热面积的管网总长度
- weighted_delivery_radius (km)：以热源容量加权的平均输配半径
- distribution_loss_ratio (%)：输配热损占总供热量的比例

参考文献
--------
§5B.2 — 赛题要求"提升系统的空间覆盖效率"需可比较的量化指标。
"""

from __future__ import annotations


def spatial_coverage_efficiency(
    pipe_lengths_m: dict[tuple[str, str], float],
    zone_areas_km2: dict[str, float],
    source_capacities_mw: dict[str, float],
    source_zones: dict[str, str],
    total_heat_supplied_mwh: float,
    total_heat_loss_mwh: float,
) -> dict[str, float]:
    """计算三项空间覆盖效率指标。

    Parameters
    ----------
    pipe_lengths_m : dict[tuple[str, str], float]
        管段长度 [MW]，键为 (from_zone, to_zone)。
    zone_areas_km2 : dict[str, float]
        各 zone 的供热面积 [km²]。
    source_capacities_mw : dict[str, float]
        各热源装机容量 [MW]。
    source_zones : dict[str, str]
        热源所在 zone 映射 {source_id: zone_id}。
    total_heat_supplied_mwh : float
        总供热量 [MWh]。
    total_heat_loss_mwh : float
        输配总热损 [MWh]。

    Returns
    -------
    dict[str, float]
        ``network_density``, ``weighted_delivery_radius``,
        ``distribution_loss_ratio``。
    """
    total_pipe_length_m = sum(pipe_lengths_m.values())
    total_area_km2 = sum(zone_areas_km2.values())

    # Network density [m/km²].
    network_density = (
        (total_pipe_length_m / 1000.0) / total_area_km2
        if total_area_km2 > 0
        else 0.0
    )

    # Weighted delivery radius [km].
    # Approximate radius as half the longest pipe from source's zone.
    total_capacity = sum(source_capacities_mw.values())
    if total_capacity > 0:
        weighted_radius = sum(
            source_capacities_mw[s]
            * _zone_radius_km(source_zones.get(s, ""), pipe_lengths_m)
            for s in source_capacities_mw
        ) / total_capacity
    else:
        weighted_radius = 0.0

    # Distribution loss ratio [%].
    distribution_loss_ratio = (
        (total_heat_loss_mwh / total_heat_supplied_mwh) * 100.0
        if total_heat_supplied_mwh > 0
        else 0.0
    )

    return {
        "network_density": network_density,
        "weighted_delivery_radius": weighted_radius,
        "distribution_loss_ratio": distribution_loss_ratio,
    }


def _zone_radius_km(
    zone_id: str,
    pipe_lengths_m: dict[tuple[str, str], float],
) -> float:
    """Estimate delivery radius for a zone as half its longest pipe [km]."""
    if not zone_id:
        return 0.0
    connected_lengths = [
        length for (u, v), length in pipe_lengths_m.items()
        if zone_id in (u, v)
    ]
    if not connected_lengths:
        return 0.0
    return (max(connected_lengths) / 1000.0) / 2.0


def compute_zone_area_estimate(
    zone_id: str,
    demand_peak_mw: float,
    heat_density_kw_per_km2: float = 5000.0,
) -> float:
    """Estimate zone area from peak demand and heat density [km²]。

    Parameters
    ----------
    zone_id : str
        Zone identifier (unused, kept for API symmetry).
    demand_peak_mw : float
        峰值热负荷 [MW]。
    heat_density_kw_per_km2 : float
        热密度 [kW/km²]，默认 5000（城镇供热典型值）。

    Returns
    -------
    float
        Estimated area [km²]。
    """
    if heat_density_kw_per_km2 <= 0:
        return 0.0
    return (demand_peak_mw * 1000.0) / heat_density_kw_per_km2
