# Forecast experiment summary

- Seed: `43`
- Selected data: `4200 h`
- Data mode: `circular_longest`
- Weather mode: `oracle`
- Total elapsed: `298.8 s`

## Held-out test metrics

| Model | RMSE | MAE | sMAPE | Coverage | Pinball |
|---|---:|---:|---:|---:|---:|
| XGB+TCN Ensemble | 21.2527 | 14.1572 | 126.26% | 87.82% | 4.4892 |
| TCN | 21.9337 | 13.7330 | 128.26% | 78.69% | 4.3935 |
| XGBoost | 23.1598 | 15.7171 | 103.99% | 90.06% | 5.0860 |
| SeasonalNaive | 42.9087 | 29.2899 | 67.02% | 62.18% | 12.1750 |
| Persistence | 56.1034 | 34.4201 | 89.42% | 75.80% | 11.8749 |
| TFT | 133.5416 | 131.2603 | 158.01% | 0.00% | 64.0807 |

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
