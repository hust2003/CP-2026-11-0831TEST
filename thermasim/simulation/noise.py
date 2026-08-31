"""用于 MPC 鲁棒性验证的传感器噪声模型。

提供按测量类型注入噪声的功能，并支持故障模式（漂移、冻结、跳变），
模拟真实的传感器退化情形。不导入 thermanexus 任何模块。
"""

import numpy as np


def _resolve_rng(rng: np.random.Generator | None) -> np.random.Generator:
    """rng 缺省时回退全局 ``np.random``（legacy 行为）。

    全局 ``np.random`` 类型上是 Module 而非 Generator，但 normal/uniform
    签名一致、运行时兼容——静态检查在此放行。
    """
    return rng if rng is not None else np.random  # type: ignore[return-value]


def apply_temperature_noise(
    value: float,
    fault: bool = False,
    drift_hours: float = 0.0,
    sigma: float = 0.3,
    rng: np.random.Generator | None = None,
) -> float:
    """Apply Gaussian noise to a temperature measurement.

    Parameters
    ----------
    value : float
        True temperature [degC].
    fault : bool
        If ``True``, add a cumulative drift proportional to *drift_hours*.
    drift_hours : float
        Hours since fault onset.  Drift = *drift_hours* x 5/24 [degC].
    sigma : float
        Standard deviation of the Gaussian noise [degC].
    rng : np.random.Generator or None
        Random generator for reproducibility; defaults to the global
        ``np.random`` (legacy behaviour).

    Returns
    -------
    float
        Noisy temperature [degC].
    """
    rng = _resolve_rng(rng)
    noise = rng.normal(0.0, sigma)
    result = value + noise
    if fault:
        drift = drift_hours * 5.0 / 24.0
        result += drift
    return float(result)


def apply_flow_noise(
    value: float,
    fault: bool = False,
    frozen_last: float | None = None,
    fs_pct: float = 0.02,
    rng: np.random.Generator | None = None,
) -> tuple[float, float]:
    """Apply multiplicative Gaussian noise to a flow measurement.

    Parameters
    ----------
    value : float
        True flow rate [m^3/s] or [kg/s].
    fault : bool
        If ``True``, return the *frozen_last* value (sensor freeze).
    frozen_last : float or None
        Previous noisy value, used as freeze output.  Required when
        *fault* is ``True``; defaults to *value* when ``None``.
    fs_pct : float
        Relative noise standard deviation (dimensionless).  0.02 = 2 %.
    rng : np.random.Generator or None
        Random generator for reproducibility; defaults to the global
        ``np.random`` (legacy behaviour).

    Returns
    -------
    tuple[float, float]
        ``(noisy_value, frozen_last)``.  *frozen_last* is updated to
        *noisy_value* when *fault* is ``False``, otherwise unchanged.
    """
    rng = _resolve_rng(rng)
    if fault:
        if frozen_last is None:
            frozen_last = float(value)
        return (float(frozen_last), float(frozen_last))

    noise_frac = rng.normal(0.0, fs_pct)
    noisy = value * (1.0 + noise_frac)
    noisy = max(0.0, float(noisy))
    return (noisy, noisy)


def apply_soc_noise(
    value: float,
    fault: bool = False,
    sigma: float = 0.01,
    rng: np.random.Generator | None = None,
) -> float:
    """Apply noise to a state-of-charge measurement.

    Parameters
    ----------
    value : float
        True SOC [0, 1].
    fault : bool
        If ``True``, add a uniform jump in [-0.1, 0.1].
    sigma : float
        Standard deviation of the Gaussian noise (dimensionless).
    rng : np.random.Generator or None
        Random generator for reproducibility; defaults to the global
        ``np.random`` (legacy behaviour).

    Returns
    -------
    float
        Noisy SOC, clamped to [0, 1].
    """
    rng = _resolve_rng(rng)
    noise = rng.normal(0.0, sigma)
    result = value + noise
    if fault:
        jump = rng.uniform(-0.1, 0.1)
        result += jump
    result = max(0.0, min(1.0, float(result)))
    return result
