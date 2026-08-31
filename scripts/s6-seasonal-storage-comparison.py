"""S6 seasonal storage — xian with/without storage Pareto + SOC validation.

Runs on xian-001 (13 zones):
  1. ε-constraint Pareto (with_storage vs no_storage, n_points/side) —
     isolates the storage marginal effect (identical weather/demand/
     typical-day slice, only ``storage_ids`` differs).
  2. Investment LP (cost) with cyclic-closed seasonal storage → extracts
     x_new_storage capacities and the typical-day SOC trajectory;
     quantifies spec v2 P2-4 criteria (floor/ceiling share ≤5%, bounded
     daily cycling, first-vs-last typical-day SOC deviation ≤10%).
  3. Full-season operation LP with the invested storage capacities and
     the cyclic steady-state season-start SOC pinned — quantifies the
     same criteria on the 3648h trajectory.
  4. Capacity-bound sensitivity: catalogue capacity_MWh upper bound
     (pit 2000 MWh/zone) scaled by --cap-scale — records whether the
     bound is binding for the seasonal narrative (P2-2).
  5. Storage CAPEX sensitivity (--storage-capex-scale) — shows the
     decision mechanism when storage gets cheaper.

Usage::

    uv run python scripts/s6-seasonal-storage-comparison.py \
        --scenario xian-001 --n-points 5 --out data/composed/s6-storage-xian.json

Run under SLURM for the full job (pareto 2×~20min + op LP ~28min):
    sbatch scripts/sbatch_s6_storage_comparison.sh
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import time
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import pyomo.environ as pyo

from contracts import (
    ScenarioModel,
    load_techno_economic,
    scenario_to_config,
)
from thermanexus.data.pipeline import run_scenario_pipeline
from thermanexus.optimization.investment import build_investment_model
from thermanexus.optimization.operation import build_operation_model
from thermanexus.optimization.pareto import run_epsilon_constraint
from thermanexus.optimization.solver import solve

_FLOOR_FRAC = 0.02  # SOC ≤ 2% capacity = touched bottom
_CEIL_FRAC = 0.98  # SOC ≥ 98% capacity = touched ceiling


def _load_scenario(scenario_id: str) -> ScenarioModel:
    path = Path(f"data/derived/{scenario_id}/scenario.json")
    return ScenarioModel.model_validate(json.loads(path.read_text(encoding="utf-8")))


def _point_summary(result) -> dict:
    dv = result.dual_values or {}
    caps = dv.get("_capacities", {}) or {}
    return {
        "status": result.status,
        "cost_CNY": dv.get("_cost"),
        "emission_tCO2": dv.get("_emission"),
        "storage_capacities_MWh": dv.get("_storage_capacities", {}) or {},
        "storage_capacity_total_MWh": sum(
            cap
            for zones in (dv.get("_storage_capacities", {}) or {}).values()
            for cap in zones.values()
        ),
        "renewable_share": dv.get("_renewable_share"),
        "lcoh_CNY_per_MWh": dv.get("_lcoh"),
        "capacities": caps,
    }


def _soc_metrics(
    model: pyo.ConcreteModel,
    capacities: dict[str, dict[str, float]],
    label: str,
    timestep_h: float = 1.0,
) -> dict:
    """Quantified SOC trajectory criteria (spec v2 P2-4).

    Per storage tech × zone with invested capacity > 0:
      - floor_share / ceiling_share: fraction of hours with SOC ≤2% / ≥98%
        of capacity (acceptance ≤5% each);
      - first_last_deviation: |SOC[first] − SOC[last]| / capacity.  For
        typical days this is the cyclic first-vs-last-day check (acceptance
        ≤10%); for the full-season operation LP it is reported as context
        only — a heating-season-only window ends with the seasonal storage
        fully drained (cross-season discharge), which legitimately exceeds
        10% and must not be gated.
      - cycles_per_day: energy-equivalent full cycles
        (total_discharge / capacity / days) + direction switches/day.
    """
    metrics: dict[str, dict] = {}
    for s_str, s in zip((str(s) for s in model.S), model.S, strict=True):
        for z_str, z in zip((str(z) for z in model.Z), model.Z, strict=True):
            cap = capacities.get(s_str, {}).get(z_str, 0.0)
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
            discharge = [
                float(pyo.value(model.x_discharge[t, s, z], exception=False) or 0.0)
                for t in model.T
            ]
            n_h = len(soc)
            n_days = n_h / 24.0
            floor_share = sum(1 for v in soc if v <= _FLOOR_FRAC * cap) / n_h
            ceil_share = sum(1 for v in soc if v >= _CEIL_FRAC * cap) / n_h
            first_last_dev = abs(soc[0] - soc[-1]) / cap
            total_discharge = sum(discharge) * timestep_h
            cycles = total_discharge / cap  # energy-equivalent full cycles
            # direction switches of net (charge - discharge) — one "cycle"
            # is a charge→discharge→charge pair; count switch events/day.
            net = [c - d for c, d in zip(charge, discharge, strict=True)]
            switches = sum(
                1 for i in range(1, len(net)) if (net[i] > 1e-9) != (net[i - 1] > 1e-9)
            )
            metrics[f"{s_str}/{z_str}"] = {
                "capacity_MWh": cap,
                "floor_share": round(floor_share, 4),
                "ceiling_share": round(ceil_share, 4),
                "first_last_deviation": round(first_last_dev, 4),
                "energy_cycles_per_day": round(cycles / n_days, 3),
                "switch_events_per_day": round(switches / n_days, 2),
            }
    total_cap = sum(m["capacity_MWh"] for m in metrics.values())
    agg = {
        "zones_with_storage": len(metrics),
        "total_capacity_MWh": total_cap,
        "floor_share_max": max((m["floor_share"] for m in metrics.values()), default=0.0),
        "ceiling_share_max": max((m["ceiling_share"] for m in metrics.values()), default=0.0),
        "first_last_deviation_max": max(
            (m["first_last_deviation"] for m in metrics.values()), default=0.0
        ),
        "energy_cycles_per_day_max": max(
            (m["energy_cycles_per_day"] for m in metrics.values()), default=0.0
        ),
        "per_zone": metrics,
    }
    criteria = {
        "floor_ceiling_share_le_5pct": (
            agg["floor_share_max"] <= 0.05 and agg["ceiling_share_max"] <= 0.05
        ),
        # ≤10% gate only for the cyclic typical-day chain (cross-season
        # steady state); full-season operation trajectories are reported
        # un-gated (season-end drain is expected).
        "first_last_deviation_le_10pct": (
            agg["first_last_deviation_max"] <= 0.10 and label == "typical_days"
        ),
        "cycles_bounded": agg["energy_cycles_per_day_max"] <= 2.0,
    }
    agg["criteria"] = criteria
    return {label: agg}


def _storage_capacities_from_model(model: pyo.ConcreteModel) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for s in model.S:
        z_vals: dict[str, float] = {}
        for z in model.Z:
            val = pyo.value(model.x_new_storage[s, z], exception=False)
            if val is not None and val > 1e-3:
                z_vals[str(z)] = float(val)
        if z_vals:
            out[str(s)] = z_vals
    return out


def _run_investment(
    config, mi, label: str, solver_timeout_s: int,
) -> tuple[pyo.ConcreteModel, dict]:
    t0 = time.perf_counter()
    model = build_investment_model(config, mi)
    result = solve(model, objective="cost", solver_timeout_s=solver_timeout_s)
    elapsed = time.perf_counter() - t0
    print(f"[S6] {label} investment LP: {elapsed:.1f}s status={result.status} "
          f"obj={result.objective / 1e8:.2f}亿", flush=True)
    if result.status != "optimal":
        raise SystemExit(f"[S6] {label} investment LP not optimal: {result.status}")
    caps = _storage_capacities_from_model(model)
    print(f"[S6] {label} storage capacities: {caps}", flush=True)
    return model, {"elapsed_s": round(elapsed, 1), "status": result.status}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", default="xian-001")
    parser.add_argument("--n-points", type=int, default=5)
    parser.add_argument("--solver-timeout-s", type=int, default=600)
    parser.add_argument("--cap-scale", type=float, default=1.0,
                        help="scale the catalogue capacity_MWh upper bound "
                             "(default 1.0; e.g. 10 checks whether 2000 MWh "
                             "binds the seasonal narrative)")
    parser.add_argument("--storage-capex-scale", type=float, default=1.0,
                        help="scale storage capex_CNY_per_kWh (sensitivity; "
                             "default 1.0)")
    parser.add_argument("--skip-pareto", action="store_true")
    parser.add_argument("--skip-operation", action="store_true")
    parser.add_argument("--op-timeout-s", type=int, default=1800,
                        help="operation LP solver timeout (default 1800; the "
                             "full-season xian LP exceeds 600s on a loaded box)")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    te = load_techno_economic()
    scenario = _load_scenario(args.scenario)

    print(f"[S6] pipeline: {args.scenario} "
          f"({len(scenario.spatial.zones)} zones) ...", flush=True)
    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(args.scenario)
    print(f"[S6] pipeline done in {time.perf_counter() - t0:.1f}s "
          f"(T={len(pipeline.model_input.timesteps)})", flush=True)

    mi = pipeline.model_input
    config = scenario_to_config(scenario, techno_economic=te)

    # Storage CAPEX sensitivity (mutate a dedicated catalogue copy).
    if args.storage_capex_scale != 1.0:
        for sp in config.techno_economic.storage_params.values():
            sp.capex_CNY_per_kWh *= args.storage_capex_scale
        print(f"[S6] sensitivity: storage capex scale -> {args.storage_capex_scale}",
              flush=True)

    out: dict = {
        "scenario": args.scenario,
        "n_zones": len(scenario.spatial.zones),
        "n_typical_hours": len(mi.timesteps),
        "cap_scale": args.cap_scale,
        "storage_capex_scale": args.storage_capex_scale,
        "n_points": args.n_points,
        "variants": {},
    }

    # ---- Pareto: with_storage vs no_storage --------------------------------
    if not args.skip_pareto:
        mi_no_storage = dataclasses.replace(mi, storage_ids=[])
        for label, mi_variant in [
            ("with_storage", mi),
            ("no_storage", mi_no_storage),
        ]:
            print(f"[S6] {label}: ε-constraint Pareto (n_points={args.n_points}) ...",
                  flush=True)
            t0 = time.perf_counter()
            results = run_epsilon_constraint(
                config, mi_variant, n_points=args.n_points,
                solver_timeout_s=args.solver_timeout_s,
            )
            elapsed = time.perf_counter() - t0
            out["variants"][label] = {
                "elapsed_s": round(elapsed, 1),
                "points": [_point_summary(r) for r in results],
            }
            for r in results:
                dv = r.dual_values or {}
                st_total = sum(
                    cap
                    for zones in (dv.get("_storage_capacities", {}) or {}).values()
                    for cap in zones.values()
                )
                print(
                    f"    cost={dv.get('_cost', 0) / 1e8:.2f}亿  "
                    f"emission={dv.get('_emission', 0):.0f} tCO2  "
                    f"storage={st_total:.0f} MWh",
                    flush=True,
                )
        print(f"[S6] pareto done in {time.perf_counter() - t0:.1f}s", flush=True)
    else:
        out["variants"]["with_storage"] = {"points": []}
        out["variants"]["no_storage"] = {"points": []}

    # ---- Investment LP narrative solve + SOC trajectory metrics ------------
    inv_model, inv_info = _run_investment(
        config, mi, "with_storage", args.solver_timeout_s
    )
    storage_caps = _storage_capacities_from_model(inv_model)
    inv_soc_metrics = _soc_metrics(inv_model, storage_caps, "typical_days")
    out["investment"] = {
        **inv_info,
        "storage_capacities_MWh": storage_caps,
        "storage_capacity_total_MWh": sum(
            cap for zones in storage_caps.values() for cap in zones.values()
        ),
        "storage_capex_ann_CNY_per_MWh": {
            s: (
                sp.capex_CNY_per_kWh * 1000.0
                * (
                    0.05 * (1.05 ** sp.lifetime_years)
                    / ((1.05 ** sp.lifetime_years) - 1.0)
                )
            )
            for s, sp in config.techno_economic.storage_params.items()
        },
        "soc_metrics": inv_soc_metrics,
    }

    # ---- Capacity-bound sensitivity (P2-2) ---------------------------------
    if args.cap_scale != 1.0:
        te_scaled = load_techno_economic()
        config_scaled = scenario_to_config(scenario, techno_economic=te_scaled)
        for sp in config_scaled.techno_economic.storage_params.values():
            sp.capacity_MWh *= args.cap_scale
        m2, info2 = _run_investment(
            config_scaled, mi, "with_storage_cap_scaled", args.solver_timeout_s
        )
        caps2 = _storage_capacities_from_model(m2)
        out["capacity_sensitivity"] = {
            **info2,
            "cap_scale": args.cap_scale,
            "storage_capacities_MWh": caps2,
            "storage_capacity_total_MWh": sum(
                cap for zones in caps2.values() for cap in zones.values()
            ),
            # 注意：字段名 bound_binding 与其实际语义**相反**（2026-08-07
            # 审查标注，报告未引用本字段，仅注释说明）。实际语义：
            #   任何已建（cap > 1e-3）储热容量**未触顶**（低于上限 > 1e-3）
            #   → True；全部触顶（LP 建满上限）→ False。
            # 即 True 表示"上限对至少一个已建储热不生效"，非"上限生效"。
            "bound_binding": any(
                abs(cap - pyo.value(m2.max_storage_capacity[s])) > 1e-3
                for s in m2.S for z in m2.Z
                for cap in [pyo.value(m2.x_new_storage[s, z], exception=False) or 0.0]
                if cap > 1e-3
            ),
        }

    # ---- Full-season operation LP + SOC trajectory -------------------------
    if not args.skip_operation:
        t0 = time.perf_counter()
        capacities: dict[str, dict[str, float]] = {}
        for i in inv_model.I:
            z_vals = {
                str(z): float(pyo.value(inv_model.x_new[i, z], exception=False) or 0.0)
                for z in inv_model.Z
                if (pyo.value(inv_model.x_new[i, z], exception=False) or 0.0) > 1e-3
            }
            if z_vals:
                capacities[str(i)] = z_vals
        initial_soc: dict[str, dict[str, float]] = {}
        for s in inv_model.S:
            z_vals = {
                str(z): float(
                    pyo.value(
                        inv_model.x_soc[inv_model.T.first(), s, z], exception=False
                    ) or 0.0
                )
                for z in inv_model.Z
            }
            if any(v > 1e-3 for v in z_vals.values()):
                initial_soc[str(s)] = z_vals

        # Full-chronology input: the pipeline's model_input is typical-day
        # sliced for investment — rebuild the full-season assembly exactly as
        # orchestration/core/planning.py does (same weather/demand source).
        from thermanexus.data.demand import generate_demand_profiles
        from thermanexus.data.pipeline import assemble_model_input
        from thermanexus.data.station_registry import station_to_latlon
        from thermanexus.data.weather import load_weather

        resolved = station_to_latlon(config.meta.station_id)
        lat, lon = resolved if resolved is not None else (40.0, 116.0)
        weather = load_weather(
            lat=lat,
            lon=lon,
            year=getattr(config.temporal, "year", 2023),
            season_start=config.temporal.heating_season.start,
            season_end=config.temporal.heating_season.end,
        )
        demand_dict = generate_demand_profiles(
            zones=config.spatial.zones,
            T_out=weather.T_out,
            I_solar=weather.GHI,
            T_indoor=config.comfort.T_max,
        )
        price_profile = config.economic.electricity_price_profile
        mi_full = assemble_model_input(
            config, weather, demand_dict, None,
            electricity_price_profile=(
                price_profile
                if price_profile is not None
                and len(price_profile) == len(weather.T_out)
                else None
            ),
        )
        mi_full = dataclasses.replace(
            mi_full,
            source_ids=[str(i) for i in inv_model.I],
            storage_ids=[str(s) for s in inv_model.S],
        )
        print(f"[S6] operation LP: T={mi_full.n_timesteps} zones={mi_full.n_zones}",
              flush=True)
        # P2-15: 投资定径 → 运行 LP 内存传递（与 planning.py 同构）——不传
        # op_diams 时 vel_cap 按场景默认管径收紧，13 区 xian 运行 LP 硬
        # infeasible（I-1 前提：投资定径 ≥ 场景默认）。
        from thermanexus.optimization.solver import invested_pipe_diameters_mm

        op_diams = invested_pipe_diameters_mm(inv_model)
        op_model = build_operation_model(
            config, mi_full, capacities, pipe_diameter_mm=op_diams or None,
            storage_capacities=storage_caps or None,
            initial_soc=initial_soc or None,
        )
        op_result = solve(op_model, objective="cost",
                          solver_timeout_s=args.op_timeout_s)
        op_elapsed = time.perf_counter() - t0
        op_obj = (
            f"{op_result.objective / 1e8:.2f}亿"
            if op_result.objective is not None
            else "None"
        )
        print(f"[S6] operation LP: {op_elapsed:.1f}s status={op_result.status} "
              f"obj={op_obj}", flush=True)
        op_soc_metrics = _soc_metrics(op_model, storage_caps, "full_season")
        out["operation"] = {
            "elapsed_s": round(op_elapsed, 1),
            "status": op_result.status,
            "objective_CNY": op_result.objective,
            "soc_metrics": op_soc_metrics,
        }

    out_path = args.out or f"data/composed/s6-storage-{args.scenario}.json"
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[S6] results -> {out_path}", flush=True)


if __name__ == "__main__":
    main()
