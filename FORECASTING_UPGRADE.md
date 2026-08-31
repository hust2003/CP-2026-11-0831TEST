# Forecasting upgrade notes

This package is based on the supplied **latest main repository (v0.5.0)** and
re-integrates the multi-algorithm forecasting work from the feature branch.

## What changed

- Kept the main repository's real TFT training / ONNX inference pipeline.
- Added reproducible baselines: Persistence and Seasonal Naive.
- Added direct 48-h XGBoost forecasting.
- Upgraded TCN from history-only input to **history + 48-h future covariates**.
- Added P10/P50/P90 ensemble support and validation-set weight selection.
- Added unified metrics: MAE, RMSE, CVRMSE, NMBE, sMAPE, peak error,
  P10-P90 coverage/width and pinball loss.
- Added `scripts/benchmark_forecasters.py` for a common chronological
  train/calibration/test experiment on the repository TRNSYS fixture.
- Forecast-only imports no longer eagerly import the Pyomo MPC stack.

## Important compatibility note

The TCN ONNX input contract and XGBoost feature vector changed. **Retrain old
TCN/XGBoost artifacts** rather than reusing models produced by the earlier
feature branch.

## Quick run

```bash
# Main environment
uv sync --group dev

# XGBoost extra (the main lock file may need one refresh after this branch
# re-introduces the `ml` extra)
uv lock
uv sync --extra ml --group dev

# Lightweight smoke benchmark
uv run python scripts/benchmark_forecasters.py \
  --models persistence,seasonal,xgboost,tcn \
  --tcn-epochs 3 --xgb-estimators 20

# Full comparison; GPU recommended for TFT
uv run python scripts/benchmark_forecasters.py \
  --models persistence,seasonal,xgboost,tcn,tft \
  --tcn-epochs 100 --tft-epochs 50 --xgb-estimators 250
```

Outputs are written to `artifacts/forecast_benchmark/`.

## Data interpretation

`tests/fixtures/trnsys_beijing_office.json` contains real repository fixture
arrays for hourly heat load and ambient temperature and is sufficient to run
the forecasting benchmark. The script removes the TRNSYS initial-condition row
and, by default, selects the longest contiguous heating period so summer zeros
do not dominate the score.

The fixture does **not** contain a future NWP weather forecast. Therefore the
default benchmark uses observed future temperature (`weather_mode=oracle`) to
compare load-model architectures under the same weather information. This is
not a deployable weather assumption. Final competition results should replace
it with the official weather forecast data supplied by the organizer.
