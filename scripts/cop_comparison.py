"""恒定 COP vs 变 COP (SOS2) 运行成本差异量化。

Verhelst 2012 指出：用恒定 COP 建模热泵会导致 7–16% 额外运行成本，
因实际 COP 随环境温度变化。本脚本量化该偏差：

1. 用当前 LP（恒定 η=0.85 对所有热源）求解投资 LP → 容量配置
2. 固定容量，运行工况 LP → 逐时调度 x_out[t,i,z]
3. 对热泵出力，分别用恒定 COP 和物理变 COP 重算运行成本：
   - 恒定 COP 成本：Σ x_out × price / η_const
   - 变 COP 成本：  Σ x_out × price / COP(T_ambient[t], T_supply)
4. 偏差 = (变 COP 成本 − 恒定 COP 成本) / 恒定 COP 成本 × 100%

用法::

    uv run python scripts/cop_comparison.py                 # 默认 5 城
    uv run python scripts/cop_comparison.py 西安 沈阳       # 指定城市

结果写入 ``data/derived/cop_comparison.json`` + 终端打印对比表。
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import numpy as np
import pyomo.environ as pyo

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

# 热泵技术标识 —— 这些热源在 physics/heat_source.py 中有变 COP 曲线
_HEAT_PUMP_SOURCES = {"air_source_hp", "water_source_hp", "ground_source_hp"}
# LP 对所有热源使用的恒定效率
_CONST_EFFICIENCY = 0.85


def _is_heat_pump(source_id: str) -> bool:
    """Return True if *source_id* is a heat pump with variable COP."""
    return source_id in _HEAT_PUMP_SOURCES


def _variable_cop(
    source_id: str,
    T_ambient: float,
    T_supply: float,
) -> float:
    """Compute physics-based COP for a heat pump at given conditions.

    Mirrors the COP models in ``thermanexus.physics.heat_source``:
    - air_source_hp: 1D PWL COP(T_ambient) with Carnot supply correction
    - water_source_hp: 1D PWL COP(T_source ≈ ambient)
    - ground_source_hp: Staffell 2012 quadratic COP(ΔT)

    Returns the LP's constant efficiency for non-heat-pump sources.
    """
    from thermanexus.physics.heat_source import (
        AirSourceHP,
        GroundSourceHP,
        WaterSourceHP,
    )

    if source_id == "air_source_hp":
        hp = AirSourceHP(name=source_id)
        return hp.efficiency(T_ambient=T_ambient, T_supply=T_supply)
    if source_id == "water_source_hp":
        hp = WaterSourceHP(name=source_id)
        return hp.efficiency(T_ambient=T_ambient, T_supply=T_supply)
    if source_id == "ground_source_hp":
        hp = GroundSourceHP(name=source_id)
        return hp.efficiency(T_ambient=T_ambient, T_supply=T_supply)
    return _CONST_EFFICIENCY


_FOSSIL_SOURCES = {"coal_chp", "gas_boiler", "biomass_boiler", "electric_boiler"}


def _apply_fossil_cap(config: Any, cap_mw: float) -> None:
    """Cap fossil-fuel source capacity so the LP invests in heat pumps.

    Sets ``max_capacity_mw`` override on each fossil technology in the
    scenario config.  The investment LP reads this override as the primary
    upper bound on ``x_new`` (see ``investment.py``).
    """
    tech_cfg = config.technologies
    for sid, override in tech_cfg.sources.items():
        if sid in _FOSSIL_SOURCES:
            override.overrides["max_capacity_mw"] = cap_mw


def run_cop_comparison(
    city: str,
    *,
    force_heat_pump: bool = False,
    fossil_cap_mw: float = 50.0,
) -> dict[str, Any]:
    """Run constant-vs-variable COP comparison for one city.

    Parameters
    ----------
    force_heat_pump : bool
        If True, cap fossil-fuel sources at *fossil_cap_mw* so the LP is
        forced to invest in heat pumps.  Needed because the LP's constant
        η=0.85 makes heat pumps appear uneconomical (gas wins), so the
        COP bias would otherwise be vacuous (zero heat pump dispatch).
    fossil_cap_mw : float
        Per-zone capacity cap for fossil sources when *force_heat_pump*.
    """
    from thermanexus.data.weather import WeatherData, load_weather
    from thermanexus.forge.scenario_builder import (
        SingleZoneBuilder,
        build_scenario_from_composer,
    )
    from thermanexus.data.station_registry import station_to_latlon
    from contracts import scenario_to_config
    from contracts.scenario import load_techno_economic
    from thermanexus.data.demand import generate_demand_profiles
    from thermanexus.data.clustering import select_typical_days
    from thermanexus.data.pipeline import assemble_model_input
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.operation import build_operation_model
    from thermanexus.optimization.solver import solve

    t0 = time.perf_counter()

    # 1. Build scenario (single-zone).
    scenario = build_scenario_from_composer(city, builder=SingleZoneBuilder)
    techno_economic = load_techno_economic()
    config = scenario_to_config(scenario, techno_economic=techno_economic)
    station_id = config.meta.station_id
    resolved = station_to_latlon(station_id)
    lat, lon = resolved if resolved is not None else (40.0, 116.0)
    T_supply = config.network_params.supply_temp_C

    # When forcing heat pumps, cap fossil sources so the LP must invest in
    # heat pumps to meet demand.
    if force_heat_pump:
        _apply_fossil_cap(config, fossil_cap_mw)

    # 2. Weather → demand → clusters → ModelInput.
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
    n_zones = len(config.spatial.zones)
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

    # 3. Investment LP → capacities.
    inv_model = build_investment_model(config, model_input)
    inv_result = solve(inv_model)
    if inv_result.status not in ("ok", "optimal"):
        raise RuntimeError(f"{city} investment LP status={inv_result.status}")

    capacities: dict[str, dict[str, float]] = {}
    for i in inv_model.I:
        for z in inv_model.Z:
            val = pyo.value(inv_model.x_new[i, z])
            if val is not None and val > 1e-6:
                capacities.setdefault(str(i), {})[str(z)] = float(val)

    # 4. Operation LP → hourly dispatch.
    op_model = build_operation_model(config, model_input, capacities)
    op_result = solve(op_model)
    if op_result.status not in ("ok", "optimal"):
        raise RuntimeError(f"{city} operation LP status={op_result.status}")

    # 5. Compute the realistic constant-COP baseline.
    #    The LP's η=0.85 is physically wrong for heat pumps (real COP is
    #    2–4.5).  To isolate the Verhelst effect (constant vs variable COP
    #    at a *realistic* baseline), we compute the average variable COP
    #    across all timesteps and use THAT as the constant baseline.
    T_ambient_arr = model_input.T_ambient
    price_arr = model_input.electricity_price
    cop_samples: list[float] = []
    for t in op_model.T:
        t_idx = model_input.timesteps[t] if t < len(model_input.timesteps) else t
        T_amb = float(T_ambient_arr[t_idx] if t_idx < len(T_ambient_arr) else 0.0)
        for i in op_model.I:
            if _is_heat_pump(str(i)):
                cop_samples.append(_variable_cop(str(i), T_amb, T_supply))
    avg_cop = float(np.mean(cop_samples)) if cop_samples else _CONST_EFFICIENCY

    # 6. Re-evaluate operating cost: constant COP vs variable COP.
    #    For each heat pump source and timestep, compute the electricity
    #    cost using (a) the average constant COP and (b) the physics-based
    #    COP at the ambient temperature of that timestep.  Holding dispatch
    #    fixed isolates the COP-variation effect (Verhelst 2012).
    const_cost = 0.0
    var_cost = 0.0
    raw_lp_cost = 0.0  # cost at the LP's η=0.85 (shows modeling bug)
    hp_heat_mwh = 0.0
    n_hp_timesteps = 0

    for t in op_model.T:
        t_idx = model_input.timesteps[t] if t < len(model_input.timesteps) else t
        T_amb = float(T_ambient_arr[t_idx] if t_idx < len(T_ambient_arr) else 0.0)
        price = float(price_arr[t_idx] if t_idx < len(price_arr) else 0.0)
        for i in op_model.I:
            if not _is_heat_pump(str(i)):
                continue
            x = pyo.value(op_model.x_out[t, i, list(op_model.Z)[0]]) or 0.0
            if x <= 1e-9:
                continue
            # Realistic constant-COP cost (average COP)
            const_cost += (price / avg_cop) * x
            # True variable-COP cost
            cop = _variable_cop(str(i), T_amb, T_supply)
            var_cost += (price / cop) * x
            # LP's η=0.85 cost (shows the modeling error magnitude)
            raw_lp_cost += (price / _CONST_EFFICIENCY) * x
            hp_heat_mwh += x
            n_hp_timesteps += 1

    # 7. Compute penalties.
    penalty_pct = None
    raw_bias_pct = None
    if const_cost > 1e-6:
        penalty_pct = (var_cost - const_cost) / const_cost * 100.0
    if raw_lp_cost > 1e-6:
        raw_bias_pct = (raw_lp_cost - var_cost) / var_cost * 100.0

    wall_time = time.perf_counter() - t0
    return {
        "city": city,
        "status": op_result.status,
        "total_cost_cny": op_result.objective,
        "avg_cop_baseline": round(avg_cop, 3),
        "const_cop_cost_cny": round(const_cost, 2),
        "var_cop_cost_cny": round(var_cost, 2),
        "raw_lp_eta_cost_cny": round(raw_lp_cost, 2),
        "penalty_pct": round(penalty_pct, 2) if penalty_pct is not None else None,
        "raw_eta_bias_pct": round(raw_bias_pct, 2) if raw_bias_pct is not None else None,
        "hp_heat_mwh": round(hp_heat_mwh, 2),
        "n_hp_timesteps": n_hp_timesteps,
        "hp_sources": [
            i for i in model_input.source_ids if _is_heat_pump(i)
        ],
        "wall_time_s": round(wall_time, 2),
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
    parser.add_argument(
        "--force-heat-pump", action="store_true",
        help="限制化石热源容量，强制 LP 投资热泵（否则恒定 η=0.85"
        "下热泵不经济，COP 偏差为零）",
    )
    parser.add_argument(
        "--fossil-cap", type=float, default=50.0,
        help="强制热泵模式下化石热源容量上限 [MW]（默认 50）",
    )
    args = parser.parse_args()

    cities = args.city if args.city else DEFAULT_CITIES

    rows: list[dict[str, Any]] = []
    for city in cities:
        logger.info("=== %s ===", city)
        try:
            res = run_cop_comparison(
                city,
                force_heat_pump=args.force_heat_pump,
                fossil_cap_mw=args.fossil_cap,
            )
        except Exception as exc:
            logger.error("FAILED %s: %s", city, exc)
            rows.append({"city": city, "status": "ERROR", "error": str(exc)})
            continue
        logger.info(
            "  const=%.2f  var=%.2f  penalty=%s%%  hp_heat=%.1f MWh  wall=%.2fs",
            res["const_cop_cost_cny"], res["var_cop_cost_cny"],
            res["penalty_pct"], res["hp_heat_mwh"], res["wall_time_s"],
        )
        rows.append(res)

    # --- Persist JSON ------------------------------------------------------
    out_dir = Path("data/derived")
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "cop_comparison.json"
    json_path.write_text(
        json.dumps(rows, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    logger.info("Wrote %s", json_path)

    # --- Pretty table ------------------------------------------------------
    _print_table(rows)


def _print_table(rows: list[dict[str, Any]]) -> None:
    """Print a human-readable COP comparison table."""
    print("\n" + "=" * 110)
    print(f"{'城市':<6} | {'平均COP':>7} {'恒定COP(万元)':>13} {'变COP(万元)':>12} "
          f"{'偏差':>8} {'η=0.85偏差':>10} {'热泵(MWh)':>10}")
    print("-" * 110)

    penalties: list[float] = []
    for r in rows:
        if r.get("status") == "ERROR":
            print(f"{r['city']:<6} | ERROR: {r.get('error', '')[:50]}")
            continue
        const_wan = r["const_cop_cost_cny"] / 1e4
        var_wan = r["var_cop_cost_cny"] / 1e4
        pen_str = f"{r['penalty_pct']:+.1f}%" if r["penalty_pct"] is not None else "n/a"
        raw_str = (
            f"{r['raw_eta_bias_pct']:+.1f}%"
            if r["raw_eta_bias_pct"] is not None else "n/a"
        )
        print(
            f"{r['city']:<6} | {r['avg_cop_baseline']:>7.2f} "
            f"{const_wan:>13.2f} {var_wan:>12.2f} "
            f"{pen_str:>8} {raw_str:>10} {r['hp_heat_mwh']:>10.1f}"
        )
        if r["penalty_pct"] is not None:
            penalties.append(r["penalty_pct"])

    if penalties:
        avg = sum(penalties) / len(penalties)
        print("-" * 110)
        print(f"{'平均':<6} | {'':>7} {'':>13} {'':>12} {avg:>+7.1f}%")
        print(f"\n偏差 = (变COP成本 − 恒定COP成本) / 恒定COP成本")
        print(f"η=0.85偏差 = (LP的η=0.85成本 − 变COP成本) / 变COP成本")
        print(f"Verhelst 2012 预期偏差范围: +7% ~ +16%")
    print("=" * 110 + "\n")


if __name__ == "__main__":
    main()
