"""sweep 子命令——HiGHS 参数扫掠（highspy 直连）。

用法::

    uv run python -m orchestration.core.profiling sweep --lp xian_inv.lp \
        --presolve on,off --threads 1,8 --simplex-strategy 0,4 \
        --solver simplex,ipm [--out sweep.json]
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


def _build_and_dump(scenario: str, out: str) -> None:
    """构建投资 LP（iter0 松弛形态）并写盘 .lp。

    注：触碰 thermanexus 私有 API（``_apply_pipe_segments``、
    ``_pipe_sos2_segment_{p}``）——profiling 专用约定，spec 冻结。
    """
    from thermanexus.data.pipeline import run_scenario_pipeline
    from thermanexus.optimization import solver as solver_mod
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.objectives import build_cost_objective

    scenario_path = f"data/derived/{scenario}/scenario.json"
    pipeline = run_scenario_pipeline(
        scenario_id=scenario, scenario_path=scenario_path
    )
    model = build_investment_model(pipeline.config, pipeline.model_input)
    build_cost_objective(model, getattr(model, "_config", None))
    seg_vars = {
        p: zv
        for p in model.P
        if (zv := getattr(model, f"_pipe_sos2_segment_{p}", None)) is not None
    }
    solver_mod._apply_pipe_segments(seg_vars, None)
    model.write(out, io_options={"symbolic_solver_labels": False})


def _combo_grid(**params: str | None) -> list[dict[str, str]]:
    """把 "a,b" 风格参数展开为组合网格。"""
    keys = [k for k, v in params.items() if v]
    values = [v.split(",") for v in params.values() if v]
    combos: list[dict[str, str]] = [{}]
    for key, choices in zip(keys, values, strict=True):
        combos = [dict(c, **{key: choice}) for c in combos for choice in choices]
    return combos


def run_sweep(
    lp_file: str,
    presolve: str | None = None,
    threads: str | None = None,
    simplex_strategy: str | None = None,
    solver: str | None = None,
    timeout: int = 600,
    out: Path | None = None,
) -> dict[str, Any]:
    """对 .lp 文件跑参数组合扫掠并落盘 JSON。"""
    import highspy

    combos = _combo_grid(
        presolve=presolve, threads=threads,
        simplex_strategy=simplex_strategy, solver=solver,
    )
    runs: list[dict[str, Any]] = []
    for combo in combos:
        h = highspy.Highs()
        h.setOptionValue("log_to_console", False)
        h.setOptionValue("time_limit", timeout)
        for key, val in combo.items():
            if key in ("simplex_strategy", "threads"):
                h.setOptionValue(key, int(val))
            else:
                h.setOptionValue(key, val)
        t0 = time.perf_counter()
        h.readModel(lp_file)
        h.run()
        dt = time.perf_counter() - t0
        model_status = h.getModelStatus()
        status = str(model_status)
        obj = None
        if model_status == highspy.HighsModelStatus.kOptimal:
            obj = float(h.getObjectiveValue())
        info = h.getInfo()
        runs.append({
            "params": combo,
            "elapsed_s": float(dt),
            "status": status,
            "obj": obj,
            "iterations": int(info.simplex_iteration_count),
        })
        # HiGHS 进程级全局 scheduler 单例——每个 combo 重置，避免 threads 切换冲突
        h.resetGlobalScheduler(True)

    payload = {"lp": str(lp_file), "timeout_s": timeout, "runs": runs}
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lp", default=None, help=".lp 文件路径（无则用 --scenario 构建）")
    parser.add_argument("--scenario", default="virtual-small-001")
    parser.add_argument("--presolve", default=None, help="on,off")
    parser.add_argument("--threads", default=None, help="1,8")
    parser.add_argument("--simplex-strategy", default=None, help="0,4")
    parser.add_argument("--solver", default=None, help="simplex,ipm")
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)

    lp_file = args.lp
    if lp_file is None or not Path(lp_file).exists():
        lp_file = f"data/derived/profiling/{args.scenario}_inv.lp"
        _build_and_dump(args.scenario, lp_file)
    payload = run_sweep(
        lp_file, args.presolve, args.threads, args.simplex_strategy,
        args.solver, args.timeout,
        Path(args.out) if args.out else None,
    )
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
