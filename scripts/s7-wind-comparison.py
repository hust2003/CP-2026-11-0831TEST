"""S7 wind integration — xian with/without wind_heat Pareto comparison.

Runs the ε-constraint Pareto frontier twice on the same scenario: the
base variant (no wind) and a wind variant (``wind_heat`` enabled with a
per-zone ``max_capacity_mw`` cap).  Both variants share the identical
weather / demand / typical-day slice — only ``technologies.sources``
differs — so the cost/emission deltas isolate the wind effect.

Wind accounting (S7 spec §3.1 v2): wind→electric-boiler coupling has
zero fuel cost and zero emission; grid electricity (electric_boiler /
air_source_hp) is charged ``grid_emission_factor``.  The narrative is
"wind replaces grid power" for the electric-heating share.

Usage::

    uv run python scripts/s7-wind-comparison.py --scenario xian-001 \
        --wind-capacity-mw 50 --n-points 5 --out data/composed/s7-wind-xian.json

Requires the ERA5 weather parquet cache; set ``THERMANEXUS_WEATHER_DIR``
if it is not at the default ``data/external/weather``.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

# 允许 `uv run python scripts/s7-wind-comparison.py` 直接运行（repo 根入
# sys.path 以 import contracts/thermanexus——与其他 scripts/ 一致）。
_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from contracts import (
    ScenarioModel,
    TechnologyOverride,
    load_techno_economic,
    scenario_to_config,
)
from thermanexus.data.pipeline import run_scenario_pipeline
from thermanexus.optimization.pareto import run_epsilon_constraint


def _load_scenario(scenario_id: str) -> ScenarioModel:
    path = Path(f"data/derived/{scenario_id}/scenario.json")
    return ScenarioModel.model_validate(json.loads(path.read_text(encoding="utf-8")))


def _wind_variant(
    scenario: ScenarioModel, max_capacity_mw: float, disable_sources: list[str]
) -> ScenarioModel:
    """Deep-copy the scenario and enable wind_heat (per-zone capacity cap).

    ``disable_sources``（如 biomass_boiler）对两个变体同时生效——对比仍
    只隔离 wind_heat 的边际效应（S7 T3 补充实验：无零碳生物质占位时风电
    的减排价值）。
    """
    variant = scenario.model_copy(deep=True)
    for sid in disable_sources:
        variant.technologies.sources[sid] = TechnologyOverride(
            enabled=False, is_existing=False, overrides={}
        )
    variant.technologies.sources["wind_heat"] = TechnologyOverride(
        enabled=True,
        is_existing=False,
        overrides={"max_capacity_mw": max_capacity_mw},
    )
    return variant


def _point_summary(result) -> dict:
    """Extract comparable metrics from an enriched Pareto SolveResult."""
    dv = result.dual_values or {}
    caps = dv.get("_capacities", {}) or {}
    wind_cap = sum(
        cap for src, zones in caps.items() if "wind" in src
        for cap in zones.values()
    )
    return {
        "status": result.status,
        "cost_CNY": dv.get("_cost"),
        "emission_tCO2": dv.get("_emission"),
        "wind_capacity_mw": wind_cap,
        "renewable_share": dv.get("_renewable_share"),
        "lcoh_CNY_per_MWh": dv.get("_lcoh"),
        "capacities": caps,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", default="xian-001")
    parser.add_argument("--wind-capacity-mw", type=float, default=50.0,
                        help="per-zone wind_heat max_capacity_mw override")
    parser.add_argument("--n-points", type=int, default=5,
                        help="ε-constraint grid points per side")
    parser.add_argument("--solver-timeout-s", type=int, default=600)
    parser.add_argument("--disable-sources", default="",
                        help="comma-separated source IDs disabled in BOTH "
                             "variants (e.g. biomass_boiler)")
    parser.add_argument("--wind-capex-cny-per-kw", type=float, default=None,
                        help="override wind_heat CAPEX (sensitivity; default "
                             "2000 from the catalogue)")
    parser.add_argument("--carbon-price-cny", type=float, default=None,
                        help="override scenario carbon price CNY/tCO2 "
                             "(sensitivity; default from scenario)")
    parser.add_argument("--out", default=None,
                        help="JSON results path (default: data/composed/"
                             "s7-wind-{scenario}.json)")
    args = parser.parse_args()

    te = load_techno_economic()
    if args.wind_capex_cny_per_kw is not None:
        sp = te.source_params.get("wind_heat")
        if sp is None:
            raise SystemExit("wind_heat not in techno_economic source_params")
        sp.capex_CNY_per_kW = args.wind_capex_cny_per_kw
        print(f"[S7] sensitivity: wind_heat capex -> "
              f"{args.wind_capex_cny_per_kw} CNY/kW", flush=True)
    if args.carbon_price_cny is not None:
        print(f"[S7] sensitivity: carbon price -> "
              f"{args.carbon_price_cny} CNY/tCO2", flush=True)
    base_scenario = _load_scenario(args.scenario)
    if args.carbon_price_cny is not None:
        base_scenario.economic.carbon_price_CNY_per_tCO2 = args.carbon_price_cny
    disable = [s for s in args.disable_sources.split(",") if s]
    for sid in disable:
        base_scenario.technologies.sources[sid] = TechnologyOverride(
            enabled=False, is_existing=False, overrides={}
        )
    wind_scenario = _wind_variant(base_scenario, args.wind_capacity_mw, disable)

    # Identical weather/demand/cluster pipeline for both variants — only the
    # source list differs (wind_heat appended to source_ids).
    print(f"[S7] pipeline: {args.scenario} "
          f"({len(base_scenario.spatial.zones)} zones) ...", flush=True)
    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(args.scenario)
    print(f"[S7] pipeline done in {time.perf_counter() - t0:.1f}s "
          f"(T={len(pipeline.model_input.timesteps)})", flush=True)

    import dataclasses

    config_base = scenario_to_config(base_scenario, techno_economic=te)
    config_wind = scenario_to_config(wind_scenario, techno_economic=te)
    mi_base = pipeline.model_input
    mi_wind = dataclasses.replace(
        mi_base, source_ids=list(mi_base.source_ids) + ["wind_heat"]
    )

    variants = [
        ("no_wind", config_base, mi_base),
        ("with_wind", config_wind, mi_wind),
    ]

    out: dict = {
        "scenario": args.scenario,
        "n_zones": len(base_scenario.spatial.zones),
        "wind_max_capacity_mw_per_zone": args.wind_capacity_mw,
        "wind_capex_cny_per_kw": args.wind_capex_cny_per_kw
        if args.wind_capex_cny_per_kw is not None
        else (te.source_params.get("wind_heat").capex_CNY_per_kW
              if te.source_params.get("wind_heat") is not None else None),
        "carbon_price_cny_per_tco2": args.carbon_price_cny
        if args.carbon_price_cny is not None
        else base_scenario.economic.carbon_price_CNY_per_tCO2,
        "n_points": args.n_points,
        "variants": {},
    }
    for label, config, mi in variants:
        print(f"[S7] {label}: ε-constraint Pareto "
              f"(n_points={args.n_points}) ...", flush=True)
        t0 = time.perf_counter()
        results = run_epsilon_constraint(
            config, mi, n_points=args.n_points,
            solver_timeout_s=args.solver_timeout_s,
        )
        elapsed = time.perf_counter() - t0
        print(f"[S7] {label}: {len(results)} Pareto points in {elapsed:.1f}s",
              flush=True)
        out["variants"][label] = {
            "elapsed_s": round(elapsed, 1),
            "points": [_point_summary(r) for r in results],
        }
        for r in results:
            dv = r.dual_values or {}
            print(
                f"    cost={dv.get('_cost', 0) / 1e8:.2f}亿  "
                f"emission={dv.get('_emission', 0):.0f} tCO2  "
                f"wind={_wind_cap_mw(dv):.0f} MW  "
                f"renewable={dv.get('_renewable_share', 0):.1%}",
                flush=True,
            )

    out_path = args.out or f"data/composed/s7-wind-{args.scenario}.json"
    Path(out_path).write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[S7] results -> {out_path}", flush=True)


def _wind_cap_mw(dual_values: dict) -> float:
    caps = dual_values.get("_capacities", {}) or {}
    return sum(
        cap for src, zones in caps.items() if "wind" in src
        for cap in zones.values()
    )


if __name__ == "__main__":
    main()
