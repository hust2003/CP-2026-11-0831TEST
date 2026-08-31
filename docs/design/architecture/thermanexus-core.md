# thermanexus 计算引擎

> 拆分自 [architecture-overall.md](../architecture-overall.md)
## 4. 核心库架构 (thermanexus/)

`thermanexus/` 是全部计算的承载层。零 web 依赖——仅依赖 Pyomo、Pydantic、HiGHS、PyTorch、NumPy。9 个子包按严格的单向依赖拓扑排列。

### 4.1 包级依赖拓扑

```
config/          ← 零内部依赖（含 ModelInput 纯数据 dataclass——所有包统一从 config/ import）
  ↓
physics/         ← 只依赖 config/
  ↓
data/            ← 依赖 config/ + physics/
  ↓               ↘
forge/           ← 依赖 config/ + physics/ + data/（不 import optimization/
optimization/    ← 依赖 config/ + physics/（不 import forge/；
  ↓                 solve 通过函数注入；迭代由编排层控制）
control/         ← 依赖 optimization/ + physics/
analysis/        ← 依赖 config/（纯后处理, 零 physics/optimization/forge 依赖）
visualization/   ← 依赖 analysis/（matplotlib, 非 web 路径使用）
```

**硬规则**：
- `physics/` 不 import `optimization/`——物理模型不依赖 LP 形式化
- `optimization/` 不 import `data/`——LP 构建不直接调数据管线（数据通过 Pyomo Param 注入。forge/ 是离散决策引擎，位于 data/ 上游——生成场景 JSON，不等同于 data/→optimization/ 的数据通道。无 forge 时 API route 直接调用 data/ 管线生成 demand[t,z] → 注入 Pyomo Param）
- `forge/` 不 import `optimization/`（R11）——管径枚举和聚合审计通过函数注入（`solve_fn: Callable`）获得求解能力，迭代循环在编排层
- `optimization/` 不 import `forge/`（R12）——LP 消费的场景 JSON 来源无关（Forge 生成或用户手写）
- `analysis/` 不持有 Pyomo model 引用——纯函数, 数据进, 数字出。analysis/ 不 import `forge/`——诊断功能（HI、聚合审计、Leiden）已归入 forge/diagnostics.py
- `forge/` 各模块独立可启用——`clustering.py` 不依赖 `topology.py`，用户可跳过任意模块
- `__init__.py` 仅导出 public API——内部 helper 以 `_` 前缀

### 4.2 config/ — 类型基石

**已实现** (`d4a1b49`)。780 行, 29 Pydantic v2 类, 41 tests, 100% 覆盖。

config/ 是整个 `thermanexus/` 的类型基石——所有其他包从它 import 数据类型。内部零依赖。

**三层模型结构**：

| 层 | 类 | 数量 | 职责 |
|----|----|------|------|
| 原始参数对象 | `SourceParams`, `StorageParams`, `BuildingArchetype`, `SitingConstraints`, `EconomicParams`, `FuelPrices`, `NetworkParams` | 7 | 物理和优化模块消费的叶级数据 |
| 场景组合对象 | `ZoneConfig`, `PipeDef`, `NetworkConfig`, `HeatSourceSite`, `SpatialConfig`, `HeatingSeason`, `TemporalConfig`, `ComfortConfig`, `TechnologyOverride`, `TechnologyConfig`, `OptimizationConfig`, `BuildingArchetypeRef`, `ScenarioMeta` | 13 | 将原始参数组装为场景 JSON 所需的结构 |
| 根模型与 IO | `ScenarioModel`, `Config`, `TechnoEconomicConfig`, `scenario_to_config()` | 3+1 | JSON 校验 + 类型转换 |

**场景 JSON 加载路径**：

```
config/*.json  →  json.load()
  →  ScenarioModel.model_validate(data)  →  校验通过 / 抛出 ValidationError
  →  scenario_to_config(scenario, techno_economic)  →  Config (in-memory)
  →  Config 的各个子对象注入 physics/ 和 optimization/ 构造函数
```

**关键设计**：`PipeDef` 使用 `validation_alias` 处理 Python 保留字（`from` → `from_zone`, `to` → `to_zone`）。所有模型 `extra="ignore"`——JSON 可携带额外字段而不触发校验错误，保证前向兼容。

**配置模型补充字段**（PLANNED §8.1.3, §8.1.6, §5.1）：

| 模型 | 新增字段 | 用途 | Sprint |
|------|---------|------|--------|
| `EconomicParams` | `electricity_price_profile: list[float] \| None = None` | TOU 逐时电价曲线——若提供则覆盖标量 `electricity_price`。中国一般工商业峰谷电价 3:1 比值直接影响热泵调度和储热套利决策（PLANNED §8.1.3, ~10 行, Sprint 2） |
| `BuildingParams` | 10 个可选朝向字段：`wwr_east/south/west/north/roof`, `shgc_east/south/west/north/roof` | 1R1C 朝向分解（PLANNED §8.1.6, ~20 行, Sprint 3） |
| `SitingConstraints` | `ptes_max_mwh`, `btes_max_mwh`, `ates_max_mwh: float \| None = None` | 储热站容量上限——PTES 受土地面积约束（~2–3 m²/MWh），BTES 受钻孔密度限制，ATES 受含水层渗透率限制。None = 沿用现有二值逻辑（PLANNED §5.1, ~10 行, Sprint 3） |
| `PipeDef` | `transport_delay_h: float = 0` | 管段传输延迟——长输管线 >10 km 场景（PLANNED §1.2, Sprint 3） |
| `PipeDef` | `thermal_inertia_enabled: bool = False` + 可选 `R_conv`, `C_pipe`, `R_insul` | 管段热惰性——方案 B 仅对长输管线建模（PLANNED §8.1.7, Sprint 4） |
| `ZoneConfig` | `substation_candidates: list[str] \| None = None` | 热力站选址候选集——null = 全部集群可选（PLANNED §1.1, Sprint 3） |

### 4.3 physics/ — 物理组件模型

**已实现**：`building.py` (383 行, 36 tests), `piecewise.py` (279 行, 28 tests)。**待实现**：`heat_source.py`, `storage.py`, `network.py`, `distribution.py`, `capture_unit.py`。

physics/ 仅依赖 config/（Pydantic models）和 Pyomo（仅 piecewise.py 的 `build_constraints` 方法）。物理模型不依赖优化层——COP 计算、热损估算、储能动力学全部独立于 LP 形式。

#### 4.3.1 building.py — 1R1C 建筑热模型

```
class BuildingParams       # 1R1C 参数 dataclass: R, C, U, SHGC, ACH, 内热源密度
class Building1R1C         # 单栋建筑: transmission_loss(), ventilation_loss(),
                           #   solar_gain(), internal_gains(), net_demand()
dict ARCHETYPES             # 6 种建筑原型参数目录

需求计算: 稳态热平衡 (dT/dt = 0)
  Q_heat = [Σ UA · (T_in − T_out) + ρ·cp·ACH·V·(T_in − T_out)
            − SHGC · A_window · I_solar − Q_internal]⁺
  其中 [·]⁺ = max(0, ·)——仅加热需求, 不制冷
  移除 max(·, 0) 后建筑变为热产消者 (参见 §7.9)
```

**朝向分解**（PLANNED §8.1.6）：当前太阳得热使用集总参数，隐含假设所有窗户接收相同辐照度。北京 1 月正午南向垂直面辐照度可达北向的 5–8 倍。`BuildingParams` 新增 10 个可选朝向字段（东/南/西/北/屋顶的窗墙比和 SHGC）。`solar_gain()` 改为分向计算：`Σ shgc_ori × window_area_ori × I_solar_ori(t)`。`data/weather.py` 新增平面辐照度计算（Perez 或各向同性模型，~40 行）。~90 行 Python（Sprint 3）。

#### 4.3.2 piecewise.py — 分段线性化（已重构，零 Pyomo）

**已实现** (`416ec89`)。~160 行纯数据类，零 Pyomo 依赖。5 个 `build_constraints()` 方法已迁入 `optimization/constraints/_piecewise.py`。

```
class PiecewiseLinear1D    # 1D SOS2: y = f(x), 断点 (x_i, y_i)，evaluate() 纯 NumPy
class PiecewiseLinear2D    # 2D SOS2: z = f(x,y), n_x × n_y 网格，bilinear interpolation
class ConvexHull           # CHP 电-热可行域: A·[P_e, P_h] ≤ b，contains() 纯 NumPy
class SegmentedPipe        # 管段分段热损: 逐段线性衰减，outlet_temp() 纯物理
class TwoNodeStorage       # 储热双节点温度分层: E = ρ·cp·(V_h·T_h + V_c·T_c)
```

纯数据类——physics/ 零 Pyomo，约束构建在 `optimization/constraints/_piecewise.py` 以注册工厂实现。

#### 4.3.3 heat_source.py — 热源模型（待实现）

```python
class HeatSource(ABC):
    """热源物理模型基类——纯物理计算，零 Pyomo。"""
    name: str
    grade: Literal["high", "medium", "low"]
    source_type: Literal["existing", "new", "must_run"]

    @abstractmethod
    def efficiency(self, T_ambient: float | None = None,
                   T_supply: float | None = None) -> float: ...
    def max_load(self, T_ambient: float | None = None) -> float: ...
    def min_load(self) -> float: ...
    def ramp_rate(self) -> float: ...
    def feasible_region(self) -> ConvexHull | None: ...
    def emission_factor(self) -> float: ...
    def fuel_type(self) -> str | None: ...
```

8 子类（`CoalCHP`, `GasBoiler`, `AirSourceHP`, `WaterSourceHP`, `SolarThermal`, `IndustrialWaste`, `BiomassBoiler`, `ElectricBoiler`），每子类 ~20–40 行。工厂方法 `HeatSource.from_params(params: SourceParams) -> HeatSource` 根据 `source_type` 自动选择子类。

**环境温度修正**：`max_load(T_ambient)` 对热泵类增加线性折减因子 `max_load × (1 − k × max(0, T_ref − T_ambient))`（Bischi 2014）。`k` 从 `SourceParams` 读取（默认 0 = 无折减）。

#### 4.3.4 storage.py — 储热模型（待实现）

```python
class ThermalStorage(ABC):
    """储热物理模型基类——纯物理计算，零 Pyomo。"""
    rte: float
    self_discharge_rate_per_h: float
    c_rate: float | None

    def soc_recurrence_coeffs(self) -> SOCRecurrenceCoeffs:
        """SOC 递推系数：SOC[t+1] = α·SOC[t] + β·charge[t] − γ·discharge[t]"""
    def soc_bounds(self, capacity_mwh: float) -> tuple[float, float]: ...
    def min_charge_source_temp_C(self) -> float | None: ...
    def max_storage_capacity_mwh(self, params: StorageParams) -> float: ...
```

5 子类（`TankStorage`, `PitStorage`, `BoreholeStorage`, `AquiferStorage`, `ThermochemicalStorage`），每子类 ~15–25 行。工厂方法 `ThermalStorage.from_params(params: StorageParams) -> ThermalStorage`。`SOCRecurrenceCoeffs` dataclass（α, β, γ）定义于 storage.py，被 `constraints/_storage.py` 消费。

#### 4.3.5 network.py — 一次管网（待实现）

```
class PipeSegment              # 单管段: 长度, 直径, 热损系数(heat_loss_coeff), 压损系数(pressure_loss_coeff),
                               #   transport_delay_h, thermal_inertia_enabled, thermal_inertia_coeffs()
class DistrictHeatingNetwork   # 图拓扑: 邻接表, pipes dict, nodes list
    def hydraulic_feasibility(flows) -> HydraulicFeasibilityReport  # 后验水力校核
    def pump_power(flows) -> float                                  # 总泵功率 [MW]
class HydraulicFeasibilityReport  # {is_feasible, violating_pipes, total_pump_power_mw}
class ThermalInertiaCoeffs        # {R_eff, C_eff}——管段热惰性 RC 参数（与 1R1C 同构）
```

热力-水力解耦：先解纯热力 LP（无压损）→ 后验水力校核 → 违例管段标红 → 调泵扬程 → 重解（参见 §7.10）。

**管段传输延迟**（PLANNED §1.2）：`PipeDef` 新增 `transport_delay_h: float = 0`。长输管线（>10 km，远端热源、工业余热跨区）延迟 >1h 真实存在。管网约束 factory 仅在 delay > 0 时激活时滞约束：`flow_arrival[t] = flow_departure[t−d] × (1 − heat_loss)`。不破坏 LP 结构（线性时滞——仅引用 t−d 而非 t 的变量）。北方改造场景不受影响（delay = 0 → 无额外约束）。~20 行 Python（Sprint 3）。

**管段热惰性——方案 B**（PLANNED §8.1.7）：`PipeDef` 新增 `thermal_inertia_enabled: bool = False` + 可选 `R_conv`, `C_pipe`, `R_insul`。仅对长输管线（>10 km, 1–2 条骨干管）建模——约束工厂检查标志，若 True 则加 RC 递推方程（与建筑 1R1C 同构，完全线性）。新增 ~3.6–7.2K 变量，求解增量 ~1–3%。~40 行 Python（Sprint 4）。

#### 4.3.6 distribution.py — 二次管网（待实现）

```
class DistributionTree:
    def build_tree_flow_lp(zone_id) -> PyomoModel      # 单根树 LP（默认）
    def build_graph_flow_lp(zone_id) -> PyomoModel     # 双源/多源图 LP（冗余 zone）
    def suggest_substation_location(clusters, candidates, distance_fn) -> list[RootCandidate]
```

每 zone 的二次管网默认为树 LP（单根, 方向固定, ~500 变量）。当 zone 有多个入口节点（来自不同热源站的冗余接入）时，自动切换为图 LP——取消方向固定假设，以节点流平衡替代父→子方向约束。变量规模不变，求解时间增量 <0.1s。在 primary LP 确定跨 zone 传输后并行求解。

**热力站选址 MST 枚举**（PLANNED §1.1）：`suggest_substation_location()` 对全部候选根节点做 MST 枚举 → 按管长 + 热损年化成本排名 → 输出推荐根 + top 3。距离函数：默认欧氏 × 1.3，可选 OSM 道路路径。根节点选择不进入 LP 循环——MST 启发式精度已足够（影响量级 ~0.9%）。`ZoneConfig` 新增 `substation_candidates: list[str] | None = None`（null = 全部集群可选）。~125 行 Python（Sprint 3）。

#### 4.3.7 capture_unit.py — 碳捕集单元（待实现）

```
class CarbonCaptureUnit:
    regeneration_heat(co2_captured) -> float     # GJ/tCO₂
    electricity_consumption(co2_captured) -> float # MWh/tCO₂
    heat_recovery_fraction: float = 0.65         # Beiron 2023
```

### 4.4 forge/ — 离散决策引擎

forge/ 与 optimization/ 同级——两者共享 config/、physics/、data/、analysis/，但采用不同的求解策略（MILP / 启发式 / 规则 / GIS）。核心职责：从城市空间数据生成自包含的场景 JSON——管网拓扑、站址选址、时空分区、范式分类、管径选型。

**代码解耦，计算迭代**：forge/ 不 import optimization/，反之亦然。管径枚举和聚合审计需跑投资 LP 验证——通过函数注入（`solve_fn: Callable`）由编排层（API route 或 `scripts/run_all.py`）提供求解能力。

迭代分两层——沿用现有两阶段分解的"近似决策→精确验证"模式，**全程由编排层控制**：

- **内层**（第一阶段，廉价）：编排层协调 forge/ ↔ 投资 LP。forge/ 以默认估计做初始决策 → 编排层调投资 LP（典型日, ~10s）验证容量/流量匹配 → 偏差超阈值则编排层以实际值指挥 forge/ 修正 → 投资 LP 重验，≤2 轮收敛。迭代成本限于投资 LP 的 10s 量级。
- **外层**（第二阶段，仅必要时触发）：收敛后编排层调运行 LP（全采暖季 3624h, ~60s）做最终全时序验证。若可行 → 结束。若不可行（如多日冷波序列在典型日中不可见）→ 输出 slack 报告 → 编排层指挥 forge/ 调整受影响的管段/站址 → 回到内层重新迭代。外层触发频率低——仅在运行 LP 检出 infeasibility 时才激活。

用户也可跳过 forge/ 直接手写 JSON。Forge MILP 求解器通过 optional dependency group 隔离。

10 个模块中 7 个为现有分散逻辑的归并（k-medoids 从 data/clustering.py、HI 和聚合审计从 analysis/metrics.py、Leiden 从 analysis/partitioning.py、Delaunay+GIS 和分类引擎从无归属状态归入），3 个为净新增（Steiner MILP 拓扑选择、热源站 MILP 选址、储热站 GIS 选址）。Forge 是可选管线——用户可跳过任意模块（场景 JSON 中已有对应字段则自动跳过），也可完全跳过 forge/ 直接上传手写 JSON。

#### 4.4.1 topology.py — 管网拓扑生成

| 方法 | 问题类型 | 输入 | 输出 | 求解器 |
|------|---------|------|------|--------|
| Delaunay 三角化 + GIS 过滤 | 组合生成 | Z 个 zone 质心坐标, OSM 路网/水体/保护区 | 候选管段集 $\mathcal{E}_{\text{cand}}$ | osmnx + shapely |
| Steiner tree on road graph | MILP | $\mathcal{E}_{\text{cand}}$, 流量需求矩阵 | 最优管网拓扑子集（哪些管段建设） | HiGHS MILP (或 Gurobi/COPT via optional group) |

Delaunay 候选生成沿用 §7.8 的三步法——三角化 → GIS 过滤（剔除穿越水体/保护区的边）→ 道路网络最短路径（管段长度取路网路径，非欧氏距离）。产生稀疏候选集（1.5–3 边/zone），可复现且 GIS 可辩护。

Steiner MILP 是净新增：以道路网络为度量空间，最小化管段年化投资成本，连通所有 zone 且满足容量约束。既有管段固定保留，Steiner 从候选管段集（Delaunay+GIS 产物中非既有的全部边）中选择新增管段的最优子集。候选集为空则自动跳过。

关键 zone（医院、数据中心等）可在场景 JSON 中标记 `redundancy: 2`——MILP 不仅要求该 zone 有两条边不相交的通路（2-边连通），更进一步要求两条通路**终止于不同的热源站**（源多样性约束）。这等价于电力系统的"双电源"——两个独立热源同时向同一 zone 供热，任一热源站全停或任一条管段故障，关键 zone 仍有一路独立热源通路。冗余约束会增加管段投资和热源站启用数量——MILP 自动权衡冗余成本与供热安全。形式化推导见[推导 13](../derivations/algorithm/13-steiner-tree-road-graph-milp.md)。

#### 4.4.2 siting.py — 站址优化

三种站址问题，三种方法。**既有站点全部固定保留**——仅对场景 JSON 中未指定站址的 zone 或标记 `existing: false` 的候选做选址决策。用户导入实际场景（已有热力站/热源站/储热站坐标）→ forge 跳过已有站点，仅对缺失或标记为扩建的站点做选址建议。

| 子模块 | 问题 | 方法 | 求解器 |
|--------|------|------|--------|
| 热力站（substation）选址 | zone 内无热力站时，MST 枚举全部建筑集群 → 推荐最优位置 | 最小生成树 (MST) 枚举 + 启发式排名 | scipy.sparse.csgraph |
| 热源站（heat source station）选址 | zone 内多候选站址（既有站点排除）→ 选择新增站点最优子集 | MILP | HiGHS MILP (或 optional group) |
| 储热站（storage）选址 | PTES/BTES/ATES 空间可行性 GIS 叠加（既有储热站排除） | 规则引擎 + GIS | shapely |

热力站 MST 的影响量级约 0.9%，不进入 LP 循环。热源站 MILP 每 zone k ≤ 5 候选 × 8 技术，≤40 二元变量，HiGHS 可秒解；Z 个独立 MILP 全并发。储热站 GIS 从 `SitingConstraints` 扩展。选址 MILP 形式化见[推导 14](../derivations/algorithm/14-heat-source-siting-milp.md)。

#### 4.4.3 clustering.py — 时序与空间聚类

| 方法 | 问题 | 用途 | 出处 |
|------|------|------|------|
| k-medoids | 时序降维 | 选取 \|T\| = 6–24 典型日用于投资 LP | 从 `data/clustering.py` 迁入 |
| OPTICS (xi 提取) | 空间自动分区 | 用户上传建筑坐标 → 自动建议 zone 边界 | Marquant 2017, Sprint 5 |
| 密度系数 | 空间指标 | 每 zone 建筑密度归一化得分，驱动分类规则引擎 | Marquant 2017 |

k-medoids 实现已存在于 data/clustering.py——迁入 forge/ 以保持"离散决策"概念内聚。OPTICS 从可选升级为默认预处理路径：xi=0.05, min_samples=4, max_eps=200 m。密度系数计算每 zone 的簇内平均建筑间距，归一化后用于 classification.py。

#### 4.4.4 classification.py — 多范式规则引擎

基于三个输入维度对每 zone 进行分类：

| 输入维度 | 来源 | 阈值 |
|---------|------|------|
| 热密度 [W/m²] | `ZoneConfig` + `physics/building.py` 需求计算 | >50 → 集中环网; 20–50 → 微网; <20 → 独立热泵 |
| 建筑密度 (密度系数) | `forge/clustering.py` | >0.6 → 集中; 0.3–0.6 → 微网; <0.3 → 独立 |
| 既有管网存在性 | `PipeDef.existing` | 有 → 环网改造; 无 → 新建评估 |

输出：每 zone 的范式标签 + 对应拓扑模板。分类结果写入场景 JSON 的 `spatial.network` 列表字段——多范式拓扑的物理基础（§3.1.4, §7.11）。阈值的经济学断点分析见[推导 D4](../derivations/architecture/D4-classification-thresholds.md)。

#### 4.4.5 pipe_sizing.py — 离散管径枚举

从中国标准公称直径表（DN200, DN250, DN300, DN350, DN400, DN500, DN600, DN700, DN800, DN1000, DN1200）中对每候选管段枚举可行直径：

1. 经济流速法（CJJ/T 34-2022, v = 2.0 m/s）给出初始直径 D₀
2. 枚举 D₀ 上下各 2 档，共 ≤5 种候选
3. 对每种候选直径组合运行投资 LP + 运行 LP（逐管段一维搜索，可并行）
4. 选择最小总成本的直径组合

此方法是 §7.1 纯 LP 策略在管径选型上的工程实现——非 MILP，而是枚举 + 比选。管段成本凹函数（SOS2 三段）已覆盖管径对单位长度成本的影响。最优性间隙分析见[推导 D3 §3.4–3.6](../derivations/architecture/D3-pipe-diameter-fixed-parameter.md)——预期 ≤4%（推导上界），实际 ≤2%（经济流速近似精度）。

#### 4.4.6 diagnostics.py — 诊断工具

| 方法 | 问题 | 用途 | 出处 |
|------|------|------|------|
| 均一性指数 (HI) | 聚类质量 | 簇内两两负荷相关系数均值——HI < 0.7 建议重分区 | 从 `analysis/metrics.py` 迁入, Jafari-Marandi 2016 |
| 聚合误差审计 | 分解精度 | 2 轮 ADMM vs 全系统 LP 误差扫描——定位高误差区域 | 从 `analysis/metrics.py` 迁入 |
| Leiden 社区检测 | 图划分验证 | 负荷相关性 + 地理邻接复合边权重——交叉验证 OPTICS 分区 | 从 `analysis/partitioning.py` 迁入, Traag et al. 2019 |

HI 和聚合审计从 analysis/ 迁入——它们是诊断工具（可能触发重分区/重分类），非单纯后处理指标。Leiden 启用复合边权重（`w_{ij} = α · |corr(load_i, load_j)| + β · exp(−d_{ij}/d_0)`），对 OPTICS 分区进行交叉验证——调整兰德指数 >0.8 视为一致。形式化推导见[推导 X4](../derivations/cross-disciplinary/X4-optics-clustering-hi-leiden.md)。

### 4.5 optimization/ — LP 优化引擎

optimization/ 依赖 config/（Pydantic models）+ physics/（物理模型 API），不依赖 data/（数据通过 Pyomo Param 注入）。投资 LP / 运行 LP / MPC 共享模型基类 `_base_model.py` 与约束工厂注册表。

#### 4.5.1 constraints/ — 18 编号约束 + 附加工厂（注册表 + 目录化）

```
optimization/constraints/
├── __init__.py           # 导出所有工厂 + ConstraintRegistry + 激活集
├── _registry.py          # ConstraintRegistry + register() + dispatch()（~15 行）
├── _piecewise.py         # ✅ 5 个分段线性化工具工厂——piecewise 重构已前置（~150 行）
├── _capacity.py          # C1
├── _thermal_balance.py   # C2
├── _storage.py           # C3
├── _network.py           # C4
├── _ramp.py              # C5
├── _supply_temp.py       # C6
├── _comfort.py           # C7
├── _tree.py              # C8
├── _capture.py           # C9
├── _siting.py            # C10
├── _electric_balance.py  # C11
├── _high_grade.py        # C12
├── _seasonal_storage.py  # C13 — 跨典型日 SOC 递推
├── _cascade.py           # C14 — 温度梯级利用
├── _city_mode.py         # C15 — 城市场景组合限制
├── _legacy_temp.py       # C16 — 温度匹配折算
├── _legacy_network.py    # C17 — 既有管网剩余输送能力
├── _substation.py        # C18 — 换热站容量（投资 + 运行双注册）
├── _retrofit.py          # 灵活性改造
├── _biomass.py           # 生物质供应链
├── _chp.py / _chp_coupling.py   # CHP 最低出力（O8）+ 热电耦合（O9）
├── _min_uptime.py        # 最小启停软约束（legacy，默认关闭）
└── _carbon_capture.py    # 碳捕集经济扩展（占位）
```

每个工厂 ~20–60 行，`@register("name")` 装饰即注册——零分支 dispatch。模型构建器显式声明所需约束名称列表（`INVESTMENT_CONSTRAINTS` / `OPERATION_CONSTRAINTS`）。`_piecewise.py`（5 个工具工厂——`piecewise_1d`, `piecewise_2d`, `convex_hull`, `segmented_pipe`, `two_node_storage`）由其他工厂作为子例程间接调用，非独立激活。

**C13 跨典型日 SOC 递推**（`_seasonal_storage.py`）：投资 LP 中相邻典型日之间 SOC 递推：`SOC_start[k+1] = SOC_end[k] · (1−σₛ)^(w_k·24)`。仅在 K=24（全年 365 天覆盖）且跨季节储热启用时激活。详述见 §10。

- **峰值负荷独立约束**：`Σ capacity[z, tech] ≥ max_{t} demand[t, z]`（全时序最大值，非典型日最大值）。将极端日容量确定从典型日聚类中分离。~10 行（Sprint 2）。
- **CHP 启停消耗与最小运行时间——双层 LP 收紧**（§4.5.4）：真实 CHP 冷态启动耗燃油 20–80 t（¥5–20 万元/次），最小连续运行 8–24 h（汽包/转子热应力限制）。经典建模用 MILP 单元组合（Arroyo & Conejo 2000）；本设计受 Pure LP 决策约束，采用**双层 LP 收紧**替代——内层目标函数加 L1 startup penalty 近似启停成本（线性化，不引入辅助变量），外层迭代收紧违反 run-hours 的短循环区间（添加线性下界约束 `x_out ≥ min_load`）。每层均为纯 LP，**迭代至 pattern 稳定或 hit 上限**（典型 1–2 次收敛）。**显式 cost gap 可报告**（内层 LP 最优值 = 下界，外层 LP 最优值 = 上界，gap = 相对 cost 差），是评审加分项而非隐藏误差。详见 [设计规格](../../superpowers/specs/2026-07-06-chp-startup-tightening-design.md) 和 [实施计划](../../../docs/archived/plans/2026-07-06-chp-startup-tightening-plan.md)。~150 行（Sprint 5）。与现有 `_min_uptime.py` (C14 二元松弛版) 的关系见 §4.5.4。
- **泵功耗进入电平衡**（C11 扩展）：`P_pump = Σ ΔP_i · Q_i / η_pump` 作为电平衡约束的负荷分量。水力校核后计算，作为下一轮热力 LP 的固定电负荷输入。~15 行（Sprint 3–4）。

#### 4.5.2 模型构建与求解

| 模块 | 函数 | 变量规模 | 典型求解时间 |
|------|------|---------|------------|
| `solver.py` | `solve(model) -> {"status": ..., "objective": ...}`, `solve_with_hydraulic_feedback()` | — | — |
| `investment.py` | `build_investment_model(config) -> ConcreteModel` | ~40K | <10 s |
| `operation.py` | `build_operation_model(config, capacities) -> ConcreteModel` | ~250K | 30–120 s |
| `objectives.py` | `build_cost_objective(model, config)`, `build_emission_objective(model, config)` | — | — |
| `pareto.py` | `run_epsilon_constraint(config) -> list[dict]`, `filter_pareto_set(solutions) -> list[dict]` | — | ×n_points |

**调度变化惩罚**（PLANNED §8.1.1）：`objectives.py` 新增 `dispatch_variation_penalty` 可选参数（从场景 JSON 读取，默认 0）。纯线性目标可能激发集中式调度——LP 将所有热泵出力集中在 COP 最高的时段，导致供水温度剧烈振荡（Verhelst 2012 发现 3）。解法：目标中加入相邻时段调度变化的 L2 惩罚项。与 CHP 启停 L1 penalty 是**两项独立的惩罚分量**——L2 用于全局出力平滑（参考 Verhelst 2012，Sprint 3，已实现），L1 专用于 CHP 冷启动成本近似（参考 Bischi 2014，Sprint 5，见 §4.5.4）。~20+30 行 Python。

**水力反馈包装器**（PLANNED §8.2.2）：`solver.py` 新增 `solve_with_hydraulic_feedback()`——每次热力-水力迭代后 yield 中间状态（per-pipe ΔP_actual ≤ ΔP_allowable 布尔值 + 当前泵功率），流式传输至前端驱动收敛动画。~60 行 Python（Sprint 4）。

#### 4.5.3 特征模块

| 模块 | 职责 |
|------|------|
| `retrofit.py` | 灵活性改造：`add_retrofit_variables()`, `add_retrofit_costs()`——既有热源降最低负荷 + 升爬坡率 |
| `capture.py` | 碳捕集约束：`add_capture_variables()`, `add_capture_constraints()`, `add_capture_costs()` |
| `benchmarks.py` | LP vs 数据驱动基线：`run_persistence_benchmark()`, `compute_gap()`——将"LP-only"从防守主张转化为实证展示 |
| `hypergraph.py` | 超图分解协调：`build_hypergraph_lp()`, `node_response_3level()`——超大城市（Z>20）三层求解，块 Gauss-Seidel 热价收敛（Sprint 5） |
| `warmstart.py` | 热启动 MLP（~300 行, Sprint 5）：小 MLP (3 层, hidden=512) 从 PCA 压缩的需求向量预测 active constraint set → `HiGHS.setBasis()` 热启动，运行 LP 30–120s → 10–40s |
| `_tightening.py` | CHP 双层 LP 收紧（Sprint 5）：`tighten_dispatch(engine, config, *, max_passes, gap_rel_tol)` + 辅助函数 `_extract_onoff_pattern` / `_scan_short_cycles` / `_add_tightening_constraints`。输出 `TighteningResult` 契约（status, cost_inner, cost_outer, gap）。详见 §4.5.4。 |

#### 4.5.4 CHP 启停消耗与最小运行时间——双层 LP 收紧

> 规格全文见 [specs/2026-07-06-chp-startup-tightening-design.md](../../superpowers/specs/2026-07-06-chp-startup-tightening-design.md)；
> 实施计划见 [plans/2026-07-06-chp-startup-tightening-plan.md](../../../docs/archived/plans/2026-07-06-chp-startup-tightening-plan.md)；
> 设计 gap 背景见 [归档 INSIGHTS §4.2 发现 3 深入](../../../docs/archived/insights-archive-20260731.md)。

**物理背景**：实际燃煤 CHP 冷态启动耗燃油 20–80 t（¥5–20 万元/次），最小连续运行 8–24 h（汽包/转子热应力限制）。这些是物理硬约束。经典建模用 MILP 单元组合（Arroyo & Conejo 2000, Morales-España et al. 2013），但 MILP 在 30 空间节点 × 14 源规模下 branch-and-bound 组合爆炸（见 §7.1 决策分析）。

**架构选择**：双层 LP 收紧保持 Pure LP 决策（不引入 0-1 变量）。两层均为纯 LP：
- **内层**：现有约束 + L1 startup penalty（线性化：辅助变量 δ⁺/δ⁻；`δ⁺ + δ⁻ = |x_out[t] − x_out[t−1]|` 由互补松弛保证精确）
- **外层**：对每个违反 run-hours 的 u=1 短循环区间 `[t₁,t₂]`，添加线性下界约束 `x_out[i,z,k] ≥ min_loadᵢ`（`k ∈ [t₁,t₂]`）；迭代至 pattern 稳定或 hit 上限（典型 5 次）

**两层之间的接口**：内层 LP 解 → `_extract_onoff_pattern`（出力跨越 `min_load + ε` 视为 on）→ `_scan_short_cycles`（找长度 `< min_run_hours` 的 u=1 区间）→ `_add_tightening_constraints`（加 `x_out ≥ min_load` 约束）→ 重新 LP → 循环。

**cost gap 输出**（显式可报告）：
- `cost_inner` = 内层 LP（松弛问题的）最优值 = **下界**
- `cost_outer` = 外层 LP（含 tightening）最优值 = **上界**
- `gap = (cost_outer − cost_inner) / cost_inner` = **相对 cost 差**
- 典型场景 gap < 1% → 可写进报告"本调度方案 (1 + ε)-optimal"

**与 §7.1 Pure LP 决策的关系**：双层收紧的所有新变量（δ⁺/δ⁻）均为连续非负变量；所有新约束均为线性不等式或下界约束。不引入任何二元变量或整数变量。**Pure LP 决策不受影响**。

**与现有 `_min_uptime.py` (C14) 的关系**：`_min_uptime.py` 是二元松弛版 min-uptime 约束（`x_on ∈ {0,1}` + slack 吸收），默认 `min_up_hours=0` 所有 CHP 未激活。新版 `_tightening.py` 是其**纯 LP 替代**——后续 CHP 场景优先使用 `_tightening.py`；`_min_uptime.py` 保留（用于非 CHP 可调度源 / legacy 路径），但标记为"二元松弛——Pure LP 替代路径为 _tightening.py"。

**㶲-品位-启停张力**（[归档 INSIGHTS §4.2 发现 3 深入](../../../docs/archived/insights-archive-20260731.md) 详述）：在边际成本接近的负荷段（初寒/末寒季午间），热泵（COP 高）与 CHP（获售电收入）可能经济等价，LP 将 CHP 出力压向最低稳燃负荷（40%），若反复穿越该边界可能触发短循环。双层收紧通过两种手段抑制：(a) L1 startup penalty 提高穿越边界的目标成本；(b) 外层 tightening 物理锁死违反 run-hours 的穿越。两层叠加后 CHP 调度趋向"一旦压到 40% 就稳定在 40%，不再午间抬回去"——恰好符合运行层"CHP 压到最低稳燃后不再频繁调整"的人工经验。

**耦合分解模块**（PLANNED §8.2.5, Sprint 5–6）——不改现有约束工厂，全规模 LP 保留为默认模式：

| 模块 | 职责 |
|------|------|
| `coupling.py` | 通用块坐标下降框架 `block_coordinate_descent(subproblems, coupling_vars, tol)`（~80 行） |
| `capture_subproblem.py` | 碳捕集子 LP——Gauss-Seidel 热-电-碳三块分解（~60 行）。给定热源调度和电价，优化捕集率和热回收分配 |
| `tces_subproblem.py` | TCES 子 LP——品位-储热双层分解（~60 行）。上层储热调度 LP（SOC + 充放）→ 下层热源调度 LP（品位约束）。关键产出：λ_grade(t) 逐时影子价格序列 |

运行 LP wall-clock 预计降至全规模的 40–60%（北方场景）；Pareto 阶段获益最大（子 LP warm-start 更显著）。

### 4.6 data/ — 数据管线

**待实现全部模块**。data/ 依赖 config/ + physics/，为 optimization/ 准备 Pyomo Param 数据。

| 模块 | 职责 | 输入 | 输出 |
|------|------|------|------|
| `weather.py` | 气象数据获取（Open-Meteo API） | lat, lon, 日期范围 | `T_out[t]`, `I_solar[t]`, 湿度, 风速 |
| `weather.py` | 平面辐照度计算——朝向分解依赖（Perez 或各向同性模型，~40 行, Sprint 3） | `I_solar_horizontal[t]` | `I_solar_ori[t, ori]` 各朝向辐照度 |
| `demand.py` | 热需求生成（1R1C 稳态） | `ZoneConfig[]` + 气象 | `demand[t, z]` [kW] |
| `clustering.py` | k-medoids 典型日选取（已迁至 `forge/clustering.py`；data/ 保留数据管线接口） | `demand[t, z]` | medoid 索引 + 聚类权重 |
| `loader.py` | 外部文件读取 | CSV/Parquet 路径 | DataFrame |
| `demand_source.py` | 需求源抽象基类 | `DemandSource` ABC | `demand[t, z]` (三种实现) |
| `preprocessing.py` | SCADA 数据清洗 | 原始 DataFrame | 清洗后 DataFrame + 校验报告 |
| `calibration.py` | 实测数据标定 1R1C（PLANNED §8.1.5, ~60 行, Sprint 3） | 实测 T_out, I_solar, Q_measured, BuildingParams prior | `BuildingParams` calibrated（有界约束线性最小二乘 `scipy.optimize.lsq_linear`，估计 U_wall 和 ach，需 ≥72h 逐时数据） |

### 4.7 control/ — MPC + 神经网络

**待实现全部模块**。control/ 依赖 optimization/ + physics/。实现三级时间闭环的最内层——MPC 滚动时域控制。

#### 4.7.1 推理链（每 1h 控制周期, 服务端执行）

```
state + weather
  → LoadForecasterTFT (ONNX Runtime Python) → 48h demand (P10/P50/P90)
  → MPCPolicy ResMLP (ONNX Runtime Python)  → 1h dispatch (8 sources × Z zones + storage)
  → Projection LP (~100 var, <5ms)          → enforce thermal balance + storage dynamics
```

#### 4.7.2 模块规格

| 模块 | 类/函数 | 规格 |
|------|---------|------|
| `mpc.py` | `MPCController` | 滚动时域: 48h lookahead, 1h step; LP mode (可解, <0.5s) + NN mode (<15ms); 状态估计 from 计量数据; 分位数感知调度 (P90 用于舒适约束, P50 用于成本报告, Ni et al. 2024) |
| `forecast.py` | `LoadForecasterTFT` | 架构: TFT, 4 heads, 4 layers, hidden_dim=256; 输入: 72h 历史负荷 + 室外温度 + 时间特征; 输出: 48h 逐时分位数 (P10/P50/P90); 训练: 200 epochs, pinball loss; 导出: `load_forecast.onnx` (fp16, ~12.5MB) |
| `train.py` | `MPCPolicy`, `train_mpc_policy()` | 架构: ResMLP, 5 residual blocks, hidden_dim=512; 输入: 48h 负荷预测 + 当前 SOC + 室内温度 (state dim ~80); 输出: 调度 (action dim ~30); 训练: LP 生成 ~10K 样本 → 500 epochs, MSE + augmented Lagrangian; 导出: `mpc_policy.onnx` (fp16, ~2.6MB) |

**LP fallback 保证**：NN 模式是加速而非必需。LP mode MPC 始终可用——48h LP (~5K vars, <0.5s) 在任何 NN 失效时自动接管。

### 4.8 analysis/ — 后处理指标

**已实现**：`decision.py` (91 行, 9 tests, Pareto knee point)。**待实现**：`economics.py`, `emissions.py`, `metrics.py`, `sensitivity.py`, `comfort_quality.py`, `explain.py`, `exergy.py`, `capture.py`, `exergy_storage.py`, `coupling_diagnostics.py`。

analysis/ 依赖 config/（Pydantic models）——零 physics/ 和 optimization/ 依赖。所有函数为纯函数：`(result dict, config) → float | dict | DataFrame`。

| 模块 | 关键函数 | 输出 |
|------|---------|------|
| `economics.py` | `levelized_cost_of_heat()`, `cost_breakdown()` | LCOH [CNY/MWh], CAPEX/燃料/电力/碳成本分解 |
| `emissions.py` | `total_emissions()`, `emission_intensity()` | tCO₂, tCO₂/MWh |
| `metrics.py` | `capacity_factor()`, `renewable_penetration()`, `storage_utilization()` | 利用率 ∈ [0,1]（HI 和聚合误差审计已迁至 `forge/diagnostics.py`） |
| `sensitivity.py` | `parametric_sweep(param_name, values)` | list[dict] × len(values) |
| `decision.py` | `knee_point(points: list[ParetoPoint])` | 膝点索引 (最大边际成本-排放比) |
| `comfort_quality.py` | `comfort_satisfaction_hours()`, `temperature_volatility()`, `overshoot_frequency()` | 带内小时占比、温度波动标准差、超调频次（PLANNED §1.4, ~30 行, Sprint 4） |
| `explain.py` | `explain_binding_constraints(model, result) -> list[str]` | 对偶价格 → binding constraint → 工程语言解释（PLANNED §1.6, ~100 行, Sprint 5） |
| `exergy.py` | `exergy_efficiency_by_grade()`, `exergy_efficiency_by_tech()`, `exergy_efficiency_by_period()` | 按品位/技术/时段分解㶲效率（PLANNED §8.1.4, ~100 行, Sprint 4） |
| `capture.py` | `marginal_abatement_cost()`, `heat_recovery_contribution()`, `carbon_break_even()` | 边际减排成本曲线、热回收三分量分解、盈亏平衡碳价（PLANNED §8.2.6, ~120 行, Sprint 5） |
| `exergy_storage.py` | `grade_time_map()`, `tces_charging_penalty()`, `high_grade_utilization()` | 品位-时间图谱、TCES 调度代价、高品位利用分析（PLANNED §8.2.6, ~120 行, Sprint 5） |
| `coupling_diagnostics.py` | 迭代收敛轨迹、λ_grade(t) 时间序列、耦合强度系数 | 耦合分解诊断（PLANNED §8.2.5, ~70 行, Sprint 5–6） |
| `hydraulic_checker.py` | `check_hydraulic_feasibility(scenario, flows) → HydraulicCheckReport` | LP 输出流量 → Hardy-Cross 环路迭代 → 节点压力 + 临界路径 + 泵扬程校核（PLANNED, ~200 行, Sprint 5） |

**水力验证模块**（`hydraulic_checker.py`）是 forge/ 管网生成的闭环校验步骤。Forge 生成的管径基于经济流速假设，LP 输出的流量基于热平衡（Kirchhoff 第一定律），但环状网的实际流量分配由压力降平衡（Kirchhoff 第二定律）决定。水力验证模块解耦环状网水力方程组，输出物理一致的流量分配与节点压力分布，校核各管段流速、节点压力、泵扬程是否满足约束。若不满足，输出违规管段列表 + 调整建议（"建议增大管段 (zone_a, zone_b) 管径至 DN400"），供 forge/ 迭代修正。算法详见 §7.10。

### 4.9 visualization/ — 静态图表

**待实现**。仅用于 `scripts/` 和 Jupyter notebook——不用于 web app（前端使用 Recharts）。

| 模块 | 职责 |
|------|------|
| `plots.py` | 时序图 + 热力图（matplotlib） |
| `pareto_plot.py` | 2D Pareto 散点图 |
| `sankey.py` | 能量流 Sankey 图 |

### 4.10 跨学科模块

Sprint 5 计划实现——均为独立模块或脚本，零破坏性变更：

| 模块 | 行数 | 出处 | 职责 |
|------|------|------|------|
| `analysis/storage_bound.py` | ~150 | Graves & Willems 2000 | GSM 分析储能下限——LP 储能量 vs 理论最优 |
| `analysis/economics.py` `decompose_marginal_price()` | ~50 | Schweppe 1988 | LMP 三分量分解：marginal_energy / congestion / loss |
| `optimization/adaptive_piecewise.py` | ~50 | Shao 2024 | 自适应分段断点细化——wrapper, 不修改现有 piecewise.py |
| `analysis/partitioning.py` | ~60 | Huzsvar 2023 | 社区检测 zone 验证——Leiden 算法（已迁至 `forge/diagnostics.py`） |
| `scripts/cop_comparison.py` | ~100 | Verhelst 2012 | 恒定 COP vs SOS2 COP 成本差异量化。**Sprint 2–3**（已从 Sprint 5 提前——Verhelst 的 1% 结论需尽早用实际参数复现，作为分段线性化策略的最强定量辩护） |
| `scripts/peak_design_baseline.py` | ~50 | — | 传统峰值设计法 baseline 对比（PLANNED §1.5, Sprint 5） |
| `scripts/empirical_gap.py` | ~200 | — | 降阶场景 MILP vs LP 紧性 (2 zones × 4 sources × 24h) |
| `scripts/admm_self_check.py` | ~100 | — | 2 轮 ADMM vs 全系统 LP 精度比较 |
| `data/clustering.py` OPTICS | ~200 | Marquant 2017 | OPTICS 自动聚类（已迁至 `forge/clustering.py`，从可选升级为默认预处理） |
| `optimization/hypergraph.py` | ~200 | Marquant 2017 + Guo 2024 | 三层分解协调器：超图→图→树 NodeResponse 求解，块 Gauss-Seidel 热价收敛 |
| `optimization/adaptive_piecewise.py` | ~50 | Shao 2024 | 自适应分段断点细化——wrapper, 不修改现有 piecewise.py |
| `analysis/storage_bound.py` | ~150 | Graves & Willems 2000 | GSM 分析储能下限 |
| `analysis/economics.py` `decompose_marginal_price()` | ~50 | Schweppe 1988 | LMP 三分量分解 |
| `analysis/partitioning.py` | ~60 | Huzsvar 2023 | Leiden 社区检测（已迁至 `forge/diagnostics.py`） |

---


## 9. 计算架构

### 9.1 求解器规模与性能

默认配置：|I|=8–14 源, |S|=2–5 储, |Z|=4–6 zone。含分段线性化（3 段/非线性技术 × ~5 受影响技术）。

| 阶段 | \|T\| | 变量 | 约束 | 类型 | 典型求解时间 |
|------|-------|------|------|------|------------|
| 投资 LP | 144–576 (6–24 典型日 × 24h；C13 模式 K=24) | ~72K | ~50K | LP | <20 s |
| 运行 LP | 2544–3624 (全采暖季) | ~250K | ~200K | LP | 30–120 s |
| MPC (24h 窗口) | 24 | ~2.5K | ~2K | LP | <0.2 s |
| MPC (48h 窗口) | 48 | ~5K | ~4K | LP | <0.5 s |
| NN 推理 (TFT + ResMLP + ProjLP) | — | — | — | ONNX | <15 ms (服务端) |

**求解器**：HiGHS 1.10+, 10 分钟超时, `mip_abs_gap` / `mip_rel_gap` 选项对纯 LP 无效（忽略）。Forge MILP 模块（Steiner 拓扑、热源站选址）同样使用 HiGHS MILP 模式；Gurobi/COPT 通过 optional dependency group 提供加速备份。

**forge/ 各模块典型耗时**（场景初始化阶段，一次性）：

| forge/ 模块 | 方法 | 典型耗时 | 备注 |
|------------|------|---------|------|
| topology (Delaunay+GIS) | Dijkstra on OSM road graph | 10–30 s | 取决于 OSM 路网覆盖精度 |
| topology (Steiner MILP) | HiGHS/Gurobi MILP | 候选集非空时启用 | 既有管段固定保留；Steiner 从非既有 Delaunay 边中选最优新增子集 |
| siting (热源站 MILP) | Z 个独立 MILP, 并发 | ~5 s (并发) | 单 zone ≤40 二元变量 |
| siting (热力站 MST) | O(k²) per zone | <0.1 s | k = 建筑集群数 ≤ 5 |
| siting (储热站 GIS) | 空间查询 | <1 s | PTES/BTES/ATES 可行性叠加 |
| pipe_sizing (枚举) | 逐管段多场景比选 | ~5 s/管段, 可并行 | × 候选管段数 ~10–20 条 |
| diagnostics (聚合审计) | 4 × 投资 LP, 并发 | ~30 s (可选) | 定位高误差区域用 |

### 9.2 热启动学习加速

运行 LP（30–120s）可通过热启动缩短至 10–40s：

1. 用小 MLP (3 层, hidden=512) 从 PCA 压缩的需求向量预测 active constraint set
2. `HiGHS.setBasis(predicted_basis)` 热启动
3. 若迭代超过冷启动 baseline → fallback 冷启动——零正确性风险

热启动 MLP 在 Sprint 5 实现（~300 行, `optimization/warmstart.py`）。

### 9.3 ONNX 推理链

**训练（离线, PyTorch）**：

| 网络 | 架构 | 参数量 | 训练数据 | Epochs | Loss | 导出 |
|------|------|--------|---------|--------|------|------|
| LoadForecasterTFT | TFT, 4 heads, 4 layers, hidden_dim=256, LSTM encoder hidden=256 | ~5M | 运行 LP 3624h + 计量噪声 + 气象扰动 | 200 | Pinball (quantile) | `load_forecast.onnx` (~12.5MB, fp16) |
| MPCPolicy ResMLP | 5 residual blocks, hidden_dim=512, LayerNorm, GELU | ~1.3M | MPC LP ~10K 次, varied initial states + weather | 500 | MSE + augmented Lagrangian | `mpc_policy.onnx` (~2.6MB, fp16) |

**推理（服务端, ONNX Runtime Python）**：

```
state + weather → LoadForecasterTFT (ONNX) → 48h demand
                → MPCPolicy ResMLP (ONNX)  → 1h dispatch
                → Projection LP (~100 var, <5ms) → feasible dispatch
```

**浏览器端推理**（可选, ONNX Runtime Web + WebGPU, wasm fallback）：用于离线演示——不依赖后端即可运行 MPC 推理。

---


## 10. 约束体系

18 个编号约束（C1–C18）+ 若干附加工厂覆盖供热系统物理完整链条。所有工厂通过 `@register` + `ConstraintRegistry` 模块化组合，按激活条件注入投资 LP / 运行 LP / MPC 各阶段。

> **权威清单**：本文表为快照；以 `thermanexus/optimization/CLAUDE.md` 的"约束工厂清单"为当前注册状态的唯一来源（2026-07-31 已同步至 C18）。

### 10.1 约束清单

| # | 工厂 | 职责 | 激活条件 |
|---|------|------|---------|
| C1 | `add_capacity_constraints` | 容量上限：每技术每 zone 不超过安装上限; 既有容量保留下限; 含改造最低负荷 (若变量存在); 读取 `siting` 约束 | 始终 |
| C2 | `add_thermal_balance` | 热平衡：`Σ source_heat[I,Z,T] + Σ storage_discharge[S,Z,T] − Σ storage_charge[S,Z,T] + Σ net_transfer[Z,Z',T] − capture_parasitic_heat = demand[Z,T]` | 始终 |
| C3 | `add_storage_dynamics` | 储能动态：SOC 上下界; 自放热; 充放速率限制; RTE; 涵盖全部 4 储热类型含 TCES | 当 `hasattr(model, "x_stor")` |
| C4 | `add_network_constraints` | 管段传输：热损; 节点压力平衡; 泵功率; 水力可行性 (门控) | 始终 |
| C5 | `add_ramp_constraints` | 爬坡率限制：`|P[t] − P[t−1]| ≤ ramp_rate · capacity`; 含改造爬坡 (若变量存在) | 始终 |
| C6 | `add_supply_temperature_feasibility` | 供水温度可行性：`feasible[I,T]` 矩阵来自供热曲线; 低温直接利用路径 (地板供暖 ≤45°C) | 始终 |
| C7 | `add_comfort_constraint` | 室内舒适：1R1C 动态, T ∈ [18, 22]°C | 运行 LP + MPC |
| C8 | `add_tree_constraints` | 二次管网流 LP：每 zone 默认树 LP（单根, 方向固定）；双源冗余 zone 自动切换为图 LP（取消方向固定） | 当 `DistributionTree` 提供 |
| C9 | `add_carbon_capture_constraints` | 碳捕集：再生热 + 电耗 (在 `capture.py`) | 当碳捕集启用 |
| C10 | `add_siting_constraints` | 空间选址：读取每 zone `siting` 约束 → 不可用技术零容量上限; 统一覆盖太阳能/水源/余热/ATES/BTES | 始终 |
| C11 | `add_electric_balance` | 电平衡：CHP 发电 + 碳捕集电耗 + 电网交换 | 当 CHP 或碳捕集启用 |
| C12 | `add_high_grade_source_constraint` | 高品位源门控：TCES 充电仅允许 T_max ≥ 150°C 的热源 | 当 TCES 启用 |
| C13 | `add_seasonal_storage_linking` | 跨典型日 SOC 递推：相邻典型日 k→k+1 间 SOC 链接，自放热衰减因子 (1−σₛ)^(w_k·24)；周期边界条件消除终端效应 | 投资 LP（K=24 全年覆盖 + 跨季节储热启用） |
| C14 | `add_cascade_constraints` | 温度梯级利用：高品位（T_max ≥ 90°C）先供高温需求（≥90°C），中/低品位仅供低温需求（≤60°C），高品位余热降级复用 | 当 `demand_high_grade` / `demand_low_grade` 注入 |
| C15 | `add_city_mode_constraints` | 城市场景组合限制：northern_large 保留 must-run CHP + 分布式容量 ≤30%；northern_small 热泵容量 ≥50%；southern_new 全类型 | 投资 LP（`x_new` 存在） |
| C16 | `add_legacy_temperature_constraints` | 温度匹配：低温热源（T_max < 管网供温）接入高温管网按 T_max / T_network 折算出力上界 | `legacy_network.supply_temp_C` 定义时 |
| C17 | `add_legacy_network_constraints` | 管网输送：新热源出力总和 ≤ zone 既有管网剩余输送能力 | `existing_pipe_capacity` 注入时 |
| C18 | `add_substation_constraints` | 换热站：一次侧到达量 ≤ Σ capacity × delta_T_ratio；C18b 热损在 C2 内就地折减 (1−loss) | `config.substations` 定义时（投资 + 运行双注册） |

**附加工厂**（无 C 编号，按需激活）：

| 工厂 | 职责 | 激活条件 |
|---|---|---|
| `retrofit` | 灵活性改造——降低最低负荷、扩展容量 | `retrofit_min_load` 存在 |
| `biomass_supply` | 生物质年度总量上限 + 月度可用性 | `biomass_annual_mwh` 设置时 |
| `chp_min_load` / `chp_coupling` | CHP 最低稳燃出力（O8）+ 电-热凸可行域（O9，创建 `x_chp_elec`） | `model._chp_units` 存在 |
| `min_uptime` | 最小启停时间软约束（二元 + 松弛，**legacy，默认关闭**） | `min_up_hours > 0` |
| `carbon_capture_economics` | 捕集成本项（占位，Sprint 5） | `_capture_unit` 存在 |
| `piecewise_1d/2d, convex_hull, segmented_pipe, two_node_storage` | 分段线性化工具工厂（由其他工厂间接调用，非独立约束） | 调用方触发 |

> 历史说明：C14 编号曾计划分配给最小启停约束（2026-07-06 spec），现由 `_cascade.py`（温度梯级）占用；`_min_uptime.py` 保留为 legacy 软约束路径。曾经的 `_tightening.py` 后处理模块未实现，CHP 启停收紧由 `_chp.py` / `_chp_coupling.py` 直接承担。

### 10.2 约束共享矩阵

| 约束 | 投资 LP | 运行 LP | MPC |
|------|---------|---------|-----|
| C1 容量 | ✅ (决策变量) | ✅ (固定上限) | ✅ (固定上限) |
| C2 热平衡 | ✅ | ✅ | ✅ |
| C3 储热动态 | ✅ | ✅ | ✅ |
| C4 管网 | ✅ | ✅ | ✅ |
| C5 爬坡 | ✅ | ✅ | ✅ |
| C6 供水温度 | ✅ | ✅ | ✅ |
| C7 室内舒适 | — | ✅ | ✅ |
| C8 树流 | ✅ (若有) | ✅ (若有) | ✅ (若有) |
| C9 碳捕集 | ✅ (若启用) | ✅ (若启用) | ✅ (若启用) |
| C10 选址 | ✅ | ✅ | ✅ |
| C11 电平衡 | ✅ (若 CHP/CC) | ✅ (若 CHP/CC) | ✅ (若 CHP/CC) |
| C12 高品位门控 | ✅ (若 TCES) | ✅ (若 TCES) | ✅ (若 TCES) |
| C13 跨日 SOC | ✅ (若 K=24 + 跨季节储热) | — | — |
| C14 温度梯级 | ✅ (若高/低温需求注入) | ✅ (若高/低温需求注入) | ✅ (若高/低温需求注入) |
| C15 城市场景 | ✅ | — | — |
| C16 温度匹配 | ✅ (若 legacy 管网定义) | ✅ (若 legacy 管网定义) | ✅ (若 legacy 管网定义) |
| C17 管网输送 | ✅ (若剩余容量注入) | ✅ (若剩余容量注入) | ✅ (若剩余容量注入) |
| C18 换热站 | ✅ (若 substations 定义) | ✅ (若 substations 定义) | ✅ (若 substations 定义) |

**实现规范**：
- 每个 factory 独立、幂等、可组合
- 约束检查 `hasattr` 后再引用组件——某些模型缺少 `x_stor` 等可选组件
- 目标构建器检查 `hasattr(model, "x_new")`——运行 LP 固定容量
- Pareto 使用 `model.clone()`——外部闭包不可传递（闭包在 deep copy 时断裂）

---
