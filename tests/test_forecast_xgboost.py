"""Tests for XGBoost feature engineering and optional loading."""

import numpy as np
import pytest

from contracts import ModelInput
from thermanexus.control.forecast_xgboost import (
    LoadForecasterXGBoost,
    build_xgb_features,
    train_xgboost_forecaster,
)


def test_xgb_features_are_fixed_and_finite():
    features = build_xgb_features(np.arange(72.0), np.arange(72.0), {})
    with_future = build_xgb_features(
        np.arange(72.0), np.arange(72.0), {}, future_temp=np.arange(48.0)
    )
    assert features.ndim == 1
    assert features.size > 70
    assert features.shape == with_future.shape
    assert np.all(np.isfinite(features))
    base = build_xgb_features(
        np.arange(72.0), np.arange(72.0), {}, feature_set="base"
    )
    assert features.size > base.size


def test_xgb_features_reject_bad_history():
    with pytest.raises(ValueError):
        build_xgb_features(np.ones(71), np.ones(72), {})


def test_xgb_loader_reports_missing_files(tmp_path):
    with pytest.raises(FileNotFoundError):
        LoadForecasterXGBoost(str(tmp_path))


def test_xgb_training_serialization_round_trip(tmp_path):
    pytest.importorskip("xgboost")
    timesteps = 520
    hours = np.arange(timesteps)
    temp = 5.0 + 7.0 * np.cos(2.0 * np.pi * hours / (24.0 * 7.0))
    load = 40.0 - 1.2 * temp + 5.0 * np.sin(2.0 * np.pi * hours / 24.0)
    model_input = ModelInput(
        demand=load[:, None],
        T_ambient=temp,
        solar_irradiance=np.zeros(timesteps),
        electricity_price=np.ones(timesteps),
        zone_ids=["zone"],
        source_ids=[],
        storage_ids=[],
        timesteps=list(range(timesteps)),
    )
    metrics = train_xgboost_forecaster(
        model_input,
        str(tmp_path),
        n_estimators=2,
        cpu_threads=2,
        horizon_jobs=2,
    )
    assert metrics["calibration_samples"] > 0
    assert metrics["test_samples"] > 0
    assert metrics["parallel_horizons"] == 2
    result = LoadForecasterXGBoost(str(tmp_path)).predict(
        load[-120:-48], temp[-120:-48], {}, future_temp=temp[-48:]
    )
    assert result.P50.shape == (48,)
    assert np.all(result.P10 <= result.P50)
    assert np.all(result.P50 <= result.P90)
