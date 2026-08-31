# Carbon Spec 修复 + Phase 2 MultiZone 前置设计

> Created: 2026-07-19
> Status: Draft
> Supersedes: HANDOFF.md §3 Next Steps / §7 Unresolved #1（carbon）、HANDOPT `plans/glowing-weaving-snail.md` Phase 2-4

## 1. Context

Phase 2 MultiZoneBuilder 要启动，但 two hard prerequisites 没解决：

**Prerequisite A — Carbon spec 缺陷（阻塞）**：`scenario_builder._map_economic` 硬编码 `carbon_price_CNY_per_tCO2=0.0`，使得 `build_cost_objective` 里已有的碳税项（`carbon_price * ef / eta * x_out` + `carbon_price * grid_ef * x_grid_import`）被守卫条件 `if carbon_price > 0.0` 拦截，**所有碳成本归零**。solver 看到的电类 source（electric_boiler）只有 capex + 电费、没有碳成本 → 西安单城 100% 分配给 electric_boiler。多 zone 后这个缺陷会复制到每个 zone，彻底失真。

不该做的：builder 设假碳率（给 source 注入假 `emission_factor`）。电类 source 制造/运行皆有排放，LCA 数据缺口是真实的，不能靠假数字掩盖。正确杠杆是把 carbon_price 从 0 拨正，让已有公式真正起效。

**Prerequisite B — Phase 2 数据管线阻塞**：`MultiZoneBuilder` 三个 override（`_partition_zones` / `_build_pipes` / `_build_sites`）默认 NotImplementedError。要让西安端到端跑通多 zone，必须先回答：OPTICS 分区、Delaunay 管网、MILP 站址分别落 compositor 还是 forge？这决定 Phase 2 整条数据管线。

本 spec 覆盖这两组决策。Optimization 两阶段架构（投资 LP 典型日 / 运行 LP 全季 + 13 约束工厂）**不重新设计，只确认**能撑 Phase 2 多 zone。

## 2. Goals & Non-Goals

### Goals

- Carbon_price 从硬编码 0 改为 YAML 可配、非零默认（~80 CNY/tCO2），让目标函数碳税项起效
- 把 `test_electric_cost_zero_is_known_issue` 从"守卫零碳价"翻转为"守卫碳价可配置化"
- OPTICS 分区、Delaunay 管网落 composer 离线产出（`zone_id` 写 gpkg buildings 层、候选管写 `pipe_candidates` 层）
- MILP 站址选择留 forge/LP 层（投资决策）
- forge `MultiZoneBuilder` 退化为 reader-assembler：读 composer column → 组装 ScenarioModel
- 西安单城端到端可跑：`build_scenario_from_composer("西安", MultiZoneBuilder)` → 多 zone 投资 LP → optimal

### Non-Goals

- **Source 级 LCA 数据**：补电类/可再生 source 的制造+运行排放因子。本 spec 不动 `techno_economic.json` 的 `emission_factor`。长期 LCA 是独立后续 spec。
- **管网水力可行性**：`forge/hydraulic_checker.py` 不在 Phase 2 范围
- **管网管径离散枚举**（`forge/pipe_sizing.py` 多场景比选）不在 Phase 2 范围
- **API 接入**（`POST /scenario/compose`）——Phase 3-4 独立 spec
- **7 城市批量**——Phase 3-4 独立 spec
- **单 zone vs 多 zone 对比分析**——Phase 2 成功后作为独立 post-hoc 分析
- **optimization 架构重新设计**——只确认不改

## 3. Key Decisions

| # | 决策 | 选择 | 理由 |
|---|------|------|------|
| D1 | carbon_price 杠杆 | YAML 可配 + 非零默认（scenario_defaults 加 `carbon_price_CNY_per_tCO2: 80.0`） | 不动 source LCA，保持"不设假碳率"；已有碳税公式自然起效 |
| D2 | OPTICS 分区落点 | composer 离线产出 `zone_id` 写 gpkg buildings 层 | zone 分区=城市空间结构=GIS 数据；composer 有 pyproj（UTM 投影，OPTICS 输入要求米制），forge 没有；API 零成本 |
| D3 | Delaunay 管网落点 | composer 分区后立刻写 `pipe_candidates` 层 | 与 OPTICS 一致原则（城市数据），离线零成本；候选管=城市数据，管径投资=场景决策 |
| D4 | MILP 站址落点 | forge/LP 层 | 站址=投资决策（依赖 siting 约束/热密度/候选管），非城市固有数据 |
| D5 | OPTICS 分区数 | 参数固定（min_samples=50, xi=0.05, max_eps=300m），分区数涌现 | 500K 栋固定参数最稳；回避参数搜索循环 |
| D6 | forge MultiZoneBuilder 角色 | 退化 reader-assembler（读 zone_id/pipe_candidates column，组装 ScenarioModel） | 所有空间决策在 composer，forge 只做"读 column → 分组聚合 → instantiate LP schema" |

### 拒绝的替代方案

| 替代方案 | 拒绝理由 |
|---------|---------|
| carbon_price 保持 0 + builder 注入假 source `emission_factor` | 掩盖真实 LCA 数据缺口，与"不设假碳率"决策冲突；假数据进比赛答辩会被追问 |
| OPTICS 放 forge MultiZoneBuilder | forge 缺 pyproj（UTM 投影是 OPTICS 输入硬要求）；API 关键路径加几秒；zone 分区是城市数据不该是 scenario 设计 |
| 管网候选管放 forge | 与 D2 不一致；Delaunay 输入=zone centroids = composer 属地 |
| 站址放 composer | 站址是投资决策，依赖 scenario-specific siting 约束与 LP 求解，不是城市固有属性 |
| OPTICS 指定目标分区数 + 参数自调 | 引入参数搜索循环，500K 栋上不稳定；涌现分区数在 MVP 足够 |

## 4. Architecture

### 4.1 整体数据流

```
Composer (离线, 一次性/城市)                    Forge (API 路径)
─────────────────────                           ─────────────────────
buildings + centroid_lon/lat
    │
    ├─ pyproj → UTM 投影
    ├─ OPTICS (固定参数涌现) → zone_id           ├─ 读 zone_id 分组 → ZoneConfig
    ├─ 聚合 zone centroids                        │
    ├─ Delaunay → pipe_candidates                ├─ 读候选管 → PipeDef
    └─ 写 gpkg:                                   ├─ MILP → HeatSourceSite
         ├─ buildings (加 zone_id column)         │
         └─ pipe_candidates (新层)                └─ assemble ScenarioModel
        + meta.json 加 zone_partition 摘要             → 投资 LP 求解
```

### 4.2 Carbon Spec 修复路径

```
scenario_defaults.yaml
    + carbon_price_CNY_per_tCO2: 80.0     ← 新增 YAML 字段
         │
         ▼
scenario_builder._map_economic
    carbon_price = dp.carbon_price         ← 替换硬编码 0.0
         │
         ▼
ScenarioModel.economic.carbon_price_CNY_per_tCO2 = 80.0 (非零)
         │
         ▼
build_cost_objective (objectives.py, 已有代码，无需改动)
    if carbon_price > 0.0 and ef > 0.0:    ← 守卫现在通过
        total += carbon_price * (ef/eta) * x_out
    if carbon_price > 0.0 and grid_ef > 0.0:
        total += carbon_price * grid_ef * x_grid_import
         │
         ▼
solver: 电类 source 现在承担真实碳成本 → 技术组合重新分配
```

### 4.3 Phase 2 Builder 分层

```
ScenarioBuilder(Protocol)                      ← 不变
    build() + 7 helpers
    ├─ _partition_zones
    ├─ _build_pipes
    ├─ _build_sites
    └─ ...

SingleZoneBuilder                              ← 不变 (MVP 保留)

MultiZoneBuilder (新实现)                      ← 不再是占位
    _partition_zones(buildings, meta)  → 读 zone_id column → 分组聚合 → list[ZoneConfig]
    _build_pipes(zones, pipe_candidates)  → 读候选管 → instantiate PipeDef  [签名见 §6.5]
    _build_sites(zones)                → MILP (forge/siting_source.py) → list[HeatSourceSite]
```

## 5. Carbon Spec 修复详细设计

### 5.1 YAML 变更

`data/config/scenario_defaults.yaml` 加一行：

```yaml
carbon_price_CNY_per_tCO2: 80.0   # 全国碳市场均价 ~80 CNY/tCO2（2025-26 参考价）。可调。
```

### 5.2 scenario_builder 变更

- `ScenarioDefaults` 加字段 `carbon_price_CNY_per_tCO2: float`
- `_load_scenario_defaults` 加解析 `raw["carbon_price_CNY_per_tCO2"]`
- `_map_economic` 把 `carbon_price_CNY_per_tCO2=0.0` 替换为 `dp.carbon_price_CNY_per_tCO2`
- 加 Optional `_CarbonPriceYAML`（不需要，直接 float）

### 5.3 测试翻转

`tests/test_scenario_builder.py::test_electric_cost_zero_is_known_issue`：

- **旧断言**：`carbon_price_CNY_per_tCO2 == 0.0`
- **新断言**：`carbon_price_CNY_per_tCO2 == 80.0`（读自 YAML）且 `carbon_price` 可通过 override 自定义
- **含义**：测试从"守卫零碳价"翻转为"守卫碳价可配置化 + 非零默认"

### 5.4 不影响

- `objectives.py` **不动**——碳税公式已经正确（`if carbon_price > 0.0` 守卫下），只差 carbon_price 非零
- `techno_economic.json` **不动**——source `emission_factor` 保持现状（电类=0）
- 全项目其他 `.yaml`/`.json` scenario 文件（`default-001.json` 等）**不动**——carbon_price 默认都在 scenario JSON 自己内嵌（`ScenarioModel.economic.carbon_price_CNY_per_tCO2`），YAML 仅作文案默认

### 5.5 成功标准

- 西安单城投资 LP 技术组合不再是 100% electric_boiler
- coal_chp / gas_boiler / biomass_boiler 依 capex+opex+carbon 竞争后的混合
- `test_electric_cost_zero_is_known_issue` 改断言后通过

## 6. Phase 2 MultiZone 详细设计

### 6.1 Composer 新增 pipeline step

`composer/pipeline.py` 加两步（在 `building_factory` 之后、`gpkg_writer` 之前）：

```python
# Step N: OPTICS 分区
from sklearn.cluster import OPTICS
import pyproj

# centroid_lon/lat → UTM 投影 → 米制坐标
proj = pyproj.Transformer.from_crs("EPSG:4326", utm_crs, always_xy=True)
xs, ys = proj.transform(centroid_lon, centroid_lat)

optics = OPTICS(min_samples=50, xi=0.05, max_eps=300.0, metric="euclidean", n_jobs=1)
labels = optics.fit_predict(np.column_stack([xs, ys]))
# labels 写回 buildings GeoDataFrame: bld["zone_id"] = labels

# Step N+1: Delaunay 候选管
from scipy.spatial import Delaunay
zone_centroids = bld.groupby("zone_id")[["x","y"]].mean()  # UTM 米
tri = Delaunay(zone_centroids.values)
# tri.simplices → 候选管 (from_zone, to_zone, length_m, geometry)
```

### 6.2 gpkg 层变更

`composer/gpkg_writer.py`：

- `_BUILDING_COLUMNS` 加 `"zone_id"`（int, -1 = noise）
- 新增 `_PIPE_CANDIDATE_COLUMNS = ["from_zone", "to_zone", "length_m", "geometry"]`
- `write_spatial` 加参数 `pipe_candidates: gpd.GeoDataFrame | None = None`；非空时写 `pipe_candidates` 层

### 6.3 meta.json 变更

`composer/meta_writer.py` 追加 `zone_partition` 摘要：

```json
"zone_partition": {
    "n_zones": 12,
    "n_noise": 342,
    "params": {"min_samples": 50, "xi": 0.05, "max_eps": 300.0},
    "method": "OPTICS"
}
```

### 6.4 forge MultiZoneBuilder 实现

`thermanexus/forge/scenario_builder.py` `MultiZoneBuilder`（不再是占位）：

```python
class MultiZoneBuilder:
    def _partition_zones(self, buildings, meta):
        # 读 zone_id column，-1 noise 单独处理（划入最近 zone 或独立 zone）
        # groupby zone_id → 每组聚合 archetypes → ZoneConfig
        ...

    def _build_pipes(self, zones, pipe_candidates):
        # 直接消费 composer 产出的 pipe_candidates GeoDataFrame
        # 每条候选管 instantiate 一个 PipeDef（默认直径 300mm）
        ...

    def _build_sites(self, zones):
        # MILP via forge/siting_source.select_heat_source_sites
        ...
```

### 6.5 `_build_pipes` 接口决策（D7）

把 Protocol / `build()` / 子类三处的 `_build_pipes(zones)` 签名统一改为 `_build_pipes(zones, pipe_candidates)`。**pipe_candidates 作为显式参数传入**，不通过 `meta` 字典传递。

理由：
- pipe_candidates 是独立 dataset，不是 zones 的属性；显式传参使依赖可见
- `build()` orchestration 中 `pipe_candidates = self._load_pipe_candidates(...)` 在调 `_build_pipes` 之前就绪
- 改 Protocol 波及面可控（仅 `ScenarioBuilder` 基类、`SingleZoneBuilder`（传空df/None）、`MultiZoneBuilder`）

> **D7（新增）**：`_build_pipes` 签名扩展为 `(zones, pipe_candidates)`；`pipe_candidates` 为空/None 时退化为无管网（兼容 SingleZoneBuilder MVP）。

### 6.6 site选择

复用 `forge/siting_source.select_heat_source_sites`（已有占位 → 实际实现 MILP）。

MILP 规模：|I|×|Z| 二元变量 ≤ 14×6 = 84，<1s 可解。约束来自 pipe_candidates（只在候选管连接上才允许建站）+ zone.siting（空间可行性）。

### 6.7 依赖图验证

| 新增依赖 | 来源 | 是否合规 |
|---------|------|---------|
| composer → sklearn.OPTICS | composer 已有 scikit-learn（KDTree）| ✅ |
| composer → pyproj | composer 已有 pyproj | ✅ |
| composer → scipy.spatial.Delaunay | 需要新增 scipy（但 scipy 是 scikit-learn 传递依赖）| ✅ |
| forge → 直接读 column | forge 不动用 pyproj / sklearn | ✅ 依赖方向不变 |

## 7. Decomposition & Sequencing

三块按序推进，每块独立 spec→plan→implement：

| 顺序 | 块 | 先决条件 | 产出 |
|------|---|---------|------|
| 1 | Carbon spec 修复 | 无 | `scenario_defaults.yaml` + `carbon_price` 可配；known-issue 测试翻转 |
| 2 | 确认 optimization 架构 | carbon spec 修复 | 一份简短"confirmed"备忘录（不需要新代码，只确认两阶段+13约束工厂不动）|
| 3 | Phase 2 MultiZone | carbon spec + opt 架构确认 | composer OPTICS+管网；forge MultiZoneBuilder 实现；西安单城端到端 |

## 8. Open Questions / Risks

| # | 问题 | 风险等级 | 建议 |
|---|------|---------|------|
| Q1 | OPTICS `max_eps=300m` + `min_samples=50` 在 500K 西安上的实际分区数未知 | 中 | Phase 2 实现时先跑单城实测，若分区数 <<3 或 >>20 调整参数 |
| Q2 | OPTICS 在 500K 点的内存/时间开销 | 中 | OPTICS O(n log n) 但 500K 仍可能数十秒——composer 离线可接受，实测为准 |
| Q3 | noise 点（zone_id=-1）划入哪个 zone | 低 | 实现时用最近 zone centroid 兜底划入 |
| Q4 | `scipy.spatial.Delaunay` 在 composer 是否已有 | 低 | scipy 是 sklearn 传递依赖；没有则显式加 |
| Q5 | carbon_price=80 是否合适西安 | 低 | YAML 可调；MVP 用全国均值 80，后续按城市碳市场价微调 |
| Q6 | `pipe_candidates` 数据量（zone 数² 条）| 低 | 6 zone → 15 条候选管，极小 |

## 9. Spec Self-Review Notes

- **Placeholder scan**：无 TBD/TODO；OPTICS 参数待实测调整已在 Q1 记录为 open question（不是 placeholder）
- **Internal consistency**：D2（OPTICS→composer）与 D3（管网→composer）决策一致；D4（站址→forge）作为投资决策与 D2/D3 明确区分
- **Scope check**：本 spec 是前置设计（carbon + Phase 2 数据流），不包含水力、管径枚举、API 接入、7 城市批量——都在 non-goals
- **Ambiguity check**：`_build_pipes` 签名变更（§6.5）明确推荐方案 2；OPTICS 参数（§6.1）给出具体初始值
