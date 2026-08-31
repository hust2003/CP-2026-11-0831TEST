"""需求侧灵活性利用率（§5B.5）。

纯后处理——量化预加热幅度（ΔT 高于稳态需求的小时数）
和时段占比。建筑热质量作为短期储能资源（隐式需求响应）。

参考文献
--------
§5B.5 — 赛题要求"随机波动的用户末端"——用户侧被列为第三个
动态响应维度。建筑热惯性 + C7 舒适约束（T ∈ [18,22]°C）已赋予
模型利用建筑热质量做负荷时移的能力。
"""

from __future__ import annotations


def flexibility_utilization(
    t_indoor: list[float],
    t_setpoint: float = 20.0,
    comfort_band: float = 2.0,
) -> dict[str, float]:
    """量化需求侧灵活性利用率。

    Parameters
    ----------
    t_indoor : list[float]
        室内温度时序 [°C]。
    t_setpoint : float
        稳态设定温度 [°C]。
    comfort_band : float
        舒适带半宽 [°C]。

    Returns
    -------
    dict[str, float]
        ``preheat_hours``: 预加热小时数（T > setpoint + 0.5°C）
        ``preheat_ratio``: 预加热时段占比 [%]
        ``max_preheat_delta``: 最大预加热幅度 [°C]
    """
    if not t_indoor:
        return {
            "preheat_hours": 0,
            "preheat_ratio": 0.0,
            "max_preheat_delta": 0.0,
        }

    preheat_threshold = t_setpoint + 0.5
    preheat_hours = sum(1 for t in t_indoor if t > preheat_threshold)
    max_delta = max((t - t_setpoint for t in t_indoor), default=0.0)

    return {
        "preheat_hours": preheat_hours,
        "preheat_ratio": (preheat_hours / len(t_indoor)) * 100.0,
        "max_preheat_delta": max(0.0, max_delta),
    }


def implicit_demand_response_potential(
    building_mass_kwh_per_k: float,
    comfort_band: float = 2.0,
) -> float:
    """计算建筑热质量的隐式需求响应潜力 [kWh]。

    E_flex = C_building × comfort_band

    Parameters
    ----------
    building_mass_kwh_per_k : float
        建筑热质量 [kWh/K]。
    comfort_band : float
        舒适带宽度 [°C]。

    Returns
    -------
    float
        可调度灵活性能量 [kWh]。
    """
    return max(0.0, building_mass_kwh_per_k * comfort_band)
