"""运行质量后评估——室内热舒适 + 多能耦合强度诊断。

纯函数：接受 numpy 数组，返回 float / int / dict。零 Pyomo 依赖。
消费方：API 层与 MPC 仪表盘。

参考文献
--------
- 舒适温度界限：``docs/design/key-assumptions.md`` § comfort
- 1R1C 室内温度模型：``docs/derivations/physics/A1-building-1r1c.md``
- 对偶价格耦合：``docs/derivations/algorithm/18-coupling.md``（计划中）
- Wirtz 2023 (NodeResponse dual-price decomposition)
"""

from __future__ import annotations

import numpy as np
from scipy import stats

# =============================================================================
# 室内热舒适指标（原 comfort_quality.py）
# =============================================================================


def comfort_satisfaction_hours(
    T_indoor: np.ndarray, bounds: tuple[float, float] = (18.0, 22.0)
) -> float:
    """Fraction of hours where indoor temperature is within comfort bounds.

    Parameters
    ----------
    T_indoor : np.ndarray
        Indoor temperature time series [°C], shape (T,) or (T, Z).
    bounds : tuple[float, float]
        (T_min, T_max) in °C.  Bounds are inclusive.

    Returns
    -------
    float
        Comfort satisfaction fraction in [0, 1].
    """
    T_min, T_max = bounds
    T = np.asarray(T_indoor, dtype=float)
    in_bounds = np.sum((T_min <= T) & (T_max >= T))
    total = T.size
    return float(in_bounds / total) if total > 0 else 0.0


def temperature_volatility(T_indoor: np.ndarray) -> float:
    """Compute the standard deviation of indoor temperature.

    Uses sample standard deviation (ddof=1).  For a single observation,
    returns 0.0.

    Parameters
    ----------
    T_indoor : np.ndarray
        Indoor temperature time series [°C].

    Returns
    -------
    float
        Temperature standard deviation [°C].
    """
    T = np.asarray(T_indoor, dtype=float).ravel()
    if T.size < 2:
        return 0.0
    return float(np.std(T, ddof=1))


def overshoot_frequency(T_indoor: np.ndarray, upper_bound: float = 22.0) -> int:
    """Count the number of hours indoor temperature exceeds the upper bound.

    Parameters
    ----------
    T_indoor : np.ndarray
        Indoor temperature time series [°C].
    upper_bound : float
        Maximum acceptable temperature [°C].

    Returns
    -------
    int
        Number of hours with overshoot.
    """
    T = np.asarray(T_indoor, dtype=float)
    return int(np.sum(upper_bound < T))


# =============================================================================
# 耦合强度诊断（原 coupling_diagnostics.py）
# =============================================================================


def coupling_strength(
    lambda_grade: np.ndarray, electricity_price: np.ndarray
) -> dict[str, float]:
    """Compute coupling strength between grade shadow price and electricity price.

    Uses both Pearson (linear) and Spearman (monotonic) correlation.
    P-value from the Pearson test.

    Parameters
    ----------
    lambda_grade : np.ndarray
        Grade shadow price time series, shape (T,).  The dual value of
        the thermal balance constraint per timestep.
    electricity_price : np.ndarray
        TOU electricity price time series, shape (T,), [CNY/MWh].

    Returns
    -------
    dict[str, float]
        ``"pearson_r"`` — Pearson correlation coefficient in [−1, 1].
        ``"spearman_r"`` — Spearman rank correlation in [−1, 1].
        ``"p_value"`` — two-tailed p-value for Pearson r.

    Raises
    ------
    ValueError
        If the input arrays have different lengths.
    """
    x = np.asarray(lambda_grade, dtype=float).ravel()
    y = np.asarray(electricity_price, dtype=float).ravel()

    if len(x) != len(y):
        raise ValueError(
            f"Arrays must have the same length; got {len(x)} and {len(y)}"
        )

    if len(x) < 3:
        return {"pearson_r": 0.0, "spearman_r": 0.0, "p_value": 1.0}

    # Handle constant arrays (zero variance → correlation undefined)
    if np.std(x) < 1e-15 or np.std(y) < 1e-15:
        return {"pearson_r": 0.0, "spearman_r": 0.0, "p_value": 1.0}

    pearson_r, p_value = stats.pearsonr(x, y)
    spearman_r, _ = stats.spearmanr(x, y)

    return {
        "pearson_r": float(pearson_r),
        "spearman_r": float(spearman_r),
        "p_value": float(p_value),
    }
