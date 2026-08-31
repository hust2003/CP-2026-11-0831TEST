"""自适应分段断点细化（Shao 2024）。

等距分段在弯曲大的区间产生显著误差（COP 曲线在低温段非线性强）。
本模块通过**曲率自适应**加密断点：在曲率大的区域放置更多断点，
用更少的总段数达到更高的精度。

Wrapper 模式：不修改 ``physics/piecewise.py`` 的现有实现，
仅提供 ``refine_breakpoints()`` 函数生成优化后的断点列表，
供下游 SOS2 约束工厂消费。

References
----------
Shao et al. (2024) —— 自适应分段断点细化用于非线性函数 LP 近似。
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

from thermanexus.physics.piecewise import PiecewiseLinear1D


def curvature_at_points(
    x: np.ndarray,
    y: np.ndarray,
) -> np.ndarray:
    """Estimate discrete curvature |y''| / (1 + y'^2)^{3/2} at each point.

    Uses central finite differences for the first and second derivatives.

    Parameters
    ----------
    x : np.ndarray, shape (n,)
        Breakpoint x-coordinates (must be strictly increasing).
    y : np.ndarray, shape (n,)
        Function values at breakpoints.

    Returns
    -------
    np.ndarray, shape (n,)
        Absolute curvature at each point (0 at boundaries where central
        differences are unavailable).
    """
    n = len(x)
    curvature = np.zeros(n)
    if n < 3:
        return curvature

    # First derivative (central difference).
    dx = np.diff(x)
    dy = np.diff(y)
    # Avoid division by zero.
    dx = np.where(np.abs(dx) < 1e-12, 1e-12, dx)
    y_prime = dy / dx  # shape (n-1,)

    # Second derivative at interior points.
    for i in range(1, n - 1):
        h0 = x[i] - x[i - 1]
        h1 = x[i + 1] - x[i]
        if h0 < 1e-12 or h1 < 1e-12:
            continue
        # Central second derivative.
        y_double = 2.0 * (y_prime[i] / (h0 + h1) - y_prime[i - 1] / (h0 + h1))
        denom = (1.0 + ((y_prime[i - 1] + y_prime[i]) / 2.0) ** 2) ** 1.5
        curvature[i] = abs(y_double) / max(denom, 1e-12)

    return curvature


def refine_breakpoints(
    func: Callable[[float], float],
    x_min: float,
    x_max: float,
    n_initial: int = 5,
    n_final: int = 12,
    n_iterations: int = 3,
) -> list[float]:
    """Generate curvature-adaptive breakpoints for a nonlinear function.

    Redistributes a fixed number of breakpoints according to local
    curvature: more breakpoints are placed where the function bends
    sharply, fewer where it is nearly linear.

    Algorithm (Iterative Breakpoint Refinement — Shao 2024):
    1. Start with a uniform grid of *n_final* breakpoints.
    2. Evaluate curvature at each breakpoint.
    3. Compute a curvature-weighted density: regions with higher
       curvature get proportionally more breakpoints.
    4. Re-sample breakpoints from the inverse-CDF of the density.
    5. Repeat for *n_iterations* to converge.

    Parameters
    ----------
    func : callable
        Function to approximate: y = func(x).
    x_min : float
        Domain lower bound.
    x_max : float
        Domain upper bound.
    n_initial : int, default 5
        Number of initial (uniform) breakpoints for curvature estimation.
    n_final : int, default 12
        Target number of breakpoints after refinement.
    n_iterations : int, default 3
        Number of redistribution iterations.

    Returns
    -------
    list[float]
        Sorted list of adaptive breakpoints (length == n_final).
    """
    if x_max <= x_min:
        raise ValueError(f"x_max ({x_max}) must be > x_min ({x_min})")
    if n_final < 2:
        n_final = 2
    if n_initial < n_final:
        n_initial = n_final

    # Start with a fine uniform grid for curvature estimation, then
    # redistribute to n_final points.
    x_fine = np.linspace(x_min, x_max, max(n_initial, n_final * 4))
    y_fine = np.array([func(x) for x in x_fine])

    for _ in range(n_iterations):
        # Estimate curvature on the fine grid.
        curv = curvature_at_points(x_fine, y_fine)
        # Smooth curvature to avoid spurious spikes.
        curv_smooth = (
            np.convolve(curv, np.ones(3) / 3, mode="same")
            if len(curv) >= 3
            else curv
        )

        # Build a density: higher curvature → higher density.
        # Add small baseline so flat regions still get some breakpoints.
        density = curv_smooth + 0.05 * curv_smooth.max()
        if density.sum() < 1e-15:
            break  # Function is essentially linear → uniform is optimal.

        # Compute CDF of density.
        cum = np.cumsum(density)
        cum /= cum[-1]  # Normalise to [0, 1].

        # Invert CDF: sample n_final evenly-spaced quantiles.
        quantiles = np.linspace(0, 1, n_final)
        x_new = np.interp(quantiles, cum, x_fine)

        # Update fine grid for next iteration (refine around new points).
        # Add the new points to the fine grid for better curvature estimate.
        x_fine = np.sort(np.unique(np.concatenate([x_fine, x_new])))
        y_fine = np.array([func(x) for x in x_fine])

    # Return exactly n_final breakpoints.
    result = sorted(x_new.tolist())
    # Ensure endpoints are exact.
    result[0] = x_min
    result[-1] = x_max
    return result


def adaptive_piecewise_approximation(
    func: Callable[[float], float],
    x_min: float,
    x_max: float,
    n_final: int = 12,
) -> PiecewiseLinear1D:
    """Build a curvature-adaptive PiecewiseLinear1D approximation.

    Convenience wrapper combining :func:`refine_breakpoints` and
    :class:`PiecewiseLinear1D` construction.

    Parameters
    ----------
    func : callable
        Function to approximate.
    x_min, x_max : float
        Domain bounds.
    n_final : int, default 12
        Target number of breakpoints.

    Returns
    -------
    PiecewiseLinear1D
        Adaptive piecewise linear approximation.
    """
    breakpoints = refine_breakpoints(func, x_min, x_max, n_final=n_final)
    values = [func(x) for x in breakpoints]
    return PiecewiseLinear1D(breakpoints=breakpoints, values=values)


def max_approximation_error(
    func: Callable[[float], float],
    pwl: PiecewiseLinear1D,
    n_test: int = 1000,
) -> float:
    """Compute the maximum absolute error of a PWL approximation.

    Evaluates ``func`` and ``pwl`` on a fine grid and returns the
    maximum absolute difference.

    Parameters
    ----------
    func : callable
        Original function.
    pwl : PiecewiseLinear1D
        Piecewise linear approximation.
    n_test : int, default 1000
        Number of test points.

    Returns
    -------
    float
        Maximum absolute error max |func(x) - pwl.evaluate(x)|.
    """
    x_test = np.linspace(pwl.breakpoints[0], pwl.breakpoints[-1], n_test)
    y_true = np.array([func(x) for x in x_test])
    y_approx = np.array([pwl.evaluate(x) for x in x_test])
    return float(np.max(np.abs(y_true - y_approx)))
