"""Shared data loading and rolling evaluation for load-forecast benchmarks.

The competition repository contains a TRNSYS Beijing-office fixture with one
calendar year of hourly heating load and outdoor temperature.  This module
turns it into a reproducible 72h -> 48h benchmark and keeps all forecasters on
the same information set.
"""

from __future__ import annotations

import csv
import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal, Protocol

import numpy as np
import pandas as pd

from contracts import ModelInput
from thermanexus.control.forecast import QuantileForecast
from thermanexus.control.forecast_metrics import ForecastMetrics, evaluate_forecast

_HISTORY_LEN = 72
_PRED_LEN = 48
HeatingDataMode = Literal["linear_longest", "circular_longest", "full_year"]


class ForecastProtocol(Protocol):
    """Common runtime contract implemented by all benchmark forecasters."""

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
class BenchmarkResult:
    """Aggregate result for one model over equal-length rolling windows."""

    model: str
    n_windows: int
    weather_mode: str
    mae: float
    rmse: float
    cvrmse: float
    nmbe: float
    smape: float
    peak_value_error_pct: float
    peak_time_error_h: float
    interval_coverage: float
    interval_width: float
    mean_pinball_loss: float
    pinball_p10: float
    pinball_p50: float
    pinball_p90: float
    # Added after the legacy fields with defaults to preserve construction by
    # downstream reports/tests that still pass the original schema.
    wape: float = float("nan")
    micro_mae: float = float("nan")
    micro_rmse: float = float("nan")
    micro_wape: float = float("nan")
    active_load_mae: float = float("nan")
    active_load_rmse: float = float("nan")
    zero_load_false_positive_rate: float = float("nan")
    active_load_hours: int = 0
    zero_load_hours: int = 0

    def to_dict(self) -> dict[str, str | int | float]:
        return asdict(self)


def _raw_trnsys_series(path: str | Path) -> tuple[np.ndarray, np.ndarray]:
    """Load and validate the complete 8760-hour TRNSYS series."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    try:
        hourly = payload["data"]["hourly_data"]
        load = np.asarray(hourly["heat"], dtype=float)
        temp = np.asarray(hourly["tamb"], dtype=float)
        time = np.asarray(hourly["time"], dtype=float)
    except (KeyError, TypeError) as exc:
        raise ValueError("TRNSYS fixture must contain data.hourly_data.{heat,tamb,time}") from exc
    if load.shape != temp.shape or load.shape != time.shape or load.ndim != 1:
        raise ValueError("TRNSYS heat/tamb/time arrays must be one-dimensional and equal-length")
    if load.size == 8761 and np.isclose(time[0], 0.0):
        load, temp = load[1:], temp[1:]
    if not np.all(np.isfinite(load)) or not np.all(np.isfinite(temp)):
        raise ValueError("TRNSYS load and temperature arrays must be finite")
    return np.clip(load, 0.0, None), temp


def _active_day_runs(active: np.ndarray) -> list[tuple[int, int]]:
    """Return half-open linear runs of active days."""
    runs: list[tuple[int, int]] = []
    run_start: int | None = None
    for day, is_active in enumerate(active):
        if is_active and run_start is None:
            run_start = day
        if run_start is not None and (not is_active or day == active.size - 1):
            run_end = day + 1 if is_active and day == active.size - 1 else day
            runs.append((run_start, run_end))
            run_start = None
    return runs


def load_trnsys_series_with_metadata(
    path: str | Path,
    *,
    mode: HeatingDataMode = "circular_longest",
) -> tuple[np.ndarray, np.ndarray, dict[str, object]]:
    """Load a selected TRNSYS series and describe exactly which days were used.

    The fixture has 8761 points because the first row is the TRNSYS initial
    condition at t=0.  It is dropped to obtain the conventional 8760 hourly
    samples. ``circular_longest`` treats the end and beginning of the calendar
    year as adjacent, preserving a complete cross-year heating season.
    """
    if mode not in {"linear_longest", "circular_longest", "full_year"}:
        raise ValueError(f"Unsupported TRNSYS data mode: {mode}")

    load, temp = _raw_trnsys_series(path)
    raw_timesteps = int(load.size)
    n_days = load.size // 24
    if n_days < 30:
        raise ValueError("Need at least 30 complete days to select a heating period")
    daily_mean = load[: n_days * 24].reshape(n_days, 24).mean(axis=1)
    threshold = max(0.1, 0.01 * float(np.max(daily_mean)))
    active = daily_mean > threshold
    runs = _active_day_runs(active)
    if not runs:
        raise ValueError("No heating period detected in TRNSYS fixture")

    if mode == "full_year":
        selected_ranges = [(0, n_days)]
    elif mode == "linear_longest":
        selected_ranges = [max(runs, key=lambda pair: pair[1] - pair[0])]
    else:
        candidates: list[list[tuple[int, int]]] = [[run] for run in runs]
        if len(runs) >= 2 and runs[0][0] == 0 and runs[-1][1] == n_days:
            # Chronological order for a cross-year season is December -> January.
            candidates.append([runs[-1], runs[0]])
        selected_ranges = max(
            candidates,
            key=lambda ranges: sum(end - start for start, end in ranges),
        )

    load_parts = [load[start * 24 : end * 24] for start, end in selected_ranges]
    temp_parts = [temp[start * 24 : end * 24] for start, end in selected_ranges]
    load = np.concatenate(load_parts)
    temp = np.concatenate(temp_parts)

    if load.size < 500:
        raise ValueError(
            "Selected series is too short for a 72h->48h train/validation/test benchmark"
        )
    selected_days = np.zeros(n_days, dtype=bool)
    for start, end in selected_ranges:
        selected_days[start:end] = True
    metadata: dict[str, object] = {
        "selection_mode": mode,
        "source_timesteps": raw_timesteps,
        "selected_timesteps": int(load.size),
        "selected_day_ranges": [
            {"start_day": int(start), "end_day_exclusive": int(end)}
            for start, end in selected_ranges
        ],
        "wraps_year_boundary": len(selected_ranges) > 1,
        "heating_threshold": float(threshold),
        "active_days": int(np.count_nonzero(active)),
        "daily_mean_heat": daily_mean.tolist(),
        "selected_days": selected_days.tolist(),
    }
    return load, temp, metadata


def load_trnsys_series(
    path: str | Path,
    *,
    heating_only: bool = True,
    heating_mode: HeatingDataMode | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Load TRNSYS heat/temperature using a leakage-safe data selection mode.

    ``heating_only`` is retained for compatibility. New callers should use
    ``heating_mode``; the heating-season default is now cross-year aware.
    """
    mode = heating_mode or ("circular_longest" if heating_only else "full_year")
    load, temp, _metadata = load_trnsys_series_with_metadata(path, mode=mode)
    return load, temp


def plot_heating_selection_diagnostic(
    metadata: dict[str, object], output_path: str | Path
) -> None:
    """Plot daily heat demand and highlight days selected for the experiment."""
    import matplotlib.pyplot as plt

    daily_mean = np.asarray(metadata["daily_mean_heat"], dtype=float)
    selected = np.asarray(metadata["selected_days"], dtype=bool)
    days = np.arange(daily_mean.size)
    fig, ax = plt.subplots(figsize=(11, 4.5))
    ax.plot(days, daily_mean, color="black", linewidth=1.1, label="Daily mean heat")
    ax.fill_between(
        days,
        0.0,
        daily_mean,
        where=selected,
        color="tab:red",
        alpha=0.28,
        label="Selected for experiment",
    )
    ax.axhline(
        float(metadata["heating_threshold"]),
        color="tab:blue",
        linestyle="--",
        linewidth=1.0,
        label="Heating-day threshold",
    )
    ax.set_xlabel("Day of year (zero based)")
    ax.set_ylabel("Daily mean heat load")
    ax.set_title(
        f"TRNSYS selection: {metadata['selection_mode']} "
        f"({metadata['selected_timesteps']} h)"
    )
    ax.legend()
    fig.tight_layout()
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination, dpi=160)
    plt.close(fig)


def series_to_model_input(load: np.ndarray, temp: np.ndarray) -> ModelInput:
    """Create the minimal repository ``ModelInput`` required by ML trainers."""
    load_arr = np.asarray(load, dtype=float)
    temp_arr = np.asarray(temp, dtype=float)
    if load_arr.ndim != 1 or temp_arr.shape != load_arr.shape:
        raise ValueError("load and temp must be equal-length one-dimensional arrays")
    n = load_arr.size
    return ModelInput(
        demand=load_arr[:, None],
        T_ambient=temp_arr,
        solar_irradiance=np.zeros(n, dtype=float),
        electricity_price=np.ones(n, dtype=float),
        zone_ids=["trnsys-zone"],
        source_ids=[],
        storage_ids=[],
        timesteps=list(range(n)),
    )


def series_to_tft_dataframe(load: np.ndarray, temp: np.ndarray) -> pd.DataFrame:
    """Build the domain DataFrame expected by ``train_tft(df=...)``."""
    load_arr = np.asarray(load, dtype=float)
    temp_arr = np.asarray(temp, dtype=float)
    if load_arr.ndim != 1 or temp_arr.shape != load_arr.shape:
        raise ValueError("load and temp must be equal-length one-dimensional arrays")
    t = np.arange(load_arr.size)
    weekday = ((t // 24) % 7).astype(float)
    return pd.DataFrame(
        {
            "time_idx": t,
            "load_MW": load_arr,
            "temp_C": temp_arr,
            "hour_sin": np.sin(2.0 * np.pi * (t % 24) / 24.0),
            "hour_cos": np.cos(2.0 * np.pi * (t % 24) / 24.0),
            "weekday": weekday,
            "holiday": (weekday >= 5).astype(float),
            # The fixture has no building occupancy schedule.  Keeping it zero
            # is explicit and reproducible; real competition data should supply
            # a scenario-derived occupancy vector.
            "occupancy": np.zeros(load_arr.size, dtype=float),
            "group_id": "trnsys-zone",
        }
    )


def _window_features(target_start: int) -> dict[str, np.ndarray]:
    history_t = np.arange(target_start - _HISTORY_LEN, target_start)
    future_t = np.arange(target_start, target_start + _PRED_LEN)
    return {
        "hour": history_t % 24,
        "weekday": (history_t // 24) % 7,
        "holiday": ((history_t // 24) % 7 >= 5).astype(float),
        "future_hour": future_t % 24,
        "future_weekday": (future_t // 24) % 7,
        "future_holiday": ((future_t // 24) % 7 >= 5).astype(float),
    }


def rolling_target_starts(
    n_timesteps: int,
    *,
    start_target: int,
    end_target: int,
    stride: int = _PRED_LEN,
) -> list[int]:
    """Return non-overlapping (by default) 48h evaluation target starts."""
    if stride < 1:
        raise ValueError("stride must be positive")
    first = max(start_target, _HISTORY_LEN)
    last = min(end_target, n_timesteps) - _PRED_LEN
    if last < first:
        return []
    return list(range(first, last + 1, stride))


def evaluate_rolling_forecaster(
    model_name: str,
    forecaster: ForecastProtocol,
    load: np.ndarray,
    temp: np.ndarray,
    *,
    start_target: int,
    end_target: int,
    stride: int = _PRED_LEN,
    weather_mode: str = "oracle",
    progress_callback: Callable[[dict[str, float]], None] | None = None,
) -> tuple[BenchmarkResult, list[tuple[int, QuantileForecast, np.ndarray]]]:
    """Evaluate one forecaster on a chronological target period.

    ``weather_mode='oracle'`` uses the fixture's observed future temperature as
    a stand-in for an NWP forecast.  This is suitable for comparing load-model
    architectures, but final competition experiments should replace it with the
    provided weather forecast data.  ``'persistence'`` repeats the last observed
    temperature and is useful as a stress test.
    """
    load_arr = np.asarray(load, dtype=float)
    temp_arr = np.asarray(temp, dtype=float)
    if load_arr.shape != temp_arr.shape or load_arr.ndim != 1:
        raise ValueError("load and temp must be equal-length one-dimensional arrays")
    if weather_mode not in {"oracle", "persistence"}:
        raise ValueError("weather_mode must be 'oracle' or 'persistence'")

    starts = rolling_target_starts(
        load_arr.size,
        start_target=start_target,
        end_target=end_target,
        stride=stride,
    )
    if not starts:
        raise ValueError("No complete 72h->48h evaluation windows in requested period")

    window_metrics: list[ForecastMetrics] = []
    records: list[tuple[int, QuantileForecast, np.ndarray]] = []
    evaluation_started = time.perf_counter()
    for window_index, target_start in enumerate(starts, start=1):
        history_start = target_start - _HISTORY_LEN
        actual = load_arr[target_start : target_start + _PRED_LEN]
        if weather_mode == "oracle":
            future_temp = temp_arr[target_start : target_start + _PRED_LEN]
        else:
            future_temp = np.full(_PRED_LEN, temp_arr[target_start - 1], dtype=float)
        forecast = forecaster.predict(
            load_arr[history_start:target_start],
            temp_arr[history_start:target_start],
            _window_features(target_start),
            future_temp=future_temp,
        )
        window_metrics.append(evaluate_forecast(actual, forecast))
        records.append((target_start, forecast, actual.copy()))
        if progress_callback is not None:
            elapsed = time.perf_counter() - evaluation_started
            progress_callback(
                {
                    "completed_windows": float(window_index),
                    "total_windows": float(len(starts)),
                    "elapsed_seconds": elapsed,
                    "eta_seconds": elapsed / window_index * (len(starts) - window_index),
                }
            )

    def mean(name: str) -> float:
        values = np.asarray([float(getattr(metric, name)) for metric in window_metrics])
        return float(np.nanmean(values))

    # Global/micro metrics concatenate every non-overlapping test window before
    # aggregating.  This avoids averaging ratios with different denominators.
    micro_forecast = QuantileForecast(
        P10=np.concatenate([record[1].P10 for record in records]),
        P50=np.concatenate([record[1].P50 for record in records]),
        P90=np.concatenate([record[1].P90 for record in records]),
    )
    micro_metrics = evaluate_forecast(
        np.concatenate([record[2] for record in records]), micro_forecast
    )

    result = BenchmarkResult(
        model=model_name,
        n_windows=len(window_metrics),
        weather_mode=weather_mode,
        mae=mean("mae"),
        rmse=mean("rmse"),
        wape=mean("wape"),
        micro_mae=micro_metrics.mae,
        micro_rmse=micro_metrics.rmse,
        micro_wape=micro_metrics.wape,
        active_load_mae=micro_metrics.active_load_mae,
        active_load_rmse=micro_metrics.active_load_rmse,
        zero_load_false_positive_rate=micro_metrics.zero_load_false_positive_rate,
        active_load_hours=micro_metrics.active_load_hours,
        zero_load_hours=micro_metrics.zero_load_hours,
        cvrmse=mean("cvrmse"),
        nmbe=mean("nmbe"),
        smape=mean("smape"),
        peak_value_error_pct=mean("peak_value_error_pct"),
        peak_time_error_h=mean("peak_time_error_h"),
        interval_coverage=mean("interval_coverage"),
        interval_width=mean("interval_width"),
        mean_pinball_loss=mean("mean_pinball_loss"),
        pinball_p10=mean("pinball_p10"),
        pinball_p50=mean("pinball_p50"),
        pinball_p90=mean("pinball_p90"),
    )
    return result, records


def save_benchmark_results(results: list[BenchmarkResult], output_dir: str | Path) -> None:
    """Write benchmark summary as both CSV and JSON."""
    if not results:
        raise ValueError("results must not be empty")
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    rows = [result.to_dict() for result in results]
    (destination / "forecast_benchmark.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (destination / "forecast_benchmark.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def plot_forecast_record(
    model_name: str,
    record: tuple[int, QuantileForecast, np.ndarray],
    output_path: str | Path,
) -> None:
    """Save one 48h forecast plot for a report/slide deck."""
    import matplotlib.pyplot as plt

    target_start, forecast, actual = record
    horizon = np.arange(_PRED_LEN)
    fig, ax = plt.subplots(figsize=(9, 4.5))
    ax.plot(horizon, actual, label="Observed")
    ax.plot(horizon, forecast.P50, label="P50 forecast")
    ax.fill_between(horizon, forecast.P10, forecast.P90, alpha=0.2, label="P10-P90")
    ax.set_xlabel("Forecast horizon (h)")
    ax.set_ylabel("Heat load")
    ax.set_title(f"{model_name}: 48h forecast (target start={target_start})")
    ax.legend()
    fig.tight_layout()
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination, dpi=160)
    plt.close(fig)


def save_forecast_records(
    model_name: str,
    records: list[tuple[int, QuantileForecast, np.ndarray]],
    output_path: str | Path,
) -> None:
    """Persist every evaluated window/horizon so metrics can be recomputed."""
    rows: list[dict[str, int | float | str]] = []
    for window_index, (target_start, forecast, actual) in enumerate(records):
        for horizon in range(_PRED_LEN):
            rows.append(
                {
                    "model": model_name,
                    "window_index": window_index,
                    "target_start": target_start,
                    "horizon_h": horizon + 1,
                    "actual": float(actual[horizon]),
                    "p10": float(forecast.P10[horizon]),
                    "p50": float(forecast.P50[horizon]),
                    "p90": float(forecast.P90[horizon]),
                }
            )
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame.from_records(rows).to_csv(destination, index=False)


def save_window_metrics(
    model_name: str,
    records: list[tuple[int, QuantileForecast, np.ndarray]],
    output_path: str | Path,
) -> None:
    """Save one complete metric row for every held-out forecast window."""
    rows: list[dict[str, str | int | float | None]] = []
    for window_index, (target_start, forecast, actual) in enumerate(records):
        row: dict[str, str | int | float | None] = {
            "model": model_name,
            "window_index": window_index,
            "target_start": target_start,
        }
        row.update(evaluate_forecast(actual, forecast).to_dict())
        rows.append(row)
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame.from_records(rows).to_csv(destination, index=False)
