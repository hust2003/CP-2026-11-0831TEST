"""S9 排放门控复检（54-zone legacy 口径）——两个组合 × 7 点 ε 网格。

背景（2026-08-10）：xian-54-001 已并入 legacy 既有源 + 既有管网（S4 收口
注记的"需复核"触发点），且运行期气象为 ERA5（非 S9 §5 的合成气象）。
本脚本按 S9 同一口径（K5、7 点 ε 网格、IPM threads=16）只跑两个组合：

1. ``base``——原样 xian-54-001-legacy-gate（S4 收口场景，6 源全启用，
   与重生成 xian-54-001 内容一致；读取 ``data/derived/
   xian-54-001-legacy-gate/scenario.json``）→ 参考点（成本最优端的
   成本/排放）。
2. ``biomass_boiler+electric_boiler``——S9 的零排放组合（旧口径 0 tCO₂）
   → 回答"零排放叙事在 legacy 源 + ERA5 下是否存活"。

结果写入 ``data/composed/s9/xian-54-001-legacy-gate/``（独立目录，不覆盖
S9 §5 旧口径 42 组合记录）。用法（经 sbatch，见 sbatch_s9_gate_check.sbatch）::

    PYTHONPATH=. uv run python scripts/s9_gate_check.py
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

# ``scripts/`` is not a package — make the project root importable.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from scripts.regenerate_scenarios_s2 import _patch_solver_factory  # noqa: E402

SCENARIO_ID = "xian-54-001-legacy-gate"
OUT_ROOT = Path("data/composed/s9") / SCENARIO_ID
N_POINTS = 7
TIMEOUT_S = 1200
N_TYPICAL_DAYS = 5


def _scenario_path(scenario_id: str) -> Path:
    path = Path("data/derived") / scenario_id / "scenario.json"
    if not path.is_file():
        raise RuntimeError(f"Scenario '{scenario_id}' not found at {path}")
    return path


def _save(row: dict, name: str) -> None:
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    (OUT_ROOT / name).write_text(
        json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"[ok] wrote {OUT_ROOT / name}", flush=True)


def run_base() -> None:
    """组合 (a)：原样 xian-54-001-legacy-gate（不加源组合限制）→ ε 网格参考点。"""
    from thermanexus.data.pipeline import run_scenario_pipeline
    from thermanexus.optimization.pareto import run_epsilon_constraint

    out_file = OUT_ROOT / "mix-base.json"
    if out_file.exists():
        # 续跑保护：结果已存在则跳过重解（与 solve_mix 的跳过逻辑同口径）。
        json.loads(out_file.read_text(encoding="utf-8"))  # 校验已落盘结果可读
        print(f"[skip] base already solved: {out_file}")
        return

    path = _scenario_path(SCENARIO_ID)
    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(
        scenario_id=SCENARIO_ID, scenario_path=path,
        n_typical_days=N_TYPICAL_DAYS,
    )
    t_pipe = time.perf_counter() - t0
    # I-1 治本（spec 2026-08-11）：峰值日全季流量下限注入——ε-约束网格的
    # 每次 cost solve 都含 w_p 下限（run_epsilon_constraint 内部挂载）。
    frontier = run_epsilon_constraint(
        pipeline.config, pipeline.model_input,
        peak_day_model_input=pipeline.peak_day_model_input,
        n_points=N_POINTS, solver_timeout_s=TIMEOUT_S,
    )
    t_solve = time.perf_counter() - t0 - t_pipe
    points = []
    for p in frontier:
        dv = p.dual_values or {}
        points.append({
            "status": p.status,
            "objective_cny": p.objective,
            "cost_cny": dv.get("_cost"),
            "emission_tco2": dv.get("_emission"),
            "lcoh_cny_per_mwh": dv.get("_lcoh"),
            "capacities_mw": dv.get("_capacities", {}),
            "opex_annual_cny": p.opex_annual_CNY,
            "capex_total_cny": p.capex_CNY,
            "solver_time_s": p.solver_time_s,
        })
    _save({
        "mix_id": "base",
        "sources": ["base (plain scenario, all 6 sources enabled)"],
        "n_points_requested": N_POINTS,
        "n_pareto_points": len(frontier),
        "status": (
            "optimal" if frontier and all(p.status == "optimal" for p in frontier) else "partial"
        ),
        "t_pipeline_s": round(t_pipe, 1),
        "t_solve_s": round(t_solve, 1),
        "points": points,
    }, "mix-base.json")


def run_zero_emission_combo() -> None:
    """组合 (b)：biomass_boiler + electric_boiler（S9 零排放组合）。"""
    from scripts.mix_batch import solve_mix

    solve_mix(
        SCENARIO_ID,
        ("biomass_boiler", "electric_boiler"),
        n_points=N_POINTS,
        solver_timeout_s=TIMEOUT_S,
        out_dir=OUT_ROOT,
        n_typical_days=N_TYPICAL_DAYS,
    )


def main() -> int:
    _patch_solver_factory(threads=16)
    # 场景文件缺失时先失败（base 与 combo 共用同一 base 场景）。
    _scenario_path(SCENARIO_ID)
    run_base()
    run_zero_emission_combo()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
