# Forecast experiment summary

- Seed: `42`
- Selected data: `4200 h`
- Data mode: `circular_longest`
- Weather mode: `oracle`
- Total elapsed: `646.3 s`

## Held-out test metrics

| Model | Micro RMSE | Micro MAE | WAPE | Active RMSE | Zero FPR | Coverage | Width |
|---|---:|---:|---:|---:|---:|---:|---:|
| XGB+TCN + Gate | 21.9086 | 13.5108 | 38.32% | 29.1037 | 30.59% | 88.78% | 44.3367 |
| XGB+TCN Improved | 21.9086 | 13.5108 | 38.32% | 29.1037 | 30.59% | 87.66% | 59.8906 |
| XGBoost | 22.7870 | 15.2652 | 43.30% | 28.1295 | 61.76% | 89.90% | 66.6747 |
| XGB+TCN Ensemble | 23.3555 | 17.6760 | 50.14% | 27.7812 | 99.72% | 90.54% | 69.6266 |
| XGBoost Base Ablation | 23.7873 | 15.8766 | 45.03% | 29.9762 | 64.87% | 91.19% | 60.5992 |
| TFT | 25.5014 | 16.5489 | 46.94% | 36.1262 | 28.90% | 72.12% | 38.6160 |
| TCN 3-Seed Ensemble | 42.1699 | 36.8413 | 104.49% | 44.6429 | 100.00% | 89.90% | 95.4428 |
| SeasonalNaive | 48.3758 | 29.2899 | 83.08% | 62.1714 | 25.21% | 62.18% | 58.1281 |
| TCN | 55.9091 | 49.3848 | 140.07% | 56.5868 | 100.00% | 88.78% | 116.1208 |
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
