"""Tests for unified forecasting metrics."""

import numpy as np
import pytest

from thermanexus.control.forecast import QuantileForecast
from thermanexus.control.forecast_metrics import evaluate_forecast


def test_perfect_forecast_metrics():
    actual = np.arange(1.0, 49.0)
    forecast = QuantileForecast(P10=actual, P50=actual, P90=actual)
    metrics = evaluate_forecast(actual, forecast)
    assert metrics.mae == 0.0
    assert metrics.rmse == 0.0
    assert metrics.wape == 0.0
    assert metrics.active_load_rmse == 0.0
    assert metrics.peak_value_error_pct == 0.0
    assert metrics.peak_time_error_h == 0
    assert metrics.interval_coverage == 1.0
    assert metrics.interval_width == 0.0


def test_metrics_reject_mismatched_shapes():
    forecast = QuantileForecast(P10=np.ones(48), P50=np.ones(48), P90=np.ones(48))
    with pytest.raises(ValueError):
        evaluate_forecast(np.ones(24), forecast)


def test_zero_and_active_hour_metrics():
    actual = np.asarray([0.0, 0.0, 10.0, 20.0])
    median = np.asarray([0.0, 2.0, 12.0, 18.0])
    forecast = QuantileForecast(median - 1.0, median, median + 1.0)
    metrics = evaluate_forecast(actual, forecast)
    assert metrics.active_load_hours == 2
    assert metrics.zero_load_hours == 2
    assert metrics.zero_load_false_positive_rate == pytest.approx(0.5)
    assert metrics.active_load_mae == pytest.approx(2.0)
