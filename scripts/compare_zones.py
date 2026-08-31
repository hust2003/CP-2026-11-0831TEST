"""single-zone vs multi-zone 投资 LP 对比实验。

对 5 个已完成多 zone compose 的城市（西安/沈阳/济南/乌海/酒泉），
分别用 ``SingleZoneBuilder``（全城 1 zone）和 ``MultiZoneBuilder``
（12 zone + pipes）构建情景，运行投资 LP，收集：

- 年化目标函数值（成本 + 碳）[CNY]
- 求解时间 [s]
- 新增容量配置 {source: {zone: MW}}
- 年排放 [tCO₂]
- LCOH [CNY/MWh]
- 可再生能源占比

用法::

    uv run python scripts/compare_zones.py                 # 5 城全跑
    uv run python scripts/compare_zones.py 西安 沈阳       # 指定城市
    uv run python scripts/compare_zones.py --csv out.csv   # 同时导出 CSV

结果写入 ``data/derived/zone_comparison.json`` + 终端打印对比表。
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

# ``scripts/`` is not a package and lives outside the import root.  Make the
# project root importable so ``from thermanexus import ...`` resolves when
# this file is executed as ``uv run python scripts/compare_zones.py``.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import numpy as np

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# reusable pipeline (mirrors orchestration/core/planning.py but operates on a
# builder class directly — no intermediate JSON round-trip needed)
# ---------------------------------------------------------------------------


def run_pipeline_for_builder(
    city: str,
    builder: type,
) -> dict[str, Any]:
    """Build + solve investment LP for *city* using *builder*.

    Returns a flat dict of comparison metrics.  Raises on solver failure
    (caller decides whether to swallow).
    """
    from thermanexus.data.weather import WeatherData, load_weather
    from thermanexus.forge.scenario_builder import (
        SingleZoneBuilder,
        MultiZoneBuilder,
        build_scenario_from_composer,
    )
    from thermanexus.data.station_registry import station_to_latlon

    t0 = time.perf_counter()

    # 1. Build scenario in memory.
    scenario = build_scenario_from_composer(city, builder=builder)
    n_zones = len(scenario.spatial.zones)
    n_pipes = len(scenario.spatial.network.pipes)

    # 2. Resolve config (WITH techno-economic catalogue so the CAPEX term
    #    is active in the investment LP — otherwise x_new has no cost and
    #    capacity explodes to its 1e9 upper bound).
    from contracts import scenario_to_config
    from contracts.scenario import load_techno_economic

    techno_economic = load_techno_economic()
    config = scenario_to_config(scenario, techno_economic=techno_economic)
    station_id = config.meta.station_id
    resolved = station_to_latlon(station_id)
    lat, lon = resolved if resolved is not None else (40.0, 116.0)

    # 3. Weather → demand → clusters → ModelInput.
    weather = load_weather(
        lat=lat, lon=lon,
        year=getattr(config.temporal, "year", 2023),
        season_start=config.temporal.heating_season.start,
        season_end=config.temporal.heating_season.end,
    )

    from thermanexus.data.demand import generate_demand_profiles

    demand_dict = generate_demand_profiles(
        zones=config.spatial.zones,
        T_out=weather.T_out,
        I_solar=weather.GHI,
        T_indoor=config.comfort.T_max,
    )

    from thermanexus.data.clustering import select_typical_days
    from thermanexus.data.pipeline import assemble_model_input

    n_timesteps = len(weather.T_out)
    n_days = n_timesteps // 24
    demand_2d = np.zeros((n_days, 24 * n_zones))
    for d in range(n_days):
        for z_idx, z in enumerate(config.spatial.zones):
            for h in range(24):
                t = d * 24 + h
                demand_2d[d, z_idx * 24 + h] = demand_dict.get((t, z.id), 0.0)

    n_clusters = getattr(config.temporal, "n_typical_days", 12)
    cluster_result = select_typical_days(demand_2d, n_clusters)
    medoid_indices, weights = cluster_result

    # Slice demand + weather to typical days.
    typical_timesteps: list[int] = []
    typical_demand: dict[tuple[int, str], float] = {}
    for day_idx in medoid_indices:
        for h in range(24):
            old_t = day_idx * 24 + h
            new_t = len(typical_timesteps)
            typical_timesteps.append(old_t)
            for z in config.spatial.zones:
                typical_demand[(new_t, z.id)] = demand_dict.get((old_t, z.id), 0.0)

    idx = np.array(typical_timesteps)
    typical_weather = WeatherData(
        timestamps=[weather.timestamps[t] for t in typical_timesteps],
        T_out=weather.T_out[idx],
        GHI=weather.GHI[idx],
        DNI=None,
        DHI=None,
        relative_humidity=weather.relative_humidity[idx],
        wind_speed=weather.wind_speed[idx],
        ground_temp=weather.ground_temp[idx],
    )

    model_input = assemble_model_input(
        config, typical_weather, typical_demand, cluster_result,
    )

    # 4. Build + solve investment LP.
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.solver import solve
    import pyomo.environ as pyo

    inv_model = build_investment_model(config, model_input)
    inv_result = solve(inv_model)

    if inv_result.status not in ("ok", "optimal"):
        raise RuntimeError(
            f"{city} [{builder.__name__}] solver status={inv_result.status} "
            f"slack={inv_result.slack_report}"
        )

    # 5. Extract capacities.
    capacities: dict[str, dict[str, float]] = {}
    total_capacity_mw = 0.0
    for i in inv_model.I:
        for z in inv_model.Z:
            val = pyo.value(inv_model.x_new[i, z])
            if val is not None and val > 1e-6:
                capacities.setdefault(str(i), {})[str(z)] = float(val)
                total_capacity_mw += float(val)

    # 6. Emissions + LCOH from dispatch.
    dispatch: dict[str, dict[str, list[float]]] = {}
    for i in inv_model.I:
        src_disp: dict[str, list[float]] = {}
        for z in inv_model.Z:
            ts_vals = [
                float(pyo.value(inv_model.x_out[t, i, z]) or 0.0)
                for t in inv_model.T
            ]
            if any(abs(v) > 1e-6 for v in ts_vals):
                src_disp[str(z)] = ts_vals
        if src_disp:
            dispatch[str(i)] = src_disp

    # -- 派生指标 ----------------------------------------------------------
    # 典型日调度 → 全年量:按 cluster_weights × season_days 缩放(objectives
    # 同一口径;emission_expr 已由 build_cost_objective attach 并含缩放)。
    from thermanexus.optimization.objectives import _operating_scale
    from thermanexus.optimization.pareto import _detect_renewable_source_ids

    scale = _operating_scale(inv_model, config)
    scale_t = {
        t: (scale[idx] if scale is not None else 1.0)
        for idx, t in enumerate(inv_model.T)
    }
    total_heat_mwh = sum(
        pyo.value(inv_model.x_out[t, i, z]) * scale_t[t]
        for t in inv_model.T for i in inv_model.I for z in inv_model.Z
    )

    # 排放:Σ x_out × emission_factor / efficiency × 季节缩放(objectives
    # _emission_rule 同口径;cost 求解不 attach emission_expr,手算)。
    emissions = sum(
        scale_t[t]
        * pyo.value(inv_model.emission_factor[i])
        / pyo.value(inv_model.efficiency[i])
        * pyo.value(inv_model.x_out[t, i, z])
        for t in inv_model.T for i in inv_model.I for z in inv_model.Z
    )

    renewable_ids = _detect_renewable_source_ids(config)
    renewable_cap = sum(
        pyo.value(inv_model.x_new[i, z])
        for i in renewable_ids if i in inv_model.I for z in inv_model.Z
    )
    ren_share = (
        renewable_cap / total_capacity_mw if total_capacity_mw > 0.0 else 0.0
    )

    # 可靠性 = 峰值容量覆盖率:peak demand / 装机容量(≤1 即满足峰值)。
    peak_demand_mw = max(
        sum(model_input.demand[ti, zi] for zi, _ in enumerate(model_input.zone_ids))
        for ti in range(len(model_input.timesteps))
    )
    reliability = (
        peak_demand_mw / total_capacity_mw if total_capacity_mw > 0.0 else 0.0
    )

    lcoh: float | None = None
    if total_heat_mwh > 0.0 and inv_result.objective is not None:
        lcoh = inv_result.objective / total_heat_mwh

    wall_time = time.perf_counter() - t0
    return {
        "city": city,
        "builder": builder.__name__,
        "n_zones": n_zones,
        "n_pipes": n_pipes,
        "status": inv_result.status,
        "objective_cny": inv_result.objective,
        "solver_time_s": inv_result.solver_time_s,
        "wall_time_s": round(wall_time, 2),
        "total_capacity_mw": round(total_capacity_mw, 3),
        "capacities": capacities,
        "total_emission_tco2": emissions,
        "lcoh_cny_per_mwh": lcoh,
        "renewable_share": ren_share,
        "reliability": round(reliability, 4),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

DEFAULT_CITIES = ["西安", "沈阳", "济南", "乌海", "酒泉"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "city", nargs="*", default=None,
        help="城市名（默认 5 城全跑）",
    )
    parser.add_argument("--csv", default=None, help="CSV 输出路径")
    args = parser.parse_args()

    cities = args.city if args.city else DEFAULT_CITIES

    from thermanexus.forge.scenario_builder import (
        SingleZoneBuilder,
        MultiZoneBuilder,
    )

    rows: list[dict[str, Any]] = []
    for city in cities:
        for builder in (SingleZoneBuilder, MultiZoneBuilder):
            label = f"{city}/{builder.__name__}"
            logger.info("=== %s ===", label)
            try:
                res = run_pipeline_for_builder(city, builder)
            except Exception as exc:
                logger.error("FAILED %s: %s", label, exc)
                rows.append({
                    "city": city, "builder": builder.__name__,
                    "status": "ERROR", "error": str(exc),
                })
                continue
            logger.info(
                "  obj=%.2f CNY  solver=%.2fs  wall=%.2fs  "
                "cap=%.2f MW  emit=%s  lcoh=%s  ren=%s",
                res["objective_cny"], res["solver_time_s"], res["wall_time_s"],
                res["total_capacity_mw"],
                res["total_emission_tco2"], res["lcoh_cny_per_mwh"],
                res["renewable_share"],
            )
            rows.append(res)

    # --- Persist JSON ------------------------------------------------------
    out_dir = Path("data/derived")
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "zone_comparison.json"
    json_path.write_text(
        json.dumps(rows, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    logger.info("Wrote %s", json_path)

    # --- Optional CSV ------------------------------------------------------
    if args.csv:
        _write_csv(rows, args.csv)

    # --- Pretty comparison table -------------------------------------------
    _print_table(rows)


def _write_csv(rows: list[dict[str, Any]], path: str) -> None:
    """Write a flat CSV for the per-city summary."""
    import csv

    fields = [
        "city", "builder", "n_zones", "n_pipes", "status",
        "objective_cny", "solver_time_s", "wall_time_s",
        "total_capacity_mw", "total_emission_tco2",
        "lcoh_cny_per_mwh", "renewable_share", "reliability",
    ]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    logger.info("Wrote CSV %s", path)


def _print_table(rows: list[dict[str, Any]]) -> None:
    """Print a human-readable single vs multi diff table."""
    by_city: dict[str, dict[str, dict[str, Any]]] = {}
    for r in rows:
        by_city.setdefault(r["city"], {})[r["builder"]] = r

    print("\n" + "=" * 112)
    print(f"{'城市':<6} | {'方案':<18} {'zone':>4} {'pipe':>4} | "
          f"{'目标(万元)':>10} {'求解(s)':>8} {'墙钟(s)':>8} | "
          f"{'容量(MW)':>9} {'排放(tCO2)':>10} {'LCOH':>7} {'可再生':>6}")
    print("-" * 112)

    diffs: list[tuple[str, float, float, float]] = []  # city, single, multi, pct
    for city in by_city:
        variants = by_city[city]
        single = variants.get("SingleZoneBuilder")
        multi = variants.get("MultiZoneBuilder")
        for label, res in (("single", single), ("multi", multi)):
            if res is None:
                continue
            obj_wan = (res["objective_cny"] or 0.0) / 1e4
            emit_str = (
                f"{res['total_emission_tco2']:.1f}"
                if res["total_emission_tco2"] is not None else "n/a"
            )
            lcoh_str = (
                f"{res['lcoh_cny_per_mwh']:.1f}"
                if res["lcoh_cny_per_mwh"] is not None else "n/a"
            )
            ren_str = (
                f"{res['renewable_share'] * 100:.1f}%"
                if res["renewable_share"] is not None else "n/a"
            )
            print(
                f"{city:<6} | {label:<18} {res['n_zones']:>4} {res['n_pipes']:>4} | "
                f"{obj_wan:>10.2f} {res['solver_time_s']:>8.2f} "
                f"{res['wall_time_s']:>8.2f} | "
                f"{res['total_capacity_mw']:>9.2f} {emit_str:>10} "
                f"{lcoh_str:>7} {ren_str:>6}"
            )
        if (
            single and multi
            and single.get("objective_cny")
            and multi.get("objective_cny")
        ):
            s, m = single["objective_cny"], multi["objective_cny"]
            pct = (m - s) / s * 100 if s else 0.0
            diffs.append((city, s / 1e4, m / 1e4, pct))
        print("-" * 112)

    if diffs:
        print(f"\n{'城市':<6} | {'single(万元)':>12} {'multi(万元)':>12} {'差值':>10}")
        print("-" * 50)
        for city, s, m, pct in diffs:
            sign = "+" if pct >= 0 else ""
            print(f"{city:<6} | {s:>12.2f} {m:>12.2f} {sign}{pct:>8.2f}%")
        avg = sum(d[3] for d in diffs) / len(diffs)
        print("-" * 50)
        print(f"{'平均':<6} | {'':>12} {'':>12} {avg:>+8.2f}%")
    print("=" * 112 + "\n")


if __name__ == "__main__":
    main()
