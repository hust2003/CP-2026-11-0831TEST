"""Tests for calibration-only heating gate and conformal interval adjustment."""

import numpy as np

from thermanexus.control.forecast import QuantileForecast
from thermanexus.control.forecast_postprocessing import (
    HeatingGateConfig,
    HorizonConformalCalibrator,
    apply_heating_gate,
    tune_heating_gate,
)


def test_heating_gate_sets_off_hours_to_zero():
    forecast = QuantileForecast(
        np.full(48, 8.0), np.full(48, 10.0), np.full(48, 12.0)
    )
    temperature = np.r_[np.full(24, 5.0), np.full(24, 18.0)]
    result = apply_heating_gate(
        forecast, temperature, HeatingGateConfig(temperature_off_threshold_c=15.0)
    )
    np.testing.assert_allclose(result.P50[:24], 10.0)
    np.testing.assert_allclose(result.P50[24:], 0.0)


def test_gate_tuning_uses_calibration_arrays():
    actual = np.asarray([[20.0] * 24 + [0.0] * 24])
    predicted = np.full_like(actual, 20.0)
    temperature = np.asarray([[5.0] * 24 + [18.0] * 24])
    config, report = tune_heating_gate(actual, predicted, temperature)
    assert config.enabled
    assert report["calibration_rmse"] == 0.0


def test_horizon_conformal_improves_undercoverage_and_preserves_order():
    actual = np.tile(np.linspace(10.0, 20.0, 48), (10, 1))
    median = actual - 2.0
    lower = median - 0.5
    upper = median + 0.5
    calibrator, report = HorizonConformalCalibrator.fit(
        actual, lower, median, upper, nominal_coverage=0.8
    )
    assert report["coverage_after_global"] >= report["coverage_before_global"]
    calibrated = calibrator.apply(QuantileForecast(lower[0], median[0], upper[0]))
    assert np.all(calibrated.P10 <= calibrated.P50)
    assert np.all(calibrated.P50 <= calibrated.P90)
