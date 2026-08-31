"""Tests for forecast experiment reporting and visualization."""

import numpy as np
import pytest

from thermanexus.control.forecast import QuantileForecast
from thermanexus.control.forecast_benchmark import BenchmarkResult
from thermanexus.control.forecast_reporting import (
    plot_benchmark_comparison,
    plot_continuous_test_predictions,
    plot_horizon_errors,
    plot_interval_coverage_by_horizon,
    plot_model_test_series,
    plot_split_metrics,
    plot_training_durations,
    plot_training_histories,
    save_split_metrics,
    save_training_history,
)


def _result() -> BenchmarkResult:
    return BenchmarkResult(
        model="demo",
        n_windows=2,
        weather_mode="oracle",
        mae=1.0,
        rmse=1.2,
        cvrmse=0.1,
        nmbe=0.01,
        smape=0.08,
        peak_value_error_pct=0.05,
        peak_time_error_h=1.0,
        interval_coverage=0.8,
        interval_width=4.0,
        mean_pinball_loss=0.5,
        pinball_p10=0.4,
        pinball_p50=0.5,
        pinball_p90=0.6,
    )


def _records() -> list[tuple[int, QuantileForecast, np.ndarray]]:
    records = []
    for index in range(2):
        actual = np.linspace(20.0 + index, 30.0 + index, 48)
        records.append(
            (
                100 + 48 * index,
                QuantileForecast(P10=actual - 2.0, P50=actual + 0.5, P90=actual + 2.0),
                actual,
            )
        )
    return records


def test_reporting_writes_histories_and_plots(tmp_path):
    pytest.importorskip("matplotlib")
    history = [
        {
            "epoch": 1.0,
            "train_loss": 2.0,
            "validation_loss": 2.5,
            "epoch_seconds": 1.0,
            "elapsed_seconds": 1.0,
            "eta_seconds": 1.0,
            "learning_rate": 0.001,
        },
        {
            "epoch": 2.0,
            "train_loss": 1.0,
            "validation_loss": 1.5,
            "epoch_seconds": 1.0,
            "elapsed_seconds": 2.0,
            "eta_seconds": 0.0,
            "learning_rate": 0.001,
        },
    ]
    metrics = {
        "demo": {
            "train_mae": 0.8,
            "train_rmse": 1.0,
            "validation_mae": 1.0,
            "validation_rmse": 1.2,
            "test_mae": 1.1,
            "test_rmse": 1.3,
        }
    }
    records = {"demo": _records()}

    save_training_history("demo", history, tmp_path / "logs")
    save_split_metrics(metrics, tmp_path / "metrics" / "split_metrics.csv")
    plot_training_histories({"demo": history}, tmp_path / "training.png")
    plot_training_durations({"demo": history}, tmp_path / "duration.png")
    plot_split_metrics(metrics, tmp_path / "split.png")
    plot_benchmark_comparison([_result()], tmp_path / "benchmark.png")
    plot_horizon_errors(records, tmp_path / "horizon.png")
    plot_interval_coverage_by_horizon(records, tmp_path / "coverage.png")
    plot_continuous_test_predictions(records, tmp_path / "continuous.png")
    plot_model_test_series("demo", records["demo"], tmp_path / "model.png")

    expected = (
        "logs/demo_history.csv",
        "logs/demo_history.json",
        "metrics/split_metrics.csv",
        "training.png",
        "duration.png",
        "split.png",
        "benchmark.png",
        "horizon.png",
        "coverage.png",
        "continuous.png",
        "model.png",
    )
    for relative_path in expected:
        path = tmp_path / relative_path
        assert path.is_file()
        assert path.stat().st_size > 0
