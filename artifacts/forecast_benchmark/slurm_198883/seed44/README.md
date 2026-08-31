# Forecast experiment summary

- Seed: `44`
- Selected data: `4200 h`
- Data mode: `circular_longest`
- Weather mode: `oracle`
- Total elapsed: `770.1 s`

## Held-out test metrics

| Model | Micro RMSE | Micro MAE | WAPE | Active RMSE | Zero FPR | Coverage | Width |
|---|---:|---:|---:|---:|---:|---:|---:|
| XGB+TCN + Gate | 21.6954 | 13.4462 | 38.14% | 28.4627 | 30.31% | 88.78% | 44.5489 |
| XGB+TCN Improved | 21.6954 | 13.4462 | 38.14% | 28.4627 | 30.31% | 89.10% | 61.3986 |
| XGBoost | 22.3926 | 15.1756 | 43.04% | 27.3477 | 64.02% | 91.51% | 67.3056 |
| TFT | 22.5911 | 13.8711 | 39.34% | 33.0622 | 17.00% | 87.34% | 44.2794 |
| XGB+TCN Ensemble | 23.1018 | 17.7126 | 50.24% | 27.0270 | 97.17% | 91.67% | 70.2068 |
| XGBoost Base Ablation | 23.5293 | 15.6752 | 44.46% | 29.6685 | 64.87% | 91.35% | 60.8826 |
| TCN 3-Seed Ensemble | 42.1699 | 36.8413 | 104.49% | 44.6429 | 100.00% | 89.90% | 95.4428 |
| SeasonalNaive | 48.3758 | 29.2899 | 83.08% | 62.1714 | 25.21% | 62.18% | 58.1281 |
| TCN | 57.5040 | 51.0666 | 144.84% | 55.2577 | 100.00% | 92.15% | 128.9969 |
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
