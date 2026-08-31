"""Weighted ensembles for quantile heat-load forecasts."""

from __future__ import annotations

from typing import Protocol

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


def optimize_ensemble_weight(
    y_true: np.ndarray,
    first_forecast: np.ndarray,
    second_forecast: np.ndarray,
    *,
    metric: str = "rmse",
    grid_size: int = 101,
) -> float:
    """Choose the first-model weight on a validation/calibration set.

    Parameters accept any identically-shaped arrays, so callers can flatten
    ``[n_windows, 48]`` P50 predictions before use.  The selected weight is
    constrained to ``[0, 1]``.
    """
    actual = np.asarray(y_true, dtype=float)
    first = np.asarray(first_forecast, dtype=float)
    second = np.asarray(second_forecast, dtype=float)
    if actual.shape != first.shape or actual.shape != second.shape:
        raise ValueError("y_true and both forecast arrays must have identical shapes")
    if not all(np.all(np.isfinite(v)) for v in (actual, first, second)):
        raise ValueError("ensemble calibration arrays must contain only finite values")
    if metric not in {"rmse", "mae"}:
        raise ValueError("metric must be 'rmse' or 'mae'")
    if grid_size < 2:
        raise ValueError("grid_size must be at least 2")

    weights = np.linspace(0.0, 1.0, grid_size)
    losses = []
    for weight in weights:
        pred = weight * first + (1.0 - weight) * second
        if metric == "rmse":
            losses.append(float(np.sqrt(np.mean(np.square(pred - actual)))))
        else:
            losses.append(float(np.mean(np.abs(pred - actual))))
    return float(weights[int(np.argmin(losses))])


def optimize_horizon_group_weights(
    y_true: np.ndarray,
    first_forecast: np.ndarray,
    second_forecast: np.ndarray,
    *,
    group_size: int = 6,
    metric: str = "rmse",
    grid_size: int = 101,
) -> np.ndarray:
    """Learn independent first-model weights for consecutive horizon groups.

    Inputs must be ``[n_calibration_windows, horizon]``.  No test labels are
    accepted by this API; the benchmark calls it only with calibration records.
    For the 48-hour experiment and ``group_size=6`` this returns eight weights
    for 1–6, 7–12, ..., 43–48 h.
    """
    actual = np.asarray(y_true, dtype=float)
    first = np.asarray(first_forecast, dtype=float)
    second = np.asarray(second_forecast, dtype=float)
    if actual.ndim != 2 or actual.shape != first.shape or actual.shape != second.shape:
        raise ValueError("horizon calibration arrays must share shape [windows, horizon]")
    if group_size < 1 or actual.shape[1] % group_size != 0:
        raise ValueError("group_size must divide the forecast horizon")
    return np.asarray(
        [
            optimize_ensemble_weight(
                actual[:, start : start + group_size],
                first[:, start : start + group_size],
                second[:, start : start + group_size],
                metric=metric,
                grid_size=grid_size,
            )
            for start in range(0, actual.shape[1], group_size)
        ],
        dtype=float,
    )


class EnsembleLoadForecaster:
    """Blend matching quantiles from two independently trained models.

    ``xgb_weight`` is retained as the constructor name for compatibility with
    the earlier branch, but the two members may be any forecasters that obey
    the shared prediction contract (e.g. XGBoost+TCN or TFT+TCN).
    """

    def __init__(
        self,
        xgb_forecaster: _Forecaster,
        tcn_forecaster: _Forecaster,
        *,
        xgb_weight: float | np.ndarray = 0.5,
        horizon: int = 48,
    ) -> None:
        raw_weight = np.asarray(xgb_weight, dtype=float)
        if raw_weight.ndim > 1 or raw_weight.size < 1:
            raise ValueError("xgb_weight must be a scalar or one-dimensional array")
        if np.any((raw_weight < 0.0) | (raw_weight > 1.0)):
            raise ValueError("xgb_weight values must be between 0 and 1")
        if raw_weight.size not in {1, horizon} and horizon % raw_weight.size != 0:
            raise ValueError("weight count must be one, the horizon, or divide the horizon")
        self._first = xgb_forecaster
        self._second = tcn_forecaster
        if raw_weight.size == 1:
            self._weights = np.full(horizon, float(raw_weight.reshape(-1)[0]))
        elif raw_weight.size == horizon:
            self._weights = raw_weight.reshape(-1).copy()
        else:
            self._weights = np.repeat(raw_weight.reshape(-1), horizon // raw_weight.size)

    @property
    def weight(self) -> float | np.ndarray:
        """Scalar-compatible or horizon-wise first-member weights."""
        return (
            float(self._weights[0])
            if np.allclose(self._weights, self._weights[0])
            else self._weights.copy()
        )

    @property
    def horizon_weights(self) -> np.ndarray:
        """Expanded weight for every forecast horizon."""
        return self._weights.copy()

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
        first = self._first.predict(
            past_load,
            past_temp,
            features,
            future_temp,
            past_occupancy=past_occupancy,
            future_occupancy=future_occupancy,
        )
        second = self._second.predict(
            past_load,
            past_temp,
            features,
            future_temp,
            past_occupancy=past_occupancy,
            future_occupancy=future_occupancy,
        )
        weight = self._weights
        combined = np.stack(
            (
                weight * np.asarray(first.P10) + (1.0 - weight) * np.asarray(second.P10),
                weight * np.asarray(first.P50) + (1.0 - weight) * np.asarray(second.P50),
                weight * np.asarray(first.P90) + (1.0 - weight) * np.asarray(second.P90),
            ),
            axis=-1,
        )
        if combined.shape != (48, 3) or not np.all(np.isfinite(combined)):
            raise ValueError("Both ensemble members must return finite 48-hour forecasts")
        combined = np.clip(np.sort(combined, axis=-1), 0.0, None)
        return QuantileForecast(
            P10=combined[:, 0], P50=combined[:, 1], P90=combined[:, 2]
        )


class MeanEnsembleForecaster:
    """Average matching quantiles from multiple seed instances of one model."""

    def __init__(self, forecasters: list[_Forecaster]) -> None:
        if not forecasters:
            raise ValueError("forecasters must contain at least one fitted model")
        self._forecasters = list(forecasters)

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
        members = [
            model.predict(
                past_load,
                past_temp,
                features,
                future_temp,
                past_occupancy=past_occupancy,
                future_occupancy=future_occupancy,
            )
            for model in self._forecasters
        ]
        combined = np.stack(
            [
                np.mean([np.asarray(member.P10) for member in members], axis=0),
                np.mean([np.asarray(member.P50) for member in members], axis=0),
                np.mean([np.asarray(member.P90) for member in members], axis=0),
            ],
            axis=-1,
        )
        combined = np.clip(np.sort(combined, axis=-1), 0.0, None)
        return QuantileForecast(combined[:, 0], combined[:, 1], combined[:, 2])
