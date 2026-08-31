# Forecast experiment summary

- Seed: `42`
- Selected data: `4200 h`
- Data mode: `circular_longest`
- Weather mode: `oracle`
- Total elapsed: `305.0 s`

## Held-out test metrics

| Model | RMSE | MAE | sMAPE | Coverage | Pinball |
|---|---:|---:|---:|---:|---:|
| XGB+TCN Ensemble | 22.7926 | 15.5299 | 132.65% | 89.58% | 4.9723 |
| XGBoost | 23.1603 | 15.8766 | 105.26% | 91.19% | 5.1056 |
| TCN | 28.4782 | 17.8015 | 140.06% | 84.62% | 5.6504 |
| SeasonalNaive | 42.9087 | 29.2899 | 67.02% | 62.18% | 12.1750 |
| Persistence | 56.1034 | 34.4201 | 89.42% | 75.80% | 11.8749 |
| TFT | 115.4131 | 113.7794 | 153.53% | 0.00% | 56.3134 |

## Main artifacts

- `metrics/forecast_benchmark.csv`: aggregate held-out metrics
- `metrics/windows/*.csv`: metrics for every held-out 48 h window
- `metrics/training_metrics.json`: training/validation/test metrics and timing
- `logs/experiment.log`: stage and progress log
- `logs/*_history.csv`: epoch/horizon-level training history
- `predictions/*.csv`: every evaluated window and horizon
- `plots/comparison/`: cross-model visualizations
- `plots/training/`: learning curves
- `plots/forecasts/`: model-level test forecasts
- `models/`: serialized model artifacts
