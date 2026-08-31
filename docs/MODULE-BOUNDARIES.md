# MODULE BOUNDARIES — 模块边界与数据契约

本项目采用分层单向依赖架构。本文档记录每个模块的输入、输出、数据/中间文件，为开发与代码审查提供契约参考。

> 架构原则：
> - `contracts/` 是依赖图的根节点，零项目内部依赖（纯 Pydantic）
> - `thermanexus/physics/` 是纯物理计算层，零 Pyomo 依赖
> - `thermanexus/optimization/` 不直接 import `data/` 或 `forge/`，数据通过 `ModelInput` 注入
> - `thermanexus/analysis/` 是纯后处理，输入 `SolveResult` dataclass，非 Pyomo 模型
> - `composer/` 与 `thermasim/` 是独立分支，与 `thermanexus/` 零交叉依赖
> - `orchestration/` 是唯一组合点：thermanexus + thermasim 互不 import，由 orchestration 进程内组合（唯一后端 :8002）

---

## 全栈数据流总图

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                           外部数据源 (External)                                   │
│  OSM PBF · GBA GeoJSON/JSON · CNKI CSV · xauat JSON · Open-Meteo API           │
└───────┬──────────────────────────────────────────────────────────────────────────┘
        │
   ┌────▼────┐  build-db-cnki.py  ┌──────────────────────────────────────────┐
   │scripts/ │  build-db-xauat.py │  data/processed/*.db (SQLite + Git LFS)  │
   │建库脚本  │  extract_cities.py │  data/processed/osm/*.osm.pbf             │
   └────┬────┘                    └──────────────────────────────────────────┘
        │
   ┌────▼─────────────────────────────────────────────────────────────────────┐
   │                            composer/ (单注入点)                            │
   │  gba_reader + osm_reader → building_factory → zone_partition            │
   │  → connector → validation → gpkg_writer + meta_writer + matrix_writer   │
   │  → data/composed/city/{C}/{C}.gpkg + _meta.json + .npz + cities.json    │
   └────┬──────────────────────────────────┬──────────────────────────────────┘
        │ tile.py (tippecanoe + pmtiles)   │
        ▼                                  ▼
   frontend/public/data/city/{C}/     forge/scenario_builder.py
   {C}.pmtiles + _meta.json           → ScenarioModel
                                           │
                                      ┌────▼────────────────────────────────────┐
                                      │  ScenarioModel JSON (self-contained)    │
                                      │  data/config/{scenario_id}.json          │
                                      └────┬────────────────────────────────────┘
                                           │ contracts.scenario.scenario_to_config()
                                           │ thermanexus/data/pipeline.run_scenario_pipeline()
                                           ▼
                                      ┌────────────────────────────────────────┐
                                      │  ModelInput (NumPy dataclass)          │
                                      │  {demand, T_ambient, solar, price, ...}│
                                      └────┬───────────────────┬──────────────┘
                                           │                   │
                              ┌────────────▼──────────┐  ┌─────▼──────────────┐
                              │ optimization/          │  │ control/            │
                              │  LP + HiGHS → SolveResult│ │  MPC + TFT + ResMLP │
                              └────────────┬──────────┘  └─────┬──────────────┘
                                           │                   │ ControlCommand
                                           ▼                   ▼
                              ┌────────────────────┐  ┌──────────────────────┐
                              │ analysis/           │  │ thermasim/            │
                              │  纯后处理指标        │  │  2R1C + 非线性水力    │
                              │  LCOH/Pareto/㶲...  │  │  → Observation        │
                              └────────────┬───────┘  └─────┬──────────────┘
                                           │                │
                                           ▼                ▼
                              ┌──────────────────────────────────────────────┐
                              │  orchestration/api/ (:8002)——唯一后端服务      │
                              │  /optimize /operation /pareto /mpc /scenario │
                              │  /pipeline/run /simulate/* /hydraulic        │
                              │  /validate /network /compare /diagnostics    │
                              │  /sensitivity /scenario/forge /llm/chat      │
                              └──────────────────────┬───────────────────────┘
                                                     │ HTTP (Next.js rewrites /api/*)
                                                     ▼
                              ┌──────────────────────────────────────────────┐
                              │  frontend/ (Next.js 16 + Recharts + deck.gl) │
                              │  lib/api.ts → HTTP    lib/city-data.ts → 静态 │
                              └──────────────────────────────────────────────┘
```

---

## 数据目录结构

```
data/
├── raw/                                    ← 不可复现的原始数据（手动管理）
│   ├── statistical-data-cnki/              ← CNKI 国家统计局 CSV
│   └── buildingdata-xauat/                 ← 西建大气象平台 JSON
├── processed/                              ← 由 scripts/ 构建，Git LFS 跟踪
│   ├── statistical-data-cnki.db            ← 105 指标 / 378 地域 / 175101 行
│   ├── buildingdata-xauat.db               ← 1045 站气象/气候区/典型年
│   ├── osm/                                ← 城市 OSM PBF 提取
│   │   └── {pinyin}.osm.pbf
│   └── cmab/                               ← CMAB 预处理 (可选)
├── composed/                               ← composer 产出
│   ├── cities.json                         ← 城市索引
│   └── city/{C}/
│       ├── {C}.gpkg                        ← GeoPackage (6 图层)
│       ├── {C}_meta.json                   ← 非空间元数据
│       ├── {C}.npz                         ← 数值矩阵 (压缩)
│       └── {C}_columns.json                ← 矩阵列定义
├── derived/                                ← thermanexus 运行产物 + 缓存
│   └── {scenario_id}/
│       ├── sources.json                    ← 热源配置 (forge 写入)
│       ├── pipes.json                      ← 管网配置
│       ├── storage.json                    ← 储能配置
│       ├── network.json                    ← 网络拓扑
│       └── *.parquet / *.json              ← data/persistence.py 缓存
├── config/                                 ← 配置与场景
│   ├── scenarios.yaml                      ← 场景注册表
│   ├── scenario_defaults.yaml              ← forge 默认值
│   ├── training.yaml                       ← NN 训练超参
│   └── {scenario_id}.json                  ← 单场景 ScenarioModel
└── external/                               ← 手工维护的参考数据
    ├── techno_economic.json                ← 技术经济参数目录
    ├── station_coords.json                 ← 气象站坐标
    └── gba/                                ← GBA 建筑数据 (外部下载)
models/                                     ← NN 模型产物
├── load_forecast.onnx                      ← TFT 负荷预测 (~12.5 MB fp16)
├── mpc_policy.onnx                         ← ResMLP 策略网络 (~2.6 MB fp16)
└── best_model.pt                           ← PyTorch checkpoint
```

---

## 1. `contracts/` — 共享数据契约

**依赖**：零项目内部依赖（纯 Pydantic v2 + NumPy + stdlib）
**被消费方**：thermanexus、thermasim、composer 三方

### 模块清单

| 文件 | 公开 API | 输入 | 输出 | 数据文件读 | 数据文件写 |
|---|---|---|---|---|---|
| `scenario.py` | `ScenarioModel`, `Config`, `scenario_to_config()`, `load_techno_economic()` | Scenario JSON → Pydantic 反序列化 | `ScenarioModel` 实例; `Config` 扁平配置 | `data/external/techno_economic.json` | — |
| `physical.py` | `BuildingRecord`, `Demographics`, `WeatherProfile`, `EnergyPriceProfile`, `SystemParams`, `gb50736_zone_name()` | 构造函数参数（GBA/OSM/CNKI 数据） | Pydantic 模型实例 | — | — |
| `sim_spec.py` | `SimSpec`, `DerivedDesign`, `RCParams`, `scenario_to_sim_spec()`, `scenario_to_derived()`, `envelope_to_rc()` | `ScenarioModel`, capacities dict, `TechnoEconomicConfig` | `SimSpec`, `DerivedDesign`, `RCParams` | — | — |
| `model_input.py` | `ModelInput`, `validate_shapes()`, `slice_time()` | NumPy arrays + index lists | `ModelInput` dataclass | — | — |
| `boundary.py` | `WeatherProfile`, `DemandProfile`, `ElectricityPriceCurve`, `GeneratedScenario` | — | 边界数据格式定义 | — | — |
| `mpc.py` | `ControlCommand`, `NoiseFlags`, `Observation` | — | MPC 控制协议 | — | — |
| `archetypes.py` | `ARCHETYPES`, `ARCHETYPES_ZONE_AGGREGATED` | — | 6 建筑原型参数目录（硬编码） | — | — |
| `fingerprint.py` | `stable_hash()` | 任意可散列参数 | 64-bit hex string | — | — |

### 关键类型层次

```
ScenarioModel (根)
  ├── ScenarioMeta, HeatingSeason, TemporalConfig, ComfortConfig
  ├── ZoneConfig → BuildingArchetypeRef
  ├── HeatSourceSite → SourceParams → TechnologyOverride
  ├── StorageParams, PipeDef, NetworkConfig, SpatialConfig
  ├── FuelPrices, EconomicParams, OptimizationConfig
  └── TechnologyConfig → TechnoEconomicConfig (外部目录)
```

---

## 2. `thermanexus/physics/` — 物理组件模型

**依赖**：仅 `contracts/` + NumPy（零 Pyomo 依赖）
**被消费方**：data/、optimization/、control/、forge/

**边界约定**：physics 输出结构化系数的 dataclass，由 `optimization/constraints/` 读取并写入 Pyomo Param/Var/Constraint。physics 不 import Pyomo。

| 文件 | 公开 API | 输入 | 输出 | 关键定义 |
|---|---|---|---|---|
| `building.py` | `BuildingParams`, `Building1R1C`, `ARCHETYPES` | `BuildingParams`, `ZoneConfig` | `heat_demand() → float`; `demand_profile()` | 1R1C 稳态热平衡; 常量 `CP_AIR`, `RHO_AIR`, `RHO_CP` |
| `heat_source.py` | `HeatSource` (ABC) + 8 子类 + `from_params()` | `SourceParams` | 热源实例 | `efficiency()`, `max_load()`, `min_load()`, `ramp_rate()`, `feasible_region() → ConvexHull`; 子类: CoalCHP, GasBoiler, ElectricBoiler, AirSourceHP, GroundSourceHP, WaterSourceHP, SolarThermal, IndustrialWasteHeat, BiomassBoiler |
| `storage.py` | `ThermalStorage` (ABC) + 5 子类 + `from_params()` | `StorageParams` | 储热实例 | `rte()`, `self_discharge_rate_per_h()`, `soc_bounds()`, `from_params()`; 子类: TankStorage, PitStorage, BoreholeStorage, AquiferStorage, ThermochemicalStorage |
| `network.py` | `PipeSegment`, `DistrictHeatingNetwork`, `HydraulicFeasibilityReport`, `ThermalInertiaCoeffs`, `HydraulicInput`, `PipeViolation`, `HydraulicCheckReport`, `check_hydraulic_feasibility` | `PipeDef`, `NetworkConfig` | 管段物理系数 + 图拓扑 + Hardy-Cross 水力校核（原 forge/hydraulic_checker.py） | `heat_loss_coeff`, `pressure_loss_coeff`, `delay_timesteps`, `hydraulic_feasibility`, `pump_power`, `check_hydraulic_feasibility()` |
| `piecewise.py` | `PiecewiseLinear1D/2D`, `ConvexHull`, `SegmentedPipe`, `TwoNodeStorage` | 物理参数（断点、网格、顶点） | PWL 数据类，`evaluate()` 纯 NumPy | 5 种分段线性化纯数据类，零 Pyomo |
| `distribution.py` | `SecondaryNetwork` | building + pipe dataclass | 树/图拓扑判别（零 Pyomo，约束迁入 _tree.py） | `is_tree()`, `parent_child_order()`, `node_flow_balance()` |
| `capture_unit.py` | `CarbonCaptureUnit` | 捕集配置 | 再生热/电耗/热回收系数（零 Pyomo，约束迁入 _capture.py） | `heat_demand_mw()`, `electricity_demand_mw()`, `recovered_heat_mw()` |

**依赖拓扑**：`piecewise` → `building` → `heat_source` + `storage` → `network` → `distribution` + `capture_unit`

---

## 3. `thermanexus/data/` — 数据管线

**依赖**：`contracts/` + `physics/` + NumPy/pandas/scikit-learn
**被消费方**：`orchestration/api/routes/`（通过 pipeline.py → ModelInput）、forge/、scripts/

| 文件 | 公开 API | 输入 | 输出 | 数据文件读 | 数据文件写 |
|---|---|---|---|---|---|
| `weather.py` | `WeatherData`, `load_weather()`, `plane_irradiance_*()`, `degree_hours()` | `lat, lon, year, season_start, season_end` | `WeatherData(T_out, GHI/DNI/DHI, humidity, wind, ground_temp)` | Open-Meteo API（降级合成 fallback）；LRU 缓存 | — |
| `demand.py` | `generate_demand_profiles()` | `ZoneConfig[]`, `WeatherData`, 1R1C params | `demand_dict = {zone_id: ndarray[T]}` | — | — |
| `demand_source.py` | `DemandSource` (ABC) + `PhysicsDemandSource` + `HistoricalDemandSource` + `HybridDemandSource` | 配置或文件路径 | `generate() → demand_dict` | CSV/Parquet (`HistoricalDemandSource`) | — |
| `clustering.py` | `select_typical_days()`, `select_typical_days_optics()`, `compute_cluster_weights()` | `demand_2d: ndarray[T×Z]`, `n_clusters` | `(medoid_indices, weights)` | — | — |
| `io.py` | `load_scada_csv()`, `load_scada_parquet()`, `clean_scada_data()`, `validate_scada_schema()` | SCADA 文件路径 | 清洗后 `pd.DataFrame` | SCADA CSV/Parquet | — |
| `calibration.py` | `calibrate_building_params()` | `T_out, I_solar, Q_measured, prior` | `BuildingParams` | — | — |
| `station_registry.py` | `load_station_coords()`, `station_to_latlon()` | station_id | `(lat, lon)` | `data/external/station_coords.json` | — |
| `persistence.py` | `save_*/load_*_cache()`, `pipeline_hash()`, `clear_*_cache()`, `list_cached_scenarios()` | 数据对象 | — | `data/derived/{scenario_id}/` | `data/derived/{scenario_id}/` (parquet + JSON) |
| `pipeline.py` | `assemble_model_input()`, `run_scenario_pipeline()`, `PipelineResult` | `Config`, `scenario_id` | `PipelineResult(config, model_input, weather, demand_dict, cluster_result, scenario_id)` | `data/config/scenarios.yaml`, scenario JSON, `techno_economic.json`, 缓存 | 缓存文件 |

### 管线流程

```
weather → demand → clustering → slice 到典型日(288h) → assemble_model_input → ModelInput
                                                                         ↓
                                                                   缓存写入 data/derived/{scenario_id}/
```

---

## 4. `thermanexus/forge/` — 离散决策引擎

**依赖**：`contracts/` + `physics/` + `data/` + GIS 库 + HiGHS MILP
**被消费方**：编排层、`orchestration/api/routes/`（通过 `scenario_builder.py`）

**边界约定**：forge 通过 `solve_fn: Callable` 参数注入调用 optimization/，不直接 import。

| 文件 | 公开 API | 输入 | 输出 | 数据文件读 | 数据文件写 |
|---|---|---|---|---|---|
| `scenario_builder.py` | `ScenarioBuilder`, `SingleZoneBuilder`, `MultiZoneBuilder`, `build_scenario_from_composer()`, `_load_scenario_defaults()` | city name, builder class, defaults_yaml, city_dir | `ScenarioModel` | `.npz`, `_meta.json`, `.gpkg` (pipe_candidates), `data/config/scenario_defaults.yaml` | — |
| `compose_output.py` | `ComposeOutput`, `from_directory()` | city, city_dir | `ComposeOutput` (NPZ + meta + GPKG 管候选) | `.npz`, `_meta.json`, `.gpkg` | — |
| `siting_source.py` | `HeatSourceCandidate`, `SelectedSite`, `select_heat_source_sites()` | zone_id, candidates, existing, flow_est | `SelectedSite[]` | — | — |
| `siting_storage.py` | `StorageFeasibilityReport`, `check_storage_feasibility()` | zone_id, storage_type, gis_layers | `StorageFeasibilityReport` | — | — |
| `siting_substation.py` | `BuildingCluster`, `RootCandidate`, `suggest_substation_location()` | clusters, candidates, distance_fn | `RootCandidate[]` (Top 3, Dijkstra) | — | — |
| `classification.py` | `ParadigmLabel`, `classify_zone()`, `classify_all_zones()`, `classify_microgrid_clusters()` | zone_id, heat_density, density_coeff, has_existing | `ParadigmLabel` | — | — |
| `topology_steiner.py` | `select_topology_steiner()` | candidates, existing, flow_est, redundant | `CandEdge[]` 最优子集 (Steiner MILP) | — | — |
| `topology_candidate.py` | `CandEdge`, `generate_candidate_pipes()` | centroids, existing, road_graph | `CandEdge[]` (Delaunay + GIS 滤水) | — | — |
| `spatial_clustering.py` | `ZonePartitioningSuggestion`, `suggest_zone_partitioning()`, `density_coefficient()` | locations, min_samples, xi, max_eps | `ZonePartitioningSuggestion` (OPTICS) | — | — |
| `pipe_sizing.py` | `enumerate_pipe_diameters()` | pipes, Config, ModelInput, solve_fn | dict（离散管径枚举） | — | — |
| `diagnostics.py` | `HomogeneityReport`, `AggregationAuditReport`, `LeidenReport`, `audit_*()`, `cross_validate_leiden()` | demand, labels, Config, ModelInput, solve_fn | 三种诊断报告 | — | — |
| **`derived_writer.py`** | `write_derived()` | ScenarioModel, capacities, out_dir, catalogue | — | — | **`data/derived/{id}/{sources,pipes,storage,network}.json`** |

> ⚠️ `derived_writer.py` 是 **thermanexus → thermasim 的物理桥梁**：产出的 `data/derived/{scenario_id}/*.json` 被 thermasim 消费构建 `DerivedDesign`。
>
> **迁移记录**：`hydraulic_checker.py` 已于 2026-07-28 从 forge/ 迁入 `physics/network.py`（纯物理计算，零 Pyomo 依赖）。

---

## 5. `thermanexus/optimization/` — LP 优化引擎

**依赖**：`contracts/` + `physics/` + Pyomo + HiGHS（纯 LP + SOS2，零 MILP）
**被消费方**：`orchestration/api/`、`control/mpc.py`（LP fallback）、forge/（通过 solve_fn injection）

| 文件 | 公开 API | 输入 | 输出 | 关键定义 |
|---|---|---|---|---|
| `_base_model.py` | `_build_base_model(config, input, constraint_names)` | `Config + ModelInput + str[]` | `ConcreteModel`（Sets/Params/Vars + dispatch 激活约束） | 通用 LP 框架，被 investment/operation/MPC 复用 |
| `investment.py` | `build_investment_model(config, input)` | `Config + ModelInput`（典型日切片） | `ConcreteModel`（含 `x_new` 容量变量） | 容量规划 LP |
| `operation.py` | `build_operation_model(config, input, capacities)` | `Config + ModelInput`（全季节）+ 投资容量 | `ConcreteModel`（固定 `x_capacity`） | 全季节调度验证 LP |
| `objectives.py` | `build_cost_objective()`, `build_emission_objective()` | `ConcreteModel + Config` | 在 model 上 set Objective | 费用最小化 / 排放最小化 |
| `solver.py` | `SolveResult`, `DispatchResult`, `solve()`, `solve_with_hydraulic_feedback()`, `extract_dispatch()` | `ConcreteModel + objective + timeout` | `SolveResult(status, objective, solver_time_s, slack_report, dual_values)` | HiGHS 求解器封装 |
| `pareto.py` | `run_epsilon_constraint()`, `filter_pareto_set()`, `merge_pareto_frontiers()` | `Config + ModelInput + n_points` | `SolveResult[]` (Pareto 前沿) | ε-约束法 |
| `warmstart.py` | `WarmStartBasis`, `WarmStartResult`, `DemandPCA`, `encode_optimal_basis()` | model → 基解 / PCA 基文件 | 基解 / PCA 基文件 | PCA 基: `save()`/`load()` |
| `benchmarks.py` | `run_persistence_benchmark()`, `compute_gap()` | Config + ModelInput + capacities | dict | 运行验证 + 对比 gap |

### constraints/ — 约束工厂（16 文件，`@register` 自动注册）

| 文件 | 约束名 | 说明 |
|---|---|---|
| `_capacity.py` | C1 | 容量上下限 |
| `_thermal_balance.py` | C2 | 热平衡 |
| `_storage.py` | C3 | 储能动态 |
| `_network.py` | C4 | 管网水力热力 |
| `_ramp.py` | C5 | 爬坡速率 |
| `_supply_temp.py` | C6 | 供水温度 |
| `_comfort.py` | C7 | 室内舒适度（仅运行 LP） |
| `_tree.py` | C8 | 支状网树约束 |
| `_carbon_capture.py` | C9 | 碳捕集 |
| `_siting.py` | C10 | 选址互斥 |
| `_electric_balance.py` | C11 | 电平衡 |
| `_high_grade.py` | C12 | 高品位能源利用 |
| `_seasonal_storage.py` | C13 | 季节性储能（仅投资 LP） |
| `_retrofit.py` | — | 既有建筑改造 |
| `_capture.py` | C9 | 碳捕集寄生热 + 热回收（从 physics/capture_unit.py 迁入） |
| `_carbon_capture.py` | — | 碳捕集经济（Sprint 5 占位） |
| `_piecewise.py` / `_chp*.py` | — | 分段线性 / CHP 耦合 |
| `_biomass.py` / `_min_uptime.py` | — | 生物质 / 最小运行时间 |

### 约束激活集

```python
INVESTMENT_CONSTRAINTS = [C1, C2, C3, C4, C5, C6, C8, C10, C11, C12, C13]  # 11 项（C9 仅运行 LP）
OPERATION_CONSTRAINTS  = [C1, C2, C3, C4, C5, C6, C7, C8, C9, C10, C11, C12]  # 12 项（含 comfort + carbon_capture）
```

### SolveResult 定义

```python
@dataclass
class SolveResult:
    status: str                        # "optimal" | "infeasible" | "timeout" | "error"
    objective: float | None = None     # 年化总成本 [万元] 或排放 [tCO₂]
    solver_time_s: float = 0.0
    slack_report: dict[str, float] | None = None
    dual_values: dict[str, float] | None = None
    termination_condition: str = ""

@dataclass
class DispatchResult:
    """extract_dispatch() 的返回值——零 Pyomo 依赖的调度快照。"""
    capacities: dict[str, dict[str, float]]          # source → zone → MW
    dispatch: dict[str, dict[str, list[float]]]      # source → zone → [MW] per T
    storage_capacities: dict[str, dict[str, float]]  # storage → zone → MWh
    storage_soc: dict[str, dict[str, list[float]]]   # storage → zone → [MWh] per T
```

---

## 6. `thermanexus/control/` — MPC + 神经网络

**依赖**：`contracts/` + `physics/` + `optimization/` + PyTorch + ONNX Runtime（训练时）
**被消费方**：`orchestration/api/routes/mpc.py`

### 推理链

```
state + weather → LoadForecasterTFT (72h→48h) → MPCPolicy ResMLP (80→30) → Projection LP → 执行
                                                                        ↕ LP fallback（全模型 <0.5s）
```

| 文件 | 公开 API | 输入 | 输出 | 数据文件读 | 数据文件写 |
|---|---|---|---|---|---|
| `mpc.py` | `MPCController`, `MPCState`, `MPCStepResult`, `step()`, `run_simulation()` | SimSpec, weather, ONNX 路径, mode (LP/NN) | `MPCStepResult`, `Observation` | `models/load_forecast.onnx`, `models/mpc_policy.onnx` | — |
| `forecast.py` | `LoadForecasterTFT`, `QuantileForecast`, `train_tft()`, `_make_dummy_forecast_onnx()` | 过去 72h 负荷+温度 (推理); Config+epochs (训练) | `QuantileForecast {P10,P50,P90}[48]` | `models/load_forecast.onnx`, `data/config/training.yaml` | ONNX 模型 |
| `train.py` | `MPCPolicy`, `train_mpc_policy()`, `_make_dummy_policy_onnx()` | 训练配置 (推理); Config+n_samples+epochs (训练) | `predict(state ~80 → dispatch ~30)` | `data/config/training.yaml` | `models/best_model.pt`, ONNX, `checkpoints/epoch=*.ckpt` |
| `projection.py` | `project_to_feasible()` | dispatch_raw, MPCState, Config, ModelInput(48h) | 可行 dispatch dict | — | — |

### ONNX 模型

| 文件 | 用途 | 大小 | 架构 |
|---|---|---|---|
| `models/load_forecast.onnx` | TFT 负荷预测 | ~12.5 MB (fp16) | 4 attn heads, 4 layers, hidden=256 |
| `models/mpc_policy.onnx` | ResMLP 策略网络 | ~2.6 MB (fp16) | 5 residual blocks, hidden=512, GELU |

---

## 7. `thermanexus/analysis/` — 后处理分析

**依赖**：仅 `contracts/` + NumPy（纯函数，零 Pyomo 依赖）
**被消费方**：`orchestration/api/`、`frontend/charts/`（通过 HTTP）

**统一签名**：`(dict (SolveResult-like) + Config) → 数值/dict/dataclass`

| 文件 | 公开 API | 输入 | 输出 |
|---|---|---|---|
| `economics.py` | `CostBreakdown`, `levelized_cost_of_heat()`, `cost_breakdown()`, `decompose_marginal_price()` | `SolveResult + Config` | `CostBreakdown(capex, fuel, electricity, carbon, total)`, LCOH float |
| `emissions.py` | `total_emissions()`, `emission_intensity()` | `SolveResult + Config` | float (tCO₂, tCO₂/MWh) |
| `metrics.py` | `capacity_factor()`, `renewable_penetration()`, `thermal_homogeneity_index()`, `storage_utilization()` | `dispatch + capacities` | dict |
| `quality.py` | `comfort_satisfaction_hours()`, `temperature_volatility()`, `overshoot_frequency()`, `coupling_strength()` | `T_indoor, bounds` | dict |
| `exergy.py` | `exergy_efficiency_by_grade/tech/period()`, `grade_time_map()`, `tces_charging_penalty()`, `high_grade_utilization()` | `SolveResult + Config` | dict + `GradeTimeMatrix` |
| `energy_quality.py` | `heating_load_quality_coeff()`, `heat_pump_quality_coeff()`, `solar_thermal_quality_coeff()`, `biomass_chp_quality_coeff()`, `waste_heat_quality_coeff()`, `system_exergy_efficiency()` | 状态变量 | 品质系数 float |
| `decision.py` | `knee_point()`, `topsis()` | `ParetoPoint[]` | int (knee index), int[] (ranking) |
| `sensitivity.py` | `parametric_sweep()` | `param_name, values[], config, solve_fn` | list[dict] |
| `explain.py` | `explain_binding_constraints()` | `SolveResult + Config` | list[str]（自然语言） |
| `capture.py` | `MACCurve`, `marginal_abatement_cost()`, `heat_recovery_contribution()`, `carbon_break_even()` | Pareto / 捕集结果 | `MACCurve`, float |
| `coupling_diagnostics.py` | `coupling_tightness()`, `binding_constraints()` | SolveResult | dict |
| `demand_flexibility.py` | `flexibility_utilization()`, `implicit_demand_response_potential()` | dispatch | dict |
| `exergy_storage.py` | `exergy_loss_in_storage_cycle()` | storage dispatch | float |
| `partitioning.py` | `spectral_partition()` | 需求矩阵 | labels |
| `spatial_efficiency.py` | `spatial_coverage_efficiency()`, `compute_zone_area_estimate()` | 空间数据 | float |
| `storage_bound.py` | `storage_capacity_lower_bound()` | 需求曲线 | float |

---

## 8. `orchestration/api/` — 唯一后端 FastAPI 薄封装（端口 8002）

**依赖**：`orchestration/core/` + `orchestration/backends/` + `thermanexus/` + `thermasim/`（进程内）+ `contracts/` + FastAPI + ONNX Runtime（零业务逻辑，所有计算委托之）
**被消费方**：`frontend/`（HTTP，唯一后端）

### 代码模块

| 文件 | 内容 | 数据文件读 | 数据文件写 |
|---|---|---|---|
| `main.py` | FastAPI app factory, CORS, lifespan (ONNX load), 路由注册 | `models/load_forecast.onnx`, `models/mpc_policy.onnx`（启动时加载到 ONNX Runtime） | — |
| `schemas.py` | Pydantic request/response models（`alias_generator=to_camel`；合并自原 thermanexus/api + thermasim/api schemas） | — | — |
| `routes/_paths.py` | 场景路径 re-export（实现于 `thermanexus/data/paths.py`） | `data/derived/{scenario_id}/scenario.json` | — |
| `routes/scenario.py` | CRUD `/scenario`（注册表 `data/config/scenarios.yaml` + 场景文件） | `data/config/scenarios.yaml`, `data/derived/{scenario_id}/scenario.json` | 同左 |
| `routes/compose.py` | POST + GET `/scenario/compose` | `data/composed/city/{C}/{C}_meta.json` | — |
| `routes/forge.py` | POST `/scenario/forge` | composer 产出 | — |
| `routes/simulate.py` | `/scenario/generate`、`/simulate/init`、`/simulate/step`（in-process thermasim 引擎） | `data/derived/{scenario_id}/*.json` | — |
| `routes/optimize.py` | POST `/optimize`（委托 `orchestration/core/planning.run_full_optimize_pipeline`） | `data/derived/{scenario_id}/scenario.json` | — |
| `routes/operation.py` | POST `/operation`（委托 `run_operation_pipeline`） | 同左 | — |
| `routes/pareto.py` | POST `/pareto`（委托 `run_pareto_pipeline`） | 同左 | — |
| `routes/mpc.py` | POST `/mpc/run`（委托 `run_mpc_closed_loop_pipeline`） | 同左 + ONNX models | — |
| `routes/pipeline.py` | POST `/pipeline/run` + GET `/pipeline/status/{run_id}`（后台任务 + 轮询） | 同左 | `data/derived/{scenario_id}/runs/` |
| `routes/hydraulic.py` | POST `/hydraulic` + `/hydraulic/stream`（水力校核，SSE 流） | — | — |
| `routes/validate.py` | POST `/validate`（LP vs 仿真对比校验） | — | — |
| `routes/network.py` | GET `/network/{scenario_id}`（管网拓扑结果） | — | — |
| `routes/compare.py` | POST `/compare`（三路线对比） | — | — |
| `routes/diagnostics.py` | POST `/diagnostics`（约束违规/源利用率/异常列表） | — | — |
| `routes/sensitivity.py` | POST `/sensitivity`（参数敏感性扫描） | — | — |
| `routes/llm.py` | POST `/llm/chat` | — | — |

### HTTP 端点

| 路由 | 方法 | 请求体 | 响应 | 核心调用链 |
|---|---|---|---|---|
| `/health` | GET | — | `{"status": "ok"}` | — |
| `/scenario` | GET | — | `ScenarioMeta[]` | registry YAML → JSON |
| `/scenario` | POST | `ScenarioModel` | `{"id": str}` | JSON → ScenarioModel → 持久化 |
| `/scenario/{id}` | GET/PUT/DELETE | ScenarioModel / —（GET 支持 `?format=yaml`） | ScenarioModel / ok | 文件 CRUD |
| `/scenario/compose` | POST | `{"city": str, "force": bool}` | `{"job_id": str}` (202) | 后台任务: composer |
| `/scenario/compose/{job_id}` | GET | — | `ComposeStatus` | 轮询 |
| `/scenario/forge` | POST | `{"city": str, "builder": ...}` | `ForgeResponse`（可编辑草稿，不落盘） | composer 产出 → ScenarioModel |
| `/scenario/generate` | POST | `GenerationParams` | `GeneratedScenario` | thermasim generation（in-process） |
| `/simulate/init` | POST | `SimulateInitRequest` | `Observation`（72h 暖机） | in-process 引擎（单槽） |
| `/simulate/step` | POST | `ControlCommand` | `Observation`（当前态） | in-process 引擎 step |
| `/optimize` | POST | `{"scenario_id": str}` | `OptimizeResult` | core/planning → investment LP → analysis |
| `/operation` | POST | `{"scenario_id": str}` | `OperationResult` | core/planning → operation LP |
| `/pareto` | POST | `{"scenario_id": str, "n_points": int}` | `ParetoResponse` | core/planning → run_epsilon_constraint() |
| `/pipeline/run` | POST | `{"scenario_id": str, "stages": {...}}` | `{"run_id": str}` (202) | asyncio 后台任务 → core/pipeline |
| `/pipeline/status/{run_id}` | GET | — | `PipelineRun`（每阶段 status + 产物路径） | 内存运行记录（进程内） |
| `/mpc/run` | POST | `{"scenario_id", "n_steps", "mode"}` | `MPCLog` | core/planning → MPCController + in-process thermasim |
| `/llm/chat` | POST | `{"messages": [...]}` | `LLMResponse` | 透传外部 LLM API |
| `/network/{scenario_id}` | GET | — | `NetworkResult` | 结果文件读取 |
| `/hydraulic` | POST | `HydraulicRequest` | `HydraulicResult` | 水力迭代 + LP 惩罚闭环 |
| `/hydraulic/stream` | POST | `HydraulicStreamRequest` | SSE 流 | 帧级流式 |
| `/validate` | POST | `ValidateRequest` | `ValidationResult` | LP vs 仿真对比 |
| `/compare` | POST | `CompareRequest` | `CompareResponse` | 三路线对比 |
| `/diagnostics` | POST | `DiagnosticsRequest` | `DiagnosticsResponse` | core/diagnostics |
| `/sensitivity` | POST | `SensitivityRequest` | `SensitivityResponse` | core/planning.run_sensitivity_sweep |

---

## 9. `thermasim/` — 数值仿真纯库（零 HTTP，orchestration 进程内驱动）

**依赖**：仅 `contracts/` + NumPy + SciPy（零 `thermanexus/` import）
**与 thermanexus 的关系**：异构验证（thermanexus 用 1R1C + 分段线性化；thermasim 用 2R1C + 非线性水力），由 orchestration 进程内组合（`orchestration/backends/thermasim.py` 直接驱动 `SimulationEngine`，零 HTTP）。

### 数据流

```
输入:
  data/composed/city/{C}/{C}.gpkg        → BuildingSpec (buildings 图层)
  data/derived/{scenario_id}/*.json       → DerivedDesign (sources/pipes/storage/network)
  OR generation pipeline (合成数据)
  请求体: WeatherProfile (逐时)
    ↓
assemble_sim_spec() → SimSpec
    ↓
SimulationEngine → warm_up(72h) → step(ControlCommand) → Observation
```

### 数据组装层（thermasim 唯一文件系统入口）

| 文件 | 公开 API | 输入 | 输出 | 数据文件读 |
|---|---|---|---|---|
| `data/sim_spec_assembler.py` | `assemble_sim_spec()`, `default_design()` | city, scenario_id, composed_root, derived_root | `SimSpec` | `.gpkg`, `derived/*.json` |
| `data/composer_bridge.py` | `load_buildings_from_gpkg()`, `load_composed()` | gpkg_path | `list[BuildingSpec]` | `.gpkg` (buildings 图层) |
| `data/derived.py` | `load_derived()` | scenario_id | `DerivedDesign` | `derived/{scenario_id}/*.json` |

### 仿真物理模型

| 文件 | 公开 API | 说明 |
|---|---|---|
| `models/rc_network.py` | `RCNetwork`, `RCNode`, `step()` | 2R1C 建筑热模型（异于 thermanexus 1R1C） |
| `models/hydraulics.py` | `solve_pipe_flow()`, `solve_network()`, `water_density()`, `water_viscosity_dynamic()` | 非线性管网水力学 |

### 瞬态仿真引擎

| 文件 | 公开 API | 输入 | 输出 |
|---|---|---|---|
| `simulation/engine.py` | `SimulationEngine`, `warm_up()`, `step()` | SimSpec, WeatherProfile, dt_min, random_seed | `Observation` (per timestep) |
| `simulation/building.py` | `BuildingCluster`, `step()` | 2R1C 参数 | 集群响应 |
| `simulation/building_ensemble.py` | `BuildingEnsemble`, `step()` | 向量化参数 | 逐建筑响应 |
| `simulation/network.py` | `NetworkSimulator`, `step()`, `_compute_node_temperatures()` | 拓扑+流量 | 节点温度 |
| `simulation/source.py` | `HeatSourceModel`, `step()`, `_cop_full()`, `_cop_part_load()` | 负荷指令 | 实际出力+COP |
| `simulation/storage.py` | `LayeredStorage`, `step()`, `_cascade_overflow/underflow()`, `_compute_soc()` | 充放功率 | SOC |
| `simulation/noise.py` | `apply_temperature_noise()`, `apply_flow_noise()`, `apply_soc_noise()` | 真值 | 加噪观测 |

### 合成数据生成（离线）

| 文件 | 公开 API | 输入 | 输出 |
|---|---|---|---|
| `generation/pipeline.py` | `run_generation_pipeline()`, `generate_electricity_price()` | params dict (city/zones/temporal/economic/tech_mix) | dict (scenario/weather/demand/price) |
| `generation/scenario.py` | `generate_scenario()` | params | `ScenarioModel` |
| `generation/weather.py` | `generate_weather()` | params | 合成天气 |
| `generation/demand.py` | `generate_demand()`, `_PIController` | params | 合成热负荷 |

### HTTP 端点（已并入 orchestration/api——由 `orchestration/api/routes/simulate.py` 提供，进程内单槽引擎）

| 路由 | 方法 | 输入 | 输出 |
|---|---|---|---|
| `/scenario/generate` | POST | `GenerationParams` | `GeneratedScenario` |
| `/simulate/init` | POST | `SimulateInitRequest` | `Observation`（暖机后） |
| `/simulate/step` | POST | `ControlCommand`（来自 thermanexus MPC） | `Observation`（当前态） |

---

## 10. `composer/` — 空间数据预处理管线

**依赖**：仅 `contracts/physical.py` + geopandas + shapely + scikit-learn（零 `thermanexus/` 或 `thermasim/` import）

### 完整管线数据流（12 步）

```
外部输入:
  data/processed/osm/{pinyin}.osm.pbf                    ← scripts/extract_cities.py
  data/external/gba/Polygon/{region}/{tile}.geojson       ← scripts/download_gba.py
  data/external/gba/LoD1/{region}/{tile}.json
  data/processed/statistical-data-cnki.db                  ← scripts/build-db-cnki.py
  data/processed/buildingdata-xauat.db                     ← scripts/build-db-xauat.py
    │
    ▼
┌──────────────────────────────────────────────────────────────────┐
│ 1. gba_reader.read_buildings()      → 原始建筑 GDF               │
│ 2. osm_reader.read_city()           → 建筑/道路/用地 GDF          │
│ 3. demography.extract_demographics() → Demographics (CNKI)       │
│ 4. weather_mapper.find_station()    → WeatherProfile (xauat)     │
│ 5. price_deriver.derive_prices()    → EnergyPriceProfile         │
│ 6. building_factory.generate_buildings() → 丰富化建筑 GDF         │
│ 7. zone_partition.partition_zones() → 分区标签 (OPTICS)           │
│ 8. connector.connect_buildings_to_roads() → 需求节点+支管         │
│ 9. validation.validate()            → 警告列表                   │
│ 10. matrix_writer.write_matrices()  → .npz + _columns.json       │
│ 11. gpkg_writer.write_spatial()     → .gpkg                      │
│ 12. meta_writer.write_meta()        → _meta.json                 │
│     pipeline 更新 cities.json                                     │
└──────────────────────────────────────────────────────────────────┘
    │
    ▼  (tile.py: tippecanoe + pmtiles)
产物:
  data/composed/city/{C}/{C}.gpkg              (6 图层: buildings, road_network, land_use, pipe_candidates, demand_nodes, branch_pipes)
  data/composed/city/{C}/{C}_meta.json         (weather, prices, demographics, zone_partition, system_params)
  data/composed/city/{C}/{C}.npz + _columns.json  (数值矩阵)
  data/composed/cities.json                    (索引)
  frontend/public/data/city/{C}/{C}.pmtiles + _meta.json  (前端地图)
```

### 模块清单

| 文件 | 公开 API | 输入 | 输出 | 数据文件读 | 数据文件写 |
|---|---|---|---|---|---|
| `pipeline.py` | `compose_city()`, `is_city_composed()`, `rebuild_cities_json()` | city name, seed, dirs | `list[str]` 警告 | 全部外部输入 | 全部产物 |
| `gba_reader.py` | `read_buildings()` | city, gba_dir, bbox | GeoDataFrame 或 None | GBA GeoJSON/JSON | — |
| `osm_reader.py` | `read_city()` | .osm.pbf 路径 | 3 GDF (buildings/roads/landuse) | OSM PBF | — |
| `building_factory.py` | `generate_buildings()` | 建筑/用地 GDF, 气候区, rng, OSM | 丰富化 GeoDataFrame | — | — |
| `demography.py` | `extract_demographics()` | city, CNKI db path | `Demographics` (三级 fallback: 市→省→全国) | cnki.db | — |
| `weather_mapper.py` | `find_station()` | city, lon/lat, db path | `WeatherProfile` (匹配: 市名→省+200km→全国最近) | xauat.db | — |
| `price_deriver.py` | `derive_prices()` | city, province, demographics | `EnergyPriceProfile` (8760h TOU) | — | — |
| `zone_partition.py` | `partition_zones()`, `merge_small_zones()`, `recommended_max_zones()`, `zone_centroids()`, `generate_pipe_candidates()` | 质心坐标, 分区参数 | 标签/质心/管候选 (Delaunay) | — | — |
| `connector.py` | `connect_buildings_to_roads()` | 建筑/道路 GDF, fraction_threshold | 需求节点+支管 GDF (KDTree) | — | — |
| `validation.py` | `validate()`, `validate_weather()`, `validate_connector()` | 建筑/人口/天气/GDF | 警告列表 | — | — |
| `gpkg_writer.py` | `write_spatial()` | 6 个 GDF | .gpkg 路径 | — | `.gpkg` |
| `meta_writer.py` | `write_meta()` | 元数据 | _meta.json 路径 | — | `_meta.json` |
| `matrix_writer.py` | `write_matrices()` | 数值数组 | (.npz, _columns.json) | — | `.npz` + `_columns.json` |
| `tile.py` | `tile_city()` | city, output_dir, public_dir | — | `.gpkg`, `_meta.json` | `.pmtiles` (需 tippecanoe + pmtiles CLI) |
| `constants.py` | `GB50736_TABLE`, 省级价格标杆 | — | GB50736 U 值表 + 电价/气价/煤价标杆 | — | — |
| `cli.py` | `main()` | CLI 参数 | — | — | — |

---

## 11. `frontend/` — Next.js 前端

**依赖**：HTTP 唯一后端 orchestration :8002（通过 `lib/api.ts`）+ 静态 composer 产出（`lib/city-data.ts`）
**禁止**：import Python 核心库

| 目录 | 文件 | 公开 API | 输入 / 来源 | 输出 |
|---|---|---|---|---|
| `types/` | `scenario.ts` | 11 接口: ScenarioMeta, Scenario, ZoneConfig, PipeDef, OptimizeResult, ParetoPoint, MPCLog... | 手动同步自 `orchestration/api/schemas.py` + `contracts/scenario.py` | TypeScript 前后端契约 |
| `types/` | `city.ts` | 6 接口: CityMeta, BuildingProps, CitySummary, FilterState... | 手动同步自 `contracts/physical.py` + composer gpkg/meta schema | TypeScript 城市数据契约 |
| `lib/` | `api.ts` | `listScenarios()`, `getScenario()`, `createScenario()`, `runOptimize()`, `runPareto()`, `runMPC()` | `BASE = "/api"`（next.config 代理 → :8002）；重端点 `DIRECT_API = NEXT_PUBLIC_API_URL \|\| "http://localhost:8002"` | Promise\<T\> — 所有 HTTP 通信唯一入口 |
| `lib/` | `city-data.ts` | `fetchCityMeta()`, `fetchCitySummaries()`, `getPmtilesUrl()`, `cityMatchesQuery()` | `DATA_BASE = "/data/city"` → `public/data` | Promise — 静态城市数据访问 |
| `app/` | `scenario/page.tsx` | 场景管理 | `lib/api.ts` | 预设选择 + JSON/YAML 上传 + 表单编辑 |
| `app/` | `optimize/page.tsx` | 优化运行 | `lib/api.ts: runOptimize` | 一键触发 + 进度 + forge 预览 |
| `app/` | `dashboard/page.tsx` | 结果仪表盘 | `lib/api.ts: runOptimize/runPareto` | 9 交互图表 |
| `app/` | `mpc/page.tsx` | MPC 演示 | `lib/api.ts: runMPC` | 3 面板 + 回放 |
| `app/` | `city/[city]/page.tsx` | 城市 3D 视图 | `lib/city-data.ts + PMTiles` | deck.gl + MapLibre GL JS |
| `app/` | `compose/page.tsx` | Composer UI | 后台 `/scenario/compose` | KPI cards + zone chart |
| `components/` | `charts/` | 10 组件 | `OptimizeResult` 子集 props | Recharts 声明式图表 |
| `components/` | `network/` | NetworkEditor, FlowAnimation, DeckGLMap, GISMapView | zones/pipes/flows props | Cytoscape + deck.gl + 流动画 |
| `components/` | `city/` | DeckGLMap, CitySelector, ControlPanel, BuildingSidebar | city meta + filterState | 3D 城市可视化 |
| `components/` | `mpc/` | MPCDashboard, MPCSlider | MPCLog props | 控制面板 + 播放器 |
| `components/` | `llm/` | LLMChat, ToolCallCard | scenarioId props | LLM function calling 对话 |

---

## 12. `scripts/` — 工具与实验脚本

| 脚本 | 用途 | 读文件 | 写文件 |
|---|---|---|---|
| `build-db-cnki.py` | 构建 CNKI SQLite | `data/raw/statistical-data-cnki/*.csv` | `data/processed/statistical-data-cnki.db` |
| `build-db-xauat.py` | 构建 xauat SQLite | `data/raw/buildingdata-xauat/*.json` | `data/processed/buildingdata-xauat.db` |
| `extract_cities.py` | 从 planet PBF 提取城市 | `data/external/planet-260706.osm.pbf` | `data/processed/osm/*.osm.pbf` |
| `download_gba.py` | 下载 GBA 瓦片 | internet (GitHub) | `data/external/gba/` |
| `preprocess_cmab.py` | CMAB 预处理 | `data/external/cmab/provinces/*.zip` | `data/processed/cmab/*.gpkg` |
| `compose_cmab.py` | CMAB + OSM composer | CMAB GPKG + OSM PBF | `data/composed/cmab/{C}/{C}.gpkg` |
| `compare_zones.py` | 单区 vs 多区投资 LP | composed data | 实验结果 |
| `cop_comparison.py` | 定变 COP (SOS2) 对比 | — | 对比结果 |
| `peak_design_baseline.py` | 传统峰值设计 baseline (GB 50736) | composed | baseline 结果 |
| `zone_count_sweep.py` | 分区数扫描实验 | composed (多 max_zones) | sweep 结果 |
| `empirical_gap.py` | MILP-LP 紧度 (经验 gap) | 合成 | gap 指标 |
| `technology_screening.py` | 离散-连续两级筛选 (§5B.1) | — | 筛选结果 |
| `scrape_buildingdata.py` | 爬取 xauat 平台 | internet | `data/raw/buildingdata-xauat/` |
| `viz_city.py` | 离线 OSM PBF 可视化 | `data/processed/osm/*.osm.pbf` | image/SVG |
| `depgraph.py` | 包依赖图生成 | 源码树 | 图产物 |

---

## 关键数据产物索引

| 路径 | 生产者 | 消费者 | 说明 |
|---|---|---|---|
| `data/processed/statistical-data-cnki.db` | `scripts/build-db-cnki.py` | `composer/demography.py` | CNKI 统计局数据, ~10 MB |
| `data/processed/buildingdata-xauat.db` | `scripts/build-db-xauat.py` | `composer/weather_mapper.py` | 1045 站气象数据, ~17 MB |
| `data/processed/osm/*.osm.pbf` | `scripts/extract_cities.py` | `composer/osm_reader.py` | 城市 OSM 提取 |
| `data/composed/city/{C}/{C}.gpkg` | `composer/gpkg_writer.py` | `thermasim/data/composer_bridge.py`, `forge/scenario_builder.py` | 6 图层 GeoPackage |
| `data/composed/city/{C}/{C}_meta.json` | `composer/meta_writer.py` | `forge/scenario_builder.py`, frontend | 非空间元数据 |
| `data/composed/city/{C}/{C}.npz` | `composer/matrix_writer.py` | `forge/scenario_builder.py` | 数值矩阵 |
| `data/composed/cities.json` | `composer/pipeline.py` | frontend | 城市索引 |
| `frontend/public/data/city/{C}/{C}.pmtiles` | `composer/tile.py` | frontend MapLibre | 矢量瓦片 |
| `data/derived/{scenario_id}/scenario.json` | `orchestration/api/routes/scenario.py` | `orchestration/core/planning.py` 各管线 | 单场景 ScenarioModel |
| `data/config/scenarios.yaml` | 手写 + API | `orchestration/api/routes/scenario.py` | 场景注册表 |
| `data/config/scenario_defaults.yaml` | 手写 | `forge/scenario_builder.py` | forge 默认值 |
| `data/config/training.yaml` | 手写 | `control/forecast.py`, `control/train.py` | NN 训练超参 |
| `data/external/techno_economic.json` | 手写 | `contracts/scenario.py`, API routes | 技术经济参数目录 |
| `data/external/station_coords.json` | 手写 | `thermanexus/data/station_registry.py` | 气象站坐标 |
| **`data/derived/{scenario_id}/*.json`** | **`forge/derived_writer.py`** | **`thermasim/data/derived.py`** | **跨包桥梁: 热源/管网/储能/网络配置** |
| `data/derived/{scenario_id}/` (缓存) | `data/persistence.py` | `data/pipeline.py` | parquet + JSON 缓存 |
| `models/load_forecast.onnx` | `control/forecast.py` | `orchestration/api/main.py`, `control/mpc.py` | TFT 负荷预测, ~12.5 MB |
| `models/mpc_policy.onnx` | `control/train.py` | `orchestration/api/main.py`, `control/mpc.py` | ResMLP 策略, ~2.6 MB |
| `models/best_model.pt` | `control/train.py` | — | PyTorch checkpoint |

---

## 跨包接口契约

### thermanexus → thermasim

```
forge.derived_writer.write_derived()
  → data/derived/{scenario_id}/{sources,pipes,storage,network}.json
    ← thermasim.data.derived.load_derived()
    ← thermasim.data.composer_bridge.load_buildings_from_gpkg()
```

### thermanexus ↔ thermasim (运行时)

```
thermanexus MPCController.step()
  → ControlCommand (HTTP POST /simulate/step)
    ← thermasim SimulationEngine.step()
  ← Observation (HTTP response)
```

### composer → forge → thermanexus

```
composer → data/composed/city/{C}/{.npz, _meta.json, .gpkg}
  ← forge.scenario_builder.build_scenario_from_composer()
  → ScenarioModel → scenario_to_config() → Config → pipeline → ModelInput
```

---

## 版本记录

| 版本 | 日期 | 变更 |
|---|---|---|
| 0.4.0 | 2026-07-28 | C9 激活：carbon_capture 加入 OPERATION_CONSTRAINTS；_base_model 自动附加 _capture_unit；热平衡消费 capture_recovered_heat；文档残留修复 |
| 0.3.0 | 2026-07-28 | 架构修正：hydraulic_checker 迁入 physics/；capture_unit/distribution 约束迁入 _capture/_tree；CLAUDE.md config/ → contracts/ |
| 0.2.0 | 2026-07-28 | 重写：增加数据文件 I/O 列、数据目录结构、scripts 目录、关键数据产物索引、跨包接口契约 |
| 0.1.0 | 2026-07-28 | 初版，覆盖全部 11 个模块的边界定义 |

详见：[DOCMAP.md](../DOCMAP.md), [README.md](../README.md), 各包 `CLAUDE.md`
