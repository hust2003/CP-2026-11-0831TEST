"""Reporting and visualization utilities for forecast experiments."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import numpy as np

from thermanexus.control.forecast import QuantileForecast
from thermanexus.control.forecast_benchmark import BenchmarkResult

ForecastRecord = tuple[int, QuantileForecast, np.ndarray]


def model_slug(name: str) -> str:
    """Return a stable filesystem-safe model name."""
    return name.lower().replace(" ", "_").replace("+", "plus")


def _pyplot() -> Any:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    return plt


def save_training_history(
    model_name: str,
    history: list[dict[str, float]],
    output_dir: str | Path,
) -> None:
    """Save epoch/horizon training history as CSV and JSON."""
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    slug = model_slug(model_name)
    (destination / f"{slug}_history.json").write_text(
        json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if not history:
        return
    fieldnames = list(history[0])
    with (destination / f"{slug}_history.csv").open(
        "w", encoding="utf-8", newline=""
    ) as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(history)


def save_split_metrics(
    training_metrics: dict[str, object], output_path: str | Path
) -> None:
    """Flatten model split metrics into a convenient CSV table."""
    prefixes = ("train", "validation", "calibration", "test")
    rows: list[dict[str, str | float]] = []
    for model_name, model_metrics in training_metrics.items():
        if not isinstance(model_metrics, dict):
            continue
        for key, value in model_metrics.items():
            if not isinstance(value, int | float):
                continue
            for prefix in prefixes:
                marker = f"{prefix}_"
                if key.startswith(marker):
                    rows.append(
                        {
                            "model": model_name,
                            "split": prefix,
                            "metric": key[len(marker) :],
                            "value": float(value),
                        }
                    )
                    break
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8", newline="") as file:
        fieldnames = ["model", "split", "metric", "value"]
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def plot_training_histories(
    histories: dict[str, list[dict[str, float]]], output_path: str | Path
) -> None:
    """Plot available training and validation loss histories."""
    usable = {
        name: rows
        for name, rows in histories.items()
        if rows and any("train_loss" in row or "validation_loss" in row for row in rows)
    }
    if not usable:
        return
    plt = _pyplot()
    fig, axes = plt.subplots(len(usable), 1, figsize=(10, 4 * len(usable)), squeeze=False)
    for axis, (name, rows) in zip(axes[:, 0], usable.items(), strict=True):
        epochs = np.asarray([row.get("epoch", index + 1) for index, row in enumerate(rows)])
        train = np.asarray([row.get("train_loss", np.nan) for row in rows], dtype=float)
        validation = np.asarray([row.get("validation_loss", np.nan) for row in rows], dtype=float)
        if np.any(np.isfinite(train)):
            axis.plot(epochs, train, label="Train loss", linewidth=1.8)
        if np.any(np.isfinite(validation)):
            axis.plot(epochs, validation, label="Validation loss", linewidth=1.8)
        axis.set_title(f"{name} learning curve")
        axis.set_xlabel("Epoch")
        axis.set_ylabel("Loss")
        axis.grid(alpha=0.25)
        axis.legend()
    fig.tight_layout()
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination, dpi=180)
    plt.close(fig)


def plot_training_durations(
    histories: dict[str, list[dict[str, float]]], output_path: str | Path
) -> None:
    """Visualize epoch time or per-horizon fit time for every trained model."""
    usable = {name: rows for name, rows in histories.items() if rows}
    if not usable:
        return
    plt = _pyplot()
    fig, axes = plt.subplots(len(usable), 1, figsize=(11, 3.5 * len(usable)), squeeze=False)
    for axis, (name, rows) in zip(axes[:, 0], usable.items(), strict=True):
        if "horizon" in rows[0]:
            ordered = sorted(rows, key=lambda row: row["horizon"])
            x = [row["horizon"] for row in ordered]
            seconds = [row["fit_seconds"] for row in ordered]
            axis.bar(x, seconds, color="tab:green")
            axis.set_xlabel("Forecast horizon")
            axis.set_ylabel("Fit seconds")
        else:
            x = [row["epoch"] for row in rows]
            seconds = [row["epoch_seconds"] for row in rows]
            axis.plot(x, seconds, marker="o", markersize=3)
            axis.set_xlabel("Epoch")
            axis.set_ylabel("Epoch seconds")
        axis.set_title(f"{name} training duration")
        axis.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination, dpi=180)
    plt.close(fig)


def plot_split_metrics(
    training_metrics: dict[str, object], output_path: str | Path
) -> None:
    """Compare train/validation/test MAE and RMSE for fitted models."""
    plotted: list[tuple[str, dict[str, float]]] = []
    for name, values in training_metrics.items():
        if not isinstance(values, dict) or "train_rmse" not in values:
            continue
        plotted.append(
            (
                name,
                {
                    key: float(value)
                    for key, value in values.items()
                    if isinstance(value, int | float)
                },
            )
        )
    if not plotted:
        return
    plt = _pyplot()
    fig, axes = plt.subplots(1, 2, figsize=(13, 5))
    splits = ("train", "validation", "calibration", "test")
    colors = ("tab:blue", "tab:orange", "tab:orange", "tab:green")
    for axis, metric in zip(axes, ("mae", "rmse"), strict=True):
        x = np.arange(len(plotted), dtype=float)
        active_splits = [
            split
            for split in splits
            if any(f"{split}_{metric}" in values for _name, values in plotted)
        ]
        width = 0.8 / max(len(active_splits), 1)
        for index, split in enumerate(active_splits):
            values = [metrics.get(f"{split}_{metric}", np.nan) for _name, metrics in plotted]
            axis.bar(
                x - 0.4 + width / 2 + index * width,
                values,
                width,
                label=split.title(),
                color=colors[splits.index(split)],
            )
        axis.set_xticks(x, [name for name, _values in plotted], rotation=20, ha="right")
        axis.set_title(f"Internal split {metric.upper()}")
        axis.grid(axis="y", alpha=0.25)
        axis.legend()
    fig.tight_layout()
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination, dpi=180)
    plt.close(fig)


def plot_benchmark_comparison(
    results: list[BenchmarkResult], output_path: str | Path
) -> None:
    """Create a report-ready dashboard of aggregate model metrics."""
    if not results:
        return
    plt = _pyplot()
    names = [result.model for result in results]
    x = np.arange(len(names))
    width = 0.38
    fig, axes = plt.subplots(2, 3, figsize=(17, 9))

    axes[0, 0].bar(x - width / 2, [r.micro_mae for r in results], width, label="Micro MAE")
    axes[0, 0].bar(x + width / 2, [r.micro_rmse for r in results], width, label="Micro RMSE")
    axes[0, 0].set_title("Global/micro point error")

    axes[0, 1].bar(
        x - width / 2, [100.0 * r.micro_wape for r in results], width, label="WAPE"
    )
    axes[0, 1].bar(
        x + width / 2, [100.0 * r.smape for r in results], width, label="sMAPE"
    )
    axes[0, 1].set_title("Primary WAPE and auxiliary sMAPE (%)")

    axes[0, 2].bar(x, [100.0 * r.interval_coverage for r in results])
    axes[0, 2].axhline(80.0, color="tab:red", linestyle="--", label="Nominal 80%")
    axes[0, 2].set_title("P10-P90 coverage (%)")

    axes[1, 0].bar(x, [r.mean_pinball_loss for r in results])
    axes[1, 0].set_title("Mean pinball loss")

    axes[1, 1].bar(x, [r.interval_width for r in results])
    axes[1, 1].set_title("Mean prediction interval width")

    axes[1, 2].bar(
        x - width / 2,
        [r.active_load_rmse for r in results],
        width,
        label="Active-hour RMSE",
    )
    axes[1, 2].bar(
        x + width / 2,
        [100.0 * r.zero_load_false_positive_rate for r in results],
        width,
        label="Zero-hour false positive (%)",
    )
    axes[1, 2].set_title("Heating-state performance")

    for axis in axes.flat:
        axis.set_xticks(x, names, rotation=25, ha="right")
        axis.grid(axis="y", alpha=0.25)
        handles, labels = axis.get_legend_handles_labels()
        if handles and labels:
            axis.legend()
    fig.suptitle("Forecast benchmark — held-out test set", fontsize=15)
    fig.tight_layout()
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination, dpi=180)
    plt.close(fig)


def _stack_records(records: list[ForecastRecord]) -> tuple[np.ndarray, ...]:
    actual = np.stack([record[2] for record in records])
    p10 = np.stack([np.asarray(record[1].P10, dtype=float) for record in records])
    p50 = np.stack([np.asarray(record[1].P50, dtype=float) for record in records])
    p90 = np.stack([np.asarray(record[1].P90, dtype=float) for record in records])
    return actual, p10, p50, p90


def plot_horizon_errors(
    records_by_model: dict[str, list[ForecastRecord]], output_path: str | Path
) -> None:
    """Plot MAE and RMSE for every forecast lead time."""
    if not records_by_model:
        return
    plt = _pyplot()
    horizon = np.arange(1, 49)
    fig, axes = plt.subplots(2, 1, figsize=(12, 8), sharex=True)
    for name, records in records_by_model.items():
        actual, _p10, p50, _p90 = _stack_records(records)
        error = p50 - actual
        axes[0].plot(horizon, np.mean(np.abs(error), axis=0), label=name)
        axes[1].plot(horizon, np.sqrt(np.mean(np.square(error), axis=0)), label=name)
    axes[0].set_ylabel("MAE")
    axes[0].set_title("Error by forecast horizon")
    axes[1].set_ylabel("RMSE")
    axes[1].set_xlabel("Forecast horizon (h)")
    for axis in axes:
        axis.grid(alpha=0.25)
        axis.legend(ncol=2)
    fig.tight_layout()
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination, dpi=180)
    plt.close(fig)


def plot_interval_coverage_by_horizon(
    records_by_model: dict[str, list[ForecastRecord]], output_path: str | Path
) -> None:
    """Plot empirical P10-P90 coverage for each lead time."""
    if not records_by_model:
        return
    plt = _pyplot()
    horizon = np.arange(1, 49)
    fig, ax = plt.subplots(figsize=(12, 5))
    for name, records in records_by_model.items():
        actual, p10, _p50, p90 = _stack_records(records)
        coverage = 100.0 * np.mean((actual >= p10) & (actual <= p90), axis=0)
        ax.plot(horizon, coverage, label=name)
    ax.axhline(80.0, color="black", linestyle="--", linewidth=1.2, label="Nominal 80%")
    ax.set_xlabel("Forecast horizon (h)")
    ax.set_ylabel("Coverage (%)")
    ax.set_ylim(0.0, 105.0)
    ax.set_title("Prediction interval calibration by horizon")
    ax.grid(alpha=0.25)
    ax.legend(ncol=2)
    fig.tight_layout()
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination, dpi=180)
    plt.close(fig)


def plot_continuous_test_predictions(
    records_by_model: dict[str, list[ForecastRecord]], output_path: str | Path
) -> None:
    """Concatenate all non-overlapping test windows and compare P50 traces."""
    if not records_by_model:
        return
    plt = _pyplot()
    first_records = next(iter(records_by_model.values()))
    actual = np.concatenate([record[2] for record in first_records])
    hours = np.arange(actual.size)
    fig, ax = plt.subplots(figsize=(16, 6))
    ax.plot(hours, actual, color="black", linewidth=2.0, label="Observed")
    for name, records in records_by_model.items():
        p50 = np.concatenate([np.asarray(record[1].P50, dtype=float) for record in records])
        ax.plot(hours, p50, linewidth=1.15, alpha=0.9, label=name)
    for boundary in range(48, actual.size, 48):
        ax.axvline(boundary, color="grey", alpha=0.12, linewidth=0.7)
    ax.set_xlabel("Concatenated held-out test hour")
    ax.set_ylabel("Heat load")
    ax.set_title("All non-overlapping held-out test windows")
    ax.grid(alpha=0.2)
    ax.legend(ncol=3)
    fig.tight_layout()
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination, dpi=180)
    plt.close(fig)


def plot_model_test_series(
    model_name: str, records: list[ForecastRecord], output_path: str | Path
) -> None:
    """Plot the complete test trace and uncertainty band for one model."""
    if not records:
        return
    plt = _pyplot()
    actual, p10, p50, p90 = _stack_records(records)
    actual_flat = actual.reshape(-1)
    p10_flat = p10.reshape(-1)
    p50_flat = p50.reshape(-1)
    p90_flat = p90.reshape(-1)
    hours = np.arange(actual_flat.size)
    fig, ax = plt.subplots(figsize=(15, 5))
    ax.plot(hours, actual_flat, color="black", linewidth=1.7, label="Observed")
    ax.plot(hours, p50_flat, color="tab:blue", linewidth=1.2, label="P50")
    ax.fill_between(hours, p10_flat, p90_flat, color="tab:blue", alpha=0.2, label="P10-P90")
    ax.set_xlabel("Concatenated held-out test hour")
    ax.set_ylabel("Heat load")
    ax.set_title(f"{model_name} — complete held-out test prediction")
    ax.grid(alpha=0.2)
    ax.legend()
    fig.tight_layout()
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination, dpi=180)
    plt.close(fig)


def write_experiment_summary(
    results: list[BenchmarkResult],
    metadata: dict[str, Any],
    output_path: str | Path,
) -> None:
    """Write a compact Markdown index for one self-contained run directory."""
    lines = [
        "# Forecast experiment summary",
        "",
        f"- Seed: `{metadata['seed']}`",
        f"- Selected data: `{metadata['n_timesteps']} h`",
        f"- Data mode: `{metadata['data_selection']['selection_mode']}`",
        f"- Weather mode: `{metadata['weather_mode']}`",
        f"- Total elapsed: `{metadata['total_elapsed_seconds']:.1f} s`",
        "",
        "## Held-out test metrics",
        "",
        "| Model | Micro RMSE | Micro MAE | WAPE | Active RMSE | Zero FPR | Coverage | Width |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for result in results:
        lines.append(
            f"| {result.model} | {result.micro_rmse:.4f} | {result.micro_mae:.4f} | "
            f"{100.0 * result.micro_wape:.2f}% | {result.active_load_rmse:.4f} | "
            f"{100.0 * result.zero_load_false_positive_rate:.2f}% | "
            f"{100.0 * result.interval_coverage:.2f}% | {result.interval_width:.4f} |"
        )
    lines.extend(
        [
            "",
            "## Main artifacts",
            "",
            "- `metrics/forecast_benchmark.csv`: aggregate held-out metrics",
            "- `metrics/windows/*.csv`: metrics for every held-out 48 h window",
            "- `metrics/training_metrics.json`: training/validation/test metrics and timing",
            "- `metrics/postprocessing_calibration.json`: calibration-only horizon weights, "
            "gate and conformal corrections",
            "- `models/*.parity.json`: exact-window TFT PyTorch/ONNX P10/P50/P90 parity checks",
            "- `logs/experiment.log`: stage and progress log",
            "- `logs/*_history.csv`: epoch/horizon-level training history",
            "- `predictions/*.csv`: every evaluated window and horizon",
            "- `plots/comparison/`: cross-model visualizations",
            "- `plots/training/`: learning curves",
            "- `plots/forecasts/`: model-level test forecasts",
            "- `models/`: serialized model artifacts",
            "",
        ]
    )
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("\n".join(lines), encoding="utf-8")
