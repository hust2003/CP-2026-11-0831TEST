"""储热充放循环㶲损分析（P2-A）。

量化储热充放电过程中的㶲损——温差驱动不可逆损失。
纯后处理——读温度分层和流量数据。

参考文献
--------
§8.2.6 — 品位-时间图谱 + TCES 调度代价。
"""

from __future__ import annotations

import numpy as np


def exergy_loss_in_storage_cycle(
    t_charge_profile_c: list[float],
    t_discharge_profile_c: list[float],
    t_ambient_c: float = 10.0,
    cp_kj_per_kg_k: float = 4.18,
) -> dict[str, float]:
    """计算储热循环㶲损 [MJ]。

    Exergy destruction from temperature stratification irreversibility::

        ΔEx = cp · Σ [T_hot − T_cold − T_ambient · ln(T_hot/T_cold)]

    Parameters
    ----------
    t_charge_profile_c : list[float]
        充电（储热）温度时序 [°C]。
    t_discharge_profile_c : list[float]
        放电（放热）温度时序 [°C]。
    t_ambient_c : float
        环境温度 [°C]。
    cp_kj_per_kg_k : float
        比热容 [kJ/(kg·K)]。

    Returns
    -------
    dict[str, float]
        ``exergy_loss_mj``, ``avg_charge_temp_c``, ``avg_discharge_temp_c``。
    """
    n = min(len(t_charge_profile_c), len(t_discharge_profile_c))
    if n == 0:
        return {
            "exergy_loss_mj": 0.0,
            "avg_charge_temp_c": 0.0,
            "avg_discharge_temp_c": 0.0,
        }

    t_charge = np.asarray(t_charge_profile_c[:n])
    t_discharge = np.asarray(t_discharge_profile_c[:n])
    t_amb_k = t_ambient_c + 273.15

    # Exergy destruction per timestep [kJ/kg].
    loss_per_step = cp_kj_per_kg_k * (
        (t_charge - t_discharge)
        - t_amb_k * np.log(
            np.clip(t_charge + 273.15, 1.0, None)
            / np.clip(t_discharge + 273.15, 1.0, None)
        )
    )

    total_loss = float(np.sum(np.maximum(loss_per_step, 0.0)))

    return {
        "exergy_loss_mj": total_loss / 1000.0,
        "avg_charge_temp_c": float(np.mean(t_charge)),
        "avg_discharge_temp_c": float(np.mean(t_discharge)),
    }
