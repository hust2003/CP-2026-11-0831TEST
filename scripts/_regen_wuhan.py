"""重生成 wuhan-001 场景（方案 D 后：含制冷能力原型集）+ 保留制冷优化配置。"""

import json
from pathlib import Path

from contracts.scenario import ScenarioModel
from thermanexus.forge.scenario_builder import MultiZoneBuilder, build_scenario_from_composer

scenario = build_scenario_from_composer("武汉", builder=MultiZoneBuilder)
scenario.meta.id = "wuhan-001"

# 保留制冷优化配置（forge 默认不含）
scenario.optimization.cooling_demand = True
scenario.optimization.include_summer_periods = True
scenario.optimization.solver_timeout_s = 3600
scenario.optimization.mpc_solver_timeout_s = 20
scenario.technologies.sources["absorption_chiller"] = scenario.technologies.sources.get(
    "absorption_chiller",
    {"enabled": True, "is_existing": False, "overrides": {}},
)
# 54-zone K5 预算（b2/S9 已验证）
scenario.temporal.n_typical_days = 5

p = Path("data/derived/wuhan-001/scenario.json")
p.parent.mkdir(parents=True, exist_ok=True)
data = json.loads(scenario.model_dump_json(by_alias=True))
p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
ScenarioModel.model_validate(json.loads(p.read_text(encoding="utf-8")))

z0 = scenario.spatial.zones[0]
print("zones:", len(scenario.spatial.zones))
print("building_archetypes z0:", [(a.type, a.count) for a in z0.building_archetypes][:5])
print("cooling_archetypes z0:", [(a.type, a.count) for a in z0.cooling_building_archetypes][:5])
print("OK")
