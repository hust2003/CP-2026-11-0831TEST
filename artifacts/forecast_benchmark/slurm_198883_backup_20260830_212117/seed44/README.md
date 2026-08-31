# Forecast experiment summary

- Seed: `44`
- Selected data: `4200 h`
- Data mode: `circular_longest`
- Weather mode: `oracle`
- Total elapsed: `323.8 s`

## Held-out test metrics

| Model | RMSE | MAE | sMAPE | Coverage | Pinball |
|---|---:|---:|---:|---:|---:|
| XGB+TCN Ensemble | 21.8006 | 14.6274 | 131.73% | 89.42% | 4.7500 |
| XGBoost | 22.8928 | 15.6752 | 104.78% | 91.35% | 5.0487 |
| TCN | 25.5839 | 15.6460 | 140.60% | 83.01% | 5.1428 |
| SeasonalNaive | 42.9087 | 29.2899 | 67.02% | 62.18% | 12.1750 |
| Persistence | 56.1034 | 34.4201 | 89.42% | 75.80% | 11.8749 |
| TFT | 137.7144 | 134.9470 | 158.42% | 0.16% | 63.2397 |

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
