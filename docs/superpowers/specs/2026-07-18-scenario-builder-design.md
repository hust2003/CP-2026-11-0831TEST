# Scenario Builder — composer 产出 → ScenarioModel 桥接模块设计

> Created: 2026-07-18
> Status: Draft
> Supersedes: `plans/glowing-weaving-snail.md`（计划文件，本 spec 对齐其 Phase 0-1 并作出独立架构决策）

## 1. Context

优化管线（`thermanexus.optimization` + `api/routes/optimize.py`）读 `ScenarioModel` JSON（`contracts/scenario.py` 定义），但目前能跑的 `default-001.json` 是手写简化配置——zones 只有类型+面积、管网手绘、source 只有 enabled 标记。真实 composer 产出（7 城市的 `gpkg` + `meta.json`）含有建筑几何、道路、用地、人口、气候、能源价格，但 schema 与 ScenarioModel 完全不匹配：**无 zone 划分、无管网、无 demand 空间分解**。

结果：优化管线跑在失真输入上，产生 objective=0、容量撑到 1e9 MW 等荒谬解。

本 spec 定义一个桥接模块 `forge/scenario_builder.py` + 可调 YAML 默认值文件 `data/config/scenario_defaults.yaml`，把 composer 的 `gpkg + meta.json` 转成合法 ScenarioModel JSON，产出放到 `data/composed/city/{city}/{city}-001.json`，实现"真实城市数据跑优化"闭环。

### 已完成的铺垫（本 spec 不重复做）

- `data/external/techno_economic.json` 技术经济目录 + `load_techno_economic()` loader + API 路由注入 → CAPEX=0 修复
- `investment.py` 容量上限读 scenario override → max_capacity_mw 未 binding 修复
- `contracts/fingerprint.py` 抽出 `stable_hash()` 散列原语
- composer 完整管线工具化 + 7 城市数据已生成

## 2. Goals & Non-Goals

### Goals

- 把 composer `gpkg + meta.json` 转成通过 `ScenarioModel` 校验的 JSON
- 单 zone MVP 先跑通西安端到端：`_run_optimize_pipeline("西安-001")` → status==optimal, objective>0
- 接口预留多 zone / 管网 / 热源扩展点（子类化），后续 spec 填实现不拆接口
- 可调参数外置 YAML，不埋代码常数
- 单测全部纯内存（不碰磁盘 / gpkg）

### Non-Goals

- 电网耦合（输配电容量约束）
- 碳核算真值 / LCA——记录为数据缺口 known issue
- 管网水力可行性（Phase 2 后用 `hydraulic_checker` 校验）
- demand 时序生成（ScenarioModel 不含时序，由 physics/ 运行时算）
- API 接入（Phase 4）
- OPTICS 多 zone / Delaunay 管网 / MILP 热源选址（Phase 2 子类）

## 3. Key Decisions

| # | 决策 | 选择 | 理由 |
|---|------|------|------|
| D1 | gpkg 读取职责 | 方案 A：loader + builder 分层 | 单测可脱离 243MB gpkg；"读文件 vs 转 schema"职责清晰；forge 现有模块都吃 ndarray 不吃文件路径 |
| D2 | 建筑类型映射 | 按 era 拆分 residential heavy/light，public→commercial，2001-2015 按 U_wall 阈值 | 匹配 GB 50736 年代-围护结构关系，物理意义明确 |
| D3 | 多 zone 扩展机制 | 子类化 ScenarioBuilder（基类 + SingleZoneBuilder + Phase 2 MultiZoneBuilder） | 接口一次定死（`_partition_zones`/`_build_pipes`/`_build_sites` 覆写点），后续只换子类 |
| D4 | 碳/电运行成本=0 缺陷 | builder 不设假碳率，carbon_price=0.0，记录为数据缺口 known issue | 电类非无碳（制造/运行均有排放），缺口由 composer 补 LCA 数据或单独 carbon spec 解决 |
| D5 | 可调参数外置 | `data/config/scenario_defaults.yaml` + PyYAML | 用户可调 Fuel price/discount_rate/grid_emission_factor/archetype 阈值/heating season/默认启用集；YAML 可读性+注释 |
| D6 | climate_zone 在映射中的角色 | `_map_building_type` 签名含 climate_zone 参数 | MVP 西安 zone=2 不命中 southern keys（自然屏蔽）；Phase 2 上海 zone=命中 southern keys，扩展映射表不改签名 |

### 拒绝的替代方案

| 替代方案 | 拒绝理由 |
|---------|---------|
| 方案 B：builder 直读 gpkg | 单测必须带真实 243MB gpkg；builder 与 geopandas 强耦合；风格不统一 |
| 方案 C：builder 接管需求时序+碳核算 | 严重越界——ScenarioModel 不含时序；碳是数据缺口不该 builder 造假；over-engineering |
| 硬编码常数 | 普通用户改不动；统一调参需要搜代码 |
| 气候区裁剪 technologies | 裁剪是未来基于 zone siting 的优化，非 builder 职责；保持 builder 输出完整启用集 |
| JSON 替代 YAML | 用户倾向 YAML（可读性+注释）；打破全 JSON 惯例的代价可接受（加 PyYAML 依赖） |

## 4. Architecture

### 模块结构

```
thermanexus/forge/
├── scenario_builder.py          ← 新建：loader + 基类 + MVP 子类
│
│   _load_buildings(gpkg_path) -> list[BuildingRecord]       (geopandas IO)
│   _load_meta(meta_path) -> dict                            (json IO)
│   _load_scenario_defaults(path) -> ScenarioDefaults        (PyYAML)
│   build_scenario_from_composer(city, builder, catalogue)   (公开入口)
│
│   ScenarioBuilder(Base)          ← 抽象基类
│       build(city, buildings, meta, catalogue) -> ScenarioModel
│       ├─ _partition_zones(buildings, meta) -> list[ZoneConfig]
│       ├─ _build_pipes(zones) -> list[PipeDef]
│       ├─ _build_sites(zones) -> list[HeatSourceSite]
│       ├─ _map_economic(meta, defaults) -> EconomicParams
│       ├─ _map_temporal(meta, defaults) -> TemporalConfig
│       ├─ _map_technologies(defaults) -> TechnologyConfig
│       ├─ _map_meta(city, meta) -> ScenarioMeta
│       └─ _map_building_type(gpkg_type, era, u_wall, climate_zone) -> str
│
│   SingleZoneBuilder(ScenarioBuilder)   ← MVP
│       _partition_zones → 全城聚合为 1 zone
│       _build_pipes → []
│       _build_sites → []
│
│   MultiZoneBuilder(ScenarioBuilder)    ← Phase 2（占位，不实现）
│       覆写 _partition_zones（OPTICS）/ _build_pipes（Delaunay）/ _build_sites（MILP）
```

### 边界约定

- `scenario_builder.py` 是 forge/ 内唯一碰 geopandas 的模块（forge/ CLAUDE.md 允许 geopandas/shapely）
- 上游通过 `contracts/physical.py::BuildingRecord` 解耦——builder 永不 `import composer`
- forge 现有函数模块（spatial_clustering、topology_candidate）**不直接被 builder import**——Phase 2 子类在覆写方法内部调用，基类对 forge 子模块零依赖
- `ScenarioDefaults` Pydantic schema 定义在 `scenario_builder.py` 内（局部消费，不 shared；未来再提 contracts/）

## 5. Data Flow

```
[composer 产出]                                [builder 输入]
data/composed/city/{city}/
  ├── {city}.gpkg                              ┌────────────────────────────────┐
  │   ├── buildings 层                         │  build_scenario_from_composer   │
  │   │   (GeoDataFrame, 50万行) ───────────►  │    (city: str,                  │
  │   │   building_type / era /                │     builder=SingleZoneBuilder,  │
  │   │   floor_area_m2 / U_wall / ...         │     catalogue=None)             │
  │   ├── road_network 层                      │         │                      │
  │   └── land_use 层                          │    ┌────▼────┐                 │
  └── {city}_meta.json                         │    │ loaders │                 │
      ├── weather (逐月/典型年/设计参数) ────►  │    └────┬────┘                 │
      ├── demographics ──────────────────────►  │         │                      │
      └── energy_prices ─────────────────────►  │  list[BuildingRecord]          │
                                                │  + dict(meta)                  │
                                                │  + TechnoEconomicConfig        │
                                                │  + ScenarioDefaults (YAML)      │
                                                └──────────────┬─────────────────┘
                                                               │
                                                               ▼
                                                  ScenarioBuilder.build()
                                                               │
                                          ┌────────────────────┼───────────────────┐
                                          ▼                    ▼                   ▼
                                   _partition_zones     _map_economic       _map_temporal
                                   _build_pipes         _map_technologies  _map_meta
                                   _build_sites
                                          │
                                          ▼
                                    ScenarioModel (validated by Pydantic)
                                          │
                                          ▼  (由调用方写，builder 不写磁盘)
                              data/composed/city/{city}/{city}-001.json
```

入口函数是**唯一公开接口**；`build_scenario_from_composer` 不写文件（单独调用方写），单测因此不碰磁盘。

## 6. building_type → ARCHETYPES Mapping

`_map_building_type(gpkg_type: str, era: str | None, u_wall: float, climate_zone: str) -> str`

ARCHETYPES 6 键（`contracts/archetypes.py`）：`residential_heavy, residential_light, commercial, industrial, southern_residential, southern_commercial`

| gpkg building_type | era 条件 | → ARCHETYPES key |
|---|---|---|
| `residential` | `pre-1980` 或 `1980-2000` | `residential_heavy` |
| `residential` | `post-2015` | `residential_light` |
| `residential` | `2001-2015` | U_wall > 0.8 → `heavy`，否则 `light` |
| `residential` | era=None（缺失） | `residential_heavy`（保守默认） |
| `commercial` | — | `commercial` |
| `industrial` | — | `industrial` |
| `public` | — | `commercial` |
| 其他未知值 | — | `commercial` + `logger.warning` |

### climate_zone 决定南北分支

- climate_zone ∈ {严寒, 寒冷} → 上表 southern keys 永远不被选中（自然屏蔽）
- climate_zone ∈ {夏热冬冷, 夏热冬暖, 温和} → 命中 `southern_residential`/`southern_commercial`
- Phase 2 扩展映射表时不改函数签名（D6）

### 前置过滤

- `is_heated == False` 的建筑排除出聚合（不产生热需求）

### SingleZoneBuilder 聚合逻辑

- 按映射后的 archetype key 分组
- 每组一条 `BuildingArchetypeRef(type, count, total_floor_area_m2)`
- 全城 → 1 zone，`building_archetypes` 通常 4-6 条

## 7. Economic Mapping

`_map_economic(meta: dict, defaults: ScenarioDefaults) -> EconomicParams`

| ScenarioModel.economic 字段 | 映射来源 | 默认值（缺失时从 YAML fallback） |
|---|---|---|
| `discount_rate` | 无（meta 不生成） | YAML → 终兜底 `0.05` |
| `fuel_prices.natural_gas` | `meta["energy_prices"]["gas_price_CNY_per_MWh"]` | YAML |
| `fuel_prices.biomass` | `meta["energy_prices"]["biomass_price_CNY_per_MWh"]` | YAML |
| `fuel_prices.coal` | `meta["energy_prices"]["coal_price_CNY_per_MWh"]` | YAML |
| `electricity_price_CNY_per_MWh` | `meta["energy_prices"]["electricity_flat"]` | YAML |
| `grid_emission_factor_tCO2_per_MWh` | 无（未生成） | YAML → 终兜底 `0.5817`（2024 全国平均） |
| `carbon_price_CNY_per_tCO2` | 无（数据缺口） | `0.0` |
| `electricity_price_profile` | `meta["energy_prices"]["electricity_tou_8760h"]` | `None`（flat） |

### YAML 默认值结构（`data/config/scenario_defaults.yaml`）

```yaml
# Scenario Builder 可调默认值
# 用户可按需修改——影响所有城市的 fallback（meta 缺失字段时生效）

discount_rate: 0.05
grid_emission_factor_tCO2_per_MWh: 0.5817  # 2024 全国电网平均

fuel_prices:
  natural_gas_CNY_per_MWh: 300.0
  biomass_CNY_per_MWh: 200.0
  coal_CNY_per_MWh: 120.0

electricity_price_CNY_per_MWh: 650.0

# Archetype 映射阈值
archetype_mapping:
  u_wall_threshold: 0.8      # 2001-2015 年代 residential 拆分阈值
  heavy_eras:                 # → residential_heavy
    - pre-1980
    - 1980-2000
  light_eras:                 # → residential_light
    - post-2015

# 供暖季默认（按气候区）
heating_season:
  严寒: { start: "10-15", end: "04-15" }
  寒冷: { start: "11-01", end: "03-31" }
  夏热冬冷: { start: "12-01", end: "02-28" }
  夏热冬暖: { start: "none", end: "none" }
  温和: { start: "none", end: "none" }

# 默认启用 technologies
technologies:
  default_enabled_sources:
    - coal_chp
    - gas_boiler
    - air_source_hp
    - solar_thermal
    - biomass_boiler
    - electric_boiler
  default_enabled_storage:
    - water_tank
    - pit_storage
```

### 关键约定

- fuel price / electricity 来自 `meta["energy_prices"]` 有则用，缺失读 YAML fallback，都缺用终兜底
- carbon_price=0.0 使电类排放不计费，是 **known issue**（见 §9）
- electricity_tou_8760h 若存在注入 profile，让 LP 做 storage 套利；不存在用 flat

## 8. Temporal Mapping

`_map_temporal(meta: dict, defaults: ScenarioDefaults) -> TemporalConfig`

| 字段 | 来源 |
|---|---|
| `heating_season.start/end` | climate_zone ∈ YAML `heating_season` 表；zone=严寒→`10-15/04-15`，寒冷→`11-01/03-31`，夏热冬冷→`12-01/02-28`，夏热冬暖/温和→`none` |
| `time_resolution_h` | 固定 `1` |
| `n_typical_days` | 固定 `12`（k-medoids，控制投资 LP T≈288） |

气候区查表逻辑是代码约定（GB 50736，composer `constants.py` 已有可参考）；YAML 放默认值。

## 9. Technologies Mapping

`_map_technologies(defaults: ScenarioDefaults) -> TechnologyConfig`

- 启用集从 YAML `technologies.default_enabled_sources` / `default_enabled_storage` 读
- MVP 默认（与 `default-001.json` 对齐）：
  - sources: `coal_chp, gas_boiler, air_source_hp, solar_thermal, biomass_boiler, electric_boiler`（全部 `enabled=True`）
  - storage: `water_tank, pit_storage`（`enabled=True`）
- 全部 `is_existing=False`（让 LP 决定投资）
- overrides 为空
- **不因气候区裁剪**——裁剪是未来基于 zone siting 的优化，非 builder 职责

## 10. Extension Mechanism（子类化）

MVP `SingleZoneBuilder` 三个覆写方法全部退化：

```python
class SingleZoneBuilder(ScenarioBuilder):
    def _partition_zones(self, buildings, meta) -> list[ZoneConfig]:
        # 全城聚合为 1 zone
        ...

    def _build_pipes(self, zones) -> list[PipeDef]:
        return []  # 单 zone 无内部管网

    def _build_sites(self, zones) -> list[HeatSourceSite]:
        return []
```

Phase 2 `MultiZoneBuilder` 覆写这三个方法：
- `_partition_zones` → 内部调 `suggest_zone_partitioning(locations, ...)`（OPTICS）按 label 分组 → 每组一个 ZoneConfig
- `_build_pipes` → `generate_candidate_pipes(centroids, ...)` (Delaunay) → CandEdge → PipeDef（默认直径 300mm）
- `_build_sites` → `select_heat_source_sites(...)` (MILP)

基类不变，接口一次定死。`build_scenario_from_composer(city, builder=MultiZoneBuilder)` 即可切换。

## 11. Known Issues & Out of Scope

### Known Issues（记录但不修）

1. **电类 source 运行成本=0**：`carbon_price=0` + `grid_emission_factor=0.5817`，solver 仍偏向最便宜 capex 电类技术。根因：**制造/运行碳排放数据缺口**（你指出"电类不是没有碳排放"，制造和运行过程都有排放）。→ 由 composer 补 LCA 数据或单独 carbon spec 解决，builder 不动。测试加回归保护：`carbon_price == 0.0`，防被悄悄"修复"
2. **single zone 无法做多 zone 权衡**：管网投资 / 热源站选址 / zone 间热交互全部退化。Phase 2 子类化解决

### Out of Scope

- 电网耦合（输配电容量约束）
- 碳核算真值 / LCA
- 管网水力可行性（Phase 2 用 `hydraulic_checker`）
- demand 时序生成（ScenarioModel 不含时序，physics/ 运行时算）
- API 接入（Phase 4）

## 12. Testing Strategy

**文件**：`tests/test_scenario_builder.py`（新建）

| 测试 | 内容 | 验证 |
|---|---|---|
| `test_single_zone_builds_valid_model` | 喂合成 `BuildingRecord` 列表（覆盖 4 类 building_type + 缺失 era）→ `SingleZoneBuilder.build` | `ScenarioModel` 校验通过 |
| `test_archetype_keys_in_catalogue` | 同上 | 每个 zone 的 `building_archetypes[].type ∈ ARCHETYPES` |
| `test_economic_complete` | 同上 | `discount_rate`, fuel_prices 三项, `electricity_price`, `grid_emission_factor` 全非 None |
| `test_unmapped_type_warns` | 喂未知 building_type（如 `"church"`） | 触发 `logger.warning` 且归入 `commercial` |
| `test_unheated_excluded` | 喂 `is_heated=False` 建筑 | 不计入 count/floor_area |
| `test_electric_cost_zero_flagged` | 检查 build 产物 | `carbon_price == 0.0`（回归保护 known issue） |
| `test_xi_end_to_end` | 读**真实** 西安 gpkg → build → 写 JSON → `_run_optimize_pipeline("西安-001")` | status==optimal, objective>0 |

前 6 个**纯内存单测**（不碰磁盘/gpkg）；第 7 个集成测试（`@pytest.mark.integration`，CI 可选跑）。

## 13. File Inventory

| 路径 | 操作 | 说明 |
|---|---|---|
| `thermanexus/forge/scenario_builder.py` | **新建** | loader + ScenarioBuilder 基类 + SingleZoneBuilder + MultiZoneBuilder（占位） |
| `data/config/scenario_defaults.yaml` | **新建** | 可调默认值（fuel prices / discount_rate / grid_emission_factor / 映射阈值 / heating season / 启用集） |
| `tests/test_scenario_builder.py` | **新建** | 单测 + 集成测试 |
| `pyproject.toml` | 修改 | 加 `pyyaml>=6.0` 依赖 |
| `thermanexus/forge/CLAUDE.md` | 修改 | 依赖清单加 PyYAML、模块清单加 scenario_builder |
| `data/composed/city/{city}/{city}-001.json` | **新建** | 桥接产出（MVP 仅西安） |

### 依赖变更

- 新增：`pyyaml>=6.0`（加载 `scenario_defaults.yaml`）
- 无其他新依赖

## 14. Open Questions（实现前待确认）

以下问题在写实现计划（writing-plans）前确认，避免返工：

1. **`ScenarioDefaults` schema 放哪？** 局部放 `scenario_builder.py`（仅 forge/ 消费）还是提 `contracts/（shared）？**倾向**：局部放（YAGNI，未来需共享再提）
2. **climate_zone 字符串匹配**：`meta["climate_zone"]` 值是 `"2"`（数字字符串），但 heating_season 表用中文（严寒/寒冷）。需要 zone id → 中文名映射表。**倾向**：在 `scenario_builder.py` 内嵌一张对照表（GB 50736 气候区代号→中文名）
3. **`electricity_price_profile` 注入后 LP 影响**：TOU 8760 注入后 investment LP 在典型日（288h）上如何对齐？**倾向**：MVP 先 flat（不注入 profile），确认典型日对齐逻辑后再开 TOU
