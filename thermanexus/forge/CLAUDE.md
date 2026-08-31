# CLAUDE.md — thermanexus/forge/

离散决策引擎（MILP / 启发式 / 规则 / GIS）——从城市空间数据生成场景 JSON。本文件是 agent 开发 forge/ 模块时的唯一上下文入口。

## 依赖规则

```
forge/ 只依赖:
  - contracts/       (Pydantic models + ModelInput dataclass)
  - physics/         (物理模型 API)
  - data/            (k-medoids 复用 + WeatherData 等)
  - osmnx + shapely  (GIS 几何)
  - HiGHS MILP       (topology_steiner + siting_source)
  - scipy.sparse.csgraph  (siting_substation MST)
  - NumPy
  - PyYAML           (YAML config loading)

forge/ 禁止导入:
  - optimization/    (R11: 通过函数注入接收 solve_fn: Callable——迭代由编排层控制)
  - control/、api/、frontend/
```

## 外部依赖清单

forge/ 从 thermanexus 内部包 import 的确切符号：

| 导入符号 | 来源模块 | 用途 |
|---------|---------|------|
| `Config` | `contracts` | 顶层配置——所有模块 |
| `ModelInput` | `contracts` | 数据注入 dataclass——pipe_sizing.py, diagnostics.py |
| `ZoneConfig` | `contracts` | zone 配置——spatial_clustering.py, classification.py |
| `PipeDef` | `contracts` | 管段定义——topology_candidate.py, pipe_sizing.py |
| `NetworkConfig` | `contracts` | 管网配置——topology 模块 |
| `HeatSourceSite` | `contracts` | 热源站址——siting_source.py |
| `SpatialConfig` | `contracts` | 空间配置——spatial_clustering.py |
| `Building1R1C` | `thermanexus.physics.building` | 1R1C 模型——classification.py（热密度计算） |
| `BuildingParams` | `thermanexus.physics.building` | 建筑参数——classification.py |
| `ARCHETYPES` | `thermanexus.physics.building` | 原型目录——classification.py |
| `PipeSegment` | `thermanexus.physics.network` | 管段物理——network.py（阻力系数计算） |
| `select_typical_days` | `thermanexus.data.clustering` | k-medoids 复用——diagnostics.py |
| `WeatherData` | `thermanexus.data.weather` | 气象数据——diagnostics.py |
| `osmnx.MultiDiGraph` | `osmnx` | OSM 道路网络图——topology_candidate.py |
| `shapely.geometry` | `shapely` | GIS 空间几何——topology_candidate.py, siting_storage.py |
| `HiGHS`（MILP mode） | `pyomo.solvers` | MILP 求解——topology_steiner.py, siting_source.py |
| `scipy.sparse.csgraph` | `scipy` | 最小生成树——siting_substation.py |
| `numpy.ndarray` | `numpy` | 数值数组——spatial_clustering.py, diagnostics.py |

## 模块职责与实现状态

| 模块 | 职责 | 行数 | 状态 |
|------|------|------|------|
| `topology_candidate.py` | Delaunay 三角化 + GIS 过滤 + OSM 道路路径 → 一级网候选管段集 | ~80 | ✅ Sprint 4 |
| `topology_steiner.py` | Steiner MILP 从候选集选最优一级网拓扑子集 | ~120 | ✅ Sprint 5 |
| `topology_secondary.py` | NSGA-II 二次网（intra-zone）拓扑 + 管径联合优化——每 zone 独立，MST 连通性修复 | ~1050 | ✅ 2026-08 |
| `surrogate_mlp.py` | MLP 代理模型——加速 NSGA-II LP 评估（<1ms），DoE 采样 + 训练 + 校准 | ~910 | ✅ 2026-08 |
| `siting_source.py` | 热源站选址 MILP——per-zone 独立，Z 个 MILP 全并发 | ~80 | ✅ Sprint 5 |
| `siting_substation.py` | 热力站 MST 枚举——top 3 排名 | ~50 | ✅ Sprint 3 |
| `siting_storage.py` | 储热站 GIS 叠加——PTES/BTES/ATES 空间可行性 | ~30 | ✅ Sprint 4 |
| `spatial_clustering.py` | OPTICS 空间分区 + 密度系数 | ~120 | ✅ Sprint 5 |
| `classification.py` | 多范式规则引擎——三输入 → 三范式标签 | ~60 | ✅ Sprint 4 |
| `pipe_sizing.py` | 离散管径枚举——逐管段多场景比选（solve_fn 注入） | ~100 | ✅ Sprint 3 |
| `pipe_diameter.py` | 经济比摩阻选径纯函数（backlog #4——供热工程 §9.6，DN 至 1600，双指标校核） | ~140 | ✅ 2026-08 |
| `pipe_cost.py` | 随管径直埋管道全包造价纯函数（backlog #5，2026-08-22 升级——幂律 `1.9829·D^1.2`，行业基准拟合 R²=0.997） | ~80 | ✅ 2026-08 |
| `diagnostics.py` | HI + 聚合误差审计 + Leiden 交叉验证（solve_fn 注入） | ~180 | ✅ Sprint 5 |
| `scenario_builder.py` | composer npz+gpkg+meta → ScenarioModel JSON (loaders + SingleZoneBuilder + MultiZoneBuilder 分区 + 管径选径 + legacy 装配) | ~1100 | ✅ Phase 2 |

## 公开接口

| 导出符号 | 来源模块 | 消费方 |
|---------|---------|--------|
| `CandEdge`（dataclass） | `thermanexus.forge.topology_candidate` | topology_steiner.py, pipe_sizing.py |
| `generate_candidate_pipes(centroids, existing, road_graph) → list[CandEdge]` | `thermanexus.forge.topology_candidate` | 编排层 |
| `select_topology_steiner(candidates, existing, flow_est, redundant) → list[CandEdge]` | `thermanexus.forge.topology_steiner` | 编排层 |
| `select_heat_source_sites(zone_id, candidates, existing, flow_est) → list[SelectedSite]` | `thermanexus.forge.siting_source` | 编排层 |
| `suggest_substation_location(clusters, candidates, distance_fn) → list[RootCandidate]` | `thermanexus.forge.siting_substation` | 编排层 |
| `check_storage_feasibility(zone_id, storage_type, gis_layers) → StorageFeasibilityReport` | `thermanexus.forge.siting_storage` | 编排层 |
| `suggest_zone_partitioning(locations, min_samples, xi, max_eps) → ZonePartitioningSuggestion` | `thermanexus.forge.spatial_clustering` | 编排层 |
| `density_coefficient(locations, labels) → dict[int, float]` | `thermanexus.forge.spatial_clustering` | classification.py |
| `classify_zone(zone_id, heat_density, density_coeff, has_existing) → ParadigmLabel` | `thermanexus.forge.classification` | 编排层 |
| `classify_all_zones(zones, heat_densities, ...) → list[ParadigmLabel]` | `thermanexus.forge.classification` | 编排层 |
| `enumerate_pipe_diameters(pipes, config, input, solve_fn, ...) → dict` | `thermanexus.forge.pipe_sizing` | 编排层 |
| `size_pipe_diameter_mm(load_mw, supply_C, return_C, ...) → float` | `thermanexus.forge.pipe_diameter` | scenario_builder.py, 编排层 |
| `optimize_secondary_network(zone_id, buildings, entries, candidates, ...) → SecondaryTopologyResult` | `thermanexus.forge.topology_secondary` | scenario_builder.py |
| `generate_secondary_candidates(buildings, entries, coords, ...) → list[tuple]` | `thermanexus.forge.topology_secondary` | scenario_builder.py |
| `SurrogateMLP` (class) | `thermanexus.forge.surrogate_mlp` | topology_secondary.py |
| `train_surrogate(surrogate, X, Y, ...) → SurrogateMLP` | `thermanexus.forge.surrogate_mlp` | topology_secondary.py |
| `predict(surrogate, features) → ndarray` | `thermanexus.forge.surrogate_mlp` | topology_secondary.py |
| `pipe_cost_CNY_per_m(diameter_mm, ...) → float` | `thermanexus.forge.pipe_cost` | 待接入：backlog #1 管容成本 / 选径经济性（零调用方，本次规格要求） |
| `audit_homogeneity(demand, labels) → HomogeneityReport` | `thermanexus.forge.diagnostics` | 编排层 |
| `audit_aggregation_error(config, input, solve_fn, ...) → AggregationAuditReport` | `thermanexus.forge.diagnostics` | 编排层 |
| `cross_validate_leiden(demand_corr, adjacency, optics_labels) → LeidenReport` | `thermanexus.forge.diagnostics` | 编排层 |
| `build_scenario_from_composer(city, builder=SingleZoneBuilder) -> ScenarioModel` | `thermanexus.forge.scenario_builder` | API / CLI |
| `ScenarioBuilder / SingleZoneBuilder / MultiZoneBuilder` | `thermanexus.forge.scenario_builder` | Phase 2 扩展 |

## 上下文引用

- 全局约定 → [CLAUDE.md](../../CLAUDE.md)（Layer 0）
- contracts → [contracts/CLAUDE.md](../../contracts/CLAUDE.md)
- data → [thermanexus/data/CLAUDE.md](../data/CLAUDE.md)
- physics → [thermanexus/physics/CLAUDE.md](../physics/CLAUDE.md)
