# ThermaSim 设计规格

日期: 2026-06-20 | 状态: 设计完成

## 概述

thermasim 是 ThermaNexus 仓库内的平级顶级包，提供两个独立功能面：

- **功能面 A — 数据生成**（离线）：产出完整可运行场景（scenario JSON + weather + demand + electricity），thermanexus 零额外处理即可运行 optimize。
- **功能面 B — MPC 仿真引擎**（在线）：作为被控对象的数字孪生，接收 thermanexus MPC 的 `ControlCommand`，以 5 min 步长推进全保真物理模型，返回 `Observation`（含传感器噪声）。

thermasim 与 thermanexus **零 import 交叉依赖**，仅通过 HTTP + `contracts/` 共享 Pydantic 类型通信。

## 1. 双服务交互模型

```
编排层 (orchestration layer, 脚本/前端/测试)
    │
    ├── 每5min ──→ POST thermasim:8001/simulate/step  (ControlCommand → Observation)
    │
    ├── 每1h ────→ 1. thermanexus MPC 基于最新 Observation 重优化
    │              2. 产出新 ControlCommand (有效期为下一小时)
    │
    └── 初始 ────→ POST thermasim:8001/simulate/init   (预热 → 稳态 Observation)
```

thermanexus MPC 步长 1h（48 步 LP 窗口），thermasim 仿真步长 5 min（576 子步/48h）。每 12 个 5-min 查询中，1 次触发 MPC 重优化，11 次仅状态反馈——模拟真实 SCADA 超短周期轮询。

## 2. API 端点

### 2.1 `POST /scenario/generate`

生成完整可运行场景。

```
Request:  GenerationParams (thermasim 内部 schema)
Response: GeneratedScenario (contracts/boundary.py)
```

`GenerationParams` 字段：

| 字段 | 类型 | 说明 |
|------|------|------|
| `city` | `{ name, lat, lng }` | 城市坐标 |
| `zones` | `[{ name, building_mix: { archetype: proportion }, population_density }]` | zone 配置 |
| `temporal` | `{ heating_season_start, heating_season_end, time_resolution_h }` | 时间范围 |
| `energy` | `{ carbon_price, electricity_price, fuel_prices }` | 能源价格 |
| `tech_mix` | `{ source_types: [...], storage_types: [...] }` | 技术组合 |
| `network_pipe_density` | `float` | Delaunay 管段过滤阈值 |
| `random_seed` | `int?` | 随机种子（可选） |

`GeneratedScenario`（放入 `contracts/boundary.py`）：

| 字段 | 类型 |
|------|------|
| `scenario` | `ScenarioModel` |
| `weather` | `WeatherProfile` |
| `demand` | `DemandProfile` |
| `electricity` | `ElectricityPriceCurve` |

### 2.2 `POST /simulate/init`

初始化仿真引擎，跑预热至稳态，返回初始观测。

```
Request:  { weather: WeatherProfile, dt_min: int, random_seed?: int }
Response: Observation
```

预热：72h 自由运行（无控制指令，建筑按室外温度被动响应），使 RC 网络和管网温度达到热稳态。

### 2.3 `POST /simulate/step`

推进 1 个仿真子步（5 min），返回观测。

```
Request:  ControlCommand (contracts/mpc.py)
Response: Observation (contracts/mpc.py)
```

每步内部执行 Gauss-Seidel 固定点迭代至收敛（|ΔT_supply| < 0.01°C），叠加传感器噪声后返回。

### 2.4 `GET /health`

```
Response: { "status": "ok" }
```

## 3. 内部模块结构

```
thermasim/
├── api/
│   ├── __init__.py
│   ├── server.py              # FastAPI app (/health, /scenario/generate, /simulate/init, /simulate/step)
│   └── schemas.py             # GenerationParams（内部 schema，不入 contracts）
├── generation/                # 功能面 A：离线数据生成
│   ├── __init__.py
│   ├── pipeline.py            # 编排 ①②③ → GeneratedScenario
│   ├── scenario.py            # ① 场景结构生成（Delaunay 管段，zone，archetypes，sources，storage）
│   ├── weather.py             # ② 统计天气模型 + 随机扰动
│   └── demand.py              # ③ RC 网络需求计算
├── simulation/                # 功能面 B：在线 MPC 仿真
│   ├── __init__.py
│   ├── engine.py              # Gauss-Seidel 固定点迭代 + 状态管理
│   ├── source.py              # 热源模型（非线性 COP, 爬坡, 环境修正）
│   ├── network.py             # 管网模型（Darcy-Weisbach, Newton-Raphson, 热惯性）
│   ├── storage.py             # 储热模型（3–5 层分层, 层间对流, 真实热损）
│   ├── building.py            # 建筑模型门面——封装 RC 网络集群
│   └── noise.py               # 传感器噪声 + 故障模式
├── models/                    # 纯物理模型（无 I/O，被 generation + simulation 共用）
│   ├── __init__.py
│   ├── rc_network.py          # 全动态 RC 网络
│   └── hydraulics.py          # Darcy-Weisbach 求解器
└── CLAUDE.md
```

## 4. 耦合迭代引擎

每 5 min 子步内，四个物理模型通过 Gauss-Seidel 固定点迭代求解耦合：

```
① 建筑 RC: T_supply, weather → T_indoor, T_return, Q_demand
② 储热:    charge/discharge cmd, T_network → T_layer, SOC
③ 热源:    T_return, storage_charge_demand → actual_output (非线性 COP + 爬坡)
④ 管网:    source_outputs, building_demand, storage_flow → Newton-Raphson 水力 + 热惯性 → T_supply_nodes, flows
```

收敛判据：|ΔT_supply| < 0.01°C per node。多数子步 1–2 次迭代收敛。

### 随机扰动

每子步以概率注入扰动（可配置）：

- 气温：δT ~ N(0, σ²_T)，σ_T 取当地逐小时观测统计值
- GHI：云量二值 Markov 链（晴↔阴，转移概率按季节）

## 5. 物理模型规格

### 5.1 建筑 — 全动态 RC 网络

基于 ISO 52016-1 框架。每 cluster（zone × 原型 × 朝向）一个独立 RC 网络实例（N≈5–8 状态变量），辐射/对流分离，加潜热平衡。按原型占比加权合计 zone 级需求。

与 thermanexus 1R1C 的异构对比：

| | thermanexus (1R1C) | thermasim (全 RC) |
|---|---|---|
| 状态变量 | 1 per zone | 5–8 per cluster |
| 辐射/对流 | 合并 | 分离 |
| 朝向分解 | 否 | 是（南/北至少 2 朝向） |
| 潜热 | 无 | 有 |

### 5.2 管网 — Darcy-Weisbach + 热惯性

水力求解：Darcy-Weisbach 方程 Δp = f × (L/D) × (ρv²/2)，f 由 Colebrook 隐式方程给出。管段流量通过 Newton-Raphson 求解（|pipes| ~10–30，收敛快）。热惯性：每管段新增 T_pipe 状态变量，递推方程与 RC 网络同构。

### 5.3 热源 — 非线性 COP + 爬坡 + 环境修正

COP = f(T_amb, T_supply, part_load) — 全非线性函数（不用 SOS2 分段线性化）。爬坡率限幅。环境温度修正最大出力（极端低温日实际可用容量低于铭牌值）。

### 5.4 储热 — 分层模型

N=3–5 层，每层独立温度 T_layer[i]。层间对流 + 管壁导热。热损 = U × A × (T_layer[i] - T_amb)。充放热交换发生在对应温度层。等效 SOC 由各层温度加权计算。

## 6. 传感器噪声模型

| 信号 | 正常噪声 | 故障模式 |
|------|---------|---------|
| 节点温度 | N(0, 0.3°C) | 漂移 +5°C/24h（flag=1） |
| 管段流量 | N(0, 2% FS) | 冻结读数（flag=1） |
| 储热 SOC | N(0, 1%) | 跳变 ±10%（flag=1） |

噪声在每步 `/simulate/step` 返回前叠加。故障 flag 在 `ControlCommand` 中可选传入。

## 7. 测试策略

| 层级 | 测试内容 | 方式 |
|------|---------|------|
| 物理模型 | RC 网络 vs 1R1C 解析解（稳态）偏差 < 3% | 单元测试 |
| 物理模型 | Darcy-Weisbach vs 已知管段解析解 | 单元测试 |
| 物理模型 | 分层储热 vs 单节点 SOC 能量守恒 | 单元测试 |
| 仿真引擎 | 单步 Gauss-Seidel 收敛 | 单元测试 |
| 仿真引擎 | 48h 自由运行——建筑温度物理合理范围 | 集成测试 |
| 数据生成 | GeneratedScenario 通过 ScenarioModel.model_validate() | 集成测试 |
| API | `/scenario/generate` → 200 + 合法 JSON | 契约测试 |
| API | `/simulate/init` + `/simulate/step` × 12 → 收敛 + Observation 合法 | 契约测试 |
| 异构验证 | 同场景 thermasim RC vs thermanexus 1R1C 基线偏差量化 | 跨平台对比 |

## 8. 与 thermanexus 的边界

| | thermanexus | thermasim |
|---|---|---|
| 建筑模型 | 1R1C（SOS2 线性化） | 全动态 RC 网络 |
| 管网 | 分段线性化热损 + 压损 | Darcy-Weisbach + 热惯性 PDE |
| 热源 COP | SOS2 PiecewiseLinear2D | 全非线性 f(T_amb, T_supply, part_load) |
| 储热 | 单节点 SOC | 3–5 层分层 |
| 求解器 | HiGHS LP simplex | Newton-Raphson（水力）+ GS 固定点迭代 |
| 步长 | 1h | 5 min |
| 作用 | 优化决策（投资/运行/MPC） | 仿真验证（异构模型评估 MPC 鲁棒性） |
