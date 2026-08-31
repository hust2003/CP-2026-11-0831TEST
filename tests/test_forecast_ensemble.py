"""Tests for weighted quantile forecast ensembles."""

import numpy as np
import pytest

from thermanexus.control.forecast import QuantileForecast
from thermanexus.control.forecast_ensemble import (
    EnsembleLoadForecaster,
    MeanEnsembleForecaster,
    optimize_ensemble_weight,
    optimize_horizon_group_weights,
)


class StubForecaster:
    def __init__(self, value):
        self.value = value

    def predict(
        self,
        past_load,
        past_temp,
        features,
        future_temp=None,
        *,
        past_occupancy=None,
        future_occupancy=None,
    ):
        del past_load, past_temp, features, future_temp, past_occupancy, future_occupancy
        return QuantileForecast(
            P10=np.full(48, self.value - 2.0),
            P50=np.full(48, self.value),
            P90=np.full(48, self.value + 2.0),
        )


def test_ensemble_weighted_average():
    model = EnsembleLoadForecaster(StubForecaster(10.0), StubForecaster(20.0), xgb_weight=0.25)
    result = model.predict(np.ones(72), np.ones(72), {})
    np.testing.assert_allclose(result.P50, 17.5)
    assert np.all(result.P10 <= result.P50)
    assert np.all(result.P50 <= result.P90)


def test_ensemble_rejects_invalid_weight():
    with pytest.raises(ValueError):
        EnsembleLoadForecaster(StubForecaster(1.0), StubForecaster(1.0), xgb_weight=1.1)


def test_optimize_ensemble_weight_prefers_better_member():
    actual = np.arange(20.0)
    perfect = actual.copy()
    biased = actual + 10.0
    weight = optimize_ensemble_weight(actual, perfect, biased)
    assert weight == pytest.approx(1.0)


def test_horizon_group_weights_and_broadcast():
    actual = np.zeros((4, 48))
    first = np.zeros((4, 48))
    second = np.ones((4, 48)) * 10.0
    first[:, 24:] = 10.0
    second[:, 24:] = 0.0
    weights = optimize_horizon_group_weights(actual, first, second, group_size=6)
    np.testing.assert_allclose(weights[:4], 1.0)
    np.testing.assert_allclose(weights[4:], 0.0)
    ensemble = EnsembleLoadForecaster(
        StubForecaster(10.0), StubForecaster(20.0), xgb_weight=weights
    )
    result = ensemble.predict(np.ones(72), np.ones(72), {})
    np.testing.assert_allclose(result.P50[:24], 10.0)
    np.testing.assert_allclose(result.P50[24:], 20.0)


def test_mean_seed_ensemble():
    model = MeanEnsembleForecaster(
        [StubForecaster(10.0), StubForecaster(20.0), StubForecaster(30.0)]
    )
    result = model.predict(np.ones(72), np.ones(72), {})
    np.testing.assert_allclose(result.P50, 20.0)
