"""峰值日辅助 LP 不可行诊断（solve_investment ② 复现 + 完整 slack + 逐约束剔除）。

用法::

    uv run python scripts/diag_peakday_aux.py --scenario xian-54-001 --k 5
    uv run python scripts/diag_peakday_aux.py --scenario jinan-small-city-001 --k 6

输出: 完整 slack_report + 逐约束剔除后的可解性（定位冲突约束）。
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import numpy as np

from thermanexus.data.pipeline import run_scenario_pipeline
from thermanexus.optimization._base_model import _build_base_model
from thermanexus.optimization.investment import OPERATION_CONSTRAINTS, solve_investment
from thermanexus.optimization.operation import fix_capacities
from thermanexus.optimization.solver import extract_dispatch, solve

INV_TIMEOUT_S = 3600


def build_aux(config, peak_day_mi):
    """照 _peak_day_flows 构建辅助 LP（op 语义剔除 pipe_flow/storage_dynamics）。"""
    aux_mi = dataclasses.replace(
        peak_day_mi,
        storage_ids=[],
        cluster_weights=None,
        cooling_mask=np.zeros(peak_day_mi.n_timesteps, dtype=float),
    )
    aux_names = [
        n for n in OPERATION_CONSTRAINTS if n not in ("pipe_flow", "storage_dynamics")
    ]
    return _build_base_model(config, aux_mi, aux_names)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", default="xian-54-001")
    parser.add_argument("--k", type=int, default=5)
    args = parser.parse_args()

    pipeline = run_scenario_pipeline(args.scenario, n_typical_days=args.k)
    print(f"pipeline zones={pipeline.model_input.n_zones} "
          f"peak_day timesteps={pipeline.peak_day_model_input.n_timesteps}")

    # ① 投资 LP（跳过 ②——solve_investment 会在 ② 失败；用 build+fix 方式）
    try:
        sol_inv, inv_model = solve_investment(
            pipeline.config, pipeline.model_input,
            peak_day_model_input=pipeline.peak_day_model_input,
            solver_timeout_s=INV_TIMEOUT_S,
            return_model=True,
        )
    except RuntimeError as e:
        print(f"① 内 ② 失败（solve_investment 整体抛错）: {e}")
        return 1
    print(f"① 投资 LP: status={sol_inv.status} obj={sol_inv.objective/1e8:.2f}亿")

    aux_model = build_aux(pipeline.config, pipeline.peak_day_model_input)
    fix_capacities(aux_model, extract_dispatch(inv_model).capacities)
    aux_result = solve(aux_model, objective="cost", solver_timeout_s=INV_TIMEOUT_S,
                       solver_method="simplex")
    print(f"② 峰值日辅助 LP: status={aux_result.status}")
    if aux_result.slack_report:
        print("完整 slack_report:")
        for k, v in aux_result.slack_report.items():
            print(f"  {k}: {v}")

    # 逐约束剔除（前 8 个非满 slack 约束各试一次）
    if aux_result.status != "optimal" and aux_result.slack_report:
        tight = [k for k, v in aux_result.slack_report.items()
                 if isinstance(v, (int, float)) and v < 1.0]
        print(f"疑似冲突约束（slack<1）: {tight}")
        for name in tight:
            m2 = _build_base_model(
                pipeline.config,
                dataclasses.replace(
                    pipeline.peak_day_model_input,
                    storage_ids=[],
                    cluster_weights=None,
                    cooling_mask=np.zeros(
                        pipeline.peak_day_model_input.n_timesteps, dtype=float
                    ),
                ),
                [n for n in OPERATION_CONSTRAINTS
                 if n not in ("pipe_flow", "storage_dynamics", name)],
            )
            fix_capacities(m2, extract_dispatch(inv_model).capacities)
            r2 = solve(m2, objective="cost", solver_timeout_s=INV_TIMEOUT_S,
                       solver_method="simplex")
            print(f"  剔除 {name}: {r2.status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
