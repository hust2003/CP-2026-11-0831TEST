"""Unified evaluation metrics for quantile load forecasts."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

from thermanexus.control.forecast import QuantileForecast


@dataclass(frozen=True)
class ForecastMetrics:
    """Point, peak, and uncertainty metrics for one forecast horizon.

    Ratio-valued fields are returned as fractions rather than multiplied by
    100; e.g. ``smape=0.08`` means 8%.
    """

    mae: float
    rmse: float
    wape: float
    active_load_mae: float
    active_load_rmse: float
    zero_load_false_positive_rate: float
    active_load_hours: int
    zero_load_hours: int
    cvrmse: float
    nmbe: float
    smape: float
    peak_value_error_pct: float
    peak_time_error_h: int
    interval_coverage: float | None
    interval_width: float | None
    mean_pinball_loss: float
    pinball_p10: float
    pinball_p50: float
    pinball_p90: float

    def to_dict(self) -> dict[str, float | int | None]:
        """Return a JSON/CSV-friendly mapping."""
        return asdict(self)


def _as_vector(name: str, values: np.ndarray, expected_shape: tuple[int, ...]) -> np.ndarray:
    result = np.asarray(values, dtype=float)
    if result.shape != expected_shape:
        raise ValueError(f"{name} must have shape {expected_shape}, got {result.shape}")
    if not np.all(np.isfinite(result)):
        raise ValueError(f"{name} must contain only finite values")
    return result


def quantile_pinball_loss(y_true: np.ndarray, y_pred: np.ndarray, quantile: float) -> float:
    """Mean pinball loss for one quantile."""
    if not 0.0 < quantile < 1.0:
        raise ValueError("quantile must lie strictly between 0 and 1")
    actual = np.asarray(y_true, dtype=float)
    predicted = np.asarray(y_pred, dtype=float)
    if actual.shape != predicted.shape:
        raise ValueError("y_true and y_pred must have identical shapes")
    error = actual - predicted
    return float(np.mean(np.maximum(quantile * error, (quantile - 1.0) * error)))


def evaluate_forecast(
    y_true: np.ndarray,
    forecast: QuantileForecast,
    *,
    active_load_threshold: float = 0.1,
    false_positive_threshold: float = 1.0,
) -> ForecastMetrics:
    """Evaluate a quantile forecast against observations."""
    actual = np.asarray(y_true, dtype=float)
    if actual.ndim != 1 or actual.size == 0:
        raise ValueError("y_true must be a non-empty one-dimensional array")
    if not np.all(np.isfinite(actual)):
        raise ValueError("y_true must contain only finite values")

    shape = actual.shape
    median = _as_vector("forecast.P50", forecast.P50, shape)
    lower = _as_vector("forecast.P10", forecast.P10, shape)
    upper = _as_vector("forecast.P90", forecast.P90, shape)
    if np.any(lower > median) or np.any(median > upper):
        raise ValueError("forecast quantiles must satisfy P10 <= P50 <= P90")

    error = median - actual
    mae = float(np.mean(np.abs(error)))
    rmse = float(np.sqrt(np.mean(np.square(error))))
    actual_mean = float(np.mean(actual))
    actual_sum = float(np.sum(actual))
    wape = (
        float(np.sum(np.abs(error))) / float(np.sum(np.abs(actual)))
        if not np.isclose(np.sum(np.abs(actual)), 0.0)
        else float("nan")
    )
    active_mask = actual > active_load_threshold
    zero_mask = ~active_mask
    active_error = error[active_mask]
    active_mae = (
        float(np.mean(np.abs(active_error))) if np.any(active_mask) else float("nan")
    )
    active_rmse = (
        float(np.sqrt(np.mean(np.square(active_error))))
        if np.any(active_mask)
        else float("nan")
    )
    zero_false_positive_rate = (
        float(np.mean(median[zero_mask] > false_positive_threshold))
        if np.any(zero_mask)
        else float("nan")
    )
    cvrmse = rmse / abs(actual_mean) if not np.isclose(actual_mean, 0.0) else float("nan")
    nmbe = float(np.sum(error)) / actual_sum if not np.isclose(actual_sum, 0.0) else float("nan")
    denominator = np.abs(actual) + np.abs(median)
    smape_terms = np.divide(
        2.0 * np.abs(error),
        denominator,
        out=np.zeros_like(error),
        where=denominator > 0.0,
    )
    actual_peak = float(np.max(actual))
    peak_error = (
        abs(float(np.max(median)) - actual_peak) / abs(actual_peak)
        if not np.isclose(actual_peak, 0.0)
        else float("nan")
    )

    pinball_p10 = quantile_pinball_loss(actual, lower, 0.1)
    pinball_p50 = quantile_pinball_loss(actual, median, 0.5)
    pinball_p90 = quantile_pinball_loss(actual, upper, 0.9)

    return ForecastMetrics(
        mae=mae,
        rmse=rmse,
        wape=wape,
        active_load_mae=active_mae,
        active_load_rmse=active_rmse,
        zero_load_false_positive_rate=zero_false_positive_rate,
        active_load_hours=int(np.count_nonzero(active_mask)),
        zero_load_hours=int(np.count_nonzero(zero_mask)),
        cvrmse=cvrmse,
        nmbe=nmbe,
        smape=float(np.mean(smape_terms)),
        peak_value_error_pct=peak_error,
        peak_time_error_h=abs(int(np.argmax(median)) - int(np.argmax(actual))),
        interval_coverage=float(np.mean((actual >= lower) & (actual <= upper))),
        interval_width=float(np.mean(upper - lower)),
        mean_pinball_loss=float(np.mean([pinball_p10, pinball_p50, pinball_p90])),
        pinball_p10=pinball_p10,
        pinball_p50=pinball_p50,
        pinball_p90=pinball_p90,
    )
