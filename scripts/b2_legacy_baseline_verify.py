"""B2（2026-08-07）验收——xian-legacy-001 do-nothing 基线重建后的增量口径。

改造（xian-001）与基线（xian-legacy-001，existing_first）各跑一次投资 LP
（``run_scenario_pipeline`` 规范装配：天气→需求→K 聚类典型日→ModelInput，
与 S2/S4/S10 同路径），取财务列（未年化 CAPEX / 分年 OPEX）→ 增量现金流
→ IRR / 回收期。验收判据（HANDOFF B2）：增量 IRR/回收期有意义（CF0 < 0）。

用法::

    uv run python scripts/b2_legacy_baseline_verify.py                     # 13 区（K 取场景默认）
    uv run python scripts/b2_legacy_baseline_verify.py \\
        --scenarios xian-54-001 xian-legacy-54-001 \\
        --out data/derived/b2_incremental_verify_54.json \\
        --n-typical-days 5 \\
        --solver-timeout-s 3600                                           # 求解超时（默认 7200s）
"""

import argparse
import json
import time
from pathlib import Path

from thermanexus.analysis.economics import (
    financial_metrics,
    incremental_cashflow_stream,
)
from thermanexus.data.pipeline import run_scenario_pipeline
from thermanexus.optimization.investment import solve_investment
from thermanexus.optimization.solver import extract_dispatch


def run_investment(
    scenario_id: str, n_typical_days: int | None, solver_timeout_s: int = 7200
) -> dict:
    t0 = time.perf_counter()
    scenario_path = Path(f"data/derived/{scenario_id}/scenario.json")
    pipeline_result = run_scenario_pipeline(
        scenario_id=scenario_id,
        scenario_path=scenario_path,
        n_typical_days=n_typical_days,
    )
    # I-1 治本（spec 2026-08-11）：统一入口——典型日投资 LP + 峰值日
    # 辅助 LP + w_p 下限重解；超时口径保持原 solve（7200s，无 threads）。
    # return_model=True 取回已求解模型供 extract_dispatch。
    result, model = solve_investment(
        pipeline_result.config,
        pipeline_result.model_input,
        peak_day_model_input=pipeline_result.peak_day_model_input,
        solver_timeout_s=solver_timeout_s,
        return_model=True,
    )
    wall_s = round(time.perf_counter() - t0, 1)
    if result.status not in ("ok", "optimal"):
        raise RuntimeError(
            f"{scenario_id} 投资 LP 非 optimal: {result.status} {result.slack_report}"
        )

    dr = extract_dispatch(model)
    total_cap = sum(
        sum(zone_vals.values()) for zone_vals in dr.capacities.values()
    )
    return {
        "scenario_id": scenario_id,
        "status": result.status,
        "objective_cny": result.objective,
        "capex_source_cny": result.capex_source_CNY,
        "opex_annual_cny": result.opex_annual_CNY,
        "capex_cny": result.capex_CNY,
        "total_capacity_mw": total_cap,
        "wall_s": wall_s,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="B2 验收——改造 vs do-nothing 基线的增量 IRR/回收期"
    )
    parser.add_argument(
        "--scenarios",
        nargs="+",
        default=["xian-001", "xian-legacy-001"],
        help="两个场景 ID：第一个=改造（retrofit），第二个=基线（do-nothing）",
    )
    parser.add_argument(
        "--out",
        default="data/derived/b2_incremental_verify.json",
        help="输出 JSON 路径",
    )
    parser.add_argument(
        "--n-typical-days",
        type=int,
        default=None,
        help="典型日数 K（缺省用场景配置默认值）",
    )
    parser.add_argument(
        "--solver-timeout-s",
        type=int,
        default=7200,
        help="单次投资 LP 求解超时（秒）",
    )
    args = parser.parse_args()
    scenarios = args.scenarios
    if len(scenarios) != 2:
        parser.error("--scenarios 需要恰好两个值：retrofit baseline")

    results = [
        run_investment(s, args.n_typical_days, solver_timeout_s=args.solver_timeout_s)
        for s in scenarios
    ]
    retrofit, baseline = results

    # 平台 /analysis/financials 口径：capex_CNY（源+管径+储热，economics.py 契约）。
    cf = incremental_cashflow_stream(
        {
            "capex_cny": retrofit["capex_cny"],
            "opex_annual_cny": retrofit["opex_annual_cny"],
        },
        {
            "capex_cny": baseline["capex_cny"],
            "opex_annual_cny": baseline["opex_annual_cny"],
        },
    )
    metrics = financial_metrics(
        cf, 0.05, caliber="incremental", horizon_years=30
    )
    cf0 = cf[0]
    annual = cf[1]

    print("\n=== B2 验收：改造 vs do-nothing 增量口径 ===")
    for r in results:
        print(
            f"{r['scenario_id']:16s} status={r['status']} "
            f"objective={r['objective_cny']/1e8:10.2f} 亿  "
            f"capex={r['capex_cny']/1e8:10.2f} 亿  "
            f"opex={r['opex_annual_cny']/1e8:9.2f} 亿/年  "
            f"总装机={r['total_capacity_mw']/1000:8.2f} GW  "
            f"wall={r['wall_s']}s"
        )
    print(f"\nCF0 = {cf0/1e8:+.2f} 亿 CNY（<0 为改造增量投资）")
    print(f"年省 = {annual/1e8:+.2f} 亿 CNY/年")
    print(
        f"IRR = {metrics.irr:.4f} ({metrics.irr:.2%})"
        if metrics.irr is not None
        else "IRR = None"
    )
    print(f"静态回收期 = {metrics.payback_years} 年")

    # 验收判据（HANDOFF B2）：增量 IRR/回收期有意义（CF0<0 且年省>0）。
    assert cf0 < 0.0, f"CF0 应 < 0（改造增量投资），实测 {cf0/1e8:.2f} 亿"
    assert annual > 0.0, f"年省应 > 0（改造更省），实测 {annual/1e8:.2f} 亿/年"
    assert metrics.irr is not None, "IRR 应为有限值（纯成本流会得 None）"
    assert metrics.payback_years is not None, "回收期应有限"

    out = {
        "retrofit": retrofit,
        "baseline": baseline,
        "cf0_cny": cf0,
        "annual_savings_cny": annual,
        "irr": metrics.irr,
        "payback_years": metrics.payback_years,
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
