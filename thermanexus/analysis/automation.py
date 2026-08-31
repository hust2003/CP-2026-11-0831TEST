"""自动化/SCADA 分析（教材§17）。

集中供热系统自动化核心功能：
1. 热负荷预测（基于天气预报 + 建筑热惰性）
2. 全网水力平衡（最不利点压差控制）
3. 前馈模糊 PID 控制
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Sequence


@dataclass
class ForecastResult:
    """预测结果。

    Attributes
    ----------
    hourly_loads : list[float]
        逐时热负荷 [MW]。
    source : str
        预测方法。
    """
    hourly_loads: list[float] = field(default_factory=list)
    source: str = ""


def heat_load_forecast_24h(
    past_loads: Sequence[float],
    weather_forecast: Sequence[float],
    building_time_constant_h: float = 50.0,
) -> ForecastResult:
    """24h 热负荷预测（教材§17）。

    基于室外温度预报 + 建筑热惰性滞后效应的简化预测。

    Parameters
    ----------
    past_loads : sequence of float
        过去 24h 热负荷 [MW]。
    weather_forecast : sequence of float
        未来 24h 室外温度预报 [°C]。
    building_time_constant_h : float
        建筑时间常数 [h]。默认 50h（中等热惰性）。

    Returns
    -------
    ForecastResult
        24h 热负荷预测结果。
    """
    alpha = 1.0 / (1.0 + building_time_constant_h / 24.0)
    forecast = []
    for t in range(24):
        temp_factor = 1.0
        if t < len(weather_forecast) and t < len(past_loads):
            temp_factor = max(0.0, min(1.0, (20.0 - weather_forecast[t]) / 30.0))
        load = past_loads[-1] * (1 - alpha) + past_loads[-1] * alpha * temp_factor if past_loads else 0.0
        forecast.append(max(0.0, load))
    return ForecastResult(hourly_loads=forecast, source="degree_day_with_thermal_mass")


def hydraulic_balance_control(
    network_state: dict[str, float],
    target_pressure_bar: float = 3.0,
) -> dict[str, float]:
    """全网水力平衡控制（教材§17）。

    最不利点压差控制策略。

    Parameters
    ----------
    network_state : dict[str, float]
        当前网络状态 {node: pressure_bar}。
    target_pressure_bar : float
        目标最不利点压力 [bar]。默认 3.0 bar。

    Returns
    -------
    dict[str, float]
        控制动作 {node: adjustment_fraction}。
    """
    if not network_state:
        return {}

    min_node = min(network_state, key=network_state.get)
    min_pressure = network_state[min_node]
    adjustment = target_pressure_bar - min_pressure

    actions = {}
    for node, pressure in network_state.items():
        node_adjustment = max(0.0, adjustment - (pressure - min_pressure))
        actions[node] = min(1.0, node_adjustment / target_pressure_bar) if target_pressure_bar > 0 else 0.0

    return actions


def feedforward_pid(
    setpoint: float,
    measurement: float,
    prev_error: float = 0.0,
    dt: float = 1.0,
    Kp: float = 1.0,
    Ki: float = 0.1,
    Kd: float = 0.01,
    integral: float = 0.0,
) -> tuple[float, float]:
    """前馈模糊 PID 控制（教材§17）。

    Parameters
    ----------
    setpoint : float
        设定值。
    measurement : float
        测量值。
    prev_error : float
        上一时刻误差。
    dt : float
        时间步长 [h]。
    Kp, Ki, Kd : float
        PID 增益。
    integral : float
        积分累积。

    Returns
    -------
    tuple[float, float]
        (控制量, 新积分)。
    """
    error = setpoint - measurement
    integral = max(-10.0, min(10.0, integral + error * dt))  # 积分抗饱和
    derivative = (error - prev_error) / dt if dt > 0 else 0.0
    output = Kp * error + Ki * integral + Kd * derivative
    return output, integral
