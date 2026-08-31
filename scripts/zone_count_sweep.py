"""Zone-count sweep experiment: compose a city at multiple ``max_zones``
caps, run single- and multi-zone investment LP at each cap, and report the
objective / solve-time / capacity trajectory so you can see where the
answer plateaus.

Usage::

    # Sweep 西安 across 7 caps (default).  Each cap composes to a
    # cap-tagged directory so runs never clobber each other.
    uv run python scripts/zone_count_sweep.py --city 西安

    # Customise the caps and force re-compose.
    uv run python scripts/zone_count_sweep.py --city 西安 \\
        --caps 4,8,12,16,20,30,40 --force

    # Skip compose (re-use existing cap dirs) — only re-run the LPs.
    uv run python scripts/zone_count_sweep.py --city 西安 --skip-compose

Results are written to ``data/derived/zone_sweep/{city}/sweep.json`` and
pretty-printed as a plateau table.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

# ``scripts/`` is not a package — make the project root importable.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DEFAULT_CAPS = [4, 8, 12, 16, 20, 30, 40]


# ---------------------------------------------------------------------------
# LP pipeline (shared with compare_zones.py — single source of truth)
# ---------------------------------------------------------------------------


def run_investment_lp(
    city: str,
    builder: type,
    city_dir: Path,
) -> dict[str, Any]:
    """Build + solve investment LP for *city* using *builder*.

    ``city_dir`` points at the composer output (gpkg + meta.json) — lets the
    sweep read cap-tagged directories instead of the canonical location.
    """
    import numpy as np
    import pyomo.environ as pyo

    from thermanexus.data.clustering import select_typical_days
    from thermanexus.data.demand import generate_demand_profiles
    from thermanexus.data.pipeline import assemble_model_input
    from thermanexus.data.station_registry import station_to_latlon
    from thermanexus.data.weather import WeatherData, load_weather
    from thermanexus.forge.scenario_builder import (
        _load_matrices,
        _load_meta,
        _load_pipe_candidates,
        _load_scenario_defaults,
    )
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.solver import solve

    t0 = time.perf_counter()

    gpkg_path = city_dir / f"{city}.gpkg"
    meta_path = city_dir / f"{city}_meta.json"
    defaults = _load_scenario_defaults()
    buildings = _load_matrices(city_dir)
    meta = _load_meta(meta_path)
    # 无 diameter_mm 列的候选为待定径（占位 0.0）——选径在 builder 层
    # （MultiZoneBuilder._build_pipes 按设计负荷选径，backlog #4）。
    pipe_candidates = _load_pipe_candidates(gpkg_path)
    scenario = builder(defaults=defaults).build(
        city=city, buildings=buildings, meta=meta, pipe_candidates=pipe_candidates,
    )
    n_zones = len(scenario.spatial.zones)
    n_pipes = len(scenario.spatial.network.pipes)

    from contracts import scenario_to_config
    from contracts.scenario import load_techno_economic

    config = scenario_to_config(scenario, techno_economic=load_techno_economic())
    lat, lon = station_to_latlon(config.meta.station_id) or (40.0, 116.0)

    weather = load_weather(
        lat=lat, lon=lon,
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
    medoid_indices, _ = cluster_result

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
        DNI=None, DHI=None,
        relative_humidity=weather.relative_humidity[idx],
        wind_speed=weather.wind_speed[idx],
        ground_temp=weather.ground_temp[idx],
    )
    model_input = assemble_model_input(
        config, typical_weather, typical_demand, cluster_result,
    )

    inv_model = build_investment_model(config, model_input)
    inv_result = solve(inv_model)

    if inv_result.status not in ("ok", "optimal"):
        raise RuntimeError(
            f"{city} [{builder.__name__}] status={inv_result.status} "
            f"slack={inv_result.slack_report}"
        )

    total_capacity_mw = 0.0
    for i in inv_model.I:
        for z in inv_model.Z:
            val = pyo.value(inv_model.x_new[i, z])
            if val is not None and val > 1e-6:
                total_capacity_mw += float(val)

    return {
        "builder": builder.__name__,
        "n_zones": n_zones,
        "n_pipes": n_pipes,
        "status": inv_result.status,
        "objective_cny": inv_result.objective,
        "solver_time_s": inv_result.solver_time_s,
        "wall_time_s": round(time.perf_counter() - t0, 2),
        "total_capacity_mw": round(total_capacity_mw, 3),
    }


# ---------------------------------------------------------------------------
# Sweep orchestration
# ---------------------------------------------------------------------------


def compose_city_at_cap(
    city: str,
    cap: int,
    out_dir: Path,
    *,
    force: bool = False,
) -> Path:
    """Compose *city* with ``--max-zones {cap}`` into ``out_dir/cap_{cap}/``.

    Returns the cap-tagged directory.  Skips if already composed (unless
    *force*).
    """
    from composer.pipeline import compose_city

    cap_dir = out_dir / f"cap_{cap}"
    cap_dir.mkdir(parents=True, exist_ok=True)
    if not force:
        gpkg = cap_dir / f"{city}.gpkg"
        meta = cap_dir / f"{city}_meta.json"
        if gpkg.exists() and meta.exists():
            logger.info("cap=%d already composed at %s — skip", cap, cap_dir)
            return cap_dir

    logger.info("=== composing %s with max_zones=%d → %s ===", city, cap, cap_dir)
    warnings = compose_city(
        city,
        force=True,
        out_dir=cap_dir,
        max_zones=cap,
    )
    if warnings:
        for w in warnings:
            logger.warning("  ⚠ %s", w)
    return cap_dir


def sweep_city(
    city: str,
    caps: list[int],
    *,
    force: bool = False,
    skip_compose: bool = False,
) -> dict[str, Any]:
    """Run the full sweep for one city across *caps*."""
    from thermanexus.forge.scenario_builder import (
        MultiZoneBuilder,
        SingleZoneBuilder,
    )

    out_dir = Path("data/derived/zone_sweep") / city
    rows: list[dict[str, Any]] = []

    for cap in caps:
        logger.info("=" * 60)
        logger.info("cap=%d  %s", cap, city)
        try:
            if skip_compose:
                cap_dir = out_dir / f"cap_{cap}"
                if not cap_dir.exists():
                    raise FileNotFoundError(
                        f"cap={cap} not composed at {cap_dir} — "
                        "drop --skip-compose to build it"
                    )
            else:
                cap_dir = compose_city_at_cap(city, cap, out_dir, force=force)

            result: dict[str, Any] = {"city": city, "cap": cap}
            for builder in (SingleZoneBuilder, MultiZoneBuilder):
                lp = run_investment_lp(city, builder, cap_dir)
                prefix = "single" if builder is SingleZoneBuilder else "multi"
                result[f"{prefix}_objective"] = lp["objective_cny"]
                result[f"{prefix}_solver_time_s"] = lp["solver_time_s"]
                result[f"{prefix}_wall_time_s"] = lp["wall_time_s"]
                result[f"{prefix}_capacity_mw"] = lp["total_capacity_mw"]
                if builder is MultiZoneBuilder:
                    result["n_zones"] = lp["n_zones"]
                    result["n_pipes"] = lp["n_pipes"]

            # gap = (multi - single) / single
            s, m = result["single_objective"], result["multi_objective"]
            result["gap_pct"] = round((m - s) / s * 100, 4) if s else 0.0
            rows.append(result)
            logger.info(
                "  cap=%d  zones=%d  single=%.3e  multi=%.3e  gap=%+.4f%%",
                cap, result.get("n_zones", 1),
                result["single_objective"], result["multi_objective"],
                result["gap_pct"],
            )
        except Exception as exc:
            logger.error("FAILED cap=%d: %s", cap, exc)
            rows.append({"city": city, "cap": cap, "status": "ERROR", "error": str(exc)})

    return {
        "city": city,
        "caps": caps,
        "rows": rows,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _write_json(data: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    logger.info("Wrote %s", path)


def _print_table(data: dict[str, Any]) -> None:
    rows = data["rows"]
    print("\n" + "=" * 120)
    print(f"Zone-count sweep — {data['city']}")
    print("-" * 120)
    print(
        f"{'cap':>4} | {'zones':>5} {'pipes':>5} | "
        f"{'single obj':>14} {'multi obj':>14} {'gap%':>8} | "
        f"{'single t(s)':>11} {'multi t(s)':>11} | "
        f"{'capacity(MW)':>12}"
    )
    print("-" * 120)
    prev_obj: float | None = None
    for r in rows:
        if r.get("status") == "ERROR":
            print(f"{r['cap']:>4} | ERROR  {r.get('error', '')[:80]}")
            continue
        marker = ""
        if prev_obj is not None and r["multi_objective"] == prev_obj:
            marker = "  ← plateau"
        elif prev_obj is not None and r["multi_objective"] != prev_obj:
            marker = "  ← changed"
        print(
            f"{r['cap']:>4} | {r.get('n_zones', 1):>5} {r.get('n_pipes', 0):>5} | "
            f"{r['single_objective']:>14.3e} {r['multi_objective']:>14.3e} "
            f"{r['gap_pct']:>+8.4f} | "
            f"{r['single_solver_time_s']:>11.2f} {r['multi_solver_time_s']:>11.2f} | "
            f"{r['multi_capacity_mw']:>12.1f}{marker}"
        )
        prev_obj = r["multi_objective"]
    print("=" * 120 + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", default="西安", help="城市名（默认 西安）")
    parser.add_argument(
        "--caps", default=",".join(str(c) for c in DEFAULT_CAPS),
        help="逗号分隔的 max_zones 列表（默认 4,8,12,16,20,30,40）",
    )
    parser.add_argument(
        "--force", action="store_true",
        help="强制重跑 compose（默认跳过已产出）",
    )
    parser.add_argument(
        "--skip-compose", action="store_true",
        help="跳过 compose，只跑 LP（复用已有 cap 产出）",
    )
    args = parser.parse_args()

    caps = sorted({int(c.strip()) for c in args.caps.split(",") if c.strip()})
    data = sweep_city(
        args.city, caps, force=args.force, skip_compose=args.skip_compose,
    )
    _write_json(data, Path("data/derived/zone_sweep") / args.city / "sweep.json")
    _print_table(data)


if __name__ == "__main__":
    main()
