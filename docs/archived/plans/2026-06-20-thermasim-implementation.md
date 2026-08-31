# ThermaSim Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 实现 thermasim 全部功能面——离线数据生成（`/scenario/generate`）和在线 MPC 仿真引擎（`/simulate/init`, `/simulate/step`）。

**Architecture:** 三层依赖——`models/`（纯物理，无 I/O）→ `generation/`（离线）和 `simulation/`（在线）→ `api/`（FastAPI 端点）。thermasim zero imports from thermanexus，仅通过 `contracts/` + HTTP 通信。

**Tech Stack:** Python 3.12+, NumPy, SciPy, Pydantic v2, FastAPI, uvicorn

---

## 全局约定

- **TDD 强制**: 每个模块先写测试，确认失败，再写实现，确认通过，然后 commit
- **Commit**: Conventional Commits (`feat:`, `fix:`, `test:`), 每 task 完成即 commit
- **Import**: thermasim 内部用相对 import (`from thermasim.models.rc_network import ...`); contracts 用绝对 import (`from contracts import ScenarioModel`)
- **零 thermanexus import**: 违规则 CI 红线
- **NumPy 约定**: 所有数组 `np.ndarray` with `dtype=np.float64`; 时间序列 shape `(T,)`; zone 级矩阵 shape `(T, Z)`
- **物理单位**: SI 主单位——温度 °C, 功率 MW, 流量 kg/s, 压力 Pa, 时间 h（仿真子步 dt 用 min 但内部统一转为 h）
- **Pydantic**: contracts 内模型 `extra="ignore"`; thermasim 内部 schema 放 `api/schemas.py`, 不入 contracts
- **ruff/mypy**: 与项目其余包一致 (`ruff check`, `mypy --strict`)

---

## 文件结构

每个 task 创建或修改的文件。星号 (*) 表示新文件。

```
thermasim/
├── __init__.py                    # 已存在（骨架）
├── CLAUDE.md                      # 已存在
├── api/
│   ├── __init__.py                # 已存在（空）
│   ├── server.py                  # 已存在（骨架，/health only）— Task 6, 10 修改
│   └── schemas.py                 # * Task 6 — GenerationParams, 不入 contracts
├── generation/
│   ├── __init__.py                # *
│   ├── pipeline.py                # * Task 5 — 编排①②③
│   ├── scenario.py                # * Task 3 — Delaunay 管段, zone 配置, source/storage 分配
│   ├── weather.py                 # * Task 2 — 统计天气模型
│   └── demand.py                  # * Task 4 — RC 网络需求计算, 调用 models/rc_network
├── simulation/
│   ├── __init__.py                # *
│   ├── engine.py                  # * Task 9 — Gauss-Seidel 固定点迭代 + 状态管理
│   ├── source.py                  # * Task 7 — 非线性 COP, 爬坡, 环境修正
│   ├── network.py                 # * Task 7 — Darcy-Weisbach, Newton-Raphson, 热惯性
│   ├── storage.py                 # * Task 7 — 分层模型 (3–5 层)
│   ├── building.py               # * Task 8 — 建筑门面（封装 models/rc_network）
│   └── noise.py                   # * Task 8 — 传感器噪声 + 故障模式
├── models/
│   ├── __init__.py                # 已存在（空）
│   ├── rc_network.py              # * Task 1 — 全动态 RC 网络
│   └── hydraulics.py              # * Task 1 — Darcy-Weisbach 求解器
tests/
└── test_thermasim/
    ├── __init__.py                # *
    ├── test_rc_network.py         # * Task 1
    ├── test_hydraulics.py         # * Task 1
    ├── test_weather.py            # * Task 2
    ├── test_scenario_gen.py       # * Task 3
    ├── test_demand.py             # * Task 4
    ├── test_pipeline.py           # * Task 5
    ├── test_api_generate.py       # * Task 6
    ├── test_simulation_models.py  # * Task 7
    ├── test_simulation_noise.py   # * Task 8
    ├── test_engine.py             # * Task 9
    └── test_api_simulate.py       # * Task 10
```

---

## Task 1: 物理模型基座 — RC 网络 + 水力求解器

**Files:**
- Create: `thermasim/models/rc_network.py`, `thermasim/models/hydraulics.py`
- Modify: `thermasim/models/__init__.py`
- Create: `tests/test_thermasim/test_rc_network.py`, `tests/test_thermasim/test_hydraulics.py`, `tests/test_thermasim/__init__.py`

### 1.1 RC 网络 — 接口约定

**类**: `RCNode` — 单个热节点（dataclass: `C: float, R: dict[str, float], T: float`）
**类**: `RCNetwork` — N 个节点的热网络

**公开方法**:
- `RCNetwork(nodes: list[RCNode], connections: list[tuple[int, int, float]])` — 连接定义为 (i, j, R_ij)
- `step(T_out: float, GHI: float, Q_solar_fraction: float, Q_int: float, Q_supply: float, dt_h: float) -> dict` — 推进 1 步，返回 `{ "T_indoor": float, "T_return": float, "Q_demand": float }`

**测试约定**:
- 稳态验证：单节点 RC，恒定 T_out，运行至 dT < 0.001 → T_indoor 应等于解析解 `T_out + (Q_solar + Q_int + Q_supply) * R_envelope`
- 时间常数验证：双节点 RC（室内空气 + 墙体），阶跃 T_out 输入 → 室内温度响应 τ 应与设计值偏差 < 5%
- 能量守恒：无外部输入 + Q_supply=0 → 总热容×平均温度趋于 T_out

**实现约束**:
- 状态空间形式 `C dT/dt = A T + B u`，用 `scipy.linalg.expm` 做矩阵指数离散化
- 不用显式 Euler——长时间仿真会累积误差
- 不 import thermanexus 任何模块

### 1.2 水力求解器 — 接口约定

**类**: `PipeSegment` — 单管段参数（dataclass: `L, D, roughness, elev_start, elev_end`）

**公开函数**:
- `solve_pipe_flow(flow: float, pipe: PipeSegment, T_water: float) -> dict` — 单管段 Darcy-Weisbach 压损，返回 `{"dp_friction": float, "dp_elevation": float, "velocity": float}`
- `solve_network(pipes: list[PipeSegment], node_demands: np.ndarray, incidence: np.ndarray, T_water: np.ndarray) -> tuple[np.ndarray, np.ndarray]` — Newton-Raphson 求解管网，返回 `(flows, node_pressures)`

**测试约定**:
- 单管段解析解：已知 L, D, roughness, v → 手算 f (Colebrook) + Δp → 与 `solve_pipe_flow` 输出对比，偏差 < 0.1%
- 三节点三角网：给定流入流出，流量应满足节点守恒（ΣQ_in = ΣQ_out, 偏差 < 1e-6）
- 收敛测试：极端流量（接近零、超设计流量）不抛异常，返回 NaN 或标记不收敛

**实现约束**:
- Colebrook 摩擦系数 f 用 `scipy.optimize.fsolve` 迭代求解，初值用 Swamee-Jain 近似
- Newton-Raphson 管网矩阵用 `scipy.sparse.linalg.spsolve`
- 不 import thermanexus 任何模块

- [ ] 写 RC 网络测试（稳态 + 动态 + 能量守恒）
- [ ] 测试失败——模块不存在
- [ ] 实现 `RCNode` + `RCNetwork`
- [ ] 测试通过
- [ ] 写水力求解器测试（单管段 + 三节点网 + 极端流量）
- [ ] 测试失败——模块不存在
- [ ] 实现 `PipeSegment` + `solve_pipe_flow` + `solve_network`
- [ ] 测试通过
- [ ] 更新 `thermasim/models/__init__.py` 导出
- [ ] Commit: `feat(thermasim): add RC network model and hydraulic solver`

---

## Task 2: 统计天气模型

**Files:**
- Create: `thermasim/generation/weather.py`, `thermasim/generation/__init__.py`
- Create: `tests/test_thermasim/test_weather.py`

### 接口约定

**公开函数**:
- `generate_weather(lat: float, lng: float, timesteps: list[int], random_seed: int | None = None) -> WeatherProfile`

**生成逻辑**:
- 月均温从纬度插值（中国城市纬度-温度回归: T_month ≈ 26 - 0.8×|lat - 23| + 季节项）
- 日内变化：正弦模型，最低温在 5:00，最高温在 14:00，振幅 = 日较差（5–15°C，按月和纬度调节）
- 年际扰动：每年加一个随机偏倚 N(0, σ_year=0.5°C)
- GHI 从纬度 + 季节 + 云量 Markov 链生成
- 风速从 Weibull 分布采样（shape=2, scale 按城市类型取 3–6 m/s）

**测试约定**:
- 输出验证：`WeatherProfile.model_validate(result)` 通过
- 物理合理：所有 T_amb ∈ [-40, 45]°C; GHI ∈ [0, 1200] W/m²; T_out(t+1) - T_out(t) ∈ [-5, 5]°C
- 可复现：相同 random_seed → 相同输出

**实现约束**:
- 纯 NumPy + 标准库 random，不调外部 API
- 输出 `WeatherProfile`（来自 `contracts.boundary`）

- [ ] 写天气生成测试
- [ ] 测试失败
- [ ] 实现 `generate_weather`
- [ ] 测试通过
- [ ] Commit: `feat(thermasim): add statistical weather generator`

---

## Task 3: 场景结构生成

**Files:**
- Create: `thermasim/generation/scenario.py`
- Create: `tests/test_thermasim/test_scenario_gen.py`

### 接口约定

**公开函数**:
- `generate_scenario(params) -> ScenarioModel` — 输入为 `api/schemas.py` 中定义的 `GenerationParams`（Task 6 才定义，此 Task 暂用 dict/dataclass，Task 6 再切换）

**生成逻辑**:
- Zone: 按 `params.zones` 直接配置，每 zone 内按 `building_mix` 权重随机分配 archetype
- Pipes: 给定 zone 质心坐标（lat/lng → 投影到平面 → Delaunay 三角剖分）→ 按 `params.network_pipe_density` 阈值过滤短边 → 输出 `PipeDef` 列表
- Sources: 从 `params.tech_mix.source_types` 随机分配每 zone 2–4 个热源（至少 1 个 baseload + 1 个 peaking）
- Storage: 从 `params.tech_mix.storage_types` 随机分配每 zone 0–2 个储热
- 其余字段（economic, temporal, comfort, optimization）从 params 直接映射

**测试约定**:
- ScenarioModel 校验：`ScenarioModel.model_validate(result)` 通过
- 管段合理：管段数 ∈ [zone数, zone数×3]; 无自环; 无重复边
- Zone 合理：每 zone 至少 1 个 archetype; 至少 1 个 source
- 可复现：相同 seed → 相同输出

**实现约束**:
- Delaunay 用 `scipy.spatial.Delaunay`
- 坐标投影: lat/lng → 近似平面 (lng×111km×cos(lat), lat×111km)
- 不 import thermanexus; 导入 `ScenarioModel` 从 `contracts.scenario`

- [ ] 写场景生成测试
- [ ] 测试失败
- [ ] 实现 `generate_scenario`
- [ ] 测试通过
- [ ] Commit: `feat(thermasim): add scenario structure generator with Delaunay topology`

---

## Task 4: 热需求计算

**Files:**
- Create: `thermasim/generation/demand.py`
- Create: `tests/test_thermasim/test_demand.py`

### 接口约定

**公开函数**:
- `generate_demand(scenario: ScenarioModel, weather: WeatherProfile) -> DemandProfile`

**计算流程**:
- 遍历每 zone × archetype × 朝向组合（至少南/北 2 朝向）
- 每 cluster 实例化 `RCNetwork`，运行 8760h 仿真（无控制——Q_supply 由室内温度反馈 PI 控制器决定，使 T_indoor 维持在 [18, 22]°C）
- 按原型占比加权合计 zone 级需求
- 输出 `DemandProfile`

**测试约定**:
- 输出通过 `DemandProfile.model_validate()`
- 物理合理：Q_demand > 0（供热季）; Q_demand 与 T_out 负相关（Pearson r < -0.8）
- Zone 合计 ≈ Σ cluster 加权和（偏差 < 0.01 MW）
- 小规模测试：2 zone × 1 archetype × 72h 可在 <1s 完成

**实现约束**:
- 不使用 thermanexus 的 `BuildingParams`、`Building1R1C`、`DemandSource`
- RC 网络实例化从 `BuildingArchetype`（contracts.scenario）映射到 `RCNetwork` 构造参数
- PI 控制器：K_p = area_m² × 0.1 MW/K, K_i = K_p / τ_zone

- [ ] 写需求计算测试
- [ ] 测试失败
- [ ] 实现 `generate_demand`
- [ ] 测试通过
- [ ] Commit: `feat(thermasim): add demand generation with full RC network`

---

## Task 5: 数据生成管线 + 电价生成

**Files:**
- Create: `thermasim/generation/pipeline.py`
- Create: `tests/test_thermasim/test_pipeline.py`

### 接口约定

**公开函数**:
- `run_generation_pipeline(params) -> GeneratedScenario`
- `generate_electricity_price(timesteps: list[int], price_level: float) -> ElectricityPriceCurve`

**管线逻辑**:
- ① `generate_scenario(params)` → ScenarioModel
- ② `generate_weather(params.lat, params.lng, timesteps, params.random_seed)` → WeatherProfile
- ③ `generate_demand(scenario, weather)` → DemandProfile
- ④ `generate_electricity_price(timesteps, params.energy.electricity_price)` → ElectricityPriceCurve
- 组装 `GeneratedScenario` 返回

**电价生成**:
- 若 price_level 为标量 → 广播为常数逐时曲线
- 若已有峰谷结构 → 按中国一般工商业峰谷时段（尖峰 10-12/14-17, 高峰 8-10/12-14/17-19, 平段 6-8/19-22, 低谷 22-6）生成浮动曲线

**测试约定**:
- `GeneratedScenario.scenario` 通过 `ScenarioModel.model_validate()`
- `GeneratedScenario.weather` 通过 `WeatherProfile.model_validate()`
- `GeneratedScenario.demand` 通过 `DemandProfile.model_validate()`
- 端到端小规模：3 zone × 72h, seed=42, 可在 <5s 完成

- [ ] 写管线测试
- [ ] 测试失败
- [ ] 实现 `run_generation_pipeline` + `generate_electricity_price`
- [ ] 测试通过
- [ ] Commit: `feat(thermasim): add data generation pipeline`

---

## Task 6: API — `/scenario/generate` 端点

**Files:**
- Create: `thermasim/api/schemas.py`
- Modify: `thermasim/api/server.py`
- Create: `tests/test_thermasim/test_api_generate.py`

### 接口约定

**`api/schemas.py`** — `GenerationParams` Pydantic model:
- 字段与 Spec §2.1 表一致: `city: CitySpec`, `zones: list[ZoneSpec]`, `temporal: TemporalSpec`, `energy: EnergySpec`, `tech_mix: TechMixSpec`, `network_pipe_density: float`, `random_seed: int | None`

**`api/server.py`** 新增端点:
- `POST /scenario/generate` — 接收 `GenerationParams`，调用 `run_generation_pipeline`，返回 `GeneratedScenario`

**`contracts/boundary.py`** 新增:
- `GeneratedScenario` Pydantic model: `scenario: ScenarioModel`, `weather: WeatherProfile`, `demand: DemandProfile`, `electricity: ElectricityPriceCurve`

**测试约定**:
- 200 响应 + `"scenario" in data`
- 422 on 非法 params（缺少必填字段）
- 端到端：与已存 config 场景对比——thermasim 生成的 scenario 能被 `ScenarioModel.model_validate()` 通过

- [ ] 在 contracts/boundary.py 添加 `GeneratedScenario` model
- [ ] 在 thermasim/api/schemas.py 定义 `GenerationParams`
- [ ] 写 API 测试
- [ ] 测试失败
- [ ] 在 server.py 实现 `/scenario/generate`
- [ ] 测试通过
- [ ] Commit: `feat(thermasim): add /scenario/generate API endpoint`

---

## Task 7: 仿真物理模型 — 热源、管网、储热

**Files:**
- Create: `thermasim/simulation/__init__.py`, `thermasim/simulation/source.py`, `thermasim/simulation/network.py`, `thermasim/simulation/storage.py`
- Create: `tests/test_thermasim/test_simulation_models.py`

### 7.1 热源模型 — 接口约定

**类**: `HeatSourceModel` — 封装单个热源的运行状态

**公开方法**:
- `__init__(params: SourceParams, capacity_mw: float)` — 从 contracts 参数 + 装机容量初始化
- `step(setpoint_mw: float, T_amb: float, T_return: float, dt_h: float) -> dict` — 推进 1 步，返回 `{"actual_output": float, "fuel_consumed": float, "T_supply": float, "COP_actual": float}`
- COP = f(T_amb, T_supply, part_load) — 全非线性函数（不用 SOS2）
- 爬坡限幅: |P_t - P_{t-1}| ≤ ramp_rate × capacity × dt_h
- 环境修正: in extreme cold, max_output *= (1 - k × max(0, T_ref - T_amb))

### 7.2 管网模型 — 接口约定

**类**: `NetworkSimulator` — 管道网络动态仿真器

**公开方法**:
- `__init__(pipes: list[PipeDef], network_params: NetworkParams)` — 从 contracts 类型初始化
- `step(flows_in: dict[str, float], T_supply_sources: dict[str, float], dt_h: float) -> dict` — 推进 1 步，返回:
  - `node_temperatures: dict[str, float]` — 每节点当前温度
  - `pipe_flows: dict[str, float]` — 每管段流量
  - `T_supply_nodes: dict[str, float]` — 各节点供水温度
- 内部调用 `models/hydraulics.py` 的 `solve_network`
- 管段热惯性: 每管段一个 `T_pipe` 状态变量，递推 `T_pipe[t+1] = T_pipe[t] + dt/C × (Q_conv - Q_loss)`
- 状态跨 step 保留

### 7.3 储热模型 — 接口约定

**类**: `LayeredStorage` — 分层储热仿真器

**公开方法**:
- `__init__(params: StorageParams, n_layers: int = 3)` — n_layers 可设 3/4/5
- `step(charge_mw: float, T_supply: float, T_return: float, T_amb: float, dt_h: float) -> dict` — 返回:
  - `T_layers: list[float]` — 各层温度
  - `SOC: float` — 等效 SOC (0–1)
  - `Q_loss: float` — 本步热损
- 层间对流: 上层热→下层冷时发生 Rayleigh-Bénard 对流，混合相邻层
- 热损: Q_loss = U × A × Σ (T_layer[i] - T_amb)
- 充热在上层注入，放热从下层提取

**测试约定** (三个模型合并一个测试文件):
- 热源：常输入 → COP 在合理范围 [1.5, 6]; ramp 约束生效; 极端低温 → max_output < 铭牌
- 管网：2 pipe 串联 → 出口温度应随距离递减; 热惯性：阶跃 T_supply → T_pipe 变化有时滞
- 储热：SOC 在 [0,1]; 能量守恒（充-放-损 ≤ 1e-3); 分层：上层温度 > 下层温度 in 充热

- [ ] 写仿真模型测试（热源 + 管网 + 储热）
- [ ] 测试失败
- [ ] 实现 `HeatSourceModel`, `NetworkSimulator`, `LayeredStorage`
- [ ] 测试通过
- [ ] Commit: `feat(thermasim): add simulation models — source, network, storage`

---

## Task 8: 仿真辅助 — 建筑门面 + 传感器噪声

**Files:**
- Create: `thermasim/simulation/building.py`, `thermasim/simulation/noise.py`
- Create: `tests/test_thermasim/test_simulation_noise.py`

### 8.1 建筑门面 — 接口约定

**类**: `BuildingCluster` — 封装一个 zone 内所有 RC 网络集群

**公开方法**:
- `__init__(zone: ZoneConfig, archetypes: dict[str, BuildingArchetype], n_orientations: int = 2)` — 初始化该 zone 的所有 cluster
- `step(T_supply: dict[str, float], T_amb: float, GHI: float, dt_h: float) -> dict` — 推进所有 cluster, 返回:
  - `T_indoor: dict[str, float]` — 每 cluster 室内温度, 键为 `"zone_0_cluster_0_south"`
  - `T_return: float` — zone 回水温度（各 cluster 按流量加权平均）
  - `Q_zone: float` — zone 总热需求

### 8.2 传感器噪声 — 接口约定

**公开函数**:
- `apply_temperature_noise(value: float, fault: bool = False, sigma: float = 0.3) -> float`
- `apply_flow_noise(value: float, fault: bool = False, fs_pct: float = 0.02) -> float`
- `apply_soc_noise(value: float, fault: bool = False, sigma: float = 0.01) -> float`

故障模式:
- 温度漂移: fault=True → 每步累计加 5°C/24h × dt_h
- 流量冻结: fault=True → 返回上一次的值（需要内部状态）
- SOC 跳变: fault=True → 加 uniform(-0.1, 0.1)

**测试约定**:
- 建筑: 集群权重之和 = 1; T_return 在 T_supply 和 T_indoor 之间
- 噪声: 无故障时 std 接近声明值; 故障模式下明显偏离正常范围

- [ ] 写建筑门面 + 噪声测试
- [ ] 测试失败
- [ ] 实现 `BuildingCluster` + 噪声函数
- [ ] 测试通过
- [ ] Commit: `feat(thermasim): add building cluster facade and sensor noise models`

---

## Task 9: 仿真引擎 — Gauss-Seidel 迭代 + 状态管理

**Files:**
- Create: `thermasim/simulation/engine.py`
- Create: `tests/test_thermasim/test_engine.py`

### 接口约定

**类**: `SimulationEngine` — 仿真主引擎, 管理跨步状态

**公开方法**:
- `__init__(scenario: ScenarioModel, weather: WeatherProfile, dt_min: int = 5, random_seed: int | None = None)`
- `warm_up(hours: float = 72.0) -> Observation` — 自由运行至稳态, 返回初始观测
- `step(command: ControlCommand) -> Observation` — 推进 1 步 (dt_min 分钟)

**内部状态**（跨 step 保留的 dict）:
- `building_states: dict[str, np.ndarray]` — 每 cluster 的 RC 状态向量
- `pipe_temperatures: dict[str, float]` — 每管段的管壁温度
- `storage_layers: dict[str, list[float]]` — 每储热的各层温度

**Gauss-Seidel 迭代** (每 step 内):
```
for iter in 1..max_iter(默认10):
    ① building_clusters.step(T_supply, T_amb, GHI, dt) → T_return, Q_demand
    ② storages.step(charge_cmd, T_supply, T_return, T_amb, dt) → T_layers, SOC
    ③ sources.step(setpoints, T_amb, T_return, dt) → actual_output, T_supply_src
    ④ network.step(source_flows, T_supply_src, dt) → T_supply_nodes, flows
    if max|ΔT_supply| < tol(默认0.01°C): break
```
每 12 个 step (1h)，注入随机天气扰动。

**测试约定**:
- 预热收敛：warm_up 后 T_indoor ∈ [15, 28]°C for all clusters
- 单步收敛：step 返回的 Observation 中各 node T 与上次差值 < 0.02°C
- 48h 自由运行（无控制，setpoint=0）：建筑温度回落至接近 T_amb 但不低于 5°C
- 能量守恒：12 step (1h) 内 source_output × dt ≈ building_demand × dt + storage_charge × dt + pipe_loss × dt, 偏差 < 5%

- [ ] 写仿真引擎测试
- [ ] 测试失败
- [ ] 实现 `SimulationEngine`
- [ ] 测试通过
- [ ] Commit: `feat(thermasim): add simulation engine with Gauss-Seidel coupling`

---

## Task 10: API — `/simulate/init` + `/simulate/step` 端点

**Files:**
- Modify: `thermasim/api/server.py`
- Create: `tests/test_thermasim/test_api_simulate.py`

### 接口约定

**`server.py`** 新增端点:
- `POST /simulate/init` — 接收 `{ weather: WeatherProfile, dt_min: int, scenario?: ScenarioModel, random_seed?: int }`. 若 scenario 未传，则内部跑 `run_generation_pipeline` 生成一个默认场景。初始化 `SimulationEngine` 并存入 `app.state`. 跑 `warm_up()` 返回初始 `Observation`.
- `POST /simulate/step` — 接收 `ControlCommand`. 从 `app.state` 取 engine, 调用 `engine.step(command)`, 返回 `Observation`.

**状态管理**:
- `app.state.sim_engine: SimulationEngine | None` — 在 `/simulate/init` 创建, 在 `/simulate/step` 复用
- 若未 init 就调 step → 400 error

**测试约定**:
- init → 200 + Observation 字段完整
- init → step × 12 → 每次都 200 + SOC 单调变化（纯充/纯放）
- step without init → 400
- 小规模集成：init(72h weather, 3 zones) → step × 12 (1h) → 所有 Observation 可被 `Observation.model_validate()` 通过

- [ ] 写仿真 API 测试
- [ ] 测试失败
- [ ] 实现 `/simulate/init` + `/simulate/step`
- [ ] 测试通过
- [ ] 完整 lint: `uv run ruff check thermasim/ tests/test_thermasim/`
- [ ] 完整类型检查: `uv run mypy --strict thermasim/`
- [ ] 完整测试: `uv run pytest tests/test_thermasim/ -v`
- [ ] Commit: `feat(thermasim): add /simulate/init and /simulate/step API endpoints`

---

## 依赖顺序

```
Task 1 (models: RC + hydraulics)
  ├── Task 2 (weather)
  ├── Task 3 (scenario gen)
  │     └── Task 5 (pipeline)
  │           └── Task 6 (API /scenario/generate)
  ├── Task 4 (demand)
  │     └── Task 5 (pipeline)
  └── Task 7 (sim models: source, network, storage)
        └── Task 8 (building facade + noise)
              └── Task 9 (engine)
                    └── Task 10 (API /simulate/*)
```

Task 2, 3, 4 可并行（都只依赖 Task 1）。Task 7 独立（依赖 Task 1 的 hydraulics），可与 2/3/4 并行。
