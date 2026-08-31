# ThermaNexus api/ + frontend/ — 子系统设计规格

> 版本 1.1 · 2026-06-19 · 薄 HTTP 层 + 纯展示层——补全响应 schema 定义 + 组件 props 接口
> api/ 依赖：thermanexus/ · frontend/ 依赖：api/ (HTTP)

---

## api/ — FastAPI 薄层

### 1. 模块结构

```
api/
├── main.py          # 🔲 FastAPI app + CORS + ONNX 模型加载 + 生命周期
├── schemas.py       # 🔲 Pydantic request/response models
└── routes/
    ├── optimize.py  # 🔲 POST /optimize
    ├── pareto.py    # 🔲 POST /pareto
    ├── mpc.py       # 🔲 POST /mpc/run
    ├── scenario.py  # 🔲 CRUD /scenario（含 YAML 支持）
    └── llm.py       # 🔲 POST /llm/chat（Sprint 4–5）
```

### 2. 路由设计

| 方法 | 路径 | 请求体 | 响应体 |
|------|------|--------|--------|
| `GET` | `/health` | — | `{"status": "ok"}` |
| `GET` | `/scenario` | — | `list[ScenarioMeta]` |
| `POST` | `/scenario` | `ScenarioModel` (JSON or YAML) | `{"id": str}` |
| `GET` | `/scenario/{id}` | — | `ScenarioModel` (JSON) |
| `GET` | `/scenario/{id}?format=yaml` | — | `ScenarioModel` (YAML) |
| `PUT` | `/scenario/{id}` | `ScenarioModel` | `{"status": "ok"}` |
| `DELETE` | `/scenario/{id}` | — | `{"status": "ok"}` |
| `POST` | `/optimize` | `{"scenario_id": str, "pareto": bool}` | `OptimizeResult` |
| `POST` | `/pareto` | `{"scenario_id": str, "n_points": int}` | `list[ParetoPoint]` |
| `POST` | `/mpc/run` | `{"scenario_id": str, "n_steps": int, "mode": "lp"\|"nn"}` | `MPCLog` |
| `POST` | `/llm/chat` | `{"messages": [...], "model": str}` | `LLMResponse` (Sprint 4–5) |

### 2.1 响应 Schema（api/schemas.py Pydantic 模型）

```python
# --- 通用 ---
class ErrorResponse(BaseModel):
    status: str = "error"
    detail: str
    error_code: str

class ScenarioMetaResponse(BaseModel):
    id: str
    name: str
    description: str
    base_preset: str
    created: str
    tags: list[str]

# --- POST /optimize ---
class OptimizeResult(BaseModel):
    """单次优化运行结果。与 frontend/types/scenario.ts OptimizeResult 同步。"""
    scenario_id: str
    status: str                                    # "optimal" | "infeasible" | "timeout" | "error"
    objective: float | None                        # 目标函数值 [CNY]
    solver_time_s: float                           # HiGHS 求解耗时
    capacities: dict[str, dict[str, float]]        # {source_id: {zone_id: capacity_mw}}
    storage_capacities: dict[str, dict[str, float]]  # {storage_id: {zone_id: capacity_mwh}}
    dispatch: dict[str, dict[str, list[float]]]    # {source_id: {zone_id: [t0, t1, ...]}} 逐时出力 [MW]
    storage_soc: dict[str, dict[str, list[float]]] # {storage_id: {zone_id: [t0, t1, ...]}} 逐时 SOC [MWh]
    cost_breakdown: CostBreakdown | None           # 成本分解（optimal 时）
    total_emission_tco2: float | None              # 总排放 [tCO₂]（optimal 时）
    lcoh_cny_per_mwh: float | None                 # LCOH [CNY/MWh]
    renewable_share: float | None                  # 可再生能源占比 ∈ [0,1]
    dual_values: dict[str, float] | None           # 对偶价格（optimal 时）
    slack_report: dict[str, float] | None          # 约束违反量（infeasible 时）

class CostBreakdown(BaseModel):
    capex_cny: float
    fuel_cny: float
    electricity_cny: float
    carbon_cny: float
    total_cny: float

# --- POST /pareto ---
class ParetoPoint(BaseModel):
    """Pareto 前沿上的一个点。与 frontend/types/scenario.ts ParetoPoint 同步。"""
    cost_cny: float                                # 总成本 [CNY]
    emission_tco2: float                           # 总排放 [tCO₂]
    capacities: dict[str, dict[str, float]]        # 该点的装机容量
    renewable_share: float
    lcoh_cny_per_mwh: float

class ParetoResponse(BaseModel):
    scenario_id: str
    points: list[ParetoPoint]
    n_filtered: int                                # 被 filter_pareto_set() 移除的非支配解数

# --- POST /mpc/run ---
class MPCTimestep(BaseModel):
    """MPC 仿真单步记录。"""
    t: int                                         # 时间步索引
    forecast: dict[str, dict[str, list[float]]]    # 预测的调度 [source][zone][48h]
    executed: dict[str, dict[str, float]]          # 实际执行的调度 [source][zone]
    indoor_temp: dict[str, float]                  # {zone_id: T_indoor [°C]}
    soc: dict[str, dict[str, float]]               # {storage_id: {zone_id: SOC [MWh]}}

class MPCMetrics(BaseModel):
    total_cost_cny: float
    total_emission_tco2: float
    comfort_violation_count: int                   # 室温越限次数
    regret_pct: float                              # 相对于 LP 完美信息的遗憾度 [%]

class MPCLog(BaseModel):
    """MPC 闭环仿真日志。与 frontend/types/scenario.ts MPCLog 同步。"""
    scenario_id: str
    mode: Literal["lp", "nn"]
    timesteps: list[MPCTimestep]
    metrics: MPCMetrics
```

**类型同步契约**：`OptimizeResult`、`ParetoPoint`、`MPCLog` 三个 schema 与 `frontend/types/scenario.ts` 中同名 TypeScript 接口保持手动同步。修改 Pydantic 模型时必须同步更新 TS 接口。字段命名遵循 `snake_case`（Python）↔ `camelCase`（TypeScript）映射。

### 3. 关键设计

- **YAML 支持**：`POST/PUT /scenario` 检测 Content-Type → `application/x-yaml` 则 `yaml.safe_load()` → `ScenarioModel.model_validate()`——与 JSON 共用同一 Pydantic 校验门禁
- **生命周期**：启动 → 加载 ONNX 模型 (`app.state`) + 扫描 `config/` 目录 scenario 列表；关闭 → 释放 ONNX session
- **错误响应**：统一 `{"status": "error", "detail": "...", "error_code": "..."}`
- **无状态**：每个请求独立加载 ScenarioModel → 构造 Config → 调 thermanexus/ → 返回 JSON
- **LLM 代理**：credentials 存储于 `docker-compose.yml` 环境变量——不暴露到浏览器

### 4. Test 策略

| 测试 | 关键断言 |
|------|---------|
| 每端点 200 / 404 / 超时 | `httpx` 集成测试 |
| YAML 上传/下载往返 | JSON ↔ YAML 等价 |
| `POST /optimize` | `OptimizeResult` schema 校验通过 |

---

## frontend/ — Next.js 16 纯展示层

### 1. 模块结构

```
frontend/
├── app/                         # App Router 页面
│   ├── layout.tsx               # ✅ skeleton
│   ├── page.tsx                 # ✅ skeleton — 导航 hub
│   ├── scenario/                # ✅ skeleton — 预设选择器 + JSON 上传
│   ├── optimize/                # ✅ skeleton — 一键触发 + 进度
│   ├── dashboard/               # ✅ skeleton — 9 图表网格
│   └── mpc/                     # ✅ skeleton — 3 面板 + 回放
├── components/
│   ├── charts/                  # 🔲 9 图表组件（Recharts）
│   ├── network/
│   │   ├── NetworkEditor.tsx    # 🔲 Cytoscape.js 拖拽编辑器
│   │   ├── FlowAnimation.tsx    # 🔲 WebGPU 粒子流动画
│   │   └── GISMapView.tsx       # 🔲 MapLibre GL JS — Sprint 4（~250 行）
│   ├── mpc/
│   │   ├── MPCDashboard.tsx     # 🔲 3 面板
│   │   └── MPCSlider.tsx        # 🔲 回放控件
│   └── llm/
│       ├── LLMChat.tsx          # 🔲 Sprint 4–5
│       ├── LLMSettings.tsx      # 🔲 Sprint 4–5
│       └── LLMDiff.tsx          # 🔲 Sprint 4–5
├── lib/
│   ├── api.ts                   # ✅ HTTP client（6 endpoints）
│   ├── llm.ts                   # 🔲 Sprint 4–5 — function calling loop
│   ├── scenario-tools.ts        # 🔲 Sprint 4–5 — 12 tools + 5 read tools（~200 行扩展）
│   └── onnx.ts                  # ✅ ONNX Runtime Web 封装
└── types/
    └── scenario.ts              # ✅ TS interfaces（11 interfaces）
```

### 2. 组件数据流

```
Page (owns all state, calls lib/api.ts)
  ├── NetworkEditor       ← props: zones, pipes, onPipesChange
  ├── FlowAnimation       ← props: flows (per pipe, per timestep), pipes
  ├── GISMapView          ← props: zones, pipes, coordinates  (Sprint 4)
  ├── CapacityChart       ← props: OptimizeResult
  ├── DispatchChart       ← props: OptimizeResult
  ├── CostChart           ← props: OptimizeResult
  ├── EmissionChart       ← props: OptimizeResult
  ├── StorageChart        ← props: OptimizeResult
  ├── ParetoChart         ← props: ParetoPoint[]
  ├── SankeyChart         ← props: OptimizeResult
  ├── LoadDurationChart   ← props: OptimizeResult
  ├── HeatmapChart        ← props: OptimizeResult
  ├── MPCDashboard        ← props: MPCLog
  │     └── MPCSlider     ← props: playing, speed, step + setters
  └── LLMChat             ← props: scenarioId  (Sprint 4–5)
```

### 3. 硬规则

- 组件不直接 fetch——数据通过 props 传入或 page-level hook 获取
- 组件间不直接通信——NetworkEditor ↔ FlowAnimation 通过共享 page state
- 图表组件共享 `OptimizeResult` 接口，不共享 base class
- `any` 类型禁用——`tsconfig.json` strict + noUncheckedIndexedAccess

### 4. 组件 Props 接口

每个图表组件定义精确的 props 接口——仅接收所需字段子集，不接收整个 `OptimizeResult`。所有接口定义在 `frontend/types/scenario.ts` 或组件文件内。

```typescript
// === 图表组件 props ===

interface CapacityChartProps {
  capacities: Record<string, Record<string, number>>;   // {source_id: {zone_id: MW}}
  zoneIds: string[];
  sourceIds: string[];
}

interface DispatchChartProps {
  dispatch: Record<string, Record<string, number[]>>;   // {source_id: {zone_id: [t0, t1, ...]}}
  zoneIds: string[];
  sourceIds: string[];
  timestepLabels: string[];                              // x 轴时间标签（24h 典型日或全季）
}

interface CostChartProps {
  costBreakdown: {
    capex: number; fuel: number; electricity: number; carbon: number; total: number;
  };
}

interface EmissionChartProps {
  scenarios: Array<{
    name: string;
    totalEmissionTco2: number;
    emissionIntensity: number;    // tCO₂/MWh
  }>;
}

interface StorageChartProps {
  storageSoc: Record<string, Record<string, number[]>>;  // {storage_id: {zone_id: [t0, t1, ...]}}
  storageIds: string[];
  zoneIds: string[];
  timestepLabels: string[];
}

interface ParetoChartProps {
  points: Array<{
    cost: number;
    emission: number;
    renewableShare: number;
    lcoh: number;
  }>;
  onPointClick?: (pointIndex: number) => void;           // 点击展开详情
}

interface SankeyChartProps {
  flows: Array<{
    source: string;
    target: string;
    value: number;               // [MWh]
  }>;
}

interface LoadDurationChartProps {
  demand: number[][];            // [zone][timestep] — 全季逐时需求
  zoneIds: string[];
}

interface HeatmapChartProps {
  demand: number[][];            // [zone][timestep]
  zoneIds: string[];
  timestepLabels: string[];
}

// === 管网组件 props ===

interface NetworkEditorProps {
  zones: Array<{ id: string; name: string; lat?: number; lon?: number }>;
  pipes: Array<{ fromZone: string; toZone: string; lengthM: number; diameterMm: number; isExisting: boolean }>;
  onPipesChange: (pipes: PipeDef[]) => void;
  violationHighlight?: Record<string, boolean>;           // {`from→to`: isViolating} — 水力动画模式
}

interface FlowAnimationProps {
  pipes: Array<{ fromZone: string; toZone: string }>;
  flows: Record<string, number[]>;                         // {`from→to`: [flow_t0, flow_t1, ...]}
  timestepIndex: number;
  playing: boolean;
}

interface GISMapViewProps {
  zones: Array<{ id: string; name: string; lat: number; lon: number }>;
  pipes: Array<{ fromZone: string; toZone: string; geometry?: [number, number][] }>;
  heatSourceSites: Array<{ id: string; lat: number; lon: number; technology: string }>;
}

// === MPC 组件 props ===

interface MPCDashboardProps {
  timesteps: MPCLog['timesteps'];
  currentStep: number;
  zoneIds: string[];
  sourceIds: string[];
  storageIds: string[];
}

interface MPCSliderProps {
  playing: boolean;
  speed: number;                     // 1×, 2×, 5×, 10×
  currentStep: number;
  totalSteps: number;
  onPlayPause: () => void;
  onSpeedChange: (speed: number) => void;
  onStepChange: (step: number) => void;
}

// === LLM 组件 props (Sprint 4–5) ===

interface LLMChatProps {
  scenarioId: string;
}

interface LLMSettingsProps {
  model: string;
  onModelChange: (model: string) => void;
}
```

### 5. 新增组件

**GISMapView.tsx** (Sprint 4, ~250 行)：MapLibre GL JS（BSD, 无 API Key）。三级分层：A 级（CABR 坐标）→ GeoJSON 叠加；B 级（OSM 伪坐标）→ 类地图可视化；C 级（无坐标）→ 零成本回退 `NetworkEditor`。页面级条件渲染。

**NetworkEditor.tsx 水力动画扩展** (Sprint 4, ~120 行)：`violationHighlight` 模式——违反压力约束的管段红色脉冲动画；收敛全部变绿。消费后端 `solve_with_hydraulic_feedback()` generator 的 SSE 流。

**scenario-tools.ts 读工具扩展** (Sprint 4, ~200 行)：5 个优化结果读工具——`read_objective`, `read_dual_values`, `read_pareto_frontier`, `read_infeasibility_report`, `read_capacity_summary`。LLM 优化协驾的读取侧。

### 6. Test 策略

| 测试 | 关键断言 |
|------|---------|
| `tsc --noEmit` | 零错误 |
| 每页面三态渲染 | loading / error / data |
| 每图表给定 mock 数据 → 不 crash | Vitest + Testing Library |
| E2E: 场景上传 → 优化 → dashboard → MPC | Playwright (Sprint 3) |

---

*api/ + frontend/ 设计规格 · 版本 1.1 · 2026-06-19*
