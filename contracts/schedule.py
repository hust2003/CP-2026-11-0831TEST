"""时变需求曲线生成 —— 纯函数模块（零项目依赖，composer/thermasim 共享）。

静态参数存值，时变曲线存 seed：调用方只存 ``schedule_type`` + ``schedule_seed``，
加载时用本模块确定性重建 24h 曲线（同 seed 逐位相同）。
"""

from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np

# 各 schedule_type 的基础占用率曲线（24h，workday 形态；weekend 在生成时缩放）
# 取值依据《供热工程》§11 间歇调节 + §6.1 热水昼夜周期（图 6-1 双峰）。
_BASE_OCCUPANCY: dict[str, np.ndarray] = {
    "residential_24h": np.array(
        [0.90, 0.92, 0.93, 0.94, 0.93, 0.88, 0.70, 0.55, 0.40, 0.35, 0.32, 0.30,
         0.30, 0.32, 0.34, 0.38, 0.45, 0.55, 0.62, 0.72, 0.80, 0.86, 0.90, 0.92]
    ),
    "office": np.array(
        [0.05, 0.04, 0.04, 0.04, 0.05, 0.08, 0.15, 0.45, 0.85, 0.95, 0.95, 0.90,
         0.88, 0.90, 0.92, 0.92, 0.88, 0.70, 0.40, 0.20, 0.12, 0.08, 0.06, 0.05]
    ),
    "commercial": np.array(
        [0.05, 0.04, 0.04, 0.04, 0.04, 0.05, 0.08, 0.15, 0.35, 0.55, 0.70, 0.78,
         0.80, 0.82, 0.85, 0.85, 0.82, 0.75, 0.62, 0.48, 0.35, 0.22, 0.12, 0.07]
    ),
    "school": np.array(
        [0.02, 0.02, 0.02, 0.02, 0.02, 0.03, 0.10, 0.60, 0.95, 0.98, 0.95, 0.85,
         0.75, 0.70, 0.72, 0.75, 0.65, 0.30, 0.12, 0.08, 0.06, 0.04, 0.03, 0.02]
    ),
    "industrial_shift": np.array(
        [0.10, 0.10, 0.10, 0.10, 0.12, 0.60, 0.95, 0.98, 0.96, 0.90, 0.88, 0.85,
         0.50, 0.45, 0.80, 0.95, 0.96, 0.90, 0.70, 0.30, 0.15, 0.12, 0.10, 0.10]
    ),
    "public_24h": np.array(
        [0.55, 0.50, 0.48, 0.48, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.78, 0.80,
         0.80, 0.80, 0.82, 0.82, 0.80, 0.78, 0.75, 0.72, 0.68, 0.64, 0.60, 0.57]
    ),
}

# DHW 小时系数（Σ=24、mean≈1：base_kW(平均小时负荷) × factor[h] 得小时 DHW，
# 日能量 = base_kW × Σfactor = base_kW×24。教材图 6-1 双峰形态：早 7-9、晚 18-22）
_BASE_DHW: dict[str, np.ndarray] = {
    "residential_24h": np.array(
        [0.455, 0.409, 0.364, 0.341, 0.341, 0.455, 1.137, 2.161, 1.934, 1.024,
         0.682, 0.637, 0.637, 0.682, 0.728, 0.796, 0.910, 1.137, 1.706, 2.275,
         2.161, 1.479, 0.910, 0.637]
    ),
    "office": np.array(
        [0.147, 0.147, 0.147, 0.147, 0.147, 0.295, 1.474, 2.654, 2.654, 2.211,
         1.622, 1.474, 1.622, 1.769, 1.769, 1.622, 1.327, 0.885, 0.590, 0.442,
         0.295, 0.236, 0.177, 0.147]
    ),
    "commercial": np.array(
        [0.245, 0.245, 0.196, 0.196, 0.196, 0.294, 0.979, 1.713, 1.713, 1.468,
         1.346, 1.346, 1.468, 1.468, 1.468, 1.346, 1.223, 1.101, 0.979, 0.979,
         1.101, 1.346, 1.101, 0.489]
    ),
    "school": np.array(
        [0.158, 0.158, 0.158, 0.158, 0.158, 0.316, 1.423, 2.372, 2.372, 1.897,
         1.581, 1.581, 1.739, 1.897, 1.897, 1.739, 1.423, 0.949, 0.632, 0.474,
         0.316, 0.253, 0.190, 0.158]
    ),
    "industrial_shift": np.array(
        [0.213, 0.213, 0.213, 0.213, 0.266, 1.063, 1.860, 1.860, 1.595, 1.462,
         1.462, 1.595, 1.462, 1.329, 1.462, 1.595, 1.595, 1.462, 1.196, 0.797,
         0.399, 0.266, 0.213, 0.213]
    ),
    "public_24h": np.array(
        [0.541, 0.433, 0.390, 0.390, 0.433, 0.649, 1.298, 1.623, 1.515, 1.190,
         0.974, 0.974, 1.039, 1.082, 1.125, 1.190, 1.298, 1.407, 1.515, 1.407,
         1.190, 0.974, 0.757, 0.606]
    ),
}

# 周末缩放（住宅/公共 24h 型不变；办公/学校周末大幅降低；商业略降）。
# 作用于日总量层（如 DHW base_kW × WEEKEND_FACTOR）；hourly 系数层不再重复缩放。
WEEKEND_FACTOR: dict[str, float] = {
    "residential_24h": 1.0,
    "office": 0.25,
    "commercial": 0.75,
    "school": 0.15,
    "industrial_shift": 0.3,
    "public_24h": 1.0,
}

# 键集守卫：占用率/DHW/周末缩放三表共用同一 schedule_type 键空间
assert set(_BASE_OCCUPANCY) == set(_BASE_DHW) == set(WEEKEND_FACTOR)

_AMPLITUDE_NOISE: float = 0.15  # 幅值 ±15%
_HOUR_SHIFT_MAX: int = 1       # 峰时偏移 ±1h


def occupancy_curve(
    schedule_type: str, season: str, weekday: bool, seed: int | None = None
) -> np.ndarray:
    """重建 24h 占用率曲线 [0,1]（含逐栋扰动，确定性）。

    Parameters
    ----------
    schedule_type : str
        ``residential_24h`` / ``office`` / ``commercial`` / ``school`` /
        ``industrial_shift`` / ``public_24h``。
    season : str
        ``"winter"`` 或 ``"summer"``（夏季夜间占用略降）。
    weekday : bool
        True=工作日，False=周末（周末按 ``WEEKEND_FACTOR`` 缩放）。
    seed : int | None
        逐栋种子——确定性扰动源（同 seed 逐位相同）；``None``（默认）直接
        返回类型级基准曲线（跳过 rng 扰动，全类型共享同一曲线）。

    Returns
    -------
    np.ndarray
        shape (24,) float，每小时占用率 ∈ [0,1]（始终为新数组，调用方可
        安全 roll/clip 而不影响缓存）。

    Raises
    ------
    ValueError
        未知 ``schedule_type``。
    """
    try:
        base = _BASE_OCCUPANCY[schedule_type].astype(float).copy()
    except KeyError:
        raise ValueError(
            f"未知 schedule_type: {schedule_type!r}（可选: residential_24h/office/"
            "commercial/school/industrial_shift/public_24h）"
        ) from None
    if not weekday:
        base = base * WEEKEND_FACTOR[schedule_type]
    if season == "summer":
        base = base * 0.92  # 夏季夜间开窗/户外活动略降占用

    if seed is None:
        # 无扰动契约：None → 基准曲线（.clip 恒返回新数组，且分支合流后
        # numpy stubs 的 np.clip 重载会退化为 Any——用方法形式保返回类型）
        return base.clip(0.0, 1.0)

    rng = np.random.default_rng(seed)
    amp = 1.0 + rng.uniform(-_AMPLITUDE_NOISE, _AMPLITUDE_NOISE)
    shift = int(rng.integers(-_HOUR_SHIFT_MAX, _HOUR_SHIFT_MAX + 1))
    if shift != 0:
        base = np.roll(base, shift)

    return np.clip(base * amp, 0.0, 1.0)


def dhw_hourly_factor(schedule_type: str, seed: int | None = None) -> np.ndarray:
    """重建 24h 热水小时系数曲线（教材图 6-1 双峰，Σ=24、mean≈1）。

    用法：hour_DHW = base_kW(平均小时负荷) × factor[h]——Σfactor=24 使日能量
    = base_kW×24。扰动只改形状、不改日总量：返回曲线满足 Σ == 24 的守恒约束
    （峰时平移在归一化后守恒；周末缩放由调用方在日总量层应用 ``WEEKEND_FACTOR``）。

    Parameters
    ----------
    schedule_type : str
        ``residential_24h`` / ``office`` / ``commercial`` / ``school`` /
        ``industrial_shift`` / ``public_24h``。
    seed : int | None
        逐栋种子——确定性扰动源（同 seed 逐位相同）；``None``（默认）直接
        返回类型级基准曲线（跳过 rng 扰动）。

    Returns
    -------
    np.ndarray
        shape (24,) float，Σ ≈ 24 的小时系数（mean ≈ 1）。始终为新数组。

    Raises
    ------
    ValueError
        未知 ``schedule_type``。
    """
    try:
        base_arr = _BASE_DHW[schedule_type]
    except KeyError:
        raise ValueError(
            f"未知 schedule_type: {schedule_type!r}（可选: residential_24h/office/"
            "commercial/school/industrial_shift/public_24h）"
        ) from None
    base = base_arr.astype(float).copy()

    if seed is None:
        # 无扰动契约：None → 基准曲线。保守起见仍走归一化（对已 Σ=24 的
        # 基准是恒等操作，但防后续基准表编辑破坏守恒尺标）。
        target = float(base_arr.sum())
        total = float(base.sum())
        if total > 0:
            base = base * (target / total)
        return base

    rng = np.random.default_rng(seed)
    shift = int(rng.integers(-_HOUR_SHIFT_MAX, _HOUR_SHIFT_MAX + 1))
    if shift != 0:
        base = np.roll(base, shift)

    # 归一化回基准日总量权重（守恒：日耗热量由 dhw_unit × persons 决定）
    target = float(base_arr.sum())
    total = float(base.sum())
    if total > 0:
        base = base * (target / total)
    return base


def parse_design_temps(design_supply_return_C: str) -> tuple[float, float]:  # noqa: N803 — 契约字段名约定（_C 单位后缀）
    """解析 ``"95/70"`` → ``(95.0, 70.0)``。

    Raises
    ------
    ValueError
        格式非法（非 ``"tg/th"`` 两段、非数值），或供回水温差不为正
        （``tg <= th``，如 ``"95/95"``）——供热系统要求正温差，否则下游
        设计流量计算（0.86·Q/Δt）会除零。
    """
    parts = design_supply_return_C.strip().split("/")
    if len(parts) != 2:
        raise ValueError(f"非法设计供回水温度: {design_supply_return_C!r}")
    try:
        tg, th = float(parts[0]), float(parts[1])
    except ValueError:
        raise ValueError(f"非法设计供回水温度: {design_supply_return_C!r}") from None
    if tg <= th:
        raise ValueError(f"设计供水温度必须大于回水温度: {design_supply_return_C!r}")
    return tg, th


def quality_adjust_curve(
    tn: float,
    tw_prime: float,
    b: float,
    dt_s: float,
    dt_j: float,
    connection: str,
) -> Callable[[float], float]:
    """质调节供水温度设定曲线 t_g(t_w)（§11 式 11-16/11-17，直接连接）。

    Parameters
    ----------
    tn : float
        室内设计温度 [°C]（tn_C）。
    tw_prime : float
        供暖室外计算温度 [°C]（城市级 xauat 设计参数）。
    b : float
        散热器指数（radiator_exp_b，缺省 0.3）。
    dt_s : float
        设计平均计算温差 Δt_s' = 0.5(t_g'+t_h'−2t_n) [°C]。
    dt_j : float
        设计供回水温差 Δt_j' = t_g'−t_h' [°C]。
    connection : str
        ``"direct"`` 直接连接（式 11-16）；其他值（混水/间接）返回线性插值
        近似曲线。

    Returns
    -------
    callable
        ``t_g(t_w)``：给定室外温度返回质调节供水温度设定 [°C]。
        ``"direct"`` 为式 11-16 幂律曲线；非 direct 为从 (t_w', t_g') 到
        (5, t_n) 的线性插值近似（本期简化，二期用精确式 11-22/47）。
    """
    def curve(t_w: float) -> float:
        qbar: float
        if t_w <= tw_prime:
            qbar = 1.0
        elif t_w >= 5.0:
            qbar = 0.0
        else:
            qbar = (tn - t_w) / (tn - tw_prime)
        # 直接连接：τ1 = t_n + Δt_s'·Q̄^(1/(1+b)) + 0.5Δt_j'·Q̄  (式 11-16)
        # math.pow 而非 `**`：typeshed 将 float ** float 标为 Any（负数底分数次
        # 幂可为复数），Any 会污染 -> float 返回值（mypy --strict；同 pipe_physics.py 先例）。
        return tn + dt_s * math.pow(qbar, 1.0 / (1.0 + b)) + 0.5 * dt_j * qbar

    if connection != "direct":
        # 混水/间接连接简化：从 (t_w', t_g') 到 (5, t_n) 线性插值（本期简化，
        # 二期用精确式 11-22/47）。t_g' = tn + dt_s + 0.5dt_j。
        tg_prime = tn + dt_s + 0.5 * dt_j

        def simplified(t_w: float) -> float:
            if t_w <= tw_prime:
                return tg_prime
            if t_w >= 5.0:
                return tn
            return tg_prime - (tg_prime - tn) * (t_w - tw_prime) / (5.0 - tw_prime)

        return simplified

    return curve


def quality_adjust_return_curve(
    tn: float,
    tw_prime: float,
    b: float,
    dt_s: float,
    dt_j: float,
    connection: str,
) -> Callable[[float], float]:
    """质调节回水温度设定曲线 t_h(t_w)（§11 式 11-17，直接连接）。

    与 ``quality_adjust_curve``（τ₁ 供水）配对使用，构成完整的质调节曲线。

    Parameters
    ----------
    tn : float
        室内设计温度 [°C]（tn_C）。
    tw_prime : float
        供暖室外计算温度 [°C]。
    b : float
        散热器指数（radiator_exp_b，缺省 0.3）。
    dt_s : float
        设计平均计算温差 Δt_s' = 0.5(t_g'+t_h'−2t_n) [°C]。
    dt_j : float
        设计供回水温差 Δt_j' = t_g'−t_h' [°C]。
    connection : str
        ``"direct"`` 直接连接（式 11-17）；其他值返回线性插值近似。

    Returns
    -------
    callable
        ``t_h(t_w)``：给定室外温度返回质调节回水温度设定 [°C]。
    """
    def curve(t_w: float) -> float:
        qbar: float
        if t_w <= tw_prime:
            qbar = 1.0
        elif t_w >= 5.0:
            qbar = 0.0
        else:
            qbar = (tn - t_w) / (tn - tw_prime)
        # 式 11-17：τ₂ = t_n + Δt_s'·Q̄^(1/(1+b)) - 0.5·Δt_j'·Q̄
        return tn + dt_s * math.pow(qbar, 1.0 / (1.0 + b)) - 0.5 * dt_j * qbar

    if connection != "direct":
        # 混水/间接连接简化：线性插值近似
        th_prime = tn - dt_s + 0.5 * dt_j  # 设计回水温度

        def simplified(t_w: float) -> float:
            if t_w <= tw_prime:
                return th_prime
            if t_w >= 5.0:
                return tn
            return th_prime - (th_prime - tn) * (t_w - tw_prime) / (5.0 - tw_prime)

        return simplified

    return curve


__all__ = [
    "occupancy_curve",
    "dhw_hourly_factor",
    "parse_design_temps",
    "quality_adjust_curve",
    "quality_adjust_return_curve",
    "WEEKEND_FACTOR",
]
