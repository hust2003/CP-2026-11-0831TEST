"""B3（2026-08-08）验收——夏季充储代表时段并入投资 LP 后的跨季储热行为。

S6 P2-4 判据（分技术口径，用户钦定）：pit_storage（跨季储热）触底/触顶
占比 ≤5%（门控）；water_tank（日储）按日充放为正当行为——报告不门控。
另报告季节行为：夏季代表日 SOC（充储）vs 冬季典型日 SOC（放热），验证
跨季语义（非日间套利退化）。

用法::

    uv run python scripts/b3_summer_periods_verify.py [scenario_id]
"""

import argparse
import json
import time
from pathlib import Path

import pyomo.environ as pyo

from thermanexus.data.pipeline import run_scenario_pipeline
from thermanexus.optimization.investment import build_investment_model
from thermanexus.optimization.solver import solve

_FLOOR_FRAC = 0.02
_CEIL_FRAC = 0.98
SUMMER_DAYS = 1  # 与 pipeline._SUMMER_TYPICAL_DAYS 同步


def main() -> None:
    parser = argparse.ArgumentParser(description="B3 夏季充储验收")
    parser.add_argument("scenario_id", nargs="?", default="xian-001")
    parser.add_argument(
        "--pit-c-rate", type=float, default=None,
        help="pit_storage c_rate 覆盖（敏感性实验——跨季角色校准量级）",
    )
    args = parser.parse_args()
    scenario_id = args.scenario_id
    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(scenario_id=scenario_id)
    if args.pit_c_rate is not None:
        sp = pipeline.config.techno_economic.storage_params.get("pit_storage")
        if sp is None:
            raise RuntimeError("场景无 pit_storage 目录参数")
        sp.c_rate = args.pit_c_rate
        print(f"[B3] 敏感性：pit_storage c_rate -> {args.pit_c_rate}", flush=True)
    model = build_investment_model(pipeline.config, pipeline.model_input)
    result = solve(model, "cost", solver_timeout_s=7200)
    if result.status not in ("ok", "optimal"):
        raise RuntimeError(f"{scenario_id} 投资 LP 非 optimal: {result.status}")

    n_t = len(model.T)
    n_winter_h = n_t - 24 * SUMMER_DAYS
    metrics: dict[str, dict] = {}
    for s in model.S:
        for z in model.Z:
            cap = float(pyo.value(model.x_new_storage[s, z], exception=False) or 0.0)
            if cap <= 1e-6:
                continue
            soc = [
                float(pyo.value(model.x_soc[t, s, z], exception=False) or 0.0)
                for t in model.T
            ]
            charge = [
                float(pyo.value(model.x_charge[t, s, z], exception=False) or 0.0)
                for t in model.T
            ]
            n_h = len(soc)
            floor_share = sum(1 for v in soc if v <= _FLOOR_FRAC * cap) / n_h
            ceil_share = sum(1 for v in soc if v >= _CEIL_FRAC * cap) / n_h
            first_last_dev = abs(soc[0] - soc[-1]) / cap
            summer_mean = sum(soc[n_winter_h:]) / (n_h - n_winter_h) / cap
            winter_mean = sum(soc[:n_winter_h]) / n_winter_h / cap
            metrics[f"{s}/{z}"] = {
                "capacity_MWh": round(cap, 1),
                "floor_share": round(floor_share, 4),
                "ceiling_share": round(ceil_share, 4),
                "first_last_deviation": round(first_last_dev, 4),
                "summer_mean_soc": round(summer_mean, 4),
                "winter_mean_soc": round(winter_mean, 4),
                "charge_summer_mwh": round(sum(charge[n_winter_h:]), 1),
                "charge_winter_mwh": round(sum(charge[:n_winter_h]), 1),
            }

    # 分技术汇总（用户钦定：pit 门控 ≤5%，water_tank 报告不门控）
    by_tech: dict[str, dict] = {}
    for key, m in metrics.items():
        tech = key.split("/")[0]
        agg = by_tech.setdefault(
            tech,
            {
                "capacity_MWh": 0.0,
                "floor_share_max": 0.0,
                "ceiling_share_max": 0.0,
                "first_last_deviation_max": 0.0,
            },
        )
        agg["capacity_MWh"] += m["capacity_MWh"]
        agg["floor_share_max"] = max(agg["floor_share_max"], m["floor_share"])
        agg["ceiling_share_max"] = max(agg["ceiling_share_max"], m["ceiling_share"])
        agg["first_last_deviation_max"] = max(
            agg["first_last_deviation_max"], m["first_last_deviation"]
        )

    summer_h = 24 * SUMMER_DAYS
    print(
        f"\n=== B3 验收（{scenario_id}，典型日链 {n_t}h "
        f"= 冬季 {n_winter_h}h + 夏季 {summer_h}h）==="
    )
    print(f"objective = {result.objective/1e8:.2f} 亿 CNY  wall={time.perf_counter()-t0:.1f}s")
    for tech, agg in sorted(by_tech.items()):
        gate = agg["floor_share_max"] <= 0.05 and agg["ceiling_share_max"] <= 0.05
        label = "✅ 达标" if gate else "❌ 未达"
        exempt = "（日储豁免）" if tech == "water_tank" else ""
        print(
            f"  {tech:12s} 容量 {agg['capacity_MWh']:9.0f} MWh  "
            f"触底 {agg['floor_share_max']:.1%}  触顶 {agg['ceiling_share_max']:.1%}  "
            f"首末偏差 {agg['first_last_deviation_max']:.1%}  {label}{exempt}"
        )

    print("\n  季节行为（单区示例）:")
    for key, m in list(metrics.items())[:4]:
        print(
            f"    {key}: 夏季日均 SOC {m['summer_mean_soc']:.0%}  "
            f"冬季日均 SOC {m['winter_mean_soc']:.0%}  "
            f"夏季充入 {m['charge_summer_mwh']:.0f} MWh  "
            f"冬季充入 {m['charge_winter_mwh']:.0f} MWh"
        )

    out = {
        "scenario_id": scenario_id,
        "objective_cny": result.objective,
        "by_tech": by_tech,
        "per_zone": metrics,
    }
    Path(f"data/derived/b3_summer_verify_{scenario_id}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\nwrote data/derived/b3_summer_verify_{scenario_id}.json")


if __name__ == "__main__":
    main()
