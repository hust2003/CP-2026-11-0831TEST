# Interface Contracts — ThermaNexus 模块间 API 契约

> **状态：已废弃（2026-07-31）**——本文件自创建起即停留在骨架状态，从未填充。
> 其职能已由 [docs/MODULE-BOUNDARIES.md](../MODULE-BOUNDARIES.md)（模块输入/输出/数据契约，
> 2026-07-28 更新）与 [contracts/CLAUDE.md](../../contracts/CLAUDE.md)（共享类型清单）接管。
> 保留本文件仅为历史记录；如无异议可删除。

> 状态：骨架（待填充）——**已废弃，见上方说明**
> 用途：每个 agent 只读依赖模块的接口签名，不读实现。本文件是所有模块的公共 API 宪法。

## 依赖拓扑

```
config/           ← 零依赖（已完成）
  ↓
physics/          ← 只依赖 config/
  ↓
optimization/     ← 依赖 config/ + physics/
data/             ← 依赖 config/ + physics/
  ↓
control/          ← 依赖 optimization/ + physics/
analysis/         ← 依赖 config/（纯后处理，零 physics 依赖）
  ↓
api/              ← 依赖 thermanexus/（全量）
  ↓
app/              ← 依赖 api/（HTTP only）
```

## 包间 import 规则

| 调用方 | 被调用方 | 允许？ | 说明 |
|--------|---------|--------|------|
| physics/ | config/ | ✅ | 只读 Pydantic models |
| optimization/ | config/ | ✅ | 只读 Pydantic models |
| optimization/ | physics/ | ✅ | 只调 public API |
| data/ | config/ | ✅ | 只读 Pydantic models |
| data/ | physics/ | ✅ | 只调 public API |
| control/ | optimization/ | ✅ | 只调 solver + LP 模型构建 |
| control/ | physics/ | ✅ | 只调 public API |
| analysis/ | config/ | ✅ | 纯后处理 |
| physics/ | optimization/ | ❌ | 物理不依赖 LP |
| optimization/ | data/ | ❌ | LP 不直接调数据管线 |
| any | api/ | ❌ | web 层不可被核心库依赖 |
| any | app/ | ❌ | 前端不可被后端依赖 |

---

## 1. config/

### 1.1 `thermanexus/config/models.py`

```
# ---- 已完成 ----

class TechnoEconomicConfig:
    """技术经济参数。来源：config/techno_economic.json"""
    ...

class SourceParams:
    """单个热源的技术经济参数"""
    ...

class StorageParams:
    """单个储热设备的技术经济参数"""
    ...

class BuildingArchetype:
    """建筑集群原型参数（1R1C 所需）"""
    ...

class EconomicParams:
    """经济参数：折现率、燃料价格、电价（支持 TOU）、碳价"""
    electricity_price_profile: list[float] | None  # TOU 电价，长度 = |T|
    ...

class SitingConstraints:
    """空间选址约束：solar_max_mw, water_source_available, waste_heat_max_mw, etc."""
    ...

class ZoneConfig:
    """单区域配置：building_clusters, siting, demand_source"""
    ...
```

### 1.2 `thermanexus/config/scenario.py`

```
# ---- 已完成 ----

class ScenarioModel:
    """场景 JSON 的 Pydantic 根模型。JSON ↔ config 对象转换"""
    meta: ScenarioMeta
    spatial: SpatialConfig
    temporal: TemporalConfig
    comfort: ComfortConfig
    economic: EconomicParams
    network_params: NetworkParams
    technologies: TechnologyConfig
    optimization: OptimizationConfig
    demand_source: Literal["physics", "historical", "hybrid"]
    ...

def scenario_to_config(scenario: ScenarioModel) -> Config:
    """Scenario JSON → 各模块初始化参数"""
    ...

def config_to_scenario(config: Config) -> ScenarioModel:
    """反向转换"""
    ...
```

### Contract Test 规格

- 三个预设 JSON（default / small_city_clean / southern_new_build）均通过 `ScenarioModel.model_validate()` → 无 ValidationError
- `scenario_to_config()` → `config_to_scenario()` 往返不丢信息

---

## 2. physics/

### 2.1 `thermanexus/physics/piecewise.py`

```
# ---- 待实现 ----

class PiecewiseLinear1D:
    """1D SOS2 分段线性。参数：断点列表 (x_i, y_i)"""
    def __init__(self, breakpoints: list[tuple[float, float]]): ...
    def evaluate(self, x: float) -> float: ...
    def to_pyomo_constraints(self, model, x_var, y_var) -> list: ...
        """生成 Pyomo SOS2 约束。返回 constraint list"""

class PiecewiseLinear2D:
    """2D SOS2 双线性网格。参数：网格 (x_i, y_j, z_ij)"""
    def __init__(self, grid_x: list[float], grid_y: list[float], grid_z: list[list[float]]): ...
    def evaluate(self, x: float, y: float) -> float: ...
    def to_pyomo_constraints(self, model, x_var, y_var, z_var) -> list: ...

class ConvexHull:
    """凸包约束（CHP 可行域）"""
    def __init__(self, vertices: list[tuple[float, float]]): ...
    def to_pyomo_constraints(self, model, x_var, y_var) -> list: ...

class SegmentedPipe:
    """分段管段模型（散热指数衰减，3-5 段）"""
    def __init__(self, length: float, diameter: float, U: float, T_supply: float, T_ground: float, n_segments: int = 3): ...
    def heat_loss(self, flow_rate: float) -> float: ...
    def to_pyomo_constraints(self, model, ...): ...

class TwoNodeStorage:
    """双节点储热模型（温度分层）"""
    def __init__(self, params: StorageParams): ...
    def to_pyomo_constraints(self, model, ...): ...
```

### 2.2 `thermanexus/physics/building.py`

```
# ---- 框架已有（68 行），待完善 ----

class BuildingParams:
    """1R1C 参数：R, C, T_init, floor_area, orientation_decomposition"""
    R: float       # 热阻 [K/kW]
    C: float       # 热容 [kWh/K]
    ...

class Building1R1C:
    """单建筑 1R1C 模型"""
    def __init__(self, params: BuildingParams): ...
    def step(self, T_out: float, Q_in: float, dt: float = 1.0) -> float:
        """单步推进，返回室内温度 T_in"""
        ...
    def simulate(self, T_out: list[float], Q_in: list[float], dt: float = 1.0) -> list[float]:
        """全时段仿真，返回 T_in 序列"""
        ...

class BuildingCluster:
    """建筑集群（多个 Building1R1C 聚合）"""
    def __init__(self, archetype: BuildingArchetype, n_buildings: int): ...
    def aggregate_demand(self, T_out: list[float], T_target: float) -> list[float]:
        """稳态热需求 [kW] — 公式见 A1 §3"""
        ...

class DistributionTree:
    """二次管网树（径向，父→子固定方向）"""
    def __init__(self, nodes: list, edges: list): ...
    def build_flow_lp(self) -> ...: ...
```

### 2.3 `thermanexus/physics/heat_source.py`

```
# ---- 待实现 ----

class HeatSource:
    """单热源模型"""
    def __init__(self, params: SourceParams): ...
    def cop(self, T_ambient: float, T_supply: float) -> float:
        """热泵 COP = f(T_ambient, T_supply) — 公式见 B1 §3"""
        ...
    def feasible_region(self) -> list[tuple[float, float]]:
        """CHP 电-热可行域顶点 — 公式见 B2 §3"""
        ...
    def min_load(self) -> float: ...
    def max_load(self) -> float: ...
    def ramp_rate(self) -> float: ...
```

### 2.4 `thermanexus/physics/storage.py`

```
# ---- 待实现 ----

class ShortTermStorage:
    """日调节储热（TTES 水罐）"""
    def __init__(self, params: StorageParams): ...
    def soc_bounds(self) -> tuple[float, float]: ...
    def rte(self) -> float: ...
    def self_discharge_rate(self) -> float: ...

class SeasonalStorage:
    """跨季节储热（PTES/BTES/ATES）"""
    def __init__(self, params: StorageParams): ...
    def soc_bounds(self) -> tuple[float, float]: ...
    def rte(self) -> float: ...
    def self_discharge_rate(self) -> float: ...

class ThermochemicalStorage:
    """热化学储热（TCES）"""
    def __init__(self, params: StorageParams): ...
    def charge_temperature_threshold(self) -> float: ...
    def rte(self) -> float: ...
```

### 2.5 `thermanexus/physics/network.py`

```
# ---- 待实现 ----

class PipeSegment:
    """单管段：长度、直径、热损系数"""
    def __init__(self, length: float, diameter: float, U: float): ...
    def heat_loss_coefficient(self) -> float: ...
    def pressure_loss_coefficient(self, flow: float) -> float: ...

class DistrictHeatingNetwork:
    """一次管网（图拓扑）"""
    def __init__(self, nodes: list, pipes: list[PipeSegment]): ...
    def adjacency(self) -> dict: ...
    def hydraulic_feasibility(self, flows: list[float]) -> bool: ...
    def to_pyomo_constraints(self, model, ...): ...
```

### 2.6 `thermanexus/physics/distribution.py`

```
# ---- 部分实现 ----

class DistributionTree:
    """二次管网径向树。每 zone 一棵，子节点流向固定"""
    ...
    def build_tree_flow_lp(self, zone_id: int) -> ...: ...
```

### 2.7 `thermanexus/physics/capture_unit.py`

```
# ---- 待实现 ----

class CarbonCaptureUnit:
    """碳捕集单元（再生热、电耗、成本）"""
    def __init__(self, capture_rate: float, ...): ...
    def regeneration_heat(self, co2_captured: float) -> float: ...
    def electricity_consumption(self, co2_captured: float) -> float: ...
    def to_pyomo_constraints(self, model, ...): ...
```

### physics/ Contract Test 规格

- 每个模块的 §3 参数表（来自推导文档）→ 构造对象 → 关键数值与推导文档 §3 一致
- PWL 断点外插值 → 边界行为符合预期（夹紧 vs 线性外推）
- Network hydraulic_feasibility → 已知可行/不可行流量的 ground truth

---

## 3. optimization/

### 3.1 `thermanexus/optimization/constraints.py`

```
# ---- Stub（5 行），优先实现 ----

def add_capacity_constraints(model, config, ...) -> None: ...
def add_thermal_balance(model, config, ...) -> None: ...
def add_storage_dynamics(model, config, ...) -> None: ...
def add_network_constraints(model, config, ...) -> None: ...
def add_ramp_constraints(model, config, ...) -> None: ...
def add_supply_temperature_feasibility(model, config, ...) -> None: ...
def add_comfort_constraint(model, config, ...) -> None: ...
def add_tree_constraints(model, config, ...) -> None: ...
def add_carbon_capture_constraints(model, config, ...) -> None: ...
def add_siting_constraints(model, config, ...) -> None: ...
def add_electric_balance(model, config, ...) -> None: ...
def add_high_grade_source_constraint(model, config, ...) -> None: ...
```

### 3.2 `thermanexus/optimization/solver.py`

```
# ---- Stub ----

def solve(model) -> dict:
    """返回 {"status": "ok"|msg, "objective": float|None, ...}"""
    ...
```

### 3.3 `thermanexus/optimization/investment.py`

```
# ---- Stub ----

def build_investment_model(config) -> PyomoModel:
    """容量规划 LP。|T| = n_typical_days × 24h"""
    ...
```

### 3.4 `thermanexus/optimization/operation.py`

```
# ---- Stub ----

def build_operation_model(config, capacities: dict) -> PyomoModel:
    """全季节调度验证 LP。|T| = 完整采暖季小时数"""
    ...
```

### 3.5 `thermanexus/optimization/objectives.py`

```
# ---- Stub ----

def build_cost_objective(model, config) -> None: ...
def build_emission_objective(model, config) -> None: ...
```

### 3.6 `thermanexus/optimization/pareto.py`

```
# ---- Stub ----

def run_epsilon_constraint(config) -> list[dict]: ...
def filter_pareto_set(solutions: list[dict]) -> list[dict]: ...
```

### 3.7 `thermanexus/optimization/retrofit.py`

```
# ---- 待实现 ----

def add_retrofit_variables(model, config) -> None: ...
def add_retrofit_costs(model, config) -> None: ...
```

### 3.8 `thermanexus/optimization/capture.py`

```
# ---- 待实现 ----

def add_capture_variables(model, config) -> None: ...
def add_capture_constraints(model, config) -> None: ...
def add_capture_costs(model, config) -> None: ...
```

### 3.9 `thermanexus/optimization/benchmarks.py`

```
# ---- 待实现 ----

def run_persistence_benchmark(config) -> dict:
    """持续性预测 + 规则调度基线"""
    ...
def compute_gap(lp_result: dict, benchmark_result: dict) -> dict:
    """LP vs 基线的可行性/成本差距"""
    ...
```

### optimization/ Contract Test 规格

- 每个 factory 施加约束后 → Pyomo 模型可求解（不 infeasible）
- `build_investment_model()` + `solve()` → 对三个预设 JSON 均返回 feasible
- `build_operation_model()` + 合理容量 → 全季节 feasible

---

## 4. data/

### 4.1 `thermanexus/data/weather.py`

```
def solar_irradiance(lat: float, lon: float, timestamps: list[datetime]) -> list[float]: ...
def degree_hours(T_out: list[float], T_base: float) -> list[float]: ...
def ground_temperature(lat: float, depth: float) -> list[float]: ...
```

### 4.2 `thermanexus/data/demand.py`

```
def generate_demand_profiles(config) -> dict:
    """返回 demand[t, z] [kW] — 1R1C 稳态逐时"""
    ...
```

### 4.3 `thermanexus/data/clustering.py`

```
def select_typical_days(demand: list[list[float]], n_clusters: int) -> tuple[list, list[float]]: ...
    """KMedoids 典型日选取。返回 (medoid_indices, weights)"""
def compute_cluster_weights(cluster_sizes: list[int]) -> list[float]: ...
```

### 4.4 `thermanexus/data/loader.py`

```
def load_weather_data(path: str) -> pd.DataFrame: ...
def load_historical_demand(path: str) -> pd.DataFrame: ...
```

### 4.5 `thermanexus/data/demand_source.py`

```
# ---- 待实现 ----

class DemandSource(ABC):
    @abstractmethod
    def get_demand(self, timestamps: list[datetime], zones: list[ZoneConfig]) -> dict: ...

class PhysicsDemandSource(DemandSource): ...
class HistoricalDemandSource(DemandSource): ...
class HybridDemandSource(DemandSource): ...
```

### 4.6 `thermanexus/data/preprocessing.py`

```
# ---- 待实现 ----
def clean_scada_data(df: pd.DataFrame) -> pd.DataFrame: ...
def validate_scada_schema(df: pd.DataFrame) -> list[str]: ...
```

### 4.7 `thermanexus/data/calibration.py`

```
# ---- 待实现 ----
def calibrate_1r1c(measured_T_in: list[float], T_out: list[float], Q_in: list[float]) -> BuildingParams: ...
```

### data/ Contract Test 规格

- `generate_demand_profiles()` 对三个预设场景返回的 demand 矩阵维度 = |T| × |Z|
- `select_typical_days()` → medoid 索引在有效范围内，权重和 = 1
- `DemandSource.get_demand()` 三种实现返回相同 shape

---

## 5. control/

### 5.1 `thermanexus/control/mpc.py`

```
class MPCController:
    """MPC 滚动时域控制器"""
    def __init__(self, config, model_path: str | None = None): ...
    def step(self, state: dict, forecast: list[float]) -> dict:
        """单步控制。返回 dispatch[t] dict"""
        ...
    def run_loop(self, initial_state: dict, n_steps: int) -> list[dict]: ...
```

### 5.2 `thermanexus/control/forecast.py`

```
class LoadForecasterTFT:
    """TFT 负荷预测（72h→48h）"""
    def __init__(self, onnx_path: str): ...
    def predict(self, past_load: list[float], past_temp: list[float], features: dict) -> dict:
        """返回 {"P10": [...], "P50": [...], "P90": [...]}"""
        ...

def train_tft(config, output_path: str) -> None: ...
```

### 5.3 `thermanexus/control/train.py`

```
class MPCPolicy:
    """ResMLP MPC 策略网络"""
    def __init__(self, onnx_path: str): ...
    def predict(self, state: dict) -> dict:
        """状态 → 调度动作"""
        ...

def train_mpc_policy(config, n_samples: int, output_path: str) -> None: ...
```

### control/ Contract Test 规格

- `MPCController.run_loop()` → 室内温度全程在 [18, 22]°C
- `LoadForecasterTFT.predict()` → 输出长度 = 48（不管输入长度）
- LP fallback 与 NN 模式输出差距 < 5%

---

## 6. analysis/

### 6.1 `thermanexus/analysis/economics.py`

```
def levelized_cost_of_heat(result: dict, config) -> float: ...
def cost_breakdown(result: dict) -> dict: ...
```

### 6.2 `thermanexus/analysis/emissions.py`

```
def total_emissions(result: dict, config) -> float: ...
def emission_intensity(result: dict, config) -> float: ...
```

### 6.3 `thermanexus/analysis/metrics.py`

```
def capacity_factor(result: dict, source_id: str) -> float: ...
def renewable_penetration(result: dict) -> float: ...
def storage_utilization(result: dict, storage_id: str) -> float: ...
```

### 6.4 `thermanexus/analysis/sensitivity.py`

```
def parametric_sweep(config, param_name: str, values: list[float]) -> list[dict]: ...
```

### 6.5 `thermanexus/analysis/decision.py`

```
def compare_scenarios(results: list[dict]) -> pd.DataFrame: ...
```

### analysis/ Contract Test 规格

- `levelized_cost_of_heat()` → 对已知结果返回合理正数（与推导文档估算一致）
- `renewable_penetration()` → ∈ [0, 1]
- `parametric_sweep()` → 输出长度 = len(values)

---

## 7. api/

### 7.1 `api/main.py`

```
GET  /health → {"status": "ok"}
```

### 7.2 `api/routes/optimize.py`

```
POST /optimize
  Request:  {"scenario_id": str}
  Response: {"status": "ok"|"error", "objective": float, "capacities": {...}, "dispatch": {...}}
```

### 7.3 `api/routes/pareto.py`

```
POST /pareto
  Request:  {"scenario_id": str, "n_points": int}
  Response: {"pareto_front": [{"cost": float, "emission": float, "scenario_id": str}]}
```

### 7.4 `api/routes/mpc.py`

```
POST /mpc/run
  Request:  {"scenario_id": str, "n_steps": int, "mode": "lp"|"nn"}
  Response: {"trajectory": [{"t": int, "T_in": float, "dispatch": {...}, "soc": {...}}]}
```

### 7.5 `api/routes/scenario.py`

```
GET    /scenario              → list[ScenarioMeta]
POST   /scenario              → {"id": str}
GET    /scenario/{id}         → ScenarioModel
PUT    /scenario/{id}         → {"status": "ok"}
DELETE /scenario/{id}         → {"status": "ok"}
```

### api/ Contract Test 规格

- 所有端点对三个预设场景返回 200
- `/optimize` 返回的 capacities 维度 = |Z| × |technologies|
- 无效场景 ID → 404

---

## 8. frontend/

TypeScript 接口：见 `frontend/types/scenario.ts`（手动与 `api/schemas.py` 同步）。

### 8.1 `frontend/lib/api.ts`

```
// 所有后端通信的唯一入口
async function optimize(scenarioId: string): Promise<OptimizeResponse>;
async function runPareto(scenarioId: string, nPoints: number): Promise<ParetoResponse>;
async function runMPC(scenarioId: string, nSteps: number, mode: string): Promise<MPCResponse>;
async function getScenario(id: string): Promise<ScenarioModel>;
async function listScenarios(): Promise<ScenarioMeta[]>;
async function createScenario(data: ScenarioModel): Promise<{id: string}>;
async function updateScenario(id: string, data: ScenarioModel): Promise<void>;
async function deleteScenario(id: string): Promise<void>;
```

### app/ Contract Test 规格

- `tsc --noEmit` 零错误
- 各页面在无后端时显示合理 loading 状态（不崩溃）

---

## 共享数据类型

跨模块传递的核心数据结构（源自 `config/models.py`，所有模块可用）：

| 类型 | 定义位置 | 含义 |
|------|---------|------|
| `Config` | `config/models.py` | 顶层配置对象（场景 JSON 的内存表示） |
| `SourceParams` | `config/models.py` | 单热源技术经济参数 |
| `StorageParams` | `config/models.py` | 单储热设备技术经济参数 |
| `ZoneConfig` | `config/models.py` | 单区域完整配置 |
| `SitingConstraints` | `config/models.py` | 区域空间约束 |
| `EconomicParams` | `config/models.py` | 经济参数（含 TOU 电价） |
| `BuildingArchetype` | `config/models.py` | 建筑原型参数 |

所有模型层函数只接收子集（如 `HeatSource.__init__` 只需 `SourceParams`），不接收整个 `Config`。这保证 agent 实现一个模块时只需看对应 Pydantic model 的定义。

---

## Agent 开发上下文加载规则

| 开发任务 | 加载 Layer 0 | 加载 Layer 1 | 加载 Layer 2 |
|---------|-------------|-------------|-------------|
| 实现 `piecewise.py` | ✅ | `physics/CLAUDE.md` | P1 推导 §3 参数表 + §5 LP 接口 |
| 实现 `constraints.py` | ✅ | `optimization/CLAUDE.md` | CLAUDE.md Constraint Suite 表 |
| 实现 `investment.py` | ✅ | `optimization/CLAUDE.md` | `physics/` 各模块 public API（只读签名） |
| 实现 `forecast.py` | ✅ | `control/CLAUDE.md` | PyTorch/ONNX 规范 |
| 实现 `mpc.py` | ✅ | `control/CLAUDE.md` | `optimization/solver.py` API + `physics/` API |
| 实现 API route | ✅ | `api/CLAUDE.md` | `optimization/` + `control/` public API |
