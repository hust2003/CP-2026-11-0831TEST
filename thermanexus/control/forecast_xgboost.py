"""Direct multi-horizon XGBoost heat-load forecasting.

Each of the 48 forecast horizons has its own regressor.  The feature vector
combines a 72-hour measured history with the available 48-hour outdoor-
temperature forecast so the comparison with TFT/TCN uses the same information
set.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from thermanexus.control.forecast import QuantileForecast

if TYPE_CHECKING:
    from contracts import ModelInput

_HISTORY_LEN = 72
_PRED_LEN = 48
_LOAD_LAGS = (1, 2, 3, 6, 12, 24, 48, 72)
_TEMP_LAGS = (1, 3, 6, 12, 24, 48, 72)


def _optional_feature(
    features: dict[str, np.ndarray], name: str, length: int, default: np.ndarray
) -> np.ndarray:
    value = np.asarray(features.get(name, default), dtype=float)
    if value.shape != (length,):
        raise ValueError(f"features[{name!r}] must have shape ({length},), got {value.shape}")
    if not np.all(np.isfinite(value)):
        raise ValueError(f"features[{name!r}] must contain only finite values")
    return value


def build_xgb_features(
    past_load: np.ndarray,
    past_temp: np.ndarray,
    features: dict[str, np.ndarray],
    future_temp: np.ndarray | None = None,
    *,
    feature_set: str = "enhanced",
    heating_balance_temperature_c: float = 18.0,
) -> np.ndarray:
    """Build a fixed-size feature vector from history and future weather.

    ``future_temp`` is optional for backward compatibility.  When omitted, a
    persistence weather forecast (last observed temperature repeated 48 times)
    is used.
    """
    load = np.asarray(past_load, dtype=float)
    temp = np.asarray(past_temp, dtype=float)
    if load.shape != (_HISTORY_LEN,) or temp.shape != (_HISTORY_LEN,):
        raise ValueError("past_load and past_temp must both have shape (72,)")
    if not np.all(np.isfinite(load)) or not np.all(np.isfinite(temp)):
        raise ValueError("past_load and past_temp must contain only finite values")
    if feature_set not in {"base", "enhanced"}:
        raise ValueError("feature_set must be 'base' or 'enhanced'")

    hour = _optional_feature(features, "hour", _HISTORY_LEN, np.arange(_HISTORY_LEN) % 24)
    weekday = _optional_feature(features, "weekday", _HISTORY_LEN, np.zeros(_HISTORY_LEN))
    holiday = _optional_feature(features, "holiday", _HISTORY_LEN, np.zeros(_HISTORY_LEN))

    if future_temp is None:
        future_temp_arr = np.full(_PRED_LEN, float(temp[-1]), dtype=float)
    else:
        future_temp_arr = np.asarray(future_temp, dtype=float)
        if future_temp_arr.shape != (_PRED_LEN,):
            raise ValueError(f"future_temp must have shape (48,), got {future_temp_arr.shape}")
        if not np.all(np.isfinite(future_temp_arr)):
            raise ValueError("future_temp must contain only finite values")

    values: list[float] = [float(load[-lag]) for lag in _LOAD_LAGS]
    values.extend(float(temp[-lag]) for lag in _TEMP_LAGS)

    for window in (3, 6, 12, 24):
        segment = load[-window:]
        values.extend(
            (
                float(np.mean(segment)),
                float(np.std(segment)),
                float(np.min(segment)),
                float(np.max(segment)),
            )
        )
    for window in (6, 12, 24):
        segment = temp[-window:]
        values.extend(
            (
                float(np.mean(segment)),
                float(np.std(segment)),
                float(np.min(segment)),
                float(np.max(segment)),
            )
        )

    # Separate horizon models know their horizon index, but the complete NWP
    # vector lets them learn cold-front timing and multi-hour thermal response.
    values.extend(float(value) for value in future_temp_arr)
    values.extend(
        (
            float(np.mean(future_temp_arr)),
            float(np.std(future_temp_arr)),
            float(np.min(future_temp_arr)),
            float(np.max(future_temp_arr)),
            float(future_temp_arr[0] - temp[-1]),
            float(future_temp_arr[-1] - temp[-1]),
        )
    )
    values.extend(
        (
            float(np.sin(2.0 * np.pi * hour[-1] / 24.0)),
            float(np.cos(2.0 * np.pi * hour[-1] / 24.0)),
            float(weekday[-1]),
            float(weekday[-1] >= 5),
            float(holiday[-1]),
            float(load[-1] - load[-24]),
            float(temp[-1] - temp[-24]),
        )
    )
    if feature_set == "enhanced":
        # Heating-degree-hour features expose the physical turn-on condition.
        past_hdh = np.maximum(heating_balance_temperature_c - temp, 0.0)
        future_hdh = np.maximum(heating_balance_temperature_c - future_temp_arr, 0.0)
        values.extend(float(value) for value in future_hdh)
        for window in (6, 12, 24, 48, 72):
            segment = past_hdh[-window:]
            values.extend((float(np.sum(segment)), float(np.mean(segment))))
        for start in range(0, _PRED_LEN, 6):
            segment = future_hdh[start : start + 6]
            values.extend((float(np.sum(segment)), float(np.mean(segment))))

        # Explicit future summary and trend terms.  Mean/min/max are retained
        # in the base set; the slope and block summaries capture fronts.
        horizon_index = np.arange(_PRED_LEN, dtype=float)
        trend = float(np.polyfit(horizon_index, future_temp_arr, 1)[0])
        values.append(trend)
        for start in range(0, _PRED_LEN, 6):
            segment = future_temp_arr[start : start + 6]
            values.extend(
                (float(np.mean(segment)), float(np.min(segment)), float(np.max(segment)))
            )

        # Temperature × hour interactions let tree splits distinguish an equal
        # temperature at morning start-up from the same temperature at night.
        default_future_hour = (hour[-1] + np.arange(1, _PRED_LEN + 1)) % 24
        future_hour = _optional_feature(
            features, "future_hour", _PRED_LEN, default_future_hour
        )
        hour_sin = np.sin(2.0 * np.pi * future_hour / 24.0)
        hour_cos = np.cos(2.0 * np.pi * future_hour / 24.0)
        values.extend(float(value) for value in future_temp_arr * hour_sin)
        values.extend(float(value) for value in future_temp_arr * hour_cos)
    return np.asarray(values, dtype=np.float32)


def _import_xgboost() -> Any:
    try:
        import xgboost
    except ImportError as exc:
        raise ImportError('XGBoost support requires: pip install -e ".[ml]"') from exc
    return xgboost


class LoadForecasterXGBoost:
    """Load 48 independently trained XGBoost horizon models from a directory."""

    def __init__(self, model_dir: str) -> None:
        directory = Path(model_dir)
        metadata_path = directory / "metadata.json"
        residual_path = directory / "residual_quantiles.npz"
        required = [metadata_path, residual_path]
        required.extend(directory / f"model_h{horizon:02d}.json" for horizon in range(1, 49))
        missing = [str(path) for path in required if not path.is_file()]
        if missing:
            raise FileNotFoundError(f"XGBoost model files missing: {', '.join(missing[:3])}")

        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if metadata.get("history_len") != _HISTORY_LEN or metadata.get("pred_len") != _PRED_LEN:
            raise ValueError("Only 72-hour history and 48-hour prediction models are supported")
        self._feature_set = str(metadata.get("feature_set", "base"))
        self._heating_balance_temperature_c = float(
            metadata.get("heating_balance_temperature_c", 18.0)
        )
        xgb = _import_xgboost()
        self.models: list[Any] = []
        for horizon in range(1, _PRED_LEN + 1):
            model = xgb.XGBRegressor()
            model.load_model(directory / f"model_h{horizon:02d}.json")
            self.models.append(model)
        with np.load(residual_path) as residuals:
            self._q10 = np.asarray(residuals["q10"], dtype=float)
            self._q90 = np.asarray(residuals["q90"], dtype=float)
        if self._q10.shape != (_PRED_LEN,) or self._q90.shape != (_PRED_LEN,):
            raise ValueError("Residual quantiles must each have shape (48,)")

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
        del past_occupancy, future_occupancy
        feature_row = build_xgb_features(
            past_load,
            past_temp,
            features,
            future_temp=future_temp,
            feature_set=self._feature_set,
            heating_balance_temperature_c=self._heating_balance_temperature_c,
        )[None, :]
        median = np.asarray(
            [float(model.predict(feature_row)[0]) for model in self.models], dtype=float
        )
        median = np.clip(median, 0.0, None)
        lower = np.minimum(np.clip(median + self._q10, 0.0, None), median)
        upper = np.maximum(np.clip(median + self._q90, 0.0, None), median)
        return QuantileForecast(P10=lower, P50=median, P90=upper)


def _chronological_target_splits(
    n_timesteps: int,
    *,
    history_len: int,
    pred_len: int,
    train_ratio: float,
    calibration_ratio: float,
) -> tuple[list[int], list[int], list[int]]:
    train_cut = int(n_timesteps * train_ratio)
    cal_cut = int(n_timesteps * (train_ratio + calibration_ratio))
    train: list[int] = []
    calibration: list[int] = []
    test: list[int] = []
    for target_start in range(history_len, n_timesteps - pred_len + 1):
        target_end = target_start + pred_len
        if target_end <= train_cut:
            train.append(target_start)
        elif target_start >= train_cut and target_end <= cal_cut:
            calibration.append(target_start)
        elif target_start >= cal_cut:
            test.append(target_start)
    return train, calibration, test


def _feature_target_matrices(
    load: np.ndarray,
    temp: np.ndarray,
    starts: list[int],
    *,
    feature_set: str = "enhanced",
    heating_balance_temperature_c: float = 18.0,
) -> tuple[np.ndarray, np.ndarray]:
    x_rows: list[np.ndarray] = []
    y_rows: list[np.ndarray] = []
    for target_start in starts:
        history_start = target_start - _HISTORY_LEN
        hist_t = np.arange(history_start, target_start)
        x_rows.append(
            build_xgb_features(
                load[history_start:target_start],
                temp[history_start:target_start],
                {
                    "hour": hist_t % 24,
                    "weekday": (hist_t // 24) % 7,
                    "holiday": ((hist_t // 24) % 7 >= 5).astype(float),
                    "future_hour": np.arange(target_start, target_start + _PRED_LEN) % 24,
                },
                future_temp=temp[target_start : target_start + _PRED_LEN],
                feature_set=feature_set,
                heating_balance_temperature_c=heating_balance_temperature_c,
            )
        )
        y_rows.append(load[target_start : target_start + _PRED_LEN])
    return np.stack(x_rows), np.stack(y_rows)


def train_xgboost_forecaster(
    model_input: ModelInput,
    output_dir: str,
    *,
    history_len: int = _HISTORY_LEN,
    pred_len: int = _PRED_LEN,
    train_ratio: float = 0.70,
    calibration_ratio: float = 0.15,
    random_state: int = 42,
    n_estimators: int = 250,
    cpu_threads: int | None = None,
    horizon_jobs: int | None = None,
    progress_callback: Callable[[dict[str, float]], None] | None = None,
    feature_set: str = "enhanced",
    heating_balance_temperature_c: float = 18.0,
) -> dict[str, Any]:
    """Train direct XGBoost models with train/calibration/test separation.

    The calibration period is used only to estimate horizon-specific residual
    P10/P90 offsets.  Reported accuracy is measured on a later held-out test
    period, avoiding the optimistic validation-on-calibration behavior in the
    earlier branch implementation.
    """
    if history_len != _HISTORY_LEN or pred_len != _PRED_LEN:
        raise ValueError("This implementation requires history_len=72 and pred_len=48")
    if not 0.0 < train_ratio < 1.0 or not 0.0 < calibration_ratio < 1.0:
        raise ValueError("train_ratio and calibration_ratio must lie between 0 and 1")
    if train_ratio + calibration_ratio >= 1.0:
        raise ValueError("train_ratio + calibration_ratio must be < 1")
    if n_estimators < 1:
        raise ValueError("n_estimators must be positive")
    if cpu_threads is not None and cpu_threads < 1:
        raise ValueError("cpu_threads must be positive when provided")
    if horizon_jobs is not None and horizon_jobs < 1:
        raise ValueError("horizon_jobs must be positive when provided")
    if feature_set not in {"base", "enhanced"}:
        raise ValueError("feature_set must be 'base' or 'enhanced'")

    load = np.asarray(model_input.demand, dtype=float).sum(axis=1)
    temp = np.asarray(model_input.T_ambient, dtype=float)
    if load.ndim != 1 or temp.shape != load.shape:
        raise ValueError("ModelInput demand and ambient temperature lengths must match")
    if not np.all(np.isfinite(load)) or not np.all(np.isfinite(temp)):
        raise ValueError("ModelInput demand and ambient temperature must be finite")

    train_starts, cal_starts, test_starts = _chronological_target_splits(
        load.size,
        history_len=history_len,
        pred_len=pred_len,
        train_ratio=train_ratio,
        calibration_ratio=calibration_ratio,
    )
    if not train_starts or not cal_starts or not test_starts:
        raise ValueError(
            "Not enough timesteps for non-overlapping XGBoost train/calibration/test periods"
        )

    matrix_options = {
        "feature_set": feature_set,
        "heating_balance_temperature_c": heating_balance_temperature_c,
    }
    x_train, y_train = _feature_target_matrices(load, temp, train_starts, **matrix_options)
    x_cal, y_cal = _feature_target_matrices(load, temp, cal_starts, **matrix_options)
    x_test, y_test = _feature_target_matrices(load, temp, test_starts, **matrix_options)

    xgb = _import_xgboost()
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    train_predictions = np.empty_like(y_train)
    cal_predictions = np.empty_like(y_cal)
    test_predictions = np.empty_like(y_test)
    total_threads = cpu_threads or min(os.cpu_count() or 1, 32)
    parallel_horizons = min(pred_len, horizon_jobs or min(8, total_threads), total_threads)
    threads_per_model = max(1, total_threads // parallel_horizons)

    def fit_horizon(horizon: int) -> tuple[int, np.ndarray, np.ndarray, np.ndarray, float]:
        started = time.perf_counter()
        model = xgb.XGBRegressor(
            objective="reg:squarederror",
            n_estimators=n_estimators,
            max_depth=5,
            learning_rate=0.05,
            subsample=0.9,
            colsample_bytree=0.9,
            reg_lambda=1.0,
            random_state=random_state,
            n_jobs=threads_per_model,
            tree_method="hist",
        )
        model.fit(x_train, y_train[:, horizon])
        train_prediction = np.asarray(model.predict(x_train), dtype=train_predictions.dtype)
        cal_prediction = np.asarray(model.predict(x_cal), dtype=cal_predictions.dtype)
        test_prediction = np.asarray(model.predict(x_test), dtype=test_predictions.dtype)
        model.save_model(directory / f"model_h{horizon + 1:02d}.json")
        return (
            horizon,
            train_prediction,
            cal_prediction,
            test_prediction,
            time.perf_counter() - started,
        )

    history: list[dict[str, float]] = []
    training_started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=parallel_horizons) as executor:
        futures = [executor.submit(fit_horizon, horizon) for horizon in range(pred_len)]
        for completed, future in enumerate(as_completed(futures), start=1):
            horizon, train_prediction, cal_prediction, test_prediction, fit_seconds = (
                future.result()
            )
            train_predictions[:, horizon] = train_prediction
            cal_predictions[:, horizon] = cal_prediction
            test_predictions[:, horizon] = test_prediction
            elapsed = time.perf_counter() - training_started
            record = {
                "horizon": float(horizon + 1),
                "completed_horizons": float(completed),
                "fit_seconds": fit_seconds,
                "elapsed_seconds": elapsed,
                "eta_seconds": elapsed / completed * (pred_len - completed),
            }
            history.append(record)
            if progress_callback is not None:
                progress_callback(record)
    history.sort(key=lambda row: row["horizon"])

    calibration_residuals = y_cal - cal_predictions
    q10 = np.quantile(calibration_residuals, 0.1, axis=0)
    q90 = np.quantile(calibration_residuals, 0.9, axis=0)
    np.savez(directory / "residual_quantiles.npz", q10=q10, q90=q90)

    metadata = {
        "history_len": history_len,
        "pred_len": pred_len,
        "feature_count": int(x_train.shape[1]),
        "uses_future_temp": True,
        "feature_set": feature_set,
        "heating_balance_temperature_c": heating_balance_temperature_c,
        "split": {
            "train_ratio": train_ratio,
            "calibration_ratio": calibration_ratio,
            "test_ratio": 1.0 - train_ratio - calibration_ratio,
        },
        "random_state": random_state,
        "cpu_threads": total_threads,
        "parallel_horizons": parallel_horizons,
        "threads_per_model": threads_per_model,
    }
    (directory / "metadata.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8"
    )

    def split_metrics(
        prefix: str, predictions: np.ndarray, targets: np.ndarray
    ) -> dict[str, float]:
        median = np.clip(predictions, 0.0, None)
        lower = np.minimum(np.clip(median + q10[None, :], 0.0, None), median)
        upper = np.maximum(np.clip(median + q90[None, :], 0.0, None), median)
        error = median - targets
        denominator = np.abs(targets) + np.abs(median)
        smape_terms = np.divide(
            2.0 * np.abs(error),
            denominator,
            out=np.zeros_like(error),
            where=denominator > 0.0,
        )
        return {
            f"{prefix}_mae": float(np.mean(np.abs(error))),
            f"{prefix}_rmse": float(np.sqrt(np.mean(np.square(error)))),
            f"{prefix}_smape": float(np.mean(smape_terms)),
            f"{prefix}_interval_coverage": float(
                np.mean((targets >= lower) & (targets <= upper))
            ),
        }

    metrics: dict[str, Any] = {
        "train_samples": float(len(train_starts)),
        "calibration_samples": float(len(cal_starts)),
        "validation_samples": float(len(cal_starts)),  # compatibility alias
        "test_samples": float(len(test_starts)),
        "cpu_threads": float(total_threads),
        "parallel_horizons": float(parallel_horizons),
        "threads_per_model": float(threads_per_model),
        "feature_set": feature_set,
        "feature_count": float(x_train.shape[1]),
        "history": history,
    }
    metrics.update(split_metrics("train", train_predictions, y_train))
    metrics.update(split_metrics("calibration", cal_predictions, y_cal))
    metrics.update(split_metrics("test", test_predictions, y_test))
    return metrics
