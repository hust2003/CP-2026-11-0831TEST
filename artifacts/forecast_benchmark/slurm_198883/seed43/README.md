# Forecast experiment summary

- Seed: `43`
- Selected data: `4200 h`
- Data mode: `circular_longest`
- Weather mode: `oracle`
- Total elapsed: `659.7 s`

## Held-out test metrics

| Model | Micro RMSE | Micro MAE | WAPE | Active RMSE | Zero FPR | Coverage | Width |
|---|---:|---:|---:|---:|---:|---:|---:|
| XGB+TCN + Gate | 22.2956 | 13.7379 | 38.97% | 29.4198 | 29.75% | 87.98% | 44.2362 |
| XGB+TCN Improved | 22.2956 | 13.7379 | 38.97% | 29.4198 | 29.75% | 87.82% | 59.9474 |
| TFT | 22.5883 | 13.8295 | 39.23% | 33.2794 | 33.99% | 76.92% | 36.1719 |
| XGBoost | 23.0552 | 15.4094 | 43.71% | 28.5423 | 61.76% | 90.22% | 66.8902 |
| XGB+TCN Ensemble | 23.6962 | 18.0303 | 51.14% | 28.1765 | 96.88% | 90.54% | 69.9875 |
| XGBoost Base Ablation | 23.7474 | 15.7171 | 44.58% | 30.0100 | 67.14% | 90.06% | 60.4678 |
| TCN | 27.0096 | 15.7644 | 44.71% | 37.5786 | 15.30% | 81.57% | 41.2108 |
| TCN 3-Seed Ensemble | 42.1699 | 36.8413 | 104.49% | 44.6429 | 100.00% | 89.90% | 95.4428 |
| SeasonalNaive | 48.3758 | 29.2899 | 83.08% | 62.1714 | 25.21% | 62.18% | 58.1281 |
| Persistence | 62.1842 | 34.4201 | 97.63% | 94.1873 | 7.08% | 75.80% | 63.9377 |

## Main artifacts

- `metrics/forecast_benchmark.csv`: aggregate held-out metrics
- `metrics/windows/*.csv`: metrics for every held-out 48 h window
- `metrics/training_metrics.json`: training/validation/test metrics and timing
- `metrics/postprocessing_calibration.json`: calibration-only horizon weights, gate and conformal corrections
- `models/*.parity.json`: exact-window TFT PyTorch/ONNX P10/P50/P90 parity checks
- `logs/experiment.log`: stage and progress log
- `logs/*_history.csv`: epoch/horizon-level training history
- `predictions/*.csv`: every evaluated window and horizon
- `plots/comparison/`: cross-model visualizations
- `plots/training/`: learning curves
- `plots/forecasts/`: model-level test forecasts
- `models/`: serialized model artifacts
