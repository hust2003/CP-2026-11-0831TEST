#!/usr/bin/env python3
"""注入 zone 级面积加权 ACH/SHGC 聚合到 wuhan scenario building_stats。

数据源：sim_spec（composer gpkg → BuildingSpec 逐栋，与 sim 2R1C 同源）
——制冷能力建筑（commercial/public/industrial）面积加权
Σ(v_i·floor_i)/Σfloor_i，与 composer building_factory 的
_compute_building_stats 同公式（正式链：重 compose 后自动生成；
本脚本供现有场景快速注入，验证链前置）。
"""

import json
from pathlib import Path

from thermasim.data.sim_spec_assembler import assemble_sim_spec

scenario_id = "wuhan-001"
sim_spec = assemble_sim_spec(city="武汉", scenario_id=scenario_id)
cool_types = {"commercial", "public", "industrial"}

ach: dict[str, float] = {}
shgc: dict[str, float] = {}
by_zone: dict[str, list] = {}
for b in sim_spec.buildings:
    if b.building_type not in cool_types:
        continue
    by_zone.setdefault(b.zone_id, []).append(b)
for zid, blist in by_zone.items():
    tot_fl = sum(b.floor_area_m2 for b in blist)
    if tot_fl <= 0:
        continue
    ach[f"zone_{zid}"] = sum(b.ACH * b.floor_area_m2 for b in blist) / tot_fl
    shgc[f"zone_{zid}"] = sum(b.SHGC * b.floor_area_m2 for b in blist) / tot_fl

p = Path(f"data/derived/{scenario_id}/scenario.json")
d = json.loads(p.read_text(encoding="utf-8"))
bs = d.setdefault("building_stats", {})
bs["achFloorAreaWeighted"] = {k: round(v, 4) for k, v in ach.items()}
bs["shgcFloorAreaWeighted"] = {k: round(v, 4) for k, v in shgc.items()}
p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"injected {len(ach)} zones: ach sample {list(ach.items())[:2]}")
print(f"shgc sample {list(shgc.items())[:2]}")
