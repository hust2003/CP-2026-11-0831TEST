"""1R1C 建筑参数有界最小二乘标定。

从实测热需求数据标定合并围护结构热损系数。然后将该系数投影至
U_wall 和 ach_total，以先验为引导——只有总热损乘子可从稳态数据
辨识（两个参数作用于同一 dT 项）。

References
----------
D5 — building parameter LS calibration (identifiability conditions:
      >=72h continuous data with positive demand, Delta T >= 10 deg C,
      no NaN in measured load). Only hours with Q_measured > 0 are used
      in the fit; zero-demand hours do not constrain envelope parameters.
"""

from __future__ import annotations

import dataclasses

import numpy as np
from scipy.optimize import lsq_linear

from thermanexus.physics.building import RHO_CP, Building1R1C, BuildingParams


def calibrate_building_params(
    T_out: np.ndarray,
    I_solar: np.ndarray,
    Q_measured: np.ndarray,
    prior: BuildingParams,
    bounds: tuple[float, float] | None = None,
) -> BuildingParams:
    """Calibrate U_wall and ach_total from measured heat load data.

    Uses bounded linear least squares (``scipy.optimize.lsq_linear``) to
    fit a single effective loss coefficient k, then projects it onto
    U_wall and ach_total using prior proportions.

    Only the combined heat loss coefficient (U·A_env + RHO_CP·ach·V)
    is identifiable from steady-state heating demand data, because both
    U_wall and ach multiply the same temperature difference term.
    Non-calibrated parameters (floor area, SHGC, etc.) are inherited
    from ``prior`` unchanged.

    Identifiability pre-conditions (raise ValueError if not met):
    1. Q_measured contains no NaN values.
    2. >=72 hours with positive measured demand (Q_measured > 0).
    3. max(T_out) - min(T_out) >= 10 deg C on positive-demand subset
       (sufficient temperature variation for LS identifiability).

    Parameters
    ----------
    T_out : np.ndarray, shape [T]
        Hourly outdoor temperature [deg C].
    I_solar : np.ndarray, shape [T]
        Hourly horizontal solar irradiance [W/m2].
    Q_measured : np.ndarray, shape [T]
        Hourly measured heat load [kW].
    prior : BuildingParams
        Prior parameter estimates (from archetype).
    bounds : tuple[float, float] or None
        Relative bounds (lower, upper) on the calibrated coefficient
        multiplier. Default (0.5, 2.0) — total loss stays within 0.5x
        to 2.0x of prior.

    Returns
    -------
    BuildingParams
        Calibrated parameters.  U_wall_W_per_m2K and ach_total are
        scaled by the fitted multiplier; all others match ``prior``.
    """
    # --- Pre-condition: no NaN in measured load ---
    if np.any(np.isnan(Q_measured)):
        raise ValueError("Q_measured contains NaN")

    if bounds is None:
        bounds = (0.5, 2.0)

    # --- Filter to hours with positive measured demand ---
    pos_mask = Q_measured > 1e-6
    T_pos = int(np.sum(pos_mask))
    if T_pos < 72:
        raise ValueError(
            f"insufficient data: need >=72h continuous hourly data, got {T_pos}h"
        )
    T_out_p = T_out[pos_mask]
    I_solar_p = I_solar[pos_mask]
    Q_measured_p = Q_measured[pos_mask]
    T = T_pos

    # --- Pre-condition: temperature variation in positive-demand subset ---
    dT_range = float(np.max(T_out_p) - np.min(T_out_p))
    if dT_range < 10.0:
        raise ValueError(
            f"insufficient temperature variation: "
            f"Delta T = {dT_range:.1f} deg C < 10 deg C"
        )

    # --- Build 1D linear system: a·k = b ---
    # The combined loss is:
    #   loss = (prior_U * A_env + RHO_CP * prior_ach * V) * dT * k / 3600
    # where k is the scaling factor (dimensionless multiplier).
    # Only k is identifiable; U = k * prior_U, ach = k * prior_ach.
    # 2026-08-16 P1-1：通风项 /1000→/3600（与 ventilation_loss 单位修正
    # 同步——RHO_CP·ACH·V 为 kJ/(K·h)，换算 kW/K 除 3600；否则拟合模型
    # 与数据生成物理不一致，标定系数系统性偏置）。
    bld_prior = Building1R1C(prior)
    T_in = prior.T_indoor_setpoint
    dT_arr = np.maximum(T_in - T_out_p, 0.0)

    # Prior total loss per deg C [kW/K]——围护 U·A 为 W/K（/1000 → kW/K）；
    # 通风 RHO_CP·ACH·V 为 kJ/(K·h)（/3600 → kW/K，单位修正后**不再**参与
    # 外层 /1000——否则被二次除 1000，通风项丢失 3.6×）。
    prior_loss_per_K = (
        prior.U_wall_W_per_m2K * prior.envelope_area_m2 / 1000.0
        + RHO_CP * prior.ach_total * prior.volume_m3 / 3600.0
    )

    # Design vector: total prior loss per timestep [kW]
    a = dT_arr * prior_loss_per_K

    # Known gains from prior
    gains = np.array([
        bld_prior.solar_gain(float(I_solar_p[t])) + bld_prior.internal_gains(1.0)
        for t in range(T)
    ])

    # Target: Q_measured + gains = k * (prior total loss)
    b = Q_measured_p + gains

    # 1D bounded LS: find multiplier k
    k_lb = bounds[0]
    k_ub = bounds[1]
    result = lsq_linear(a.reshape(-1, 1), b, bounds=([k_lb], [k_ub]))
    k = float(result.x[0])

    # Project calibrated multiplier onto U_wall and ach_total
    calibrated_dict = dataclasses.asdict(prior)
    calibrated_dict["U_wall_W_per_m2K"] = k * prior.U_wall_W_per_m2K
    calibrated_dict["ach_total"] = k * prior.ach_total

    return BuildingParams(**calibrated_dict)
