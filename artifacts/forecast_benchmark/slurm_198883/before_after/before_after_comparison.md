# Before / after forecast comparison

Both sides are recomputed from the identical 13 non-overlapping test windows for seeds 42, 43 and 44.

| Metric | Before mean ± SD | After mean ± SD | Change | Relative |
|---|---:|---:|---:|---:|
| micro_rmse | 23.38451 ± 0.29824 | 21.96654 ± 0.30429 | -1.41797 | -6.06% |
| micro_mae | 17.80631 ± 0.19487 | 13.56498 ± 0.15323 | -4.24133 | -23.82% |
| wape | 0.50505 ± 0.00553 | 0.38475 ± 0.00435 | -0.12030 | -23.82% |
| active_load_rmse | 27.66155 ± 0.58405 | 28.99539 ± 0.48761 | +1.33384 | +4.82% |
| active_load_mae | 22.25258 ± 0.45622 | 23.52171 ± 0.37301 | +1.26913 | +5.70% |
| zero_load_false_positive_rate | 0.97923 ± 0.01560 | 0.30217 ± 0.00433 | -0.67705 | -69.14% |
| p10_p90_coverage | 0.90919 ± 0.00648 | 0.88194 ± 0.00791 | -0.02724 | -3.00% |
| interval_width_mw | 69.94029 ± 0.29298 | 60.41224 ± 0.85473 | -9.52805 | -13.62% |
