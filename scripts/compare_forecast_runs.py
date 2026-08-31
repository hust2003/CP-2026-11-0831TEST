#!/usr/bin/env python3
"""Recompute and compare global metrics for two three-seed forecast runs."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before-root", required=True)
    parser.add_argument("--after-root", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--before-model", default="xgbplustcn_ensemble")
    parser.add_argument("--after-model", default="xgbplustcn_improved")
    parser.add_argument("--seeds", default="42,43,44")
    return parser.parse_args()


def metrics_from_prediction(path: Path) -> dict[str, float]:
    frame = pd.read_csv(path).sort_values(["window_index", "horizon_h"])
    if frame["window_index"].nunique() != 13 or len(frame) != 13 * 48:
        raise ValueError(f"{path} must contain the same 13 x 48 test rows")
    actual = frame["actual"].to_numpy(dtype=float)
    p10 = frame["p10"].to_numpy(dtype=float)
    p50 = frame["p50"].to_numpy(dtype=float)
    p90 = frame["p90"].to_numpy(dtype=float)
    error = p50 - actual
    active = actual > 0.1
    zero = ~active
    denominator = float(np.sum(np.abs(actual)))
    return {
        "micro_rmse": float(np.sqrt(np.mean(np.square(error)))),
        "micro_mae": float(np.mean(np.abs(error))),
        "wape": float(np.sum(np.abs(error)) / denominator) if denominator > 0 else float("nan"),
        "active_load_rmse": float(np.sqrt(np.mean(np.square(error[active])))),
        "active_load_mae": float(np.mean(np.abs(error[active]))),
        "zero_load_false_positive_rate": float(np.mean(p50[zero] > 1.0)),
        "p10_p90_coverage": float(np.mean((actual >= p10) & (actual <= p90))),
        "interval_width_mw": float(np.mean(p90 - p10)),
    }


def main() -> None:
    args = parse_args()
    seeds = [int(value) for value in args.seeds.split(",")]
    if seeds != [42, 43, 44]:
        raise SystemExit("Formal comparison must use seeds 42,43,44 in that order")
    roots = {"before": Path(args.before_root), "after": Path(args.after_root)}
    model_files = {"before": args.before_model, "after": args.after_model}
    per_seed: list[dict[str, str | int | float]] = []
    values: dict[str, list[dict[str, float]]] = {"before": [], "after": []}
    for stage in ("before", "after"):
        for seed in seeds:
            prediction = (
                roots[stage]
                / f"seed{seed}"
                / "predictions"
                / f"{model_files[stage]}.csv"
            )
            if not prediction.is_file():
                raise FileNotFoundError(prediction)
            metrics = metrics_from_prediction(prediction)
            values[stage].append(metrics)
            per_seed.append({"stage": stage, "seed": seed, **metrics})

    metric_names = list(values["before"][0])
    summary: list[dict[str, str | float]] = []
    for metric in metric_names:
        before = np.asarray([row[metric] for row in values["before"]])
        after = np.asarray([row[metric] for row in values["after"]])
        before_mean = float(np.mean(before))
        after_mean = float(np.mean(after))
        summary.append(
            {
                "metric": metric,
                "before_mean": before_mean,
                "before_std": float(np.std(before, ddof=1)),
                "after_mean": after_mean,
                "after_std": float(np.std(after, ddof=1)),
                "absolute_change": after_mean - before_mean,
                "relative_change_pct": (
                    100.0 * (after_mean - before_mean) / abs(before_mean)
                    if not np.isclose(before_mean, 0.0)
                    else float("nan")
                ),
            }
        )

    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(per_seed).to_csv(output / "before_after_by_seed.csv", index=False)
    pd.DataFrame(summary).to_csv(output / "before_after_summary.csv", index=False)
    lines = [
        "# Before / after forecast comparison",
        "",
        "Both sides are recomputed from the identical 13 non-overlapping test "
        "windows for seeds 42, 43 and 44.",
        "",
        "| Metric | Before mean ± SD | After mean ± SD | Change | Relative |",
        "|---|---:|---:|---:|---:|",
    ]
    for row in summary:
        lines.append(
            f"| {row['metric']} | {row['before_mean']:.5f} ± {row['before_std']:.5f} | "
            f"{row['after_mean']:.5f} ± {row['after_std']:.5f} | "
            f"{row['absolute_change']:+.5f} | {row['relative_change_pct']:+.2f}% |"
        )
    (output / "before_after_comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
