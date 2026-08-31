#!/usr/bin/env python3
"""sim 稳态 gain 分解 vs LP demand 分解（峰值小时逐项对比，W/m² 制冷面积）。

修法 ③ 的诊断前置：LP 1R1C demand（66.4 MW zone0）vs sim 2R1C 稳态
gain（~100+ MW？）差 ~50%——逐项定位差的主项（围护/太阳/内热/通风）。

sim 侧（thermasim 物理，2R1C 逐栋）：
  gain 稳态（T=26）分项：
    围护串联导纳 g_env_path = 1/(r_indoor_env + r_env_out)，项 = g_env_path·(T_amb−26)
    通风 g_inf（×_COOLING_ACH_FACTOR 0.4），项 = g_inf·(T_amb−26)
    太阳 solar_base·GHI·orient·0.75（逐栋 orient[i%4]）
    内热 Q_int
LP 侧（1R1C archetype 聚合，冷却集）：
    围护 U_wall·A_env·ΔT（2026-08-15 b1 收官：A_env 用 zone 聚合
        envelope/floor 比值 × archetype 面积覆盖）
    通风 RHO_CP·ach×0.4·V·ΔT（b1：ach 用 zone 聚合值；收官：V 用 zone
        聚合 volume/floor 比值 × archetype 面积覆盖）
    太阳 朝向分解（orientation_irradiance；b1：shgc 用 zone 聚合值覆盖）
    内热 internal_gains（收官：zone 聚合密度 < archetype 时覆盖）
    覆盖语义与 demand.py 冷却分支共享 helper（_cooling_override_params），
    保证分解 = 需求路径逐位一致。
归一化：W/m² 制冷面积（zone 0）。
"""

import json

import numpy as np

from contracts import ScenarioModel, scenario_to_config
from contracts.sim_spec import envelope_to_rc
from orchestration.core.assemble import assemble_closed_loop_inputs
from thermanexus.data.demand import (
    _COOLING_ACH_FACTOR as LP_ACH,
)
from thermanexus.data.demand import (
    _cooling_override_params,
    _cooling_params,
    _ori_at_t,
    _zone_cooling_ach_shgc,
    _zone_cooling_geometry,
)
from thermanexus.data.paths import scenario_path
from thermanexus.data.weather import orientation_irradiance
from thermanexus.physics.building import ARCHETYPES, RHO_CP, Building1R1C
from thermasim.data.sim_spec_assembler import assemble_sim_spec
from thermasim.simulation.building_ensemble import _COOLING_ACH_FACTOR, _ORIENT_FACTORS

scenario_id = "wuhan-001"
scenario = ScenarioModel.model_validate(
    json.loads(scenario_path(scenario_id).read_text(encoding="utf-8"))
)
config = scenario_to_config(scenario, None)
inputs = assemble_closed_loop_inputs(scenario_id, 168, window="cooling")
sim_spec = assemble_sim_spec(city="武汉", scenario_id=scenario_id)

# 峰值小时（全年索引 = window_start + 窗口内峰值小时）
mi = inputs.model_inputs[0]
peak_h = int(np.argmax(mi.demand.sum(axis=1)))
t_full = inputs.window_start + peak_h
t_amb = float(inputs.weather.T_out[t_full])
ghi = float(inputs.weather.GHI[t_full]) if getattr(inputs.weather, "GHI", None) is not None else 0.0
print(f"峰值小时 t_full={t_full} T_amb={t_amb:.1f} GHI={ghi:.0f} (窗口内 {peak_h})")

# ---- sim 侧：zone 0 逐栋 ----
zone0 = "0"
buildings = [b for b in sim_spec.buildings if b.zone_id == zone0]
cool_b = [b for b in buildings if b.building_type in ("commercial", "public", "industrial")]
print(f"zone0 建筑: {len(buildings)} 栋, 制冷能力 {len(cool_b)} 栋")
floor0 = sum(b.floor_area_m2 for b in cool_b)

g_env_p = g_inf_p = solar_p = qint_p = 0.0
for i, b in enumerate(cool_b):
    rc = envelope_to_rc(b, ach_factor=_COOLING_ACH_FACTOR)
    # 围护串联导纳（室内-围护 + 围护-室外）
    g_conv = 1.0 / rc.r_indoor_env if rc.r_indoor_env > 1e-9 else 1e9
    g_env_out = 1.0 / rc.r_env_out if rc.r_env_out > 1e-9 else 1e9
    r_ser = rc.r_indoor_env + rc.r_env_out
    g_path = 1.0 / r_ser if r_ser > 1e-12 else 0.0
    g_env_p += g_path * (t_amb - 26.0)
    g_inf_p += (1.0 / rc.r_inf) * (t_amb - 26.0) if rc.r_inf > 1e-9 else 0.0
    solar_p += rc.solar_base * ghi * _ORIENT_FACTORS[i % len(_ORIENT_FACTORS)] * 0.75
    qint_p += rc.Q_int
sim_gain = g_env_p + g_inf_p + solar_p + qint_p  # [W]
print(f"\nsim zone0 稳态 gain（T=26）: 围护 {g_env_p/1e6:.1f} MW  通风 {g_inf_p/1e6:.1f} MW"
      f"  太阳 {solar_p/1e6:.1f} MW  内热 {qint_p/1e6:.1f} MW  合计 {sim_gain/1e6:.1f} MW")
print(f"  每 m²: 围护 {g_env_p/floor0:.0f}  通风 {g_inf_p/floor0:.0f}  太阳 {solar_p/floor0:.0f}"
      f"  内热 {qint_p/floor0:.0f}  合计 {sim_gain/floor0:.0f} W/m²（面积 {floor0/1e6:.2f} Mm²）")

# ---- LP 侧：zone 0 峰值小时 demand 分解（同 _diag_demand_decomp）----
z0 = config.spatial.zones[0]
refs = z0.cooling_building_archetypes or z0.building_archetypes
weather_full = inputs.weather
solar_ori_full = orientation_irradiance(weather_full, 30.6)
# 2026-08-15 b1：zone 聚合 ACH/SHGC（composer 面积加权，与 sim 同源）——
# 与 demand.py 冷却分支同 helper 同覆盖语义（None → archetype 原值）。
# b1 收官：几何/内热三字段同 helper；覆盖统一走 _cooling_override_params
# （与 demand.py 冷却分支共享，分解 = 需求路径逐位一致）。
zone_ach, zone_shgc = _zone_cooling_ach_shgc(config.building_stats, z0.id)
zone_vr, zone_er, zone_ig = _zone_cooling_geometry(config.building_stats, z0.id)
print(f"zone0 聚合: ACH={zone_ach} SHGC={zone_shgc} V/floor={zone_vr}"
      f" A_env/floor={zone_er} IG={zone_ig}（None = 无覆盖，用 archetype）")
lp_env = lp_vent = lp_solar = lp_int = 0.0
lp_floor = 0.0
for r in refs:
    p = ARCHETYPES[r.type]
    p_cool = _cooling_override_params(
        p,
        ach=zone_ach,
        shgc=zone_shgc,
        vol_ratio=zone_vr,
        env_ratio=zone_er,
        int_gains=zone_ig,
    )
    bld = Building1R1C(_cooling_params(p_cool, True))
    scale = r.total_floor_area_m2 / max(p.floor_area_m2, 1.0)
    t_in = 26.0
    env_kw = p_cool.U_wall_W_per_m2K * p_cool.envelope_area_m2 * (t_amb - t_in) / 1000.0
    # 2026-08-15 与 cooling_load 同口径：通风 kJ/(K·h) → kW/K ÷3600
    # （围护 W/K → kW/K ÷1000——envelope 项单独换算）
    vent_kw = (
        RHO_CP * p_cool.ach_total * p_cool.volume_m3 * LP_ACH * (t_amb - t_in)
        / 3600.0
    )
    sol_kw = bld.solar_gain(ghi, I_solar_ori=_ori_at_t(solar_ori_full, t_full))
    int_kw = bld.internal_gains(1.0)
    lp_env += env_kw * scale
    lp_vent += vent_kw * scale
    lp_solar += sol_kw * scale
    lp_int += int_kw * scale
    lp_floor += r.total_floor_area_m2
lp_demand = lp_env + lp_vent + lp_solar + lp_int
lp_net = lp_demand / float(getattr(config.optimization, "absorption_cop", 1.0))
print(f"\nLP zone0 峰值小时 demand: 围护 {lp_env/1e3:.1f} MW  通风 {lp_vent/1e3:.1f} MW"
      f"  太阳 {lp_solar/1e3:.1f} MW  内热 {lp_int/1e3:.1f} MW  合计 {lp_net/1e3:.1f} MW（网络侧）")
print(f"  每 m²: 围护 {lp_env/lp_floor*1000:.0f}  通风 {lp_vent/lp_floor*1000:.0f}"
      f"  太阳 {lp_solar/lp_floor*1000:.0f}  内热 {lp_int/lp_floor*1000:.0f}"
      f"  合计 {lp_net/lp_floor*1000:.0f} W/m²（面积 {lp_floor/1e6:.2f} Mm²）")

print("\n=== 对比（W/m² 制冷面积）===")
print(f"{'项':<8}{'LP':>10}{'sim':>10}{'差':>10}")
for name, lp_v, sim_v in [
    ("围护", lp_env / lp_floor * 1000, g_env_p / floor0),
    ("通风", lp_vent / lp_floor * 1000, g_inf_p / floor0),
    ("太阳", lp_solar / lp_floor * 1000, solar_p / floor0),
    ("内热", lp_int / lp_floor * 1000, qint_p / floor0),
    ("合计", lp_net / lp_floor * 1000, sim_gain / floor0),
]:
    print(f"{name:<8}{lp_v:>10.0f}{sim_v:>10.0f}{sim_v-lp_v:>+10.0f}")
print(f"\n面积: LP {lp_floor/1e6:.2f} Mm² vs sim {floor0/1e6:.2f} Mm²"
      f"（比 {lp_floor/max(floor0,1):.2f}）")
