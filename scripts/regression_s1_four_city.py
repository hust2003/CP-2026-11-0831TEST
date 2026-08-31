"""S1 T7 四城回归：旧场景 JSON（零字段变更）投资 LP + 运行 LP 验证。

spec v2 §5 验收 1/4/5（``docs/superpowers/specs/2026-08-05-s1-pipe-flow-optimization-spec.md``）：

1. virtual-small + xian（旧场景 JSON）LP 求解可行，w_p 解出有限且 q± 守恒断言通过
5. 求解时间记录（xian 投资 LP 基线 341.8s / objective 436.4 亿，D57 重评估锚：
   objective vs 436.4 亿偏差 >5% 须出复核说明）+ 成本构成（管径 CAPEX / 泵耗单列）

对每个城市：

- **投资 LP**（/optimize 同路径）：``run_scenario_pipeline`` → ``build_investment_model``
  → ``solve``；校验 w_p 有限、w_p ≥ q± 恒成立、C2 节点流平衡残差 ≈ 0（含 sl>0
  时的换热站折减项）、全局守恒恒等式。记录 wall/solver 时间、objective、
  ``pipe_capex_CNY`` / ``pump_cost_CNY`` 单列成本。
- **运行 LP**（/operation 同路径）：``_run_operation_pipeline`` 全季调度（投资定径
  内存传递，T5 P2-15）；记录 status/objective/solver_time_s。

用法::

    uv run python scripts/regression_s1_four_city.py                # 4 城投资 + 运行
    uv run python scripts/regression_s1_four_city.py --city xian-001
    uv run python scripts/regression_s1_four_city.py --inv-only     # 只跑投资 LP
    uv run python scripts/regression_s1_four_city.py --op-only      # 只跑运行 LP

结果写入 ``data/derived/s1_four_city_regression.json`` + 终端打印表格。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import numpy as np
import pyomo.environ as pyo

CITIES = ["virtual-small-001", "xian-001", "chengdu-001", "wuhan-001"]

# 求解器时限放宽（xian 投资 LP 基线 341.8s；运行 LP 全季规模更大）。
_RELAXED_TIMEOUT_S = 1800
# 守恒残差容差（MW 级，求解器可行性容差内）。
_CONSERVATION_TOL = 1e-3


def _relax_solver_timeout() -> None:
    """把 solve() 默认超时放宽到 1800s（operation 管线内部 import 同模块）。"""
    import thermanexus.optimization.solver as solver_mod

    _orig = solver_mod.solve

    def _relaxed(model: pyo.ConcreteModel, **kw: Any) -> Any:
        kw.setdefault("solver_timeout_s", _RELAXED_TIMEOUT_S)
        return _orig(model, **kw)

    solver_mod.solve = _relaxed


def _conservation_report(m: pyo.ConcreteModel) -> dict[str, Any]:
    """C2 节点流平衡守恒断言（spec §3.2 全局恒等式）。

    主断言：∀t,z 残差 body − demand ≈ 0（最优解处约束精确满足）。
    恒等式（诊断口径，逐项对拍 ``_thermal_balance`` 工厂全部门控项）::

        Σ_z (body − demand) = Σ_i x_out + Σ_s (x_dis − x_chg)
                              − Σ_p loss_p − Σdemand
                              − Σ_p (sl_dst·q⁺ + sl_src·q⁻)
                              (+/− capture / building 项，按 hasattr 门控)
    """
    residuals: list[float] = []
    for t in m.T:
        for z in m.Z:
            body = float(pyo.value(m.thermal_balance[t, z].body))
            demand = float(pyo.value(m.demand[t, z]))
            residuals.append(body - demand)
    max_abs_residual = max(abs(r) for r in residuals)

    x_out_total = sum(
        float(pyo.value(m.x_out[t, i, z]) or 0.0)
        for t in m.T for i in m.I for z in m.Z
    )
    loss_total = 0.0
    if hasattr(m, "pipe_loss") and len(m.P) > 0:
        loss_total = sum(float(pyo.value(m.pipe_loss[p])) for p in m.P)
    demand_total = sum(float(pyo.value(m.demand[t, z])) for t in m.T for z in m.Z)
    sl_terms = 0.0
    if hasattr(m, "_substation_loss") and len(m.P) > 0:
        for t in m.T:
            for p in m.P:
                pipe = m._pipe_defs[p]
                sl_dst = float(pyo.value(m._substation_loss[pipe.to_zone]))
                sl_src = float(pyo.value(m._substation_loss[pipe.from_zone]))
                sl_terms += sl_dst * float(pyo.value(m.q_plus[t, p]) or 0.0)
                sl_terms += sl_src * float(pyo.value(m.q_minus[t, p]) or 0.0)

    # 其余门控项（与 _thermal_balance 工厂逐项对拍）
    active = getattr(m, "_active_constraints", set())
    extra_terms = 0.0
    if "storage_dynamics" in active and hasattr(m, "x_discharge"):
        extra_terms += sum(
            float(pyo.value(m.x_discharge[t, s, z]) or 0.0)
            - float(pyo.value(m.x_charge[t, s, z]) or 0.0)
            for t in m.T for s in m.S for z in m.Z
        )
    if hasattr(m, "capture_heat"):
        extra_terms -= sum(
            float(pyo.value(m.capture_heat[t, z]) or 0.0)
            for t in m.T for z in m.Z
        )
    if hasattr(m, "capture_recovered_heat"):
        extra_terms += sum(
            float(pyo.value(m.capture_recovered_heat[t, z]) or 0.0)
            for t in m.T for z in m.Z
        )
    if hasattr(m, "x_T_indoor"):
        for t in m.T:
            for z in m.Z:
                ua = float(pyo.value(m.building_UA_MW_per_K[z]))
                tt = float(pyo.value(m.x_T_indoor[t, z]) or 0.0)
                ts = float(pyo.value(m.T_setpoint_z[z]))
                extra_terms -= ua * (tt - ts)
                if (t + 1) in m.T:
                    cap = float(pyo.value(m.building_C_MW_per_K_per_h[z]))
                    extra_terms -= cap * (
                        float(pyo.value(m.x_T_indoor[t + 1, z]) or 0.0) - tt
                    )

    identity_err = sum(residuals) - (
        x_out_total + extra_terms - loss_total - demand_total - sl_terms
    )
    return {
        "max_abs_residual_MW": round(max_abs_residual, 6),
        "global_identity_err": round(identity_err, 6),
        "sum_x_out_MW": round(x_out_total, 3),
        "sum_pipe_loss_MW": round(loss_total, 3),
        "sum_demand_MW": round(demand_total, 3),
    }


def _pipe_checks(m: pyo.ConcreteModel) -> dict[str, Any]:
    """w_p 有限 + w_p ≥ q± 恒成立（spec §3.3 峰值管容）。"""
    w_p_vals: list[float] = []
    for p in m.P:
        v = pyo.value(m.w_p[p])
        w_p_vals.append(v if v is not None else float("nan"))
    finite = all(np.isfinite(v) for v in w_p_vals)

    max_gap = 0.0  # max over (t,p) of (q − w_p)
    for t in m.T:
        for p in m.P:
            q = max(
                float(pyo.value(m.q_plus[t, p]) or 0.0),
                float(pyo.value(m.q_minus[t, p]) or 0.0),
            )
            max_gap = max(max_gap, q - w_p_vals[p])
    return {
        "w_p_all_finite": bool(finite),
        "n_pipes": len(m.P),
        "w_p_max_MW": round(max(w_p_vals), 3) if w_p_vals else 0.0,
        "max_q_minus_w_p_gap_MW": round(max_gap, 6),
    }


def run_investment(city: str) -> dict[str, Any]:
    """投资 LP（/optimize 同路径）+ 验收 1 断言。"""
    from thermanexus.data.pipeline import run_scenario_pipeline
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.solver import solve

    scenario_path = Path("data/derived") / city / "scenario.json"
    t0 = time.perf_counter()
    pipeline_result = run_scenario_pipeline(
        scenario_id=city, scenario_path=scenario_path,
    )
    inv_model = build_investment_model(
        pipeline_result.config, pipeline_result.model_input,
    )
    inv_result = solve(inv_model, solver_timeout_s=_RELAXED_TIMEOUT_S)
    wall_s = time.perf_counter() - t0

    report: dict[str, Any] = {
        "city": city,
        "stage": "investment",
        "status": inv_result.status,
        "objective": inv_result.objective,
        "solver_time_s": round(inv_result.solver_time_s, 2),
        "wall_time_s": round(wall_s, 2),
        "pipe_capex_CNY": inv_result.pipe_capex_CNY,
        "pump_cost_CNY": inv_result.pump_cost_CNY,
        "is_local_optimum": inv_result.is_local_optimum,
    }
    if inv_result.status in ("ok", "optimal") and hasattr(inv_model, "thermal_balance"):
        report.update(_conservation_report(inv_model))
        report.update(_pipe_checks(inv_model))
        report["checks_pass"] = bool(
            report["max_abs_residual_MW"] <= _CONSERVATION_TOL
            and report["w_p_all_finite"]
            and report["max_q_minus_w_p_gap_MW"] <= _CONSERVATION_TOL
        )
    return report


def run_operation(city: str) -> dict[str, Any]:
    """运行 LP（/operation 同路径，全季调度）。"""
    from thermanexus.api.routes.operation import _run_operation_pipeline

    t0 = time.perf_counter()
    result = _run_operation_pipeline(city)
    wall_s = time.perf_counter() - t0
    return {
        "city": city,
        "stage": "operation",
        "status": result.get("status"),
        "objective": result.get("objective"),
        "solver_time_s": round(float(result.get("solver_time_s", 0.0)), 2),
        "wall_time_s": round(wall_s, 2),
        "season_hours": result.get("season_hours"),
        "max_hourly_balance_mwh": result.get("max_hourly_balance_mwh"),
        "comfort_violation_hours": result.get("comfort_violation_hours"),
    }


def _print_table(rows: list[dict[str, Any]]) -> None:
    print("\n" + "=" * 96)
    print(f"{'city':<18} {'stage':<10} {'status':<12} {'objective':>16} "
          f"{'solver(s)':>10} {'wall(s)':>8} {'pipe_capex':>14} {'pump_cost':>14}")
    print("-" * 96)
    for r in rows:
        if "error" in r:
            print(f"{r['city']:<18} {r['stage']:<10} ERROR: {r['error'][:60]}")
            continue
        obj = f"{r.get('objective'):,.2f}" if r.get("objective") is not None else "n/a"
        pc = f"{r.get('pipe_capex_CNY'):,.2f}" if r.get("pipe_capex_CNY") is not None else "n/a"
        pu = f"{r.get('pump_cost_CNY'):,.2f}" if r.get("pump_cost_CNY") is not None else "n/a"
        print(
            f"{r['city']:<18} {r['stage']:<10} {r['status']:<12} {obj:>16} "
            f"{r.get('solver_time_s', 0):>10.2f} {r.get('wall_time_s', 0):>8.2f} "
            f"{pc:>14} {pu:>14}"
        )
    print("=" * 96 + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", nargs="*", default=None, help="城市 ID（默认 4 城）")
    parser.add_argument("--inv-only", action="store_true", help="只跑投资 LP")
    parser.add_argument("--op-only", action="store_true", help="只跑运行 LP")
    args = parser.parse_args()

    cities = args.city if args.city else CITIES
    missing = [
        c for c in cities
        if not (Path("data/derived") / c / "scenario.json").exists()
    ]
    if missing:
        print(f"SKIP: scenario.json 不存在: {missing}")
        sys.exit(1)

    _relax_solver_timeout()

    rows: list[dict[str, Any]] = []
    for city in cities:
        if not args.op_only:
            try:
                print(f"=== {city} investment ===")
                rows.append(run_investment(city))
            except Exception as exc:  # noqa: BLE001
                print(f"FAILED {city} investment: {exc}")
                rows.append({"city": city, "stage": "investment", "error": str(exc)})
        if not args.inv_only:
            try:
                print(f"=== {city} operation ===")
                rows.append(run_operation(city))
            except Exception as exc:  # noqa: BLE001
                print(f"FAILED {city} operation: {exc}")
                rows.append({"city": city, "stage": "operation", "error": str(exc)})

    out_path = Path("data/derived/s1_four_city_regression.json")
    out_path.write_text(
        json.dumps(rows, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"Wrote {out_path}")
    _print_table(rows)


if __name__ == "__main__":
    main()
