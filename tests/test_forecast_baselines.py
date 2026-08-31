"""Tests for persistence and seasonal-naive forecasters."""

import numpy as np
import pytest

from thermanexus.control.forecast_baselines import (
    PersistenceForecaster,
    SeasonalNaiveForecaster,
)


@pytest.mark.parametrize("forecaster", [PersistenceForecaster(), SeasonalNaiveForecaster()])
def test_baseline_contract(forecaster):
    load = np.linspace(10.0, 30.0, 72)
    original = load.copy()
    result = forecaster.predict(load, np.zeros(72), {})
    assert result.P10.shape == result.P50.shape == result.P90.shape == (48,)
    assert np.all(result.P10 >= 0.0)
    assert np.all(result.P10 <= result.P50)
    assert np.all(result.P50 <= result.P90)
    np.testing.assert_array_equal(load, original)


@pytest.mark.parametrize("forecaster", [PersistenceForecaster(), SeasonalNaiveForecaster()])
def test_baseline_constant_input_is_stable(forecaster):
    result = forecaster.predict(np.full(72, 20.0), np.zeros(72), {})
    np.testing.assert_allclose(result.P50, 20.0)


@pytest.mark.parametrize("forecaster", [PersistenceForecaster(), SeasonalNaiveForecaster()])
def test_baseline_rejects_invalid_history(forecaster):
    with pytest.raises(ValueError):
        forecaster.predict(np.ones(71), np.ones(72), {})
