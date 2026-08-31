"""B4（2026-08-08）——跨 seed 命中率口径：N 个种子运行 /validate 管线，
报告均值 ± 标准差（S5 遗留 1 的修复口径——单 seed 是随机游走的一个抽样）。

用法::

    uv run python scripts/b4_multi_seed_validate.py [scenario] [n_seeds]

S5 基线（seed=42）：带 [18,24]°C 命中率 24.4%；未播种样本 93.6%/77.6%
作废。本脚本输出跨 seed 均值，S5 报告引用此口径。
"""

import argparse
import asyncio
import json
import statistics
import sys
from pathlib import Path

from orchestration.api.routes.validate import _run_validation_pipeline

DEFAULT_SEEDS = [42, 7, 123, 2026, 999]


def _in_band_rates(hourly: list[dict]) -> tuple[float, float]:
    """从逐时 indoor_temp 计算 [18,22]（C7 口径）与 [18,24]（校验带）命中率。"""
    n_total = 0
    n_band22 = 0
    n_band24 = 0
    for h in hourly:
        indoor = h.get("indoor_temp") or {}
        for _z, t in indoor.items():
            n_total += 1
            if 18.0 <= t <= 22.0:
                n_band22 += 1
            if 18.0 <= t <= 24.0:
                n_band24 += 1
    if n_total == 0:
        return 0.0, 0.0
    return n_band22 / n_total, n_band24 / n_total


async def main() -> None:
    parser = argparse.ArgumentParser(description="B4 跨 seed 命中率口径")
    parser.add_argument("scenario_id", nargs="?", default="xian-001")
    parser.add_argument("n_seeds", nargs="?", type=int, default=len(DEFAULT_SEEDS))
    parser.add_argument("--window", type=int, default=12)
    args = parser.parse_args()
    seeds = DEFAULT_SEEDS[: args.n_seeds]

    print(f"[B4] {args.scenario_id} window={args.window}h seeds={seeds}", flush=True)
    rows: list[dict] = []
    for seed in seeds:
        result = await _run_validation_pipeline(
            args.scenario_id, args.window, random_seed=seed
        )
        r22, r24 = _in_band_rates(result["hourly"])
        row = {"seed": seed, "in_band_22": r22, "in_band_24": r24}
        rows.append(row)
        print(
            f"  seed={seed}: [18,22] {r22:.1%}  [18,24] {r24:.1%}  "
            f"total_hours={result['comfort']['total_hours']}",
            flush=True,
        )

    summary = {
        "scenario_id": args.scenario_id,
        "window_hours": args.window,
        "n_seeds": len(rows),
        "in_band_22_mean": statistics.mean(r["in_band_22"] for r in rows),
        "in_band_22_stdev": (
            statistics.stdev(r["in_band_22"] for r in rows) if len(rows) > 1 else 0.0
        ),
        "in_band_24_mean": statistics.mean(r["in_band_24"] for r in rows),
        "in_band_24_stdev": (
            statistics.stdev(r["in_band_24"] for r in rows) if len(rows) > 1 else 0.0
        ),
        "seeds": rows,
    }
    out_path = Path(f"data/derived/b4_multi_seed_{args.scenario_id}.json")
    out_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"\n[B4] 跨 seed 口径: [18,22] {summary['in_band_22_mean']:.1%} ± "
        f"{summary['in_band_22_stdev']:.1%}  "
        f"[18,24] {summary['in_band_24_mean']:.1%} ± "
        f"{summary['in_band_24_stdev']:.1%}  (n={len(rows)})"
    )
    print(f"wrote {out_path}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(130)
