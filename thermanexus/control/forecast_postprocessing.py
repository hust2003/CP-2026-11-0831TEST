"""Calibration-only post-processing for load forecasts.

The components in this module do not introduce a new forecasting model.  They
turn an existing forecast into a heating-on/off-aware forecast and calibrate
its P10-P90 interval using only held-out calibration labels.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Protocol

import numpy as np

from thermanexus.control.forecast import QuantileForecast


class _Forecaster(Protocol):
    def predict(
        self,
        past_load: np.ndarray,
        past_temp: np.ndarray,
        features: dict[str, np.ndarray],
        future_temp: np.ndarray | None = None,
        *,
        past_occupancy: np.ndarray | None = None,
        future_occupancy: np.ndarray | None = None,
    ) -> QuantileForecast: ...


@dataclass(frozen=True)
class HeatingGateConfig:
    """Deterministic first-stage heating-on/off gate."""

    enabled: bool = True
    temperature_off_threshold_c: float = 15.0
    prediction_off_threshold_mw: float = 2.0
    zero_output_mw: float = 0.0

    def to_dict(self) -> dict[str, float | bool]:
        return asdict(self)


def apply_heating_gate(
    forecast: QuantileForecast,
    future_temp: np.ndarray,
    config: HeatingGateConfig,
) -> QuantileForecast:
    """Apply the heating state gate to an already computed forecast."""
    values = np.stack((forecast.P10, forecast.P50, forecast.P90), axis=-1).astype(float)
    temperature = np.asarray(future_temp, dtype=float)
    if temperature.shape != (values.shape[0],):
        raise ValueError("future_temp must match the forecast horizon")
    if config.enabled:
        heating_off = (temperature >= config.temperature_off_threshold_c) | (
            values[:, 1] <= config.prediction_off_threshold_mw
        )
        values[heating_off, :] = config.zero_output_mw
    values = np.clip(np.sort(values, axis=-1), 0.0, None)
    return QuantileForecast(values[:, 0], values[:, 1], values[:, 2])


def tune_heating_gate(
    y_true: np.ndarray,
    p50: np.ndarray,
    future_temp: np.ndarray,
    *,
    temperature_candidates_c: tuple[float, ...] = (10.0, 12.0, 14.0, 15.0, 16.0, 18.0),
    prediction_candidates_mw: tuple[float, ...] = (0.5, 1.0, 2.0, 5.0),
) -> tuple[HeatingGateConfig, dict[str, float]]:
    """Tune a simple two-stage gate on the calibration split only."""
    actual = np.asarray(y_true, dtype=float)
    predicted = np.asarray(p50, dtype=float)
    temperature = np.asarray(future_temp, dtype=float)
    if actual.shape != predicted.shape or actual.shape != temperature.shape:
        raise ValueError("gate calibration arrays must have identical shapes")
    best: tuple[float, float, float, np.ndarray] | None = None
    for temp_threshold in temperature_candidates_c:
        for pred_threshold in prediction_candidates_mw:
            off = (temperature >= temp_threshold) | (predicted <= pred_threshold)
            gated = predicted.copy()
            gated[off] = 0.0
            rmse = float(np.sqrt(np.mean(np.square(gated - actual))))
            candidate = (rmse, temp_threshold, pred_threshold, gated)
            if best is None or candidate[0] < best[0]:
                best = candidate
    assert best is not None
    rmse, temp_threshold, pred_threshold, gated = best
    zero = actual <= 0.1
    stats = {
        "calibration_rmse": rmse,
        "calibration_mae": float(np.mean(np.abs(gated - actual))),
        "calibration_zero_false_positive_rate": (
            float(np.mean(gated[zero] > 1.0)) if np.any(zero) else float("nan")
        ),
    }
    return (
        HeatingGateConfig(
            enabled=True,
            temperature_off_threshold_c=float(temp_threshold),
            prediction_off_threshold_mw=float(pred_threshold),
        ),
        stats,
    )


class HeatingGatedForecaster:
    """Wrap an existing regressor with a configurable heating state stage."""

    def __init__(self, base: _Forecaster, config: HeatingGateConfig) -> None:
        self.base = base
        self.config = config

    def predict(
        self,
        past_load: np.ndarray,
        past_temp: np.ndarray,
        features: dict[str, np.ndarray],
        future_temp: np.ndarray | None = None,
        *,
        past_occupancy: np.ndarray | None = None,
        future_occupancy: np.ndarray | None = None,
    ) -> QuantileForecast:
        base = self.base.predict(
            past_load,
            past_temp,
            features,
            future_temp,
            past_occupancy=past_occupancy,
            future_occupancy=future_occupancy,
        )
        if future_temp is None:
            future_temp = np.full(np.asarray(base.P50).shape, past_temp[-1], dtype=float)
        return apply_heating_gate(base, np.asarray(future_temp), self.config)


@dataclass(frozen=True)
class HorizonConformalCalibrator:
    """Horizon-wise conformalized quantile regression correction."""

    corrections_mw: np.ndarray
    nominal_coverage: float = 0.8

    @classmethod
    def fit(
        cls,
        actual: np.ndarray,
        p10: np.ndarray,
        p50: np.ndarray,
        p90: np.ndarray,
        *,
        nominal_coverage: float = 0.8,
    ) -> tuple[HorizonConformalCalibrator, dict[str, Any]]:
        y = np.asarray(actual, dtype=float)
        lower = np.asarray(p10, dtype=float)
        median = np.asarray(p50, dtype=float)
        upper = np.asarray(p90, dtype=float)
        if y.ndim != 2 or not (y.shape == lower.shape == median.shape == upper.shape):
            raise ValueError("conformal arrays must share shape [windows, horizon]")
        if not 0.0 < nominal_coverage < 1.0:
            raise ValueError("nominal_coverage must lie between zero and one")
        scores = np.maximum(lower - y, y - upper)
        n_windows = y.shape[0]
        # Smallest empirical rank meeting the nominal calibration coverage,
        # independently for every lead.  This is deliberately less
        # conservative than the optional (n+1) finite-sample correction: the
        # experiment objective asks for coverage close to 80% and minimum
        # width, and all achieved coverage is reported transparently.
        level = min(1.0, np.ceil(n_windows * nominal_coverage) / n_windows)
        corrections = np.quantile(scores, level, axis=0, method="higher")
        # Do not let interval shrinkage cross P50 for any calibration member.
        minimum = np.maximum(lower - median, median - upper).max(axis=0)
        corrections = np.maximum(corrections, minimum)
        calibrated_lower = np.minimum(lower - corrections, median)
        calibrated_upper = np.maximum(upper + corrections, median)
        before_coverage = np.mean((y >= lower) & (y <= upper), axis=0)
        after_coverage = np.mean(
            (y >= calibrated_lower) & (y <= calibrated_upper), axis=0
        )
        report: dict[str, Any] = {
            "nominal_coverage": nominal_coverage,
            "empirical_quantile_level": float(level),
            "n_calibration_windows": int(n_windows),
            "corrections_mw": corrections.tolist(),
            "coverage_before_global": float(np.mean(before_coverage)),
            "coverage_after_global": float(np.mean(after_coverage)),
            "coverage_before_by_horizon": before_coverage.tolist(),
            "coverage_after_by_horizon": after_coverage.tolist(),
            "width_before_mw": float(np.mean(upper - lower)),
            "width_after_mw": float(np.mean(calibrated_upper - calibrated_lower)),
        }
        return cls(corrections.astype(float), nominal_coverage), report

    def apply(self, forecast: QuantileForecast) -> QuantileForecast:
        lower = np.asarray(forecast.P10, dtype=float)
        median = np.asarray(forecast.P50, dtype=float)
        upper = np.asarray(forecast.P90, dtype=float)
        if lower.shape != self.corrections_mw.shape:
            raise ValueError("conformal correction length must match forecast horizon")
        calibrated = np.stack(
            (
                np.minimum(lower - self.corrections_mw, median),
                median,
                np.maximum(upper + self.corrections_mw, median),
            ),
            axis=-1,
        )
        calibrated = np.clip(np.sort(calibrated, axis=-1), 0.0, None)
        return QuantileForecast(calibrated[:, 0], calibrated[:, 1], calibrated[:, 2])


class ConformalCalibratedForecaster:
    """Apply a fitted horizon-wise conformal correction to a base forecaster."""

    def __init__(self, base: _Forecaster, calibrator: HorizonConformalCalibrator) -> None:
        self.base = base
        self.calibrator = calibrator

    def predict(
        self,
        past_load: np.ndarray,
        past_temp: np.ndarray,
        features: dict[str, np.ndarray],
        future_temp: np.ndarray | None = None,
        *,
        past_occupancy: np.ndarray | None = None,
        future_occupancy: np.ndarray | None = None,
    ) -> QuantileForecast:
        forecast = self.base.predict(
            past_load,
            past_temp,
            features,
            future_temp,
            past_occupancy=past_occupancy,
            future_occupancy=future_occupancy,
        )
        return self.calibrator.apply(forecast)
