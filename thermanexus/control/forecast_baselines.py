"""Simple statistical baselines for 72-hour load histories.

These baselines implement the same public ``predict`` contract used by the
learned forecasters so they can participate in one benchmark pipeline.
"""

from __future__ import annotations

import numpy as np

from thermanexus.control.forecast import QuantileForecast

_HISTORY_LEN = 72
_PRED_LEN = 48
_Z_90 = 1.2816


def _validated_history(past_load: np.ndarray, past_temp: np.ndarray) -> np.ndarray:
    load = np.asarray(past_load, dtype=float)
    temp = np.asarray(past_temp, dtype=float)
    if load.shape != (_HISTORY_LEN,):
        raise ValueError(f"past_load must have shape (72,), got {load.shape}")
    if temp.shape != (_HISTORY_LEN,):
        raise ValueError(f"past_temp must have shape (72,), got {temp.shape}")
    if not np.all(np.isfinite(load)) or not np.all(np.isfinite(temp)):
        raise ValueError("past_load and past_temp must contain only finite values")
    return load


class PersistenceForecaster:
    """Forecast every horizon from the most recently observed load."""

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
        del features, future_temp, past_occupancy, future_occupancy
        load = _validated_history(past_load, past_temp)
        median = np.full(_PRED_LEN, max(float(load[-1]), 0.0))
        sigma = max(float(np.std(load[-24:])), 1e-6)
        lower = np.clip(median - _Z_90 * sigma, 0.0, None)
        upper = median + _Z_90 * sigma
        return QuantileForecast(P10=lower, P50=median, P90=upper)


class SeasonalNaiveForecaster:
    """Repeat the most recent daily load profile for the next two days."""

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
        del features, future_temp, past_occupancy, future_occupancy
        load = _validated_history(past_load, past_temp)
        median = np.clip(np.tile(load[-24:], 2), 0.0, None)
        residuals = load[24:] - load[:-24]
        q10, q90 = np.quantile(residuals, [0.1, 0.9])
        lower = np.minimum(np.clip(median + q10, 0.0, None), median)
        upper = np.maximum(np.clip(median + q90, 0.0, None), median)
        return QuantileForecast(P10=lower, P50=median, P90=upper)
