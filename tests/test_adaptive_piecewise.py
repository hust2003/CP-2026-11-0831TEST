"""optimization/adaptive_piecewise.py 单元测试。"""

import numpy as np
import pytest

from thermanexus.optimization.adaptive_piecewise import (
    adaptive_piecewise_approximation,
    curvature_at_points,
    max_approximation_error,
    refine_breakpoints,
)
from thermanexus.physics.piecewise import PiecewiseLinear1D


def test_curvature_at_points_quadratic():
    """Curvature of x^2 is constant (up to boundary effects)."""
    x = np.linspace(-5, 5, 100)
    y = x ** 2
    curv = curvature_at_points(x, y)
    # Interior curvature should be positive and roughly uniform.
    interior = curv[10:-10]
    assert (interior > 0).all()
    # x^2 has constant curvature 2 / (1 + 4x^2)^{3/2} — bounded by 2.
    assert curv.max() <= 2.0 + 0.1


def test_curvature_at_points_linear():
    """Curvature of a linear function is zero."""
    x = np.linspace(0, 10, 50)
    y = 3 * x + 5
    curv = curvature_at_points(x, y)
    assert np.allclose(curv, 0.0, atol=1e-10)


def test_refine_breakpoints_increases_count():
    """Refinement adds breakpoints up to n_final."""
    def _cubic(x):
        return x ** 3  # Cubic — high curvature at extremes.
    func = _cubic
    bp = refine_breakpoints(func, -3, 3, n_initial=4, n_final=10)
    assert len(bp) >= 4
    assert len(bp) <= 12  # Allow some slack.


def test_refine_breakpoints_sorted_and_bounded():
    """Breakpoints are sorted and within [x_min, x_max]."""
    def _sine(x):
        return np.sin(x)
    func = _sine
    bp = refine_breakpoints(func, 0, np.pi, n_final=8)
    assert bp == sorted(bp)
    assert bp[0] >= 0 - 1e-10
    assert bp[-1] <= np.pi + 1e-10


def test_refine_breakpoints_concentrated_in_high_curvature():
    """More breakpoints near high-curvature regions (Gaussian peak)."""
    # Gaussian: max curvature at centre, low in tails.
    def _gaussian(x):
        return np.exp(-50 * (x - 0.5) ** 2)
    func = _gaussian
    bp = refine_breakpoints(func, 0, 1, n_initial=20, n_final=12)
    # Count breakpoints in centre vs tails.
    near_centre = sum(1 for b in bp if 0.4 < b < 0.6)
    near_tails = sum(1 for b in bp if b < 0.2 or b > 0.8)
    # Adaptive should concentrate more near the peak centre.
    assert near_centre >= near_tails, (
        f"centre={near_centre}, tails={near_tails}, breakpoints={bp}"
    )


def test_refine_breakpoints_rejects_invalid_domain():
    """x_max <= x_min raises ValueError."""
    with pytest.raises(ValueError, match="x_max"):
        refine_breakpoints(lambda x: x, 5, 3)


def test_adaptive_piecewise_approximation_reduces_error():
    """Adaptive PWL has lower max error than uniform PWL for the same
    number of breakpoints on a peaked function."""
    # Gaussian peak: high curvature at centre, flat in tails.
    # Adaptive should concentrate breakpoints near the peak.
    def _gaussian(x):
        return np.exp(-50 * (x - 0.5) ** 2)
    func = _gaussian

    n_bp = 12
    # Adaptive.
    pwl_adaptive = adaptive_piecewise_approximation(func, 0, 1, n_final=n_bp)
    err_adaptive = max_approximation_error(func, pwl_adaptive)
    n_adaptive = len(pwl_adaptive.breakpoints)

    # Uniform with the SAME number of breakpoints.
    x_uniform = np.linspace(0, 1, n_adaptive)
    pwl_uniform = PiecewiseLinear1D(
        breakpoints=list(x_uniform),
        values=[func(x) for x in x_uniform],
    )
    err_uniform = max_approximation_error(func, pwl_uniform)

    # Adaptive should be significantly better for peaked functions.
    assert err_adaptive < err_uniform, (
        f"adaptive err={err_adaptive:.4f} (n={n_adaptive}) should be < "
        f"uniform err={err_uniform:.4f}"
    )


def test_max_approximation_error_exact_function():
    """Error of a PWL built from the function itself is small."""
    def _square(x):
        return x ** 2
    func = _square
    pwl = PiecewiseLinear1D(
        breakpoints=[-2, -1, 0, 1, 2],
        values=[4, 1, 0, 1, 4],
    )
    err = max_approximation_error(func, pwl, n_test=500)
    # Max error of x^2 approximated by 4 segments on [-2, 2] is at midpoints.
    assert err < 0.3  # Loose bound.


def test_refine_breakpoints_few_iterations():
    """With n_iterations=1, still produces valid breakpoints."""
    def _square(x):
        return x ** 2
    func = _square
    bp = refine_breakpoints(func, -1, 1, n_initial=3, n_final=6, n_iterations=1)
    assert len(bp) >= 3
    assert len(bp) <= 8
