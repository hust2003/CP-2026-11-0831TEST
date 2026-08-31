#!/usr/bin/env python3
"""Train and compare heat-load forecasters on the repository TRNSYS fixture.

Example (quick smoke run):
    python scripts/benchmark_forecasters.py --models persistence,seasonal,xgboost,tcn \
        --tcn-epochs 3 --xgb-estimators 20

Full comparison (includes TFT; GPU recommended):
    python scripts/benchmark_forecasters.py --models persistence,seasonal,xgboost,tcn,tft \
        --data-mode circular_longest --tcn-epochs 100 --tft-epochs 100 \
        --xgb-estimators 250 --device cuda --precision bf16-mixed --cpu-threads 32

The default weather mode is ``oracle`` because the fixture contains observed
outdoor temperature rather than an NWP forecast.  Final competition results
should replace this with the official forecast meteorology.
"""

from __future__ import annotations

import argparse
import datetime as dt
import itertools
import json
import logging
import os
import platform
import sys
import time
from pathlib import Path

import numpy as np

from thermanexus.control.forecast import LoadForecasterTFT, train_tft
from thermanexus.control.forecast_baselines import PersistenceForecaster, SeasonalNaiveForecaster
from thermanexus.control.forecast_benchmark import (
    BenchmarkResult,
    evaluate_rolling_forecaster,
    load_trnsys_series_with_metadata,
    plot_forecast_record,
    plot_heating_selection_diagnostic,
    rolling_target_starts,
    save_benchmark_results,
    save_forecast_records,
    save_window_metrics,
    series_to_model_input,
    series_to_tft_dataframe,
)
from thermanexus.control.forecast_ensemble import (
    EnsembleLoadForecaster,
    MeanEnsembleForecaster,
    optimize_horizon_group_weights,
)
from thermanexus.control.forecast_postprocessing import (
    ConformalCalibratedForecaster,
    HeatingGatedForecaster,
    HorizonConformalCalibrator,
    tune_heating_gate,
)
from thermanexus.control.forecast_reporting import (
    model_slug,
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
    write_experiment_summary,
)
from thermanexus.control.forecast_tcn import LoadForecasterTCN, train_tcn_forecaster
from thermanexus.control.forecast_xgboost import LoadForecasterXGBoost, train_xgboost_forecaster


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data",
        default="tests/fixtures/trnsys_beijing_office.json",
        help="TRNSYS JSON fixture path",
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help=(
            "Exact run directory. By default a timestamped directory is created under "
            "artifacts/forecast_benchmark"
        ),
    )
    parser.add_argument(
        "--models",
        default="persistence,seasonal,xgboost,tcn,tft",
        help="Comma-separated: persistence,seasonal,xgboost,tcn,tft",
    )
    parser.add_argument("--tcn-epochs", type=int, default=30)
    parser.add_argument("--tft-epochs", type=int, default=10)
    parser.add_argument("--xgb-estimators", type=int, default=100)
    parser.add_argument(
        "--tcn-ensemble-seeds",
        default="42,43,44",
        help="Three comma-separated TCN seeds used for the averaged prediction",
    )
    parser.add_argument("--tcn-weight-decay", type=float, default=1e-4)
    parser.add_argument(
        "--tcn-scheduler", choices=["none", "plateau", "cosine"], default="plateau"
    )
    parser.add_argument(
        "--xgb-ablation", action=argparse.BooleanOptionalAction, default=True
    )
    parser.add_argument(
        "--tft-grid", action=argparse.BooleanOptionalAction, default=True
    )
    parser.add_argument("--tft-hidden-sizes", default="32,64")
    parser.add_argument("--tft-lstm-layers", default="1,2")
    parser.add_argument("--tft-dropouts", default="0.2,0.3")
    parser.add_argument("--tft-weight-decay", type=float, default=1e-4)
    parser.add_argument(
        "--heating-gate", action=argparse.BooleanOptionalAction, default=True
    )
    parser.add_argument(
        "--conformal", action=argparse.BooleanOptionalAction, default=True
    )
    parser.add_argument("--nominal-coverage", type=float, default=0.8)
    parser.add_argument("--expected-test-windows", type=int, default=13)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--stride", type=int, default=48)
    parser.add_argument("--weather-mode", choices=["oracle", "persistence"], default="oracle")
    parser.add_argument(
        "--data-mode",
        choices=["circular_longest", "linear_longest", "full_year"],
        default="circular_longest",
        help="Cross-year heating season (default), legacy linear season, or complete year",
    )
    parser.add_argument(
        "--full-year",
        action="store_true",
        help="Deprecated alias for --data-mode full_year",
    )
    parser.add_argument("--device", choices=["auto", "cpu", "cuda"], default="auto")
    parser.add_argument("--gpu-id", type=int, default=0, help="GPU used by TCN")
    parser.add_argument(
        "--tft-devices",
        default="0",
        help="Comma-separated CUDA device indices for TFT, e.g. 0 or 0,1",
    )
    parser.add_argument(
        "--precision",
        choices=["auto", "32-true", "16-mixed", "bf16-mixed"],
        default="auto",
    )
    parser.add_argument("--num-workers", type=int, default=4)
    parser.add_argument("--tcn-batch-size", type=int, default=256)
    parser.add_argument("--tft-batch-size", type=int, default=256)
    parser.add_argument("--cpu-threads", type=int, default=min(os.cpu_count() or 1, 32))
    parser.add_argument("--xgb-horizon-jobs", type=int, default=8)
    parser.add_argument("--log-level", choices=["DEBUG", "INFO", "WARNING"], default="INFO")
    return parser.parse_args()


def _parse_tft_devices(value: str) -> list[int]:
    devices = [int(item.strip()) for item in value.split(",") if item.strip()]
    if not devices or any(device < 0 for device in devices):
        raise ValueError("--tft-devices must contain non-negative CUDA device indices")
    return devices


def _parse_int_list(value: str, option: str) -> list[int]:
    result = [int(item.strip()) for item in value.split(",") if item.strip()]
    if not result:
        raise ValueError(f"{option} must contain at least one integer")
    return result


def _parse_float_list(value: str, option: str) -> list[float]:
    result = [float(item.strip()) for item in value.split(",") if item.strip()]
    if not result:
        raise ValueError(f"{option} must contain at least one number")
    return result


def _flatten_p50(records: list[tuple[int, object, np.ndarray]]) -> tuple[np.ndarray, np.ndarray]:
    actual = np.concatenate([record[2] for record in records])
    pred = np.concatenate(
        [np.asarray(record[1].P50, dtype=float) for record in records]  # type: ignore[attr-defined]
    )
    return actual, pred


def _record_matrices(
    records: list[tuple[int, object, np.ndarray]],
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    return (
        np.stack([record[2] for record in records]),
        np.stack([np.asarray(record[1].P10) for record in records]),  # type: ignore[attr-defined]
        np.stack([np.asarray(record[1].P50) for record in records]),  # type: ignore[attr-defined]
        np.stack([np.asarray(record[1].P90) for record in records]),  # type: ignore[attr-defined]
    )


def _format_duration(seconds: float) -> str:
    seconds = max(float(seconds), 0.0)
    hours, remainder = divmod(int(round(seconds)), 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def _configure_logging(log_path: Path, level: str) -> logging.Logger:
    """Log stage/progress messages to both terminal and the run directory."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("forecast_experiment")
    logger.setLevel(getattr(logging, level))
    logger.propagate = False
    logger.handlers.clear()
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(formatter)
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(console)
    logger.addHandler(file_handler)

    # Capture Lightning/PyTorch/PF library messages in the same experiment log.
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, level))
    for handler in list(root_logger.handlers):
        if getattr(handler, "_forecast_experiment_handler", False):
            root_logger.removeHandler(handler)
            handler.close()
    library_file_handler = logging.FileHandler(log_path, encoding="utf-8")
    library_file_handler.setFormatter(formatter)
    library_file_handler._forecast_experiment_handler = True  # type: ignore[attr-defined]
    root_logger.addHandler(library_file_handler)

    def log_exception(exc_type: type[BaseException], exc: BaseException, traceback: object) -> None:
        logger.critical("Uncaught experiment failure", exc_info=(exc_type, exc, traceback))

    sys.excepthook = log_exception
    return logger


def _training_progress(logger: logging.Logger, model_name: str):  # type: ignore[no-untyped-def]
    def report(record: dict[str, float]) -> None:
        if "epoch" in record:
            logger.info(
                "%s epoch %d | train=%.6f val=%.6f | epoch=%s elapsed=%s ETA=%s",
                model_name,
                int(record["epoch"]),
                record["train_loss"],
                record["validation_loss"],
                _format_duration(record["epoch_seconds"]),
                _format_duration(record["elapsed_seconds"]),
                _format_duration(record["eta_seconds"]),
            )
        else:
            logger.info(
                "%s horizons %d/48 (last h=%d) | elapsed=%s ETA=%s",
                model_name,
                int(record["completed_horizons"]),
                int(record["horizon"]),
                _format_duration(record["elapsed_seconds"]),
                _format_duration(record["eta_seconds"]),
            )

    return report


def _evaluation_progress(logger: logging.Logger, model_name: str):  # type: ignore[no-untyped-def]
    def report(record: dict[str, float]) -> None:
        logger.info(
            "%s test windows %d/%d | elapsed=%s ETA=%s",
            model_name,
            int(record["completed_windows"]),
            int(record["total_windows"]),
            _format_duration(record["elapsed_seconds"]),
            _format_duration(record["eta_seconds"]),
        )

    return report


def main() -> None:
    run_started = time.perf_counter()
    args = parse_args()
    data_mode = "full_year" if args.full_year else args.data_mode
    requested = {item.strip().lower() for item in args.models.split(",") if item.strip()}
    supported = {"persistence", "seasonal", "xgboost", "tcn", "tft"}
    unknown = requested - supported
    if unknown:
        raise SystemExit(f"Unsupported models: {', '.join(sorted(unknown))}")

    run_stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    output_dir = (
        Path(args.output_dir)
        if args.output_dir
        else Path("artifacts/forecast_benchmark")
        / f"run_{run_stamp}_{data_mode}_seed{args.seed}"
    )
    model_dir = output_dir / "models"
    metrics_dir = output_dir / "metrics"
    log_dir = output_dir / "logs"
    prediction_dir = output_dir / "predictions"
    plot_data_dir = output_dir / "plots" / "data"
    plot_forecast_dir = output_dir / "plots" / "forecasts"
    plot_comparison_dir = output_dir / "plots" / "comparison"
    plot_training_dir = output_dir / "plots" / "training"
    for directory in (
        model_dir,
        metrics_dir,
        log_dir,
        prediction_dir,
        plot_data_dir,
        plot_forecast_dir,
        plot_comparison_dir,
        plot_training_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)
    logger = _configure_logging(log_dir / "experiment.log", args.log_level)
    logger.info("Experiment started: %s", output_dir.resolve())
    logger.info("Arguments: %s", json.dumps(vars(args), ensure_ascii=False, sort_keys=True))

    data_started = time.perf_counter()
    load, temp, selection_metadata = load_trnsys_series_with_metadata(
        args.data, mode=data_mode
    )
    plot_heating_selection_diagnostic(
        selection_metadata, plot_data_dir / "heating_period_selection.png"
    )
    model_input = series_to_model_input(load, temp)
    n = load.size
    train_cut = int(n * 0.70)
    calibration_cut = int(n * 0.85)
    if train_cut <= 120 or calibration_cut + 48 >= n:
        raise SystemExit(f"Selected series ({n} h) is too short for the default 70/15/15 split")
    logger.info(
        "Data ready | mode=%s selected=%dh train=%dh validation=%dh test=%dh | elapsed=%s",
        data_mode,
        n,
        train_cut,
        calibration_cut - train_cut,
        n - calibration_cut,
        _format_duration(time.perf_counter() - data_started),
    )

    forecasters: dict[str, object] = {}
    training_metrics: dict[str, object] = {}
    training_histories: dict[str, list[dict[str, float]]] = {}

    if "persistence" in requested:
        forecasters["Persistence"] = PersistenceForecaster()
    if "seasonal" in requested:
        forecasters["SeasonalNaive"] = SeasonalNaiveForecaster()

    if "xgboost" in requested:
        xgb_dir = model_dir / "xgboost_enhanced"
        logger.info(
            "XGBoost training started | estimators=%d CPU threads=%d horizon jobs=%d",
            args.xgb_estimators,
            args.cpu_threads,
            args.xgb_horizon_jobs,
        )
        started = time.perf_counter()
        xgb_metrics = train_xgboost_forecaster(
            model_input,
            str(xgb_dir),
            n_estimators=args.xgb_estimators,
            random_state=args.seed,
            cpu_threads=args.cpu_threads,
            horizon_jobs=args.xgb_horizon_jobs,
            feature_set="enhanced",
            progress_callback=_training_progress(logger, "XGBoost"),
        )
        xgb_metrics["elapsed_seconds"] = time.perf_counter() - started
        xgb_history = xgb_metrics.get("history", [])
        if isinstance(xgb_history, list):
            training_histories["XGBoost"] = xgb_history
            save_training_history("XGBoost", xgb_history, log_dir)
        training_metrics["XGBoost"] = xgb_metrics
        forecasters["XGBoost"] = LoadForecasterXGBoost(str(xgb_dir))
        logger.info(
            "XGBoost training finished | elapsed=%s",
            _format_duration(xgb_metrics["elapsed_seconds"]),
        )
        logger.info(
            "XGBoost internal metrics | train RMSE=%.5f calibration RMSE=%.5f "
            "test RMSE=%.5f",
            xgb_metrics["train_rmse"],
            xgb_metrics["calibration_rmse"],
            xgb_metrics["test_rmse"],
        )
        if args.xgb_ablation:
            base_dir = model_dir / "xgboost_base_ablation"
            logger.info("XGBoost strict base-feature ablation started")
            base_started = time.perf_counter()
            base_metrics = train_xgboost_forecaster(
                model_input,
                str(base_dir),
                n_estimators=args.xgb_estimators,
                random_state=args.seed,
                cpu_threads=args.cpu_threads,
                horizon_jobs=args.xgb_horizon_jobs,
                feature_set="base",
                progress_callback=_training_progress(logger, "XGBoost Base Ablation"),
            )
            base_metrics["elapsed_seconds"] = time.perf_counter() - base_started
            base_metrics["ablation_control"] = (
                "same split, seed, estimator count and hyperparameters; feature_set only"
            )
            training_metrics["XGBoost Base Ablation"] = base_metrics
            base_history = base_metrics.get("history", [])
            if isinstance(base_history, list):
                training_histories["XGBoost Base Ablation"] = base_history
                save_training_history("XGBoost Base Ablation", base_history, log_dir)
            forecasters["XGBoost Base Ablation"] = LoadForecasterXGBoost(str(base_dir))
            logger.info(
                "XGBoost base ablation finished | elapsed=%s",
                _format_duration(base_metrics["elapsed_seconds"]),
            )

    if "tcn" in requested:
        tcn_seeds = _parse_int_list(args.tcn_ensemble_seeds, "--tcn-ensemble-seeds")
        if len(set(tcn_seeds)) != 3:
            raise SystemExit("--tcn-ensemble-seeds must contain exactly three unique seeds")
        if args.seed not in tcn_seeds:
            tcn_seeds = [args.seed, *tcn_seeds[:2]]
        logger.info(
            "TCN training started | seeds=%s epochs=%d batch=%d device=%s:%d",
            tcn_seeds,
            args.tcn_epochs,
            args.tcn_batch_size,
            args.device,
            args.gpu_id,
        )
        tcn_members: list[LoadForecasterTCN] = []
        for tcn_seed in tcn_seeds:
            tcn_path = model_dir / f"tcn_seed{tcn_seed}.onnx"
            member_name = f"TCN seed={tcn_seed}"
            started = time.perf_counter()
            member_metrics = train_tcn_forecaster(
                model_input,
                str(tcn_path),
                epochs=args.tcn_epochs,
                batch_size=args.tcn_batch_size,
                random_state=tcn_seed,
                device=args.device,
                gpu_id=args.gpu_id,
                num_workers=args.num_workers,
                weight_decay=args.tcn_weight_decay,
                scheduler=args.tcn_scheduler,
                progress_callback=_training_progress(logger, member_name),
            )
            member_metrics["elapsed_seconds"] = time.perf_counter() - started
            member_history = member_metrics.get("history", [])
            if isinstance(member_history, list):
                training_histories[member_name] = member_history
                save_training_history(member_name, member_history, log_dir)
            training_metrics[member_name] = member_metrics
            member = LoadForecasterTCN(str(tcn_path))
            tcn_members.append(member)
            if tcn_seed == args.seed:
                forecasters["TCN"] = member
                training_metrics["TCN"] = member_metrics
            logger.info(
                "%s finished | best epoch=%d validation RMSE=%.5f elapsed=%s",
                member_name,
                int(member_metrics["best_epoch"]),
                member_metrics["validation_rmse"],
                _format_duration(member_metrics["elapsed_seconds"]),
            )
        forecasters["TCN 3-Seed Ensemble"] = MeanEnsembleForecaster(tcn_members)
        training_metrics["TCN 3-Seed Ensemble"] = {
            "member_seeds": tcn_seeds,
            "aggregation": "arithmetic mean of matching P10/P50/P90",
        }

    if "tft" in requested:
        # TFT's public trainer can accept a domain DataFrame.  Train only on the
        # first 70% so the calibration and final test periods remain untouched.
        from lightning.pytorch.loggers import CSVLogger
        from pytorch_forecasting.data.encoders import TorchNormalizer

        df_full = series_to_tft_dataframe(load, temp)
        df_train = df_full.iloc[:train_cut].copy()
        # Keep only historical encoder context before the validation target;
        # all validation targets lie strictly in the middle 15% period.
        df_validation = df_full.iloc[train_cut - 72 : calibration_cut].copy()
        no_scale = (
            "encoder_length",
            "hour_sin",
            "hour_cos",
            "weekday",
            "holiday",
            "temp_C",
            "occupancy",
        )
        hidden_sizes = _parse_int_list(args.tft_hidden_sizes, "--tft-hidden-sizes")
        layer_counts = _parse_int_list(args.tft_lstm_layers, "--tft-lstm-layers")
        dropouts = _parse_float_list(args.tft_dropouts, "--tft-dropouts")
        candidates = list(itertools.product(hidden_sizes, layer_counts, dropouts))
        if not args.tft_grid:
            candidates = [(64, 1, 0.2)]
        tft_trials: list[tuple[float, Path, dict[str, object], str]] = []
        logger.info(
            "TFT validation-only grid started | %d candidates epochs=%d batch=%d",
            len(candidates),
            args.tft_epochs,
            args.tft_batch_size,
        )
        for hidden_size, layer_count, candidate_dropout in candidates:
            trial_name = f"TFT h{hidden_size} l{layer_count} d{candidate_dropout:g}"
            trial_slug = f"tft_h{hidden_size}_l{layer_count}_d{candidate_dropout:g}".replace(
                ".", "p"
            )
            tft_path = model_dir / f"{trial_slug}.onnx"
            started = time.perf_counter()
            trial_metrics = train_tft(
                None,
                model_input,
                str(tft_path),
                epochs=args.tft_epochs,
                df=df_train,
                target_normalizer=TorchNormalizer(method="standard"),
                scalers=dict.fromkeys(no_scale),
                validation_df=df_validation,
                validation_min_prediction_idx=train_cut,
                accelerator=args.device,
                devices=_parse_tft_devices(args.tft_devices),
                precision=args.precision,
                num_workers=args.num_workers,
                batch_size=args.tft_batch_size,
                random_state=args.seed,
                hidden_size=hidden_size,
                lstm_layers=layer_count,
                dropout=candidate_dropout,
                weight_decay=args.tft_weight_decay,
                progress_callback=_training_progress(logger, trial_name),
                lightning_logger=CSVLogger(save_dir=str(log_dir), name=trial_slug),
            )
            trial_metrics.update(
                {
                    "train_timesteps": train_cut,
                    "validation_timesteps": calibration_cut - train_cut,
                    "epochs_requested": args.tft_epochs,
                    "elapsed_seconds": time.perf_counter() - started,
                    "selection_split": "validation 70%-85%; test labels never used",
                }
            )
            training_metrics[trial_name] = trial_metrics
            trial_history = trial_metrics.get("history", [])
            if isinstance(trial_history, list):
                training_histories[trial_name] = trial_history
                save_training_history(trial_name, trial_history, log_dir)
            tft_trials.append(
                (float(trial_metrics["best_val_loss"]), tft_path, trial_metrics, trial_name)
            )
            logger.info(
                "%s finished | best epoch=%d val=%.6f parity max=%.6f MW elapsed=%s",
                trial_name,
                int(trial_metrics["best_epoch"]),
                trial_metrics["best_val_loss"],
                trial_metrics["parity"]["max_abs_mw"],
                _format_duration(trial_metrics["elapsed_seconds"]),
            )
        best_loss, best_path, tft_metrics, selected_trial = min(
            tft_trials, key=lambda trial: trial[0]
        )
        forecasters["TFT"] = LoadForecasterTFT(str(best_path))
        training_metrics["TFT"] = {
            **tft_metrics,
            "selected_trial": selected_trial,
            "grid_candidates": [trial[3] for trial in tft_trials],
        }
        logger.info(
            "TFT grid selected %s using validation only | best val=%.6f ONNX=%s",
            selected_trial,
            best_loss,
            best_path,
        )

    # Fit all ensemble/post-processing parameters on the middle 15% only.
    # The final 15% labels are not read until the held-out evaluation loop.
    if "XGBoost" in forecasters and "TCN 3-Seed Ensemble" in forecasters:
        _, xgb_cal = evaluate_rolling_forecaster(
            "XGBoost",
            forecasters["XGBoost"],  # type: ignore[arg-type]
            load,
            temp,
            start_target=train_cut,
            end_target=calibration_cut,
            stride=args.stride,
            weather_mode=args.weather_mode,
        )
        _, tcn_cal = evaluate_rolling_forecaster(
            "TCN 3-Seed Ensemble",
            forecasters["TCN 3-Seed Ensemble"],  # type: ignore[arg-type]
            load,
            temp,
            start_target=train_cut,
            end_target=calibration_cut,
            stride=args.stride,
            weather_mode=args.weather_mode,
        )
        actual, _xgb_p10, xgb_p50, _xgb_p90 = _record_matrices(xgb_cal)
        actual_tcn, _tcn_p10, tcn_p50, _tcn_p90 = _record_matrices(tcn_cal)
        np.testing.assert_allclose(actual, actual_tcn)
        horizon_weights = optimize_horizon_group_weights(
            actual, xgb_p50, tcn_p50, group_size=6, metric="rmse"
        )
        horizon_ensemble = EnsembleLoadForecaster(
            forecasters["XGBoost"],  # type: ignore[arg-type]
            forecasters["TCN 3-Seed Ensemble"],  # type: ignore[arg-type]
            xgb_weight=horizon_weights,
        )
        forecasters["XGB+TCN Ensemble"] = horizon_ensemble
        training_metrics["XGB+TCN Ensemble"] = {
            "xgb_weights_1_6_to_43_48": horizon_weights.tolist(),
            "horizon_groups": [
                "1-6", "7-12", "13-18", "19-24",
                "25-30", "31-36", "37-42", "43-48",
            ],
            "weight_selected_on": "chronological calibration period (70%-85%)",
            "test_labels_used_for_weight": False,
        }

        _, ensemble_cal = evaluate_rolling_forecaster(
            "XGB+TCN Ensemble",
            horizon_ensemble,
            load,
            temp,
            start_target=train_cut,
            end_target=calibration_cut,
            stride=args.stride,
            weather_mode=args.weather_mode,
        )
        postprocessed: object = horizon_ensemble
        calibration_report: dict[str, object] = {
            "split": "chronological calibration period (70%-85%)",
            "test_labels_used": False,
            "horizon_xgb_weights": horizon_weights.tolist(),
        }
        if args.heating_gate:
            gate_actual, _gate_p10, gate_p50, _gate_p90 = _record_matrices(ensemble_cal)
            gate_temp = np.stack(
                [temp[start : start + 48] for start, _forecast, _actual in ensemble_cal]
            )
            gate_config, gate_report = tune_heating_gate(
                gate_actual, gate_p50, gate_temp
            )
            postprocessed = HeatingGatedForecaster(horizon_ensemble, gate_config)
            forecasters["XGB+TCN + Gate"] = postprocessed
            calibration_report["heating_gate"] = {
                "config": gate_config.to_dict(),
                **gate_report,
            }
            logger.info(
                "Heating gate calibrated | temp>=%.1f C or P50<=%.1f MW -> off",
                gate_config.temperature_off_threshold_c,
                gate_config.prediction_off_threshold_mw,
            )

        if args.conformal:
            _, post_cal = evaluate_rolling_forecaster(
                "postprocessed calibration",
                postprocessed,  # type: ignore[arg-type]
                load,
                temp,
                start_target=train_cut,
                end_target=calibration_cut,
                stride=args.stride,
                weather_mode=args.weather_mode,
            )
            cal_actual, cal_p10, cal_p50, cal_p90 = _record_matrices(post_cal)
            calibrator, conformal_report = HorizonConformalCalibrator.fit(
                cal_actual,
                cal_p10,
                cal_p50,
                cal_p90,
                nominal_coverage=args.nominal_coverage,
            )
            postprocessed = ConformalCalibratedForecaster(
                postprocessed, calibrator  # type: ignore[arg-type]
            )
            forecasters["XGB+TCN Improved"] = postprocessed
            calibration_report["horizon_conformal"] = conformal_report
            logger.info(
                "Horizon conformal calibrated | coverage %.2f%% -> %.2f%% width %.3f -> %.3f MW",
                100.0 * conformal_report["coverage_before_global"],
                100.0 * conformal_report["coverage_after_global"],
                conformal_report["width_before_mw"],
                conformal_report["width_after_mw"],
            )
        (metrics_dir / "postprocessing_calibration.json").write_text(
            json.dumps(calibration_report, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    results: list[BenchmarkResult] = []
    records_by_model: dict[str, list[tuple[int, object, np.ndarray]]] = {}
    test_window_starts = rolling_target_starts(
        n,
        start_target=calibration_cut,
        end_target=n,
        stride=args.stride,
    )
    if len(test_window_starts) != args.expected_test_windows:
        raise SystemExit(
            f"Expected {args.expected_test_windows} held-out non-overlapping test windows, "
            f"but split/stride produced {len(test_window_starts)}: {test_window_starts}"
        )
    logger.info("Held-out test windows locked: %s", test_window_starts)
    for name, forecaster in forecasters.items():
        logger.info("%s held-out test evaluation started", name)
        started = time.perf_counter()
        result, records = evaluate_rolling_forecaster(
            name,
            forecaster,  # type: ignore[arg-type]
            load,
            temp,
            start_target=calibration_cut,
            end_target=n,
            stride=args.stride,
            weather_mode=args.weather_mode,
            progress_callback=_evaluation_progress(logger, name),
        )
        results.append(result)
        if [record[0] for record in records] != test_window_starts:
            raise RuntimeError(f"{name} did not use the locked test window starts")
        records_by_model[name] = records
        metrics_entry = training_metrics.setdefault(name, {})
        if isinstance(metrics_entry, dict):
            metrics_entry["evaluation_seconds"] = time.perf_counter() - started
        slug = model_slug(name)
        plot_forecast_record(name, records[0], plot_forecast_dir / f"{slug}_first_window.png")
        plot_model_test_series(
            name, records, plot_forecast_dir / f"{slug}_complete_test.png"
        )
        save_forecast_records(
            name,
            records,
            prediction_dir / f"{slug}.csv",
        )
        save_window_metrics(
            name,
            records,
            metrics_dir / "windows" / f"{slug}.csv",
        )
        logger.info(
            "%s test finished | windows=%d micro RMSE=%.5f MAE=%.5f WAPE=%.2f%% "
            "active RMSE=%.5f zero FPR=%.2f%% coverage=%.2f%% elapsed=%s",
            name,
            result.n_windows,
            result.micro_rmse,
            result.micro_mae,
            100.0 * result.micro_wape,
            result.active_load_rmse,
            100.0 * result.zero_load_false_positive_rate,
            100.0 * result.interval_coverage,
            _format_duration(time.perf_counter() - started),
        )

    results.sort(key=lambda item: item.micro_rmse)
    reporting_started = time.perf_counter()
    save_benchmark_results(results, metrics_dir)
    save_split_metrics(training_metrics, metrics_dir / "split_metrics.csv")
    plot_benchmark_comparison(results, plot_comparison_dir / "benchmark_metrics.png")
    plot_horizon_errors(records_by_model, plot_comparison_dir / "error_by_horizon.png")
    plot_interval_coverage_by_horizon(
        records_by_model, plot_comparison_dir / "coverage_by_horizon.png"
    )
    plot_continuous_test_predictions(
        records_by_model, plot_comparison_dir / "continuous_test_predictions.png"
    )
    plot_training_histories(training_histories, plot_training_dir / "learning_curves.png")
    plot_training_durations(
        training_histories, plot_training_dir / "training_durations.png"
    )
    plot_split_metrics(training_metrics, plot_training_dir / "split_metrics.png")
    import torch

    metadata = {
        "data": str(args.data),
        "n_timesteps": n,
        "data_selection": selection_metadata,
        "split": {"train_end": train_cut, "calibration_end": calibration_cut, "test_end": n},
        "test_window_starts": test_window_starts,
        "test_windows_non_overlapping": args.stride == 48,
        "seed": args.seed,
        "hardware_request": {
            "device": args.device,
            "gpu_id": args.gpu_id,
            "tft_devices": args.tft_devices,
            "precision": args.precision,
            "cpu_threads": args.cpu_threads,
            "num_workers": args.num_workers,
        },
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "torch": torch.__version__,
            "cuda_available": torch.cuda.is_available(),
            "cuda_device_count": torch.cuda.device_count(),
            "cuda_devices": [
                torch.cuda.get_device_name(index) for index in range(torch.cuda.device_count())
            ],
        },
        "weather_mode": args.weather_mode,
        "weather_note": (
            "oracle uses observed future fixture temperature as a proxy for NWP; "
            "replace with official competition weather forecasts for final reporting"
        ),
        "training_metrics": training_metrics,
        "reporting_seconds": time.perf_counter() - reporting_started,
        "total_elapsed_seconds": time.perf_counter() - run_started,
    }
    (metrics_dir / "benchmark_run_metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (metrics_dir / "training_metrics.json").write_text(
        json.dumps(training_metrics, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    write_experiment_summary(results, metadata, output_dir / "README.md")
    logger.info(
        "Experiment finished | total elapsed=%s | output=%s",
        _format_duration(metadata["total_elapsed_seconds"]),
        output_dir.resolve(),
    )

    print("\nForecast benchmark (held-out final 15%)")
    print(
        f"{'Model':<28} {'microRMSE':>10} {'microMAE':>10} {'WAPE':>10} "
        f"{'ActiveRMSE':>11} {'ZeroFPR':>10} {'Coverage':>10}"
    )
    for result in results:
        print(
            f"{result.model:<28} {result.micro_rmse:>10.3f} {result.micro_mae:>10.3f} "
            f"{result.micro_wape:>10.3f} {result.active_load_rmse:>11.3f} "
            f"{result.zero_load_false_positive_rate:>10.3f} "
            f"{result.interval_coverage:>10.3f}"
        )
    print(f"\nArtifacts written to: {output_dir}")


if __name__ == "__main__":
    main()
