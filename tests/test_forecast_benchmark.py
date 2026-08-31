"""Tests for forecast benchmark utilities."""

import numpy as np

from thermanexus.control.forecast_baselines import SeasonalNaiveForecaster
from thermanexus.control.forecast_benchmark import (
    evaluate_rolling_forecaster,
    load_trnsys_series,
    load_trnsys_series_with_metadata,
    series_to_model_input,
)


def test_load_trnsys_fixture_heating_period():
    load, temp = load_trnsys_series("tests/fixtures/trnsys_beijing_office.json")
    assert load.ndim == temp.ndim == 1
    assert load.shape == temp.shape
    assert len(load) >= 1500
    assert np.max(load) > 0.0


def test_cross_year_heating_period_uses_both_calendar_edges():
    path = "tests/fixtures/trnsys_beijing_office.json"
    circular_load, _, metadata = load_trnsys_series_with_metadata(
        path, mode="circular_longest"
    )
    linear_load, _ = load_trnsys_series(path, heating_mode="linear_longest")
    full_load, _ = load_trnsys_series(path, heating_mode="full_year")

    assert len(linear_load) == 2448
    assert len(circular_load) == 4200
    assert len(full_load) == 8760
    assert metadata["wraps_year_boundary"] is True
    assert metadata["selected_timesteps"] == 4200
    assert metadata["selected_day_ranges"] == [
        {"start_day": 292, "end_day_exclusive": 365},
        {"start_day": 0, "end_day_exclusive": 102},
    ]


def test_series_to_model_input_and_rolling_evaluation():
    n = 800
    t = np.arange(n)
    temp = 5.0 + np.sin(2 * np.pi * t / 168.0)
    load = 30.0 + 2.0 * np.sin(2 * np.pi * t / 24.0)
    model_input = series_to_model_input(load, temp)
    assert model_input.demand.shape == (n, 1)
    result, records = evaluate_rolling_forecaster(
        "seasonal",
        SeasonalNaiveForecaster(),
        load,
        temp,
        start_target=600,
        end_target=800,
        stride=48,
    )
    assert result.n_windows == len(records) > 0
    assert result.rmse < 1e-10
