"""wuhan-001 溴化锂制冷容量投资验证（层 2 第二批，批次 0.1.41）。

投资 LP（cooling_demand=true + absorption_chiller + include_summer_periods）：
- 溴化锂容量决策 x_new[absorption_chiller]（制冷段峰值需求驱动——COP 已含
  需求侧折算，机组出力 1:1 满足，不二次折算）；
- 冬季出力门控（供热季溴化锂出力为 0——_cooling_gate.py）；
- COP 敏感性：absorption_cop ∈ {0.7, 1.0, 1.3} 投资容量变化（答辩素材）。

结果写入 ``data/derived/profiling/lithium-bromide-cop-sensitivity.json``。

2026-08-09 实测结论（各档独立进程求解复现，totals 逐位一致）：
- 需求侧严格 1/COP：夏季网络侧峰值需求全区合计 1180.2 / 826.1 / 635.6 MW
  （COP 0.7/1.0/1.3）；
- 溴化锂容量 91.0 / 109.2 / 123.9 MW——**非单调**：13-zone 源-网耦合 LP
  中容量在经济上近中性（COP 1.0 固定容量 0 → 目标 +1.17%、均匀固定 109 MW
  → 目标 −0.20%，跨度 <0.2%），不作 1/COP 论证依据；严格 1/COP 反比以
  1-zone fixture 为准（tests/test_cooling_investment.py：19.54/13.68/
  10.52 MW，比值精确 1.4286/1.3）。

用法::

    uv run python scripts/lithium_bromide_verify.py          # 3 档 COP 全跑
    uv run python scripts/lithium_bromide_verify.py 1.0      # 只跑一档
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import pyomo.environ as pyo

from thermanexus.data.pipeline import run_scenario_pipeline
from thermanexus.optimization.investment import build_investment_model
from thermanexus.optimization.solver import solve

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_SCENARIO_PATH = _PROJECT_ROOT / "data" / "derived" / "wuhan-001" / "scenario.json"
_OUT = _PROJECT_ROOT / "data" / "derived" / "profiling" / "lithium-bromide-cop-sensitivity.json"
_COPS = (0.7, 1.0, 1.3)


def _run_investment(cop: float, tmp_path: Path) -> dict[str, Any]:
    """单档 COP：改场景 optimization.absorption_cop → 管线 → 投资 LP。"""
    scenario = json.loads(_SCENARIO_PATH.read_text(encoding="utf-8"))
    scenario["optimization"]["absorption_cop"] = cop
    p = tmp_path / "scenario.json"
    p.write_text(json.dumps(scenario), encoding="utf-8")

    result = run_scenario_pipeline("wuhan-001", scenario_path=p)
    model = build_investment_model(result.config, result.model_input)
    res = solve(model, objective="cost")
    if res.status not in ("ok", "optimal"):
        raise RuntimeError(f"investment LP {res.status} at COP={cop}")

    caps = {
        z: float(pyo.value(model.x_new["absorption_chiller", z]))
        for z in model.Z
    }
    winter_max = max(
        float(pyo.value(model.x_out[t, "absorption_chiller", z]))
        for t in range(0, 288)  # 供热典型日段（K=12 → 288h）
        for z in model.Z
    )
    summer_max = max(
        float(pyo.value(model.x_out[t, "absorption_chiller", z]))
        for t in range(288, result.model_input.n_timesteps)
        for z in model.Z
    )
    return {
        "cop": cop,
        "status": res.status,
        "objective_CNY": res.objective,
        "chiller_capacity_MW_by_zone": {
            k: round(v, 3) for k, v in caps.items()
        },
        "chiller_capacity_total_MW": round(sum(caps.values()), 3),
        "winter_chiller_output_max_MW": round(winter_max, 4),
        "summer_chiller_output_max_MW": round(summer_max, 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cop", nargs="?", type=float, default=None,
                        help="单档 COP（缺省跑 {0.7, 1.0, 1.3} 全档）")
    args = parser.parse_args()

    cops = [args.cop] if args.cop is not None else list(_COPS)
    t0 = time.time()
    rows = []
    with __import__("tempfile").TemporaryDirectory() as td:
        tmp = Path(td)
        for cop in cops:
            t1 = time.time()
            row = _run_investment(cop, tmp)
            row["solver_time_s"] = round(time.time() - t1, 1)
            rows.append(row)
            print(
                f"COP={cop}: capacity={row['chiller_capacity_total_MW']} MW "
                f"({row['solver_time_s']}s) winter_out={row['winter_chiller_output_max_MW']}"
            )
    # 单调性校验（答辩素材判据）
    if len(rows) >= 2:
        caps = [float(r["chiller_capacity_total_MW"]) for r in rows]
        monotone = all(a > b for a, b in zip(caps, caps[1:], strict=False))
        print(f"monotone decreasing: {monotone}")

    _OUT.parent.mkdir(parents=True, exist_ok=True)
    _OUT.write_text(
        json.dumps(
            {"scenario": "wuhan-001", "rows": rows,
             "wall_clock_s": round(time.time() - t0, 1)},
            ensure_ascii=False, indent=1,
        ),
        encoding="utf-8",
    )
    print(f"-> {_OUT}")
    sys.exit(0)


if __name__ == "__main__":
    main()
