"""无因次热负荷延续时间图（教材§6 式6-12~6-21）。

纯函数：输入气象/设计参数，返回无因次负荷比 Q̄ 与累计小时数 N 的
延续时间曲线。零 Pyomo 依赖。消费方：API 层与前端图表。

核心公式（教材§6 无因次综合公式法）
------------------------------------
β₀ = (5 − t_w')/(t_n − t_w')
μ  = N_zh/(N_zh − 5)
b  = (5 − μ·t_pj)/(μ·t_w' − t_w')
R_n = (N − 120)/(N_zh − 120)
Q̄  = 1 − β₀·R_n^|b|
R_t = (t_w − t_w')/(5 − t_w') = R_n^|b|

物理意义
--------
- t_w': 室外采暖计算温度 [°C]（负值，如 −7.6）
- t_pj: 采暖期室外平均温度 [°C]
- t_n:  室内计算温度 [°C]（通常 18 或 20）
- N_zh: 采暖期总小时数 [h]（如北京约 2952）
- N:    累计小时数（采暖期第 N 小时），N ∈ [1, N_zh]
- Q̄:    无因次负荷比 ∈ [0, 1]，Q̄ = 1 为设计负荷

曲线形态：N ≤ 120 时 Q̄ = 1（满负荷区）；N > 120 后 Q̄ 单调递减
至 Q̄(N_zh) = 1 − β₀。

实现说明
--------
教材给出的 b 公式在寒冷地区（t_pj < 5 °C）会产生负值，导致
R_n^b 在 R_n → 0 时发散（Q̄ → −∞），物理上不正确。本实现取
|b| 作为指数，确保曲线在所有气候区均物理有意义：

- R_n = 0 时 R_n^|b| = 0，Q̄ = 1（满负荷）
- R_n = 1 时 R_n^|b| = 1，Q̄ = 1 − β₀（最小负荷）

参考文献
--------
- 贺平、孙刚《供热工程》第4版 §6 无因次综合公式法
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class DimensionlessCurveResult:
    """无因次热负荷延续时间曲线结果。

    Attributes
    ----------
    hours : list[float]
        累计小时数 N（采暖期第 N 小时），长度 ``n_points``。
    load_ratio : list[float]
        无因次负荷比 Q̄ ∈ [0, 1]；Q̄ = 1 为设计负荷。
    R_n : list[float]
        无因次时间 R_n = (N − 120)/(N_zh − 120)。
    R_t : list[float]
        无因次温度 R_t = (t_w − t_w')/(5 − t_w') = R_n^|b|。
    mu : float
        μ = N_zh/(N_zh − 5)。
    beta_0 : float
        β₀ = (5 − t_w')/(t_n − t_w')。
    b : float
        形状指数 b = (5 − μ·t_pj)/(μ·t_w' − t_w')（保留原始符号）。
    N_zh : float
        采暖期总小时数 [h]。
    """

    hours: list[float]
    load_ratio: list[float]
    R_n: list[float]
    R_t: list[float]
    mu: float
    beta_0: float
    b: float
    N_zh: float


def dimensionless_heat_load_curve(
    t_w_prime: float,
    t_pj: float,
    t_n: float,
    N_zh: float,  # noqa: N803 — 教材符号 N_zh
    n_points: int = 50,
) -> DimensionlessCurveResult:
    """无因次热负荷延续时间图（教材§6 式6-12~6-21）。

    根据室外计算温度 ``t_w_prime``、采暖期平均温度 ``t_pj``、室内
    计算温度 ``t_n``、采暖期总小时数 ``N_zh``，计算无因次负荷比
    Q̄ 随累计小时数 N 变化的延续时间曲线。

    Parameters
    ----------
    t_w_prime : float
        室外采暖计算温度 t_w' [°C]（负值，如 −7.6）。
    t_pj : float
        采暖期室外平均温度 t_pj [°C]。
    t_n : float
        室内计算温度 t_n [°C]（通常 18 或 20）。
    N_zh : float
        采暖期总小时数 N_zh [h]（如北京约 2952，必须 > 120）。
    n_points : int
        曲线采样点数（默认 50，必须 ≥ 2）。

    Returns
    -------
    DimensionlessCurveResult
        包含 ``hours``、``load_ratio``、``R_n``、``R_t`` 及中间
        参数 ``mu``、``beta_0``、``b``、``N_zh``。

    Raises
    ------
    ValueError
        当 ``N_zh <= 120``、``n_points < 2`` 或 ``t_n <= t_w_prime``。

    Notes
    -----
    采样点 N 在 [1, N_zh] 上均匀分布（含端点）。当 N ≤ 120 时
    R_n ≤ 0，此时 Q̄ = 1（满负荷区）；当 N > 120 后 Q̄ 单调递减
    至 Q̄(N_zh) = 1 − β₀。指数取 ``abs(b)`` 以确保所有气候区均
    物理有意义（详见模块 docstring）。
    """
    # --- 参数校验 ---
    if N_zh <= 120:
        raise ValueError(f"N_zh must be > 120 hours, got {N_zh}")
    if n_points < 2:
        raise ValueError(f"n_points must be >= 2, got {n_points}")
    if t_n <= t_w_prime:
        raise ValueError(
            f"t_n ({t_n}) must be > t_w_prime ({t_w_prime})"
        )

    # --- 中间参数 ---
    mu = N_zh / (N_zh - 5)
    beta_0 = (5 - t_w_prime) / (t_n - t_w_prime)
    b = (5 - mu * t_pj) / (mu * t_w_prime - t_w_prime)

    # --- 采样累计小时数 N ∈ [1, N_zh] ---
    hours = np.linspace(1.0, N_zh, n_points)

    # --- 无因次时间 r_n = (N - 120)/(N_zh - 120) ---
    r_n = (hours - 120.0) / (N_zh - 120.0)

    # --- 无因次负荷比 q_bar = 1 - β₀·r_n^|b| ---
    # N ≤ 120 时 r_n ≤ 0 → q_bar = 1（满负荷区）
    # N > 120 时 q_bar 单调递减
    r_n_clamped = np.maximum(r_n, 0.0)
    abs_b = abs(b)
    with np.errstate(invalid="ignore", over="ignore"):
        r_t = np.power(r_n_clamped, abs_b)
        q_bar = 1.0 - beta_0 * r_t
    # N ≤ 120 区域强制 q_bar = 1、r_t = 0
    mask_low = r_n <= 0.0
    q_bar = np.where(mask_low, 1.0, q_bar)
    r_t = np.where(mask_low, 0.0, r_t)
    # 安全钳位到 [0, 1]
    q_bar = np.clip(q_bar, 0.0, 1.0)
    r_t = np.clip(r_t, 0.0, None)

    return DimensionlessCurveResult(
        hours=hours.tolist(),
        load_ratio=q_bar.tolist(),
        R_n=r_n.tolist(),
        R_t=r_t.tolist(),
        mu=mu,
        beta_0=beta_0,
        b=b,
        N_zh=N_zh,
    )
