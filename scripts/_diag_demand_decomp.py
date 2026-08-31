#!/usr/bin/env python3
"""阶段 0 诊断：峰值制冷小时需求构成分解（围护/通风/太阳/内热）。

复刻 orchestration/core/assemble.py 的 cooling 装配路径（generate_annual_demand
同参），在峰值制冷周内需求最大小时，按 archetype（commercial/southern_commercial/
industrial）× 分量拆解 W/m² 制冷面积。分解按 zone 应用 building_stats 聚合
覆盖（ACH/SHGC/几何/内热，2026-08-15 b1 + 收官——与 demand.py 冷却分支同
helper 同语义），保证分解与 demand_dict 对账一致。只读，零库改动。

用法: uv run python scripts/_diag_demand_decomp.py [scenario_id]
"""

from __future__ import annotations

import json
import sys

import numpy as np

from contracts import ScenarioModel, scenario_to_config
from thermanexus.data.demand import generate_annual_demand
from thermanexus.data.paths import scenario_path
from thermanexus.data.station_registry import station_to_latlon
from thermanexus.data.weather import (
    cooling_hour_mask,
    load_weather,
    orientation_irradiance,
)
from thermanexus.physics.building import ARCHETYPES, RHO_CP, Building1R1C

SCENARIO_ID = sys.argv[1] if len(sys.argv) > 1 else "wuhan-001"
WINDOW_HOURS = 168


def main() -> None:
    path = scenario_path(SCENARIO_ID)
    scenario = ScenarioModel.model_validate(json.loads(path.read_text(encoding="utf-8")))
    config = scenario_to_config(scenario, None)
    _opt_cfg = getattr(config, "optimization", None)

    station_id = config.meta.station_id
    resolved = station_to_latlon(station_id)
    lat, lon = resolved if resolved else (40.0, 116.0)
    weather = load_weather(
        lat=lat,
        lon=lon,
        year=getattr(config.temporal, "year", 2023),
        season_start=config.temporal.heating_season.start,
        season_end=config.temporal.heating_season.end,
        full_year=True,
    )
    cop = float(getattr(_opt_cfg, "absorption_cop", 1.0))
    t_set = float(getattr(_opt_cfg, "cooling_setpoint_c", 26.0))
    print(f"scenario={SCENARIO_ID} station={station_id} lat={lat:.1f} lon={lon:.1f}")
    print(f"cooling_setpoint_c={t_set} absorption_cop={cop} n_zones={len(config.spatial.zones)}")

    demand_dict = generate_annual_demand(
        zones=config.spatial.zones,
        T_out=weather.T_out,
        I_solar=weather.GHI,
        I_solar_ori=orientation_irradiance(weather, lat),
        T_indoor=config.comfort.T_max,
        season_start=config.temporal.heating_season.start,
        season_end=config.temporal.heating_season.end,
        timestamps=weather.timestamps,
        cooling_setpoint_c=t_set,
        absorption_cop=cop,
        southern_setback=config.comfort.southern_setback,
        # 2026-08-15 制冷闭环 b1：zone 聚合 ACH/SHGC（同 assemble 路径）
        building_stats=config.building_stats,
    )

    # ---- 制冷掩码 + 峰值制冷周起点（复刻 assemble._cooling_window_start）----
    mask = cooling_hour_mask(
        weather.timestamps,
        config.temporal.heating_season.start,
        config.temporal.heating_season.end,
        len(weather.T_out),
    )
    n_full = len(weather.T_out)
    zone_ids = [z.id for z in config.spatial.zones]
    demand_mat = np.zeros((n_full, len(zone_ids)))
    for (t, zid), v in demand_dict.items():
        demand_mat[t, zone_ids.index(zid)] = v
    total = demand_mat.sum(axis=1)

    cool_hours = np.flatnonzero(mask > 0)
    n_capped = min(WINDOW_HOURS, n_full)
    best_start, best_load = -1, -1.0
    for s in cool_hours:
        if s + n_capped - 1 > cool_hours[-1]:
            break
        load = float(total[s : s + n_capped].sum())
        if load > best_load:
            best_load, best_start = load, s
    win = slice(best_start, best_start + n_capped)
    peak_t = int(win.start + np.argmax(total[win]))
    print(
        f"冷却段: {cool_hours[0]}..{cool_hours[-1]} (n={len(cool_hours)})"
        f" 峰值周起点={best_start} 峰值小时 t={peak_t}"
        f" 峰值需求={total[peak_t]/1e3:.2f} GW"
    )
    t_out, ghi = float(weather.T_out[peak_t]), float(weather.GHI[peak_t])
    print(f"峰值小时天气: T_out={t_out:.1f} °C, GHI={ghi:.0f} W/m², ΔT={(t_out-t_set):.1f} K\n")

    # ---- 分解：per archetype × component ----
    # 制冷集：zone.cooling_building_archetypes（非空优先），回退采暖集
    # 2026-08-14 校准同口径：通风 ×0.4 + 朝向分解（I_solar_ori 快照）。
    from thermanexus.data.demand import _COOLING_ACH_FACTOR, _cooling_params, _ori_at_t

    solar_ori_full = orientation_irradiance(weather, lat)
    refs_by_zone: list[tuple[str, list]] = []
    total_floor = 0.0
    for z in config.spatial.zones:
        refs = (
            z.cooling_building_archetypes
            if getattr(z, "cooling_building_archetypes", None)
            else z.building_archetypes
        )
        refs_by_zone.append((z.id, refs))
        for r in refs:
            total_floor += r.total_floor_area_m2

    agg: dict[str, dict[str, float]] = {}
    demand_check = 0.0
    sf_by_type: dict[str, float] = {}
    for _zid, refs in refs_by_zone:
        # 2026-08-15 b1 + 收官：zone 聚合覆盖（与 demand.py 冷却分支同
        # helper 同语义——None → archetype 原值）。此前分解用裸 archetype，
        # 与 demand_dict 对账偏差 ~22%；覆盖后分解 = 需求路径逐位一致。
        from thermanexus.data.demand import (
            _cooling_override_params,
            _zone_cooling_ach_shgc,
            _zone_cooling_geometry,
        )

        zone_ach, zone_shgc = _zone_cooling_ach_shgc(config.building_stats, _zid)
        zone_vr, zone_er, zone_ig = _zone_cooling_geometry(config.building_stats, _zid)
        for r in refs:
            from thermanexus.data.demand import _schedule_factor

            params = ARCHETYPES[r.type]
            p_cool = _cooling_override_params(
                params,
                ach=zone_ach,
                shgc=zone_shgc,
                vol_ratio=zone_vr,
                env_ratio=zone_er,
                int_gains=zone_ig,
            )
            bld = Building1R1C(_cooling_params(p_cool, True))
            scale = r.total_floor_area_m2 / max(params.floor_area_m2, 1.0)
            envelope_flow_kwk = (
                p_cool.U_wall_W_per_m2K * p_cool.envelope_area_m2
                + RHO_CP * p_cool.ach_total * p_cool.volume_m3 * _COOLING_ACH_FACTOR
            ) / 1000.0
            inflow_kw = envelope_flow_kwk * (t_out - t_set)
            solar_kw = bld.solar_gain(ghi, I_solar_ori=_ori_at_t(solar_ori_full, peak_t))
            internal_kw = bld.internal_gains(1.0)  # demand.py 不传 sf → 恒 1.0
            space_kw = max(inflow_kw + solar_kw + internal_kw, 0.0)
            sf = _schedule_factor(r.type, peak_t % 24)
            sf_by_type[r.type] = sf
            # 网络侧 = 空间负荷/COP × 楼栋缩放 × 调度因子（demand.py 同序）
            net_kw = space_kw / cop * scale * sf
            demand_check += net_kw
            floor = r.total_floor_area_m2
            row = agg.setdefault(
                r.type,
                {"floor_m2": 0.0, "inflow": 0.0, "solar": 0.0, "internal": 0.0,
                 "space_W_m2": 0.0, "net_W_m2": 0.0},
            )
            row["floor_m2"] += floor
            # 绝对功率 [W]（累计），打印时除以 m² 得 W/m²
            row["inflow"] += inflow_kw * scale / cop * 1000.0
            row["solar"] += solar_kw * scale / cop * 1000.0
            row["internal"] += internal_kw * scale / cop * 1000.0
            row["space_W_m2"] += space_kw * scale / cop * 1000.0

    print(f"{'archetype':<20}{'floor(Mm²)':>10}{'sf':>6}{'围护W/m²':>10}{'太阳W/m²':>10}"
          f"{'内热W/m²':>10}{'空间W/m²':>10}")
    space_w = 0.0
    for t, row in sorted(agg.items()):
        n = row["floor_m2"] / 1e6
        space_w += row["space_W_m2"]
        print(f"{t:<20}{n:>10.2f}{sf_by_type.get(t, 1.0):>6.2f}"
              f"{row['inflow']/row['floor_m2']:>10.0f}{row['solar']/row['floor_m2']:>10.0f}"
              f"{row['internal']/row['floor_m2']:>10.0f}{row['space_W_m2']/row['floor_m2']:>10.0f}")
    tot_floor = sum(r["floor_m2"] for r in agg.values())
    print("-" * 76)
    print(f"{'Σ':<20}{tot_floor/1e6:>10.2f}{'':>6}{'':>10}{'':>10}{'':>10}"
          f"{space_w/tot_floor:>10.0f}")
    print(f"\n总制冷面积 {tot_floor/1e6:.1f} Mm²  空间侧峰值 {space_w/1e9:.2f} GW"
          f"  网络侧(含sf) {demand_check/1e6:.2f} GW"
          f"  (demand_dict 对账 {total[peak_t]/1e6:.2f} GW, 差异"
          f" {(demand_check-total[peak_t])/total[peak_t]*100:.1f}%)")


if __name__ == "__main__":
    main()
