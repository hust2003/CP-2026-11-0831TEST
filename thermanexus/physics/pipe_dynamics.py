"""管道动态特性——热惯性时间常数与传输时滞的纯物性计算。

基于 thermasim/simulation/network.py 的集总 RC 模型（管壁热容 + 水热容 +
对流热阻 + 保温热阻），提供三个纯函数：

- ``compute_thermal_inertia_time_constant`` —— 管壁热惯性 RC 时间常数 τ_RC [h]
- ``compute_transport_delay`` —— 柱塞流传输时滞 τ [h]
- ``city_scale_dynamic_impact`` —— 城市级管网逐管统计表（判定 C5/C6 是否可忽略）

物理依据（论文审稿结论）：
- C5（热惯性）与 C6（传输时滞）在城市级场景（DN200-500, <5km）可忽略
  （τ_RC ≪ 1h 步长、τ ≪ 1h 步长）
- 大管径（DN800+）或长输管道（>10km）需启用动态模型（thermasim 已实现 ODE）

零 Pyomo 依赖。纯物理计算。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# 物性常量（与 thermasim/simulation/network.py NetworkSimulator 同源）
# ---------------------------------------------------------------------------
_CP_WATER: float = 4180.0  # J/(kg·K)
_RHO_WATER: float = 990.0  # kg/m³ (~45°C)
_CP_STEEL: float = 500.0  # J/(kg·K)
_RHO_STEEL: float = 7850.0  # kg/m³
_T_WALL: float = 0.008  # m (钢管壁厚)
_H_CONV: float = 400.0  # W/(m²·K) (湍流内侧对流换热系数)


# ---------------------------------------------------------------------------
# 纯函数
# ---------------------------------------------------------------------------


def compute_thermal_inertia_time_constant(
    diameter_mm: float,
    length_m: float,
    heat_loss_coeff_w_per_mk: float = 0.6,
) -> float:
    """管壁热惯性 RC 时间常数 τ_RC [h]（C5）。

    集总 RC 模型（同 thermasim NetworkSimulator）：

        C_eff · dT_pipe/dt = (T_water − T_pipe)/R_conv
                              − (T_pipe − T_ground)/R_insul

    时间常数 τ_RC = C_eff / G_eff，其中：

    - C_eff = C_water + C_steel
        - C_water = ρ_w·c_w·(πD²/4)·L
        - C_steel = π·D·t_wall·ρ_s·c_s·L
    - G_eff = G_conv + G_insul（并联——两热流同时驱动 T_pipe）
        - G_conv = h_conv·π·D·L
        - G_insul = U_loss·L

    τ_RC ≪ 1h 时热惯性在 1h 步长下可忽略（城市级 DN200-500 典型值
    10-60s ≪ 3600s）。

    Parameters
    ----------
    diameter_mm : float
        管道内径 [mm]（>0）。
    length_m : float
        管段长度 [m]（>0）。
    heat_loss_coeff_w_per_mk : float
        保温层单位长度热损系数 [W/(m·K)]（>0，默认 0.6——同
        NetworkParams.heat_loss_coefficient_W_per_mK_default）。

    Returns
    -------
    float
        RC 时间常数 τ_RC [h]。

    Raises
    ------
    ValueError
        diameter_mm / length_m / heat_loss_coeff ≤ 0。
    """
    if diameter_mm <= 0.0:
        raise ValueError(f"diameter_mm must be > 0, got {diameter_mm:g}")
    if length_m <= 0.0:
        raise ValueError(f"length_m must be > 0, got {length_m:g}")
    if heat_loss_coeff_w_per_mk <= 0.0:
        raise ValueError(
            f"heat_loss_coeff_w_per_mk must be > 0, got {heat_loss_coeff_w_per_mk:g}"
        )
    d_m = diameter_mm / 1000.0
    area = math.pi * d_m * d_m / 4.0

    # 热容 [J/K]
    c_water = _RHO_WATER * _CP_WATER * area * length_m
    c_steel = math.pi * d_m * _T_WALL * _RHO_STEEL * _CP_STEEL * length_m
    c_eff = c_water + c_steel

    # 热导 [W/K]（并联——两热流同时驱动 T_pipe）
    g_conv = _H_CONV * math.pi * d_m * length_m
    g_insul = heat_loss_coeff_w_per_mk * length_m
    g_eff = g_conv + g_insul

    tau_rc_s = c_eff / g_eff  # [s]（τ = C / G_eff）
    return tau_rc_s / 3600.0  # [h]


def compute_transport_delay(
    length_m: float,
    diameter_mm: float,
    heat_load_mw: float,
    delta_t: float,
) -> float:
    """柱塞流传输时滞 τ [h]（C6）。

    输送时间 = 管容 / 体积流量：

        τ = L / v = L · ρ · A / ṁ

    质量流量 ṁ = Q·1e6 / (c·ΔT)，代入得：

        τ = L · ρ · (πD²/4) · c · ΔT / (Q·1e6)   [s]

    τ ≪ 1h 时传输时滞在 1h 步长下可忽略（城市级 <5km 典型值
    1-10min ≪ 60min）。

    Parameters
    ----------
    length_m : float
        管段长度 [m]（>0）。
    diameter_mm : float
        管道内径 [mm]（>0）。
    heat_load_mw : float
        管内热负荷 [MW]（>0——质量流量正比于热负荷）。
    delta_t : float
        供回水温差 [K]（>0）。

    Returns
    -------
    float
        传输时滞 τ [h]。

    Raises
    ------
    ValueError
        任一参数 ≤ 0。
    """
    if length_m <= 0.0:
        raise ValueError(f"length_m must be > 0, got {length_m:g}")
    if diameter_mm <= 0.0:
        raise ValueError(f"diameter_mm must be > 0, got {diameter_mm:g}")
    if heat_load_mw <= 0.0:
        raise ValueError(f"heat_load_mw must be > 0, got {heat_load_mw:g}")
    if delta_t <= 0.0:
        raise ValueError(f"delta_t must be > 0, got {delta_t:g}")
    d_m = diameter_mm / 1000.0
    area = math.pi * d_m * d_m / 4.0

    tau_s = length_m * _RHO_WATER * area * _CP_WATER * delta_t / (
        heat_load_mw * 1e6
    )
    return tau_s / 3600.0  # [h]


# ---------------------------------------------------------------------------
# 城市级管网动态影响统计
# ---------------------------------------------------------------------------


@dataclass
class PipeDynamicStats:
    """单管段动态特性统计。

    Attributes
    ----------
    pipe_id : int
        管段索引 P。
    from_node : str
        起点节点。
    to_node : str
        终点节点
    diameter_mm : float
        管径 [mm]。
    length_m : float
        长度 [m]。
    tau_rc_h : float
        热惯性时间常数 τ_RC [h]。
    tau_delay_h : float
        传输时滞 τ [h]。
    inertia_negligible : bool
        τ_RC < 0.1h（360s）→ 热惯性在 1h 步长下可忽略。
    delay_negligible : bool
        τ < 0.1h（6min）→ 传输时滞在 1h 步长下可忽略。
    """
    pipe_id: int
    from_node: str
    to_node: str
    diameter_mm: float
    length_m: float
    tau_rc_h: float
    tau_delay_h: float
    inertia_negligible: bool
    delay_negligible: bool


def city_scale_dynamic_impact(
    pipes: list[tuple[str, str, float, float]],
    heat_load_mw_by_pipe: dict[int, float],
    delta_t: float,
    heat_loss_coeff_w_per_mk: float = 0.6,
    negligibility_threshold_h: float = 0.1,
) -> list[PipeDynamicStats]:
    """城市级管网逐管动态特性统计表（判定 C5/C6 是否可忽略）。

    对每根管段计算 τ_RC（C5 热惯性）与 τ（C6 传输时滞），并与
    ``negligibility_threshold_h``（默认 0.1h = 6min）比较——小于阈值即在
    1h 仿真/优化步长下可忽略。

    Parameters
    ----------
    pipes : list[tuple[str, str, float, float]]
        管段列表 ``[(from_node, to_node, length_m, diameter_mm), ...]``——
        与 ``Config.spatial.network.pipes`` 同构（PipeDef 元组化）。
    heat_load_mw_by_pipe : dict[int, float]
        逐管设计热负荷 [MW]（key = 管段索引 P，与 ``pipes`` 列表序对齐）。
        缺键管段回退到 50 MW（量级合理的城市管网典型值）。
    delta_t : float
        设计供回水温差 [K]（>0）。
    heat_loss_coeff_w_per_mk : float
        保温层单位长度热损系数 [W/(m·K)]（默认 0.6）。
    negligibility_threshold_h : float
        可忽略阈值 [h]（默认 0.1h = 6min）。τ < 阈值 → 该效应在 1h
        步长下可忽略。

    Returns
    -------
    list[PipeDynamicStats]
        逐管动态特性统计表（与 ``pipes`` 同序）。
    """
    default_load = 50.0  # MW，缺键回退典型值
    results: list[PipeDynamicStats] = []
    for idx, (from_n, to_n, length_m, diam_mm) in enumerate(pipes):
        load = heat_load_mw_by_pipe.get(idx, default_load)
        load = max(load, 1e-3)  # 防零/负 → 极小正值（τ 极大但不报错）
        tau_rc = compute_thermal_inertia_time_constant(
            diam_mm, length_m, heat_loss_coeff_w_per_mk=heat_loss_coeff_w_per_mk,
        )
        tau_delay = compute_transport_delay(length_m, diam_mm, load, delta_t)
        results.append(PipeDynamicStats(
            pipe_id=idx,
            from_node=from_n,
            to_node=to_n,
            diameter_mm=diam_mm,
            length_m=length_m,
            tau_rc_h=tau_rc,
            tau_delay_h=tau_delay,
            inertia_negligible=tau_rc < negligibility_threshold_h,
            delay_negligible=tau_delay < negligibility_threshold_h,
        ))
    return results
